"""Deterministic structured-fact matcher for BirdMeet R1.5.

The matcher only consumes R1 candidates, ObservationFactSet, structured
CandidateFactProfile values, and occurrence metadata. It never reads species
``desc``/``summary`` prose and never introduces a candidate outside the R1 pool.
"""

from __future__ import annotations

import math
import re
import time
from collections import defaultdict
from functools import lru_cache
from typing import Any, Iterable

try:  # package import
    from .taxon_hint import member_groups
    from .r15_contract import (
        adjacent_spoken_size_weight,
        approximate_size,
        CANDIDATE_SCHEMA_VERSION,
        active_facts,
        load_ontology,
        ontology_version,
        validate_candidate_profile,
        validate_observation_fact_set,
    )
    from .r15_parser import parse_observation
except ImportError:  # direct script/module import used by legacy engine tooling
    from taxon_hint import member_groups
    from r15_contract import (
        adjacent_spoken_size_weight,
        approximate_size,
        CANDIDATE_SCHEMA_VERSION,
        active_facts,
        load_ontology,
        ontology_version,
        validate_candidate_profile,
        validate_observation_fact_set,
    )
    from r15_parser import parse_observation


MATCHER_VERSION = "r15_matcher_v3_evidence_coverage"

FIELD_WEIGHTS = {
    "taxon_group": 2.0,
    "size": 1.0,
    "color": 1.0,
    "body_pattern": 1.5,
    "feature": 1.25,
    "bill_type": 1.0,
    "tail_type": 1.0,
    "position": 0.7,
    "action": 0.7,
    "habitat": 0.7,
    "group": 0.5,
    "plumage": 0.8,
    "diurnal": 0.6,
    "season": 0.25,
    "region": 0.25,
}

SOFT_CLOSED_FIELDS = {"size", "bill_type", "tail_type", "diurnal"}
SIZE_ORDER = ["1", "2", "3", "4", "5", "6", "7"]
MAJOR_ENVIRONMENT_ALIASES = {
    "城市公园": "人工绿地区",
    "小区/学校": "人工建筑区",
}

INDEX_FIELD_MAP = {
    "size": "size",
    "color": "color",
    "action": "action",
    "feature": "feature",
    "body_pattern": "body_pattern",
    "plumage": "plumage",
    "group": "group",
    "diurnal": "diurnal",
    "habitat": "sighting_major",
    "position": "sighting_minor",
}

STRUCTURED_PART_FIELDS = (
    ("面部特征", "头部特征", "head_top"),
    ("面部特征", "头顶", "head_top"),
    ("面部特征", "喉部", "throat"),
    ("翼尾特征", "翅斑", "wing_patch"),
    ("翼尾特征", "腰羽", "rump"),
    ("翼尾特征", "尾羽", "tail"),
)

DEFAULT_COLOR_FILLER_RE = re.compile(
    r"(?:雄鸟|雌鸟|幼鸟|成鸟|亚成鸟|繁殖期|非繁殖期|繁殖季|非繁殖季|冬羽|夏羽|"
    r"颜色|羽色|体羽|主要|整体|均|多为|通常|呈现|呈|为|是|偏|较|更|深|浅|淡|亮|暗|"
    r"或|和|与|至|到|及|、|，|,|；|;|/|\(|\)|（|）|\s)+"
)


def _candidate_id(item: dict[str, Any]) -> str:
    for key in ("candidate_id", "bid", "id"):
        value = item.get(key)
        if value not in (None, ""):
            return str(value)
    raise ValueError("R1 candidate is missing candidate_id/bid/id")


def _month_values(bird: dict[str, Any]) -> list[int]:
    """Months with recorded occurrence, across both monthly sources.

    The two sources have different shapes: gbif_monthly is {month: count},
    while dongniao_monthly_freq is {province: [12 counts]} with index i
    meaning month i+1.
    """
    months: set[int] = set()
    gbif_monthly = bird.get("gbif_monthly") or {}
    if isinstance(gbif_monthly, dict):
        for key, value in gbif_monthly.items():
            try:
                month = int(key)
                count = float(value or 0)
            except (TypeError, ValueError):
                continue
            if 1 <= month <= 12 and count > 0:
                months.add(month)
    province_monthly = bird.get("dongniao_monthly_freq") or {}
    if isinstance(province_monthly, dict):
        for counts in province_monthly.values():
            if not isinstance(counts, (list, tuple)):
                continue
            for index, value in enumerate(counts[:12]):
                try:
                    count = float(value or 0)
                except (TypeError, ValueError):
                    continue
                if count > 0:
                    months.add(index + 1)
    return sorted(months)


@lru_cache(maxsize=16384)
def _field_mark_atoms(text: str):
    """Keep positive typed atoms from a structured mark, not a match against prose."""
    if not text or len(text) > 160 or re.search(r"易混|区别于|相似|相比|不同于|误认|不像", text):
        return ()
    ledger = parse_observation(text)
    if ledger["parse_warnings"]:
        return ()
    return tuple((f["field"], f["value"], f.get("body_part"))
                 for f in ledger["facts"] if f["observation_status"] == "present"
                 and f["field"] in {"body_pattern","plumage","feature","action","bill_type","tail_type","habitat","position"}
                 and not (f["field"] == "position" and re.search(r"观察|搜寻|寻找|捕捉|俯瞰",
                     text[max(0,f["source_span"]["start"]-4):f["source_span"]["start"]])))


def _structured_part_color_facts(bird: dict[str, Any]) -> list[dict[str, Any]]:
    """Compile local colours from canonical structured species fields only."""

    features = bird.get("特征") or {}
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    ontology = load_ontology()
    color_aliases = sorted(
        {alias for aliases in (ontology.get("colors") or {}).values() for alias in aliases},
        key=lambda value: (-len(value), value),
    )
    for group, field, default_part in STRUCTURED_PART_FIELDS:
        raw = (features.get(group) or {}).get(field)
        if not isinstance(raw, str) or not raw.strip() or raw.strip() in {"无", "无明显", "无特殊描述", "无特殊记述"}:
            continue
        parsed = parse_observation(raw)
        for fact in active_facts(parsed, include_uncertain=False):
            value = str(fact.get("value") or "")
            part = str(fact.get("body_part") or "")
            if fact.get("observation_status") != "present" or not value.startswith("part_color:") or not part:
                continue
            key = (part, value)
            if key in seen:
                continue
            seen.add(key)
            out.append(
                {
                    "field": "body_pattern",
                    "value": value,
                    "body_part": part,
                    "source": "structured_species_data",
                }
            )
        remainder = raw
        for alias in color_aliases:
            remainder = remainder.replace(alias, "")
        remainder = DEFAULT_COLOR_FILLER_RE.sub("", remainder)
        if remainder:
            continue
        for fact in active_facts(parsed, include_uncertain=False):
            if fact.get("observation_status") != "present" or fact.get("field") != "color":
                continue
            color = str(fact.get("value") or "")
            value = f"part_color:{default_part}:{color}"
            key = (default_part, value)
            if key in seen:
                continue
            seen.add(key)
            out.append(
                {
                    "field": "body_pattern",
                    "value": value,
                    "body_part": default_part,
                    "source": "structured_species_data",
                }
            )
    return out


def _spoken_profile_facts(bird):
    """Translate descriptive field notes for free speech. Guided cards use the indexed fields."""
    for color in bird.get("dominant_colors") or []:
        yield {"field":"color", "value":color, "source":"structured_species_data"}
    traits = bird.get("特征") or {}
    ecology = traits.get("生态特征") or {}
    for key, fields in (("生境", {"habitat"}), ("觅食层", {"position"}), ("典型行为", {"action", "position"})):
        text = ecology.get(key)
        if isinstance(text, str):
            for field, value, _ in _field_mark_atoms(text):
                if field in fields:
                    yield {"field":field, "value":value, "source":"structured_species_data"}
    marks = traits.get("识别要点") or []
    for mark in marks if isinstance(marks, list) else ():
        if isinstance(mark, str):
            for field, value, part in _field_mark_atoms(mark):
                if field not in {"habitat", "position"}:
                    yield {"field":field, "value":value, "source":"structured_species_data",
                           **({"body_part":part} if part else {})}


def has_guided_card(observation):
    fields = {f["field"] for f in observation["facts"] if f.get("rule_id", "").startswith("explicit_r1_")}
    return {"size", "color", "habitat", "position"} <= fields


def build_candidate_profiles(
    index: dict[str, Any],
    candidate_ids: Iterable[str | int],
    *,
    data_snapshot_version: str,
    occurrence_snapshot_version: str,
    include_spoken_marks: bool = True,
) -> dict[str, dict[str, Any]]:
    """Build candidate profiles from standardized indexes only.

    This function intentionally ignores every bird ``desc`` and ``summary``.
    """

    requested = {str(value) for value in candidate_ids}
    facts_by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen: dict[str, set[tuple[str, str]]] = defaultdict(set)
    ontology = load_ontology()
    pattern_meta = ontology.get("body_patterns") or {}

    for fact_field, index_field in INDEX_FIELD_MAP.items():
        inverted = index.get(index_field) or {}
        if not isinstance(inverted, dict):
            continue
        for value, raw_ids in inverted.items():
            for raw_id in raw_ids or []:
                candidate_id = str(raw_id)
                if candidate_id not in requested:
                    continue
                key = (fact_field, str(value))
                if key in seen[candidate_id]:
                    continue
                seen[candidate_id].add(key)
                fact: dict[str, Any] = {
                    "field": fact_field,
                    "value": str(value),
                    "source": "structured_index",
                }
                if fact_field == "body_pattern":
                    metadata = pattern_meta.get(str(value)) or {}
                    parts = metadata.get("parts") or []
                    if parts:
                        fact["body_part"] = str(parts[0])
                facts_by_id[candidate_id].append(fact)
                if fact_field == "body_pattern":
                    for part in (metadata.get("parts") or []):
                        for color in (metadata.get("colors") or []):
                            semantic_value = f"part_color:{part}:{color}"
                            semantic_key = ("body_pattern", semantic_value)
                            if semantic_key in seen[candidate_id]:
                                continue
                            seen[candidate_id].add(semantic_key)
                            facts_by_id[candidate_id].append(
                                {
                                    "field": "body_pattern",
                                    "value": semantic_value,
                                    "body_part": str(part),
                                    "source": "structured_index",
                                }
                            )

    birds = index.get("birds") or {}
    requested_scientific_names = {
        str((birds.get(candidate_id) or {}).get("sciName") or "")
        for candidate_id in requested
        if str((birds.get(candidate_id) or {}).get("sciName") or "")
    }
    occurrence_by_scientific_name: dict[str, dict[str, set[Any]]] = defaultdict(
        lambda: {"countries": set(), "provinces": set(), "months": set()}
    )
    for sibling in birds.values():
        scientific_name = str(sibling.get("sciName") or "")
        if scientific_name not in requested_scientific_names:
            continue
        occurrence_by_scientific_name[scientific_name]["countries"].update(
            str(value) for value in sibling.get("countries") or [] if str(value)
        )
        occurrence_by_scientific_name[scientific_name]["provinces"].update(
            str(value) for value in sibling.get("provinces") or [] if str(value)
        )
        occurrence_by_scientific_name[scientific_name]["months"].update(_month_values(sibling))
    profiles: dict[str, dict[str, Any]] = {}
    for candidate_id in requested:
        bird = birds.get(candidate_id) or {}
        scientific_name = str(bird.get("sciName") or "")
        taxon_occurrence = occurrence_by_scientific_name.get(scientific_name) if scientific_name else None
        structured_facts = _structured_part_color_facts(bird)
        structured_facts.extend({"field":"taxon_group", "value":group, "source":"structured_index"}
                                for group in member_groups(bird))
        if include_spoken_marks:
            structured_facts.extend(_spoken_profile_facts(bird))
        for fact in structured_facts:
            key = (str(fact["field"]), str(fact["value"]))
            if key in seen[candidate_id]:
                continue
            seen[candidate_id].add(key)
            facts_by_id[candidate_id].append(fact)
        profiles[candidate_id] = {
            "schema_version": CANDIDATE_SCHEMA_VERSION,
            "ontology_version": ontology_version(),
            "candidate_id": candidate_id,
            "scientific_name": str(bird.get("sciName") or ""),
            "common_name": str(bird.get("nameZh") or ""),
            "facts": sorted(
                facts_by_id.get(candidate_id, []),
                key=lambda fact: (fact["field"], fact["value"], fact.get("body_part", "")),
            ),
            "occurrence": {
                "countries": sorted((taxon_occurrence or {}).get("countries") or []),
                "provinces": sorted((taxon_occurrence or {}).get("provinces") or []),
                "months": sorted((taxon_occurrence or {}).get("months") or []),
            },
            "data_snapshot_version": data_snapshot_version,
            "occurrence_snapshot_version": occurrence_snapshot_version,
        }
    return profiles


def _fact_key(fact: dict[str, Any]) -> tuple[str, str, str]:
    field = str(fact.get("field") or "")
    value = str(fact.get("value") or "")
    if field == "habitat":
        value = MAJOR_ENVIRONMENT_ALIASES.get(value, value)
    return (
        field,
        value,
        str(fact.get("body_part") or ""),
    )


def _profile_lookup(profile: dict[str, Any]) -> tuple[set[tuple[str, str, str]], dict[str, set[str]]]:
    exact: set[tuple[str, str, str]] = set()
    by_field: dict[str, set[str]] = defaultdict(set)
    for fact in profile.get("facts") or []:
        key = _fact_key(fact)
        exact.add(key)
        by_field[key[0]].add(key[1])
    return exact, by_field


def _profile_part_colors(profile: dict[str, Any]) -> dict[str, set[str]]:
    by_part: dict[str, set[str]] = defaultdict(set)
    for fact in profile.get("facts") or []:
        value = str(fact.get("value") or "")
        part = str(fact.get("body_part") or "")
        if value.startswith("part_color:") and part:
            by_part[part].add(value.rsplit(":", 1)[-1])
    return by_part


def _size_relation(observed: str, candidates: set[str]) -> str:
    if observed not in SIZE_ORDER or not candidates:
        return "unknown"
    observed_index = SIZE_ORDER.index(observed)
    distances = [abs(observed_index - SIZE_ORDER.index(value)) for value in candidates if value in SIZE_ORDER]
    if not distances:
        return "unknown"
    distance = min(distances)
    if distance == 0:
        return "exact"
    if distance == 1:
        return "adjacent"
    return "different"


def _r1_prior(
    item: dict[str, Any],
    *,
    score_key: str | None,
    max_score: float,
    pool_size: int,
) -> float:
    if score_key:
        value = item.get(score_key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and max_score > 0:
            return max(0.0, min(1.0, float(value) / max_score))
    rank = item.get("rank") or item.get("r1_rank") or item.get("engine_rank")
    if isinstance(rank, (int, float)) and rank > 0 and pool_size > 0:
        return max(0.0, min(1.0, 1.0 - (float(rank) - 1.0) / pool_size))
    return 0.0


def _score_candidate(
    observation: dict[str, Any],
    profile: dict[str, Any],
    length_cm=None,
) -> dict[str, Any]:
    exact, by_field = _profile_lookup(profile)
    part_colors = _profile_part_colors(profile)
    supports: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    unknown: list[dict[str, Any]] = []
    evidence_score = 0.0
    evaluated = set()

    for fact in active_facts(observation, include_uncertain=True):
        field, value, part = _fact_key(fact)
        status = str(fact.get("observation_status"))
        signature = (field, value, part, status)
        if signature in evaluated:
            continue
        evaluated.add(signature)
        weight = FIELD_WEIGHTS.get(field, 0.5)
        exact_hit = (field, value, part) in exact or (
            not part and any(key_field == field and key_value == value for key_field, key_value, _ in exact)
        )
        trace = {
            "fact_id": fact.get("fact_id"),
            "field": field,
            "value": value,
            "body_part": part or None,
            "observation_status": status,
            "weight": weight,
        }

        if status == "uncertain":
            if exact_hit:
                contribution = round(weight * 0.25, 4)
                evidence_score += contribution
                supports.append({**trace, "contribution": contribution, "reason": "uncertain_match"})
            else:
                unknown.append({**trace, "reason": "uncertain_or_unverified"})
            continue
        if status == "present":
            if exact_hit:
                evidence_score += weight
                supports.append({**trace, "contribution": weight, "reason": "exact_structured_match"})
                continue
            if field == "size":
                relation = _size_relation(value, by_field.get(field, set()))
                if relation == "adjacent":
                    support = 0.35
                    if approximate_size(fact):
                        support = max(adjacent_spoken_size_weight(value, size, length_cm)
                                      for size in by_field[field] if size in SIZE_ORDER
                                      and abs(SIZE_ORDER.index(size) - SIZE_ORDER.index(value)) == 1)
                    contribution = round(weight * support, 4)
                    evidence_score += contribution
                    supports.append({**trace, "contribution": contribution, "reason": "adjacent_size"})
                elif relation == "different":
                    penalty = round(weight * 0.35, 4)
                    evidence_score -= penalty
                    conflicts.append({**trace, "contribution": -penalty, "reason": "soft_size_conflict"})
                else:
                    unknown.append({**trace, "reason": "candidate_value_unknown"})
                continue
            if field == "body_pattern" and value.startswith("part_color:") and part:
                observed_color = value.rsplit(":", 1)[-1]
                if part_colors.get(part) and observed_color not in part_colors[part]:
                    # These open, non-exhaustive palettes can contain different
                    # patches, morphs and sexes. A different recorded colour is
                    # only weak counterevidence; explicit negative observations
                    # retain their full penalty below.
                    penalty = round(weight * 0.1, 4)
                    evidence_score -= penalty
                    conflicts.append(
                        {
                            **trace,
                            "contribution": -penalty,
                            "reason": "structured_part_color_conflict",
                            "candidate_colors": sorted(part_colors[part]),
                        }
                    )
                else:
                    unknown.append({**trace, "reason": "candidate_value_unknown"})
                continue
            if field in SOFT_CLOSED_FIELDS and by_field.get(field):
                penalty = round(weight * 0.25, 4)
                evidence_score -= penalty
                conflicts.append({**trace, "contribution": -penalty, "reason": "soft_closed_field_conflict"})
            else:
                unknown.append({**trace, "reason": "candidate_value_unknown"})
            continue
        if status == "absent":
            if exact_hit:
                penalty = round(weight * 0.75, 4)
                evidence_score -= penalty
                conflicts.append({**trace, "contribution": -penalty, "reason": "explicit_absence_conflict"})
            else:
                unknown.append({**trace, "reason": "absence_not_verifiable"})

    context = observation.get("context") or {}
    occurrence = profile.get("occurrence") or {}
    occurrence_score = 0.0
    province = str(context.get("province") or "")
    country = str(context.get("country") or "")
    month = context.get("month")
    if province and province in set(occurrence.get("provinces") or []):
        occurrence_score += 0.1
    if country and country in set(occurrence.get("countries") or []):
        occurrence_score += 0.1
    if isinstance(month, int) and month in set(occurrence.get("months") or []):
        occurrence_score += 0.05

    return {
        "evidence_score": round(evidence_score, 4),
        "occurrence_score": round(occurrence_score, 4),
        "supports": supports,
        "conflicts": conflicts,
        "unknown": unknown,
    }


def match_candidates(
    observation: dict[str, Any],
    r1_candidates: list[dict[str, Any]],
    profiles: dict[str, dict[str, Any]],
    *,
    prior_weight: float = 0.25,
) -> dict[str, Any]:
    """Return pure-R1.5 and bounded-prior rankings for one fixed R1 pool."""

    started = time.perf_counter()
    observation_errors = validate_observation_fact_set(observation)
    if observation_errors:
        raise ValueError(f"invalid observation fact set: {observation_errors[:8]}")
    if not 0.0 <= prior_weight <= 1.0:
        raise ValueError("prior_weight must be between 0 and 1")

    pool_ids = [_candidate_id(item) for item in r1_candidates]
    if len(pool_ids) != len(set(pool_ids)):
        raise ValueError("R1 candidate ids must be unique")
    missing_profiles = [candidate_id for candidate_id in pool_ids if candidate_id not in profiles]
    if missing_profiles:
        raise ValueError(f"candidate profiles missing: {missing_profiles[:8]}")

    score_key = next(
        (
            key
            for key in ("final_score", "engine_score", "score", "confidence")
            if all(
                isinstance(item.get(key), (int, float)) and not isinstance(item.get(key), bool)
                for item in r1_candidates
            )
        ),
        None,
    )
    numeric_scores = [
        float(item[score_key])
        for item in r1_candidates
        if score_key and isinstance(item.get(score_key), (int, float)) and not isinstance(item.get(score_key), bool)
    ]
    max_score = max(numeric_scores, default=0.0)
    # Put the two components on compatible scales. One colour or habitat hit
    # must not overwhelm the entire [0,1] R1 score on a long description.
    observed_weights = {(*_fact_key(f),f["observation_status"]):FIELD_WEIGHTS.get(f["field"],0.5)
                        for f in active_facts(observation, include_uncertain=True)}
    evidence_scale = max(1.0, sum(observed_weights.values()))
    # With a fully guided card R1 and R1.5 already score the same four selected
    # dimensions. Preserve its bounded tie-break to avoid counting the card
    # twice. Free speech benefits from the independent recall score.
    guided = has_guided_card(observation)
    scored: list[dict[str, Any]] = []
    for input_order, item in enumerate(r1_candidates):
        candidate_id = _candidate_id(item)
        profile = profiles[candidate_id]
        profile_errors = validate_candidate_profile(profile)
        if profile_errors:
            raise ValueError(f"invalid candidate profile {candidate_id}: {profile_errors[:8]}")
        trace = _score_candidate(observation, profile, item.get("body_length_cm"))
        prior = _r1_prior(
            item,
            score_key=score_key,
            max_score=max_score,
            pool_size=len(r1_candidates),
        )
        pure_score = trace["evidence_score"] + trace["occurrence_score"]
        combined_score = (1 - prior_weight) * pure_score / evidence_scale + prior_weight * prior
        if guided:
            combined_score = (pure_score + prior_weight * prior) / (evidence_scale + prior_weight)
        scored.append(
            {
                "candidate_id": candidate_id,
                "scientific_name": profile.get("scientific_name", ""),
                "common_name": profile.get("common_name", ""),
                "pure_score": round(pure_score, 4),
                "combined_score": round(combined_score, 4),
                "bounded_r1_prior": round(prior, 4),
                "supports": trace["supports"],
                "conflicts": trace["conflicts"],
                "unknown": trace["unknown"],
                "input_order": input_order,
            }
        )

    pure = sorted(scored, key=lambda item: (-item["pure_score"], item["input_order"], item["candidate_id"]))
    combined = sorted(
        scored,
        key=lambda item: (-item["combined_score"], item["input_order"], item["candidate_id"]),
    )
    pure_rank = {item["candidate_id"]: index for index, item in enumerate(pure, start=1)}
    combined_rank = {item["candidate_id"]: index for index, item in enumerate(combined, start=1)}
    for item in scored:
        item["pure_rank"] = pure_rank[item["candidate_id"]]
        item["combined_rank"] = combined_rank[item["candidate_id"]]

    output_ids = {item["candidate_id"] for item in scored}
    if output_ids != set(pool_ids):
        raise AssertionError("R1.5 candidate set changed")
    return {
        "matcher_version": MATCHER_VERSION,
        "schema_version": observation["schema_version"],
        "rules_version": observation["rules_version"],
        "ontology_version": observation["ontology_version"],
        "data_snapshot_versions": sorted({profiles[candidate_id]["data_snapshot_version"] for candidate_id in pool_ids}),
        "occurrence_snapshot_versions": sorted(
            {profiles[candidate_id]["occurrence_snapshot_version"] for candidate_id in pool_ids}
        ),
        "prior_weight": prior_weight,
        "input_candidate_ids": pool_ids,
        "pure_r15_candidate_ids": [item["candidate_id"] for item in pure],
        "combined_candidate_ids": [item["candidate_id"] for item in combined],
        "candidates": sorted(scored, key=lambda item: item["input_order"]),
        "candidate_set_unchanged": output_ids == set(pool_ids),
        "model_call_count": 0,
        "latency_ms": round((time.perf_counter() - started) * 1000, 4),
    }


__all__ = ["build_candidate_profiles", "match_candidates"]

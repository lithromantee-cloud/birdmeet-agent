"""One-call deterministic R1 + R1.5 engineering pipeline.

R1 and R1.5 remain separate in traces and benchmarks, but share one local
execution boundary. No model is called and no species prose is matched.
"""

from __future__ import annotations

import re
import time
import math
from collections import Counter
from . import catalog
from typing import Any

try:
    from .infer import infer, _region_commonness
    from .r15_contract import merge_explicit_r1_facts, project_r1_recall_inputs
    from .r15_matcher import build_candidate_profiles, has_guided_card, match_candidates
    from .r15_parser import parse_observation
except ImportError:
    from infer import infer, _region_commonness
    from r15_contract import merge_explicit_r1_facts, project_r1_recall_inputs
    from r15_matcher import build_candidate_profiles, has_guided_card, match_candidates
    from r15_parser import parse_observation


PIPELINE_VERSION = "r1_r15_pipeline_v10_recall60"
INTERNAL_POOL = 60


def _positive_month(inputs, snapshot):
    province, month = inputs.get("province"), inputs.get("season")
    if not province or not month:
        return ()
    data = catalog.SPOKEN
    if not snapshot or snapshot != data.get("china_snapshot"):
        return ()
    return frozenset(data["positive_months"].get(f"{province}:{month}", ()))


# An explicit comparison supplies a taxonomic neighbourhood, never an answer.
# Require an exact species name. Reject guesses about size and negated comparisons.
_SIMILAR = re.compile(r"(?:类似于|类似|长得像|很像|有点像|像)([一-鿿㐀-䶿]{2,16}?)(?=的鸟|[，。！？、,;；!?]|$)")


def _relatives(observation, index):
    if observation["parse_warnings"] or has_guided_card(observation):
        return set()
    text = observation["input_text"]
    matches = list(_SIMILAR.finditer(text))
    if len(matches) != 1:
        return set()
    m = matches[0]
    if re.search(r"不|没|并非|排除|大小|体型|个头|体长", re.split(r"[，。；,;]", text[:m.start()])[-1][-6:]):
        return set()
    reference = m[1]
    birds = index["birds"]
    genera = {b["sciName"].split()[0] for b in birds.values()
              if b["nameZh"] == reference and len((b.get("sciName") or "").split()) >= 2}
    if len(genera) != 1:
        return set()
    prefix = genera.pop() + " "
    return {bid for bid,b in birds.items() if (b.get("sciName") or "").startswith(prefix)
            and b["nameZh"] != reference and not any(ch in b["nameZh"] for ch in "（(")}



def _spoken_hits(observation, inputs, snapshot):
    if observation["parse_warnings"] or has_guided_card(observation) or inputs.get("subregion"):
        return {}
    data = catalog.SPOKEN
    china = bool(inputs.get("province") and snapshot) and snapshot == data.get("china_snapshot")
    if not china and (inputs.get("country") or inputs.get("province") or data.get("snapshot") != snapshot):
        return {}
    keys = {f["field"] + ":" + f["value"] for f in observation["facts"]
            if f["observation_status"] == "present" and not f.get("rule_id", "").startswith("explicit_r1_")}
    # A specific mark narrows the pool more than a widespread one.
    # Cap the benefit of sparse coverage and count duplicate observations once.
    hits = Counter()
    for key in sorted(keys):
        ids = data["postings"].get(key, ())
        if ids:
            weight = 1.0 + min(1.0, math.log1p(INTERNAL_POOL / len(ids)))
            for bid in ids:
                if not china or bid in data["china_codes"]:
                    hits[bid] += weight
    return hits


def _context_pool(index, inputs, limit):
    """Occurrence is a recall prior only. It never becomes an observation or identification."""
    region, month = inputs.get("province"), str(inputs.get("season") or "")
    country = inputs.get("country")
    if not (region or month or country):
        return []
    eligible = []
    for key, bird in index["birds"].items():
        if not bird.get("sciName") or "（" in bird["nameZh"] or "(" in bird["nameZh"]:
            continue
        if country and country not in ("中国", "CN", "China") and country not in bird.get("countries", []):
            continue
        prior = _region_commonness(bird, region or "", country=country or "", subregion=inputs.get("subregion", ""))
        counts = bird.get("gbif_monthly") or {}
        frequency = (bird.get("dongniao_monthly_freq") or {}).get(region, [])
        local_month = frequency[int(month)-1] if month.isdigit() and 1 <= int(month) <= len(frequency) else 0
        monthly = float(local_month or counts.get(month) or 0)
        if region and not prior.get("score") or month and not region and monthly <= 0:
            continue
        eligible.append((prior.get("score") or 0, monthly, key, bird, prior))
    eligible.sort(key=lambda row: (-row[0], -row[1], row[2]))
    return [dict(bid=key, nameZh=bird["nameZh"], nameEn=bird.get("nameEn"), sciName=bird["sciName"],
                 familyZh=bird.get("familyZh"), score=score, region_prior=prior, slot="occurrence")
            for score, _, key, bird, prior in eligible[:limit]]


def _r1_candidates(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for rank, result in enumerate(results, start=1):
        candidate_id = result.get("bid") or result.get("matched_bid")
        if candidate_id in (None, ""):
            raise ValueError("R1 debug result is missing bid/matched_bid")
        candidates.append(
            {
                "candidate_id": str(candidate_id),
                "engine_rank": rank,
                "final_score": float(result.get("score") or 0.0),
                "confidence": float(result.get("confidence") or 0.0),
            }
        )
    return candidates


def run_r1_r15_pipeline(
    observation_text: str,
    *,
    explicit_structured_clues: dict[str, Any] | None = None,
    context: dict[str, Any] | None,
    index: dict[str, Any],
    contrast: dict[str, Any],
    data_snapshot_version: str,
    occurrence_snapshot_version: str,
    top_n: int = 20,
    prior_weight: float = 0.25,
) -> dict[str, Any]:
    """Run fact parsing, projected R1 broad recall and bounded R1.5 reranking once.

    R1 provenance distinguishes explicit controls, quoted observation facts and occurrence priors.
    """

    started = time.perf_counter()
    versioned_context = dict(context or {})
    versioned_context["data_snapshot_version"] = data_snapshot_version
    versioned_context["occurrence_snapshot_version"] = occurrence_snapshot_version
    observation = parse_observation(observation_text, context=versioned_context)
    r1_inputs, r1_input_provenance = project_r1_recall_inputs(
        explicit_structured_clues, versioned_context, observation
    )
    explicit_inputs = {k: v for k, v in r1_inputs.items() if k not in r1_input_provenance["parsed_fields"]}
    if "multiple_observation_targets" in observation["parse_warnings"]:
        observation = dict(observation, facts=[])
    observation = merge_explicit_r1_facts(
        observation,
        explicit_inputs,
        explicit_structured_clues=explicit_structured_clues,
    )
    # The gateway trims visible results after reranking. Never grow the internal pool.
    broad_limit = INTERNAL_POOL
    hits = _spoken_hits(observation, r1_inputs, data_snapshot_version)
    relatives = _relatives(observation, index)
    positive = _positive_month(r1_inputs, data_snapshot_version)
    r1_results = infer(r1_inputs, index, contrast, top_n=broad_limit, include_debug=True,
                       spoken_hits=hits, relatives=relatives, positive_month=positive)
    # Different colour morphs may resolve to the same canonical species.
    unique = {}
    for row in r1_results:
        unique.setdefault(row["bid"], row)
    r1_results = list(unique.values())
    fine_only = not any(k in r1_inputs for k in ("colors","local_colors","size","sighting_major","sighting_minor","taxon_group"))
    has_fine = any(f["observation_status"] == "present" and f["field"] not in ("color","size","habitat","position")
                   for f in observation["facts"])
    r1_input_provenance["recall_mode"] = "coarse"
    if relatives:
        r1_input_provenance["comparison_genus_count"] = len(relatives)
    if positive:
        r1_input_provenance["monthly_evidence_snapshot"] = catalog.SPOKEN["gbif_snapshot"]
    if hits:
        r1_input_provenance["recall_mode"] = "coarse_with_spoken_marks" if not fine_only else "spoken_marks"
    elif fine_only and relatives:
        r1_input_provenance["recall_mode"] = "comparison"
    elif fine_only and has_fine and not observation["parse_warnings"]:
        r1_results = _context_pool(index, r1_inputs, broad_limit)
        r1_input_provenance["recall_mode"] = "occurrence_for_fine_facts"
    elif fine_only:
        r1_results = []
    candidates = _r1_candidates(r1_results)
    for candidate in candidates:
        candidate["body_length_cm"] = index["birds"][candidate["candidate_id"]].get("bodyLen")
    if not candidates:
        return {
            "pipeline_version": PIPELINE_VERSION,
            "mode": "deterministic_engineering",
            "model_call_count": 0,
            "observation": observation,
            "r1": {
                "inputs": r1_inputs,
                "input_provenance": r1_input_provenance,
                "candidate_ids": [],
                "candidates": [],
            },
            "r15": None,
            "latency_ms": round((time.perf_counter() - started) * 1000, 4),
        }
    guided = has_guided_card(observation)
    r1_input_provenance["profile_source"] = "guided_index" if guided else "index_and_field_notes"
    profiles = build_candidate_profiles(
        index,
        [item["candidate_id"] for item in candidates],
        data_snapshot_version=data_snapshot_version,
        occurrence_snapshot_version=occurrence_snapshot_version,
        include_spoken_marks=not guided,
    )
    r15 = match_candidates(
        observation,
        candidates,
        profiles,
        prior_weight=prior_weight,
    )
    return {
        "pipeline_version": PIPELINE_VERSION,
        "mode": "deterministic_engineering",
        "model_call_count": 0,
        "observation": observation,
        "r1": {
            "inputs": r1_inputs,
            "input_provenance": r1_input_provenance,
            "candidate_ids": [item["candidate_id"] for item in candidates],
            "candidates": r1_results,
        },
        "r15": r15,
        "latency_ms": round((time.perf_counter() - started) * 1000, 4),
    }


__all__ = ["run_r1_r15_pipeline"]

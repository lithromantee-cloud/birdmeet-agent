"""Versioned contracts shared by deterministic BirdMeet R1.5 components.

This module deliberately contains no model calls and no species narrative access.
JSON Schema and ontology files in ``contracts/`` are the semantic source; this
Python module is the reference validator/adapter used by tests and serving code.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable


ENGINE_DIR = Path(__file__).resolve().parent
CONTRACT_DIR = ENGINE_DIR / "contracts"
ONTOLOGY_PATH = CONTRACT_DIR / "r15_ontology_v1.json"

OBSERVATION_SCHEMA_VERSION = "r15_structured_facts_v1"
CANDIDATE_SCHEMA_VERSION = "r15_candidate_profile_v1"
RULES_VERSION = "r15_rules_v5_spoken_marks"

OBSERVATION_STATUSES = {"present", "absent", "not_observed", "uncertain", "corrected"}


@lru_cache(maxsize=1)
def load_ontology() -> dict[str, Any]:
    with ONTOLOGY_PATH.open(encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict) or not value.get("ontology_version"):
        raise ValueError(f"invalid R1.5 ontology: {ONTOLOGY_PATH}")
    return value


def ontology_version() -> str:
    return str(load_ontology()["ontology_version"])


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_source_span(value: Any, *, input_text: str | None = None) -> list[str]:
    errors: list[str] = []
    if not isinstance(value, dict):
        return ["source_span_not_object"]
    if set(value) != {"text", "start", "end"}:
        errors.append("source_span_keys")
    text = value.get("text")
    start = value.get("start")
    end = value.get("end")
    if not isinstance(text, str):
        errors.append("source_span_text")
    if not _is_int(start) or start < 0:
        errors.append("source_span_start")
    if not _is_int(end) or end < 0:
        errors.append("source_span_end")
    if _is_int(start) and _is_int(end) and start > end:
        errors.append("source_span_order")
    if (
        input_text is not None
        and isinstance(text, str)
        and _is_int(start)
        and _is_int(end)
        and 0 <= start <= end <= len(input_text)
        and input_text[start:end] != text
    ):
        errors.append("source_span_text_mismatch")
    return errors


def validate_observation_fact_set(value: Any) -> list[str]:
    """Validate the strict runtime subset of ObservationFactSet v1.

    The repository intentionally does not require the optional ``jsonschema``
    package, so the formal JSON Schema is paired with this dependency-free gate.
    """

    if not isinstance(value, dict):
        return ["observation_not_object"]
    errors: list[str] = []
    required = {
        "schema_version",
        "rules_version",
        "ontology_version",
        "input_text",
        "context",
        "facts",
        "unmatched_spans",
        "parse_warnings",
        "latency_ms",
    }
    if set(value) != required:
        errors.append("observation_keys")
    if value.get("schema_version") != OBSERVATION_SCHEMA_VERSION:
        errors.append("observation_schema_version")
    if value.get("ontology_version") != ontology_version():
        errors.append("observation_ontology_version")
    if not isinstance(value.get("rules_version"), str) or not value.get("rules_version"):
        errors.append("observation_rules_version")
    input_text = value.get("input_text")
    if not isinstance(input_text, str):
        errors.append("observation_input_text")
        input_text = None
    context = value.get("context")
    if not isinstance(context, dict):
        errors.append("observation_context")
    else:
        allowed_context = {
            "country",
            "province",
            "subregion",
            "month",
            "data_snapshot_version",
            "occurrence_snapshot_version",
        }
        if set(context) - allowed_context:
            errors.append("observation_context_keys")
        month = context.get("month")
        if month is not None and (not _is_int(month) or not 1 <= month <= 12):
            errors.append("observation_month")
    facts = value.get("facts")
    if not isinstance(facts, list):
        errors.append("observation_facts")
    else:
        seen_ids: set[str] = set()
        for index, fact in enumerate(facts):
            prefix = f"fact_{index}"
            if not isinstance(fact, dict):
                errors.append(f"{prefix}_not_object")
                continue
            required_fact = {"fact_id", "field", "value", "observation_status", "source_span", "rule_id"}
            optional_fact = {"body_part", "supersedes_fact_id"}
            if not required_fact.issubset(fact) or set(fact) - required_fact - optional_fact:
                errors.append(f"{prefix}_keys")
            fact_id = fact.get("fact_id")
            if not isinstance(fact_id, str) or not fact_id or fact_id in seen_ids:
                errors.append(f"{prefix}_fact_id")
            else:
                seen_ids.add(fact_id)
            if fact.get("field") not in set(load_ontology().get("fields") or []):
                errors.append(f"{prefix}_field")
            if not isinstance(fact.get("value"), str) or not fact.get("value"):
                errors.append(f"{prefix}_value")
            if fact.get("observation_status") not in OBSERVATION_STATUSES:
                errors.append(f"{prefix}_status")
            if not isinstance(fact.get("rule_id"), str) or not fact.get("rule_id"):
                errors.append(f"{prefix}_rule_id")
            errors.extend(
                f"{prefix}_{error}" for error in validate_source_span(fact.get("source_span"), input_text=input_text)
            )
    unmatched = value.get("unmatched_spans")
    if not isinstance(unmatched, list):
        errors.append("observation_unmatched_spans")
    else:
        for index, span in enumerate(unmatched):
            errors.extend(
                f"unmatched_{index}_{error}"
                for error in validate_source_span(span, input_text=input_text)
            )
    if not isinstance(value.get("parse_warnings"), list) or not all(
        isinstance(item, str) for item in value.get("parse_warnings") or []
    ):
        errors.append("observation_parse_warnings")
    latency = value.get("latency_ms")
    if not isinstance(latency, (int, float)) or isinstance(latency, bool) or latency < 0:
        errors.append("observation_latency")
    return errors


def validate_candidate_profile(value: Any) -> list[str]:
    if not isinstance(value, dict):
        return ["candidate_not_object"]
    errors: list[str] = []
    required = {
        "schema_version",
        "ontology_version",
        "candidate_id",
        "scientific_name",
        "common_name",
        "facts",
        "occurrence",
        "data_snapshot_version",
        "occurrence_snapshot_version",
    }
    if set(value) != required:
        errors.append("candidate_keys")
    if value.get("schema_version") != CANDIDATE_SCHEMA_VERSION:
        errors.append("candidate_schema_version")
    if value.get("ontology_version") != ontology_version():
        errors.append("candidate_ontology_version")
    if not isinstance(value.get("candidate_id"), (str, int)) or isinstance(value.get("candidate_id"), bool):
        errors.append("candidate_id")
    if not isinstance(value.get("scientific_name"), str):
        errors.append("candidate_scientific_name")
    facts = value.get("facts")
    if not isinstance(facts, list):
        errors.append("candidate_facts")
    else:
        for index, fact in enumerate(facts):
            if not isinstance(fact, dict):
                errors.append(f"candidate_fact_{index}_not_object")
                continue
            required_fact = {"field", "value", "source"}
            optional_fact = {"body_part"}
            if not required_fact.issubset(fact) or set(fact) - required_fact - optional_fact:
                errors.append(f"candidate_fact_{index}_keys")
            if fact.get("field") not in set(load_ontology().get("fields") or []):
                errors.append(f"candidate_fact_{index}_field")
            if not isinstance(fact.get("value"), str) or not fact.get("value"):
                errors.append(f"candidate_fact_{index}_value")
            if fact.get("source") not in {"structured_index", "structured_species_data"}:
                errors.append(f"candidate_fact_{index}_source")
    occurrence = value.get("occurrence")
    if not isinstance(occurrence, dict) or set(occurrence) != {"countries", "provinces", "months"}:
        errors.append("candidate_occurrence")
    return errors


def active_facts(value: dict[str, Any], *, include_uncertain: bool = True) -> Iterable[dict[str, Any]]:
    allowed = {"present", "absent"}
    if include_uncertain:
        allowed.add("uncertain")
    for fact in value.get("facts") or []:
        if isinstance(fact, dict) and fact.get("observation_status") in allowed:
            yield fact


def fact_signature(fact: dict[str, Any]) -> str:
    return "|".join(
        str(fact.get(key) or "")
        for key in ("field", "value", "body_part", "observation_status")
    )


def to_legacy_structured(value: dict[str, Any]) -> dict[str, Any]:
    """Compatibility adapter for current array-shaped R1/R1.5 transports."""

    field_map = {
        "color": "colors",
        "feature": "features",
        "habitat": "sighting_major",
        "position": "sighting_minor",
    }
    scalar_fields = {"size", "bill_type", "tail_type"}
    out: dict[str, Any] = {}
    for fact in active_facts(value, include_uncertain=False):
        if fact.get("observation_status") != "present":
            continue
        source_field = str(fact["field"])
        target_field = field_map.get(source_field, source_field)
        if target_field in scalar_fields:
            out.setdefault(target_field, fact["value"])
            continue
        target = out.setdefault(target_field, [])
        if fact["value"] not in target:
            target.append(fact["value"])
    context = value.get("context") or {}
    for key in ("country", "province", "subregion"):
        if context.get(key):
            out[key] = context[key]
    if context.get("month"):
        out["season"] = context["month"]
    out["schema_version"] = value.get("schema_version")
    out["rules_version"] = value.get("rules_version")
    return out


R1_PROJECTION_VERSION = "r1_recall_projection_v3_local_colors"


def approximate_size(fact):
    # Spoken comparisons are estimates. Explicit card values remain exact.
    if fact.get("rule_id", "").startswith("explicit_"):
        return False
    text = (fact.get("source_span") or {}).get("text", "")
    return bool(re.search(r"差不多|那么大|这么大|一[圈些点]|略[大小]|稍[大小]|大小$|"
                          r"一样大|一般大|般大|大些|大点|中等|体型|个头|小小的|非常大|特别大", text)
                or re.fullmatch(r"[大中小]{1,2}型|[小大]鸟|[很较极][大小]", text))


# The client size guide uses these cutoffs in centimetres. For a rough spoken
# estimate, adjacent bins overlap continuously at their common boundary.
SIZE_CUTOFFS_CM = (0, 16, 25, 32, 43, 55, 80)


def adjacent_spoken_size_weight(observed, candidate_bin, length_cm):
    try:
        length = float(length_cm)
        candidate = int(candidate_bin) - 1
        wanted = int(observed) - 1
    except (TypeError, ValueError):
        return 0.75
    if not (0 <= candidate < len(SIZE_CUTOFFS_CM) and abs(wanted - candidate) == 1 and length > 0):
        return 0.75
    lower = SIZE_CUTOFFS_CM[candidate]
    # For the open upper bin use the width of the previous bin as the scale.
    upper = SIZE_CUTOFFS_CM[candidate + 1] if candidate + 1 < len(SIZE_CUTOFFS_CM) else 2 * lower - SIZE_CUTOFFS_CM[-2]
    boundary = upper if candidate < wanted else lower
    distance = min(1.0, abs(length - boundary) / (upper - lower))
    return 1.0 - 0.5 * distance

# Only coarse, positive, span-backed evidence may cross the recall boundary.
R1_RECALL_ALLOWED_FIELDS = {
    "size",
    "colors",
    "sighting_major",
    "sighting_minor",
    "country",
    "province",
    "subregion",
    "season",
}


def project_r1_recall_inputs(
    explicit_structured_clues: dict[str, Any] | None,
    context: dict[str, Any] | None,
    observation: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Versioned allowlist projection producing R1 recall inputs.

    Returns ``(r1_inputs, provenance)``. Clue fields outside the allowlist
    are excluded and recorded in provenance, never forwarded to R1.
    """

    out: dict[str, Any] = {}
    accepted: list[str] = []
    excluded: list[str] = []
    for key, value in (explicit_structured_clues or {}).items():
        if key in R1_RECALL_ALLOWED_FIELDS and value not in (None, "", []):
            # App guided answers are arrays; R1's closed size field is scalar.
            # Without this adaptation ['4'] silently bypasses every size score/filter.
            if key == "size":
                if isinstance(value, list):
                    if len(value) != 1:
                        raise ValueError("explicit_size_requires_one_value")
                    value = value[0]
                if str(value) not in {"1", "2", "3", "4", "5", "6", "7"}:
                    raise ValueError("explicit_size_invalid")
                value = str(value)
            out[key] = value
            accepted.append(key)
        else:
            excluded.append(key)
    parsed = {}
    field_map = {"color":"colors", "size":"size", "habitat":"sighting_major", "position":"sighting_minor",
                 "taxon_group":"taxon_group"}
    ledger = observation or {}
    warnings = ledger.get("parse_warnings", [])
    for fact in ledger.get("facts", []) if not warnings else []:
        field = field_map.get(fact["field"])
        if field in accepted or fact["observation_status"] != "present":
            continue
        span = fact["source_span"]
        if (validate_source_span(span, input_text=ledger["input_text"])
                or not (0 <= span["start"] < span["end"] <= len(ledger["input_text"]))):
            continue
        part = fact.get("body_part")
        if part and part != "whole_body" and "colors" not in accepted:
            palette = load_ontology()["colors"]
            pattern = fact["value"]
            local = []
            if fact["field"] == "body_pattern" and pattern.startswith("part_color:"+part+":"):
                local = [pattern.rsplit(":", 1)[-1]]
            elif fact["field"] == "body_pattern":
                possible = load_ontology()["body_patterns"].get(pattern, {}).get("colors", [])
                local = possible if len(possible) == 1 else [
                    c for c in possible if any(a in span["text"] for a in palette.get(c, []))]
            elif field == "colors":
                local = [pattern]
            for color in local:
                if color in palette:
                    parsed.setdefault("local_colors", []).append({"fact_id":fact["fact_id"],"value":color,
                        "source_value":pattern,"body_part":part,"source_span":span})
        if not field or field == "colors" and part not in (None, "whole_body"):
            continue
        parsed.setdefault(field, []).append({k: fact[k] for k in ("fact_id", "value", "source_span")})
    for field in list(parsed):
        values = list(dict.fromkeys(f["value"] for f in parsed[field]))
        if field in {"size","taxon_group"} and len(values) != 1:
            del parsed[field]
            continue
        out[field] = values[0] if field in {"size","taxon_group"} else values
    if "colors" in parsed and len(out["colors"]) > 1:
        # Speech order is not a user's ordered selection of dominant plumage.
        out["unordered_observed_colors"] = True
    if "local_colors" in parsed:
        out["local_color_parts"] = list(dict.fromkeys(
            (f["body_part"], f["value"]) for f in parsed["local_colors"]
        ))
    if "size" in parsed and all(approximate_size(f) for f in parsed["size"]):
        out["size_is_approximate"] = True
    ctx = context or {}
    context_fields: list[str] = []
    for key in ("country", "province", "subregion"):
        if ctx.get(key) and key not in out:
            out[key] = ctx[key]
            context_fields.append(key)
    if ctx.get("month") and "season" not in out:
        out["season"] = ctx["month"]
        context_fields.append("month")
    provenance = {
        "projection_version": R1_PROJECTION_VERSION,
        "explicit_fields": sorted(accepted),
        "context_fields": context_fields,
        "excluded_fields": sorted(excluded),
        "parsed_fields": parsed,
        "parsed_text_facts_forwarded": bool(parsed),
        "parse_warnings": list(warnings),
    }
    return out, provenance


def merge_explicit_r1_facts(
    observation: dict[str, Any],
    r1_inputs: dict[str, Any] | None,
    *,
    explicit_structured_clues: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Merge user-supplied coarse R1 facts into the R1.5 evidence ledger.

    R1 and R1.5 remain separate stages, but R1.5 must not forget facts the
    user already supplied to R1. Location and month stay in ``context``;
    observable coarse fields become ordinary positive facts with explicit
    provenance and an empty text span. When the caller also supplies the
    original structured clues, supported fine fields excluded from R1 recall
    are retained exclusively in the R1.5 ledger.

    Explicit facts are authoritative for the same semantic fact. A parsed
    present/absent/uncertain copy is replaced, rather than counted alongside
    the explicit positive fact. Size is the one closed coarse field: an
    explicit size replaces every prose-derived size value.
    """

    field_map = {
        "size": "size",
        "colors": "color",
        "sighting_major": "habitat",
        "sighting_minor": "position",
    }
    fine_field_map = {
        "body_pattern": "body_pattern",
        "features": "feature",
        "bill_type": "bill_type",
        "tail_type": "tail_type",
        "position": "position",
        "action": "action",
        "habitat": "habitat",
        "group": "group",
        "plumage": "plumage",
        "diurnal": "diurnal",
    }
    merged = dict(observation)
    merged_context = dict(observation.get("context") or {})
    for key in ("country", "province", "subregion"):
        if (r1_inputs or {}).get(key) not in (None, ""):
            merged_context[key] = (r1_inputs or {})[key]
    if (r1_inputs or {}).get("season") not in (None, ""):
        merged_context["month"] = (r1_inputs or {})["season"]
    merged["context"] = merged_context
    facts = [dict(fact) for fact in observation.get("facts") or []]

    explicit_facts: list[dict[str, str]] = []
    for source_field, fact_field in field_map.items():
        raw = (r1_inputs or {}).get(source_field)
        values = raw if isinstance(raw, list) else [raw]
        for value in values:
            if value not in (None, ""):
                explicit_facts.append(
                    {
                        "field": fact_field,
                        "value": str(value),
                        "rule_id": f"explicit_r1_{source_field}_v2_authoritative",
                    }
                )
    for source_field, fact_field in fine_field_map.items():
        raw = (explicit_structured_clues or {}).get(source_field)
        values = raw if isinstance(raw, list) else [raw]
        for value in values:
            if value in (None, ""):
                continue
            explicit_fact = {
                "field": fact_field,
                "value": str(value),
                "rule_id": f"explicit_r15_{source_field}_v1_authoritative",
            }
            if fact_field == "body_pattern":
                parts = str(value).split(":")
                if len(parts) == 3 and parts[0] == "part_color" and parts[1]:
                    explicit_fact["body_part"] = parts[1]
                else:
                    pattern = (load_ontology().get("body_patterns") or {}).get(str(value)) or {}
                    body_parts = pattern.get("parts") or []
                    if len(body_parts) == 1:
                        explicit_fact["body_part"] = str(body_parts[0])
            explicit_facts.append(explicit_fact)

    deduped_explicit: list[dict[str, str]] = []
    explicit_keys: set[tuple[str, str, str]] = set()
    for explicit_fact in explicit_facts:
        key = (
            explicit_fact["field"],
            explicit_fact["value"],
            explicit_fact.get("body_part", ""),
        )
        if key not in explicit_keys:
            explicit_keys.add(key)
            deduped_explicit.append(explicit_fact)

    # Size is a closed, explicitly selected R1 field. Keeping a conflicting
    # prose-derived size as another positive value rewards both alternatives.
    # The explicit selection therefore replaces parsed size facts.
    if (r1_inputs or {}).get("size") not in (None, ""):
        facts = [fact for fact in facts if fact.get("field") != "size"]
    # An explicit fact replaces every parsed status for the same semantic key.
    # This prevents one user-supplied fact from becoming both support and
    # conflict, and ensures the surviving trace identifies explicit provenance.
    facts = [
        fact
        for fact in facts
        if (
            str(fact.get("field") or ""),
            str(fact.get("value") or ""),
            str(fact.get("body_part") or ""),
        )
        not in explicit_keys
    ]
    for explicit_fact in deduped_explicit:
        fact = {
            "fact_id": "",
            "field": explicit_fact["field"],
            "value": explicit_fact["value"],
            "observation_status": "present",
            "source_span": {"text": "", "start": 0, "end": 0},
            "rule_id": explicit_fact["rule_id"],
        }
        if explicit_fact.get("body_part"):
            fact["body_part"] = explicit_fact["body_part"]
        facts.append(fact)
    remapped_ids: dict[str, str] = {}
    for index, fact in enumerate(facts, start=1):
        previous_id = str(fact.get("fact_id") or "")
        fact["fact_id"] = f"f{index:03d}"
        if previous_id:
            remapped_ids[previous_id] = fact["fact_id"]
    for fact in facts:
        superseded = str(fact.get("supersedes_fact_id") or "")
        if not superseded:
            continue
        if superseded in remapped_ids:
            fact["supersedes_fact_id"] = remapped_ids[superseded]
        else:
            fact.pop("supersedes_fact_id", None)
    merged["facts"] = facts
    return merged

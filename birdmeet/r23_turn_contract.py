#!/usr/bin/env python3
"""Contract and controller for one R2/R3 guided-identification turn."""

from __future__ import annotations

from typing import Any, Iterable


CONTRACT_VERSION = "r23_turn_decision_v1"
DECISIONS = {
    "direct_answer",
    "ask_followup",
    "clarify_conflict",
    "return_shortlist",
}
SUFFICIENCY_VALUES = {
    "strong",
    "sufficient",
    "ambiguous",
    "sparse",
    "conflicting",
}


def _candidate_id(item: dict[str, Any]) -> str:
    value = item.get("candidate_id")
    if value in (None, ""):
        raise ValueError("ranked candidate is missing candidate_id")
    return str(value)


def _unique_strings(values: Iterable[Any]) -> list[str]:
    return list(dict.fromkeys(str(value) for value in values if value not in (None, "")))


def pool_discriminator(candidates, fields, questions):
    """Prefer a two-sided observable difference within the visible shortlist."""
    best = None
    for field in fields:
        if field == "group":  # An individual's current group size is not a species discriminator.
            continue
        supported = [(c.candidate_id, set(c.profile.get(field) or [])) for c in candidates[:5]]
        for i, (left_id, left) in enumerate(supported):
            for right_id, right in supported[i+1:]:
                a, b = sorted(left - right), sorted(right - left)
                if not a or not b:
                    continue
                a = next((v for v in a if ":" not in v and len(v) < 20), None)
                b = next((v for v in b if ":" not in v and len(v) < 20), None)
                if not a or not b:
                    continue
                score = sum(bool(values) for _, values in supported) + (2 if left.isdisjoint(right) else 0)
                if best is None or score > best[0]:
                    best = (score, field, left_id, a, right_id, b)
    if best is None:
        return None
    _, field, left, a, right, b = best
    scale = {"1":"极小型","2":"雀形小鸟大小","3":"比麻雀略大","4":"中等大小","5":"较大","6":"大型","7":"特大型"}
    label = lambda value: scale.get(value, value) if field == "size" else value
    return {"field":field, "question":questions[field] + f"更接近“{label(a)}”还是“{label(b)}”？看不清也可以。",
            "witnesses":[{"candidate_id":left,"value":a},{"candidate_id":right,"value":b}]}


def build_turn_decision(
    *,
    compare_output: dict[str, Any],
    evidence_sufficiency: str,
    candidate_pool_ids: Iterable[str | int],
    known_fact_ids: Iterable[str],
    unresolved_fields: Iterable[str],
    data_snapshot_version: str,
    occurrence_snapshot_version: str,
    followup_question: str = "",
    followup_target_field: str = "",
    conflict_fact_ids: Iterable[str] = (),
) -> dict[str, Any]:
    """Convert current SLM evidence assessment into one product action.

    No fixed score or rank threshold is imposed. Direct output requires an
    explicit sufficient-evidence state, no unresolved follow-up request and no
    known fact conflict.
    """

    sufficiency = str(evidence_sufficiency or "")
    if sufficiency not in SUFFICIENCY_VALUES:
        raise ValueError(f"unsupported evidence_sufficiency: {sufficiency}")
    pool = _unique_strings(candidate_pool_ids)
    pool_set = set(pool)
    ranked = [
        _candidate_id(item)
        for item in compare_output.get("ranked_candidates") or []
        if isinstance(item, dict)
    ]
    if set(ranked) - pool_set:
        raise ValueError("ranked candidate is outside candidate_pool")
    fact_ids = _unique_strings(known_fact_ids)
    conflicts = _unique_strings(conflict_fact_ids)
    unresolved = set(_unique_strings(unresolved_fields))
    target = str(followup_target_field or "")
    needs_followup = bool(compare_output.get("needs_followup"))

    if conflicts or sufficiency == "conflicting":
        decision = {
            "decision": "clarify_conflict",
            "candidate_ids": ranked[:5],
            "question": followup_question or "你刚才提供的信息有冲突，能否确认哪一项更准确？",
            "target_field": target,
            "conflict_fact_ids": conflicts,
            "reason_codes": ["structured_fact_conflict"],
        }
    elif sufficiency in {"strong", "sufficient"} and not needs_followup and ranked:
        decision = {
            "decision": "direct_answer",
            "candidate_ids": ranked[:1],
            "question": "",
            "target_field": "",
            "conflict_fact_ids": [],
            "reason_codes": ["evidence_sufficient_after_merge"],
        }
    elif needs_followup and followup_question and target and target in unresolved:
        decision = {
            "decision": "ask_followup",
            "candidate_ids": ranked[:5],
            "question": followup_question,
            "target_field": target,
            "conflict_fact_ids": [],
            "reason_codes": ["observable_discriminator_available"],
        }
    else:
        decision = {
            "decision": "return_shortlist",
            "candidate_ids": ranked[:5] or pool[:5],
            "question": "",
            "target_field": "",
            "conflict_fact_ids": [],
            "reason_codes": ["no_safe_discriminative_followup"],
        }

    value = {
        "contract_version": CONTRACT_VERSION,
        **decision,
        "evidence_sufficiency": sufficiency,
        "evidence_fact_ids": fact_ids,
        "data_snapshot_version": str(data_snapshot_version),
        "occurrence_snapshot_version": str(occurrence_snapshot_version),
    }
    errors = validate_turn_decision(
        value,
        candidate_pool_ids=pool,
        known_fact_ids=fact_ids,
        unresolved_fields=unresolved,
    )
    if errors:
        raise ValueError(f"invalid turn decision: {errors}")
    return value


def validate_turn_decision(
    value: Any,
    *,
    candidate_pool_ids: Iterable[str | int],
    known_fact_ids: Iterable[str],
    unresolved_fields: Iterable[str],
) -> list[str]:
    if not isinstance(value, dict):
        return ["decision_not_object"]
    errors: list[str] = []
    required = {
        "contract_version",
        "decision",
        "evidence_sufficiency",
        "candidate_ids",
        "evidence_fact_ids",
        "question",
        "target_field",
        "conflict_fact_ids",
        "reason_codes",
        "data_snapshot_version",
        "occurrence_snapshot_version",
    }
    if set(value) != required:
        errors.append("decision_keys")
    if value.get("contract_version") != CONTRACT_VERSION:
        errors.append("contract_version")
    decision = value.get("decision")
    if decision not in DECISIONS:
        errors.append("decision_value")
    if value.get("evidence_sufficiency") not in SUFFICIENCY_VALUES:
        errors.append("evidence_sufficiency")
    candidate_ids = _unique_strings(value.get("candidate_ids") or [])
    if len(candidate_ids) != len(value.get("candidate_ids") or []):
        errors.append("candidate_ids_unique")
    if set(candidate_ids) - set(_unique_strings(candidate_pool_ids)):
        errors.append("candidate_outside_pool")
    evidence_fact_ids = _unique_strings(value.get("evidence_fact_ids") or [])
    if set(evidence_fact_ids) - set(_unique_strings(known_fact_ids)):
        errors.append("unknown_evidence_fact")
    question = value.get("question")
    target = value.get("target_field")
    conflicts = _unique_strings(value.get("conflict_fact_ids") or [])
    if set(conflicts) - set(_unique_strings(known_fact_ids)):
        errors.append("unknown_conflict_fact")
    reasons = value.get("reason_codes")
    if not isinstance(question, str) or not isinstance(target, str):
        errors.append("question_or_target_type")
    if not isinstance(reasons, list) or not reasons or not all(isinstance(item, str) and item for item in reasons):
        errors.append("reason_codes")
    if not value.get("data_snapshot_version") or not value.get("occurrence_snapshot_version"):
        errors.append("snapshot_versions")
    if decision == "direct_answer":
        if not candidate_ids or not evidence_fact_ids:
            errors.append("direct_answer_evidence")
        if question or target or conflicts:
            errors.append("direct_answer_shape")
        if value.get("evidence_sufficiency") not in {"strong", "sufficient"}:
            errors.append("premature_direct_answer")
    elif decision == "ask_followup":
        if not question or not target:
            errors.append("followup_shape")
        if target not in set(_unique_strings(unresolved_fields)):
            errors.append("followup_target_not_unresolved")
        if conflicts:
            errors.append("followup_with_conflict")
    elif decision == "clarify_conflict":
        if not question or len(conflicts) < 2:
            errors.append("clarify_conflict_shape")
    elif decision == "return_shortlist":
        if not candidate_ids or question or target:
            errors.append("shortlist_shape")
    return errors


__all__ = ["build_turn_decision", "validate_turn_decision"]

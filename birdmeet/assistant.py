"""Shared identification and inspiration tools."""
from types import SimpleNamespace

from . import catalog
from .r1_r15_pipeline import run_r1_r15_pipeline
from .r15_contract import load_ontology
from .r15_matcher import build_candidate_profiles
from .r23_turn_contract import build_turn_decision, pool_discriminator

QUESTIONS = {
    "size": "它大概有多大？", "color": "它的主要颜色是什么？",
    "body_pattern": "能看清局部斑纹或颜色吗？", "feature": "嘴、尾巴或头部有什么特征？",
    "plumage": "羽毛有什么纹路？", "bill_type": "嘴是什么形状？",
    "tail_type": "尾巴是什么形状？", "habitat": "周围是什么环境？",
    "position": "它停在哪里？", "action": "它当时在做什么？",
}


def identify(text, index, contrast, snapshot, context, *, counts=None):
    versions = dict(data_snapshot_version=snapshot, occurrence_snapshot_version=snapshot)
    result = run_r1_r15_pipeline(text, index=index, contrast=contrast, context=context, **versions)
    observation = result["observation"]
    facts = observation["facts"]
    spans = {f["fact_id"]: f["source_span"]["text"] for f in facts}
    if "multiple_observation_targets" in observation["parse_warnings"]:
        return [], "请先选一只鸟，单独描述它。"
    if not result["r15"]:
        return [], "暂无候选。能补充体型、主体颜色或周围环境吗？"

    ranked = sorted(result["r15"]["candidates"], key=lambda c: c["combined_rank"])[:5]
    ids = [c["candidate_id"] for c in ranked]
    profiles = build_candidate_profiles(index, ids, **versions)
    pool = []
    lines = []
    for c in ranked:
        key = c["candidate_id"]
        fields = {}
        for fact in profiles[key]["facts"]:
            fields.setdefault(fact["field"], []).append(fact["value"])
        pool.append(SimpleNamespace(candidate_id=key, profile=fields))
        line = f'{c["combined_rank"]}. {c["common_name"]}'
        for label, kind in (("支持", "supports"), ("冲突", "conflicts")):
            clues = dict.fromkeys(spans.get(t["fact_id"]) for t in c[kind])
            words = "、".join(filter(None, clues))
            if words:
                line += f"  {label}「{words}」"
        if counts is not None and counts.get(key):
            line += f"  · 附近同月 {counts[key]} 条记录"
        lines.append(line)
    seen = {f["field"] for f in facts if f["observation_status"] in ("present", "absent", "not_observed")}
    unresolved = [k for k in QUESTIONS if k not in seen]
    hint = pool_discriminator(pool, unresolved, QUESTIONS) or {}
    turn = build_turn_decision(
        compare_output={"ranked_candidates": ranked, "needs_followup": bool(hint)},
        evidence_sufficiency="ambiguous", candidate_pool_ids=ids, known_fact_ids=spans,
        unresolved_fields=unresolved, followup_question=hint.get("question", ""),
        followup_target_field=hint.get("field", ""), **versions,
    )
    return lines, turn["question"]


def references(text, directory):
    """Match only explicitly named topics in the configured folder."""
    if not directory:
        return []
    matches = []
    for path in sorted(directory.glob("*.md"), key=lambda p: -len(p.stem)):
        if path.is_symlink() or not path.is_file() or path.name.startswith("."):
            continue
        if path.stem in text:
            with path.open(encoding="utf-8") as file:
                matches.append({"source": path.name, "excerpt": file.read(1200)})
            if len(matches) == 3:
                break
    return matches


def inspiration(data, number=0):
    """Only ask about attributes actually entered in the user's catalog."""
    if data:
        index = data[0]
        labels = {"body_pattern": "局部标记", "feature": "外形", "color": "主色", "action": "动作"}
        pools = []
        for field in labels:
            groups = index.get(field, {})
            tags = sorted(k for k, ids in groups.items() if ids)
            if len(tags) > 1:
                pools.append((field, groups, tags))
        for offset in range(len(pools)):
            field, groups, tags = pools[(number + offset) % len(pools)]
            n = number // len(pools)
            for i in range(len(tags)):
                tag = tags[(n + i) % len(tags)]
                ids = groups[tag]
                key = ids[(n // len(tags)) % len(ids)]
                if key not in index["birds"]:
                    continue
                other = next((t for t in tags if key not in groups[t]), None)
                if other:
                    name = index["birds"][key]["nameZh"]
                    choices = sorted([tag, other])
                    return dict(question=f"你的名录给「{name}」标注了哪项特征？", choices=choices,
                                answer=choices.index(tag), source="我的名录 · " + labels[field],
                                why=f"名录中记录了「{tag}」。未标注的特征不能据此排除。")
    return {"question": "", "choices": [], "source": "需要个人名录",
            "why": "请提供至少两种不同的颜色、标记、外形或动作记录。"}

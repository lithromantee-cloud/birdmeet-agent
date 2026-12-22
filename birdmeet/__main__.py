"""Offline Chinese observation assistant."""
import argparse
import csv
from pathlib import Path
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


def identify(text, index, contrast, snapshot, context):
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


def main():
    parser = argparse.ArgumentParser(description="鸟遇 · 依据自己的名录筛选候选鸟种")
    parser.add_argument("--fields", action="store_true", help="列出 CSV 特征词")
    parser.add_argument("--data", type=Path, help="个人 CSV 文件或原版索引目录")
    parser.add_argument("--province", help="原版索引中的省份")
    parser.add_argument("--month", type=int, choices=range(1, 13), help="观察月份")
    parser.add_argument("text", nargs="?", help="单次描述，省略后进入连续对话")
    args = parser.parse_args()
    if args.fields:
        for name, vocab in catalog.FIELDS.items():
            print(name, " | ".join(load_ontology()[vocab]))
        return
    if not args.data:
        parser.error("请用 --data 指定自己的 CSV 或索引目录")
    if args.data.is_file() and (args.province or args.month):
        parser.error("月份与省份需要带分布信息的索引目录")
    context = {k: v for k, v in vars(args).items() if k in ("province", "month") and v}
    try:
        data = catalog.load(args.data)
        history = []
        if args.text is None:
            print("描述一只鸟，继续输入可补充线索。/new 换一只，/quit 退出。")
        while True:
            text = args.text if args.text is not None else input("观察 › ").strip()
            if text == "/quit" or not text:
                break
            if args.text is None and text == "/new":
                history.clear()
                continue
            history.append(text)
            lines, question = identify("，".join(history), *data, context)
            if lines:
                print("名录内候选（待核实）", *lines, sep="\n")
            if question:
                print(question)
            if args.text is not None:
                break
    except (EOFError, KeyboardInterrupt):
        print()
    except (OSError, ValueError, KeyError, TypeError, AttributeError, csv.Error) as exc:
        parser.error(f"请检查数据文件或输入：{exc}")


if __name__ == "__main__":
    main()

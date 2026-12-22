"""Offline Chinese observation assistant."""
import argparse
import csv
from pathlib import Path
from . import catalog
from .assistant import identify
from .r15_contract import load_ontology


def main():
    parser = argparse.ArgumentParser(description="鸟遇 · 依据自己的名录筛选候选鸟种")
    parser.add_argument("--fields", action="store_true", help="列出 CSV 特征词")
    parser.add_argument("--data", type=Path, help="个人 CSV 文件或原版索引目录")
    parser.add_argument("--province", help="原版索引中的省份")
    parser.add_argument("--month", type=int, choices=range(1, 13), help="观察月份")
    parser.add_argument("text", nargs="?", help="单次描述，省略后进入连续对话")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--web", action="store_true", help="启动本地网页")
    mode.add_argument("--mcp", action="store_true", help="启动 MCP 标准输入输出服务")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--library", type=Path, help="个人 Markdown 资料目录")
    parser.add_argument("--model", help="本地 Ollama 模型名称，仅网页使用")
    args = parser.parse_args()
    if args.fields:
        for name, vocab in catalog.FIELDS.items():
            print(name, " | ".join(load_ontology()[vocab]))
        return
    if args.web and not 0 <= args.port <= 65535:
        parser.error("端口超出范围")
    if args.model and (not args.web or "cloud" in args.model.lower()):
        parser.error("请在网页模式选择本机模型")
    if args.library and not args.library.is_dir():
        parser.error("资料目录不存在")
    if not args.data and not args.web:
        parser.error("请用 --data 指定自己的 CSV 或索引目录")
    if args.data and args.data.is_file() and (args.province or args.month):
        parser.error("月份与省份需要带分布信息的索引目录")
    context = {k: v for k, v in vars(args).items() if k in ("province", "month") and v}
    try:
        data = catalog.load(args.data) if args.data else None
        if args.web:
            from .web import serve
            return serve(args, data, context)
        if args.mcp:
            from .tools import run
            return run(data, context, args.library)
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

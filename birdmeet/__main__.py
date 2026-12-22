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
    parser.add_argument("--observations", type=Path, help="只读 SQLite 观察数据库")
    parser.add_argument("--geocode", action="store_true", help="允许手动查询 Open-Meteo 地名")
    parser.add_argument("--model-url", help="可选 HTTPS 聊天补全接口完整地址")
    parser.add_argument("--vision", type=Path, help="鸟遇 ONNX 模型包目录，仅本机推理")
    parser.add_argument("--crop", type=float, default=.875, help="中心裁切保留比例 0.3–1")
    from .regions import add_options, prepare
    add_options(parser)
    args = parser.parse_args()
    try:
        args.groups = prepare(args.vision, args.yolo, args.regions, args.country, args.subregion)
    except (ImportError, OSError, ValueError) as exc:
        parser.error(str(exc))
    if not .3 <= args.crop <= 1:
        parser.error("--crop 应在 0.3 到 1 之间")
    if args.vision:
        if not args.web:
            parser.error("--vision 需配合 --web 使用")
        try:
            from .vision import model
            import PIL
            model(args.vision)
        except (ImportError, ValueError, OSError) as exc:
            parser.error(f"检查模型目录与 requirements-photo.txt 依赖：{exc}")
    if args.observations and (not args.data or not args.observations.is_file()):
        parser.error("--observations 需要有效的数据库文件及 --data 名录")
    if (args.geocode or args.observations or args.model_url) and not args.web:
        parser.error("地图、观察数据库和模型接口仅用于 --web")
    if args.model_url:
        from urllib.parse import urlsplit
        endpoint = urlsplit(args.model_url)
        if not (args.model and endpoint.scheme == "https" and endpoint.hostname
                and not (endpoint.username or endpoint.password or endpoint.query or endpoint.fragment)):
            parser.error("请提供 --model 及不含凭据或查询参数的 HTTPS 模型接口")

    if args.fields:
        for name, vocab in catalog.FIELDS.items():
            print(name, " | ".join(load_ontology()[vocab]))
        return
    if args.web and not 0 <= args.port <= 65535:
        parser.error("端口超出范围")
    if args.model and (not args.web or (not args.model_url and "cloud" in args.model.lower())):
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

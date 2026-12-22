"""User-owned region membership for local photo ranking."""
import csv
import json
from collections import defaultdict
from pathlib import Path


def add_options(parser):
    parser.add_argument("--yolo", type=Path, help="自备 YOLO11n COCO ONNX 文件")
    parser.add_argument("--regions", type=Path, help="个人区域 CSV 或图集 JSON")
    parser.add_argument("--country", default="", help="区域表中的国家或一级区域")
    parser.add_argument("--subregion", default="", help="一级区域内的分区")


def entries(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        if path.suffix.lower() == ".csv":
            for row in csv.DictReader(stream):
                if None in row:
                    raise ValueError("区域 CSV 存在多余列")
                yield row["country"], row.get("subregion", ""), row["scientific_name"]
            return
        atlas = json.load(stream)
    names = atlas["species"]
    if not isinstance(names, list):
        raise ValueError("species 必须是学名数组")
    for continent in atlas["continents"]:
        for country in continent["countries"]:
            for sub in country["subs"]:
                for i in sub["sp"]:
                    if type(i) is not int or not 0 <= i < len(names):
                        raise ValueError("图集学名索引越界")
                    yield country["en"], sub["en"], names[i]


def load(path, labels):
    groups = defaultdict(set)
    try:
        for country, sub, name in entries(path):
            country, sub, name = country.strip(), sub.strip(), name.strip()
            if not country or not name or max(len(country), len(sub)) > 120:
                raise ValueError("请检查区域名称与学名")
            groups[country, ""].add(name)
            groups[country, sub].add(name)
    except (KeyError, AttributeError, TypeError, csv.Error) as exc:
        raise ValueError("请检查区域 CSV 列名或图集 JSON 结构") from exc
    if not groups:
        raise ValueError("区域文件为空")
    index = {name: i for i, name in enumerate(labels)}
    return {key: (sorted(index[n] for n in group if n in index), len(group))
            for key, group in sorted(groups.items())}


def select(groups, country, sub):
    if not country and not sub:
        return None
    if (country, sub) not in groups:
        raise ValueError("区域不存在，请核对 --regions、--country 和 --subregion")
    ids, total = groups[country, sub]
    if not ids:
        raise ValueError("此区域没有匹配模型的学名")
    return ids, dict(country=country, subregion=sub, matched=len(ids), total=total)


def prepare(folder, yolo, regions, country, sub):
    from .vision import model
    from .detection import detector
    if not folder and (regions or yolo):
        raise ValueError("选框和区域重排需要 --vision")
    groups = load(regions, model(folder)[1]) if regions else {}
    select(groups, country, sub)
    if yolo:
        detector(yolo)
    return groups

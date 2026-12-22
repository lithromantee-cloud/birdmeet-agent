"""Local CC0 crop selection. Print aggregate counts, never paths or EXIF."""
import argparse
import csv
import hashlib
from pathlib import Path
from PIL import Image, ImageOps

from .vision import logits, model


def evaluate(folder, manifest):
    engine, labels = model(folder)
    classes = {name: n for n, name in enumerate(labels)}
    splits = {"val": [], "test": []}
    seen = set()
    with manifest.open(encoding="utf-8-sig") as file:
        for row in csv.DictReader(file):
            if row["license"] != "CC0" or row["split"] not in splits:
                raise ValueError("只接受 CC0 和 val/test 分组")
            path = manifest.parent / row["path"]
            key = hashlib.sha256(path.read_bytes()).digest()
            if key in seen:
                raise ValueError("发现重复照片，请先核对分组")
            seen.add(key)
            splits[row["split"]].append((path, classes[row["scientific_name"]]))
    if not all(splits.values()):
        raise ValueError("验证和测试组均需有图片")

    def score(split, ratios):
        results = {r: [0, 0] for r in ratios}
        for path, target in splits[split]:
            with Image.open(path) as original:
                image = ImageOps.exif_transpose(original).convert("RGB")
            for ratio in results:
                top = (-logits(image, engine, ratio)).argsort()[:5]
                results[ratio][0] += int(target == top[0])
                results[ratio][1] += int(target in top)
        return results

    val = score("val", [.875, .70, .55])
    selected = max(val, key=val.get)
    test = score("test", [.875, selected])
    return {"validation_n": len(splits["val"]), "validation_top1_top5": val,
            "selected_crop": selected, "test_n": len(splits["test"]), "test_top1_top5": test}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    print(evaluate(args.model, args.manifest))

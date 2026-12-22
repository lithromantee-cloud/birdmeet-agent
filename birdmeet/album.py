"""Offline batch processing and non-destructive filing of reviewed photos."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile

from .vision import examine
from .regions import add_options, prepare, select


def file_part(value, default):
    return re.sub(r"[^\w ()-]", "_", value.strip())[:64] or default


def process(source, output, folder=None, review=None, order="species", crop=.875,
            yolo=None, regions=None, country="", subregion=""):
    source, output = source.resolve(), output.resolve()
    if not source.is_dir() or output == source or source in output.parents:
        raise ValueError("输出目录必须位于原照片目录外")
    if not .3 <= crop <= 1:
        raise ValueError("裁切比例应在 0.3 到 1 之间")
    approved = {}
    if review:
        manifest = json.loads(review.read_text(encoding="utf-8"))
        if manifest["version"] != 1:
            raise ValueError("清单版本不匹配")
        for item in manifest["photos"]:
            key = item["id"]
            values = {k: item.get(k, "") for k in ("confirmed", "place", "date")}
            if any(not isinstance(v,str) or len(v)>100 for v in values.values()):
                raise ValueError("清单字段无效")
            if key in approved and approved[key] != values:
                raise ValueError("相同照片存在冲突标注，请先核对清单")
            approved[key] = values
    if not folder and not review:
        raise ValueError("请指定 --vision 或 --review")
    from importlib.util import find_spec
    if not find_spec("PIL"):
        raise SystemExit("Install requirements-photo.txt first")
    if folder:
        from .vision import model
        model(folder)
    groups = prepare(folder, yolo, regions, country, subregion)
    region = select(groups, country, subregion)
    if regions and not region:
        raise ValueError("批处理请用 --country 指定区域")
    output.mkdir(parents=True, exist_ok=True)
    dest = Path(tempfile.mkdtemp(prefix="BirdMeet-", dir=output))
    results, failed = [], []
    def save():
        temp = dest / "review.tmp"
        temp.write_text(json.dumps(dict(version=1, photos=results, failed=failed),
                                   ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(dest / "review.json")
    save()
    for path in sorted(source.rglob("*")):
        if path.is_symlink() or not path.is_file() or path.suffix.lower() not in {".jpg",".jpeg",".png",".webp"}:
            continue
        rel = str(path.relative_to(source))
        try:
            if path.stat().st_size > 48 * 1024 * 1024:
                raise ValueError
            raw = path.read_bytes()
            key = hashlib.sha256(raw).hexdigest()
            data, _ = examine(raw, folder, ratio=crop, yolo=yolo, region=region)
            row = dict(id=key, file=rel, date=data["date"], candidates=data["candidates"],
                       detection=data["detection"], region=data["region"], worldwide=data["worldwide"],
                       crop=crop, confirmed="", place="")
            row.update(approved.get(key, {}))
            bird = file_part(row["confirmed"], "待核对")
            date = file_part(row["date"], "日期未知")
            group = {"species": (bird,date), "date": (date,bird),
                     "place": (file_part(row["place"],"地点未知"),bird)}[order]
            directory = dest.joinpath(*group)
            directory.mkdir(parents=True,exist_ok=True)
            target = directory / f"{len(results)+1}-{file_part(path.stem,'photo')}{path.suffix.lower()}"
            with target.open("xb") as f:
                f.write(raw)
            row["copy"] = str(target.relative_to(dest))
            results.append(row)
        except Exception as exc:
            failed.append({"file": rel, "reason": type(exc).__name__})
        save()
    return dest, len(results), len(failed)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--vision",type=Path,dest="folder")
    p.add_argument("--review",type=Path)
    p.add_argument("--order",choices=("date","species","place"),default="species")
    p.add_argument("--crop",type=float,default=.875)
    add_options(p)
    args=p.parse_args()
    try:
        dest, done, failed = process(**vars(args))
    except (ValueError, ImportError, OSError) as exc:
        p.error(str(exc))
    print(f"{dest.name}  已复制 {done}，失败 {failed}。详见新目录内 review.json。")
    raise SystemExit(1 if failed else 0)

"""One local catalog per CLI process. No discovery outside the supplied directory."""
import csv
import hashlib
import io
import json
from pathlib import Path

from .r15_contract import load_ontology

DATA_DIR: Path | None = None
SPOKEN = {}
FIELDS = {
    "size": "sizes", "color": "colors", "body_pattern": "body_patterns",
    "feature": "features", "action": "actions", "plumage": "plumage",
    "sighting_major": "habitats", "sighting_minor": "positions",
    "group": "groups", "diurnal": "diurnal",
}


def from_csv(raw):
    rows = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
    names = rows.fieldnames or []
    allowed = {"id", "nameZh", "sciName", "familyZh", *FIELDS}
    if not {"id", "nameZh"} <= set(names) or set(names) - allowed or len(set(names)) != len(names):
        raise ValueError("请检查 CSV 表头，至少需要 id,nameZh。支持列：" + ", ".join(sorted(allowed)))
    index = {"birds": {}, "size": {}}
    ontology = load_ontology()
    for row in rows:
        if None in row or None in row.values():
            raise ValueError(f"第 {rows.line_num} 行列数不符")
        key = row["id"].strip()
        bird = {k: row.get(k, "").strip() for k in ("nameZh", "sciName", "familyZh")}
        if not key or not bird["nameZh"] or key in index["birds"]:
            raise ValueError(f"第 {rows.line_num} 行缺少编号、鸟名或编号重复")
        index["birds"][key] = bird
        for field, vocab in FIELDS.items():
            for value in dict.fromkeys(v.strip() for v in row.get(field, "").split("|")):
                if not value:
                    continue
                if value not in ontology[vocab] or (field == "size" and "|" in row[field]):
                    raise ValueError(f"第 {rows.line_num} 行 {field} 无效，请用 --fields 查看可选值")
                index.setdefault(field, {}).setdefault(value, []).append(key)
    return index


def load(path):
    global DATA_DIR, SPOKEN
    from . import taxon_hint
    from .r15_matcher import INDEX_FIELD_MAP

    taxon_hint.registry.cache_clear()
    if path.is_dir():
        raw = (path / "bird_index.json").read_bytes()
        index = json.loads(raw)
        contrast_path = path / "contrast_index.json"
        contrast = json.loads(contrast_path.read_bytes()) if contrast_path.is_file() else {}
        DATA_DIR = path
        spoken = path / "spoken_postings.json"
        SPOKEN = json.loads(spoken.read_bytes()) if spoken.is_file() else {}
        SPOKEN["china_codes"] = frozenset(SPOKEN.get("china_codes", ()))
    else:
        raw = path.read_bytes()
        index, contrast = from_csv(raw), {}
        DATA_DIR = None
        postings = {f"{field}:{value}": ids
                    for field, column in INDEX_FIELD_MAP.items()
                    for value, ids in index.get(column, {}).items()}
        SPOKEN = {"snapshot": "sha256:" + hashlib.sha256(raw).hexdigest(), "postings": postings}
    if not isinstance(index, dict) or not isinstance(index.get("birds"), dict) or not index["birds"]:
        raise ValueError("名录为空或缺少 birds 对象")
    index.setdefault("size", {})
    return index, contrast, "sha256:" + hashlib.sha256(raw).hexdigest()

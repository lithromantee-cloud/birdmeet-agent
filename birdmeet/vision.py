"""BirdMeet DINOv2 CPU inference. Never sends pixel data to a remote service."""
import base64
import hashlib
import io
from pathlib import Path
from functools import lru_cache
from datetime import datetime

WEIGHTS = "2c6d35c53f8c0c2e0a290f43759f2dfd49485d3c48e1fe4010e246118367fa21"
LABELS = "6d01ad00d94a6330d1fc5b695c82151a5e87b7d0ec87f55d90ed1d9463c4d330"


@lru_cache(maxsize=1)
def model(folder):
    import onnxruntime as ort
    folder = Path(folder)
    labels = (folder / "labels.txt").read_bytes()
    path = folder / "birdmeet.onnx"
    if hashlib.sha256(labels).hexdigest() != LABELS or hashlib.sha256(path.read_bytes()).hexdigest() != WEIGHTS:
        raise ValueError("模型或标签与 BirdMeet 发布版不一致")
    config = ort.SessionOptions()
    config.intra_op_num_threads = 3
    engine = ort.InferenceSession(str(path), sess_options=config, providers=["CPUExecutionProvider"])
    return engine, labels.decode().splitlines()


def logits(image, engine, ratio=0.875):
    import numpy as np
    from PIL import Image
    w, h = image.size
    short = round(224 / ratio)
    width, height = (short, int(h*short/w)) if w <= h else (int(w*short/h), short)
    if max(width, height) > 16000:
        raise ValueError("请先裁剪过长的照片")
    resized = image.resize((width, height), Image.Resampling.BILINEAR)
    x, y = round((width-224)/2), round((height-224)/2)
    a = np.asarray(resized.crop((x, y, x+224, y+224)), dtype=np.float32) / 255
    a = (a - np.float32([.485,.456,.406])) / np.float32([.229,.224,.225])
    return engine.run(["logits"], {"image": a.transpose(2,0,1)[None]})[0][0]


def locate(exif):
    gps = exif.get_ifd(34853)
    if not gps or gps.get(1) not in ("N", "S") or gps.get(3) not in ("E", "W"):
        return None
    def degrees(parts, sign):
        d, m, s = map(float, parts)
        return (d + m/60 + s/3600) * (-1 if sign in ("S","W") else 1)
    return degrees(gps[2], gps[1]), degrees(gps[4], gps[3])


def rank(scores, labels, region):
    order = (-scores).argsort(kind="stable")
    worldwide = [labels[i] for i in order[:5]]
    if not region:
        return worldwide, worldwide
    ids = region[0]
    best = (-scores[ids]).argsort(kind="stable")[:5]
    return [labels[ids[i]] for i in best], worldwide


def examine(raw, folder=None, gps=False, ratio=0.875, yolo=None, region=None):
    from PIL import Image, ImageOps
    with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as original:
        if original.width * original.height > 80000000:
            raise ValueError("照片超过 8000 万像素")
        exif = original.getexif()
        date, point = "", None
        try:
            stamp = exif.get_ifd(34665).get(36867) or exif.get(36867)
            if stamp:
                date = datetime.strptime(stamp, "%Y:%m:%d %H:%M:%S").date().isoformat()
        except (ValueError, KeyError, TypeError, OSError):
            pass
        if gps:
            try:
                point = locate(exif)
            except (TypeError, KeyError, ValueError, ZeroDivisionError, OSError):
                pass
        image = ImageOps.exif_transpose(original).convert("RGB")
    candidates, worldwide = [], []
    detection = dict(mode="center" if folder else "manual")
    subject = image
    if yolo:
        from .detection import detect, detector
        if max(image.size) > 640:
            subject, detection = detect(image, detector(yolo))
        else:
            detection = dict(mode="small")
    if folder and subject is not None:
        engine, labels = model(folder)
        candidates, worldwide = rank(logits(subject, engine, ratio), labels, region)
    detection["size"] = image.size
    image.thumbnail((600, 450))
    thumb = io.BytesIO()
    image.save(thumb, "JPEG", quality=83)
    return dict(id=hashlib.sha256(raw).hexdigest(), date=date, candidates=candidates,
                detection=detection, region=region[1] if region else None, worldwide=worldwide,
                thumbnail=base64.b64encode(thumb.getvalue()).decode()), point

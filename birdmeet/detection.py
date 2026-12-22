"""Local COCO detection via user-supplied raw ONNX output."""
from functools import lru_cache


@lru_cache(maxsize=1)
def detector(path):
    import cv2
    import numpy as np
    import onnxruntime as ort
    options = ort.SessionOptions()
    options.intra_op_num_threads = 3
    try:
        session = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
        source, = session.get_inputs()
        output, = session.get_outputs()
        if (source.type != "tensor(float)" or len(source.shape) != 4 or source.shape[1] != 3
                or any(isinstance(n, int) and n != 640 for n in source.shape[2:])
                or len(output.shape) != 3 or session.run(None, {source.name: np.zeros((1, 3, 640, 640), np.float32)})[0].shape[:2] != (1, 84)):
            raise ValueError
    except Exception as exc:
        raise ValueError("需要 COCO 80 类原始检测 ONNX，输入 640 或动态尺寸，输出 [1,84,N]") from exc
    return session


def primary(predictions):
    """Stop class-aware NMS as soon as the first surviving bird is known."""
    import numpy as np
    rows = predictions[0].T
    classes = rows[:, 4:].argmax(axis=1)
    scores = rows[:, 4:].max(axis=1)
    order = np.flatnonzero(scores > .25)
    order = order[np.argsort(-scores[order], kind="stable")]
    center, half = rows[:, :2], rows[:, 2:4] / 2
    lo, hi = center - half, center + half
    area = rows[:, 2] * rows[:, 3]
    for _ in range(300):
        if not len(order):
            break
        i, order = order[0], order[1:]
        if classes[i] == 14:
            return np.r_[lo[i], hi[i]], float(scores[i])
        overlap = np.maximum(0, np.minimum(hi[i], hi[order]) - np.maximum(lo[i], lo[order])).prod(axis=1)
        order = order[(classes[order] != classes[i]) | (overlap <= .7 * (area[i] + area[order] - overlap))]


def detect(image, session):
    import cv2
    import numpy as np
    source = session.get_inputs()[0]
    w, h = image.size
    scale = 640 / max(w, h)
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
    stride = 640 if any(isinstance(n, int) for n in source.shape[2:]) else 32
    dx, dy = (-nw) % stride, (-nh) % stride
    canvas = np.full((nh + dy, nw + dx, 3), 114, dtype=np.uint8)
    canvas[dy//2:dy//2+nh, dx//2:dx//2+nw] = cv2.resize(np.asarray(image), (nw, nh))
    # Preserve the original service's PIL RGB passed through ndarray BGR convention.
    tensor = canvas[:, :, ::-1].transpose(2, 0, 1)[None].astype(np.float32) / 255
    best = primary(session.run(None, {source.name: tensor})[0])
    if best is None:
        return None, {"mode": "no_bird"}
    coords, confidence = best
    gain = min((nw + dx) / w, (nh + dy) / h)
    shift = [dx // 2, dy // 2]
    coords -= np.float32(shift * 2)
    box = crop_box(tuple(np.clip(coords / gain, 0, [w, h, w, h])), w, h)
    if box[2] <= box[0] or box[3] <= box[1]:
        return None, {"mode": "no_bird"}
    return crop_image(image, box), dict(mode="yolo", box=box, confidence=confidence)


def crop_box(
    bbox: tuple[float, float, float, float],
    image_width: int,
    image_height: int,
    padding: float = 0.15,
) -> tuple[int, int, int, int]:
    """Padded square crop box around a detection, clipped to the image."""
    x1, y1, x2, y2 = (int(value) for value in bbox)
    width, height = x2 - x1, y2 - y1
    center_x, center_y = (x1 + x2) // 2, (y1 + y2) // 2
    half = int(max(width, height) * (1 + padding)) // 2
    return (
        max(0, center_x - half),
        max(0, center_y - half),
        min(image_width, center_x + half),
        min(image_height, center_y + half),
    )


def crop_image(image, box):
    """Crop and, when the clipped box is not square, pad to black square."""
    from PIL import Image
    cropped = image.crop(tuple(box))
    crop_width, crop_height = cropped.size
    if crop_width != crop_height:
        side = max(crop_width, crop_height)
        square = Image.new("RGB", (side, side), (0, 0, 0))
        square.paste(cropped, ((side - crop_width) // 2, (side - crop_height) // 2))
        cropped = square
    return cropped

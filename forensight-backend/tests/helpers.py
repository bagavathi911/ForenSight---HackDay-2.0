"""Synthetic test images only. No real evidence is used."""
import io
import random

from PIL import Image, ImageDraw


def make_image(seed: int = 1, size=(256, 256)) -> Image.Image:
    rng = random.Random(seed)
    img = Image.new("RGB", size, tuple(rng.randint(0, 255) for _ in range(3)))
    draw = ImageDraw.Draw(img)
    for _ in range(8):
        x0, y0 = rng.randint(0, size[0] - 80), rng.randint(0, size[1] - 80)
        x1, y1 = x0 + rng.randint(40, size[0] // 2), y0 + rng.randint(40, size[1] // 2)
        color = tuple(rng.randint(0, 255) for _ in range(3))
        (draw.rectangle if rng.random() < 0.5 else draw.ellipse)([x0, y0, x1, y1], fill=color)
    return img


def to_bytes(img: Image.Image, fmt: str = "PNG", **kwargs) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format=fmt, **kwargs)
    return buf.getvalue()


def upload(client, files):
    """files: list of (filename, bytes)."""
    data = {"files": [(io.BytesIO(content), name) for name, content in files]}
    return client.post("/api/evidence/upload", data=data, content_type="multipart/form-data")

from __future__ import annotations

from io import BytesIO
import random

from PIL import Image


def create_sample_image(
    image_format: str = "PNG",
    *,
    size: tuple[int, int] = (16, 10),
    color: tuple[int, ...] = (220, 40, 30),
    mode: str = "RGB",
) -> bytes:
    image = Image.new(mode, size, color)
    output = BytesIO()
    image.save(output, format=image_format)
    return output.getvalue()


def create_transparent_png() -> bytes:
    image = Image.new("RGBA", (4, 4), (255, 0, 0, 0))
    for x in range(2):
        for y in range(4):
            image.putpixel((x, y), (255, 0, 0, 255))
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def create_noisy_jpeg() -> bytes:
    random_source = random.Random(42)
    pixels = random_source.randbytes(128 * 128 * 3)
    image = Image.frombytes("RGB", (128, 128), pixels)
    output = BytesIO()
    image.save(output, format="JPEG", quality=100)
    return output.getvalue()

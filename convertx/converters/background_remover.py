from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import PureWindowsPath
from threading import Lock
from typing import Callable

from PIL import Image, ImageOps

from convertx.converters.conversion_errors import ConversionError
from convertx.converters.image_converter import (
    MAX_IMAGE_PIXELS,
    load_validated_image,
)


SUPPORTED_BACKGROUND_MODELS = (
    "u2net",
    "u2netp",
    "isnet-general-use",
)
QUALITY_MODES = ("Standard", "High", "Maximum")


@dataclass(frozen=True, slots=True)
class BackgroundRemovalResult:
    original: Image.Image
    removed: Image.Image
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class ExportedBackgroundImage:
    filename: str
    mime_type: str
    content: bytes


_session_cache: dict[str, object] = {}
_session_lock = Lock()


def rembg_available() -> bool:
    try:
        import rembg  # noqa: F401
        import onnxruntime  # noqa: F401
        return True
    except ImportError:
        return False


def _get_session(model_name: str) -> object:
    if model_name not in SUPPORTED_BACKGROUND_MODELS:
        raise ConversionError("Choose a supported background-removal model.")
    with _session_lock:
        session = _session_cache.get(model_name)
        if session is not None:
            return session
        try:
            from rembg import new_session

            session = new_session(model_name)
        except Exception as error:
            raise ConversionError(
                "The AI model could not be loaded. Check the internet connection "
                "for the first model download, verify ONNX Runtime installation, "
                "and retry."
            ) from error
        _session_cache[model_name] = session
        return session


def remove_background(
    content: bytes,
    filename: str,
    *,
    model_name: str = "u2net",
    quality: str = "High",
    progress_callback: Callable[[float, str], None] | None = None,
) -> BackgroundRemovalResult:
    if not content:
        raise ConversionError("The image file is empty.")
    if quality not in QUALITY_MODES:
        raise ConversionError("Choose Standard, High, or Maximum quality.")

    original = load_validated_image(content, filename)
    original = ImageOps.exif_transpose(original).convert("RGBA")
    if original.width * original.height > MAX_IMAGE_PIXELS:
        raise ConversionError(
            f"Images must not exceed {MAX_IMAGE_PIXELS:,} pixels."
        )

    if progress_callback is not None:
        progress_callback(0.05, "Loading AI segmentation model")
    if not rembg_available():
        raise ConversionError(
            "The local AI dependencies are unavailable. Install rembg[cpu] "
            "and onnxruntime before using Background Remover."
        )

    try:
        from rembg import remove

        session = _get_session(model_name)
        if progress_callback is not None:
            progress_callback(0.15, "Analyzing subject and image edges")

        quality_options = {
            "Standard": {
                "alpha_matting": False,
                "post_process_mask": False,
            },
            "High": {
                "alpha_matting": True,
                "post_process_mask": True,
            },
            "Maximum": {
                "alpha_matting": True,
                "post_process_mask": True,
                "alpha_matting_foreground_threshold": 245,
                "alpha_matting_background_threshold": 10,
                "alpha_matting_erode_size": 8,
            },
        }[quality]

        removed = remove(
            original,
            session=session,
            only_mask=False,
            **quality_options,
        )
        if isinstance(removed, bytes):
            removed = Image.open(BytesIO(removed))
        if not isinstance(removed, Image.Image):
            raise ConversionError("The AI model did not produce an image.")
        removed = removed.convert("RGBA")
        removed = ImageOps.fit(
            removed,
            (original.width, original.height),
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.5),
        )
    except ConversionError:
        raise
    except Exception as error:
        raise ConversionError(
            "Background removal failed because the AI model could not process "
            "this image or download its model files."
        ) from error

    if progress_callback is not None:
        progress_callback(1.0, "Background removed")
    return BackgroundRemovalResult(
        original=original,
        removed=removed,
        width=removed.width,
        height=removed.height,
    )


def validate_hex_color(background_color: str) -> tuple[int, int, int, int]:
    value = background_color.strip()
    if len(value) != 7 or not value.startswith("#"):
        raise ConversionError("Choose a solid background in #RRGGBB format.")
    try:
        return (
            int(value[1:3], 16),
            int(value[3:5], 16),
            int(value[5:7], 16),
            255,
        )
    except ValueError as error:
        raise ConversionError(
            "Choose a solid background in #RRGGBB format."
        ) from error


def apply_background(
    removed: Image.Image,
    background_type: str,
    *,
    solid_color: str = "#FFFFFF",
    background_image_content: bytes | None = None,
    background_image_filename: str = "background.png",
) -> Image.Image:
    if background_type == "Transparent":
        return removed.convert("RGBA")

    if background_type == "Custom solid":
        rgb = validate_hex_color(solid_color)
        background = Image.new("RGBA", removed.size, rgb)
        background.alpha_composite(removed)
        return background.convert("RGB")

    if background_type in ("White", "Black"):
        rgb = (255, 255, 255, 255) if background_type == "White" else (0, 0, 0, 255)
        background = Image.new("RGBA", removed.size, rgb)
        background.alpha_composite(removed)
        return background.convert("RGB")

    if background_type == "Custom background image":
        if not background_image_content:
            raise ConversionError("Upload a custom replacement background image.")
        try:
            custom = load_validated_image(
                background_image_content,
                background_image_filename,
            ).convert("RGBA")
        except ConversionError:
            raise
        except Exception as error:
            raise ConversionError(
                "The custom background image is corrupted or unsupported."
            ) from error
        custom = ImageOps.fit(
            custom,
            removed.size,
            method=Image.Resampling.LANCZOS,
        )
        custom.alpha_composite(removed)
        return custom.convert("RGB")

    raise ConversionError("Choose a supported background type.")


def export_background_image(
    image: Image.Image,
    *,
    filename: str,
    output_format: str,
    quality: int = 95,
) -> ExportedBackgroundImage:
    stem = PureWindowsPath(filename.replace("/", "\\")).stem
    stem = "".join(
        character if character.isalnum() or character in "._-" else "_"
        for character in stem
    ).strip("._-") or "background_removed"
    output = BytesIO()

    if output_format == "PNG":
        export = image.convert("RGBA")
        export.save(output, format="PNG", optimize=True)
        extension = "png"
        mime_type = "image/png"
    elif output_format == "JPG":
        export = image.convert("RGBA")
        if "A" in export.getbands():
            background = Image.new("RGBA", export.size, (255, 255, 255, 255))
            background.alpha_composite(export)
            export = background.convert("RGB")
        export.save(
            output,
            format="JPEG",
            quality=max(10, min(100, quality)),
            optimize=True,
            progressive=True,
        )
        extension = "jpg"
        mime_type = "image/jpeg"
    elif output_format == "WEBP":
        export = image.convert("RGBA")
        export.save(
            output,
            format="WEBP",
            quality=max(10, min(100, quality)),
            method=6,
        )
        extension = "webp"
        mime_type = "image/webp"
    else:
        raise ConversionError("Choose PNG, JPG, or WEBP as the output format.")

    content = output.getvalue()
    if not content:
        raise ConversionError("The processed image could not be encoded.")
    return ExportedBackgroundImage(
        filename=f"{stem}.{extension}",
        mime_type=mime_type,
        content=content,
    )

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import PureWindowsPath
import warnings

from PIL import Image, ImageOps, UnidentifiedImageError

from convertx.converters.conversion_errors import ConversionError

MAX_IMAGE_PIXELS = 40_000_000
IMAGE_FORMATS_BY_EXTENSION = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
    ".webp": "WEBP",
    ".bmp": "BMP",
    ".tif": "TIFF",
    ".tiff": "TIFF",
}
IMAGE_EXTENSIONS = frozenset(IMAGE_FORMATS_BY_EXTENSION)
IMAGE_FORMAT_DETAILS = {
    "JPEG": ("jpg", "image/jpeg"),
    "PNG": ("png", "image/png"),
    "WEBP": ("webp", "image/webp"),
    "BMP": ("bmp", "image/bmp"),
    "TIFF": ("tiff", "image/tiff"),
}
OUTPUT_FORMATS_BY_EXTENSION = {
    ".jpg": (("PNG (.png)", "PNG"), ("WEBP (.webp)", "WEBP")),
    ".jpeg": (("PNG (.png)", "PNG"), ("WEBP (.webp)", "WEBP")),
    ".png": (("JPG (.jpg)", "JPEG"), ("WEBP (.webp)", "WEBP")),
    ".webp": (("JPG (.jpg)", "JPEG"), ("PNG (.png)", "PNG")),
    ".bmp": (("PNG (.png)", "PNG"),),
    ".tif": (("PNG (.png)", "PNG"), ("JPG (.jpg)", "JPEG")),
    ".tiff": (("PNG (.png)", "PNG"), ("JPG (.jpg)", "JPEG")),
}
LOSSY_FORMATS = frozenset({"JPEG", "WEBP"})


@dataclass(frozen=True, slots=True)
class ImageSummary:
    format: str
    width: int
    height: int
    mode: str
    has_transparency: bool
    frame_count: int
    preview: bytes


@dataclass(frozen=True, slots=True)
class ImageConversion:
    content: bytes
    format: str
    extension: str
    media_type: str
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class ImageCompression:
    conversion: ImageConversion
    input_size: int
    output_size: int
    reduction_percent: float

    @property
    def reduced(self) -> bool:
        return self.output_size < self.input_size


@dataclass(frozen=True, slots=True)
class ImageConversionOptions:
    quality: int = 95
    background_color: str = "#FFFFFF"
    width: int | None = None
    height: int | None = None
    percentage: int | None = None
    maintain_aspect_ratio: bool = True
    pdf_page_size: str = "A4"
    pdf_orientation: str = "Portrait"


def _extension(filename: str) -> str:
    return PureWindowsPath(filename.replace("/", "\\")).suffix.lower()


def load_validated_image(content: bytes, filename: str) -> Image.Image:
    if not content:
        raise ConversionError("The image file is empty.")

    extension = _extension(filename)
    expected_format = IMAGE_FORMATS_BY_EXTENSION.get(extension)
    if expected_format is None:
        raise ConversionError(f"Unsupported image extension: {extension or 'unknown'}.")

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(content)) as opened:
                if opened.format != expected_format:
                    raise ConversionError(
                        f"The file contents do not match the {extension} extension."
                    )
                width, height = opened.size
                if width < 1 or height < 1 or width * height > MAX_IMAGE_PIXELS:
                    raise ConversionError(
                        f"Images must not exceed {MAX_IMAGE_PIXELS:,} pixels."
                    )
                frame_count = getattr(opened, "n_frames", 1)
                opened.seek(0)
                opened.load()
                image = ImageOps.exif_transpose(opened).copy()
                image.info["convertx_format"] = expected_format
                image.info["convertx_frame_count"] = frame_count
                return image
    except ConversionError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        raise ConversionError(
            "This image exceeds the safe pixel limit and cannot be processed."
        ) from error
    except (OSError, SyntaxError, UnidentifiedImageError, ValueError) as error:
        raise ConversionError(
            "This image is corrupted or uses an unsupported encoding."
        ) from error


def _image_details(
    image: Image.Image,
) -> tuple[str, int, int, str, int]:
    image_format = str(image.info.pop("convertx_format", ""))
    frame_count = int(image.info.pop("convertx_frame_count", 1))
    return image_format, image.width, image.height, image.mode, frame_count


def _validate_background_color(background_color: str) -> tuple[int, int, int]:
    value = background_color.strip()
    if len(value) != 7 or not value.startswith("#"):
        raise ConversionError("Choose a background colour in #RRGGBB format.")
    try:
        return tuple(
            int(value[index : index + 2], 16) for index in (1, 3, 5)
        )
    except ValueError as error:
        raise ConversionError(
            "Choose a background colour in #RRGGBB format."
        ) from error


def image_on_rgb_background(
    image: Image.Image,
    background_color: str,
) -> Image.Image:
    if image.mode in ("RGBA", "LA") or "transparency" in image.info:
        background = Image.new("RGB", image.size, _validate_background_color(background_color))
        rgba = image.convert("RGBA")
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return image.convert("RGB")


def _encode_image(
    image: Image.Image,
    output_format: str,
    *,
    quality: int,
    background_color: str,
) -> ImageConversion:
    normalized_format = output_format.upper()
    Image.init()
    if normalized_format not in Image.SAVE:
        raise ConversionError(
            f"The installed Pillow engine cannot write {normalized_format} images."
        )
    if normalized_format in LOSSY_FORMATS and not 10 <= quality <= 100:
        raise ConversionError("Image quality must be between 10 and 100.")

    output_image = (
        image_on_rgb_background(image, background_color)
        if normalized_format == "JPEG"
        else image
    )
    options: dict[str, int | bool] = {}
    if normalized_format == "JPEG":
        options = {"quality": quality, "optimize": True, "progressive": True}
    elif normalized_format == "WEBP":
        options = {"quality": quality, "method": 6}
    elif normalized_format == "PNG":
        options = {"optimize": True}

    output = BytesIO()
    try:
        output_image.save(output, format=normalized_format, **options)
    except (OSError, ValueError) as error:
        raise ConversionError(
            f"Pillow could not encode this image as {normalized_format}."
        ) from error

    converted = output.getvalue()
    if not converted:
        raise ConversionError("The image conversion produced an empty file.")
    extension, media_type = IMAGE_FORMAT_DETAILS[normalized_format]
    return ImageConversion(
        content=converted,
        format=normalized_format,
        extension=extension,
        media_type=media_type,
        width=image.width,
        height=image.height,
    )


def supported_image_output_formats(extension: str) -> tuple[str, ...]:
    normalized_extension = extension.lower()
    Image.init()
    available_formats = set(Image.SAVE)
    formats = tuple(
        label
        for label, image_format in OUTPUT_FORMATS_BY_EXTENSION.get(
            normalized_extension, ()
        )
        if image_format in available_formats
    )
    source_format = IMAGE_FORMATS_BY_EXTENSION.get(normalized_extension)
    if source_format is None:
        return ()

    operations: list[str] = ["PDF (.pdf)"]
    if source_format in {"JPEG", "PNG", "WEBP"} and source_format in available_formats:
        operations.append("Compress image")
    if source_format in available_formats:
        operations.append("Resize image")
    return (*formats, *operations)


def inspect_image(content: bytes, filename: str) -> ImageSummary:
    image = load_validated_image(content, filename)
    image_format, width, height, mode, frame_count = _image_details(image)
    has_transparency = mode in ("RGBA", "LA") or "transparency" in image.info
    thumbnail = image.copy()
    thumbnail.thumbnail((512, 512), Image.Resampling.LANCZOS)
    preview = BytesIO()
    thumbnail.save(preview, format="PNG", optimize=True)
    return ImageSummary(
        format=image_format,
        width=width,
        height=height,
        mode=mode,
        has_transparency=has_transparency,
        frame_count=frame_count,
        preview=preview.getvalue(),
    )


def convert_image(
    content: bytes,
    filename: str,
    output_format: str,
    *,
    quality: int = 95,
    background_color: str = "#FFFFFF",
) -> ImageConversion:
    image = load_validated_image(content, filename)
    return _encode_image(
        image,
        output_format,
        quality=quality,
        background_color=background_color,
    )


def compress_image(
    content: bytes,
    filename: str,
    *,
    quality: int = 75,
    background_color: str = "#FFFFFF",
) -> ImageCompression:
    image = load_validated_image(content, filename)
    extension = _extension(filename)
    image_format = IMAGE_FORMATS_BY_EXTENSION[extension]
    conversion = _encode_image(
        image,
        image_format,
        quality=quality,
        background_color=background_color,
    )
    input_size = len(content)
    output_size = len(conversion.content)
    reduction_percent = (
        (input_size - output_size) / input_size * 100 if input_size else 0.0
    )
    return ImageCompression(
        conversion=conversion,
        input_size=input_size,
        output_size=output_size,
        reduction_percent=reduction_percent,
    )


def resize_image(
    content: bytes,
    filename: str,
    *,
    width: int | None = None,
    height: int | None = None,
    percentage: int | None = None,
    maintain_aspect_ratio: bool = True,
    quality: int = 95,
    background_color: str = "#FFFFFF",
) -> ImageConversion:
    image = load_validated_image(content, filename)
    if percentage is not None:
        if width is not None or height is not None or not 1 <= percentage <= 500:
            raise ConversionError(
                "Choose a resize percentage from 1 to 500 without custom dimensions."
            )
        target_width = max(1, round(image.width * percentage / 100))
        target_height = max(1, round(image.height * percentage / 100))
    else:
        if width is None or height is None or width < 1 or height < 1:
            raise ConversionError("Custom image width and height must both be positive.")
        target_width, target_height = width, height

    if target_width * target_height > MAX_IMAGE_PIXELS:
        raise ConversionError(
            f"Resized images must not exceed {MAX_IMAGE_PIXELS:,} pixels."
        )

    resampling = Image.Resampling.LANCZOS
    if maintain_aspect_ratio and percentage is None:
        image.thumbnail((target_width, target_height), resampling)
    else:
        image = image.resize((target_width, target_height), resampling)

    extension = _extension(filename)
    output_format = IMAGE_FORMATS_BY_EXTENSION[extension]
    return _encode_image(
        image,
        output_format,
        quality=quality,
        background_color=background_color,
    )

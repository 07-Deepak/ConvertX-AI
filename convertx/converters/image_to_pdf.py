from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from io import BytesIO
import math
import re

from reportlab.lib.pagesizes import A4, LETTER, landscape, portrait
from reportlab.lib import colors
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.units import cm
from PIL import Image, ImageOps

from convertx.converters.conversion_errors import ConversionError
from convertx.converters.image_converter import load_validated_image
from convertx.converters.pdf_converter import ProgressCallback, report_progress

IMAGE_PDF_PAGE_SIZES = {
    "A4": A4,
    "Letter": LETTER,
    "Legal": (612, 1008),
}
IMAGE_PDF_ORIENTATIONS = ("Portrait", "Landscape", "Automatic")
IMAGE_PDF_FITTING = (
    "Fit to Page",
    "Fill Page",
    "Maintain Aspect Ratio",
    "Center Image",
    "Stretch to Page",
)
IMAGE_PDF_MARGINS = ("No Margins", "Small Margins", "Normal Margins", "Custom Margins")
IMAGE_PDF_QUALITY = ("High Quality", "Balanced", "Small File Size")


@dataclass(frozen=True, slots=True)
class ImageToPDFOptions:
    page_size: str = "A4"
    orientation: str = "Portrait"
    fitting: str = "Fit to Page"
    margins: str = "Normal Margins"
    custom_margins_cm: float = 1.0
    background_color: str = "#FFFFFF"
    quality: str = "High Quality"
    custom_page_width_cm: float = 21.0
    custom_page_height_cm: float = 29.7
    max_dimension: int | None = None
    title: str = ""
    author: str = ""
    page_numbering: bool = False
    watermark: str = ""
    password: str = ""


def _hex_rgb(background_color: str) -> tuple[float, float, float]:
    value = background_color.strip()
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", value):
        raise ConversionError("Choose a background colour in #RRGGBB format.")
    return tuple(int(value[index:index + 2], 16) / 255 for index in (1, 3, 5))


def _margin_points(options: ImageToPDFOptions) -> float:
    if options.margins == "No Margins":
        return 0.0
    if options.margins == "Small Margins":
        return 12.0
    if options.margins == "Normal Margins":
        return 36.0
    if options.margins == "Custom Margins":
        if options.custom_margins_cm < 0:
            raise ConversionError("Custom margins cannot be negative.")
        return options.custom_margins_cm * cm
    raise ConversionError("Choose a supported margin preset.")


def _quality_settings(options: ImageToPDFOptions) -> tuple[int, int]:
    if options.quality == "High Quality":
        return 95, 6000
    if options.quality == "Balanced":
        return 82, 4000
    if options.quality == "Small File Size":
        return 65, 2400
    raise ConversionError("Choose a supported PDF image quality.")


def _base_page_size(options: ImageToPDFOptions) -> tuple[float, float]:
    if options.page_size == "Custom":
        if options.custom_page_width_cm <= 0 or options.custom_page_height_cm <= 0:
            raise ConversionError("Custom page dimensions must be greater than zero.")
        return (
            options.custom_page_width_cm * cm,
            options.custom_page_height_cm * cm,
        )
    size = IMAGE_PDF_PAGE_SIZES.get(options.page_size)
    if size is None:
        raise ConversionError(
            "Choose A4, Letter, Legal, Original Image Size, or Custom page size."
        )
    return size


def _page_dimensions(
    page_size: str,
    orientation: str,
    image: Image.Image | None = None,
    options: ImageToPDFOptions | None = None,
) -> tuple[float, float]:
    if page_size == "Original Image Size":
        if image is None:
            raise ConversionError("The original page size requires an image.")
        width = max(1.0, image.width * 72.0 / 96.0)
        height = max(1.0, image.height * 72.0 / 96.0)
        size = (width, height)
        if orientation == "Landscape" and width < height:
            return size[1], size[0]
        if orientation == "Portrait" and width > height:
            return size[1], size[0]
        return size

    if options is None:
        options = ImageToPDFOptions(
            page_size=page_size,
            orientation=orientation,
        )
    width, height = _base_page_size(options)

    if orientation == "Automatic":
        if image is not None and image.width >= image.height:
            return landscape((width, height))
        return portrait((width, height))
    if orientation == "Landscape":
        if height > width:
            return landscape((width, height))
        return width, height
    if orientation == "Portrait":
        if width > height:
            return portrait((width, height))
        return width, height
    raise ConversionError("Choose Portrait, Landscape, or Automatic page orientation.")

def _prepare_image(
    image: Image.Image,
    options: ImageToPDFOptions,
) -> Image.Image:
    quality, default_max_dimension = _quality_settings(options)
    del quality
    max_dimension = options.max_dimension or default_max_dimension
    if max_dimension > 0:
        scale = min(1.0, max_dimension / max(image.width, image.height))
        if scale < 1.0:
            size = (
                max(1, round(image.width * scale)),
                max(1, round(image.height * scale)),
            )
            image = image.resize(size, Image.Resampling.LANCZOS)

    if "A" not in image.getbands():
        return image.convert("RGB")
    return image.convert("RGBA")


def _draw_fitted_image(
    document: Canvas,
    image: Image.Image,
    page_width: float,
    page_height: float,
    margin: float,
    fitting: str,
    background_color: str,
) -> None:
    rgb = _hex_rgb(background_color)
    document.setFillColor(colors.Color(*rgb))
    document.rect(0, 0, page_width, page_height, fill=1, stroke=0)

    printable_width = max(1.0, page_width - margin * 2)
    printable_height = max(1.0, page_height - margin * 2)
    image_width, image_height = image.size
    image_ratio = image_width / image_height
    area_ratio = printable_width / printable_height

    if fitting == "Fill Page":
        if image_ratio > area_ratio:
            crop_height = image_height
            crop_width = round(image_height * area_ratio)
        else:
            crop_width = image_width
            crop_height = round(image_width / area_ratio)
        left = (image_width - crop_width) / 2
        top = (image_height - crop_height) / 2
        image = image.crop(
            (
                round(left),
                round(top),
                round(left + crop_width),
                round(top + crop_height),
            )
        )
        rendered_width = printable_width
        rendered_height = printable_height
    elif fitting == "Stretch to Page":
        rendered_width = printable_width
        rendered_height = printable_height
    else:
        scale = min(
            printable_width / image_width,
            printable_height / image_height,
        )
        if fitting == "Maintain Aspect Ratio" or fitting == "Fit to Page" or fitting == "Center Image":
            rendered_width = image_width * scale
            rendered_height = image_height * scale
        else:
            raise ConversionError("Choose a supported image fitting mode.")

    left = (page_width - rendered_width) / 2
    bottom = (page_height - rendered_height) / 2
    document.drawImage(
        ImageReader(image),
        left,
        bottom,
        width=rendered_width,
        height=rendered_height,
        preserveAspectRatio=False,
        mask="auto",
    )


def convert_images_to_pdf(
    images: Sequence[tuple[str, bytes]],
    *,
    page_size: str = "A4",
    orientation: str = "Portrait",
    background_color: str = "#FFFFFF",
    progress_callback: ProgressCallback = None,
    options: ImageToPDFOptions | None = None,
) -> bytes:
    if not images:
        raise ConversionError("Upload at least one image to create a PDF.")

    resolved = options or ImageToPDFOptions(
        page_size=page_size,
        orientation=orientation,
        background_color=background_color,
    )
    if resolved.fitting not in IMAGE_PDF_FITTING:
        raise ConversionError("Choose a supported image fitting mode.")

    margin = _margin_points(resolved)
    _hex_rgb(resolved.background_color)
    quality, _ = _quality_settings(resolved)
    del quality

    output = BytesIO()
    first_page_size = None
    document = None

    try:
        for page_number, (filename, content) in enumerate(images, start=1):
            source = load_validated_image(content, filename)
            prepared = _prepare_image(source, resolved)
            page_width, page_height = _page_dimensions(
                resolved.page_size,
                resolved.orientation,
                prepared,
                resolved,
            )
            if document is None:
                first_page_size = (page_width, page_height)
                document = Canvas(
                    output,
                    pagesize=first_page_size,
                    pageCompression=1,
                    encrypt=resolved.password or None,
                )
                if resolved.title:
                    document.setTitle(resolved.title[:255])
                elif filename:
                    document.setTitle(f"ConvertX PDF - {filename}")
                if resolved.author:
                    document.setAuthor(resolved.author[:255])
            else:
                document.setPageSize((page_width, page_height))

            _draw_fitted_image(
                document,
                prepared,
                page_width,
                page_height,
                margin,
                resolved.fitting,
                resolved.background_color,
            )

            if resolved.watermark:
                document.saveState()
                document.setFillColor(colors.Color(0.5, 0.5, 0.5, alpha=0.25))
                document.setFont("Helvetica-Bold", 28)
                document.translate(page_width / 2, page_height / 2)
                document.rotate(45)
                document.drawCentredString(0, 0, resolved.watermark[:100])
                document.restoreState()

            if resolved.page_numbering:
                document.saveState()
                document.setFillColor(colors.Color(0.25, 0.25, 0.25))
                document.setFont("Helvetica", 9)
                document.drawRightString(
                    page_width - max(margin, 18),
                    max(margin, 18),
                    str(page_number),
                )
                document.restoreState()

            document.showPage()
            report_progress(
                progress_callback,
                page_number / len(images),
                f"Adding image {page_number} of {len(images)} to the PDF",
            )

        if document is None:
            raise ConversionError("No images were available to create a PDF.")
        document.save()
    except ConversionError:
        raise
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        raise ConversionError("The images could not be written to a PDF.") from error

    converted = output.getvalue()
    if not converted:
        raise ConversionError("Image-to-PDF conversion produced an empty file.")
    return converted

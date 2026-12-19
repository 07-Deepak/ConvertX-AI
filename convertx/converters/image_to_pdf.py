from __future__ import annotations

from collections.abc import Sequence
from io import BytesIO

from reportlab.lib.pagesizes import A4, LETTER, landscape, portrait
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from convertx.converters.conversion_errors import ConversionError
from convertx.converters.image_converter import (
    image_on_rgb_background,
    load_validated_image,
)
from convertx.converters.pdf_converter import ProgressCallback, report_progress

IMAGE_PDF_PAGE_SIZES = {
    "A4": A4,
    "Letter": LETTER,
}
IMAGE_PDF_ORIENTATIONS = ("Portrait", "Landscape")


def _page_dimensions(page_size: str, orientation: str) -> tuple[float, float]:
    size = IMAGE_PDF_PAGE_SIZES.get(page_size)
    if size is None:
        raise ConversionError("Choose A4 or Letter as the PDF page size.")
    if orientation not in IMAGE_PDF_ORIENTATIONS:
        raise ConversionError("Choose Portrait or Landscape page orientation.")

    width, height = size
    if orientation == "Landscape" and height > width:
        return landscape(size)
    if orientation == "Portrait" and width > height:
        return portrait(size)
    return width, height


def convert_images_to_pdf(
    images: Sequence[tuple[str, bytes]],
    *,
    page_size: str = "A4",
    orientation: str = "Portrait",
    background_color: str = "#FFFFFF",
    progress_callback: ProgressCallback = None,
) -> bytes:
    if not images:
        raise ConversionError("Upload at least one image to create a PDF.")

    page_width, page_height = _page_dimensions(page_size, orientation)
    output = BytesIO()
    document = Canvas(output, pagesize=(page_width, page_height), pageCompression=1)
    document.setTitle("ConvertX image export")

    try:
        for page_number, (filename, content) in enumerate(images, start=1):
            image = load_validated_image(content, filename)
            printable_image = image_on_rgb_background(image, background_color)
            scale = min(
                page_width / printable_image.width,
                page_height / printable_image.height,
            )
            rendered_width = printable_image.width * scale
            rendered_height = printable_image.height * scale
            left = (page_width - rendered_width) / 2
            bottom = (page_height - rendered_height) / 2
            document.drawImage(
                ImageReader(printable_image),
                left,
                bottom,
                width=rendered_width,
                height=rendered_height,
            )
            document.showPage()
            report_progress(
                progress_callback,
                page_number / len(images),
                f"Adding image {page_number} of {len(images)} to the PDF",
            )
        document.save()
    except ConversionError:
        raise
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        raise ConversionError("The images could not be written to a PDF.") from error

    converted = output.getvalue()
    if not converted:
        raise ConversionError("Image-to-PDF conversion produced an empty file.")
    return converted

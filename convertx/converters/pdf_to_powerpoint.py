from __future__ import annotations

from io import BytesIO

import pymupdf
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Emu

from convertx.converters.pdf_converter import (
    PDFConversionError,
    ProgressCallback,
    open_validated_pdf,
    report_progress,
)

EMU_PER_POINT = 12_700
MAX_SLIDE_SIZE_POINTS = 56 * 72
RENDER_DPI = 150


def _slide_size(document: pymupdf.Document) -> tuple[Emu, Emu]:
    page_rect = document[0].rect
    largest_dimension = max(page_rect.width, page_rect.height)
    if largest_dimension <= 0:
        raise PDFConversionError("The PDF contains a page with invalid dimensions.")

    scale = min(1.0, MAX_SLIDE_SIZE_POINTS / largest_dimension)
    width = Emu(round(page_rect.width * scale * EMU_PER_POINT))
    height = Emu(round(page_rect.height * scale * EMU_PER_POINT))
    return width, height


def convert_pdf_to_powerpoint(
    content: bytes, progress_callback: ProgressCallback = None
) -> bytes:
    presentation = Presentation()

    with open_validated_pdf(content) as document:
        page_count = document.page_count
        slide_width, slide_height = _slide_size(document)
        presentation.slide_width = slide_width
        presentation.slide_height = slide_height

        for page_number, page in enumerate(document, start=1):
            pixmap = page.get_pixmap(dpi=RENDER_DPI, alpha=False)
            image = BytesIO(pixmap.tobytes(output="png"))
            page_width = page.rect.width
            page_height = page.rect.height
            scale = min(
                slide_width / (page_width * EMU_PER_POINT),
                slide_height / (page_height * EMU_PER_POINT),
            )
            picture_width = int(page_width * EMU_PER_POINT * scale)
            picture_height = int(page_height * EMU_PER_POINT * scale)
            left = int((slide_width - picture_width) / 2)
            top = int((slide_height - picture_height) / 2)

            slide = presentation.slides.add_slide(presentation.slide_layouts[6])
            slide.background.fill.solid()
            slide.background.fill.fore_color.rgb = RGBColor(255, 255, 255)
            slide.shapes.add_picture(
                image,
                left,
                top,
                width=picture_width,
                height=picture_height,
            )
            report_progress(
                progress_callback,
                page_number / page_count,
                f"Creating slide {page_number} of {page_count}",
            )

    output = BytesIO()
    presentation.save(output)
    return output.getvalue()

from __future__ import annotations

from dataclasses import dataclass

from convertx.converters.pdf_converter import (
    PDFConversionError,
    ProgressCallback,
    open_validated_pdf,
    report_progress,
)

SUPPORTED_IMAGE_DPI = (72, 96, 150, 300)


@dataclass(frozen=True, slots=True)
class RenderedPDFPage:
    page_number: int
    content: bytes


def convert_pdf_to_images(
    content: bytes,
    image_format: str,
    dpi: int,
    progress_callback: ProgressCallback = None,
    *,
    jpg_quality: int = 95,
) -> tuple[RenderedPDFPage, ...]:
    normalized_format = image_format.lower()
    if normalized_format not in ("png", "jpg"):
        raise PDFConversionError("Choose PNG or JPG as the image format.")
    if dpi not in SUPPORTED_IMAGE_DPI:
        raise PDFConversionError(
            f"Choose a supported image resolution: {SUPPORTED_IMAGE_DPI} DPI."
        )
    if normalized_format == "jpg" and not 10 <= jpg_quality <= 100:
        raise PDFConversionError("JPG quality must be between 10 and 100.")

    image_pages: list[RenderedPDFPage] = []
    with open_validated_pdf(content) as document:
        page_count = document.page_count
        for page_number, page in enumerate(document, start=1):
            pixmap = page.get_pixmap(dpi=dpi, alpha=False)
            output_format = "jpeg" if normalized_format == "jpg" else "png"
            image_pages.append(
                RenderedPDFPage(
                    page_number=page_number,
                    content=pixmap.tobytes(
                        output=output_format,
                        jpg_quality=jpg_quality,
                    ),
                )
            )
            report_progress(
                progress_callback,
                page_number / page_count,
                f"Rendering page {page_number} of {page_count}",
            )

    return tuple(image_pages)

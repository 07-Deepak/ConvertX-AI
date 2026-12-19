from __future__ import annotations

from convertx.converters.pdf_converter import (
    PDFConversionError,
    ProgressCallback,
    open_validated_pdf,
    report_progress,
)


def convert_pdf_to_text(
    content: bytes, progress_callback: ProgressCallback = None
) -> bytes:
    with open_validated_pdf(content) as document:
        page_text: list[str] = []
        page_count = document.page_count

        for page_number, page in enumerate(document, start=1):
            page_text.append(page.get_text("text", sort=True).strip())
            report_progress(
                progress_callback,
                page_number / page_count,
                f"Extracting text from page {page_number} of {page_count}",
            )

    text = "\n\n".join(page for page in page_text if page)
    if not text:
        raise PDFConversionError(
            "No selectable text was found. This may be a scanned PDF; OCR is not configured."
        )

    return f"{text}\n".encode("utf-8")

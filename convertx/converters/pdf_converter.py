from __future__ import annotations

from collections.abc import Callable

import pymupdf

from convertx.converters.conversion_errors import ConversionError


class PDFConversionError(ConversionError):
    """A PDF could not be validated or converted."""


ProgressCallback = Callable[[float, str], None] | None


def open_validated_pdf(content: bytes) -> pymupdf.Document:
    if not content:
        raise PDFConversionError("The PDF file is empty.")

    try:
        document = pymupdf.open(stream=content, filetype="pdf")
    except (pymupdf.FileDataError, ValueError) as error:
        raise PDFConversionError(
            "This file is not a valid or readable PDF."
        ) from error

    if document.needs_pass:
        document.close()
        raise PDFConversionError(
            "This PDF is password-protected. Remove its password before converting."
        )
    if document.page_count == 0:
        document.close()
        raise PDFConversionError("This PDF contains no pages.")
    if document.is_repaired:
        document.close()
        raise PDFConversionError(
            "This PDF is damaged. Repair or re-save it before converting."
        )

    return document


def require_selectable_text(document: pymupdf.Document) -> None:
    if not any(page.get_text().strip() for page in document):
        raise PDFConversionError(
            "No selectable text was found. This may be a scanned PDF; OCR is not configured."
        )


def report_progress(
    callback: ProgressCallback, fraction: float, message: str
) -> None:
    if callback is not None:
        callback(max(0.0, min(fraction, 1.0)), message)

from __future__ import annotations

from dataclasses import dataclass

import pymupdf

from convertx.converters.pdf_converter import (
    PDFConversionError,
    ProgressCallback,
    report_progress,
)


@dataclass(frozen=True, slots=True)
class PDFPasswordRemovalPreview:
    page_count: int
    text_preview: str


@dataclass(frozen=True, slots=True)
class PDFPasswordRemovalResult:
    content: bytes
    preview: PDFPasswordRemovalPreview


def remove_pdf_password(
    content: bytes,
    password: str,
    progress_callback: ProgressCallback = None,
) -> PDFPasswordRemovalResult:
    if not content:
        raise PDFConversionError("The PDF file is empty.")
    if not isinstance(password, str) or not password:
        raise PDFConversionError("Enter the PDF password.")

    try:
        document = pymupdf.open(stream=content, filetype="pdf")
    except (pymupdf.FileDataError, pymupdf.EmptyFileError, ValueError, RuntimeError) as error:
        raise PDFConversionError(
            "This file is not a valid or readable PDF."
        ) from error

    try:
        if document.page_count == 0:
            raise PDFConversionError("This PDF contains no pages.")
        if document.is_repaired:
            raise PDFConversionError(
                "This PDF is damaged. Repair or re-save it before unlocking."
            )

        if document.needs_pass:
            report_progress(progress_callback, 0.15, "Authenticating PDF password")
            try:
                authenticated = document.authenticate(password)
            except (RuntimeError, ValueError) as error:
                raise PDFConversionError(
                    "This PDF could not be authenticated with the available PDF engine."
                ) from error
            if not authenticated:
                raise PDFConversionError(
                    "Incorrect password. The PDF could not be unlocked."
                )

        report_progress(progress_callback, 0.65, "Removing PDF encryption")
        try:
            unlocked = document.tobytes(
                garbage=4,
                deflate=True,
                encryption=pymupdf.PDF_ENCRYPT_NONE,
            )
        except (RuntimeError, ValueError) as error:
            raise PDFConversionError(
                "This PDF uses unsupported encryption or could not be unlocked."
            ) from error

        if not unlocked:
            raise PDFConversionError("Password removal produced an empty PDF.")

        preview_text = ""
        if document.page_count:
            preview_text = document[0].get_text("text").strip().replace("\x00", "")
        preview = PDFPasswordRemovalPreview(
            page_count=document.page_count,
            text_preview=(
                preview_text[:500] + ("..." if len(preview_text) > 500 else "")
                if preview_text
                else "No selectable text on the first page."
            ),
        )
        report_progress(progress_callback, 1.0, "PDF unlocked")
        return PDFPasswordRemovalResult(content=unlocked, preview=preview)
    finally:
        document.close()

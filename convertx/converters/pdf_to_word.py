from __future__ import annotations

from io import BytesIO

from pdf2docx import Converter
from pdf2docx.converter import ConversionException

from convertx.converters.pdf_converter import (
    PDFConversionError,
    ProgressCallback,
    open_validated_pdf,
    report_progress,
    require_selectable_text,
)


def convert_pdf_to_word(
    content: bytes, progress_callback: ProgressCallback = None
) -> bytes:
    with open_validated_pdf(content) as document:
        require_selectable_text(document)
        page_count = document.page_count

    report_progress(progress_callback, 0.1, "Preparing Word document")
    output = BytesIO()
    converter = Converter(stream=content)
    try:
        converter.convert(output)
    except (
        ConversionException,
        IndexError,
        OSError,
        RuntimeError,
        TypeError,
        ValueError,
    ) as error:
        raise PDFConversionError(
            "PDF to Word conversion failed. The PDF may contain unsupported formatting."
        ) from error
    finally:
        converter.close()

    docx_content = output.getvalue()
    if not docx_content:
        raise PDFConversionError("PDF to Word conversion produced an empty document.")

    report_progress(
        progress_callback,
        1.0,
        f"Converted {page_count} page{'s' if page_count != 1 else ''}",
    )
    return docx_content

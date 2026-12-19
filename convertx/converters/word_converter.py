from __future__ import annotations

from io import BytesIO
from zipfile import BadZipFile

from docx import Document
from docx.document import Document as DocumentObject
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml.exceptions import InvalidXmlError
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph
from lxml.etree import XMLSyntaxError

from convertx.converters.conversion_errors import ConversionError, WordConversionError
from convertx.converters.document_validation import validate_office_container
from convertx.converters.office_conversion import (
    convert_office_to_pdf,
    find_libreoffice,
)
from convertx.converters.pdf_converter import ProgressCallback, open_validated_pdf
from convertx.converters.pdf_converter import report_progress

DOCX_REQUIRED_PARTS = frozenset({"[Content_Types].xml", "word/document.xml"})


def _validate_docx_content(content: bytes) -> None:
    try:
        validate_office_container(content, "Word", DOCX_REQUIRED_PARTS)
    except ValueError as error:
        raise WordConversionError(str(error)) from error


def _load_docx(content: bytes) -> DocumentObject:
    _validate_docx_content(content)
    try:
        document = Document(BytesIO(content))
    except (
        BadZipFile,
        InvalidXmlError,
        KeyError,
        OSError,
        PackageNotFoundError,
        ValueError,
        XMLSyntaxError,
    ) as error:
        raise WordConversionError(
            "This Word document is corrupted or cannot be opened."
        ) from error

    if not any(block.strip() for block in _document_text_blocks(document)):
        raise WordConversionError("This Word document contains no text or table data.")
    return document


def _document_text_blocks(document: DocumentObject) -> list[str]:
    blocks: list[str] = []
    for child in document.element.body.iterchildren():
        if isinstance(child, CT_P):
            blocks.append(Paragraph(child, document).text)
        elif isinstance(child, CT_Tbl):
            table = Table(child, document)
            for row in table.rows:
                blocks.append(
                    "\t".join(
                        " ".join(cell.text.splitlines()).strip()
                        for cell in row.cells
                    )
                )
    return blocks


def convert_docx_to_text(
    content: bytes,
    progress_callback: ProgressCallback = None,
) -> bytes:
    document = _load_docx(content)
    blocks = _document_text_blocks(document)
    if not any(block.strip() for block in blocks):
        raise WordConversionError("This Word document contains no text or table data.")

    output_blocks: list[str] = []
    block_count = len(blocks)
    for index, block in enumerate(blocks, start=1):
        output_blocks.append(block)
        report_progress(
            progress_callback,
            index / block_count,
            f"Extracting Word content {index} of {block_count}",
        )

    return ("\n\n".join(output_blocks).rstrip() + "\n").encode("utf-8")


def convert_text_to_docx(
    content: bytes,
    progress_callback: ProgressCallback = None,
) -> bytes:
    if not content:
        raise WordConversionError("The text file is empty.")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise WordConversionError(
            "The text file must use UTF-8 encoding."
        ) from error
    if not text.strip():
        raise WordConversionError("The text file does not contain any text.")

    lines = text.splitlines()
    document = Document()
    for index, line in enumerate(lines, start=1):
        document.add_paragraph(line)
        report_progress(
            progress_callback,
            index / len(lines),
            f"Creating Word paragraph {index} of {len(lines)}",
        )

    output = BytesIO()
    document.save(output)
    converted = output.getvalue()
    _load_docx(converted)
    return converted


def convert_docx_to_pdf(
    content: bytes,
    progress_callback: ProgressCallback = None,
) -> bytes:
    _load_docx(content)
    try:
        return convert_office_to_pdf(
            content,
            "docx",
            "DOCX",
            progress_callback=progress_callback,
        )
    except ConversionError as error:
        raise WordConversionError(str(error)) from error

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PureWindowsPath
from typing import Final
from uuid import uuid4

from convertx.converters.image_converter import (
    IMAGE_EXTENSIONS,
    supported_image_output_formats,
)


FILE_TYPES: Final[dict[str, str]] = {
    ".pdf": "PDF document",
    ".docx": "Word document",
    ".xlsx": "Excel workbook",
    ".csv": "CSV spreadsheet",
    ".pptx": "PowerPoint presentation",
    ".jpg": "JPEG image",
    ".jpeg": "JPEG image",
    ".png": "PNG image",
    ".webp": "WEBP image",
    ".bmp": "BMP image",
    ".tif": "TIFF image",
    ".tiff": "TIFF image",
    ".txt": "Text document",
    ".json": "JSON document",
    ".xml": "XML document",
    ".html": "HTML document",
}

OUTPUT_FORMATS_BY_EXTENSION: Final[dict[str, tuple[str, ...]]] = {
    ".pdf": (
        "Word (.docx)",
        "Excel (.xlsx)",
        "PowerPoint (.pptx)",
        "PNG images (.zip)",
        "JPG images (.zip)",
        "TXT (.txt)",
    ),
    ".docx": ("PDF (.pdf)", "TXT (.txt)"),
    ".xlsx": ("PDF (.pdf)", "CSV (.csv)", "JSON (.json)"),
    ".csv": ("Excel (.xlsx)", "JSON (.json)"),
    ".pptx": (
        "PDF (.pdf)",
        "PNG images (.zip)",
        "JPG images (.zip)",
        "TXT (.txt)",
    ),
    ".jpg": (),
    ".jpeg": (),
    ".png": (),
    ".webp": (),
    ".txt": ("Word (.docx)",),
    ".json": ("CSV (.csv)", "Excel (.xlsx)"),
    ".xml": (),
    ".html": (),
}

SUPPORTED_EXTENSIONS: Final[frozenset[str]] = frozenset(FILE_TYPES)


@dataclass(frozen=True, slots=True)
class UploadedDocument:
    id: str
    filename: str
    extension: str
    file_type: str
    size_bytes: int
    output_formats: tuple[str, ...]
    content: bytes = field(repr=False)
    database_document_id: str | None = None


def sanitize_filename(filename: str) -> str:
    """Keep only the filename component; uploaded paths are never used."""
    return PureWindowsPath(filename.replace("/", "\\")).name


def get_file_extension(filename: str) -> str:
    return PureWindowsPath(sanitize_filename(filename)).suffix.lower()


def create_uploaded_document(filename: str, content: bytes) -> UploadedDocument:
    safe_filename = sanitize_filename(filename)
    extension = get_file_extension(safe_filename)
    file_type = FILE_TYPES.get(extension)
    if not safe_filename or file_type is None:
        raise ValueError(f"Unsupported file format: {extension or 'unknown'}")

    return UploadedDocument(
        id=uuid4().hex,
        filename=safe_filename,
        extension=extension,
        file_type=file_type,
        size_bytes=len(content),
        output_formats=(
            supported_image_output_formats(extension)
            if extension in IMAGE_EXTENSIONS
            else OUTPUT_FORMATS_BY_EXTENSION[extension]
        ),
        content=content,
    )


def format_file_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024**2:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / 1024**2:.1f} MB"

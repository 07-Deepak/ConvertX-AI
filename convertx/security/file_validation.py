from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import json
import mimetypes
from pathlib import PureWindowsPath
from zipfile import BadZipFile, ZipFile

import pymupdf
from PIL import Image, UnidentifiedImageError

from config import MAX_FILE_SIZE_MB


MAX_EXPANDED_ARCHIVE_BYTES = 250 * 1024 * 1024
MAX_ZIP_RATIO = 100
MAX_IMAGE_PIXELS = 40_000_000


@dataclass(frozen=True, slots=True)
class ValidationResult:
    valid: bool
    mime_type: str
    message: str


def _safe_extension(filename: str) -> str:
    return PureWindowsPath(filename.replace("/", "\\")).suffix.lower()


def validate_mime_and_signature(
    filename: str,
    content: bytes,
) -> ValidationResult:
    if not content:
        return ValidationResult(False, "application/octet-stream", "The file is empty.")
    if len(content) > MAX_FILE_SIZE_MB * 1024 * 1024:
        return ValidationResult(
            False,
            "application/octet-stream",
            f"The file exceeds the configured {MAX_FILE_SIZE_MB} MB limit.",
        )

    extension = _safe_extension(filename)
    mime_type, _ = mimetypes.guess_type(filename)
    mime_type = mime_type or "application/octet-stream"

    if extension == ".pdf":
        if not content.startswith(b"%PDF-"):
            return ValidationResult(False, "application/pdf", "The PDF signature is invalid.")
        try:
            document = pymupdf.open(stream=content, filetype="pdf")
            if document.needs_pass:
                document.close()
                return ValidationResult(False, mime_type, "Password-protected PDFs are not allowed.")
            if document.page_count < 1:
                document.close()
                return ValidationResult(False, mime_type, "The PDF contains no pages.")
            document.close()
        except Exception:
            return ValidationResult(False, mime_type, "The PDF is corrupted or unreadable.")
        return ValidationResult(True, "application/pdf", "Valid PDF document.")

    if extension in (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"):
        try:
            with Image.open(BytesIO(content)) as image:
                image.verify()
                if image.width * image.height > MAX_IMAGE_PIXELS:
                    return ValidationResult(
                        False,
                        mime_type,
                        f"Images must not exceed {MAX_IMAGE_PIXELS:,} pixels.",
                    )
        except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
            return ValidationResult(False, mime_type, "The image is corrupted or unreadable.")

        actual_extension = {
            "JPEG": (".jpg", ".jpeg"),
            "PNG": (".png",),
            "WEBP": (".webp",),
            "BMP": (".bmp",),
            "TIFF": (".tif", ".tiff"),
        }
        try:
            with Image.open(BytesIO(content)) as image:
                format_extensions = actual_extension.get(image.format)
        except (UnidentifiedImageError, OSError):
            format_extensions = None
        if format_extensions is None or extension not in format_extensions:
            return ValidationResult(
                False,
                mime_type,
                "The file extension does not match the actual image content.",
            )
        return ValidationResult(True, mime_type, "Valid image file.")

    if extension in (".docx", ".xlsx", ".pptx"):
        required_parts = {
            ".docx": ("[Content_Types].xml", "word/document.xml"),
            ".xlsx": ("[Content_Types].xml", "xl/workbook.xml"),
            ".pptx": ("[Content_Types].xml", "ppt/presentation.xml"),
        }[extension]
        try:
            with ZipFile(BytesIO(content)) as archive:
                expanded_size = sum(item.file_size for item in archive.infolist())
                if expanded_size > MAX_EXPANDED_ARCHIVE_BYTES:
                    return ValidationResult(
                        False,
                        mime_type,
                        "The Office archive expands beyond the supported size limit.",
                    )
                if archive.testzip() is not None:
                    return ValidationResult(False, mime_type, "The Office archive is corrupted.")
                names = {name.casefold() for name in archive.namelist()}
                if not {part.casefold() for part in required_parts}.issubset(names):
                    return ValidationResult(
                        False,
                        mime_type,
                        "The Office ZIP structure is invalid.",
                    )
                if any(
                    name.endswith("/vbaproject.bin")
                    or name.startswith("ppt/embeddings/")
                    or name.startswith("word/embeddings/")
                    or name.startswith("xl/embeddings/")
                    for name in names
                ):
                    return ValidationResult(
                        False,
                        mime_type,
                        "Macros or embedded executable content are not supported.",
                    )
        except (BadZipFile, OSError, RuntimeError):
            return ValidationResult(False, mime_type, "The Office file is corrupted or unreadable.")

        return ValidationResult(True, mime_type, "Valid Office document.")

    if extension == ".json":
        try:
            json.loads(content.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return ValidationResult(False, "application/json", "The JSON content is invalid.")
        return ValidationResult(True, "application/json", "Valid JSON document.")

    if extension == ".csv":
        try:
            content.decode("utf-8-sig")
        except UnicodeDecodeError:
            return ValidationResult(False, "text/csv", "The CSV file must use UTF-8.")
        if not content.strip():
            return ValidationResult(False, "text/csv", "The CSV file is empty.")
        return ValidationResult(True, "text/csv", "Valid CSV document.")

    if extension == ".txt":
        try:
            content.decode("utf-8-sig")
        except UnicodeDecodeError:
            return ValidationResult(False, "text/plain", "The text file must use UTF-8.")
        if not content.strip():
            return ValidationResult(False, "text/plain", "The text file is empty.")
        return ValidationResult(True, "text/plain", "Valid text document.")

    if extension in (".xml", ".html"):
        return ValidationResult(True, mime_type, "Extension and upload limits validated.")

    return ValidationResult(
        False,
        mime_type,
        f"Unsupported file extension: {extension or 'unknown'}.",
    )

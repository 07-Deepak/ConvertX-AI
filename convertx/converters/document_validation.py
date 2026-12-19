from __future__ import annotations

from io import BytesIO
from zipfile import BadZipFile, ZipFile

from convertx.converters.conversion_errors import ConversionError

MAX_EXPANDED_OFFICE_FILE_BYTES = 250 * 1024 * 1024


def validate_office_container(
    content: bytes,
    document_type: str,
    required_parts: frozenset[str],
) -> None:
    if not content:
        raise ConversionError(f"The {document_type} file is empty.")

    try:
        with ZipFile(BytesIO(content)) as archive:
            parts = archive.infolist()
            if sum(part.file_size for part in parts) > MAX_EXPANDED_OFFICE_FILE_BYTES:
                raise ConversionError(
                    f"The {document_type} file expands beyond the supported size limit."
                )
            if not required_parts.issubset(archive.namelist()):
                raise ConversionError(
                    f"This file is not a valid {document_type} document."
                )
            corrupt_part = archive.testzip()
            if corrupt_part is not None:
                raise ConversionError(
                    f"The {document_type} file is corrupted and cannot be opened."
                )
    except (BadZipFile, OSError, RuntimeError, NotImplementedError) as error:
        raise ConversionError(
            f"The {document_type} file is corrupted or unreadable."
        ) from error

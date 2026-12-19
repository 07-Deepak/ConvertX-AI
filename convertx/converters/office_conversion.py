from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from convertx.converters.conversion_errors import ConversionError
from convertx.converters.pdf_converter import (
    ProgressCallback,
    open_validated_pdf,
    report_progress,
)

OFFICE_PROCESS_TIMEOUT_SECONDS = 120
SUPPORTED_OFFICE_EXTENSIONS = frozenset({"docx", "pptx"})


def find_libreoffice() -> str | None:
    for executable in ("soffice", "libreoffice"):
        resolved = shutil.which(executable)
        if resolved:
            return resolved

    if os.name == "nt":
        program_directories = (
            os.environ.get("PROGRAMFILES"),
            os.environ.get("PROGRAMFILES(X86)"),
        )
        for directory in program_directories:
            if directory:
                candidate = (
                    Path(directory) / "LibreOffice" / "program" / "soffice.exe"
                )
                if candidate.is_file():
                    return str(candidate)

        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            candidate = (
                Path(local_app_data)
                / "Programs"
                / "LibreOffice"
                / "program"
                / "soffice.exe"
            )
            if candidate.is_file():
                return str(candidate)
    return None


def convert_office_to_pdf(
    content: bytes,
    extension: str,
    document_type: str,
    *,
    expected_page_count: int | None = None,
    progress_callback: ProgressCallback = None,
) -> bytes:
    normalized_extension = extension.lower().lstrip(".")
    if normalized_extension not in SUPPORTED_OFFICE_EXTENSIONS:
        raise ConversionError("This Office file type cannot be rendered as a PDF.")

    libreoffice = find_libreoffice()
    if libreoffice is None:
        raise ConversionError(
            f"{document_type} to PDF requires LibreOffice, but it was not found. "
            "Install LibreOffice and ensure soffice is on PATH, then try again."
        )

    report_progress(progress_callback, 0.1, f"Preparing {document_type} document")
    try:
        with TemporaryDirectory(prefix="convertx-office-") as directory:
            temporary_directory = Path(directory)
            input_path = temporary_directory / f"source.{normalized_extension}"
            output_path = temporary_directory / "source.pdf"
            profile_path = temporary_directory / "profile"
            input_path.write_bytes(content)
            command = [
                libreoffice,
                "--headless",
                "--nologo",
                "--nodefault",
                "--nolockcheck",
                "--norestore",
                f"-env:UserInstallation={profile_path.as_uri()}",
                "--convert-to",
                "pdf",
                "--outdir",
                str(temporary_directory),
                str(input_path),
            ]
            completed = subprocess.run(
                command,
                capture_output=True,
                check=False,
                timeout=OFFICE_PROCESS_TIMEOUT_SECONDS,
                text=True,
            )
            if completed.returncode != 0 or not output_path.is_file():
                raise ConversionError(
                    f"LibreOffice could not convert this {document_type} document to PDF."
                )
            pdf_content = output_path.read_bytes()
    except subprocess.TimeoutExpired as error:
        raise ConversionError(
            f"{document_type} to PDF conversion exceeded the "
            f"{OFFICE_PROCESS_TIMEOUT_SECONDS}-second time limit."
        ) from error
    except OSError as error:
        raise ConversionError(
            f"LibreOffice could not be started to convert this {document_type} document."
        ) from error

    try:
        with open_validated_pdf(pdf_content) as document:
            page_count = document.page_count
    except ConversionError as error:
        raise ConversionError(
            "LibreOffice did not produce a valid PDF document."
        ) from error

    if expected_page_count is not None and page_count != expected_page_count:
        raise ConversionError(
            f"LibreOffice rendered {page_count} PDF pages for a document with "
            f"{expected_page_count} slides."
        )

    report_progress(
        progress_callback,
        1.0,
        f"Converted {page_count} PDF page{'s' if page_count != 1 else ''}",
    )
    return pdf_content

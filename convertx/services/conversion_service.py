from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from io import BytesIO
from pathlib import PureWindowsPath
import re
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from convertx.converters.conversion_errors import ConversionError
from convertx.converters.csv_converter import (
    convert_csv_to_json,
    convert_csv_to_xlsx,
    convert_json_to_csv,
    convert_json_to_xlsx,
)
from convertx.converters.excel_converter import (
    convert_xlsx_to_csv,
    convert_xlsx_to_json,
    convert_xlsx_to_pdf,
)
from convertx.converters.image_converter import (
    ImageConversionOptions,
    compress_image,
    convert_image,
    resize_image,
)
from convertx.converters.image_to_pdf import convert_images_to_pdf
from convertx.converters.pdf_converter import (
    PDFConversionError,
    ProgressCallback,
)
from convertx.converters.pdf_operations import (
    SplitPDFRange,
    compress_pdf_bytes,
    merge_pdf_bytes,
    rotate_pdf_bytes,
    split_pdf_bytes,
)
from convertx.converters.pdf_password import remove_pdf_password
from convertx.converters.pdf_to_excel import convert_pdf_to_excel
from convertx.converters.pdf_to_images import (
    RenderedPDFPage,
    convert_pdf_to_images,
)
from convertx.converters.pdf_to_powerpoint import convert_pdf_to_powerpoint
from convertx.converters.pdf_to_text import convert_pdf_to_text
from convertx.converters.powerpoint_converter import (
    PowerPointConversionError,
    convert_pptx_to_images,
    convert_pptx_to_pdf,
    convert_pptx_to_text,
)
from convertx.converters.word_converter import (
    convert_docx_to_pdf,
    convert_docx_to_text,
    convert_text_to_docx,
)
from convertx.storage.persistent_storage import (
    complete_conversion,
    create_conversion,
    fail_conversion,
    update_conversion_progress,
)
from convertx.logging_setup import configure_logging


@dataclass(frozen=True, slots=True)
class DownloadArtifact:
    filename: str
    media_type: str
    content: bytes


@dataclass(frozen=True, slots=True)
class ConversionResult:
    files: tuple[DownloadArtifact, ...]


PDFConversionResult = ConversionResult


PDF_OUTPUTS = {
    "Word (.docx)": (
        ".docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ),
    "Excel (.xlsx)": (
        ".xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ),
    "PowerPoint (.pptx)": (
        ".pptx",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ),
    "TXT (.txt)": (".txt", "text/plain; charset=utf-8"),
}
IMAGE_ZIP_OUTPUTS = {
    "PNG images (.zip)": ("png", "application/zip"),
    "JPG images (.zip)": ("jpg", "application/zip"),
}
IMAGE_FORMAT_OUTPUTS = {
    "PNG (.png)": "PNG",
    "JPG (.jpg)": "JPEG",
    "WEBP (.webp)": "WEBP",
}


def _safe_stem(filename: str) -> str:
    stem = PureWindowsPath(filename.replace("/", "\\")).stem
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip(" ._-")
    return safe_stem or "converted_document"


def _artifact(
    source_filename: str,
    suffix: str,
    extension: str,
    media_type: str,
    content: bytes,
) -> DownloadArtifact:
    if not content:
        raise ConversionError("The conversion produced an empty output file.")
    unique_id = uuid4().hex[:10]
    safe_suffix = re.sub(r"[^A-Za-z0-9._-]+", "_", suffix).strip(" ._-")
    safe_suffix = safe_suffix or "converted"
    return DownloadArtifact(
        filename=f"{_safe_stem(source_filename)}_{safe_suffix}_{unique_id}.{extension}",
        media_type=media_type,
        content=content,
    )


def _rendered_page_result(
    filename: str,
    image_format: str,
    rendered_pages: Sequence[RenderedPDFPage],
    *,
    unit: str = "page",
) -> ConversionResult:
    archive = BytesIO()
    stem = _safe_stem(filename)
    with ZipFile(archive, mode="w", compression=ZIP_DEFLATED) as zip_file:
        for page in rendered_pages:
            page_name = f"{stem}_{unit}_{page.page_number:03}.{image_format}"
            zip_file.writestr(page_name, page.content)

    zip_artifact = _artifact(
        filename,
        "pages",
        "zip",
        "application/zip",
        archive.getvalue(),
    )
    media_type = "image/png" if image_format == "png" else "image/jpeg"
    page_artifacts = tuple(
        _artifact(
            filename,
            f"{unit}_{page.page_number:03}",
            image_format,
            media_type,
            page.content,
        )
        for page in rendered_pages
    )
    return ConversionResult(files=(zip_artifact, *page_artifacts))


def convert_pdf_document(
    filename: str,
    content: bytes,
    output_format: str,
    *,
    image_dpi: int = 150,
    progress_callback: ProgressCallback = None,
) -> ConversionResult:
    handler = PDF_OUTPUTS.get(output_format)
    if handler is not None:
        extension, media_type = handler
        if output_format == "Word (.docx)":
            from convertx.converters.pdf_to_word import convert_pdf_to_word

            converted = convert_pdf_to_word(content, progress_callback)
        elif output_format == "Excel (.xlsx)":
            converted = convert_pdf_to_excel(content, progress_callback)
        elif output_format == "PowerPoint (.pptx)":
            converted = convert_pdf_to_powerpoint(content, progress_callback)
        else:
            converted = convert_pdf_to_text(content, progress_callback)
        artifact = _artifact(
            filename,
            "converted",
            extension.removeprefix("."),
            media_type,
            converted,
        )
        return ConversionResult(files=(artifact,))

    image_output = IMAGE_ZIP_OUTPUTS.get(output_format)
    if image_output is not None:
        image_format, _ = image_output
        rendered_pages = convert_pdf_to_images(
            content,
            image_format,
            image_dpi,
            progress_callback,
        )
        return _rendered_page_result(filename, image_format, rendered_pages)

    available_formats = ", ".join((*PDF_OUTPUTS, *IMAGE_ZIP_OUTPUTS))
    raise PDFConversionError(
        f"Unsupported PDF output format. Choose one of: {available_formats}."
    )


def convert_document(
    filename: str,
    content: bytes,
    output_format: str,
    *,
    image_dpi: int = 150,
    image_options: ImageConversionOptions | None = None,
    worksheet_name: str | None = None,
    progress_callback: ProgressCallback = None,
) -> ConversionResult:
    extension = PureWindowsPath(filename.replace("/", "\\")).suffix.lower()
    if extension == ".pdf":
        return convert_pdf_document(
            filename,
            content,
            output_format,
            image_dpi=image_dpi,
            progress_callback=progress_callback,
        )

    if extension in (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"):
        options = image_options or ImageConversionOptions()
        if output_format in IMAGE_FORMAT_OUTPUTS:
            converted = convert_image(
                content,
                filename,
                IMAGE_FORMAT_OUTPUTS[output_format],
                quality=options.quality,
                background_color=options.background_color,
            )
        elif output_format == "Compress image":
            compressed = compress_image(
                content,
                filename,
                quality=options.quality,
                background_color=options.background_color,
            )
            converted = compressed.conversion
        elif output_format == "Resize image":
            converted = resize_image(
                content,
                filename,
                width=options.width,
                height=options.height,
                percentage=options.percentage,
                maintain_aspect_ratio=options.maintain_aspect_ratio,
                quality=options.quality,
                background_color=options.background_color,
            )
        elif output_format == "PDF (.pdf)":
            converted_pdf = convert_images_to_pdf(
                ((filename, content),),
                page_size=options.pdf_page_size,
                orientation=options.pdf_orientation,
                background_color=options.background_color,
                progress_callback=progress_callback,
            )
            return ConversionResult(
                files=(
                    _artifact(
                        filename,
                        "converted",
                        "pdf",
                        "application/pdf",
                        converted_pdf,
                    ),
                )
            )
        else:
            raise ConversionError(
                f"Conversion from {extension} to {output_format} is not supported."
            )

        return ConversionResult(
            files=(
                _artifact(
                    filename,
                    "converted",
                    converted.extension,
                    converted.media_type,
                    converted.content,
                ),
            )
        )

    if extension == ".pptx":
        if output_format == "TXT (.txt)":
            converted = convert_pptx_to_text(content, progress_callback)
            return ConversionResult(
                files=(
                    _artifact(
                        filename,
                        "converted",
                        "txt",
                        "text/plain; charset=utf-8",
                        converted,
                    ),
                )
            )
        if output_format == "PDF (.pdf)":
            converted = convert_pptx_to_pdf(content, progress_callback)
            return ConversionResult(
                files=(
                    _artifact(
                        filename,
                        "converted",
                        "pdf",
                        "application/pdf",
                        converted,
                    ),
                )
            )
        image_output = IMAGE_ZIP_OUTPUTS.get(output_format)
        if image_output is not None:
            image_format, _ = image_output
            options = image_options or ImageConversionOptions()
            rendered_slides = convert_pptx_to_images(
                content,
                image_format,
                image_dpi,
                quality=options.quality,
                progress_callback=progress_callback,
            )
            return _rendered_page_result(
                filename,
                image_format,
                rendered_slides,
                unit="slide",
            )
        raise PowerPointConversionError(
            f"Conversion from PPTX to {output_format} is not supported."
        )

    if extension == ".xlsx":
        if output_format == "PDF (.pdf)":
            converted = convert_xlsx_to_pdf(content, progress_callback)
            return ConversionResult(
                files=(
                    _artifact(
                        filename,
                        "converted",
                        "pdf",
                        "application/pdf",
                        converted,
                    ),
                )
            )
        if output_format == "CSV (.csv)":
            exports = convert_xlsx_to_csv(
                content,
                worksheet_name,
                progress_callback,
            )
            return ConversionResult(
                files=tuple(
                    _artifact(
                        filename,
                        sheet_name,
                        "csv",
                        "text/csv; charset=utf-8",
                        csv_content,
                    )
                    for sheet_name, csv_content in exports
                )
            )
        if output_format == "JSON (.json)":
            converted = convert_xlsx_to_json(content, progress_callback)
            return ConversionResult(
                files=(
                    _artifact(
                        filename,
                        "converted",
                        "json",
                        "application/json; charset=utf-8",
                        converted,
                    ),
                )
            )

    if extension == ".csv":
        if output_format == "Excel (.xlsx)":
            converted = convert_csv_to_xlsx(content, progress_callback)
            return ConversionResult(
                files=(
                    _artifact(
                        filename,
                        "converted",
                        "xlsx",
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        converted,
                    ),
                )
            )
        elif output_format == "JSON (.json)":
            converted = convert_csv_to_json(content, progress_callback)
            return ConversionResult(
                files=(
                    _artifact(
                        filename,
                        "converted",
                        "json",
                        "application/json; charset=utf-8",
                        converted,
                    ),
                )
            )

    if extension == ".json":
        if output_format == "Excel (.xlsx)":
            converted = convert_json_to_xlsx(content, progress_callback)
            return ConversionResult(
                files=(
                    _artifact(
                        filename,
                        "converted",
                        "xlsx",
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        converted,
                    ),
                )
            )
        if output_format == "CSV (.csv)":
            exports = convert_json_to_csv(content, progress_callback)
            return ConversionResult(
                files=tuple(
                    _artifact(
                        filename,
                        table_name,
                        "csv",
                        "text/csv; charset=utf-8",
                        csv_content,
                    )
                    for table_name, csv_content in exports
                )
            )

    conversions = {
        (".docx", "PDF (.pdf)"): (
            "pdf",
            "application/pdf",
            convert_docx_to_pdf,
        ),
        (".docx", "TXT (.txt)"): (
            "txt",
            "text/plain; charset=utf-8",
            convert_docx_to_text,
        ),
        (".txt", "Word (.docx)"): (
            "docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            convert_text_to_docx,
        ),
    }
    handler = conversions.get((extension, output_format))
    if handler is None:
        raise ConversionError(
            f"Conversion from {extension or 'this file type'} to "
            f"{output_format} is not supported."
        )

    output_extension, media_type, convert = handler
    converted = convert(content, progress_callback)
    return ConversionResult(
        files=(
            _artifact(
                filename,
                "converted",
                output_extension,
                media_type,
                converted,
            ),
        )
    )


def convert_document_persistent(
    database_document_id: str,
    filename: str,
    content: bytes,
    output_format: str,
    *,
    image_dpi: int = 150,
    image_options: ImageConversionOptions | None = None,
    worksheet_name: str | None = None,
    progress_callback: ProgressCallback = None,
) -> ConversionResult:
    extension = PureWindowsPath(filename.replace("/", "\\")).suffix.lower()
    conversion = create_conversion(
        database_document_id,
        extension.lstrip(".").upper(),
        output_format,
    )
    logger = configure_logging()
    logger.info(
        "conversion started",
        extra={"event": "conversion_start", "conversion_id": conversion.id},
    )

    def persistent_progress(fraction: float, message: str) -> None:
        update_conversion_progress(conversion.id, fraction)
        if progress_callback is not None:
            progress_callback(fraction, message)

    try:
        result = convert_document(
            filename,
            content,
            output_format,
            image_dpi=image_dpi,
            image_options=image_options,
            worksheet_name=worksheet_name,
            progress_callback=persistent_progress,
        )
        artifacts = [
            (artifact.filename, output_format, artifact.content)
            for artifact in result.files
        ]
        complete_conversion(conversion.id, artifacts)
        logger.info(
            "conversion completed",
            extra={"event": "conversion_complete", "conversion_id": conversion.id},
        )
        return result
    except Exception as error:
        update_conversion_progress(conversion.id, 0.0)
        fail_conversion(conversion.id, str(error))
        logger.error(
            "conversion failed",
            extra={"event": "conversion_failed", "conversion_id": conversion.id},
            exc_info=True,
        )
        raise


def convert_image_batch_to_pdf(
    documents: Sequence[tuple[str, bytes]],
    *,
    page_size: str = "A4",
    orientation: str = "Portrait",
    background_color: str = "#FFFFFF",
    progress_callback: ProgressCallback = None,
) -> DownloadArtifact:
    if not documents:
        raise ConversionError("Upload at least one image to create a PDF.")
    converted = convert_images_to_pdf(
        documents,
        page_size=page_size,
        orientation=orientation,
        background_color=background_color,
        progress_callback=progress_callback,
    )
    return _artifact(
        documents[0][0],
        "combined_images",
        "pdf",
        "application/pdf",
        converted,
    )


def create_download_archive(
    source_filename: str,
    artifacts: Sequence[DownloadArtifact],
    suffix: str = "batch",
) -> DownloadArtifact:
    if not artifacts:
        raise ConversionError("No converted files are available to add to the ZIP.")
    archive = BytesIO()
    with ZipFile(archive, mode="w", compression=ZIP_DEFLATED) as zip_file:
        for artifact in artifacts:
            zip_file.writestr(artifact.filename, artifact.content)
    return _artifact(
        source_filename,
        suffix,
        "zip",
        "application/zip",
        archive.getvalue(),
    )


def merge_pdf_documents(
    documents: Sequence[tuple[str, bytes]],
    progress_callback: ProgressCallback = None,
) -> DownloadArtifact:
    filename = merge_pdf_bytes(
        [content for _, content in documents],
        progress_callback,
    )
    source_name = documents[0][0] if documents else "merged"
    return _artifact(source_name, "merged", "pdf", "application/pdf", filename)


def split_pdf_document(
    filename: str,
    content: bytes,
    page_ranges: str,
    progress_callback: ProgressCallback = None,
) -> tuple[DownloadArtifact, ...]:
    split_parts = split_pdf_bytes(content, page_ranges, progress_callback)
    return tuple(_split_artifact(filename, part) for part in split_parts)


def _split_artifact(
    filename: str, part: SplitPDFRange
) -> DownloadArtifact:
    return _artifact(
        filename,
        f"pages_{part.first_page}-{part.last_page}",
        "pdf",
        "application/pdf",
        part.content,
    )


def compress_pdf_document(
    filename: str,
    content: bytes,
    progress_callback: ProgressCallback = None,
) -> DownloadArtifact:
    compressed = compress_pdf_bytes(content, progress_callback)
    return _artifact(
        filename,
        "compressed",
        "pdf",
        "application/pdf",
        compressed,
    )


def rotate_pdf_document(
    filename: str,
    content: bytes,
    degrees: int,
    page_ranges: str = "",
    progress_callback: ProgressCallback = None,
) -> DownloadArtifact:
    rotated = rotate_pdf_bytes(content, degrees, page_ranges, progress_callback)
    return _artifact(
        filename,
        "rotated",
        "pdf",
        "application/pdf",
        rotated,
    )


def remove_pdf_password_document(
    filename: str,
    content: bytes,
    password: str,
    progress_callback: ProgressCallback = None,
) -> tuple[DownloadArtifact, object]:
    result = remove_pdf_password(content, password, progress_callback)
    artifact = _artifact(
        filename,
        "unlocked",
        "pdf",
        "application/pdf",
        result.content,
    )
    return artifact, result.preview

from __future__ import annotations

import hashlib
from dataclasses import dataclass, replace
from typing import Final

import streamlit as st
from streamlit.typing import UploadedFile

from convertx.converters.conversion_errors import ConversionError
from convertx.converters.csv_converter import (
    JsonSummary,
    TabularSummary,
    inspect_csv,
    inspect_json,
)
from convertx.converters.excel_converter import WorkbookSummary, inspect_xlsx
from convertx.converters.image_converter import (
    IMAGE_EXTENSIONS,
    ImageConversionOptions,
    ImageSummary,
    inspect_image,
)
from convertx.converters.office_conversion import find_libreoffice
from convertx.converters.powerpoint_converter import (
    PowerPointSummary,
    inspect_powerpoint,
)
from convertx.files import (
    SUPPORTED_EXTENSIONS,
    UploadedDocument,
    create_uploaded_document,
    format_file_size,
)
from convertx.services.conversion_service import (
    ConversionResult,
    DownloadArtifact,
    IMAGE_ZIP_OUTPUTS,
    convert_image_batch_to_pdf,
    convert_document,
    convert_document_persistent,
    create_download_archive,
)
from convertx.storage.persistent_storage import save_uploaded_document
from convertx.security.file_validation import validate_mime_and_signature
from convertx.security.malware_scanner import scan_uploaded_bytes
from convertx.logging_setup import configure_logging
from config import (
    MAX_FILE_SIZE_MB as CONFIG_MAX_FILE_SIZE_MB,
    MAX_SESSION_UPLOAD_MB as CONFIG_MAX_SESSION_UPLOAD_MB,
)
from convertx.jobs.job_manager import enqueue_background_job

MAX_FILE_SIZE_MB: Final = CONFIG_MAX_FILE_SIZE_MB
MAX_SESSION_UPLOAD_BYTES: Final = CONFIG_MAX_SESSION_UPLOAD_MB * 1024 * 1024
MAX_FILE_SIZE_BYTES: Final = MAX_FILE_SIZE_MB * 1024 * 1024
IMAGE_RESOLUTIONS: Final = (72, 96, 150, 300)
IMAGE_BATCH_FORMATS: Final = (
    "PNG (.png)",
    "JPG (.jpg)",
    "WEBP (.webp)",
    "PDF (.pdf)",
)


@dataclass(frozen=True, slots=True)
class BatchFileItem:
    document_id: str
    filename: str
    error: str | None
    artifacts: tuple[DownloadArtifact, ...] = ()


@dataclass(frozen=True, slots=True)
class BatchConversionReport:
    output_format: str
    items: tuple[BatchFileItem, ...]
    combined_artifacts: tuple[DownloadArtifact, ...]
    archive: DownloadArtifact | None


def ingest_uploaded_files(widget_key: str) -> None:
    documents: list[UploadedDocument] = st.session_state["uploaded_documents"]
    uploaded_files: list[UploadedFile] = st.session_state.get(widget_key, [])
    messages: list[tuple[str, str]] = []
    known_files = {
        (document.filename.casefold(), hashlib.sha256(document.content).digest())
        for document in documents
    }
    session_size = sum(document.size_bytes for document in documents)
    added_count = 0

    for uploaded_file in uploaded_files:
        content = uploaded_file.getvalue()
        try:
            document = create_uploaded_document(uploaded_file.name, content)
        except ValueError as error:
            messages.append(("error", str(error)))
            continue

        validation = validate_mime_and_signature(
            document.filename,
            document.content,
        )
        if not validation.valid:
            messages.append(
                (
                    "error",
                    f"{document.filename}: {validation.message}",
                )
            )
            configure_logging().warning(
                "upload validation rejected",
                extra={"event": "upload_validation", "document_id": document.id},
            )
            continue

        malware_scan = scan_uploaded_bytes(document.filename, document.content)
        if malware_scan.malicious:
            messages.append(
                (
                    "error",
                    f"{document.filename}: {malware_scan.message}",
                )
            )
            configure_logging().warning(
                "malicious upload rejected",
                extra={"event": "malware_scan", "document_id": document.id},
            )
            continue
        if not malware_scan.scanned:
            messages.append(
                (
                    "error" if "mandatory" in malware_scan.message.lower() else "warning",
                    f"{document.filename}: {malware_scan.message}",
                )
            )
            if "mandatory" in malware_scan.message.lower():
                continue

        if document.size_bytes > MAX_FILE_SIZE_BYTES:
            messages.append(
                (
                    "error",
                    f"{document.filename} exceeds the {MAX_FILE_SIZE_MB} MB per-file limit.",
                )
            )
            continue

        fingerprint = (document.filename.casefold(), hashlib.sha256(content).digest())
        if fingerprint in known_files:
            continue

        if session_size + document.size_bytes > MAX_SESSION_UPLOAD_BYTES:
            messages.append(
                (
                    "error",
                    f"{document.filename} exceeds the 100 MB total upload limit for this session.",
                )
            )
            continue

        try:
            database_document = save_uploaded_document(
                document.filename,
                document.content,
                validation_status="valid",
            )
        except (OSError, ValueError) as error:
            messages.append(
                (
                    "error",
                    f"{document.filename} could not be saved: {error}",
                )
            )
            continue

        document = replace(
            document,
            database_document_id=database_document.id,
        )
        documents.append(document)
        known_files.add(fingerprint)
        session_size += document.size_bytes
        added_count += 1

    if added_count:
        messages.insert(
            0,
            (
                "success",
                f"Added {added_count} file{'s' if added_count != 1 else ''}.",
            ),
        )

    st.session_state["upload_messages"] = messages
    st.session_state["upload_widget_version"] += 1


def remove_uploaded_document(document_id: str) -> None:
    documents: list[UploadedDocument] = st.session_state["uploaded_documents"]
    st.session_state["uploaded_documents"] = [
        document for document in documents if document.id != document_id
    ]
    st.session_state["conversion_results"].pop(document_id, None)
    st.session_state["spreadsheet_inspections"].pop(document_id, None)
    st.session_state["image_inspections"].pop(document_id, None)
    st.session_state["powerpoint_inspections"].pop(document_id, None)
    st.session_state["image_batch_report"] = None
    st.session_state["powerpoint_batch_report"] = None
    st.session_state["upload_widget_version"] += 1


def clear_conversion_result(document_id: str) -> None:
    st.session_state["conversion_results"].pop(document_id, None)


def display_upload_messages() -> None:
    for kind, message in st.session_state["upload_messages"]:
        if kind == "success":
            st.success(message)
        elif kind == "warning":
            st.warning(message)
        else:
            st.error(message)
    st.session_state["upload_messages"] = []


def _spreadsheet_inspection(document: UploadedDocument) -> (
    WorkbookSummary | TabularSummary | JsonSummary | str
):
    inspections: dict[str, WorkbookSummary | TabularSummary | JsonSummary | str] = (
        st.session_state["spreadsheet_inspections"]
    )
    if document.id in inspections:
        return inspections[document.id]

    try:
        if document.extension == ".xlsx":
            inspection = inspect_xlsx(document.content)
        elif document.extension == ".csv":
            inspection = inspect_csv(document.content)
        else:
            inspection = inspect_json(document.content)
    except ConversionError as error:
        inspection = str(error)

    inspections[document.id] = inspection
    return inspection


def _display_spreadsheet_summary(
    inspection: WorkbookSummary | TabularSummary | JsonSummary | str,
) -> None:
    if isinstance(inspection, str):
        st.error(f"Could not inspect this spreadsheet: {inspection}")
    elif isinstance(inspection, WorkbookSummary):
        worksheet_details = "; ".join(
            f"{sheet.name}: {sheet.rows} rows × {sheet.columns} columns"
            for sheet in inspection.worksheets
        )
        st.caption(
            f"{len(inspection.worksheets)} worksheet(s) · {worksheet_details}"
        )
    elif isinstance(inspection, TabularSummary):
        st.caption(f"{inspection.rows} rows × {inspection.columns} columns")
    elif isinstance(inspection, JsonSummary):
        table_details = "; ".join(
            f"{table.name}: {table.rows} rows × {table.columns} columns"
            for table in inspection.tables
        )
        st.caption(f"{len(inspection.tables)} table(s) · {table_details}")


def clear_image_batch_report() -> None:
    st.session_state["image_batch_report"] = None


def _image_inspection(document: UploadedDocument) -> ImageSummary | str:
    inspections: dict[str, ImageSummary | str] = st.session_state["image_inspections"]
    if document.id in inspections:
        return inspections[document.id]

    try:
        inspection: ImageSummary | str = inspect_image(
            document.content,
            document.filename,
        )
    except ConversionError as error:
        inspection = str(error)
    inspections[document.id] = inspection
    return inspection


def clear_powerpoint_batch_report() -> None:
    st.session_state["powerpoint_batch_report"] = None


def _powerpoint_inspection(
    document: UploadedDocument,
) -> PowerPointSummary | str:
    inspections: dict[str, PowerPointSummary | str] = st.session_state[
        "powerpoint_inspections"
    ]
    if document.id in inspections:
        return inspections[document.id]

    try:
        inspection: PowerPointSummary | str = inspect_powerpoint(document.content)
    except ConversionError as error:
        inspection = str(error)
    inspections[document.id] = inspection
    return inspection


def _image_conversion_options(
    document_id: str,
    extension: str,
    output_format: str,
    summary: ImageSummary,
) -> ImageConversionOptions:
    quality = 90
    source_is_lossy = extension in (".jpg", ".jpeg", ".webp")
    if (
        output_format in ("JPG (.jpg)", "WEBP (.webp)")
        or output_format == "Compress image" and source_is_lossy
        or output_format == "Resize image" and source_is_lossy
    ):
        quality = st.slider(
            "Image quality",
            min_value=10,
            max_value=100,
            value=90,
            key=f"image_quality_{document_id}",
        )

    background_color = "#FFFFFF"
    if summary.has_transparency and output_format in ("JPG (.jpg)", "PDF (.pdf)"):
        background_color = st.color_picker(
            "Transparency background colour",
            "#FFFFFF",
            key=f"image_background_{document_id}",
        )

    pdf_page_size = "A4"
    pdf_orientation = "Portrait"
    if output_format == "PDF (.pdf)":
        pdf_page_size = st.selectbox(
            "PDF page size",
            options=("A4", "Letter"),
            key=f"image_page_size_{document_id}",
        )
        pdf_orientation = st.selectbox(
            "PDF page orientation",
            options=("Portrait", "Landscape"),
            key=f"image_page_orientation_{document_id}",
        )

    width = None
    height = None
    percentage = None
    maintain_aspect_ratio = True
    if output_format == "Resize image":
        resize_mode = st.selectbox(
            "Resize by",
            options=("Percentage", "Custom dimensions"),
            key=f"image_resize_mode_{document_id}",
        )
        if resize_mode == "Percentage":
            percentage = st.slider(
                "Resize percentage",
                min_value=1,
                max_value=500,
                value=100,
                key=f"image_resize_percentage_{document_id}",
            )
        else:
            width_column, height_column = st.columns(2)
            with width_column:
                width = st.number_input(
                    "Width in pixels",
                    min_value=1,
                    max_value=40_000_000,
                    value=summary.width,
                    key=f"image_resize_width_{document_id}",
                )
            with height_column:
                height = st.number_input(
                    "Height in pixels",
                    min_value=1,
                    max_value=40_000_000,
                    value=summary.height,
                    key=f"image_resize_height_{document_id}",
                )
            maintain_aspect_ratio = st.checkbox(
                "Maintain aspect ratio",
                value=True,
                key=f"image_resize_aspect_{document_id}",
            )

    return ImageConversionOptions(
        quality=quality,
        background_color=background_color,
        width=width,
        height=height,
        percentage=percentage,
        maintain_aspect_ratio=maintain_aspect_ratio,
        pdf_page_size=pdf_page_size,
        pdf_orientation=pdf_orientation,
    )


def _batch_image_options(
    batch_key: str,
    output_format: str,
    summaries: tuple[ImageSummary, ...],
) -> ImageConversionOptions:
    quality = 90
    if output_format in ("JPG (.jpg)", "WEBP (.webp)"):
        quality = st.slider(
            "Batch image quality",
            min_value=10,
            max_value=100,
            value=90,
            key=f"{batch_key}_quality",
        )

    background_color = "#FFFFFF"
    if any(summary.has_transparency for summary in summaries) and output_format in (
        "JPG (.jpg)",
        "PDF (.pdf)",
        "Combine into one PDF",
    ):
        background_color = st.color_picker(
            "Batch transparency background colour",
            "#FFFFFF",
            key=f"{batch_key}_background",
        )

    pdf_page_size = "A4"
    pdf_orientation = "Portrait"
    if output_format in ("PDF (.pdf)", "Combine into one PDF"):
        pdf_page_size = st.selectbox(
            "Batch PDF page size",
            options=("A4", "Letter"),
            key=f"{batch_key}_page_size",
        )
        pdf_orientation = st.selectbox(
            "Batch PDF page orientation",
            options=("Portrait", "Landscape"),
            key=f"{batch_key}_page_orientation",
        )

    return ImageConversionOptions(
        quality=quality,
        background_color=background_color,
        pdf_page_size=pdf_page_size,
        pdf_orientation=pdf_orientation,
    )


def _display_image_batch(documents: list[UploadedDocument]) -> None:
    image_documents = [
        document
        for document in documents
        if document.extension in IMAGE_EXTENSIONS
    ]
    if not image_documents:
        return

    st.subheader("Batch image conversion")
    document_by_id = {document.id: document for document in image_documents}
    selected_ids = st.multiselect(
        "Choose images to convert together",
        options=list(document_by_id),
        default=list(document_by_id),
        format_func=lambda document_id: document_by_id[document_id].filename,
        key="image_batch_files",
        on_change=clear_image_batch_report,
    )
    selected_documents = [document_by_id[document_id] for document_id in selected_ids]
    if not selected_documents:
        st.info("Select at least one image to prepare a batch conversion.")
        return

    common_formats = set(selected_documents[0].output_formats)
    for document in selected_documents[1:]:
        common_formats.intersection_update(document.output_formats)
    output_options = [
        image_format
        for image_format in IMAGE_BATCH_FORMATS
        if image_format in common_formats
    ]
    if len(selected_documents) > 1:
        output_options.append("Combine into one PDF")
    if not output_options:
        st.info("The selected images do not have a common output format.")
        return

    extension_key = "_".join(sorted({doc.extension[1:] for doc in selected_documents}))
    batch_key = f"image_batch_{extension_key}"
    output_format = st.selectbox(
        "Common output format",
        options=output_options,
        key=f"{batch_key}_format",
        on_change=clear_image_batch_report,
    )
    summaries = tuple(
        summary
        for document in selected_documents
        if isinstance((summary := _image_inspection(document)), ImageSummary)
    )
    options = _batch_image_options(batch_key, output_format, summaries)

    if st.button(
        "Convert selected images",
        key="convert_image_batch",
        icon=":material/transform:",
        type="primary",
    ):
        progress = st.progress(0, text="Preparing image batch")
        items: list[BatchFileItem] = []
        combined_artifacts: tuple[DownloadArtifact, ...] = ()

        if output_format == "Combine into one PDF":
            valid_documents: list[UploadedDocument] = []
            for document in selected_documents:
                inspection = _image_inspection(document)
                if isinstance(inspection, str):
                    items.append(
                        BatchFileItem(document.id, document.filename, inspection)
                    )
                else:
                    valid_documents.append(document)
            if valid_documents:
                try:
                    artifact = convert_image_batch_to_pdf(
                        [
                            (document.filename, document.content)
                            for document in valid_documents
                        ],
                        page_size=options.pdf_page_size,
                        orientation=options.pdf_orientation,
                        background_color=options.background_color,
                        progress_callback=lambda fraction, message: progress.progress(
                            fraction,
                            text=message,
                        ),
                    )
                except ConversionError as error:
                    items.extend(
                        BatchFileItem(
                            document.id,
                            document.filename,
                            str(error),
                        )
                        for document in valid_documents
                    )
                else:
                    combined_artifacts = (artifact,)
                    items.extend(
                        BatchFileItem(document.id, document.filename, None)
                        for document in valid_documents
                    )
        else:
            converted_artifacts: list[DownloadArtifact] = []
            total_documents = len(selected_documents)
            for index, document in enumerate(selected_documents, start=1):
                try:
                    result = convert_document(
                        document.filename,
                        document.content,
                        output_format,
                        image_options=options,
                        progress_callback=lambda fraction, message, index=index: progress.progress(
                            (index - 1 + fraction) / total_documents,
                            text=f"{document.filename}: {message}",
                        ),
                    )
                except ConversionError as error:
                    items.append(
                        BatchFileItem(document.id, document.filename, str(error))
                    )
                else:
                    items.append(
                        BatchFileItem(
                            document.id,
                            document.filename,
                            None,
                            result.files,
                        )
                    )
                    converted_artifacts.extend(result.files)
                progress.progress(
                    index / total_documents,
                    text=f"Processed image {index} of {total_documents}",
                )

            combined_artifacts = tuple(converted_artifacts)

        archive = (
            create_download_archive(
                selected_documents[0].filename,
                combined_artifacts,
                suffix="image_batch",
            )
            if combined_artifacts
            else None
        )
        st.session_state["image_batch_report"] = BatchConversionReport(
            output_format,
            tuple(items),
            combined_artifacts,
            archive,
        )
        progress.progress(1.0, text="Batch processing complete")

    report: BatchConversionReport | None = st.session_state["image_batch_report"]
    if report is not None:
        st.subheader("Image batch results")
        for item_index, item in enumerate(report.items):
            if item.error is not None:
                st.error(f"{item.filename}: {item.error}")
            else:
                st.success(f"{item.filename}: converted successfully")
            for artifact_index, artifact in enumerate(item.artifacts):
                st.download_button(
                    f"Download {artifact.filename}",
                    data=artifact.content,
                    file_name=artifact.filename,
                    mime=artifact.media_type,
                    key=f"image_batch_download_{item_index}_{artifact_index}",
                )
        for artifact_index, artifact in enumerate(report.combined_artifacts):
            if report.output_format == "Combine into one PDF":
                st.download_button(
                    "Download combined image PDF",
                    data=artifact.content,
                    file_name=artifact.filename,
                    mime=artifact.media_type,
                    key=f"image_batch_pdf_{artifact_index}",
                )
        if report.archive is not None:
            st.download_button(
                "Download all successful image outputs (.zip)",
                data=report.archive.content,
                file_name=report.archive.filename,
                mime=report.archive.media_type,
                key="image_batch_archive",
            )


def _display_powerpoint_batch(documents: list[UploadedDocument]) -> None:
    presentations = [
        document for document in documents if document.extension == ".pptx"
    ]
    if not presentations:
        return

    st.subheader("Batch PowerPoint conversion")
    document_by_id = {document.id: document for document in presentations}
    selected_ids = st.multiselect(
        "Choose presentations to convert together",
        options=list(document_by_id),
        default=list(document_by_id),
        format_func=lambda document_id: document_by_id[document_id].filename,
        key="powerpoint_batch_files",
        on_change=clear_powerpoint_batch_report,
    )
    selected_documents = [document_by_id[document_id] for document_id in selected_ids]
    if not selected_documents:
        st.info("Select at least one presentation to prepare a batch conversion.")
        return

    common_formats = set(selected_documents[0].output_formats)
    for document in selected_documents[1:]:
        common_formats.intersection_update(document.output_formats)
    output_options = [
        output_format
        for output_format in selected_documents[0].output_formats
        if output_format in common_formats
    ]
    if not output_options:
        st.info("The selected presentations do not have a common output format.")
        return

    output_format = st.selectbox(
        "Common presentation output format",
        options=output_options,
        key="powerpoint_batch_format",
        on_change=clear_powerpoint_batch_report,
    )
    image_dpi = 150
    quality = 95
    if output_format in IMAGE_ZIP_OUTPUTS:
        image_dpi = st.selectbox(
            "Slide image resolution (DPI)",
            options=IMAGE_RESOLUTIONS,
            index=2,
            key="powerpoint_batch_dpi",
        )
        if output_format == "JPG images (.zip)":
            quality = st.slider(
                "Slide JPG quality",
                min_value=10,
                max_value=100,
                value=95,
                key="powerpoint_batch_quality",
            )

    if st.button(
        "Convert selected presentations",
        key="convert_powerpoint_batch",
        icon=":material/transform:",
        type="primary",
    ):
        progress = st.progress(0, text="Preparing PowerPoint batch")
        items: list[BatchFileItem] = []
        archives: list[DownloadArtifact] = []
        total_documents = len(selected_documents)
        options = ImageConversionOptions(quality=quality)
        for index, document in enumerate(selected_documents, start=1):
            try:
                result = convert_document(
                    document.filename,
                    document.content,
                    output_format,
                    image_dpi=image_dpi,
                    image_options=options,
                    progress_callback=lambda fraction, message, index=index: progress.progress(
                        (index - 1 + fraction) / total_documents,
                        text=f"{document.filename}: {message}",
                    ),
                )
            except ConversionError as error:
                items.append(
                    BatchFileItem(document.id, document.filename, str(error))
                )
            else:
                items.append(
                    BatchFileItem(
                        document.id,
                        document.filename,
                        None,
                        result.files,
                    )
                )
                archives.extend(
                    artifact
                    for artifact in result.files
                )
            progress.progress(
                index / total_documents,
                text=f"Processed presentation {index} of {total_documents}",
            )

        archive = (
            create_download_archive(
                selected_documents[0].filename,
                archives,
                suffix="powerpoint_batch",
            )
            if archives
            else None
        )
        st.session_state["powerpoint_batch_report"] = BatchConversionReport(
            output_format,
            tuple(items),
            (),
            archive,
        )
        progress.progress(1.0, text="Batch processing complete")

    report: BatchConversionReport | None = st.session_state[
        "powerpoint_batch_report"
    ]
    if report is not None:
        st.subheader("PowerPoint batch results")
        for item_index, item in enumerate(report.items):
            if item.error is not None:
                st.error(f"{item.filename}: {item.error}")
            else:
                st.success(f"{item.filename}: converted successfully")
            for artifact_index, artifact in enumerate(item.artifacts):
                label = (
                    "Download all slides (.zip)"
                    if artifact.filename.endswith(".zip")
                    else f"Download {artifact.filename}"
                )
                st.download_button(
                    label,
                    data=artifact.content,
                    file_name=artifact.filename,
                    mime=artifact.media_type,
                    key=f"powerpoint_batch_download_{item_index}_{artifact_index}",
                )
        if report.archive is not None:
            st.download_button(
                "Download all successful PowerPoint outputs (.zip)",
                data=report.archive.content,
                file_name=report.archive.filename,
                mime=report.archive.media_type,
                key="powerpoint_batch_archive",
            )


def display_uploaded_documents() -> None:
    documents: list[UploadedDocument] = st.session_state["uploaded_documents"]
    if not documents:
        st.info("Your uploaded documents will appear here.")
        return

    for document in documents:
        with st.container(border=True):
            details, action = st.columns([4, 1], vertical_alignment="center")
            with details:
                st.markdown(f"**{document.filename}**")
                st.caption(
                    f"{document.extension[1:].upper()} · {document.file_type} · "
                    f"{format_file_size(document.size_bytes)}"
                )
            with action:
                st.button(
                    "Remove",
                    key=f"remove_{document.id}",
                    icon=":material/delete:",
                    type="tertiary",
                    width="stretch",
                    on_click=remove_uploaded_document,
                    args=(document.id,),
                )

            image_summary: ImageSummary | None = None
            available_output_formats = document.output_formats
            powerpoint_summary: PowerPointSummary | None = None
            if document.extension in IMAGE_EXTENSIONS:
                image_inspection = _image_inspection(document)
                if isinstance(image_inspection, str):
                    st.error(f"Could not inspect this image: {image_inspection}")
                    available_output_formats = ()
                else:
                    image_summary = image_inspection
                    st.caption(
                        f"{image_summary.format} · {image_summary.width} × "
                        f"{image_summary.height} px · {image_summary.mode}"
                    )
                    st.image(
                        image_summary.preview,
                        caption="Uploaded image preview",
                        alt=f"Preview of {document.filename}",
                        width=240,
                    )
                    if image_summary.frame_count > 1:
                        st.caption(
                            "This file contains multiple frames; image conversions "
                            "use the first frame."
                        )
            elif document.extension == ".pptx":
                presentation_inspection = _powerpoint_inspection(document)
                if isinstance(presentation_inspection, str):
                    st.error(
                        f"Could not inspect this presentation: "
                        f"{presentation_inspection}"
                    )
                    available_output_formats = ()
                else:
                    powerpoint_summary = presentation_inspection
                    st.caption(
                        f"{powerpoint_summary.slide_count} slides · "
                        f"{powerpoint_summary.width_inches:.2f} × "
                        f"{powerpoint_summary.height_inches:.2f} inches"
                    )
                    st.caption(
                        "Preview includes slide text and tables only; embedded "
                        "images are not OCR-processed."
                    )
                    with st.expander("Extracted text preview"):
                        st.text(powerpoint_summary.text_preview)
                    if find_libreoffice() is None:
                        st.warning(
                            "PDF, PNG, and JPG export requires LibreOffice. "
                            "Install it and make sure soffice is on PATH."
                        )

            worksheet_name: str | None = None
            image_options: ImageConversionOptions | None = None
            if available_output_formats:
                output_format = st.selectbox(
                    "Output format",
                    options=available_output_formats,
                    key=f"output_format_{document.id}",
                    on_change=clear_conversion_result,
                    args=(document.id,),
                )
                if image_summary is not None:
                    image_options = _image_conversion_options(
                        document.id,
                        document.extension,
                        output_format,
                        image_summary,
                    )
                if (
                    powerpoint_summary is not None
                    and output_format in IMAGE_ZIP_OUTPUTS
                ):
                    image_dpi = st.selectbox(
                        "Slide image resolution (DPI)",
                        options=IMAGE_RESOLUTIONS,
                        index=2,
                        key=f"powerpoint_dpi_{document.id}",
                    )
                    if output_format == "JPG images (.zip)":
                        image_quality = st.slider(
                            "Slide JPG quality",
                            min_value=10,
                            max_value=100,
                            value=95,
                            key=f"powerpoint_quality_{document.id}",
                        )
                        image_options = ImageConversionOptions(
                            quality=image_quality
                        )
                inspection: WorkbookSummary | TabularSummary | JsonSummary | str | None = None
                if document.extension in (".xlsx", ".csv", ".json"):
                    inspection = _spreadsheet_inspection(document)
                    _display_spreadsheet_summary(inspection)
                if document.extension == ".xlsx" and output_format == "CSV (.csv)":
                    worksheet_options = (
                        [
                            "All non-empty worksheets",
                            *[sheet.name for sheet in inspection.worksheets],
                        ]
                        if isinstance(inspection, WorkbookSummary)
                        else []
                    )
                    if worksheet_options:
                        selected_worksheet = st.selectbox(
                            "Worksheet",
                            options=worksheet_options,
                            key=f"worksheet_{document.id}",
                            on_change=clear_conversion_result,
                            args=(document.id,),
                        )
                        if selected_worksheet != "All non-empty worksheets":
                            worksheet_name = selected_worksheet
                is_pdf = document.extension == ".pdf"
                image_dpi = 150
                if is_pdf:
                    if output_format in IMAGE_ZIP_OUTPUTS:
                        image_dpi = st.selectbox(
                            "Image resolution (DPI)",
                            options=IMAGE_RESOLUTIONS,
                            index=2,
                            key=f"image_dpi_{document.id}",
                            on_change=clear_conversion_result,
                            args=(document.id,),
                        )
                if st.button(
                    "Convert PDF" if is_pdf else "Convert document",
                    key=(
                        f"convert_pdf_{document.id}"
                        if is_pdf
                        else f"convert_document_{document.id}"
                    ),
                    icon=":material/transform:",
                    type="primary",
                ):
                    st.session_state["conversion_results"].pop(document.id, None)
                    progress = st.progress(
                        0,
                        text=f"Validating {document.file_type.lower()}",
                    )

                    def update_progress(fraction: float, message: str) -> None:
                        progress.progress(fraction, text=message)

                    try:
                        if document.database_document_id:
                            result = convert_document_persistent(
                                document.database_document_id,
                                document.filename,
                                document.content,
                                output_format,
                                image_dpi=image_dpi,
                                image_options=image_options,
                                worksheet_name=worksheet_name,
                                progress_callback=update_progress,
                            )
                        else:
                            result = convert_document(
                                document.filename,
                                document.content,
                                output_format,
                                image_dpi=image_dpi,
                                image_options=image_options,
                                worksheet_name=worksheet_name,
                                progress_callback=update_progress,
                            )
                    except ConversionError as error:
                        progress.empty()
                        st.error(str(error))
                    else:
                        st.session_state["conversion_results"][document.id] = result
                        progress.progress(1.0, text="Conversion complete")

                if document.database_document_id:
                    if st.button(
                        "Convert in background",
                        key=f"convert_background_{document.id}",
                        icon=":material/schedule:",
                        type="secondary",
                    ):
                        payload = {
                            "image_dpi": image_dpi,
                            "worksheet_name": worksheet_name,
                        }
                        if image_options is not None:
                            payload.update(
                                {
                                    "quality": image_options.quality,
                                    "background_color": image_options.background_color,
                                    "pdf_page_size": image_options.pdf_page_size,
                                    "pdf_orientation": image_options.pdf_orientation,
                                }
                            )
                        job = enqueue_background_job(
                            document.database_document_id,
                            document.filename,
                            output_format,
                            payload,
                        )
                        st.success(
                            f"Background job queued: {job.id[:12]} "
                            f"Status: {job.status}"
                        )

                result: ConversionResult | None = st.session_state[
                    "conversion_results"
                ].get(document.id)
                if result is not None:
                    st.success("Conversion complete. Your download is ready.")
                    if (
                        document.extension in IMAGE_EXTENSIONS
                        and output_format == "Compress image"
                    ):
                        output_size = len(result.files[0].content)
                        if output_size < document.size_bytes:
                            reduction = (
                                document.size_bytes - output_size
                            ) / document.size_bytes * 100
                            st.info(
                                f"Size reduced from {format_file_size(document.size_bytes)} "
                                f"to {format_file_size(output_size)} "
                                f"({reduction:.1f}% smaller)."
                            )
                        else:
                            st.warning(
                                "Image compression did not reduce the file size. "
                                "The original upload remains unchanged."
                            )
                    st.caption(
                        "Upload another file above or choose another output format "
                        "to start a new conversion."
                    )
                    for index, artifact in enumerate(result.files):
                        if artifact.filename.endswith(".zip"):
                            label = (
                                "Download all slides (.zip)"
                                if document.extension == ".pptx"
                                else "Download all pages (.zip)"
                            )
                        elif len(result.files) == 1:
                            label = "Download converted file"
                        elif is_pdf:
                            label = f"Download page {index}"
                        else:
                            label = f"Download {artifact.filename}"
                        st.download_button(
                            label,
                            data=artifact.content,
                            file_name=artifact.filename,
                            mime=artifact.media_type,
                            key=f"download_{document.id}_{index}",
                        )
            else:
                st.info(
                    "This file type is recognized, but it has no available output "
                    "formats for this file."
                )
    _display_image_batch(documents)
    _display_powerpoint_batch(documents)


def supported_extensions_label() -> str:
    return ", ".join(sorted(extension[1:] for extension in SUPPORTED_EXTENSIONS))

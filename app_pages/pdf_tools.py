from __future__ import annotations

from collections.abc import Callable, Sequence

import streamlit as st
from streamlit.typing import UploadedFile

from convertx.converters.pdf_converter import PDFConversionError, ProgressCallback
from convertx.services.conversion_service import (
    DownloadArtifact,
    create_download_archive,
    compress_pdf_document,
    merge_pdf_documents,
    remove_pdf_password_document,
    rotate_pdf_document,
    split_pdf_document,
)
from convertx.uploads import (
    MAX_FILE_SIZE_MB,
    MAX_SESSION_UPLOAD_BYTES,
    format_file_size,
)
from convertx.ui_components import tool_header, workflow_steps

PDF_TOOL_OPTIONS = (
    "Merge PDF files",
    "Split PDF pages",
    "Compress PDF",
    "Rotate PDF pages",
    "PDF Password Remover",
)


def clear_pdf_tool_result() -> None:
    operation = st.session_state.get("pdf_tool_operation")
    if operation:
        st.session_state["pdf_tool_results"].pop(operation, None)
        st.session_state["pdf_tool_input_sizes"].pop(operation, None)
        st.session_state["pdf_tool_password_previews"].pop(operation, None)


def show_pdf_tool_result(operation: str) -> None:
    artifacts: tuple[DownloadArtifact, ...] | None = st.session_state[
        "pdf_tool_results"
    ].get(operation)
    if not artifacts:
        return

    st.success("PDF tool completed. Your output is ready to download.")
    if operation == "Compress PDF":
        source_size = st.session_state["pdf_tool_input_sizes"][operation]
        output_size = len(artifacts[0].content)
        st.caption(
            f"Original: {format_file_size(source_size)} · "
            f"Optimized: {format_file_size(output_size)}"
        )
        if output_size >= source_size:
            st.warning(
                "This PDF was already optimized or contains content that could "
                "not be reduced; the output may be larger."
            )

    for index, artifact in enumerate(artifacts, start=1):
        label = (
            f"Download part {index}"
            if len(artifacts) > 1
            else "Download merged PDF"
            if operation == "Merge PDF files"
            else "Download PDF"
        )
        st.download_button(
            label,
            data=artifact.content,
            file_name=artifact.filename,
            mime=artifact.media_type,
            key=f"pdf_tool_download_{operation}_{index}",
        )


def run_pdf_tool(
    operation: str,
    button_label: str,
    convert: Callable[[ProgressCallback], Sequence[DownloadArtifact]],
    *,
    input_size: int = 0,
    disabled: bool = False,
) -> None:
    if st.button(
        button_label,
        key=f"run_pdf_tool_{operation}",
        icon=":material/build:",
        type="primary",
        disabled=disabled,
    ):
        st.session_state["pdf_tool_results"].pop(operation, None)
        st.session_state["pdf_tool_input_sizes"].pop(operation, None)
        progress = st.progress(0, text="Validating PDF")

        def update_progress(fraction: float, message: str) -> None:
            progress.progress(fraction, text=message)

        try:
            artifacts = tuple(convert(update_progress))
            if not artifacts:
                raise PDFConversionError(
                    "The PDF operation did not generate any output files."
                )
        except PDFConversionError as error:
            progress.empty()
            st.error(str(error))
        else:
            st.session_state["pdf_tool_results"][operation] = artifacts
            st.session_state["pdf_tool_input_sizes"][operation] = input_size
            progress.progress(1.0, text="Output ready")

    show_pdf_tool_result(operation)


def _file_bytes(uploaded_file: UploadedFile) -> bytes:
    return uploaded_file.getvalue()


tool_header(
    "PDF tools",
    "Merge, split, compress, rotate or unlock PDF documents with a simple workflow.",
    ("PDF",),
)
workflow_steps(current=1)
st.subheader("Choose a tool")
operation = st.segmented_control(
    "Choose a PDF tool",
    options=PDF_TOOL_OPTIONS,
    default=PDF_TOOL_OPTIONS[0],
    required=True,
    key="pdf_tool_operation",
    on_change=clear_pdf_tool_result,
    width="stretch",
    wrap=True,
)

if operation == "Merge PDF files":
    st.subheader("Merge PDF files")
    st.write("Combine two or more PDFs in the order they are selected.")
    files = st.file_uploader(
        "Choose PDFs to merge",
        type=["pdf"],
        accept_multiple_files=True,
        key="merge_pdf_files",
        max_upload_size=MAX_FILE_SIZE_MB,
        on_change=clear_pdf_tool_result,
    )
    total_size = sum(uploaded_file.size for uploaded_file in files)
    too_large = total_size > MAX_SESSION_UPLOAD_BYTES
    if len(files) < 2:
        st.info("Select at least two PDF files.")
    if too_large:
        st.error("The combined file size must not exceed 100 MB.")
    run_pdf_tool(
        operation,
        "Merge PDFs",
        lambda progress: (
            merge_pdf_documents(
                [(file.name, _file_bytes(file)) for file in files],
                progress,
            ),
        ),
        input_size=total_size,
        disabled=len(files) < 2 or too_large,
    )

elif operation == "Split PDF pages":
    st.subheader("Split PDF pages")
    st.write(
        "Enter one or more 1-based page ranges. Each comma-separated range "
        "becomes a separate PDF, for example `1-3,5`."
    )
    uploaded_file = st.file_uploader(
        "Choose a PDF to split",
        type=["pdf"],
        key="split_pdf_file",
        max_upload_size=MAX_FILE_SIZE_MB,
        on_change=clear_pdf_tool_result,
    )
    page_ranges = st.text_input(
        "Page ranges",
        placeholder="1-3,5",
        key="split_pdf_ranges",
        on_change=clear_pdf_tool_result,
    )
    if uploaded_file is None:
        st.info("Choose a PDF before splitting.")
    run_pdf_tool(
        operation,
        "Split PDF",
        lambda progress: split_pdf_document(
            uploaded_file.name,
            _file_bytes(uploaded_file),
            page_ranges,
            progress,
        ),
        input_size=uploaded_file.size if uploaded_file else 0,
        disabled=uploaded_file is None,
    )

elif operation == "Compress PDF":
    st.subheader("Compress PDF")
    st.write(
        "Optimize PDF image resolution and internal streams. The output size "
        "depends on the source document."
    )
    uploaded_file = st.file_uploader(
        "Choose a PDF to compress",
        type=["pdf"],
        key="compress_pdf_file",
        max_upload_size=MAX_FILE_SIZE_MB,
        on_change=clear_pdf_tool_result,
    )
    if uploaded_file is None:
        st.info("Choose a PDF before compressing.")
    run_pdf_tool(
        operation,
        "Compress PDF",
        lambda progress: (
            compress_pdf_document(
                uploaded_file.name,
                _file_bytes(uploaded_file),
                progress,
            ),
        ),
        input_size=uploaded_file.size if uploaded_file else 0,
        disabled=uploaded_file is None,
    )

elif operation == "PDF Password Remover":
    st.subheader("PDF Password Remover")
    st.write(
        "Unlock PDFs you are authorized to access. The password is used only "
        "for this processing request and is never saved or logged."
    )
    uploaded_files = st.file_uploader(
        "Choose password-protected PDFs",
        type=["pdf"],
        accept_multiple_files=True,
        key="pdf_password_remover_files",
        max_upload_size=MAX_FILE_SIZE_MB,
        on_change=clear_pdf_tool_result,
    )
    password = st.text_input(
        "PDF password",
        type="password",
        key="pdf_password_remover_password",
        placeholder="Enter the password supplied for this PDF",
        on_change=clear_pdf_tool_result,
    )
    total_size = sum(uploaded_file.size for uploaded_file in uploaded_files)
    too_large = total_size > MAX_SESSION_UPLOAD_BYTES
    if too_large:
        st.error("The combined file size must not exceed 100 MB.")
    if not uploaded_files:
        st.info("Choose at least one PDF before unlocking.")
    if uploaded_files and not password:
        st.caption("Enter the PDF password to enable unlocking.")

    if st.button(
        "Unlock PDF" if len(uploaded_files) == 1 else "Unlock PDFs",
        key="run_pdf_tool_PDF Password Remover",
        type="primary",
        disabled=not uploaded_files or not password or too_large,
    ):
        st.session_state["pdf_tool_results"].pop(operation, None)
        st.session_state["pdf_tool_password_previews"].pop(operation, None)
        progress = st.progress(
            0,
            text=f"Unlocking 1 PDF"
            if len(uploaded_files) == 1
            else f"Unlocking {len(uploaded_files)} PDFs",
        )
        successes: list[DownloadArtifact] = []
        previews: dict[str, object] = {}
        failures: list[str] = []

        for index, uploaded_file in enumerate(uploaded_files, start=1):
            def update_progress(fraction: float, message: str) -> None:
                overall = (index - 1 + fraction) / max(1, len(uploaded_files))
                progress.progress(overall, text=message)

            try:
                artifact, preview = remove_pdf_password_document(
                    uploaded_file.name,
                    _file_bytes(uploaded_file),
                    password,
                    update_progress,
                )
                successes.append(artifact)
                previews[uploaded_file.name] = preview
            except PDFConversionError as error:
                failures.append(f"{uploaded_file.name}: {error}")

        progress.progress(
            1.0,
            text="PDF unlocking complete",
        )
        st.session_state["pdf_tool_results"][operation] = tuple(successes)
        st.session_state["pdf_tool_password_previews"][operation] = previews
        for failure in failures:
            st.error(failure)

    artifacts = st.session_state["pdf_tool_results"].get(operation)
    if artifacts:
        st.success(
            "Password removal complete. The unlocked PDF files are ready."
        )
        if len(artifacts) > 1:
            archive = create_download_archive(
                "unlocked_pdfs",
                artifacts,
                suffix="unlocked_batch",
            )
            st.download_button(
                "Download all unlocked PDFs (.zip)",
                data=archive.content,
                file_name=archive.filename,
                mime=archive.media_type,
                key="pdf_password_remover_batch_download",
            )

        previews = st.session_state["pdf_tool_password_previews"].get(
            operation,
            {},
        )
        for index, artifact in enumerate(artifacts, start=1):
            preview = next(
                (
                    value
                    for filename, value in previews.items()
                    if artifact.filename.startswith(filename.rsplit(".", 1)[0])
                ),
                None,
            )
            with st.container(border=True):
                st.markdown(f"**Unlocked PDF {index}: {artifact.filename}**")
                if preview is not None:
                    st.caption(f"Preview: {preview.page_count} page(s)")
                    st.text(preview.text_preview)
                st.download_button(
                    "Download unlocked PDF",
                    data=artifact.content,
                    file_name=artifact.filename,
                    mime=artifact.media_type,
                    key=f"pdf_password_remover_download_{index}",
                )

else:
    st.subheader("Rotate PDF pages")
    st.write("Rotate every page or only the pages in the selected ranges.")
    uploaded_file = st.file_uploader(
        "Choose a PDF to rotate",
        type=["pdf"],
        key="rotate_pdf_file",
        max_upload_size=MAX_FILE_SIZE_MB,
        on_change=clear_pdf_tool_result,
    )
    degrees = st.selectbox(
        "Rotation",
        options=(90, 180, 270),
        format_func=lambda value: f"{value}° clockwise",
        key="rotate_pdf_degrees",
        on_change=clear_pdf_tool_result,
    )
    page_ranges = st.text_input(
        "Page ranges (optional)",
        placeholder="Leave blank to rotate every page",
        key="rotate_pdf_ranges",
        help="Use 1-based ranges such as 1,3-5.",
        on_change=clear_pdf_tool_result,
    )
    if uploaded_file is None:
        st.info("Choose a PDF before rotating.")
    run_pdf_tool(
        operation,
        "Rotate PDF pages",
        lambda progress: (
            rotate_pdf_document(
                uploaded_file.name,
                _file_bytes(uploaded_file),
                degrees,
                page_ranges,
                progress,
            ),
        ),
        input_size=uploaded_file.size if uploaded_file else 0,
        disabled=uploaded_file is None,
    )

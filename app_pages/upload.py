import streamlit as st

from convertx.uploads import (
    MAX_FILE_SIZE_MB,
    display_upload_messages,
    display_uploaded_documents,
    ingest_uploaded_files,
    supported_extensions_label,
)
from convertx.ui_components import tool_header, workflow_steps


tool_header(
    "Document converter",
    "Upload a supported document, choose a format, preview it and download the result.",
    ("PDF", "DOCX", "XLSX", "CSV", "PPTX", "TXT", "JSON", "Images"),
)
workflow_steps(current=1)
st.subheader("Upload")
upload_widget_key = f"document_uploader_{st.session_state['upload_widget_version']}"
st.file_uploader(
    f"Choose documents (up to {MAX_FILE_SIZE_MB} MB each)",
    accept_multiple_files=True,
    key=upload_widget_key,
    max_upload_size=MAX_FILE_SIZE_MB,
    help=(
        f"Supported file extensions: {supported_extensions_label()}. "
        "Uploads are kept in memory for this session."
    ),
    on_change=ingest_uploaded_files,
    args=(upload_widget_key,),
)

display_upload_messages()
st.subheader("Your files")
display_uploaded_documents()

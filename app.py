import streamlit as st
from convertx.storage.database import initialize_database
from convertx.logging_setup import configure_logging


initialize_database()
logger = configure_logging()
logger.info("application startup", extra={"event": "startup"})


st.set_page_config(
    page_title="ConvertX AI",
    page_icon=":material/swap_horiz:",
    layout="wide",
)

st.session_state.setdefault("uploaded_documents", [])
st.session_state.setdefault("upload_messages", [])
st.session_state.setdefault("upload_widget_version", 0)
st.session_state.setdefault("conversion_results", {})
st.session_state.setdefault("spreadsheet_inspections", {})
st.session_state.setdefault("image_inspections", {})
st.session_state.setdefault("image_batch_report", None)
st.session_state.setdefault("powerpoint_inspections", {})
st.session_state.setdefault("powerpoint_batch_report", None)
st.session_state.setdefault("pdf_tool_results", {})
st.session_state.setdefault("pdf_tool_input_sizes", {})
st.session_state.setdefault("pdf_tool_password_previews", {})

with st.sidebar:
    st.markdown("## :material/swap_horiz: ConvertX AI")
    st.caption("Your workspace for document conversion")

pages = {
    "Workspace": [
        st.Page(
            "app_pages/dashboard.py",
            title="Dashboard",
            icon=":material/dashboard:",
            help="See your uploaded files, supported formats, and recent activity.",
            default=True,
        ),
        st.Page(
            "app_pages/upload.py",
            title="Upload document",
            icon=":material/upload_file:",
            help="Upload documents, review file details, and choose an output format.",
        ),
        st.Page(
            "app_pages/pdf_tools.py",
            title="PDF tools",
            icon=":material/picture_as_pdf:",
            help="Merge, split, compress, or rotate uploaded PDF files.",
        ),
        st.Page(
            "app_pages/document_translator.py",
            title="Document Translator",
            icon=":material/translate:",
            help="Translate PDF, Word, PowerPoint, Excel, text, and CSV documents.",
        ),
        st.Page(
            "app_pages/images_to_pdf.py",
            title="Images to PDF",
            icon=":material/photo_library:",
            help="Combine multiple images into one downloadable PDF.",
        ),
    ],
    "Library": [
        st.Page(
            "app_pages/history.py",
            title="Conversion history",
            icon=":material/history:",
            help="Review completed conversions. Conversion history becomes available in a later phase.",
        ),
        st.Page(
            "app_pages/settings.py",
            title="Settings",
            icon=":material/settings:",
            help="Review appearance, supported formats, and upload limits.",
        ),
    ],
}

page = st.navigation(pages, position="sidebar")
page.run()

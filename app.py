import streamlit as st
from convertx.storage.database import initialize_database
from convertx.logging_setup import configure_logging
from convertx.ui_components import render_app_footer, search_tools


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
st.session_state.setdefault("recent_tools", [])

with st.sidebar:
    st.markdown("## :material/swap_horiz: ConvertX AI")
    st.caption("Document tools, made simple")
    tool_query = st.text_input(
        "Search tools",
        type="search",
        key="global_tool_search",
        label_visibility="collapsed",
        placeholder="Search PDF, Word, images...",
    )
    if tool_query.strip():
        matches = search_tools(tool_query)
        if matches:
            for tool in matches[:6]:
                st.page_link(
                    tool.page,
                    label=tool.name,
                    icon=tool.icon,
                    help=tool.description,
                )
        else:
            st.caption("No matching tools")

pages = {
    "Workspace": [
        st.Page(
            "app_pages/dashboard.py",
            title="Dashboard",
            icon=":material/dashboard:",
            help="See your uploaded files, supported formats, and recent activity.",
            default=True,
        ),
    ],
    "PDF tools": [
        st.Page(
            "app_pages/pdf_tools.py",
            title="PDF tools",
            icon=":material/picture_as_pdf:",
            help="Merge, split, compress, rotate or unlock PDF documents.",
        ),
    ],
    "Image tools": [
        st.Page(
            "app_pages/images_to_pdf.py",
            title="Images to PDF",
            icon=":material/photo_library:",
            help="Combine multiple images into one downloadable PDF.",
        ),
        st.Page(
            "app_pages/background_remover.py",
            title="Background Remover",
            icon=":material/auto_awesome:",
            help="Remove backgrounds from images locally with AI.",
        ),
    ],
    "Document tools": [
        st.Page(
            "app_pages/upload.py",
            title="Document converter",
            icon=":material/upload_file:",
            help="Upload documents, review file details, and choose an output format.",
        ),
        st.Page(
            "app_pages/document_translator.py",
            title="Document Translator",
            icon=":material/translate:",
            help="Translate PDF, Word, PowerPoint, Excel, text, and CSV documents.",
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
page_title = getattr(page, "title", "")
if page_title and page_title != "Dashboard":
    recent = [
        title
        for title in st.session_state["recent_tools"]
        if title != page_title
    ]
    st.session_state["recent_tools"] = [page_title, *recent][:5]
page.run()
render_app_footer()

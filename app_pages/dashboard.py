import streamlit as st
from sqlalchemy import select, func

from convertx.storage.database import database_session
from convertx.storage.models import Conversion
from convertx.storage.persistent_storage import (
    database_statistics,
    recent_conversions,
)
from convertx.uploads import (
    MAX_FILE_SIZE_MB,
    ingest_uploaded_files,
)
from convertx.ui_components import (
    TOOLS,
    favorite_tools,
    search_tools,
    set_favorite_tools,
)


stats = database_statistics()
st.title("Welcome to ConvertX AI", icon=":material/dashboard:")
st.caption(
    "Convert, combine, translate and manage documents in one secure workspace."
)

st.subheader("Search tools")
tool_query = st.text_input(
    "Search tools",
    key="dashboard_tool_search",
    type="search",
    label_visibility="collapsed",
    placeholder="Search PDF to Word, combine images, translate document...",
)
if tool_query.strip():
    matches = search_tools(tool_query)
    if matches:
        with st.container(border=True):
            for tool in matches[:8]:
                st.page_link(
                    tool.page,
                    label=f"{tool.name}",
                    icon=tool.icon,
                    help=tool.description,
                )
    else:
        st.caption("No tools match this search.")

st.subheader("Workspace overview")
with st.container(horizontal=True):
    st.metric(
        "Files processed",
        stats["uploaded_documents"],
        border=True,
        height="stretch",
    )
    st.metric(
        "Successful conversions",
        stats["successful_conversions"],
        border=True,
        height="stretch",
    )
    st.metric(
        "Failed conversions",
        stats["failed_conversions"],
        border=True,
        height="stretch",
    )
    st.metric(
        "Storage used",
        f"{stats['storage_used'] / (1024 * 1024):.1f} MB",
        border=True,
        height="stretch",
    )

st.subheader("Upload a document")
dashboard_uploader_key = "dashboard_document_uploader"
st.file_uploader(
    f"Choose files up to {MAX_FILE_SIZE_MB} MB each",
    accept_multiple_files=True,
    type=[
        "pdf",
        "docx",
        "xlsx",
        "csv",
        "pptx",
        "txt",
        "json",
        "jpg",
        "jpeg",
        "png",
        "webp",
        "bmp",
        "tif",
        "tiff",
    ],
    max_upload_size=MAX_FILE_SIZE_MB,
    key=dashboard_uploader_key,
    help="Supported documents and images appear in the upload workspace.",
    on_change=ingest_uploaded_files,
    args=(dashboard_uploader_key,),
)
with st.container(horizontal=True):
    st.page_link(
        "app_pages/upload.py",
        label="Open upload workspace",
        icon=":material/upload_file:",
    )
    st.page_link(
        "app_pages/history.py",
        label="Open conversion history",
        icon=":material/history:",
    )

st.subheader("Popular tools")
popular_ids = (
    "pdf-tools",
    "images-to-pdf",
    "document-translator",
    "pdf-to-word",
)
popular_tools = [tool for tool in TOOLS if tool.id in popular_ids]
selected_favorites = favorite_tools()
with st.grid("auto", min_column_width=220, border=True, row_height=190):
    for tool in popular_tools:
        with st.container():
            st.markdown(f"### {tool.name}")
            st.caption(tool.description)
            st.page_link(
                tool.page,
                label="Open tool",
                icon=tool.icon,
            )
            is_favorite = tool.id in selected_favorites
            favorite_value = st.toggle(
                "Favourite",
                value=is_favorite,
                key=f"favorite_{tool.id}",
            )
            if favorite_value and tool.id not in selected_favorites:
                selected_favorites.append(tool.id)
                set_favorite_tools(selected_favorites)
            elif not favorite_value and tool.id in selected_favorites:
                selected_favorites.remove(tool.id)
                set_favorite_tools(selected_favorites)

st.subheader("Recent tools")
recent_titles = st.session_state["recent_tools"]
if recent_titles:
    recent_tools = [
        tool
        for tool in TOOLS
        if tool.name in recent_titles
    ]
    if recent_tools:
        with st.container(horizontal=True):
            for tool in recent_tools[:5]:
                st.page_link(
                    tool.page,
                    label=tool.name,
                    icon=tool.icon,
                )
else:
    st.caption("Tools you use will appear here.")

st.subheader("Recently processed")
recent_rows = recent_conversions(5)
if recent_rows:
    for conversion, document in recent_rows:
        with st.container(border=True):
            st.markdown(f"**{document.original_filename}**")
            st.caption(
                f"{conversion.input_format} → {conversion.output_format} · "
                f"{conversion.status}"
            )
else:
    st.info("No conversions have been recorded yet.")

st.subheader("Most frequent output formats")
with database_session() as session:
    format_rows = session.execute(
        select(
            Conversion.output_format,
            func.count(Conversion.id),
        )
        .group_by(Conversion.output_format)
        .order_by(func.count(Conversion.id).desc())
        .limit(5)
    ).all()
if format_rows:
    for output_format, count in format_rows:
        st.write(f"**{output_format}:** {count}")
else:
    st.info("Conversion format statistics will appear after conversions.")

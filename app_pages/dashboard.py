import streamlit as st
from sqlalchemy import select, func

from convertx.files import UploadedDocument
from convertx.storage.database import database_session
from convertx.storage.models import Conversion
from convertx.storage.persistent_storage import (
    database_statistics,
    recent_conversions,
)


documents: list[UploadedDocument] = st.session_state["uploaded_documents"]
stats = database_statistics()
completed_conversions = stats["successful_conversions"]
st.title("Dashboard", icon=":material/dashboard:")
st.caption("A clear overview of your document workspace.")

with st.container(horizontal=True):
    st.metric("Files uploaded", stats["uploaded_documents"], border=True)
    st.metric("Conversions completed", completed_conversions, border=True)
    st.metric("Failed conversions", stats["failed_conversions"], border=True)
    st.metric(
        "Storage used",
        f"{stats['storage_used'] / (1024 * 1024):.1f} MB",
        border=True,
    )

st.subheader("Start with a document")
with st.container(border=True):
    st.markdown("### Upload and prepare")
    st.write(
        "Upload PDF, Word, Excel, CSV, JSON, or text documents and choose from "
        "the conversion formats available for each file."
    )
    st.page_link(
        "app_pages/upload.py",
        label="Upload documents",
        icon=":material/upload_file:",
    )
    st.page_link(
        "app_pages/pdf_tools.py",
        label="Open PDF tools",
        icon=":material/picture_as_pdf:",
    )

st.subheader("Recent conversions")
recent_rows = recent_conversions(5)
if recent_rows:
    for conversion, document in recent_rows:
        st.markdown(
            f"**{document.original_filename}**  \n"
            f"{conversion.input_format} → {conversion.output_format} · "
            f"{conversion.status}"
        )
else:
    st.info("No conversions have been recorded yet.")

st.subheader("Most frequent formats")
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

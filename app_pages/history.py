import streamlit as st
from datetime import date, datetime, time, timezone

import pandas as pd

from convertx.storage.models import Artifact, Conversion
from convertx.storage.database import database_session
from convertx.storage.persistent_storage import (
    delete_conversion,
    read_artifact,
    search_conversions,
)
from sqlalchemy import select


st.title("Conversion history", icon=":material/history:")
st.caption("A record of completed document conversions.")

with st.container(horizontal=True):
    search = st.text_input(
        "Search filename",
        key="history_search",
        placeholder="Type part of a filename",
    )
    status = st.selectbox(
        "Status",
        options=("All", "completed", "failed", "processing"),
        key="history_status",
    )
    page_size = st.selectbox(
        "Rows per page",
        options=(10, 20, 50),
        index=1,
        key="history_page_size",
    )

with st.container(horizontal=True):
    date_from = st.date_input("From date", value=None, key="history_date_from")
    date_to = st.date_input("To date", value=None, key="history_date_to")

with database_session() as session:
    input_formats = [
        value
        for value in session.scalars(
            select(Conversion.input_format).distinct()
        )
        if value
    ]
    output_formats = [
        value
        for value in session.scalars(
            select(Conversion.output_format).distinct()
        )
        if value
    ]

input_format = st.selectbox(
    "Input format",
    options=("All", *sorted(set(input_formats))),
    key="history_input_format",
)
output_format = st.selectbox(
    "Output format",
    options=("All", *sorted(set(output_formats))),
    key="history_output_format",
)

date_from_datetime = (
    datetime.combine(date_from, time.min, tzinfo=timezone.utc)
    if date_from
    else None
)
date_to_datetime = (
    datetime.combine(date_to, time.max, tzinfo=timezone.utc)
    if date_to
    else None
)

page = st.session_state.setdefault("history_page", 1)
rows, total = search_conversions(
    search=search,
    input_format="" if input_format == "All" else input_format,
    output_format="" if output_format == "All" else output_format,
    status="" if status == "All" else status,
    date_from=date_from_datetime,
    date_to=date_to_datetime,
    offset=(page - 1) * page_size,
    limit=page_size,
)

if not rows:
    st.info("No conversion records match the current filters.")
else:
    table_rows = []
    for conversion, document in rows:
        table_rows.append(
            {
                "Conversion ID": conversion.id,
                "Filename": document.original_filename,
                "Input": conversion.input_format,
                "Output": conversion.output_format,
                "Date": conversion.start_timestamp,
                "Size": document.file_size,
                "Status": conversion.status,
            }
        )
    dataframe = pd.DataFrame(table_rows)
    st.dataframe(
        dataframe,
        hide_index=True,
        alt="Conversion history records",
        column_config={
            "Size": st.column_config.NumberColumn(
                "Size",
                format="compact",
            ),
            "Date": st.column_config.DatetimeColumn(
                "Conversion date",
                format="MMM DD, YYYY HH:mm",
            ),
        },
        width="stretch",
    )

    for conversion, document in rows:
        with st.container(border=True):
            st.markdown(f"**{document.original_filename}**")
            st.caption(
                f"{conversion.input_format} → {conversion.output_format} · "
                f"{conversion.status}"
            )
            if conversion.status == "failed":
                st.error(conversion.error_message or "Conversion failed.")

            artifact_column, delete_column = st.columns(2)
            with artifact_column:
                with database_session() as session:
                    artifacts = list(
                        session.scalars(
                            select(Artifact).where(
                                Artifact.conversion_id == conversion.id
                            ).order_by(Artifact.creation_timestamp)
                        )
                    )
                for artifact_index, artifact in enumerate(artifacts):
                    downloaded = read_artifact(artifact.id)
                    if downloaded is None:
                        st.warning(
                            f"{artifact.generated_filename} is missing from storage."
                        )
                    else:
                        filename, content, mime_type = downloaded
                        st.download_button(
                            f"Download {filename}",
                            data=content,
                            file_name=filename,
                            mime=mime_type,
                            key=f"history_download_{artifact.id}_{artifact_index}",
                        )
            with delete_column:
                if st.button(
                    "Delete conversion",
                    key=f"history_delete_{conversion.id}",
                    icon=":material/delete:",
                    type="tertiary",
                ):
                    if delete_conversion(conversion.id):
                        st.success("Conversion record and available artifacts deleted.")
                        st.rerun()

total_pages = max(1, (total + page_size - 1) // page_size)
st.caption(f"Page {page} of {total_pages} · {total} records")
previous_column, next_column = st.columns(2)
with previous_column:
    if st.button("Previous", disabled=page <= 1, key="history_previous"):
        st.session_state.history_page = max(1, page - 1)
        st.rerun()
with next_column:
    if st.button(
        "Next",
        disabled=page >= total_pages,
        key="history_next",
    ):
        st.session_state.history_page = min(total_pages, page + 1)
        st.rerun()

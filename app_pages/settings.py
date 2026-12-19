import streamlit as st
from pathlib import Path

from convertx.files import SUPPORTED_EXTENSIONS
from convertx.uploads import MAX_FILE_SIZE_MB, MAX_SESSION_UPLOAD_BYTES
from convertx.storage.persistent_storage import (
    cleanup_temporary_files,
    create_database_backup,
    restore_database_backup,
    cleanup_expired_storage,
    get_setting,
    set_setting,
)
from config import RETENTION_DAYS
from convertx.storage.persistent_storage import application_health
from convertx.jobs.job_manager import (
    list_background_jobs,
    recover_abandoned_jobs,
)


st.title("Settings", icon=":material/settings:")
st.caption("Review the current appearance and upload behavior.")

st.subheader("Personal preferences")
appearance_default = get_setting("appearance_preference", "System default")
quality_default = get_setting("default_output_quality", "Balanced")
processing_default = get_setting("processing_mode", "Validate before processing")

with st.container(border=True):
    appearance = st.selectbox(
        "Appearance",
        options=("System default", "Light", "Dark"),
        index=("System default", "Light", "Dark").index(appearance_default)
        if appearance_default in ("System default", "Light", "Dark")
        else 0,
        key="settings_appearance_preference",
    )
    st.caption(
        "Light and dark themes are supported. Use the Streamlit menu for the "
        "immediate appearance toggle; your preference is saved below."
    )
    output_quality = st.selectbox(
        "Default output quality",
        options=("High", "Balanced", "Small file size"),
        index=("High", "Balanced", "Small file size").index(quality_default)
        if quality_default in ("High", "Balanced", "Small file size")
        else 1,
        key="settings_output_quality",
    )
    processing_mode = st.selectbox(
        "File processing preference",
        options=("Validate before processing", "Ask before retry"),
        index=0 if processing_default == "Validate before processing" else 1,
        key="settings_processing_mode",
    )
    if st.button(
        "Save preferences",
        icon=":material/save:",
        type="primary",
        key="save_personal_preferences",
    ):
        set_setting("appearance_preference", appearance)
        set_setting("default_output_quality", output_quality)
        set_setting("processing_mode", processing_mode)
        st.success("Personal preferences saved.")

st.subheader("Upload limits")
st.write(f"Maximum file size: **{MAX_FILE_SIZE_MB} MB per file**")
st.write(
    "Maximum combined upload size: "
    f"**{MAX_SESSION_UPLOAD_BYTES // (1024 * 1024)} MB per session**"
)
st.caption("Uploaded file contents stay in session memory and are not saved to disk.")

st.subheader("Recognized formats")
st.write(", ".join(sorted(extension[1:].upper() for extension in SUPPORTED_EXTENSIONS)))
st.caption(
    "PDF, Word, Excel, CSV, JSON, image, and PowerPoint conversions are supported."
)

st.subheader("Database storage")
st.write("SQLite database: **convertx.db**")
st.write("Uploaded and converted files are stored outside the database.")

st.subheader("Application health")
health = application_health()
with st.container(horizontal=True):
    st.metric("Application", health["application_status"], border=True)
    st.metric("Database", health["database_status"], border=True)
    st.metric("Storage", health["storage_status"], border=True)
st.metric(
    "Available disk",
    f"{health['disk_free'] / (1024**3):.1f} GB",
    border=True,
)
st.write(
    f"Conversions: **{health['total_conversions']}** · "
    f"Failed: **{health['failed_conversions']}** · "
    f"Average duration: **{health['average_duration']:.3f} seconds**"
)
st.caption(
    f"Missing artifact files: {health['missing_artifacts']} · "
    f"Orphaned storage files: {health['orphaned_files']}"
)

st.subheader("Background jobs")
if st.button("Recover abandoned jobs", key="recover_abandoned_jobs"):
    recovered = recover_abandoned_jobs()
    st.success(f"Recovered {recovered} abandoned job(s).")
jobs = list_background_jobs()
if jobs:
    for job in jobs[:10]:
        st.write(
            f"{job.id[:10]} · **{job.status}** · "
            f"{job.progress:.0%}"
        )
else:
    st.info("No background jobs have been created.")

if st.button(
    "Create database backup",
    icon=":material/database:",
    type="primary",
):
    backup_path, backup_name = create_database_backup()
    st.success(f"Backup created: {backup_name}")
    st.download_button(
        "Download database backup",
        data=backup_path.read_bytes(),
        file_name=backup_name,
        mime="application/vnd.sqlite3",
        key="download_database_backup",
    )

restore_upload = st.file_uploader(
    "Restore a validated database backup",
    type=["db"],
    key="restore_database_backup",
)
if restore_upload is not None:
    if st.button("Restore selected backup", key="run_database_restore"):
        restore_path = Path("storage") / "backups" / "restore-upload.db"
        restore_path.parent.mkdir(parents=True, exist_ok=True)
        restore_path.write_bytes(restore_upload.getvalue())
        try:
            restore_database_backup(restore_path)
        except (OSError, RuntimeError, ValueError) as error:
            st.error(str(error))
        else:
            st.success(
                "Database restored successfully. Restart the application "
                "to ensure all connections reopen cleanly."
            )

st.subheader("Storage cleanup")
retention_default = int(get_setting("retention_days", str(RETENTION_DAYS)))
retention_days = st.number_input(
    "Retention period (days)",
    min_value=1,
    max_value=3650,
    value=retention_default,
    key="retention_days",
)
if st.button("Save retention policy", key="save_retention_policy"):
    set_setting("retention_days", str(retention_days))
    st.success("Retention policy saved.")
if st.button(
    "Clean abandoned temporary files",
    icon=":material/delete_sweep:",
):
    removed = cleanup_temporary_files()
    if removed:
        st.success(f"Removed {removed} abandoned temporary item(s).")
    else:
        st.info("No abandoned temporary items were found.")

if st.button(
    "Apply retention policy",
    icon=":material/event_busy:",
):
    removed = cleanup_expired_storage(int(retention_days))
    if removed:
        st.success(f"Removed {removed} expired document record(s) and files.")
    else:
        st.info("No expired document records were found.")

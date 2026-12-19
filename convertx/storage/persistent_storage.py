from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import mimetypes
from pathlib import Path
from shutil import copy2
import sqlite3
from uuid import uuid4
import psutil

from sqlalchemy import delete, func, select

from config import (
    BACKUPS_DIR,
    CONVERTED_DIR,
    RETENTION_DAYS,
    STORAGE_ROOT,
    TEMP_DIR,
    UPLOADS_DIR,
)
from config import DATABASE_PATH
from convertx.storage.database import database_session, engine
from convertx.storage.models import Artifact, Conversion, Document, Setting


def _safe_filename(filename: str) -> str:
    return Path(str(filename).replace("\\", "/")).name


def _unique_path(directory: Path, content: bytes, preferred_extension: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    stem = uuid4().hex
    extension = preferred_extension.lower().lstrip(".")
    return directory / f"{stem}.{extension}" if extension else directory / stem


def _mime_type(filename: str, default: str = "application/octet-stream") -> str:
    mime_type, _ = mimetypes.guess_type(filename)
    return mime_type or default


def _duration_seconds(start: datetime, end: datetime) -> float:
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    else:
        start = start.astimezone(timezone.utc)
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    else:
        end = end.astimezone(timezone.utc)
    return max(0.0, (end - start).total_seconds())


def save_uploaded_document(
    original_filename: str,
    content: bytes,
    validation_status: str = "valid",
) -> Document:
    if not content:
        raise ValueError("The upload is empty.")

    safe_name = _safe_filename(original_filename)
    extension = Path(safe_name).suffix.lower().lstrip(".")
    destination = _unique_path(UPLOADS_DIR, content, extension)
    destination.write_bytes(content)

    with database_session() as session:
        document = Document(
            original_filename=safe_name,
            file_extension=f".{extension}" if extension else "",
            mime_type=_mime_type(safe_name),
            file_size=len(content),
            storage_location=str(destination.resolve()),
            validation_status=validation_status,
            sha256=sha256(content).hexdigest(),
        )
        session.add(document)
        session.flush()
        session.refresh(document)
        result = Document(
            id=document.id,
            original_filename=document.original_filename,
            file_extension=document.file_extension,
            mime_type=document.mime_type,
            file_size=document.file_size,
            upload_timestamp=document.upload_timestamp,
            storage_location=document.storage_location,
            validation_status=document.validation_status,
            sha256=document.sha256,
        )
    return result


def get_document(document_id: str) -> Document | None:
    with database_session() as session:
        document = session.scalar(select(Document).where(Document.id == document_id))
        if document is None:
            return None
        session.expunge(document)
        return document


def read_document(document_id: str) -> tuple[str, bytes] | None:
    document = get_document(document_id)
    if document is None:
        return None
    path = Path(document.storage_location)
    if not path.is_file():
        return None
    return document.original_filename, path.read_bytes()


def create_conversion(
    document_id: str,
    input_format: str,
    output_format: str,
) -> Conversion:
    with database_session() as session:
        conversion = Conversion(
            document_id=document_id,
            input_format=input_format,
            output_format=output_format,
            status="processing",
            progress=0.0,
        )
        session.add(conversion)
        session.flush()
        session.refresh(conversion)
        detached = Conversion(
            id=conversion.id,
            document_id=conversion.document_id,
            input_format=conversion.input_format,
            output_format=conversion.output_format,
            status=conversion.status,
            progress=conversion.progress,
            start_timestamp=conversion.start_timestamp,
        )
    return detached


def update_conversion_progress(
    conversion_id: str,
    fraction: float,
    status: str = "processing",
) -> None:
    with database_session() as session:
        conversion = session.get(Conversion, conversion_id)
        if conversion is not None:
            conversion.progress = max(0.0, min(1.0, fraction))
            conversion.status = status


def complete_conversion(
    conversion_id: str,
    artifacts: list[tuple[str, str, bytes]],
) -> Conversion:
    if not artifacts:
        raise ValueError("A completed conversion must contain at least one artifact.")

    start_time: datetime
    completed: Conversion
    with database_session() as session:
        conversion = session.get(Conversion, conversion_id)
        if conversion is None:
            raise ValueError("Conversion record does not exist.")

        conversion.status = "completed"
        conversion.progress = 1.0
        conversion.completion_timestamp = datetime.now(timezone.utc)
        start_time = conversion.start_timestamp
        conversion.processing_duration = max(
            0.0,
            _duration_seconds(start_time, conversion.completion_timestamp),
        )

        for generated_filename, output_format, content in artifacts:
            if not content:
                raise ValueError("An artifact is empty.")
            safe_name = _safe_filename(generated_filename)
            extension = Path(safe_name).suffix.lower().lstrip(".")
            destination = _unique_path(CONVERTED_DIR, content, extension)
            destination.write_bytes(content)
            session.add(
                Artifact(
                    conversion_id=conversion.id,
                    generated_filename=safe_name,
                    output_format=output_format,
                    file_size=len(content),
                    storage_location=str(destination.resolve()),
                )
            )

        session.flush()
        session.refresh(conversion)
        completed = Conversion(
            id=conversion.id,
            document_id=conversion.document_id,
            input_format=conversion.input_format,
            output_format=conversion.output_format,
            status=conversion.status,
            progress=conversion.progress,
            start_timestamp=conversion.start_timestamp,
            completion_timestamp=conversion.completion_timestamp,
            processing_duration=conversion.processing_duration,
            error_message=conversion.error_message,
        )
    return completed


def fail_conversion(conversion_id: str, error_message: str) -> Conversion:
    safe_message = str(error_message).strip()[:4000] or "Conversion failed."
    with database_session() as session:
        conversion = session.get(Conversion, conversion_id)
        if conversion is None:
            raise ValueError("Conversion record does not exist.")
        conversion.status = "failed"
        conversion.error_message = safe_message
        conversion.completion_timestamp = datetime.now(timezone.utc)
        conversion.processing_duration = max(
            0.0,
            _duration_seconds(
                conversion.start_timestamp,
                conversion.completion_timestamp,
            ),
        )
        session.flush()
        session.refresh(conversion)
        result = Conversion(
            id=conversion.id,
            document_id=conversion.document_id,
            input_format=conversion.input_format,
            output_format=conversion.output_format,
            status=conversion.status,
            progress=conversion.progress,
            start_timestamp=conversion.start_timestamp,
            completion_timestamp=conversion.completion_timestamp,
            processing_duration=conversion.processing_duration,
            error_message=conversion.error_message,
        )
    return result


def get_artifact(artifact_id: str) -> tuple[Artifact, Document] | None:
    with database_session() as session:
        artifact = session.get(Artifact, artifact_id)
        if artifact is None:
            return None
        conversion = session.get(Conversion, artifact.conversion_id)
        if conversion is None:
            return None
        document = session.get(Document, conversion.document_id)
        if document is None:
            return None
        session.expunge(artifact)
        session.expunge(document)
        return artifact, document


def read_artifact(artifact_id: str) -> tuple[str, bytes, str] | None:
    record = get_artifact(artifact_id)
    if record is None:
        return None
    artifact, _ = record
    path = Path(artifact.storage_location)
    if not path.is_file():
        return None
    mime_type = _mime_type(artifact.generated_filename)
    return artifact.generated_filename, path.read_bytes(), mime_type


def delete_conversion(conversion_id: str) -> bool:
    with database_session() as session:
        conversion = session.get(Conversion, conversion_id)
        if conversion is None:
            return False
        artifact_paths = [
            Path(artifact.storage_location)
            for artifact in conversion.artifacts
        ]
        session.delete(conversion)
        session.flush()

    for path in artifact_paths:
        if path.is_file():
            referenced = path_usage_count(str(path.resolve()))
            if referenced == 0:
                path.unlink(missing_ok=True)
    return True


def delete_document(document_id: str) -> bool:
    with database_session() as session:
        document = session.get(Document, document_id)
        if document is None:
            return False
        document_path = Path(document.storage_location)
        artifact_paths = [
            Path(artifact.storage_location)
            for conversion in document.conversions
            for artifact in conversion.artifacts
        ]
        session.delete(document)
        session.flush()

    for path in (*artifact_paths, document_path):
        if path.is_file() and path_usage_count(str(path.resolve())) == 0:
            path.unlink(missing_ok=True)
    return True


def path_usage_count(storage_location: str) -> int:
    with database_session() as session:
        document_count = session.scalar(
            select(func.count(Document.id)).where(
                Document.storage_location == storage_location
            )
        ) or 0
        artifact_count = session.scalar(
            select(func.count(Artifact.id)).where(
                Artifact.storage_location == storage_location
            )
        ) or 0
    return document_count + artifact_count


def cleanup_temporary_files(max_age_hours: int = 24) -> int:
    cutoff = datetime.now(timezone.utc).timestamp() - max_age_hours * 3600
    removed = 0
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    for path in TEMP_DIR.iterdir():
        if path.is_file() and path.stat().st_mtime < cutoff:
            path.unlink(missing_ok=True)
            removed += 1
        elif path.is_dir() and path.stat().st_mtime < cutoff:
            import shutil

            shutil.rmtree(path, ignore_errors=True)
            removed += 1
    return removed


def set_setting(setting_name: str, setting_value: str) -> None:
    name = str(setting_name).strip()
    if not name:
        raise ValueError("Setting name cannot be empty.")
    with database_session() as session:
        setting = session.scalar(
            select(Setting).where(Setting.setting_name == name)
        )
        if setting is None:
            session.add(
                Setting(
                    setting_name=name,
                    setting_value=str(setting_value),
                )
            )
        else:
            setting.setting_value = str(setting_value)


def get_setting(setting_name: str, default: str = "") -> str:
    with database_session() as session:
        setting = session.scalar(
            select(Setting).where(
                Setting.setting_name == setting_name
            )
        )
        return setting.setting_value if setting is not None else default


def cleanup_expired_storage(retention_days: int) -> int:
    if retention_days < 1:
        raise ValueError("Retention days must be at least 1.")
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    removed = 0
    with database_session() as session:
        document_ids = list(
            session.scalars(
                select(Document.id).where(
                    Document.upload_timestamp < cutoff
                )
            )
        )
    for document_id in document_ids:
        if delete_document(document_id):
            removed += 1
    return removed


def storage_usage_bytes() -> int:
    total = 0
    for directory in (UPLOADS_DIR, CONVERTED_DIR, TEMP_DIR, BACKUPS_DIR):
        if directory.exists():
            total += sum(
                path.stat().st_size
                for path in directory.rglob("*")
                if path.is_file()
            )
    return total


def database_statistics() -> dict[str, int | float]:
    with database_session() as session:
        uploaded = session.scalar(select(func.count(Document.id))) or 0
        successful = session.scalar(
            select(func.count(Conversion.id)).where(
                Conversion.status == "completed"
            )
        ) or 0
        failed = session.scalar(
            select(func.count(Conversion.id)).where(
                Conversion.status == "failed"
            )
        ) or 0
        artifact_bytes = session.scalar(
            select(func.coalesce(func.sum(Artifact.file_size), 0))
        ) or 0
    return {
        "uploaded_documents": uploaded,
        "successful_conversions": successful,
        "failed_conversions": failed,
        "storage_used": int(storage_usage_bytes()),
        "artifact_bytes": int(artifact_bytes),
    }


def application_health() -> dict[str, object]:
    database_status = "healthy"
    try:
        with database_session() as session:
            session.execute(select(1))
    except Exception:
        database_status = "unhealthy"

    storage_status = "healthy"
    try:
        UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
        CONVERTED_DIR.mkdir(parents=True, exist_ok=True)
        TEMP_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        storage_status = "unhealthy"

    disk_usage = psutil.disk_usage(str(STORAGE_ROOT))
    stats = database_statistics()
    with database_session() as session:
        average_duration = session.scalar(
            select(func.coalesce(func.avg(Conversion.processing_duration), 0.0)).where(
                Conversion.status == "completed"
            )
        ) or 0.0
        missing_artifacts = 0
        orphaned_files = 0
        for artifact in session.scalars(select(Artifact)):
            if not Path(artifact.storage_location).is_file():
                missing_artifacts += 1

        referenced_paths = {
            str(Path(location).resolve())
            for location in session.scalars(
                select(Document.storage_location)
            )
        }
        referenced_paths.update(
            str(Path(location).resolve())
            for location in session.scalars(
                select(Artifact.storage_location)
            )
        )
        for directory in (UPLOADS_DIR, CONVERTED_DIR):
            if directory.exists():
                for path in directory.rglob("*"):
                    if path.is_file() and str(path.resolve()) not in referenced_paths:
                        orphaned_files += 1

    return {
        "application_status": "healthy" if database_status == "healthy" and storage_status == "healthy" else "degraded",
        "database_status": database_status,
        "storage_status": storage_status,
        "storage_used": int(stats["storage_used"]),
        "disk_free": int(disk_usage.free),
        "disk_total": int(disk_usage.total),
        "total_conversions": int(
            stats["successful_conversions"] + stats["failed_conversions"]
        ),
        "failed_conversions": int(stats["failed_conversions"]),
        "average_duration": float(average_duration),
        "missing_artifacts": missing_artifacts,
        "orphaned_files": orphaned_files,
    }


def recent_conversions(limit: int = 10) -> list[tuple[Conversion, Document]]:
    with database_session() as session:
        rows = session.execute(
            select(Conversion, Document)
            .join(Document, Conversion.document_id == Document.id)
            .order_by(Conversion.start_timestamp.desc())
            .limit(max(1, limit))
        ).all()
        result = [(conversion, document) for conversion, document in rows]
        for conversion, document in result:
            session.expunge(conversion)
            session.expunge(document)
    return result


def search_conversions(
    *,
    search: str = "",
    input_format: str = "",
    output_format: str = "",
    status: str = "",
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    offset: int = 0,
    limit: int = 20,
) -> tuple[list[tuple[Conversion, Document]], int]:
    with database_session() as session:
        statement = select(Conversion, Document).join(
            Document,
            Conversion.document_id == Document.id,
        )
        count_statement = select(func.count(Conversion.id)).join(
            Document,
            Conversion.document_id == Document.id,
        )

        if search.strip():
            pattern = f"%{search.strip()}%"
            statement = statement.where(Document.original_filename.ilike(pattern))
            count_statement = count_statement.where(
                Document.original_filename.ilike(pattern)
            )
        if input_format:
            statement = statement.where(Conversion.input_format == input_format)
            count_statement = count_statement.where(
                Conversion.input_format == input_format
            )
        if output_format:
            statement = statement.where(Conversion.output_format == output_format)
            count_statement = count_statement.where(
                Conversion.output_format == output_format
            )
        if status:
            statement = statement.where(Conversion.status == status)
            count_statement = count_statement.where(Conversion.status == status)
        if date_from is not None:
            statement = statement.where(Conversion.start_timestamp >= date_from)
            count_statement = count_statement.where(
                Conversion.start_timestamp >= date_from
            )
        if date_to is not None:
            statement = statement.where(Conversion.start_timestamp <= date_to)
            count_statement = count_statement.where(
                Conversion.start_timestamp <= date_to
            )

        total = session.scalar(count_statement) or 0
        rows = session.execute(
            statement.order_by(Conversion.start_timestamp.desc())
            .offset(max(0, offset))
            .limit(max(1, min(limit, 100)))
        ).all()
        result: list[tuple[Conversion, Document]] = []
        for conversion, document in rows:
            session.expunge(conversion)
            session.expunge(document)
            result.append((conversion, document))
    return result, total


def create_database_backup() -> tuple[Path, str]:
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    backup_name = f"convertx-{timestamp}-{uuid4().hex[:8]}.db"
    backup_path = BACKUPS_DIR / backup_name

    source = sqlite3.connect(str(DATABASE_PATH))
    destination = sqlite3.connect(str(backup_path))
    try:
        source.backup(destination)
        integrity = destination.execute("PRAGMA integrity_check").fetchone()
        if integrity is None or integrity[0] != "ok":
            raise RuntimeError("Database backup integrity check failed.")
    finally:
        destination.close()
        source.close()
    return backup_path, backup_name


def validate_database_backup(path: Path) -> bool:
    resolved = path.resolve()
    if not resolved.is_file():
        return False
    try:
        connection = sqlite3.connect(str(resolved))
        try:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()
            tables = connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name='conversions'"
            ).fetchone()
            return integrity is not None and integrity[0] == "ok" and tables is not None
        finally:
            connection.close()
    except sqlite3.Error:
        return False


def restore_database_backup(path: Path) -> None:
    resolved = path.resolve()
    if not validate_database_backup(resolved):
        raise ValueError("The selected database backup is invalid.")

    recovery_backup, _ = create_database_backup()
    engine.dispose()
    copy2(resolved, DATABASE_PATH)
    validate_database_backup(DATABASE_PATH)
    if not validate_database_backup(DATABASE_PATH):
        copy2(recovery_backup, DATABASE_PATH)
        raise RuntimeError("Database restore failed; recovery backup was restored.")

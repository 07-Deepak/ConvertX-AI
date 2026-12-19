from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
from threading import Lock

from sqlalchemy import select

from config import TEMP_DIR
from convertx.storage.database import database_session
from convertx.storage.models import BackgroundJob
from convertx.storage.persistent_storage import (
    complete_conversion,
    create_conversion,
    fail_conversion,
    read_document,
    update_conversion_progress,
)


_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="convertx-job")
_scheduled_jobs: set[str] = set()
_scheduled_lock = Lock()


def enqueue_background_job(
    document_id: str,
    filename: str,
    output_format: str,
    payload: dict | None = None,
) -> BackgroundJob:
    payload_data = dict(payload or {})
    payload_data.update(
        {
            "filename": filename,
            "output_format": output_format,
        }
    )

    with database_session() as session:
        existing = session.scalar(
            select(BackgroundJob).where(
                BackgroundJob.document_id == document_id,
                BackgroundJob.status.in_(("queued", "processing")),
            )
        )
        if existing is not None:
            session.expunge(existing)
            return existing

        job = BackgroundJob(
            document_id=document_id,
            status="queued",
            progress=0.0,
            payload_json=json.dumps(payload_data, ensure_ascii=False),
        )
        session.add(job)
        session.flush()
        session.refresh(job)
        result = BackgroundJob(
            id=job.id,
            document_id=job.document_id,
            status=job.status,
            progress=job.progress,
            payload_json=job.payload_json,
            start_timestamp=job.start_timestamp,
        )

    with _scheduled_lock:
        if result.id not in _scheduled_jobs:
            _scheduled_jobs.add(result.id)
            _executor.submit(_run_background_job, result.id)
    return result


def _run_background_job(job_id: str) -> None:
    from convertx.services.conversion_service import convert_document

    with database_session() as session:
        job = session.get(BackgroundJob, job_id)
        if job is None:
            return
        job.status = "processing"
        job.progress = 0.0
        document_id = job.document_id
        payload = json.loads(job.payload_json)

    document = read_document(document_id)
    if document is None:
        _fail_job(job_id, "The original uploaded document is missing.")
        return

    filename, content = document
    conversion = create_conversion(
        document_id,
        Path(filename).suffix.lower().lstrip(".").upper(),
        payload["output_format"],
    )

    with database_session() as session:
        job = session.get(BackgroundJob, job_id)
        if job is not None:
            job.conversion_id = conversion.id
            job.status = "processing"

    def update_progress(fraction: float, _message: str) -> None:
        update_conversion_progress(conversion.id, fraction)
        with database_session() as session:
            job = session.get(BackgroundJob, job_id)
            if job is not None:
                job.progress = max(0.0, min(1.0, fraction))

    try:
        from convertx.converters.image_converter import ImageConversionOptions

        image_options = ImageConversionOptions(
            quality=int(payload.get("quality", 95)),
            background_color=str(payload.get("background_color", "#FFFFFF")),
            pdf_page_size=str(payload.get("pdf_page_size", "A4")),
            pdf_orientation=str(payload.get("pdf_orientation", "Portrait")),
        )
        result = convert_document(
            filename,
            content,
            payload["output_format"],
            image_dpi=int(payload.get("image_dpi", 150)),
            image_options=image_options,
            worksheet_name=payload.get("worksheet_name"),
            progress_callback=update_progress,
        )
        complete_conversion(
            conversion.id,
            [
                (artifact.filename, payload["output_format"], artifact.content)
                for artifact in result.files
            ],
        )
        with database_session() as session:
            job = session.get(BackgroundJob, job_id)
            if job is not None:
                job.status = "completed"
                job.progress = 1.0
                job.completion_timestamp = datetime.now(timezone.utc)
                job.processing_duration = max(
                    0.0,
                    (
                        job.completion_timestamp
                        - job.start_timestamp.replace(tzinfo=timezone.utc)
                    ).total_seconds(),
                )
    except Exception as error:
        fail_conversion(conversion.id, str(error))
        _fail_job(job_id, str(error))
    finally:
        TEMP_DIR.mkdir(parents=True, exist_ok=True)
        with _scheduled_lock:
            _scheduled_jobs.discard(job_id)


def _fail_job(job_id: str, error_message: str) -> None:
    with database_session() as session:
        job = session.get(BackgroundJob, job_id)
        if job is None:
            return
        job.status = "failed"
        job.error_message = str(error_message).strip()[:4000]
        job.completion_timestamp = datetime.now(timezone.utc)
        start = job.start_timestamp
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        job.processing_duration = max(
            0.0,
            (job.completion_timestamp - start).total_seconds(),
        )


def list_background_jobs(limit: int = 20) -> list[BackgroundJob]:
    with database_session() as session:
        rows = list(
            session.scalars(
                select(BackgroundJob)
                .order_by(BackgroundJob.start_timestamp.desc())
                .limit(max(1, limit))
            )
        )
        for row in rows:
            session.expunge(row)
    return rows


def recover_abandoned_jobs(max_age_minutes: int = 30) -> int:
    cutoff = datetime.now(timezone.utc).timestamp() - max_age_minutes * 60
    recovered = 0
    with database_session() as session:
        rows = list(
            session.scalars(
                select(BackgroundJob).where(
                    BackgroundJob.status.in_(("queued", "processing"))
                )
            )
        )
        for job in rows:
            timestamp = job.start_timestamp
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=timezone.utc)
            if timestamp.timestamp() < cutoff:
                job.status = "failed"
                job.error_message = "Abandoned background job recovered safely."
                job.completion_timestamp = datetime.now(timezone.utc)
                recovered += 1
    return recovered

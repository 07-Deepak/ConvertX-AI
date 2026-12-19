from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import os
import sqlite3
import subprocess
import sys

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

import convertx.storage.persistent_storage as storage
from convertx.storage.models import Artifact, Conversion, Document
from convertx.storage.models import Base


class PersistentStorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        root = Path(self.temporary_directory.name)
        self.uploads = root / "uploads"
        self.converted = root / "converted"
        self.temp = root / "temp"
        self.backups = root / "backups"
        self.database = root / "convertx.db"
        for directory in (
            self.uploads,
            self.converted,
            self.temp,
            self.backups,
        ):
            directory.mkdir(parents=True)

        self.engine = create_engine(
            f"sqlite:///{self.database.as_posix()}",
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(
            bind=self.engine,
            expire_on_commit=False,
            future=True,
        )

        @contextmanager
        def isolated_session():
            session = self.session_factory()
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

        self.patches = (
            patch.object(storage, "database_session", isolated_session),
            patch.object(storage, "UPLOADS_DIR", self.uploads),
            patch.object(storage, "CONVERTED_DIR", self.converted),
            patch.object(storage, "TEMP_DIR", self.temp),
            patch.object(storage, "BACKUPS_DIR", self.backups),
            patch.object(storage, "DATABASE_PATH", self.database),
        )
        for active_patch in self.patches:
            active_patch.start()
        self.addCleanup(self._stop_patches)

    def _stop_patches(self) -> None:
        for active_patch in reversed(self.patches):
            active_patch.stop()
        self.engine.dispose()
        self.temporary_directory.cleanup()

    def test_database_models_store_document_conversion_and_artifact(self) -> None:
        document = storage.save_uploaded_document(
            "report.pdf",
            b"%PDF-1.7 sample",
            "valid",
        )
        conversion = storage.create_conversion(
            document.id,
            "PDF",
            "TXT (.txt)",
        )
        storage.complete_conversion(
            conversion.id,
            [("report_converted.txt", "TXT (.txt)", b"converted text")],
        )

        with self.session_factory() as session:
            saved_document = session.scalar(
                select(Document).where(Document.id == document.id)
            )
            saved_conversion = session.scalar(
                select(Conversion).where(Conversion.id == conversion.id)
            )
            saved_artifact = session.scalar(select(Artifact))

            self.assertIsNotNone(saved_document)
            self.assertEqual(saved_document.original_filename, "report.pdf")
            self.assertEqual(saved_conversion.status, "completed")
            self.assertGreaterEqual(saved_conversion.processing_duration, 0.0)
            self.assertEqual(saved_artifact.file_size, len(b"converted text"))

        downloaded = storage.read_artifact(saved_artifact.id)
        self.assertIsNotNone(downloaded)
        self.assertEqual(downloaded[1], b"converted text")

    def test_failed_conversion_and_search_filtering(self) -> None:
        document = storage.save_uploaded_document(
            "broken.docx",
            b"not a real docx",
            "invalid",
        )
        conversion = storage.create_conversion(
            document.id,
            "DOCX",
            "TXT (.txt)",
        )
        failed = storage.fail_conversion(conversion.id, "Corrupted document")

        rows, total = storage.search_conversions(
            search="broken",
            input_format="DOCX",
            status="failed",
        )
        self.assertEqual(total, 1)
        self.assertEqual(rows[0][0].id, failed.id)
        self.assertEqual(rows[0][0].error_message, "Corrupted document")

    def test_recent_and_search_conversions_handle_repeated_document_rows(self) -> None:
        document = storage.save_uploaded_document(
            "multi.pdf",
            b"%PDF-1.7 sample",
            "valid",
        )
        storage.create_conversion(document.id, "PDF", "TXT (.txt)")
        storage.create_conversion(document.id, "PDF", "DOCX (.docx)")

        recent = storage.recent_conversions(5)
        rows, total = storage.search_conversions(search="multi")

        self.assertEqual(len(recent), 2)
        self.assertEqual(total, 2)
        self.assertEqual(len(rows), 2)
        self.assertEqual({document.original_filename for _, document in recent}, {"multi.pdf"})
        self.assertEqual({document.original_filename for _, document in rows}, {"multi.pdf"})

    def test_delete_conversion_removes_unreferenced_artifact(self) -> None:
        document = storage.save_uploaded_document(
            "image.png",
            b"sample",
            "valid",
        )
        conversion = storage.create_conversion(
            document.id,
            "PNG",
            "JPG (.jpg)",
        )
        storage.complete_conversion(
            conversion.id,
            [("image.jpg", "JPG (.jpg)", b"jpeg-data")],
        )
        artifact = None
        with self.session_factory() as session:
            artifact = session.scalar(select(Artifact))

        artifact_path = storage.get_artifact(artifact.id)[0].storage_location
        self.assertTrue(Path(artifact_path).is_file())
        self.assertTrue(storage.delete_conversion(conversion.id))
        self.assertFalse(Path(artifact_path).exists())

    def test_delete_document_cascades_records_and_original_file(self) -> None:
        document = storage.save_uploaded_document(
            "delete.csv",
            b"a,b\n1,2\n",
            "valid",
        )
        conversion = storage.create_conversion(
            document.id,
            "CSV",
            "JSON (.json)",
        )
        storage.complete_conversion(
            conversion.id,
            [("delete.json", "JSON (.json)", b"[]")],
        )

        original_path = document.storage_location
        self.assertTrue(storage.delete_document(document.id))
        self.assertFalse(Path(original_path).exists())
        with self.session_factory() as session:
            self.assertIsNone(session.get(Document, document.id))
            self.assertIsNone(session.get(Conversion, conversion.id))

    def test_backup_and_restore_round_trip(self) -> None:
        document = storage.save_uploaded_document(
            "backup.txt",
            b"backup",
            "valid",
        )
        conversion = storage.create_conversion(
            document.id,
            "TXT",
            "DOCX (.docx)",
        )
        storage.complete_conversion(
            conversion.id,
            [("backup.docx", "DOCX (.docx)", b"docx-data")],
        )

        backup_path, backup_name = storage.create_database_backup()
        self.assertTrue(backup_name.endswith(".db"))
        self.assertTrue(storage.validate_database_backup(backup_path))

        storage.restore_database_backup(backup_path)
        self.assertTrue(storage.validate_database_backup(self.database))

    def test_temporary_cleanup_and_storage_statistics(self) -> None:
        orphan = self.temp / "abandoned.tmp"
        orphan.write_bytes(b"old")
        old_time = datetime.now(timezone.utc).timestamp() - 2 * 3600
        import os

        os.utime(orphan, (old_time, old_time))

        removed = storage.cleanup_temporary_files(max_age_hours=1)
        stats = storage.database_statistics()
        self.assertEqual(removed, 1)
        self.assertFalse(orphan.exists())
        self.assertGreaterEqual(stats["storage_used"], 0)

    def test_alembic_migration_creates_database_tables(self) -> None:
        root = Path(self.temporary_directory.name) / "migration"
        root.mkdir()
        database_path = root / "migration.db"
        environment = os.environ.copy()
        environment["CONVERTX_DATABASE"] = str(database_path)

        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "alembic",
                "upgrade",
                "head",
            ],
            cwd=Path(__file__).resolve().parents[1],
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)

        connection = sqlite3.connect(str(database_path))
        try:
            table_names = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
        finally:
            connection.close()
        self.assertTrue(
            {"documents", "conversions", "artifacts", "settings"} <= table_names
        )


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from convertx.jobs.job_manager import (
    enqueue_background_job,
    list_background_jobs,
    recover_abandoned_jobs,
)
from convertx.security.file_validation import validate_mime_and_signature
from convertx.security.malware_scanner import scan_uploaded_bytes
from convertx.storage.database import initialize_database
from convertx.storage.persistent_storage import save_uploaded_document


class Phase9SecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        initialize_database()

    def test_rejects_extension_signature_mismatch_and_corrupt_images(self) -> None:
        mismatch = validate_mime_and_signature(
            "fake.jpg",
            ImageExportPNG(),
        )
        self.assertFalse(mismatch.valid)
        corrupt = validate_mime_and_signature("bad.png", b"not an image")
        self.assertFalse(corrupt.valid)
        self.assertIn("corrupted", corrupt.message.lower())

    def test_accepts_actual_png_and_pdf_signatures(self) -> None:
        output = BytesIO()
        Image.new("RGB", (8, 8), "red").save(output, "PNG")
        png = validate_mime_and_signature("valid.png", output.getvalue())
        self.assertTrue(png.valid)

        pdf = validate_mime_and_signature("valid.pdf", b"%PDF-1.7\n%%EOF")
        self.assertFalse(pdf.valid)

    def test_clamav_unavailable_is_reported_not_claimed_safe(self) -> None:
        with patch(
            "convertx.security.malware_scanner.find_clamav",
            return_value=None,
        ), patch(
            "convertx.security.malware_scanner.CLAMAV_MANDATORY",
            False,
        ):
            result = scan_uploaded_bytes("safe.txt", b"hello")
        self.assertFalse(result.scanned)
        self.assertFalse(result.malicious)
        self.assertIn("not malware-scanned", result.message)

    def test_mandatory_clamav_unavailable_rejects_upload(self) -> None:
        with patch(
            "convertx.security.malware_scanner.find_clamav",
            return_value=None,
        ), patch(
            "convertx.security.malware_scanner.CLAMAV_MANDATORY",
            True,
        ):
            result = scan_uploaded_bytes("malware.txt", b"data")
        self.assertFalse(result.scanned)
        self.assertIn("mandatory", result.message.lower())

    def test_background_job_deduplicates_and_recovers_abandoned_jobs(self) -> None:
        document = save_uploaded_document(
            "job.txt",
            b"hello",
            "valid",
        )
        first = enqueue_background_job(
            document.id,
            "job.txt",
            "Word (.docx)",
        )
        second = enqueue_background_job(
            document.id,
            "job.txt",
            "Word (.docx)",
        )
        self.assertEqual(first.id, second.id)
        self.assertGreaterEqual(len(list_background_jobs()), 1)
        recovered = recover_abandoned_jobs(max_age_minutes=0)
        self.assertGreaterEqual(recovered, 1)


def ImageExportPNG() -> bytes:
    output = BytesIO()
    Image.new("RGB", (8, 8), "blue").save(output, "PNG")
    return output.getvalue()


if __name__ == "__main__":
    unittest.main()

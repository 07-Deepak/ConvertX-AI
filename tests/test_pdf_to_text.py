import unittest

import pymupdf

from convertx.converters.pdf_converter import (
    PDFConversionError,
    open_validated_pdf,
)
from convertx.converters.pdf_to_text import convert_pdf_to_text
from tests.pdf_samples import create_text_pdf


class PDFToTextTests(unittest.TestCase):
    def test_extracts_text_from_multiple_pages(self) -> None:
        text = convert_pdf_to_text(create_text_pdf()).decode("utf-8")

        self.assertIn("First page", text)
        self.assertIn("Second page", text)
        self.assertIn("\n\n", text)

    def test_rejects_invalid_and_empty_pdf_data(self) -> None:
        for content in (b"", b"not a PDF"):
            with self.subTest(content=content):
                with self.assertRaises(PDFConversionError):
                    open_validated_pdf(content)

    def test_rejects_password_protected_pdfs(self) -> None:
        document = pymupdf.open()
        document.new_page()
        encrypted_pdf = document.tobytes(
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            owner_pw="owner",
            user_pw="user",
        )
        document.close()

        with self.assertRaisesRegex(PDFConversionError, "password-protected"):
            open_validated_pdf(encrypted_pdf)

    def test_reports_scanned_pdfs_without_selectable_text(self) -> None:
        document = pymupdf.open()
        document.new_page()
        scanned_pdf = document.tobytes()
        document.close()

        with self.assertRaisesRegex(PDFConversionError, "scanned PDF"):
            convert_pdf_to_text(scanned_pdf)


if __name__ == "__main__":
    unittest.main()

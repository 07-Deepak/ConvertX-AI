import unittest

import pymupdf

from convertx.converters.pdf_password import remove_pdf_password
from convertx.converters.pdf_converter import PDFConversionError


def create_encrypted_pdf(password: str = "secret") -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((72, 72), "Preserved PDF text")
    encrypted = document.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        owner_pw="owner-password",
        user_pw=password,
    )
    document.close()
    return encrypted


class PDFPasswordRemovalTests(unittest.TestCase):
    def test_successfully_removes_password_and_preserves_page_content(self) -> None:
        encrypted = create_encrypted_pdf("secret")

        result = remove_pdf_password(encrypted, "secret")

        self.assertEqual(result.preview.page_count, 1)
        self.assertIn("Preserved PDF text", result.preview.text_preview)
        with pymupdf.open(stream=result.content, filetype="pdf") as document:
            self.assertFalse(document.needs_pass)
            self.assertEqual(document.page_count, 1)
            self.assertIn("Preserved PDF text", document[0].get_text())

    def test_rejects_incorrect_password(self) -> None:
        encrypted = create_encrypted_pdf("secret")

        with self.assertRaisesRegex(PDFConversionError, "Incorrect password"):
            remove_pdf_password(encrypted, "wrong-password")

    def test_rejects_invalid_and_empty_pdf_files(self) -> None:
        for content in (b"", b"not a PDF"):
            with self.subTest(content=content):
                with self.assertRaises(PDFConversionError):
                    remove_pdf_password(content, "secret")

    def test_requires_a_password_for_a_password_protected_pdf(self) -> None:
        encrypted = create_encrypted_pdf("secret")

        with self.assertRaisesRegex(PDFConversionError, "Enter the PDF password"):
            remove_pdf_password(encrypted, "")


if __name__ == "__main__":
    unittest.main()

import io
import unittest

import pymupdf
from docx import Document

from convertx.converters.pdf_converter import PDFConversionError
from convertx.converters.pdf_to_word import convert_pdf_to_word
from tests.pdf_samples import create_text_pdf


class PDFToWordTests(unittest.TestCase):
    def test_converts_all_pages_to_a_readable_docx(self) -> None:
        content = convert_pdf_to_word(create_text_pdf())
        document = Document(io.BytesIO(content))
        paragraphs = "\n".join(paragraph.text for paragraph in document.paragraphs)

        self.assertIn("First page", paragraphs)
        self.assertIn("Second page", paragraphs)

    def test_rejects_scanned_and_invalid_pdfs(self) -> None:
        scanned = pymupdf.open()
        scanned.new_page()
        scanned_content = scanned.tobytes()
        scanned.close()

        for content in (scanned_content, b"not a PDF"):
            with self.subTest(content=content[:10]):
                with self.assertRaises(PDFConversionError):
                    convert_pdf_to_word(content)


if __name__ == "__main__":
    unittest.main()

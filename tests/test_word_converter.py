import unittest
from io import BytesIO

from docx import Document

from convertx.converters.word_converter import (
    convert_docx_to_pdf,
    convert_docx_to_text,
    convert_text_to_docx,
    find_libreoffice,
)
from convertx.converters.conversion_errors import WordConversionError
from convertx.converters.pdf_converter import open_validated_pdf
from tests.document_samples import create_empty_docx, create_sample_docx


class WordConverterTests(unittest.TestCase):
    def test_docx_to_text_preserves_paragraph_and_table_order(self) -> None:
        text = convert_docx_to_text(create_sample_docx()).decode("utf-8")

        self.assertLess(text.index("Before the table"), text.index("Name"))
        self.assertLess(text.index("Name"), text.index("Ada"))
        self.assertLess(text.index("Ada"), text.index("After the table"))
        self.assertIn("Name\tScore", text)
        self.assertIn("Ada\t98", text)

    def test_text_to_docx_preserves_utf8_and_blank_paragraphs(self) -> None:
        content = "First café paragraph\n\nSecond paragraph".encode("utf-8")
        converted = convert_text_to_docx(content)
        document = Document(BytesIO(converted))

        self.assertEqual(
            [paragraph.text for paragraph in document.paragraphs],
            ["First café paragraph", "", "Second paragraph"],
        )

    def test_rejects_empty_and_invalid_word_documents(self) -> None:
        for content in (b"", b"not a DOCX", create_empty_docx()):
            with self.subTest(content_length=len(content)):
                with self.assertRaises(WordConversionError):
                    convert_docx_to_text(content)

    def test_docx_to_pdf_converts_or_reports_missing_libreoffice(self) -> None:
        content = create_sample_docx()
        libreoffice = find_libreoffice()

        if libreoffice is None:
            with self.assertRaisesRegex(WordConversionError, "requires LibreOffice"):
                convert_docx_to_pdf(content)
            return

        pdf_content = convert_docx_to_pdf(content)
        with open_validated_pdf(pdf_content) as document:
            self.assertGreater(document.page_count, 0)
            self.assertIn("Before the table", document[0].get_text())


if __name__ == "__main__":
    unittest.main()

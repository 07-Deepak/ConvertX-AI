from io import BytesIO
import unittest
from unittest.mock import Mock

import pymupdf
from docx import Document
from openpyxl import Workbook, load_workbook
from pptx import Presentation

from convertx.services.translation_service import (
    LANGUAGE_NAMES,
    GeminiTranslationService,
    TranslationError,
    TranslationResult,
    chunk_text,
)
from convertx.translator.document_translator import translate_document


class MockTranslationService:
    def translate_text(
        self,
        text,
        source_language,
        target_language,
        *,
        max_chars=4000,
        progress_callback=None,
    ):
        translated = text.replace("Hello", "[हिन्दी]")
        translated = translated.replace("World", "[विश्व]")
        return TranslationResult(
            text=translated,
            detected_language="English",
        )


def create_pdf(text: str = "Hello World") -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((72, 72), text)
    content = document.tobytes()
    document.close()
    return content


def create_docx(text: str = "Hello World") -> bytes:
    document = Document()
    document.add_heading("Heading", level=1)
    document.add_paragraph(text)
    table = document.add_table(rows=1, cols=1)
    table.cell(0, 0).text = "Hello"
    output = BytesIO()
    document.save(output)
    return output.getvalue()


def create_pptx(text: str = "Hello World") -> bytes:
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "Hello"
    slide.placeholders[1].text = text
    output = BytesIO()
    presentation.save(output)
    return output.getvalue()


def create_xlsx() -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Data"
    worksheet["A1"] = "Name"
    worksheet["A2"] = "Hello"
    worksheet["B2"] = 42
    worksheet["C2"] = "=SUM(B2)"
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


class DocumentTranslationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.service = MockTranslationService()

    def test_supported_languages_and_auto_detect(self) -> None:
        for language in (
            "Auto Detect",
            "English",
            "Hindi",
            "Marathi",
            "Gujarati",
            "Bengali",
            "Tamil",
            "French",
            "Japanese",
            "Arabic",
        ):
            self.assertIn(language, LANGUAGE_NAMES)
        service = GeminiTranslationService(
            api_key="test",
            max_retries=1,
            client=Mock(),
        )
        self.assertIsInstance(service.model, str)

    def test_large_document_chunking_has_no_lost_text(self) -> None:
        text = "Paragraph one.\n\n" + ("Long text " * 500)
        chunks = chunk_text(text, max_chars=600)
        self.assertGreater(len(chunks), 1)
        self.assertEqual(
            "".join(chunks).replace("\n\n", " "),
            text.replace("\n\n", " "),
        )

    def test_api_failure_returns_meaningful_error(self) -> None:
        client = Mock()
        client.models.generate_content.side_effect = RuntimeError("network failure")
        service = GeminiTranslationService(
            api_key="test",
            max_retries=1,
            client=client,
        )

        with self.assertRaisesRegex(TranslationError, "Gemini translation failed"):
            service.translate_text("Hello", "English", "Hindi")

    def test_pdf_translation_preserves_pages_and_integrity(self) -> None:
        result = translate_document(
            "document.pdf",
            create_pdf(),
            source_language="English",
            target_language="Hindi",
            translation_service=self.service,
        )

        self.assertEqual(len(result.artifacts), 1)
        with pymupdf.open(
            stream=result.artifacts[0].content,
            filetype="pdf",
        ) as document:
            self.assertEqual(document.page_count, 1)
            self.assertTrue(document[0].get_text())

    def test_docx_translation_preserves_document_structure(self) -> None:
        result = translate_document(
            "document.docx",
            create_docx(),
            source_language="English",
            target_language="Hindi",
            translation_service=self.service,
        )

        document = Document(BytesIO(result.artifacts[0].content))
        self.assertTrue(document.paragraphs)
        self.assertTrue(document.tables)

    def test_pptx_translation_preserves_slides_and_images_container(self) -> None:
        result = translate_document(
            "presentation.pptx",
            create_pptx(),
            source_language="English",
            target_language="Hindi",
            translation_service=self.service,
        )

        presentation = Presentation(BytesIO(result.artifacts[0].content))
        self.assertEqual(len(presentation.slides), 1)

    def test_xlsx_translation_preserves_numbers_and_formulas(self) -> None:
        result = translate_document(
            "workbook.xlsx",
            create_xlsx(),
            source_language="English",
            target_language="Hindi",
            translation_service=self.service,
        )

        workbook = load_workbook(BytesIO(result.artifacts[0].content))
        worksheet = workbook["Data"]
        self.assertEqual(worksheet["B2"].value, 42)
        self.assertEqual(worksheet["C2"].value, "=SUM(B2)")
        workbook.close()

    def test_txt_translation_and_bilingual_output(self) -> None:
        result = translate_document(
            "notes.txt",
            b"Hello\nWorld",
            source_language="English",
            target_language="Hindi",
            bilingual_mode="Original followed by translation",
            translation_service=self.service,
        )
        text = result.artifacts[0].content.decode("utf-8")
        self.assertIn("Hello", text)
        self.assertIn("[हिन्दी]", text)

    def test_csv_translation_preserves_numbers_and_rows(self) -> None:
        result = translate_document(
            "records.csv",
            b"Name,Amount\nHello,42",
            source_language="English",
            target_language="Hindi",
            translation_service=self.service,
        )
        text = result.artifacts[0].content.decode("utf-8")
        self.assertIn("[हिन्दी]", text)
        self.assertIn("42", text)
        self.assertEqual(len(text.splitlines()), 2)

    def test_invalid_empty_and_selected_text_inputs(self) -> None:
        with self.assertRaises(TranslationError):
            translate_document(
                "empty.txt",
                b"",
                translation_service=self.service,
            )
        with self.assertRaises(TranslationError):
            translate_document(
                "data.bin",
                b"invalid",
                translation_service=self.service,
            )
        with self.assertRaises(TranslationError):
            translate_document(
                "selected.txt",
                b"",
                translation_mode="Translate selected text",
                selected_text="",
                translation_service=self.service,
            )


if __name__ == "__main__":
    unittest.main()

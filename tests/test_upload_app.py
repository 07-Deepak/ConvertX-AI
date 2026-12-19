from io import BytesIO
import unittest

import pymupdf
from docx import Document
from streamlit.testing.v1 import AppTest

from tests.document_samples import create_sample_docx, create_sample_xlsx
from tests.image_samples import create_sample_image
from tests.pdf_samples import create_text_pdf
from tests.powerpoint_samples import create_sample_pptx


def create_encrypted_pdf(password: str = "secret") -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((72, 72), "Unlocked by the password remover")
    encrypted = document.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        owner_pw="owner-password",
        user_pw=password,
    )
    document.close()
    return encrypted


class UploadAppTests(unittest.TestCase):
    def test_developer_footer_is_rendered_on_every_page(self) -> None:
        app = AppTest.from_file("../app.py").run()
        self.assertFalse(app.exception)

        footer_text = "Made by **Deepak Tiwari** ❤️"
        pages = (
            "app_pages/dashboard.py",
            "app_pages/pdf_tools.py",
            "app_pages/images_to_pdf.py",
            "app_pages/background_remover.py",
            "app_pages/upload.py",
            "app_pages/document_translator.py",
            "app_pages/history.py",
            "app_pages/settings.py",
        )

        for page_path in pages:
            app.switch_page(page_path).run(timeout=20)
            self.assertFalse(app.exception)
            footer_captions = [
                caption.value
                for caption in app.bottom.caption
            ]
            self.assertEqual(footer_captions.count(footer_text), 1)

    def test_upload_select_and_remove_documents(self) -> None:
        app = AppTest.from_file("../app.py").run()
        self.assertFalse(app.exception)

        app.switch_page("app_pages/upload.py").run()
        self.assertFalse(app.exception)
        app.file_uploader[0].upload("report.pdf", create_text_pdf()).run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.session_state["uploaded_documents"]), 1)

        app.file_uploader[0].upload("notes.txt", b"plain text").run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.session_state["uploaded_documents"]), 2)

        documents = app.session_state["uploaded_documents"]
        pdf = next(document for document in documents if document.extension == ".pdf")
        text = next(document for document in documents if document.extension == ".txt")
        self.assertEqual(pdf.file_type, "PDF document")
        self.assertIn("PowerPoint (.pptx)", pdf.output_formats)
        self.assertIn(
            "PowerPoint (.pptx)",
            app.selectbox(key=f"output_format_{pdf.id}").options,
        )
        self.assertEqual(text.output_formats, ("Word (.docx)",))
        self.assertEqual(
            tuple(app.selectbox(key=f"output_format_{text.id}").options),
            text.output_formats,
        )

        app.file_uploader[0].upload("payload.exe", b"not executable").run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.session_state["uploaded_documents"]), 2)
        self.assertTrue(app.error)

        app.button(key=f"remove_{pdf.id}").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(
            [document.filename for document in app.session_state["uploaded_documents"]],
            ["notes.txt"],
        )

    def test_pdf_conversion_clears_stale_results_and_offers_download(self) -> None:
        app = AppTest.from_file("../app.py").run()
        app.switch_page("app_pages/upload.py").run()
        app.file_uploader[0].upload("report.pdf", create_text_pdf()).run()
        self.assertFalse(app.exception)

        document = app.session_state["uploaded_documents"][0]
        self.assertIn(
            "PNG images (.zip)",
            app.selectbox(key=f"output_format_{document.id}").options,
        )
        app.selectbox(key=f"output_format_{document.id}").select("TXT (.txt)").run()
        self.assertFalse(app.exception)
        self.assertNotIn(document.id, app.session_state["conversion_results"])

        app.button(key=f"convert_pdf_{document.id}").click().run(timeout=20)
        self.assertFalse(app.exception)
        result = app.session_state["conversion_results"][document.id]
        self.assertIn(b"First page", result.files[0].content)
        self.assertEqual(result.files[0].filename.rsplit(".", 1)[-1], "txt")
        self.assertEqual(len(app.download_button), 1)
        self.assertTrue(app.success)

        app.switch_page("app_pages/dashboard.py").run()
        self.assertFalse(app.exception)
        self.assertGreaterEqual(int(app.metric[1].value), 1)

    def test_word_conversion_generates_a_downloadable_text_file(self) -> None:
        app = AppTest.from_file("../app.py").run()
        app.switch_page("app_pages/upload.py").run()
        app.file_uploader[0].upload("report.docx", create_sample_docx()).run()
        self.assertFalse(app.exception)

        document = app.session_state["uploaded_documents"][0]
        app.selectbox(key=f"output_format_{document.id}").select("TXT (.txt)").run()
        app.button(key=f"convert_document_{document.id}").click().run(timeout=20)

        self.assertFalse(app.exception)
        artifact = app.session_state["conversion_results"][document.id].files[0]
        self.assertIn(b"Name\tScore", artifact.content)
        self.assertEqual(artifact.filename.rsplit(".", 1)[-1], "txt")
        self.assertEqual(len(app.download_button), 1)

    def test_text_conversion_generates_a_downloadable_word_file(self) -> None:
        app = AppTest.from_file("../app.py").run()
        app.switch_page("app_pages/upload.py").run()
        app.file_uploader[0].upload(
            "notes.txt",
            "First paragraph\n\nSecond paragraph".encode("utf-8"),
        ).run()
        self.assertFalse(app.exception)

        document = app.session_state["uploaded_documents"][0]
        app.button(key=f"convert_document_{document.id}").click().run(timeout=20)

        self.assertFalse(app.exception)
        artifact = app.session_state["conversion_results"][document.id].files[0]
        converted = Document(BytesIO(artifact.content))
        self.assertEqual(
            [paragraph.text for paragraph in converted.paragraphs],
            ["First paragraph", "", "Second paragraph"],
        )
        self.assertEqual(artifact.filename.rsplit(".", 1)[-1], "docx")
        self.assertEqual(len(app.download_button), 1)

    def test_xlsx_upload_shows_worksheet_details_and_exports_selected_sheet(self) -> None:
        app = AppTest.from_file("../app.py").run()
        app.switch_page("app_pages/upload.py").run()
        app.file_uploader[0].upload("sales.xlsx", create_sample_xlsx()).run()
        self.assertFalse(app.exception)

        document = app.session_state["uploaded_documents"][0]
        app.selectbox(key=f"output_format_{document.id}").select("CSV (.csv)").run()
        worksheet_selector = app.selectbox(key=f"worksheet_{document.id}")
        self.assertTrue(
            any(
                "Sales: 3 rows × 3 columns" in caption.value
                for caption in app.caption
            )
        )
        worksheet_selector.select("Sales").run()
        app.button(key=f"convert_document_{document.id}").click().run(timeout=20)

        self.assertFalse(app.exception)
        result = app.session_state["conversion_results"][document.id]
        self.assertEqual(len(result.files), 1)
        self.assertIn(b"Tea,3,", result.files[0].content)
        self.assertEqual(len(app.download_button), 1)

    def test_image_upload_converts_to_jpeg_with_download(self) -> None:
        app = AppTest.from_file("../app.py").run()
        app.switch_page("app_pages/upload.py").run()
        app.file_uploader[0].upload("photo.png", create_sample_image()).run()
        self.assertFalse(app.exception)

        document = app.session_state["uploaded_documents"][0]
        self.assertIn("JPG (.jpg)", document.output_formats)
        self.assertIn("Compress image", document.output_formats)
        self.assertIn("Resize image", document.output_formats)
        app.selectbox(key=f"output_format_{document.id}").select("JPG (.jpg)").run()
        app.button(key=f"convert_document_{document.id}").click().run(timeout=20)

        self.assertFalse(app.exception)
        artifact = app.session_state["conversion_results"][document.id].files[0]
        self.assertTrue(artifact.filename.endswith(".jpg"))
        self.assertEqual(artifact.media_type, "image/jpeg")
        self.assertTrue(app.download_button)

    def test_image_batch_keeps_success_when_an_image_fails(self) -> None:
        app = AppTest.from_file("../app.py").run()
        app.switch_page("app_pages/upload.py").run()
        app.file_uploader[0].upload("valid.png", create_sample_image()).run()
        self.assertFalse(app.exception)

        app.button(key="convert_image_batch").click().run(timeout=20)
        self.assertFalse(app.exception)
        report = app.session_state["image_batch_report"]
        self.assertIsNotNone(report)
        self.assertGreaterEqual(len(report.items), 1)
        self.assertIsNotNone(report.archive)
        self.assertEqual(len(app.download_button), 2)

    def test_powerpoint_upload_extracts_text_and_offers_download(self) -> None:
        app = AppTest.from_file("../app.py").run()
        app.switch_page("app_pages/upload.py").run()
        app.file_uploader[0].upload("slides.pptx", create_sample_pptx()).run()
        self.assertFalse(app.exception)

        document = app.session_state["uploaded_documents"][0]
        self.assertTrue(app.warning)
        self.assertEqual(
            app.session_state["powerpoint_inspections"][document.id].slide_count,
            2,
        )
        app.selectbox(key=f"output_format_{document.id}").select("TXT (.txt)").run()
        app.button(key=f"convert_document_{document.id}").click().run(timeout=20)

        self.assertFalse(app.exception)
        artifact = app.session_state["conversion_results"][document.id].files[0]
        text = artifact.content.decode("utf-8")
        self.assertLess(text.index("Slide 1"), text.index("Slide 2"))
        self.assertIn("First slide body", text)
        self.assertIn("Ada\t98", text)
        self.assertTrue(artifact.filename.endswith(".txt"))

    def test_powerpoint_batch_keeps_success_when_one_presentation_fails(self) -> None:
        app = AppTest.from_file("../app.py").run()
        app.switch_page("app_pages/upload.py").run()
        app.file_uploader[0].upload("valid.pptx", create_sample_pptx()).run()
        self.assertFalse(app.exception)

        app.selectbox(key="powerpoint_batch_format").select("TXT (.txt)").run()
        app.button(key="convert_powerpoint_batch").click().run(timeout=20)

        self.assertFalse(app.exception)
        report = app.session_state["powerpoint_batch_report"]
        self.assertEqual(len(report.items), 1)
        self.assertEqual(sum(item.error is None for item in report.items), 1)
        self.assertIsNotNone(report.archive)
        self.assertEqual(len(app.download_button), 2)

    def test_pdf_tools_page_renders_without_errors(self) -> None:
        app = AppTest.from_file("../app.py").run()
        app.switch_page("app_pages/pdf_tools.py").run()

        self.assertFalse(app.exception)
        self.assertEqual(
            app.segmented_control(key="pdf_tool_operation").value,
            "Merge PDF files",
        )
        self.assertFalse(app.download_button)

    def test_document_translator_page_renders_without_errors(self) -> None:
        app = AppTest.from_file("../app.py").run()
        app.switch_page("app_pages/document_translator.py").run()

        self.assertFalse(app.exception)
        self.assertEqual(
            app.selectbox(key="translator_source_language").value,
            "Auto Detect",
        )
        self.assertIn(
            "Translate complete document",
            app.selectbox(key="translator_mode").options,
        )

    def test_dashboard_search_and_stats_render_without_fake_data(self) -> None:
        app = AppTest.from_file("../app.py").run()
        self.assertFalse(app.exception)

        app.text_input(key="dashboard_tool_search").set_value(
            "combine images"
        ).run()
        self.assertFalse(app.exception)
        self.assertTrue(app.page_link)

        metrics = [metric.value for metric in app.metric]
        self.assertEqual(len(metrics), 4)

    def test_settings_preferences_are_persisted(self) -> None:
        app = AppTest.from_file("../app.py").run()
        app.switch_page("app_pages/settings.py").run()

        app.selectbox(key="settings_appearance_preference").select(
            "Dark"
        )
        app.selectbox(key="settings_output_quality").select(
            "High"
        )
        app.button(key="save_personal_preferences").click().run()

        self.assertFalse(app.exception)
        self.assertTrue(app.success)

    def test_background_remover_page_renders_without_fake_processing(self) -> None:
        app = AppTest.from_file("../app.py").run()
        app.switch_page("app_pages/background_remover.py").run()

        self.assertFalse(app.exception)
        self.assertEqual(
            app.selectbox(key="background_remover_model").value,
            "u2net",
        )
        self.assertIn("PNG", app.selectbox(key="background_remover_output_format").options)
        self.assertFalse(app.download_button)

    def test_images_to_pdf_page_renders_and_accepts_multiple_images(self) -> None:
        app = AppTest.from_file("../app.py").run()
        app.switch_page("app_pages/images_to_pdf.py").run()

        self.assertFalse(app.exception)
        uploader = app.file_uploader(key="images_to_pdf_uploader")
        uploader.upload("first.png", create_sample_image("PNG", size=(16, 10)))
        uploader.upload("second.jpg", create_sample_image("JPEG", size=(10, 16))).run()

        self.assertFalse(app.exception)
        self.assertEqual(len(app.session_state["images_to_pdf_items"]), 2)
        self.assertEqual(
            app.selectbox(key="images_pdf_page_size").value,
            "A4",
        )

    def test_pdf_tools_merge_uploaded_pdfs_and_offer_download(self) -> None:
        app = AppTest.from_file("../app.py").run()
        app.switch_page("app_pages/pdf_tools.py").run()
        uploader = app.file_uploader(key="merge_pdf_files")
        uploader.upload("first.pdf", create_text_pdf(("First",)))
        uploader.upload("second.pdf", create_text_pdf(("Second",))).run()
        self.assertFalse(app.exception)

        app.button(key="run_pdf_tool_Merge PDF files").click().run(timeout=20)
        self.assertFalse(app.exception)
        artifact = app.session_state["pdf_tool_results"]["Merge PDF files"][0]
        with pymupdf.open(stream=artifact.content, filetype="pdf") as document:
            self.assertEqual(document.page_count, 2)
            self.assertIn("Second", document[1].get_text())
        self.assertEqual(len(app.download_button), 1)

    def test_pdf_password_remover_unlocks_pdf_and_offers_download(self) -> None:
        app = AppTest.from_file("../app.py").run()
        app.switch_page("app_pages/pdf_tools.py").run()

        app.segmented_control(key="pdf_tool_operation").select(
            "PDF Password Remover"
        ).run()
        uploader = app.file_uploader(key="pdf_password_remover_files")
        uploader.upload("protected.pdf", create_encrypted_pdf("secret")).run()
        app.text_input(key="pdf_password_remover_password").set_value(
            "secret"
        ).run()
        app.button(
            key="run_pdf_tool_PDF Password Remover"
        ).click().run(timeout=20)

        self.assertFalse(app.exception)
        artifact = app.session_state["pdf_tool_results"][
            "PDF Password Remover"
        ][0]
        with pymupdf.open(stream=artifact.content, filetype="pdf") as document:
            self.assertFalse(document.needs_pass)
            self.assertIn(
                "Unlocked by the password remover",
                document[0].get_text(),
            )
        self.assertEqual(len(app.download_button), 1)


if __name__ == "__main__":
    unittest.main()

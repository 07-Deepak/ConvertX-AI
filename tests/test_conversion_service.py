import io
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import load_workbook
from convertx.converters.pdf_converter import PDFConversionError
from convertx.converters.conversion_errors import ConversionError
from convertx.services.conversion_service import (
    convert_image_batch_to_pdf,
    convert_document,
    convert_pdf_document,
    create_download_archive,
)
from tests.document_samples import create_sample_xlsx
from tests.image_samples import create_sample_image
from tests.pdf_samples import create_text_pdf
from tests.powerpoint_samples import create_sample_pptx


class ConversionServiceTests(unittest.TestCase):
    def test_creates_unique_downloadable_text_artifacts(self) -> None:
        content = create_text_pdf(("Download this text",))
        first = convert_pdf_document("report.pdf", content, "TXT (.txt)").files[0]
        second = convert_pdf_document("report.pdf", content, "TXT (.txt)").files[0]

        self.assertNotEqual(first.filename, second.filename)
        self.assertEqual(first.media_type, "text/plain; charset=utf-8")
        self.assertIn(b"Download this text", first.content)
        self.assertNotIn("\\", first.filename)

    def test_returns_individual_images_and_a_zip_archive(self) -> None:
        result = convert_pdf_document(
            "report.pdf",
            create_text_pdf(),
            "PNG images (.zip)",
            image_dpi=72,
        )

        self.assertEqual(len(result.files), 3)
        archive = result.files[0]
        self.assertEqual(archive.media_type, "application/zip")
        with ZipFile(io.BytesIO(archive.content)) as zip_file:
            self.assertEqual(len(zip_file.namelist()), 2)
        self.assertEqual([file.media_type for file in result.files[1:]], ["image/png"] * 2)

    def test_rejects_unsupported_output_formats(self) -> None:
        with self.assertRaises(PDFConversionError):
            convert_pdf_document("report.pdf", create_text_pdf(), "JSON (.json)")

    def test_dispatches_xlsx_outputs_and_selected_worksheet(self) -> None:
        content = create_sample_xlsx()
        csv_result = convert_document(
            "sales.xlsx",
            content,
            "CSV (.csv)",
            worksheet_name="Sales",
        )
        self.assertEqual(len(csv_result.files), 1)
        self.assertTrue(csv_result.files[0].filename.endswith(".csv"))
        self.assertIn(b"Tea,3,", csv_result.files[0].content)

        json_result = convert_document("sales.xlsx", content, "JSON (.json)")
        spreadsheet = json.loads(json_result.files[0].content)
        self.assertEqual(spreadsheet["Returns"][0]["Quantity"], 2)

        pdf_result = convert_document("sales.xlsx", content, "PDF (.pdf)")
        self.assertTrue(pdf_result.files[0].content.startswith(b"%PDF-"))

    def test_dispatches_csv_and_json_outputs(self) -> None:
        csv_content = b"Name,Count\nAda,12\n"
        xlsx_result = convert_document(
            "people.csv",
            csv_content,
            "Excel (.xlsx)",
        )
        workbook = load_workbook(io.BytesIO(xlsx_result.files[0].content), read_only=True)
        try:
            self.assertEqual(workbook["Data"]["A2"].value, "Ada")
            self.assertEqual(workbook["Data"]["B2"].value, 12)
        finally:
            workbook.close()

        csv_json = convert_document("people.csv", csv_content, "JSON (.json)")
        self.assertEqual(
            json.loads(csv_json.files[0].content),
            [{"Name": "Ada", "Count": "12"}],
        )

        json_content = json.dumps(
            {"People": [{"name": "Ada"}], "Orders": [{"id": 7}]}
        ).encode("utf-8")
        xlsx_from_json = convert_document(
            "records.json",
            json_content,
            "Excel (.xlsx)",
        )
        json_workbook = load_workbook(
            io.BytesIO(xlsx_from_json.files[0].content),
            read_only=True,
        )
        try:
            self.assertEqual(json_workbook.sheetnames, ["People", "Orders"])
        finally:
            json_workbook.close()

        csv_from_json = convert_document(
            "records.json",
            json_content,
            "CSV (.csv)",
        )
        self.assertEqual(len(csv_from_json.files), 2)
        self.assertTrue(
            all(artifact.filename.endswith(".csv") for artifact in csv_from_json.files)
        )
        self.assertTrue(
            all("/" not in artifact.filename for artifact in csv_from_json.files)
        )

    def test_rejects_unsupported_spreadsheet_output_formats(self) -> None:
        with self.assertRaises(ConversionError):
            convert_document("people.csv", b"a,b\n1,2\n", "PDF (.pdf)")

    def test_dispatches_image_conversion_and_pdf_batch(self) -> None:
        image_content = create_sample_image("PNG", size=(20, 10))
        converted = convert_document(
            "photo.png",
            image_content,
            "WEBP (.webp)",
        )
        self.assertTrue(converted.files[0].filename.endswith(".webp"))
        with self.assertRaises(ConversionError):
            convert_document("photo.png", image_content, "Unsupported (.xyz)")

        pdf = convert_image_batch_to_pdf(
            (
                ("first.png", image_content),
                ("second.jpg", create_sample_image("JPEG", size=(10, 20))),
            ),
            orientation="Landscape",
        )
        self.assertTrue(pdf.filename.endswith(".pdf"))

    def test_creates_zip_downloads_from_successful_image_artifacts(self) -> None:
        artifacts = (
            convert_document(
                "first.png",
                create_sample_image("PNG"),
                "WEBP (.webp)",
            ).files[0],
            convert_document(
                "second.jpg",
                create_sample_image("JPEG"),
                "PNG (.png)",
            ).files[0],
        )
        archive = create_download_archive("batch", artifacts, "image_batch")

        with ZipFile(io.BytesIO(archive.content)) as zip_file:
            self.assertEqual(len(zip_file.namelist()), 2)

    def test_dispatches_pptx_text_pdf_and_slide_image_downloads(self) -> None:
        content = create_sample_pptx()
        text_result = convert_document("slides.pptx", content, "TXT (.txt)")
        self.assertIn(b"First slide body", text_result.files[0].content)

        pdf_content = create_text_pdf(("First slide", "Second slide"))

        def fake_libreoffice(command, **kwargs):
            output_directory = Path(command[command.index("--outdir") + 1])
            (output_directory / "source.pdf").write_bytes(pdf_content)
            return subprocess.CompletedProcess(command, 0, "", "")

        with (
            patch(
                "convertx.converters.office_conversion.find_libreoffice",
                return_value="soffice",
            ),
            patch(
                "convertx.converters.office_conversion.subprocess.run",
                side_effect=fake_libreoffice,
            ),
        ):
            pdf_result = convert_document(
                "slides.pptx",
                content,
                "PDF (.pdf)",
            )
            image_result = convert_document(
                "slides.pptx",
                content,
                "PNG images (.zip)",
                image_dpi=72,
            )

        self.assertTrue(pdf_result.files[0].content.startswith(b"%PDF-"))
        self.assertEqual(len(image_result.files), 3)
        with ZipFile(io.BytesIO(image_result.files[0].content)) as zip_file:
            self.assertEqual(
                zip_file.namelist(),
                ["slides_slide_001.png", "slides_slide_002.png"],
            )


if __name__ == "__main__":
    unittest.main()

import unittest

from convertx.files import (
    SUPPORTED_EXTENSIONS,
    create_uploaded_document,
    format_file_size,
    get_file_extension,
)


class FileDetectionTests(unittest.TestCase):
    def test_detects_every_requested_extension_case_insensitively(self) -> None:
        filenames = (
            "sample.PDF",
            "sample.DOCX",
            "sample.XLSX",
            "sample.CSV",
            "sample.PPTX",
            "sample.JPG",
            "sample.JPEG",
            "sample.PNG",
            "sample.WEBP",
            "sample.BMP",
            "sample.TIF",
            "sample.TIFF",
            "sample.TXT",
            "sample.JSON",
            "sample.XML",
            "sample.HTML",
        )

        self.assertEqual(len(filenames), 16)
        self.assertEqual(
            {get_file_extension(filename) for filename in filenames},
            SUPPORTED_EXTENSIONS,
        )

    def test_strips_path_components_and_keeps_a_safe_display_name(self) -> None:
        document = create_uploaded_document(
            r"..\..\reports\annual report.pdf", b"sample"
        )

        self.assertEqual(document.filename, "annual report.pdf")
        self.assertEqual(document.extension, ".pdf")

    def test_output_formats_are_specific_to_the_input_type(self) -> None:
        pdf = create_uploaded_document("report.pdf", b"pdf")
        xml = create_uploaded_document("feed.xml", b"<feed />")

        self.assertIn("Word (.docx)", pdf.output_formats)
        self.assertIn("PowerPoint (.pptx)", pdf.output_formats)
        self.assertEqual(xml.output_formats, ())

    def test_rejects_unrecognized_extensions(self) -> None:
        with self.assertRaisesRegex(ValueError, "Unsupported file format"):
            create_uploaded_document("program.exe", b"not executed")

    def test_formats_file_sizes_for_upload_cards(self) -> None:
        self.assertEqual(format_file_size(500), "500 B")
        self.assertEqual(format_file_size(1536), "1.5 KB")
        self.assertEqual(format_file_size(2 * 1024 * 1024), "2.0 MB")


if __name__ == "__main__":
    unittest.main()

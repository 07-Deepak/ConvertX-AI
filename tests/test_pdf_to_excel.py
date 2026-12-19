import io
import unittest

from openpyxl import load_workbook

from convertx.converters.pdf_converter import PDFConversionError
from convertx.converters.pdf_to_excel import convert_pdf_to_excel
from tests.pdf_samples import create_table_pdf, create_text_pdf


class PDFToExcelTests(unittest.TestCase):
    def test_extracts_tables_from_multiple_pages_and_sheets(self) -> None:
        workbook_bytes = convert_pdf_to_excel(create_table_pdf())
        workbook = load_workbook(io.BytesIO(workbook_bytes), data_only=True)

        self.assertEqual(len(workbook.worksheets), 4)
        self.assertEqual(workbook.worksheets[0]["A1"].value, "Page 1 table 1")
        self.assertEqual(workbook.worksheets[1]["A2"].value, "Alpha")
        self.assertEqual(workbook.worksheets[3]["B2"].value, "4")
        workbook.close()

    def test_reports_when_no_tables_are_found(self) -> None:
        with self.assertRaisesRegex(PDFConversionError, "No extractable tables"):
            convert_pdf_to_excel(create_text_pdf(("Only text",)))


if __name__ == "__main__":
    unittest.main()

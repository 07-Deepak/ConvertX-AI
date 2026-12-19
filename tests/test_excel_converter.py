import json
import unittest

import pymupdf

from convertx.converters.conversion_errors import SpreadsheetConversionError
from convertx.converters.excel_converter import (
    convert_xlsx_to_csv,
    convert_xlsx_to_json,
    convert_xlsx_to_pdf,
    inspect_xlsx,
)
from tests.document_samples import (
    create_empty_xlsx,
    create_large_xlsx,
    create_sample_xlsx,
)


class ExcelConverterTests(unittest.TestCase):
    def test_xlsx_to_csv_exports_selected_or_all_nonempty_worksheets(self) -> None:
        content = create_sample_xlsx()
        all_exports = convert_xlsx_to_csv(content)
        sales_export = convert_xlsx_to_csv(content, "Sales")

        self.assertEqual([name for name, _ in all_exports], ["Sales", "Returns"])
        self.assertIn(b"Product,Product,\n", all_exports[0][1])
        self.assertIn("Tea,3,".encode("utf-8"), sales_export[0][1])
        with self.assertRaisesRegex(SpreadsheetConversionError, "does not exist"):
            convert_xlsx_to_csv(content, "Missing")

    def test_xlsx_to_json_preserves_worksheet_names_and_headers(self) -> None:
        converted = json.loads(convert_xlsx_to_json(create_sample_xlsx()))

        self.assertEqual(
            converted["Sales"],
            [
                {"Product": "Tea", "Product_2": 3, "Column 3": None},
                {"Product": "Coffee", "Product_2": 5, "Column 3": None},
            ],
        )
        self.assertEqual(converted["Empty"], [])
        self.assertEqual(converted["Returns"][0]["Quantity"], 2)

    def test_xlsx_to_pdf_contains_all_sheets_and_paginates_large_tables(self) -> None:
        pdf_content = convert_xlsx_to_pdf(create_large_xlsx())

        with pymupdf.open(stream=pdf_content, filetype="pdf") as document:
            self.assertGreater(document.page_count, 1)
            full_text = "\n".join(page.get_text() for page in document)
        self.assertIn("Large table", full_text)
        self.assertIn("Sample row 120", full_text)

    def test_reports_empty_and_invalid_workbooks(self) -> None:
        for content in (create_empty_xlsx(), b"not an Excel workbook"):
            with self.subTest(content_length=len(content)):
                with self.assertRaises(SpreadsheetConversionError):
                    convert_xlsx_to_csv(content)

        with self.assertRaisesRegex(SpreadsheetConversionError, "no worksheet data"):
            convert_xlsx_to_pdf(create_empty_xlsx())

    def test_inspects_worksheet_dimensions(self) -> None:
        summary = inspect_xlsx(create_sample_xlsx())

        self.assertEqual(
            [(sheet.name, sheet.rows, sheet.columns) for sheet in summary.worksheets],
            [("Sales", 3, 3), ("Empty", 1, 1), ("Returns", 2, 2)],
        )


if __name__ == "__main__":
    unittest.main()

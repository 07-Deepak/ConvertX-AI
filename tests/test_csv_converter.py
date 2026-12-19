import csv
import json
import unittest
from io import BytesIO, StringIO

from openpyxl import load_workbook

from convertx.converters.conversion_errors import SpreadsheetConversionError
from convertx.converters.csv_converter import (
    convert_csv_to_json,
    convert_csv_to_xlsx,
    convert_json_to_csv,
    convert_json_to_xlsx,
    inspect_csv,
    inspect_json,
)


class CSVConverterTests(unittest.TestCase):
    def test_csv_to_xlsx_preserves_utf8_and_infers_basic_types(self) -> None:
        content = (
            "Name,Count,Ratio,Enabled,Code,Date,Formula\n"
            "Zoë,12,2.5,true,00123,2024-12-19,=1+1\n"
        ).encode("utf-8")
        workbook_content = convert_csv_to_xlsx(content)
        workbook = load_workbook(BytesIO(workbook_content), read_only=True, data_only=True)
        try:
            worksheet = workbook["Data"]
            values = next(worksheet.iter_rows(min_row=2, values_only=True))
            self.assertEqual(values[:5], ("Zoë", 12, 2.5, True, "00123"))
            self.assertEqual(values[5].date().isoformat(), "2024-12-19")
            self.assertEqual(values[6], "'=1+1")
        finally:
            workbook.close()

    def test_csv_to_json_handles_duplicate_headers_and_missing_values(self) -> None:
        content = b"Name,Name,City\nAda,Lovelace,London\nGrace,,\n"
        converted = json.loads(convert_csv_to_json(content))

        self.assertEqual(
            converted,
            [
                {"Name": "Ada", "Name_2": "Lovelace", "City": "London"},
                {"Name": "Grace", "Name_2": None, "City": None},
            ],
        )

    def test_json_to_xlsx_flattens_nested_objects_and_creates_worksheets(self) -> None:
        content = json.dumps(
            {
                "Sales/2024": [
                    {
                        "name": "Ada",
                        "profile": {"city": "London"},
                        "tags": ["python", "data"],
                        "formula": "=1+1",
                    },
                    {"name": "Grace", "profile": {"city": "New York"}},
                ],
                "Returns": [{"ticket": 12}, {"ticket": 13, "reason": "Damaged"}],
            }
        ).encode("utf-8")
        workbook_content = convert_json_to_xlsx(content)
        workbook = load_workbook(BytesIO(workbook_content), read_only=True, data_only=True)
        try:
            self.assertEqual(workbook.sheetnames, ["Sales_2024", "Returns"])
            sales = workbook["Sales_2024"]
            rows = list(sales.iter_rows(values_only=True))
            self.assertEqual(
                rows[0],
                ("name", "profile.city", "tags", "formula"),
            )
            self.assertEqual(rows[1][1], "London")
            self.assertEqual(rows[1][2], '["python","data"]')
            self.assertEqual(rows[1][3], "'=1+1")
            self.assertIsNone(sales.cell(3, 4).value)
            returns = list(workbook["Returns"].iter_rows(values_only=True))
            self.assertEqual(returns[0], ("ticket", "reason"))
            self.assertIsNone(workbook["Returns"].cell(2, 2).value)
        finally:
            workbook.close()

    def test_json_to_csv_creates_one_utf8_file_per_named_table(self) -> None:
        content = json.dumps(
            {
                "People": [{"name": "Zoë", "age": 31}, {"name": "Ada"}],
                "Orders": [{"id": 8, "amount": 12.5}],
            }
        ).encode("utf-8")
        exports = convert_json_to_csv(content)

        self.assertEqual([name for name, _ in exports], ["People", "Orders"])
        people_rows = list(
            csv.reader(StringIO(exports[0][1].decode("utf-8"), newline=""))
        )
        self.assertEqual(people_rows, [["name", "age"], ["Zoë", "31"], ["Ada", ""]])

    def test_reports_csv_and_json_metadata(self) -> None:
        csv_summary = inspect_csv(b"Name,Age\nAda,36\n")
        json_summary = inspect_json(b'[{"name":"Ada","age":36}]')

        self.assertEqual((csv_summary.rows, csv_summary.columns), (2, 2))
        self.assertEqual(
            [(table.name, table.rows, table.columns) for table in json_summary.tables],
            [("Data", 1, 2)],
        )

    def test_rejects_empty_malformed_csv_and_invalid_json(self) -> None:
        invalid_inputs = (
            ("csv", b""),
            ("csv", b"a,b\n\"unfinished,2"),
            ("csv", b"\xff"),
            ("json", b""),
            ("json", b"{invalid"),
            ("json", b"[1, 2]"),
            ("json", b"[]"),
        )
        converters = {
            "csv": convert_csv_to_xlsx,
            "json": convert_json_to_xlsx,
        }
        for document_type, content in invalid_inputs:
            with self.subTest(document_type=document_type, content=content):
                with self.assertRaises(SpreadsheetConversionError):
                    converters[document_type](content)


if __name__ == "__main__":
    unittest.main()

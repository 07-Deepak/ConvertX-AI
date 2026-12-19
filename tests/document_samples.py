from __future__ import annotations

from io import BytesIO

from docx import Document
from openpyxl import Workbook


def create_sample_docx() -> bytes:
    document = Document()
    document.add_paragraph("Before the table")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Name"
    table.cell(0, 1).text = "Score"
    table.cell(1, 0).text = "Ada"
    table.cell(1, 1).text = "98"
    document.add_paragraph("After the table")

    output = BytesIO()
    document.save(output)
    return output.getvalue()


def create_empty_docx() -> bytes:
    output = BytesIO()
    Document().save(output)
    return output.getvalue()


def create_sample_xlsx() -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Sales"
    worksheet.append(("Product", "Product", ""))
    worksheet.append(("Tea", 3, None))
    worksheet.append(("Coffee", 5, ""))
    workbook.create_sheet("Empty")

    other_sheet = workbook.create_sheet("Returns")
    other_sheet.append(("Item", "Quantity"))
    other_sheet.append(("Mug", 2))

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def create_empty_xlsx() -> bytes:
    output = BytesIO()
    Workbook().save(output)
    return output.getvalue()


def create_large_xlsx(row_count: int = 120) -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Large table"
    worksheet.append(("Row", "Description"))
    for row_number in range(1, row_count + 1):
        worksheet.append((row_number, f"Sample row {row_number}"))

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()

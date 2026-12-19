from __future__ import annotations

from io import BytesIO

from openpyxl import Workbook
from openpyxl.worksheet.worksheet import Worksheet

from convertx.converters.pdf_converter import (
    PDFConversionError,
    ProgressCallback,
    open_validated_pdf,
    report_progress,
)


def _append_table(worksheet: Worksheet, rows: list[list[str | None]]) -> None:
    for row in rows:
        values = ["" if value is None else str(value) for value in row]
        worksheet.append(
            [
                f"'{value}" if value.startswith(("=", "+", "-", "@")) else value
                for value in values
            ]
        )


def convert_pdf_to_excel(
    content: bytes, progress_callback: ProgressCallback = None
) -> bytes:
    workbook = Workbook()
    workbook.remove(workbook.active)
    extracted_count = 0

    with open_validated_pdf(content) as document:
        page_count = document.page_count
        for page_number, page in enumerate(document, start=1):
            try:
                tables = page.find_tables().tables
            except (RuntimeError, ValueError) as error:
                raise PDFConversionError(
                    f"Could not inspect tables on PDF page {page_number}."
                ) from error

            for table_number, table in enumerate(tables, start=1):
                try:
                    rows = table.extract()
                except (RuntimeError, ValueError) as error:
                    raise PDFConversionError(
                        f"Could not extract table {table_number} on "
                        f"PDF page {page_number}."
                    ) from error

                if not rows or not any(
                    value is not None for row in rows for value in row
                ):
                    continue

                worksheet = workbook.create_sheet(
                    title=f"Page {page_number} Table {table_number}"
                )
                _append_table(worksheet, rows)
                extracted_count += 1

            report_progress(
                progress_callback,
                page_number / page_count,
                f"Checking tables on page {page_number} of {page_count}",
            )

    if extracted_count == 0:
        raise PDFConversionError(
            "No extractable tables were found in this PDF."
        )

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()

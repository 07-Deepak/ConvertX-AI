from __future__ import annotations

import csv
import json
import math
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from io import BytesIO, StringIO
from typing import Any
from zipfile import BadZipFile
from xml.etree.ElementTree import ParseError
from xml.sax.saxutils import escape

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.worksheet.worksheet import Worksheet
from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    LongTable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    TableStyle,
)

from convertx.converters.conversion_errors import ConversionError
from convertx.converters.conversion_errors import SpreadsheetConversionError
from convertx.converters.document_validation import validate_office_container
from convertx.converters.pdf_converter import ProgressCallback, report_progress

XLSX_REQUIRED_PARTS = frozenset({"[Content_Types].xml", "xl/workbook.xml"})
EXCEL_MAX_ROWS = 1_048_576
EXCEL_MAX_COLUMNS = 16_384
PDF_COLUMNS_PER_SECTION = 12
PDF_ROWS_PER_TABLE = 400


@dataclass(frozen=True, slots=True)
class WorksheetSummary:
    name: str
    rows: int
    columns: int


@dataclass(frozen=True, slots=True)
class WorkbookSummary:
    worksheets: tuple[WorksheetSummary, ...]


def _load_workbook(content: bytes):
    try:
        validate_office_container(content, "Excel workbook", XLSX_REQUIRED_PARTS)
    except ConversionError as error:
        raise SpreadsheetConversionError(str(error)) from error

    try:
        workbook = load_workbook(
            BytesIO(content),
            read_only=True,
            data_only=True,
        )
    except (
        BadZipFile,
        InvalidFileException,
        KeyError,
        OSError,
        ParseError,
        RuntimeError,
        TypeError,
        ValueError,
    ) as error:
        raise SpreadsheetConversionError(
            "This Excel workbook is corrupted or cannot be opened."
        ) from error

    if not workbook.sheetnames:
        workbook.close()
        raise SpreadsheetConversionError("This Excel workbook has no worksheets.")
    return workbook


def _has_data(row: tuple[Any, ...]) -> bool:
    return any(value is not None and value != "" for value in row)


def _worksheet_header_and_rows(
    worksheet: Worksheet,
) -> tuple[tuple[Any, ...] | None, Iterator[tuple[Any, ...]]]:
    rows = iter(worksheet.iter_rows(values_only=True))
    for row in rows:
        if _has_data(row):
            return row, rows
    return None, rows


def _normalize_headers(values: tuple[Any, ...]) -> list[str]:
    headers: list[str] = []
    used: set[str] = set()
    for index, value in enumerate(values, start=1):
        base = str(value).strip() if value is not None else ""
        if not base:
            base = f"Column {index}"
        header = base
        duplicate_number = 2
        while header.casefold() in used:
            header = f"{base}_{duplicate_number}"
            duplicate_number += 1
        headers.append(header)
        used.add(header.casefold())
    return headers


def _excel_cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    return str(value)


def escape_spreadsheet_formula(value: str) -> str:
    if value.startswith(("=", "+", "-", "@")):
        return f"'{value}"
    return value


def _json_cell_value(value: Any) -> Any:
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def inspect_xlsx(content: bytes) -> WorkbookSummary:
    workbook = _load_workbook(content)
    try:
        return WorkbookSummary(
            worksheets=tuple(
                WorksheetSummary(
                    name=worksheet.title,
                    rows=worksheet.max_row or 0,
                    columns=worksheet.max_column or 0,
                )
                for worksheet in workbook.worksheets
            )
        )
    finally:
        workbook.close()


def convert_xlsx_to_csv(
    content: bytes,
    worksheet_name: str | None = None,
    progress_callback: ProgressCallback = None,
) -> tuple[tuple[str, bytes], ...]:
    workbook = _load_workbook(content)
    if worksheet_name is not None and worksheet_name not in workbook.sheetnames:
        workbook.close()
        raise SpreadsheetConversionError(
            f"Worksheet {worksheet_name!r} does not exist in this workbook."
        )

    selected_sheets = (
        [workbook[worksheet_name]]
        if worksheet_name is not None
        else list(workbook.worksheets)
    )
    exports: list[tuple[str, bytes]] = []
    try:
        for sheet_index, worksheet in enumerate(selected_sheets, start=1):
            output = StringIO(newline="")
            writer = csv.writer(output, lineterminator="\n")
            has_data = False
            row_count = 0
            for row_count, row in enumerate(
                worksheet.iter_rows(values_only=True), start=1
            ):
                if _has_data(row):
                    has_data = True
                writer.writerow(
                    escape_spreadsheet_formula(_excel_cell_text(value))
                    for value in row
                )
                if row_count % 1000 == 0:
                    total_rows = max(worksheet.max_row or row_count, 1)
                    report_progress(
                        progress_callback,
                        (sheet_index - 1 + row_count / total_rows)
                        / len(selected_sheets),
                        f"Exporting {worksheet.title}, row {row_count}",
                    )

            if has_data:
                exports.append((worksheet.title, output.getvalue().encode("utf-8")))
            elif worksheet_name is not None:
                raise SpreadsheetConversionError(
                    f"Worksheet {worksheet.title!r} is empty."
                )

            report_progress(
                progress_callback,
                sheet_index / len(selected_sheets),
                f"Exported worksheet {sheet_index} of {len(selected_sheets)}",
            )
    except SpreadsheetConversionError:
        raise
    except (BadZipFile, OSError, ParseError, RuntimeError, TypeError, ValueError) as error:
        raise SpreadsheetConversionError(
            "This Excel workbook is corrupted or cannot be read."
        ) from error
    finally:
        workbook.close()

    if not exports:
        raise SpreadsheetConversionError(
            "No non-empty worksheets were found to export as CSV."
        )
    return tuple(exports)


def convert_xlsx_to_json(
    content: bytes,
    progress_callback: ProgressCallback = None,
) -> bytes:
    workbook = _load_workbook(content)
    spreadsheet: dict[str, list[dict[str, Any]]] = {}
    try:
        sheet_count = len(workbook.worksheets)
        for sheet_index, worksheet in enumerate(workbook.worksheets, start=1):
            header_row, rows = _worksheet_header_and_rows(worksheet)
            records: list[dict[str, Any]] = []
            if header_row is not None:
                headers = _normalize_headers(header_row)
                for row_index, row in enumerate(rows, start=2):
                    if not _has_data(row):
                        continue
                    records.append(
                        {
                            header: _json_cell_value(
                                row[column_index]
                                if column_index < len(row)
                                else None
                            )
                            for column_index, header in enumerate(headers)
                        }
                    )
                    if row_index % 1000 == 0:
                        report_progress(
                            progress_callback,
                            (
                                sheet_index
                                - 1
                                + row_index / max(worksheet.max_row or 1, 1)
                            )
                            / sheet_count,
                            f"Reading {worksheet.title}, row {row_index}",
                        )

            spreadsheet[worksheet.title] = records
            report_progress(
                progress_callback,
                sheet_index / sheet_count,
                f"Converted worksheet {sheet_index} of {sheet_count}",
            )
    except (BadZipFile, OSError, ParseError, RuntimeError, TypeError, ValueError) as error:
        raise SpreadsheetConversionError(
            "This Excel workbook is corrupted or cannot be read."
        ) from error
    finally:
        workbook.close()

    try:
        return json.dumps(
            spreadsheet,
            ensure_ascii=False,
            allow_nan=False,
            indent=2,
        ).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise SpreadsheetConversionError(
            "The workbook contains values that cannot be represented in JSON."
        ) from error


def convert_xlsx_to_pdf(
    content: bytes,
    progress_callback: ProgressCallback = None,
) -> bytes:
    workbook = _load_workbook(content)
    output = BytesIO()
    page_width, _ = landscape(letter)
    margin = 0.4 * inch
    available_width = page_width - 2 * margin
    styles = getSampleStyleSheet()
    heading_style = styles["Heading2"]
    header_style = ParagraphStyle(
        "ConvertXHeader",
        parent=styles["BodyText"],
        fontName="Helvetica-Bold",
        fontSize=7,
        leading=8,
        textColor=colors.white,
    )
    cell_style = ParagraphStyle(
        "ConvertXCell",
        parent=styles["BodyText"],
        fontSize=7,
        leading=8,
    )
    table_style = TableStyle(
        [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#244A64")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]
    )
    story: list[Any] = []
    content_sheet_count = 0

    try:
        for sheet_index, worksheet in enumerate(workbook.worksheets, start=1):
            header_row, _ = _worksheet_header_and_rows(worksheet)
            if header_row is None:
                report_progress(
                    progress_callback,
                    sheet_index / len(workbook.worksheets),
                    f"Skipping empty worksheet {worksheet.title}",
                )
                continue

            content_sheet_count += 1
            headers = _normalize_headers(header_row)
            for start in range(0, len(headers), PDF_COLUMNS_PER_SECTION):
                end = min(start + PDF_COLUMNS_PER_SECTION, len(headers))
                if story:
                    story.append(PageBreak())
                story.append(
                    Paragraph(
                        f"{escape(worksheet.title)} — columns "
                        f"{start + 1}-{end} of {len(headers)}",
                        heading_style,
                    )
                )
                story.append(Spacer(1, 0.12 * inch))
                header_cells = [
                    Paragraph(escape(header), header_style)
                    for header in headers[start:end]
                ]
                table_rows: list[list[Any]] = [header_cells]
                row_count = 0
                for row in worksheet.iter_rows(values_only=True):
                    if not _has_data(row):
                        continue
                    row_count += 1
                    table_rows.append(
                        [
                            Paragraph(
                                escape(
                                    _excel_cell_text(
                                        row[column_index]
                                        if column_index < len(row)
                                        else None
                                    )
                                ),
                                cell_style,
                            )
                            for column_index in range(start, end)
                        ]
                    )
                    if len(table_rows) >= PDF_ROWS_PER_TABLE + 1:
                        story.append(
                            LongTable(
                                table_rows,
                                colWidths=[available_width / (end - start)]
                                * (end - start),
                                repeatRows=1,
                                splitByRow=1,
                                style=table_style,
                            )
                        )
                        table_rows = [list(header_cells)]

                if len(table_rows) > 1:
                    story.append(
                        LongTable(
                            table_rows,
                            colWidths=[available_width / (end - start)]
                            * (end - start),
                            repeatRows=1,
                            splitByRow=1,
                            style=table_style,
                        )
                    )
                report_progress(
                    progress_callback,
                    (sheet_index - 1 + end / len(headers)) / len(workbook.worksheets),
                    f"Formatting {worksheet.title}, rows {row_count}",
                )
    except SpreadsheetConversionError:
        raise
    except (
        BadZipFile,
        OSError,
        ParseError,
        RuntimeError,
        TypeError,
        ValueError,
    ) as error:
        raise SpreadsheetConversionError(
            "This Excel workbook could not be formatted as a PDF."
        ) from error
    finally:
        workbook.close()

    if content_sheet_count == 0:
        raise SpreadsheetConversionError(
            "This Excel workbook contains no worksheet data to export."
        )
    try:
        document = SimpleDocTemplate(
            output,
            pagesize=landscape(letter),
            rightMargin=margin,
            leftMargin=margin,
            topMargin=margin,
            bottomMargin=margin,
            title="ConvertX spreadsheet export",
        )
        document.build(story)
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        raise SpreadsheetConversionError(
            "The spreadsheet could not be rendered as a PDF."
        ) from error

    converted = output.getvalue()
    if not converted:
        raise SpreadsheetConversionError("PDF export produced an empty file.")
    return converted

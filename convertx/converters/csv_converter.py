from __future__ import annotations

import csv
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from io import BytesIO, StringIO, TextIOWrapper
import json
import math
import re
from typing import Any

from openpyxl import Workbook

from convertx.converters.conversion_errors import SpreadsheetConversionError
from convertx.converters.excel_converter import (
    EXCEL_MAX_COLUMNS,
    EXCEL_MAX_ROWS,
    escape_spreadsheet_formula,
)
from convertx.converters.pdf_converter import ProgressCallback, report_progress

INTEGER_PATTERN = re.compile(r"^[+-]?(?:0|[1-9]\d*)$")
FLOAT_PATTERN = re.compile(
    r"^[+-]?(?:(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?|\d+[eE][+-]?\d+)$"
)
EXCEL_INVALID_SHEET_CHARACTERS = re.compile(r"[\\/*?:\[\]]")


@dataclass(frozen=True, slots=True)
class TabularSummary:
    rows: int
    columns: int


@dataclass(frozen=True, slots=True)
class JsonTableSummary:
    name: str
    rows: int
    columns: int


@dataclass(frozen=True, slots=True)
class JsonSummary:
    tables: tuple[JsonTableSummary, ...]


@contextmanager
def _open_csv_reader(content: bytes) -> Generator[Any, None, None]:
    if not content:
        raise SpreadsheetConversionError("The CSV file is empty.")

    text_stream = TextIOWrapper(BytesIO(content), encoding="utf-8-sig", newline="")
    try:
        yield csv.reader(text_stream, strict=True)
    except UnicodeDecodeError as error:
        raise SpreadsheetConversionError(
            "The CSV file must use UTF-8 encoding."
        ) from error
    except csv.Error as error:
        raise SpreadsheetConversionError(
            "The CSV file contains invalid quoting or row data."
        ) from error
    finally:
        text_stream.close()


def _close_write_only_workbook(workbook: Workbook) -> None:
    for worksheet in workbook.worksheets:
        if not worksheet.closed:
            worksheet.close()


def _read_json_tables(
    content: bytes,
) -> tuple[tuple[str, tuple[dict[str, Any], ...]], ...]:
    if not content:
        raise SpreadsheetConversionError("The JSON file is empty.")
    try:
        text = content.decode("utf-8-sig")

        def reject_non_finite(value: str) -> None:
            raise ValueError(f"Invalid JSON numeric value: {value}")

        data = json.loads(text, parse_constant=reject_non_finite)
    except UnicodeDecodeError as error:
        raise SpreadsheetConversionError(
            "The JSON file must use UTF-8 encoding."
        ) from error
    except (json.JSONDecodeError, ValueError) as error:
        raise SpreadsheetConversionError("The JSON file is invalid.") from error

    if isinstance(data, list):
        source_tables = (("Data", data),)
    elif isinstance(data, dict) and data and all(
        isinstance(records, list) for records in data.values()
    ):
        source_tables = tuple((str(name), records) for name, records in data.items())
    else:
        raise SpreadsheetConversionError(
            "JSON must contain an array of objects or an object of named arrays."
        )

    tables: list[tuple[str, tuple[dict[str, Any], ...]]] = []
    for name, records in source_tables:
        if not records:
            raise SpreadsheetConversionError(
                f"JSON table {name!r} does not contain any records."
            )
        if not all(isinstance(record, dict) for record in records):
            raise SpreadsheetConversionError(
                f"Every record in JSON table {name!r} must be an object."
            )
        tables.append((name, tuple(_flatten_json_record(record) for record in records)))
    return tuple(tables)


def _flatten_json_record(
    record: dict[str, Any],
    prefix: str = "",
) -> dict[str, Any]:
    flattened: dict[str, Any] = {}
    for key, value in record.items():
        column_name = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(value, dict):
            if value:
                flattened.update(_flatten_json_record(value, column_name))
            else:
                flattened[column_name] = "{}"
        elif isinstance(value, list):
            try:
                flattened[column_name] = json.dumps(
                    value,
                    ensure_ascii=False,
                    allow_nan=False,
                    separators=(",", ":"),
                )
            except (TypeError, ValueError) as error:
                raise SpreadsheetConversionError(
                    "Nested JSON arrays contain unsupported values."
                ) from error
        else:
            flattened[column_name] = value
    return flattened


def _headers_for_records(records: tuple[dict[str, Any], ...]) -> list[str]:
    headers: list[str] = []
    seen: set[str] = set()
    for record in records:
        for header in record:
            if header not in seen:
                headers.append(header)
                seen.add(header)
    if not headers:
        raise SpreadsheetConversionError(
            "JSON records do not contain any fields to export."
        )
    return headers


def _safe_sheet_title(name: str, used_names: set[str]) -> str:
    base = EXCEL_INVALID_SHEET_CHARACTERS.sub("_", name).strip("'")[:31]
    base = base or "Data"
    title = base
    suffix = 2
    while title.casefold() in used_names:
        suffix_text = f"_{suffix}"
        title = f"{base[: 31 - len(suffix_text)]}{suffix_text}"
        suffix += 1
    used_names.add(title.casefold())
    return title


def _excel_safe_value(value: Any) -> Any:
    if isinstance(value, str):
        return escape_spreadsheet_formula(value)
    if isinstance(value, (datetime, date)):
        return value
    if value is None or isinstance(value, (int, float, bool)):
        if isinstance(value, float) and not math.isfinite(value):
            return None
        return value
    return str(value)


def _csv_safe_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        value = value.isoformat()
    elif isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return escape_spreadsheet_formula(str(value))


def _infer_csv_value(value: str) -> Any:
    if value == "":
        return None
    candidate = value.strip()
    if not candidate:
        return value
    if candidate.casefold() in ("true", "false"):
        return candidate.casefold() == "true"
    if INTEGER_PATTERN.fullmatch(candidate):
        digits = candidate.lstrip("+-")
        if len(digits) <= 15:
            return int(candidate)
        return value
    if FLOAT_PATTERN.fullmatch(candidate):
        number = float(candidate)
        if math.isfinite(number):
            return number
        return value
    if "T" in candidate or " " in candidate:
        try:
            return datetime.fromisoformat(candidate)
        except ValueError:
            pass
    if "-" in candidate:
        try:
            return date.fromisoformat(candidate)
        except ValueError:
            pass
    return escape_spreadsheet_formula(value)


def _normalize_csv_headers(values: list[str], column_count: int) -> list[str]:
    headers: list[str] = []
    used: set[str] = set()
    for index in range(column_count):
        value = values[index] if index < len(values) else ""
        base = value.strip() or f"Column {index + 1}"
        header = base
        duplicate_number = 2
        while header.casefold() in used:
            header = f"{base}_{duplicate_number}"
            duplicate_number += 1
        headers.append(header)
        used.add(header.casefold())
    return headers


def inspect_csv(content: bytes) -> TabularSummary:
    row_count = 0
    column_count = 0
    has_data = False
    with _open_csv_reader(content) as reader:
        for row in reader:
            row_count += 1
            column_count = max(column_count, len(row))
            has_data = has_data or any(value.strip() for value in row)

    if not has_data:
        raise SpreadsheetConversionError("The CSV file does not contain any data.")
    return TabularSummary(rows=row_count, columns=column_count)


def inspect_json(content: bytes) -> JsonSummary:
    tables = _read_json_tables(content)
    return JsonSummary(
        tables=tuple(
            JsonTableSummary(
                name=name,
                rows=len(records),
                columns=len(_headers_for_records(records)),
            )
            for name, records in tables
        )
    )


def convert_csv_to_xlsx(
    content: bytes,
    progress_callback: ProgressCallback = None,
) -> bytes:
    workbook = Workbook(write_only=True)
    worksheet = workbook.create_sheet("Data")
    row_count = 0
    has_data = False
    try:
        with _open_csv_reader(content) as reader:
            for row_count, row in enumerate(reader, start=1):
                if row_count > EXCEL_MAX_ROWS:
                    raise SpreadsheetConversionError(
                        f"CSV exceeds Excel's {EXCEL_MAX_ROWS:,}-row limit."
                    )
                if len(row) > EXCEL_MAX_COLUMNS:
                    raise SpreadsheetConversionError(
                        f"CSV exceeds Excel's {EXCEL_MAX_COLUMNS:,}-column limit."
                    )
                has_data = has_data or any(value.strip() for value in row)
                converted_row = (
                    [escape_spreadsheet_formula(value) for value in row]
                    if row_count == 1
                    else [_infer_csv_value(value) for value in row]
                )
                worksheet.append(converted_row)
                if row_count % 1000 == 0:
                    report_progress(
                        progress_callback,
                        min(0.95, row_count / (row_count + 1000)),
                        f"Reading CSV row {row_count}",
                    )

        if not has_data:
            raise SpreadsheetConversionError(
                "The CSV file does not contain any data."
            )

        output = BytesIO()
        workbook.save(output)
        converted = output.getvalue()
    except SpreadsheetConversionError:
        raise
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        raise SpreadsheetConversionError(
            "The CSV data could not be written to an Excel workbook."
        ) from error
    finally:
        _close_write_only_workbook(workbook)

    report_progress(progress_callback, 1.0, "Excel workbook created")
    return converted


def convert_csv_to_json(
    content: bytes,
    progress_callback: ProgressCallback = None,
) -> bytes:
    summary = inspect_csv(content)
    with _open_csv_reader(content) as reader:
        first_row = next(reader, None)
        if first_row is None:
            raise SpreadsheetConversionError(
                "The CSV file does not contain any data."
            )
        headers = _normalize_csv_headers(first_row, summary.columns)
        output = StringIO()
        output.write("[")
        for row_number, row in enumerate(reader, start=2):
            if row_number > 2:
                output.write(",")
            record = {
                headers[index]: (
                    row[index] if index < len(row) and row[index] else None
                )
                for index in range(len(headers))
            }
            output.write(
                json.dumps(
                    record,
                    ensure_ascii=False,
                    allow_nan=False,
                    separators=(",", ":"),
                )
            )
            if row_number % 1000 == 0:
                report_progress(
                    progress_callback,
                    min(0.95, row_number / max(summary.rows, row_number)),
                    f"Converting CSV row {row_number - 1}",
                )
        output.write("]")

    report_progress(progress_callback, 1.0, "JSON document created")
    return output.getvalue().encode("utf-8")


def convert_json_to_xlsx(
    content: bytes,
    progress_callback: ProgressCallback = None,
) -> bytes:
    tables = _read_json_tables(content)
    workbook = Workbook(write_only=True)
    used_sheet_names: set[str] = set()
    try:
        for table_index, (name, records) in enumerate(tables, start=1):
            headers = _headers_for_records(records)
            worksheet = workbook.create_sheet(
                _safe_sheet_title(name, used_sheet_names)
            )
            worksheet.append(headers)
            for row_index, record in enumerate(records, start=1):
                if row_index + 1 > EXCEL_MAX_ROWS:
                    raise SpreadsheetConversionError(
                        f"JSON table {name!r} exceeds Excel's "
                        f"{EXCEL_MAX_ROWS:,}-row limit."
                    )
                if len(headers) > EXCEL_MAX_COLUMNS:
                    raise SpreadsheetConversionError(
                        f"JSON table {name!r} exceeds Excel's "
                        f"{EXCEL_MAX_COLUMNS:,}-column limit."
                    )
                worksheet.append(
                    [_excel_safe_value(record.get(header)) for header in headers]
                )
                if row_index % 1000 == 0:
                    report_progress(
                        progress_callback,
                        (table_index - 1 + row_index / len(records)) / len(tables),
                        f"Writing {name}, record {row_index}",
                    )
            report_progress(
                progress_callback,
                table_index / len(tables),
                f"Created worksheet {table_index} of {len(tables)}",
            )

        output = BytesIO()
        workbook.save(output)
        converted = output.getvalue()
    except SpreadsheetConversionError:
        raise
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        raise SpreadsheetConversionError(
            "The JSON data could not be written to an Excel workbook."
        ) from error
    finally:
        _close_write_only_workbook(workbook)

    if not converted:
        raise SpreadsheetConversionError("Excel export produced an empty workbook.")
    return converted


def convert_json_to_csv(
    content: bytes,
    progress_callback: ProgressCallback = None,
) -> tuple[tuple[str, bytes], ...]:
    tables = _read_json_tables(content)
    exports: list[tuple[str, bytes]] = []
    try:
        for table_index, (name, records) in enumerate(tables, start=1):
            headers = _headers_for_records(records)
            output = StringIO(newline="")
            writer = csv.writer(output, lineterminator="\n")
            writer.writerow(headers)
            for row_index, record in enumerate(records, start=1):
                writer.writerow(
                    [_csv_safe_value(record.get(header)) for header in headers]
                )
                if row_index % 1000 == 0:
                    report_progress(
                        progress_callback,
                        (table_index - 1 + row_index / len(records)) / len(tables),
                        f"Writing {name}, record {row_index}",
                    )
            exports.append((name, output.getvalue().encode("utf-8")))
            report_progress(
                progress_callback,
                table_index / len(tables),
                f"Created CSV {table_index} of {len(tables)}",
            )
    except SpreadsheetConversionError:
        raise
    except (csv.Error, TypeError, ValueError) as error:
        raise SpreadsheetConversionError(
            "The JSON records could not be exported as CSV."
        ) from error
    return tuple(exports)

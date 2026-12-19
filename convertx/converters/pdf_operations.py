from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import re

import pymupdf

from convertx.converters.pdf_converter import (
    PDFConversionError,
    ProgressCallback,
    open_validated_pdf,
    report_progress,
)

PAGE_RANGE_PATTERN = re.compile(r"^\s*(\d+)\s*(?:-\s*(\d+)\s*)?$")
ROTATION_ANGLES = (90, 180, 270)


@dataclass(frozen=True, slots=True)
class SplitPDFRange:
    first_page: int
    last_page: int
    content: bytes


def parse_page_ranges(
    ranges: str, page_count: int
) -> tuple[tuple[int, int], ...]:
    if not ranges.strip():
        raise PDFConversionError("Enter one or more page ranges, such as 1-3,5.")

    parsed_ranges: list[tuple[int, int]] = []
    selected_pages: set[int] = set()
    for section in ranges.split(","):
        match = PAGE_RANGE_PATTERN.fullmatch(section)
        if match is None:
            raise PDFConversionError(
                f"Invalid page range {section!r}. Use numbers such as 1,3-5."
            )

        first_page = int(match.group(1))
        last_page = int(match.group(2) or first_page)
        if first_page < 1 or last_page > page_count:
            raise PDFConversionError(
                f"Page ranges must be between 1 and {page_count}."
            )
        if first_page > last_page:
            raise PDFConversionError(
                f"Page range {section!r} must start before it ends."
            )

        pages = set(range(first_page, last_page + 1))
        if selected_pages & pages:
            raise PDFConversionError("Page ranges cannot contain duplicate pages.")
        selected_pages.update(pages)
        parsed_ranges.append((first_page, last_page))

    return tuple(parsed_ranges)


def merge_pdf_bytes(
    pdf_contents: Sequence[bytes],
    progress_callback: ProgressCallback = None,
) -> bytes:
    if len(pdf_contents) < 2:
        raise PDFConversionError("Select at least two PDF files to merge.")

    merged = pymupdf.open()
    try:
        for index, content in enumerate(pdf_contents, start=1):
            with open_validated_pdf(content) as source:
                merged.insert_pdf(source)
            report_progress(
                progress_callback,
                index / len(pdf_contents),
                f"Merging PDF {index} of {len(pdf_contents)}",
            )

        if merged.page_count == 0:
            raise PDFConversionError("The selected PDFs contain no pages.")
        return merged.tobytes(garbage=4, deflate=True, clean=True)
    except (RuntimeError, ValueError) as error:
        if isinstance(error, PDFConversionError):
            raise
        raise PDFConversionError("The selected PDFs could not be merged.") from error
    finally:
        merged.close()


def split_pdf_bytes(
    content: bytes,
    page_ranges: str,
    progress_callback: ProgressCallback = None,
) -> tuple[SplitPDFRange, ...]:
    split_files: list[SplitPDFRange] = []
    with open_validated_pdf(content) as source:
        ranges = parse_page_ranges(page_ranges, source.page_count)
        for index, (first_page, last_page) in enumerate(ranges, start=1):
            result = pymupdf.open()
            try:
                result.insert_pdf(
                    source,
                    from_page=first_page - 1,
                    to_page=last_page - 1,
                )
                split_files.append(
                    SplitPDFRange(
                        first_page=first_page,
                        last_page=last_page,
                        content=result.tobytes(garbage=4, deflate=True, clean=True),
                    )
                )
            except (RuntimeError, ValueError) as error:
                raise PDFConversionError(
                    f"Could not split pages {first_page}-{last_page}."
                ) from error
            finally:
                result.close()

            report_progress(
                progress_callback,
                index / len(ranges),
                f"Creating PDF for pages {first_page}-{last_page}",
            )

    return tuple(split_files)


def compress_pdf_bytes(
    content: bytes, progress_callback: ProgressCallback = None
) -> bytes:
    with open_validated_pdf(content) as document:
        report_progress(progress_callback, 0.1, "Optimizing PDF images and streams")
        try:
            document.rewrite_images(
                dpi_threshold=150,
                dpi_target=120,
                quality=75,
            )
            compressed = document.tobytes(
                garbage=4,
                deflate=True,
                deflate_images=True,
                clean=True,
            )
        except (RuntimeError, ValueError) as error:
            raise PDFConversionError("This PDF could not be optimized.") from error

    if not compressed:
        raise PDFConversionError("PDF optimization produced an empty file.")
    report_progress(progress_callback, 1.0, "PDF optimization complete")
    return compressed


def rotate_pdf_bytes(
    content: bytes,
    degrees: int,
    page_ranges: str = "",
    progress_callback: ProgressCallback = None,
) -> bytes:
    if degrees not in ROTATION_ANGLES:
        raise PDFConversionError("Choose a rotation of 90, 180, or 270 degrees.")

    with open_validated_pdf(content) as document:
        if page_ranges.strip():
            ranges = parse_page_ranges(page_ranges, document.page_count)
            page_indices = {
                page_number
                for first_page, last_page in ranges
                for page_number in range(first_page - 1, last_page)
            }
        else:
            page_indices = set(range(document.page_count))

        for index, page_number in enumerate(sorted(page_indices), start=1):
            page = document[page_number]
            page.set_rotation((page.rotation + degrees) % 360)
            report_progress(
                progress_callback,
                index / len(page_indices),
                f"Rotating page {page_number + 1} of {document.page_count}",
            )
        output = document.tobytes(garbage=4, deflate=True, clean=True)

    return output

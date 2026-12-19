from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO, StringIO
import csv
import re
import shutil
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

import pymupdf
import pytesseract
from PIL import Image
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.text.paragraph import CT_P
from docx.oxml.table import CT_Tbl
from docx.table import Table
from docx.text.paragraph import Paragraph
from openpyxl import load_workbook
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from reportlab.lib.pagesizes import letter
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen import canvas

from convertx.converters.pdf_operations import parse_page_ranges
from convertx.converters.pdf_converter import PDFConversionError
from convertx.services.translation_service import GeminiTranslationService, TranslationError


@dataclass(frozen=True, slots=True)
class TranslationArtifact:
    filename: str
    mime_type: str
    content: bytes


@dataclass(frozen=True, slots=True)
class DocumentTranslationResult:
    artifacts: tuple[TranslationArtifact, ...]
    preview: str
    detected_language: str


def _safe_stem(filename: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", filename.rsplit(".", 1)[0]).strip(" ._-")
    return stem or "translated_document"


def _artifact_filename(filename: str, suffix: str, extension: str) -> str:
    return f"{_safe_stem(filename)}_{suffix}.{extension}"


def _ocr_available() -> bool:
    return shutil.which("tesseract") is not None


def _ocr_pdf_page(page: pymupdf.Page) -> str:
    if not _ocr_available():
        raise PDFConversionError(
            "This scanned PDF contains no selectable text, and the Tesseract OCR "
            "executable is not installed or is not on PATH."
        )
    pixmap = page.get_pixmap(dpi=200, alpha=False)
    image = Image.open(BytesIO(pixmap.tobytes("png")))
    return pytesseract.image_to_string(image)


def _ocr_pdf_content(content: bytes) -> tuple[list[str], list[tuple[float, float]]]:
    try:
        document = pymupdf.open(stream=content, filetype="pdf")
    except Exception as error:
        raise PDFConversionError("The PDF is corrupted or unreadable.") from error

    try:
        if document.needs_pass:
            raise PDFConversionError(
                "Password-protected PDFs cannot be translated. Remove the password first."
            )
        if document.page_count == 0:
            raise PDFConversionError("The PDF contains no pages.")

        texts: list[str] = []
        sizes: list[tuple[float, float]] = []
        for page in document:
            text = page.get_text("text").strip()
            if not text:
                text = _ocr_pdf_page(page).strip()
            if not text:
                raise PDFConversionError(
                    "A PDF page contains no selectable or OCR-readable text."
                )
            texts.append(text)
            sizes.append((page.rect.width, page.rect.height))
        return texts, sizes
    finally:
        document.close()


def _draw_wrapped_text(
    page_canvas: canvas.Canvas,
    text: str,
    x: float,
    y: float,
    width: float,
    font_name: str,
    font_size: float,
) -> float:
    page_canvas.setFont(font_name, font_size)
    leading = font_size * 1.35
    remaining_lines: list[str] = []
    for source_line in text.splitlines() or ("",):
        words = source_line.split()
        if not words:
            remaining_lines.append("")
            continue
        current = words[0]
        for word in words[1:]:
            candidate = f"{current} {word}"
            if page_canvas.stringWidth(candidate, font_name, font_size) <= width:
                current = candidate
            else:
                remaining_lines.append(current)
                current = word
        remaining_lines.append(current)

    for line in remaining_lines:
        if y < 36:
            page_canvas.showPage()
            page_canvas.setFont(font_name, font_size)
            y = 756
        page_canvas.drawString(x, y, line)
        y -= leading
    return y


def _create_translated_pdf(
    original_texts: Sequence[str],
    translated_texts: Sequence[str],
    sizes: Sequence[tuple[float, float]],
    bilingual_mode: str,
) -> bytes:
    output = BytesIO()
    page_canvas = canvas.Canvas(output)
    for index, (original, translated, (width, height)) in enumerate(
        zip(original_texts, translated_texts, sizes),
        start=1,
    ):
        page_canvas.setPageSize((width, height))
        margin = 36
        if bilingual_mode == "Side-by-side translation":
            column_width = (width - margin * 3) / 2
            _draw_wrapped_text(
                page_canvas,
                original,
                margin,
                height - margin,
                column_width,
                "Helvetica",
                9,
            )
            _draw_wrapped_text(
                page_canvas,
                translated,
                margin * 2 + column_width,
                height - margin,
                column_width,
                "Helvetica",
                9,
            )
        elif bilingual_mode == "Original followed by translation":
            y = height - margin
            y = _draw_wrapped_text(
                page_canvas, original, margin, y, width - 2 * margin,
                "Helvetica", 9,
            )
            y -= 18
            if y < 36:
                page_canvas.showPage()
                page_canvas.setPageSize((width, height))
                y = height - margin
            _draw_wrapped_text(
                page_canvas, translated, margin, y, width - 2 * margin,
                "Helvetica", 9,
            )
        else:
            _draw_wrapped_text(
                page_canvas,
                translated,
                margin,
                height - margin,
                width - 2 * margin,
                "Helvetica",
                9,
            )
        page_canvas.showPage()
    page_canvas.save()
    return output.getvalue()


def _copy_paragraph_text(paragraph: Paragraph, text: str, preserve_formatting: bool) -> None:
    if not paragraph.runs:
        if text:
            paragraph.add_run(text)
        return
    if preserve_formatting:
        first_run = paragraph.runs[0]
        first_run.text = text
        for run in paragraph.runs[1:]:
            run.text = ""
    else:
        for run in paragraph.runs:
            run.text = ""
        if text:
            paragraph.add_run(text)


def _insert_paragraph_after(paragraph: Paragraph, new_text: str) -> None:
    new_paragraph = OxmlElement("w:p")
    paragraph._p.addnext(new_paragraph)
    copied = Paragraph(new_paragraph, paragraph._parent)
    copied.text = new_text


def _translate_docx(
    content: bytes,
    service: GeminiTranslationService,
    source_language: str,
    target_language: str,
    preserve_formatting: bool,
    bilingual_mode: str,
    progress_callback,
) -> bytes:
    try:
        document = Document(BytesIO(content))
    except Exception as error:
        raise TranslationError("This DOCX file is corrupted or unreadable.") from error

    original_items: list[tuple[str, object]] = []
    for child in document.element.body.iterchildren():
        if isinstance(child, CT_P):
            paragraph = Paragraph(child, document)
            if paragraph.text.strip():
                original_items.append(("paragraph", paragraph))
        elif isinstance(child, CT_Tbl):
            table = Table(child, document)
            for row in table.rows:
                for cell in row.cells:
                    for paragraph in cell.paragraphs:
                        if paragraph.text.strip():
                            original_items.append(("paragraph", paragraph))
    if not original_items:
        raise TranslationError("The Word document contains no text.")

    for index, (_, item) in enumerate(original_items, start=1):
        paragraph = item
        result = service.translate_text(
            paragraph.text,
            source_language,
            target_language,
        )
        if bilingual_mode == "Original followed by translation":
            _insert_paragraph_after(paragraph, result.text)
        else:
            _copy_paragraph_text(paragraph, result.text, preserve_formatting)
        if progress_callback is not None:
            progress_callback(index / len(original_items), f"Translated Word text {index} of {len(original_items)}")

    output = BytesIO()
    document.save(output)
    return output.getvalue()


def _translate_pptx(
    content: bytes,
    service: GeminiTranslationService,
    source_language: str,
    target_language: str,
    preserve_formatting: bool,
    bilingual_mode: str,
    selected_slides: set[int] | None,
    progress_callback,
) -> bytes:
    try:
        presentation = Presentation(BytesIO(content))
    except Exception as error:
        raise TranslationError("This PPTX file is corrupted or unreadable.") from error
    if not presentation.slides:
        raise TranslationError("The PowerPoint presentation contains no slides.")

    text_items: list[object] = []
    for slide_number, slide in enumerate(presentation.slides, start=1):
        if selected_slides is not None and slide_number not in selected_slides:
            continue
        for shape in slide.shapes:
            if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
                continue
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    for cell in row.cells:
                        for paragraph in cell.text_frame.paragraphs:
                            if paragraph.text.strip():
                                text_items.append(paragraph)
            elif getattr(shape, "has_text_frame", False):
                for paragraph in shape.text_frame.paragraphs:
                    if paragraph.text.strip():
                        text_items.append(paragraph)

    if not text_items:
        raise TranslationError("The selected PowerPoint slides contain no text.")

    for index, paragraph in enumerate(text_items, start=1):
        result = service.translate_text(
            paragraph.text,
            source_language,
            target_language,
        )
        if bilingual_mode == "Original followed by translation":
            paragraph.text = f"{paragraph.text}\n{result.text}"
        else:
            _copy_paragraph_text(paragraph, result.text, preserve_formatting)
        if progress_callback is not None:
            progress_callback(index / len(text_items), f"Translated slide text {index} of {len(text_items)}")

    output = BytesIO()
    presentation.save(output)
    return output.getvalue()


def _translate_xlsx(
    content: bytes,
    service: GeminiTranslationService,
    source_language: str,
    target_language: str,
    selected_sheets: set[str] | None,
    translate_headers: bool,
    progress_callback,
) -> bytes:
    try:
        workbook = load_workbook(BytesIO(content), data_only=False)
    except Exception as error:
        raise TranslationError("This XLSX file is corrupted or unreadable.") from error
    if not workbook.sheetnames:
        raise TranslationError("The Excel workbook contains no worksheets.")

    translated_any = False
    total_cells = sum(
        1
        for worksheet in workbook.worksheets
        if selected_sheets is None or worksheet.title in selected_sheets
        for row in worksheet.iter_rows()
        for cell in row
        if isinstance(cell.value, str) and bool(cell.value.strip())
        and (not cell.value.startswith("="))
    )
    processed = 0
    for worksheet in workbook.worksheets:
        if selected_sheets is not None and worksheet.title not in selected_sheets:
            continue
        for row in worksheet.iter_rows():
            for cell in row:
                value = cell.value
                if not isinstance(value, str) or not value.strip():
                    continue
                if value.startswith("="):
                    continue
                if cell.row == 1 and not translate_headers:
                    continue
                translated = service.translate_text(
                    value,
                    source_language,
                    target_language,
                ).text
                cell.value = translated
                translated_any = True
                processed += 1
                if progress_callback is not None and total_cells:
                    progress_callback(processed / total_cells, f"Translated Excel cell {processed} of {total_cells}")
    if not translated_any:
        raise TranslationError("The selected Excel sheets contain no translatable text.")

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _translate_txt(
    content: bytes,
    service: GeminiTranslationService,
    source_language: str,
    target_language: str,
    bilingual_mode: str,
) -> tuple[bytes, str]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise TranslationError("The TXT file must use UTF-8 encoding.") from error
    if not text.strip():
        raise TranslationError("The text file contains no text.")

    result = service.translate_text(text, source_language, target_language)
    if bilingual_mode == "Original followed by translation":
        output_text = f"{text.rstrip()}\n\n{result.text}"
    elif bilingual_mode == "Separate files":
        output_text = result.text
    elif bilingual_mode == "Side-by-side translation":
        output_text = (
            "ORIGINAL (left column):\n"
            f"{text.rstrip()}\n\n"
            "TRANSLATION (right column):\n"
            f"{result.text}"
        )
    else:
        output_text = result.text
    return output_text.encode("utf-8"), result.text


def _numeric_or_boolean(value: str) -> bool:
    stripped = value.strip()
    if not stripped:
        return True
    if stripped.casefold() in {"true", "false", "yes", "no"}:
        return True
    if re.fullmatch(r"[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[Ee][+-]?\d+)?", stripped):
        return True
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:[T ][0-9:.+-Z]*)?", stripped):
        return True
    return False


def _parse_selected_slides(selected_slides: tuple[str, ...], slide_count: int) -> set[int]:
    selected: set[int] = set()
    if not selected_slides:
        return set(range(1, slide_count + 1))
    for section in selected_slides:
        for part in str(section).split(","):
            part = part.strip()
            if not part:
                continue
            if "-" in part:
                first_text, last_text = part.split("-", 1)
                first = int(first_text.strip())
                last = int(last_text.strip())
            else:
                first = int(part)
                last = first
            if first < 1 or last > slide_count or first > last:
                raise TranslationError(
                    f"Slide selection must be between 1 and {slide_count}."
                )
            selected.update(range(first, last + 1))
    return selected


def _translate_csv(
    content: bytes,
    service: GeminiTranslationService,
    source_language: str,
    target_language: str,
    translate_headers: bool,
    bilingual_mode: str,
) -> bytes:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise TranslationError("The CSV file must use UTF-8 encoding.") from error
    if not text.strip():
        raise TranslationError("The CSV file contains no text.")

    try:
        rows = list(csv.reader(StringIO(text, newline="")))
    except csv.Error as error:
        raise TranslationError("The CSV file is corrupted or invalid.") from error
    if not rows:
        raise TranslationError("The CSV file contains no rows.")

    translated_rows: list[list[str]] = []
    for row_index, row in enumerate(rows):
        translated_row: list[str] = []
        for column_index, value in enumerate(row):
            if not value or _numeric_or_boolean(value):
                translated_row.append(value)
            elif row_index == 0 and not translate_headers:
                translated_row.append(value)
            else:
                translated_row.append(
                    service.translate_text(
                        value,
                        source_language,
                        target_language,
                    ).text
                )
        if bilingual_mode in {"Side-by-side translation", "Original followed by translation"}:
            original_row = list(row)
            translated_rows.append(original_row + translated_row)
        else:
            translated_rows.append(translated_row)

    output = StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerows(translated_rows)
    return output.getvalue().encode("utf-8")


def translate_document(
    filename: str,
    content: bytes,
    *,
    source_language: str = "Auto Detect",
    target_language: str = "English",
    translation_mode: str = "Translate complete document",
    selected_pages: str = "",
    selected_text: str = "",
    selected_sheets: tuple[str, ...] = (),
    selected_slides: tuple[str, ...] = (),
    preserve_formatting: bool = True,
    bilingual_mode: str = "Translated-only document",
    translate_headers: bool = True,
    progress_callback=None,
    translation_service: GeminiTranslationService | None = None,
) -> DocumentTranslationResult:
    service = translation_service or GeminiTranslationService()
    extension = filename.rsplit(".", 1)[-1].lower()

    if bilingual_mode not in {
        "Translated-only document",
        "Original followed by translation",
        "Side-by-side translation",
        "Separate files",
    }:
        raise TranslationError("Choose a valid bilingual output mode.")

    if translation_mode == "Translate selected text":
        if not selected_text.strip():
            raise TranslationError("Enter the text to translate.")
        result = service.translate_text(
            selected_text,
            source_language,
            target_language,
            progress_callback=progress_callback,
        )
        return DocumentTranslationResult(
            artifacts=(TranslationArtifact(
                filename=_artifact_filename(filename or "selected_text.txt", "translated", "txt"),
                mime_type="text/plain; charset=utf-8",
                content=result.text.encode("utf-8"),
            ),),
            preview=result.text[:4000],
            detected_language=result.detected_language or "Unknown",
        )

    if extension == "pdf":
        original_texts, sizes = _ocr_pdf_content(content)
        if translation_mode == "Translate selected pages" and selected_pages.strip():
            ranges = parse_page_ranges(selected_pages, len(original_texts))
            selected_indices = {
                page_number
                for first, last in ranges
                for page_number in range(first - 1, last)
            }
        else:
            selected_indices = set(range(len(original_texts)))

        translated_texts: list[str] = []
        for index, original in enumerate(original_texts):
            if index not in selected_indices:
                translated_texts.append(original)
                continue
            result = service.translate_text(
                original,
                source_language,
                target_language,
                progress_callback=progress_callback,
            )
            translated_texts.append(result.text)

        pdf_bilingual = (
            "Translated-only document"
            if bilingual_mode == "Translated-only document"
            else bilingual_mode
        )
        translated_pdf = _create_translated_pdf(
            original_texts,
            translated_texts,
            sizes,
            pdf_bilingual,
        )
        artifacts = [
            TranslationArtifact(
                filename=_artifact_filename(filename, "translated", "pdf"),
                mime_type="application/pdf",
                content=translated_pdf,
            )
        ]
        if bilingual_mode == "Separate files":
            artifacts.insert(
                0,
                TranslationArtifact(
                    filename=_artifact_filename(filename, "original", "pdf"),
                    mime_type="application/pdf",
                    content=content,
                ),
            )
        preview = "\n\n".join(translated_texts[:3])[:4000]
        return DocumentTranslationResult(
            tuple(artifacts),
            preview,
            detect_source_language := (
                "Auto-detected"
                if source_language == "Auto Detect"
                else source_language
            ),
        )

    if extension == "docx":
        translated = _translate_docx(
            content,
            service,
            source_language,
            target_language,
            preserve_formatting,
            "Original followed by translation"
            if bilingual_mode == "Original followed by translation"
            else "Translated-only",
            progress_callback,
        )
        artifacts = [
            TranslationArtifact(
                filename=_artifact_filename(filename, "translated", "docx"),
                mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                content=translated,
            )
        ]
        if bilingual_mode == "Separate files":
            artifacts.insert(
                0,
                TranslationArtifact(
                    filename=_artifact_filename(filename, "original", "docx"),
                    mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    content=content,
                ),
            )
        preview = "Translated DOCX document generated with preserved document structure."
        return DocumentTranslationResult(
            tuple(artifacts),
            preview,
            "Auto-detected" if source_language == "Auto Detect" else source_language,
        )

    if extension == "pptx":
        presentation_for_selection = Presentation(BytesIO(content))
        selected_slide_set = (
            _parse_selected_slides(selected_slides, len(presentation_for_selection.slides))
            if selected_slides
            else None
        )
        translated = _translate_pptx(
            content,
            service,
            source_language,
            target_language,
            preserve_formatting,
            bilingual_mode,
            selected_slide_set,
            progress_callback,
        )
        artifacts = [
            TranslationArtifact(
                filename=_artifact_filename(filename, "translated", "pptx"),
                mime_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
                content=translated,
            )
        ]
        if bilingual_mode == "Separate files":
            artifacts.insert(
                0,
                TranslationArtifact(
                    filename=_artifact_filename(filename, "original", "pptx"),
                    mime_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
                    content=content,
                ),
            )
        return DocumentTranslationResult(
            tuple(artifacts),
            "Translated PowerPoint presentation generated while retaining slide structure.",
            "Auto-detected" if source_language == "Auto Detect" else source_language,
        )

    if extension == "xlsx":
        selected_sheet_set = set(selected_sheets) if selected_sheets else None
        translated = _translate_xlsx(
            content,
            service,
            source_language,
            target_language,
            selected_sheet_set,
            translate_headers,
            progress_callback,
        )
        artifacts = [
            TranslationArtifact(
                filename=_artifact_filename(filename, "translated", "xlsx"),
                mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                content=translated,
            )
        ]
        if bilingual_mode == "Separate files":
            artifacts.insert(
                0,
                TranslationArtifact(
                    filename=_artifact_filename(filename, "original", "xlsx"),
                    mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    content=content,
                ),
            )
        return DocumentTranslationResult(
            tuple(artifacts),
            "Translated Excel workbook generated. Numbers and formulas were preserved.",
            "Auto-detected" if source_language == "Auto Detect" else source_language,
        )

    if extension == "txt":
        translated, preview = _translate_txt(
            content,
            service,
            source_language,
            target_language,
            bilingual_mode,
        )
        artifacts = [
            TranslationArtifact(
                filename=_artifact_filename(filename, "translated", "txt"),
                mime_type="text/plain; charset=utf-8",
                content=translated,
            )
        ]
        if bilingual_mode == "Separate files":
            artifacts.insert(
                0,
                TranslationArtifact(
                    filename=_artifact_filename(filename, "original", "txt"),
                    mime_type="text/plain; charset=utf-8",
                    content=content,
                ),
            )
        return DocumentTranslationResult(
            tuple(artifacts),
            preview[:4000],
            "Auto-detected" if source_language == "Auto Detect" else source_language,
        )

    if extension == "csv":
        translated = _translate_csv(
            content,
            service,
            source_language,
            target_language,
            translate_headers,
            bilingual_mode,
        )
        artifacts = [
            TranslationArtifact(
                filename=_artifact_filename(filename, "translated", "csv"),
                mime_type="text/csv; charset=utf-8",
                content=translated,
            )
        ]
        if bilingual_mode == "Separate files":
            artifacts.insert(
                0,
                TranslationArtifact(
                    filename=_artifact_filename(filename, "original", "csv"),
                    mime_type="text/csv; charset=utf-8",
                    content=content,
                ),
            )
        preview = translated.decode("utf-8")[:4000]
        return DocumentTranslationResult(
            tuple(artifacts),
            preview,
            "Auto-detected" if source_language == "Auto Detect" else source_language,
        )

    raise TranslationError(
        f"Unsupported translator input format: .{extension or 'unknown'}"
    )

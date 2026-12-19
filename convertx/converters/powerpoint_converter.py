from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from zipfile import BadZipFile, ZipFile
from xml.etree.ElementTree import ParseError

from lxml.etree import XMLSyntaxError
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER
from pptx.exc import PackageNotFoundError, PythonPptxError

from convertx.converters.conversion_errors import ConversionError
from convertx.converters.document_validation import validate_office_container
from convertx.converters.office_conversion import convert_office_to_pdf
from convertx.converters.pdf_converter import ProgressCallback, report_progress
from convertx.converters.pdf_to_images import (
    RenderedPDFPage,
    convert_pdf_to_images,
)

PPTX_REQUIRED_PARTS = frozenset({"[Content_Types].xml", "ppt/presentation.xml"})
POWERPOINT_IMAGE_DPI = (72, 96, 150, 300)


class PowerPointConversionError(ConversionError):
    """A PowerPoint file could not be validated or converted."""


@dataclass(frozen=True, slots=True)
class PowerPointSummary:
    slide_count: int
    width_inches: float
    height_inches: float
    text_preview: str


def _validate_pptx_container(content: bytes) -> None:
    try:
        validate_office_container(content, "PowerPoint", PPTX_REQUIRED_PARTS)
        with ZipFile(BytesIO(content)) as archive:
            parts = {name.casefold() for name in archive.namelist()}
    except ConversionError as error:
        raise PowerPointConversionError(str(error)) from error
    except (BadZipFile, OSError, RuntimeError) as error:
        raise PowerPointConversionError(
            "This PowerPoint file is corrupted or unreadable."
        ) from error

    if any(
        name.endswith("/vbaproject.bin") or name.startswith("ppt/embeddings/")
        for name in parts
    ):
        raise PowerPointConversionError(
            "PowerPoint files containing macros or embedded files are not supported."
        )


def _load_presentation(content: bytes):
    _validate_pptx_container(content)
    try:
        presentation = Presentation(BytesIO(content))
    except (
        BadZipFile,
        KeyError,
        OSError,
        PackageNotFoundError,
        ParseError,
        PythonPptxError,
        RuntimeError,
        TypeError,
        ValueError,
        XMLSyntaxError,
    ) as error:
        raise PowerPointConversionError(
            "This PowerPoint file is corrupted or cannot be opened."
        ) from error

    if not presentation.slides:
        raise PowerPointConversionError(
            "This PowerPoint presentation does not contain any slides."
        )
    return presentation


def _shape_paragraphs(shape) -> list[str]:
    if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
        paragraphs: list[str] = []
        for grouped_shape in shape.shapes:
            paragraphs.extend(_shape_paragraphs(grouped_shape))
        return paragraphs

    if shape.has_table:
        return [
            "\t".join(
                " ".join(cell.text.splitlines()).strip()
                for cell in row.cells
            )
            for row in shape.table.rows
        ]

    if shape.has_text_frame:
        return [
            paragraph.text.strip()
            for paragraph in shape.text_frame.paragraphs
            if paragraph.text.strip()
        ]
    return []


def _extract_slide_text(presentation) -> str:
    slide_blocks: list[str] = []
    title_types = {PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE}
    for slide_number, slide in enumerate(presentation.slides, start=1):
        slide_lines = [f"Slide {slide_number}"]
        for shape in slide.shapes:
            if shape.is_placeholder and shape.placeholder_format.type in title_types:
                title = shape.text.strip()
                if title:
                    slide_lines.append(f"Title: {title}")
                continue
            slide_lines.extend(_shape_paragraphs(shape))
        slide_blocks.append("\n".join(slide_lines))
    return "\n\n".join(slide_blocks).rstrip() + "\n"


def convert_pptx_to_text(
    content: bytes,
    progress_callback: ProgressCallback = None,
) -> bytes:
    presentation = _load_presentation(content)
    text = _extract_slide_text(presentation)
    slide_count = len(presentation.slides)
    for slide_number in range(1, slide_count + 1):
        report_progress(
            progress_callback,
            slide_number / slide_count,
            f"Extracted slide {slide_number} of {slide_count}",
        )
    return text.encode("utf-8")


def inspect_powerpoint(content: bytes) -> PowerPointSummary:
    presentation = _load_presentation(content)
    text = _extract_slide_text(presentation)
    return PowerPointSummary(
        slide_count=len(presentation.slides),
        width_inches=presentation.slide_width / 914400,
        height_inches=presentation.slide_height / 914400,
        text_preview=text[:4000],
    )


def convert_pptx_to_pdf(
    content: bytes,
    progress_callback: ProgressCallback = None,
) -> bytes:
    presentation = _load_presentation(content)
    slide_count = len(presentation.slides)
    try:
        return convert_office_to_pdf(
            content,
            "pptx",
            "PowerPoint",
            expected_page_count=slide_count,
            progress_callback=progress_callback,
        )
    except ConversionError as error:
        raise PowerPointConversionError(str(error)) from error


def convert_pptx_to_images(
    content: bytes,
    image_format: str,
    dpi: int,
    *,
    quality: int = 95,
    progress_callback: ProgressCallback = None,
) -> tuple[RenderedPDFPage, ...]:
    normalized_format = image_format.lower()
    if normalized_format not in ("png", "jpg"):
        raise PowerPointConversionError("Choose PNG or JPG as the slide image format.")
    if dpi not in POWERPOINT_IMAGE_DPI:
        raise PowerPointConversionError(
            f"Choose a supported slide resolution: {POWERPOINT_IMAGE_DPI} DPI."
        )
    if normalized_format == "jpg" and not 10 <= quality <= 100:
        raise PowerPointConversionError("JPG quality must be between 10 and 100.")

    pdf_content = convert_pptx_to_pdf(
        content,
        progress_callback=(
            lambda fraction, message: report_progress(
                progress_callback,
                fraction * 0.4,
                message,
            )
        ),
    )
    try:
        images = convert_pdf_to_images(
            pdf_content,
            normalized_format,
            dpi,
            progress_callback=(
                lambda fraction, message: report_progress(
                    progress_callback,
                    0.4 + fraction * 0.6,
                    message.replace("page", "slide"),
                )
            ),
            jpg_quality=quality,
        )
    except ConversionError as error:
        raise PowerPointConversionError(str(error)) from error
    return images

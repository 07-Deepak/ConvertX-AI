from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Iterable

import streamlit as st

from convertx.storage.persistent_storage import get_setting, set_setting


@dataclass(frozen=True, slots=True)
class ToolInfo:
    id: str
    name: str
    description: str
    category: str
    page: str
    icon: str
    keywords: tuple[str, ...]
    formats: tuple[str, ...]


TOOLS: tuple[ToolInfo, ...] = (
    ToolInfo(
        "upload-document",
        "Document converter",
        "Convert PDF, Word, Excel, CSV, text, image and PowerPoint files.",
        "Document tools",
        "app_pages/upload.py",
        ":material/description:",
        ("convert", "pdf", "word", "excel", "csv", "text", "powerpoint", "image"),
        ("PDF", "DOCX", "XLSX", "CSV", "TXT", "PPTX", "Images"),
    ),
    ToolInfo(
        "pdf-tools",
        "PDF tools",
        "Merge, split, compress, rotate or unlock PDF documents.",
        "PDF tools",
        "app_pages/pdf_tools.py",
        ":material/picture_as_pdf:",
        ("merge", "split", "compress", "rotate", "password", "unlock", "pdf"),
        ("PDF"),
    ),
    ToolInfo(
        "pdf-to-word",
        "PDF to Word",
        "Convert a PDF into an editable DOCX document.",
        "PDF tools",
        "app_pages/upload.py",
        ":material/article:",
        ("pdf", "word", "docx", "convert"),
        ("PDF", "DOCX"),
    ),
    ToolInfo(
        "pdf-to-excel",
        "PDF to Excel",
        "Extract detected PDF tables into Excel worksheets.",
        "PDF tools",
        "app_pages/upload.py",
        ":material/table_chart:",
        ("pdf", "excel", "xlsx", "table"),
        ("PDF", "XLSX"),
    ),
    ToolInfo(
        "pdf-to-powerpoint",
        "PDF to PowerPoint",
        "Create a PowerPoint page image for every PDF page.",
        "PDF tools",
        "app_pages/upload.py",
        ":material/slideshow:",
        ("pdf", "powerpoint", "pptx", "slides"),
        ("PDF", "PPTX"),
    ),
    ToolInfo(
        "pdf-to-image",
        "PDF to image",
        "Render PDF pages as PNG or JPG images.",
        "PDF tools",
        "app_pages/upload.py",
        ":material/image:",
        ("pdf", "image", "png", "jpg"),
        ("PDF", "PNG", "JPG"),
    ),
    ToolInfo(
        "pdf-to-text",
        "PDF to text",
        "Extract selectable text from every PDF page.",
        "PDF tools",
        "app_pages/upload.py",
        ":material/text_fields:",
        ("pdf", "text", "txt"),
        ("PDF", "TXT"),
    ),
    ToolInfo(
        "images-to-pdf",
        "Images to PDF",
        "Combine ordered JPG, PNG, WEBP, BMP or TIFF images into one PDF.",
        "Image tools",
        "app_pages/images_to_pdf.py",
        ":material/photo_library:",
        ("images", "photo", "combine", "pdf", "jpg", "png", "tiff"),
        ("JPG", "PNG", "WEBP", "BMP", "TIFF", "PDF"),
    ),
    ToolInfo(
        "background-remover",
        "Background Remover",
        "Remove image backgrounds locally with a U2Net AI model.",
        "Image tools",
        "app_pages/background_remover.py",
        ":material/auto_awesome:",
        ("background", "remove", "transparent", "png", "ai", "person", "product"),
        ("JPG", "PNG", "WEBP"),
    ),
    ToolInfo(
        "document-translator",
        "Document Translator",
        "Translate PDF, Word, PowerPoint, Excel, text or CSV documents with Gemini.",
        "Document tools",
        "app_pages/document_translator.py",
        ":material/translate:",
        ("translate", "language", "gemini", "pdf", "word", "excel", "csv"),
        ("PDF", "DOCX", "PPTX", "XLSX", "TXT", "CSV"),
    ),
    ToolInfo(
        "conversion-history",
        "Conversion history",
        "Search, filter, download and manage completed conversions.",
        "Library",
        "app_pages/history.py",
        ":material/history:",
        ("history", "download", "search", "past", "recent"),
        ("All outputs"),
    ),
)


def search_tools(query: str) -> list[ToolInfo]:
    normalized = query.strip().casefold()
    if not normalized:
        return []
    words = tuple(word for word in normalized.split() if word)
    matches: list[ToolInfo] = []
    for tool in TOOLS:
        searchable = " ".join(
            (
                tool.name,
                tool.description,
                tool.category,
                *tool.keywords,
                *tool.formats,
            )
        ).casefold()
        if all(word in searchable for word in words):
            matches.append(tool)
    return matches


def favorite_tools() -> list[str]:
    raw = get_setting("favorite_tools", "[]")
    try:
        values = json.loads(raw)
        return [str(value) for value in values if isinstance(value, str)]
    except (json.JSONDecodeError, TypeError):
        return []


def set_favorite_tools(tool_ids: Iterable[str]) -> None:
    set_setting("favorite_tools", json.dumps(list(dict.fromkeys(tool_ids))))


def tool_header(
    title: str,
    description: str,
    formats: tuple[str, ...] = (),
) -> None:
    st.title(title)
    st.caption(description)
    if formats:
        st.badge(
            " ".join(f"Supported: {', '.join(formats)}"),
            icon=":material/check_circle:",
            color="blue",
        )


def render_app_footer() -> None:
    st.bottom.caption(
        "Made by **Deepak Tiwari** ❤️",
        text_alignment="center",
        width="stretch",
    )


def workflow_steps(current: int = 1) -> None:
    labels = ("Upload", "Configure", "Preview", "Process", "Download")
    columns = st.columns(len(labels))
    for index, (column, label) in enumerate(zip(columns, labels), start=1):
        with column:
            if index < current:
                st.success(f"{index}. {label}")
            elif index == current:
                st.info(f"{index}. {label}")
            else:
                st.caption(f"{index}. {label}")


def result_card(
    filename: str,
    output_format: str,
    file_size: int,
) -> None:
    with st.container(border=True):
        left, right = st.columns([3, 1])
        with left:
            st.markdown(f"**{filename}**")
            st.caption(f"{output_format} · {file_size / (1024 * 1024):.2f} MB")
        with right:
            st.badge("Ready", icon=":material/check_circle:", color="green")

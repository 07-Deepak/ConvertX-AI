from __future__ import annotations

from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import streamlit as st
from openpyxl import load_workbook
from pptx import Presentation

from config import GEMINI_API_KEY
from convertx.security.file_validation import validate_mime_and_signature
from convertx.services.translation_service import LANGUAGE_NAMES, TranslationError
from convertx.translator.document_translator import translate_document
from convertx.uploads import MAX_FILE_SIZE_MB, MAX_SESSION_UPLOAD_BYTES
from convertx.ui_components import tool_header, workflow_steps


TRANSLATOR_EXTENSIONS = (".pdf", ".docx", ".pptx", ".xlsx", ".txt", ".csv")
TRANSLATION_MODES = (
    "Translate complete document",
    "Translate selected pages",
    "Translate selected text",
    "Translate selected Excel sheets",
    "Translate selected PowerPoint slides",
)
BILINGUAL_MODES = (
    "Translated-only document",
    "Original followed by translation",
    "Side-by-side translation",
    "Separate files",
)


tool_header(
    "Document Translator",
    "Translate supported documents while preserving structure and line order.",
    ("PDF", "DOCX", "PPTX", "XLSX", "TXT", "CSV"),
)
workflow_steps(current=1)

if not GEMINI_API_KEY:
    st.warning(
        "Gemini API is not configured. Set GEMINI_API_KEY in the .env file "
        "and restart the application to enable translation."
    )

source_language = st.selectbox(
    "Source language",
    options=LANGUAGE_NAMES,
    index=0,
    key="translator_source_language",
)
target_languages = tuple(language for language in LANGUAGE_NAMES if language != "Auto Detect")
target_language = st.selectbox(
    "Target language",
    options=target_languages,
    index=target_languages.index("Hindi") if "Hindi" in target_languages else 0,
    key="translator_target_language",
)

translation_mode = st.selectbox(
    "Translation mode",
    options=TRANSLATION_MODES,
    key="translator_mode",
)
preserve_formatting = st.toggle(
    "Maintain original formatting",
    value=True,
    key="translator_preserve_formatting",
)
bilingual_mode = st.selectbox(
    "Output mode",
    options=BILINGUAL_MODES,
    key="translator_bilingual_mode",
)

selected_text = ""
selected_pages = ""
selected_sheets: tuple[str, ...] = ()
selected_slides: tuple[str, ...] = ()

if translation_mode == "Translate selected text":
    selected_text = st.text_area(
        "Text to translate",
        height=180,
        placeholder="Paste the text you want to translate",
        key="translator_selected_text",
    )

if translation_mode == "Translate selected pages":
    selected_pages = st.text_input(
        "PDF page ranges",
        placeholder="For example: 1-3,5",
        help="Use 1-based page numbers.",
        key="translator_selected_pages",
    )

if translation_mode == "Translate selected Excel sheets":
    selected_sheets_text = st.text_input(
        "Worksheet names",
        placeholder="Sheet1, Sales",
        help="Leave blank to translate every worksheet.",
        key="translator_selected_sheets",
    )
    selected_sheets = tuple(
        name.strip()
        for name in selected_sheets_text.split(",")
        if name.strip()
    )

if translation_mode == "Translate selected PowerPoint slides":
    selected_slides_text = st.text_input(
        "Slide numbers",
        placeholder="For example: 1,3-5",
        help="Leave blank to translate every slide.",
        key="translator_selected_slides",
    )
    selected_slides = tuple(
        value.strip()
        for value in selected_slides_text.split(",")
        if value.strip()
    )

uploaded_files = []
if translation_mode != "Translate selected text":
    uploaded_files = st.file_uploader(
        "Choose documents",
        type=[extension.lstrip(".") for extension in TRANSLATOR_EXTENSIONS],
        accept_multiple_files=True,
        key="translator_files",
        max_upload_size=MAX_FILE_SIZE_MB,
        help=f"Supported formats: PDF, DOCX, PPTX, XLSX, TXT, and CSV. Maximum {MAX_FILE_SIZE_MB} MB per file.",
    )

translate_headers = st.toggle(
    "Translate CSV/Excel headers",
    value=True,
    key="translator_translate_headers",
)

total_size = sum(uploaded_file.size for uploaded_file in uploaded_files)
too_large = total_size > MAX_SESSION_UPLOAD_BYTES
if too_large:
    st.error("The combined upload size must not exceed 100 MB.")

can_translate = bool(GEMINI_API_KEY) and (
    bool(selected_text.strip())
    if translation_mode == "Translate selected text"
    else bool(uploaded_files) and not too_large
)

if st.button(
    "Translate",
    icon=":material/translate:",
    type="primary",
    disabled=not can_translate,
    key="translator_submit",
):
    progress = st.progress(0, text="Preparing translation")
    successes: list[object] = []
    failures: list[str] = []

    if translation_mode == "Translate selected text":
        requests = [("selected_text.txt", selected_text.encode("utf-8"))]
    else:
        requests = [(uploaded_file.name, uploaded_file.getvalue()) for uploaded_file in uploaded_files]

    for request_index, (filename, content) in enumerate(requests, start=1):
        def update_progress(fraction: float, message: str) -> None:
            overall = ((request_index - 1) + fraction) / max(1, len(requests))
            progress.progress(overall, text=message)

        try:
            if filename != "selected_text.txt":
                validation = validate_mime_and_signature(filename, content)
                if not validation.valid:
                    raise TranslationError(
                        f"{filename}: {validation.message}"
                    )

            sheet_names: tuple[str, ...] = selected_sheets
            slide_names: tuple[str, ...] = selected_slides
            if translation_mode == "Translate selected Excel sheets" and not sheet_names:
                try:
                    workbook = load_workbook(BytesIO(content), read_only=True)
                    sheet_names = tuple(workbook.sheetnames)
                    workbook.close()
                except Exception:
                    sheet_names = ()
            if translation_mode == "Translate selected PowerPoint slides" and not slide_names:
                try:
                    presentation = Presentation(BytesIO(content))
                    slide_names = tuple(str(index) for index in range(1, len(presentation.slides) + 1))
                except Exception:
                    slide_names = ()

            result = translate_document(
                filename,
                content,
                source_language=source_language,
                target_language=target_language,
                translation_mode=translation_mode,
                selected_pages=selected_pages,
                selected_text=selected_text,
                selected_sheets=sheet_names,
                selected_slides=slide_names,
                preserve_formatting=preserve_formatting,
                bilingual_mode=bilingual_mode,
                translate_headers=translate_headers,
                progress_callback=update_progress,
            )
            successes.append((filename, result))
        except (TranslationError, ValueError, OSError) as error:
            failures.append(f"{filename}: {error}")
        except Exception as error:
            failures.append(
                f"{filename}: Translation could not be completed safely."
            )

    progress.progress(1.0, text="Translation processing complete")
    st.session_state["translator_successes"] = successes
    st.session_state["translator_failures"] = failures

successes = st.session_state.get("translator_successes", [])
failures = st.session_state.get("translator_failures", [])

for failure in failures:
    st.error(failure)

if successes:
    st.success("Translation complete. Download the translated documents below.")
    all_artifacts = []
    for source_filename, result in successes:
        all_artifacts.extend(result.artifacts)
        with st.container(border=True):
            st.markdown(f"**{source_filename}**")
            st.caption(f"Detected source language: {result.detected_language}")
            st.text_area(
                "Translation preview",
                value=result.preview,
                height=180,
                disabled=True,
                key=f"translator_preview_{source_filename}_{len(successes)}",
            )
            for artifact in result.artifacts:
                st.download_button(
                    f"Download {artifact.filename}",
                    data=artifact.content,
                    file_name=artifact.filename,
                    mime=artifact.mime_type,
                    key=f"translator_download_{source_filename}_{artifact.filename}",
                )

    if len(all_artifacts) > 1:
        archive = BytesIO()
        with ZipFile(archive, mode="w", compression=ZIP_DEFLATED) as zip_file:
            used_names: set[str] = set()
            for artifact in all_artifacts:
                filename = artifact.filename
                duplicate_number = 2
                base = filename
                while filename.casefold() in used_names:
                    name, separator, extension = base.rpartition(".")
                    filename = f"{name}_{duplicate_number}.{extension}" if separator else f"{base}_{duplicate_number}"
                    duplicate_number += 1
                used_names.add(filename.casefold())
                zip_file.writestr(filename, artifact.content)
        st.download_button(
            "Download all translated documents (.zip)",
            data=archive.getvalue(),
            file_name="translated_documents.zip",
            mime="application/zip",
            key="translator_batch_zip",
        )

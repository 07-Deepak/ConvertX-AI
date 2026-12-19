from __future__ import annotations

from hashlib import sha256
from io import BytesIO
from pathlib import PureWindowsPath
import re
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import streamlit as st
from PIL import Image, ImageOps

from config import MAX_SESSION_UPLOAD_MB
from convertx.converters.background_remover import (
    QUALITY_MODES,
    SUPPORTED_BACKGROUND_MODELS,
    apply_background,
    export_background_image,
    rembg_available,
    remove_background,
)
from convertx.converters.conversion_errors import ConversionError
from convertx.converters.image_converter import inspect_image
from convertx.security.file_validation import validate_mime_and_signature
from convertx.ui_components import tool_header, workflow_steps
from convertx.uploads import MAX_FILE_SIZE_MB, MAX_SESSION_UPLOAD_BYTES


SUPPORTED_TYPES = ("jpg", "jpeg", "png", "webp")

st.session_state.setdefault("background_remover_items", [])
st.session_state.setdefault("background_remover_outputs", [])
st.session_state.setdefault("background_remover_result", None)


def clear_background_images() -> None:
    st.session_state["background_remover_items"] = []
    st.session_state["background_remover_outputs"] = []
    st.session_state["background_remover_result"] = None


def remove_background_image(item_id: str) -> None:
    st.session_state["background_remover_items"] = [
        item
        for item in st.session_state["background_remover_items"]
        if item["id"] != item_id
    ]
    st.session_state["background_remover_outputs"] = [
        output
        for output in st.session_state["background_remover_outputs"]
        if output["id"] != item_id
    ]


def _safe_filename(value: str, extension: str) -> str:
    stem = PureWindowsPath(value.strip().replace("/", "\\")).stem
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip(" ._-")
    return f"{stem or 'background_removed'}.{extension}"


def _zoom_preview(image: Image.Image, zoom: float) -> Image.Image:
    if zoom <= 1:
        return image.copy()
    source_width, source_height = image.size
    crop_width = max(1, int(source_width / zoom))
    crop_height = max(1, int(source_height / zoom))
    left = (source_width - crop_width) // 2
    top = (source_height - crop_height) // 2
    cropped = image.crop(
        (left, top, left + crop_width, top + crop_height)
    )
    return cropped.resize(image.size, Image.Resampling.LANCZOS)


tool_header(
    "Background Remover",
    "Remove image backgrounds locally with AI, keep transparency or replace the background.",
    ("JPG", "JPEG", "PNG", "WEBP"),
)
workflow_steps(current=1)

if not rembg_available():
    st.error(
        "Local AI dependencies are unavailable. Install rembg[cpu] and "
        "onnxruntime, then restart the app."
    )

st.subheader("Upload")
uploaded_files = st.file_uploader(
    "Upload images",
    type=list(SUPPORTED_TYPES),
    accept_multiple_files=True,
    max_upload_size=MAX_FILE_SIZE_MB,
    key="background_remover_uploader",
    help=(
        "Drag and drop JPG, JPEG, PNG or WEBP images. "
        f"Maximum {MAX_FILE_SIZE_MB} MB per file."
    ),
)

items = st.session_state["background_remover_items"]
fingerprints = {
    (item["filename"].casefold(), item["sha256"])
    for item in items
}
session_bytes = sum(item["size"] for item in items)

for uploaded in uploaded_files or []:
    content = uploaded.getvalue()
    digest = sha256(content).hexdigest()
    fingerprint = (uploaded.name.casefold(), digest)
    if fingerprint in fingerprints:
        continue
    validation = validate_mime_and_signature(uploaded.name, content)
    if not validation.valid:
        st.error(f"{uploaded.name}: {validation.message}")
        continue
    if session_bytes + len(content) > MAX_SESSION_UPLOAD_BYTES:
        st.error(
            f"{uploaded.name}: the combined upload exceeds "
            f"{MAX_SESSION_UPLOAD_BYTES // (1024 * 1024)} MB."
        )
        continue
    try:
        summary = inspect_image(content, uploaded.name)
    except ConversionError as error:
        st.error(f"{uploaded.name}: {error}")
        continue

    items.append(
        {
            "id": uuid4().hex,
            "filename": PureWindowsPath(uploaded.name).name,
            "content": content,
            "size": len(content),
            "width": summary.width,
            "height": summary.height,
            "preview": summary.preview,
            "sha256": digest,
            "status": "Ready",
            "error": "",
        }
    )
    fingerprints.add(fingerprint)
    session_bytes += len(content)

st.session_state["background_remover_items"] = items

if items:
    list_left, list_right = st.columns([4, 1])
    with list_left:
        st.subheader("Uploaded images")
    with list_right:
        st.button(
            "Clear All",
            icon=":material/delete_sweep:",
            on_click=clear_background_images,
            key="background_remover_clear_all",
        )

    with st.grid("auto", min_column_width=180, border=True, row_height=300):
        for item in items:
            with st.container():
                st.image(
                    item["preview"],
                    caption=item["filename"],
                    alt=f"Original preview of {item['filename']}",
                    width="stretch",
                )
                st.caption(
                    f"{item['width']} × {item['height']} px · "
                    f"{item['size'] / (1024 * 1024):.2f} MB"
                )
                status = item["status"]
                if status == "Ready":
                    st.caption("Status: Ready")
                elif status == "Success":
                    st.success("Status: Complete")
                elif status == "Failed":
                    st.error(f"Status: Failed · {item['error']}")
                st.button(
                    "Remove",
                    icon=":material/delete:",
                    key=f"background_remove_{item['id']}",
                    on_click=remove_background_image,
                    args=(item["id"],),
                )
else:
    st.info("Upload one or more images to begin.")

st.subheader("Processing settings")
settings_left, settings_right = st.columns(2)
with settings_left:
    model_name = st.selectbox(
        "AI model",
        options=SUPPORTED_BACKGROUND_MODELS,
        index=0,
        key="background_remover_model",
        help="U2Net is the default local segmentation model.",
    )
    quality = st.selectbox(
        "Output quality",
        options=QUALITY_MODES,
        index=1,
        key="background_remover_quality",
    )
    output_format = st.selectbox(
        "Download format",
        options=("PNG", "JPG", "WEBP"),
        index=0,
        key="background_remover_output_format",
    )
with settings_right:
    background_type = st.selectbox(
        "Background",
        options=(
            "Transparent",
            "White",
            "Black",
            "Custom solid",
            "Custom background image",
        ),
        index=0,
        key="background_remover_background_type",
    )
    solid_color = "#FFFFFF"
    if background_type == "Custom solid":
        solid_color = st.color_picker(
            "Custom background colour",
            value="#FFFFFF",
            key="background_remover_solid_color",
        )
    background_upload = None
    if background_type == "Custom background image":
        background_upload = st.file_uploader(
            "Choose replacement background",
            type=list(SUPPORTED_TYPES),
            key="background_remover_background_image",
            max_upload_size=MAX_FILE_SIZE_MB,
        )

    output_quality = st.slider(
        "Encoding quality",
        min_value=10,
        max_value=100,
        value=95,
        key="background_remover_encoding_quality",
    )
    custom_filename = st.text_input(
        "Custom filename",
        value="background_removed",
        key="background_remover_filename",
    )

process_enabled = bool(items) and rembg_available()
if st.button(
    "Remove Background",
    icon=":material/auto_awesome:",
    type="primary",
    disabled=not process_enabled,
    key="background_remover_process",
):
    st.session_state["background_remover_outputs"] = []
    progress = st.progress(0, text="Preparing AI processing")
    outputs: list[dict] = []

    for index, item in enumerate(items, start=1):
        item["status"] = "Processing"
        item["error"] = ""

        def update_progress(fraction: float, message: str) -> None:
            overall = (index - 1 + fraction) / max(1, len(items))
            progress.progress(overall, text=f"{item['filename']}: {message}")

        try:
            removed = remove_background(
                item["content"],
                item["filename"],
                model_name=model_name,
                quality=quality,
                progress_callback=update_progress,
            )
            background_image_content = (
                background_upload.getvalue()
                if background_upload is not None
                else None
            )
            composed = apply_background(
                removed.removed,
                background_type,
                solid_color=solid_color,
                background_image_content=background_image_content,
                background_image_filename=(
                    background_upload.name
                    if background_upload is not None
                    else "background.png"
                ),
            )
            extension = "png" if output_format == "PNG" else "jpg" if output_format == "JPG" else "webp"
            exported = export_background_image(
                composed,
                filename=custom_filename or item["filename"],
                output_format=output_format,
                quality=output_quality,
            )
            item["status"] = "Success"
            item["error"] = ""
            outputs.append(
                {
                    "id": item["id"],
                    "filename": exported.filename,
                    "mime_type": exported.mime_type,
                    "content": exported.content,
                    "original": removed.original,
                    "removed": removed.removed,
                    "composed": composed,
                }
            )
        except ConversionError as error:
            item["status"] = "Failed"
            item["error"] = str(error)
        except Exception:
            item["status"] = "Failed"
            item["error"] = (
                "The image could not be processed. You can retry this image."
            )

    st.session_state["background_remover_outputs"] = outputs
    progress.progress(1.0, text="Batch processing complete")

outputs = st.session_state["background_remover_outputs"]

failed_items = [
    item
    for item in items
    if item["status"] == "Failed"
]
if failed_items:
    if st.button(
        "Retry failed images",
        icon=":material/replay:",
        key="background_remover_retry_failed",
    ):
        retry_progress = st.progress(0, text="Retrying failed images")
        retried_outputs = list(outputs)
        for index, item in enumerate(failed_items, start=1):
            item["status"] = "Processing"
            item["error"] = ""
            try:
                removed = remove_background(
                    item["content"],
                    item["filename"],
                    model_name=model_name,
                    quality=quality,
                )
                background_image_content = (
                    background_upload.getvalue()
                    if background_upload is not None
                    else None
                )
                composed = apply_background(
                    removed.removed,
                    background_type,
                    solid_color=solid_color,
                    background_image_content=background_image_content,
                    background_image_filename=(
                        background_upload.name
                        if background_upload is not None
                        else "background.png"
                    ),
                )
                exported = export_background_image(
                    composed,
                    filename=custom_filename or item["filename"],
                    output_format=output_format,
                    quality=output_quality,
                )
                item["status"] = "Success"
                retried_outputs = [
                    output
                    for output in retried_outputs
                    if output["id"] != item["id"]
                ]
                retried_outputs.append(
                    {
                        "id": item["id"],
                        "filename": exported.filename,
                        "mime_type": exported.mime_type,
                        "content": exported.content,
                        "original": removed.original,
                        "removed": removed.removed,
                        "composed": composed,
                    }
                )
            except (ConversionError, OSError, RuntimeError, ValueError) as error:
                item["status"] = "Failed"
                item["error"] = str(error)
            retry_progress.progress(
                index / len(failed_items),
                text=f"Retrying {item['filename']}",
            )
        st.session_state["background_remover_outputs"] = retried_outputs
        retry_progress.progress(1.0, text="Retry complete")
        st.rerun()

if outputs:
    st.subheader("Preview and download")
    zoom = st.slider(
        "Preview zoom",
        min_value=1.0,
        max_value=3.0,
        value=1.0,
        step=0.25,
        key="background_remover_preview_zoom",
    )
    fit_width = st.toggle(
        "Fit previews to screen",
        value=True,
        key="background_remover_fit_preview",
    )
    if st.button(
        "Reset preview",
        icon=":material/restart_alt:",
        key="background_remover_reset_preview",
    ):
        st.session_state["background_remover_preview_zoom"] = 1.0
        st.rerun()

    for output in outputs:
        with st.container(border=True):
            original_preview = _zoom_preview(output["original"], zoom)
            removed_preview = _zoom_preview(output["composed"], zoom)
            left, right = st.columns(2)
            with left:
                st.caption("Original")
                st.image(
                    original_preview,
                    alt=f"Original image for {output['filename']}",
                    width="stretch" if fit_width else "content",
                )
            with right:
                st.caption("Background removed")
                st.image(
                    removed_preview,
                    alt=f"Background removed preview for {output['filename']}",
                    width="stretch" if fit_width else "content",
                )
            st.download_button(
                f"Download {output['filename']}",
                data=output["content"],
                file_name=output["filename"],
                mime=output["mime_type"],
                key=f"background_download_{output['id']}",
            )

    if len(outputs) > 1:
        archive = BytesIO()
        used_names: set[str] = set()
        with ZipFile(archive, mode="w", compression=ZIP_DEFLATED) as zip_file:
            for output in outputs:
                filename = output["filename"]
                duplicate_number = 2
                while filename.casefold() in used_names:
                    name, separator, extension = filename.rpartition(".")
                    filename = (
                        f"{name}_{duplicate_number}.{extension}"
                        if separator
                        else f"{filename}_{duplicate_number}"
                    )
                    duplicate_number += 1
                used_names.add(filename.casefold())
                zip_file.writestr(filename, output["content"])
        st.download_button(
            "Download all as ZIP",
            data=archive.getvalue(),
            file_name="background_removed_images.zip",
            mime="application/zip",
            key="background_remover_zip",
        )

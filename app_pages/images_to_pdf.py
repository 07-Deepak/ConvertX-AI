from __future__ import annotations

from io import BytesIO
from pathlib import PureWindowsPath
import re
from uuid import uuid4

import pymupdf
import streamlit as st
from PIL import Image, ImageOps

from convertx.converters.conversion_errors import ConversionError
from convertx.converters.image_converter import inspect_image
from convertx.converters.image_to_pdf import ImageToPDFOptions, convert_images_to_pdf
from convertx.security.file_validation import validate_mime_and_signature
from convertx.uploads import MAX_FILE_SIZE_MB, MAX_SESSION_UPLOAD_BYTES
from convertx.ui_components import tool_header, workflow_steps


SUPPORTED_IMAGE_TYPES = ("jpg", "jpeg", "png", "webp", "bmp", "tif", "tiff")

st.session_state.setdefault("images_to_pdf_items", [])
st.session_state.setdefault("images_to_pdf_result", None)


def remove_image(item_id: str) -> None:
    st.session_state["images_to_pdf_items"] = [
        item
        for item in st.session_state["images_to_pdf_items"]
        if item["id"] != item_id
    ]
    st.session_state["images_to_pdf_result"] = None


def clear_images() -> None:
    st.session_state["images_to_pdf_items"] = []
    st.session_state["images_to_pdf_result"] = None


def move_image(item_id: str, direction: int) -> None:
    items = st.session_state["images_to_pdf_items"]
    index = next(
        (index for index, item in enumerate(items) if item["id"] == item_id),
        None,
    )
    if index is None:
        return
    target = index + direction
    if target < 0 or target >= len(items):
        return
    items[index], items[target] = items[target], items[index]
    st.session_state["images_to_pdf_items"] = items
    st.session_state["images_to_pdf_result"] = None


def safe_pdf_filename(value: str) -> str:
    stem = PureWindowsPath(value.strip().replace("/", "\\")).stem
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip(" ._-")
    return f"{stem or 'images_combined'}.pdf"


tool_header(
    "Images to PDF",
    "Arrange multiple images and combine them into one downloadable PDF.",
    ("JPG", "JPEG", "PNG", "WEBP", "BMP", "TIFF"),
)
workflow_steps(current=1)
st.subheader("Upload")

uploaded_files = st.file_uploader(
    "Upload images",
    type=list(SUPPORTED_IMAGE_TYPES),
    accept_multiple_files=True,
    max_upload_size=MAX_FILE_SIZE_MB,
    key="images_to_pdf_uploader",
    help=(
        "Drag and drop multiple images or browse for them. "
        f"Maximum {MAX_FILE_SIZE_MB} MB per file."
    ),
)

existing = st.session_state["images_to_pdf_items"]
existing_fingerprints = {
    (item["filename"].casefold(), item["sha256"])
    for item in existing
}
session_bytes = sum(item["size"] for item in existing)

from hashlib import sha256

for uploaded in uploaded_files or []:
    content = uploaded.getvalue()
    digest = sha256(content).hexdigest()
    fingerprint = (uploaded.name.casefold(), digest)
    if fingerprint in existing_fingerprints:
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

    existing.append(
        {
            "id": uuid4().hex,
            "filename": PureWindowsPath(uploaded.name).name,
            "content": content,
            "size": len(content),
            "width": summary.width,
            "height": summary.height,
            "preview": summary.preview,
            "sha256": digest,
        }
    )
    existing_fingerprints.add(fingerprint)
    session_bytes += len(content)
    st.session_state["images_to_pdf_result"] = None

st.session_state["images_to_pdf_items"] = existing

if existing:
    header_left, header_right = st.columns([4, 1])
    with header_left:
        st.subheader("Image order")
        st.caption("Use Move Up and Move Down to define the PDF page order.")
    with header_right:
        st.button(
            "Clear All",
            icon=":material/delete_sweep:",
            on_click=clear_images,
            key="images_to_pdf_clear_all",
        )

    with st.grid(
        "auto",
        min_column_width=180,
        border=True,
        row_height=300,
    ):
        for index, item in enumerate(existing):
            with st.container():
                st.image(
                    item["preview"],
                    caption=f"{index + 1}. {item['filename']}",
                    alt=f"Page {index + 1} preview for {item['filename']}",
                    width="stretch",
                )
                st.caption(
                    f"{item['width']} × {item['height']} px · "
                    f"{item['size'] / (1024 * 1024):.2f} MB"
                )
                controls = st.container(horizontal=True, horizontal_alignment="distribute")
                with controls:
                    st.button(
                        "Move Up",
                        icon=":material/arrow_upward:",
                        key=f"images_pdf_up_{item['id']}",
                        disabled=index == 0,
                        on_click=move_image,
                        args=(item["id"], -1),
                    )
                    st.button(
                        "Move Down",
                        icon=":material/arrow_downward:",
                        key=f"images_pdf_down_{item['id']}",
                        disabled=index == len(existing) - 1,
                        on_click=move_image,
                        args=(item["id"], 1),
                    )
                    st.button(
                        "Remove",
                        icon=":material/delete:",
                        key=f"images_pdf_remove_{item['id']}",
                        on_click=remove_image,
                        args=(item["id"],),
                    )
else:
    st.info("Upload one or more images to begin.")

st.subheader("PDF page settings")

page_left, page_right = st.columns(2)
with page_left:
    page_size = st.selectbox(
        "Page size",
        options=("A4", "Letter", "Legal", "Original Image Size", "Custom"),
        key="images_pdf_page_size",
    )
    orientation = st.selectbox(
        "Page orientation",
        options=("Portrait", "Landscape", "Automatic"),
        key="images_pdf_orientation",
    )
    fitting = st.selectbox(
        "Image fitting",
        options=(
            "Fit to Page",
            "Fill Page",
            "Maintain Aspect Ratio",
            "Center Image",
            "Stretch to Page",
        ),
        index=0,
        key="images_pdf_fitting",
    )
    margins = st.selectbox(
        "Margins",
        options=("No Margins", "Small Margins", "Normal Margins", "Custom Margins"),
        index=2,
        key="images_pdf_margins",
    )

with page_right:
    background_color = st.color_picker(
        "Page background",
        value="#FFFFFF",
        key="images_pdf_background",
    )
    quality = st.selectbox(
        "Image quality",
        options=("High Quality", "Balanced", "Small File Size"),
        index=1,
        key="images_pdf_quality",
    )
    compress_resize = st.toggle(
        "Resize images for smaller output",
        value=True,
        key="images_pdf_resize",
        help="Reduces oversized images according to the selected quality.",
    )
    max_dimension = None
    if compress_resize:
        max_dimension = {
            "High Quality": 6000,
            "Balanced": 4000,
            "Small File Size": 2400,
        }[quality]

custom_width = 21.0
custom_height = 29.7
if page_size == "Custom":
    custom_col1, custom_col2 = st.columns(2)
    with custom_col1:
        custom_width = st.number_input(
            "Custom width (cm)",
            min_value=5.0,
            max_value=200.0,
            value=21.0,
            step=0.5,
            key="images_pdf_custom_width",
        )
    with custom_col2:
        custom_height = st.number_input(
            "Custom height (cm)",
            min_value=5.0,
            max_value=200.0,
            value=29.7,
            step=0.5,
            key="images_pdf_custom_height",
        )

custom_margins_cm = 1.0
if margins == "Custom Margins":
    custom_margins_cm = st.number_input(
        "Custom margin (cm)",
        min_value=0.0,
        max_value=10.0,
        value=1.0,
        step=0.1,
        key="images_pdf_custom_margins",
    )

st.subheader("PDF metadata and protection")
metadata_left, metadata_right = st.columns(2)
with metadata_left:
    pdf_filename = st.text_input(
        "PDF filename",
        value="images_combined",
        key="images_pdf_filename",
    )
    title = st.text_input(
        "PDF title",
        value="",
        key="images_pdf_title",
    )
    author = st.text_input(
        "PDF author",
        value="",
        key="images_pdf_author",
    )
with metadata_right:
    page_numbering = st.toggle(
        "Add page numbers",
        value=True,
        key="images_pdf_page_numbers",
    )
    watermark = st.text_input(
        "Watermark (optional)",
        value="",
        key="images_pdf_watermark",
    )
    pdf_password = st.text_input(
        "PDF password (optional)",
        value="",
        type="password",
        key="images_pdf_password",
        help="Leave blank for an unprotected PDF.",
    )

if existing:
    st.subheader("PDF preview")
    preview_columns = st.columns(min(6, len(existing)))
    for index, item in enumerate(existing[:6]):
        with preview_columns[index]:
            st.image(
                item["preview"],
                caption=f"Page {index + 1}",
                alt=f"Page {index + 1} preview",
                width="stretch",
            )
    if len(existing) > 6:
        st.caption(f"+ {len(existing) - 6} additional page(s)")
    st.caption(
        f"{len(existing)} page(s) · "
        f"{page_size} · "
        f"{orientation} · "
        f"{quality}"
    )

    if st.button(
        "Generate PDF",
        icon=":material/picture_as_pdf:",
        type="primary",
        disabled=not existing,
        key="images_pdf_generate",
    ):
        st.session_state["images_to_pdf_result"] = None
        progress = st.progress(0, text="Preparing images")

        def update_progress(fraction: float, message: str) -> None:
            progress.progress(fraction, text=message)

        options = ImageToPDFOptions(
            page_size=page_size,
            orientation=orientation,
            fitting=fitting,
            margins=margins,
            custom_margins_cm=float(custom_margins_cm),
            background_color=background_color,
            quality=quality,
            custom_page_width_cm=float(custom_width),
            custom_page_height_cm=float(custom_height),
            max_dimension=max_dimension,
            title=title,
            author=author,
            page_numbering=page_numbering,
            watermark=watermark,
            password=pdf_password,
        )
        try:
            pdf_bytes = convert_images_to_pdf(
                tuple(
                    (item["filename"], item["content"])
                    for item in existing
                ),
                progress_callback=update_progress,
                options=options,
            )
            with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
                if document.page_count != len(existing):
                    raise ConversionError(
                        "The generated PDF does not contain the expected page count."
                    )
            st.session_state["images_to_pdf_result"] = {
                "filename": safe_pdf_filename(pdf_filename),
                "content": pdf_bytes,
            }
            progress.progress(1.0, text="PDF ready")
        except (ConversionError, OSError, RuntimeError, ValueError) as error:
            progress.empty()
            st.error(str(error))

result = st.session_state.get("images_to_pdf_result")
if result:
    st.success("PDF generated successfully. Your download is ready.")
    st.download_button(
        "Download PDF",
        data=result["content"],
        file_name=result["filename"],
        mime="application/pdf",
        key="images_pdf_download",
    )

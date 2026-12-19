from __future__ import annotations

from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from pptx import Presentation


def create_sample_pptx() -> bytes:
    presentation = Presentation()
    first_slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    first_slide.shapes.title.text = "First slide"
    first_slide.placeholders[1].text = "First slide body"

    second_slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    second_slide.shapes.title.text = "Second slide"
    table = second_slide.shapes.add_table(
        rows=2,
        cols=2,
        left=0,
        top=0,
        width=4_000_000,
        height=1_000_000,
    ).table
    table.cell(0, 0).text = "Name"
    table.cell(0, 1).text = "Score"
    table.cell(1, 0).text = "Ada"
    table.cell(1, 1).text = "98"

    output = BytesIO()
    presentation.save(output)
    return output.getvalue()


def create_empty_pptx() -> bytes:
    output = BytesIO()
    Presentation().save(output)
    return output.getvalue()


def add_macro_part(content: bytes) -> bytes:
    output = BytesIO()
    with ZipFile(BytesIO(content)) as source, ZipFile(
        output,
        mode="w",
        compression=ZIP_DEFLATED,
    ) as target:
        for item in source.infolist():
            target.writestr(item.filename, source.read(item.filename))
        target.writestr("ppt/vbaProject.bin", b"macro data")
    return output.getvalue()

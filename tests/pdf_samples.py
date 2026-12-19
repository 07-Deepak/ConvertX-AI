from __future__ import annotations

import pymupdf


def create_text_pdf(page_text: tuple[str, ...] = ("First page", "Second page")) -> bytes:
    document = pymupdf.open()
    for text in page_text:
        page = document.new_page(width=612, height=792)
        page.insert_text((72, 72), text)
    content = document.tobytes()
    document.close()
    return content


def create_table_pdf() -> bytes:
    document = pymupdf.open()
    for page_number in range(1, 3):
        page = document.new_page(width=612, height=792)
        for table_number, top in enumerate((100, 260), start=1):
            left = 50
            column_width = 100
            row_height = 30
            for row in range(3):
                y = top + row * row_height
                page.draw_line((left, y), (left + 2 * column_width, y))
            for column in range(3):
                x = left + column * column_width
                page.draw_line((x, top), (x, top + 2 * row_height))

            page.insert_text(
                (left + 5, top + 20),
                f"Page {page_number} table {table_number}",
            )
            page.insert_text((left + 5, top + 50), "Alpha")
            page.insert_text((left + column_width + 5, top + 50), str(page_number * table_number))

    content = document.tobytes()
    document.close()
    return content

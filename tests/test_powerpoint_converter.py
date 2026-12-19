from __future__ import annotations

from io import BytesIO
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

import pymupdf
from PIL import Image

from convertx.converters.powerpoint_converter import (
    PowerPointConversionError,
    convert_pptx_to_images,
    convert_pptx_to_pdf,
    convert_pptx_to_text,
    inspect_powerpoint,
)
from tests.pdf_samples import create_text_pdf
from tests.powerpoint_samples import (
    add_macro_part,
    create_empty_pptx,
    create_sample_pptx,
)


class PowerPointConverterTests(unittest.TestCase):
    def test_extracts_slide_titles_text_tables_and_metadata_in_order(self) -> None:
        content = create_sample_pptx()
        text = convert_pptx_to_text(content).decode("utf-8")
        summary = inspect_powerpoint(content)

        self.assertLess(text.index("Slide 1"), text.index("First slide"))
        self.assertLess(text.index("First slide body"), text.index("Slide 2"))
        self.assertLess(text.index("Slide 2"), text.index("Second slide"))
        self.assertIn("Name\tScore", text)
        self.assertIn("Ada\t98", text)
        self.assertEqual(summary.slide_count, 2)
        self.assertGreater(summary.width_inches, summary.height_inches)
        self.assertIn("First slide body", summary.text_preview)

    def test_rejects_corrupted_empty_and_macro_presentations(self) -> None:
        for content in (
            b"not a presentation",
            create_empty_pptx(),
            add_macro_part(create_sample_pptx()),
        ):
            with self.subTest(content_length=len(content)):
                with self.assertRaises(PowerPointConversionError):
                    convert_pptx_to_text(content)

    def test_reports_missing_libreoffice_for_pdf_and_slide_images(self) -> None:
        with patch(
            "convertx.converters.office_conversion.find_libreoffice",
            return_value=None,
        ):
            with self.assertRaisesRegex(
                PowerPointConversionError,
                "requires LibreOffice",
            ):
                convert_pptx_to_pdf(create_sample_pptx())
            with self.assertRaisesRegex(
                PowerPointConversionError,
                "requires LibreOffice",
            ):
                convert_pptx_to_images(
                    create_sample_pptx(),
                    "png",
                    72,
                )

    def test_renders_ordered_png_and_jpg_slide_images_using_validated_pdf(self) -> None:
        pdf_content = create_text_pdf(("First slide", "Second slide"))

        def fake_libreoffice(command, **kwargs):
            output_directory = Path(command[command.index("--outdir") + 1])
            (output_directory / "source.pdf").write_bytes(pdf_content)
            return subprocess.CompletedProcess(command, 0, "", "")

        with (
            patch(
                "convertx.converters.office_conversion.find_libreoffice",
                return_value="soffice",
            ),
            patch(
                "convertx.converters.office_conversion.subprocess.run",
                side_effect=fake_libreoffice,
            ),
        ):
            pdf = convert_pptx_to_pdf(create_sample_pptx())
            png_slides = convert_pptx_to_images(
                create_sample_pptx(),
                "png",
                72,
            )
            jpg_slides = convert_pptx_to_images(
                create_sample_pptx(),
                "jpg",
                72,
                quality=60,
            )

        with pymupdf.open(stream=pdf, filetype="pdf") as document:
            self.assertEqual(document.page_count, 2)
        self.assertEqual(
            [slide.page_number for slide in png_slides],
            [1, 2],
        )
        self.assertEqual(
            [slide.page_number for slide in jpg_slides],
            [1, 2],
        )
        with Image.open(BytesIO(png_slides[0].content)) as first_slide:
            self.assertEqual(first_slide.format, "PNG")
        with Image.open(BytesIO(jpg_slides[0].content)) as first_slide:
            self.assertEqual(first_slide.format, "JPEG")


if __name__ == "__main__":
    unittest.main()

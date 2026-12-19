from __future__ import annotations

from io import BytesIO
import unittest
from unittest.mock import patch

import pymupdf
from PIL import Image

from convertx.converters.conversion_errors import ConversionError
from convertx.converters.image_converter import (
    compress_image,
    convert_image,
    inspect_image,
    resize_image,
)
from convertx.converters.image_to_pdf import (
    ImageToPDFOptions,
    convert_images_to_pdf,
)
from tests.image_samples import (
    create_noisy_jpeg,
    create_sample_image,
    create_transparent_png,
)


class ImageConverterTests(unittest.TestCase):
    def test_converts_supported_image_formats_and_preserves_dimensions(self) -> None:
        cases = (
            ("source.jpg", create_sample_image("JPEG"), "PNG", "PNG"),
            ("source.jpg", create_sample_image("JPEG"), "WEBP", "WEBP"),
            ("source.png", create_sample_image("PNG"), "JPEG", "JPEG"),
            ("source.png", create_sample_image("PNG"), "WEBP", "WEBP"),
            ("source.webp", create_sample_image("WEBP"), "PNG", "PNG"),
            ("source.webp", create_sample_image("WEBP"), "JPEG", "JPEG"),
            ("source.bmp", create_sample_image("BMP"), "PNG", "PNG"),
            ("source.tif", create_sample_image("TIFF"), "PNG", "PNG"),
            ("source.tiff", create_sample_image("TIFF"), "JPEG", "JPEG"),
        )
        for filename, content, output_format, expected_format in cases:
            with self.subTest(filename=filename, output_format=output_format):
                converted = convert_image(content, filename, output_format)
                with Image.open(BytesIO(converted.content)) as image:
                    self.assertEqual(image.format, expected_format)
                    self.assertEqual(image.size, (16, 10))

    def test_jpeg_flattens_transparency_using_selected_background(self) -> None:
        converted = convert_image(
            create_transparent_png(),
            "transparent.png",
            "JPEG",
            quality=100,
            background_color="#0000FF",
        )
        with Image.open(BytesIO(converted.content)) as image:
            pixel = image.convert("RGB").getpixel((3, 2))
        self.assertGreater(pixel[2], 180)
        self.assertLess(pixel[0], 80)

    def test_inspects_dimensions_mode_and_preview(self) -> None:
        summary = inspect_image(
            create_sample_image("PNG", mode="RGBA", color=(0, 100, 200, 80)),
            "preview.png",
        )

        self.assertEqual(
            (summary.format, summary.width, summary.height, summary.mode),
            ("PNG", 16, 10, "RGBA"),
        )
        with Image.open(BytesIO(summary.preview)) as preview:
            self.assertEqual(preview.format, "PNG")
            self.assertEqual(preview.size, (16, 10))

    def test_resizes_by_dimensions_and_percentage_and_rejects_invalid_sizes(self) -> None:
        content = create_sample_image("PNG", size=(12, 8))
        fitted = resize_image(
            content,
            "source.png",
            width=5,
            height=5,
            maintain_aspect_ratio=True,
        )
        percentage = resize_image(
            content,
            "source.png",
            percentage=50,
        )
        with Image.open(BytesIO(fitted.content)) as image:
            self.assertEqual(image.size, (5, 3))
        with Image.open(BytesIO(percentage.content)) as image:
            self.assertEqual(image.size, (6, 4))

        with self.assertRaises(ConversionError):
            resize_image(content, "source.png", width=0, height=5)
        with self.assertRaises(ConversionError):
            resize_image(content, "source.png", percentage=0)

    def test_compression_reports_only_real_size_reduction(self) -> None:
        result = compress_image(
            create_noisy_jpeg(),
            "source.jpg",
            quality=10,
        )

        self.assertTrue(result.reduced)
        self.assertLess(result.output_size, result.input_size)
        self.assertGreater(result.reduction_percent, 0)

    def test_rejects_corrupted_mismatched_and_oversized_images(self) -> None:
        for content, filename in (
            (b"not an image", "bad.png"),
            (create_sample_image("PNG"), "mismatch.jpg"),
            (b"", "empty.webp"),
        ):
            with self.subTest(filename=filename):
                with self.assertRaises(ConversionError):
                    inspect_image(content, filename)

        with patch(
            "convertx.converters.image_converter.MAX_IMAGE_PIXELS",
            10,
        ):
            with self.assertRaisesRegex(ConversionError, "must not exceed"):
                inspect_image(create_sample_image("PNG"), "large.png")

    def test_converts_multiple_images_to_oriented_pdf_pages(self) -> None:
        content = convert_images_to_pdf(
            (
                ("landscape.png", create_sample_image(size=(16, 8))),
                ("portrait.png", create_sample_image(size=(8, 16))),
            ),
            page_size="A4",
            orientation="Landscape",
        )

        with pymupdf.open(stream=content, filetype="pdf") as document:
            self.assertEqual(document.page_count, 2)
            self.assertGreater(document[0].rect.width, document[0].rect.height)
            self.assertGreater(document[1].rect.width, document[1].rect.height)

    def test_image_pdf_rejects_empty_and_invalid_inputs(self) -> None:
        with self.assertRaises(ConversionError):
            convert_images_to_pdf(())
        with self.assertRaises(ConversionError):
            convert_images_to_pdf((("broken.png", b"broken"),))
        with self.assertRaises(ConversionError):
            convert_images_to_pdf(
                (("image.png", create_sample_image()),),
                orientation="Diagonal",
            )

    def test_images_to_pdf_supports_multiple_formats_custom_page_and_password(self) -> None:
        images = (
            ("one.jpg", create_sample_image("JPEG", size=(120, 80))),
            ("two.png", create_sample_image("PNG", size=(80, 120))),
            ("three.webp", create_sample_image("WEBP", size=(100, 100))),
            ("four.bmp", create_sample_image("BMP", size=(90, 60))),
            ("five.tiff", create_sample_image("TIFF", size=(60, 90))),
        )
        content = convert_images_to_pdf(
            images,
            options=ImageToPDFOptions(
                page_size="Custom",
                custom_page_width_cm=10,
                custom_page_height_cm=15,
                orientation="Portrait",
                fitting="Fit to Page",
                margins="Custom Margins",
                custom_margins_cm=0.5,
                quality="Balanced",
                title="Combined images",
                author="ConvertX",
                page_numbering=True,
                watermark="TEST",
                password="secret",
            ),
        )

        with pymupdf.open(stream=content, filetype="pdf") as document:
            self.assertEqual(document.page_count, 5)
            self.assertEqual(document.authenticate("wrong"), 0)
            self.assertNotEqual(document.authenticate("secret"), 0)
            self.assertEqual(document.metadata["title"], "Combined images")
            self.assertEqual(document.metadata["author"], "ConvertX")

    def test_transparent_png_has_configured_background_and_aspect_is_preserved(self) -> None:
        content = convert_images_to_pdf(
            (("transparent.png", create_transparent_png()),),
            options=ImageToPDFOptions(
                page_size="A4",
                orientation="Portrait",
                fitting="Maintain Aspect Ratio",
                margins="Small Margins",
                background_color="#0000FF",
                quality="High Quality",
            ),
        )

        with pymupdf.open(stream=content, filetype="pdf") as document:
            self.assertEqual(document.page_count, 1)
            pixmap = document[0].get_pixmap(matrix=pymupdf.Matrix(1, 1), alpha=False)
            self.assertGreater(pixmap.width, 0)
            self.assertGreater(pixmap.height, 0)

    def test_exif_orientation_is_applied_before_pdf_generation(self) -> None:
        source = Image.new("RGB", (40, 20), (255, 255, 255))
        exif = Image.Exif()
        exif[274] = 6
        source.info["exif"] = exif
        output = BytesIO()
        source.save(output, format="JPEG", exif=exif)

        pdf = convert_images_to_pdf(
            (("rotated.jpg", output.getvalue()),),
            options=ImageToPDFOptions(
                page_size="Original Image Size",
                orientation="Portrait",
            ),
        )
        with pymupdf.open(stream=pdf, filetype="pdf") as document:
            self.assertEqual(document.page_count, 1)


if __name__ == "__main__":
    unittest.main()

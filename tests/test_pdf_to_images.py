import io
import unittest

from PIL import Image

from convertx.converters.pdf_converter import PDFConversionError
from convertx.converters.pdf_to_images import convert_pdf_to_images
from tests.pdf_samples import create_text_pdf


class PDFToImagesTests(unittest.TestCase):
    def test_renders_every_page_as_png_and_jpg(self) -> None:
        content = create_text_pdf()

        for image_format in ("png", "jpg"):
            with self.subTest(image_format=image_format):
                pages = convert_pdf_to_images(content, image_format, dpi=72)
                self.assertEqual(len(pages), 2)
                self.assertEqual([page.page_number for page in pages], [1, 2])
                with Image.open(io.BytesIO(pages[0].content)) as image:
                    expected_format = "jpeg" if image_format == "jpg" else "png"
                    self.assertEqual(image.format.lower(), expected_format)
                    self.assertEqual(image.size, (612, 792))

    def test_rejects_unsupported_image_formats_and_resolutions(self) -> None:
        content = create_text_pdf()
        with self.assertRaises(PDFConversionError):
            convert_pdf_to_images(content, "bmp", dpi=72)
        with self.assertRaises(PDFConversionError):
            convert_pdf_to_images(content, "png", dpi=73)


if __name__ == "__main__":
    unittest.main()

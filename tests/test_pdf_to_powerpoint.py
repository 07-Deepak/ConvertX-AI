import io
import unittest

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from convertx.converters.pdf_to_powerpoint import convert_pdf_to_powerpoint
from tests.pdf_samples import create_text_pdf


class PDFToPowerPointTests(unittest.TestCase):
    def test_creates_one_full_page_image_per_pdf_page(self) -> None:
        presentation_bytes = convert_pdf_to_powerpoint(create_text_pdf())
        presentation = Presentation(io.BytesIO(presentation_bytes))

        self.assertEqual(len(presentation.slides), 2)
        for slide in presentation.slides:
            pictures = [
                shape
                for shape in slide.shapes
                if shape.shape_type == MSO_SHAPE_TYPE.PICTURE
            ]
            self.assertEqual(len(pictures), 1)


if __name__ == "__main__":
    unittest.main()

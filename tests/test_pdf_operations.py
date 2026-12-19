import unittest

import pymupdf

from convertx.converters.pdf_converter import PDFConversionError, open_validated_pdf
from convertx.converters.pdf_operations import (
    compress_pdf_bytes,
    merge_pdf_bytes,
    parse_page_ranges,
    rotate_pdf_bytes,
    split_pdf_bytes,
)
from tests.pdf_samples import create_text_pdf


class PDFOperationsTests(unittest.TestCase):
    def test_merges_pdf_documents(self) -> None:
        merged = merge_pdf_bytes(
            [create_text_pdf(("One",)), create_text_pdf(("Two", "Three"))]
        )

        with open_validated_pdf(merged) as document:
            self.assertEqual(document.page_count, 3)
            self.assertIn("Two", document[1].get_text())

    def test_splits_selected_ranges_into_separate_pdfs(self) -> None:
        parts = split_pdf_bytes(
            create_text_pdf(("One", "Two", "Three", "Four")),
            "1,3-4",
        )

        self.assertEqual(
            [(part.first_page, part.last_page) for part in parts],
            [(1, 1), (3, 4)],
        )
        with open_validated_pdf(parts[1].content) as document:
            self.assertEqual(document.page_count, 2)
            self.assertIn("Four", document[1].get_text())

    def test_validates_page_ranges(self) -> None:
        self.assertEqual(parse_page_ranges("1, 3-4", 4), ((1, 1), (3, 4)))
        for invalid in ("", "0", "4-2", "1,1", "1-5", "one"):
            with self.subTest(page_range=invalid):
                with self.assertRaises(PDFConversionError):
                    parse_page_ranges(invalid, 4)

    def test_rotates_all_pages_or_only_the_selected_range(self) -> None:
        source = create_text_pdf(("One", "Two"))
        rotated = rotate_pdf_bytes(source, 90, "2")

        with pymupdf.open(stream=rotated, filetype="pdf") as document:
            self.assertEqual(document[0].rotation, 0)
            self.assertEqual(document[1].rotation, 90)

    def test_optimizes_pdf_and_preserves_page_content(self) -> None:
        optimized = compress_pdf_bytes(create_text_pdf(("Keep this text",)))

        with open_validated_pdf(optimized) as document:
            self.assertEqual(document.page_count, 1)
            self.assertIn("Keep this text", document[0].get_text())

    def test_rejects_missing_or_invalid_inputs(self) -> None:
        for operation in (
            lambda: merge_pdf_bytes([]),
            lambda: merge_pdf_bytes([b"%PDF-1.7"]),
            lambda: split_pdf_bytes(b"", "1"),
            lambda: compress_pdf_bytes(b"not PDF"),
        ):
            with self.subTest(operation=operation):
                with self.assertRaises(PDFConversionError):
                    operation()


if __name__ == "__main__":
    unittest.main()

from io import BytesIO
import unittest
from unittest.mock import patch

from PIL import Image

from convertx.converters.background_remover import (
    apply_background,
    export_background_image,
    remove_background,
)
from convertx.converters.conversion_errors import ConversionError
from tests.image_samples import create_sample_image, create_transparent_png


class BackgroundRemoverTests(unittest.TestCase):
    def test_transparent_png_export_preserves_alpha_channel(self) -> None:
        image = Image.open(BytesIO(create_transparent_png())).convert("RGBA")
        exported = export_background_image(
            image,
            filename="subject.png",
            output_format="PNG",
        )

        reopened = Image.open(BytesIO(exported.content)).convert("RGBA")
        self.assertEqual(exported.mime_type, "image/png")
        self.assertEqual(reopened.size, image.size)
        self.assertIn("A", reopened.getbands())

    def test_white_and_custom_background_compositing(self) -> None:
        removed = Image.new("RGBA", (16, 16), (255, 0, 0, 0))

        white = apply_background(removed, "White")
        custom = apply_background(
            removed,
            "Custom solid",
            solid_color="#123456",
        )

        self.assertEqual(white.mode, "RGB")
        self.assertEqual(custom.mode, "RGB")
        self.assertEqual(custom.getpixel((0, 0)), (18, 52, 86))

    def test_custom_background_image_is_fitted_and_composited(self) -> None:
        removed = Image.open(BytesIO(create_transparent_png())).convert("RGBA")
        background = create_sample_image("PNG", size=(80, 40), color=(30, 40, 50))

        composed = apply_background(
            removed,
            "Custom background image",
            background_image_content=background,
            background_image_filename="background.png",
        )

        self.assertEqual(composed.size, removed.size)
        self.assertEqual(composed.mode, "RGB")

    def test_jpg_and_webp_outputs_are_encoded_at_requested_format(self) -> None:
        image = Image.open(BytesIO(create_transparent_png())).convert("RGBA")

        jpg = export_background_image(
            image,
            filename="portrait",
            output_format="JPG",
            quality=90,
        )
        webp = export_background_image(
            image,
            filename="portrait",
            output_format="WEBP",
            quality=90,
        )

        self.assertEqual(jpg.mime_type, "image/jpeg")
        self.assertEqual(jpg.filename, "portrait.jpg")
        self.assertEqual(webp.mime_type, "image/webp")
        self.assertEqual(webp.filename, "portrait.webp")
        with Image.open(BytesIO(jpg.content)) as reopened:
            self.assertEqual(reopened.format, "JPEG")
        with Image.open(BytesIO(webp.content)) as reopened:
            self.assertEqual(reopened.format, "WEBP")

    @patch("rembg.remove")
    @patch("convertx.converters.background_remover._get_session")
    @patch("convertx.converters.background_remover.rembg_available", return_value=True)
    def test_ai_removal_uses_alpha_output_and_preserves_dimensions(
        self,
        _available,
        get_session,
        rembg_remove,
    ) -> None:
        source = Image.open(
            BytesIO(create_sample_image("PNG", size=(32, 20)))
        ).convert("RGBA")
        rembg_remove.return_value = source
        get_session.return_value = object()

        result = remove_background(
            create_sample_image("PNG", size=(32, 20)),
            "subject.png",
            model_name="u2net",
            quality="High",
        )

        self.assertEqual(result.width, 32)
        self.assertEqual(result.height, 20)
        self.assertIn("A", result.removed.getbands())
        rembg_remove.assert_called_once()

    def test_corrupted_input_is_rejected(self) -> None:
        with self.assertRaises(ConversionError):
            remove_background(
                b"not an image",
                "corrupted.png",
            )

    def test_model_loading_error_is_reported_without_fake_output(self) -> None:
        with patch(
            "convertx.converters.background_remover.rembg_available",
            return_value=True,
        ), patch(
            "convertx.converters.background_remover._get_session",
            side_effect=ConversionError("model unavailable"),
        ):
            with self.assertRaisesRegex(ConversionError, "model unavailable"):
                remove_background(
                    create_sample_image("PNG"),
                    "subject.png",
                )


if __name__ == "__main__":
    unittest.main()

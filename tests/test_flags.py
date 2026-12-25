"""Reproduce scaled hunt pins offline with the bundled templates."""

import unittest
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from chasse.interaction import detect_flags


ASSETS = Path(__file__).resolve().parents[1] / "chasse" / "assets"


def panel(colors, size=(17, 22)):
    image = Image.new("RGB", (120, 120), (48, 50, 64))
    for row, color in enumerate(colors):
        name = "flag_yellow.png" if color == "yellow" else "flag.png"
        pin = Image.open(ASSETS / name).convert("RGB")
        if color == "blue":
            pin = ImageOps.colorize(
                pin.convert("L"), (48, 50, 64), (121, 196, 228), blackpoint=48
            )
        pin = pin.resize(size, Image.Resampling.LANCZOS)
        image.paste(pin, (60 - pin.width // 2, 25 + row * 26 - pin.height // 2))
    return image


class FlagTests(unittest.TestCase):
    def test_scaled_white_before_and_after_placed_pins(self):
        for placed in [(), ("blue",), ("yellow",), ("yellow", "blue")]:
            for size in [(8, 10), (11, 15), (17, 22)]:
                with self.subTest(placed=placed, size=size):
                    image = panel((*placed, "white"), size)
                    (x, y), rows = detect_flags(image, len(placed))
                    self.assertEqual([row[2] for row in rows], [True] * len(placed) + [False])
                    self.assertAlmostEqual(x, 60, delta=1)
                    self.assertAlmostEqual(y, 25 + 26 * len(placed), delta=3)

    def test_missing_wrong_order_and_duplicate_columns_stop(self):
        column = panel(("blue", "white"))
        duplicate = Image.new("RGB", (240, 120))
        duplicate.paste(column, (0, 0))
        duplicate.paste(column, (120, 0))
        for image in [panel(("blue",)), panel(("white", "blue")), duplicate]:
            with self.assertRaisesRegex(ValueError, "Flags ambiguous/missing"):
                detect_flags(image, 1)

    def test_hollow_letter_below_placed_pin_is_not_a_target(self):
        image = panel(("yellow",))
        ImageDraw.Draw(image).ellipse((55, 45, 65, 57), outline="white", width=3)
        with self.assertRaisesRegex(ValueError, "Flags ambiguous/missing"):
            detect_flags(image, 1)

    def test_white_shape_next_to_another_character_is_rejected(self):
        image = panel(("white",), size=(11, 15))
        ImageDraw.Draw(image).rectangle((50, 20, 52, 30), fill="white")
        with self.assertRaisesRegex(ValueError, "Flags ambiguous/missing"):
            detect_flags(image, 0)

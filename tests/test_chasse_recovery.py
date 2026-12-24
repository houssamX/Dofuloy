"""Regression checks for Chasse flag visibility and travel arrival."""

from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from chasse.app import App
from chasse.interaction import detect_flags, pin_mask


class FlagTests(unittest.TestCase):
    def test_dim_pin_in_current_column_after_placed_pin(self):
        image = Image.new("RGB", (140, 120), (38, 42, 48))
        assets = Path(__file__).resolve().parents[1] / "chasse" / "assets"

        def draw(template, center, color):
            with Image.open(assets / template) as reference:
                mask = pin_mask(reference.convert("RGB"))
            left = min(x for x, _ in mask)
            top = min(y for _, y in mask)
            for x, y in mask:
                image.putpixel((center[0] + x - left, center[1] + y - top), color)

        draw("flag_yellow.png", (62, 33), (246, 196, 67))
        draw("flag.png", (62, 58), (163, 161, 164))
        # A similarly shaped dim pin down another column must not be clicked.
        draw("flag.png", (95, 58), (163, 161, 164))
        point, rows = detect_flags(image, 1)
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[0][2])
        self.assertFalse(rows[1][2])
        self.assertLess(point[0], 75)
        self.assertTrue(16 <= point[1] - rows[0][1] <= 45)


class ArrivalTests(unittest.TestCase):
    def test_different_map_with_same_coordinates_is_not_confirmed(self):
        app = App.__new__(App)
        hunt = Mock()
        hunt.signature.return_value = "same hunt"
        state = dict(hunt=hunt, map=3845, entered=3845, map_at=90, entered_at=90)
        app.snapshot = Mock(side_effect=lambda _: dict(state))
        app.map_position = Mock(return_value=(7, -5))
        app.log = Mock()

        def wait(condition, _seconds, _label):
            self.assertFalse(condition())
            self.assertFalse(condition())
            state.update(map=68419586, entered=68419586)
            self.assertTrue(condition())

        app.wait = wait
        with patch("chasse.app.time.monotonic", return_value=100):
            app.wait_for_clue_arrival("flow", "same hunt", 68419586, 7, -5, 80)
        app.map_position.assert_called_once_with(3845)
        self.assertIn("Same coordinates, different map", str(app.log.call_args_list))
        app.log.assert_called_with("ARRIVAL CONFIRMED map=68419586")

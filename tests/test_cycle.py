"""Offline regression tests for Skip Enutrosor screen recognition."""
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from skip_enutrosor import cycle


class CycleRecognitionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.templates = cycle.load_templates()

    def setUp(self):
        # A physical F12 press should not interrupt these offline checks.
        key = patch.object(cycle.u, "GetAsyncKeyState", return_value=0)
        key.start()
        self.addCleanup(key.stop)
        self.frame = np.zeros((640, 960), dtype=np.uint8)

    def place(self, name, kind, scale, x, y):
        pattern = self.templates[name, kind]
        h, w = pattern.shape
        size = round(w * scale), round(h * scale)
        part = cv2.resize(pattern, size)
        self.frame[y:y + part.shape[0], x:x + part.shape[1]] = part

    def test_map_title_and_npc_scale_independently(self):
        self.place("exit_npc", "context", 1.11, 3, 44)
        self.place("exit_npc", "target", 1.08, 847, 331)
        origin = (-1920, 25)
        match = cycle.recognize("exit_npc", self.frame, origin, self.templates)
        self.assertIsNotNone(match)
        self.assertTrue(cycle._confirmed(match, self.frame, origin, self.templates))
        _, (x, y, _, _), (tx, ty, w, h) = match
        self.assertAlmostEqual(x, -1917, delta=2)
        self.assertAlmostEqual(y, 69, delta=2)
        self.assertAlmostEqual(tx + w / 2, 891 - 1920, delta=2)
        self.assertAlmostEqual(ty + h / 2, 414, delta=2)

    def test_result_requires_one_close_button(self):
        self.place("result", "context", 1, 30, 30)
        self.assertIsNone(cycle.recognize("result", self.frame, (0, 0), self.templates))
        self.place("result", "target", 1, 100, 300)
        self.assertIsNotNone(cycle.recognize("result", self.frame, (0, 0), self.templates))
        self.place("result", "target", 1, 600, 300)
        self.assertIsNone(cycle.recognize("result", self.frame, (0, 0), self.templates))

    def test_dialogue_rows_reflow_hover_and_duplicate(self):
        for name in ("sortir", "key", "yes"):
            with self.subTest(name=name):
                self.frame.fill(25)
                context = self.templates[name, "context"][:22, :295]
                label = self.templates[name, "target"][:, :{"sortir": 62, "key": 180, "yes": 50}[name]]
                context = cv2.resize(context, None, fx=1.11, fy=1.11)
                label = cv2.resize(label, None, fx=1.11, fy=1.11)
                self.frame[60:60+context.shape[0], 70:70+context.shape[1]] = context
                area = self.frame[205:205+label.shape[0], 75:75+label.shape[1]]
                area[:] = label
                origin = (-960, 44)
                match = cycle.recognize(name, self.frame, origin, self.templates)
                self.assertIsNotNone(match)
                self.assertGreater(match[2][0], origin[0]+75)
                area[:] = np.maximum(label, 100)
                self.assertTrue(cycle._confirmed(match, self.frame, origin, self.templates))
                self.frame[300:300+label.shape[0], 75:75+label.shape[1]] = label
                self.assertIsNone(cycle.recognize(name, self.frame, origin, self.templates))

    def test_dialogue_inside_bright_panel_borders(self):
        for name in ("sortir", "key", "yes"):
            with self.subTest(name=name), patch.object(cycle, "_read_dialog", return_value=None):
                self.frame.fill(180)
                for top, bottom in ((65, 222), (240, 320)):
                    cv2.rectangle(self.frame, (150, top), (740, bottom), 34, -1)
                    cv2.rectangle(self.frame, (150, top), (740, bottom), 255, 2)
                self.place(name, "context", 1.08, 172, 85)
                self.place(name, "target", 1.08, 176, 260)
                match = cycle.recognize(name, self.frame, (0, 0), self.templates)
                self.assertIsNotNone(match)
                self.assertTrue(240 < match[2][1] < 320)
                self.assertTrue(cycle._confirmed(match, self.frame, (0, 0), self.templates))

    def test_reject_unrelated_confirmation(self):
        self.place("sortir", "context", 1, 30, 30)
        self.place("yes", "target", 1, 35, 220)
        self.assertIsNone(cycle.recognize("yes", self.frame, (0, 0), self.templates))

    def test_similar_npc_is_not_an_entrance(self):
        self.place("exit_npc", "context", 1.11, 3, 44)
        self.place("exit_npc", "target", 1.08, 790, 331)
        self.assertIsNone(cycle.recognize("entry_npc", self.frame, (0, 0), self.templates))

    def test_full_cycle_and_direct_entry(self):
        # Exercise detection, confirmation, pre-click checks and transitions,
        # replacing only the physical screen and mouse.
        for start in ("level", "result", "sortir"):
            steps = cycle.NAMES[cycle.NAMES.index(start):]
            if start == "result":
                steps = [n for n in steps if n != "yes"]
            screens = {}
            for name in steps:
                self.frame.fill(18)
                self.place(name, "context", 1.11, 25, 36)
                if name != "inside":
                    self.place(name, "target", 1.11, 38, 240)
                    if name in ("door", "entry_npc"):
                        self.frame[240:, 38:53] = 96
                screens[name] = self.frame.copy()
            clicked = []
            origin = (-960, 50)
            reads = 0

            def capture():
                nonlocal reads
                reads += 1
                self.assertLess(reads, 50, (clicked, "no transition"))
                return screens[steps[len(clicked)]], origin

            def click(x, y):
                expected = steps[len(clicked)]
                h, w = self.templates[expected, "target"].shape
                self.assertTrue(38 <= x - origin[0] < 38 + w * 1.11)
                self.assertTrue(240 <= y - origin[1] < 240 + h * 1.11)
                clicked.append(expected)

            def log(message):
                if message.startswith("Cycle complete"):
                    raise InterruptedError("completed")

            with (
                self.subTest(start=start),
                patch.object(cycle.u, "GetForegroundWindow", return_value=200),
                patch.object(cycle.u, "IsWindow", return_value=True),
                patch.object(cycle, "screenshot", side_effect=capture),
                patch.object(cycle, "click_background", side_effect=click),
                patch.object(cycle, "move_cursor", side_effect=AssertionError("real cursor")),
                self.assertRaisesRegex(InterruptedError, "completed"),
            ):
                cycle.run(101, self.templates, None, log)
            self.assertEqual(clicked, steps[:-1])
            self.assertIsNone(cycle.GAME)

    def test_missed_action_retries_only_once(self):
        self.place("sortir", "context", 1, 70, 55)
        self.place("sortir", "target", 1, 75, 260)
        prior = cycle.recognize("sortir", self.frame, (0, 0), self.templates)
        self.assertIsNotNone(prior)
        with (
            patch.object(cycle.time, "monotonic", side_effect=[0, 4, 4, 6, 95]),
            patch.object(cycle, "screenshot", return_value=(self.frame, (0, 0))),
            patch.object(cycle, "click_match") as click,
            self.assertRaises(TimeoutError),
        ):
            cycle.wait_for(["door"], self.templates, lambda _: None, 90, retry=prior)
        click.assert_called_once()

    def test_dialogue_disappears_before_click(self):
        self.place("yes", "context", 1, 60, 50)
        self.place("yes", "target", 1, 62, 155)
        prior = cycle.recognize("yes", self.frame, (0, 0), self.templates)
        self.assertIsNotNone(prior)
        self.frame.fill(0)
        with (
            patch.object(cycle.u, "GetForegroundWindow", return_value=200),
            patch.object(cycle, "screenshot", return_value=(self.frame, (0, 0))),
            patch.object(cycle, "click_background") as click,
            self.assertRaisesRegex(RuntimeError, "Dialogue changed"),
        ):
            cycle.click_match(prior, self.templates, lambda _: None)
        click.assert_not_called()

    def test_cursor_drift_corrected_before_single_click(self):
        self.place("sortir", "context", 1, 70, 55)
        self.place("sortir", "target", 1, 75, 260)
        match = cycle.recognize("sortir", self.frame, (0, 0), self.templates)
        pointer = [(0, 0)]

        def capture():
            pointer[0] = (880, 420)  # user moved the mouse during verification
            return self.frame, (0, 0)

        def move(x, y):
            pointer[0] = (x, y)
            return True

        with (
            patch.object(cycle, "GAME", 101),
            patch.object(cycle.u, "IsWindow", return_value=True),
            patch.object(cycle.u, "GetForegroundWindow", return_value=101),
            patch.object(cycle.win32gui, "WindowFromPoint", return_value=101),
            patch.object(cycle.win32gui, "GetAncestor", return_value=101),
            patch.object(cycle, "screenshot", side_effect=capture),
            patch.object(cycle, "cursor", side_effect=lambda: pointer[0]),
            patch.object(cycle.u, "SetCursorPos", side_effect=move),
            patch.object(cycle.u, "mouse_event") as click,
            patch.object(cycle.time, "sleep"),
            patch.object(cycle, "curved_path", wraps=cycle.curved_path) as paths,
        ):
            cycle.click_match(match, self.templates, lambda _: None)
            self.assertEqual(paths.call_count, 2)
            self.assertEqual(paths.call_args.args[0], (880, 420))
            self.assertEqual(pointer[0], paths.call_args.args[1])
            self.assertEqual([event.args[0] for event in click.call_args_list], [2, 4])

    def test_drag_reacquires_target_and_f12_interrupts_motion(self):
        match = ("door", (1, 1, 10, 10), (30, 30, 40, 40))
        with (
            patch.object(cycle, "_click_match", side_effect=[cycle.PointerBusy, None]) as attempt,
            patch.object(cycle, "wait_for", return_value=match) as wait,
        ):
            cycle.click_match(match, self.templates, lambda _: None)
            wait.assert_called_once()
            self.assertEqual(attempt.call_count, 2)
        with (
            patch.object(cycle.u, "GetAsyncKeyState", return_value=0x8000),
            patch.object(cycle.u, "SetCursorPos") as move,
            self.assertRaises(InterruptedError),
        ):
            cycle.move_cursor(30, 40)
        move.assert_not_called()

    def test_original_exit_template_wins_over_partial_decoy(self):
        self.place("exit_npc", "context", 1, 40, 30)
        self.place("exit_npc", "target", 1, 410, 240)
        _, decoy = cycle._patterns(self.templates, "exit_npc", "target")
        h, w = decoy.shape
        self.frame[230:230+h, 720:720+w] = decoy
        match = cycle.recognize("exit_npc", self.frame, (0, 0), self.templates)
        self.assertEqual(match[2][:2], (410, 240))

    def test_original_sortir_matches_when_dialogue_is_spread_out(self):
        self.place("sortir", "context", 1, 40, 30)
        self.place("sortir", "target", 1, 650, 345)
        match = cycle.recognize("sortir", self.frame, (0, 0), self.templates)
        self.assertEqual(match[2][:2], (650, 345))
        self.assertTrue(cycle._confirmed(match, self.frame, (0, 0), self.templates))

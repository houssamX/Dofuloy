"""Auto End Round checks with simulated game screens and keyboard input."""

from pathlib import Path
import queue
import threading
import unittest
from unittest.mock import Mock, call, patch

import cv2
import numpy as np
from PIL import Image

from auto_end_round import agent


class EndRoundTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(agent.__file__).parent / "assets" / "fin_de_tour_reference.png"
        with Image.open(path) as reference:
            cls.green = reference.convert("RGB")
        cls.dull = cls.green.convert("L").convert("RGB")

    def test_scaled_and_moved_button(self):
        for scale in (0.65, 1, 1.11, 1.55):
            with self.subTest(scale=scale):
                frame = np.zeros((240, 680, 3), np.uint8)
                button = cv2.resize(np.asarray(self.green), None, fx=scale, fy=scale)
                h, w = button.shape[:2]
                frame[20:20+h, 37:37+w] = button
                self.assertIsNotNone(agent.find_button(frame))
                frame[20:20+h, 360:360+w] = button
                self.assertIsNone(agent.find_button(frame))
        self.assertIsNone(agent.find_button(np.asarray(self.dull)))
        blank = np.full((44, 167, 3), (150, 185, 10), np.uint8)
        self.assertIsNone(agent.find_button(blank))

    def test_one_key_per_green_turn_in_both_modes(self):
        for local, initially_focused in ((True, True), (False, True), (True, False), (False, False)):
            with self.subTest(local=local, initially_focused=initially_focused):
                app = agent.AgentApp.__new__(agent.AgentApp)
                app.local_mode = local
                app.closed = Mock()
                app.closed.is_set.side_effect = lambda: app.closed.wait.call_count >= 5
                app.lock = threading.RLock()
                app.area = None
                app.monitor_index = 0
                app.local_running = local
                app.local_stop = False
                app.queue = queue.Queue()
                app.config = {"device_id": "test"}
                app.network_config = {"name": "test"}
                app._post = Mock(return_value={"running": True})
                app.press_count = 0
                app.click_fallback = True
                app._monitor_bounds = lambda: [(0, 0, 1920, 1080)]
                frames = [self.green, self.green, self.dull, self.dull, self.green]
                with (
                    patch.object(agent, "_game_window", return_value=(42, (0, 0, 192, 87))),
                    patch.object(agent, "_owns_button", return_value=True),
                    patch.object(agent.ImageGrab, "grab", side_effect=frames) as grab,
                    patch.object(agent.win32gui, "GetForegroundWindow") as focus,
                    patch.object(agent.win32process, "GetWindowThreadProcessId", return_value=(1, -1)),
                    patch.object(agent.win32api, "GetAsyncKeyState", return_value=0),
                    patch.object(agent, "_click_end_turn") as fallback,
                    patch.object(agent, "_send_key") as send,
                    patch.object(agent.time, "sleep") as sleep,
                ):
                    focus.side_effect = lambda: 42 if initially_focused or grab.call_count > 1 else 99
                    sent_at = []
                    send.side_effect = lambda scan, release: sent_at.append((grab.call_count, release))
                    app._network_loop()
                    first = 1 if initially_focused else 2
                    self.assertEqual(sent_at, [(first, False), (first, True), (5, False), (5, True)])
                    self.assertEqual(app.press_count, 2)
                    fallback.assert_not_called()
                    self.assertEqual(sleep.call_args_list, [call(0.08), call(0.08)])

    def test_wait_for_dofus_without_interrupting_other_apps(self):
        with (
            patch.object(agent.win32gui, "GetForegroundWindow", return_value=99),
            patch.object(agent.win32process, "GetWindowThreadProcessId") as window,
            patch.object(agent.win32gui, "SetForegroundWindow") as focus,
            patch.object(agent, "_send_key") as send,
        ):
            window.return_value = (1, agent.os.getpid() + 1)
            self.assertIn("Focus Dofus", agent._press_f1(42))
            focus.assert_not_called()
            window.return_value = (1, agent.os.getpid())
            self.assertIn("Focus Dofus", agent._press_f1(42))
            focus.assert_called_once_with(42)
            send.assert_not_called()

    def test_focus_lost_or_modifier_held_before_keydown(self):
        with (
            patch.object(agent.win32gui, "GetForegroundWindow", side_effect=[42, 99, 42]),
            patch.object(agent.win32api, "GetAsyncKeyState", return_value=0) as key,
            patch.object(agent, "_send_key") as send,
        ):
            self.assertIn("Focus Dofus", agent._press_f1(42))
            key.return_value = 0x8000
            self.assertIn("Release", agent._press_f1(42))
            send.assert_not_called()

    def test_release_even_if_interrupted(self):
        with (
            patch.object(agent.win32gui, "GetForegroundWindow", return_value=42),
            patch.object(agent.win32api, "GetAsyncKeyState", return_value=0),
            patch.object(agent.time, "sleep", side_effect=InterruptedError),
            patch.object(agent, "_send_key") as send,
        ):
            with self.assertRaises(InterruptedError):
                agent._press_f1(42)
            self.assertEqual(send.call_args_list, [call(0x3B, release=False), call(0x3B, release=True)])

    def test_scan_code_and_release_flags_for_windows(self):
        inputs = []

        def collect(count, pointer, size):
            event = agent.ctypes.cast(pointer, agent.ctypes.POINTER(agent._Input)).contents
            key = event.data.key
            inputs.append((count, size, event.type, key.vk, key.scan, key.flags))
            return 1

        with patch.object(agent.ctypes.windll.user32, "SendInput", side_effect=collect):
            agent._send_key(0x3B, release=False)
            agent._send_key(0x3B, release=True)
        size = 40 if agent.ctypes.sizeof(agent.ctypes.c_void_p) == 8 else 28
        self.assertEqual(inputs, [(1, size, 1, 0, 0x3B, 8), (1, size, 1, 0, 0x3B, 10)])

    def test_windows_rejects_keyboard_input(self):
        with patch.object(agent.ctypes.windll.user32, "SendInput", return_value=0):
            with self.assertRaisesRegex(OSError, "blocked F1"):
                agent._send_key(0x3B, release=False)

    def test_stuck_green_one_fallback_per_turn(self):
        for local, enabled in [(True, True), (False, True), (True, False)]:
            with self.subTest(local=local, enabled=enabled):
                app = agent.AgentApp.__new__(agent.AgentApp)
                app.local_mode = app.local_running = local
                app.click_fallback = enabled
                app.lock = threading.RLock()
                app.closed = Mock()
                app.area, app.monitor_index, app.press_count = None, 0, 0
                app.local_stop = False
                app.queue = queue.Queue()
                app.config = {"device_id": "test"}
                app.network_config = {"name": "test"}
                app._post = Mock(return_value={"running": True})
                app._monitor_bounds = lambda: [(0, 0, 1920, 1080)]
                frames = [self.green] * 5 + [self.dull] * 2 + [self.green] * 4
                app.closed.is_set.side_effect = lambda: app.closed.wait.call_count >= len(frames)
                with (
                    patch.object(agent, "_game_window", return_value=(42, (0, 0, 192, 87))),
                    patch.object(agent, "_owns_button", return_value=True),
                    patch.object(agent.ImageGrab, "grab", side_effect=frames) as grab,
                    patch.object(agent, "_press_f1", return_value=None) as press,
                    patch.object(agent, "_click_end_turn") as click,
                    patch.object(agent.time, "monotonic", side_effect=lambda: grab.call_count),
                ):
                    seen = []
                    click.side_effect = lambda *args: seen.append(grab.call_count) or True
                    app._network_loop()
                    self.assertEqual(press.call_count, 2)
                    self.assertEqual(seen, [3, 10] if enabled else [])

    def test_fallback_rechecks_after_hover_and_restores_pointer(self):
        box = (-1920, 25, 0, 1105)
        button = agent.find_button(np.asarray(self.green))
        x, y, w, h = button
        point = (x + w // 2 - 1920, y + h // 2 + 25)
        for active in (False, True):
            crop = (self.green if active else self.dull).crop((x, y, x+w, y+h))
            with (
                self.subTest(active=active),
                patch.object(agent.win32gui, "GetForegroundWindow", return_value=42),
                patch.object(agent, "_owns_button", return_value=True),
                patch.object(agent.win32api, "GetAsyncKeyState", return_value=0),
                patch.object(agent.win32api, "GetCursorPos", side_effect=[(10, 10), point, point]),
                patch.object(agent.win32api, "SetCursorPos") as move,
                patch.object(agent.win32api, "mouse_event") as mouse,
                patch.object(agent.ImageGrab, "grab", side_effect=[self.green, crop]),
                patch.object(agent.time, "sleep"),
            ):
                self.assertEqual(agent._click_end_turn(42, box, button), active)
                self.assertEqual(move.call_args_list, [call(point), call((10, 10))])
                self.assertEqual([c.args[0] for c in mouse.call_args_list], [2, 4] if active else [])

    def test_fallback_never_moves_mouse_for_another_window(self):
        with (
            patch.object(agent.win32gui, "GetForegroundWindow", return_value=99),
            patch.object(agent.win32api, "SetCursorPos") as move,
        ):
            self.assertFalse(agent._click_end_turn(42, (0, 0, 100, 100), (0, 0, 80, 24)))
            move.assert_not_called()

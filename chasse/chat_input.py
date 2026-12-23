"""Paste a command into an already focused chat input. Does not send Enter."""

import pyautogui
import pyperclip
import time


def _press_ctrl_key(key, *, check):
    """Send a paced Ctrl+key chord; games can miss near-simultaneous hotkeys."""
    pyautogui.keyDown("ctrl")
    try:
        time.sleep(0.08)
        check()
        pyautogui.press(key)
        time.sleep(0.08)
    finally:
        pyautogui.keyUp("ctrl")
    check()


def paste_text(text, *, check):
    """Check cancellation, copy exact text, select input, then paste once.

    The clipboard intentionally keeps the command after paste. Restoring it
    immediately can race with the game reading the clipboard.
    """
    check()
    pyperclip.copy(text)
    if pyperclip.paste() != text:
        raise RuntimeError("Clipboard did not retain the command")
    check()
    _press_ctrl_key("a", check=check)
    time.sleep(0.12)
    check()
    _press_ctrl_key("v", check=check)
    time.sleep(0.12)
    check()

"""Paste a command into an already focused chat input. Does not send Enter."""

import pyautogui
import pyperclip
import time


def _press_ctrl_key(key, *, check, quick):
    """Send a paced Ctrl+key chord; games can miss near-simultaneous hotkeys."""
    # Quick travel keeps explicit key spacing and skips the extra global pause.
    pyautogui.keyDown("ctrl", _pause=not quick)
    try:
        time.sleep(0.08)
        check()
        pyautogui.press(key, _pause=not quick)
        time.sleep(0.08)
    finally:
        pyautogui.keyUp("ctrl", _pause=not quick)
    check()


def paste_text(text, *, check, quick=False):
    """Check cancellation, copy exact text, select input, then paste once.

    The clipboard intentionally keeps the command after paste. Restoring it
    immediately can race with the game reading the clipboard.
    """
    check()
    pyperclip.copy(text)
    if pyperclip.paste() != text:
        raise RuntimeError("Clipboard did not retain the command")
    check()
    _press_ctrl_key("a", check=check, quick=quick)
    time.sleep(0.12)
    check()
    _press_ctrl_key("v", check=check, quick=quick)
    time.sleep(0.12)
    check()

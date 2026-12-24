"""Remember the hub window's monitor and size using Win32 placement."""

import ctypes
import json
from ctypes import wintypes
from pathlib import Path

user32 = ctypes.windll.user32
GA_ROOT = 2
SW_SHOWNORMAL = 1
SW_SHOWMINIMIZED = 2
SW_SHOWMAXIMIZED = 3


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [
        ("length", ctypes.c_uint),
        ("flags", ctypes.c_uint),
        ("showCmd", ctypes.c_uint),
        ("ptMinPosition", POINT),
        ("ptMaxPosition", POINT),
        ("rcNormalPosition", RECT),
    ]


def native_window_handle(root):
    root.update_idletasks()
    client = int(root.winfo_id())
    frame = user32.GetAncestor(client, GA_ROOT)
    return frame or client


def _virtual_screen():
    return (
        user32.GetSystemMetrics(76),
        user32.GetSystemMetrics(77),
        user32.GetSystemMetrics(78),
        user32.GetSystemMetrics(79),
    )


def _visible(left, top, right, bottom):
    vx, vy, vw, vh = _virtual_screen()
    width = max(1, right - left)
    height = max(1, bottom - top)
    cx = left + width // 2
    cy = top + height // 2
    return vx <= cx < vx + vw and vy <= cy < vy + vh


def save(root, path: Path):
    hwnd = native_window_handle(root)
    placement = WINDOWPLACEMENT()
    placement.length = ctypes.sizeof(WINDOWPLACEMENT)
    if not user32.GetWindowPlacement(hwnd, ctypes.byref(placement)):
        return
    rect = placement.rcNormalPosition
    path.write_text(
        json.dumps(
            {
                "left": rect.left,
                "top": rect.top,
                "right": rect.right,
                "bottom": rect.bottom,
                "showCmd": placement.showCmd,
                "flags": placement.flags,
            }
        ),
        encoding="utf-8",
    )


def restore(root, path: Path) -> bool:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        left = int(data["left"])
        top = int(data["top"])
        right = int(data["right"])
        bottom = int(data["bottom"])
        show_cmd = int(data.get("showCmd", SW_SHOWNORMAL))
        flags = int(data.get("flags", 0))
    except (OSError, ValueError, TypeError, KeyError):
        return False
    if not _visible(left, top, right, bottom):
        return False
    if show_cmd == SW_SHOWMINIMIZED:
        show_cmd = SW_SHOWNORMAL
    hwnd = native_window_handle(root)
    placement = WINDOWPLACEMENT()
    placement.length = ctypes.sizeof(WINDOWPLACEMENT)
    user32.GetWindowPlacement(hwnd, ctypes.byref(placement))
    placement.flags = flags
    placement.showCmd = show_cmd
    placement.rcNormalPosition = RECT(left, top, right, bottom)
    return bool(user32.SetWindowPlacement(hwnd, ctypes.byref(placement)))

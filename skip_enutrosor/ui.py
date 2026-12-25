"""Scoped styles shared by the dungeon host and guest panels."""
import tkinter as tk
from tkinter import ttk

from dashboard import BACKGROUND, EDGE, GREEN, HOVER, SUBTITLE, SURFACE, TITLE

PANEL = "#171A20"


def page(host):
    style = ttk.Style(host)
    if style.theme_use() != "clam":
        style.theme_use("clam")
    style.configure("Skip.TEntry", fieldbackground=BACKGROUND, foreground=TITLE,
                    insertcolor=TITLE, bordercolor=EDGE, lightcolor=EDGE, darkcolor=EDGE,
                    padding=(8, 6))
    style.map("Skip.TEntry", fieldbackground=[("readonly", BACKGROUND)],
              foreground=[("readonly", TITLE)], bordercolor=[("focus", GREEN)])
    for name, bg, fg, hover in (
        ("Skip", SURFACE, TITLE, HOVER),
        ("Start.Skip", GREEN, "#141B12", "#D0EB98"),
        ("Stop.Skip", SURFACE, "#F1ACA4", "#442B30"),
    ):
        key = name + ".TButton"
        style.configure(key, background=bg, foreground=fg, font=("Segoe UI", 10, "bold"),
                        relief="flat", borderwidth=0, padding=(14, 8), anchor="center")
        style.map(key, background=[("disabled", SURFACE), ("active", hover)],
                  foreground=[("disabled", "#88909C"), ("active", fg)])
    style.configure("Skip.Treeview", background=BACKGROUND, fieldbackground=BACKGROUND,
                    foreground=TITLE, bordercolor=EDGE, lightcolor=EDGE, darkcolor=EDGE,
                    font=("Segoe UI", 10), rowheight=28)
    style.map("Skip.Treeview", background=[("selected", "#34432A")],
              foreground=[("selected", TITLE)])
    style.configure("Skip.Treeview.Heading", background=SURFACE, foreground=TITLE,
                    relief="flat", borderwidth=0, padding=6, font=("Segoe UI", 10, "bold"))
    style.map("Skip.Treeview.Heading", background=[("active", HOVER)])
    outer = tk.Frame(host, bg=BACKGROUND, padx=24, pady=12)
    outer.pack(fill="both", expand=True)
    return outer


def card(parent, title, *, expand=False):
    panel = tk.Frame(parent, bg=PANEL, highlightbackground=EDGE, highlightthickness=1)
    panel.pack(fill="both" if expand else "x", expand=expand, pady=(0, 10))
    tk.Label(panel, text=title, bg=PANEL, fg=GREEN, font=("Segoe UI", 12, "bold")).pack(
        anchor="w", padx=14, pady=(10, 4))
    body = tk.Frame(panel, bg=PANEL)
    body.pack(fill="both", expand=True, padx=14, pady=(0, 12))
    return body


def label(parent, **kwargs):
    return tk.Label(parent, bg=PANEL, fg=SUBTITLE, font=("Segoe UI", 10),
                    justify="left", anchor="w", **kwargs)

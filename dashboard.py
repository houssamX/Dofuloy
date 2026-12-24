"""The Dofuloy launcher and its shortcut cards."""

import tkinter as tk

BACKGROUND = "#101216"
SURFACE = "#20252C"
HOVER = "#2A3138"
PRESSED = "#181C22"
EDGE = "#343B44"
SHADOW = "#090B0D"
TITLE = "#F2F0EA"
SUBTITLE = "#ABB3BC"
GOLD = "#D6B36A"
GREEN = "#BBDD75"


def build_dashboard(parent, logo, shortcuts):
    """Create a header and six keyboard-accessible tool shortcuts."""
    page = tk.Frame(parent, bg=BACKGROUND)
    page.grid(row=0, column=0, sticky="nsew")

    landing = tk.Frame(page, bg=BACKGROUND)
    landing.pack(expand=True, pady=(0, 18))

    brand = tk.Frame(landing, bg=BACKGROUND)
    brand.pack(pady=(0, 25))
    tk.Label(brand, image=logo, bg=BACKGROUND, bd=0).pack(side="left", padx=(0, 17))
    tk.Label(brand, text="Dofuloy", font=("Segoe UI", 39, "bold"),
             fg=TITLE, bg=BACKGROUND, bd=0).pack(side="left")

    grid = tk.Frame(landing, bg=BACKGROUND)
    grid.pack()
    for column in range(3):
        grid.grid_columnconfigure(column, weight=1, uniform="shortcut-column")
    for row in range(2):
        grid.grid_rowconfigure(row, weight=1, uniform="shortcut-row")

    for index, (title, detail, symbol, action) in enumerate(shortcuts):
        row, column = divmod(index, 3)
        card = tk.Canvas(grid, width=264, height=216, bg=BACKGROUND,
                         borderwidth=0, highlightthickness=0,
                         cursor="hand2", takefocus=True)
        card.grid(row=row, column=column, sticky="nsew", padx=9, pady=9)
        style_shortcut(card, title, detail, symbol, GREEN if row == 0 else GOLD, action)
    return page


def style_shortcut(card, title, detail, symbol, accent, action):
    hovered = focused = pressed = False

    def redraw(_event=None):
        width, height = card.winfo_width(), card.winfo_height()
        card.delete("all")
        if width < 60 or height < 75:
            return
        edge = height - 10
        y = 5 if pressed else 2
        card.create_polygon(2, y + 10, 12, y, width - 16, y, width - 5, y + 11,
                            width - 5, edge, width - 16, height - 2, 2, height - 2,
                            fill=SHADOW)
        fill = PRESSED if pressed else HOVER if hovered or focused else SURFACE
        border = accent if focused or hovered else EDGE
        card.create_polygon(2, y + 10, 12, y, width - 16, y, width - 5, y + 11,
                            width - 5, edge - 2, width - 16, edge + 1, 2, edge + 1,
                            fill=fill, outline=border, width=1)
        card.create_line(12, y + 1, width - 17, y + 1, fill=border)
        card.create_rectangle(22, y + 20, 65, y + 62, fill=PRESSED, outline=EDGE)
        card.create_text(44, y + 42, text=symbol, fill=accent,
                         font=("Segoe UI Symbol", 16), anchor="center")
        card.create_text(width - 24, y + 40, text="↗", fill=accent if hovered else SUBTITLE,
                         font=("Segoe UI Symbol", 15), anchor="e")
        card.create_text(22, y + 77, text=title, fill=TITLE,
                         font=("Segoe UI", 16, "bold"), anchor="nw")
        card.create_text(22, y + 107, text=detail, fill=SUBTITLE, width=width - 46,
                         font=("Segoe UI", 10), anchor="nw")

    def hover(active):
        nonlocal hovered
        hovered = active
        redraw()

    def focus(active):
        nonlocal focused
        focused = active
        redraw()

    def press(_event):
        nonlocal pressed
        pressed = True
        card.focus_set()
        redraw()

    def release(event):
        nonlocal pressed
        was_pressed = pressed
        pressed = False
        redraw()
        if was_pressed and 0 <= event.x < card.winfo_width() and 0 <= event.y < card.winfo_height():
            action()

    card.bind("<Configure>", redraw)
    card.bind("<Enter>", lambda _event: hover(True))
    card.bind("<Leave>", lambda _event: hover(False))
    card.bind("<FocusIn>", lambda _event: focus(True))
    card.bind("<FocusOut>", lambda _event: focus(False))
    card.bind("<ButtonPress-1>", press)
    card.bind("<ButtonRelease-1>", release)
    card.bind("<Return>", lambda _event: action())
    card.bind("<space>", lambda _event: action())

"""Tkinter presentation only; game actions stay in app.py."""

import tkinter as tk
from tkinter import ttk, filedialog

# Charcoal surfaces with warm gold actions and highlights.
BLACK = "#101216"
BG = BLACK
PANEL = "#171A20"
FIELD = "#14171C"  # Inputs and the log.
SOFT = "#20242B"  # Secondary surface.
BORDER = "#383D46"
TEXT = "#F2F0EA"
MUTED = "#A5ABB4"
ON_RED = "#19170F"  # Text on top of gold.
RED = "#D6B36A"
GREEN = "#35c46a"  # Only for the "calibrated" check marks.
ALPHA = 0.88  # Window opacity: 1.0 is solid, lower shows more of what is behind.


def build_ui(app):
    """Scale the entire presentation together, including fonts and footer."""
    root = app.host
    window = app.root
    root.configure(bg=BG)
    style = ttk.Style(window)
    if style.theme_use() != "clam":
        style.theme_use("clam")
    style.configure("Hunt.TCombobox", fieldbackground=FIELD, background=SOFT,
                    foreground=TEXT, arrowcolor=RED, bordercolor=BORDER,
                    lightcolor=FIELD, darkcolor=FIELD)
    style.map("Hunt.TCombobox", fieldbackground=[("readonly", FIELD)],
              foreground=[("readonly", TEXT)],
              selectbackground=[("readonly", FIELD)],
              selectforeground=[("readonly", TEXT)])
    style.configure("Hunt.Vertical.TScrollbar", background=SOFT, troughcolor=FIELD,
                    bordercolor=BORDER, arrowcolor=RED)
    root.option_add("*TCombobox*Listbox.background", FIELD)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", RED)
    root.option_add("*TCombobox*Listbox.selectForeground", ON_RED)
    placements, fonts = [], []

    def put(widget, x, y, w, h, size=None, bold=False, family="Segoe UI"):
        placements.append((widget, x, y, w, h))
        if size:
            fonts.append((widget, family, size, "bold" if bold else "normal"))
        return widget

    def panel(x, y, w, h, color=PANEL, border=BORDER):
        return put(tk.Frame(root, bg=color, highlightthickness=1,
                            highlightbackground=border), x, y, w, h)

    def label(parent, text, x, y, w, h, size=13, color=TEXT, bold=False, **kw):
        return put(tk.Label(parent, text=text, bg=parent.cget("bg"), fg=color,
                            anchor="w", padx=0, pady=0, **kw), x, y, w, h, size, bold)

    def title(parent, text, w):
        """Section heading: a red tab, then the name."""
        put(tk.Frame(parent, bg=RED), 16, 13, 5, 22)
        return label(parent, text, 30, 10, w, 28, 18, TEXT, True)

    def entry(parent, var, x, y, w, h):
        return put(tk.Entry(parent, textvariable=var, bg=FIELD, fg=TEXT,
                            insertbackground=RED, relief="flat", bd=2,
                            highlightthickness=1, highlightbackground=BORDER,
                            highlightcolor=RED, selectbackground=RED,
                            selectforeground=ON_RED), x, y, w, h, 13)

    def button(parent, text, command, x, y, w, h, color=RED, filled=False, **kw):
        on = BLACK if color == TEXT else ON_RED  # Text colour on top of `color`.
        disabled = "#51452F" if filled else "#4A4D53"
        # An outline button is a black button inside a 2 px frame of its colour.
        holder = parent if filled else put(tk.Frame(parent, bg=color), x, y, w, h)
        widget = tk.Button(holder, text=text, command=command,
                           bg=color if filled else BLACK,
                           fg=on if filled else color,
                           activebackground=color, activeforeground=on,
                           disabledforeground=disabled,
                           relief="flat", bd=0, highlightthickness=0,
                           cursor="hand2", padx=0, pady=0, **kw)
        if filled:
            return put(widget, x, y, w, h, 13, True)
        holder.pack_propagate(False)
        widget.pack(fill="both", expand=True, padx=2, pady=2)
        fonts.append((widget, "Segoe UI", 13, "bold"))
        return widget

    header = put(tk.Frame(root, bg=BLACK), 0, 0, 1000, 56)
    put(tk.Frame(root, bg=RED), 0, 56, 1000, 4)
    label(header, "CHASSE", 20, 11, 250, 34, 24, TEXT, True)
    label(header, "© houssamX", 850, 16, 130, 24, 10, MUTED, True)

    calibration = panel(20, 70, 300, 246)
    title(calibration, "Calibration", 250)
    app.calibration_marks, app.calibration_coords, app.ui_calibrated = {}, {}, set()
    button(calibration, "Find single game window",
           lambda: find_single_game_window_from_ui(app), 12, 42, 276, 22)
    for i, (key, tag, text) in enumerate((("F8", "window", "Game window"),
            ("F9", "chat_tl", "Chat left"),
            ("F10", "chat_br", "Chat right"),
            ("F12", "validate", "Validate"))):
        row = put(tk.Frame(calibration, bg=SOFT, highlightthickness=1,
                           highlightbackground=BORDER), 12, 68 + 37*i, 276, 32)
        label(row, key, 8, 3, 31, 26, 13, RED, True)
        label(row, text, 42, 3, 76, 26, 9)
        app.calibration_coords[tag] = label(row, "", 120, 3, 115, 26, 9, MUTED)
        app.calibration_marks[tag] = label(row, "×", 244, 3, 24, 26, 18, RED)
    button(calibration, "Reset", lambda: reset_calibration_from_ui(app),
           12, 214, 276, 24)

    config = panel(335, 70, 330, 246)
    title(config, "Configuration", 280)
    for col, (name, var) in enumerate((("Start X (auto)", app.x), ("Start Y (auto)", app.y),
                                       ("Stages (auto)", app.total))):
        x = 14 + col * 99
        short_name = name.replace(" (auto)", "")
        label(config, short_name, x, 46, 90, 18, 9, MUTED)
        if name.startswith("Stages"):
            widget = ttk.Combobox(config, textvariable=var, values=("4", "5"),
                                  state="readonly", style="Hunt.TCombobox")
            put(widget, x, 66, 88, 28, 11)
        else:
            entry(config, var, x, 66, 88, 28)
    label(config, "X/Y auto · enter only if lookup fails", 14, 96, 300, 18, 9, MUTED)
    label(config, "Game connection", 14, 118, 295, 17, 10, MUTED)
    app.flowbox = put(ttk.Combobox(config, textvariable=app.flow, state="readonly",
                                   style="Hunt.TCombobox"), 14, 137, 302, 27, 11)
    label(config, "Tesseract", 14, 169, 295, 17, 10, MUTED)
    entry(config, app.tesseract, 14, 188, 250, 28)

    def browse_tesseract():
        selected = filedialog.askopenfilename(parent=window, title="Select Tesseract",
                    filetypes=[("Tesseract", "*.exe"), ("All files", "*")])
        if selected:
            app.tesseract.set(selected)
    button(config, "…", browse_tesseract, 272, 188, 42, 28, MUTED)

    # Keep manual controls available to the app without placing their parent.
    manual = tk.Frame(root, bg=SOFT)
    label(manual, "ⓘ", 14, 10, 26, 30, 22, RED)
    label(manual, "Phorreur · Auto", 46, 10, 230, 28, 17, RED, True)
    label(manual, "Use X/Y only if an unknown clue pauses AUTO.",
          14, 44, 272, 34, 10, MUTED, wraplength=270)
    app.phorror_x = tk.StringVar(master=window)
    app.phorror_y = tk.StringVar(master=window)
    for name, var, x in (("X", app.phorror_x, 14), ("Y", app.phorror_y, 155)):
        label(manual, name, x, 89, 18, 18, 10, MUTED, True)
        entry(manual, var, x + 24, 84, 108, 30)
    app.resume_button = button(manual, "Continue", app.resume_manual,
                                14, 139, 170, 38, RED, True, state="disabled")
    app.manual_badge = label(manual, "●  Idle", 196, 143, 90, 30, 10, MUTED, True)

    app.capture_button = button(root, "▰   Start capture", app.toggle_capture,
                                680, 90, 300, 48, RED)
    app.go_button = button(root, "▶   Go to start position", app.start,
                            680, 150, 300, 48, filled=True, state="disabled")
    button(root, "■   STOP", app.halt, 680, 210, 300, 48, RED)
    label(root, "Quick stop: Ctrl + Alt + S", 680, 264, 300, 22, 10, MUTED, True)

    log = panel(20, 326, 960, 270)
    title(log, "Activity log", 580)
    logbox = put(tk.Frame(log, bg=FIELD, highlightthickness=1,
                          highlightbackground=BORDER), 15, 38, 930, 216)
    app.text = tk.Text(logbox, wrap="word", state="disabled", bg=FIELD, fg=TEXT,
                       relief="flat", bd=0, padx=6, pady=3, selectbackground=RED,
                       selectforeground=ON_RED)
    fonts.append((app.text, "Consolas", 12, "normal"))
    scroll = ttk.Scrollbar(logbox, command=app.text.yview, style="Hunt.Vertical.TScrollbar")
    app.text.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    app.text.pack(side="left", fill="both", expand=True)
    app.readiness_text = tk.StringVar(master=window, value="Waiting for capture")
    app.last_readiness = None
    label(root, "", 20, 600, 960, 14, 9, MUTED, textvariable=app.status)
    label(root, "", 20, 616, 960, 16, 10, RED, True, textvariable=app.readiness_text)

    def resize(event=None):
        if event is not None and event.widget is not root:
            return
        w = root.winfo_width()
        h = root.winfo_height()
        if event is not None and getattr(event, "width", 0) >= 50:
            w, h = event.width, event.height
        if w < 50 or h < 50:
            return
        sx, sy = w / 1000, h / 640
        scale = min(sx, sy)
        for widget, x, y, ww, hh in placements:
            widget.place(x=round(x*sx), y=round(y*sy), width=round(ww*sx), height=round(hh*sy))
        for widget, family, size, weight in fonts:
            widget.configure(font=(family, -max(7, round(size*scale)), weight))
        style.configure("Hunt.TCombobox", padding=0, arrowsize=max(9, round(12*scale)))
    app.relayout = resize
    root.bind("<Configure>", resize, add="+")
    root.bind("<Map>", resize, add="+")
    resize()


def find_single_game_window_from_ui(app):
    if app.active():
        app.log("Stop AUTO before selecting a game window.")
        return
    app.ui_calibrated.clear()
    try:
        selected = app.find_single_game_window()
    except Exception as error:
        app.log(f"Window selection failed: {error}")
        refresh_ui(app)
        return
    if selected:
        app.ui_calibrated.add("window")
    refresh_ui(app)


def reset_calibration_from_ui(app):
    if app.active():
        app.log("Stop AUTO before resetting calibration.")
        return
    try:
        app.reset_calibration()
    except Exception as error:
        app.log(f"Calibration reset failed: {error}")
        refresh_ui(app)
        return
    app.ui_calibrated.clear()
    if app.hwnd:
        app.ui_calibrated.add("window")
    refresh_ui(app)


def calibrate_from_ui(app, tag):
    """Only a completed calibration earns a check; never change game state here."""
    if app.active():
        app.calibrate(tag)  # Preserve the existing 'Stop AUTO' message.
        return
    if tag == "window":
        app.ui_calibrated.clear()
    else:
        app.ui_calibrated.discard(tag)
    app.calibrate(tag)  # A rejected point raises and keeps its mark cleared.
    app.ui_calibrated.add(tag)
    # A new F9 mark can retire an F10 mark that is too close to it.
    app.ui_calibrated.intersection_update(set(app.points) | {"window"})


def refresh_ui(app):
    for tag, mark in app.calibration_marks.items():
        ok = bool(app.hwnd) if tag == "window" else tag in app.points
        mark.configure(text="✅" if ok else "❌", fg=GREEN if ok else RED)
        coordinate_label = app.calibration_coords.get(tag)
        point = app.points.get(tag)
        if coordinate_label is not None and point is not None and app.rect:
            x = app.rect[0] + point[0]
            y = app.rect[1] + point[1]
            coordinate_label.configure(text=f"({x}, {y})")
        elif coordinate_label is not None:
            coordinate_label.configure(text="")
    waiting = app.manual_waiting and not app.stop.is_set()
    app.manual_badge.configure(text="●  Waiting" if waiting else "●  Idle",
                               fg=RED if waiting else MUTED)

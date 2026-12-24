"""Tkinter presentation only; game actions stay in app.py."""

import tkinter as tk
from tkinter import ttk, filedialog

# Charcoal surfaces with the Dofuloy launcher accents.
BLACK = "#101216"
BG = BLACK
PANEL = "#1B2027"
FIELD = "#13171C"  # Inputs and the log.
SOFT = "#242B33"  # Secondary surface.
BORDER = "#343B44"
TEXT = "#F2F0EA"
MUTED = "#A5ABB4"
ON_RED = "#19170F"  # Text on top of gold.
RED = "#D6B36A"
GREEN = "#BBDD75"
INK = "#141B12"
DANGER = "#F1ACA4"
SHADOW = "#090B0D"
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
                    bordercolor=FIELD, lightcolor=SOFT, darkcolor=SOFT,
                    arrowcolor=MUTED, relief="flat", borderwidth=0)
    style.map("Hunt.Vertical.TScrollbar", background=[("active", BORDER)])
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
        put(tk.Frame(root, bg=SHADOW), x + 2, y + 4, w, h)
        return put(tk.Frame(root, bg=color, highlightthickness=1,
                            highlightbackground=border), x, y, w, h)

    def label(parent, text, x, y, w, h, size=13, color=TEXT, bold=False, **kw):
        return put(tk.Label(parent, text=text, bg=parent.cget("bg"), fg=color,
                            anchor="w", padx=0, pady=0, **kw), x, y, w, h, size, bold)

    def title(parent, text, w):
        put(tk.Frame(parent, bg=GREEN), 16, 16, 3, 15)
        return label(parent, text, 27, 10, w, 27, 16, TEXT, True)

    def entry(parent, var, x, y, w, h):
        return put(tk.Entry(parent, textvariable=var, bg=FIELD, fg=TEXT,
                            insertbackground=RED, relief="flat", bd=2,
                            highlightthickness=1, highlightbackground=BORDER,
                            highlightcolor=RED, selectbackground=RED,
                            selectforeground=ON_RED), x, y, w, h, 13)

    def button(parent, text, command, x, y, w, h, color=TEXT, filled=False, **kw):
        foreground = INK if filled else color
        background = color if filled else SOFT
        border = color if filled else BORDER
        holder = put(tk.Frame(parent, bg=SHADOW, highlightthickness=1,
                              highlightbackground=border), x, y, w, h)
        holder.pack_propagate(False)
        widget = tk.Button(holder, text=text, command=command,
                           bg=background, fg=foreground,
                           activebackground="#D0EB98" if filled else "#303943",
                           activeforeground=foreground,
                           disabledforeground="#45533A" if filled else MUTED,
                           relief="flat", bd=0, highlightthickness=1,
                           highlightbackground=background, highlightcolor=GREEN,
                           cursor="hand2", padx=4, pady=0, **kw)
        widget.pack(fill="both", expand=True, padx=1, pady=(1, 3))
        fonts.append((widget, "Segoe UI", 12, "bold"))
        return widget

    header = put(tk.Frame(root, bg=BLACK), 0, 0, 1000, 64)
    icon = put(tk.Frame(header, bg=SOFT, highlightthickness=1,
                        highlightbackground=BORDER), 20, 14, 38, 38)
    label(icon, "✦", 0, 0, 36, 36, 20, GREEN).configure(anchor="center")
    label(header, "Chasse", 71, 11, 260, 28, 24, TEXT, True)
    label(header, "Treasure Hunt", 72, 39, 250, 18, 10, MUTED)
    put(tk.Frame(root, bg=BORDER), 20, 65, 960, 1)

    calibration = panel(20, 79, 300, 238)
    title(calibration, "Calibration", 250)
    app.calibration_marks, app.calibration_coords, app.ui_calibrated = {}, {}, set()
    button(calibration, "Find single game window",
           lambda: find_single_game_window_from_ui(app), 13, 40, 274, 27)
    for i, (key, tag, text) in enumerate((("F8", "window", "Game window"),
            ("F9", "chat_tl", "Chat left"),
            ("F10", "chat_br", "Chat right"),
            ("F12", "validate", "Validate"))):
        row = put(tk.Frame(calibration, bg=SOFT, highlightthickness=1,
                           highlightbackground=BORDER), 13, 73 + 32*i, 274, 28)
        shortcut = put(tk.Frame(row, bg=FIELD), 6, 4, 34, 20)
        label(shortcut, key, 0, 0, 34, 20, 11, RED, True).configure(anchor="center")
        label(row, text, 49, 2, 85, 24, 11)
        app.calibration_coords[tag] = label(row, "", 135, 2, 107, 24, 10, MUTED)
        app.calibration_marks[tag] = label(row, "–", 244, 2, 23, 24, 13, MUTED)
    button(calibration, "Reset", lambda: reset_calibration_from_ui(app),
           13, 204, 274, 25, MUTED)

    config = panel(335, 79, 330, 238)
    title(config, "Configuration", 280)
    for col, (name, var) in enumerate((("Start X (auto)", app.x), ("Start Y (auto)", app.y),
                                       ("Stages (auto)", app.total))):
        x = 14 + col * 99
        short_name = name.replace(" (auto)", "")
        label(config, short_name, x, 46, 90, 18, 11, MUTED)
        if name.startswith("Stages"):
            widget = ttk.Combobox(config, textvariable=var, values=("4", "5"),
                                  state="readonly", style="Hunt.TCombobox")
            put(widget, x, 66, 88, 28, 11)
        else:
            entry(config, var, x, 66, 88, 28)
    label(config, "X/Y auto · enter only if lookup fails", 14, 96, 300, 18, 10, MUTED)
    label(config, "Game connection", 14, 118, 295, 17, 11, MUTED)
    app.flowbox = put(ttk.Combobox(config, textvariable=app.flow, state="readonly",
                                   style="Hunt.TCombobox"), 14, 137, 302, 27, 11)
    label(config, "Tesseract", 14, 169, 295, 17, 11, MUTED)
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

    actions = panel(680, 79, 300, 238)
    title(actions, "Run controls", 248)
    app.capture_button = button(actions, "▰   Start capture", app.toggle_capture,
                                15, 47, 270, 40)
    app.go_button = button(actions, "▶   Go to start position", app.start,
                           15, 96, 270, 42, GREEN, filled=True, state="disabled")
    button(actions, "■   STOP", app.halt, 15, 147, 270, 37, DANGER)
    label(actions, "Quick stop", 16, 198, 94, 23, 10, MUTED)
    key = put(tk.Frame(actions, bg=FIELD, highlightthickness=1,
                       highlightbackground=BORDER), 114, 198, 171, 24)
    label(key, "Ctrl + Alt + S", 0, 0, 169, 22, 10, TEXT, True).configure(anchor="center")

    log = panel(20, 331, 960, 258)
    title(log, "Activity log", 580)
    logbox = put(tk.Frame(log, bg=FIELD, highlightthickness=1,
                          highlightbackground=BORDER), 15, 42, 930, 204)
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
    status = panel(20, 596, 960, 36, color=FIELD)
    label(status, "●", 12, 2, 19, 16, 9, GREEN)
    label(status, "", 31, 2, 912, 16, 10, GREEN, True, textvariable=app.readiness_text)
    label(status, "", 31, 18, 912, 15, 9, MUTED, textvariable=app.status)

    def resize(event=None):
        if event is not None and event.widget is not root:
            return
        w = root.winfo_width()
        h = root.winfo_height()
        event_width = getattr(event, "width", None)
        event_height = getattr(event, "height", None)
        # Tk uses "??" for dimensions absent from events such as <Map>.
        if isinstance(event_width, int) and isinstance(event_height, int):
            w, h = event_width, event_height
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
        mark.configure(text="✓" if ok else "–", fg=GREEN if ok else MUTED)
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

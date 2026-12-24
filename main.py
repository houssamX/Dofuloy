import ctypes
import queue
import threading
import webbrowser
import sys
import traceback
from pathlib import Path
from tkinter import messagebox, ttk

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

import tkinter as tk
import updates
import window_placement

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

STATE_PATH = ROOT / "ui_state.json"

BLACK = "#101216"
PANEL = "#171A20"
SOFT = "#20242B"
BORDER = "#383D46"
TEXT = "#F2F0EA"
MUTED = "#A5ABB4"
RED = "#D6B36A"
ON_RED = "#19170F"


class Hub:
    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("Dofus Tools — © houssamX")
        self.root.minsize(1100, 680)
        self.root.configure(bg=BLACK)
        ttk.Style(self.root).theme_use("clam")
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.chasse = None
        self._loading_chasse = False
        self.auto_end_round = None
        self._loading_auto_end_round = False
        self.auto_end_round_guest = None
        self._loading_auto_end_round_guest = False
        self.auto_end_round_local = None
        self._loading_auto_end_round_local = False
        self.claim_all_zaaps = None
        self._loading_claim_all_zaaps = False
        self.skip_enutrosor = None
        self._loading_skip_enutrosor = False
        self.skip_enutrosor_guest = None
        self._loading_skip_enutrosor_guest = False
        self.page = "home"
        self._restoring = True
        self._save_job = None
        self._checking_updates = False
        self._build()
        self.show_home()
        self.root.geometry("1280x760")
        self.root.deiconify()
        self.root.update_idletasks()
        self._style_native_titlebar()
        window_placement.restore(self.root, STATE_PATH)
        self.root.after(50, self._finish_restore)
        self.root.bind("<Configure>", self._on_move, add="+")
        if "__compiled__" not in globals():
            self.root.after(700, self.check_for_updates)

    def check_for_updates(self, manual=False):
        if self._checking_updates:
            return
        self._checking_updates = True
        self.update_button.configure(text="Checking for updates…", state="disabled")
        result_queue = queue.Queue()

        def check():
            try:
                result_queue.put((updates.latest_update(), None))
            except updates.UpdateError as error:
                result_queue.put((None, str(error)))

        def show_result():
            try:
                release, error = result_queue.get_nowait()
            except queue.Empty:
                self.root.after(150, show_result)
                return
            self._checking_updates = False
            self.update_button.configure(text="Check for updates", state="normal")
            if release:
                tag, url = release
                self.update_button.configure(text=f"Download update · {tag}",
                                             command=lambda: webbrowser.open(url))
                if messagebox.askyesno("Update available", f"Dofus Tools {tag} is available.\nOpen the download page?",
                                       parent=self.root):
                    webbrowser.open(url)
            elif manual:
                messagebox.showinfo("Dofus Tools updates", error or "You have the latest build.",
                                    parent=self.root)
            elif error:
                self.update_button.configure(text="Updates · check setup")

        threading.Thread(target=check, daemon=True).start()

    def _style_native_titlebar(self):
        """Blend the Windows title bar into the app while keeping system controls."""
        try:
            hwnd = ctypes.c_void_p(self.root.winfo_id())
            dwm = ctypes.windll.dwmapi.DwmSetWindowAttribute
            dwm.argtypes = [
                ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint
            ]
            dwm.restype = ctypes.c_long

            def set_attribute(attribute, value):
                native_value = ctypes.c_int(value)
                return dwm(hwnd, attribute, ctypes.byref(native_value),
                           ctypes.sizeof(native_value)) == 0

            # Dark caption mode is exposed under attribute 20 on current Windows
            # releases and 19 on earlier Windows 11 builds.
            if not set_attribute(20, 1):
                set_attribute(19, 1)

            def colorref(hex_color):
                red, green, blue = (
                    int(hex_color[index:index + 2], 16) for index in (1, 3, 5)
                )
                return (blue << 16) | (green << 8) | red

            set_attribute(35, colorref(BLACK))  # DWMWA_CAPTION_COLOR
            set_attribute(34, colorref(BLACK))  # DWMWA_BORDER_COLOR
            set_attribute(36, colorref(TEXT))   # DWMWA_TEXT_COLOR
        except Exception:
            pass

    def _finish_restore(self):
        window_placement.restore(self.root, STATE_PATH)
        self._restoring = False

    def _on_move(self, event):
        if event.widget is not self.root or self._restoring:
            return
        if self._save_job is not None:
            self.root.after_cancel(self._save_job)
        self._save_job = self.root.after(400, self._save_window)

    def _save_window(self):
        self._save_job = None
        if self._restoring:
            return
        try:
            window_placement.save(self.root, STATE_PATH)
        except OSError:
            pass

    def _ensure_chasse(self):
        if self.chasse is not None or self._loading_chasse:
            return
        self._loading_chasse = True
        try:
            from chasse.app import App

            self.chasse = App(root=self.root, host=self.chasse_host, embedded=True)
        except Exception as error:
            message = tk.Label(
                self.chasse_host,
                text=f"Chasse failed to load:\n{error}",
                bg=BLACK,
                fg=RED,
                font=("Segoe UI", 12),
                justify="left",
                wraplength=700,
                anchor="nw",
            )
            message.place(x=24, y=24)
            traceback.print_exc()
        finally:
            self._loading_chasse = False

    def _ensure_auto_end_round(self):
        if self.auto_end_round is not None or self._loading_auto_end_round:
            return
        self._loading_auto_end_round = True
        try:
            from auto_end_round.controller import ControllerApp

            self.auto_end_round = ControllerApp(
                root=self.root, host=self.auto_end_round_controller_content, embedded=True
            )
        except Exception as error:
            message = tk.Label(
                self.auto_end_round_controller_content,
                text=f"Auto End Round failed to load:\n{error}",
                bg=BLACK,
                fg=RED,
                font=("Segoe UI", 12),
                justify="left",
                wraplength=700,
                anchor="nw",
            )
            message.place(x=24, y=24)
            traceback.print_exc()
        finally:
            self._loading_auto_end_round = False

    def _ensure_auto_end_round_guest(self):
        if self.auto_end_round_guest is not None or self._loading_auto_end_round_guest:
            return
        self._loading_auto_end_round_guest = True
        try:
            from auto_end_round.agent import AgentApp

            self.auto_end_round_guest = AgentApp(
                root=self.root, host=self.auto_end_round_guest_content, embedded=True
            )
        except Exception as error:
            tk.Label(self.auto_end_round_guest_content,
                     text=f"Auto End Round Guest failed to load:\n{error}",
                     bg=BLACK, fg=RED, font=("Segoe UI", 12),
                     justify="left", wraplength=700, anchor="nw").place(x=24, y=24)
            traceback.print_exc()
        finally:
            self._loading_auto_end_round_guest = False

    def _ensure_auto_end_round_local(self):
        if self.auto_end_round_local is not None or self._loading_auto_end_round_local:
            return
        self._loading_auto_end_round_local = True
        try:
            from auto_end_round.agent import AgentApp

            self.auto_end_round_local = AgentApp(
                root=self.root, host=self.auto_end_round_local_content,
                embedded=True, local_mode=True
            )
        except Exception as error:
            tk.Label(self.auto_end_round_local_content,
                     text=f"Auto End Round Local failed to load:\n{error}",
                     bg=BLACK, fg=RED, font=("Segoe UI", 12),
                     justify="left", wraplength=700, anchor="nw").place(x=24, y=24)
            traceback.print_exc()
        finally:
            self._loading_auto_end_round_local = False

    def _ensure_claim_all_zaaps(self):
        if self.claim_all_zaaps is not None or self._loading_claim_all_zaaps:
            return
        self._loading_claim_all_zaaps = True
        try:
            from claim_all_zaaps.app import ClaimAllZaapsApp

            self.claim_all_zaaps = ClaimAllZaapsApp(
                root=self.root, host=self.claim_all_zaaps_host
            )
        except Exception as error:
            tk.Label(self.claim_all_zaaps_host,
                     text=f"Claim All Zaaps failed to load:\n{error}",
                     bg=BLACK, fg=RED, font=("Segoe UI", 12),
                     justify="left", wraplength=700, anchor="nw").place(x=24, y=24)
            traceback.print_exc()
        finally:
            self._loading_claim_all_zaaps = False

    def _ensure_skip_enutrosor(self):
        if self.skip_enutrosor is not None or self._loading_skip_enutrosor:
            return
        self._loading_skip_enutrosor = True
        try:
            from skip_enutrosor.controller import ControllerApp

            self.skip_enutrosor = ControllerApp(
                root=self.root, host=self.skip_enutrosor_controller_content, embedded=True
            )
        except Exception as error:
            tk.Label(self.skip_enutrosor_controller_content,
                     text=f"Skip Enutrosor Host failed to load:\n{error}",
                     bg=BLACK, fg=RED, font=("Segoe UI", 12),
                     justify="left", wraplength=700, anchor="nw").place(x=24, y=24)
            traceback.print_exc()
        finally:
            self._loading_skip_enutrosor = False

    def _ensure_skip_enutrosor_guest(self):
        if self.skip_enutrosor_guest is not None or self._loading_skip_enutrosor_guest:
            return
        self._loading_skip_enutrosor_guest = True
        try:
            from skip_enutrosor.guest import GuestApp

            self.skip_enutrosor_guest = GuestApp(
                root=self.root, host=self.skip_enutrosor_guest_content, embedded=True
            )
        except Exception as error:
            tk.Label(self.skip_enutrosor_guest_content,
                     text=f"Skip Enutrosor Guest failed to load:\n{error}",
                     bg=BLACK, fg=RED, font=("Segoe UI", 12),
                     justify="left", wraplength=700, anchor="nw").place(x=24, y=24)
            traceback.print_exc()
        finally:
            self._loading_skip_enutrosor_guest = False

    def _build(self):
        self.sidebar = tk.Frame(self.root, bg=PANEL, width=220, highlightthickness=1, highlightbackground=BORDER)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        brand = tk.Frame(self.sidebar, bg=PANEL)
        brand.pack(fill="x", padx=16, pady=(22, 8))
        tk.Label(brand, text="DOFUS", bg=PANEL, fg=TEXT, font=("Segoe UI", 20, "bold"), anchor="w").pack(fill="x")
        tk.Label(brand, text="Your scripts in one place", bg=PANEL, fg=MUTED, font=("Segoe UI", 10), anchor="w").pack(fill="x")
        tk.Frame(self.sidebar, bg=RED, height=3).pack(fill="x", padx=16, pady=(12, 18))

        self.nav_buttons = {}
        self._nav_button("home", "Home", self.show_home)
        self._nav_button("chasse", "Chasse", self.show_chasse)
        self._nav_button("auto_end_round", "Auto End Round", self.show_auto_end_round)
        self._nav_button("claim_all_zaaps", "Claim All Zaaps", self.show_claim_all_zaaps)
        self._nav_button("skip_enutrosor", "Skip Enutrosor", self.show_skip_enutrosor)
        self._nav_button("soon_farm", "Farms — soon", None, enabled=False)
        self._nav_button("soon_fight", "Combat — soon", None, enabled=False)

        self.update_button = tk.Button(
            self.sidebar, text="Check for updates", command=lambda: self.check_for_updates(manual=True),
            bg=SOFT, fg=TEXT, activebackground=BORDER, activeforeground=TEXT,
            relief="flat", cursor="hand2", padx=8, pady=6,
        )
        if "__compiled__" not in globals():
            self.update_button.pack(fill="x", padx=16, pady=(8, 0))

        tk.Label(
            self.sidebar,
            text="© houssamX\nAdd more scripts later\nfrom this same menu",
            bg=PANEL,
            fg=MUTED,
            font=("Segoe UI", 9),
            justify="left",
            anchor="w",
        ).pack(side="bottom", fill="x", padx=16, pady=20)

        self.content = tk.Frame(self.root, bg=BLACK)
        self.content.pack(side="right", fill="both", expand=True)
        self.content.grid_rowconfigure(0, weight=1)
        self.content.grid_columnconfigure(0, weight=1)

        self.home = tk.Frame(self.content, bg=BLACK)
        self.chasse_host = tk.Frame(self.content, bg=BLACK)
        self.auto_end_round_host = tk.Frame(self.content, bg=BLACK)
        self.claim_all_zaaps_host = tk.Frame(self.content, bg=BLACK)
        self.skip_enutrosor_host = tk.Frame(self.content, bg=BLACK)
        self.home.grid(row=0, column=0, sticky="nsew")
        self.chasse_host.grid(row=0, column=0, sticky="nsew")
        self.auto_end_round_host.grid(row=0, column=0, sticky="nsew")
        self.claim_all_zaaps_host.grid(row=0, column=0, sticky="nsew")
        self.skip_enutrosor_host.grid(row=0, column=0, sticky="nsew")
        auto_header_space = tk.Frame(self.auto_end_round_host, bg=BLACK, height=68)
        auto_header_space.pack(fill="x")
        auto_header_space.pack_propagate(False)
        tk.Label(auto_header_space, text="AUTO END ROUND", bg=BLACK, fg=TEXT,
                 font=("Segoe UI", 21, "bold"), anchor="w").pack(
                     side="left", padx=26, pady=12)
        tk.Label(auto_header_space, text="© houssamX", bg=BLACK, fg=MUTED,
                 font=("Segoe UI", 10, "bold"), anchor="e").pack(
                     side="right", padx=26, pady=12)
        tk.Frame(self.auto_end_round_host, bg=RED, height=4).pack(fill="x")
        role_bar = tk.Frame(self.auto_end_round_host, bg=BLACK)
        role_bar.pack(fill="x", padx=26, pady=(10, 0))
        self.local_mode_button = tk.Button(
            role_bar, text="LOCAL", command=lambda: self.show_auto_end_round_mode("local"),
            bg=RED, fg=ON_RED, activebackground="#BD9950", relief="flat", bd=0,
            font=("Segoe UI", 10, "bold"), padx=22, pady=8, cursor="hand2")
        self.local_mode_button.pack(side="left")
        tk.Frame(role_bar, bg=BORDER, width=1, height=30).pack(
            side="left", padx=18, pady=2)
        self.host_mode_button = tk.Button(
            role_bar, text="HOST", command=lambda: self.show_auto_end_round_mode("host"),
            bg=SOFT, fg=TEXT, activebackground=RED, relief="flat", bd=0,
            font=("Segoe UI", 10, "bold"), padx=22, pady=8, cursor="hand2")
        self.host_mode_button.pack(side="left", padx=(0, 8))
        self.guest_mode_button = tk.Button(
            role_bar, text="GUEST", command=lambda: self.show_auto_end_round_mode("guest"),
            bg=SOFT, fg=TEXT, activebackground=RED, relief="flat", bd=0,
            font=("Segoe UI", 10, "bold"), padx=22, pady=8, cursor="hand2")
        self.guest_mode_button.pack(side="left")
        mode_content = tk.Frame(self.auto_end_round_host, bg=BLACK)
        mode_content.pack(fill="both", expand=True)
        self.auto_end_round_controller_content = tk.Frame(mode_content, bg=BLACK)
        self.auto_end_round_guest_content = tk.Frame(mode_content, bg=BLACK)
        self.auto_end_round_local_content = tk.Frame(mode_content, bg=BLACK)
        self.auto_end_round_controller_content.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.auto_end_round_guest_content.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.auto_end_round_local_content.place(relx=0, rely=0, relwidth=1, relheight=1)
        skip_header = tk.Frame(self.skip_enutrosor_host, bg=BLACK, height=68)
        skip_header.pack(fill="x")
        skip_header.pack_propagate(False)
        tk.Label(skip_header, text="SKIP ENUTROSOR", bg=BLACK, fg=TEXT,
                 font=("Segoe UI", 21, "bold"), anchor="w").pack(
                     side="left", padx=26, pady=12)
        tk.Label(skip_header, text="© houssamX", bg=BLACK, fg=MUTED,
                 font=("Segoe UI", 10, "bold"), anchor="e").pack(
                     side="right", padx=26, pady=12)
        tk.Frame(self.skip_enutrosor_host, bg=RED, height=4).pack(fill="x")
        skip_role_bar = tk.Frame(self.skip_enutrosor_host, bg=BLACK)
        skip_role_bar.pack(fill="x", padx=26, pady=(10, 0))
        self.skip_host_mode_button = tk.Button(
            skip_role_bar, text="HOST",
            command=lambda: self.show_skip_enutrosor_mode("host"),
            bg=RED, fg=ON_RED, activebackground="#BD9950", relief="flat", bd=0,
            font=("Segoe UI", 10, "bold"), padx=22, pady=8, cursor="hand2")
        self.skip_host_mode_button.pack(side="left", padx=(0, 8))
        self.skip_guest_mode_button = tk.Button(
            skip_role_bar, text="GUEST",
            command=lambda: self.show_skip_enutrosor_mode("guest"),
            bg=SOFT, fg=TEXT, activebackground=RED, relief="flat", bd=0,
            font=("Segoe UI", 10, "bold"), padx=22, pady=8, cursor="hand2")
        self.skip_guest_mode_button.pack(side="left")
        skip_mode_content = tk.Frame(self.skip_enutrosor_host, bg=BLACK)
        skip_mode_content.pack(fill="both", expand=True)
        self.skip_enutrosor_controller_content = tk.Frame(skip_mode_content, bg=BLACK)
        self.skip_enutrosor_guest_content = tk.Frame(skip_mode_content, bg=BLACK)
        self.skip_enutrosor_controller_content.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.skip_enutrosor_guest_content.place(relx=0, rely=0, relwidth=1, relheight=1)
        self._build_home()

    def _nav_button(self, key, text, command, enabled=True):
        btn = tk.Button(
            self.sidebar,
            text=text,
            command=command if enabled else (lambda: None),
            bg=SOFT if enabled else "#252930",
            fg=TEXT if enabled else "#747A83",
            activebackground=RED,
            activeforeground=ON_RED,
            disabledforeground="#747A83",
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=BORDER,
            font=("Segoe UI", 11, "bold"),
            anchor="w",
            padx=16,
            cursor="hand2" if enabled else "arrow",
            state="normal" if enabled else "disabled",
        )
        btn.pack(fill="x", padx=12, pady=4, ipady=10)
        self.nav_buttons[key] = btn

    def _highlight(self, key):
        for name, btn in self.nav_buttons.items():
            if str(btn["state"]) == "disabled":
                continue
            btn.configure(bg=RED if name == key else SOFT, fg=ON_RED if name == key else TEXT)

    def _build_home(self):
        inner = tk.Frame(self.home, bg=BLACK)
        inner.pack(fill="both", expand=True, padx=40, pady=36)
        tk.Label(inner, text="Welcome", bg=BLACK, fg=TEXT, font=("Segoe UI", 28, "bold"), anchor="w").pack(fill="x")
        tk.Label(
            inner,
            text="This is your personal hub. Pick a script from the menu on the left.",
            bg=BLACK,
            fg=MUTED,
            font=("Segoe UI", 12),
            anchor="w",
        ).pack(fill="x", pady=(6, 28))

        card = tk.Frame(inner, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        card.pack(fill="x", pady=8)
        tk.Label(card, text="Chasse", bg=PANEL, fg=RED, font=("Segoe UI", 16, "bold"), anchor="w").pack(fill="x", padx=18, pady=(16, 0))
        tk.Label(
            card,
            text="Treasure hunt automation: capture, travel, place flags, and VALIDER.",
            bg=PANEL,
            fg=MUTED,
            font=("Segoe UI", 11),
            anchor="w",
            wraplength=700,
            justify="left",
        ).pack(fill="x", padx=18, pady=(4, 12))
        tk.Button(
            card,
            text="Open Chasse",
            command=self.show_chasse,
            bg=RED,
            fg=ON_RED,
            activebackground="#BD9950",
            activeforeground=ON_RED,
            relief="flat",
            font=("Segoe UI", 11, "bold"),
            cursor="hand2",
            padx=18,
            pady=8,
        ).pack(anchor="w", padx=18, pady=(0, 18))

        skip_card = tk.Frame(inner, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        skip_card.pack(fill="x", pady=8)
        tk.Label(skip_card, text="Skip Enutrosor", bg=PANEL, fg=RED,
                 font=("Segoe UI", 16, "bold"), anchor="w").pack(
                     fill="x", padx=18, pady=(16, 0))
        tk.Label(
            skip_card,
            text="Host sends a click to every connected guest. Each guest moves like a person to a saved point.",
            bg=PANEL, fg=MUTED, font=("Segoe UI", 11), anchor="w",
            wraplength=700, justify="left",
        ).pack(fill="x", padx=18, pady=(4, 12))
        tk.Button(
            skip_card, text="Open Skip Enutrosor", command=self.show_skip_enutrosor,
            bg=RED, fg=ON_RED, activebackground="#BD9950", activeforeground=ON_RED,
            relief="flat", font=("Segoe UI", 11, "bold"), cursor="hand2",
            padx=18, pady=8,
        ).pack(anchor="w", padx=18, pady=(0, 18))

        soon = tk.Frame(inner, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        soon.pack(fill="x", pady=8)
        tk.Label(soon, text="Coming later", bg=PANEL, fg=TEXT, font=("Segoe UI", 16, "bold"), anchor="w").pack(fill="x", padx=18, pady=(16, 0))
        tk.Label(
            soon,
            text="When you add another script (farm, combat, or anything else), it will show up here as a new option.",
            bg=PANEL,
            fg=MUTED,
            font=("Segoe UI", 11),
            anchor="w",
            wraplength=700,
            justify="left",
        ).pack(fill="x", padx=18, pady=(4, 18))

        tips = tk.Frame(inner, bg=SOFT, highlightthickness=1, highlightbackground=RED)
        tips.pack(fill="x", pady=12)
        tk.Label(tips, text="How to run Chasse", bg=SOFT, fg=RED,
                 font=("Segoe UI", 13, "bold"), anchor="w").pack(
                     fill="x", padx=18, pady=(12, 4))
        tk.Label(
            tips,
            text="1. Open Dofus. Run start.bat as Administrator. Npcap and Tesseract are required.\n2. Open Chasse and click Start capture. With many game windows, point at yours, press F8, then click Start capture. Wait for Capture ON.\n3. Start a hunt in Dofus. The Game connection list appears after game data is detected. If the hunt was already active, reconnect your character while capture is ON. Wait for HUNT in the log.\n4. Set F9 and F10 at the two ends of chat. Set F12 over VALIDER. Select the Game connection, then click Go. Leave Start X/Y empty.\n5. Chasse finds clues, travels, places flags, and checks each action. Follow the prompt for special clues. Finish the last validation and fight yourself. Press Ctrl+Alt+S to stop.",
            bg=SOFT,
            fg=TEXT,
            font=("Segoe UI", 10),
            anchor="w",
            wraplength=700,
            justify="left",
        ).pack(fill="x", padx=18, pady=(0, 12))

    def show_home(self):
        self._stop_claim_all_zaaps()
        if self.chasse is not None:
            self.chasse.halt()
            self.chasse.unbind_keys()
        self.page = "home"
        self._highlight("home")
        self.home.lift()

    def show_chasse(self):
        self._stop_claim_all_zaaps()
        self.page = "chasse"
        self._highlight("chasse")
        self.chasse_host.lift()
        self.root.update_idletasks()
        self._ensure_chasse()
        if self.chasse is None:
            return
        relayout = getattr(self.chasse, "relayout", None)
        if relayout:
            relayout()
        self.chasse.bind_keys()
        self.chasse.start_loop()

    def show_auto_end_round(self):
        self._stop_claim_all_zaaps()
        self.page = "auto_end_round"
        self._highlight("auto_end_round")
        self.auto_end_round_host.lift()
        self.root.update_idletasks()
        self.show_auto_end_round_mode("local")

    def show_claim_all_zaaps(self):
        if self.chasse is not None:
            self.chasse.shutdown()
        self.page = "claim_all_zaaps"
        self._highlight("claim_all_zaaps")
        self.claim_all_zaaps_host.lift()
        self.root.update_idletasks()
        self._ensure_claim_all_zaaps()
        if self.claim_all_zaaps is not None:
            self.claim_all_zaaps.activate()

    def show_skip_enutrosor(self):
        self._stop_claim_all_zaaps()
        if self.chasse is not None:
            self.chasse.halt()
            self.chasse.unbind_keys()
        self.page = "skip_enutrosor"
        self._highlight("skip_enutrosor")
        self.skip_enutrosor_host.lift()
        self.root.update_idletasks()
        self.show_skip_enutrosor_mode("host")

    def show_skip_enutrosor_mode(self, mode):
        self.skip_host_mode_button.configure(
            bg=RED if mode == "host" else SOFT,
            fg=ON_RED if mode == "host" else TEXT)
        self.skip_guest_mode_button.configure(
            bg=RED if mode == "guest" else SOFT,
            fg=ON_RED if mode == "guest" else TEXT)
        if mode == "guest":
            self.skip_enutrosor_guest_content.lift()
            self._ensure_skip_enutrosor_guest()
        else:
            self.skip_enutrosor_controller_content.lift()
            self._ensure_skip_enutrosor()

    def _stop_claim_all_zaaps(self):
        if self.claim_all_zaaps is not None:
            self.claim_all_zaaps.stop_if_running()

    def show_auto_end_round_guest(self):
        self.show_auto_end_round_mode("guest")

    def show_auto_end_round_mode(self, mode):
        buttons = {"host": self.host_mode_button, "guest": self.guest_mode_button,
                   "local": self.local_mode_button}
        for name, button in buttons.items():
            button.configure(bg=RED if name == mode else SOFT,
                             fg=ON_RED if name == mode else TEXT)
        if mode == "guest":
            self.auto_end_round_guest_content.lift()
            self._ensure_auto_end_round_guest()
        elif mode == "local":
            self.auto_end_round_local_content.lift()
            self._ensure_auto_end_round_local()
        else:
            self.auto_end_round_controller_content.lift()
            self._ensure_auto_end_round()

    def close(self):
        self._save_window()
        self._restoring = True
        if self.chasse is not None:
            self.chasse.shutdown()
        if self.auto_end_round is not None:
            self.auto_end_round.shutdown()
        if self.auto_end_round_guest is not None:
            self.auto_end_round_guest.close()
        if self.auto_end_round_local is not None:
            self.auto_end_round_local.close()
        if self.claim_all_zaaps is not None:
            self.claim_all_zaaps.close()
        if self.skip_enutrosor is not None:
            self.skip_enutrosor.shutdown()
        if self.skip_enutrosor_guest is not None:
            self.skip_enutrosor_guest.close()
        try:
            import keyboard

            keyboard.unhook_all_hotkeys()
        except Exception:
            pass
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    Hub().run()

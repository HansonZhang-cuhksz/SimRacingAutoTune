"""Native desktop graphical user interface for SimRacingAutoTune.

Provides a desktop window with full feature parity with the web interface:
- Car & track selection from the game's catalog
- Profile inspection and editing with strict validation against the car's setup.ini
- One-click global optimization with live stint and lap progress notifications
- Real-time AI Mechanic Assistant powered by NVIDIA NIM (Gemma 4 31B)
"""

from __future__ import annotations

import contextlib
import json
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from typing import Any

from ..ac.cars import SetupParameter
from ..ac.catalog import Catalog
from ..ac.setups import read_setup
from ..agent.client import DEFAULT_MODEL
from ..paths import AcPaths, discover
from ..web import worker
from ..web.server import get_car_boundaries
from ..web.state import PageState, locked

# Modern dark theme palette (motorsport dark aesthetic)
BG_MAIN = "#0d1117"
BG_PANEL = "#161b22"
BG_CARD = "#21262d"
BG_INPUT = "#0d1117"
BORDER = "#30363d"
BORDER_LIGHT = "#3d444d"
TEXT_PRIMARY = "#f0f6fc"
TEXT_SECONDARY = "#8b949e"
TEXT_MUTED = "#6e7681"
ACCENT = "#388bfd"
ACCENT_ACTIVE = "#1f6feb"
SUCCESS = "#3fb950"
WARNING = "#d29922"
ERROR = "#f85149"
THOUGHT_BG = "#13233a"
THOUGHT_BORDER = "#1f6feb"


class ScrollableFrame(tk.Frame):
    """A scrollable frame with a vertical canvas and scrollbar."""

    def __init__(self, parent: tk.Widget, *args: Any, **kwargs: Any) -> None:
        super().__init__(parent, *args, **kwargs)
        self.canvas = tk.Canvas(self, borderwidth=0, highlightthickness=0, bg=BG_PANEL)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.interior = tk.Frame(self.canvas, bg=BG_PANEL)

        self.interior_id = self.canvas.create_window((0, 0), window=self.interior, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)

        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")

        self._last_width = 0
        self.interior.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", self._on_canvas_configure)

        self.bind("<Enter>", lambda e: self.canvas.bind_all("<MouseWheel>", self._on_mousewheel))
        self.bind("<Leave>", lambda e: self.canvas.unbind_all("<MouseWheel>"))

    def _on_canvas_configure(self, event: Any) -> None:
        if event.width > 1 and event.width != self._last_width:
            self._last_width = event.width
            self.canvas.itemconfig(self.interior_id, width=event.width)

    def _on_mousewheel(self, event: Any) -> None:
        if self.canvas.winfo_exists():
            self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")


class AcAutoTuneApp(tk.Tk):
    """The local desktop GUI application for SimRacingAutoTune."""

    def __init__(self, paths: AcPaths | None = None) -> None:
        super().__init__()
        self.title("SimRacingAutoTune — Race Engineer & Setup Optimizer")
        self.geometry("1340x860")
        self.minsize(1040, 680)
        self.configure(bg=BG_MAIN)

        self.paths = paths if paths is not None else discover()
        self.state = PageState()
        self.catalog = Catalog.load(self.paths.install_root)

        # Active selections & data
        self.current_car_id: str = ""
        self.current_track_id: str = ""
        self.current_profile_name: str = ""
        self.current_profile_folder: str = ""
        self.current_values: dict[str, float] = {}
        self.initial_values: dict[str, float] = {}
        self.param_entries: dict[str, tk.Entry] = {}
        self.param_vars: dict[str, tk.StringVar] = {}
        self.param_bounds: dict[str, SetupParameter] = {}

        # Tracking state
        self.chat_said_count: int = 0
        self.last_profile_poll: float = 0
        self.run_was_active: bool = False
        self._closing = False
        self._is_loading_profile: bool = False

        self._configure_styles()
        self._build_ui()
        self._populate_cars()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # Polling loop for state sync
        self._poll_id: str | None = self.after(100, self._poll_state)

    def _configure_styles(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")

        # Global base styling
        style.configure(".", background=BG_MAIN, foreground=TEXT_PRIMARY, font=("Segoe UI", 10))
        style.configure("TFrame", background=BG_MAIN)
        style.configure("Panel.TFrame", background=BG_PANEL)
        style.configure("Card.TFrame", background=BG_CARD, relief="flat")

        # Labels
        style.configure("TLabel", background=BG_MAIN, foreground=TEXT_PRIMARY)
        style.configure("Panel.TLabel", background=BG_PANEL, foreground=TEXT_PRIMARY)
        style.configure("Card.TLabel", background=BG_CARD, foreground=TEXT_PRIMARY)
        style.configure("Muted.TLabel", foreground=TEXT_SECONDARY, font=("Segoe UI", 9))
        style.configure("Header.TLabel", font=("Segoe UI", 13, "bold"), foreground=TEXT_PRIMARY)
        style.configure("Title.TLabel", font=("Segoe UI", 16, "bold"), foreground=TEXT_PRIMARY)
        style.configure("Status.TLabel", font=("Segoe UI", 10, "bold"), foreground=ACCENT)
        style.configure("Success.TLabel", foreground=SUCCESS, font=("Segoe UI", 10, "bold"))
        style.configure("Warning.TLabel", foreground=WARNING, font=("Segoe UI", 10, "bold"))
        style.configure("Error.TLabel", foreground=ERROR, font=("Segoe UI", 10, "bold"))

        # Buttons
        style.configure(
            "TButton",
            background=BG_CARD,
            foreground=TEXT_PRIMARY,
            bordercolor=BORDER,
            darkcolor=BG_CARD,
            lightcolor=BG_CARD,
            relief="flat",
            padding=(10, 5),
            font=("Segoe UI", 9, "bold"),
        )
        style.map(
            "TButton",
            background=[("active", BORDER_LIGHT), ("disabled", BG_MAIN)],
            foreground=[("disabled", TEXT_MUTED)],
        )

        style.configure(
            "Accent.TButton",
            background=ACCENT_ACTIVE,
            foreground="#ffffff",
            bordercolor=ACCENT,
            relief="flat",
            padding=(12, 6),
            font=("Segoe UI", 10, "bold"),
        )
        style.map(
            "Accent.TButton",
            background=[("active", ACCENT), ("disabled", BG_CARD)],
            foreground=[("disabled", TEXT_MUTED)],
        )

        style.configure(
            "Success.TButton",
            background="#238636",
            foreground="#ffffff",
            bordercolor="#2ea043",
            relief="flat",
            padding=(10, 5),
            font=("Segoe UI", 9, "bold"),
        )
        style.map("Success.TButton", background=[("active", "#2ea043")])

        # Comboboxes
        style.configure(
            "TCombobox",
            background=BG_CARD,
            fieldbackground=BG_INPUT,
            foreground=TEXT_PRIMARY,
            bordercolor=BORDER,
            darkcolor=BG_CARD,
            lightcolor=BG_CARD,
            arrowcolor=TEXT_PRIMARY,
            padding=4,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", BG_CARD)],
            selectbackground=[("readonly", BG_CARD)],
            selectforeground=[("readonly", TEXT_PRIMARY)],
        )

        # Notebook (tabs)
        style.configure(
            "TNotebook",
            background=BG_PANEL,
            bordercolor=BORDER,
            darkcolor=BG_PANEL,
            lightcolor=BG_PANEL,
            tabmargins=[2, 2, 2, 0],
        )
        style.configure(
            "TNotebook.Tab",
            background=BG_CARD,
            foreground=TEXT_SECONDARY,
            padding=(12, 5),
            font=("Segoe UI", 9, "bold"),
            bordercolor=BORDER,
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", BG_PANEL), ("active", BORDER_LIGHT)],
            foreground=[("selected", ACCENT), ("active", TEXT_PRIMARY)],
        )

        # Treeview (profiles)
        style.configure(
            "Treeview",
            background=BG_PANEL,
            fieldbackground=BG_PANEL,
            foreground=TEXT_PRIMARY,
            bordercolor=BORDER,
            font=("Segoe UI", 9),
            rowheight=24,
        )
        style.configure(
            "Treeview.Heading",
            background=BG_CARD,
            foreground=TEXT_SECONDARY,
            font=("Segoe UI", 9, "bold"),
            relief="flat",
        )
        style.map(
            "Treeview",
            background=[("selected", "#1f2937")],
            foreground=[("selected", ACCENT)],
        )

    def _build_ui(self) -> None:
        # Top Header Bar
        header = tk.Frame(self, bg=BG_PANEL, padx=16, pady=12, highlightthickness=1, highlightbackground=BORDER)
        header.pack(side="top", fill="x")

        # Title & Branding
        brand_frame = tk.Frame(header, bg=BG_PANEL)
        brand_frame.pack(side="left", padx=(0, 24))
        title = tk.Label(brand_frame, text="SimRacingAutoTune", font=("Segoe UI", 16, "bold"), bg=BG_PANEL, fg=TEXT_PRIMARY)
        title.pack(anchor="w")
        subtitle = tk.Label(brand_frame, text="Race Engineer & Staged Setup Optimizer", font=("Segoe UI", 8), bg=BG_PANEL, fg=TEXT_SECONDARY)
        subtitle.pack(anchor="w")

        # Selectors (Car & Track)
        selector_frame = tk.Frame(header, bg=BG_PANEL)
        selector_frame.pack(side="left", fill="x", expand=True)

        tk.Label(selector_frame, text="Car:", bg=BG_PANEL, fg=TEXT_SECONDARY, font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", padx=(0, 6))
        self.car_var = tk.StringVar()
        self.car_combo = ttk.Combobox(selector_frame, textvariable=self.car_var, state="readonly", width=34)
        self.car_combo.grid(row=0, column=1, padx=(0, 16), sticky="w")
        self.car_combo.bind("<<ComboboxSelected>>", self._on_car_selected)

        tk.Label(selector_frame, text="Track:", bg=BG_PANEL, fg=TEXT_SECONDARY, font=("Segoe UI", 9, "bold")).grid(row=0, column=2, sticky="w", padx=(0, 6))
        self.track_var = tk.StringVar()
        self.track_combo = ttk.Combobox(selector_frame, textvariable=self.track_var, state="readonly", width=30)
        self.track_combo.grid(row=0, column=3, padx=(0, 16), sticky="w")
        self.track_combo.bind("<<ComboboxSelected>>", self._on_track_selected)

        # Optimize & Stop Buttons
        self.btn_stop = ttk.Button(header, text="⏹ Stop searching", command=self._stop_optimize)
        self.btn_stop.pack(side="right", padx=(8, 0))
        self.btn_stop.config(state="disabled")

        self.btn_optimize = ttk.Button(header, text="⚡ Find optimal setup", style="Accent.TButton", command=self._start_optimize)
        self.btn_optimize.pack(side="right", padx=(12, 0))

        # Run & Status Notification Banner (collapsible/visible during run or when thought present)
        self.run_banner = tk.Frame(self, bg=THOUGHT_BG, padx=16, pady=10, highlightthickness=1, highlightbackground=THOUGHT_BORDER)
        self.run_banner.pack(side="top", fill="x", padx=16, pady=(10, 0))

        banner_top = tk.Frame(self.run_banner, bg=THOUGHT_BG)
        banner_top.pack(fill="x")

        self.lbl_run_stage = tk.Label(banner_top, text="Optimizer: Idle", font=("Segoe UI", 10, "bold"), bg=THOUGHT_BG, fg=ACCENT)
        self.lbl_run_stage.pack(side="left")

        self.lbl_run_count = tk.Label(banner_top, text="", font=("Segoe UI", 9), bg=THOUGHT_BG, fg=TEXT_SECONDARY)
        self.lbl_run_count.pack(side="left", padx=8)

        self.lbl_run_result = tk.Label(banner_top, text="", font=("Segoe UI", 9, "bold"), bg=THOUGHT_BG, fg=SUCCESS)
        self.lbl_run_result.pack(side="right")

        self.lbl_run_thought = tk.Label(
            self.run_banner,
            text="",
            font=("Segoe UI", 9, "italic"),
            bg=THOUGHT_BG,
            fg="#cfe2f7",
            justify="left",
            anchor="w",
            wraplength=1240,
        )
        self.lbl_run_thought.pack(fill="x", pady=(6, 0))

        # Main Split Body (Left: Profiles & Inspector, Right: AI Mechanic Sidebar)
        body = tk.PanedWindow(self, orient="horizontal", bg=BORDER, sashwidth=4, sashrelief="flat")
        body.pack(fill="both", expand=True, padx=16, pady=12)

        # Left Pane: Profiles & Parameter Inspector
        left_pane = tk.Frame(body, bg=BG_MAIN)
        body.add(left_pane, minsize=540, stretch="always")

        # Profiles Section (Top of Left Pane)
        profiles_frame = tk.Frame(left_pane, bg=BG_PANEL, padx=12, pady=10, highlightthickness=1, highlightbackground=BORDER)
        profiles_frame.pack(side="top", fill="x", pady=(0, 10))

        prof_head = tk.Frame(profiles_frame, bg=BG_PANEL)
        prof_head.pack(fill="x", pady=(0, 6))
        tk.Label(prof_head, text="Setup Profiles", font=("Segoe UI", 11, "bold"), bg=BG_PANEL, fg=TEXT_PRIMARY).pack(side="left")

        self.lbl_unsaved = tk.Label(prof_head, text="", font=("Segoe UI", 9, "bold"), bg=BG_PANEL, fg=WARNING)
        self.lbl_unsaved.pack(side="left", padx=10)

        # Profile Actions Toolbar
        btn_box = tk.Frame(prof_head, bg=BG_PANEL)
        btn_box.pack(side="right")
        self.btn_add_setup = ttk.Button(btn_box, text="➕ Add Setup", command=self._add_setup_dialog)
        self.btn_add_setup.pack(side="left", padx=2)
        self.btn_delete_setup = ttk.Button(btn_box, text="🗑️ Delete", command=self._delete_setup_dialog)
        self.btn_delete_setup.pack(side="left", padx=2)
        ttk.Button(btn_box, text="Save As...", command=self._save_profile_dialog).pack(side="left", padx=2)
        ttk.Button(btn_box, text="Refresh", command=self._refresh_profiles).pack(side="left", padx=2)
        self.btn_apply = ttk.Button(btn_box, text="✓ Apply to Game (last.ini)", style="Success.TButton", command=self._apply_to_game)
        self.btn_apply.pack(side="left", padx=4)

        # Profile Treeview
        tree_container = tk.Frame(profiles_frame, bg=BG_PANEL)
        tree_container.pack(fill="x")

        self.tree_profiles = ttk.Treeview(tree_container, columns=("status", "folder"), selectmode="browse", height=4)
        self.tree_profiles.heading("#0", text="Profile Name", anchor="w")
        self.tree_profiles.heading("status", text="Badge", anchor="w")
        self.tree_profiles.heading("folder", text="Scope", anchor="w")
        self.tree_profiles.column("#0", width=260)
        self.tree_profiles.column("status", width=110)
        self.tree_profiles.column("folder", width=120)
        self.tree_profiles.pack(side="left", fill="x", expand=True)
        self.tree_profiles.bind("<<TreeviewSelect>>", self._on_profile_selected)
        self.tree_profiles.bind("<Button-3>", self._on_profile_context_menu)
        self.tree_profiles.bind("<Delete>", lambda e: self._delete_setup_dialog())

        # Profile context menu
        self.menu_profile = tk.Menu(self, tearoff=0)
        self.menu_profile.add_command(label="➕ Add New Setup...", command=self._add_setup_dialog)
        self.menu_profile.add_command(label="🗑️ Delete Selected Setup", command=self._delete_setup_dialog)
        self.menu_profile.add_separator()
        self.menu_profile.add_command(label="💾 Save As...", command=self._save_profile_dialog)
        self.menu_profile.add_command(label="✓ Apply to Game (last.ini)", command=self._apply_to_game)
        self.menu_profile.add_separator()
        self.menu_profile.add_command(label="🔄 Refresh Profiles", command=self._refresh_profiles)

        tree_scroll = ttk.Scrollbar(tree_container, orient="vertical", command=self.tree_profiles.yview)
        self.tree_profiles.configure(yscrollcommand=tree_scroll.set)
        tree_scroll.pack(side="right", fill="y")

        # Parameter Inspector Notebook (Bottom of Left Pane)
        inspector_frame = tk.Frame(left_pane, bg=BG_PANEL, padx=8, pady=8, highlightthickness=1, highlightbackground=BORDER)
        inspector_frame.pack(side="top", fill="both", expand=True)

        tk.Label(inspector_frame, text="Setup Parameters & Legal Boundaries", font=("Segoe UI", 11, "bold"), bg=BG_PANEL, fg=TEXT_PRIMARY).pack(anchor="w", padx=4, pady=(0, 6))

        self.notebook = ttk.Notebook(inspector_frame)
        self.notebook.pack(fill="both", expand=True)

        self.tab_frames: dict[str, ScrollableFrame] = {}
        for tab_name in ("TYRES", "SUSPENSIONS", "ALIGNMENT", "DAMPERS", "ELECTRONICS", "AERO", "GEARS", "OTHER"):
            frame = ScrollableFrame(self.notebook)
            self.notebook.add(frame, text=tab_name)
            self.tab_frames[tab_name] = frame

        # Right Pane: Mechanic Assistant (AI Sidebar)
        right_pane = tk.Frame(body, bg=BG_PANEL, padx=12, pady=10, highlightthickness=1, highlightbackground=BORDER)
        body.add(right_pane, minsize=420, stretch="never")

        # Assistant Header
        chat_head = tk.Frame(right_pane, bg=BG_PANEL)
        chat_head.pack(fill="x", pady=(0, 8))

        tk.Label(chat_head, text="Mechanic Assistant", font=("Segoe UI", 11, "bold"), bg=BG_PANEL, fg=TEXT_PRIMARY).pack(side="left")
        ttk.Button(chat_head, text="Reset Session", command=self._reset_chat).pack(side="right")

        # Model Info Badge
        model_frame = tk.Frame(right_pane, bg=BG_CARD, padx=8, pady=4, highlightthickness=1, highlightbackground=BORDER)
        model_frame.pack(fill="x", pady=(0, 8))
        self.lbl_model = tk.Label(
            model_frame,
            text=f"Backend: {DEFAULT_MODEL} (NVIDIA NIM)",
            font=("Segoe UI", 8),
            bg=BG_CARD,
            fg=TEXT_SECONDARY,
        )
        self.lbl_model.pack(side="left")

        # Chat Log
        log_frame = tk.Frame(right_pane, bg=BG_PANEL)
        log_frame.pack(fill="both", expand=True)

        self.chat_log = tk.Text(
            log_frame,
            bg=BG_MAIN,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            font=("Segoe UI", 9),
            padx=10,
            pady=10,
            wrap="word",
            state="disabled",
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        self.chat_log.pack(side="left", fill="both", expand=True)

        chat_scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.chat_log.yview)
        self.chat_log.configure(yscrollcommand=chat_scroll.set)
        chat_scroll.pack(side="right", fill="y")

        # Tags for chat styling
        self.chat_log.tag_configure("user_msg", foreground="#79c0ff", font=("Segoe UI", 9, "bold"))
        self.chat_log.tag_configure("mechanic_msg", foreground="#e6edf3")
        self.chat_log.tag_configure("system_msg", foreground=SUCCESS, font=("Segoe UI", 9, "italic"))
        self.chat_log.tag_configure("tool_msg", foreground=WARNING, font=("Consolas", 8, "italic"))
        self.chat_log.tag_configure("header", foreground=ACCENT, font=("Segoe UI", 10, "bold"))

        # Thinking indicator label
        self.lbl_thinking = tk.Label(right_pane, text="", font=("Segoe UI", 8, "italic"), bg=BG_PANEL, fg=ACCENT)
        self.lbl_thinking.pack(anchor="w", pady=(4, 0))

        # Chat Input Box & Send Button
        input_frame = tk.Frame(right_pane, bg=BG_PANEL, pady=6)
        input_frame.pack(fill="x", side="bottom")

        self.chat_entry = tk.Entry(
            input_frame,
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            font=("Segoe UI", 10),
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        self.chat_entry.pack(side="left", fill="x", expand=True, padx=(0, 6), ipady=4)
        self.chat_entry.bind("<Return>", lambda e: self._send_chat())

        self.btn_send = ttk.Button(input_frame, text="Send", command=self._send_chat)
        self.btn_send.pack(side="right")

    # -------------------------------------------------------------------------
    # Catalog, Car, and Track Selection
    # -------------------------------------------------------------------------

    def _populate_cars(self) -> None:
        cars = self.catalog.cars
        car_labels = [f"{c.name} ({c.id})" if c.name else c.id for c in cars]
        self.car_combo["values"] = car_labels
        if car_labels:
            # Prefer bmw_z4_gt3 or ferrari_458 if available, else first
            fav_idx = 0
            for idx, c in enumerate(cars):
                if c.id in ("bmw_z4_gt3", "ferrari_458"):
                    fav_idx = idx
                    break
            self.car_combo.current(fav_idx)
            self._on_car_selected()

    def _on_car_selected(self, event: Any = None) -> None:
        idx = self.car_combo.current()
        if idx < 0:
            return
        car = self.catalog.cars[idx]
        self.current_car_id = car.id

        # Update Tracks for this selection
        tracks = self.catalog.tracks
        track_labels = [f"{t.name} ({t.id})" if t.name else t.id for t in tracks]
        self.track_combo["values"] = track_labels
        if track_labels:
            fav_track_idx = 0
            for t_idx, t in enumerate(tracks):
                if "vallelunga" in t.id or "magione" in t.id or "laguna" in t.id:
                    fav_track_idx = t_idx
                    break
            self.track_combo.current(fav_track_idx)
            self._on_track_selected()

    def _on_track_selected(self, event: Any = None) -> None:
        idx = self.track_combo.current()
        if idx < 0:
            return
        track = self.catalog.tracks[idx]
        self.current_track_id = track.id

        # Preload boundaries & load parameters
        self.param_bounds = get_car_boundaries(self.paths.install_root, self.current_car_id)
        self._refresh_profiles()
        self._load_chat_history()

    # -------------------------------------------------------------------------
    # Profiles & Parameter Inspector
    # -------------------------------------------------------------------------

    def _refresh_profiles(self, select_name: str = "", select_folder: str = "") -> None:
        self.tree_profiles.delete(*self.tree_profiles.get_children())
        car = self.current_car_id
        track = self.current_track_id
        if not car or not track:
            return

        setups_root = self.paths.setups_root / car
        track_dir = setups_root / track
        generic_dir = setups_root / "generic"

        profiles: list[tuple[str, str, str]] = []  # (name, badge, folder)

        # 1. last.ini (active)
        last_file = track_dir / "last.ini"
        if last_file.is_file():
            profiles.append(("last.ini", "[ACTIVE]", track))

        # 2. autotune-result.ini (optimal)
        opt_file = track_dir / "autotune-result.ini"
        if opt_file.is_file():
            profiles.append(("autotune-result.ini", "[OPTIMAL]", track))

        # 3. other track files
        if track_dir.is_dir():
            for p in sorted(track_dir.glob("*.ini")):
                if p.name not in ("last.ini", "autotune-result.ini"):
                    profiles.append((p.name, "", track))

        # 4. generic folder
        if generic_dir.is_dir():
            for p in sorted(generic_dir.glob("*.ini")):
                profiles.append((p.name, "", "generic"))

        target_item_id = None
        for name, badge, folder in profiles:
            item_id = self.tree_profiles.insert("", "end", text=name, values=(badge, folder))
            if select_name and name == select_name and (not select_folder or folder == select_folder):
                target_item_id = item_id

        if not profiles:
            return

        children = self.tree_profiles.get_children()
        if target_item_id:
            self.tree_profiles.selection_set(target_item_id)
            self.tree_profiles.see(target_item_id)
            self._load_profile(select_name, select_folder or track)
        elif children:
            self.tree_profiles.selection_set(children[0])
            name, _, folder = profiles[0]
            self._load_profile(name, folder)

    def _select_profile_in_tree(self, name: str, folder: str = "") -> bool:
        clean_name = name if name.endswith(".ini") else f"{name}.ini"
        for item_id in self.tree_profiles.get_children():
            item_text = self.tree_profiles.item(item_id, "text")
            vals = self.tree_profiles.item(item_id, "values") or ()
            item_folder = vals[1] if len(vals) > 1 else ""
            if item_text == clean_name and (not folder or item_folder == folder):
                self.tree_profiles.selection_set(item_id)
                self.tree_profiles.see(item_id)
                self._load_profile(clean_name, item_folder)
                return True
        return False

    def _on_profile_context_menu(self, event: Any) -> None:
        row_id = self.tree_profiles.identify_row(event.y)
        if row_id:
            self.tree_profiles.selection_set(row_id)
            self._on_profile_selected()
        try:
            self.menu_profile.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu_profile.grab_release()

    def _on_profile_selected(self, event: Any = None) -> None:
        if self._is_loading_profile:
            return
        selected = self.tree_profiles.selection()
        if not selected:
            return
        item = self.tree_profiles.item(selected[0])
        name = item["text"]
        vals = item.get("values", ())
        folder = vals[1] if len(vals) > 1 and vals[1] else self.current_track_id
        self._load_profile(name, folder)

    def _load_profile(self, name: str, folder: str) -> None:
        if self._is_loading_profile:
            return
        self._is_loading_profile = True
        try:
            self.current_profile_name = name
            self.current_profile_folder = folder
            file_path = self.paths.setups_root / self.current_car_id / folder / name
            if not file_path.is_file():
                return

            setup = read_setup(file_path)
            self.current_values = dict(setup.values) if setup.values else {}
            self.initial_values = dict(self.current_values)
            self.lbl_unsaved.config(text="")
            self._render_parameters()
        except Exception as error:
            print(f"Error reading profile: {error}", flush=True)
            import traceback
            traceback.print_exc()
        finally:
            self._is_loading_profile = False

    def _render_parameters(self) -> None:
        self._is_rendering_params = True
        try:
            # Clear existing entries
            for frame in self.tab_frames.values():
                for widget in frame.interior.winfo_children():
                    widget.destroy()

            self.param_entries.clear()
            self.param_vars.clear()

            # Group parameters by tab
            params_by_tab: dict[str, list[SetupParameter]] = {tab: [] for tab in self.tab_frames}

            for param in self.param_bounds.values():
                tab_name = (param.tab or "OTHER").upper()
                if tab_name not in params_by_tab:
                    tab_name = "OTHER"
                params_by_tab[tab_name].append(param)

            for tab_name, params in params_by_tab.items():
                parent = self.tab_frames[tab_name].interior
                if not params:
                    lbl = tk.Label(parent, text=f"No {tab_name.lower()} adjustments declared for this car.", font=("Segoe UI", 9, "italic"), bg=BG_PANEL, fg=TEXT_MUTED)
                    lbl.pack(pady=20)
                    continue

                # Header row
                head_row = tk.Frame(parent, bg=BG_CARD, padx=6, pady=4)
                head_row.pack(fill="x", pady=(2, 4))
                tk.Label(head_row, text="Parameter", font=("Segoe UI", 9, "bold"), bg=BG_CARD, fg=TEXT_SECONDARY, width=28, anchor="w").pack(side="left")
                tk.Label(head_row, text="Current Value", font=("Segoe UI", 9, "bold"), bg=BG_CARD, fg=TEXT_SECONDARY, width=14, anchor="w").pack(side="left")
                tk.Label(head_row, text="Legal Range", font=("Segoe UI", 9, "bold"), bg=BG_CARD, fg=TEXT_SECONDARY, width=18, anchor="w").pack(side="left")
                tk.Label(head_row, text="Unit / Type", font=("Segoe UI", 9, "bold"), bg=BG_CARD, fg=TEXT_SECONDARY, width=14, anchor="w").pack(side="left")

                for param in sorted(params, key=lambda p: p.key):
                    row = tk.Frame(parent, bg=BG_PANEL, padx=6, pady=3)
                    row.pack(fill="x")

                    # Label
                    disp_name = f"{param.name} ({param.key})" if param.name and param.name != param.key else param.key
                    tk.Label(row, text=disp_name, font=("Segoe UI", 9), bg=BG_PANEL, fg=TEXT_PRIMARY, width=28, anchor="w").pack(side="left")

                    # Entry value
                    cur_val = self.current_values.get(param.key)
                    val_str = f"{cur_val:g}" if cur_val is not None else ""
                    var = tk.StringVar(value=val_str)
                    self.param_vars[param.key] = var

                    entry = tk.Entry(
                        row,
                        textvariable=var,
                        width=12,
                        font=("Consolas", 9),
                        bg=BG_INPUT,
                        fg=TEXT_PRIMARY,
                        insertbackground=TEXT_PRIMARY,
                        relief="flat",
                        highlightthickness=1,
                        highlightbackground=BORDER,
                    )
                    entry.pack(side="left", padx=(0, 16))
                    self.param_entries[param.key] = entry

                    var.trace_add("write", lambda *a, k=param.key: self._on_param_modified(k))

                    # Range text
                    if param.stores_click_index:
                        range_txt = f"0 .. {param.click_count - 1} clicks"
                    else:
                        range_txt = f"{param.minimum:g} .. {param.maximum:g}"
                    tk.Label(row, text=range_txt, font=("Segoe UI", 9), bg=BG_PANEL, fg=TEXT_SECONDARY, width=18, anchor="w").pack(side="left")

                    # Unit text
                    unit_txt = param.help_key or ("clicks" if param.stores_click_index else "")
                    tk.Label(row, text=unit_txt, font=("Segoe UI", 9), bg=BG_PANEL, fg=TEXT_MUTED, width=14, anchor="w").pack(side="left")
        finally:
            self._is_rendering_params = False

    def _on_param_modified(self, key: str) -> None:
        if getattr(self, "_is_rendering_params", False):
            return
        param = self.param_bounds.get(key)
        if not param:
            return
        val_str = self.param_vars[key].get().strip()
        entry = self.param_entries.get(key)

        is_valid = False
        try:
            val = float(val_str)
            self.current_values[key] = val
            if param.stores_click_index:
                if val.is_integer() and param.is_legal(val):
                    is_valid = True
            else:
                if param.is_legal(val):
                    is_valid = True
        except ValueError:
            pass

        if entry:
            if is_valid:
                entry.config(highlightbackground=BORDER, fg=TEXT_PRIMARY)
            else:
                entry.config(highlightbackground=ERROR, fg=ERROR)

        # Check if unsaved
        changed = any(self.current_values.get(k) != self.initial_values.get(k) for k in self.param_bounds)
        if changed:
            self.lbl_unsaved.config(text="* Unsaved Changes")
        else:
            self.lbl_unsaved.config(text="")

    def _validate_all_values(self) -> tuple[bool, str]:
        for key, val in self.current_values.items():
            param = self.param_bounds.get(key)
            if not param:
                continue
            if self.initial_values.get(key) == val:
                continue
            if not param.is_legal(val):
                if param.stores_click_index:
                    return False, f"'{key}' must be integer clicks between 0 and {param.click_count - 1} (got {val})"
                else:
                    return False, f"'{key}' must be between {param.minimum:g} and {param.maximum:g} (got {val})"
        return True, ""

    def _add_setup_dialog(self) -> None:
        dlg = tk.Toplevel(self)
        dlg.title("Add New Setup Profile")
        dlg.transient(self)
        dlg.grab_set()
        dlg.resizable(False, False)
        dlg.configure(bg=BG_PANEL)

        x = self.winfo_x() + (self.winfo_width() // 2) - 230
        y = self.winfo_y() + (self.winfo_height() // 2) - 190
        dlg.geometry(f"460x390+{max(0, x)}+{max(0, y)}")

        pad = 16
        main_frame = tk.Frame(dlg, bg=BG_PANEL, padx=pad, pady=pad)
        main_frame.pack(fill="both", expand=True)

        tk.Label(
            main_frame,
            text="Add New Setup Profile",
            font=("Segoe UI", 12, "bold"),
            bg=BG_PANEL,
            fg=TEXT_PRIMARY,
        ).pack(anchor="w", pady=(0, 12))

        # Setup Name
        tk.Label(
            main_frame,
            text="Setup Profile Name:",
            font=("Segoe UI", 9, "bold"),
            bg=BG_PANEL,
            fg=TEXT_SECONDARY,
        ).pack(anchor="w", pady=(4, 2))

        name_var = tk.StringVar(value="my-tune")
        entry_name = tk.Entry(
            main_frame,
            textvariable=name_var,
            font=("Segoe UI", 10),
            bg=BG_INPUT,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        entry_name.pack(fill="x", pady=(0, 10), ipady=3)
        entry_name.focus_set()
        entry_name.select_range(0, tk.END)

        # Scope (Folder)
        tk.Label(
            main_frame,
            text="Target Folder / Scope:",
            font=("Segoe UI", 9, "bold"),
            bg=BG_PANEL,
            fg=TEXT_SECONDARY,
        ).pack(anchor="w", pady=(4, 2))

        track_id = self.current_track_id or "generic"
        scope_var = tk.StringVar(value="track")

        frame_scope = tk.Frame(main_frame, bg=BG_PANEL)
        frame_scope.pack(fill="x", pady=(0, 10))

        rb_track = tk.Radiobutton(
            frame_scope,
            text=f"Track specific ({track_id})",
            variable=scope_var,
            value="track",
            bg=BG_PANEL,
            fg=TEXT_PRIMARY,
            selectcolor=BG_CARD,
            activebackground=BG_PANEL,
            activeforeground=TEXT_PRIMARY,
        )
        rb_track.pack(anchor="w")

        rb_generic = tk.Radiobutton(
            frame_scope,
            text="Generic (available for all tracks)",
            variable=scope_var,
            value="generic",
            bg=BG_PANEL,
            fg=TEXT_PRIMARY,
            selectcolor=BG_CARD,
            activebackground=BG_PANEL,
            activeforeground=TEXT_PRIMARY,
        )
        rb_generic.pack(anchor="w")

        # Baseline / Source values
        tk.Label(
            main_frame,
            text="Baseline Setup Values:",
            font=("Segoe UI", 9, "bold"),
            bg=BG_PANEL,
            fg=TEXT_SECONDARY,
        ).pack(anchor="w", pady=(4, 2))

        source_var = tk.StringVar(value="current")
        frame_source = tk.Frame(main_frame, bg=BG_PANEL)
        frame_source.pack(fill="x", pady=(0, 16))

        cur_name = self.current_profile_name or "current setup"
        rb_cur = tk.Radiobutton(
            frame_source,
            text=f"Copy current parameters ({cur_name})",
            variable=source_var,
            value="current",
            bg=BG_PANEL,
            fg=TEXT_PRIMARY,
            selectcolor=BG_CARD,
            activebackground=BG_PANEL,
            activeforeground=TEXT_PRIMARY,
        )
        rb_cur.pack(anchor="w")

        rb_def = tk.Radiobutton(
            frame_source,
            text="Car factory default setup",
            variable=source_var,
            value="default",
            bg=BG_PANEL,
            fg=TEXT_PRIMARY,
            selectcolor=BG_CARD,
            activebackground=BG_PANEL,
            activeforeground=TEXT_PRIMARY,
        )
        rb_def.pack(anchor="w")

        # Buttons
        btn_row = tk.Frame(main_frame, bg=BG_PANEL)
        btn_row.pack(fill="x", side="bottom", pady=(8, 0))

        def on_confirm() -> None:
            raw_name = name_var.get().strip()
            if not raw_name:
                messagebox.showerror("Invalid Name", "Setup profile name cannot be empty.", parent=dlg)
                return
            invalid_chars = set(r'\/:*?"<>|')
            if any(ch in invalid_chars for ch in raw_name):
                messagebox.showerror(
                    "Invalid Name",
                    r'Profile name contains invalid characters (\ / : * ? " < > |).',
                    parent=dlg,
                )
                return

            clean_name = raw_name if raw_name.endswith(".ini") else f"{raw_name}.ini"
            target_folder = track_id if scope_var.get() == "track" else "generic"
            use_default = (source_var.get() == "default")

            dest_file = self.paths.setups_root / self.current_car_id / target_folder / clean_name
            if dest_file.is_file():
                if not messagebox.askyesno(
                    "Overwrite Setup?",
                    f"A setup named '{clean_name}' already exists in '{target_folder}'. Do you want to overwrite it?",
                    parent=dlg,
                ):
                    return

            try:
                values = None if use_default else self.current_values
                self.add_setup(
                    name=clean_name,
                    folder=target_folder,
                    values=values,
                    use_default=use_default,
                )
                dlg.destroy()
                messagebox.showinfo("Setup Created", f"Setup profile '{clean_name}' created successfully.")
            except Exception as err:
                messagebox.showerror("Error Creating Setup", f"Could not create setup profile: {err}", parent=dlg)

        ttk.Button(btn_row, text="Create Setup", style="Success.TButton", command=on_confirm).pack(side="right", padx=(6, 0))
        ttk.Button(btn_row, text="Cancel", command=dlg.destroy).pack(side="right")

        dlg.bind("<Return>", lambda e: on_confirm())
        dlg.bind("<Escape>", lambda e: dlg.destroy())

    def add_setup(
        self,
        name: str,
        folder: str = "",
        values: dict[str, float] | None = None,
        use_default: bool = False,
    ) -> Path:
        """Programmatically create and register a new setup profile."""
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Setup name cannot be empty")
        if not clean_name.endswith(".ini"):
            clean_name += ".ini"

        target_folder = folder or self.current_track_id or "generic"
        from ..web.server import _write_profile

        if values is None:
            if use_default:
                overlay_values = {}
            else:
                overlay_values = {
                    k: v for k, v in self.current_values.items()
                    if self.initial_values.get(k) != v
                }
        else:
            overlay_values = values

        target = _write_profile(
            self.paths,
            car=self.current_car_id,
            track=self.current_track_id,
            name=clean_name,
            values=overlay_values,
            source_profile=self.current_profile_name if not use_default else "",
            source_folder=self.current_profile_folder if not use_default else "",
            dest_folder=target_folder,
            use_default=use_default,
        )

        self._refresh_profiles(select_name=clean_name, select_folder=target_folder)
        return target

    def _delete_setup_dialog(self) -> None:
        selected = self.tree_profiles.selection()
        if not selected:
            messagebox.showinfo("Delete Setup", "Please select a setup profile from the list to delete.")
            return

        item = self.tree_profiles.item(selected[0])
        name = item.get("text", "")
        vals = item.get("values", ())
        folder = vals[1] if len(vals) > 1 and vals[1] else (self.current_track_id or "generic")

        if not name:
            return

        if name == "last.ini":
            messagebox.showwarning(
                "Cannot Delete Active Setup",
                "last.ini is the active session setup used directly by Assetto Corsa and cannot be deleted.",
            )
            return

        confirm = messagebox.askyesno(
            "Delete Setup Profile",
            f"Are you sure you want to permanently delete setup profile '{name}' from '{folder}'?",
            icon="warning",
        )
        if not confirm:
            return

        try:
            self.delete_setup(name=name, folder=folder)
            messagebox.showinfo("Setup Deleted", f"Setup profile '{name}' was deleted.")
        except Exception as error:
            messagebox.showerror("Delete Failed", f"Could not delete setup '{name}': {error}")

    def delete_setup(self, name: str, folder: str = "") -> bool:
        """Programmatically delete a setup profile from disk and update the UI."""
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Setup name cannot be empty")
        if not clean_name.endswith(".ini"):
            clean_name += ".ini"

        if clean_name == "last.ini":
            raise ValueError("The active game setup 'last.ini' cannot be deleted")

        target_folder = folder or self.current_track_id or "generic"
        target_path = self.paths.setups_root / self.current_car_id / target_folder / clean_name

        if not target_path.is_file():
            alt_path = self.paths.setups_root / self.current_car_id / "generic" / clean_name
            if alt_path.is_file():
                target_path = alt_path

        if not target_path.is_file():
            raise FileNotFoundError(f"Setup file not found: {target_path}")

        car_root = (self.paths.setups_root / self.current_car_id).resolve()
        if not target_path.resolve().is_relative_to(car_root):
            raise PermissionError(f"Cannot delete file outside setup directory: {target_path}")

        target_path.unlink()
        self._refresh_profiles()
        return True

    def _save_profile_dialog(self) -> None:
        valid, msg = self._validate_all_values()
        if not valid:
            messagebox.showerror("Invalid Value", f"Cannot save profile: {msg}")
            return

        name = simpledialog.askstring("Save Profile", "Enter profile name (e.g. baseline or fast-qualifying):", initialvalue=self.current_profile_name or "my-tune")
        if not name:
            return
        if not name.endswith(".ini"):
            name += ".ini"

        from ..web.server import _write_profile

        modified = {
            k: v for k, v in self.current_values.items()
            if self.initial_values.get(k) != v
        }

        try:
            target = _write_profile(
                self.paths,
                car=self.current_car_id,
                track=self.current_track_id,
                name=name,
                values=modified,
                source_profile=self.current_profile_name,
                source_folder=self.current_profile_folder,
            )
            self.initial_values = dict(self.current_values)
            self.lbl_unsaved.config(text="")
            self._refresh_profiles(select_name=target.name, select_folder=self.current_profile_folder)
            messagebox.showinfo("Saved", f"Profile saved to {target.name}")
        except Exception as error:
            messagebox.showerror("Error Saving Profile", f"Could not write setup file: {error}")

    def _apply_to_game(self) -> None:
        valid, msg = self._validate_all_values()
        if not valid:
            messagebox.showerror("Invalid Value", f"Cannot apply to game: {msg}")
            return

        from ..web.server import _write_profile

        modified = {
            k: v for k, v in self.current_values.items()
            if self.initial_values.get(k) != v
        }

        try:
            target = _write_profile(
                self.paths,
                car=self.current_car_id,
                track=self.current_track_id,
                name="last.ini",
                values=modified,
                source_profile=self.current_profile_name,
                source_folder=self.current_track_id,
            )
            self.initial_values = dict(self.current_values)
            self.lbl_unsaved.config(text="")
            self._refresh_profiles()
            messagebox.showinfo("Applied to Game", f"Applied setup to {target.name}.\nAssetto Corsa will load this setup when you enter the session!")
        except Exception as error:
            messagebox.showerror("Error Applying Setup", f"Could not write last.ini: {error}")

    # -------------------------------------------------------------------------
    # Optimization
    # -------------------------------------------------------------------------

    def _start_optimize(self) -> None:
        if self.state.run.running:
            return

        car = self.current_car_id
        track = self.current_track_id
        if not car or not track:
            messagebox.showwarning("Missing Selection", "Please select a car and track first.")
            return

        starting_profile = self.current_profile_name or "last.ini"
        starting_folder = self.current_profile_folder or track

        self.btn_optimize.config(state="disabled")
        self.btn_stop.config(state="normal")
        self.lbl_run_stage.config(text=f"Optimizer: Starting optimization from {starting_profile}...", fg=ACCENT)
        self.lbl_run_count.config(text="")
        self.lbl_run_result.config(text="")
        self.lbl_run_thought.config(text=f"Analyzing starting setup {starting_profile}...")

        worker.start_global_optimize(
            self.state,
            self.paths,
            car_id=car,
            track_id=track,
            laps=4,
            starting_profile=starting_profile,
            starting_folder=starting_folder,
        )

    def _stop_optimize(self) -> None:
        self.btn_stop.config(state="disabled")
        self.lbl_run_stage.config(text="Optimizer: Stopping search...", fg=ACCENT)
        self.lbl_run_thought.config(text="Stopping game test and keeping current setup as final result...")
        worker.stop_optimize(self.state)

    # -------------------------------------------------------------------------
    # Mechanic Assistant Chat
    # -------------------------------------------------------------------------

    def _load_chat_history(self) -> None:
        transcript_file = worker._REPO_ROOT / "var" / "agent" / f"web__{self.current_car_id}__{self.current_track_id}.json"
        self.chat_log.config(state="normal")
        self.chat_log.delete("1.0", "end")

        self.chat_log.insert("end", "=== Race Engineer & Mechanic Assistant ===\n", "header")
        self.chat_log.insert(
            "end",
            f"Car: {self.current_car_id} | Track: {self.current_track_id}\nAsk about handling balance, tyre pressures, or setup recommendations.\n\n",
            "mechanic_msg",
        )

        if transcript_file.is_file():
            try:
                data = json.loads(transcript_file.read_text(encoding="utf-8"))
                messages = data.get("messages", [])
                for m in messages:
                    role = m.get("role", "")
                    content = m.get("content", "")
                    if role == "user":
                        self.chat_log.insert("end", f"Driver: {content}\n\n", "user_msg")
                    elif role == "assistant":
                        self.chat_log.insert("end", f"Mechanic:\n{content}\n\n", "mechanic_msg")
                    elif role == "tool":
                        self.chat_log.insert("end", f"[Tool: {m.get('name', '')} -> {content[:80]}...]\n", "tool_msg")
            except Exception:
                pass

        self.chat_log.config(state="disabled")
        self.chat_log.see("end")
        self.chat_said_count = len(self.state.chat.said)

    def _send_chat(self) -> None:
        text = self.chat_entry.get().strip()
        if not text or self.state.chat.thinking:
            return

        self.chat_entry.delete(0, "end")

        # Append user message to log
        self.chat_log.config(state="normal")
        self.chat_log.insert("end", f"Driver: {text}\n\n", "user_msg")
        self.chat_log.config(state="disabled")
        self.chat_log.see("end")

        self.lbl_thinking.config(text="Mechanic is thinking...")
        self.btn_send.config(state="disabled")
        self.chat_entry.config(state="disabled")

        worker.start_chat(
            self.state,
            self.paths,
            car_id=self.current_car_id,
            track_id=self.current_track_id,
            text=text,
            model=DEFAULT_MODEL,
        )

    def _reset_chat(self) -> None:
        worker.reset_chat(self.current_car_id, self.current_track_id)
        with locked(self.state):
            self.state.chat.said.clear()
            self.state.chat.thinking = False
        self._load_chat_history()
        messagebox.showinfo("Session Reset", "Conversation history reset for this car and track.")

    # -------------------------------------------------------------------------
    # State Polling Loop (Syncs with background worker threads)
    # -------------------------------------------------------------------------

    def _poll_state(self) -> None:
        if self._closing:
            return

        with locked():
            run = self.state.run
            chat = self.state.chat

        # 1. Update Optimization Run State
        if run.running:
            self.run_was_active = True
            self.btn_optimize.config(state="disabled")
            self.btn_stop.config(state="disabled" if run.stop_requested else "normal")
            self.lbl_run_stage.config(text=f"Optimizer: {run.stage or 'in progress'}", fg=ACCENT)
            self.lbl_run_count.config(text=f" — {run.counted} laps counted" if run.counted else "")
            self.lbl_run_result.config(text="")
            if run.thought:
                self.lbl_run_thought.config(text=run.thought)
            else:
                self.lbl_run_thought.config(text="")

        else:
            self.btn_optimize.config(state="normal")
            self.btn_stop.config(state="disabled")
            if self.run_was_active:
                self.run_was_active = False
                self._refresh_profiles()

            if run.done:
                self.lbl_run_stage.config(text=f"Optimizer: {run.stage or 'done'}")
                if run.thought:
                    self.lbl_run_thought.config(text=run.thought)
                if run.error:
                    self.lbl_run_result.config(text=run.error, fg=ERROR)
                elif run.best_s is not None:
                    txt = f"Best lap: {run.best_s:.3f} s"
                    if run.certificate:
                        txt += f" — {run.certificate}"
                    self.lbl_run_result.config(text=txt, fg=SUCCESS)

        # 2. Update Chat State & Streaming Messages
        if chat.thinking:
            self.lbl_thinking.config(text="Mechanic is thinking...")
            self.btn_send.config(state="disabled")
            self.chat_entry.config(state="disabled")
        else:
            self.lbl_thinking.config(text="")
            self.btn_send.config(state="normal")
            self.chat_entry.config(state="normal")

        # Streaming or new messages from worker
        if len(chat.said) > self.chat_said_count:
            fresh = chat.said[self.chat_said_count:]
            self.chat_log.config(state="normal")
            for m in fresh:
                who = m.get("who", "mechanic")
                msg_text = m.get("text", "")
                if who == "user":
                    self.chat_log.insert("end", f"Driver: {msg_text}\n\n", "user_msg")
                elif who == "mechanic":
                    self.chat_log.insert("end", f"Mechanic:\n{msg_text}\n\n", "mechanic_msg")
            self.chat_log.config(state="disabled")
            self.chat_log.see("end")
            self.chat_said_count = len(chat.said)
        elif len(chat.said) == self.chat_said_count and self.chat_said_count > 0:
            # Check for streaming update on the last message
            last_msg = chat.said[-1]
            if last_msg.get("who") == "mechanic":
                # Compare text and update if changed
                current_text = self.chat_log.get("end-2l linestart", "end-1c")
                expected = last_msg.get("text", "")
                if expected and expected not in current_text:
                    self.chat_log.config(state="normal")
                    # Replace last message block
                    self._load_chat_history()
                    self.chat_log.config(state="disabled")

        # Schedule next poll
        poll_interval = 200 if (run.running or chat.thinking) else 800
        if not self._closing:
            self._poll_id = self.after(poll_interval, self._poll_state)

    def _on_close(self) -> None:
        self._closing = True
        if self._poll_id is not None:
            with contextlib.suppress(Exception):
                self.after_cancel(self._poll_id)
            self._poll_id = None
        self.quit()
        self.destroy()


def main() -> int:
    """Launch the SimRacingAutoTune desktop GUI."""
    app = AcAutoTuneApp()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

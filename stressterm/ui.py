"""Graphite & Safety-Orange Tkinter GUI for StressTerm (taste-skill developer-tool system)."""

from __future__ import annotations

import ctypes
import json
import os
import queue
import sys
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Callable, Optional
import webbrowser

from stressterm.engine import (
    AnomalyDetector,
    AnomalyRule,
    FilterConfig,
    LogEntry,
    ProcessRunner,
    WatchRule,
    default_anomaly_rules,
    format_duration,
    now_timestamp,
    parse_progress,
    strip_ansi,
)


# Dealt developer-tool palette: graphite-safety-orange (taste-skill)
COLORS = {
    "bg": "#111214",              # Recessed terminal & input well
    "ground": "#18191b",          # Primary window graphite ground
    "surface": "#222427",         # Card surface
    "surface_alt": "#2a2d31",     # Header strip & secondary surface
    "surface_hover": "#34383e",   # Button pointer hover step
    "border": "#35383d",          # 1px hairline border
    "border_strong": "#474b52",
    "text": "#eff0f1",            # Crisp off-white ink
    "text_secondary": "#b8bcc2",
    "text_muted": "#7b8088",
    "accent": "#ff4a1f",          # Safety-orange primary accent
    "accent_hover": "#ff643e",
    "accent_dark": "#d93812",
    "accent_bg": "#361b14",
    "green": "#3dd68c",
    "green_bg": "#172b22",
    "red": "#ff5c5c",
    "red_bg": "#33191c",
    "amber": "#f0b429",
    "amber_bg": "#2e2412",
    "select_bg": "#3a3f4b",
    "flash_bg": "#3d2820",
    "input_bg": "#111214",
}

def _app_base_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.abspath(".")


def _resource_path(rel_path: str) -> str:
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel_path)


DEFAULT_CONFIG_FILE = os.path.join(_app_base_dir(), "stressterm_config.json")
DEFAULT_SESSION_FILE = os.path.join(_app_base_dir(), "stressterm_session.json")
DEFAULT_SESSION_DIR = os.path.join(_app_base_dir(), ".stressterm_session")
DEFAULT_GITHUB_URL = "https://github.com/sekior11"


def _enable_hidpi() -> None:
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def _make_input(
    parent: tk.Misc,
    textvariable: tk.StringVar,
    font: tuple,
    width: Optional[int] = None,
    fg: Optional[str] = None,
    bg: Optional[str] = None,
) -> tuple[tk.Frame, tk.Entry]:
    """Create a padded 1px-bordered input with focus ring highlight."""
    field_bg = bg or COLORS["input_bg"]
    wrap = tk.Frame(
        parent,
        bg=field_bg,
        highlightbackground=COLORS["border"],
        highlightcolor=COLORS["accent"],
        highlightthickness=1,
    )
    kwargs: dict = {
        "textvariable": textvariable,
        "bg": field_bg,
        "fg": fg or COLORS["text"],
        "insertbackground": COLORS["accent"],
        "selectbackground": COLORS["select_bg"],
        "selectforeground": COLORS["text"],
        "relief": "flat",
        "bd": 0,
        "font": font,
    }
    if width is not None:
        kwargs["width"] = width
    entry = tk.Entry(wrap, **kwargs)
    entry.pack(fill="both", expand=True, padx=7, pady=4)
    entry.bind("<FocusIn>", lambda _e: wrap.configure(highlightbackground=COLORS["accent"]))
    entry.bind("<FocusOut>", lambda _e: wrap.configure(highlightbackground=COLORS["border"]))
    return wrap, entry


def _make_button(
    parent: tk.Misc,
    text: str,
    command: Callable[[], None],
    font: tuple,
    variant: str = "secondary",
    padx: int = 10,
    pady: int = 4,
    state: str = "normal",
) -> tk.Button:
    """Create a crisp flat developer-tool button with hover/press micro-interaction."""
    palettes = {
        "primary": (COLORS["accent"], "#ffffff", COLORS["accent_hover"], COLORS["accent_dark"], COLORS["accent"]),
        "secondary": (COLORS["surface_alt"], COLORS["text"], COLORS["surface_hover"], COLORS["surface"], COLORS["border"]),
        "ghost": (COLORS["surface"], COLORS["text_secondary"], COLORS["surface_alt"], COLORS["bg"], COLORS["border"]),
        "warning": (COLORS["amber_bg"], COLORS["amber"], "#3d3017", COLORS["amber_bg"], "#5c461c"),
        "danger": (COLORS["red_bg"], COLORS["red"], "#472125", COLORS["red_bg"], "#612c32"),
    }
    bg, fg, hover_bg, press_bg, border_c = palettes.get(variant, palettes["secondary"])

    btn = tk.Button(
        parent,
        text=text,
        command=command,
        bg=bg,
        fg=fg,
        activebackground=press_bg,
        activeforeground=fg,
        disabledforeground=COLORS["text_muted"],
        font=font,
        relief="flat",
        bd=0,
        highlightbackground=border_c,
        highlightthickness=1,
        padx=padx,
        pady=pady,
        state=state,
        cursor="hand2" if state == "normal" else "arrow",
    )
    btn._st_colors = (bg, hover_bg, press_bg, border_c)  # type: ignore[attr-defined]

    def _on_enter(_e) -> None:
        if str(btn["state"]) == "normal":
            btn.configure(bg=hover_bg)

    def _on_leave(_e) -> None:
        if str(btn["state"]) == "normal":
            btn.configure(bg=bg)

    btn.bind("<Enter>", _on_enter)
    btn.bind("<Leave>", _on_leave)
    return btn


def _set_button_state(btn: tk.Button, state: str, text: Optional[str] = None) -> None:
    kwargs: dict = {"state": state, "cursor": "hand2" if state == "normal" else "arrow"}
    if text is not None:
        kwargs["text"] = text
    colors = getattr(btn, "_st_colors", None)
    if colors:
        base_bg = colors[0] if state == "normal" else COLORS["surface"]
        kwargs["bg"] = base_bg
    btn.configure(**kwargs)


class AnomalyRulesDialog(tk.Toplevel):
    """Modal dialog for managing anomaly detection rules."""

    def __init__(self, parent: tk.Misc, rules: list[AnomalyRule], on_save) -> None:
        super().__init__(parent)
        self.title("异常自动捕获规则设置")
        self.geometry("700x460")
        self.configure(bg=COLORS["ground"])
        self.transient(parent)
        self.grab_set()

        self._rules = [AnomalyRule.from_dict(r.to_dict()) for r in rules]
        self._on_save = on_save
        self._build_ui()
        self._refresh_list()

    def _build_ui(self) -> None:
        ui_font = ("Microsoft YaHei UI", 9)
        ui_bold = ("Microsoft YaHei UI", 9, "bold")

        header = tk.Label(
            self,
            text="日志行命中以下启用规则时，将自动保留至右侧「异常自动保留」面板",
            bg=COLORS["ground"],
            fg=COLORS["text_secondary"],
            font=ui_font,
            anchor="w",
        )
        header.pack(fill="x", padx=14, pady=(12, 8))

        list_frame = tk.Frame(self, bg=COLORS["surface"], highlightbackground=COLORS["border"], highlightthickness=1)
        list_frame.pack(fill="both", expand=True, padx=14, pady=4)

        cols = ("enabled", "name", "mode", "pattern")
        self.tree = ttk.Treeview(list_frame, columns=cols, show="headings", height=10)
        self.tree.heading("enabled", text="状态")
        self.tree.heading("name", text="标签名")
        self.tree.heading("mode", text="模式")
        self.tree.heading("pattern", text="关键字 / 正则表达式")
        self.tree.column("enabled", width=58, anchor="center")
        self.tree.column("name", width=110, anchor="w")
        self.tree.column("mode", width=80, anchor="center")
        self.tree.column("pattern", width=400, anchor="w")
        self.tree.pack(side="left", fill="both", expand=True)

        sb = ttk.Scrollbar(list_frame, orient="vertical", command=self.tree.yview, style="Dark.Vertical.TScrollbar")
        sb.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind("<Double-1>", lambda _e: self._toggle_selected())

        # Add rule row
        add_frame = tk.Frame(self, bg=COLORS["surface"], highlightbackground=COLORS["border"], highlightthickness=1)
        add_frame.pack(fill="x", padx=14, pady=8)

        tk.Label(add_frame, text="标签", bg=COLORS["surface"], fg=COLORS["text_muted"], font=ui_font).pack(side="left", padx=(10, 6), pady=8)
        self.name_var = tk.StringVar(value="CUSTOM")
        name_wrap, _ = _make_input(add_frame, self.name_var, font=("Consolas", 9), width=10)
        name_wrap.pack(side="left", padx=(0, 8), pady=6)

        tk.Label(add_frame, text="匹配规则", bg=COLORS["surface"], fg=COLORS["text_muted"], font=ui_font).pack(side="left", padx=(4, 6), pady=8)
        self.pat_var = tk.StringVar()
        pat_wrap, pat_entry = _make_input(add_frame, self.pat_var, font=("Consolas", 9), width=26)
        pat_wrap.pack(side="left", fill="x", expand=True, padx=(0, 8), pady=6)
        pat_entry.bind("<Return>", lambda _e: self._add_rule())

        self.regex_var = tk.BooleanVar(value=True)
        tk.Checkbutton(
            add_frame,
            text="正则",
            variable=self.regex_var,
            bg=COLORS["surface"],
            fg=COLORS["text_secondary"],
            selectcolor=COLORS["input_bg"],
            activebackground=COLORS["surface"],
            activeforeground=COLORS["text"],
            font=ui_font,
        ).pack(side="left", padx=4)

        _make_button(add_frame, "+ 添加规则", self._add_rule, font=ui_bold, variant="primary", padx=10, pady=3).pack(side="left", padx=(6, 10), pady=6)

        # Bottom buttons
        btn_row = tk.Frame(self, bg=COLORS["ground"])
        btn_row.pack(fill="x", padx=14, pady=(2, 14))

        _make_button(btn_row, "启用 / 禁用", self._toggle_selected, font=ui_font, variant="secondary").pack(side="left", padx=(0, 6))
        _make_button(btn_row, "删除选中", self._delete_selected, font=ui_font, variant="danger").pack(side="left", padx=6)
        _make_button(btn_row, "恢复默认", self._reset_defaults, font=ui_font, variant="ghost").pack(side="left", padx=6)

        _make_button(btn_row, "保存生效", self._save, font=ui_bold, variant="primary", padx=14).pack(side="right", padx=(6, 0))
        _make_button(btn_row, "取消", self.destroy, font=ui_font, variant="secondary", padx=12).pack(side="right", padx=6)

    def _refresh_list(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for idx, r in enumerate(self._rules):
            self.tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(
                    "启用" if r.enabled else "停用",
                    r.name,
                    "正则" if r.is_regex else "文本",
                    r.pattern,
                ),
            )

    def _add_rule(self) -> None:
        name = self.name_var.get().strip() or "CUSTOM"
        pat = self.pat_var.get().strip()
        if not pat:
            return
        rule = AnomalyRule(name=name, pattern=pat, is_regex=self.regex_var.get(), ignore_case=True, enabled=True)
        try:
            rule.compile()
        except Exception as exc:
            messagebox.showerror("规则无效", f"正则表达式编译失败:\n{exc}", parent=self)
            return
        self._rules.append(rule)
        self.pat_var.set("")
        self._refresh_list()

    def _toggle_selected(self) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        self._rules[idx].enabled = not self._rules[idx].enabled
        self._refresh_list()

    def _delete_selected(self) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        del self._rules[idx]
        self._refresh_list()

    def _reset_defaults(self) -> None:
        self._rules = default_anomaly_rules()
        self._refresh_list()

    def _save(self) -> None:
        self._on_save(self._rules)
        self.destroy()


def _load_github_icon(height: int = 34) -> Optional[tk.PhotoImage]:
    """Load the bundled GitHub icon (SVG on Tk 9.0+, PNG fallback on Tk 8.6)."""
    svg_path = _resource_path(os.path.join("assets", "github-icon.svg"))
    if os.path.exists(svg_path):
        try:
            with open(svg_path, "r", encoding="utf-8") as f:
                svg_data = f.read().replace("#161614", COLORS["text"])
            return tk.PhotoImage(data=svg_data, format=f"svg -scaletoheight {height}")
        except Exception:
            pass

    png_path = _resource_path(os.path.join("assets", "github-icon.png"))
    if os.path.exists(png_path):
        try:
            return tk.PhotoImage(file=png_path)
        except Exception:
            pass
    return None


class SettingsDialog(tk.Toplevel):
    """Settings modal with terminal preferences, GitHub icon, and profile link."""

    def __init__(
        self,
        parent: tk.Misc,
        auto_pause_on_exit: bool,
        max_log_entries: int,
        github_url: str,
        on_open_anomaly_rules: Callable[[], None],
        on_save: Callable[[bool, int, str], None],
    ) -> None:
        super().__init__(parent)
        self.title("设置 · StressTerm")
        self.geometry("620x440")
        self.resizable(False, False)
        self.configure(bg=COLORS["ground"])
        self.transient(parent)
        self.grab_set()

        ico_path = _resource_path(os.path.join("assets", "stressterm.ico"))
        if os.path.exists(ico_path):
            try:
                self.iconbitmap(ico_path)
            except Exception:
                pass

        self._on_open_anomaly_rules = on_open_anomaly_rules
        self._on_save = on_save
        self._github_icon_img: Optional[tk.PhotoImage] = _load_github_icon(34)

        self.auto_pause_var = tk.BooleanVar(value=auto_pause_on_exit)
        self.max_logs_var = tk.StringVar(value=str(max_log_entries))
        self.github_url_var = tk.StringVar(value=github_url or DEFAULT_GITHUB_URL)

        self._build_ui()

    def _build_ui(self) -> None:
        ui_font = ("Microsoft YaHei UI", 9)
        ui_bold = ("Microsoft YaHei UI", 9, "bold")
        mono_small = ("Consolas", 9)
        micro_font = ("Consolas", 8, "bold")

        # --- Section 1: General Preferences ---
        gen_card = tk.Frame(self, bg=COLORS["surface"], highlightbackground=COLORS["border"], highlightthickness=1)
        gen_card.pack(fill="x", padx=14, pady=(14, 10))

        gen_hdr = tk.Frame(gen_card, bg=COLORS["surface_alt"])
        gen_hdr.pack(fill="x")
        tk.Label(gen_hdr, text="GENERAL", bg=COLORS["accent_bg"], fg=COLORS["accent"], font=micro_font, padx=6, pady=2).pack(side="left", padx=(10, 8), pady=7)
        tk.Label(gen_hdr, text="常规与运行行为", bg=COLORS["surface_alt"], fg=COLORS["text"], font=ui_bold).pack(side="left")

        tk.Frame(gen_card, height=1, bg=COLORS["border"]).pack(fill="x")

        gen_body = tk.Frame(gen_card, bg=COLORS["surface"])
        gen_body.pack(fill="x", padx=12, pady=10)

        tk.Checkbutton(
            gen_body,
            text="退出应用时自动暂停后台进程，并在下次进入时继续上次进度",
            variable=self.auto_pause_var,
            bg=COLORS["surface"],
            fg=COLORS["text"],
            selectcolor=COLORS["input_bg"],
            activebackground=COLORS["surface"],
            activeforeground=COLORS["text"],
            font=ui_font,
        ).pack(anchor="w", pady=(0, 8))

        row_buf = tk.Frame(gen_body, bg=COLORS["surface"])
        row_buf.pack(fill="x")
        tk.Label(row_buf, text="最大内存日志保留行数", bg=COLORS["surface"], fg=COLORS["text_secondary"], font=ui_font).pack(side="left", padx=(0, 8))
        buf_wrap, _ = _make_input(row_buf, self.max_logs_var, font=mono_small, width=10)
        buf_wrap.pack(side="left")

        _make_button(
            row_buf,
            "异常规则设置...",
            self._open_rules,
            font=ui_font,
            variant="secondary",
            padx=10,
            pady=3,
        ).pack(side="right")

        # --- Section 2: GitHub Profile Card ---
        gh_card = tk.Frame(self, bg=COLORS["surface"], highlightbackground=COLORS["border"], highlightthickness=1)
        gh_card.pack(fill="x", padx=14, pady=(0, 12))

        gh_hdr = tk.Frame(gh_card, bg=COLORS["surface_alt"])
        gh_hdr.pack(fill="x")
        tk.Label(gh_hdr, text="GITHUB", bg=COLORS["surface"], fg=COLORS["text_secondary"], font=micro_font, padx=6, pady=2).pack(side="left", padx=(10, 8), pady=7)
        tk.Label(gh_hdr, text="作者与 GitHub 主页", bg=COLORS["surface_alt"], fg=COLORS["text"], font=ui_bold).pack(side="left")

        tk.Frame(gh_card, height=1, bg=COLORS["border"]).pack(fill="x")

        gh_body = tk.Frame(gh_card, bg=COLORS["surface"])
        gh_body.pack(fill="x", padx=12, pady=12)

        # Icon + Info Row
        profile_row = tk.Frame(gh_body, bg=COLORS["surface"])
        profile_row.pack(fill="x", pady=(0, 10))

        icon_box = tk.Frame(profile_row, bg=COLORS["bg"], highlightbackground=COLORS["border"], highlightthickness=1, width=52, height=52)
        icon_box.pack(side="left", padx=(0, 12))
        icon_box.pack_propagate(False)

        if self._github_icon_img is not None:
            icon_lbl = tk.Label(icon_box, image=self._github_icon_img, bg=COLORS["bg"], cursor="hand2")
        else:
            icon_lbl = tk.Label(icon_box, text="GH", bg=COLORS["bg"], fg=COLORS["text"], font=("Consolas", 13, "bold"), cursor="hand2")
        icon_lbl.pack(expand=True, fill="both")
        icon_lbl.bind("<Button-1>", lambda _e: self._open_github())

        info_col = tk.Frame(profile_row, bg=COLORS["surface"])
        info_col.pack(side="left", fill="both", expand=True)

        title_line = tk.Frame(info_col, bg=COLORS["surface"])
        title_line.pack(fill="x")
        tk.Label(title_line, text="sekior11", bg=COLORS["surface"], fg=COLORS["text"], font=("Microsoft YaHei UI", 11, "bold")).pack(side="left")
        tk.Label(title_line, text="·  GitHub", bg=COLORS["surface"], fg=COLORS["text_muted"], font=ui_font).pack(side="left", padx=(6, 0))

        self.link_lbl = tk.Label(
            info_col,
            text=self.github_url_var.get(),
            bg=COLORS["surface"],
            fg=COLORS["accent"],
            font=("Consolas", 9, "underline"),
            cursor="hand2",
            anchor="w",
        )
        self.link_lbl.pack(fill="x", pady=(3, 0))
        self.link_lbl.bind("<Button-1>", lambda _e: self._open_github())
        self.link_lbl.bind("<Enter>", lambda _e: self.link_lbl.configure(fg=COLORS["accent_hover"]))
        self.link_lbl.bind("<Leave>", lambda _e: self.link_lbl.configure(fg=COLORS["accent"]))

        actions_col = tk.Frame(profile_row, bg=COLORS["surface"])
        actions_col.pack(side="right", padx=(8, 0))
        _make_button(actions_col, "访问主页", self._open_github, font=ui_bold, variant="primary", padx=10, pady=4).pack(side="top", fill="x", pady=(0, 5))
        self.copy_btn = _make_button(actions_col, "复制链接", self._copy_github, font=ui_font, variant="secondary", padx=10, pady=3)
        self.copy_btn.pack(side="top", fill="x")

        # Editable GitHub URL input
        url_row = tk.Frame(gh_body, bg=COLORS["surface"])
        url_row.pack(fill="x")
        tk.Label(url_row, text="GitHub 链接", bg=COLORS["surface"], fg=COLORS["text_muted"], font=ui_font).pack(side="left", padx=(0, 8))
        url_wrap, _ = _make_input(url_row, self.github_url_var, font=mono_small)
        url_wrap.pack(side="left", fill="x", expand=True)
        self.github_url_var.trace_add("write", lambda *_: self._sync_link_preview())

        # Bottom Save / Cancel Row
        btn_row = tk.Frame(self, bg=COLORS["ground"])
        btn_row.pack(fill="x", padx=14, pady=(2, 14))
        _make_button(btn_row, "保存设置", self._save, font=ui_bold, variant="primary", padx=14, pady=5).pack(side="right", padx=(6, 0))
        _make_button(btn_row, "取消", self.destroy, font=ui_font, variant="secondary", padx=12, pady=5).pack(side="right")

    def _sync_link_preview(self) -> None:
        self.link_lbl.configure(text=self.github_url_var.get().strip() or DEFAULT_GITHUB_URL)

    def _open_github(self) -> None:
        url = self.github_url_var.get().strip() or DEFAULT_GITHUB_URL
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        webbrowser.open(url)

    def _copy_github(self) -> None:
        url = self.github_url_var.get().strip() or DEFAULT_GITHUB_URL
        self.clipboard_clear()
        self.clipboard_append(url)
        self.copy_btn.configure(text="已复制")
        self.after(1500, lambda: self.copy_btn.winfo_exists() and self.copy_btn.configure(text="复制链接"))

    def _open_rules(self) -> None:
        self._on_open_anomaly_rules()

    def _save(self) -> None:
        try:
            max_logs = max(1000, int(self.max_logs_var.get().strip()))
        except ValueError:
            messagebox.showerror("参数无效", "最大内存日志保留行数必须是大于等于 1000 的整数。", parent=self)
            return
        url = self.github_url_var.get().strip() or DEFAULT_GITHUB_URL
        self._on_save(self.auto_pause_var.get(), max_logs, url)
        self.destroy()


class StressTerminalApp:
    """Main desktop stress-testing terminal application."""

    MAX_LOG_ENTRIES = 60000

    def __init__(
        self,
        root: tk.Tk,
        initial_cmd: str = "",
        initial_cwd: str = "",
        autorun: bool = False,
        config_path: Optional[str] = DEFAULT_CONFIG_FILE,
        session_path: Optional[str] = DEFAULT_SESSION_FILE,
        session_dir: str = DEFAULT_SESSION_DIR,
    ) -> None:
        self.root = root
        self.config_path = config_path
        self.session_path = session_path
        self.root.title("StressTerm · 自动化脚本压测终端")
        self.root.geometry("1420x860")
        self.root.minsize(1040, 640)
        self.root.configure(bg=COLORS["ground"])

        ico_path = _resource_path(os.path.join("assets", "stressterm.ico"))
        if os.path.exists(ico_path):
            try:
                self.root.iconbitmap(ico_path)
            except Exception:
                pass

        self.mono_font = (self._pick_mono_font(), 10)
        self.mono_small = (self.mono_font[0], 9)
        self.ui_font = ("Microsoft YaHei UI", 9)
        self.ui_bold = ("Microsoft YaHei UI", 9, "bold")
        self.micro_font = (self.mono_font[0], 8, "bold")

        # Core state
        self.event_queue: queue.Queue[dict] = queue.Queue()
        self.runner = ProcessRunner(on_event=self.event_queue.put, session_dir=session_dir)
        self.anomaly_detector = AnomalyDetector()
        self.watch_rules: list[WatchRule] = []
        self.filter_config = FilterConfig()

        self.log_entries: list[LogEntry] = []
        self.anomaly_entries: list[LogEntry] = []
        self.line_to_text_row: dict[int, int] = {}
        self.anomaly_line_map: dict[int, int] = {}
        self.next_line_no = 1
        self.visible_count = 0

        # Timing & progress state
        self.run_start_monotonic: Optional[float] = None
        self.base_elapsed: float = 0.0
        self.last_elapsed: float = 0.0
        self.repeat_count: int = 1
        self.current_run_idx: int = 1
        self.current_run_pct: float = 0.0
        self.overall_pct: float = 0.0
        self.progress_detail: str = "等待启动脚本"
        self.run_status: str = "idle"  # idle, running, paused, done, error, stopped
        self._paused_runner_snapshot: Optional[dict] = None
        self._session_restored: bool = False
        self._drain_after_id: Optional[str] = None
        self._clock_after_id: Optional[str] = None
        self._restore_after_id: Optional[str] = None
        self._filter_after_id: Optional[str] = None
        self._pulse_phase: int = 0
        self.cmd_history: list[str] = []
        self.auto_pause_on_exit: bool = True
        self.max_log_entries: int = self.MAX_LOG_ENTRIES
        self.github_url: str = DEFAULT_GITHUB_URL

        self._setup_ttk_style()
        self._build_ui()
        self._bind_shortcuts()

        # Load config if present, else add starter watches
        self._load_config_silent()
        if initial_cmd:
            self.cmd_var.set(initial_cmd)
        if initial_cwd:
            self.cwd_var.set(initial_cwd)

        # Start UI event loops
        self._drain_after_id = self.root.after(40, self._drain_events)
        self._clock_after_id = self.root.after(100, self._tick_status_clock)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        if autorun and self.cmd_var.get().strip():
            self.root.after(200, self.start_run)
        elif self.session_path:
            self._restore_after_id = self.root.after(120, self._restore_session_on_startup)

    def _pick_mono_font(self) -> str:
        try:
            import tkinter.font as tkfont
            fams = set(tkfont.families())
            for candidate in ("JetBrains Mono", "Cascadia Mono", "Consolas"):
                if candidate in fams:
                    return candidate
        except Exception:
            pass
        return "Consolas"

    def _setup_ttk_style(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass

        # Dark dropdown listbox for Combobox
        self.root.option_add("*TCombobox*Listbox.background", COLORS["surface"])
        self.root.option_add("*TCombobox*Listbox.foreground", COLORS["text"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", COLORS["accent"])
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")

        style.configure(
            "Dark.TCombobox",
            fieldbackground=COLORS["input_bg"],
            background=COLORS["surface_alt"],
            foreground=COLORS["text"],
            arrowcolor=COLORS["text_secondary"],
            bordercolor=COLORS["border"],
            lightcolor=COLORS["border"],
            darkcolor=COLORS["border"],
            padding=(6, 4),
        )
        style.map(
            "Dark.TCombobox",
            fieldbackground=[("readonly", COLORS["input_bg"]), ("focus", COLORS["input_bg"])],
            bordercolor=[("focus", COLORS["accent"])],
        )

        style.configure(
            "Treeview",
            background=COLORS["bg"],
            foreground=COLORS["text"],
            fieldbackground=COLORS["bg"],
            borderwidth=0,
            rowheight=26,
            font=self.mono_small,
        )
        style.configure(
            "Treeview.Heading",
            background=COLORS["surface_alt"],
            foreground=COLORS["text_secondary"],
            relief="flat",
            borderwidth=0,
            font=self.ui_bold,
        )
        style.map(
            "Treeview.Heading",
            background=[("active", COLORS["surface_hover"])],
        )
        style.map(
            "Treeview",
            background=[("selected", COLORS["select_bg"])],
            foreground=[("selected", COLORS["text"])],
        )
        style.configure(
            "Dark.Vertical.TScrollbar",
            background=COLORS["surface_alt"],
            troughcolor=COLORS["bg"],
            bordercolor=COLORS["bg"],
            arrowcolor=COLORS["text_muted"],
            relief="flat",
            width=10,
        )
        style.map(
            "Dark.Vertical.TScrollbar",
            background=[("active", COLORS["border_strong"])],
        )

    def _build_ui(self) -> None:
        # 1. Unified Command & Execution Header Card (equal 10px side margins)
        header_card = tk.Frame(
            self.root,
            bg=COLORS["surface"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        header_card.pack(fill="x", padx=10, pady=(10, 8))

        # Row 1: Command + Repeat + Primary Controls
        row1 = tk.Frame(header_card, bg=COLORS["surface"])
        row1.pack(fill="x", padx=12, pady=(10, 6))

        tk.Label(
            row1,
            text="CMD",
            bg=COLORS["accent_bg"],
            fg=COLORS["accent"],
            font=self.micro_font,
            padx=6,
            pady=2,
        ).pack(side="left", padx=(0, 8))

        self.cmd_var = tk.StringVar(value="python demo_stress_test.py")
        self.cmd_combo = ttk.Combobox(
            row1,
            textvariable=self.cmd_var,
            font=self.mono_font,
            style="Dark.TCombobox",
        )
        self.cmd_combo.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.cmd_combo.bind("<Return>", lambda _e: self._on_run_or_resume_clicked())

        _make_button(row1, "浏览脚本", self._browse_script, font=self.ui_font, variant="secondary").pack(side="left", padx=(0, 10))

        tk.Label(row1, text="循环轮次", bg=COLORS["surface"], fg=COLORS["text_muted"], font=self.ui_font).pack(side="left", padx=(0, 5))
        self.repeat_var = tk.StringVar(value="1")
        spin_wrap = tk.Frame(row1, bg=COLORS["input_bg"], highlightbackground=COLORS["border"], highlightthickness=1)
        spin_wrap.pack(side="left", padx=(0, 12))
        tk.Spinbox(
            spin_wrap,
            from_=1,
            to=99999,
            textvariable=self.repeat_var,
            width=5,
            bg=COLORS["input_bg"],
            fg=COLORS["text"],
            buttonbackground=COLORS["surface_alt"],
            insertbackground=COLORS["accent"],
            relief="flat",
            bd=0,
            font=self.mono_small,
        ).pack(padx=4, pady=3)

        self.btn_run = _make_button(
            row1,
            "▶ 运行 (F5)",
            self._on_run_or_resume_clicked,
            font=self.ui_bold,
            variant="primary",
            padx=14,
            pady=5,
        )
        self.btn_run.pack(side="left", padx=(0, 6))

        self.btn_pause = _make_button(
            row1,
            "⏸ 暂停",
            self.pause_run,
            font=self.ui_bold,
            variant="warning",
            padx=12,
            pady=5,
            state="disabled",
        )
        self.btn_pause.pack(side="left", padx=(0, 6))

        self.btn_stop = _make_button(
            row1,
            "⏹ 停止",
            self.stop_run,
            font=self.ui_bold,
            variant="danger",
            padx=12,
            pady=5,
            state="disabled",
        )
        self.btn_stop.pack(side="left")

        # Subtle 1px inner divider
        tk.Frame(header_card, height=1, bg=COLORS["border"]).pack(fill="x", padx=12)

        # Row 2: Working Directory + Export/Save
        row2 = tk.Frame(header_card, bg=COLORS["surface"])
        row2.pack(fill="x", padx=12, pady=(6, 9))

        tk.Label(
            row2,
            text="CWD",
            bg=COLORS["surface_alt"],
            fg=COLORS["text_secondary"],
            font=self.micro_font,
            padx=6,
            pady=2,
        ).pack(side="left", padx=(0, 8))

        self.cwd_var = tk.StringVar(value=os.getcwd())
        cwd_wrap, _ = _make_input(row2, self.cwd_var, font=self.mono_small)
        cwd_wrap.pack(side="left", fill="x", expand=True, padx=(0, 6))

        _make_button(row2, "选择目录", self._browse_cwd, font=self.ui_font, variant="secondary", padx=10, pady=3).pack(side="left", padx=(0, 12))
        _make_button(row2, "设置", self._open_settings, font=self.ui_font, variant="secondary", padx=10, pady=3).pack(side="right", padx=(6, 0))
        _make_button(row2, "导出报告", self._export_report, font=self.ui_font, variant="ghost", padx=10, pady=3).pack(side="right", padx=(6, 0))
        _make_button(row2, "保存配置", self._save_config_dialog, font=self.ui_font, variant="ghost", padx=10, pady=3).pack(side="right")

        # 2. Main Split Workspace (equal 10px outer edges)
        main_pane = tk.PanedWindow(
            self.root,
            orient="horizontal",
            bg=COLORS["ground"],
            sashwidth=8,
            sashrelief="flat",
            bd=0,
        )
        main_pane.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        left_container = tk.Frame(main_pane, bg=COLORS["surface"], highlightbackground=COLORS["border"], highlightthickness=1)
        right_container = tk.Frame(main_pane, bg=COLORS["ground"])
        main_pane.add(left_container, stretch="always", minsize=520)
        main_pane.add(right_container, stretch="never", minsize=440, width=540)

        self._build_left_terminal(left_container)
        self._build_right_panel(right_container)

    def _build_left_terminal(self, parent: tk.Frame) -> None:
        # Filter Bar Row 1: Include / Exclude / Regex / Case
        filter_bar = tk.Frame(parent, bg=COLORS["surface_alt"])
        filter_bar.pack(fill="x")

        tk.Label(filter_bar, text="包含", bg=COLORS["surface_alt"], fg=COLORS["text_secondary"], font=self.ui_bold).pack(side="left", padx=(10, 6), pady=7)
        self.filter_inc_var = tk.StringVar()
        self.filter_inc_var.trace_add("write", lambda *_: self._schedule_refilter())
        inc_wrap, self.filter_inc_entry = _make_input(filter_bar, self.filter_inc_var, font=self.mono_small, width=18)
        inc_wrap.pack(side="left", fill="x", expand=True, padx=(0, 10), pady=6)

        tk.Label(filter_bar, text="排除", bg=COLORS["surface_alt"], fg=COLORS["text_muted"], font=self.ui_font).pack(side="left", padx=(0, 6), pady=7)
        self.filter_exc_var = tk.StringVar()
        self.filter_exc_var.trace_add("write", lambda *_: self._schedule_refilter())
        exc_wrap, _ = _make_input(filter_bar, self.filter_exc_var, font=self.mono_small, width=15)
        exc_wrap.pack(side="left", fill="x", expand=True, padx=(0, 8), pady=6)

        self.filter_regex_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            filter_bar,
            text="正则",
            variable=self.filter_regex_var,
            command=self._apply_filter_now,
            bg=COLORS["surface_alt"],
            fg=COLORS["text_secondary"],
            selectcolor=COLORS["input_bg"],
            activebackground=COLORS["surface_alt"],
            activeforeground=COLORS["text"],
            font=self.ui_font,
        ).pack(side="left", padx=4)

        self.filter_icase_var = tk.BooleanVar(value=True)
        tk.Checkbutton(
            filter_bar,
            text="忽略大小写",
            variable=self.filter_icase_var,
            command=self._apply_filter_now,
            bg=COLORS["surface_alt"],
            fg=COLORS["text_muted"],
            selectcolor=COLORS["input_bg"],
            activebackground=COLORS["surface_alt"],
            activeforeground=COLORS["text"],
            font=self.ui_font,
        ).pack(side="left", padx=(2, 10))

        tk.Frame(parent, height=1, bg=COLORS["border"]).pack(fill="x")

        # Filter Bar Row 2: View Segments + Line Counter + Auto-scroll + Clear
        filter_bar2 = tk.Frame(parent, bg=COLORS["surface"])
        filter_bar2.pack(fill="x", pady=(0, 0))

        self.quick_mode_var = tk.StringVar(value="all")
        self._quick_mode_buttons: dict[str, tk.Radiobutton] = {}
        seg_wrap = tk.Frame(filter_bar2, bg=COLORS["bg"], highlightbackground=COLORS["border"], highlightthickness=1)
        seg_wrap.pack(side="left", padx=10, pady=6)

        for label, val in [("全部日志", "all"), ("仅看异常", "anomaly"), ("仅看监控", "watch")]:
            rb = tk.Radiobutton(
                seg_wrap,
                text=label,
                variable=self.quick_mode_var,
                value=val,
                command=self._on_quick_mode_changed,
                bg=COLORS["bg"],
                fg=COLORS["text_muted"],
                selectcolor=COLORS["accent"],
                activebackground=COLORS["surface_alt"],
                activeforeground=COLORS["text"],
                indicatoron=False,
                relief="flat",
                bd=0,
                padx=10,
                pady=3,
                font=self.ui_font,
                cursor="hand2",
            )
            rb.pack(side="left")
            self._quick_mode_buttons[val] = rb
        self._sync_quick_mode_styles()

        self.filter_err_lbl = tk.Label(filter_bar2, text="", bg=COLORS["surface"], fg=COLORS["red"], font=self.ui_font)
        self.filter_err_lbl.pack(side="left", padx=6)

        _make_button(filter_bar2, "清空", self.clear_logs, font=self.ui_font, variant="ghost", padx=9, pady=2).pack(side="right", padx=(4, 10), pady=5)

        self.autoscroll_var = tk.BooleanVar(value=True)
        tk.Checkbutton(
            filter_bar2,
            text="自动滚屏",
            variable=self.autoscroll_var,
            bg=COLORS["surface"],
            fg=COLORS["text_secondary"],
            selectcolor=COLORS["input_bg"],
            activebackground=COLORS["surface"],
            activeforeground=COLORS["text"],
            font=self.ui_font,
        ).pack(side="right", padx=6)

        self.line_count_lbl = tk.Label(
            filter_bar2,
            text="0 / 0 行",
            bg=COLORS["surface"],
            fg=COLORS["text_muted"],
            font=self.mono_small,
        )
        self.line_count_lbl.pack(side="right", padx=8)

        tk.Frame(parent, height=1, bg=COLORS["border"]).pack(fill="x")

        # Interactive Stdin Bar at bottom of terminal (pack BEFORE expanding term_frame)
        stdin_bar = tk.Frame(parent, bg=COLORS["surface_alt"])
        stdin_bar.pack(fill="x", side="bottom")
        tk.Frame(parent, height=1, bg=COLORS["border"]).pack(fill="x", side="bottom")
        tk.Label(stdin_bar, text="STDIN ›", bg=COLORS["surface_alt"], fg=COLORS["accent"], font=self.micro_font).pack(side="left", padx=(10, 6), pady=7)
        self.stdin_var = tk.StringVar()
        stdin_wrap, stdin_entry = _make_input(stdin_bar, self.stdin_var, font=self.mono_small)
        stdin_wrap.pack(side="left", fill="x", expand=True, padx=(0, 6), pady=6)
        stdin_entry.bind("<Return>", lambda _e: self._send_stdin())
        _make_button(stdin_bar, "发送", self._send_stdin, font=self.ui_font, variant="secondary", padx=12, pady=3).pack(side="left", padx=(0, 10), pady=6)

        # Terminal Output Text Widget
        term_frame = tk.Frame(parent, bg=COLORS["bg"])
        term_frame.pack(fill="both", expand=True)

        self.term_text = tk.Text(
            term_frame,
            bg=COLORS["bg"],
            fg=COLORS["text"],
            insertbackground=COLORS["accent"],
            selectbackground=COLORS["select_bg"],
            selectforeground=COLORS["text"],
            font=self.mono_font,
            wrap="none",
            undo=False,
            bd=0,
            padx=12,
            pady=10,
            spacing1=1,
            spacing3=2,
            state="disabled",
        )
        v_scroll = ttk.Scrollbar(term_frame, orient="vertical", command=self.term_text.yview, style="Dark.Vertical.TScrollbar")
        h_scroll = tk.Scrollbar(
            term_frame,
            orient="horizontal",
            command=self.term_text.xview,
            bg=COLORS["surface_alt"],
            troughcolor=COLORS["bg"],
            activebackground=COLORS["border_strong"],
            bd=0,
            highlightthickness=0,
        )
        self.term_text.configure(yscrollcommand=v_scroll.set, xscrollcommand=h_scroll.set)

        v_scroll.pack(side="right", fill="y")
        h_scroll.pack(side="bottom", fill="x")
        self.term_text.pack(side="left", fill="both", expand=True)

        # Text tags
        self.term_text.tag_configure("ts", foreground=COLORS["text_muted"])
        self.term_text.tag_configure("stdout", foreground=COLORS["text"])
        self.term_text.tag_configure("stderr", foreground="#ff9e9e")
        self.term_text.tag_configure("system", foreground=COLORS["accent"])
        self.term_text.tag_configure("anomaly", foreground=COLORS["red"], background=COLORS["red_bg"])
        self.term_text.tag_configure("watch", foreground=COLORS["amber"])
        self.term_text.tag_configure("flash_line", background=COLORS["flash_bg"])

        # Right-click context menu on terminal
        self.term_menu = tk.Menu(
            self.root,
            tearoff=0,
            bg=COLORS["surface_alt"],
            fg=COLORS["text"],
            activebackground=COLORS["accent"],
            activeforeground="#ffffff",
            bd=0,
        )
        self.term_menu.add_command(label="复制选中文本", command=self._copy_terminal_selection)
        self.term_menu.add_separator()
        self.term_menu.add_command(label="以此词条过滤 (包含)", command=lambda: self._use_selection_as_filter(exclude=False))
        self.term_menu.add_command(label="以此词条过滤 (排除)", command=lambda: self._use_selection_as_filter(exclude=True))
        self.term_menu.add_command(label="添加到词条监控", command=self._use_selection_as_watch)
        self.term_text.bind("<Button-3>", self._show_term_menu)

    def _build_right_panel(self, parent: tk.Frame) -> None:
        # --- Panel C: Bottom-Right Real-time Runtime & Progress Card (pack FIRST with side=bottom so always visible!) ---
        status_card = tk.Frame(parent, bg=COLORS["surface"], highlightbackground=COLORS["border"], highlightthickness=1)
        status_card.pack(fill="x", side="bottom", pady=(8, 0))

        tk.Frame(status_card, height=2, bg=COLORS["accent"]).pack(fill="x")

        top_status_row = tk.Frame(status_card, bg=COLORS["surface"])
        top_status_row.pack(fill="x", padx=14, pady=(10, 6))

        left_stat = tk.Frame(top_status_row, bg=COLORS["surface"])
        left_stat.pack(side="left", fill="y")
        tk.Label(left_stat, text="RUNTIME", bg=COLORS["surface"], fg=COLORS["text_muted"], font=self.micro_font, anchor="w").pack(anchor="w")
        self.status_badge_lbl = tk.Label(
            left_stat,
            text="● 空闲就绪",
            bg=COLORS["surface"],
            fg=COLORS["text_secondary"],
            font=self.ui_bold,
            anchor="w",
        )
        self.status_badge_lbl.pack(anchor="w", pady=(2, 0))

        self.timer_lbl = tk.Label(
            top_status_row,
            text="00:00:00.0",
            bg=COLORS["surface"],
            fg=COLORS["text"],
            font=(self.mono_font[0], 19, "bold"),
        )
        self.timer_lbl.pack(side="right")

        prog_row = tk.Frame(status_card, bg=COLORS["surface"])
        prog_row.pack(fill="x", padx=14, pady=(2, 6))

        self.prog_pct_lbl = tk.Label(
            prog_row,
            text="0.0%",
            width=7,
            anchor="e",
            bg=COLORS["surface"],
            fg=COLORS["accent"],
            font=(self.mono_font[0], 11, "bold"),
        )
        self.prog_pct_lbl.pack(side="right", padx=(10, 0))

        self.prog_canvas = tk.Canvas(
            prog_row,
            height=14,
            bg=COLORS["input_bg"],
            highlightthickness=1,
            highlightbackground=COLORS["border"],
            bd=0,
        )
        self.prog_canvas.pack(side="left", fill="x", expand=True)
        self.prog_canvas.bind("<Configure>", lambda _e: self._redraw_progress_bar())

        bottom_meta = tk.Frame(status_card, bg=COLORS["surface"])
        bottom_meta.pack(fill="x", padx=14, pady=(0, 12))

        self.prog_detail_lbl = tk.Label(
            bottom_meta,
            text="等待启动脚本",
            bg=COLORS["surface"],
            fg=COLORS["text_muted"],
            font=("Microsoft YaHei UI", 8),
            anchor="w",
        )
        self.prog_detail_lbl.pack(side="left", fill="x", expand=True)

        self.eta_lbl = tk.Label(
            bottom_meta,
            text="ETA --:--:--",
            bg=COLORS["surface"],
            fg=COLORS["text_secondary"],
            font=self.mono_small,
            anchor="e",
        )
        self.eta_lbl.pack(side="right")

        # Vertical split above status_card for Anomalies + Watch Monitors
        right_split = tk.PanedWindow(
            parent,
            orient="vertical",
            bg=COLORS["ground"],
            sashwidth=8,
            sashrelief="flat",
            bd=0,
        )
        right_split.pack(fill="both", expand=True)

        # --- Panel A: Anomaly Pin Area ---
        anomaly_card = tk.Frame(right_split, bg=COLORS["surface"], highlightbackground=COLORS["border"], highlightthickness=1)
        right_split.add(anomaly_card, stretch="always", minsize=150)

        anom_hdr = tk.Frame(anomaly_card, bg=COLORS["surface_alt"])
        anom_hdr.pack(fill="x")
        tk.Label(anom_hdr, text="ANOMALIES", bg=COLORS["red_bg"], fg=COLORS["red"], font=self.micro_font, padx=6, pady=2).pack(side="left", padx=(10, 8), pady=7)
        self.anom_title_lbl = tk.Label(
            anom_hdr,
            text="异常自动保留 (0)",
            bg=COLORS["surface_alt"],
            fg=COLORS["text"],
            font=self.ui_bold,
        )
        self.anom_title_lbl.pack(side="left")

        _make_button(anom_hdr, "清空", self._clear_anomalies, font=self.ui_font, variant="ghost", padx=8, pady=2).pack(side="right", padx=(4, 10), pady=5)
        _make_button(anom_hdr, "规则设置", self._open_anomaly_rules, font=self.ui_font, variant="secondary", padx=9, pady=2).pack(side="right", pady=5)

        tk.Frame(anomaly_card, height=1, bg=COLORS["border"]).pack(fill="x")

        anom_body = tk.Frame(anomaly_card, bg=COLORS["bg"])
        anom_body.pack(fill="both", expand=True)

        self.anom_text = tk.Text(
            anom_body,
            bg=COLORS["bg"],
            fg=COLORS["text"],
            selectbackground=COLORS["select_bg"],
            selectforeground=COLORS["text"],
            font=self.mono_small,
            wrap="word",
            height=10,
            bd=0,
            padx=10,
            pady=8,
            spacing1=2,
            spacing3=3,
            state="disabled",
            cursor="hand2",
        )
        anom_scroll = ttk.Scrollbar(anom_body, orient="vertical", command=self.anom_text.yview, style="Dark.Vertical.TScrollbar")
        self.anom_text.configure(yscrollcommand=anom_scroll.set)
        anom_scroll.pack(side="right", fill="y")
        self.anom_text.pack(side="left", fill="both", expand=True)

        self.anom_text.tag_configure("anom_meta", foreground=COLORS["text_muted"])
        self.anom_text.tag_configure("anom_rule", foreground=COLORS["red"], background=COLORS["red_bg"])
        self.anom_text.tag_configure("anom_line", foreground="#ffdede")
        self.anom_text.bind("<Double-1>", self._on_anomaly_click)

        tk.Frame(anomaly_card, height=1, bg=COLORS["border"]).pack(fill="x")
        tk.Label(
            anomaly_card,
            text="双击异常条目可快速定位并高亮左侧终端对应行",
            bg=COLORS["surface"],
            fg=COLORS["text_muted"],
            font=("Microsoft YaHei UI", 8),
            anchor="w",
        ).pack(fill="x", padx=10, pady=4)

        # --- Panel B: Custom Watch Monitors ---
        watch_card = tk.Frame(right_split, bg=COLORS["surface"], highlightbackground=COLORS["border"], highlightthickness=1)
        right_split.add(watch_card, stretch="always", minsize=170)

        watch_hdr = tk.Frame(watch_card, bg=COLORS["surface_alt"])
        watch_hdr.pack(fill="x")
        tk.Label(watch_hdr, text="WATCH", bg=COLORS["accent_bg"], fg=COLORS["accent"], font=self.micro_font, padx=6, pady=2).pack(side="left", padx=(10, 8), pady=7)
        tk.Label(
            watch_hdr,
            text="自定义词条监控",
            bg=COLORS["surface_alt"],
            fg=COLORS["text"],
            font=self.ui_bold,
        ).pack(side="left")

        _make_button(watch_hdr, "删除", self._delete_watch_selected, font=self.ui_font, variant="danger", padx=8, pady=2).pack(side="right", padx=(4, 10), pady=5)
        _make_button(watch_hdr, "重置计数", self._reset_watch_stats, font=self.ui_font, variant="ghost", padx=8, pady=2).pack(side="right", pady=5)

        tk.Frame(watch_card, height=1, bg=COLORS["border"]).pack(fill="x")

        # Inline Add Watch Row (pack fixed right-side controls first so button never clips)
        add_watch = tk.Frame(watch_card, bg=COLORS["surface"])
        add_watch.pack(fill="x", padx=10, pady=(8, 4))

        _make_button(add_watch, "+ 监控", self._add_watch_from_inputs, font=self.ui_bold, variant="primary", padx=10, pady=3).pack(side="right")

        self.watch_regex_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            add_watch,
            text="正则",
            variable=self.watch_regex_var,
            bg=COLORS["surface"],
            fg=COLORS["text_muted"],
            selectcolor=COLORS["input_bg"],
            activebackground=COLORS["surface"],
            activeforeground=COLORS["text"],
            font=("Microsoft YaHei UI", 8),
        ).pack(side="right", padx=(2, 4))

        self.watch_thresh_var = tk.StringVar()
        thr_wrap, _ = _make_input(add_watch, self.watch_thresh_var, font=self.mono_small, width=6, fg=COLORS["amber"])
        thr_wrap.pack(side="right", padx=(0, 4))

        self.watch_name_var = tk.StringVar()
        name_wrap, _ = _make_input(add_watch, self.watch_name_var, font=self.ui_font, width=7)
        name_wrap.pack(side="right", padx=(0, 5))

        self.watch_pat_var = tk.StringVar()
        pat_wrap, e_pat = _make_input(add_watch, self.watch_pat_var, font=self.mono_small, width=10)
        pat_wrap.pack(side="left", fill="x", expand=True, padx=(0, 5))
        e_pat.bind("<Return>", lambda _e: self._add_watch_from_inputs())

        tk.Label(
            watch_card,
            text="词条 / 正则（自动提取后置数值）  ·  别名（选填）  ·  阈值如 >150",
            bg=COLORS["surface"],
            fg=COLORS["text_muted"],
            font=("Microsoft YaHei UI", 8),
            anchor="w",
        ).pack(fill="x", padx=10, pady=(0, 6))

        # Watch table
        watch_tbl_frame = tk.Frame(watch_card, bg=COLORS["bg"], highlightbackground=COLORS["border"], highlightthickness=1)
        watch_tbl_frame.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        w_cols = ("name", "latest", "hits", "stats", "status")
        self.watch_tree = ttk.Treeview(watch_tbl_frame, columns=w_cols, show="headings", height=4)
        self.watch_tree.heading("name", text="监控词条")
        self.watch_tree.heading("latest", text="当前值")
        self.watch_tree.heading("hits", text="次数")
        self.watch_tree.heading("stats", text="最小 / 最大 / 均值")
        self.watch_tree.heading("status", text="状态")

        self.watch_tree.column("name", width=95, anchor="w")
        self.watch_tree.column("latest", width=66, anchor="e")
        self.watch_tree.column("hits", width=46, anchor="e")
        self.watch_tree.column("stats", width=168, anchor="center")
        self.watch_tree.column("status", width=74, anchor="center")

        w_scroll = ttk.Scrollbar(watch_tbl_frame, orient="vertical", command=self.watch_tree.yview, style="Dark.Vertical.TScrollbar")
        self.watch_tree.configure(yscrollcommand=w_scroll.set)
        w_scroll.pack(side="right", fill="y")
        self.watch_tree.pack(side="left", fill="both", expand=True)

        self.watch_tree.tag_configure("alert", foreground=COLORS["red"], background=COLORS["red_bg"])
        self.watch_tree.tag_configure("active", foreground=COLORS["green"])
        self.watch_tree.bind("<Double-1>", self._on_watch_double_click)

    def _sync_quick_mode_styles(self) -> None:
        current = self.quick_mode_var.get()
        for val, rb in self._quick_mode_buttons.items():
            if val == current:
                rb.configure(bg=COLORS["accent"], fg="#ffffff", selectcolor=COLORS["accent"])
            else:
                rb.configure(bg=COLORS["bg"], fg=COLORS["text_muted"], selectcolor=COLORS["accent"])

    def _on_quick_mode_changed(self) -> None:
        self._sync_quick_mode_styles()
        self._apply_filter_now()

    def _bind_shortcuts(self) -> None:
        self.root.bind("<F5>", lambda _e: self._on_run_or_resume_clicked())
        self.root.bind("<Shift-F5>", lambda _e: self.stop_run())
        self.root.bind("<Control-f>", lambda _e: self.filter_inc_entry.focus_set())
        self.root.bind("<Control-comma>", lambda _e: self._open_settings())

    # ------------------------------------------------------------------ #
    # Actions & Process Execution
    # ------------------------------------------------------------------ #
    def _browse_script(self) -> None:
        path = filedialog.askopenfilename(
            title="选择自动化压测脚本或可执行程序",
            filetypes=[
                ("所有支持脚本", "*.py *.bat *.cmd *.ps1 *.exe *.sh"),
                ("Python 脚本", "*.py"),
                ("批处理/PowerShell", "*.bat *.cmd *.ps1"),
                ("所有文件", "*.*"),
            ],
        )
        if not path:
            return
        folder = os.path.dirname(path)
        fname = os.path.basename(path)
        if folder:
            self.cwd_var.set(folder)
        ext = os.path.splitext(path)[1].lower()
        rel = f".\\{fname}" if " " not in fname else f'".\\{fname}"'
        if ext == ".py":
            self.cmd_var.set(f"python {rel}")
        elif ext == ".ps1":
            self.cmd_var.set(f"powershell -ExecutionPolicy Bypass -File {rel}")
        else:
            self.cmd_var.set(rel)

    def _browse_cwd(self) -> None:
        initial = self.cwd_var.get().strip() or os.getcwd()
        folder = filedialog.askdirectory(
            title="选择脚本执行工作目录",
            initialdir=initial if os.path.isdir(initial) else os.getcwd(),
        )
        if folder:
            self.cwd_var.set(folder)

    def _on_run_or_resume_clicked(self) -> None:
        if self.run_status == "paused" and self._paused_runner_snapshot is not None:
            self.resume_run()
        else:
            self.start_run()

    def start_run(self) -> None:
        if self.runner.is_running:
            return
        cmd = self.cmd_var.get().strip()
        if not cmd:
            messagebox.showwarning("提示", "请输入要执行的压测命令或脚本路径。")
            return

        cwd = self.cwd_var.get().strip()
        if cwd and not os.path.isdir(cwd):
            messagebox.showerror("工作目录不存在", f"找不到工作目录:\n{cwd}")
            return

        try:
            repeat = int(self.repeat_var.get())
            if repeat < 1:
                repeat = 1
        except ValueError:
            repeat = 1
            self.repeat_var.set("1")

        if cmd not in self.cmd_history:
            self.cmd_history.insert(0, cmd)
            self.cmd_history = self.cmd_history[:15]
            self.cmd_combo["values"] = self.cmd_history

        self._paused_runner_snapshot = None
        self._clear_session_checkpoint()
        self.repeat_count = repeat
        self.current_run_idx = 1
        self.current_run_pct = 0.0
        self.overall_pct = 0.0
        self.base_elapsed = 0.0
        self.last_elapsed = 0.0
        self.run_start_monotonic = time.monotonic()
        self.run_status = "running"
        self.progress_detail = f"启动中... (循环 1/{self.repeat_count})" if self.repeat_count > 1 else "正在运行..."
        self.anomaly_detector.reset_state()

        _set_button_state(self.btn_run, "disabled", text="▶ 运行 (F5)")
        _set_button_state(self.btn_pause, "normal")
        _set_button_state(self.btn_stop, "normal")
        self._append_system_line(f"工作目录: {cwd or os.getcwd()}")
        self._append_system_line(f"开始执行: {cmd} (循环次数: {self.repeat_count})")

        self.runner.start(command=cmd, repeat_count=self.repeat_count, cwd=cwd or None)

    def pause_run(self) -> None:
        if not self.runner.is_running:
            return
        snap = self.runner.pause(detach=False)
        self._drain_pending_events_sync()
        if self.run_start_monotonic is not None:
            self.base_elapsed += time.monotonic() - self.run_start_monotonic
            self.run_start_monotonic = None
        self.last_elapsed = self.base_elapsed
        self._paused_runner_snapshot = snap
        self.run_status = "paused"
        self.progress_detail = f"已暂停 ({self.overall_pct:.1f}%)"
        _set_button_state(self.btn_run, "normal", text="▶ 继续 (F5)")
        _set_button_state(self.btn_pause, "disabled")
        _set_button_state(self.btn_stop, "normal")
        self._append_system_line("进程已暂停，退出应用也可保留当前进度，点击「▶ 继续 (F5)」恢复执行。")
        self._drain_pending_events_sync()
        self._save_session_checkpoint()

    def resume_run(self) -> None:
        if self.runner.is_running or not self._paused_runner_snapshot:
            return
        snap = self._paused_runner_snapshot
        ok = self.runner.resume_from_snapshot(snap)
        self._drain_pending_events_sync()
        if ok:
            self._paused_runner_snapshot = None
            self.run_start_monotonic = time.monotonic()
            self.run_status = "running"
            self.progress_detail = (
                f"已恢复运行 (轮次 {self.current_run_idx}/{self.repeat_count})"
                if self.repeat_count > 1
                else "已恢复运行..."
            )
            _set_button_state(self.btn_run, "disabled", text="▶ 运行 (F5)")
            _set_button_state(self.btn_pause, "normal")
            _set_button_state(self.btn_stop, "normal")
            self._append_system_line("已恢复进程，继续上次进度运行...")
            self._clear_session_checkpoint()
        else:
            self._paused_runner_snapshot = None
            self.run_status = "idle"
            _set_button_state(self.btn_run, "normal", text="▶ 运行 (F5)")
            _set_button_state(self.btn_pause, "disabled")
            _set_button_state(self.btn_stop, "disabled")
            self._append_system_line("原暂停进程已不在运行，已保留历史日志与进度，点击「▶ 运行 (F5)」可重新启动。")
            self._clear_session_checkpoint()

    def stop_run(self) -> None:
        if not self.runner.is_running and self.run_status != "paused":
            return
        was_paused = self.run_status == "paused"
        self._append_system_line("正在停止进程...")
        self.runner.stop()
        if was_paused:
            self._paused_runner_snapshot = None
            self.run_start_monotonic = None
            self.run_status = "stopped"
            self.progress_detail = "已手动停止"
            _set_button_state(self.btn_run, "normal", text="▶ 运行 (F5)")
            _set_button_state(self.btn_pause, "disabled")
            _set_button_state(self.btn_stop, "disabled")
            self._clear_session_checkpoint()

    def _send_stdin(self) -> None:
        text = self.stdin_var.get()
        if not self.runner.is_running:
            return
        if self.runner.send_stdin(text):
            self._append_system_line(f"STDIN << {text}")
            self.stdin_var.set("")

    def _append_system_line(self, message: str) -> None:
        self.event_queue.put({
            "type": "line",
            "stream": "system",
            "text": f"[StressTerm] {message}",
        })

    # ------------------------------------------------------------------ #
    # Event Processing & Rendering
    # ------------------------------------------------------------------ #
    def _drain_pending_events_sync(self, max_batch: int = 5000) -> None:
        processed = 0
        watch_dirty = False

        while processed < max_batch:
            try:
                ev = self.event_queue.get_nowait()
            except queue.Empty:
                break
            processed += 1
            etype = ev.get("type")

            if etype == "line":
                w_hit = self._handle_log_line(ev["stream"], ev["text"])
                if w_hit:
                    watch_dirty = True
            elif etype == "run_start":
                self.current_run_idx = ev["run_idx"]
                self.current_run_pct = 0.0
                if self.repeat_count > 1:
                    self._append_system_line(f"--- 开始第 {self.current_run_idx}/{self.repeat_count} 轮压测 ---")
                    self._recompute_overall_progress()
            elif etype == "run_end":
                rc = ev["returncode"]
                if rc != 0:
                    self._handle_log_line("stderr", f"[EXIT_CODE] 第 {ev['run_idx']} 轮退出码非零: {rc}", force_anomaly="EXIT_CODE")
                self.current_run_pct = 100.0
                self._recompute_overall_progress()
            elif etype == "finished":
                if self.run_start_monotonic is not None:
                    self.last_elapsed = self.base_elapsed + (time.monotonic() - self.run_start_monotonic)
                self.base_elapsed = self.last_elapsed
                self.run_start_monotonic = None
                self._paused_runner_snapshot = None
                stopped = ev["stopped"]
                rc = ev["returncode"]
                _set_button_state(self.btn_run, "normal", text="▶ 运行 (F5)")
                _set_button_state(self.btn_pause, "disabled")
                _set_button_state(self.btn_stop, "disabled")
                self._clear_session_checkpoint()
                if stopped:
                    self.run_status = "stopped"
                    self.progress_detail = "已手动停止"
                elif rc != 0 or len(self.anomaly_entries) > 0:
                    self.run_status = "error" if rc != 0 else "done"
                    if rc == 0:
                        self.overall_pct = 100.0
                    self.progress_detail = f"执行结束 (退出码 {rc}, 异常 {len(self.anomaly_entries)} 条)"
                else:
                    self.run_status = "done"
                    self.overall_pct = 100.0
                    self.progress_detail = "全部完成 (退出码 0)"
                self._append_system_line(self.progress_detail)

        if watch_dirty:
            self._refresh_watch_table()

    def _drain_events(self) -> None:
        self._drain_pending_events_sync(max_batch=400)
        self._drain_after_id = self.root.after(40, self._drain_events)

    def _handle_log_line(self, stream: str, raw_text: str, force_anomaly: str = "") -> bool:
        clean_text = strip_ansi(raw_text)
        ts = now_timestamp()
        line_no = self.next_line_no
        self.next_line_no += 1

        if force_anomaly:
            is_anom, anom_rule = True, force_anomaly
        elif stream == "system":
            is_anom, anom_rule = False, ""
        else:
            is_anom, anom_rule = self.anomaly_detector.check(clean_text, stream)

        matched_watches: list[str] = []
        if stream != "system":
            for w in self.watch_rules:
                if w.process_line(clean_text, line_no):
                    matched_watches.append(w.name)

            prog = parse_progress(clean_text)
            if prog is not None:
                cur, total, pct = prog
                self.current_run_pct = pct
                if cur is not None and total is not None:
                    if self.repeat_count > 1:
                        self.progress_detail = f"轮次 {self.current_run_idx}/{self.repeat_count} · 进度 {cur}/{total}"
                    else:
                        self.progress_detail = f"执行进度 {cur} / {total}"
                else:
                    self.progress_detail = f"轮次 {self.current_run_idx}/{self.repeat_count} · {pct:.1f}%"
                self._recompute_overall_progress()

        entry = LogEntry(
            line_no=line_no,
            timestamp=ts,
            stream=stream,
            text=clean_text,
            is_anomaly=is_anom,
            anomaly_rule=anom_rule,
            matched_watches=matched_watches,
        )

        self.log_entries.append(entry)
        if len(self.log_entries) > self.max_log_entries:
            drop = len(self.log_entries) - self.max_log_entries
            del self.log_entries[:drop]

        if is_anom:
            self.anomaly_entries.append(entry)
            self._append_anomaly_widget(entry)

        if self.filter_config.matches(entry):
            self._append_terminal_widget(entry)
            self.visible_count += 1

        self.line_count_lbl.configure(text=f"{self.visible_count} / {len(self.log_entries)} 行")
        return bool(matched_watches)

    def _append_terminal_widget(self, entry: LogEntry) -> None:
        self.term_text.configure(state="normal")
        start_idx = self.term_text.index("end-1c")
        row_num = int(start_idx.split(".")[0])
        self.line_to_text_row[entry.line_no] = row_num

        prefix = f"[{entry.timestamp}] #{entry.line_no:<5d} "
        self.term_text.insert("end", prefix, ("ts",))

        if entry.is_anomaly:
            tag = "anomaly"
        elif entry.stream == "system":
            tag = "system"
        elif entry.matched_watches:
            tag = "watch"
        elif entry.stream == "stderr":
            tag = "stderr"
        else:
            tag = "stdout"

        self.term_text.insert("end", entry.text + "\n", (tag,))
        if self.autoscroll_var.get():
            self.term_text.see("end")
        self.term_text.configure(state="disabled")

    def _append_anomaly_widget(self, entry: LogEntry) -> None:
        self.anom_title_lbl.configure(
            text=f"异常自动保留 ({len(self.anomaly_entries)})",
            fg=COLORS["red"] if len(self.anomaly_entries) > 0 else COLORS["text"],
        )
        self.anom_text.configure(state="normal")
        start_idx = self.anom_text.index("end-1c")
        anom_row = int(start_idx.split(".")[0])
        self.anomaly_line_map[anom_row] = entry.line_no

        self.anom_text.insert("end", f"[{entry.timestamp}] #{entry.line_no} ", ("anom_meta",))
        self.anom_text.insert("end", f" {entry.anomaly_rule} ", ("anom_rule",))
        self.anom_text.insert("end", f" {entry.text}\n", ("anom_line",))
        self.anom_text.see("end")
        self.anom_text.configure(state="disabled")

    def _on_anomaly_click(self, _event) -> None:
        idx = self.anom_text.index("current")
        anom_row = int(idx.split(".")[0])
        line_no = self.anomaly_line_map.get(anom_row)
        if line_no is None:
            return
        self._jump_to_log_line(line_no)

    def _jump_to_log_line(self, line_no: int) -> None:
        row = self.line_to_text_row.get(line_no)
        if row is None:
            self.quick_mode_var.set("all")
            self._sync_quick_mode_styles()
            self.filter_inc_var.set("")
            self.filter_exc_var.set("")
            self._apply_filter_now()
            row = self.line_to_text_row.get(line_no)
        if row is None:
            return
        self.autoscroll_var.set(False)
        self.term_text.configure(state="normal")
        self.term_text.tag_remove("flash_line", "1.0", "end")
        self.term_text.tag_add("flash_line", f"{row}.0", f"{row}.end")
        self.term_text.see(f"{row}.0")
        self.term_text.configure(state="disabled")

    # ------------------------------------------------------------------ #
    # Filtering
    # ------------------------------------------------------------------ #
    def _schedule_refilter(self) -> None:
        if self._filter_after_id is not None:
            self.root.after_cancel(self._filter_after_id)
        self._filter_after_id = self.root.after(180, self._apply_filter_now)

    def _apply_filter_now(self) -> None:
        self._filter_after_id = None
        self._sync_quick_mode_styles()
        self.filter_config.include_text = self.filter_inc_var.get().strip()
        self.filter_config.exclude_text = self.filter_exc_var.get().strip()
        self.filter_config.is_regex = self.filter_regex_var.get()
        self.filter_config.ignore_case = self.filter_icase_var.get()
        self.filter_config.quick_mode = self.quick_mode_var.get()

        err = self.filter_config.compile()
        self.filter_err_lbl.configure(text=err)
        if err:
            return

        self.term_text.configure(state="normal")
        self.term_text.delete("1.0", "end")
        self.line_to_text_row.clear()
        self.visible_count = 0

        for entry in self.log_entries:
            if self.filter_config.matches(entry):
                row_num = int(self.term_text.index("end-1c").split(".")[0])
                self.line_to_text_row[entry.line_no] = row_num
                prefix = f"[{entry.timestamp}] #{entry.line_no:<5d} "
                self.term_text.insert("end", prefix, ("ts",))
                if entry.is_anomaly:
                    tag = "anomaly"
                elif entry.stream == "system":
                    tag = "system"
                elif entry.matched_watches:
                    tag = "watch"
                elif entry.stream == "stderr":
                    tag = "stderr"
                else:
                    tag = "stdout"
                self.term_text.insert("end", entry.text + "\n", (tag,))
                self.visible_count += 1

        if self.autoscroll_var.get():
            self.term_text.see("end")
        self.term_text.configure(state="disabled")
        self.line_count_lbl.configure(text=f"{self.visible_count} / {len(self.log_entries)} 行")

    def clear_logs(self) -> None:
        self.log_entries.clear()
        self.line_to_text_row.clear()
        self.visible_count = 0
        self.term_text.configure(state="normal")
        self.term_text.delete("1.0", "end")
        self.term_text.configure(state="disabled")
        self.line_count_lbl.configure(text="0 / 0 行")

    def _clear_anomalies(self) -> None:
        self.anomaly_entries.clear()
        self.anomaly_line_map.clear()
        self.anom_title_lbl.configure(text="异常自动保留 (0)", fg=COLORS["text"])
        self.anom_text.configure(state="normal")
        self.anom_text.delete("1.0", "end")
        self.anom_text.configure(state="disabled")

    # ------------------------------------------------------------------ #
    # Custom Watch Entries
    # ------------------------------------------------------------------ #
    def _add_watch_from_inputs(self) -> None:
        pat = self.watch_pat_var.get().strip()
        if not pat:
            return
        name = self.watch_name_var.get().strip() or pat
        thresh = self.watch_thresh_var.get().strip()
        is_regex = self.watch_regex_var.get()

        rule = WatchRule(name=name, pattern=pat, is_regex=is_regex, ignore_case=True, threshold=thresh)
        try:
            rule.compile()
        except Exception as exc:
            messagebox.showerror("监控词条无效", f"正则表达式有误:\n{exc}")
            return

        for entry in self.log_entries:
            if entry.stream != "system" and rule.process_line(entry.text, entry.line_no):
                if rule.name not in entry.matched_watches:
                    entry.matched_watches.append(rule.name)

        self.watch_rules.append(rule)
        self.watch_pat_var.set("")
        self.watch_name_var.set("")
        self.watch_thresh_var.set("")
        self._refresh_watch_table()

    def _refresh_watch_table(self) -> None:
        selected = set(self.watch_tree.selection())
        self.watch_tree.delete(*self.watch_tree.get_children())
        for idx, w in enumerate(self.watch_rules):
            if w.min_val is not None and w.max_val is not None and w.avg_val is not None:
                stats_str = f"{w.min_val:g} / {w.max_val:g} / {w.avg_val:.1f}"
            else:
                stats_str = "-"

            if w.alert_active:
                status_str = f"告警 {w.threshold}"
                tags = ("alert",)
            elif w.hits > 0:
                status_str = "监控中"
                tags = ("active",)
            else:
                status_str = "等待"
                tags = ()

            iid = str(idx)
            self.watch_tree.insert(
                "",
                "end",
                iid=iid,
                values=(w.name, w.latest_raw, w.hits, stats_str, status_str),
                tags=tags,
            )
            if iid in selected:
                self.watch_tree.selection_add(iid)

    def _delete_watch_selected(self) -> None:
        sel = self.watch_tree.selection()
        if not sel:
            return
        for iid in sorted((int(x) for x in sel), reverse=True):
            if 0 <= iid < len(self.watch_rules):
                del self.watch_rules[iid]
        self._refresh_watch_table()

    def _reset_watch_stats(self) -> None:
        for w in self.watch_rules:
            w.reset_stats()
        self._refresh_watch_table()

    def _on_watch_double_click(self, _event) -> None:
        sel = self.watch_tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.watch_rules):
            rule = self.watch_rules[idx]
            self.filter_regex_var.set(rule.is_regex)
            self.filter_inc_var.set(rule.pattern)
            self._apply_filter_now()

    # ------------------------------------------------------------------ #
    # Context Menu Helpers
    # ------------------------------------------------------------------ #
    def _show_term_menu(self, event) -> None:
        try:
            self.term_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.term_menu.grab_release()

    def _get_selected_text(self) -> str:
        try:
            return self.term_text.get("sel.first", "sel.last").strip()
        except tk.TclError:
            return ""

    def _copy_terminal_selection(self) -> None:
        txt = self._get_selected_text()
        if txt:
            self.root.clipboard_clear()
            self.root.clipboard_append(txt)

    def _use_selection_as_filter(self, exclude: bool) -> None:
        txt = self._get_selected_text()
        if not txt:
            return
        if exclude:
            self.filter_exc_var.set(txt)
        else:
            self.filter_inc_var.set(txt)
        self._apply_filter_now()

    def _use_selection_as_watch(self) -> None:
        txt = self._get_selected_text()
        if not txt:
            return
        self.watch_pat_var.set(txt)
        self.watch_name_var.set(txt[:16])
        self.watch_regex_var.set(False)
        self._add_watch_from_inputs()

    # ------------------------------------------------------------------ #
    # Progress & Timer (Bottom-Right Corner)
    # ------------------------------------------------------------------ #
    def _recompute_overall_progress(self) -> None:
        if self.repeat_count <= 1:
            self.overall_pct = max(0.0, min(100.0, self.current_run_pct))
        else:
            completed_runs = max(0, self.current_run_idx - 1)
            self.overall_pct = max(
                0.0,
                min(100.0, ((completed_runs + self.current_run_pct / 100.0) / self.repeat_count) * 100.0),
            )

    def _tick_status_clock(self) -> None:
        if self.run_start_monotonic is not None:
            elapsed = self.base_elapsed + (time.monotonic() - self.run_start_monotonic)
        else:
            elapsed = self.last_elapsed

        self.timer_lbl.configure(text=format_duration(elapsed))

        if self.run_status == "running":
            if len(self.anomaly_entries) > 0:
                self.status_badge_lbl.configure(text=f"● 运行中 · 异常 {len(self.anomaly_entries)}", fg=COLORS["amber"])
            else:
                self.status_badge_lbl.configure(text="● 运行中", fg=COLORS["green"])
        elif self.run_status == "paused":
            self.status_badge_lbl.configure(text="⏸ 已暂停 · 进度已保留", fg=COLORS["amber"])
        elif self.run_status == "error":
            self.status_badge_lbl.configure(text="● 异常结束", fg=COLORS["red"])
        elif self.run_status == "stopped":
            self.status_badge_lbl.configure(text="● 已停止", fg=COLORS["amber"])
        elif self.run_status == "done":
            self.status_badge_lbl.configure(text="● 执行完成", fg=COLORS["green"])
        else:
            self.status_badge_lbl.configure(text="● 空闲就绪", fg=COLORS["text_secondary"])

        self.prog_pct_lbl.configure(
            text=f"{self.overall_pct:.1f}%",
            fg=COLORS["green"] if self.overall_pct >= 100.0 and self.run_status == "done" else COLORS["accent"],
        )
        self.prog_detail_lbl.configure(text=self.progress_detail)

        if self.run_status == "running" and 0.5 < self.overall_pct < 100.0 and elapsed > 0.5:
            eta_sec = elapsed * (100.0 - self.overall_pct) / self.overall_pct
            self.eta_lbl.configure(text=f"ETA ~{format_duration(eta_sec)[:-2]}")
        elif self.overall_pct >= 100.0:
            self.eta_lbl.configure(text="ETA 00:00:00")
        else:
            self.eta_lbl.configure(text="ETA --:--:--")

        self._pulse_phase = (self._pulse_phase + 1) % 20
        self._redraw_progress_bar()
        self._clock_after_id = self.root.after(100, self._tick_status_clock)

    def _redraw_progress_bar(self) -> None:
        c = self.prog_canvas
        w = max(10, c.winfo_width())
        h = max(10, c.winfo_height())
        c.delete("all")

        c.create_rectangle(0, 0, w, h, fill=COLORS["input_bg"], outline="")

        pct = max(0.0, min(100.0, self.overall_pct))
        if self.run_status == "error":
            fill_color = COLORS["red"]
        elif pct >= 100.0 and self.run_status == "done":
            fill_color = COLORS["green"]
        else:
            fill_color = COLORS["accent"]

        if self.run_status == "running" and pct == 0.0:
            seg_w = max(40, int(w * 0.22))
            x0 = int((w - seg_w) * (self._pulse_phase / 19.0))
            c.create_rectangle(x0, 1, x0 + seg_w, h - 1, fill=COLORS["accent"], outline="")
        elif pct > 0:
            fill_w = max(2, int((w - 2) * (pct / 100.0)))
            c.create_rectangle(1, 1, 1 + fill_w, h - 1, fill=fill_color, outline="")

    # ------------------------------------------------------------------ #
    # Config, Session & Report Persistence
    # ------------------------------------------------------------------ #
    def _open_settings(self) -> None:
        SettingsDialog(
            self.root,
            auto_pause_on_exit=self.auto_pause_on_exit,
            max_log_entries=self.max_log_entries,
            github_url=self.github_url,
            on_open_anomaly_rules=self._open_anomaly_rules,
            on_save=self._apply_settings,
        )

    def _apply_settings(self, auto_pause: bool, max_logs: int, github_url: str) -> None:
        self.auto_pause_on_exit = auto_pause
        self.max_log_entries = max_logs
        self.github_url = github_url

    def _open_anomaly_rules(self) -> None:
        AnomalyRulesDialog(
            self.root,
            self.anomaly_detector.rules,
            on_save=lambda new_rules: self.anomaly_detector.set_rules(new_rules),
        )

    def _build_config_dict(self) -> dict:
        return {
            "command": self.cmd_var.get(),
            "cwd": self.cwd_var.get(),
            "repeat": self.repeat_var.get(),
            "auto_pause_on_exit": self.auto_pause_on_exit,
            "max_log_entries": self.max_log_entries,
            "github_url": self.github_url,
            "anomaly_rules": [r.to_dict() for r in self.anomaly_detector.rules],
            "watch_rules": [w.to_dict() for w in self.watch_rules],
            "filter": {
                "include": self.filter_inc_var.get(),
                "exclude": self.filter_exc_var.get(),
                "is_regex": self.filter_regex_var.get(),
                "ignore_case": self.filter_icase_var.get(),
            },
        }

    def _save_config_dialog(self) -> None:
        path = filedialog.asksaveasfilename(
            title="保存压测终端配置",
            initialfile=DEFAULT_CONFIG_FILE,
            defaultextension=".json",
            filetypes=[("JSON 配置文件", "*.json")],
        )
        if not path:
            return
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self._build_config_dict(), f, ensure_ascii=False, indent=2)
        self._append_system_line(f"配置已保存到: {path}")

    def _load_config_silent(self) -> None:
        if not self.config_path:
            self.watch_rules = [
                WatchRule(name="延迟(ms)", pattern="latency", is_regex=False, threshold=">150"),
                WatchRule(name="QPS", pattern="qps", is_regex=False, threshold=""),
                WatchRule(name="温度(C)", pattern="temp", is_regex=False, threshold=">85"),
            ]
            for w in self.watch_rules:
                w.compile()
            self._refresh_watch_table()
            return

        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if data.get("command"):
                    self.cmd_var.set(data["command"])
                if data.get("cwd"):
                    self.cwd_var.set(data["cwd"])
                if data.get("repeat"):
                    self.repeat_var.set(str(data["repeat"]))
                if "auto_pause_on_exit" in data:
                    self.auto_pause_on_exit = bool(data["auto_pause_on_exit"])
                if data.get("max_log_entries"):
                    try:
                        self.max_log_entries = max(1000, int(data["max_log_entries"]))
                    except (TypeError, ValueError):
                        pass
                if data.get("github_url"):
                    self.github_url = str(data["github_url"])
                if isinstance(data.get("anomaly_rules"), list):
                    self.anomaly_detector.set_rules([AnomalyRule.from_dict(x) for x in data["anomaly_rules"]])
                if isinstance(data.get("watch_rules"), list):
                    self.watch_rules = [WatchRule.from_dict(x) for x in data["watch_rules"]]
                    for w in self.watch_rules:
                        w.compile()
                    self._refresh_watch_table()
                return
            except Exception:
                pass

        self.watch_rules = [
            WatchRule(name="延迟(ms)", pattern="latency", is_regex=False, threshold=">150"),
            WatchRule(name="QPS", pattern="qps", is_regex=False, threshold=""),
            WatchRule(name="温度(C)", pattern="temp", is_regex=False, threshold=">85"),
        ]
        for w in self.watch_rules:
            w.compile()
        self._refresh_watch_table()

    def _export_report(self) -> None:
        path = filedialog.asksaveasfilename(
            title="导出压测报告",
            initialfile=f"stress_report_{time.strftime('%Y%m%d_%H%M%S')}.txt",
            defaultextension=".txt",
            filetypes=[("文本报告", "*.txt"), ("日志文件", "*.log")],
        )
        if not path:
            return
        elapsed = (
            self.base_elapsed + (time.monotonic() - self.run_start_monotonic)
            if self.run_start_monotonic is not None
            else self.last_elapsed
        )
        lines = [
            "================ StressTerm 压测报告 ================",
            f"命令: {self.cmd_var.get()}",
            f"运行时间: {format_duration(elapsed)}",
            f"执行进度: {self.overall_pct:.1f}% ({self.progress_detail})",
            f"总日志行数: {len(self.log_entries)} | 异常数: {len(self.anomaly_entries)}",
            "",
            "--- 词条监控汇总 ---",
        ]
        for w in self.watch_rules:
            avg_s = f"{w.avg_val:.2f}" if w.avg_val is not None else "-"
            min_s = f"{w.min_val:g}" if w.min_val is not None else "-"
            max_s = f"{w.max_val:g}" if w.max_val is not None else "-"
            lines.append(
                f"  [{w.name}] 最新={w.latest_raw} | 命中={w.hits} | 最小={min_s} 最大={max_s} 均值={avg_s} | 告警={w.alert_active}"
            )
        lines.extend(["", "--- 异常自动保留记录 ---"])
        for a in self.anomaly_entries:
            lines.append(f"  [{a.timestamp}] #{a.line_no} [{a.anomaly_rule}] {a.text}")
        lines.extend(["", "--- 完整终端日志 ---"])
        for e in self.log_entries:
            lines.append(f"[{e.timestamp}] #{e.line_no} {e.text}")

        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        self._append_system_line(f"压测报告已导出至: {path}")

    def _save_session_checkpoint(self) -> None:
        if not self.session_path:
            return
        payload = {
            "state": "paused",
            "command": self.cmd_var.get(),
            "cwd": self.cwd_var.get(),
            "repeat_count": self.repeat_count,
            "current_run_idx": self.current_run_idx,
            "current_run_pct": self.current_run_pct,
            "overall_pct": self.overall_pct,
            "progress_detail": self.progress_detail,
            "elapsed_sec": self.last_elapsed,
            "next_line_no": self.next_line_no,
            "runner_snapshot": self._paused_runner_snapshot,
            "watch_stats": [
                {"pattern": w.pattern, "name": w.name, "stats": w.stats_to_dict()}
                for w in self.watch_rules
            ],
            "log_entries": [e.to_dict() for e in self.log_entries[-10000:]],
            "anomaly_entries": [a.to_dict() for a in self.anomaly_entries],
        }
        try:
            with open(self.session_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
        except Exception:
            pass

    def _clear_session_checkpoint(self) -> None:
        if self.session_path and os.path.exists(self.session_path):
            try:
                os.remove(self.session_path)
            except OSError:
                pass

    def _restore_session_on_startup(self) -> None:
        if self._session_restored:
            return
        self._session_restored = True
        if self._restore_after_id is not None:
            try:
                self.root.after_cancel(self._restore_after_id)
            except Exception:
                pass
            self._restore_after_id = None
        if not self.session_path or not os.path.exists(self.session_path):
            return
        try:
            with open(self.session_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return

        if data.get("state") != "paused":
            return

        if data.get("command"):
            self.cmd_var.set(str(data["command"]))
        if data.get("cwd"):
            self.cwd_var.set(str(data["cwd"]))
        self.repeat_count = max(1, int(data.get("repeat_count", 1)))
        self.repeat_var.set(str(self.repeat_count))
        self.current_run_idx = max(1, int(data.get("current_run_idx", 1)))
        self.current_run_pct = float(data.get("current_run_pct", 0.0))
        self.overall_pct = float(data.get("overall_pct", 0.0))
        self.progress_detail = str(data.get("progress_detail", "恢复上次进度"))
        self.base_elapsed = float(data.get("elapsed_sec", 0.0))
        self.last_elapsed = self.base_elapsed
        self.next_line_no = max(1, int(data.get("next_line_no", 1)))

        saved_stats = data.get("watch_stats", [])
        for w in self.watch_rules:
            for s in saved_stats:
                if s.get("pattern") == w.pattern and s.get("name") == w.name:
                    w.load_stats_from_dict(s.get("stats", {}))
                    break
        self._refresh_watch_table()

        self.log_entries = [LogEntry.from_dict(x) for x in data.get("log_entries", [])]
        self.anomaly_entries = [LogEntry.from_dict(x) for x in data.get("anomaly_entries", [])]
        self._apply_filter_now()
        for a in self.anomaly_entries:
            self._append_anomaly_widget(a)

        snap = data.get("runner_snapshot")
        if snap and self.runner.resume_from_snapshot(snap):
            self._paused_runner_snapshot = None
            self.run_start_monotonic = time.monotonic()
            self.run_status = "running"
            _set_button_state(self.btn_run, "disabled", text="▶ 运行 (F5)")
            _set_button_state(self.btn_pause, "normal")
            _set_button_state(self.btn_stop, "normal")
            self._append_system_line(
                f"已自动继续上次暂停的进程（已用时 {format_duration(self.base_elapsed)}，当前进度 {self.overall_pct:.1f}%）。"
            )
            self._clear_session_checkpoint()
        else:
            self._drain_pending_events_sync()
            self._paused_runner_snapshot = None
            self.run_status = "idle"
            _set_button_state(self.btn_run, "normal", text="▶ 运行 (F5)")
            _set_button_state(self.btn_pause, "disabled")
            _set_button_state(self.btn_stop, "disabled")
            self._append_system_line(
                f"已恢复上次日志与进度 ({self.overall_pct:.1f}%)，原进程已结束，点击「▶ 运行 (F5)」可重新启动。"
            )
            self._clear_session_checkpoint()

    def _cancel_scheduled_callbacks(self) -> None:
        for attr in ("_drain_after_id", "_clock_after_id", "_restore_after_id", "_filter_after_id"):
            cid = getattr(self, attr, None)
            if cid is not None:
                try:
                    self.root.after_cancel(cid)
                except Exception:
                    pass
                setattr(self, attr, None)

    def _on_close(self) -> None:
        self._cancel_scheduled_callbacks()
        if self.runner.is_running and self.auto_pause_on_exit:
            snap = self.runner.pause(detach=True)
            self._drain_pending_events_sync()
            if self.run_start_monotonic is not None:
                self.base_elapsed += time.monotonic() - self.run_start_monotonic
                self.run_start_monotonic = None
            self.last_elapsed = self.base_elapsed
            self._paused_runner_snapshot = snap
            self.run_status = "paused"
            self._save_session_checkpoint()
        elif self.runner.is_running:
            self.runner.stop()
            self._clear_session_checkpoint()
        elif self.run_status == "paused" and self._paused_runner_snapshot is not None:
            self._save_session_checkpoint()
        else:
            self._clear_session_checkpoint()

        if self.config_path:
            try:
                with open(self.config_path, "w", encoding="utf-8") as f:
                    json.dump(self._build_config_dict(), f, ensure_ascii=False, indent=2)
            except Exception:
                pass
        self.root.destroy()


def run_app(initial_cmd: str = "", initial_cwd: str = "", autorun: bool = False) -> None:
    _enable_hidpi()
    root = tk.Tk()
    StressTerminalApp(root, initial_cmd=initial_cmd, initial_cwd=initial_cwd, autorun=autorun)
    root.mainloop()

"""app.py — Tkinter 界面。

单一文件列表 + 四个结果板块（升频检查 / 规则检查 / 转换 / BPM 检测）。
文件只需在一个地方添加/清空；选中后点“检查选中”才会运行升频与规则检查；
转换板块展示同一份选中列表，用同一批文件进行转换。

界面层基于内置 clam 主题自绘配色，支持浅色 / 深色一键切换；不引入第三方 UI 依赖。
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

import analyzer
import audio_preview
import bpm
import compliance
import converter
import i18n
import netease

try:
    from tkinterdnd2 import COPY as DND_COPY, DND_FILES, TkinterDnD
    _HAS_DND = True
except Exception:  # noqa: BLE001
    DND_COPY = "copy"
    DND_FILES = "DND_Files"
    TkinterDnD = None
    _HAS_DND = False

AUDIO_EXTS = {
    ".mp3", ".ogg", ".oga", ".flac", ".wav", ".m4a", ".aac",
    ".opus", ".wma", ".aiff", ".aif", ".alac", ".ape", ".wv", ".tta", ".mka",
}

# 状态枚举 -> 文案键
STATUS_KEY = {
    compliance.RuleStatus.PASS: "status_pass",
    compliance.RuleStatus.FAIL: "status_fail",
    compliance.RuleStatus.UNKNOWN: "status_unknown",
}
OVERALL_KEY = {
    compliance.OverallStatus.COMPLIANT: "overall_compliant",
    compliance.OverallStatus.NON_COMPLIANT: "overall_noncompliant",
    compliance.OverallStatus.NEEDS_REVIEW: "overall_review",
}
VERDICT_KEY = {
    analyzer.UpsampleVerdict.STANDARD_RATE: "verdict_standard",
    analyzer.UpsampleVerdict.SUSPECTED_44_OR_LOWER: "verdict_suspect44",
    analyzer.UpsampleVerdict.SUSPECTED_48: "verdict_suspect48",
    analyzer.UpsampleVerdict.NO_EVIDENCE: "verdict_no_evidence",
    analyzer.UpsampleVerdict.UNCERTAIN: "verdict_uncertain",
}
OVERALL_TAG = {
    compliance.OverallStatus.COMPLIANT: "ov_compliant",
    compliance.OverallStatus.NON_COMPLIANT: "ov_noncompliant",
    compliance.OverallStatus.NEEDS_REVIEW: "ov_review",
}

# BPM 失败类型 -> 界面文案键
BPM_ERROR_KEYS = {
    "missing": "bpm_err_missing",
    "probe": "bpm_err_probe",
    "ffmpeg": "bpm_err_ffmpeg",
    "decode": "bpm_err_decode",
    "empty": "bpm_err_empty",
    "too_short": "bpm_err_too_short",
    "unknown": "bpm_err_unknown",
}
BPM_ERRORS_WITH_DETAIL = {"probe", "ffmpeg", "decode", "unknown"}

# 音频下载失败类型 -> 界面文案键
DL_ERROR_KEYS = {
    "empty": "dl_err_empty",
    "invalid_link": "dl_err_invalid_link",
    "network": "dl_err_network",
    "api": "dl_err_api",
    "no_url": "dl_err_no_url",
    "cancelled": "dl_err_cancelled",
    "write": "dl_err_write",
    "http": "dl_err_http",
    "missing": "dl_err_preview_missing",
    "ffmpeg": "dl_err_preview_ffmpeg",
    "decode": "dl_err_preview_decode",
    "unsupported": "dl_err_preview_unsupported",
}
DL_ACTIVE_STATES = {"pending", "fetching", "downloading"}
DL_DONE_STATES = {"done", "trial"}

# 下载音质（顺序与网易云接口 level 对应，默认 Hi-Res）
DL_LEVELS = (
    ("standard", "dl_level_standard"),
    ("higher", "dl_level_higher"),
    ("exhigh", "dl_level_exhigh"),
    ("lossless", "dl_level_lossless"),
    ("hires", "dl_level_hires"),
    ("jyeffect", "dl_level_jyeffect"),
    ("sky", "dl_level_sky"),
    ("jymaster", "dl_level_jymaster"),
)
DEFAULT_DL_LEVEL_INDEX = 4
DL_LEVEL_LABEL_KEYS = {code: key for code, key in DL_LEVELS}

# --------------------------------------------------------------------------- 主题
THEMES = {
    "light": {
        "bg": "#F3F5F9",
        "surface": "#FFFFFF",
        "surface_alt": "#F7F9FC",
        "border": "#E2E8F0",
        "text": "#1E293B",
        "muted": "#64748B",
        "accent": "#2563EB",
        "accent_hover": "#1D4ED8",
        "accent_fg": "#FFFFFF",
        "selection": "#DBEAFE",
        "drop_bg": "#E8F1FF",
        "success": "#16A34A",
        "warning": "#D97706",
        "danger": "#DC2626",
        "success_bg": "#E7F6EC",
        "warning_bg": "#FDF1E0",
        "danger_bg": "#FCE9E9",
        "highlight_bg": "#FDE68A",
        "highlight_fg": "#78350F",
        "chart_bg": "#FFFFFF",
        "chart_grid": "#EDF1F7",
        "chart_curve": "#2563EB",
        "chart_fill": "#DBEAFE",
        "ref_line": "#DC2626",
        "cutoff_line": "#16A34A",
        "input_bg": "#FFFFFF",
        "disabled": "#9CA3AF",
        "grad_start": "#FADCE9",
        "grad_end": "#F4A9C7",
        "grad_fg": "#8A1C4A",
    },
    "dark": {
        "bg": "#16181D",
        "surface": "#1E2128",
        "surface_alt": "#242832",
        "border": "#303645",
        "text": "#E6E9EF",
        "muted": "#8B93A3",
        "accent": "#4C8DFF",
        "accent_hover": "#6AA1FF",
        "accent_fg": "#FFFFFF",
        "selection": "#2A3F63",
        "drop_bg": "#22344F",
        "success": "#3FB950",
        "warning": "#D29922",
        "danger": "#F85149",
        "success_bg": "#12351F",
        "warning_bg": "#3A2A0F",
        "danger_bg": "#3A1618",
        "highlight_bg": "#4A3B10",
        "highlight_fg": "#FDE68A",
        "chart_bg": "#191C23",
        "chart_grid": "#2A2F3A",
        "chart_curve": "#4C8DFF",
        "chart_fill": "#1F3A66",
        "ref_line": "#F85149",
        "cutoff_line": "#3FB950",
        "input_bg": "#262B36",
        "disabled": "#5B6372",
        "grad_start": "#F7C6DC",
        "grad_end": "#F09CBE",
        "grad_fg": "#6E1638",
    },
}


def _system_prefers_dark() -> bool:
    """Windows 下跟随系统应用深色模式；失败或非 Windows 默认浅色。"""
    if os.name != "nt":
        return False
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        )
        value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        winreg.CloseKey(key)
        return value == 0
    except Exception:
        return False


def _enable_dpi_awareness():
    """高分屏下让 Tk 文本保持清晰；必须在创建 Tk 根窗口之前调用。"""
    if os.name != "nt":
        return
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


# --------------------------------------------------------------------------- 工具
def fmt_sr(sr: int) -> str:
    k = sr / 1000.0
    if abs(k - round(k)) < 1e-9:
        return f"{int(round(k))} kHz"
    return f"{k:.1f} kHz"


def declared_spec(info: analyzer.MediaInfo) -> str:
    sr = fmt_sr(info.sample_rate)
    if info.lossless:
        s = f"{info.codec.upper()} {sr}"
        if info.bit_depth:
            s += f" / {info.bit_depth}bit"
        return s
    return f"{info.codec.upper()} {sr} / {info.avg_bitrate_kbps:.0f} kbps"


def scan_folder(folder: Path) -> list[Path]:
    out: list[Path] = []
    for root, _dirs, files in os.walk(folder):
        for name in files:
            p = Path(root) / name
            if p.suffix.lower() in AUDIO_EXTS:
                out.append(p)
    return sorted(out)


def collect_drop_paths(items) -> list[Path]:
    """把拖放事件中的路径拆分为可加入列表的音频文件（文件夹会递归扫描）。"""
    out: list[Path] = []
    for item in items:
        s = str(item).strip()
        if not s:
            continue
        p = Path(s)
        if p.is_dir():
            out.extend(scan_folder(p))
        elif p.is_file() and p.suffix.lower() in AUDIO_EXTS:
            out.append(p)
    return out


def add_files_dialog(parent, title: str, filetypes) -> list[Path]:
    sel = filedialog.askopenfilenames(parent=parent, title=title, filetypes=filetypes)
    return [Path(s) for s in sel]


def add_folder_dialog(parent, title: str) -> list[Path]:
    folder = filedialog.askdirectory(parent=parent, title=title)
    if not folder:
        return []
    return scan_folder(Path(folder))


def _open_path(p: Path, error_title: str = "打开失败"):
    try:
        if os.name == "nt":
            os.startfile(str(p))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)])
    except OSError as exc:
        messagebox.showerror(error_title, str(exc))


def _safe_resolve(p: Path) -> str:
    try:
        return str(p.resolve())
    except OSError:
        return str(p)


def _config_dir() -> Path:
    """配置目录：Windows 用 %APPDATA%，其余用 ~/.audio_check_tool。"""
    if os.name == "nt" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "AudioCheckTool"
    return Path.home() / ".audio_check_tool"


def _config_file() -> Path:
    """文件列表持久化位置。"""
    return _config_dir() / "files.json"


def _settings_file() -> Path:
    """界面设置持久化位置（保存语言选择）。"""
    return _config_dir() / "settings.json"


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json_atomic(path: Path, data) -> None:
    """先写临时文件再替换，避免写入中断损坏配置。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def load_saved_files() -> list[Path]:
    """读取上次退出前保存的文件列表，跳过已丢失或非音频文件。"""
    data = _read_json(_config_file(), [])
    if not isinstance(data, list):
        return []
    out: list[Path] = []
    for s in data:
        if not isinstance(s, str):
            continue
        p = Path(s)
        if p.is_file() and p.suffix.lower() in AUDIO_EXTS:
            out.append(p)
    return out


def save_files(paths: list[Path]) -> None:
    """把当前文件列表写入配置；先写临时文件再替换，避免损坏。"""
    _write_json_atomic(_config_file(), [str(p) for p in paths])


def load_saved_language() -> str:
    """读取上次选择的界面语言；缺失或无效时回退到默认语言。"""
    data = _read_json(_settings_file(), {})
    lang = data.get("lang") if isinstance(data, dict) else None
    return lang if lang in i18n.LANGS else i18n.DEFAULT_LANG


def save_language(lang: str) -> None:
    """保存语言选择；合并已有设置，写入失败时不影响界面继续切换。"""
    if lang not in i18n.LANGS:
        return
    try:
        data = _read_json(_settings_file(), {})
        if not isinstance(data, dict):
            data = {}
        data["lang"] = lang
        _write_json_atomic(_settings_file(), data)
    except OSError:
        pass


def default_download_dir() -> Path:
    """默认音频下载目录（仅作为输入框初始值，不会自动创建）。"""
    return Path.home() / "Music" / "OsuAudioCheck"


def load_saved_download_dir() -> str:
    """读取上次使用的音频下载目录；缺失或无效时返回空字符串。"""
    data = _read_json(_settings_file(), {})
    value = data.get("download_dir") if isinstance(data, dict) else None
    return value if isinstance(value, str) else ""


def save_download_dir(folder: str) -> None:
    """保存音频下载目录；写入失败不影响当前下载。"""
    try:
        data = _read_json(_settings_file(), {})
        if not isinstance(data, dict):
            data = {}
        data["download_dir"] = str(folder)
        _write_json_atomic(_settings_file(), data)
    except OSError:
        pass


def _mix_hex(c1: str, c2: str, t: float) -> str:
    """按比例混合两个 #RRGGBB 颜色（t=0 取 c1，t=1 取 c2）。"""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(a, b))


def _fmt_size(num_bytes: int) -> str:
    if num_bytes >= 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.1f} MB"
    if num_bytes >= 1024:
        return f"{num_bytes / 1024:.0f} KB"
    return f"{num_bytes} B"


def _fmt_duration(seconds: float) -> str:
    total = max(0, int(round(float(seconds or 0))))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _fmt_clock(seconds: float) -> str:
    """预览进度时间（向下取整，避免尚未播完就显示总时长）。"""
    total = max(0, int(float(seconds or 0)))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _reveal_in_explorer(path: Path) -> None:
    """在系统文件管理器中显示文件（Windows 下选中该文件）。"""
    path = Path(path)
    if os.name == "nt":
        subprocess.Popen(["explorer", "/select,", str(path)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(path)])
    else:
        while not path.is_dir() and path.parent != path:
            path = path.parent
        subprocess.Popen(["xdg-open", str(path)])


class IconButton(tk.Canvas):
    """轻量 Canvas 图标按钮（播放 / 暂停 / 重播），支持禁用、悬停与提示。"""

    SIZE = 34

    def __init__(self, parent, icon: str, command, tooltip: str = "",
                 family: str = "Segoe UI"):
        super().__init__(parent, width=self.SIZE, height=self.SIZE,
                         highlightthickness=0, bd=0, cursor="hand2",
                         takefocus=1)
        self._icon = icon
        self._command = command
        self._tooltip_text = tooltip
        self._family = family
        self._theme = THEMES["light"]
        self._enabled = True
        self._hover = False
        self._tip_after = None
        self._tip_win = None
        self.bind("<Button-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<KeyPress-space>", lambda _e: self._invoke())
        self.bind("<KeyPress-Return>", lambda _e: self._invoke())
        self.bind("<Destroy>", self._on_destroy, add="+")
        self._draw()

    def set_enabled(self, enabled: bool):
        enabled = bool(enabled)
        if enabled == self._enabled:
            return
        self._enabled = enabled
        self.configure(cursor="hand2" if enabled else "")
        self._draw()

    def set_tooltip(self, text: str):
        self._tooltip_text = text

    def apply_theme(self, theme: dict):
        self._theme = theme
        self._draw()

    def _draw(self):
        self.delete("all")
        p = self._theme
        self.configure(bg=p["surface"])
        size = self.SIZE
        if not self._enabled:
            border, fill, fg = p["border"], p["surface"], p["disabled"]
        elif self._hover:
            border, fill, fg = p["accent"], p["selection"], p["text"]
        else:
            border, fill, fg = p["border"], p["surface_alt"], p["text"]
        self.create_oval(2, 2, size - 2, size - 2, fill=fill, outline=border, width=1)
        if self._icon == "play":
            self.create_polygon(13, 10, 13, 24, 25, 17, fill=fg, outline=fg)
        elif self._icon == "pause":
            self.create_rectangle(11, 10, 15, 24, fill=fg, outline="")
            self.create_rectangle(19, 10, 23, 24, fill=fg, outline="")
        elif self._icon == "replay":
            self.create_arc(9, 9, 25, 25, start=45, extent=275, style="arc",
                            outline=fg, width=2.4)
            self.create_polygon(21, 7, 27, 12, 20, 13, fill=fg, outline=fg)

    def _on_press(self, _event):
        if self._enabled:
            self.focus_set()

    def _on_release(self, event):
        if not self._enabled:
            return
        if 0 <= event.x <= self.SIZE and 0 <= event.y <= self.SIZE:
            self._invoke()

    def _invoke(self):
        self._hide_tip()
        if self._enabled:
            self._command()

    def _on_enter(self, _event):
        self._hover = True
        self._draw()
        self._schedule_tip()

    def _on_leave(self, _event):
        self._hover = False
        self._draw()
        self._hide_tip()

    def _schedule_tip(self):
        if not self._tooltip_text:
            return
        self._tip_after = self.after(450, self._show_tip)

    def _show_tip(self):
        self._tip_after = None
        if not self._tooltip_text or self._tip_win is not None:
            return
        try:
            win = tk.Toplevel(self)
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            tk.Label(win, text=self._tooltip_text, bg="#1E293B", fg="#FFFFFF",
                     padx=7, pady=3, font=(self._family, 9)).pack()
            win.update_idletasks()
            x = self.winfo_rootx() + self.winfo_width() // 2 - win.winfo_reqwidth() // 2
            y = self.winfo_rooty() + self.winfo_height() + 4
            win.geometry(f"+{max(0, x)}+{max(0, y)}")
            self._tip_win = win
        except tk.TclError:
            self._tip_win = None

    def _hide_tip(self):
        if self._tip_after is not None:
            try:
                self.after_cancel(self._tip_after)
            except tk.TclError:
                pass
            self._tip_after = None
        if self._tip_win is not None:
            try:
                self._tip_win.destroy()
            except tk.TclError:
                pass
            self._tip_win = None

    def _on_destroy(self, _event):
        self._hide_tip()


class SliderBar(tk.Canvas):
    """下载页预览用的水平滑条（播放进度 / 音量），自绘并支持鼠标拖拽与主题。"""

    HEIGHT = 22
    PAD = 8

    def __init__(self, parent, command=None, on_change=None, width=120,
                 family: str = "Segoe UI"):
        super().__init__(parent, width=width, height=self.HEIGHT,
                         highlightthickness=0, bd=0, cursor="hand2", takefocus=1)
        self._command = command
        self._on_change = on_change
        self._family = family
        self._req_width = int(width)
        self._value = 0.0
        self._enabled = True
        self._dragging = False
        self._hover = False
        self._press_value = 0.0
        self._theme = THEMES["light"]
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Button-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<KeyPress-Left>", lambda _e: self._nudge(-0.05))
        self.bind("<KeyPress-Right>", lambda _e: self._nudge(0.05))
        self.bind("<KeyPress-Home>", lambda _e: self._nudge_to(0.0))
        self.bind("<KeyPress-End>", lambda _e: self._nudge_to(1.0))
        self._draw()

    def get(self) -> float:
        return self._value

    def is_dragging(self) -> bool:
        return self._dragging

    def set_enabled(self, enabled: bool):
        enabled = bool(enabled)
        if enabled == self._enabled:
            return
        self._enabled = enabled
        if not enabled:
            self._dragging = False
            self._hover = False
        self.configure(cursor="hand2" if enabled else "")
        self._draw()

    def apply_theme(self, theme: dict):
        self._theme = theme
        self._draw()

    def set_value(self, value: float):
        """由程序更新显示位置，不触发回调。"""
        try:
            v = float(value)
        except (TypeError, ValueError):
            v = 0.0
        v = max(0.0, min(1.0, v))
        if abs(v - self._value) < 1e-5:
            return
        self._value = v
        self._draw()

    def _apply(self, value: float, notify: bool):
        v = max(0.0, min(1.0, float(value)))
        changed = abs(v - self._value) >= 1e-5
        self._value = v
        self._draw()
        if changed and notify and self._on_change is not None:
            self._on_change(v)

    def _width(self) -> int:
        try:
            w = self.winfo_width()
        except tk.TclError:
            w = self._req_width
        return max(self._req_width, w, self.PAD * 2 + 2)

    def _x_to_value(self, x: float) -> float:
        x0 = self.PAD
        x1 = self._width() - self.PAD
        if x1 <= x0:
            return 0.0
        return max(0.0, min(1.0, (float(x) - x0) / float(x1 - x0)))

    def _draw(self):
        self.delete("all")
        p = self._theme
        w, h = self._width(), self.HEIGHT
        self.configure(bg=p["surface"])
        x0, x1 = self.PAD, w - self.PAD
        cy = h // 2
        self.create_line(x0, cy, x1, cy, fill=p["border"], width=4, capstyle="round")
        tx = x0 + (x1 - x0) * self._value
        if self._enabled and 0.0 < self._value <= 1.0:
            self.create_line(x0, cy, max(x0, tx), cy, fill=p["accent"], width=4,
                             capstyle="round")
        r = 6 if (self._hover or self._dragging) else 5
        thumb = p["accent"] if self._enabled else p["disabled"]
        self.create_oval(tx - r, cy - r, tx + r, cy + r, fill=thumb,
                         outline=p["surface"], width=2)

    def _on_press(self, event):
        if not self._enabled:
            return
        self.focus_set()
        self._dragging = True
        self._press_value = self._value
        self._apply(self._x_to_value(event.x), notify=True)

    def _on_drag(self, event):
        if not self._enabled or not self._dragging:
            return
        self._apply(self._x_to_value(event.x), notify=True)

    def _on_release(self, event):
        if not self._enabled or not self._dragging:
            return
        self._dragging = False
        self._apply(self._x_to_value(event.x), notify=True)
        self._draw()
        if abs(self._value - self._press_value) >= 1e-5 and self._command is not None:
            self._command(self._value)

    def _nudge(self, delta: float):
        if not self._enabled:
            return
        self._nudge_to(self._value + delta)

    def _nudge_to(self, value: float):
        if not self._enabled:
            return
        v = max(0.0, min(1.0, float(value)))
        if abs(v - self._value) < 1e-5:
            return
        self._apply(v, notify=True)
        if self._command is not None:
            self._command(v)

    def _on_enter(self, _event):
        self._hover = True
        self._draw()

    def _on_leave(self, _event):
        self._hover = False
        self._draw()


# 输入框右键菜单键 -> 触发的 Tk 虚拟事件（「全选」单独处理）
ENTRY_MENU_EVENTS = {
    "entry_menu_cut": "<<Cut>>",
    "entry_menu_copy": "<<Copy>>",
    "entry_menu_paste": "<<Paste>>",
    "entry_menu_select_all": "",
}
ENTRY_MENU_KEYS = tuple(ENTRY_MENU_EVENTS)


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.queue: "queue.Queue[tuple]" = queue.Queue()
        self.lang = load_saved_language()
        self._env_error = ""
        self.env_warning = ""
        self.checking = False
        self.converting = False
        self._last_spectrum = None

        root.title("OsuAudioCheckTool")
        root.geometry("1200x780")
        root.minsize(1330, 900)
        self._set_window_icon()

        self.family = self._pick_font_family()
        self.font_base = (self.family, 10)
        self.font_bold = (self.family, 10, "bold")
        self.font_title = (self.family, 15, "bold")
        self.font_section = (self.family, 11, "bold")
        self.font_small = (self.family, 8)
        self.font_mono = ("Consolas", 9)

        self.theme_name = "dark" if _system_prefers_dark() else "light"
        self.p = THEMES[self.theme_name]
        self.style = ttk.Style(root)
        try:
            self.style.theme_use("clam")
        except tk.TclError:
            pass

        self.ffmpeg_ok, self.missing_encoders = self._check_env()
        self.env_warning = self._env_warning_text()

        self.files: dict[str, Path] = {}       # iid -> Path
        self.cache: dict[str, dict] = {}       # iid -> {info, spec, report, error, ...}
        # 语言无关的行状态：切换语言时据此重新渲染表格文字
        self.file_status: dict[str, str] = {}  # iid -> unchecked / checked / failed
        self.ups_state: dict[str, str] = {}    # iid -> pending / done / error
        self.comp_state: dict[str, str] = {}   # iid -> pending / done / error
        self.conv_rows: dict[str, dict] = {}   # iid -> {state, message}
        self.bpm_rows: dict[str, list[tuple[int, int]] | None] = {}  # iid -> (tempo, count) 列表，None 表示分析失败
        self.bpm_offsets: dict[str, list[tuple[int, int]]] = {}  # iid -> [(offset_ms, bpm), ...]
        self.bpm_pending: set[str] = set()      # 正在分析 BPM 的 iid
        self._bpm_offset_dlg = None
        self._bpm_offset_dlg_iid: str | None = None
        self._toast = None
        self._toast_after = None
        self._status_state: tuple[str, dict] = ("status_ready", {})
        self._drop_active = False
        self._drop_leave_job = None
        self._dnd_ok = False

        # 音频下载工具状态
        self.page = "main"
        self.dl_items: dict[str, dict] = {}
        self.dl_order: list[str] = []
        self.dl_running = False
        self._dl_preparing = False
        self._dl_cancel_event: threading.Event | None = None
        self._dl_total = 0
        self._dl_done = 0
        self._dl_ok = 0
        self._dl_failed = 0
        self._dl_skipped = 0
        self._dl_btn_hover = False
        self.preview = audio_preview.AudioPreview()
        self._preview_token = 0
        self._preview_preparing_token: int | None = None
        self._preview_playing_token: int | None = None
        self._preview_iid: str | None = None
        self._preview_wav: Path | None = None
        self._preview_duration = 0.0
        self._preview_offset = 0.0
        self._preview_started_at = 0.0
        self._preview_paused = False
        self._preview_after = None
        self._preview_tick_after = None
        self._preview_volume = 1.0
        self._preview_state: tuple[str, dict] = ("dl_preview_idle", {})
        self._dl_menu_iid: str | None = None
        self._dl_info_token = 0
        self._entry_menu_widget = None

        self._build_header()
        self._build_statusbar()
        self.main_page = ttk.Frame(self.root, style="TFrame")
        self.main_page.pack(fill="both", expand=True)
        self._build_toolbar()
        self._build_file_list()
        self._build_notebook()
        self._build_download_page()

        self._apply_theme()
        self._add_files(load_saved_files())
        self._refresh_dl_action_button()
        self._refresh_dl_preview_buttons()

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(80, self._poll)

    # ------------------------------------------------------------------ 窗口图标
    def _set_window_icon(self):
        """设置窗口左上角与任务栏图标；资源缺失或加载失败时保留 Tk 默认图标。"""
        assets = Path(__file__).resolve().parent / "assets"
        ico = assets / "app.ico"
        png = assets / "app.png"
        try:
            if os.name == "nt" and ico.is_file():
                # Windows 用多尺寸 ICO，标题栏 / 任务栏 / Alt+Tab 都清晰
                self.root.iconbitmap(str(ico))
            elif png.is_file():
                # 非 Windows 用 PNG；保存引用，避免 PhotoImage 被垃圾回收后图标消失
                self._icon_img = tk.PhotoImage(file=str(png))
                self.root.iconphoto(True, self._icon_img)
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ 多语言
    def t(self, key: str, **kwargs) -> str:
        return i18n.translate(self.lang, key, **kwargs)

    def _on_language_change(self, _event=None):
        label = self.lang_var.get()
        code = next((c for c in i18n.LANGS if i18n.LANG_LABELS[c] == label), None)
        if not code or code == self.lang:
            return
        old_auto = self.t("auto_word")
        self.lang = code
        save_language(code)
        self.env_warning = self._env_warning_text()
        self._retranslate(old_auto)

    def _retranslate(self, old_auto: str):
        """语言切换后刷新所有静态文案、表格行、详情区与图表标注。"""
        new_auto = self.t("auto_word")
        self.lang_var.set(i18n.LANG_LABELS[self.lang])
        self.subtitle_lbl.configure(text=self.t("subtitle"))
        self.lang_title_lbl.configure(text=self.t("language_label"))
        self.add_btn.configure(text=self.t("btn_add"))
        self.add_folder_btn.configure(text=self.t("btn_add_folder"))
        self.refresh_btn.configure(text=self.t("btn_refresh"))
        self.remove_btn.configure(text=self.t("btn_remove"))
        self.clear_btn.configure(text=self.t("btn_clear"))
        self.check_btn.configure(text=self.t("btn_check"))
        self.bpm_btn.configure(text=self.t("btn_bpm"))
        self.files_title_lbl.configure(text=self.t("files_title"))
        self.files_hint_lbl.configure(text=self.t("files_drop_hint"))
        self._set_columns(self.files_tree, ("col_filename", "col_path", "col_status"))
        self.notebook.tab(self.ups_tab, text=self.t("tab_upsample"))
        self.notebook.tab(self.comp_tab, text=self.t("tab_compliance"))
        self.notebook.tab(self.conv_tab, text=self.t("tab_convert"))
        self.notebook.tab(self.bpm_tab, text=self.t("tab_bpm"))
        self._set_columns(self.ups_tree, ("col_file", "col_audio_info", "col_bandwidth", "col_verdict"))
        self._set_columns(self.comp_tree, ("col_file", "col_format", "col_avg_bitrate",
                                           "col_sample_rate", "col_upcheck", "col_overall"))
        self._set_columns(self.conv_tree, ("col_file", "col_source_spec", "col_source_hints",
                                           "col_result", "col_output"))
        self.bpm_file_head.configure(text=self.t("col_bpm_file"))
        self.bpm_groups_head.configure(text=self.t("col_bpm_groups"))
        self.bpm_detail_head.configure(text=self.t("col_bpm_offset_detail"))
        self.spec_lbl.configure(text=self.t("spectrum_title"))
        self.out_settings_card.configure(text=self.t("settings_title"))
        self.out_label.configure(text=self.t("out_label"))
        self.out_hint_lbl.configure(text=self.t("out_hint"))
        self.browse_btn.configure(text=self.t("browse_btn"))
        self.open_btn.configure(text=self.t("open_btn"))
        self.fmt_label.configure(text=self.t("fmt_label"))
        self.sr_label.configure(text=self.t("sr_label"))
        self.br_label.configure(text=self.t("br_label"))
        self.auto_hint_lbl.configure(text=self.t("auto_hint"))
        self.start_btn.configure(text=self.t("start_btn"))

        # 下拉框里的“自动”随语言切换；已选的具体数值保持不变
        sr_choices = [new_auto, "48 kHz", "44.1 kHz", "32 kHz", "24 kHz",
                      "22.05 kHz", "16 kHz", "12 kHz", "11.025 kHz", "8 kHz"]
        self.sr_combo.configure(values=sr_choices)
        if self.sr_var.get() == old_auto:
            self.sr_var.set(new_auto)
        self.br_combo.configure(values=self._bitrate_options(self.fmt_var.get()))
        if self.br_var.get() == old_auto:
            self.br_var.set(new_auto)

        for iid in self.files_tree.get_children():
            self._render_file_row(iid)
        for iid in self.ups_tree.get_children():
            self._render_ups_row(iid)
        for iid in self.comp_tree.get_children():
            self._render_comp_row(iid)
        for iid in self.conv_tree.get_children():
            self._render_conv_row(iid)
        self._render_bpm_view()

        self._refresh_counts()
        self._refresh_status_text()
        self._update_env_indicator()
        self._refresh_theme_button()
        self.on_ups_select()
        self.on_comp_select()
        self.on_conv_select()
        self._refresh_bpm_offset_dialog()
        self._retranslate_download()

    def _retranslate_download(self):
        """刷新下载页静态文案与列表行（语言切换时调用）。"""
        self.dl_back_btn.configure(text=self.t("dl_back"))
        self.dl_title_lbl.configure(text=self.t("dl_title"))
        self.dl_sub_lbl.configure(text=self.t("dl_subtitle"))
        self.dl_link_lbl.configure(text=self.t("dl_link_label"))
        self.dl_link_hint_lbl.configure(text=self.t("dl_link_hint"))
        self.dl_folder_lbl.configure(text=self.t("dl_folder_label"))
        self.dl_browse_btn.configure(text=self.t("dl_browse"))
        self.dl_open_folder_btn.configure(text=self.t("dl_open_folder"))
        self.dl_cookie_lbl.configure(text=self.t("dl_cookie_label"))
        self.dl_cookie_hint_lbl.configure(text=self.t("dl_cookie_hint"))
        self.dl_quality_lbl.configure(text=self.t("dl_quality_select"))
        self.dl_quality_hint_lbl.configure(text=self.t("dl_quality_hint"))
        self._refresh_dl_level_options()
        self.dl_list_title_lbl.configure(text=self.t("dl_list_title"))
        self.dl_volume_lbl.configure(text=self.t("dl_volume"))
        self.dl_play_btn.set_tooltip(self.t("dl_play"))
        self.dl_pause_btn.set_tooltip(self.t("dl_pause"))
        self.dl_replay_btn.set_tooltip(self.t("dl_replay"))
        if hasattr(self, "dl_menu"):
            self.dl_menu.entryconfigure(0, label=self.t("dl_menu_view_info"))
            self.dl_menu.entryconfigure(1, label=self.t("dl_menu_open_explorer"))
        if hasattr(self, "entry_menu"):
            for idx, key in enumerate(ENTRY_MENU_KEYS):
                self.entry_menu.entryconfigure(idx, label=self.t(key))
        self._set_columns(self.dl_tree, (
            "dl_col_index", "dl_col_song", "dl_col_artist", "dl_col_status", "dl_col_progress",
        ))
        for iid in self.dl_order:
            self._render_dl_row(iid)
        self._refresh_dl_action_button()
        self._refresh_dl_count()
        self._refresh_dl_detail()
        self._refresh_dl_preview_label()
        self._refresh_dl_preview_buttons()
        self._draw_download_tool_button()

    def _refresh_dl_level_options(self):
        if not hasattr(self, "dl_level_box"):
            return
        idx = self.dl_level_box.current()
        if idx < 0:
            idx = DEFAULT_DL_LEVEL_INDEX
        values = [self.t(key) for _code, key in DL_LEVELS]
        self.dl_level_box.configure(values=values)
        self.dl_level_box.current(min(max(idx, 0), len(values) - 1))

    def _selected_dl_level(self) -> str:
        idx = self.dl_level_box.current() if hasattr(self, "dl_level_box") else DEFAULT_DL_LEVEL_INDEX
        if idx < 0 or idx >= len(DL_LEVELS):
            idx = DEFAULT_DL_LEVEL_INDEX
        return DL_LEVELS[idx][0]

    def _set_columns(self, tree: ttk.Treeview, keys) -> None:
        for col, key in zip(tree["columns"], keys):
            tree.heading(col, text=self.t(key))

    # ------------------------------------------------------------------ 主题
    def _pick_font_family(self) -> str:
        avail = set(tkfont.families(self.root))
        for name in ("Microsoft YaHei UI", "Segoe UI", "PingFang SC", "Noto Sans CJK SC"):
            if name in avail:
                return name
        return tkfont.nametofont("TkDefaultFont").actual("family")

    def _apply_theme(self):
        p = self.p
        s = self.style
        bg, surface, alt = p["bg"], p["surface"], p["surface_alt"]
        text, muted, border = p["text"], p["muted"], p["border"]

        self.root.configure(bg=bg)
        self.root.option_add("*TCombobox*Listbox.background", surface)
        self.root.option_add("*TCombobox*Listbox.foreground", text)
        self.root.option_add("*TCombobox*Listbox.selectBackground", p["selection"])
        self.root.option_add("*TCombobox*Listbox.selectForeground", text)
        self.root.option_add("*TCombobox*Listbox.font", self.font_base)

        s.configure(".", background=bg, foreground=text, font=self.font_base)
        s.configure("TFrame", background=bg)
        s.configure("Card.TFrame", background=surface, bordercolor=border,
                    lightcolor=border, darkcolor=border)
        s.configure("DropCard.TFrame", background=p["drop_bg"], bordercolor=p["accent"],
                    lightcolor=p["accent"], darkcolor=p["accent"])
        s.configure("TLabel", background=bg, foreground=text)
        s.configure("Card.TLabel", background=surface, foreground=text)
        s.configure("Sub.TLabel", background=bg, foreground=muted)
        s.configure("CardSub.TLabel", background=surface, foreground=muted)
        s.configure("DropCardSub.TLabel", background=p["drop_bg"], foreground=muted)
        s.configure("DropHint.TLabel", background=p["drop_bg"], foreground=p["accent"],
                    font=self.font_bold)
        s.configure("Title.TLabel", background=bg, foreground=text, font=self.font_title)
        s.configure("Section.TLabel", background=surface, foreground=text, font=self.font_section)
        s.configure("DropSection.TLabel", background=p["drop_bg"], foreground=p["accent"],
                    font=self.font_section)
        s.configure("CardHeading.TLabel", background=surface, foreground=muted, font=self.font_section)

        s.configure("TButton", padding=(12, 6), relief="solid", borderwidth=1,
                    background=surface, foreground=text, bordercolor=border,
                    font=self.font_base)
        s.map("TButton",
              background=[("active", alt), ("pressed", alt), ("disabled", surface)],
              foreground=[("disabled", p["disabled"])],
              bordercolor=[("active", p["accent"]), ("disabled", border)])
        s.configure("Accent.TButton", padding=(14, 7), relief="flat", borderwidth=0,
                    background=p["accent"], foreground=p["accent_fg"], font=self.font_bold)
        s.map("Accent.TButton",
              background=[("active", p["accent_hover"]), ("pressed", p["accent_hover"]),
                          ("disabled", border)],
              foreground=[("disabled", muted)])
        s.configure("Subtle.TButton", padding=(10, 6), relief="flat", borderwidth=0,
                    background=bg, foreground=muted, font=self.font_base)
        s.map("Subtle.TButton",
              background=[("active", alt), ("pressed", alt)],
              foreground=[("active", text), ("disabled", p["disabled"])])
        s.configure("Small.TButton", padding=(10, 3), relief="solid", borderwidth=1,
                    background=surface, foreground=text, bordercolor=border,
                    font=self.font_base)
        s.map("Small.TButton",
              background=[("active", alt), ("pressed", alt), ("disabled", surface)],
              foreground=[("disabled", p["disabled"])],
              bordercolor=[("active", p["accent"]), ("disabled", border)])

        s.configure("TNotebook", background=bg, borderwidth=0, tabmargins=(12, 0, 0, 0))
        s.configure("TNotebook.Tab", padding=(18, 9), font=self.font_base,
                    background=bg, foreground=muted, borderwidth=0)
        s.map("TNotebook.Tab",
              background=[("selected", surface), ("active", alt)],
              foreground=[("selected", p["accent"]), ("active", text)])

        s.configure("Treeview", background=surface, fieldbackground=surface,
                    foreground=text, rowheight=32, borderwidth=0, font=self.font_base)
        s.map("Treeview",
              background=[("selected", p["selection"])],
              foreground=[("selected", text)])
        s.configure("DropTree.Treeview", background=p["drop_bg"], fieldbackground=p["drop_bg"],
                    foreground=text, rowheight=32, borderwidth=0, font=self.font_base)
        s.map("DropTree.Treeview",
              background=[("selected", p["selection"])],
              foreground=[("selected", text)])
        s.configure("Treeview.Heading", background=surface, foreground=muted,
                    font=self.font_section, relief="flat", borderwidth=0, padding=(8, 8))
        s.map("Treeview.Heading", background=[("active", alt)])

        s.configure("TEntry", fieldbackground=p["input_bg"], foreground=text,
                    insertcolor=text, bordercolor=border, padding=5, relief="flat")
        s.map("TEntry", bordercolor=[("focus", p["accent"])])
        s.configure("TCombobox", fieldbackground=p["input_bg"], background=surface,
                    foreground=text, arrowcolor=muted, bordercolor=border, padding=5,
                    relief="flat")
        s.map("TCombobox",
              fieldbackground=[("readonly", p["input_bg"])],
              foreground=[("readonly", text)],
              selectbackground=[("readonly", p["input_bg"])],
              selectforeground=[("readonly", text)])

        s.configure("TRadiobutton", background=bg, foreground=text, font=self.font_base)
        s.map("TRadiobutton",
              background=[("active", bg)],
              indicatorcolor=[("selected", p["accent"])])
        s.configure("Card.TRadiobutton", background=surface, foreground=text, font=self.font_base)
        s.map("Card.TRadiobutton",
              background=[("active", surface)],
              indicatorcolor=[("selected", p["accent"])])

        s.configure("TSeparator", background=border)
        s.configure("Vertical.TScrollbar", background=border, troughcolor=bg,
                    bordercolor=bg, arrowcolor=muted, relief="flat", width=10)
        s.map("Vertical.TScrollbar", background=[("active", muted)])
        s.configure("Horizontal.TScrollbar", background=border, troughcolor=bg,
                    bordercolor=bg, arrowcolor=muted, relief="flat", width=10)
        s.configure("Dl.Horizontal.TProgressbar", troughcolor=alt, background=p["accent"],
                    bordercolor=border, lightcolor=p["accent"], darkcolor=p["accent"],
                    thickness=8)

        s.configure("Card.TLabelframe", background=surface, bordercolor=border,
                    relief="solid", borderwidth=1, labelmargins=(12, 2))
        s.configure("Card.TLabelframe.Label", background=surface, foreground=muted,
                    font=self.font_section)

        self._configure_tree_tags()
        if self._drop_active:
            for name in ("odd", "even", "st_checked", "st_failed"):
                self.files_tree.tag_configure(name, background=p["drop_bg"])
        for w in (self.ups_detail, self.comp_detail, self.conv_detail):
            self._style_text(w)
        self.ups_canvas.configure(bg=p["chart_bg"],
                                  highlightbackground=border, highlightthickness=1)
        self._style_bpm_view()
        self._draw_download_tool_button()
        for btn in (getattr(self, "dl_play_btn", None),
                    getattr(self, "dl_pause_btn", None),
                    getattr(self, "dl_replay_btn", None),
                    getattr(self, "dl_seek_bar", None),
                    getattr(self, "dl_volume_bar", None)):
            if btn is not None:
                btn.apply_theme(p)

        self._update_env_indicator()
        self._refresh_theme_button()
        self._refresh_counts()
        self._refresh_bpm_offset_dialog()

    def _configure_tree_tags(self):
        p = self.p
        specs = {
            "odd": p["surface_alt"],
            "even": p["surface"],
            "st_checked": p["success_bg"],
            "st_failed": p["danger_bg"],
            "ov_compliant": p["success_bg"],
            "ov_noncompliant": p["danger_bg"],
            "ov_review": p["warning_bg"],
            "cv_ok": p["success_bg"],
            "cv_fail": p["danger_bg"],
            "cv_skip": p["warning_bg"],
            "dl_done": p["success_bg"],
            "dl_fail": p["danger_bg"],
            "dl_trial": p["warning_bg"],
            "dl_skip": p["warning_bg"],
            "dl_cancel": p["surface_alt"],
        }
        trees = [self.files_tree, self.ups_tree, self.comp_tree, self.conv_tree, self.dl_tree]
        for tree in trees:
            for name, bg in specs.items():
                tree.tag_configure(name, background=bg)

    def _style_text(self, w: tk.Text):
        p = self.p
        w.configure(bg=p["surface"], fg=p["text"], insertbackground=p["text"],
                    selectbackground=p["selection"], selectforeground=p["text"],
                    relief="flat", borderwidth=0, highlightthickness=0,
                    padx=10, pady=8, font=self.font_base, wrap="word")
        w.tag_configure("muted", foreground=p["muted"])
        w.tag_configure("pass", foreground=p["success"])
        w.tag_configure("unknown", foreground=p["warning"])
        w.tag_configure("fail", foreground=p["danger"])
        w.tag_configure("bold", font=self.font_bold)

    def toggle_theme(self):
        self.theme_name = "dark" if self.theme_name == "light" else "light"
        self.p = THEMES[self.theme_name]
        self._apply_theme()
        if self._last_spectrum:
            info, spec = self._last_spectrum
            self.ups_canvas.delete("all")
            self._draw_spectrum(info, spec)

    def _update_env_indicator(self):
        if self.ffmpeg_ok:
            self.env_lbl.configure(text=self.t("env_ffmpeg_ok"), foreground=self.p["success"])
        else:
            self.env_lbl.configure(text=self.t("env_ffmpeg_bad"), foreground=self.p["danger"])

    def _refresh_theme_button(self):
        self.theme_btn.configure(text=self.t("theme_dark" if self.theme_name == "light" else "theme_light"))

    def _refresh_counts(self):
        n = len(self.files_tree.get_children())
        m = len(self.files_tree.selection())
        self.file_count_var.set(self.t("count_files", n=n, m=m))

    # ------------------------------------------------------------------ 环境
    def _check_env(self) -> tuple[bool, list[str]]:
        self._env_error = ""
        try:
            analyzer.find_tool("ffmpeg")
            analyzer.find_tool("ffprobe")
        except analyzer.AudioError as exc:
            self._env_error = str(exc)
            return False, []
        ok, missing = analyzer.check_encoders()
        if not ok:
            return False, missing
        return True, []

    def _env_warning_text(self) -> str:
        if self._env_error:
            return self._env_error
        if self.missing_encoders:
            return self.t("env_missing_encoders", names=self.t("list_sep").join(self.missing_encoders))
        return ""

    # ------------------------------------------------------------------ 顶部标题栏
    def _build_header(self):
        hdr = ttk.Frame(self.root, style="TFrame", padding=(16, 12, 16, 4))
        hdr.pack(fill="x")
        left = ttk.Frame(hdr, style="TFrame")
        left.pack(side="left", fill="x", expand=True)
        ttk.Label(left, text="OsuAudioCheck", style="Title.TLabel").pack(anchor="w")
        self.subtitle_lbl = ttk.Label(left, text=self.t("subtitle"), style="Sub.TLabel")
        self.subtitle_lbl.pack(anchor="w", pady=(3, 0))

        # 右上角（略向左留白）的语言切换
        lang_box = ttk.Frame(hdr, style="TFrame")
        lang_box.pack(side="right", anchor="ne", padx=(0, 28), pady=(8, 0))
        self.lang_title_lbl = ttk.Label(lang_box, text=self.t("language_label"), style="Sub.TLabel")
        self.lang_title_lbl.pack(side="left", padx=(0, 6))
        self.lang_var = tk.StringVar(value=i18n.LANG_LABELS[self.lang])
        self.lang_combo = ttk.Combobox(
            lang_box, textvariable=self.lang_var, state="readonly", width=12,
            values=[i18n.LANG_LABELS[c] for c in i18n.LANGS],
        )
        self.lang_combo.pack(side="left")
        self.lang_combo.bind("<<ComboboxSelected>>", self._on_language_change)

    # ------------------------------------------------------------------ 顶部工具栏
    def _build_toolbar(self):
        card = ttk.Frame(self.main_page, style="Card.TFrame", relief="solid", borderwidth=1)
        card.pack(fill="x", padx=12, pady=(4, 8))
        bar = ttk.Frame(card, style="Card.TFrame", padding=(10, 8))
        bar.pack(fill="x")
        self.add_btn = ttk.Button(bar, text=self.t("btn_add"), style="TButton", command=self.add_files)
        self.add_btn.pack(side="left")
        self.add_folder_btn = ttk.Button(bar, text=self.t("btn_add_folder"), style="TButton", command=self.add_folder)
        self.add_folder_btn.pack(side="left", padx=(8, 0))
        self.refresh_btn = ttk.Button(bar, text=self.t("btn_refresh"), style="TButton", command=self.refresh_list)
        self.refresh_btn.pack(side="left", padx=(8, 0))
        self.remove_btn = ttk.Button(bar, text=self.t("btn_remove"), style="TButton", command=self.remove_selected)
        self.remove_btn.pack(side="left", padx=(8, 0))
        self.clear_btn = ttk.Button(bar, text=self.t("btn_clear"), style="Subtle.TButton", command=self.clear_all)
        self.clear_btn.pack(side="left", padx=(8, 0))
        self.check_btn = ttk.Button(bar, text=self.t("btn_check"), style="Accent.TButton", command=self.on_check)
        self.check_btn.pack(side="left", padx=(18, 0))
        self.download_tool_canvas = tk.Canvas(
            bar, height=36, width=210, highlightthickness=0, bd=0, cursor="hand2",
        )
        self.download_tool_canvas.pack(side="right")
        self.download_tool_canvas.bind("<Button-1>", lambda _e: self.show_download_page())
        self.download_tool_canvas.bind("<Enter>", self._on_dl_btn_enter)
        self.download_tool_canvas.bind("<Leave>", self._on_dl_btn_leave)

    def _on_dl_btn_enter(self, _event):
        self._dl_btn_hover = True
        self._draw_download_tool_button()

    def _on_dl_btn_leave(self, _event):
        self._dl_btn_hover = False
        self._draw_download_tool_button()

    def _draw_download_tool_button(self):
        """工具栏淡粉色渐变按钮：Canvas 逐列绘制渐变色并叠加文字。"""
        canvas = getattr(self, "download_tool_canvas", None)
        if canvas is None:
            return
        p = self.p
        text = self.t("btn_download_tool")
        font = tkfont.Font(family=self.family, size=10, weight="bold")
        try:
            width = max(190, font.measure(text) + 40)
            height = 36
            canvas.configure(width=width, height=height, bg=p["surface"])
            canvas.delete("all")
            c1, c2 = p["grad_start"], p["grad_end"]
            if self._dl_btn_hover:
                c1 = _mix_hex(c1, "#FFFFFF", 0.16)
                c2 = _mix_hex(c2, "#FFFFFF", 0.16)
            for x in range(width):
                color = _mix_hex(c1, c2, x / max(1, width - 1))
                canvas.create_line(x, 0, x, height, fill=color)
            canvas.create_text(width // 2, height // 2, text=text, fill=p["grad_fg"],
                               font=(self.family, 10, "bold"))
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ 文件列表
    def _build_file_list(self):
        card = ttk.Frame(self.main_page, style="Card.TFrame", relief="solid", borderwidth=1)
        card.pack(fill="x", padx=12, pady=(0, 8))
        self.files_card = card

        head = ttk.Frame(card, style="Card.TFrame", padding=(10, 8, 10, 4))
        head.pack(fill="x")
        self.files_head = head
        self.files_title_lbl = ttk.Label(head, text=self.t("files_title"), style="Section.TLabel")
        self.files_title_lbl.pack(side="left")
        self.file_count_var = tk.StringVar(value=self.t("count_files", n=0, m=0))
        self.files_count_lbl = ttk.Label(head, textvariable=self.file_count_var, style="CardSub.TLabel")
        self.files_count_lbl.pack(side="right")
        self.files_hint_lbl = ttk.Label(head, text=self.t("files_drop_hint"), style="DropHint.TLabel")

        body = ttk.Frame(card, style="Card.TFrame", padding=(10, 0, 10, 8))
        body.pack(fill="x")
        self.files_body = body
        cols = ("col_filename", "col_path", "col_status")
        self.files_tree = ttk.Treeview(body, columns=cols, show="headings", selectmode="extended", height=8)
        for c, w in zip(cols, (240, 520, 120)):
            self.files_tree.heading(c, text=self.t(c))
            self.files_tree.column(c, width=w, anchor="center")
        vsb = ttk.Scrollbar(body, orient="vertical", command=self.files_tree.yview)
        self.files_tree.configure(yscrollcommand=vsb.set)
        self.files_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.files_tree.bind("<<TreeviewSelect>>", self.on_file_select)
        self.files_vsb = vsb

        self._bind_file_drop()

    # ------------------------------------------------------------------ 文件拖放
    def _bind_file_drop(self):
        """把文件列表区域注册为外部文件拖放目标（依赖 tkinterdnd2/tkdnd）。"""
        self._dnd_ok = False
        if not _HAS_DND or not getattr(self.root, "TkdndVersion", None):
            return
        targets = (
            self.files_card, self.files_head, self.files_title_lbl,
            self.files_count_lbl, self.files_hint_lbl,
            self.files_body, self.files_tree, self.files_vsb,
        )
        for w in targets:
            try:
                w.drop_target_register(DND_FILES)
                w.dnd_bind("<<DropEnter>>", self._on_drop_enter)
                w.dnd_bind("<<DropPosition>>", self._on_drop_position)
                w.dnd_bind("<<DropLeave>>", self._on_drop_leave)
                w.dnd_bind("<<Drop>>", self._on_drop)
            except Exception:  # noqa: BLE001
                continue
        self._dnd_ok = True

    def _cancel_drop_leave(self):
        if self._drop_leave_job is not None:
            try:
                self.root.after_cancel(self._drop_leave_job)
            except tk.TclError:
                pass
            self._drop_leave_job = None

    def _on_drop_enter(self, event):
        self._cancel_drop_leave()
        self._set_drop_highlight(True)
        return getattr(event, "action", None) or DND_COPY

    def _on_drop_position(self, event):
        self._cancel_drop_leave()
        self._set_drop_highlight(True)
        return getattr(event, "action", None) or DND_COPY

    def _on_drop_leave(self, _event):
        if self._drop_leave_job is None:
            # 在列表内子控件之间移动时也会触发 Leave，稍等再取消高亮避免闪烁
            self._drop_leave_job = self.root.after(80, self._on_drop_leave_timeout)

    def _on_drop_leave_timeout(self):
        self._drop_leave_job = None
        self._set_drop_highlight(False)

    def _set_drop_highlight(self, active: bool):
        if active == self._drop_active:
            return
        self._drop_active = active
        frame_style = "DropCard.TFrame" if active else "Card.TFrame"
        for w in (self.files_card, self.files_head, self.files_body):
            w.configure(style=frame_style)
        self.files_title_lbl.configure(style="DropSection.TLabel" if active else "Section.TLabel")
        self.files_count_lbl.configure(style="DropCardSub.TLabel" if active else "CardSub.TLabel")
        if active:
            self.files_hint_lbl.pack(side="right", padx=(0, 10))
            self.files_tree.configure(style="DropTree.Treeview")
            for name in ("odd", "even", "st_checked", "st_failed"):
                self.files_tree.tag_configure(name, background=self.p["drop_bg"])
        else:
            self.files_hint_lbl.pack_forget()
            self.files_tree.configure(style="Treeview")
            self._configure_tree_tags()

    def _on_drop(self, event):
        self._cancel_drop_leave()
        self._set_drop_highlight(False)
        try:
            items = self.root.tk.splitlist(event.data)
        except tk.TclError:
            items = (event.data,)
        paths = collect_drop_paths(items)
        if not paths:
            self.set_status("status_drop_none")
            return DND_COPY
        added = self._add_files(paths)
        if added:
            self.set_status("status_drop_added", n=added)
        else:
            self.set_status("status_drop_exists")
        return DND_COPY

    # ------------------------------------------------------------------ 状态栏
    def _build_statusbar(self):
        self.status_sep = ttk.Separator(self.root, orient="horizontal")
        self.status_sep.pack(fill="x", side="bottom")
        bar = ttk.Frame(self.root, padding=(14, 5))
        bar.pack(fill="x", side="bottom")
        self.status_var = tk.StringVar(value=self.t("status_ready"))
        ttk.Label(bar, textvariable=self.status_var, style="Sub.TLabel", anchor="w").pack(side="left")
        self.theme_btn = ttk.Button(bar, style="Subtle.TButton", command=self.toggle_theme)
        self.theme_btn.pack(side="right")
        self.env_lbl = ttk.Label(bar, style="Sub.TLabel")
        self.env_lbl.pack(side="right", padx=(0, 10))

    # ------------------------------------------------------------------ 四个板块
    def _build_notebook(self):
        self.notebook = ttk.Notebook(self.main_page)
        self.notebook.pack(fill="both", expand=True, padx=12, pady=(0, 2))

        self._build_upsample_tab()
        self._build_compliance_tab()
        self._build_convert_tab()
        self._build_bpm_tab()

    def _build_upsample_tab(self):
        frame = ttk.Frame(self.notebook, style="Card.TFrame", padding=10)
        self.ups_tab = frame
        self.notebook.add(frame, text=self.t("tab_upsample"))

        cols = ("col_file", "col_audio_info", "col_bandwidth", "col_verdict")
        self.ups_tree = ttk.Treeview(frame, columns=cols, show="headings", selectmode="browse")
        for c, w in zip(cols, (260, 220, 100, 260)):
            self.ups_tree.heading(c, text=self.t(c))
            self.ups_tree.column(c, width=w, anchor="center")
        usb = ttk.Scrollbar(frame, orient="vertical", command=self.ups_tree.yview)
        self.ups_tree.configure(yscrollcommand=usb.set)
        self.ups_tree.pack(side="left", fill="both", expand=True)
        usb.pack(side="right", fill="y")
        self.ups_tree.bind("<<TreeviewSelect>>", self.on_ups_select)

        self.ups_detail = tk.Text(frame, height=3, wrap="word", state="disabled")
        self.ups_detail.pack(fill="x", pady=(8, 4))
        self.spec_lbl = ttk.Label(frame, text=self.t("spectrum_title"), style="Section.TLabel")
        self.spec_lbl.pack(anchor="w", pady=(6, 2))
        self.ups_canvas = tk.Canvas(frame, height=190)
        self.ups_canvas.pack(fill="x", pady=(0, 4))

    def _build_compliance_tab(self):
        frame = ttk.Frame(self.notebook, style="Card.TFrame", padding=10)
        self.comp_tab = frame
        self.notebook.add(frame, text=self.t("tab_compliance"))

        cols = ("col_file", "col_format", "col_avg_bitrate", "col_sample_rate", "col_upcheck", "col_overall")
        self.comp_tree = ttk.Treeview(frame, columns=cols, show="headings", selectmode="browse")
        for c, w in zip(cols, (240, 150, 150, 130, 130, 90)):
            self.comp_tree.heading(c, text=self.t(c))
            self.comp_tree.column(c, width=w, anchor="center")
        csb = ttk.Scrollbar(frame, orient="vertical", command=self.comp_tree.yview)
        self.comp_tree.configure(yscrollcommand=csb.set)
        self.comp_tree.pack(side="left", fill="both", expand=True)
        csb.pack(side="right", fill="y")
        self.comp_tree.bind("<<TreeviewSelect>>", self.on_comp_select)

        self.comp_detail = tk.Text(frame, height=7, wrap="word", state="disabled")
        self.comp_detail.pack(fill="x", pady=(8, 2))

    def _build_convert_tab(self):
        frame = ttk.Frame(self.notebook, style="Card.TFrame", padding=10)
        self.conv_tab = frame
        self.notebook.add(frame, text=self.t("tab_convert"))

        self.out_settings_card = ttk.LabelFrame(frame, text=self.t("settings_title"),
                                                style="Card.TLabelframe", padding=(10, 6))
        card = self.out_settings_card
        card.pack(fill="x", pady=(0, 8))

        out = ttk.Frame(card, style="Card.TFrame")
        out.pack(fill="x", pady=(2, 4))
        self.out_label = ttk.Label(out, text=self.t("out_label"), style="Card.TLabel")
        self.out_label.pack(side="left")
        self.out_var = tk.StringVar(value="")
        self.out_entry = ttk.Entry(out, textvariable=self.out_var, width=52)
        self.out_entry.pack(side="left", padx=(0, 4))
        self.browse_btn = ttk.Button(out, text=self.t("browse_btn"), style="TButton", command=self.browse)
        self.browse_btn.pack(side="left", padx=2)
        self.open_btn = ttk.Button(out, text=self.t("open_btn"), style="TButton", command=self.open_output)
        self.open_btn.pack(side="left", padx=2)
        self.out_hint_lbl = ttk.Label(out, text=self.t("out_hint"), style="CardSub.TLabel")
        self.out_hint_lbl.pack(side="left", padx=8)

        fmt_frame = ttk.Frame(card, style="Card.TFrame")
        fmt_frame.pack(fill="x", pady=(0, 4))
        self.fmt_label = ttk.Label(fmt_frame, text=self.t("fmt_label"), style="Card.TLabel")
        self.fmt_label.pack(side="left")
        self.fmt_var = tk.StringVar(value="mp3")
        self.mp3_rb = ttk.Radiobutton(fmt_frame, text="MP3", variable=self.fmt_var, value="mp3",
                                      style="Card.TRadiobutton", command=self._on_format_change)
        self.ogg_rb = ttk.Radiobutton(fmt_frame, text="OGG Vorbis", variable=self.fmt_var, value="ogg_vorbis",
                                      style="Card.TRadiobutton", command=self._on_format_change)
        self.mp3_rb.pack(side="left", padx=(0, 10))
        self.ogg_rb.pack(side="left")

        qframe = ttk.Frame(card, style="Card.TFrame")
        qframe.pack(fill="x", pady=(0, 2))
        self.sr_label = ttk.Label(qframe, text=self.t("sr_label"), style="Card.TLabel")
        self.sr_label.pack(side="left")
        auto = self.t("auto_word")
        self.sr_var = tk.StringVar(value=auto)
        self.sr_combo = ttk.Combobox(qframe, textvariable=self.sr_var, state="readonly", width=10,
                                     values=[auto, "48 kHz", "44.1 kHz", "32 kHz", "24 kHz",
                                             "22.05 kHz", "16 kHz", "12 kHz", "11.025 kHz", "8 kHz"])
        self.sr_combo.pack(side="left")
        self.br_label = ttk.Label(qframe, text=self.t("br_label"), style="Card.TLabel")
        self.br_label.pack(side="left", padx=(12, 0))
        self.br_var = tk.StringVar(value=auto)
        self.br_combo = ttk.Combobox(qframe, textvariable=self.br_var, state="readonly", width=8,
                                     values=self._bitrate_options("mp3"))
        self.br_combo.pack(side="left")
        self.auto_hint_lbl = ttk.Label(qframe, text=self.t("auto_hint"), style="CardSub.TLabel")
        self.auto_hint_lbl.pack(side="left", padx=10)

        act = ttk.Frame(card, style="Card.TFrame")
        act.pack(fill="x", pady=(4, 2))
        self.start_btn = ttk.Button(act, text=self.t("start_btn"), style="Accent.TButton", command=self.on_convert)
        self.start_btn.pack(side="right")

        cols = ("col_file", "col_source_spec", "col_source_hints", "col_result", "col_output")
        self.conv_tree = ttk.Treeview(frame, columns=cols, show="headings", selectmode="browse")
        for c, w in zip(cols, (220, 180, 200, 150, 300)):
            self.conv_tree.heading(c, text=self.t(c))
            self.conv_tree.column(c, width=w, anchor="center")
        dsb = ttk.Scrollbar(frame, orient="vertical", command=self.conv_tree.yview)
        self.conv_tree.configure(yscrollcommand=dsb.set)
        self.conv_tree.pack(side="left", fill="both", expand=True)
        dsb.pack(side="right", fill="y")
        self.conv_tree.bind("<<TreeviewSelect>>", self.on_conv_select)

        self.conv_detail = tk.Text(frame, height=3, wrap="word", state="disabled")
        self.conv_detail.pack(fill="x", pady=(8, 2))

        self._conv_total = 0
        self._conv_done = 0
        self._conv_created = 0
        self._conv_skipped = 0
        self._conv_failed = 0

    def _build_bpm_tab(self):
        frame = ttk.Frame(self.notebook, style="Card.TFrame", padding=10)
        self.bpm_tab = frame
        self.notebook.add(frame, text=self.t("tab_bpm"))

        # BPM 检测按钮只放在 BPM 页签内部，切换到该页签时才可见
        bar = ttk.Frame(frame, style="Card.TFrame")
        bar.pack(side="top", fill="x", pady=(0, 8))
        self.bpm_btn = ttk.Button(bar, text=self.t("btn_bpm"), style="Accent.TButton",
                                  command=self.on_bpm_check)
        # BPM 检测按钮距右侧边框 30px
        self.bpm_btn.pack(side="right", padx=(0, 30))

        # 结果区与表头共用同一网格列宽，保证三列（文件 / 分组 / offset详情）上下对齐
        body = ttk.Frame(frame, style="Card.TFrame")
        body.pack(side="top", fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(1, weight=1)

        # 表头（“文件”“分组”居中；“offset详情”靠右并距右边框 20px）
        head = ttk.Frame(body, style="Card.TFrame", padding=(10, 6))
        head.grid(row=0, column=0, sticky="ew")
        head.columnconfigure(0, minsize=220)
        head.columnconfigure(1, weight=1)
        head.columnconfigure(2, minsize=120)
        self.bpm_file_head = ttk.Label(head, text=self.t("col_bpm_file"),
                                       style="CardHeading.TLabel", anchor="center")
        self.bpm_file_head.grid(row=0, column=0, sticky="ew")
        self.bpm_groups_head = ttk.Label(head, text=self.t("col_bpm_groups"),
                                         style="CardHeading.TLabel", anchor="center")
        self.bpm_groups_head.grid(row=0, column=1, sticky="ew")
        self.bpm_detail_head = ttk.Label(head, text=self.t("col_bpm_offset_detail"),
                                         style="CardHeading.TLabel", anchor="center")
        self.bpm_detail_head.grid(row=0, column=2, sticky="e", padx=(0, 20))

        # 结果区：用 Canvas + Frame 支持对单个 BPM 分组（样本数最高者）做局部高亮
        self.bpm_canvas = tk.Canvas(body, highlightthickness=0, borderwidth=0)
        bsb = ttk.Scrollbar(body, orient="vertical", command=self.bpm_canvas.yview)
        self.bpm_canvas.configure(yscrollcommand=bsb.set)
        self.bpm_canvas.grid(row=1, column=0, sticky="nsew")
        bsb.grid(row=1, column=1, sticky="ns")
        self.bpm_list = tk.Frame(self.bpm_canvas, bg=self.p["surface"])
        self.bpm_list_window = self.bpm_canvas.create_window(
            (0, 0), window=self.bpm_list, anchor="nw")
        self.bpm_list.bind("<Configure>", self._on_bpm_list_configure)
        self.bpm_canvas.bind("<Configure>", self._on_bpm_canvas_configure)
        self.bpm_canvas.bind("<MouseWheel>", self._on_bpm_mousewheel)
        self.bpm_list.bind("<MouseWheel>", self._on_bpm_mousewheel)

    # ------------------------------------------------------------------ 音频下载工具页面
    def show_download_page(self):
        """切换到音频下载工具页：隐藏主界面内容，保留顶部标题与底部状态栏。"""
        if self.page == "download":
            return
        self.main_page.pack_forget()
        self.download_page.pack(fill="both", expand=True, padx=12, pady=(0, 2))
        self.page = "download"
        self._refresh_dl_detail()
        self._refresh_dl_preview_buttons()

    def show_main_page(self):
        """从下载工具返回主界面，保留文件列表与正在进行的下载任务。"""
        if self.page == "main":
            return
        self.download_page.pack_forget()
        self.main_page.pack(fill="both", expand=True)
        self.page = "main"

    def _build_download_page(self):
        page = ttk.Frame(self.root, style="TFrame")
        self.download_page = page

        top = ttk.Frame(page, style="TFrame")
        top.pack(fill="x", pady=(2, 8))
        self.dl_back_btn = ttk.Button(top, text=self.t("dl_back"), style="TButton",
                                      command=self.show_main_page)
        self.dl_back_btn.pack(side="left")
        self.dl_title_lbl = ttk.Label(top, text=self.t("dl_title"), style="Title.TLabel")
        self.dl_title_lbl.pack(side="left", padx=(12, 0))
        self.dl_sub_lbl = ttk.Label(top, text=self.t("dl_subtitle"), style="Sub.TLabel")
        self.dl_sub_lbl.pack(side="left", padx=(12, 0), pady=(5, 0))

        card = ttk.Frame(page, style="Card.TFrame", relief="solid", borderwidth=1)
        card.pack(fill="x", pady=(0, 8))
        inner = ttk.Frame(card, style="Card.TFrame", padding=(12, 10))
        inner.pack(fill="x")

        link_row = ttk.Frame(inner, style="Card.TFrame")
        link_row.pack(fill="x")
        self.dl_link_lbl = ttk.Label(link_row, text=self.t("dl_link_label"),
                                     style="Card.TLabel", width=13, anchor="w")
        self.dl_link_lbl.pack(side="left")
        self.dl_link_var = tk.StringVar(value="")
        self.dl_link_entry = ttk.Entry(link_row, textvariable=self.dl_link_var)
        self.dl_link_entry.pack(side="left", fill="x", expand=True)
        self.dl_link_hint_lbl = ttk.Label(inner, text=self.t("dl_link_hint"), style="CardSub.TLabel")
        self.dl_link_hint_lbl.pack(anchor="w", padx=(110, 0), pady=(2, 6))

        folder_row = ttk.Frame(inner, style="Card.TFrame")
        folder_row.pack(fill="x")
        self.dl_folder_lbl = ttk.Label(folder_row, text=self.t("dl_folder_label"),
                                       style="Card.TLabel", width=13, anchor="w")
        self.dl_folder_lbl.pack(side="left")
        initial_dir = load_saved_download_dir() or str(default_download_dir())
        self.dl_out_var = tk.StringVar(value=initial_dir)
        self.dl_out_entry = ttk.Entry(folder_row, textvariable=self.dl_out_var)
        self.dl_out_entry.pack(side="left", fill="x", expand=True)
        self.dl_browse_btn = ttk.Button(folder_row, text=self.t("dl_browse"), style="TButton",
                                        command=self._browse_download_folder)
        self.dl_browse_btn.pack(side="left", padx=(6, 0))
        self.dl_open_folder_btn = ttk.Button(folder_row, text=self.t("dl_open_folder"), style="TButton",
                                             command=self._open_download_folder)
        self.dl_open_folder_btn.pack(side="left", padx=(6, 0))

        cookie_row = ttk.Frame(inner, style="Card.TFrame")
        cookie_row.pack(fill="x", pady=(8, 0))
        self.dl_cookie_lbl = ttk.Label(cookie_row, text=self.t("dl_cookie_label"),
                                       style="Card.TLabel", width=13, anchor="w")
        self.dl_cookie_lbl.pack(side="left")
        self.dl_cookie_var = tk.StringVar(value="")
        self.dl_cookie_entry = ttk.Entry(cookie_row, textvariable=self.dl_cookie_var)
        self.dl_cookie_entry.pack(side="left", fill="x", expand=True)
        self.dl_cookie_hint_lbl = ttk.Label(inner, text=self.t("dl_cookie_hint"), style="CardSub.TLabel")
        self.dl_cookie_hint_lbl.pack(anchor="w", padx=(110, 0), pady=(2, 6))

        quality_row = ttk.Frame(inner, style="Card.TFrame")
        quality_row.pack(fill="x")
        self.dl_quality_lbl = ttk.Label(quality_row, text=self.t("dl_quality_select"),
                                        style="Card.TLabel", width=13, anchor="w")
        self.dl_quality_lbl.pack(side="left")
        self.dl_level_var = tk.StringVar(value="")
        self.dl_level_box = ttk.Combobox(
            quality_row, textvariable=self.dl_level_var, state="readonly", width=26,
            values=[self.t(key) for _code, key in DL_LEVELS],
        )
        self.dl_level_box.current(DEFAULT_DL_LEVEL_INDEX)
        self.dl_level_box.pack(side="left")
        self.dl_quality_hint_lbl = ttk.Label(quality_row, text=self.t("dl_quality_hint"),
                                             style="CardSub.TLabel")
        self.dl_quality_hint_lbl.pack(side="left", padx=(12, 0))

        act_row = ttk.Frame(inner, style="Card.TFrame")
        act_row.pack(fill="x", pady=(10, 8))
        self.dl_action_btn = ttk.Button(act_row, text=self.t("dl_start"), style="Accent.TButton",
                                        command=self._on_dl_action)
        self.dl_action_btn.pack(side="right")

        prog_row = ttk.Frame(inner, style="Card.TFrame")
        prog_row.pack(fill="x")
        self.dl_progress_var = tk.DoubleVar(value=0.0)
        self.dl_progress = ttk.Progressbar(prog_row, style="Dl.Horizontal.TProgressbar",
                                           orient="horizontal", mode="determinate",
                                           maximum=100, variable=self.dl_progress_var)
        self.dl_progress.pack(side="left", fill="x", expand=True)
        self.dl_overall_var = tk.StringVar(value="")
        self.dl_overall_lbl = ttk.Label(prog_row, textvariable=self.dl_overall_var,
                                        style="CardSub.TLabel", width=10, anchor="e")
        self.dl_overall_lbl.pack(side="right", padx=(8, 0))

        songs = ttk.Frame(page, style="Card.TFrame", relief="solid", borderwidth=1)
        songs.pack(fill="both", expand=True)
        head = ttk.Frame(songs, style="Card.TFrame", padding=(10, 8, 10, 4))
        head.pack(fill="x")
        self.dl_list_title_lbl = ttk.Label(head, text=self.t("dl_list_title"), style="Section.TLabel")
        self.dl_list_title_lbl.pack(side="left")
        self.dl_count_var = tk.StringVar(value=self.t("dl_count", n=0, created=0, failed=0, skipped=0))
        self.dl_count_lbl = ttk.Label(head, textvariable=self.dl_count_var, style="CardSub.TLabel")
        self.dl_count_lbl.pack(side="left", padx=(10, 0))
        self.dl_replay_btn = IconButton(head, "replay", self._replay_selected,
                                        self.t("dl_replay"), family=self.family)
        self.dl_replay_btn.pack(side="right")
        self.dl_pause_btn = IconButton(head, "pause", self._pause_preview,
                                       self.t("dl_pause"), family=self.family)
        self.dl_pause_btn.pack(side="right", padx=(0, 6))
        self.dl_play_btn = IconButton(head, "play", self._play_selected,
                                      self.t("dl_play"), family=self.family)
        self.dl_play_btn.pack(side="right", padx=(0, 6))
        self.dl_preview_lbl = ttk.Label(songs, text=self.t("dl_preview_idle"), style="CardSub.TLabel")
        self.dl_preview_lbl.pack(anchor="w", padx=12, pady=(0, 2))

        seek_row = ttk.Frame(songs, style="Card.TFrame", padding=(12, 0, 12, 4))
        seek_row.pack(fill="x")
        self.dl_seek_bar = SliderBar(seek_row, command=self._seek_preview,
                                     on_change=self._on_dl_seek_drag, width=220,
                                     family=self.family)
        self.dl_seek_bar.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.dl_seek_bar.set_enabled(False)
        self.dl_time_lbl = ttk.Label(seek_row, text=f"{_fmt_clock(0)} / {_fmt_clock(0)}",
                                     style="CardSub.TLabel")
        self.dl_time_lbl.pack(side="left", padx=(0, 14))
        self.dl_volume_lbl = ttk.Label(seek_row, text=self.t("dl_volume"), style="CardSub.TLabel")
        self.dl_volume_lbl.pack(side="left")
        self.dl_volume_bar = SliderBar(seek_row, command=self._apply_dl_volume,
                                       on_change=self._on_dl_volume_change, width=96,
                                       family=self.family)
        self.dl_volume_bar.pack(side="left", padx=(6, 4))
        self.dl_volume_bar.set_value(self._preview_volume)
        self.dl_volume_pct_lbl = ttk.Label(seek_row, text=self._volume_pct_text(self._preview_volume),
                                           style="CardSub.TLabel", width=4, anchor="w")
        self.dl_volume_pct_lbl.pack(side="left")

        body = ttk.Frame(songs, style="Card.TFrame", padding=(10, 0, 10, 6))
        body.pack(fill="both", expand=True)
        cols = ("dl_col_index", "dl_col_song", "dl_col_artist", "dl_col_status", "dl_col_progress")
        self.dl_tree = ttk.Treeview(body, columns=cols, show="headings", selectmode="browse",
                                    height=12)
        for c, w in zip(cols, (60, 380, 220, 130, 110)):
            self.dl_tree.heading(c, text=self.t(c), anchor="center")
            self.dl_tree.column(c, width=w, anchor="center", minwidth=44)
        vsb = ttk.Scrollbar(body, orient="vertical", command=self.dl_tree.yview)
        self.dl_tree.configure(yscrollcommand=vsb.set)
        self.dl_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.dl_tree.bind("<<TreeviewSelect>>", self._on_dl_select)
        self.dl_tree.bind("<Double-1>", self._on_dl_double_click)
        self.dl_tree.bind("<Button-3>", self._on_dl_right_click)
        if sys.platform == "darwin":
            self.dl_tree.bind("<Button-2>", self._on_dl_right_click)

        self.dl_menu = tk.Menu(self.root, tearoff=0)
        self.dl_menu.add_command(label=self.t("dl_menu_view_info"),
                                 command=self._dl_menu_view_info)
        self.dl_menu.add_command(label=self.t("dl_menu_open_explorer"),
                                 command=self._dl_menu_open_explorer)

        self.entry_menu = tk.Menu(self.root, tearoff=0)
        for key in ENTRY_MENU_KEYS:
            self.entry_menu.add_command(label=self.t(key),
                                        command=lambda k=key: self._on_entry_menu(k))
        for entry in (self.dl_link_entry, self.dl_out_entry, self.dl_cookie_entry):
            entry.bind("<Button-3>", self._on_entry_right_click)
            if sys.platform == "darwin":
                entry.bind("<Button-2>", self._on_entry_right_click)

        self.dl_detail_lbl = ttk.Label(songs, text=self.t("dl_detail_idle"), style="CardSub.TLabel")
        self.dl_detail_lbl.pack(anchor="w", padx=12, pady=(0, 8))

    # ------------------------------------------------------------------ 下载任务
    def _on_dl_action(self):
        if self.dl_running:
            self._cancel_download()
        else:
            self._start_download()

    def _start_download(self):
        if self.dl_running:
            return
        link = self.dl_link_var.get().strip()
        if not link:
            messagebox.showinfo(self.t("dl_title"), self.t("dl_err_empty_link"), parent=self.root)
            return
        folder_text = self.dl_out_var.get().strip()
        if not folder_text:
            messagebox.showinfo(self.t("dl_title"), self.t("dl_err_folder"), parent=self.root)
            return
        folder = Path(folder_text).expanduser()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if not folder.is_dir():
                raise OSError("not a directory")
        except OSError:
            messagebox.showinfo(self.t("dl_title"), self.t("dl_err_folder"), parent=self.root)
            return
        save_download_dir(str(folder))

        self._stop_preview(update_state=False)
        self._set_preview_state("dl_preview_idle")
        self.dl_items.clear()
        self.dl_order.clear()
        self.dl_tree.delete(*self.dl_tree.get_children())
        self.dl_progress_var.set(0.0)
        self.dl_overall_var.set("")
        self._dl_total = 0
        self._dl_done = 0
        self._dl_ok = 0
        self._dl_failed = 0
        self._dl_skipped = 0
        self._dl_preparing = True
        event = threading.Event()
        self._dl_cancel_event = event
        self.dl_running = True
        cookie = netease.parse_cookie(self.dl_cookie_var.get())
        level = self._selected_dl_level()
        self._set_dl_controls(True)
        self._refresh_dl_action_button()
        self._refresh_dl_count()
        self._refresh_dl_detail()
        self._refresh_dl_preview_buttons()
        try:
            self.dl_progress.configure(mode="indeterminate")
            self.dl_progress.start(12)
        except tk.TclError:
            pass
        self.set_status("status_dl_preparing")
        threading.Thread(
            target=self._dl_prepare_worker,
            args=(link, folder, cookie, event, level),
            daemon=True,
        ).start()

    def _cancel_download(self):
        if not self.dl_running or self._dl_cancel_event is None:
            return
        if self._dl_cancel_event.is_set():
            return
        self._dl_cancel_event.set()
        self._refresh_dl_action_button()
        self.set_status("status_dl_cancelling")

    def _dl_prepare_worker(self, link: str, folder: Path, cookie: dict,
                           event: threading.Event, level: str):
        client = None
        try:
            if event.is_set():
                raise netease.NeteaseError("cancelled")
            share = netease.parse_share_link(link)
            if event.is_set():
                raise netease.NeteaseError("cancelled")
            client = netease.NeteaseClient(cookie=cookie)
            if share.kind == "playlist":
                info = client.fetch_playlist(share.id)
                tracks = info.tracks
                name = info.name
                kind = "playlist"
            else:
                track = client.fetch_song(share.id)
                tracks = [track]
                name = ""
                kind = "song"
            self.post("dl_prepared", "", {
                "kind": kind, "name": name, "tracks": tracks,
                "folder": str(folder), "cookie": cookie, "level": level,
            })
        except netease.NeteaseError as exc:
            self.post("dl_prepare_error", "", {"code": exc.code, "detail": exc.detail})
        except Exception as exc:  # noqa: BLE001
            self.post("dl_prepare_error", "", {"code": "unknown", "detail": str(exc)})
        finally:
            if client is not None:
                client.close()

    def _handle_dl_prepared(self, payload: dict):
        if not self.dl_running:
            return
        event = self._dl_cancel_event
        if event is not None and event.is_set():
            self._finish_download(cancelled=True)
            return
        self._dl_preparing = False
        self._dl_progress_stop()
        try:
            self.dl_progress.configure(mode="determinate")
        except tk.TclError:
            pass
        self.dl_progress_var.set(0.0)
        tracks = list(payload.get("tracks") or [])
        if not tracks:
            self._finish_download(cancelled=False)
            messagebox.showinfo(self.t("dl_title"), self.t("dl_msg_playlist_empty"), parent=self.root)
            return

        for idx, track in enumerate(tracks, 1):
            iid = f"dl-{idx}"
            self.dl_items[iid] = {
                "index": idx,
                "track": track,
                "state": "pending",
                "progress": 0.0,
                "downloaded": 0,
                "total": 0,
                "path": None,
                "code": "",
                "detail": "",
                "level": payload.get("level") or "hires",
            }
            self.dl_order.append(iid)
            self._insert_row(self.dl_tree, iid, self._dl_row_values(iid))
            self._render_dl_row(iid)
        self._dl_total = len(self.dl_order)
        self._refresh_dl_count()
        self._refresh_dl_overall()
        if payload.get("kind") == "playlist":
            self.set_status("status_dl_loaded", name=payload.get("name") or "", n=self._dl_total)
        else:
            self.set_status("status_dl_progress", done=0, total=self._dl_total,
                            created=0, failed=0, skipped=0)

        job_queue: "queue.Queue[tuple[str, netease.Track]]" = queue.Queue()
        for iid in self.dl_order:
            job_queue.put((iid, self.dl_items[iid]["track"]))
        reserved: set[Path] = set()
        reserved_lock = threading.Lock()
        folder = Path(payload["folder"])
        cookie = payload.get("cookie") or {}
        level = payload.get("level") or "hires"
        workers = min(4, self._dl_total)
        for _ in range(workers):
            threading.Thread(
                target=self._dl_worker,
                args=(job_queue, folder, cookie, level, event, reserved, reserved_lock),
                daemon=True,
            ).start()

    def _handle_dl_prepare_error(self, payload: dict):
        if not self.dl_running:
            return
        event = self._dl_cancel_event
        if event is not None and event.is_set():
            self._finish_download(cancelled=True)
            return
        self._dl_preparing = False
        self._dl_progress_stop()
        try:
            self.dl_progress.configure(mode="determinate")
        except tk.TclError:
            pass
        self.dl_running = False
        self._dl_cancel_event = None
        self._set_dl_controls(False)
        self._refresh_dl_action_button()
        msg = self._dl_error_text(payload.get("code") or "unknown", payload.get("detail") or "")
        self.set_status("status_dl_prepare_failed")
        messagebox.showwarning(self.t("dl_title"), msg, parent=self.root)

    def _dl_worker(self, jobs: "queue.Queue[tuple[str, netease.Track]]", folder: Path,
                  cookie: dict, level: str, event: threading.Event,
                  reserved: set[Path], reserved_lock: threading.Lock):
        client = netease.NeteaseClient(cookie=cookie)
        try:
            while True:
                try:
                    iid, track = jobs.get_nowait()
                except queue.Empty:
                    return
                if event.is_set():
                    self.post("dl_track_done", iid, {
                        "state": "cancelled", "path": "", "trial": False,
                        "code": "cancelled", "detail": "",
                    })
                    continue
                self.post("dl_track_state", iid, {"state": "fetching"})
                last_post = {"time": 0.0, "pct": -1}

                def on_progress(downloaded: int, total: int, _iid=iid) -> None:
                    now = time.monotonic()
                    pct = int(downloaded * 100 / total) if total else -1
                    if now - last_post["time"] >= 0.1 or (total and pct != last_post["pct"]):
                        last_post["time"] = now
                        last_post["pct"] = pct
                        self.post("dl_progress", _iid, {"done": downloaded, "total": total})

                try:
                    result = None
                    for attempt in range(3):
                        if event.is_set():
                            raise netease.NeteaseError("cancelled")
                        try:
                            result = netease.download_track(
                                track, folder, client, level=level,
                                progress_cb=on_progress, cancel_event=event,
                                reserved=reserved, lock=reserved_lock,
                            )
                            break
                        except netease.NeteaseError as exc:
                            if (exc.code in ("network", "http", "api") and attempt < 2
                                    and not event.is_set()):
                                if event.wait(0.8 * (attempt + 1)):
                                    raise netease.NeteaseError("cancelled") from exc
                                continue
                            raise
                    if result is None:
                        raise netease.NeteaseError("network", "no result")
                    state = "trial" if result.song.trial else "done"
                    self.post("dl_track_done", iid, {
                        "state": state, "path": str(result.path),
                        "trial": result.song.trial, "code": "", "detail": "",
                    })
                except netease.NeteaseError as exc:
                    if exc.code == "cancelled" or event.is_set():
                        state = "cancelled"
                    elif exc.code == "no_url":
                        state = "skipped"
                    else:
                        state = "failed"
                    self.post("dl_track_done", iid, {
                        "state": state, "path": "", "trial": False,
                        "code": exc.code, "detail": exc.detail,
                    })
                except Exception as exc:  # noqa: BLE001
                    self.post("dl_track_done", iid, {
                        "state": "failed", "path": "", "trial": False,
                        "code": "unknown", "detail": str(exc),
                    })
        finally:
            client.close()

    def _handle_dl_track_state(self, iid: str, payload: dict):
        item = self.dl_items.get(iid)
        if item is None or item["state"] not in DL_ACTIVE_STATES:
            return
        item["state"] = payload.get("state") or "pending"
        self._render_dl_row(iid)
        if self._selected_dl_iid() == iid:
            self._refresh_dl_detail()

    def _handle_dl_progress(self, iid: str, payload: dict):
        item = self.dl_items.get(iid)
        if item is None or item["state"] not in DL_ACTIVE_STATES:
            return
        downloaded = int(payload.get("done") or 0)
        total = int(payload.get("total") or 0)
        item["state"] = "downloading"
        item["downloaded"] = downloaded
        item["total"] = total
        item["progress"] = min(100.0, downloaded * 100.0 / total) if total > 0 else 0.0
        self._render_dl_row(iid)
        self._refresh_dl_overall()
        if self._selected_dl_iid() == iid:
            self._refresh_dl_detail()

    def _handle_dl_track_done(self, iid: str, payload: dict):
        item = self.dl_items.get(iid)
        if item is None:
            return
        state = payload.get("state") or "failed"
        item["state"] = state
        item["code"] = payload.get("code") or ""
        item["detail"] = payload.get("detail") or ""
        if payload.get("path"):
            item["path"] = Path(payload["path"])
        if state in DL_DONE_STATES:
            item["progress"] = 100.0
            self._dl_ok += 1
        elif state in ("skipped", "cancelled"):
            self._dl_skipped += 1
        else:
            self._dl_failed += 1
        self._dl_done += 1
        self._render_dl_row(iid)
        self._refresh_dl_count()
        self._refresh_dl_overall()
        if self._selected_dl_iid() == iid:
            self._refresh_dl_detail()
            self._refresh_dl_preview_buttons()
        event = self._dl_cancel_event
        cancelled = bool(event is not None and event.is_set())
        if self._dl_done >= self._dl_total:
            self._finish_download(cancelled=cancelled)
        elif not cancelled:
            self.set_status("status_dl_progress", done=self._dl_done, total=self._dl_total,
                            created=self._dl_ok, failed=self._dl_failed, skipped=self._dl_skipped)

    def _finish_download(self, cancelled: bool = False):
        event = self._dl_cancel_event
        cancelled = cancelled or bool(event is not None and event.is_set())
        self._dl_progress_stop()
        try:
            self.dl_progress.configure(mode="determinate")
        except tk.TclError:
            pass
        self.dl_running = False
        self._dl_preparing = False
        self._dl_cancel_event = None
        self._set_dl_controls(False)
        self._refresh_dl_action_button()
        self._refresh_dl_count()
        self._refresh_dl_overall()
        self._refresh_dl_detail()
        self._refresh_dl_preview_buttons()
        key = "status_dl_cancelled" if cancelled else "status_dl_done"
        self.set_status(key, created=self._dl_ok, failed=self._dl_failed, skipped=self._dl_skipped)

    def _dl_progress_stop(self):
        try:
            self.dl_progress.stop()
        except tk.TclError:
            pass

    def _set_dl_controls(self, locked: bool):
        state = "disabled" if locked else "normal"
        for w in (self.dl_link_entry, self.dl_out_entry, self.dl_browse_btn,
                  self.dl_cookie_entry):
            w.configure(state=state)
        if hasattr(self, "dl_level_box"):
            self.dl_level_box.configure(state="disabled" if locked else "readonly")

    def _refresh_dl_action_button(self):
        btn = getattr(self, "dl_action_btn", None)
        if btn is None:
            return
        event = self._dl_cancel_event
        if self.dl_running:
            cancelling = event is not None and event.is_set()
            btn.configure(text=self.t("dl_cancelling" if cancelling else "dl_cancel"),
                          state="disabled" if cancelling else "normal")
        else:
            btn.configure(text=self.t("dl_start"), state="normal")

    def _refresh_dl_count(self):
        if not hasattr(self, "dl_count_var"):
            return
        self.dl_count_var.set(self.t(
            "dl_count", n=len(self.dl_order), created=self._dl_ok,
            failed=self._dl_failed, skipped=self._dl_skipped,
        ))

    def _refresh_dl_overall(self):
        if not hasattr(self, "dl_overall_var"):
            return
        total = self._dl_total
        if total <= 0:
            self.dl_overall_var.set("")
            if not self.dl_running:
                self.dl_progress_var.set(0.0)
            return
        total_pct = 0.0
        for iid in self.dl_order:
            item = self.dl_items.get(iid)
            if not item:
                continue
            state = item["state"]
            if state in DL_DONE_STATES or state in ("failed", "skipped", "cancelled"):
                total_pct += 100.0
            elif state == "downloading":
                total_pct += max(0.0, min(100.0, float(item.get("progress") or 0.0)))
        self.dl_progress_var.set(total_pct / total)
        self.dl_overall_var.set(f"{self._dl_done}/{total}")

    def _dl_error_text(self, code: str, detail: str = "") -> str:
        key = DL_ERROR_KEYS.get(code, "dl_err_unknown")
        if key == "dl_err_unknown" and not detail:
            detail = code
        return self.t(key, detail=detail)

    def _dl_row_values(self, iid: str):
        item = self.dl_items[iid]
        track = item["track"]
        state = item["state"]
        if state in DL_DONE_STATES:
            progress = "100%"
        elif state == "downloading":
            if item["total"] > 0:
                progress = f"{item['progress']:.0f}%"
            elif item["downloaded"] > 0:
                progress = _fmt_size(item["downloaded"])
            else:
                progress = "…"
        else:
            progress = "—"
        return (
            str(item["index"]),
            track.name,
            track.artists or "—",
            self.t("dl_state_" + state),
            progress,
        )

    def _dl_row_tags(self, iid: str):
        item = self.dl_items[iid]
        state = item["state"]
        special = {
            "done": ("dl_done",),
            "trial": ("dl_trial",),
            "failed": ("dl_fail",),
            "skipped": ("dl_skip",),
            "cancelled": ("dl_cancel",),
        }.get(state)
        if special is not None:
            return special
        return ("odd",) if (item["index"] - 1) % 2 else ("even",)

    def _render_dl_row(self, iid: str):
        if iid not in self.dl_items or not self.dl_tree.exists(iid):
            return
        self.dl_tree.item(iid, values=self._dl_row_values(iid), tags=self._dl_row_tags(iid))

    def _selected_dl_iid(self) -> str | None:
        sel = self.dl_tree.selection() if hasattr(self, "dl_tree") else ()
        return sel[0] if sel else None

    def _on_dl_select(self, _event=None):
        self._refresh_dl_detail()
        self._refresh_dl_preview_buttons()

    def _on_dl_double_click(self, event):
        if not hasattr(self, "dl_tree"):
            return
        if self.dl_tree.identify_region(event.x, event.y) != "cell":
            return
        self._preview_selected()

    # ------------------------------------------------------------------ 输入框右键菜单
    def _on_entry_right_click(self, event):
        """输入框右键菜单：剪切 / 复制 / 粘贴 / 全选（仅对可用输入框生效）。"""
        widget = event.widget
        try:
            if str(widget.cget("state")) == "disabled":
                return "break"
        except tk.TclError:
            return "break"
        widget.focus_set()
        self._entry_menu_widget = widget
        try:
            has_sel = bool(widget.selection_present())
        except tk.TclError:
            has_sel = False
        try:
            has_clip = bool(self.root.clipboard_get())
        except tk.TclError:
            has_clip = False
        try:
            has_text = bool(widget.get())
        except tk.TclError:
            has_text = False
        states = {
            "entry_menu_cut": "normal" if has_sel else "disabled",
            "entry_menu_copy": "normal" if has_sel else "disabled",
            "entry_menu_paste": "normal" if has_clip else "disabled",
            "entry_menu_select_all": "normal" if has_text else "disabled",
        }
        for idx, key in enumerate(ENTRY_MENU_KEYS):
            self.entry_menu.entryconfigure(idx, label=self.t(key), state=states[key])
        try:
            self.entry_menu.tk_popup(int(event.x_root), int(event.y_root))
        finally:
            self.entry_menu.grab_release()
        return "break"

    def _on_entry_menu(self, key: str):
        widget = self._entry_menu_widget
        if widget is None:
            return
        try:
            if not widget.winfo_exists() or str(widget.cget("state")) == "disabled":
                return
            widget.focus_set()
            if key == "entry_menu_select_all":
                widget.selection_range(0, "end")
                widget.icursor("end")
            else:
                event_name = ENTRY_MENU_EVENTS.get(key)
                if event_name:
                    widget.event_generate(event_name)
        except tk.TclError:
            pass

    def _on_dl_right_click(self, event):
        """下载列表右键菜单：选中行后弹出查看信息 / 在资源管理器中打开。"""
        if not hasattr(self, "dl_tree"):
            return "break"
        iid = self.dl_tree.identify_row(event.y)
        if not iid:
            return "break"
        self.dl_tree.selection_set(iid)
        self.dl_tree.focus(iid)
        self._on_dl_select()
        self._dl_menu_iid = iid
        item = self.dl_items.get(iid) or {}
        path = item.get("path")
        can_open = isinstance(path, Path) and path.is_file()
        self.dl_menu.entryconfigure(0, label=self.t("dl_menu_view_info"), state="normal")
        self.dl_menu.entryconfigure(1, label=self.t("dl_menu_open_explorer"),
                                    state="normal" if can_open else "disabled")
        try:
            self.dl_menu.tk_popup(int(event.x_root), int(event.y_root))
        finally:
            self.dl_menu.grab_release()
        return "break"

    def _dl_menu_target_iid(self) -> str | None:
        iid = self._dl_menu_iid
        if iid in self.dl_items:
            return iid
        iid = self._selected_dl_iid()
        return iid if iid in self.dl_items else None

    def _dl_menu_view_info(self):
        iid = self._dl_menu_target_iid()
        if iid is None:
            return
        item = self.dl_items[iid]
        path = item.get("path")
        if not isinstance(path, Path) or not path.is_file():
            self._show_dl_info(item, None, self.t("dl_err_preview_missing"))
            return
        self._dl_info_token += 1
        token = self._dl_info_token
        threading.Thread(
            target=self._dl_info_worker,
            args=(token, iid, path),
            daemon=True,
        ).start()

    def _dl_info_worker(self, token: int, iid: str, path: Path):
        data: dict = {"iid": iid, "error": ""}
        try:
            data["size"] = path.stat().st_size
            info = analyzer.probe_media(path)
            data["spec"] = declared_spec(info)
            data["duration"] = info.duration_sec
            data["bitrate"] = info.avg_bitrate_kbps
        except Exception as exc:  # noqa: BLE001
            data["error"] = str(exc)
        self.post("dl_info_ready", str(token), data)

    def _handle_dl_info_ready(self, token: str, payload: dict):
        try:
            if int(token) != self._dl_info_token:
                return
        except (TypeError, ValueError):
            return
        iid = payload.get("iid")
        item = self.dl_items.get(iid) if iid else None
        if item is None:
            return
        error = payload.get("error") or ""
        if error:
            self._show_dl_info(item, None, self.t("dl_err_probe", detail=error))
        else:
            self._show_dl_info(item, payload, "")

    def _dl_info_text(self, item: dict, probed: dict | None = None, error: str = "") -> str:
        track = item["track"]
        lines = [
            self.t("dl_info_name") + ": " + track.name,
            self.t("dl_info_artist") + ": " + (track.artists or "—"),
            self.t("dl_info_album") + ": " + (track.album or "—"),
            self.t("dl_info_status") + ": " + self.t("dl_state_" + item["state"]),
        ]
        level = item.get("level")
        if level in DL_LEVEL_LABEL_KEYS:
            lines.append(self.t("dl_info_quality") + ": " + self.t(DL_LEVEL_LABEL_KEYS[level]))
        path = item.get("path")
        if isinstance(path, Path):
            lines.append(self.t("dl_info_path") + ": " + str(path))
        if probed:
            if probed.get("spec"):
                lines.append(self.t("dl_info_spec") + ": " + str(probed["spec"]))
            try:
                duration = float(probed.get("duration") or 0)
            except (TypeError, ValueError):
                duration = 0.0
            if duration > 0:
                lines.append(self.t("dl_info_duration") + ": " + _fmt_duration(duration))
            try:
                bitrate = float(probed.get("bitrate") or 0)
            except (TypeError, ValueError):
                bitrate = 0.0
            if bitrate > 0:
                lines.append(self.t("dl_info_bitrate") + ": " + f"{bitrate:.1f} kbps")
            try:
                size = int(probed.get("size") or 0)
            except (TypeError, ValueError):
                size = 0
            if size > 0:
                lines.append(self.t("dl_info_size") + ": " + _fmt_size(size))
        if error:
            lines.append(error)
        return "\n".join(lines)

    def _show_dl_info(self, item: dict, probed: dict | None, error: str = ""):
        messagebox.showinfo(
            self.t("dl_info_title"),
            self._dl_info_text(item, probed, error),
            parent=self.root,
        )

    def _dl_menu_open_explorer(self):
        iid = self._dl_menu_target_iid()
        if iid is None:
            return
        path = self.dl_items[iid].get("path")
        if not isinstance(path, Path) or not path.is_file():
            messagebox.showinfo(self.t("dl_title"), self.t("dl_err_preview_missing"),
                                parent=self.root)
            return
        try:
            _reveal_in_explorer(path)
        except OSError as exc:
            messagebox.showerror(self.t("dl_title"),
                                 self.t("dl_open_failed", detail=str(exc)),
                                 parent=self.root)

    def _refresh_dl_detail(self):
        lbl = getattr(self, "dl_detail_lbl", None)
        if lbl is None:
            return
        iid = self._selected_dl_iid()
        if iid is None or iid not in self.dl_items:
            lbl.configure(text=self.t("dl_detail_idle"))
            return
        item = self.dl_items[iid]
        state = item["state"]
        if state == "done":
            lbl.configure(text=self.t("dl_detail_saved", path=item.get("path") or ""))
        elif state == "trial":
            lbl.configure(text=self.t("dl_detail_trial", path=item.get("path") or ""))
        elif state == "failed":
            msg = self._dl_error_text(item.get("code") or "unknown", item.get("detail") or "")
            lbl.configure(text=self.t("dl_detail_error", msg=msg))
        elif state == "skipped":
            msg = self._dl_error_text(item.get("code") or "no_url", item.get("detail") or "")
            lbl.configure(text=self.t("dl_detail_skipped", msg=msg))
        elif state == "cancelled":
            lbl.configure(text=self.t("dl_detail_cancelled"))
        else:
            lbl.configure(text=self.t("dl_state_" + state))

    def _browse_download_folder(self):
        if self.dl_running:
            return
        current = self.dl_out_var.get().strip()
        kwargs = {"parent": self.root, "title": self.t("dlg_choose_out")}
        try:
            if current and Path(current).expanduser().is_dir():
                kwargs["initialdir"] = str(Path(current).expanduser())
        except OSError:
            pass
        folder = filedialog.askdirectory(**kwargs)
        if folder:
            self.dl_out_var.set(folder)
            save_download_dir(folder)

    def _open_download_folder(self):
        entry = self.dl_out_var.get().strip()
        if not entry:
            messagebox.showinfo(self.t("dlg_out_title"), self.t("dlg_out_none"), parent=self.root)
            return
        p = Path(entry).expanduser()
        if not p.exists():
            messagebox.showinfo(self.t("dlg_out_title"), self.t("dlg_out_missing", p=p), parent=self.root)
            return
        _open_path(p, self.t("dlg_open_failed"))

    # ------------------------------------------------------------------ 下载后预览
    def _set_preview_state(self, key: str, **kwargs):
        self._preview_state = (key, kwargs)
        self._refresh_dl_preview_label()

    def _refresh_dl_preview_label(self):
        lbl = getattr(self, "dl_preview_lbl", None)
        if lbl is None:
            return
        key, kwargs = self._preview_state
        lbl.configure(text=self.t(key, **kwargs))

    def _selected_previewable(self) -> tuple[str | None, Path | None]:
        """返回当前选中行 iid 与可预览路径（未完成 / 文件缺失时路径为 None）。"""
        iid = self._selected_dl_iid()
        if iid is None or iid not in self.dl_items:
            return None, None
        item = self.dl_items[iid]
        if item["state"] not in DL_DONE_STATES:
            return iid, None
        path = item.get("path")
        if not isinstance(path, Path) or not path.is_file():
            return iid, None
        return iid, path

    def _refresh_dl_preview_buttons(self):
        play_btn = getattr(self, "dl_play_btn", None)
        pause_btn = getattr(self, "dl_pause_btn", None)
        replay_btn = getattr(self, "dl_replay_btn", None)
        if play_btn is None or pause_btn is None or replay_btn is None:
            return
        iid = self._selected_dl_iid()
        can_preview = False
        if iid is not None and iid in self.dl_items:
            item = self.dl_items[iid]
            path = item.get("path")
            can_preview = (item["state"] in DL_DONE_STATES
                           and isinstance(path, Path) and path.is_file())
        preparing = self._preview_preparing_token is not None
        playing = self._preview_playing_token is not None and not self._preview_paused
        same = self._preview_iid == iid
        # 播放：选中可预览曲目；暂停同一首时可续播；正在播放同一首时禁用
        play_btn.set_enabled(can_preview and not preparing and not (playing and same))
        # 暂停：仅在真正播放中可用
        pause_btn.set_enabled(playing and not preparing)
        # 重播：选中可预览曲目（准备期间禁用，避免重复提交）
        replay_btn.set_enabled(can_preview and not preparing)
        # 进度条：已解码且处于播放 / 暂停会话中可拖动（准备期间禁用）
        seek_bar = getattr(self, "dl_seek_bar", None)
        if seek_bar is not None:
            seek_bar.set_enabled(
                self._preview_playing_token is not None
                and self._preview_wav is not None
                and self._preview_duration > 0
                and not preparing
            )

    def _reset_preview_session(self):
        self._cancel_preview_tick()
        self._preview_preparing_token = None
        self._preview_playing_token = None
        self._preview_iid = None
        self._preview_wav = None
        self._preview_duration = 0.0
        self._preview_offset = 0.0
        self._preview_started_at = 0.0
        self._preview_paused = False
        self._reset_preview_progress()

    def _cancel_preview_timer(self):
        if self._preview_after is not None:
            try:
                self.root.after_cancel(self._preview_after)
            except tk.TclError:
                pass
            self._preview_after = None

    # ------------------------------------------------------------------ 预览进度与音量
    @staticmethod
    def _volume_pct_text(volume: float) -> str:
        return f"{int(round(float(volume) * 100))}%"

    def _refresh_dl_volume_label(self):
        lbl = getattr(self, "dl_volume_pct_lbl", None)
        if lbl is not None:
            lbl.configure(text=self._volume_pct_text(getattr(self, "_preview_volume", 1.0)))

    def _on_dl_volume_change(self, value: float):
        # 拖动过程中只刷新百分比文字，松手后再重启播放应用新音量
        lbl = getattr(self, "dl_volume_pct_lbl", None)
        if lbl is not None:
            lbl.configure(text=self._volume_pct_text(value))

    def _apply_dl_volume(self, value: float):
        """音量滑条松手 / 键盘调整后生效：播放中立即从当前位置按新音量续播。"""
        try:
            volume = max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            volume = 1.0
        self._preview_volume = volume
        self._refresh_dl_volume_label()
        token = self._preview_playing_token
        if (token is None or self._preview_paused
                or self._preview_preparing_token is not None):
            return
        if self._preview_wav is None or self._preview_duration <= 0:
            return
        elapsed = self._preview_elapsed()
        self._cancel_preview_timer()
        self._cancel_preview_tick()
        self.preview.stop()
        if elapsed >= self._preview_duration - 0.05:
            self._on_preview_timer(token)
            return
        try:
            remaining = self.preview.play(self._preview_wav, elapsed, volume)
        except audio_preview.PreviewError as exc:
            self._set_preview_error(exc.code, exc.detail or str(exc))
            return
        self._preview_offset = elapsed
        self._preview_started_at = time.monotonic()
        self._set_preview_progress(elapsed, self._preview_duration)
        self._schedule_preview_timer(token, remaining)
        self._schedule_preview_tick(token)

    def _preview_elapsed(self) -> float:
        """当前播放位置（秒）：暂停时即记录偏移，播放中按单调时钟累加。"""
        if self._preview_paused or self._preview_playing_token is None:
            elapsed = self._preview_offset
        else:
            elapsed = self._preview_offset + max(
                0.0, time.monotonic() - self._preview_started_at)
        if self._preview_duration > 0:
            elapsed = min(elapsed, self._preview_duration)
        return max(0.0, elapsed)

    def _update_dl_time_label(self, position: float, total: float):
        lbl = getattr(self, "dl_time_lbl", None)
        if lbl is not None:
            lbl.configure(text=f"{_fmt_clock(position)} / {_fmt_clock(total)}")

    def _reset_preview_progress(self):
        bar = getattr(self, "dl_seek_bar", None)
        if bar is not None:
            bar.set_value(0.0)
            bar.set_enabled(False)
        self._update_dl_time_label(0.0, 0.0)

    def _set_preview_progress(self, position: float, total: float | None = None):
        if total is None:
            total = self._preview_duration
        try:
            total = float(total)
            position = float(position)
        except (TypeError, ValueError):
            total, position = 0.0, 0.0
        bar = getattr(self, "dl_seek_bar", None)
        if bar is not None:
            bar.set_value((position / total) if total > 0 else 0.0)
        self._update_dl_time_label(position, total)

    def _on_dl_seek_drag(self, frac: float):
        # 拖动过程中只更新时间文字；松手后由 _seek_preview 真正跳转
        if self._preview_duration > 0:
            self._update_dl_time_label(frac * self._preview_duration, self._preview_duration)

    def _seek_preview(self, frac: float):
        """进度条点击 / 拖拽松手后跳转：播放中立即从目标位置续播，暂停中仅定位。"""
        token = self._preview_playing_token
        if (token is None or self._preview_wav is None
                or self._preview_duration <= 0
                or self._preview_preparing_token is not None):
            return
        frac = max(0.0, min(1.0, float(frac)))
        duration = self._preview_duration
        target = frac * duration
        if frac >= 1.0 or target >= duration - 0.05:
            self._cancel_preview_timer()
            self._cancel_preview_tick()
            self._preview_paused = False
            self._on_preview_timer(token)
            return
        self._cancel_preview_timer()
        self._cancel_preview_tick()
        self.preview.stop()
        if self._preview_paused:
            self._preview_offset = target
            self._preview_started_at = 0.0
            self._set_preview_progress(target, duration)
            self._refresh_dl_preview_buttons()
            return
        try:
            remaining = self.preview.play(self._preview_wav, target, self._preview_volume)
        except audio_preview.PreviewError as exc:
            self._set_preview_error(exc.code, exc.detail or str(exc))
            return
        self._preview_offset = target
        self._preview_started_at = time.monotonic()
        self._set_preview_progress(target, duration)
        self._refresh_dl_preview_buttons()
        self._schedule_preview_timer(token, remaining)
        self._schedule_preview_tick(token)

    def _cancel_preview_tick(self):
        job = getattr(self, "_preview_tick_after", None)
        if job is not None:
            try:
                self.root.after_cancel(job)
            except tk.TclError:
                pass
            self._preview_tick_after = None

    def _schedule_preview_tick(self, token: int):
        self._cancel_preview_tick()
        self._preview_tick_after = self.root.after(
            200, lambda t=token: self._on_preview_tick(t))

    def _on_preview_tick(self, token: int):
        self._preview_tick_after = None
        if token != self._preview_playing_token or self._preview_paused:
            return
        duration = self._preview_duration
        if duration > 0:
            elapsed = self._preview_elapsed()
            bar = getattr(self, "dl_seek_bar", None)
            dragging = bar is not None and bar.is_dragging()
            if not dragging:
                if bar is not None:
                    bar.set_value(elapsed / duration)
                self._update_dl_time_label(elapsed, duration)
        self._schedule_preview_tick(token)

    def _schedule_preview_timer(self, token: int, seconds: float):
        self._cancel_preview_timer()
        try:
            seconds = float(seconds)
        except (TypeError, ValueError):
            seconds = 0.0
        if seconds > 0:
            ms = max(200, int(seconds * 1000) + 300)
            self._preview_after = self.root.after(
                ms, lambda t=token: self._on_preview_timer(t))

    def _set_preview_error(self, code: str, detail: str = ""):
        self._cancel_preview_timer()
        self.preview.stop()
        self._reset_preview_session()
        if code == "unsupported":
            self._set_preview_state("dl_preview_unsupported")
        else:
            msg = self._dl_error_text(code, detail)
            self._set_preview_state("dl_preview_failed", msg=msg)
        self._refresh_dl_preview_buttons()

    def _play_selected(self):
        """播放按钮：未播放时开始预览；同一首暂停中则从暂停位置续播。"""
        iid, path = self._selected_previewable()
        if iid is None:
            return
        item = self.dl_items[iid]
        if item["state"] not in DL_DONE_STATES:
            return
        if path is None:
            self._stop_preview(update_state=False)
            self._set_preview_state("dl_preview_failed",
                                    msg=self._dl_error_text("missing"))
            self._refresh_dl_preview_buttons()
            return
        if (self._preview_paused and self._preview_iid == iid
                and self._preview_playing_token is not None
                and self._preview_wav is not None and self._preview_wav.is_file()):
            token = self._preview_playing_token
            if (self._preview_duration > 0
                    and self._preview_offset >= self._preview_duration - 0.05):
                self._start_preview_selected(iid, path)
                return
            try:
                remaining = self.preview.play(
                    self._preview_wav, self._preview_offset, self._preview_volume)
            except audio_preview.PreviewError as exc:
                self._set_preview_error(exc.code, exc.detail or str(exc))
                return
            self._preview_paused = False
            self._preview_started_at = time.monotonic()
            self._set_preview_state("dl_preview_playing", name=item["track"].name)
            self._set_preview_progress(self._preview_offset, self._preview_duration)
            self._refresh_dl_preview_buttons()
            self._schedule_preview_timer(token, remaining)
            self._schedule_preview_tick(token)
            return
        self._start_preview_selected(iid, path)

    def _start_preview_selected(self, iid: str, path: Path):
        item = self.dl_items[iid]
        self._stop_preview(update_state=False)
        self._preview_token += 1
        token = self._preview_token
        self._preview_preparing_token = token
        self._preview_iid = iid
        self._preview_wav = None
        self._preview_duration = 0.0
        self._preview_offset = 0.0
        self._preview_started_at = 0.0
        self._preview_paused = False
        self._set_preview_state("dl_preview_preparing", name=item["track"].name)
        self._refresh_dl_preview_buttons()
        threading.Thread(
            target=self._preview_worker,
            args=(token, iid, path),
            daemon=True,
        ).start()

    def _preview_selected(self):
        """双击列表行：等价于点击播放。"""
        self._play_selected()

    def _replay_selected(self):
        """重播按钮：从头播放当前选中曲目。"""
        iid, path = self._selected_previewable()
        if iid is None:
            return
        item = self.dl_items[iid]
        if item["state"] not in DL_DONE_STATES:
            return
        if path is None:
            self._stop_preview(update_state=False)
            self._set_preview_state("dl_preview_failed",
                                    msg=self._dl_error_text("missing"))
            self._refresh_dl_preview_buttons()
            return
        if (self._preview_iid == iid and self._preview_wav is not None
                and self._preview_wav.is_file() and self._preview_duration > 0):
            self._cancel_preview_timer()
            self.preview.stop()
            self._preview_token += 1
            token = self._preview_token
            self._preview_preparing_token = None
            self._preview_playing_token = None
            self._preview_paused = False
            try:
                remaining = self.preview.play(
                    self._preview_wav, 0.0, self._preview_volume)
            except audio_preview.PreviewError as exc:
                self._set_preview_error(exc.code, exc.detail or str(exc))
                return
            self._preview_playing_token = token
            self._preview_offset = 0.0
            self._preview_started_at = time.monotonic()
            self._set_preview_state("dl_preview_playing", name=item["track"].name)
            self._set_preview_progress(0.0, self._preview_duration)
            self._refresh_dl_preview_buttons()
            self._schedule_preview_timer(token, remaining)
            self._schedule_preview_tick(token)
            return
        self._start_preview_selected(iid, path)

    def _pause_preview(self):
        """暂停按钮：记录已播放位置并停止 winsound，之后可由播放续播。"""
        token = self._preview_playing_token
        if token is None or self._preview_paused or self._preview_preparing_token is not None:
            return
        elapsed = self._preview_elapsed()
        if self._preview_duration > 0 and elapsed >= self._preview_duration - 0.05:
            self._cancel_preview_timer()
            self._cancel_preview_tick()
            self._on_preview_timer(token)
            return
        self._cancel_preview_timer()
        self._cancel_preview_tick()
        self._preview_offset = max(0.0, elapsed)
        self._preview_paused = True
        self.preview.stop()
        item = self.dl_items.get(self._preview_iid) if self._preview_iid else None
        name = item["track"].name if item else ""
        self._set_preview_state("dl_preview_paused", name=name)
        self._set_preview_progress(self._preview_offset, self._preview_duration)
        self._refresh_dl_preview_buttons()

    def _preview_worker(self, token: int, iid: str, path: Path):
        try:
            wav, duration = self.preview.prepare(path)
            self.post("dl_preview_ready", token, {
                "wav": str(wav), "duration": duration, "iid": iid,
            })
        except audio_preview.PreviewError as exc:
            self.post("dl_preview_error", token, {"code": exc.code, "detail": exc.detail})
        except Exception as exc:  # noqa: BLE001
            self.post("dl_preview_error", token, {"code": "unknown", "detail": str(exc)})

    def _handle_preview_ready(self, token: int, payload: dict):
        if token != self._preview_token or self._preview_preparing_token != token:
            return
        iid = payload.get("iid")
        item = self.dl_items.get(iid) if iid else None
        name = item["track"].name if item else ""
        wav = Path(payload["wav"])
        try:
            remaining = self.preview.play(wav, 0.0, self._preview_volume)
        except audio_preview.PreviewError as exc:
            self._set_preview_error(exc.code, exc.detail or str(exc))
            return
        try:
            duration = float(payload.get("duration") or 0)
        except (TypeError, ValueError):
            duration = 0.0
        if duration <= 0:
            duration = remaining
        self._preview_preparing_token = None
        self._preview_playing_token = token
        self._preview_iid = iid
        self._preview_wav = wav
        self._preview_duration = duration
        self._preview_offset = 0.0
        self._preview_started_at = time.monotonic()
        self._preview_paused = False
        self._set_preview_state("dl_preview_playing", name=name)
        self._set_preview_progress(0.0, duration)
        self._refresh_dl_preview_buttons()
        self._schedule_preview_timer(token, duration)
        self._schedule_preview_tick(token)

    def _handle_preview_error(self, token: int, payload: dict):
        if token != self._preview_token or self._preview_preparing_token != token:
            return
        self._set_preview_error(payload.get("code") or "unknown",
                                payload.get("detail") or "")

    def _on_preview_timer(self, token: int):
        self._preview_after = None
        if token != self._preview_playing_token or self._preview_paused:
            return
        self._preview_token += 1
        self._reset_preview_session()
        self.preview.stop()
        self._set_preview_state("dl_preview_stopped")
        self._refresh_dl_preview_buttons()

    def _stop_preview(self, update_state: bool = True):
        self._cancel_preview_timer()
        self._preview_token += 1
        self._reset_preview_session()
        self.preview.stop()
        if update_state:
            self._set_preview_state("dl_preview_stopped")
            self._refresh_dl_preview_buttons()

    # ------------------------------------------------------------------ 添加/清空
    def add_files(self):
        pattern = " ".join("*" + e for e in sorted(AUDIO_EXTS))
        filetypes = [(self.t("filetype_audio"), pattern), (self.t("filetype_all"), "*.*")]
        self._add_files(add_files_dialog(self.root, self.t("dlg_select_files"), filetypes))

    def add_folder(self):
        self._add_files(add_folder_dialog(self.root, self.t("dlg_select_folder")))

    def _insert_row(self, tree, iid, values, tags=()):
        n = len(tree.get_children())
        zebra = ("odd",) if n % 2 else ("even",)
        tree.insert("", "end", iid=iid, values=values, tags=tags or zebra)

    def _add_files(self, paths: list[Path]) -> int:
        new = []
        for p in paths:
            iid = _safe_resolve(p)
            if iid in self.files:
                continue
            self.files[iid] = p
            new.append((iid, p))
        if not new:
            return 0
        for iid, p in new:
            self.file_status[iid] = "unchecked"
            self._insert_row(self.files_tree, iid, (p.name, str(p.parent), self.t("file_status_unchecked")))
        self._persist()
        self._refresh_counts()
        return len(new)

    def _persist(self):
        save_files(list(self.files.values()))

    def _forget_file(self, iid: str):
        """从文件列表及所有状态/结果表中彻底移除一个 iid（不碰磁盘文件）。"""
        self.files.pop(iid, None)
        self.cache.pop(iid, None)
        self.file_status.pop(iid, None)
        self.ups_state.pop(iid, None)
        self.comp_state.pop(iid, None)
        self.conv_rows.pop(iid, None)
        had_bpm = iid in self.bpm_rows or iid in self.bpm_pending or iid in self.bpm_offsets
        self.bpm_rows.pop(iid, None)
        self.bpm_pending.discard(iid)
        self.bpm_offsets.pop(iid, None)
        if self._bpm_offset_dlg_iid == iid:
            self._close_bpm_offsets_dialog()
        for tree in (self.ups_tree, self.comp_tree, self.conv_tree):
            if tree.exists(iid):
                tree.delete(iid)
        if had_bpm:
            self._render_bpm_view()

    def _render_file_row(self, iid: str):
        p = self.files.get(iid)
        if p is None or not self.files_tree.exists(iid):
            return
        st = self.file_status.get(iid, "unchecked")
        self.files_tree.item(iid, values=(p.name, str(p.parent), self.t("file_status_" + st)))

    def _render_ups_row(self, iid: str):
        p = self.files.get(iid)
        if p is None or not self.ups_tree.exists(iid):
            return
        st = self.ups_state.get(iid, "done")
        d = self.cache.get(iid, {})
        if st == "pending":
            values = (p.name, self.t("checking_short"), "", "")
        elif st == "error" or not d.get("info") or not d.get("spec"):
            values = (p.name, self.t("failed_word"), "—", d.get("error", ""))
        else:
            info, spec = d["info"], d["spec"]
            cutoff = "—" if spec.cutoff_khz is None else f"{spec.cutoff_khz:.1f} kHz"
            values = (p.name, declared_spec(info), cutoff, self.t(VERDICT_KEY[spec.verdict]))
        self.ups_tree.item(iid, values=values)

    def _render_comp_row(self, iid: str):
        p = self.files.get(iid)
        if p is None or not self.comp_tree.exists(iid):
            return
        st = self.comp_state.get(iid, "pending")
        d = self.cache.get(iid, {})
        if st == "pending":
            values = (p.name, "…", "…", "…", "…", "…")
        elif st == "error" or d.get("report") is None:
            values = (p.name, self.t("failed_word"), "", "", "", self.t("failed_word"))
        else:
            info, report = d["info"], d["report"]
            fmt_rule, br_rule, sr_rule, _min_rule, no_up_rule = report.rules
            if fmt_rule.status is compliance.RuleStatus.PASS:
                fmt = self.t("fmt_pass_prefix") + ("MP3" if compliance.is_mp3(info) else "Ogg Vorbis")
            elif fmt_rule.status is compliance.RuleStatus.FAIL:
                fmt = self.t("fmt_fail_prefix") + (info.codec or self.t("format_word"))
            else:
                fmt = self.t("status_unknown")
            values = (
                p.name, fmt,
                f"{self.t(STATUS_KEY[br_rule.status])} {info.avg_bitrate_kbps:.1f} kbps",
                f"{self.t(STATUS_KEY[sr_rule.status])} {fmt_sr(info.sample_rate)}",
                self.t(STATUS_KEY[no_up_rule.status]),
                self.t(OVERALL_KEY[report.overall]),
            )
        self.comp_tree.item(iid, values=values)

    def _render_conv_row(self, iid: str):
        p = self.files.get(iid)
        if p is None or not self.conv_tree.exists(iid):
            return
        row = self.conv_rows.get(iid, {"state": "analyzing", "message": ""})
        state = row["state"]
        d = self.cache.get(iid, {})
        info = d.get("info")
        if info:
            spec, hints = declared_spec(info), self._hints(info, d.get("spec"))
        else:
            spec, hints = self.t("analyzing"), ""
        if state == "analyzing":
            values = (p.name, spec, hints, self.t("conv_pending"), "")
        elif state == "read_error":
            values = (p.name, self.t("failed_word"), "", self.t("conv_read_failed"), row.get("message", ""))
        elif state == "converting":
            values = (p.name, spec, hints, self.t("conv_converting"), "")
        elif state == "created":
            values = (p.name, spec, hints, self.t("conv_created"), row.get("message", ""))
        elif state == "skipped_compliant":
            values = (p.name, spec, hints, self.t("conv_skipped_compliant"),
                      self.t("conv_msg_skipped_compliant"))
        elif state == "skipped_unconfirmed":
            values = (p.name, spec, hints, self.t("conv_skipped_unconfirmed"),
                      row.get("message") or self.t("conv_msg_skipped_unconfirmed"))
        elif state == "failed":
            msg = row.get("message", "")
            values = (p.name, spec, hints, self.t("conv_failed_prefix", msg=msg[:50]), msg)
        else:  # ready
            values = (p.name, spec, hints, self.t("conv_pending"), "")
        self.conv_tree.item(iid, values=values)

    def _set_conv_state(self, iid: str, state: str, message: str = "", tags=None):
        self.conv_rows[iid] = {"state": state, "message": message}
        if self.conv_tree.exists(iid):
            if tags is not None:
                self.conv_tree.item(iid, tags=tags)
            self._render_conv_row(iid)

    def _hints(self, info: analyzer.MediaInfo, spec) -> str:
        parts = []
        if info.lossless:
            parts.append(self.t("hint_lossless"))
        else:
            parts.append(self.t("hint_lossy", kbps=info.avg_bitrate_kbps_int))
        if (not info.lossless) and info.avg_bitrate_kbps_int < 128:
            parts.append(self.t("hint_low"))
        if spec is not None and spec.verdict in (analyzer.UpsampleVerdict.SUSPECTED_44_OR_LOWER,
                                                 analyzer.UpsampleVerdict.SUSPECTED_48):
            parts.append(self.t("hint_suspected"))
        return self.t("hint_sep").join(parts)

    def _spec_summary(self, spec) -> str:
        if spec.cutoff_khz is None:
            return self.t("spec_unanalyzable")
        v = spec.verdict
        if v is analyzer.UpsampleVerdict.STANDARD_RATE:
            return self.t("spec_summary_standard")
        key = {
            analyzer.UpsampleVerdict.SUSPECTED_44_OR_LOWER: "spec_summary_suspect44",
            analyzer.UpsampleVerdict.SUSPECTED_48: "spec_summary_suspect48",
            analyzer.UpsampleVerdict.NO_EVIDENCE: "spec_summary_no_evidence",
            analyzer.UpsampleVerdict.UNCERTAIN: "spec_summary_uncertain",
        }.get(v, "spec_summary_uncertain")
        return self.t(key, cutoff=spec.cutoff_khz)

    def remove_selected(self):
        """从列表中移除选中的文件（不删除磁盘上的音频），弹窗确认后保存。"""
        if self.checking or self.converting:
            return
        sel = self.files_tree.selection()
        if not sel:
            messagebox.showinfo(self.t("dlg_remove_title"), self.t("dlg_remove_empty"), parent=self.root)
            return
        names = "\n".join("  " + self.files[iid].name for iid in sel)
        if not messagebox.askokcancel(
            self.t("dlg_remove_confirm_title"),
            self.t("dlg_remove_confirm", names=names),
            parent=self.root,
        ):
            return
        for iid in sel:
            self.files_tree.delete(iid)
            self._forget_file(iid)
        self._persist()
        self._refresh_counts()
        self.set_status("status_removed", n=len(sel))
        # 清理被移除选中项留下的详情/图
        if not self.ups_tree.selection():
            self._set_text(self.ups_detail, "")
            self.ups_canvas.delete("all")
            self._last_spectrum = None
        if not self.comp_tree.selection():
            self._set_text(self.comp_detail, "")
        if not self.conv_tree.selection():
            self._set_text(self.conv_detail, "")

    def refresh_list(self):
        """重新扫描磁盘：移除已丢失/被删的音频，并后台更新仍存在文件的信息。"""
        if self.checking or self.converting:
            return
        removed = [iid for iid, p in self.files.items()
                   if not (p.is_file() and p.suffix.lower() in AUDIO_EXTS)]
        for iid in removed:
            self.files_tree.delete(iid)
            self._forget_file(iid)
        self._persist()
        self._refresh_counts()
        if removed:
            self.set_status("status_refresh_removed", n=len(removed))
        else:
            self.set_status("status_refresh_ok")
        # 后台重新探测仍存在的文件，更新源规格与质量提示
        todo = list(self.files.keys())
        if todo:
            threading.Thread(target=self._precheck_worker, args=(todo,), daemon=True).start()

    def clear_all(self):
        if self.checking or self.converting:
            return
        self.files_tree.delete(*self.files_tree.get_children())
        self.files.clear()
        self.cache.clear()
        self.file_status.clear()
        self.conv_rows.clear()
        self._clear_result_tabs()
        self.set_status("status_ready")
        self._persist()
        self._refresh_counts()

    def _clear_check_tabs(self):
        self.ups_tree.delete(*self.ups_tree.get_children())
        self.comp_tree.delete(*self.comp_tree.get_children())
        self.ups_state.clear()
        self.comp_state.clear()
        self._set_text(self.ups_detail, "")
        self._set_text(self.comp_detail, "")
        self.ups_canvas.delete("all")
        self._last_spectrum = None

    def _clear_result_tabs(self):
        self._clear_check_tabs()
        self.conv_tree.delete(*self.conv_tree.get_children())
        self.conv_rows.clear()
        self._set_text(self.conv_detail, "")
        self.bpm_rows.clear()
        self.bpm_offsets.clear()
        self.bpm_pending.clear()
        self._close_bpm_offsets_dialog()
        self._render_bpm_view()

    # ------------------------------------------------------------------ 选中变化
    def on_file_select(self, _event=None):
        if self.converting:
            return
        sel = self.files_tree.selection()
        self._rebuild_convert_list(sel)
        self._refresh_counts()
        # 为尚未分析的选中文件做预检（供转换页显示规格/提示）
        todo = [iid for iid in sel if self.cache.get(iid, {}).get("info") is None]
        if todo:
            threading.Thread(target=self._precheck_worker, args=(todo,), daemon=True).start()

    def _rebuild_convert_list(self, sel: list[str]):
        self.conv_tree.delete(*self.conv_tree.get_children())
        self.conv_rows = {}
        for iid in sel:
            p = self.files[iid]
            d = self.cache.get(iid, {})
            if d.get("info"):
                self.conv_rows[iid] = {"state": "ready", "message": ""}
            elif d.get("error"):
                self.conv_rows[iid] = {"state": "read_error", "message": d["error"]}
            else:
                self.conv_rows[iid] = {"state": "analyzing", "message": ""}
            self._insert_row(self.conv_tree, iid, (p.name, "", "", "", ""))
            self._render_conv_row(iid)

    def _precheck_worker(self, iids):
        for iid in iids:
            if iid not in self.files:
                continue
            path = self.files[iid]
            try:
                info = analyzer.probe_media(path)
                spec = analyzer.analyze_upsampling(path, info)
                self.post("precheck", iid, {"info": info, "spec": spec, "error": None})
            except Exception as exc:  # noqa: BLE001
                self.post("precheck", iid, {"info": None, "spec": None, "error": str(exc)})

    def _handle_precheck(self, iid, payload):
        d = self.cache.setdefault(iid, {})
        if payload["error"]:
            d["error"] = payload["error"]
            if self.conv_tree.exists(iid):
                self._set_conv_state(iid, "read_error", payload["error"])
            return
        d["info"] = payload["info"]
        d["spec"] = payload["spec"]
        if self.conv_tree.exists(iid):
            self._set_conv_state(iid, "ready")

    # ------------------------------------------------------------------ 检查
    def on_check(self):
        if self.checking or self.converting:
            return
        sel = self.files_tree.selection()
        if not sel:
            messagebox.showinfo(self.t("dlg_check_title"), self.t("dlg_check_empty"), parent=self.root)
            return

        self._clear_check_tabs()
        for iid in sel:
            p = self.files[iid]
            self.ups_state[iid] = "pending"
            self.comp_state[iid] = "pending"
            self._insert_row(self.ups_tree, iid, (p.name, self.t("checking_short"), "", ""))
            self._insert_row(self.comp_tree, iid, (p.name, "…", "…", "…", "…", "…"))

        self.checking = True
        self.check_btn.configure(state="disabled")
        threading.Thread(target=self._check_worker, args=(sel,), daemon=True).start()

    def _check_worker(self, iids):
        total = len(iids)
        for n, iid in enumerate(iids, 1):
            if iid not in self.files:
                continue
            path = self.files[iid]
            self.post("status", None, {"key": "status_checking", "kw": {"n": n, "total": total}})
            try:
                info = analyzer.probe_media(path)
                spec = analyzer.analyze_upsampling(path, info)
                report = compliance.check_file(path, spec=spec)
                self.post("check", iid, {
                    "info": info, "spec": spec, "report": report, "error": None,
                })
            except Exception as exc:  # noqa: BLE001
                self.post("check", iid, {"info": None, "spec": None, "report": None,
                                         "error": str(exc)})
        self.post("check_done", None, {})

    def _handle_check(self, iid, payload):
        d = self.cache.setdefault(iid, {})
        if payload["error"]:
            d["error"] = payload["error"]
            self.file_status[iid] = "failed"
            self.files_tree.item(iid, tags=("st_failed",))
            self._render_file_row(iid)
            self.ups_state[iid] = "error"
            self._render_ups_row(iid)
            self.comp_state[iid] = "error"
            if self.comp_tree.exists(iid):
                self.comp_tree.item(iid, tags=("ov_noncompliant",))
                self._render_comp_row(iid)
            return

        info, spec, report = payload["info"], payload["spec"], payload["report"]
        d.update(info=info, spec=spec, report=report)
        self.file_status[iid] = "checked"
        self.files_tree.item(iid, tags=("st_checked",))
        self._render_file_row(iid)
        self.ups_state[iid] = "done"
        self._render_ups_row(iid)
        self.comp_state[iid] = "done"
        if self.comp_tree.exists(iid):
            self.comp_tree.item(iid, tags=(OVERALL_TAG[report.overall],))
            self._render_comp_row(iid)

        # 同步转换页（若当前选中）
        if self.conv_tree.exists(iid):
            self._set_conv_state(iid, "ready")

    def _handle_check_done(self):
        self.checking = False
        self.check_btn.configure(state="normal")
        self.set_status("status_check_done")

    # ------------------------------------------------------------------ BPM 检测
    def on_bpm_check(self):
        sel = self.files_tree.selection()
        if not sel:
            messagebox.showinfo(self.t("dlg_bpm_title"), self.t("dlg_bpm_empty"), parent=self.root)
            return
        start = []
        for iid in sel:
            self.bpm_rows.setdefault(iid, [])
            if iid not in self.bpm_pending:
                self.bpm_pending.add(iid)
                self.bpm_offsets.pop(iid, None)
                start.append(iid)
        if self._bpm_offset_dlg_iid in start:
            self._close_bpm_offsets_dialog()
        self._render_bpm_view()
        for iid in start:
            threading.Thread(target=self._bpm_worker, args=(iid,), daemon=True).start()

    def _bpm_worker(self, iid: str):
        if iid not in self.files:
            return
        try:
            groups, offsets, code, detail = bpm.analyze_bpm_with_offsets(self.files[iid])
        except Exception as exc:  # noqa: BLE001
            self.post("bpm", iid, {"groups": None, "offsets": [], "error_code": "unknown",
                                   "error_detail": str(exc)})
            return
        self.post("bpm", iid, {"groups": groups, "offsets": offsets, "error_code": code,
                               "error_detail": detail})

    def _bpm_error_text(self, code, detail: str = "") -> str:
        key = BPM_ERROR_KEYS.get(code or "")
        if key is None:
            detail = detail or self.t("bpm_error")
            return self.t("bpm_err_unknown", detail=detail)
        if code in BPM_ERRORS_WITH_DETAIL:
            return self.t(key, detail=detail or self.t("unknown_word"))
        return self.t(key)

    def _handle_bpm(self, iid, payload):
        self.bpm_pending.discard(iid)
        if iid not in self.files:
            return
        groups = payload.get("groups")
        code = payload.get("error_code")
        detail = payload.get("error_detail") or ""
        legacy_error = payload.get("error")
        if groups is None:
            self.bpm_rows[iid] = None
            self.bpm_offsets.pop(iid, None)
            if self._bpm_offset_dlg_iid == iid:
                self._close_bpm_offsets_dialog()
            if code:
                reason = self._bpm_error_text(code, detail)
            elif legacy_error:
                reason = str(legacy_error)
            else:
                reason = self.t("bpm_error")
            self._render_bpm_view()
            self._show_toast(self.t("bpm_error_title"), reason, "error")
            return
        self.bpm_rows[iid] = list(groups)
        if groups:
            offsets = payload.get("offsets")
            if not offsets:
                offsets = [(0, int(groups[0][0]))]
            self.bpm_offsets[iid] = [(int(ms), int(tempo)) for ms, tempo in offsets]
        else:
            self.bpm_offsets.pop(iid, None)
            if self._bpm_offset_dlg_iid == iid:
                self._close_bpm_offsets_dialog()
        self._render_bpm_view()
        if not groups and code:
            self._show_toast(self.t("bpm_error_title"),
                             self._bpm_error_text(code, detail), "error")

    def _show_toast(self, title: str, message: str, kind: str = "error",
                    duration_ms: int = 7000):
        """在窗口右下角弹出提示框（用于 BPM 分析错误等），数秒后自动关闭。"""
        self._hide_toast()
        p = self.p
        accent = p["danger"] if kind == "error" else p["warning"]
        bg = p["danger_bg"] if kind == "error" else p["warning_bg"]
        toast = tk.Toplevel(self.root)
        toast.withdraw()
        toast.overrideredirect(True)
        outer = tk.Frame(toast, bg=accent, padx=1, pady=1)
        outer.pack(fill="both", expand=True)
        body = tk.Frame(outer, bg=bg, padx=12, pady=8)
        body.pack(fill="both", expand=True)
        title_lbl = tk.Label(body, text=title, bg=bg, fg=accent,
                             font=self.font_bold, anchor="w", justify="left")
        title_lbl.pack(fill="x", anchor="w")
        msg_lbl = tk.Label(body, text=message, bg=bg, fg=p["text"],
                           font=self.font_base, anchor="w", justify="left",
                           wraplength=360)
        msg_lbl.pack(fill="x", anchor="w", pady=(3, 0))
        close_lbl = tk.Label(body, text="×", bg=bg, fg=p["muted"],
                             font=self.font_bold, cursor="hand2")
        close_lbl.place(relx=1.0, y=0, anchor="ne", x=-4)
        close_lbl.bind("<Button-1>", lambda _e: self._hide_toast())
        for w in (toast, outer, body, msg_lbl):
            w.bind("<Button-1>", lambda _e: self._hide_toast())
        toast.update_idletasks()
        w = max(260, min(400, toast.winfo_reqwidth()))
        h = toast.winfo_reqheight()
        rx, ry = self.root.winfo_rootx(), self.root.winfo_rooty()
        rw, rh = self.root.winfo_width(), self.root.winfo_height()
        x = rx + rw - w - 20
        y = ry + rh - h - 20
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x = max(0, min(x, sw - w))
        y = max(0, min(y, sh - h))
        toast.geometry(f"{w}x{h}+{x}+{y}")
        toast.deiconify()
        toast.lift()
        self._toast = toast
        self._toast_after = self.root.after(duration_ms, self._hide_toast)

    def _hide_toast(self):
        if self._toast_after is not None:
            try:
                self.root.after_cancel(self._toast_after)
            except tk.TclError:
                pass
            self._toast_after = None
        if self._toast is not None:
            try:
                self._toast.destroy()
            except tk.TclError:
                pass
            self._toast = None

    def _style_bpm_view(self):
        """按当前主题刷新 BPM 结果区背景，并重绘行（含高亮）。"""
        self.bpm_canvas.configure(bg=self.p["surface"])
        self.bpm_list.configure(bg=self.p["surface"])
        self._render_bpm_view()

    def _on_bpm_list_configure(self, _event=None):
        self.bpm_canvas.configure(scrollregion=self.bpm_canvas.bbox("all"))

    def _on_bpm_canvas_configure(self, event):
        self.bpm_canvas.itemconfigure(self.bpm_list_window, width=event.width)

    def _on_bpm_mousewheel(self, event):
        step = int(-event.delta / 120)
        if step == 0:
            step = -1 if event.delta > 0 else 1
        self.bpm_canvas.yview_scroll(step, "units")

    def _bind_bpm_wheel(self, widget):
        widget.bind("<MouseWheel>", self._on_bpm_mousewheel)

    def _bpm_cell_label(self, parent, text, bg, fg, font):
        lbl = tk.Label(parent, text=text, bg=bg, fg=fg, font=font, anchor="w")
        lbl.pack(side="left")
        self._bind_bpm_wheel(lbl)
        return lbl

    def _render_bpm_view(self):
        """重建 BPM 结果列表，并高亮每个文件样本数最高的 BPM 分组。"""
        if not hasattr(self, "bpm_list"):
            return
        for w in self.bpm_list.winfo_children():
            w.destroy()
        p = self.p
        sep = self.t("bpm_sep")
        row_idx = 0
        for iid, groups in self.bpm_rows.items():
            path = self.files.get(iid)
            if path is None:
                continue
            row_bg = p["surface_alt"] if row_idx % 2 else p["surface"]
            row_idx += 1
            row = tk.Frame(self.bpm_list, bg=row_bg, padx=10, pady=6)
            row.pack(fill="x", anchor="w")
            row.columnconfigure(0, minsize=220)
            row.columnconfigure(1, weight=1)
            row.columnconfigure(2, minsize=120)
            self._bind_bpm_wheel(row)

            name_lbl = tk.Label(row, text=path.name, bg=row_bg, fg=p["text"],
                                font=self.font_base, anchor="center")
            name_lbl.grid(row=0, column=0, sticky="ew")
            self._bind_bpm_wheel(name_lbl)

            gc = tk.Frame(row, bg=row_bg)
            gc.grid(row=0, column=1)
            self._bind_bpm_wheel(gc)
            if iid in self.bpm_pending:
                self._bpm_cell_label(gc, self.t("bpm_analyzing"), row_bg, p["muted"], self.font_base)
            elif groups is None:
                self._bpm_cell_label(gc, self.t("bpm_error"), row_bg, p["danger"], self.font_base)
            elif not groups:
                self._bpm_cell_label(gc, self.t("bpm_none"), row_bg, p["muted"], self.font_base)
            else:
                for idx, (tempo, count) in enumerate(groups[:5]):
                    if idx > 0:
                        self._bpm_cell_label(gc, sep, row_bg, p["muted"], self.font_base)
                    text = f"{tempo} ({count} samples)"
                    if idx == 0:
                        # groups 已按 count 降序，第 1 组即样本数最高的 BPM
                        lbl = tk.Label(gc, text=text, bg=p["highlight_bg"], fg=p["highlight_fg"],
                                       font=self.font_bold, padx=6, pady=1)
                        lbl.pack(side="left")
                        self._bind_bpm_wheel(lbl)
                    else:
                        self._bpm_cell_label(gc, text, row_bg, p["text"], self.font_base)

            # 第三列：详情按钮；分析中 / 失败 / 无结果时禁用
            can_detail = (bool(groups) and iid not in self.bpm_pending
                          and bool(self.bpm_offsets.get(iid)))
            detail_btn = ttk.Button(
                row, text=self.t("btn_bpm_detail"), style="Small.TButton",
                command=lambda iid=iid: self._open_bpm_offsets_dialog(iid))
            if not can_detail:
                detail_btn.state(["disabled"])
            # 详情按钮靠右并距右边框 20px，与表头对齐
            detail_btn.grid(row=0, column=2, sticky="e", padx=(0, 20))
            self._bind_bpm_wheel(detail_btn)
        self.bpm_canvas.update_idletasks()
        self.bpm_canvas.configure(scrollregion=self.bpm_canvas.bbox("all"))

    # ------------------------------------------------------------------ BPM offset 弹窗
    def _close_bpm_offsets_dialog(self):
        dlg = self._bpm_offset_dlg
        self._bpm_offset_dlg = None
        self._bpm_offset_dlg_iid = None
        if dlg is not None:
            try:
                dlg.destroy()
            except tk.TclError:
                pass

    def _refresh_bpm_offset_dialog(self):
        """语言或主题切换后按当前语言/配色重建已打开的 offset 弹窗。"""
        dlg = self._bpm_offset_dlg
        if dlg is None:
            return
        try:
            alive = bool(dlg.winfo_exists())
        except tk.TclError:
            alive = False
        if not alive:
            self._bpm_offset_dlg = None
            self._bpm_offset_dlg_iid = None
            return
        iid = self._bpm_offset_dlg_iid
        if not iid or not self.bpm_offsets.get(iid) or iid not in self.files:
            self._close_bpm_offsets_dialog()
            return
        self._open_bpm_offsets_dialog(iid)

    def _open_bpm_offsets_dialog(self, iid: str):
        """打开某条目的 BPM offset 列表弹窗：两列（offset 毫秒 / BPM），按 offset 升序。"""
        path = self.files.get(iid)
        offsets = self.bpm_offsets.get(iid)
        if path is None or not offsets:
            return
        self._close_bpm_offsets_dialog()
        p = self.p
        dlg = tk.Toplevel(self.root)
        dlg.withdraw()
        dlg.title(self.t("dlg_bpm_offset_title"))
        dlg.configure(bg=p["surface"])
        dlg.transient(self.root)
        dlg.protocol("WM_DELETE_WINDOW", self._close_bpm_offsets_dialog)
        dlg.bind("<Escape>", lambda _e: self._close_bpm_offsets_dialog())
        dlg.columnconfigure(0, weight=1)
        dlg.rowconfigure(1, weight=1)
        dlg.minsize(340, 280)

        title_lbl = ttk.Label(dlg, text=path.name, style="Card.TLabel",
                              font=self.font_bold, anchor="center")
        title_lbl.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 6))

        table = ttk.Frame(dlg, style="Card.TFrame")
        table.grid(row=1, column=0, sticky="nsew", padx=12)
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        tree = ttk.Treeview(table, columns=("offset", "bpm"), show="headings",
                            selectmode="browse", height=12)
        tree.heading("offset", text=self.t("col_bpm_offset"), anchor="center")
        tree.heading("bpm", text=self.t("col_bpm_bpm"), anchor="center")
        tree.column("offset", anchor="center", width=200, stretch=True)
        tree.column("bpm", anchor="center", width=120, stretch=True)
        sb = ttk.Scrollbar(table, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        for offset_ms, tempo in sorted(offsets, key=lambda item: item[0]):
            tree.insert("", "end", values=(str(int(offset_ms)), str(int(tempo))))

        close_btn = ttk.Button(dlg, text=self.t("btn_close"), style="TButton",
                               command=self._close_bpm_offsets_dialog)
        close_btn.grid(row=2, column=0, sticky="e", padx=12, pady=(8, 12))

        self._bpm_offset_dlg = dlg
        self._bpm_offset_dlg_iid = iid
        dlg.update_idletasks()
        w = max(380, min(560, dlg.winfo_reqwidth() + 40))
        h = max(320, min(560, dlg.winfo_reqheight()))
        rx, ry = self.root.winfo_rootx(), self.root.winfo_rooty()
        rw, rh = self.root.winfo_width(), self.root.winfo_height()
        x = rx + (rw - w) // 2
        y = ry + max(0, (rh - h) // 3)
        sw, sh = dlg.winfo_screenwidth(), dlg.winfo_screenheight()
        x = max(0, min(x, sw - w))
        y = max(0, min(y, sh - h))
        dlg.geometry(f"{w}x{h}+{x}+{y}")
        dlg.deiconify()
        dlg.lift()
        dlg.focus_set()

    # ------------------------------------------------------------------ 升频结果选择
    def on_ups_select(self, _event=None):
        sel = self.ups_tree.selection()
        self.ups_canvas.delete("all")
        self._last_spectrum = None
        if not sel:
            self._set_text(self.ups_detail, "")
            return
        d = self.cache.get(sel[0], {})
        if d.get("error"):
            self._set_text(self.ups_detail, self.t("conv_failed_prefix", msg=d["error"]), "fail")
            return
        if not d.get("info"):
            self._set_text(self.ups_detail, "")
            return
        info, spec = d["info"], d["spec"]
        self._set_text(self.ups_detail, "")
        self._append_text(self.ups_detail, self._spec_summary(spec) + "\n")
        self._append_text(self.ups_detail, self.t("spectrum_note"), "muted")
        self._last_spectrum = (info, spec)
        self._draw_spectrum(info, spec)

    def _draw_spectrum(self, info, spec):
        c = self.ups_canvas
        c.update_idletasks()
        w, h = c.winfo_width(), c.winfo_height()
        if w <= 20 or h <= 20:
            return
        p = self.p
        m = 52
        nyq = info.sample_rate / 2.0
        top, bottom = 14, h - 28

        for db in (0, -25, -50, -75, -100):
            y = top + (0.0 - db) / 100.0 * (bottom - top)
            c.create_line(m, y, w - 8, y, fill=p["chart_grid"])
            c.create_text(m - 8, y, text=f"{db} dB", anchor="e", font=self.font_small,
                          fill=p["muted"])

        if spec.freq_hz.size:
            xs = m + spec.freq_hz / nyq * (w - m - 8)
            ys = top + (0.0 - spec.level_db) / 100.0 * (bottom - top)
            pts = [(float(x), float(y)) for x, y in zip(xs, ys)]
            if len(pts) >= 2:
                fill_pts = pts + [(pts[-1][0], bottom), (pts[0][0], bottom)]
                c.create_polygon(fill_pts, fill=p["chart_fill"], outline="")
                flat = [v for xy in pts for v in xy]
                c.create_line(*flat, fill=p["chart_curve"], width=2)

        for fhz in (22050, 24000):
            if fhz < nyq:
                x = m + fhz / nyq * (w - m - 8)
                c.create_line(x, top, x, bottom, fill=p["ref_line"], dash=(3, 3))
                c.create_text(x, bottom + 12, text=f"{fhz / 1000:.2f}k", anchor="n",
                              font=self.font_small, fill=p["ref_line"])
        if spec.cutoff_khz is not None and spec.cutoff_khz * 1000 < nyq:
            x = m + spec.cutoff_khz * 1000 / nyq * (w - m - 8)
            c.create_line(x, top, x, bottom, fill=p["cutoff_line"], dash=(2, 2))
            c.create_text(x, top + 12, text=self.t("chart_cutoff", x=f"{spec.cutoff_khz:.1f}"), anchor="sw",
                          font=self.font_small, fill=p["cutoff_line"])

    # ------------------------------------------------------------------ 规则结果选择
    def on_comp_select(self, _event=None):
        sel = self.comp_tree.selection()
        self._set_text(self.comp_detail, "")
        if not sel:
            return
        d = self.cache.get(sel[0], {})
        if d.get("error"):
            self._set_text(self.comp_detail, self.t("conv_failed_prefix", msg=d["error"]), "fail")
            return
        report = d.get("report")
        if not report:
            return
        tag_of = {
            compliance.RuleStatus.PASS: "pass",
            compliance.RuleStatus.UNKNOWN: "unknown",
            compliance.RuleStatus.FAIL: "fail",
        }
        for r in report.rules:
            summary, detail = i18n.localize_rule(self.lang, r)
            key = "rule_line_detail" if detail else "rule_line"
            line = self.t(key, status=self.t(STATUS_KEY[r.status]),
                          name=self.t("rule_" + r.rule_id.value), summary=summary, detail=detail)
            self._append_text(self.comp_detail, line + "\n", tag_of[r.status])
        prov = self.t("provenance_used" if report.provenance_used else "provenance_unused")
        self._append_text(self.comp_detail, self.t("provenance_label") + prov + "\n", "bold")
        self._append_text(self.comp_detail, self.t("overall_label") + self.t(OVERALL_KEY[report.overall]),
                          "bold")

    # ------------------------------------------------------------------ 转换
    def browse(self):
        folder = filedialog.askdirectory(parent=self.root, title=self.t("dlg_choose_out"))
        if folder:
            self.out_var.set(folder)

    def open_output(self):
        entry = self.out_var.get().strip()
        if entry:
            p = Path(entry).expanduser()
        elif self.files_tree.selection():
            first = self.files[self.files_tree.selection()[0]]
            p = first.parent / "converted"
        else:
            messagebox.showinfo(self.t("dlg_out_title"), self.t("dlg_out_none"), parent=self.root)
            return
        if not p.exists():
            messagebox.showinfo(self.t("dlg_out_title"), self.t("dlg_out_missing", p=p), parent=self.root)
            return
        _open_path(p, self.t("dlg_open_failed"))

    def _bitrate_options(self, fmt: str) -> list[str]:
        auto = self.t("auto_word")
        if fmt == "ogg_vorbis":
            return [auto, "208", "192", "160", "144", "128", "112", "96", "80", "64", "56", "48"]
        return [auto, "192", "160", "128", "112", "96", "80", "64", "56", "48", "40", "32"]

    def _on_format_change(self):
        opts = self._bitrate_options(self.fmt_var.get())
        self.br_combo.configure(values=opts)
        if self.br_var.get() not in opts:
            self.br_var.set(self.t("auto_word"))

    def on_convert(self):
        if self.converting or self.checking:
            return
        sel = self.files_tree.selection()
        if not sel:
            messagebox.showinfo(self.t("dlg_convert_title"), self.t("dlg_convert_empty"), parent=self.root)
            return

        # 需要预检信息（判定是否需要低码率确认）
        for iid in sel:
            if self.cache.get(iid, {}).get("info") is None:
                messagebox.showinfo(self.t("dlg_convert_title"), self.t("dlg_convert_busy"), parent=self.root)
                return

        target = converter.TargetFormat(self.fmt_var.get())
        entry = self.out_var.get().strip()
        output_dir = Path(entry) if entry else None

        auto = self.t("auto_word")
        sr_text = self.sr_var.get()
        if sr_text == auto:
            sample_rate_hz = None
        else:
            sample_rate_hz = int(round(float(sr_text.split()[0]) * 1000))
        br_text = self.br_var.get()
        bitrate_kbps = None if br_text == auto else int(br_text)

        low_files = [self.files[iid].name for iid in sel
                     if (not self.cache[iid]["info"].lossless)
                     and self.cache[iid]["info"].avg_bitrate_kbps_int < 128]
        confirm_ok = True
        if low_files:
            names = "\n".join("  " + n for n in low_files)
            confirm_ok = messagebox.askokcancel(
                self.t("dlg_low_title"),
                self.t("dlg_low_msg", names=names),
                parent=self.root,
            )

        jobs = []
        for iid in sel:
            info = self.cache[iid]["info"]
            is_low = (not info.lossless) and info.avg_bitrate_kbps_int < 128
            if is_low and not confirm_ok:
                self._set_conv_state(iid, "skipped_unconfirmed", tags=("cv_skip",))
                self._conv_skipped += 1
                continue
            jobs.append((iid, self.files[iid], is_low and confirm_ok))
            self._set_conv_state(iid, "converting")

        if not jobs:
            self._finish_convert()
            return

        self.converting = True
        self._conv_total = len(jobs)
        self._conv_done = 0
        self._set_convert_controls("disabled")
        workers = min(4, max(1, os.cpu_count() or 2))
        self.set_status("status_converting", done=0, total=self._conv_total)

        def run(job):
            iid, path, confirmed = job
            res = converter.convert_one(path, target, output_dir,
                                        source_is_highest_confirmed=confirmed,
                                        sample_rate_hz=sample_rate_hz,
                                        bitrate_kbps=bitrate_kbps)
            self.post("convert", iid, {"result": res})

        executor = ThreadPoolExecutor(max_workers=workers)
        for j in jobs:
            executor.submit(run, j)

    def _handle_convert(self, iid, result: converter.ConvertResult):
        if not self.conv_tree.exists(iid):
            return
        if result.action is converter.ConvertAction.CREATED:
            self._set_conv_state(iid, "created", str(result.output), tags=("cv_ok",))
            self._conv_created += 1
        elif result.action is converter.ConvertAction.SKIPPED_ALREADY_COMPLIANT:
            self._set_conv_state(iid, "skipped_compliant", tags=("cv_skip",))
            self._conv_skipped += 1
        elif result.action is converter.ConvertAction.SKIPPED_NOT_CONFIRMED:
            self._set_conv_state(iid, "skipped_unconfirmed", tags=("cv_skip",))
            self._conv_skipped += 1
        else:
            self._set_conv_state(iid, "failed", result.message, tags=("cv_fail",))
            self._conv_failed += 1

        self._conv_done += 1
        self.set_status("status_converting", done=min(self._conv_done, self._conv_total),
                        total=self._conv_total)
        if self._conv_done >= self._conv_total:
            self._finish_convert()

    def _finish_convert(self):
        self.converting = False
        self._set_convert_controls("normal")
        self.set_status("status_convert_done", created=self._conv_created,
                        skipped=self._conv_skipped, failed=self._conv_failed)
        self._conv_total = 0
        self._conv_done = 0
        self._conv_created = 0
        self._conv_skipped = 0
        self._conv_failed = 0

    def _set_convert_controls(self, state):
        for w in (self.out_entry, self.browse_btn, self.mp3_rb, self.ogg_rb,
                  self.start_btn, self.sr_combo, self.br_combo):
            w.configure(state=state)

    def on_conv_select(self, _event=None):
        sel = self.conv_tree.selection()
        self._set_text(self.conv_detail, "")
        if not sel:
            return
        iid = sel[0]
        d = self.cache.get(iid, {})
        p = self.files.get(iid)
        if d.get("error"):
            self._set_text(self.conv_detail, self.t("conv_failed_prefix", msg=d["error"]), "fail")
            return
        info = d.get("info")
        if info:
            self._set_text(self.conv_detail, self.t(
                "conv_detail_source", path=p, spec=declared_spec(info),
                hints=self._hints(info, d.get("spec"))))

    # ------------------------------------------------------------------ 工具
    def post(self, *msg):
        self.queue.put(msg)

    def set_status(self, key: str, **kwargs):
        self._status_state = (key, kwargs)
        self._refresh_status_text()

    def _refresh_status_text(self):
        key, kwargs = self._status_state
        self.status_var.set(self.t(key, **kwargs))

    def _append_text(self, widget: tk.Text, text: str, tag=None):
        widget.configure(state="normal")
        widget.insert("end", text, tag if tag else ())
        widget.configure(state="disabled")

    def _set_text(self, widget: tk.Text, text: str, tag=None):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", text, tag if tag else ())
        widget.configure(state="disabled")

    def _poll(self):
        try:
            while True:
                msg = self.queue.get_nowait()
                self._dispatch(msg)
        except queue.Empty:
            pass
        self.root.after(80, self._poll)

    def _dispatch(self, msg):
        tag, iid, payload = msg
        if tag == "status":
            self.set_status(payload["key"], **payload["kw"])
        elif tag == "precheck":
            self._handle_precheck(iid, payload)
        elif tag == "check":
            self._handle_check(iid, payload)
        elif tag == "check_done":
            self._handle_check_done()
        elif tag == "convert":
            self._handle_convert(iid, payload["result"])
        elif tag == "bpm":
            self._handle_bpm(iid, payload)
        elif tag == "dl_prepared":
            self._handle_dl_prepared(payload)
        elif tag == "dl_prepare_error":
            self._handle_dl_prepare_error(payload)
        elif tag == "dl_track_state":
            self._handle_dl_track_state(iid, payload)
        elif tag == "dl_progress":
            self._handle_dl_progress(iid, payload)
        elif tag == "dl_track_done":
            self._handle_dl_track_done(iid, payload)
        elif tag == "dl_preview_ready":
            self._handle_preview_ready(iid, payload)
        elif tag == "dl_preview_error":
            self._handle_preview_error(iid, payload)
        elif tag == "dl_info_ready":
            self._handle_dl_info_ready(iid, payload)

    def on_close(self):
        if self._dl_cancel_event is not None:
            self._dl_cancel_event.set()
        self._stop_preview(update_state=False)
        self.preview.close()
        self._hide_toast()
        self._close_bpm_offsets_dialog()
        self.root.destroy()


def main():
    _enable_dpi_awareness()
    root = TkinterDnD.Tk() if _HAS_DND else tk.Tk()
    app = App(root)
    if not app.ffmpeg_ok:
        messagebox.showwarning(app.t("dlg_ffmpeg_title"), app.env_warning, parent=root)
    root.mainloop()


if __name__ == "__main__":
    main()

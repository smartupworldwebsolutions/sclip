#!/usr/bin/env python3
"""
SClip v1.0.0 — Fast, Open-Source Windows 10/11 Clipboard Manager
Publisher: SmartUpWorld (https://smartupworld.com/sclip/)
License: MIT
"""

import ctypes
import ctypes.wintypes as wintypes
import hashlib
import json
import os
import re
import sqlite3
import struct
import sys
import time
import winreg
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ==============================================================================
# 1. MANDATORY WINDOWS 10/11 IDENTITY & PER-MONITOR V2 DPI INITIALIZATION
# ==============================================================================
APP_NAME = "SClip"
APP_VERSION = "1.0.0"
APP_ID = "SmartUpWorld.SClip.1"
PUBLISHER = "SmartUpWorld"
WEBSITE_URL = "https://smartupworld.com/sclip/"
GITHUB_URL = "https://github.com/smartupworldwebsolutions/sclip"

if sys.platform == "win32":
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass
    try:
        # PER_MONITOR_AWARE_V2 = -4
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass

from PyQt6.QtCore import (
    QBuffer,
    QByteArray,
    QIODevice,
    QMimeData,
    QObject,
    QPoint,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QUrl,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QIcon,
    QImage,
    QKeyEvent,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

# ==============================================================================
# 2. WIN32 CTYPES STRUCTURES & CONSTANTS (ZERO PYWIN32 DEPENDENCY)
# ==============================================================================
WM_HOTKEY = 0x0312
WM_CLIPBOARDUPDATE = 0x031D
WM_DESTROY = 0x0002

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

VK_V = 0x56
VK_CONTROL = 0x11

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002

HWND_MESSAGE = ctypes.c_void_p(-3)

# Sensitive clipboard format names used by password managers & Windows Cloud Clipboard
SENSITIVE_CLIPBOARD_FORMATS = {
    "ExcludeClipboardContentFromMonitorProcessing",
    "CanIncludeInClipboardHistory",
    "CanUploadToCloudClipboard",
    "ClipboardViewerContentType",
}

WNDPROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUT_UNION)]


user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

user32.DefWindowProcW.argtypes = [
    wintypes.HWND,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
]
user32.DefWindowProcW.restype = ctypes.c_ssize_t


# ==============================================================================
# 3. STORAGE PATHS, CONFIG & PROGRAMMATIC .ICO GENERATOR
# ==============================================================================
DATA_DIR = Path.home() / ".sclip"
IMAGES_DIR = DATA_DIR / "images"
DB_PATH = DATA_DIR / "history.db"
CONFIG_PATH = DATA_DIR / "config.json"

DEFAULT_CONFIG = {
    "hotkey": "Ctrl+Shift+V",
    "max_history": 250,
    "auto_paste": True,
    "capture_images": True,
    "ignore_passwords": True,
    "popup_position": "cursor",  # "cursor" or "center"
    "auto_hide_on_blur": False,  # Keep window open when clicking desktop unless enabled
}


def ensure_data_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)


def load_config() -> Dict[str, Any]:
    ensure_data_dirs()
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception:
            pass
    return cfg


def save_config(cfg: Dict[str, Any]) -> None:
    ensure_data_dirs()
    try:
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    except Exception:
        pass


def render_sclip_pixmap(size: int) -> QPixmap:
    """Renders SmartUpWorld's sleek neon-cyan/indigo SClip vector icon."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    s = float(size)
    margin = s * 0.06
    rect = QRectF(margin, margin, s - 2 * margin, s - 2 * margin)
    radius = s * 0.24

    # Deep slate gradient background
    bg_grad = QLinearGradient(0, 0, s, s)
    bg_grad.setColorAt(0.0, QColor("#0F172A"))
    bg_grad.setColorAt(0.55, QColor("#111C38"))
    bg_grad.setColorAt(1.0, QColor("#090D16"))

    p.setBrush(QBrush(bg_grad))
    border_pen = QPen(QColor("#38BDF8"), max(1.2, s * 0.045))
    p.setPen(border_pen)
    p.drawRoundedRect(rect, radius, radius)

    # Clipboard backplate
    board_w = s * 0.50
    board_h = s * 0.56
    board_x = (s - board_w) * 0.5
    board_y = s * 0.26
    board_rect = QRectF(board_x, board_y, board_w, board_h)

    plate_grad = QLinearGradient(board_x, board_y, board_x + board_w, board_y + board_h)
    plate_grad.setColorAt(0.0, QColor("#1E293B"))
    plate_grad.setColorAt(1.0, QColor("#0F172A"))
    p.setBrush(QBrush(plate_grad))
    p.setPen(QPen(QColor("#818CF8"), max(1.0, s * 0.032)))
    p.drawRoundedRect(board_rect, s * 0.09, s * 0.09)

    # Top metallic/neon clip clasp
    clip_w = s * 0.26
    clip_h = s * 0.11
    clip_x = (s - clip_w) * 0.5
    clip_y = s * 0.19
    clip_grad = QLinearGradient(clip_x, clip_y, clip_x + clip_w, clip_y)
    clip_grad.setColorAt(0.0, QColor("#22D3EE"))
    clip_grad.setColorAt(1.0, QColor("#818CF8"))
    p.setBrush(QBrush(clip_grad))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(QRectF(clip_x, clip_y, clip_w, clip_h), s * 0.045, s * 0.045)

    # Neon cyan content bars inside clipboard
    bar_x = board_x + board_w * 0.20
    bar_h = max(1.5, s * 0.052)
    p.setBrush(QColor("#38BDF8"))
    p.drawRoundedRect(
        QRectF(bar_x, board_y + board_h * 0.28, board_w * 0.60, bar_h),
        bar_h * 0.5,
        bar_h * 0.5,
    )
    p.setBrush(QColor("#A5B4FC"))
    p.drawRoundedRect(
        QRectF(bar_x, board_y + board_h * 0.50, board_w * 0.46, bar_h),
        bar_h * 0.5,
        bar_h * 0.5,
    )
    p.setBrush(QColor("#22D3EE"))
    p.drawRoundedRect(
        QRectF(bar_x, board_y + board_h * 0.72, board_w * 0.54, bar_h),
        bar_h * 0.5,
        bar_h * 0.5,
    )

    p.end()
    return pm


def build_app_icon() -> QIcon:
    icon = QIcon()
    for sz in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        icon.addPixmap(render_sclip_pixmap(sz))
    return icon


def ensure_ico_file(ico_path: Optional[Path] = None) -> Path:
    """Generates a multi-size PNG-compressed Windows .ico file if missing."""
    if ico_path is None:
        base_dir = (
            Path(sys.executable).parent
            if getattr(sys, "frozen", False)
            else Path(__file__).resolve().parent
        )
        ico_path = base_dir / "sclip.ico"

    sizes = [16, 24, 32, 48, 64, 128, 256]
    png_blobs: List[Tuple[int, bytes]] = []

    for sz in sizes:
        pm = render_sclip_pixmap(sz)
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        pm.save(buf, "PNG")
        buf.close()
        png_blobs.append((sz, bytes(ba)))

    # ICONDIR header: reserved(0), type(1=ICO), count
    header = struct.pack("<HHH", 0, 1, len(png_blobs))
    offset = 6 + (16 * len(png_blobs))
    entries = bytearray()
    payload = bytearray()

    for sz, blob in png_blobs:
        dim = 0 if sz >= 256 else sz
        entry = struct.pack(
            "<BBBBHHII",
            dim,  # bWidth
            dim,  # bHeight
            0,  # bColorCount
            0,  # bReserved
            1,  # wPlanes
            32,  # wBitCount
            len(blob),  # dwBytesInRes
            offset,  # dwImageOffset
        )
        entries.extend(entry)
        payload.extend(blob)
        offset += len(blob)

    try:
        ico_path.write_bytes(header + bytes(entries) + bytes(payload))
    except Exception:
        fallback = DATA_DIR / "sclip.ico"
        fallback.write_bytes(header + bytes(entries) + bytes(payload))
        return fallback

    return ico_path


# ==============================================================================
# 4. WINDOWS STARTUP REGISTRY & START MENU SHORTCUT HELPERS (PURE CTYPES)
# ==============================================================================
RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"


def is_startup_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, APP_NAME)
            return bool(val)
    except OSError:
        return False


def set_startup_enabled(enabled: bool) -> bool:
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                if getattr(sys, "frozen", False):
                    cmd = f'"{sys.executable}"'
                else:
                    pythonw = Path(sys.executable).with_name("pythonw.exe")
                    exe = str(pythonw) if pythonw.exists() else sys.executable
                    cmd = f'"{exe}" "{Path(__file__).resolve()}"'
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False


def create_start_menu_shortcut(ico_path: Path) -> Tuple[bool, str]:
    """Creates Start Menu .lnk via PowerShell WScript.Shell COM (zero external deps)."""
    try:
        programs_dir = (
            Path(os.environ.get("APPDATA", str(Path.home())))
            / "Microsoft"
            / "Windows"
            / "Start Menu"
            / "Programs"
        )
        programs_dir.mkdir(parents=True, exist_ok=True)
        lnk_path = programs_dir / "SClip.lnk"

        if getattr(sys, "frozen", False):
            target = sys.executable
            args = ""
            work_dir = str(Path(sys.executable).parent)
        else:
            pythonw = Path(sys.executable).with_name("pythonw.exe")
            target = str(pythonw) if pythonw.exists() else sys.executable
            args = f'"{Path(__file__).resolve()}"'
            work_dir = str(Path(__file__).resolve().parent)

        ps_script = (
            f'$ws = New-Object -ComObject WScript.Shell; '
            f'$s = $ws.CreateShortcut("{str(lnk_path)}"); '
            f'$s.TargetPath = "{target}"; '
            f'$s.Arguments = \'{args}\'; '
            f'$s.WorkingDirectory = "{work_dir}"; '
            f'$s.IconLocation = "{str(ico_path)},0"; '
            f'$s.Description = "SClip — SmartUpWorld Clipboard Manager"; '
            f'$s.Save()'
        )
        import subprocess

        subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
            check=True,
            creationflags=0x08000000,  # CREATE_NO_WINDOW
        )
        return True, str(lnk_path)
    except Exception as exc:
        return False, str(exc)


# ==============================================================================
# 5. SQLITE CLIPBOARD HISTORY REPOSITORY
# ==============================================================================
URL_REGEX = re.compile(r"^https?://[^\s/$.?#].[^\s]*$", re.IGNORECASE)


class ClipboardDB:
    def __init__(self, db_path: Path = DB_PATH):
        ensure_data_dirs()
        self.db_path = db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS clips (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    content_hash TEXT UNIQUE NOT NULL,
                    clip_type TEXT NOT NULL,
                    preview_text TEXT NOT NULL,
                    plain_text TEXT,
                    html_text TEXT,
                    file_paths TEXT,
                    image_path TEXT,
                    byte_size INTEGER DEFAULT 0,
                    pinned INTEGER DEFAULT 0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_clips_order ON clips(pinned DESC, updated_at DESC)"
            )

    def upsert_clip(
        self,
        clip_type: str,
        preview_text: str,
        plain_text: Optional[str] = None,
        html_text: Optional[str] = None,
        file_paths: Optional[List[str]] = None,
        image_bytes: Optional[bytes] = None,
        max_history: int = 250,
    ) -> Optional[int]:
        now = time.time()
        hasher = hashlib.sha256()
        hasher.update(clip_type.encode("utf-8"))

        if clip_type == "image" and image_bytes:
            hasher.update(image_bytes)
            byte_size = len(image_bytes)
        elif clip_type == "files" and file_paths:
            joined = "\n".join(file_paths)
            hasher.update(joined.encode("utf-8", errors="ignore"))
            byte_size = len(joined.encode("utf-8"))
        else:
            raw = (plain_text or preview_text or "").encode("utf-8", errors="ignore")
            hasher.update(raw)
            byte_size = len(raw)

        content_hash = hasher.hexdigest()
        files_json = json.dumps(file_paths) if file_paths else None

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT id, image_path FROM clips WHERE content_hash = ?",
                (content_hash,),
            ).fetchone()

            if existing:
                conn.execute(
                    "UPDATE clips SET updated_at = ? WHERE id = ?",
                    (now, existing["id"]),
                )
                return int(existing["id"])

            image_rel_path = None
            if clip_type == "image" and image_bytes:
                img_file = IMAGES_DIR / f"{content_hash[:24]}.png"
                img_file.write_bytes(image_bytes)
                image_rel_path = str(img_file)

            cur = conn.execute(
                """
                INSERT INTO clips (
                    content_hash, clip_type, preview_text, plain_text, html_text,
                    file_paths, image_path, byte_size, pinned, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    content_hash,
                    clip_type,
                    preview_text[:400],
                    plain_text,
                    html_text,
                    files_json,
                    image_rel_path,
                    byte_size,
                    now,
                    now,
                ),
            )
            clip_id = int(cur.lastrowid)
            self._prune(conn, max_history)
            return clip_id

    def _prune(self, conn: sqlite3.Connection, max_history: int) -> None:
        stale = conn.execute(
            """
            SELECT id, image_path FROM clips
            WHERE pinned = 0
            ORDER BY updated_at DESC
            LIMIT -1 OFFSET ?
            """,
            (max(10, int(max_history)),),
        ).fetchall()

        for row in stale:
            if row["image_path"]:
                try:
                    Path(row["image_path"]).unlink(missing_ok=True)
                except Exception:
                    pass
            conn.execute("DELETE FROM clips WHERE id = ?", (row["id"],))

    def query_clips(
        self, search: str = "", category: str = "all", limit: int = 120
    ) -> List[Dict[str, Any]]:
        clauses = []
        params: List[Any] = []

        if category == "pinned":
            clauses.append("pinned = 1")
        elif category in ("text", "url", "html", "image", "files"):
            if category == "text":
                clauses.append("clip_type IN ('text', 'html')")
            else:
                clauses.append("clip_type = ?")
                params.append(category)

        if search.strip():
            clauses.append("(preview_text LIKE ? OR plain_text LIKE ? OR file_paths LIKE ?)")
            term = f"%{search.strip()}%"
            params.extend([term, term, term])

        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = f"""
            SELECT * FROM clips
            {where_sql}
            ORDER BY pinned DESC, updated_at DESC
            LIMIT ?
        """
        params.append(limit)

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def toggle_pin(self, clip_id: int) -> bool:
        with self._connect() as conn:
            row = conn.execute("SELECT pinned FROM clips WHERE id = ?", (clip_id,)).fetchone()
            if not row:
                return False
            new_val = 0 if row["pinned"] else 1
            conn.execute("UPDATE clips SET pinned = ? WHERE id = ?", (new_val, clip_id))
            return bool(new_val)

    def delete_clip(self, clip_id: int) -> None:
        with self._connect() as conn:
            row = conn.execute("SELECT image_path FROM clips WHERE id = ?", (clip_id,)).fetchone()
            if row and row["image_path"]:
                try:
                    Path(row["image_path"]).unlink(missing_ok=True)
                except Exception:
                    pass
            conn.execute("DELETE FROM clips WHERE id = ?", (clip_id,))

    def clear_unpinned(self) -> None:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT image_path FROM clips WHERE pinned = 0 AND image_path IS NOT NULL"
            ).fetchall()
            for r in rows:
                try:
                    Path(r["image_path"]).unlink(missing_ok=True)
                except Exception:
                    pass
            conn.execute("DELETE FROM clips WHERE pinned = 0")


# ==============================================================================
# 6. NATIVE WIN32 CLIPBOARD LISTENER, GLOBAL HOTKEY & AUTO-PASTE BRIDGE
# ==============================================================================
class Win32NativeListener(QObject):
    clipboard_changed = pyqtSignal()
    hotkey_triggered = pyqtSignal()

    HOTKEY_ID = 0x5C1B

    def __init__(self, hotkey_str: str = "Ctrl+Shift+V", parent: Optional[QObject] = None):
        super().__init__(parent)
        self.hwnd: Optional[int] = None
        self.hotkey_str = hotkey_str
        self._wnd_proc_ref = WNDPROC(self._wnd_proc)
        self._class_name = f"SClipNativeMsgWnd_{os.getpid()}"
        self._create_message_window()
        self.register_hotkey(hotkey_str)

    def _create_message_window(self) -> None:
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._wnd_proc_ref
        wc.hInstance = hinst
        wc.lpszClassName = self._class_name

        user32.RegisterClassExW(ctypes.byref(wc))
        self.hwnd = user32.CreateWindowExW(
            0,
            self._class_name,
            "SClipMessageWindow",
            0,
            0,
            0,
            0,
            0,
            HWND_MESSAGE,
            None,
            hinst,
            None,
        )
        if self.hwnd:
            user32.AddClipboardFormatListener(self.hwnd)

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        if msg == WM_CLIPBOARDUPDATE:
            self.clipboard_changed.emit()
            return 0
        if msg == WM_HOTKEY and wparam == self.HOTKEY_ID:
            self.hotkey_triggered.emit()
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    @staticmethod
    def parse_hotkey(hotkey_str: str) -> Tuple[int, int]:
        parts = [p.strip().lower() for p in hotkey_str.split("+") if p.strip()]
        mods = MOD_NOREPEAT
        vk = VK_V
        for part in parts:
            if part in ("ctrl", "control"):
                mods |= MOD_CONTROL
            elif part == "shift":
                mods |= MOD_SHIFT
            elif part == "alt":
                mods |= MOD_ALT
            elif part in ("win", "super"):
                mods |= MOD_WIN
            elif len(part) == 1 and part.isalnum():
                vk = ord(part.upper())
        return mods, vk

    def register_hotkey(self, hotkey_str: str) -> bool:
        if not self.hwnd:
            return False
        user32.UnregisterHotKey(self.hwnd, self.HOTKEY_ID)
        mods, vk = self.parse_hotkey(hotkey_str)
        ok = bool(user32.RegisterHotKey(self.hwnd, self.HOTKEY_ID, mods, vk))
        if ok:
            self.hotkey_str = hotkey_str
        return ok

    def shutdown(self) -> None:
        if self.hwnd:
            user32.UnregisterHotKey(self.hwnd, self.HOTKEY_ID)
            user32.RemoveClipboardFormatListener(self.hwnd)
            user32.DestroyWindow(self.hwnd)
            self.hwnd = None


def is_clipboard_sensitive() -> bool:
    """Detects password-manager or Windows Cloud Clipboard exclusion markers."""
    if not user32.OpenClipboard(None):
        return False
    try:
        fmt = 0
        buf = ctypes.create_unicode_buffer(256)
        while True:
            fmt = user32.EnumClipboardFormats(fmt)
            if fmt == 0:
                break
            length = user32.GetClipboardFormatNameW(fmt, buf, 256)
            if length > 0 and buf.value in SENSITIVE_CLIPBOARD_FORMATS:
                return True
        return False
    finally:
        user32.CloseClipboard()


def send_ctrl_v_paste(target_hwnd: Optional[int]) -> None:
    """Restores focus to previous foreground window and synthesizes Ctrl+V."""
    if target_hwnd and user32.IsWindow(target_hwnd):
        user32.SetForegroundWindow(target_hwnd)

    def _fire_keys():
        inputs = (INPUT * 4)()

        # Ctrl down
        inputs[0].type = INPUT_KEYBOARD
        inputs[0].ki.wVk = VK_CONTROL

        # V down
        inputs[1].type = INPUT_KEYBOARD
        inputs[1].ki.wVk = VK_V

        # V up
        inputs[2].type = INPUT_KEYBOARD
        inputs[2].ki.wVk = VK_V
        inputs[2].ki.dwFlags = KEYEVENTF_KEYUP

        # Ctrl up
        inputs[3].type = INPUT_KEYBOARD
        inputs[3].ki.wVk = VK_CONTROL
        inputs[3].ki.dwFlags = KEYEVENTF_KEYUP

        user32.SendInput(4, ctypes.byref(inputs), ctypes.sizeof(INPUT))

    QTimer.singleShot(55, _fire_keys)


# ==============================================================================
# 7. DARK NEON GLASSMORPHIC UI COMPONENTS
# ==============================================================================
STYLESHEET = """
QWidget#RootContainer {
    background-color: #0B1120;
    border: 1px solid #1E293B;
    border-radius: 14px;
}
QWidget#HeaderBar {
    background-color: #0F172A;
    border-top-left-radius: 14px;
    border-top-right-radius: 14px;
    border-bottom: 1px solid #1E293B;
}
QLabel#BrandTitle {
    color: #F8FAFC;
    font-size: 14px;
    font-weight: 700;
    letter-spacing: 0.4px;
}
QLabel#BrandBadge {
    color: #38BDF8;
    background-color: rgba(56, 189, 248, 0.14);
    border: 1px solid rgba(56, 189, 248, 0.35);
    border-radius: 6px;
    padding: 1px 6px;
    font-size: 10px;
    font-weight: 700;
}
QPushButton#IconBtn {
    background-color: transparent;
    color: #94A3B8;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 4px 8px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#IconBtn:hover {
    background-color: #1E293B;
    color: #F8FAFC;
    border-color: #334155;
}
QLineEdit#SearchBox {
    background-color: #0F172A;
    color: #F8FAFC;
    border: 1px solid #1E293B;
    border-radius: 9px;
    padding: 8px 12px;
    font-size: 13px;
    selection-background-color: #0284C7;
}
QLineEdit#SearchBox:focus {
    border: 1px solid #38BDF8;
    background-color: #111C33;
}
QPushButton#FilterPill {
    background-color: #0F172A;
    color: #94A3B8;
    border: 1px solid #1E293B;
    border-radius: 7px;
    padding: 4px 10px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton#FilterPill:hover {
    color: #E2E8F0;
    border-color: #334155;
}
QPushButton#FilterPill[active="true"] {
    background-color: rgba(56, 189, 248, 0.16);
    color: #38BDF8;
    border: 1px solid rgba(56, 189, 248, 0.55);
}
QListWidget#ClipList {
    background-color: transparent;
    border: none;
    outline: none;
}
QListWidget#ClipList::item {
    background-color: #0F172A;
    border: 1px solid #1E293B;
    border-radius: 10px;
    margin: 3px 0px;
    padding: 0px;
}
QListWidget#ClipList::item:hover {
    background-color: #131F38;
    border: 1px solid #334155;
}
QListWidget#ClipList::item:selected {
    background-color: #162442;
    border: 1px solid #38BDF8;
}
QScrollBar:vertical {
    background: transparent;
    width: 6px;
    margin: 4px 0px;
}
QScrollBar::handle:vertical {
    background: #334155;
    border-radius: 3px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: #38BDF8;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QWidget#FooterBar {
    background-color: #090E1A;
    border-bottom-left-radius: 14px;
    border-bottom-right-radius: 14px;
    border-top: 1px solid #1E293B;
}
QLabel#FooterHint {
    color: #64748B;
    font-size: 11px;
}
"""


def format_relative_time(ts: float) -> str:
    diff = max(0, int(time.time() - ts))
    if diff < 60:
        return "just now"
    if diff < 3600:
        return f"{diff // 60}m ago"
    if diff < 86400:
        return f"{diff // 3600}h ago"
    return datetime.fromtimestamp(ts).strftime("%b %d")


class ClipCardWidget(QWidget):
    pin_clicked = pyqtSignal(int)
    delete_clicked = pyqtSignal(int)

    TYPE_BADGES = {
        "text": ("TEXT", "#38BDF8"),
        "html": ("RICH", "#818CF8"),
        "url": ("LINK", "#22D3EE"),
        "image": ("IMAGE", "#34D399"),
        "files": ("FILES", "#FBBF24"),
    }

    def __init__(self, clip: Dict[str, Any], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.clip = clip
        self.clip_id = int(clip["id"])

        layout = QHBoxLayout(self)
        layout.setContentsMargins(11, 9, 10, 9)
        layout.setSpacing(10)

        # Left column: Badge + Content Preview + Metadata
        left_col = QVBoxLayout()
        left_col.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.setSpacing(6)

        ctype = clip.get("clip_type", "text")
        label_txt, color_hex = self.TYPE_BADGES.get(ctype, ("CLIP", "#94A3B8"))

        badge = QLabel(label_txt)
        badge.setStyleSheet(
            f"color: {color_hex}; background-color: rgba(15, 23, 42, 0.9); "
            f"border: 1px solid {color_hex}; border-radius: 4px; "
            f"padding: 1px 5px; font-size: 9px; font-weight: 700;"
        )
        top_row.addWidget(badge)

        if clip.get("pinned"):
            pin_tag = QLabel("PINNED")
            pin_tag.setStyleSheet(
                "color: #F472B6; background-color: rgba(244, 114, 182, 0.14); "
                "border: 1px solid rgba(244, 114, 182, 0.45); border-radius: 4px; "
                "padding: 1px 5px; font-size: 9px; font-weight: 700;"
            )
            top_row.addWidget(pin_tag)

        meta = QLabel(format_relative_time(float(clip.get("updated_at", time.time()))))
        meta.setStyleSheet("color: #64748B; font-size: 10px;")
        top_row.addWidget(meta)
        top_row.addStretch()
        left_col.addLayout(top_row)

        # Body content (Image thumbnail or multi-line snippet)
        if ctype == "image" and clip.get("image_path") and Path(clip["image_path"]).exists():
            img_row = QHBoxLayout()
            img_row.setSpacing(8)
            thumb_lbl = QLabel()
            pm = QPixmap(clip["image_path"])
            if not pm.isNull():
                scaled = pm.scaled(
                    96,
                    54,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                thumb_lbl.setPixmap(scaled)
                thumb_lbl.setStyleSheet(
                    "border: 1px solid #334155; border-radius: 5px; background: #020617;"
                )
            img_row.addWidget(thumb_lbl)

            desc_lbl = QLabel(clip.get("preview_text", "Screenshot / Image"))
            desc_lbl.setStyleSheet("color: #E2E8F0; font-size: 12px;")
            desc_lbl.setWordWrap(True)
            img_row.addWidget(desc_lbl, 1)
            left_col.addLayout(img_row)
        else:
            raw_preview = (clip.get("preview_text") or "").strip()
            lines = [ln.strip() for ln in raw_preview.splitlines() if ln.strip()]
            compact = "  ↵  ".join(lines[:3])
            if len(compact) > 165:
                compact = compact[:162] + "..."

            text_lbl = QLabel(compact or "(Empty item)")
            text_lbl.setWordWrap(True)
            text_lbl.setMaximumHeight(42)
            text_color = "#38BDF8" if ctype == "url" else "#E2E8F0"
            text_lbl.setStyleSheet(f"color: {text_color}; font-size: 12.5px; line-height: 1.3;")
            left_col.addWidget(text_lbl)

        layout.addLayout(left_col, 1)

        # Right column: Quick Pin & Delete action buttons
        actions_col = QVBoxLayout()
        actions_col.setSpacing(4)
        actions_col.setAlignment(Qt.AlignmentFlag.AlignTop)

        pin_btn = QPushButton("★" if clip.get("pinned") else "☆")
        pin_btn.setToolTip("Pin / Unpin snippet (Ctrl+P)")
        pin_btn.setFixedSize(24, 24)
        pin_color = "#F472B6" if clip.get("pinned") else "#64748B"
        pin_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {pin_color}; border: none; "
            f"font-size: 14px; border-radius: 5px; }} "
            f"QPushButton:hover {{ background: #1E293B; color: #F8FAFC; }}"
        )
        pin_btn.clicked.connect(lambda: self.pin_clicked.emit(self.clip_id))
        actions_col.addWidget(pin_btn)

        del_btn = QPushButton("✕")
        del_btn.setToolTip("Delete item (Del)")
        del_btn.setFixedSize(24, 24)
        del_btn.setStyleSheet(
            "QPushButton { background: transparent; color: #64748B; border: none; "
            "font-size: 11px; border-radius: 5px; } "
            "QPushButton:hover { background: rgba(239, 68, 68, 0.2); color: #F87171; }"
        )
        del_btn.clicked.connect(lambda: self.delete_clicked.emit(self.clip_id))
        actions_col.addWidget(del_btn)

        layout.addLayout(actions_col)


# ==============================================================================
# 8. MAIN SCLIP POPUP WINDOW & SYSTEM TRAY CONTROLLER
# ==============================================================================
class SClipWindow(QWidget):
    def __init__(self, app_icon: QIcon, ico_path: Path):
        super().__init__()
        self.app_icon = app_icon
        self.ico_path = ico_path
        self.config = load_config()
        self.db = ClipboardDB()

        self.active_category = "all"
        self.previous_hwnd: Optional[int] = None
        self._ignore_next_clipboard = False
        self._drag_pos: Optional[QPoint] = None

        self.setWindowTitle(f"{APP_NAME} — SmartUpWorld Clipboard Manager")
        self.setWindowIcon(self.app_icon)
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowMinimizeButtonHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(430, 560)

        self._build_ui()
        self._init_tray()

        # Native Win32 clipboard + global hotkey listener
        self.native = Win32NativeListener(self.config.get("hotkey", "Ctrl+Shift+V"), self)
        self.native.clipboard_changed.connect(self._on_clipboard_update)
        self.native.hotkey_triggered.connect(self.toggle_popup)

        # Optional auto-dismiss when clicking outside SClip
        QApplication.instance().applicationStateChanged.connect(self._on_app_state_changed)

        self.refresh_list()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)

        self.root = QWidget()
        self.root.setObjectName("RootContainer")
        self.root.setStyleSheet(STYLESHEET)
        outer.addWidget(self.root)

        main_layout = QVBoxLayout(self.root)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # --- Header Bar (Draggable) ---
        header = QWidget()
        header.setObjectName("HeaderBar")
        header.setFixedHeight(46)
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(14, 0, 10, 0)
        h_layout.setSpacing(6)

        logo_lbl = QLabel()
        logo_lbl.setPixmap(render_sclip_pixmap(22))
        h_layout.addWidget(logo_lbl)

        title_lbl = QLabel("SClip")
        title_lbl.setObjectName("BrandTitle")
        h_layout.addWidget(title_lbl)

        ver_badge = QLabel(f"v{APP_VERSION}")
        ver_badge.setObjectName("BrandBadge")
        h_layout.addWidget(ver_badge)

        h_layout.addStretch()

        self.pin_win_btn = QPushButton()
        self.pin_win_btn.setObjectName("IconBtn")
        self.pin_win_btn.clicked.connect(self._toggle_auto_hide_on_blur)
        self._sync_pin_win_btn()
        h_layout.addWidget(self.pin_win_btn)

        clear_btn = QPushButton("Clear")
        clear_btn.setObjectName("IconBtn")
        clear_btn.setToolTip("Clear unpinned clipboard history")
        clear_btn.clicked.connect(self._clear_unpinned)
        h_layout.addWidget(clear_btn)

        menu_btn = QPushButton("☰")
        menu_btn.setObjectName("IconBtn")
        menu_btn.setToolTip("Settings & SmartUpWorld Options")
        menu_btn.clicked.connect(self._open_settings_menu)
        h_layout.addWidget(menu_btn)

        min_btn = QPushButton("—")
        min_btn.setObjectName("IconBtn")
        min_btn.setToolTip("Minimize to taskbar")
        min_btn.clicked.connect(self.showMinimized)
        h_layout.addWidget(min_btn)

        close_btn = QPushButton("✕")
        close_btn.setObjectName("IconBtn")
        close_btn.setToolTip("Hide to system tray (Esc)")
        close_btn.clicked.connect(self.hide)
        h_layout.addWidget(close_btn)

        main_layout.addWidget(header)

        # --- Search & Category Filter Bar ---
        controls = QWidget()
        c_layout = QVBoxLayout(controls)
        c_layout.setContentsMargins(12, 10, 12, 6)
        c_layout.setSpacing(8)

        self.search_input = QLineEdit()
        self.search_input.setObjectName("SearchBox")
        self.search_input.setPlaceholderText("Search clipboard history, links, snippets...")
        self.search_input.textChanged.connect(self.refresh_list)
        c_layout.addWidget(self.search_input)

        pills_row = QHBoxLayout()
        pills_row.setSpacing(6)
        self.filter_buttons: Dict[str, QPushButton] = {}
        categories = [
            ("all", "All"),
            ("pinned", "Pinned"),
            ("text", "Text"),
            ("url", "Links"),
            ("image", "Images"),
            ("files", "Files"),
        ]
        for key, label in categories:
            btn = QPushButton(label)
            btn.setObjectName("FilterPill")
            btn.setProperty("active", key == "all")
            btn.clicked.connect(lambda checked=False, k=key: self._set_category(k))
            pills_row.addWidget(btn)
            self.filter_buttons[key] = btn

        pills_row.addStretch()
        c_layout.addLayout(pills_row)
        main_layout.addWidget(controls)

        # --- Clipboard Items List ---
        list_wrap = QWidget()
        l_layout = QVBoxLayout(list_wrap)
        l_layout.setContentsMargins(12, 2, 12, 8)

        self.clip_list = QListWidget()
        self.clip_list.setObjectName("ClipList")
        self.clip_list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.clip_list.itemActivated.connect(self._on_item_activated)
        self.clip_list.itemClicked.connect(self._on_item_activated)
        l_layout.addWidget(self.clip_list)

        self.empty_label = QLabel(
            "Clipboard history is empty.\nCopy text, links, images, or files anywhere in Windows."
        )
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setStyleSheet("color: #64748B; font-size: 12.5px; padding: 36px;")
        self.empty_label.hide()
        l_layout.addWidget(self.empty_label)

        main_layout.addWidget(list_wrap, 1)

        # --- Footer Status & Hotkey Bar ---
        footer = QWidget()
        footer.setObjectName("FooterBar")
        footer.setFixedHeight(32)
        f_layout = QHBoxLayout(footer)
        f_layout.setContentsMargins(14, 0, 14, 0)

        hk = self.config.get("hotkey", "Ctrl+Shift+V")
        hint = QLabel(f"Enter: Paste  •  Shift+Enter: Plain Text  •  Hotkey: {hk}")
        hint.setObjectName("FooterHint")
        f_layout.addWidget(hint)
        f_layout.addStretch()

        brand = QLabel("SmartUpWorld")
        brand.setStyleSheet("color: #38BDF8; font-size: 10.5px; font-weight: 600;")
        f_layout.addWidget(brand)

        main_layout.addWidget(footer)

    def _init_tray(self) -> None:
        self.tray = QSystemTrayIcon(self.app_icon, self)
        self.tray.setToolTip(f"SClip v{APP_VERSION} ({self.config.get('hotkey', 'Ctrl+Shift+V')})")

        menu = QMenu()
        show_act = QAction("Open SClip", self)
        show_act.triggered.connect(self.show_popup)
        menu.addAction(show_act)

        hotkey_menu = menu.addMenu("Global Hotkey")
        for hk in ("Ctrl+Shift+V", "Alt+V", "Ctrl+Alt+V"):
            act = QAction(hk, self)
            act.setCheckable(True)
            act.setChecked(self.config.get("hotkey") == hk)
            act.triggered.connect(lambda checked=False, h=hk: self._change_hotkey(h))
            hotkey_menu.addAction(act)

        self.startup_act = QAction("Run at Windows Startup", self)
        self.startup_act.setCheckable(True)
        self.startup_act.setChecked(is_startup_enabled())
        self.startup_act.triggered.connect(self._toggle_startup)
        menu.addAction(self.startup_act)

        shortcut_act = QAction("Create Start Menu Shortcut", self)
        shortcut_act.triggered.connect(self._install_start_menu_shortcut)
        menu.addAction(shortcut_act)

        menu.addSeparator()

        about_act = QAction("About SClip (SmartUpWorld)", self)
        about_act.triggered.connect(self._show_about)
        menu.addAction(about_act)

        quit_act = QAction("Quit SClip", self)
        quit_act.triggered.connect(self._quit_app)
        menu.addAction(quit_act)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    # --- Window Positioning & Lifecycle ---
    def show_popup(self) -> None:
        fg = user32.GetForegroundWindow()
        own_hwnd = int(self.winId())
        if fg and fg != own_hwnd:
            self.previous_hwnd = fg

        self.refresh_list()
        self._position_near_cursor()
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.search_input.setFocus()
        self.search_input.selectAll()

    def toggle_popup(self) -> None:
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self.show_popup()

    def _position_near_cursor(self) -> None:
        cursor_pos = QCursor.pos()
        screen = QGuiApplication.screenAt(cursor_pos) or QGuiApplication.primaryScreen()
        avail: QRect = screen.availableGeometry()

        w, h = self.width(), self.height()
        if self.config.get("popup_position") == "center":
            x = avail.x() + (avail.width() - w) // 2
            y = avail.y() + (avail.height() - h) // 2
        else:
            x = cursor_pos.x() - (w // 2)
            y = cursor_pos.y() - 40
            x = max(avail.left() + 8, min(x, avail.right() - w - 8))
            y = max(avail.top() + 8, min(y, avail.bottom() - h - 8))

        self.move(x, y)

    def _sync_pin_win_btn(self) -> None:
        auto_hide = bool(self.config.get("auto_hide_on_blur", False))
        if auto_hide:
            self.pin_win_btn.setText("Auto-Hide: ON")
            self.pin_win_btn.setToolTip(
                "Window hides when clicking outside (click to keep open)"
            )
            self.pin_win_btn.setStyleSheet("")
        else:
            self.pin_win_btn.setText("Pinned Open")
            self.pin_win_btn.setToolTip(
                "Window stays open when clicking desktop (click to enable auto-hide)"
            )
            self.pin_win_btn.setStyleSheet(
                "color: #38BDF8; border-color: rgba(56, 189, 248, 0.45);"
            )

    def _toggle_auto_hide_on_blur(self) -> None:
        new_val = not bool(self.config.get("auto_hide_on_blur", False))
        self._update_cfg("auto_hide_on_blur", new_val)
        self._sync_pin_win_btn()

    def _on_app_state_changed(self, state: Qt.ApplicationState) -> None:
        if not self.config.get("auto_hide_on_blur", False):
            return
        if QApplication.activePopupWidget() or QApplication.activeModalWidget():
            return
        if state != Qt.ApplicationState.ApplicationActive and self.isVisible():
            self.hide()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.toggle_popup()

    # --- Clipboard Capture ---
    def _on_clipboard_update(self) -> None:
        if self._ignore_next_clipboard:
            self._ignore_next_clipboard = False
            return

        if self.config.get("ignore_passwords", True) and is_clipboard_sensitive():
            return

        cb = QApplication.clipboard()
        mime = cb.mimeData()
        if mime is None:
            return

        max_hist = int(self.config.get("max_history", 250))

        # 1. File drops (CF_HDROP)
        if mime.hasUrls():
            local_files = [u.toLocalFile() for u in mime.urls() if u.isLocalFile()]
            if local_files:
                names = [Path(p).name for p in local_files]
                preview = f"{len(local_files)} item(s): " + ", ".join(names[:4])
                self.db.upsert_clip(
                    clip_type="files",
                    preview_text=preview,
                    plain_text="\n".join(local_files),
                    file_paths=local_files,
                    max_history=max_hist,
                )
                if self.isVisible():
                    self.refresh_list()
                return

        # 2. Images / Screenshots
        if mime.hasImage() and self.config.get("capture_images", True):
            img: QImage = cb.image()
            if not img.isNull():
                ba = QByteArray()
                buf = QBuffer(ba)
                buf.open(QIODevice.OpenModeFlag.WriteOnly)
                img.save(buf, "PNG")
                buf.close()
                png_bytes = bytes(ba)
                preview = f"Image ({img.width()} × {img.height()} px)"
                self.db.upsert_clip(
                    clip_type="image",
                    preview_text=preview,
                    image_bytes=png_bytes,
                    max_history=max_hist,
                )
                if self.isVisible():
                    self.refresh_list()
                return

        # 3. Text / URL / Rich HTML
        if mime.hasText():
            text = mime.text()
            if not text or not text.strip():
                return
            stripped = text.strip()
            html = mime.html() if mime.hasHtml() else None

            if URL_REGEX.match(stripped):
                ctype = "url"
            elif html:
                ctype = "html"
            else:
                ctype = "text"

            self.db.upsert_clip(
                clip_type=ctype,
                preview_text=stripped,
                plain_text=text,
                html_text=html,
                max_history=max_hist,
            )
            if self.isVisible():
                self.refresh_list()

    # --- UI List & Actions ---
    def _set_category(self, cat: str) -> None:
        self.active_category = cat
        for key, btn in self.filter_buttons.items():
            btn.setProperty("active", key == cat)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self.refresh_list()

    def refresh_list(self) -> None:
        clips = self.db.query_clips(
            search=self.search_input.text(),
            category=self.active_category,
        )
        self.clip_list.clear()

        if not clips:
            self.clip_list.hide()
            self.empty_label.show()
            return

        self.empty_label.hide()
        self.clip_list.show()

        for clip in clips:
            item = QListWidgetItem(self.clip_list)
            item.setData(Qt.ItemDataRole.UserRole, clip)
            card = ClipCardWidget(clip)
            card.pin_clicked.connect(self._toggle_pin_clip)
            card.delete_clicked.connect(self._delete_clip)
            item.setSizeHint(QSize(380, 74 if clip.get("clip_type") == "image" else 64))
            self.clip_list.addItem(item)
            self.clip_list.setItemWidget(item, card)

        if self.clip_list.count() > 0:
            self.clip_list.setCurrentRow(0)

    def _on_item_activated(self, item: QListWidgetItem) -> None:
        mods = QApplication.keyboardModifiers()
        plain_only = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        self._paste_clip_item(item, plain_only=plain_only)

    def _paste_clip_item(self, item: QListWidgetItem, plain_only: bool = False) -> None:
        clip = item.data(Qt.ItemDataRole.UserRole)
        if not clip:
            return

        cb = QApplication.clipboard()
        mime = QMimeData()
        ctype = clip.get("clip_type", "text")

        if ctype == "image" and clip.get("image_path") and Path(clip["image_path"]).exists():
            img = QImage(clip["image_path"])
            if not img.isNull():
                mime.setImageData(img)
        elif ctype == "files" and clip.get("file_paths"):
            try:
                paths = json.loads(clip["file_paths"])
                mime.setUrls([QUrl.fromLocalFile(p) for p in paths if Path(p).exists()])
            except Exception:
                mime.setText(clip.get("plain_text") or "")
        else:
            plain = clip.get("plain_text") or clip.get("preview_text") or ""
            mime.setText(plain)
            if not plain_only and clip.get("html_text"):
                mime.setHtml(clip["html_text"])

        self._ignore_next_clipboard = True
        cb.setMimeData(mime)

        # Bump timestamp in DB
        self.db.upsert_clip(
            clip_type=ctype,
            preview_text=clip.get("preview_text", ""),
            plain_text=clip.get("plain_text"),
            html_text=clip.get("html_text"),
            file_paths=json.loads(clip["file_paths"]) if clip.get("file_paths") else None,
        )

        self.hide()
        if self.config.get("auto_paste", True):
            send_ctrl_v_paste(self.previous_hwnd)

    def _toggle_pin_clip(self, clip_id: int) -> None:
        self.db.toggle_pin(clip_id)
        self.refresh_list()

    def _delete_clip(self, clip_id: int) -> None:
        self.db.delete_clip(clip_id)
        self.refresh_list()

    def _clear_unpinned(self) -> None:
        self.db.clear_unpinned()
        self.refresh_list()

    # --- Keyboard Navigation ---
    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        mods = event.modifiers()

        if key == Qt.Key.Key_Escape:
            self.hide()
            return

        if key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
            count = self.clip_list.count()
            if count > 0:
                row = self.clip_list.currentRow()
                step = 1 if key == Qt.Key.Key_Down else -1
                self.clip_list.setCurrentRow((row + step) % count)
            return

        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            cur = self.clip_list.currentItem()
            if cur:
                plain_only = bool(mods & Qt.KeyboardModifier.ShiftModifier)
                self._paste_clip_item(cur, plain_only=plain_only)
            return

        if key == Qt.Key.Key_P and (mods & Qt.KeyboardModifier.ControlModifier):
            cur = self.clip_list.currentItem()
            if cur:
                clip = cur.data(Qt.ItemDataRole.UserRole)
                if clip:
                    self._toggle_pin_clip(int(clip["id"]))
            return

        if key == Qt.Key.Key_Delete and not self.search_input.hasFocus():
            cur = self.clip_list.currentItem()
            if cur:
                clip = cur.data(Qt.ItemDataRole.UserRole)
                if clip:
                    self._delete_clip(int(clip["id"]))
            return

        super().keyPressEvent(event)

    # --- Frameless Window Dragging ---
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() <= 52:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_pos = None

    # --- Settings & System Integration ---
    def _open_settings_menu(self) -> None:
        menu = QMenu(self)

        auto_paste_act = QAction("Auto-Paste on Selection", self)
        auto_paste_act.setCheckable(True)
        auto_paste_act.setChecked(self.config.get("auto_paste", True))
        auto_paste_act.triggered.connect(
            lambda checked: self._update_cfg("auto_paste", checked)
        )
        menu.addAction(auto_paste_act)

        img_act = QAction("Capture Images & Screenshots", self)
        img_act.setCheckable(True)
        img_act.setChecked(self.config.get("capture_images", True))
        img_act.triggered.connect(
            lambda checked: self._update_cfg("capture_images", checked)
        )
        menu.addAction(img_act)

        pwd_act = QAction("Ignore Password Managers", self)
        pwd_act.setCheckable(True)
        pwd_act.setChecked(self.config.get("ignore_passwords", True))
        pwd_act.triggered.connect(
            lambda checked: self._update_cfg("ignore_passwords", checked)
        )
        menu.addAction(pwd_act)

        pos_act = QAction("Popup at Screen Center (instead of Cursor)", self)
        pos_act.setCheckable(True)
        pos_act.setChecked(self.config.get("popup_position") == "center")
        pos_act.triggered.connect(
            lambda checked: self._update_cfg("popup_position", "center" if checked else "cursor")
        )
        menu.addAction(pos_act)

        blur_act = QAction("Auto-Hide When Clicking Outside", self)
        blur_act.setCheckable(True)
        blur_act.setChecked(bool(self.config.get("auto_hide_on_blur", False)))
        blur_act.triggered.connect(
            lambda checked: (
                self._update_cfg("auto_hide_on_blur", checked),
                self._sync_pin_win_btn(),
            )
        )
        menu.addAction(blur_act)

        menu.addSeparator()

        startup_act = QAction("Run at Windows Startup", self)
        startup_act.setCheckable(True)
        startup_act.setChecked(is_startup_enabled())
        startup_act.triggered.connect(self._toggle_startup)
        menu.addAction(startup_act)

        sc_act = QAction("Create Start Menu Shortcut", self)
        sc_act.triggered.connect(self._install_start_menu_shortcut)
        menu.addAction(sc_act)

        menu.addSeparator()

        about_act = QAction("About SClip", self)
        about_act.triggered.connect(self._show_about)
        menu.addAction(about_act)

        quit_act = QAction("Quit SClip", self)
        quit_act.triggered.connect(self._quit_app)
        menu.addAction(quit_act)

        menu.exec(QCursor.pos())

    def _update_cfg(self, key: str, value: Any) -> None:
        self.config[key] = value
        save_config(self.config)

    def _change_hotkey(self, hk: str) -> None:
        if self.native.register_hotkey(hk):
            self._update_cfg("hotkey", hk)
            self.tray.setToolTip(f"SClip v{APP_VERSION} ({hk})")
        else:
            QMessageBox.warning(
                self,
                "SClip Hotkey",
                f"Could not register {hk} — another Windows app may already own it.",
            )

    def _toggle_startup(self, checked: bool) -> None:
        set_startup_enabled(checked)
        if hasattr(self, "startup_act"):
            self.startup_act.setChecked(is_startup_enabled())

    def _install_start_menu_shortcut(self) -> None:
        ok, info = create_start_menu_shortcut(self.ico_path)
        if ok:
            QMessageBox.information(
                self, "Start Menu Shortcut", f"Shortcut created:\n{info}"
            )
        else:
            QMessageBox.warning(
                self, "Shortcut Error", f"Could not create shortcut:\n{info}"
            )

    def _show_about(self) -> None:
        QMessageBox.information(
            self,
            f"About {APP_NAME} v{APP_VERSION}",
            f"{APP_NAME} v{APP_VERSION}\n"
            f"Fast, open-source Windows 10/11 clipboard manager.\n\n"
            f"Publisher: {PUBLISHER}\n"
            f"Website: {WEBSITE_URL}\n"
            f"GitHub: {GITHUB_URL}\n"
            f"Data Folder: {DATA_DIR}",
        )

    def _quit_app(self) -> None:
        self.native.shutdown()
        self.tray.hide()
        QApplication.quit()


# ==============================================================================
# 9. SINGLE-INSTANCE MUTEX & ENTRYPOINT
# ==============================================================================
def main() -> int:
    # Prevent duplicate background instances via Win32 Named Mutex
    mutex = kernel32.CreateMutexW(None, False, "Global\\SmartUpWorld_SClip_SingleInstance")
    if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        return 0

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName(PUBLISHER)
    app.setQuitOnLastWindowClosed(False)

    ensure_data_dirs()
    ico_path = ensure_ico_file()
    app_icon = build_app_icon()
    app.setWindowIcon(app_icon)

    win = SClipWindow(app_icon=app_icon, ico_path=ico_path)

    # Show immediately on launch unless started silently via Windows Startup
    if "--minimized" not in sys.argv:
        win.show_popup()

    rc = app.exec()
    if mutex:
        kernel32.CloseHandle(mutex)
    return rc


if __name__ == "__main__":
    sys.exit(main())
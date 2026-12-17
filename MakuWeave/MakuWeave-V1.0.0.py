# -*- coding: utf-8 -*-
# MakuWeave —— B站直播弹幕姬
# Copyright (C) 2026 故事君Sunshine
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

"""
Bilibili 直播弹幕姬
依赖: blivedm, PyQt6, Pillow, websockets, qrcode, fonttools, brotli
"""

import sys
import os
import re
import copy
import json
import queue
import asyncio
import threading
import hashlib
import math
import html
import inspect
import time
import io
import shutil
import socket
import mimetypes
from collections import deque
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.error import URLError, HTTPError

from PyQt6.QtWidgets import (
    QApplication, QWidget, QLabel, QHBoxLayout, QVBoxLayout,
    QDialog, QFormLayout, QLineEdit, QSpinBox, QCheckBox,
    QPushButton, QFileDialog, QMessageBox, QGroupBox, QColorDialog,
    QSlider, QSystemTrayIcon, QMenu, QGraphicsOpacityEffect,
    QTextEdit, QComboBox, QScrollArea, QFontComboBox
)
from PyQt6.QtCore import Qt, QTimer, QThread, pyqtSignal
from PyQt6.QtGui import (
    QPixmap, QFont, QPainter, QPainterPath, QColor,
    QFontDatabase, QImage, QPen, QIcon, QAction, QGuiApplication
)

import blivedm
from blivedm import BLiveClient, BaseHandler

try:
    import websockets
    HAS_WEBSOCKETS = True
except ImportError:
    HAS_WEBSOCKETS = False

try:
    import qrcode
    HAS_QRCODE = True
except ImportError:
    HAS_QRCODE = False

try:
    from fontTools import subset as ft_subset
    from fontTools.ttLib import TTFont
    from fontTools.ttLib.tables._n_a_m_e import NameRecord
    HAS_FONTTOOLS = True
except ImportError:
    HAS_FONTTOOLS = False
    NameRecord = None

try:
    import brotli  # noqa: F401
    HAS_BROTLI = True
except ImportError:
    HAS_BROTLI = False


# ============================================================
# 路径工具
# ============================================================
def get_base_path():
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.abspath(os.path.dirname(__file__))


def resource_path(relative_path):
    return os.path.join(get_base_path(), relative_path)


def get_data_dir():
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    d = os.path.join(base, "BiliDanmaku")
    os.makedirs(d, exist_ok=True)
    return d


DATA_DIR = get_data_dir()
FONTS_DIR = os.path.join(DATA_DIR, "fonts")
CONFIG_FILE = os.path.join(DATA_DIR, "danmaku_config.json")
DEFAULT_EMOJI_DIR = os.path.join(DATA_DIR, "emoticons")
DEFAULT_AVATAR_CACHE = os.path.join(DATA_DIR, "avatar_cache")
SUBSET_CACHE_DIR = os.path.join(FONTS_DIR, "subset_cache")
EMOJI_CACHE_DIR = os.path.join(DEFAULT_EMOJI_DIR, "cache")
SKINS_DIR = os.path.join(DATA_DIR, "skins")

os.makedirs(FONTS_DIR, exist_ok=True)
os.makedirs(DEFAULT_EMOJI_DIR, exist_ok=True)
os.makedirs(DEFAULT_AVATAR_CACHE, exist_ok=True)
os.makedirs(SUBSET_CACHE_DIR, exist_ok=True)
os.makedirs(EMOJI_CACHE_DIR, exist_ok=True)
os.makedirs(SKINS_DIR, exist_ok=True)

CUSTOM_FONT_FAMILY = "BiliDanmakuCustomFont"


# ============================================================
# 全局 UI 样式
# ============================================================
DIALOG_STYLE = """
QGroupBox {
    font-weight: bold;
    border: 1px solid #d8d8d8;
    border-radius: 6px;
    margin-top: 12px;
    padding-top: 14px;
    background: #fafafa;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: #005A9E;
    background: white;
    border-radius: 2px;
}
QLineEdit, QSpinBox, QComboBox, QFontComboBox {
    border: 1px solid #ccc;
    border-radius: 4px;
    padding: 4px 8px;
    background: white;
    min-height: 20px;
}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QFontComboBox:focus {
    border-color: #0078D7;
}
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled, QFontComboBox:disabled {
    background: #f0f0f0;
    color: #999;
}
QPushButton {
    border-radius: 4px;
    padding: 5px 12px;
    background: #f0f0f0;
    border: 1px solid #ccc;
}
QPushButton:hover { background: #e6e6e6; }
QPushButton:pressed { background: #dcdcdc; }
QSlider::groove:horizontal {
    height: 4px;
    background: #d8d8d8;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: #0078D7;
    width: 14px; height: 14px;
    margin: -6px 0;
    border-radius: 7px;
}
QScrollArea { border: none; }
"""


# ============================================================
# 全局日志器
# ============================================================
class GlobalLogger:
    def __init__(self, maxlen=500):
        self.buffer = deque(maxlen=maxlen)
        self._callbacks = []

    def log(self, msg):
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        print(line)
        self.buffer.append(line)
        for cb in list(self._callbacks):
            try:
                cb(line)
            except Exception:
                pass

    def add_callback(self, cb):
        if cb not in self._callbacks:
            self._callbacks.append(cb)

    def remove_callback(self, cb):
        if cb in self._callbacks:
            self._callbacks.remove(cb)


LOGGER = GlobalLogger()
log = LOGGER.log


# ============================================================
# 字体工具
# ============================================================
WEIGHT_OPTIONS = [
    ("极细 (100)", 100), ("超细 (200)", 200), ("细体 (300)", 300),
    ("正常 (400)", 400), ("中等 (500)", 500), ("半粗 (600)", 600),
    ("粗体 (700)", 700), ("超粗 (800)", 800), ("特黑 (900)", 900),
]

LAYOUT_MODE_OPTIONS = [
    ("头像 + 用户名 + 内容 同一行（推荐，第二行顶格）", "horizontal"),
    ("头像在左，用户名上 + 内容下", "avatar_left_vertical"),
    ("头像 + 用户名 在上，内容在下", "avatar_top"),
    ("内容在上，头像 + 用户名 在下", "content_top"),
]

ENTRY_ANIM_OPTIONS = [
    ("无", "none"),
    ("从下往上滑入（默认）", "slide_up"),
    ("淡入", "fade_in"),
    ("从右向左滑入", "slide_left"),
    ("弹跳", "bounce"),
    ("缩放进入", "zoom_in"),
]

BUBBLE_SKIN_OPTIONS = [
    ("无（纯文字）", "none"),
    ("阴影卡片", "shadow"),
    ("毛玻璃", "glass"),
    ("自定义图片（上传 PNG）", "custom_image"),
]

CUSTOM_SKIN_MODE_OPTIONS = [
    ("九宫格拉伸（推荐，不变形）", "nine_slice"),
    ("整体拉伸（会变形）", "stretch"),
    ("平铺", "tile"),
    ("保持比例适应", "fit"),
]


def weight_to_qt(w):
    mapping = {
        100: QFont.Weight.Thin, 200: QFont.Weight.ExtraLight,
        300: QFont.Weight.Light, 400: QFont.Weight.Normal,
        500: QFont.Weight.Medium, 600: QFont.Weight.DemiBold,
        700: QFont.Weight.Bold, 800: QFont.Weight.ExtraBold,
        900: QFont.Weight.Black,
    }
    try:
        w = int(w)
    except Exception:
        w = 400
    return mapping.get(w, QFont.Weight.Normal)


# ============================================================
# 精简弹幕字符集
# ============================================================
_DANMAKU_CHARS_CACHE = None


def get_danmaku_chars():
    global _DANMAKU_CHARS_CACHE
    if _DANMAKU_CHARS_CACHE is not None:
        return _DANMAKU_CHARS_CACHE

    chars = set()
    for i in range(0x20, 0x7F):
        chars.add(chr(i))
    for high in range(0xB0, 0xD8):
        for low in range(0xA1, 0xFF):
            try:
                c = bytes([high, low]).decode('gb2312')
                chars.add(c)
            except (UnicodeDecodeError, LookupError):
                pass

    extra = (
        "，。！？；：“”‘’（）【】《》、·—…～＋－×÷＝№℃°　"
        "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
        "★☆♥♦♣♠♪♫♬●○◆◇■□△▲▽▼"
        "←→↑↓↖↗↘↙⇐⇒⇑⇓"
    )
    for c in extra:
        chars.add(c)

    _DANMAKU_CHARS_CACHE = ''.join(sorted(chars))
    return _DANMAKU_CHARS_CACHE


# ============================================================
# CEF 兼容：重写字体 name 表
# ============================================================
def _rewrite_font_name(font, family_name=CUSTOM_FONT_FAMILY):
    if NameRecord is None:
        log("[字体] 无法导入 NameRecord，跳过重命名")
        return

    if 'name' not in font:
        return

    ps_name = re.sub(r'[^A-Za-z0-9\-_]', '', family_name) or CUSTOM_FONT_FAMILY

    name_table = font['name']
    name_table.names = []

    def _add(name_id, value):
        for platform_id, plat_enc_id, lang_id, encoding in (
            (3, 1, 0x409, "utf-16-be"),
            (1, 0, 0, "latin-1"),
        ):
            try:
                rec = NameRecord()
                rec.nameID = name_id
                rec.platformID = platform_id
                rec.platEncID = plat_enc_id
                rec.langID = lang_id
                rec.string = value.encode(encoding)
                name_table.names.append(rec)
            except Exception:
                pass

    _add(1, family_name)
    _add(2, "Regular")
    _add(3, family_name)
    _add(4, family_name)
    _add(6, ps_name)
    _add(16, family_name)
    _add(17, "Regular")

    log(f"[字体] name 表已重写: family={family_name}, ps={ps_name}")


# ============================================================
# 字体子集化
# ============================================================
def optimize_font_to_woff2(font_path, font_name=CUSTOM_FONT_FAMILY):
    if not HAS_FONTTOOLS or not HAS_BROTLI:
        return None, None, None
    if not font_path or not os.path.exists(font_path):
        return None, None, None

    try:
        keep_chars = get_danmaku_chars()
        font = TTFont(font_path, fontNumber=0)

        options = ft_subset.Options()
        options.flavor = 'woff2'
        options.desubroutinize = True
        options.canonical_order = True
        options.recalc_bounds = False
        options.recalc_timestamp = False
        options.glyph_names = False
        options.notdef_outline = True
        options.symbol_cmap = False
        options.legacy_kern = False
        options.layout_features = ['*']
        options.hinting = True
        options.name_IDs = ['*']
        options.name_legacy = True
        options.name_languages = ['*']
        options.drop_tables += [
            'DSIG', 'LTSH', 'VDMX', 'PCLT',
            'COLR', 'CPAL', 'SVG ', 'sbix',
            'EBDT', 'EBLC', 'EBSC', 'MATH', 'VORG', 'VVAR',
        ]

        subsetter = ft_subset.Subsetter(options=options)
        subsetter.populate(text=keep_chars)
        subsetter.subset(font)

        _rewrite_font_name(font, font_name)

        buf = io.BytesIO()
        font.flavor = 'woff2'
        font.save(buf)
        data = buf.getvalue()

        log(f"[字体] 优化完成 WOFF2: {len(data) // 1024} KB")
        return data, "font/woff2", "woff2"

    except Exception as e:
        log(f"[字体] 优化失败: {e}")
        import traceback
        log(traceback.format_exc())
        return None, None, None


_subset_lock = threading.Lock()


def _get_subset_cache_path(font_path, font_name=CUSTOM_FONT_FAMILY):
    try:
        st = os.stat(font_path)
        key = f"{os.path.abspath(font_path)}:{st.st_mtime_ns}:{st.st_size}:{font_name}"
    except OSError:
        return None
    h = hashlib.md5(key.encode("utf-8")).hexdigest()
    return os.path.join(SUBSET_CACHE_DIR, h + ".woff2")


def prepare_subset_woff2(font_path, font_name=CUSTOM_FONT_FAMILY):
    if not HAS_FONTTOOLS or not HAS_BROTLI:
        return None, 0
    if not font_path or not os.path.exists(font_path):
        return None, 0

    cache_path = _get_subset_cache_path(font_path, font_name)
    if cache_path and os.path.exists(cache_path):
        return cache_path, os.path.getsize(cache_path)

    with _subset_lock:
        if cache_path and os.path.exists(cache_path):
            return cache_path, os.path.getsize(cache_path)

        data, _mime, _fmt = optimize_font_to_woff2(font_path, font_name)
        if not data:
            return None, 0

        try:
            with open(cache_path, "wb") as f:
                f.write(data)
            return cache_path, len(data)
        except Exception as e:
            log(f"[字体] 子集缓存写入失败: {e}")
            return None, 0


# ============================================================
# 字体 CSS 生成
# ============================================================
_DEFAULT_FAMILY_FALLBACK = '"Microsoft YaHei", sans-serif'


def build_page_font_css(font_source, system_font_name, has_font_file):
    if font_source == "file" and has_font_file:
        return (
            f'@font-face{{font-family:"{CUSTOM_FONT_FAMILY}";'
            f'src:url("/font") format("woff2");font-display:swap;}}'
            '.danmaku-item,.danmaku-item *{'
            f'font-family:"{CUSTOM_FONT_FAMILY}",'
            + _DEFAULT_FAMILY_FALLBACK + '!important;}'
        )
    if font_source == "system" and system_font_name:
        return (
            '.danmaku-item,.danmaku-item *{'
            f'font-family:"{system_font_name}",'
            + _DEFAULT_FAMILY_FALLBACK + '!important;}'
        )
    return ""


# ============================================================
# 默认配置
# ============================================================
DEFAULT_CONFIG = {
    "room_id": 0,
    "font_source": "system",
    "system_font_name": "Microsoft YaHei",
    "font_family": "Microsoft YaHei",
    "font_path": "",
    "font_size": 24,
    "font_weight": 400,
    "text_opacity": 1.0,
    "text_color": "#FFFFFF",
    "uid_color": "#FFFFFF",
    "danmaku_max_width": 0,
    "layout_mode": "horizontal",
    "entry_animation": "slide_up",
    "bubble_skin": "none",
    "bubble_color": "#000000",
    "bubble_opacity": 0.45,
    "bubble_radius": 12,
    "bubble_padding": 8,
    "custom_skin_fname": "",
    "custom_skin_opacity": 1.0,
    "custom_skin_mode": "nine_slice",
    "glow_enabled": True,
    "glow_color": "#00FFFF",
    "glow_intensity": 1.0,
    "glow_radius": 6,
    "shadow_enabled": True,
    "shadow_color": "#000000",
    "shadow_intensity": 0.8,
    "shadow_offset_x": 2,
    "shadow_offset_y": 2,
    "stroke_enabled": True,
    "stroke_color": "#000000",
    "stroke_intensity": 1.0,
    "show_avatar": True,
    "avatar_size": 32,
    "show_uid": True,
    "max_danmaku": 20,
    "opacity": 0.85,
    "line_spacing": 6,
    "margin_x": 10,
    "emoji_size": 32,
    "emoji_dir": DEFAULT_EMOJI_DIR,
    "avatar_cache_dir": DEFAULT_AVATAR_CACHE,
    "bili_cookie": "",
    "bili_sessdata": "",
    "bili_jct": "",
    "bili_dedeuserid": "",
    "web_enabled": True,
    "web_http_port": 12450,
    "web_ws_port": 12451,
}


def load_config():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            cfg = DEFAULT_CONFIG.copy()
            cfg.update(saved)
            # 【改动】强制覆盖旧 display_mode 配置（仅保留网页模式）
            cfg.pop("display_mode", None)
            # 【改动】旧版默认“拉伸填满”会严重变形，自动迁移到九宫格拉伸
            if cfg.get("custom_skin_mode") == "stretch":
                cfg["custom_skin_mode"] = "nine_slice"
            return cfg
        except Exception as e:
            log(f"[配置] 读取失败: {e}")
    return copy.deepcopy(DEFAULT_CONFIG)


def save_config(cfg):
    try:
        # 【改动】确保不写入 display_mode
        cfg.pop("display_mode", None)
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception as e:
        log(f"[配置] 保存失败: {e}")


# ============================================================
# 扫码登录
# ============================================================
QR_GENERATE_API = "https://passport.bilibili.com/x/passport-login/web/qrcode/generate"
QR_POLL_API = "https://passport.bilibili.com/x/passport-login/web/qrcode/poll"
QR_UNSCANNED = 86101
QR_SCANNED = 86090
QR_EXPIRED = 86038
QR_LOGIN_SUCCESS = 0

WANTED_COOKIES = (
    "SESSDATA", "bili_jct", "DedeUserID", "DedeUserID__ckMd5",
    "sid", "buvid3", "buvid4",
)


class QRLoginWorker(QThread):
    qrcode_ready = pyqtSignal(bytes, str)
    status_changed = pyqtSignal(int, str)
    cookies_ready = pyqtSignal(dict)
    error_occurred = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                              "AppleWebKit/537.36 (KHTML, like Gecko) "
                              "Chrome/120.0.0.0 Safari/537.36",
                "Referer": "https://www.bilibili.com/",
                "Origin": "https://www.bilibili.com",
            }
            req = Request(QR_GENERATE_API, headers=headers)
            with urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if data.get("code") != 0:
                self.error_occurred.emit(f"获取二维码失败: {data.get('message')}")
                return

            inner = data.get("data", {})
            qrcode_url = inner.get("url", "")
            qrcode_key = inner.get("qrcode_key", "")
            if not qrcode_url or not qrcode_key:
                self.error_occurred.emit("二维码数据不完整")
                return

            if not HAS_QRCODE:
                self.error_occurred.emit("缺少 qrcode 库: pip install qrcode[pil]")
                return

            img = qrcode.make(qrcode_url)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            self.qrcode_ready.emit(buf.getvalue(), qrcode_key)

            log("[扫码登录] 开始轮询...")
            while not self._cancelled:
                time.sleep(2.0)
                if self._cancelled:
                    break
                try:
                    poll_url = f"{QR_POLL_API}?qrcode_key={qrcode_key}"
                    poll_req = Request(poll_url, headers=headers)
                    with urlopen(poll_req, timeout=10) as resp:
                        poll_raw = resp.read()
                        set_cookie_headers = resp.headers.get_all("Set-Cookie") or []

                    poll_data = json.loads(poll_raw.decode("utf-8"))
                    code = poll_data.get("data", {}).get("code", -1)

                    if code == QR_UNSCANNED:
                        self.status_changed.emit(code, "等待扫码...")
                    elif code == QR_SCANNED:
                        self.status_changed.emit(code, "已扫码，请在手机上确认")
                    elif code == QR_EXPIRED:
                        self.status_changed.emit(code, "二维码已过期")
                        return
                    elif code == QR_LOGIN_SUCCESS:
                        self.status_changed.emit(code, "登录成功！")
                        cookies = {}
                        for header in set_cookie_headers:
                            first_part = header.split(";")[0].strip()
                            if "=" in first_part:
                                name, value = first_part.split("=", 1)
                                if name.strip() in WANTED_COOKIES:
                                    cookies[name.strip()] = value.strip()
                        cookie_info = poll_data.get("data", {}).get("cookie_info", {})
                        for c in cookie_info.get("cookies", []):
                            if c.get("name") and c.get("value"):
                                if c["name"] in WANTED_COOKIES:
                                    cookies[c["name"]] = c["value"]
                        if not cookies.get("SESSDATA"):
                            self.error_occurred.emit("未获取到 SESSDATA")
                            return
                        self.cookies_ready.emit(cookies)
                        return
                except Exception as e:
                    log(f"[扫码登录] 异常: {e}")
                    continue
        except Exception as e:
            self.error_occurred.emit(f"扫码登录失败: {e}")


class QRLoginDialog(QDialog):
    login_success = pyqtSignal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("扫码登录 B站")
        self.setFixedSize(360, 480)
        self._worker = None
        self._build_ui()
        self._start_login()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        tip = QLabel("请用 B站手机 App 扫一扫下方二维码")
        tip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tip.setStyleSheet("font-size: 14px; color: #333;")
        layout.addWidget(tip)

        self.qr_label = QLabel("正在获取二维码...")
        self.qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_label.setFixedSize(260, 260)
        self.qr_label.setStyleSheet(
            "border: 1px solid #ddd; background: #fff; border-radius: 6px;")
        layout.addWidget(self.qr_label, alignment=Qt.AlignmentFlag.AlignCenter)

        self.status_label = QLabel("")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.setStyleSheet("color: #666; font-size: 13px;")
        layout.addWidget(self.status_label)

        btn_layout = QHBoxLayout()
        self.btn_refresh = QPushButton("刷新二维码")
        self.btn_refresh.clicked.connect(self._start_login)
        btn_layout.addWidget(self.btn_refresh)
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.reject)
        btn_layout.addWidget(btn_close)
        layout.addLayout(btn_layout)

    def _start_login(self):
        if self._worker:
            self._worker.cancel()
            self._worker.wait(1000)
            self._worker = None
        if not HAS_QRCODE:
            self.qr_label.setText("缺少 qrcode 库\npip install qrcode[pil]")
            return
        self.qr_label.setText("正在获取二维码...")
        self.status_label.setText("")
        self.btn_refresh.setEnabled(False)
        self._worker = QRLoginWorker()
        self._worker.qrcode_ready.connect(self._on_qrcode_ready)
        self._worker.status_changed.connect(self._on_status_changed)
        self._worker.cookies_ready.connect(self._on_cookies_ready)
        self._worker.error_occurred.connect(self._on_error)
        self._worker.start()

    def _on_qrcode_ready(self, png_bytes, qrcode_key):
        pix = QPixmap()
        pix.loadFromData(png_bytes, "PNG")
        if not pix.isNull():
            scaled = pix.scaled(240, 240,
                                Qt.AspectRatioMode.KeepAspectRatio,
                                Qt.TransformationMode.SmoothTransformation)
            self.qr_label.setPixmap(scaled)
        self.btn_refresh.setEnabled(True)

    def _on_status_changed(self, code, message):
        color = "#666"
        if code == QR_SCANNED:
            color = "#0078D7"
        elif code == QR_EXPIRED:
            color = "#D32F2F"
        elif code == QR_LOGIN_SUCCESS:
            color = "#2E7D32"
        self.status_label.setText(message)
        self.status_label.setStyleSheet(f"color: {color}; font-size: 13px;")

    def _on_cookies_ready(self, cookies):
        self.login_success.emit(cookies)
        QTimer.singleShot(600, self.accept)

    def _on_error(self, err):
        self.status_label.setText(err)
        self.status_label.setStyleSheet("color: #D32F2F; font-size: 13px;")
        self.btn_refresh.setEnabled(True)

    def closeEvent(self, event):
        if self._worker:
            self._worker.cancel()
            self._worker.wait(1000)
            self._worker = None
        super().closeEvent(event)


# ============================================================
# 弹幕接收
# ============================================================
class DanmakuReceiver:
    def __init__(self, room_id, msg_queue, cookie_dict=None):
        self.room_id = room_id
        self.msg_queue = msg_queue
        self.cookie_dict = cookie_dict or {}
        self._thread = None
        self._loop = None
        self._stop_event = threading.Event()

    def start(self):
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=3)

    def _run(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._main())
        except Exception as e:
            log(f"[Receiver] 运行异常: {e}")
        finally:
            try:
                self._loop.close()
            except Exception:
                pass

    async def _main(self):
        handler = _DanmakuHandler(self.msg_queue)
        session = None
        try:
            try:
                import aiohttp
                session = aiohttp.ClientSession()
                if not self.cookie_dict.get("buvid3"):
                    await self._fetch_buvid(session)
                cookie_to_inject = {}
                for k in WANTED_COOKIES:
                    if self.cookie_dict.get(k):
                        cookie_to_inject[k] = self.cookie_dict[k]
                if cookie_to_inject:
                    session.cookie_jar.update_cookies(cookie_to_inject)
                    log(f"[Receiver] 已注入 Cookie: {list(cookie_to_inject.keys())}")
            except Exception as e:
                log(f"[Receiver] session 创建失败: {e}")

            sig_params = inspect.signature(BLiveClient.__init__).parameters
            kwargs = {}
            if "session" in sig_params and session is not None:
                kwargs["session"] = session
            sessdata = self.cookie_dict.get("SESSDATA", "")
            if "sessdata" in sig_params and sessdata:
                kwargs["sessdata"] = sessdata

            try:
                client = BLiveClient(self.room_id, **kwargs)
            except TypeError as te:
                log(f"[Receiver] 带参构造失败({te})，尝试无参")
                client = BLiveClient(self.room_id)

            client.set_handler(handler)
            client.start()
            log(f"[Receiver] 已连接直播间 {self.room_id}")

            self.msg_queue.put({
                "type": "danmaku",
                "uid": 0,
                "uname": "系统",
                "face": "",
                "content": f"链路已锚定直播间 {self.room_id}，此界与彼界的通路，就此贯通。",
                "timestamp": 0,
            })

            try:
                while not self._stop_event.is_set():
                    await asyncio.sleep(0.5)
            finally:
                try:
                    await client.stop()
                except Exception:
                    pass
        except Exception as e:
            log(f"[Receiver] 连接失败: {e}")
        finally:
            if session:
                try:
                    await session.close()
                except Exception:
                    pass

    async def _fetch_buvid(self, session):
        try:
            import aiohttp
            url = "https://api.bilibili.com/x/frontend/finger/spi"
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                              "AppleWebKit/537.36 (KHTML, like Gecko) "
                              "Chrome/120.0.0.0 Safari/537.36",
                "Referer": "https://www.bilibili.com/",
                "Origin": "https://www.bilibili.com",
            }
            timeout = aiohttp.ClientTimeout(total=10)
            async with session.get(url, headers=headers, timeout=timeout) as resp:
                if resp.status != 200:
                    return
                data = await resp.json()
                if data.get("code") == 0:
                    d = data.get("data", {})
                    cookies = {}
                    if d.get("b_3"):
                        cookies["buvid3"] = d["b_3"]
                    if d.get("b_4"):
                        cookies["buvid4"] = d["b_4"]
                    if cookies:
                        session.cookie_jar.update_cookies(cookies)
                        log("[Receiver] 已自动获取 buvid3/buvid4")
        except Exception as e:
            log(f"[Receiver] 自动获取 buvid 失败: {e}")


# ============================================================
# 弹幕 Handler —— 大表情 + 小表情（emots 字典）
# ============================================================
class _DanmakuHandler(BaseHandler):
    def __init__(self, msg_queue):
        super().__init__()
        self.msg_queue = msg_queue
        self._log_count = 0
        self._emoji_log_count = 0
        self._small_emoji_log = 0
        self._debug_log_count = 0
        self._last_command = None

    # ---- 捕获原始 command（blivedm 通过 handle(client, command) 分发消息）----
    def handle(self, client, command):
        self._last_command = command
        try:
            return super().handle(client, command)
        except Exception as e:
            log(f"[Handler] handle 异常: {e}")
            return None

    @staticmethod
    def _parse_emoticon_dict(eo):
        if eo is None:
            return {}
        if isinstance(eo, dict):
            return eo
        if isinstance(eo, str):
            try:
                return json.loads(eo)
            except Exception:
                return {}
        # 某些版本可能是对象/命名元组，取常用字段兜底
        if hasattr(eo, "url"):
            d = {}
            for k in ("url", "text", "emoticon_unique", "width", "height"):
                if hasattr(eo, k):
                    d[k] = getattr(eo, k)
            return d
        return {}

    @staticmethod
    def _normalize_url(url):
        if not url or not isinstance(url, str):
            return ""
        url = url.strip()
        if url.startswith("//"):
            url = "https:" + url
        if url.startswith("http://"):
            url = "https://" + url[len("http://"):]
        return url

    @staticmethod
    def _try_json(value):
        if isinstance(value, dict):
            return value
        if isinstance(value, str):
            try:
                return json.loads(value)
            except Exception:
                return None
        return None

    def _get_raw(self, message):
        # 1. 某些版本 message 上直接带 raw
        raw = getattr(message, "raw", None)
        if isinstance(raw, dict) and raw:
            return raw
        # 2. 在 handle() 里捕获的原始 command
        if isinstance(self._last_command, dict) and self._last_command:
            return self._last_command
        return None

    def _get_info0(self, raw):
        info = raw.get("info")
        if isinstance(info, list) and info:
            opt0 = info[0]
            if isinstance(opt0, list):
                return opt0
        return []

    def _extract_emoticons_map(self, message):
        """
        提取小表情映射 {表情名: URL}。
        不再写死 info[0][15]：info[0] 是列表，其中某个元素是
        - JSON 字符串（extra），内含 "emots" 字典；或
        - dict，其 "extra" 字段是 JSON 字符串，或直接含 "emots"。
        遍历整个列表，找到即解析。
        """
        result = {}
        raw = self._get_raw(message)
        if not raw:
            return result
        info0 = self._get_info0(raw)
        if not info0:
            return result

        for item in info0:
            extra_dict = None
            if isinstance(item, str):
                extra_dict = self._try_json(item)
            elif isinstance(item, dict):
                if isinstance(item.get("emots"), dict):
                    extra_dict = item
                else:
                    extra_dict = self._try_json(item.get("extra"))
            if not isinstance(extra_dict, dict):
                continue
            emots = extra_dict.get("emots")
            if not isinstance(emots, dict):
                continue
            for name, obj in emots.items():
                if isinstance(obj, dict):
                    url = self._normalize_url(obj.get("url", ""))
                    if url:
                        result[name] = url
        return result

    def _iter_emoticon_options(self, message):
        """依次尝试不同版本的大表情参数字段"""
        eo = getattr(message, "emoticon_options", None)
        if eo not in (None, "", {}):
            d = self._parse_emoticon_dict(eo)
            if d:
                yield d
        eo = getattr(message, "emoticon", None)
        if eo not in (None, "", {}):
            d = self._parse_emoticon_dict(eo)
            if d:
                yield d
        eod = getattr(message, "emoticon_options_dict", None)
        if isinstance(eod, dict) and eod:
            yield eod

    def _extract_emoji_url(self, message, content):
        """大表情（dm_type == 1）的 URL：直接取服务端下发的 url，不靠 emoticon_unique 猜"""
        for eo in self._iter_emoticon_options(message):
            url = self._normalize_url(eo.get("url", ""))
            if url:
                return url

        raw = self._get_raw(message)
        if isinstance(raw, dict):
            for key in ("emoticon_options", "emoticon", "emoticons"):
                d = self._parse_emoticon_dict(raw.get(key))
                if d:
                    url = self._normalize_url(d.get("url", ""))
                    if url:
                        return url
            # 遍历 info[0]，找到含 url 的表情参数 dict（不写死下标 13/15）
            for item in self._get_info0(raw):
                d = self._parse_emoticon_dict(item)
                if d:
                    url = self._normalize_url(d.get("url", ""))
                    if url:
                        return url

        for attr in ("emoji_img_url", "emoji_url", "emoticon_url"):
            v = getattr(message, attr, None)
            url = self._normalize_url(v)
            if url:
                return url

        return ""

    def _make_placeholder(self, message, content):
        if content and isinstance(content, str):
            c = content.strip()
            if c.startswith("[") and c.endswith("]") and len(c) > 2:
                return c
        for eo in self._iter_emoticon_options(message):
            name = eo.get("text") or eo.get("emoticon_unique") or ""
            if name:
                return f"[{name}]"
        raw = self._get_raw(message)
        if isinstance(raw, dict):
            for item in self._get_info0(raw):
                d = self._parse_emoticon_dict(item)
                name = d.get("text") or d.get("emoticon_unique") or ""
                if name:
                    return f"[{name}]"
        if content and isinstance(content, str):
            c = content.strip()
            if c and len(c) < 32:
                return f"[{c}]"
        return "[表情]"

    def _on_danmaku(self, client, message):
        try:
            # ---- 调试日志：定位字段到底落在哪（仅前 10 条弹幕打印）----
            if self._debug_log_count < 10:
                self._debug_log_count += 1
                try:
                    log(f"[Debug] blivedm 版本: {getattr(blivedm, '__version__', 'unknown')}")
                except Exception:
                    pass
                try:
                    log(f"[Debug] message.__dict__ = {getattr(message, '__dict__', None)!r}")
                except Exception as e:
                    log(f"[Debug] 读取 message.__dict__ 失败: {e}")
                try:
                    log(f"[Debug] emoticon_options = {getattr(message, 'emoticon_options', None)!r}")
                except Exception as e:
                    log(f"[Debug] 读取 emoticon_options 失败: {e}")
                try:
                    log(f"[Debug] raw = {getattr(message, 'raw', None)!r}")
                except Exception as e:
                    log(f"[Debug] 读取 raw 失败: {e}")
                try:
                    info_dump = self._last_command.get("info") if isinstance(self._last_command, dict) else None
                    log(f"[Debug] last_command.info = {str(info_dump)[:2000]!r}")
                except Exception:
                    pass

            uid = 0
            for attr in ("uid", "user_id", "mid"):
                v = getattr(message, attr, None)
                if v:
                    try:
                        uid = int(v)
                    except Exception:
                        uid = 0
                    break

            content = None
            for attr in ("content", "msg", "text"):
                v = getattr(message, attr, None)
                if v is not None:
                    content = v
                    break
            if content is None:
                content = ""

            uname = None
            for attr in ("uname", "user_name", "username", "nickname"):
                v = getattr(message, attr, None)
                if v and isinstance(v, str) and v.strip():
                    uname = v.strip()
                    break
            if not uname:
                uname = f"用户{uid}" if uid else "未知用户"

            face = None
            for attr in ("face", "uface", "user_face", "avatar"):
                v = getattr(message, attr, None)
                if v and isinstance(v, str):
                    if v.startswith("//"):
                        v = "https:" + v
                    face = v
                    break
            if not face:
                face = ""

            dm_type = getattr(message, "dm_type", 0)
            try:
                dm_type = int(dm_type)
            except Exception:
                dm_type = 0

            has_emoji_options = False
            for _ in self._iter_emoticon_options(message):
                has_emoji_options = True
                break

            is_emoji = (dm_type == 1) or has_emoji_options

            # 无论 dm_type 是什么，都尝试提取小表情映射
            # 因为小表情（文本里的 [藏狐]）在 dm_type == 0 时也会出现
            emoticons_map = self._extract_emoticons_map(message)

            emoji_url = ""
            emoji_placeholder = "[表情]"
            if is_emoji:
                emoji_url = self._extract_emoji_url(message, content)
                emoji_placeholder = self._make_placeholder(message, content)
                if self._emoji_log_count < 20:
                    self._emoji_log_count += 1
                    log(f"[Handler] 大表情: content={content!r} "
                        f"placeholder={emoji_placeholder!r} "
                        f"url={emoji_url!r} dm_type={dm_type}")

            if emoticons_map and self._small_emoji_log < 20:
                self._small_emoji_log += 1
                log(f"[Handler] 小表情映射: {list(emoticons_map.keys())} "
                    f"content={content!r}")

            if self._log_count < 20:
                self._log_count += 1
                log(f"[Handler] #{self._log_count}: uid={uid} uname={uname!r} "
                    f"face={'有' if face else '无'} dm_type={dm_type}")

            self.msg_queue.put({
                "type": "danmaku",
                "uid": uid, "uname": uname, "face": face,
                "content": content, "emoji_url": emoji_url,
                "emoji_placeholder": emoji_placeholder,
                "emoticons_map": emoticons_map,
                "dm_type": 1 if is_emoji else 0,
                "timestamp": getattr(message, "timestamp", 0),
                "color": getattr(message, "color", 0xFFFFFF),
            })
        except Exception as e:
            log(f"[Handler] 处理弹幕异常: {e}")


# ============================================================
# 表情管理（异步下载）
# ============================================================
class EmojiManager:
    def __init__(self, emoji_dir, config, on_ready=None):
        self.emoji_dir = Path(emoji_dir)
        self.emoji_dir.mkdir(parents=True, exist_ok=True)
        self.config = config
        self._lock = threading.Lock()
        self._downloading = set()
        self.on_ready = on_ready

    @staticmethod
    def _fname_for(emoji_url):
        return hashlib.md5(emoji_url.encode()).hexdigest() + ".png"

    def get_local_fname(self, emoji_url):
        if not emoji_url:
            return ""
        fname = self._fname_for(emoji_url)
        p = self.emoji_dir / "cache" / fname
        if p.exists() and p.stat().st_size > 0:
            return fname
        return ""

    def request_async(self, emoji_url):
        if not emoji_url:
            return ""
        cached = self.get_local_fname(emoji_url)
        if cached:
            return cached

        with self._lock:
            if emoji_url in self._downloading:
                return ""
            self._downloading.add(emoji_url)

        threading.Thread(
            target=self._do_download,
            args=(emoji_url,),
            daemon=True,
        ).start()
        return ""

    def _do_download(self, emoji_url):
        fname = self._fname_for(emoji_url)
        cache_dir = self.emoji_dir / "cache"
        local_path = cache_dir / fname
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            req = Request(emoji_url, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                              "AppleWebKit/537.36 (KHTML, like Gecko) "
                              "Chrome/120.0.0.0 Safari/537.36",
                "Referer": "https://live.bilibili.com/",
                "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            })
            data = urlopen(req, timeout=10).read()
            if not data:
                log(f"[表情] 空数据: {emoji_url}")
                return
            with open(local_path, "wb") as f:
                f.write(data)
            log(f"[表情] 下载成功: {fname} ({len(data)} bytes)")

            if self.on_ready:
                try:
                    self.on_ready(emoji_url, fname)
                except Exception as e:
                    log(f"[表情] on_ready 回调异常: {e}")
        except HTTPError as e:
            log(f"[表情] HTTP {e.code}: {emoji_url}")
        except Exception as e:
            log(f"[表情] 下载失败: {e} <- {emoji_url}")
        finally:
            with self._lock:
                self._downloading.discard(emoji_url)


# ============================================================
# WebSocket 广播
# ============================================================
class WebSocketBroadcaster:
    def __init__(self, port=12451):
        self.port = port
        self.clients = set()
        self._loop = None
        self._thread = None
        self._queue = queue.Queue()
        self._running = False
        self._latest_config = None

    def start(self):
        if not HAS_WEBSOCKETS:
            log("[WS] websockets 未安装")
            return
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._serve())
        except Exception as e:
            log(f"[WS] 服务器异常: {e}")
            self._running = False
        finally:
            try:
                self._loop.close()
            except Exception:
                pass

    async def _serve(self):
        serve_kwargs = {}
        try:
            serve_kwargs["max_size"] = 100 * 1024 * 1024
        except Exception:
            pass

        async def handler(websocket, *args):
            self.clients.add(websocket)
            remote = getattr(websocket, "remote_address", "unknown")
            log(f"[WS] 浏览器已连接: {remote}，客户端数: {len(self.clients)}")
            try:
                welcome = json.dumps({
                    "type": "danmaku",
                    "uid": 0,
                    "uname": "系统",
                    "face": "",
                    "content": "链路接驳完毕，弹幕已就绪",
                    "emoji_url": "",
                }, ensure_ascii=False)
                await websocket.send(welcome)

                if self._latest_config:
                    config_msg = json.dumps({
                        "type": "config",
                        "config": self._latest_config,
                    }, ensure_ascii=False)
                    await websocket.send(config_msg)

                async for _ in websocket:
                    pass
            except Exception as e:
                log(f"[WS] 客户端处理异常: {e}")
            finally:
                self.clients.discard(websocket)
                log(f"[WS] 浏览器已断开，剩余: {len(self.clients)}")

        try:
            async with websockets.serve(handler, "0.0.0.0", self.port, **serve_kwargs):
                log(f"[WS] WebSocket 服务器运行在 ws://localhost:{self.port}")
                while self._running:
                    try:
                        data = await asyncio.get_running_loop().run_in_executor(
                            None, self._queue.get, True, 0.2
                        )
                    except queue.Empty:
                        continue
                    if not data:
                        continue
                    msg = json.dumps(data, ensure_ascii=False)
                    dead = []
                    for ws in list(self.clients):
                        try:
                            await ws.send(msg)
                        except Exception:
                            dead.append(ws)
                    for ws in dead:
                        self.clients.discard(ws)
        except OSError as e:
            log(f"[WS] 端口 {self.port} 无法绑定: {e}")
            self._running = False
        except Exception as e:
            log(f"[WS] 服务异常: {e}")
            self._running = False

    def broadcast(self, data):
        if self._running:
            self._queue.put(data)

    def broadcast_emoji_ready(self, emoji_key, emoji_local_url):
        if not self._running:
            return
        self._queue.put({
            "type": "emoji_ready",
            "emoji_key": emoji_key,
            "emoji_local_url": emoji_local_url,
        })

    def broadcast_config(self, config):
        self._latest_config = config
        if not self._running:
            return
        style_keys = [
            "font_family", "font_size", "font_weight", "text_opacity",
            "text_color", "uid_color",
            "danmaku_max_width",
            "layout_mode",
            "entry_animation",
            "bubble_skin", "bubble_color", "bubble_opacity",
            "bubble_radius", "bubble_padding",
            "custom_skin_fname", "custom_skin_opacity", "custom_skin_mode",
            "glow_enabled", "glow_color", "glow_intensity", "glow_radius",
            "shadow_enabled", "shadow_color", "shadow_intensity",
            "shadow_offset_x", "shadow_offset_y",
            "stroke_enabled", "stroke_color", "stroke_intensity",
            "show_avatar", "avatar_size", "show_uid",
            "max_danmaku", "opacity", "line_spacing",
            "emoji_size",
        ]
        style_config = {k: config.get(k) for k in style_keys}
        fp = config.get("font_path", "")
        style_config["has_custom_font"] = bool(fp and os.path.exists(fp))
        self._queue.put({"type": "config", "config": style_config})

    def stop(self):
        self._running = False
        if self._thread:
            self._thread.join(timeout=2)


# ============================================================
# HTTP 服务器 + HTML 页面
# ============================================================
HTML_PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>MakuWeave</title>
<style id="font-face-style">/* FONT_FACE_CSS_PLACEHOLDER */</style>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  html, body {
    background: transparent;
    font-family: 'Microsoft YaHei', sans-serif;
    overflow: hidden;
    height: 100%;
    width: 100%;
  }
  #danmaku-container {
    position: fixed; bottom: 0; left: 0; right: 0;
    height: 100vh; overflow: hidden; pointer-events: none;
  }
  .danmaku-item {
    position: absolute;
    left: 10px;
    display: block;
    white-space: normal;
    will-change: bottom, opacity, transform;
    max-width: calc(100vw - 30px);
  }
  .danmaku-item .row-top {
    display: flex; align-items: center;
    gap: 6px; white-space: nowrap; max-width: 100%;
  }
  .danmaku-item .row-bottom {
    display: flex; align-items: flex-start; max-width: 100%;
  }
  .danmaku-item .row-horizontal {
    display: block;
    overflow: hidden;
    white-space: normal;
    word-break: break-word;
    overflow-wrap: anywhere;
    text-align: left;
    line-height: 1.35;
  }
  .danmaku-item .row-horizontal img.avatar {
    float: left;
    width: 32px; height: 32px;
    border-radius: 50%;
    margin-right: 6px;
    margin-bottom: 2px;
    display: block;
    object-fit: cover;
  }
  .danmaku-item .row-horizontal .uname {
    display: inline;
    white-space: normal;
    word-break: keep-all;
  }
  .danmaku-item .row-horizontal .content {
    display: inline;
    white-space: normal;
    word-break: break-word;
    overflow-wrap: anywhere;
  }
  .danmaku-item .row-horizontal-wrap {
    display: flex; align-items: flex-start;
    gap: 8px; max-width: 100%;
  }
  .danmaku-item .col-right {
    display: flex; flex-direction: column;
    align-items: flex-start; gap: 2px; min-width: 0;
  }
  .danmaku-item img.avatar {
    width: 32px; height: 32px; border-radius: 50%;
    flex-shrink: 0; display: block; object-fit: cover;
  }
  .danmaku-item .row-horizontal-wrap img.avatar {
    align-self: flex-start;
  }
  .danmaku-item .uname {
    font-size: 24px; color: #FFFFFF;
    font-weight: normal; white-space: nowrap;
    flex-shrink: 0; line-height: 1.25;
  }
  .danmaku-item .content {
    font-size: 24px; color: #FFFFFF;
    font-weight: normal;
    line-height: 1.25;
  }
  .danmaku-item .content img { height: 28px; vertical-align: middle; }
  .danmaku-item .emoji-content {
    height: 32px;
    vertical-align: middle;
    flex-shrink: 0;
    display: inline-block;
  }
  .danmaku-item .emoticon-inline {
    height: 28px;
    vertical-align: middle;
    display: inline-block;
    margin: 0 1px;
  }
  .danmaku-item .emoji-placeholder {
    display: inline-block;
    vertical-align: middle;
    line-height: 1.25;
  }
  .danmaku-item.removing {
    opacity: 0 !important;
    transform: translateY(-20px);
    transition: opacity 0.3s ease-out, transform 0.3s ease-out !important;
  }
  @keyframes anim-slide-up {
    from { opacity: 0; transform: translateY(30px); }
    to   { opacity: 1; transform: translateY(0); }
  }
  @keyframes anim-fade-in {
    from { opacity: 0; }
    to   { opacity: 1; }
  }
  @keyframes anim-slide-left {
    from { opacity: 0; transform: translateX(80px); }
    to   { opacity: 1; transform: translateX(0); }
  }
  @keyframes anim-bounce {
    0%   { opacity: 0; transform: translateY(-50px); }
    55%  { opacity: 1; transform: translateY(10px); }
    75%  { transform: translateY(-5px); }
    100% { transform: translateY(0); }
  }
  @keyframes anim-zoom-in {
    from { opacity: 0; transform: scale(0.5); }
    to   { opacity: 1; transform: scale(1); }
  }
</style>
</head>
<body>
<div id="danmaku-container"></div>
<script>
(function(){
  var WS_PORT = __WS_PORT__;
  var ITEM_HEIGHT = __ITEM_HEIGHT__;
  var MAX_ITEMS = __MAX_ITEMS__;
  var HAS_INLINE_FONT = __HAS_INLINE_FONT__;

  var CUSTOM_FONT_FAMILY = 'BiliDanmakuCustomFont';

  var styleConfig = {
    font_family: 'Microsoft YaHei',
    font_size: 24,
    font_weight: 400,
    text_opacity: 1.0,
    text_color: '#FFFFFF',
    uid_color: '#FFFFFF',
    danmaku_max_width: 0,
    layout_mode: 'horizontal',
    entry_animation: 'slide_up',
    bubble_skin: 'none',
    bubble_color: '#000000',
    bubble_opacity: 0.45,
    bubble_radius: 12,
    bubble_padding: 8,
    custom_skin_fname: '',
    custom_skin_opacity: 1.0,
    custom_skin_mode: 'nine_slice',
    glow_enabled: true,
    glow_color: '#00FFFF',
    glow_intensity: 1.0,
    glow_radius: 6,
    shadow_enabled: true,
    shadow_color: '#000000',
    shadow_intensity: 0.8,
    shadow_offset_x: 2,
    shadow_offset_y: 2,
    stroke_enabled: true,
    stroke_color: '#000000',
    stroke_intensity: 1.0,
    show_avatar: true,
    avatar_size: 32,
    show_uid: true,
    max_danmaku: 20,
    line_spacing: 6,
    emoji_size: 32
  };

  var container = document.getElementById('danmaku-container');
  var items = [];

  function applyStyles() {
    var c = styleConfig;
    var to = c.text_opacity !== undefined ? c.text_opacity : 1.0;
    var useCustom = HAS_INLINE_FONT || c.has_custom_font;
    var finalFontFamily = useCustom
      ? '"' + CUSTOM_FONT_FAMILY + '", "Microsoft YaHei", sans-serif'
      : '"' + (c.font_family || 'Microsoft YaHei') + '", "Microsoft YaHei", sans-serif';

    var textShadowParts = [];
    if (c.glow_enabled) {
      var gr = c.glow_radius || 6;
      textShadowParts.push('0 0 ' + gr + 'px ' + hexToRgba(c.glow_color, to));
      textShadowParts.push('0 0 ' + (gr * 2) + 'px ' + hexToRgba(c.glow_color, to));
    }
    if (c.shadow_enabled) {
      var sx = c.shadow_offset_x !== undefined ? c.shadow_offset_x : 2;
      var sy = c.shadow_offset_y !== undefined ? c.shadow_offset_y : 2;
      var sAlpha = (c.shadow_intensity !== undefined ? c.shadow_intensity : 0.8) * to;
      textShadowParts.push(sx + 'px ' + sy + 'px 4px ' + hexToRgba(c.shadow_color, sAlpha));
    }
    var textShadow = textShadowParts.length > 0 ? textShadowParts.join(', ') : 'none';

    var strokeCss = 'none';
    if (c.stroke_enabled) {
      var sw = Math.max(1, (c.stroke_intensity || 1) * 2);
      strokeCss = sw + 'px ' + hexToRgba(c.stroke_color, to);
    }

    var fsize = c.font_size || 24;
    var fweight = c.font_weight || 400;
    var asize = c.avatar_size || 32;
    var emojiSize = c.emoji_size || 32;

    var textColor = hexToRgba(c.text_color || '#FFFFFF', to);
    var uidColor = hexToRgba(c.uid_color || '#FFFFFF', to);

    var commonStyle = ''
      + '  font-family: ' + finalFontFamily + ';'
      + '  font-size: ' + fsize + 'px;'
      + '  font-weight: ' + fweight + ';'
      + '  text-shadow: ' + textShadow + ';'
      + '  -webkit-text-stroke: ' + strokeCss + ';';

    var maxW = c.danmaku_max_width || 0;
    var itemExtraStyle = '';
    var contentExtraStyle = '';
    if (maxW > 0 && maxW <= 100) {
      itemExtraStyle = '  max-width: ' + maxW + 'vw;\n';
    }
    contentExtraStyle = '  white-space: normal;\n'
                      + '  word-break: break-word;\n'
                      + '  overflow-wrap: anywhere;\n';

    var anim = c.entry_animation || 'slide_up';
    var animStyle = '';
    if (anim && anim !== 'none') {
      var animName = 'anim-' + anim.replace(/_/g, '-');
      animStyle = '  animation: ' + animName + ' 0.4s ease-out both;\n';
    }

    var skin = c.bubble_skin || 'none';
    var skinStyle = '';
    var customSkinCss = '';
    if (skin === 'custom_image' && c.custom_skin_fname) {
      var skinUrl = '/skin/' + c.custom_skin_fname;
      var skinOpacity = (c.custom_skin_opacity !== undefined)
                        ? c.custom_skin_opacity : 1.0;
      var radius = c.bubble_radius || 12;
      var padding = c.bubble_padding || 8;
      var skinMode = c.custom_skin_mode || 'nine_slice';

      if (skinMode === 'nine_slice') {
        // 九宫格拉伸：border-image 让四角不变形，仅中间与边缘拉伸
        var borderW = Math.max(10, Math.round(radius * 1.5));
        var innerPad = padding + borderW;
        customSkinCss = ''
          + '.danmaku-item.custom-skin {\n'
          + '  isolation: isolate;\n'
          + '  padding: ' + innerPad + 'px ' + (innerPad + 6) + 'px;\n'
          + '}\n'
          + '.danmaku-item.custom-skin::before {\n'
          + '  content: "";\n'
          + '  position: absolute;\n'
          + '  top: 0; left: 0; right: 0; bottom: 0;\n'
          + '  border-style: solid;\n'
          + '  border-width: ' + borderW + 'px;\n'
          + '  border-image-source: url("' + skinUrl + '");\n'
          + '  border-image-slice: 30% fill;\n'
          + '  border-image-width: ' + borderW + 'px;\n'
          + '  border-image-repeat: stretch;\n'
          + '  opacity: ' + skinOpacity + ';\n'
          + '  pointer-events: none;\n'
          + '  z-index: 0;\n'
          + '}\n'
          + '.danmaku-item.custom-skin > * {\n'
          + '  position: relative;\n'
          + '  z-index: 1;\n'
          + '}\n';
      } else {
        var bgRepeat = 'no-repeat';
        var bgSize = '100% 100%';
        if (skinMode === 'tile') {
          bgRepeat = 'repeat';
          bgSize = 'auto';
        } else if (skinMode === 'fit') {
          bgRepeat = 'no-repeat';
          bgSize = 'contain';
        }
        customSkinCss = ''
          + '.danmaku-item.custom-skin {\n'
          + '  isolation: isolate;\n'
          + '  padding: ' + padding + 'px ' + (padding + 6) + 'px;\n'
          + '  border-radius: ' + radius + 'px;\n'
          + '}\n'
          + '.danmaku-item.custom-skin::before {\n'
          + '  content: "";\n'
          + '  position: absolute;\n'
          + '  top: 0; left: 0; right: 0; bottom: 0;\n'
          + '  background-image: url("' + skinUrl + '");\n'
          + '  background-repeat: ' + bgRepeat + ';\n'
          + '  background-size: ' + bgSize + ';\n'
          + '  background-position: center;\n'
          + '  opacity: ' + skinOpacity + ';\n'
          + '  border-radius: inherit;\n'
          + '  pointer-events: none;\n'
          + '  z-index: 0;\n'
          + '}\n'
          + '.danmaku-item.custom-skin > * {\n'
          + '  position: relative;\n'
          + '  z-index: 1;\n'
          + '}\n';
      }
    } else if (skin === 'shadow' || skin === 'glass') {
      var bgColor = hexToRgba(c.bubble_color || '#000000',
                              c.bubble_opacity !== undefined ? c.bubble_opacity : 0.45);
      var radius2 = c.bubble_radius || 12;
      var padding2 = c.bubble_padding || 8;
      skinStyle = ''
        + '  background: ' + bgColor + ';\n'
        + '  border-radius: ' + radius2 + 'px;\n'
        + '  padding: ' + padding2 + 'px ' + (padding2 + 6) + 'px;\n';
      if (skin === 'shadow') {
        skinStyle += '  box-shadow: 0 4px 12px rgba(0,0,0,0.45);\n';
      } else if (skin === 'glass') {
        skinStyle += '  backdrop-filter: blur(10px);\n'
                  + '  -webkit-backdrop-filter: blur(10px);\n'
                  + '  border: 1px solid rgba(255,255,255,0.18);\n';
      }
    }

    var css = ''
      + '.danmaku-item {' + itemExtraStyle + animStyle + skinStyle + '}'
      + '.danmaku-item .content {' + commonStyle
      + contentExtraStyle + '  color: ' + textColor + ';}'
      + '.danmaku-item .uname {' + commonStyle + '  color: ' + uidColor + ';}'
      + '.danmaku-item .emoji-placeholder {' + commonStyle + '  color: ' + textColor + ';}'
      + '.danmaku-item img.avatar {'
      + '  width: ' + asize + 'px;'
      + '  height: ' + asize + 'px;'
      + '  border-radius: 50%;'
      + '}'
      + '.danmaku-item .emoji-content {'
      + '  height: ' + emojiSize + 'px;'
      + '  opacity: ' + to + ';'
      + '}'
      + customSkinCss;

    var old = document.getElementById('danmaku-dynamic-style');
    if (old) old.remove();
    var el = document.createElement('style');
    el.id = 'danmaku-dynamic-style';
    el.textContent = css;
    document.head.appendChild(el);

    var fontH = fsize + 12;
    var avatarH = c.show_avatar !== false ? asize : 0;
    ITEM_HEIGHT = Math.max(fontH, avatarH) + (c.line_spacing || 6);
    MAX_ITEMS = c.max_danmaku || 20;
    layoutItems();
  }

  function hexToRgba(hex, alpha) {
    if (!hex) return 'rgba(0,0,0,' + (alpha !== undefined ? alpha : 0.8) + ')';
    hex = String(hex).replace('#', '');
    if (hex.length === 3) hex = hex[0]+hex[0]+hex[1]+hex[1]+hex[2]+hex[2];
    if (hex.length !== 6) return 'rgba(0,0,0,' + (alpha !== undefined ? alpha : 0.8) + ')';
    var r = parseInt(hex.substring(0,2), 16);
    var g = parseInt(hex.substring(2,4), 16);
    var b = parseInt(hex.substring(4,6), 16);
    var a = (alpha !== undefined) ? alpha : 0.8;
    return 'rgba(' + r + ',' + g + ',' + b + ',' + a + ')';
  }

  function isEnabled(v, defaultVal) {
    if (v === undefined || v === null) return defaultVal;
    if (v === false || v === 0 || v === 'false' || v === '0' || v === '') return false;
    return true;
  }

  function escapeHtml(s) {
    return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
  }

  function escapeAttr(s) {
    return String(s).replace(/\\/g, '\\\\').replace(/"/g, '\\"');
  }

  setTimeout(function connect() {
    var ws;
    try {
      ws = new WebSocket('ws://localhost:' + WS_PORT);
    } catch (e) {
      setTimeout(connect, 3000);
      return;
    }
    ws.onopen = function() { applyStyles(); };
    ws.onmessage = function(e) {
      try {
        var data = JSON.parse(e.data);
        if (data.type === 'danmaku') addDanmaku(data);
        else if (data.type === 'config') {
          styleConfig = Object.assign(styleConfig, data.config);
          applyStyles();
        }
        else if (data.type === 'emoji_ready') {
          applyEmojiReady(data.emoji_key, data.emoji_local_url);
        }
      } catch(err) { console.error('[Danmaku] 解析失败:', err); }
    };
    ws.onclose = function() { setTimeout(connect, 3000); };
    ws.onerror = function() { try { ws.close(); } catch(e) {} };
  }, 300);

  function buildAvatar(faceUrl) {
    var img = document.createElement('img');
    img.className = 'avatar';
    img.src = faceUrl;
    img.alt = '';
    img.referrerPolicy = 'no-referrer';
    img.crossOrigin = 'anonymous';
    img.onerror = function() { this.remove(); };
    return img;
  }

  function buildUname(uname) {
    var el = document.createElement('span');
    el.className = 'uname';
    el.textContent = uname + '：';
    return el;
  }

  function buildContent(data) {
    var dmType = data.dm_type || 0;
    if (dmType === 1) {
      // 大表情
      var emojiLocalUrl = (data.emoji_local_url || '').trim();
      var emojiUrl = (data.emoji_url || '').trim();
      var emojiKey = (data.emoji_key || '').trim();
      var placeholder = (data.emoji_placeholder || '[表情]').trim();

      if (emojiLocalUrl || emojiUrl) {
        var img = document.createElement('img');
        img.className = 'emoji-content';
        img.src = emojiLocalUrl || emojiUrl;
        img.alt = placeholder;
        img.referrerPolicy = 'no-referrer';
        img.crossOrigin = 'anonymous';
        img.setAttribute('data-emoji-key', emojiKey);
        img.onerror = function() {
          var span = document.createElement('span');
          span.className = 'emoji-placeholder';
          span.setAttribute('data-emoji-key', emojiKey);
          span.textContent = placeholder;
          if (this.parentNode) this.parentNode.replaceChild(span, this);
        };
        return img;
      } else {
        var ph = document.createElement('span');
        ph.className = 'emoji-placeholder';
        ph.setAttribute('data-emoji-key', emojiKey);
        ph.textContent = placeholder;
        return ph;
      }
    }
    // 文本弹幕（含小表情）
    var span = document.createElement('span');
    span.className = 'content';
    var content = data.content || '';
    var emoticons = data.emoticons || {};
    var hasEmoticons = Object.keys(emoticons).length > 0;

    if (!hasEmoticons) {
      // 没有小表情，直接纯文本
      span.textContent = content;
      return span;
    }

    // 有小表情：用正则切分 [表情名] 和普通文本
    var parts = content.split(/(\[[^\]]+\])/g);
    for (var i = 0; i < parts.length; i++) {
      var part = parts[i];
      if (!part) continue;
      if (part.charAt(0) === '[' && part.charAt(part.length - 1) === ']') {
        var innerName = part.slice(1, -1);
        var url = emoticons[innerName] || emoticons[part];
        if (url) {
          var img2 = document.createElement('img');
          img2.className = 'emoticon-inline';
          img2.src = url;
          img2.alt = part;
          img2.referrerPolicy = 'no-referrer';
          img2.crossOrigin = 'anonymous';
          img2.onerror = function() {
            // 加载失败时回退成文本
            var t = document.createTextNode(this.alt || '[表情]');
            if (this.parentNode) this.parentNode.replaceChild(t, this);
          };
          span.appendChild(img2);
          continue;
        }
      }
      span.appendChild(document.createTextNode(part));
    }
    return span;
  }

  function applyEmojiReady(emojiKey, emojiLocalUrl) {
    if (!emojiKey || !emojiLocalUrl) return;
    var keyAttr = escapeAttr(emojiKey);
    var placeholders = container.querySelectorAll(
      '.emoji-placeholder[data-emoji-key="' + keyAttr + '"]'
    );
    placeholders.forEach(function(ph) {
      var text = ph.textContent || '[表情]';
      var img = document.createElement('img');
      img.className = 'emoji-content';
      img.src = emojiLocalUrl;
      img.alt = text;
      img.referrerPolicy = 'no-referrer';
      img.crossOrigin = 'anonymous';
      img.setAttribute('data-emoji-key', emojiKey);
      img.onerror = function() {
        var span = document.createElement('span');
        span.className = 'emoji-placeholder';
        span.setAttribute('data-emoji-key', emojiKey);
        span.textContent = text;
        if (this.parentNode) this.parentNode.replaceChild(span, this);
      };
      if (ph.parentNode) ph.parentNode.replaceChild(img, ph);
    });
    var imgs = container.querySelectorAll(
      'img.emoji-content[data-emoji-key="' + keyAttr + '"]'
    );
    imgs.forEach(function(img) {
      if (!img.src || img.src.indexOf(emojiLocalUrl) === -1) {
        img.src = emojiLocalUrl;
      }
    });
  }

  function addDanmaku(data) {
    var el = document.createElement('div');
    el.className = 'danmaku-item';

    if (styleConfig.bubble_skin === 'custom_image'
        && styleConfig.custom_skin_fname) {
      el.classList.add('custom-skin');
    }

    var showAvatar = isEnabled(styleConfig.show_avatar, true);
    var showUid = isEnabled(styleConfig.show_uid, true);
    var faceUrl = (data.face || '').trim();
    var uname = (data.uname || '').trim();
    if (!uname) {
      if (data.uid && data.uid > 0) uname = '用户' + data.uid;
      else uname = '未知用户';
    }

    var layoutMode = styleConfig.layout_mode || 'horizontal';
    var hasAvatar = showAvatar && faceUrl;
    var contentEl = buildContent(data);

    if (layoutMode === 'horizontal') {
      var row = document.createElement('div');
      row.className = 'row-horizontal';
      if (hasAvatar) row.appendChild(buildAvatar(faceUrl));
      if (showUid) row.appendChild(buildUname(uname));
      row.appendChild(contentEl);
      el.appendChild(row);

    } else if (layoutMode === 'content_top') {
      var rowTop = document.createElement('div');
      rowTop.className = 'row-bottom';
      rowTop.appendChild(contentEl);

      var rowBottom = document.createElement('div');
      rowBottom.className = 'row-top';
      if (hasAvatar) rowBottom.appendChild(buildAvatar(faceUrl));
      if (showUid) rowBottom.appendChild(buildUname(uname));

      el.appendChild(rowTop);
      el.appendChild(rowBottom);

    } else if (layoutMode === 'avatar_top') {
      var rowT = document.createElement('div');
      rowT.className = 'row-top';
      if (hasAvatar) rowT.appendChild(buildAvatar(faceUrl));
      if (showUid) rowT.appendChild(buildUname(uname));

      var rowB = document.createElement('div');
      rowB.className = 'row-bottom';
      rowB.appendChild(contentEl);

      el.appendChild(rowT);
      el.appendChild(rowB);

    } else {
      var rowWrap = document.createElement('div');
      rowWrap.className = 'row-horizontal-wrap';
      if (hasAvatar) rowWrap.appendChild(buildAvatar(faceUrl));

      var rightCol = document.createElement('div');
      rightCol.className = 'col-right';

      if (showUid) {
        var unameRow = document.createElement('div');
        unameRow.className = 'row-top';
        unameRow.appendChild(buildUname(uname));
        rightCol.appendChild(unameRow);
      }

      var contentRow = document.createElement('div');
      contentRow.className = 'row-bottom';
      contentRow.appendChild(contentEl);
      rightCol.appendChild(contentRow);

      rowWrap.appendChild(rightCol);
      el.appendChild(rowWrap);
    }

    el.style.bottom = '-' + (ITEM_HEIGHT + 20) + 'px';
    el.style.opacity = '1';
    container.appendChild(el);
    void el.offsetHeight;

    items.push(el);
    if (items.length > MAX_ITEMS) {
      var oldItem = items.shift();
      oldItem.classList.add('removing');
      setTimeout(function() {
        if (oldItem && oldItem.parentNode) oldItem.parentNode.removeChild(oldItem);
      }, 350);
    }
    layoutItems();
  }

  function layoutItems() {
    var n = items.length;
    var cumulative = 0;
    for (var i = n - 1; i >= 0; i--) {
      var el = items[i];
      el.style.bottom = cumulative + 'px';
      var h = el.offsetHeight || ITEM_HEIGHT;
      var gap = (styleConfig.line_spacing || 6);
      cumulative += Math.max(ITEM_HEIGHT, h + gap);
    }
  }

  applyStyles();
})();
</script>
</body>
</html>
"""


class HttpServer:
    def __init__(self, port=12450, ws_port=12451,
                 item_height=44, max_items=20, font_path=None,
                 font_source="system", system_font_name="Microsoft YaHei",
                 emoji_cache_dir=None, skin_dir=None):
        self.port = port
        self.ws_port = ws_port
        self.item_height = item_height
        self.max_items = max_items
        self.font_path = font_path
        self.font_source = font_source
        self.system_font_name = system_font_name
        self.emoji_cache_dir = emoji_cache_dir or EMOJI_CACHE_DIR
        self.skin_dir = skin_dir or SKINS_DIR
        self._subset_woff2_path = None
        self._thread = None
        self._running = False
        self._server = None
        self._lock = threading.Lock()

    def set_font_config(self, font_source, font_path, system_font_name):
        with self._lock:
            self.font_source = font_source
            self.system_font_name = system_font_name
            self.font_path = font_path

            if font_source == "file" and font_path and os.path.exists(font_path):
                woff2_path, size = prepare_subset_woff2(font_path, CUSTOM_FONT_FAMILY)
                self._subset_woff2_path = woff2_path
                if woff2_path:
                    log(f"[HTTP] /font 已就绪: {size // 1024} KB WOFF2")
                else:
                    log("[HTTP] 字体子集化失败，/font 将返回 404")
            else:
                self._subset_woff2_path = None

    def _build_page(self):
        with self._lock:
            has_font_file = bool(self._subset_woff2_path)
            font_source = self.font_source
            system_font_name = self.system_font_name

        font_css = build_page_font_css(
            font_source, system_font_name, has_font_file
        )
        has_custom = bool(font_css)

        page = (HTML_PAGE
                .replace("__WS_PORT__", str(self.ws_port))
                .replace("__ITEM_HEIGHT__", str(self.item_height))
                .replace("__MAX_ITEMS__", str(self.max_items))
                .replace("__HAS_INLINE_FONT__", "true" if has_custom else "false")
                .replace("/* FONT_FACE_CSS_PLACEHOLDER */", font_css))
        return page

    def start(self):
        self.set_font_config(self.font_source, self.font_path, self.system_font_name)
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        try:
            from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
        except ImportError:
            from http.server import HTTPServer as ThreadingHTTPServer, BaseHTTPRequestHandler

        port = self.port
        outer_self = self

        class Handler(BaseHTTPRequestHandler):
            def _send_cors_headers(self):
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods",
                                 "GET, HEAD, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "*")
                self.send_header("Cross-Origin-Resource-Policy", "cross-origin")
                self.send_header("Timing-Allow-Origin", "*")

            def _send_file(self, file_path, default_mime="application/octet-stream"):
                try:
                    with open(file_path, 'rb') as f:
                        data = f.read()
                    mime, _ = mimetypes.guess_type(file_path)
                    if not mime:
                        mime = default_mime
                    self.send_response(200)
                    self.send_header("Content-Type", mime)
                    self._send_cors_headers()
                    self.send_header(
                        "Cache-Control",
                        "public, max-age=31536000, immutable"
                    )
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except Exception as e:
                    self.send_response(500)
                    self._send_cors_headers()
                    self.end_headers()
                    self.wfile.write(str(e).encode("utf-8"))

            def do_OPTIONS(self):
                self.send_response(204)
                self._send_cors_headers()
                self.send_header("Access-Control-Max-Age", "86400")
                self.end_headers()

            def do_HEAD(self):
                path = self.path.split('?', 1)[0]
                if path == '/font':
                    with outer_self._lock:
                        woff2_path = outer_self._subset_woff2_path
                    if woff2_path and os.path.exists(woff2_path):
                        size = os.path.getsize(woff2_path)
                        self.send_response(200)
                        self.send_header("Content-Type", "font/woff2")
                        self._send_cors_headers()
                        self.send_header("Content-Length", str(size))
                        self.end_headers()
                    else:
                        self.send_response(404)
                        self._send_cors_headers()
                        self.end_headers()
                    return
                self.do_GET()

            def do_GET(self):
                path = self.path.split('?', 1)[0]

                if path == '/font':
                    with outer_self._lock:
                        woff2_path = outer_self._subset_woff2_path
                    if woff2_path and os.path.exists(woff2_path):
                        self._send_file(woff2_path, "font/woff2")
                    else:
                        self.send_response(404)
                        self._send_cors_headers()
                        self.end_headers()
                        self.wfile.write(b"Font not prepared")
                    return

                if path.startswith('/emoji/'):
                    fname = os.path.basename(path[len('/emoji/'):])
                    if not fname:
                        self.send_response(404)
                        self._send_cors_headers()
                        self.end_headers()
                        return
                    file_path = os.path.join(outer_self.emoji_cache_dir, fname)
                    if os.path.exists(file_path) and os.path.isfile(file_path):
                        self._send_file(file_path, "image/png")
                    else:
                        self.send_response(404)
                        self._send_cors_headers()
                        self.end_headers()
                        self.wfile.write(b"Emoji not found")
                    return

                if path.startswith('/skin/'):
                    fname = os.path.basename(path[len('/skin/'):])
                    if not fname:
                        self.send_response(404)
                        self._send_cors_headers()
                        self.end_headers()
                        return
                    file_path = os.path.join(outer_self.skin_dir, fname)
                    if os.path.exists(file_path) and os.path.isfile(file_path):
                        self._send_file(file_path, "image/png")
                    else:
                        self.send_response(404)
                        self._send_cors_headers()
                        self.end_headers()
                        self.wfile.write(b"Skin not found")
                    return

                page = outer_self._build_page()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self._send_cors_headers()
                self.send_header("Cache-Control",
                                 "no-store, no-cache, must-revalidate")
                self.end_headers()
                self.wfile.write(page.encode("utf-8"))

            def log_message(self, format, *args):
                pass

        try:
            server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
            server.timeout = 0.5
            server.daemon_threads = True
            self._server = server
            log(f"[HTTP] 弹幕页: http://localhost:{port}")
            while self._running:
                try:
                    server.handle_request()
                except Exception:
                    pass
        except OSError as e:
            log(f"[HTTP] 端口 {port} 无法绑定: {e}")
            self._running = False
        except Exception as e:
            log(f"[HTTP] 服务器异常: {e}")
            self._running = False

    def stop(self):
        self._running = False
        if self._server:
            try:
                self._server.server_close()
            except Exception:
                pass
        if self._thread:
            self._thread.join(timeout=2)


# ============================================================
# 配置对话框
# ============================================================
class ConfigDialog(QDialog):
    config_saved = pyqtSignal(dict)
    fingerprint_saved = pyqtSignal(dict)

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = copy.deepcopy(config)
        self.setWindowTitle("MakuWeave设置")

        self.resize(600, 800)
        self.setMinimumSize(560, 640)
        self.setStyleSheet(DIALOG_STYLE)

        self.setWindowFlags(
            Qt.WindowType.Window |
            Qt.WindowType.WindowMinimizeButtonHint |
            Qt.WindowType.WindowMaximizeButtonHint |
            Qt.WindowType.WindowCloseButtonHint
        )
        self._build_ui()
        for line in LOGGER.buffer:
            self.status_text.append(line)
        LOGGER.add_callback(self._append_log)

    def _append_log(self, line):
        self.status_text.append(line)
        sb = self.status_text.verticalScrollBar()
        sb.setValue(sb.maximum())

    def closeEvent(self, event):
        LOGGER.remove_callback(self._append_log)
        super().closeEvent(event)

    def _update_login_status_label(self):
        sess = self.config.get("bili_sessdata", "")
        jct = self.config.get("bili_jct", "")
        uid = self.config.get("bili_dedeuserid", "")
        if sess and jct and uid:
            self.login_status_label.setText(f"✓ 已登录（UID: {uid}）")
            self.login_status_label.setStyleSheet(
                "color: #2E7D32; font-size: 12px;")
        elif sess:
            self.login_status_label.setText("⚠ 部分登录")
            self.login_status_label.setStyleSheet(
                "color: #F57C00; font-size: 12px;")
        else:
            self.login_status_label.setText("未登录（用户名可能被打码）")
            self.login_status_label.setStyleSheet(
                "color: #D32F2F; font-size: 12px;")

    def _refresh_status(self):
        input_port = self.web_http_port_spin.value()
        saved_port = self.config.get("web_http_port", 12450)
        web_enabled = self.web_enabled_check.isChecked()
        font_source = self.font_source_combo.currentData()

        if not web_enabled:
            self.status_label.setText("⚠ 浏览器服务未勾选启用")
            self.status_label.setStyleSheet(
                "background:#FFF3E0;color:#E65100;padding:6px 10px;"
                "border-radius:4px;font-size:12px;")
            return

        if input_port != saved_port:
            self.status_label.setText(
                f"⚠ 端口已修改（{saved_port} → {input_port}）尚未保存")
            self.status_label.setStyleSheet(
                "background:#FFF3E0;color:#E65100;padding:6px 10px;"
                "border-radius:4px;font-size:12px;")
            return

        url = f"http://127.0.0.1:{saved_port}"
        if font_source == "file":
            fp = self.config.get("font_path", "")
            if fp and os.path.exists(fp):
                self.status_label.setText(
                    f"✅ 字体服务正常 · 弹幕页：{url}")
                self.status_label.setStyleSheet(
                    "background:#E8F5E9;color:#2E7D32;padding:6px 10px;"
                    "border-radius:4px;font-size:12px;")
            else:
                self.status_label.setText(
                    f"⚠ 已选『导入字体文件』但未选择文件")
                self.status_label.setStyleSheet(
                    "background:#FFF3E0;color:#E65100;padding:6px 10px;"
                    "border-radius:4px;font-size:12px;")
        else:
            sfn = self.system_font_combo.currentFont().family()
            self.status_label.setText(
                f"✅ 字体服务正常 · 弹幕页：{url}\n"
                f"   系统字体：「{sfn}」")
            self.status_label.setStyleSheet(
                "background:#E8F5E9;color:#2E7D32;padding:6px 10px;"
                "border-radius:4px;font-size:12px;")

    def _on_font_source_changed(self, *_):
        is_file = self.font_source_combo.currentData() == "file"
        self.system_font_combo.setEnabled(not is_file)
        self.font_path_edit.setEnabled(is_file)
        for w in self._font_file_buttons:
            w.setEnabled(is_file)
        self._refresh_status()

    def _on_skin_type_changed(self, *_):
        is_custom = self.bubble_skin_combo.currentData() == "custom_image"
        self.btn_browse_skin.setEnabled(is_custom)
        self.btn_clear_skin.setEnabled(is_custom)
        self.custom_skin_mode_combo.setEnabled(is_custom)
        self.custom_skin_opacity_slider.setEnabled(is_custom)
        is_color_skin = self.bubble_skin_combo.currentData() in ("shadow", "glass")
        self.bubble_color_btn.setEnabled(is_color_skin)
        self.bubble_opacity_slider.setEnabled(is_color_skin)
        self.bubble_radius_spin.setEnabled(
            is_color_skin or is_custom)
        self.bubble_padding_spin.setEnabled(
            is_color_skin or is_custom)

    def _build_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setSpacing(8)
        main_layout.setContentsMargins(10, 10, 10, 10)

        url_box = QGroupBox("浏览器源地址（推荐）")
        url_box.setStyleSheet(
            "QGroupBox { font-weight: bold; color: #0078D7; "
            "border: 1px solid #b8d8f0; background: #f0f8ff; "
            "border-radius: 6px; margin-top: 12px; padding-top: 14px; }"
            "QGroupBox::title { subcontrol-origin: margin; left: 12px; "
            "padding: 0 6px; background: #f0f8ff; }")
        url_layout = QVBoxLayout(url_box)
        url_layout.setSpacing(6)

        self.url_display = QLabel()
        self.url_display.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        self.url_display.setStyleSheet(
            "background: white; padding: 8px 10px; border-radius: 4px; "
            "font-family: Consolas; font-size: 14px; color: #0078D7; "
            "border: 1px solid #b8d8f0;")
        url_layout.addWidget(self.url_display)

        url_btn_row = QHBoxLayout()
        self.btn_copy_url = QPushButton("📋 复制地址")
        self.btn_copy_url.setStyleSheet(
            "QPushButton { background-color: #0078D7; color: white; "
            "border: none; padding: 6px 16px; border-radius: 4px; "
            "font-size: 13px; font-weight: bold; }"
            "QPushButton:hover { background-color: #005A9E; }")
        self.btn_copy_url.clicked.connect(self._copy_browser_url)
        url_btn_row.addWidget(self.btn_copy_url)

        self.url_copy_status = QLabel("")
        self.url_copy_status.setStyleSheet(
            "color: #2E7D32; font-size: 12px;")
        url_btn_row.addWidget(self.url_copy_status, 1)
        url_layout.addLayout(url_btn_row)

        url_tip = QLabel(
            "用法：直播姬 → 添加『浏览器源』 → 粘贴上面的地址 → 完成\n"
            "无需填任何自定义 CSS，字体自动加载")
        url_tip.setStyleSheet("color:#666; font-size:11px;")
        url_tip.setWordWrap(True)
        url_layout.addWidget(url_tip)
        main_layout.addWidget(url_box)

        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.status_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        main_layout.addWidget(self.status_label)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)

        scroll_content = QWidget()
        content_layout = QVBoxLayout(scroll_content)
        content_layout.setSpacing(10)
        content_layout.setContentsMargins(0, 0, 0, 0)

        # B站登录
        login_group = QGroupBox("B站登录（可选）")
        login_form = QFormLayout(login_group)
        login_form.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        sessdata_row = QHBoxLayout()
        sessdata_row.setSpacing(6)
        self.sessdata_edit = QLineEdit(self.config.get("bili_sessdata", ""))
        self.sessdata_edit.setPlaceholderText("点右侧扫码登录自动获取")
        self.sessdata_edit.setEchoMode(QLineEdit.EchoMode.Password)
        sessdata_row.addWidget(self.sessdata_edit, 1)
        self.btn_qr_login = QPushButton("扫码登录")
        self.btn_qr_login.setFixedWidth(80)
        self.btn_qr_login.setStyleSheet(
            "QPushButton { background-color: #00A1D6; color: white; "
            "border: none; padding: 4px 8px; border-radius: 4px; "
            "font-size: 12px; }"
            "QPushButton:hover { background-color: #0088B5; }")
        self.btn_qr_login.clicked.connect(self._open_qr_login)
        sessdata_row.addWidget(self.btn_qr_login)
        login_form.addRow("SESSDATA:", sessdata_row)

        self.login_status_label = QLabel()
        self._update_login_status_label()
        login_form.addRow("", self.login_status_label)

        self.show_sessdata_check = QCheckBox("显示 SESSDATA")
        self.show_sessdata_check.toggled.connect(
            lambda c: self.sessdata_edit.setEchoMode(
                QLineEdit.EchoMode.Normal if c
                else QLineEdit.EchoMode.Password))
        login_form.addRow("", self.show_sessdata_check)
        content_layout.addWidget(login_group)

        # 基础设置（无 display_mode 切换）
        basic_group = QGroupBox("基础设置")
        basic_form = QFormLayout(basic_group)
        basic_form.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        self.room_id_edit = QLineEdit(str(self.config.get("room_id", "")))
        self.room_id_edit.setPlaceholderText("例如 12345")
        basic_form.addRow("直播间号:", self.room_id_edit)

        self.max_danmaku_spin = QSpinBox()
        self.max_danmaku_spin.setRange(1, 100)
        self.max_danmaku_spin.setValue(self.config.get("max_danmaku", 20))
        basic_form.addRow("最大留存数:", self.max_danmaku_spin)

        content_layout.addWidget(basic_group)

        # 字体设置
        font_group = QGroupBox("字体设置")
        font_form = QFormLayout(font_group)
        font_form.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        self.font_source_combo = QComboBox()
        self.font_source_combo.addItem(
            "系统字体（推荐，无需文件）", "system")
        self.font_source_combo.addItem(
            "导入字体文件（自动子集化）", "file")
        cur_source = self.config.get("font_source", "system")
        src_idx = self.font_source_combo.findData(cur_source)
        if src_idx >= 0:
            self.font_source_combo.setCurrentIndex(src_idx)
        font_form.addRow("字体来源:", self.font_source_combo)

        self.system_font_combo = QFontComboBox()
        try:
            self.system_font_combo.setCurrentFont(
                QFont(self.config.get("system_font_name", "Microsoft YaHei")))
        except Exception:
            pass
        self.system_font_combo.currentFontChanged.connect(
            lambda _: self._refresh_status())
        font_form.addRow("系统字体:", self.system_font_combo)

        font_row = QHBoxLayout()
        font_row.setSpacing(4)
        self.font_path_edit = QLineEdit(self.config.get("font_path", ""))
        self.font_path_edit.setPlaceholderText("未选择")
        self.font_path_edit.setReadOnly(True)
        font_row.addWidget(self.font_path_edit, 1)
        btn_browse_font = QPushButton("浏览")
        btn_browse_font.setFixedWidth(55)
        btn_browse_font.clicked.connect(self._browse_font)
        font_row.addWidget(btn_browse_font)
        btn_clear_font = QPushButton("清除")
        btn_clear_font.setFixedWidth(55)
        btn_clear_font.clicked.connect(self._clear_font)
        font_row.addWidget(btn_clear_font)
        font_form.addRow("字体文件:", font_row)

        self._font_file_buttons = [btn_browse_font, btn_clear_font]

        self.font_preview_label = QLabel("")
        self.font_preview_label.setStyleSheet(
            "color: #666; font-size: 11px;")
        self.font_preview_label.setWordWrap(True)
        font_form.addRow("", self.font_preview_label)
        self._update_font_preview()

        self.font_source_combo.currentIndexChanged.connect(
            self._on_font_source_changed)

        self.font_size_spin = QSpinBox()
        self.font_size_spin.setRange(8, 72)
        self.font_size_spin.setValue(self.config.get("font_size", 24))
        font_form.addRow("字体大小:", self.font_size_spin)

        self.font_weight_combo = QComboBox()
        for label, value in WEIGHT_OPTIONS:
            self.font_weight_combo.addItem(label, value)
        cur_weight = self.config.get("font_weight", 400)
        w_idx = self.font_weight_combo.findData(cur_weight)
        if w_idx >= 0:
            self.font_weight_combo.setCurrentIndex(w_idx)
        font_form.addRow("字体粗细:", self.font_weight_combo)

        if HAS_FONTTOOLS and HAS_BROTLI:
            dep_hint = QLabel(
                "✓ fonttools + brotli 已就绪，导入字体时自动子集化 + 重命名")
        else:
            missing = []
            if not HAS_FONTTOOLS:
                missing.append("fonttools")
            if not HAS_BROTLI:
                missing.append("brotli")
            dep_hint = QLabel(
                f"⚠ 缺少依赖: {', '.join(missing)}（仅『导入字体文件』需要）\n"
                f"  安装: pip install {' '.join(missing)}")
        dep_hint.setStyleSheet("color: #666; font-size: 11px;")
        dep_hint.setWordWrap(True)
        font_form.addRow("", dep_hint)
        content_layout.addWidget(font_group)

        # 弹幕样式
        style_group = QGroupBox("弹幕样式")
        style_form = QFormLayout(style_group)
        style_form.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        self.layout_mode_combo = QComboBox()
        for label, value in LAYOUT_MODE_OPTIONS:
            self.layout_mode_combo.addItem(label, value)
        cur_layout = self.config.get("layout_mode", "horizontal")
        l_idx = self.layout_mode_combo.findData(cur_layout)
        if l_idx >= 0:
            self.layout_mode_combo.setCurrentIndex(l_idx)
        style_form.addRow("头像/用户名布局:", self.layout_mode_combo)

        layout_hint = QLabel(
            "推荐：头像 + 用户名 + 内容 同一行\n"
            "（第二行起从最左边顶格显示）")
        layout_hint.setStyleSheet("color: #888; font-size: 11px;")
        layout_hint.setWordWrap(True)
        style_form.addRow("", layout_hint)

        self.entry_anim_combo = QComboBox()
        for label, value in ENTRY_ANIM_OPTIONS:
            self.entry_anim_combo.addItem(label, value)
        cur_anim = self.config.get("entry_animation", "slide_up")
        a_idx = self.entry_anim_combo.findData(cur_anim)
        if a_idx >= 0:
            self.entry_anim_combo.setCurrentIndex(a_idx)
        style_form.addRow("入场动画:", self.entry_anim_combo)

        self.bubble_skin_combo = QComboBox()
        for label, value in BUBBLE_SKIN_OPTIONS:
            self.bubble_skin_combo.addItem(label, value)
        cur_skin = self.config.get("bubble_skin", "none")
        s_idx = self.bubble_skin_combo.findData(cur_skin)
        if s_idx >= 0:
            self.bubble_skin_combo.setCurrentIndex(s_idx)
        self.bubble_skin_combo.currentIndexChanged.connect(
            self._on_skin_type_changed)
        style_form.addRow("弹幕皮肤:", self.bubble_skin_combo)

        skin_row = QHBoxLayout()
        skin_row.setSpacing(4)
        self.skin_fname_label = QLabel(
            self.config.get("custom_skin_fname", "") or "未选择")
        self.skin_fname_label.setStyleSheet(
            "color: #666; font-size: 11px; "
            "border: 1px solid #ccc; border-radius: 4px; "
            "padding: 4px 8px; background: white;")
        self.skin_fname_label.setWordWrap(True)
        skin_row.addWidget(self.skin_fname_label, 1)
        self.btn_browse_skin = QPushButton("上传 PNG")
        self.btn_browse_skin.setFixedWidth(80)
        self.btn_browse_skin.clicked.connect(self._browse_skin)
        skin_row.addWidget(self.btn_browse_skin)
        self.btn_clear_skin = QPushButton("清除")
        self.btn_clear_skin.setFixedWidth(55)
        self.btn_clear_skin.clicked.connect(self._clear_skin)
        skin_row.addWidget(self.btn_clear_skin)
        style_form.addRow("自定义皮肤图:", skin_row)

        skin_ratio_hint = QLabel(
            "推荐 PNG 比例：3:1 ~ 4:1（例如 600×200 或 480×120）。\n"
            "『九宫格拉伸』模式下四角不变形：把圆角做在图片四周约 30% 区域，"
            "中间 40% 保持纯色可拉伸。")
        skin_ratio_hint.setStyleSheet("color:#B8860B; font-size:11px;")
        skin_ratio_hint.setWordWrap(True)
        style_form.addRow("", skin_ratio_hint)

        self.custom_skin_mode_combo = QComboBox()
        for label, value in CUSTOM_SKIN_MODE_OPTIONS:
            self.custom_skin_mode_combo.addItem(label, value)
        cur_mode = self.config.get("custom_skin_mode", "nine_slice")
        m_idx = self.custom_skin_mode_combo.findData(cur_mode)
        if m_idx >= 0:
            self.custom_skin_mode_combo.setCurrentIndex(m_idx)
        style_form.addRow("皮肤填充模式:", self.custom_skin_mode_combo)

        self.custom_skin_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.custom_skin_opacity_slider.setRange(0, 100)
        self.custom_skin_opacity_slider.setValue(
            int(self.config.get("custom_skin_opacity", 1.0) * 100))
        self.custom_skin_opacity_value_label = QLabel(
            f"{int(self.config.get('custom_skin_opacity', 1.0) * 100)}%")
        self.custom_skin_opacity_value_label.setFixedWidth(45)
        self.custom_skin_opacity_value_label.setStyleSheet(
            "color: #333; font-size: 12px; font-weight: bold;")
        self.custom_skin_opacity_slider.valueChanged.connect(
            lambda v: self.custom_skin_opacity_value_label.setText(f"{v}%"))
        skin_opacity_row = QHBoxLayout()
        skin_opacity_row.addWidget(self.custom_skin_opacity_slider, 1)
        skin_opacity_row.addWidget(self.custom_skin_opacity_value_label)
        style_form.addRow("皮肤不透明度:", skin_opacity_row)

        self.bubble_color_btn = QPushButton(
            self.config.get("bubble_color", "#000000"))
        self.bubble_color_btn.setFixedWidth(100)
        self.bubble_color_btn.setStyleSheet(
            f"background-color: {self.bubble_color_btn.text()}; color: #FFF; "
            "border: 1px solid #999; border-radius: 3px;")
        self.bubble_color_btn.clicked.connect(
            lambda: self._pick_color('bubble_color', self.bubble_color_btn))
        style_form.addRow("皮肤背景色:", self.bubble_color_btn)

        self.bubble_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.bubble_opacity_slider.setRange(0, 100)
        self.bubble_opacity_slider.setValue(
            int(self.config.get("bubble_opacity", 0.45) * 100))
        self.bubble_opacity_value_label = QLabel(
            f"{int(self.config.get('bubble_opacity', 0.45) * 100)}%")
        self.bubble_opacity_value_label.setFixedWidth(45)
        self.bubble_opacity_value_label.setStyleSheet(
            "color: #333; font-size: 12px; font-weight: bold;")
        self.bubble_opacity_slider.valueChanged.connect(
            lambda v: self.bubble_opacity_value_label.setText(f"{v}%"))
        bubble_opacity_row = QHBoxLayout()
        bubble_opacity_row.addWidget(self.bubble_opacity_slider, 1)
        bubble_opacity_row.addWidget(self.bubble_opacity_value_label)
        style_form.addRow("皮肤背景不透明度:", bubble_opacity_row)

        self.bubble_radius_spin = QSpinBox()
        self.bubble_radius_spin.setRange(0, 40)
        self.bubble_radius_spin.setValue(
            self.config.get("bubble_radius", 12))
        style_form.addRow("皮肤圆角:", self.bubble_radius_spin)

        self.bubble_padding_spin = QSpinBox()
        self.bubble_padding_spin.setRange(0, 30)
        self.bubble_padding_spin.setValue(
            self.config.get("bubble_padding", 8))
        style_form.addRow("皮肤内边距:", self.bubble_padding_spin)

        self.max_width_slider = QSlider(Qt.Orientation.Horizontal)
        self.max_width_slider.setRange(0, 100)
        self.max_width_slider.setValue(
            int(self.config.get("danmaku_max_width", 0)))
        self.max_width_value_label = QLabel()
        self.max_width_value_label.setFixedWidth(70)
        self._update_max_width_label(self.max_width_slider.value())
        self.max_width_slider.valueChanged.connect(
            lambda v: self._update_max_width_label(v))

        max_width_row = QHBoxLayout()
        max_width_row.addWidget(self.max_width_slider, 1)
        max_width_row.addWidget(self.max_width_value_label)
        style_form.addRow("弹幕最大宽度:", max_width_row)

        self.text_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.text_opacity_slider.setRange(0, 100)
        self.text_opacity_slider.setValue(
            int(self.config.get("text_opacity", 1.0) * 100))
        self.text_opacity_value_label = QLabel(
            f"{int(self.config.get('text_opacity', 1.0) * 100)}%")
        self.text_opacity_value_label.setFixedWidth(45)
        self.text_opacity_value_label.setStyleSheet(
            "color: #333; font-size: 12px; font-weight: bold;")
        self.text_opacity_slider.valueChanged.connect(
            lambda v: self.text_opacity_value_label.setText(f"{v}%"))

        text_opacity_row = QHBoxLayout()
        text_opacity_row.addWidget(self.text_opacity_slider, 1)
        text_opacity_row.addWidget(self.text_opacity_value_label)
        style_form.addRow("文字不透明度:", text_opacity_row)

        self.text_color_btn = QPushButton(
            self.config.get("text_color", "#FFFFFF"))
        self.text_color_btn.setFixedWidth(100)
        self.text_color_btn.setStyleSheet(
            f"background-color: {self.text_color_btn.text()}; color: #000; "
            "border: 1px solid #999; border-radius: 3px;")
        self.text_color_btn.clicked.connect(
            lambda: self._pick_color('text_color', self.text_color_btn))
        style_form.addRow("文字颜色:", self.text_color_btn)

        self.uid_color_btn = QPushButton(
            self.config.get("uid_color", "#FFFFFF"))
        self.uid_color_btn.setFixedWidth(100)
        self.uid_color_btn.setStyleSheet(
            f"background-color: {self.uid_color_btn.text()}; color: #000; "
            "border: 1px solid #999; border-radius: 3px;")
        self.uid_color_btn.clicked.connect(
            lambda: self._pick_color('uid_color', self.uid_color_btn))
        style_form.addRow("用户名颜色:", self.uid_color_btn)

        self.glow_enabled_check = QCheckBox("启用发光")
        self.glow_enabled_check.setChecked(
            self.config.get("glow_enabled", True))
        style_form.addRow("", self.glow_enabled_check)

        self.glow_color_btn = QPushButton(
            self.config.get("glow_color", "#00FFFF"))
        self.glow_color_btn.setFixedWidth(100)
        self.glow_color_btn.setStyleSheet(
            f"background-color: {self.glow_color_btn.text()}; color: #000; "
            "border: 1px solid #999; border-radius: 3px;")
        self.glow_color_btn.clicked.connect(
            lambda: self._pick_color('glow_color', self.glow_color_btn))
        style_form.addRow("发光颜色:", self.glow_color_btn)

        self.glow_intensity_slider = QSlider(Qt.Orientation.Horizontal)
        self.glow_intensity_slider.setRange(0, 200)
        self.glow_intensity_slider.setValue(
            int(self.config.get("glow_intensity", 1.0) * 100))
        style_form.addRow("发光强度:", self.glow_intensity_slider)

        self.glow_radius_spin = QSpinBox()
        self.glow_radius_spin.setRange(0, 30)
        self.glow_radius_spin.setValue(self.config.get("glow_radius", 6))
        style_form.addRow("发光半径:", self.glow_radius_spin)

        self.shadow_enabled_check = QCheckBox("启用阴影")
        self.shadow_enabled_check.setChecked(
            self.config.get("shadow_enabled", True))
        style_form.addRow("", self.shadow_enabled_check)

        self.shadow_color_btn = QPushButton(
            self.config.get("shadow_color", "#000000"))
        self.shadow_color_btn.setFixedWidth(100)
        self.shadow_color_btn.setStyleSheet(
            f"background-color: {self.shadow_color_btn.text()}; color: #FFF; "
            "border: 1px solid #999; border-radius: 3px;")
        self.shadow_color_btn.clicked.connect(
            lambda: self._pick_color('shadow_color', self.shadow_color_btn))
        style_form.addRow("阴影颜色:", self.shadow_color_btn)

        self.shadow_intensity_slider = QSlider(Qt.Orientation.Horizontal)
        self.shadow_intensity_slider.setRange(0, 100)
        self.shadow_intensity_slider.setValue(
            int(self.config.get("shadow_intensity", 0.8) * 100))
        style_form.addRow("阴影强度:", self.shadow_intensity_slider)

        self.stroke_enabled_check = QCheckBox("启用描边")
        self.stroke_enabled_check.setChecked(
            self.config.get("stroke_enabled", True))
        style_form.addRow("", self.stroke_enabled_check)

        self.stroke_color_btn = QPushButton(
            self.config.get("stroke_color", "#000000"))
        self.stroke_color_btn.setFixedWidth(100)
        self.stroke_color_btn.setStyleSheet(
            f"background-color: {self.stroke_color_btn.text()}; color: #FFF; "
            "border: 1px solid #999; border-radius: 3px;")
        self.stroke_color_btn.clicked.connect(
            lambda: self._pick_color('stroke_color', self.stroke_color_btn))
        style_form.addRow("描边颜色:", self.stroke_color_btn)

        self.stroke_intensity_slider = QSlider(Qt.Orientation.Horizontal)
        self.stroke_intensity_slider.setRange(0, 200)
        self.stroke_intensity_slider.setValue(
            int(self.config.get("stroke_intensity", 1.0) * 100))
        style_form.addRow("描边强度:", self.stroke_intensity_slider)

        content_layout.addWidget(style_group)

        # 显示设置
        display_group = QGroupBox("显示设置")
        display_form = QFormLayout(display_group)
        display_form.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        self.show_avatar_check = QCheckBox("显示头像")
        self.show_avatar_check.setChecked(
            self.config.get("show_avatar", True))
        display_form.addRow("", self.show_avatar_check)

        self.show_uid_check = QCheckBox("显示用户名")
        self.show_uid_check.setChecked(self.config.get("show_uid", True))
        display_form.addRow("", self.show_uid_check)

        self.web_enabled_check = QCheckBox("启用浏览器服务")
        self.web_enabled_check.setChecked(
            self.config.get("web_enabled", True))
        display_form.addRow("", self.web_enabled_check)

        self.web_http_port_spin = QSpinBox()
        self.web_http_port_spin.setRange(1024, 65535)
        self.web_http_port_spin.setValue(
            self.config.get("web_http_port", 12450))
        display_form.addRow("HTTP 端口:", self.web_http_port_spin)

        self.web_ws_port_spin = QSpinBox()
        self.web_ws_port_spin.setRange(1024, 65535)
        self.web_ws_port_spin.setValue(
            self.config.get("web_ws_port", 12451))
        display_form.addRow("WS 端口:", self.web_ws_port_spin)

        content_layout.addWidget(display_group)

        content_layout.addStretch()
        scroll.setWidget(scroll_content)
        main_layout.addWidget(scroll, 1)

        # 运行日志
        status_group = QGroupBox("运行日志")
        status_layout = QVBoxLayout(status_group)
        self.status_text = QTextEdit()
        self.status_text.setReadOnly(True)
        self.status_text.setFont(QFont("Consolas", 9))
        self.status_text.setFixedHeight(90)
        self.status_text.setStyleSheet(
            "background-color: #1E1E1E; color: #D4D4D4; "
            "border: 1px solid #333; border-radius: 4px;")
        status_layout.addWidget(self.status_text)

        status_btn_row = QHBoxLayout()
        btn_clear = QPushButton("清空")
        btn_clear.setFixedWidth(60)
        btn_clear.clicked.connect(self.status_text.clear)
        status_btn_row.addWidget(btn_clear)
        status_btn_row.addStretch()
        status_layout.addLayout(status_btn_row)
        main_layout.addWidget(status_group)

        # 底部按钮
        btn_layout = QHBoxLayout()
        self.save_status_label = QLabel("")
        self.save_status_label.setStyleSheet(
            "color: #2E7D32; font-size: 12px;")
        self.save_status_label.setWordWrap(True)
        btn_layout.addWidget(self.save_status_label, 1)

        self.btn_save = QPushButton("保存并生效")
        self.btn_save.setStyleSheet(
            "QPushButton { background: #2E7D32; color: white; "
            "border: none; padding: 8px 20px; border-radius: 4px; "
            "font-size: 13px; font-weight: bold; }"
            "QPushButton:hover { background: #1B5E20; }")
        self.btn_save.clicked.connect(self._save)
        btn_layout.addWidget(self.btn_save)

        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.close)
        btn_layout.addWidget(btn_close)
        main_layout.addLayout(btn_layout)

        self.web_http_port_spin.valueChanged.connect(
            lambda _: self._refresh_status())
        self.web_enabled_check.toggled.connect(
            lambda _: self._refresh_status())
        self.web_ws_port_spin.valueChanged.connect(
            lambda _: self._refresh_status())

        self._update_url_display()
        self._on_font_source_changed()
        self._on_skin_type_changed()
        self._refresh_status()

    def _update_max_width_label(self, value):
        if value <= 0:
            self.max_width_value_label.setText("不限制")
            self.max_width_value_label.setStyleSheet(
                "color: #888; font-size: 12px; font-weight: bold;")
        else:
            self.max_width_value_label.setText(f"{value}%")
            self.max_width_value_label.setStyleSheet(
                "color: #0078D7; font-size: 12px; font-weight: bold;")

    def _update_url_display(self):
        port = self.config.get("web_http_port", 12450)
        url = f"http://127.0.0.1:{port}"
        self.url_display.setText(url)

    def _copy_browser_url(self):
        port = self.config.get("web_http_port", 12450)
        input_port = self.web_http_port_spin.value()
        if input_port != port:
            url = f"http://127.0.0.1:{input_port}"
            self.url_copy_status.setText("⚠ 已复制（端口未保存）")
            self.url_copy_status.setStyleSheet(
                "color: #E65100; font-size: 12px;")
        else:
            url = f"http://127.0.0.1:{port}"
            self.url_copy_status.setText("✓ 已复制")
            self.url_copy_status.setStyleSheet(
                "color: #2E7D32; font-size: 12px;")
        QGuiApplication.clipboard().setText(url)
        QTimer.singleShot(4000, lambda: self.url_copy_status.setText(""))

    def _open_qr_login(self):
        if not HAS_QRCODE:
            QMessageBox.warning(self, "缺少依赖",
                "扫码登录需要 qrcode 库：\n\npip install qrcode[pil]")
            return
        dialog = QRLoginDialog(self)
        dialog.login_success.connect(self._on_qr_login_success)
        dialog.exec()

    def _on_qr_login_success(self, cookies):
        sessdata = cookies.get("SESSDATA", "")
        if not sessdata:
            return
        self.sessdata_edit.setText(sessdata)
        self.config["bili_sessdata"] = sessdata
        if cookies.get("bili_jct"):
            self.config["bili_jct"] = cookies["bili_jct"]
        if cookies.get("DedeUserID"):
            self.config["bili_dedeuserid"] = cookies["DedeUserID"]
        if cookies.get("buvid3"):
            self.config["bili_cookie"] = (
                f"buvid3={cookies['buvid3']}; "
                f"buvid4={cookies.get('buvid4', '')}")
        self._update_login_status_label()
        save_config(self.config)
        self.config_saved.emit(copy.deepcopy(self.config))
        log("[扫码登录] 已保存并应用")
        self.save_status_label.setText(
            f"✓ 登录成功 ({time.strftime('%H:%M:%S')})")
        QTimer.singleShot(5000,
            lambda: self.save_status_label.setText(""))

    def _browse_font(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择字体文件", "",
            "字体文件 (*.ttf *.otf *.ttc);;所有文件 (*)")
        if not path:
            return

        before = set(QFontDatabase.families())
        fid = QFontDatabase.addApplicationFont(path)
        after = set(QFontDatabase.families())
        new_families = list(after - before)

        families = []
        if fid != -1:
            families = QFontDatabase.applicationFontFamilies(fid)
        if not families and new_families:
            families = new_families

        if not families:
            QMessageBox.warning(self, "字体加载失败",
                "无法获取字体族名称，可能文件已损坏或已被加载过。")
            return

        font_family = families[0]
        ext = os.path.splitext(path)[1].lower() or ".ttf"
        dst_name = "custom_font" + ext
        dst_path = os.path.join(FONTS_DIR, dst_name)
        stored_path = path
        try:
            os.makedirs(FONTS_DIR, exist_ok=True)
            shutil.copy2(path, dst_path)
            stored_path = dst_path
            log(f"[字体] 已复制到: {dst_path}")
        except Exception as e:
            log(f"[字体] 复制失败: {e}")

        self.config["font_path"] = stored_path
        self.config["font_family"] = font_family
        self.font_path_edit.setText(stored_path)
        self.font_preview_label.setText(f"✓ 已加载: {font_family}")
        self.font_preview_label.setStyleSheet(
            "color: #2E7D32; font-size: 11px;")
        log(f"[字体] 已加载: {font_family}")
        self._refresh_status()

    def _clear_font(self):
        self.font_path_edit.setText("")
        self.config["font_path"] = ""
        self.config["font_family"] = "Microsoft YaHei"
        self.font_preview_label.setText("已清除自定义字体")
        self.font_preview_label.setStyleSheet(
            "color: #666; font-size: 11px;")
        self._refresh_status()

    def _update_font_preview(self):
        fp = self.config.get("font_path", "")
        ff = self.config.get("font_family", "")
        if fp and os.path.exists(fp):
            self.font_preview_label.setText(f"当前: {ff}")
            self.font_preview_label.setStyleSheet(
                "color: #2E7D32; font-size: 11px;")
        else:
            self.font_preview_label.setText("未导入字体文件")
            self.font_preview_label.setStyleSheet(
                "color: #666; font-size: 11px;")

    def _browse_skin(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择皮肤图片（PNG/JPG）", "",
            "图片 (*.png *.jpg *.jpeg *.webp);;所有文件 (*)")
        if not path:
            return
        ext = os.path.splitext(path)[1].lower() or ".png"
        fname = f"skin_{int(time.time())}{ext}"
        dst_path = os.path.join(SKINS_DIR, fname)
        try:
            os.makedirs(SKINS_DIR, exist_ok=True)
            shutil.copy2(path, dst_path)
        except Exception as e:
            QMessageBox.warning(self, "上传失败", f"复制失败：{e}")
            return

        old_fname = self.config.get("custom_skin_fname", "")
        if old_fname and old_fname != fname:
            old_path = os.path.join(SKINS_DIR, old_fname)
            try:
                if os.path.exists(old_path):
                    os.remove(old_path)
            except Exception:
                pass

        self.config["custom_skin_fname"] = fname
        self.skin_fname_label.setText(fname)
        self.skin_fname_label.setStyleSheet(
            "color: #2E7D32; font-size: 11px; "
            "border: 1px solid #ccc; border-radius: 4px; "
            "padding: 4px 8px; background: white;")
        log(f"[皮肤] 已上传: {fname} -> {dst_path}")
        QMessageBox.information(
            self, "上传成功",
            f"皮肤图片已保存：\n{dst_path}\n\n"
            "点击『保存并生效』后应用。")

    def _clear_skin(self):
        old_fname = self.config.get("custom_skin_fname", "")
        if old_fname:
            old_path = os.path.join(SKINS_DIR, old_fname)
            try:
                if os.path.exists(old_path):
                    os.remove(old_path)
            except Exception:
                pass
        self.config["custom_skin_fname"] = ""
        self.skin_fname_label.setText("未选择")
        self.skin_fname_label.setStyleSheet(
            "color: #666; font-size: 11px; "
            "border: 1px solid #ccc; border-radius: 4px; "
            "padding: 4px 8px; background: white;")

    def _pick_color(self, key, btn):
        color = QColorDialog.getColor(
            QColor(self.config.get(key, "#FFFFFF")), self)
        if color.isValid():
            self.config[key] = color.name()
            btn.setText(color.name())
            btn.setStyleSheet(
                f"background-color: {color.name()}; color: #000; "
                "border: 1px solid #999; border-radius: 3px;")

    def _save(self):
        text = self.room_id_edit.text().strip()
        if text:
            try:
                self.config["room_id"] = int(text)
            except ValueError:
                QMessageBox.warning(self, "输入错误", "房间号必须是数字。")
                return
        else:
            self.config["room_id"] = 0

        http_port = self.web_http_port_spin.value()
        ws_port = self.web_ws_port_spin.value()
        if http_port == ws_port:
            QMessageBox.warning(self, "端口冲突",
                f"HTTP 端口和 WebSocket 端口不能相同"
                f"（当前都是 {http_port}）。")
            return

        font_source = self.font_source_combo.currentData()
        if font_source == "file":
            fp = self.config.get("font_path", "")
            if not fp or not os.path.exists(fp):
                QMessageBox.warning(self, "字体未配置",
                    "你选择了『导入字体文件』，但尚未选择字体文件。")
                return

        skin_type = self.bubble_skin_combo.currentData()
        if skin_type == "custom_image":
            fname = self.config.get("custom_skin_fname", "")
            if not fname or not os.path.exists(os.path.join(SKINS_DIR, fname)):
                QMessageBox.warning(self, "皮肤未上传",
                    "你选择了『自定义图片』，但尚未上传 PNG。")
                return

        self.config["font_source"] = font_source
        self.config["system_font_name"] = \
            self.system_font_combo.currentFont().family()
        self.config["bili_sessdata"] = self.sessdata_edit.text().strip()
        self.config["font_size"] = self.font_size_spin.value()
        self.config["font_weight"] = self.font_weight_combo.currentData()
        self.config["danmaku_max_width"] = self.max_width_slider.value()
        self.config["layout_mode"] = self.layout_mode_combo.currentData()
        self.config["entry_animation"] = self.entry_anim_combo.currentData()
        self.config["bubble_skin"] = skin_type
        self.config["bubble_color"] = self.bubble_color_btn.text()
        self.config["bubble_opacity"] = \
            self.bubble_opacity_slider.value() / 100.0
        self.config["bubble_radius"] = self.bubble_radius_spin.value()
        self.config["bubble_padding"] = self.bubble_padding_spin.value()
        # 保留 _browse_skin 写入的 fname
        self.config["custom_skin_fname"] = \
            self.config.get("custom_skin_fname", "")
        self.config["custom_skin_opacity"] = \
            self.custom_skin_opacity_slider.value() / 100.0
        self.config["custom_skin_mode"] = \
            self.custom_skin_mode_combo.currentData()
        self.config["text_opacity"] = \
            self.text_opacity_slider.value() / 100.0
        self.config["max_danmaku"] = self.max_danmaku_spin.value()
        self.config["glow_enabled"] = \
            self.glow_enabled_check.isChecked()
        self.config["glow_intensity"] = \
            self.glow_intensity_slider.value() / 100.0
        self.config["glow_radius"] = self.glow_radius_spin.value()
        self.config["shadow_enabled"] = \
            self.shadow_enabled_check.isChecked()
        self.config["shadow_intensity"] = \
            self.shadow_intensity_slider.value() / 100.0
        self.config["stroke_enabled"] = \
            self.stroke_enabled_check.isChecked()
        self.config["stroke_intensity"] = \
            self.stroke_intensity_slider.value() / 100.0
        self.config["show_avatar"] = self.show_avatar_check.isChecked()
        self.config["show_uid"] = self.show_uid_check.isChecked()
        self.config["web_enabled"] = self.web_enabled_check.isChecked()
        self.config["web_http_port"] = http_port
        self.config["web_ws_port"] = ws_port
        self.config["emoji_dir"] = DEFAULT_EMOJI_DIR
        self.config["avatar_cache_dir"] = DEFAULT_AVATAR_CACHE
        # 【改动】确保不写入 display_mode
        self.config.pop("display_mode", None)

        save_config(self.config)
        self.config_saved.emit(copy.deepcopy(self.config))
        log(f"[配置] 已保存并应用，当前皮肤: {skin_type}, "
            f"fname={self.config.get('custom_skin_fname', '')!r}")
        self.save_status_label.setText(
            f"✓ 已保存 ({time.strftime('%H:%M:%S')})")
        QTimer.singleShot(3000,
            lambda: self.save_status_label.setText(""))

        self._update_url_display()
        self._refresh_status()


# ============================================================
# Windows 任务栏图标（AUMID + 全局窗口图标）
# ============================================================
# 唯一的 AppUserModelID：Windows 用它决定任务栏图标与分组。
# 若改图标后任务栏仍显示旧图标，换一个新的 APP_USER_MODEL_ID 再打包即可。
APP_USER_MODEL_ID = "BiliDanmaku.DanmakuJi.1"

# 图标绝对路径（开发环境直接用；打包后自动回退到 bundled 的 app.ico）
APP_ICON_PATH = r"D:\pycharm\1\PythonProject6\app.ico"


def _set_app_user_model_id():
    """设置唯一 AUMID，必须在 QApplication 创建前调用。"""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                ctypes.c_wchar_p(APP_USER_MODEL_ID))
        except Exception as e:
            log(f"[图标] 设置 AUMID 失败: {e}")


def _resolve_app_icon_path():
    """开发时用绝对路径；打包后回退到 bundled 资源。"""
    if os.path.exists(APP_ICON_PATH):
        return APP_ICON_PATH
    return resource_path("app.ico")


# ============================================================
# 应用主类（仅网页模式）
# ============================================================
class DanmakuApp:
    def __init__(self, config):
        self.config = config
        # 【改动】创建 QApplication 前先设置唯一 AUMID，修复打包后任务栏图标
        _set_app_user_model_id()
        self.app = QApplication(sys.argv)
        self.app.setQuitOnLastWindowClosed(False)
        # 【改动】设置全局窗口图标（任务栏显示）
        _icon_path = _resolve_app_icon_path()
        if os.path.exists(_icon_path):
            self.app.setWindowIcon(QIcon(_icon_path))
        self._config_dialog = None

        log("[启动] MakuWeave启动中（仅网页模式）...")
        log(f"[启动] 数据目录: {DATA_DIR}")
        log(f"[启动] fonttools: {'✓' if HAS_FONTTOOLS else '✗'}")
        log(f"[启动] brotli: {'✓' if HAS_BROTLI else '✗'}")

        if config.get("bili_sessdata") and config.get("bili_jct"):
            log("[启动] 检测到登录凭证")
        else:
            log("[启动] 未登录")

        self._load_custom_font()

        emoji_dir = config.get("emoji_dir") or DEFAULT_EMOJI_DIR
        os.makedirs(emoji_dir, exist_ok=True)
        os.makedirs(DEFAULT_AVATAR_CACHE, exist_ok=True)

        self.emoji_manager = EmojiManager(
            emoji_dir, config, on_ready=self._on_emoji_ready)

        self.msg_queue = queue.Queue()
        self.receiver = None
        self.ws_broadcaster = None
        self.http_server = None
        self._start_web_servers()

        self.ui_timer = QTimer()
        self.ui_timer.timeout.connect(self._poll_queue)
        self.ui_timer.start(50)

        self._setup_tray()
        QTimer.singleShot(300, self._check_first_run)

    def _calc_item_height(self):
        font_h = self.config.get("font_size", 24) + 12
        avatar_h = self.config.get("avatar_size", 32) if \
            self.config.get("show_avatar") else 0
        skin_pad = 0
        if self.config.get("bubble_skin") in ("shadow", "glass", "custom_image"):
            skin_pad = self.config.get("bubble_padding", 8) * 2
        return (max(font_h, avatar_h)
                + self.config.get("line_spacing", 6)
                + skin_pad)

    def _on_emoji_ready(self, emoji_url, fname):
        if not self.ws_broadcaster:
            return
        local_url = f"/emoji/{fname}"
        self.ws_broadcaster.broadcast_emoji_ready(emoji_url, local_url)

    def _setup_tray(self):
        self.tray = QSystemTrayIcon(self._make_tray_icon())
        self.tray.setToolTip("MakuWeave")

        menu = QMenu()
        act_settings = QAction("打开设置", self.tray)
        act_settings.triggered.connect(self._open_config_dialog)
        menu.addAction(act_settings)
        menu.addSeparator()
        act_quit = QAction("退出", self.tray)
        act_quit.triggered.connect(self._quit)
        menu.addAction(act_quit)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _make_tray_icon(self):
        icon_path = _resolve_app_icon_path()
        if os.path.exists(icon_path):
            pix = QPixmap(icon_path)
            if not pix.isNull():
                return QIcon(pix)
        pixmap = QPixmap(64, 64)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor("#00A1D6"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(4, 4, 56, 56)
        painter.setPen(QColor("white"))
        painter.setFont(QFont("Microsoft YaHei", 24, QFont.Weight.Bold))
        painter.drawText(pixmap.rect(),
                         Qt.AlignmentFlag.AlignCenter, "弹")
        painter.end()
        return QIcon(pixmap)

    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._open_config_dialog()

    def _quit(self):
        log("[退出]...")
        self.tray.hide()
        self._cleanup()
        QApplication.quit()

    def _check_first_run(self):
        if not self.config.get("room_id"):
            log("[首次运行] 未配置房间号，已为你打开设置。")
            self._open_config_dialog()
        else:
            self._start_receiver()

    def _open_config_dialog(self):
        if self._config_dialog is not None:
            self._config_dialog.show()
            self._config_dialog.raise_()
            self._config_dialog.activateWindow()
            return
        dialog = ConfigDialog(self.config, parent=None)
        dialog.config_saved.connect(self._apply_config)
        dialog.fingerprint_saved.connect(self._on_fingerprint_saved)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        dialog.destroyed.connect(self._on_config_dialog_closed)
        self._config_dialog = dialog
        dialog.show()

    def _on_config_dialog_closed(self):
        self._config_dialog = None

    def _on_fingerprint_saved(self, fp):
        for k, v in fp.items():
            self.config[k] = v

    def _apply_config(self, new_config):
        old_room = self.config.get("room_id")
        old_sess = self.config.get("bili_sessdata")
        old_jct = self.config.get("bili_jct")
        old_uid = self.config.get("bili_dedeuserid")
        old_http = self.config.get("web_http_port")
        old_ws = self.config.get("web_ws_port")
        old_web_enabled = self.config.get("web_enabled")
        old_font_path = self.config.get("font_path")
        old_font_family = self.config.get("font_family")
        old_font_source = self.config.get("font_source")
        old_system_font_name = self.config.get("system_font_name")

        for k, v in new_config.items():
            self.config[k] = v

        self.config["emoji_dir"] = DEFAULT_EMOJI_DIR
        self.config["avatar_cache_dir"] = DEFAULT_AVATAR_CACHE

        font_changed = (
            new_config.get("font_path") != old_font_path or
            new_config.get("font_family") != old_font_family or
            new_config.get("font_source") != old_font_source or
            new_config.get("system_font_name") != old_system_font_name
        )
        if font_changed:
            self._load_custom_font()
            if self.http_server:
                fp = self.config.get("font_path", "")
                self.http_server.set_font_config(
                    self.config.get("font_source", "system"),
                    fp if (fp and os.path.exists(fp)) else None,
                    self.config.get("system_font_name",
                                    "Microsoft YaHei"),
                )
            log("[字体] 配置变更，已刷新")

        if self.ws_broadcaster:
            self.ws_broadcaster.broadcast_config(self.config)
            log(f"[配置] 已广播给前端: "
                f"skin={self.config.get('bubble_skin')}, "
                f"fname={self.config.get('custom_skin_fname', '')!r}")

        login_changed = (
            new_config.get("bili_sessdata") != old_sess or
            new_config.get("bili_jct") != old_jct or
            new_config.get("bili_dedeuserid") != old_uid
        )

        if new_config.get("room_id") != old_room or login_changed:
            if self.receiver:
                log("[接收] 停止旧连接...")
                self.receiver.stop()
                self.receiver = None
            if new_config.get("room_id"):
                self._start_receiver()

        port_changed = (
            new_config.get("web_http_port") != old_http or
            new_config.get("web_ws_port") != old_ws or
            new_config.get("web_enabled") != old_web_enabled
        )
        if port_changed:
            log("[Web] 重启浏览器服务...")
            self._stop_web_servers()
            self._start_web_servers()

        log("[配置] 已应用")

    def _start_receiver(self):
        if self.receiver is not None:
            return
        if not self.config.get("room_id"):
            return

        cookie_dict = {}
        if self.config.get("bili_sessdata"):
            cookie_dict["SESSDATA"] = self.config["bili_sessdata"]
        if self.config.get("bili_jct"):
            cookie_dict["bili_jct"] = self.config["bili_jct"]
        if self.config.get("bili_dedeuserid"):
            cookie_dict["DedeUserID"] = self.config["bili_dedeuserid"]
        if self.config.get("bili_cookie"):
            for pair in self.config["bili_cookie"].split(";"):
                pair = pair.strip()
                if "=" in pair:
                    k, v = pair.split("=", 1)
                    if k.strip() in WANTED_COOKIES:
                        cookie_dict[k.strip()] = v.strip()

        self.receiver = DanmakuReceiver(
            self.config["room_id"], self.msg_queue,
            cookie_dict=cookie_dict)
        self.receiver.start()
        log(f"[接收] 已启动，房间号: {self.config['room_id']}")

    def _start_web_servers(self):
        if not self.config.get("web_enabled", True):
            return
        if not HAS_WEBSOCKETS:
            log("[Web] websockets 未安装")
            return

        http_port = self.config.get("web_http_port", 12450)
        ws_port = self.config.get("web_ws_port", 12451)

        if http_port == ws_port:
            log(f"[Web] ❌ HTTP 和 WS 端口不能相同 ({http_port})")
            QMessageBox.critical(None, "端口冲突",
                f"HTTP 端口和 WebSocket 端口不能相同"
                f"（当前都是 {http_port}）。")
            return

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("0.0.0.0", http_port))
            sock.close()
        except OSError as e:
            log(f"[Web] ❌ HTTP 端口 {http_port} 被占用: {e}")
            QMessageBox.critical(None, "端口占用",
                f"HTTP 端口 {http_port} 已被其他程序占用。\n\n"
                f"请在设置里换一个端口。")
            return

        sock2 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock2.bind(("0.0.0.0", ws_port))
            sock2.close()
        except OSError as e:
            log(f"[Web] ❌ WS 端口 {ws_port} 被占用: {e}")
            QMessageBox.critical(None, "端口占用",
                f"WebSocket 端口 {ws_port} 已被其他程序占用。")
            return

        font_source = self.config.get("font_source", "system")
        fp = self.config.get("font_path", "")
        font_path = fp if (fp and os.path.exists(fp)) else None
        system_font_name = self.config.get(
            "system_font_name", "Microsoft YaHei")

        self.ws_broadcaster = WebSocketBroadcaster(port=ws_port)
        self.ws_broadcaster.start()

        self.http_server = HttpServer(
            port=http_port,
            ws_port=ws_port,
            item_height=self._calc_item_height(),
            max_items=self.config.get("max_danmaku", 20),
            font_path=font_path,
            font_source=font_source,
            system_font_name=system_font_name,
            emoji_cache_dir=EMOJI_CACHE_DIR,
            skin_dir=SKINS_DIR,
        )
        self.http_server.start()
        log(f"[浏览器] 弹幕页: http://127.0.0.1:{http_port}")

        self.ws_broadcaster.broadcast_config(self.config)

    def _stop_web_servers(self):
        if self.ws_broadcaster:
            self.ws_broadcaster.stop()
            self.ws_broadcaster = None
        if self.http_server:
            self.http_server.stop()
            self.http_server = None

    def _poll_queue(self):
        while True:
            try:
                data = self.msg_queue.get_nowait()
            except queue.Empty:
                break
            if data.get("type") == "danmaku":
                dm_type = data.get("dm_type", 0)
                emoji_url = data.get("emoji_url", "")
                emoji_local_url = ""

                if dm_type == 1 and emoji_url:
                    cached = self.emoji_manager.get_local_fname(emoji_url)
                    if cached:
                        emoji_local_url = f"/emoji/{cached}"
                        data["emoji_local_url"] = emoji_local_url
                    else:
                        self.emoji_manager.request_async(emoji_url)

                # 【新增】处理小表情映射
                emoticons_map = data.get("emoticons_map", {})
                emoticons = {}
                if emoticons_map:
                    for name, url in emoticons_map.items():
                        cached = self.emoji_manager.get_local_fname(url)
                        if cached:
                            emoticons[name] = f"/emoji/{cached}"
                        else:
                            # 首次：用原始 URL 显示，同时后台下载
                            self.emoji_manager.request_async(url)
                            emoticons[name] = url

                if self.ws_broadcaster:
                    uname = data.get("uname") or ""
                    uid = data.get("uid", 0)
                    if not uname and uid:
                        uname = f"用户{uid}"
                    elif not uname:
                        uname = "未知用户"

                    self.ws_broadcaster.broadcast({
                        "type": "danmaku",
                        "uid": uid,
                        "uname": uname,
                        "face": data.get("face") or "",
                        "content": data.get("content") or "",
                        "dm_type": dm_type,
                        "emoji_url": emoji_url,
                        "emoji_local_url": emoji_local_url,
                        "emoji_key": emoji_url if dm_type == 1 else "",
                        "emoji_placeholder": data.get(
                            "emoji_placeholder", "[表情]"),
                        "emoticons": emoticons,  # 【新增】小表情映射
                    })

    def _load_custom_font(self):
        font_path = self.config.get("font_path", "")
        configured_family = self.config.get("font_family", "")

        if font_path and not os.path.isabs(font_path):
            candidate = resource_path(font_path)
            if os.path.exists(candidate):
                font_path = candidate

        if font_path and os.path.exists(font_path):
            before = set(QFontDatabase.families())
            fid = QFontDatabase.addApplicationFont(font_path)
            after = set(QFontDatabase.families())
            new_families = list(after - before)

            families = []
            if fid != -1:
                families = QFontDatabase.applicationFontFamilies(fid)
            if not families and new_families:
                families = new_families

            if families:
                chosen = families[0]
                if configured_family and \
                        configured_family in QFontDatabase.families():
                    chosen = configured_family
                self.config["font_family"] = chosen
                log(f"[字体] 已加载: {chosen}")
                return

        if configured_family and \
                configured_family in QFontDatabase.families():
            log(f"[字体] 使用已注册: {configured_family}")
            return

        self.config["font_family"] = "Microsoft YaHei"
        log("[字体] 回退到默认: Microsoft YaHei")

    def run(self):
        log("[启动] 仅网页模式")
        code = self.app.exec()
        self._cleanup()
        return code

    def _cleanup(self):
        if self.receiver:
            self.receiver.stop()
        self._stop_web_servers()
        log("[退出] 清理完成")


def main():
    config = load_config()
    app = DanmakuApp(config)
    sys.exit(app.run())


if __name__ == "__main__":
    main()
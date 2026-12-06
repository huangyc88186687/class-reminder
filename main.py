# -*- coding: utf-8 -*-
"""
网课做题提醒工具 v3
检测猿编程 / 猿辅导素养课页面内弹出的题目条（底部"单选/提交"横条），
识别到后弹窗提醒（仅弹窗，无声音）。
"""

import os
import sys
import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox

import pystray
from PIL import Image, ImageDraw, ImageGrab, ImageTk
import winreg
import ctypes
from ctypes import wintypes
import cv2
import numpy as np
import base64
import json
import time
import winsound
import wave
import struct
import math
import tempfile

# Windows API
user32 = ctypes.WinDLL("user32", use_last_error=True)
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.BringWindowToTop.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
# 鼠标穿透所需的窗口扩展样式读写（64 位下必须用 Ptr 版本）
if ctypes.sizeof(ctypes.c_void_p) == 8:
    _get_long = user32.GetWindowLongPtrW
    _set_long = user32.SetWindowLongPtrW
else:
    _get_long = user32.GetWindowLongW
    _set_long = user32.SetWindowLongW
_get_long.argtypes = [wintypes.HWND, ctypes.c_int]
_get_long.restype = ctypes.c_ssize_t
_set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
_set_long.restype = ctypes.c_ssize_t
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x80000
WS_EX_TRANSPARENT = 0x20
SW_RESTORE = 9

APP_NAME = "网课做题提醒"
VERSION = "3.4"

# 单实例检测：用命名 Mutex 保证同一会话只运行一个实例
_SINGLE_INSTANCE_HANDLE = None
MUTEX_NAME = "Local\\ClassReminder_SingleInstance"
ERROR_ALREADY_EXISTS = 183


def acquire_single_instance():
    """返回 True 表示获得锁（首个实例）；False 表示已有实例在运行。"""
    global _SINGLE_INSTANCE_HANDLE
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        handle = kernel32.CreateMutexW(None, True, MUTEX_NAME)
        if not handle:
            return True   # 创建失败则放行，避免程序完全打不开
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return False
        _SINGLE_INSTANCE_HANDLE = handle   # 保持引用，防止被 GC 关闭导致锁失效
        return True
    except Exception:
        return True


def find_existing_app_window():
    """查找是否已存在本程序窗口（含最小化到托盘的），兼容旧版本。"""
    found = []

    @WNDENUMPROC
    def callback(hwnd, _):
        title = get_window_text(hwnd)
        if title.startswith(APP_NAME):
            found.append(hwnd)
        return True

    user32.EnumWindows(callback, 0)
    return found


def show_already_running_notice():
    """提示已有一个实例在运行（独立置顶窗口，显示 5 秒倒计时后自动关闭）。"""
    root = tk.Tk()   # 窗口自身就是主窗口，不再用隐藏的 Toplevel
    root.title(APP_NAME)
    root.overrideredirect(True)          # 无边框
    root.attributes("-topmost", True)
    root.configure(bg="#1976D2")
    w, h = 420, 200
    x = (root.winfo_screenwidth() - w) // 2
    y = (root.winfo_screenheight() - h) // 2
    root.geometry(f"{w}x{h}+{x}+{y}")

    outer = tk.Frame(root, bg="#1976D2", padx=3, pady=3)
    outer.pack(fill=tk.BOTH, expand=True)
    body = tk.Frame(outer, bg="#FFFFFF")
    body.pack(fill=tk.BOTH, expand=True)
    tk.Label(body, text="已经在运行了", font=("Microsoft YaHei", 17, "bold"),
             fg="#1565C0", bg="#FFFFFF").pack(pady=(16, 6))
    tk.Label(body, text="程序已在后台运行，不会重复打开。\n可在屏幕右下角系统托盘找到它。",
             font=("Microsoft YaHei", 10), fg="#546E7A", bg="#FFFFFF",
             justify=tk.CENTER).pack()

    countdown_var = tk.StringVar(value="5 秒后自动关闭")
    tk.Label(body, textvariable=countdown_var, font=("Microsoft YaHei", 9),
             fg="#90A4AE", bg="#FFFFFF").pack(pady=(10, 0))

    closed = {"done": False}

    def close():
        if closed["done"]:
            return
        closed["done"] = True
        try:
            root.destroy()
        except Exception:
            pass

    tk.Button(body, text="确 定", command=close, font=("Microsoft YaHei", 11, "bold"),
              bg="#1976D2", fg="#FFFFFF", activebackground="#1E88E5",
              activeforeground="#FFFFFF", relief=tk.FLAT, bd=0,
              width=14, cursor="hand2").pack(pady=(8, 0))

    deadline = time.time() + 5
    def tick():
        if closed["done"]:
            return
        remain = deadline - time.time()
        if remain <= 0:
            close()
            return
        countdown_var.set("%d 秒后自动关闭" % int(math.ceil(remain)))
        root.after(250, tick)
    root.after(250, tick)
    root.lift()
    root.attributes("-topmost", True)
    root.mainloop()

# 提交按钮模板（base64 内嵌 PNG，保持 exe 单文件零依赖）
SUBMIT_TPL_B64 = (
    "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"
    "AABJRU5ErkJggg=="
)

import io as _io
SUBMIT_TEMPLATE = cv2.imdecode(np.frombuffer(base64.b64decode(SUBMIT_TPL_B64), np.uint8), cv2.IMREAD_COLOR)

# 橙色提交按钮 HSV 阈值
LOWER = np.array([5, 150, 150])
UPPER = np.array([25, 255, 255])


DEFAULT_CONFIG = {
    "sound": "chime",          # off / system / chime
    "check_interval": 1.5,     # 秒
    "repeat_interval": 3,      # 分钟，0 表示不重复提醒
    "auto_answer": "off",      # off / A / B，超时自动选择的固定选项
    "auto_delay": 10,          # 秒，题目出现后多久自动选择
}


def config_path():
    return os.path.join(app_dir(), "config.json")


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(config_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        for k in DEFAULT_CONFIG:
            if k in data:
                cfg[k] = data[k]
    except Exception:
        pass
    return cfg


def save_config(cfg):
    try:
        with open(config_path(), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


# ---- 提示音合成（纯标准库，无外部依赖）----
_SOUND_CACHE = {}


def _synth_wav(path, notes):
    """notes: [(频率Hz, 起始秒, 持续秒, 音量)]，正弦+泛音，带起音与指数衰减。"""
    rate = 22050
    total = max(st + dur for _f, st, dur, _v in notes) + 0.08
    n_samples = int(rate * total)
    buf = bytearray()
    for i in range(n_samples):
        t = i / rate
        value = 0.0
        for freq, start, dur, vol in notes:
            if t < start or t > start + dur:
                continue
            lt = t - start
            # 10ms 起音，避免爆音；指数衰减，尾音自然
            attack = min(1.0, lt / 0.01)
            decay = math.exp(-3.2 * lt / dur)
            env = attack * decay
            # 基频 + 少量二次/三次泛音，音色圆润不刺耳
            value += vol * env * (
                math.sin(2 * math.pi * freq * lt)
                + 0.28 * math.sin(2 * math.pi * freq * 2 * lt)
                + 0.08 * math.sin(2 * math.pi * freq * 3 * lt)
            )
        value = max(-1.0, min(1.0, value * 0.85))
        buf.extend(struct.pack('<h', int(value * 32767)))
    with wave.open(path, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(buf))


def _sound_file(kind):
    if kind in _SOUND_CACHE:
        return _SOUND_CACHE[kind]
    path = os.path.join(tempfile.gettempdir(), 'class_reminder_%s.wav' % kind)
    # 响亮叮咚：G5+C6 明亮和弦 → E6+G6，穿透力强
    notes = [
        (783.99, 0.00, 0.60, 0.90), (1046.50, 0.00, 0.60, 0.70),
        (1318.51, 0.30, 0.85, 0.85), (1567.98, 0.30, 0.85, 0.55),
    ]
    try:
        _synth_wav(path, notes)
    except Exception:
        return None
    _SOUND_CACHE[kind] = path
    return path


def play_sound(kind):
    """播放提醒音：chime 合成叮咚 / system Windows 系统提示音 / off 静音。"""
    if kind == 'off':
        return
    try:
        if kind == 'system':
            # 真正的 Windows 系统提示音（MessageBeep），播放两轮加强提醒
            # MessageBeep 是异步的（调用立即返回但声音仍在播），间隔需大于单轮时长
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            time.sleep(1.3)
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        else:
            path = _sound_file('chime')
            if path and os.path.exists(path):
                # 不加 SND_ASYNC 即同步播放（winsound 没有 SND_SYNC 常量）
                winsound.PlaySound(path, winsound.SND_FILENAME)
                time.sleep(0.35)
                winsound.PlaySound(path, winsound.SND_FILENAME)
            else:
                winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except Exception:
        pass


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def get_window_text(hwnd):
    try:
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value
    except Exception:
        return ""


def find_class_window():
    """查找猿编程/猿辅导窗口，返回 (hwnd, bbox)"""
    found = []

    @WNDENUMPROC
    def callback(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            title = get_window_text(hwnd)
            if "猿编程" in title or "猿辅导" in title or "素养课" in title:
                rect = wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
                bbox = (rect.left, rect.top, rect.right, rect.bottom)
                found.append((hwnd, bbox, title))
        return True

    user32.EnumWindows(callback, 0)
    return found


def find_submit_button(img_bgr, require_bottom=False):
    """
    检测题目条的橙色"提交"按钮，返回 (x,y,w,h) 或 None。
    两级检测：颜色找橙色候选 -> 模板匹配确认是"提交"而非"运行"按钮。
    """
    img_h, img_w = img_bgr.shape[:2]
    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, LOWER, UPPER)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 5))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    for cnt in contours:
        x, y, w, h = cv2.boundingRect(cnt)
        area = cv2.contourArea(cnt)
        if 80 <= w <= 220 and 25 <= h <= 75:
            fill_ratio = area / (w * h)
            if fill_ratio > 0.6:
                if require_bottom and y < img_h * 0.45:
                    continue
                candidates.append((fill_ratio, x, y, w, h))
    if not candidates:
        return None
    candidates.sort(reverse=True)
    # 模板匹配确认：只认"提交"按钮，排除"运行"等同色按钮
    for _ratio, x, y, w, h in candidates:
        roi = img_bgr[y:y + h, x:x + w]
        if roi.size == 0:
            continue
        tpl = cv2.resize(SUBMIT_TEMPLATE, (w, h), interpolation=cv2.INTER_AREA)
        if tpl.shape[0] != roi.shape[0] or tpl.shape[1] != roi.shape[1]:
            continue
        score = float(cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED)[0][0])
        if score >= 0.8:
            return (x, y, w, h)
    return None



def find_option_circles(img_bgr, submit_box):
    """以提交按钮为锚点，在其左侧同一行找浅灰色选项圆圈。
    返回按 x 排序的圆心坐标列表 [(cx, cy), ...]（对应 A, B, ...）。
    """
    if submit_box is None:
        return []
    sx, sy, sw, sh = submit_box
    img_h, img_w = img_bgr.shape[:2]
    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    # 选项条比提交按钮略高，取提交按钮上下扩展的带状区域
    y1 = max(0, sy - 12)
    y2 = min(img_h, sy + sh + 12)
    # 提交按钮左侧区域（留出间距），最多向左 700px
    x1 = max(0, sx - 700)
    x2 = sx - 10
    if x2 <= x1:
        return []
    band = hsv[y1:y2, x1:x2]
    # 浅灰圆圈：低饱和、亮度 225~252
    mask = cv2.inRange(band, np.array([0, 0, 225]), np.array([180, 25, 252]))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    circles = []
    for cnt in contours:
        bx, by, bw, bh = cv2.boundingRect(cnt)
        area = cv2.contourArea(cnt)
        # 圆圈直径约 30-48，接近正方形，填充较实
        if 28 <= bw <= 50 and 28 <= bh <= 50 and 0.85 <= bw / bh <= 1.18 and area > 500:
            cx = x1 + bx + bw // 2
            cy = y1 + by + bh // 2
            circles.append((cx, cy))
    circles.sort(key=lambda p: p[0])
    # 只保留最左侧一组（排除远处无关灰块），相邻间距应在 40-120
    if len(circles) > 1:
        filtered = [circles[0]]
        for c in circles[1:]:
            if 40 <= c[0] - filtered[-1][0] <= 130:
                filtered.append(c)
            elif len(filtered) >= 2:
                break
        circles = filtered
    return circles[:4]


def click_at(x, y):
    """模拟鼠标左键点击屏幕坐标（纯 ctypes，无外部依赖）。"""
    try:
        user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
        user32.SetCursorPos(int(x), int(y))
        MOUSEEVENTF_LEFTDOWN = 0x0002
        MOUSEEVENTF_LEFTUP = 0x0004
        user32.mouse_event.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
        user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        time.sleep(0.08)
        user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        return True
    except Exception:
        return False


def phys_to_logical(x, y, img_size):
    """把 ImageGrab 的物理像素坐标换算成 SetCursorPos 用的逻辑坐标。
    Windows 高 DPI 缩放下两者不一致（例如物理 2560x1600、逻辑 1707x1067），
    不换算会导致点击落到屏幕外或偏位。
    """
    try:
        img_w, img_h = img_size
        screen_w = user32.GetSystemMetrics(0)  # SM_CXSCREEN，逻辑像素
        screen_h = user32.GetSystemMetrics(1)
        if screen_w > 0 and screen_h > 0 and img_w > 0 and img_h > 0:
            x = x * screen_w / img_w
            y = y * screen_h / img_h
    except Exception:
        pass
    return int(round(x)), int(round(y))


def make_click_through(window):
    """让窗口鼠标穿透：点击直接落到下层网课窗口，不弹窗本身拦住。"""
    try:
        window.update_idletasks()
        hwnd = wintypes.HWND(int(window.frame(), 16)) if hasattr(window, "frame") else wintypes.HWND(int(window.winfo_id()))
        style = _get_long(hwnd, GWL_EXSTYLE)
        _set_long(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED | WS_EX_TRANSPARENT)
        return True
    except Exception:
        return False


def focus_class_window():
    """把猿编程/猿辅导窗口切到前台并解除最小化，保证模拟点击落在它上面。"""
    wins = find_class_window()
    if not wins:
        return False
    hwnd = wintypes.HWND(wins[0][0])
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
            time.sleep(0.35)
        user32.ShowWindow(hwnd, 5)  # SW_SHOW
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.3)
        return True
    except Exception:
        return False


def _round_rect(canvas, x1, y1, x2, y2, r, fill, outline=""):
    """在 Canvas 上画圆角矩形（用矩形+圆形拼合）。"""
    canvas.create_rectangle(x1 + r, y1, x2 - r, y2, fill=fill, outline=outline)
    canvas.create_rectangle(x1, y1 + r, x2, y2 - r, fill=fill, outline=outline)
    canvas.create_oval(x1, y1, x1 + 2 * r, y1 + 2 * r, fill=fill, outline=outline)
    canvas.create_oval(x2 - 2 * r, y1, x2, y1 + 2 * r, fill=fill, outline=outline)
    canvas.create_oval(x1, y2 - 2 * r, x1 + 2 * r, y2, fill=fill, outline=outline)
    canvas.create_oval(x2 - 2 * r, y2 - 2 * r, x2, y2, fill=fill, outline=outline)


def make_icon_image():
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((6, 8, 58, 56), radius=10, fill=(33, 150, 243, 255), outline=(25, 118, 210, 255), width=2)
    draw.polygon([(16, 18), (30, 22), (30, 46), (16, 42)], fill=(255, 255, 255, 255))
    draw.polygon([(48, 18), (34, 22), (34, 46), (48, 42)], fill=(255, 255, 255, 255))
    draw.line((32, 21, 32, 45), fill=(33, 150, 243, 255), width=2)
    return img


class ReminderApp:
    def __init__(self):
        self.msg_queue = queue.Queue()
        self.stop_event = threading.Event()
        self.running = True
        self.tray_icon = None
        self.current_popup = None
        self.prompt_active = False  # 题目弹窗当前是否存在
        self.last_remind_time = 0.0
        self.question_start_time = 0.0   # 当前题目首次出现时间
        self.auto_answered = False       # 本题是否已自动作答（防重复）
        self.countdown_win = None        # 自动答题倒计时悬浮窗
        self.countdown_label = None
        self.countdown_deadline = 0.0
        self.countdown_choice = ""
        self.config = load_config()

        self.root = tk.Tk()
        self.root.title(f"{APP_NAME} v{VERSION}")
        try:
            self._icon_img = make_icon_image()
            self._icon_photo = ImageTk.PhotoImage(self._icon_img)
            self.root.iconphoto(True, self._icon_photo)
        except Exception:
            pass
        self.root.geometry("460x352")
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)

        self.status_var = tk.StringVar(value="状态：监控中，未发现题目")
        self.autostart_var = tk.BooleanVar(value=self.is_autostart())

        self.build_ui()
        self.root.after(200, self.process_queue)

    def build_ui(self):
        """清爽天蓝桌面工具风格主界面。"""
        BLUE = "#2196F3"
        BLUE_DARK = "#1976D2"
        BLUE_LIGHT = "#E8F4FE"
        BG = "#F7FBFF"
        CARD = "#FFFFFF"
        TEXT = "#263238"
        MUTED = "#7A8C9B"
        LINE = "#E4EFF8"

        self.root.configure(bg=BG)

        # 品牌区
        icon = tk.Canvas(self.root, width=46, height=46, highlightthickness=0, bd=0, bg=BG)
        icon.place(x=20, y=22)
        icon.create_oval(2, 2, 44, 44, fill=BLUE, outline="")
        icon.create_rectangle(13, 15, 33, 31, fill="#ffffff", outline="")
        icon.create_line(23, 15, 23, 31, fill=BLUE, width=2)
        icon.create_line(12, 33, 34, 33, fill="#ffffff", width=2)
        tk.Label(self.root, text="网课做题提醒", font=("Microsoft YaHei", 16, "bold"),
                 fg=TEXT, bg=BG).place(x=78, y=26)
        tk.Label(self.root, text="自动识别题目 · 及时提醒作答", font=("Microsoft YaHei", 9),
                 fg=MUTED, bg=BG).place(x=78, y=52)
        tk.Label(self.root, text="v" + VERSION, font=("Microsoft YaHei", 8),
                 fg="#A9B8C4", bg=BG).place(x=402, y=30)

        sep = tk.Frame(self.root, bg=LINE, height=1)
        sep.place(x=20, y=80, width=420)

        # 状态卡片
        c1 = tk.Canvas(self.root, width=420, height=70, highlightthickness=0, bd=0, bg=BG)
        c1.place(x=20, y=94)
        _round_rect(c1, 0, 0, 420, 70, 10, CARD)

        self.status_lamp = tk.Canvas(self.root, width=40, height=40, highlightthickness=0, bd=0, bg=CARD)
        self.status_lamp.place(x=36, y=109)
        self.lamp_item = None
        self._draw_lamp(False)

        self.status_title = tk.StringVar(value="正在监控中")
        _ci = self.config.get("check_interval", 1.5)
        self.status_desc = tk.StringVar(value=f"每 {_ci} 秒检测一次，发现题目立即提醒")
        tk.Label(self.root, textvariable=self.status_title, font=("Microsoft YaHei", 13, "bold"),
                 fg=TEXT, bg=CARD).place(x=86, y=111)
        tk.Label(self.root, textvariable=self.status_desc, font=("Microsoft YaHei", 9),
                 fg=MUTED, bg=CARD).place(x=86, y=136)
        self.badge = tk.Label(self.root, text="运行中", font=("Microsoft YaHei", 9, "bold"),
                              fg=BLUE_DARK, bg=BLUE_LIGHT, padx=9, pady=3)
        self.badge.place(x=350, y=114)

        # 设置卡片
        c2 = tk.Canvas(self.root, width=420, height=56, highlightthickness=0, bd=0, bg=BG)
        c2.place(x=20, y=174)
        _round_rect(c2, 0, 0, 420, 56, 10, CARD)
        tk.Label(self.root, text="开机自动启动", font=("Microsoft YaHei", 10, "bold"),
                 fg=TEXT, bg=CARD).place(x=36, y=186)
        tk.Label(self.root, text="开机后自动在托盘运行", font=("Microsoft YaHei", 8),
                 fg=MUTED, bg=CARD).place(x=36, y=208)

        self.toggle = tk.Canvas(self.root, width=48, height=28, highlightthickness=0, bd=0, bg=CARD)
        self.toggle.place(x=374, y=188)
        self.toggle.bind("<Button-1>", self._on_toggle)
        self._draw_toggle(self.autostart_var.get())

        # 操作按钮
        self.remind_btn = tk.Button(
            self.root, text="立即提醒", command=self.manual_remind,
            font=("Microsoft YaHei", 11, "bold"), bg=BLUE, fg="#ffffff",
            activebackground=BLUE_DARK, activeforeground="#ffffff",
            relief=tk.FLAT, bd=0, cursor="hand2",
        )
        self.remind_btn.place(x=20, y=244, width=132, height=42)
        self.remind_btn.bind("<Enter>", lambda e: self.remind_btn.configure(bg=BLUE_DARK))
        self.remind_btn.bind("<Leave>", lambda e: self.remind_btn.configure(bg=BLUE))

        self.tray_btn = tk.Button(
            self.root, text="最小化到托盘", command=self.hide_to_tray,
            font=("Microsoft YaHei", 11), bg=CARD, fg="#5A6B7A",
            activebackground="#F0F7FD", activeforeground=TEXT,
            relief=tk.FLAT, bd=0, cursor="hand2",
            highlightbackground=LINE, highlightthickness=1,
        )
        self.settings_btn = tk.Button(
            self.root, text="设置", command=self.open_settings,
            font=("Microsoft YaHei", 11), bg=CARD, fg="#5A6B7A",
            activebackground="#F0F7FD", activeforeground=TEXT,
            relief=tk.FLAT, bd=0, cursor="hand2",
            highlightbackground=LINE, highlightthickness=1,
        )
        self.settings_btn.place(x=164, y=244, width=132, height=42)

        self.tray_btn.place(x=308, y=244, width=132, height=42)

        tk.Label(self.root, text="关闭窗口最小化到托盘 · 右键托盘图标退出 · 仅弹窗无声音",
                 font=("Microsoft YaHei", 8), fg="#A9B8C4", bg=BG).place(x=20, y=304)

    def _draw_lamp(self, found):
        c = self.status_lamp
        c.delete("all")
        color = "#FF6B6B" if found else "#1DB98A"
        halo = "#FFE0E0" if found else "#D8F5EA"
        c.create_oval(6, 6, 38, 38, fill=halo, outline="")
        c.create_oval(13, 13, 31, 31, fill=color, outline="")
        c.create_oval(19, 19, 25, 25, fill="#ffffff", outline="")

    def _draw_toggle(self, on):
        c = self.toggle
        c.delete("all")
        track = "#2196F3" if on else "#D5DCE8"
        _round_rect(c, 1, 4, 51, 26, 11, track)
        knob = 39 if on else 13
        c.create_oval(knob - 9, 6, knob + 9, 24, fill="#ffffff", outline="")

    def _on_toggle(self, _event=None):
        val = not self.autostart_var.get()
        self.autostart_var.set(val)
        self._draw_toggle(val)
        self.set_autostart(val)

    def is_autostart(self):
        try:
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ,
            )
            value, _ = winreg.QueryValueEx(key, APP_NAME)
            winreg.CloseKey(key)
            return bool(value)
        except Exception:
            return False

    def set_autostart(self, enable):
        try:
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_WRITE,
            )
            if enable:
                exe = sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__)
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, f'"{exe}"')
            else:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                except FileNotFoundError:
                    pass
            winreg.CloseKey(key)
        except Exception:
            pass

    def manual_remind(self):
        self.show_popup()

    def close_popup(self, popup):
        if self.current_popup is popup:
            self.current_popup = None
        try:
            popup.destroy()
        except Exception:
            pass

    def show_popup(self):
        play_sound(self.config.get("sound", "chime"))
        if self.current_popup is not None:
            try:
                if self.current_popup.winfo_exists():
                    self.current_popup.destroy()
            except Exception:
                pass
            self.current_popup = None

        popup = tk.Toplevel(self.root)
        self.current_popup = popup
        popup.title("做题提醒")
        try:
            popup.iconphoto(True, self._icon_photo)
        except Exception:
            pass
        popup.resizable(False, False)
        popup.attributes("-topmost", True)

        # 醒目闪烁外框
        shell = tk.Frame(popup, bg="#E53935", padx=7, pady=7)
        shell.pack(fill=tk.BOTH, expand=True)
        body = tk.Frame(shell, bg="#FFFFFF")
        body.pack(fill=tk.BOTH, expand=True)

        width, height = 520, 300
        x = (popup.winfo_screenwidth() // 2) - (width // 2)
        y = (popup.winfo_screenheight() // 2) - (height // 2) - 80
        popup.geometry(f"{width}x{height}+{x}+{y}")

        # 红色横幅
        banner = tk.Frame(body, bg="#E53935", height=56)
        banner.pack(fill=tk.X)
        tk.Label(banner, text="⚠  做 题 提 醒  ⚠", font=("Microsoft YaHei", 18, "bold"),
                 fg="#FFFFFF", bg="#E53935").pack(expand=True)

        content = tk.Frame(body, bg="#FFFFFF")
        content.pack(fill=tk.BOTH, expand=True, pady=14)

        tk.Label(content, text="该做题啦！", font=("Microsoft YaHei", 34, "bold"),
                 fg="#E53935", bg="#FFFFFF").pack()
        tk.Label(content, text="检测到老师发布的新题目，请立即作答",
                 font=("Microsoft YaHei", 12), fg="#455A64", bg="#FFFFFF").pack(pady=(6, 0))

        btn = tk.Button(
            content, text="知 道 了", font=("Microsoft YaHei", 13, "bold"),
            bg="#c62828", fg="#ffffff", activebackground="#d32f2f", activeforeground="#ffffff",
            relief=tk.FLAT, bd=0, width=18, height=2, cursor="hand2",
            command=lambda: self.close_popup(popup),
        )
        btn.pack(pady=(18, 0))

        popup.protocol("WM_DELETE_WINDOW", lambda: self.close_popup(popup))
        popup.focus_force()
        popup.lift()
        self.flash_popup(popup, shell, 0)

    def flash_popup(self, popup, shell, count):
        """外框红黄闪烁 10 次后固定红色。"""
        if not popup.winfo_exists() or count >= 20:
            return
        try:
            shell.configure(bg="#FFCA28" if count % 2 == 0 else "#E53935")
        except Exception:
            return
        popup.after(320, lambda: self.flash_popup(popup, shell, count + 1))

    def show_countdown(self, deadline, choice):
        """显示自动答题倒计时悬浮条（置顶 + 鼠标穿透，绝不遮挡点击）。
        deadline 为绝对时间戳，UI 自己每秒刷新，不受检测间隔影响。
        """
        self.countdown_deadline = deadline
        self.countdown_choice = choice
        if self.countdown_win is None or not self.countdown_win.winfo_exists():
            win = tk.Toplevel(self.root)
            self.countdown_win = win
            win.overrideredirect(True)          # 无边框
            win.attributes("-topmost", True)
            try:
                win.attributes("-alpha", 0.94)
            except Exception:
                pass
            # 放在屏幕正上方，远离底部题目条和选项，避免视觉干扰
            w, h = 300, 62
            sw = win.winfo_screenwidth()
            x = (sw - w) // 2
            win.geometry(f"{w}x{h}+{x}+26")
            shell = tk.Frame(win, bg="#263238", padx=2, pady=2)
            shell.pack(fill=tk.BOTH, expand=True)
            bar = tk.Frame(shell, bg="#263238")
            bar.pack(fill=tk.BOTH, expand=True)
            dot = tk.Canvas(bar, width=22, height=22, highlightthickness=0, bd=0, bg="#263238")
            dot.pack(side=tk.LEFT, padx=(10, 4), pady=20)
            dot.create_oval(2, 2, 20, 20, fill="#FFB300", outline="")
            dot.create_arc(5, 5, 17, 17, start=30, extent=300, style=tk.ARC, outline="#263238", width=2)
            dot.create_line(11, 11, 11, 5, fill="#263238", width=2)
            self.countdown_label = tk.Label(
                bar, text="", font=("Microsoft YaHei", 13, "bold"),
                fg="#FFFFFF", bg="#263238", justify=tk.LEFT,
            )
            self.countdown_label.pack(side=tk.LEFT, padx=(6, 12), pady=16)
            win.update_idletasks()
            make_click_through(win)
        self._tick_countdown()

    def _tick_countdown(self):
        """每秒刷新倒计时，与检测线程解耦。"""
        if self.countdown_win is None or not self.countdown_win.winfo_exists():
            return
        try:
            remain = self.countdown_deadline - time.time()
            sec = max(0, int(math.ceil(remain)))
            if sec > 0:
                text = f"{sec} 秒后自动选 {self.countdown_choice} 并提交"
            else:
                text = f"正在识别选项，将自动选 {self.countdown_choice} 并提交…"
            self.countdown_label.configure(text=text)
        except Exception:
            pass
        self.root.after(250, self._tick_countdown)

    def hide_countdown(self):
        if self.countdown_win is not None:
            try:
                if self.countdown_win.winfo_exists():
                    self.countdown_win.destroy()
            except Exception:
                pass
            self.countdown_win = None
            self.countdown_label = None

    def process_queue(self):
        try:
            while True:
                kind, data = self.msg_queue.get_nowait()
                if kind == "status":
                    self.status_var.set(data)
                    found = "发现题目" in data
                    self._draw_lamp(found)
                    self.status_title.set("发现题目，请及时作答！" if found else "正在监控中")
                    _ci = self.config.get("check_interval", 1.5)
                    self.status_desc.set("检测到老师发题，请立即作答" if found else f"每 {_ci} 秒检测一次，发现题目立即提醒")
                    self.badge.configure(
                        text="已发现题目" if found else "运行中",
                        fg="#FF7043" if found else "#2196F3",
                        bg="#FFF0EB" if found else "#E8F4FE",
                    )
                elif kind == "remind":
                    self.show_popup()
                elif kind == "close_popup":
                    if self.current_popup is not None:
                        self.close_popup(self.current_popup)
                elif kind == "countdown":
                    deadline, choice = data
                    self.show_countdown(deadline, choice)
                elif kind == "countdown_hide":
                    self.hide_countdown()
                elif kind == "callback":
                    data()
        except queue.Empty:
            pass
        if self.running:
            self.root.after(200, self.process_queue)

    def monitor(self):
        """每 1.5 秒全屏截图，检测底部橙色提交按钮。

        注意：不能用窗口 bbox 截图——DPI 缩放下 GetWindowRect 返回逻辑像素，
        ImageGrab 截取物理像素，两者不一致会把底部题目条截掉。
        """
        while not self.stop_event.is_set():
            detected = False
            submit_box = None
            circles = []
            img_size = (user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
            try:
                img = ImageGrab.grab()  # 全屏物理像素
                img_size = img.size
                arr = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
                submit_box = find_submit_button(arr, require_bottom=True)
                if submit_box is not None:
                    detected = True
                    circles = find_option_circles(arr, submit_box)
            except Exception:
                pass

            now = time.time()
            choice = str(self.config.get("auto_answer", "off") or "off")
            auto_on = choice in ("A", "B", "C", "D")
            try:
                delay = float(self.config.get("auto_delay", 10))
            except Exception:
                delay = 10

            if detected and not self.prompt_active:
                self.prompt_active = True
                self.last_remind_time = now
                self.question_start_time = now
                self.auto_answered = False
                self.msg_queue.put(("status", "状态：发现题目，请及时作答！"))
                # 开启自动答题时用顶部倒计时条代替大提醒框，避免弹窗遮挡网课界面
                if not auto_on:
                    self.msg_queue.put(("remind", None))
            elif detected and self.prompt_active:
                # 同一道题未做，按设定间隔重复提醒（自动答题模式下不弹大框）
                repeat_min = float(self.config.get("repeat_interval", 3) or 0)
                if repeat_min > 0 and not auto_on and now - self.last_remind_time >= repeat_min * 60:
                    self.last_remind_time = now
                    self.msg_queue.put(("remind", None))

                if auto_on and delay > 0 and not self.auto_answered:
                    elapsed = now - self.question_start_time
                    remain = delay - elapsed
                    if remain > 0:
                        # 倒计时悬浮提示（鼠标穿透，不影响孩子正常作答）
                        self.msg_queue.put(("countdown", (self.question_start_time + delay, choice)))
                    elif circles:
                        self.auto_answered = True   # 先置位，防止重复点击
                        # 收起倒计时条、顺手关掉可能残留的旧弹窗，再把网课窗口切前台
                        self.msg_queue.put(("countdown_hide", None))
                        self.msg_queue.put(("close_popup", None))
                        time.sleep(0.3)
                        focus_class_window()
                        idx = ord(choice) - ord('A')
                        if idx < len(circles):
                            cx, cy = circles[idx]
                            lx, ly = phys_to_logical(cx, cy, img_size)
                            click_at(lx, ly)
                            time.sleep(0.35)
                            sx = submit_box[0] + submit_box[2] // 2
                            sy = submit_box[1] + submit_box[3] // 2
                            sx, sy = phys_to_logical(sx, sy, img_size)
                            click_at(sx, sy)
                            self.msg_queue.put(("status", "状态：已自动选择 %s 并提交" % choice))
                    # 超时但没识别到圆圈：不置位，保持倒计时条（UI 显示"正在识别选项…"），下一帧重试
            elif not detected and self.prompt_active:
                self.prompt_active = False
                self.msg_queue.put(("countdown_hide", None))
                self.msg_queue.put(("status", "状态：监控中，未发现题目"))
                self.msg_queue.put(("close_popup", None))

            try:
                wait_sec = max(0.5, min(30.0, float(self.config.get("check_interval", 1.5))))
            except Exception:
                wait_sec = 1.5
            self.stop_event.wait(wait_sec)

    def open_settings(self):
        """打开设置窗口。"""
        if getattr(self, "_settings_win", None) is not None:
            try:
                if self._settings_win.winfo_exists():
                    self._settings_win.lift()
                    return
            except Exception:
                pass

        win = tk.Toplevel(self.root)
        self._settings_win = win
        win.title("设置")
        win.geometry("400x535")
        win.resizable(False, False)
        win.configure(bg="#F7FBFF")
        try:
            win.iconphoto(True, self._icon_photo)
        except Exception:
            pass
        win.transient(self.root)
        win.protocol("WM_DELETE_WINDOW", lambda: self._close_settings(win))

        BLUE = "#2196F3"
        TEXT = "#263238"
        MUTED = "#7A8C9B"
        CARD = "#FFFFFF"
        LINE = "#E4EFF8"

        tk.Label(win, text="设置", font=("Microsoft YaHei", 16, "bold"),
                 fg=TEXT, bg="#F7FBFF").place(x=24, y=20)
        tk.Label(win, text="调整提醒方式与检测节奏", font=("Microsoft YaHei", 9),
                 fg=MUTED, bg="#F7FBFF").place(x=24, y=48)
        sep = tk.Frame(win, bg=LINE, height=1)
        sep.place(x=24, y=74, width=352)

        # 声音设置
        c1 = tk.Canvas(win, width=352, height=124, highlightthickness=0, bd=0, bg="#F7FBFF")
        c1.place(x=24, y=90)
        _round_rect(c1, 0, 0, 352, 124, 10, CARD)
        tk.Label(win, text="提醒声音", font=("Microsoft YaHei", 11, "bold"),
                 fg=TEXT, bg=CARD).place(x=40, y=102)
        sound_var = tk.StringVar(value=self.config.get("sound", "chime"))
        sounds = [("off", "关闭（静音）"), ("system", "系统提示音"), ("chime", "叮咚双音")]
        for i, (val, label) in enumerate(sounds):
            tk.Radiobutton(win, text=label, variable=sound_var, value=val,
                           font=("Microsoft YaHei", 10), fg=TEXT, bg=CARD,
                           activebackground=CARD, selectcolor="#E8F4FE",
                           highlightthickness=0).place(x=56, y=128 + i * 26)

        # 间隔设置
        c2 = tk.Canvas(win, width=352, height=116, highlightthickness=0, bd=0, bg="#F7FBFF")
        c2.place(x=24, y=226)
        _round_rect(c2, 0, 0, 352, 116, 10, CARD)
        tk.Label(win, text="检测间隔（秒）", font=("Microsoft YaHei", 10, "bold"),
                 fg=TEXT, bg=CARD).place(x=40, y=238)
        check_var = tk.StringVar(value=str(self.config.get("check_interval", 1.5)))
        tk.Spinbox(win, from_=0.5, to=30.0, increment=0.5, textvariable=check_var,
                   width=8, font=("Microsoft YaHei", 10),
                   relief=tk.FLAT, highlightbackground=LINE, highlightthickness=1).place(x=270, y=234)
        tk.Label(win, text="屏幕检测频率，越小反应越快", font=("Microsoft YaHei", 8),
                 fg=MUTED, bg=CARD).place(x=40, y=262)

        tk.Label(win, text="重复提醒间隔（分钟）", font=("Microsoft YaHei", 10, "bold"),
                 fg=TEXT, bg=CARD).place(x=40, y=292)
        repeat_var = tk.StringVar(value=str(self.config.get("repeat_interval", 3)))
        tk.Spinbox(win, from_=0, to=60, increment=1, textvariable=repeat_var,
                   width=8, font=("Microsoft YaHei", 10),
                   relief=tk.FLAT, highlightbackground=LINE, highlightthickness=1).place(x=270, y=288)
        tk.Label(win, text="题目未做时每隔多久再提醒一次，0 为不重复",
                 font=("Microsoft YaHei", 8), fg=MUTED, bg=CARD).place(x=40, y=316)

        # 超时自动答题设置
        c3 = tk.Canvas(win, width=352, height=110, highlightthickness=0, bd=0, bg="#F7FBFF")
        c3.place(x=24, y=350)
        _round_rect(c3, 0, 0, 352, 110, 10, "#FFF8F0")
        tk.Label(win, text="超时自动答题", font=("Microsoft YaHei", 11, "bold"),
                 fg="#C62828", bg="#FFF8F0").place(x=40, y=362)
        tk.Label(win, text="超时未作答时自动选择固定选项并提交", font=("Microsoft YaHei", 8),
                 fg=MUTED, bg="#FFF8F0").place(x=40, y=384)
        answer_var = tk.StringVar(value=str(self.config.get("auto_answer", "off")))
        for i, (val, label) in enumerate([("off", "关闭"), ("A", "选 A"), ("B", "选 B"),
                                          ("C", "选 C"), ("D", "选 D")]):
            tk.Radiobutton(win, text=label, variable=answer_var, value=val,
                           font=("Microsoft YaHei", 9), fg=TEXT, bg="#FFF8F0",
                           activebackground="#FFF8F0", selectcolor="#FFE0B2",
                           highlightthickness=0).place(x=30 + i * 65, y=408)
        delay_var = tk.StringVar(value=str(self.config.get("auto_delay", 10)))
        tk.Label(win, text="等待(秒)", font=("Microsoft YaHei", 9),
                 fg=TEXT, bg="#FFF8F0").place(x=40, y=434)
        tk.Spinbox(win, from_=2, to=120, increment=1, textvariable=delay_var,
                   width=7, font=("Microsoft YaHei", 9),
                   relief=tk.FLAT, highlightbackground=LINE, highlightthickness=1).place(x=105, y=430)

        # 试听 + 保存
        def try_sound():
            play_sound(sound_var.get())

        def do_save():
            try:
                ci = float(check_var.get())
                if ci < 0.5 or ci > 30:
                    raise ValueError
            except Exception:
                ci = 1.5
            try:
                ri = float(repeat_var.get())
                if ri < 0 or ri > 60:
                    raise ValueError
            except Exception:
                ri = 3
            ans = answer_var.get()
            if ans not in ("off", "A", "B", "C", "D"):
                ans = "off"
            try:
                delay = float(delay_var.get())
                if delay < 2 or delay > 120:
                    raise ValueError
            except Exception:
                delay = 10
            self.config = {
                "sound": sound_var.get(), "check_interval": ci, "repeat_interval": ri,
                "auto_answer": ans, "auto_delay": delay,
            }
            save_config(self.config)
            # 重置自动答题状态，让新配置立即对当前题目生效
            self.question_start_time = time.time()
            self.auto_answered = False
            # 关掉旧的倒计时条；若仍开启自动答题，监控线程下一轮会重新显示
            self.msg_queue.put(("countdown_hide", None))
            # 立即刷新主界面文案，避免仍显示旧间隔
            try:
                found = self.prompt_active
                self.status_title.set("发现题目，请及时作答！" if found else "正在监控中")
                self.status_desc.set(
                    "检测到老师发题，请立即作答" if found
                    else "每 %g 秒检测一次，发现题目立即提醒" % ci
                )
            except Exception:
                pass
            self._close_settings(win)

        tk.Button(win, text="试听", command=try_sound, font=("Microsoft YaHei", 10),
                  bg=CARD, fg="#5A6B7A", relief=tk.FLAT, bd=0, cursor="hand2",
                  highlightbackground=LINE, highlightthickness=1).place(x=24, y=492, width=90, height=34)
        tk.Button(win, text="保存", command=do_save, font=("Microsoft YaHei", 11, "bold"),
                  bg=BLUE, fg="#ffffff", activebackground="#1976D2", activeforeground="#ffffff",
                  relief=tk.FLAT, bd=0, cursor="hand2").place(x=286, y=492, width=90, height=34)

    def _close_settings(self, win):
        self._settings_win = None
        try:
            win.destroy()
        except Exception:
            pass

    def setup_tray(self):
        menu = pystray.Menu(
            pystray.MenuItem("显示主界面", lambda: self.msg_queue.put(("callback", self.show_window)), default=True),
            pystray.MenuItem("立即提醒", lambda: self.msg_queue.put(("remind", None))),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", self.quit_app),
        )
        self.tray_icon = pystray.Icon(APP_NAME, make_icon_image(), APP_NAME, menu)
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

    def hide_to_tray(self):
        self.root.withdraw()

    def show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(300, lambda: self.root.attributes("-topmost", False))

    def quit_app(self):
        self.running = False
        self.stop_event.set()

        def stop_all():
            try:
                if self.tray_icon:
                    self.tray_icon.stop()
            except Exception:
                pass
            try:
                self.root.quit()
            except Exception:
                pass

        threading.Thread(target=stop_all, daemon=True).start()

    def run(self):
        self.setup_tray()
        threading.Thread(target=self.monitor, daemon=True).start()
        self.root.mainloop()


if __name__ == "__main__":
    if not acquire_single_instance() or find_existing_app_window():
        show_already_running_notice()
        # 提示窗口关闭后硬退出，杜绝残留进程
        os._exit(0)
    ReminderApp().run()

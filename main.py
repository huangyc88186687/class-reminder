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
from PIL import Image, ImageDraw, ImageGrab
import winreg
import ctypes
from ctypes import wintypes
import cv2
import numpy as np
import base64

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

APP_NAME = "网课做题提醒"
VERSION = "3.0"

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


def make_icon_image():
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((4, 4, 60, 60), fill=(66, 133, 244, 255), outline=(25, 75, 170, 255), width=3)
    draw.line((32, 32, 32, 17), fill=(255, 255, 255, 255), width=4)
    draw.line((32, 32, 45, 32), fill=(255, 255, 255, 255), width=4)
    draw.ellipse((29, 29, 35, 35), fill=(255, 255, 255, 255))
    return img


class ReminderApp:
    def __init__(self):
        self.msg_queue = queue.Queue()
        self.stop_event = threading.Event()
        self.running = True
        self.tray_icon = None
        self.current_popup = None
        self.prompt_active = False  # 题目弹窗当前是否存在

        self.root = tk.Tk()
        self.root.title(f"{APP_NAME} v{VERSION}")
        self.root.geometry("440x280")
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)

        self.status_var = tk.StringVar(value="状态：监控中，未发现题目")
        self.autostart_var = tk.BooleanVar(value=self.is_autostart())

        self.build_ui()
        self.root.after(200, self.process_queue)

    def build_ui(self):
        main = ttk.Frame(self.root, padding=16)
        main.pack(fill=tk.BOTH, expand=True)
        ttk.Label(main, text=f"{APP_NAME} v{VERSION}", font=("Microsoft YaHei", 15, "bold")).pack(anchor=tk.W)
        ttk.Label(
            main,
            text="检测网课页面内弹出的题目条，出现时提醒作答（仅弹窗，无声音）",
            font=("Microsoft YaHei", 9), foreground="#666666",
        ).pack(anchor=tk.W, pady=(4, 10))
        ttk.Label(
            main, textvariable=self.status_var, font=("Microsoft YaHei", 10),
            foreground="#1a73e8", wraplength=400, justify=tk.LEFT,
        ).pack(anchor=tk.W, pady=(0, 14))
        ttk.Checkbutton(main, text="开机自动启动", variable=self.autostart_var).pack(anchor=tk.W)

        btn_frame = ttk.Frame(main)
        btn_frame.pack(fill=tk.X, pady=(14, 4))
        ttk.Button(btn_frame, text="立即提醒", command=self.manual_remind, width=12).pack(side=tk.LEFT)
        ttk.Button(btn_frame, text="最小化到托盘", command=self.hide_to_tray, width=14).pack(side=tk.LEFT, padx=8)

        ttk.Label(
            main,
            text="使用方法：打开猿编程/猿辅导素养课，保持本程序运行。\n关闭窗口会最小化到托盘，右键托盘图标可退出。",
            font=("Microsoft YaHei", 8), foreground="#888888", wraplength=400, justify=tk.LEFT,
        ).pack(anchor=tk.W, pady=(10, 0))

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
        popup.resizable(False, False)
        popup.attributes("-topmost", True)

        width, height = 520, 290
        x = (popup.winfo_screenwidth() // 2) - (width // 2)
        y = (popup.winfo_screenheight() // 2) - (height // 2) - 60
        popup.geometry(f"{width}x{height}+{x}+{y}")

        # 简洁无边框样式
        inner = tk.Frame(popup, bg="#ffffff")
        inner.pack(fill=tk.BOTH, expand=True)

        banner = tk.Label(
            inner, text="⚠  做 题 提 醒  ⚠",
            font=("Microsoft YaHei", 15, "bold"), bg="#e53935", fg="#ffffff", pady=10,
        )
        banner.pack(fill=tk.X)

        body = tk.Frame(inner, bg="#ffffff")
        body.pack(fill=tk.BOTH, expand=True, pady=(18, 6))
        tk.Label(
            body, text="该做题啦！", font=("Microsoft YaHei", 30, "bold"),
            fg="#e53935", bg="#ffffff",
        ).pack()
        tk.Label(
            body, text="检测到老师发布的新题目，请立即作答",
            font=("Microsoft YaHei", 13), fg="#333333", bg="#ffffff",
        ).pack(pady=(10, 0))

        btn = tk.Button(
            inner, text="知 道 了", font=("Microsoft YaHei", 14, "bold"),
            bg="#c62828", fg="#ffffff", activebackground="#e53935", activeforeground="#ffffff",
            relief=tk.FLAT, width=16, height=2, cursor="hand2",
            command=lambda: self.close_popup(popup),
        )
        btn.pack(pady=(8, 16))

        popup.protocol("WM_DELETE_WINDOW", lambda: self.close_popup(popup))
        popup.focus_force()
        popup.lift()

    def process_queue(self):
        try:
            while True:
                kind, data = self.msg_queue.get_nowait()
                if kind == "status":
                    self.status_var.set(data)
                elif kind == "remind":
                    self.show_popup()
                elif kind == "close_popup":
                    if self.current_popup is not None:
                        self.close_popup(self.current_popup)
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
            try:
                img = ImageGrab.grab()  # 全屏物理像素
                arr = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
                if find_submit_button(arr, require_bottom=True) is not None:
                    detected = True
            except Exception:
                pass

            if detected and not self.prompt_active:
                self.prompt_active = True
                self.msg_queue.put(("status", "状态：发现题目，请及时作答！"))
                self.msg_queue.put(("remind", None))
            elif not detected and self.prompt_active:
                self.prompt_active = False
                self.msg_queue.put(("status", "状态：监控中，未发现题目"))
                self.msg_queue.put(("close_popup", None))

            self.stop_event.wait(1.5)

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
    ReminderApp().run()

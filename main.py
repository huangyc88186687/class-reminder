# -*- coding: utf-8 -*-
"""
网课助手 v3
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
from PIL import Image, ImageDraw, ImageGrab, ImageTk, ImageFilter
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

APP_NAME = "网课助手"
OLD_APP_NAME = "网课做题提醒"   # 旧版自启动注册表键名，升级时迁移后清除
VERSION = "4.0.2"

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
        if title.startswith(APP_NAME) or title.startswith(OLD_APP_NAME):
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
    tk.Label(body, text="已经在运行了", font=(FONT_NAME, 16, "bold"),
             fg=BLUE_DARK, bg="#FFFFFF").pack(pady=(16, 6))
    tk.Label(body, text="程序已在后台运行，不会重复打开。\n可在屏幕右下角系统托盘找到它。",
             font=(FONT_NAME, 10), fg=MUTED, bg="#FFFFFF",
             justify=tk.CENTER).pack()

    countdown_var = tk.StringVar(value="5 秒后自动关闭")
    tk.Label(body, textvariable=countdown_var, font=(FONT_NAME, 9),
             fg=MUTED, bg="#FFFFFF").pack(pady=(10, 0))

    closed = {"done": False}

    def close():
        if closed["done"]:
            return
        closed["done"] = True
        try:
            root.destroy()
        except Exception:
            pass

    tk.Button(body, text="确 定", command=close, font=(FONT_NAME, 11, "bold"),
              bg=BLUE_DARK, fg="#FFFFFF", activebackground=BLUE_DEEP,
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

# ---- 金币图标：内嵌游戏资源 icon_coin.png（40x40，exe 不依赖外部文件）----
COIN_ICON_B64 = "iVBORw0KGgoAAAANSUhEUgAAACgAAAAoCAYAAACM/rhtAAAD+klEQVR4nO2YzW7bRhDH/7OkRIlWJAVF4KIGlAZBm1cIkMI+1e6hOejgvkYN+OYHyK2A/BrpIYfm4MgnCQ7QV2iCAknQBjEKtIoi06I+dnpYi1oul5QopUVa5H+SyNmZH/djdnaBj1pPtGpD7tTqw3DwLTN2AdwEeBPA1tXr3wE6B/CSCO2SV3lMO297/wpg0HaaYBww83auQERdEFr+7vRRrnbLg7n3wPwgL1giIFEXREf+7uTpMvZikQHzvhOcuC2W8mxdOOWPt1nKs+DEbTHvO4vsM3uQO7V6MBw8BPPX1sYe4NQZwgeoAFCRVbsRgceADIBpj8BhWnQ69UuV77LmZyogd2r1y+G7n5lxx3znVAH3U46AFolHhMkbwrRvY8Qv5dK1u2mQ1iFm3neC4eChCUceULzFKDTk0nCA6tlCQ6J4i0GeGQt3VCz7cFt7MDhxWwz5fexLKkDxc7k0VJZGLwTkwAQRx/43k4OFgEHbvcdSnv1TcJmQQnxlru7kEDM/iDXy3j8coHyaw23GBgzAoO00zVRS+Gz5uZZXpm9m3g7aTlN/5sYtcKD/daqA2FgMyCMCDwGZlk40CQ8QVeVTbDCcqrG6FUO020RzkDu1enD57i/dmfdldirhEWH8mhJzKUvFBkeAMx/hs/hS8MvXrs/STjTEw3BwXzciD5lwk98Ewmf54EQFMThAxTDnos4SATIjtls49Qy4PwiT3vJgQPZiM2PpLPoiuakbCd8eSPYJk/P8VRqHqq1NllgRiwbIm7oFFeyBxivALWqbjDVn0XtwSzexzT95kbHxLyEO1aJIACZjRSzzNMPIzCfjVwLTi9XhZgp/JTgbhEIjI/lrLPMeJLyO2WhfKvtXuWq6PiCmwLSvRsMWy2TRhpjOY4Dj+e9lEnBeycAey2TR5+DLNAdpK3odOTV7LJMlAiRCW7eY9ubdLjYYxQbD3WSIyupQogK4m8qXvjD0WCZLBFjyKo91I3PFiSrDvcFqg194krDIUYnavZHc6szMoLPMe3DnbY+Iurrh5I09JRS3ckI6ag+2yYxBRF29/I/Xg4SW/tdcbVGjKsO7ndxDbSIP8G6ztSqSF5ZzisGQrKifOB29JiQP8L5Iz1myT5j8qU5xs6EiT5VVzid2sJnC5yI2vETU9femO7qNazYC0RGYo5KfQ1Wep230osooVvMXtaMXIrkrER0l/JsP/N3JU4I41p/JgXL4vpR6aLLcNlijlveahyA6NSHD58I6J5eVvCDlw6whiU7Le81DW5sP/uD+3736iCB537l88ugH8yC/rgjiuLzXPCT6MbME+eCv3/4/F5imrq6A718dcLKugE9LXuWnVa+AP2pd/Q3ZVfv3mrzPBgAAAABJRU5ErkJggg=="

try:
    COIN_ICON = Image.open(_io.BytesIO(base64.b64decode(COIN_ICON_B64))).convert("RGBA")
except Exception:
    COIN_ICON = None

# ---- 抢彩蛋：内嵌模板（截自真实游戏画面，含发光光晕，比官方干净贴图匹配更稳）----
# 三类好蛋可点：绿条纹蛋 / 橙白火箭 / 粉红机器人；紫色星星是 bad-boom 炸弹，仅用于排除。
EGG_TPL_B64 = {
    "green": (
        "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAQDAwMDAgQDAwMEBAQFBgoGBgUFBgwICQcKDgwPDg4MDQ0PERYTDxAVEQ0NExoTFRcY"
        "GRkZDxIbHRsYHRYYGRj/2wBDAQQEBAYFBgsGBgsYEA0QGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgY"
        "GBgYGBgYGBj/wAARCADIAK8DASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUF"
        "BAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVW"
        "V1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi"
        "4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAEC"
        "AxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVm"
        "Z2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq"
        "8vP09fb3+Pn6/9oADAMBAAIRAxEAPwD6949DRx6GpMGk7133PzxIbjIxQF5qRRkU4IetK5agRhfanhAe1SKhPap0iPpU3N4UbkSR"
        "e1SrF7VYSI45FV7q/trMEM+WHYdq4cXjqOFjz1ZWR3UsLKRKkPqBT9iKeSK5y48TO7FYMD61ly6tdyEjzWAr5LFcbYWDapas6/qy"
        "itTt90ION6g0qtAzYV1P4158bu5LZ858/Wmi6vBJlZXB+tcK44bfwaC5IdT0UqhGRg0xofTFcJFrN/bnh2Y+9atr4uMaAXi/lXpY"
        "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"
        "0kUUVBQD1px4GKKKBo//2Q=="
    ),
    "orange": (
        "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAQDAwMDAgQDAwMEBAQFBgoGBgUFBgwICQcKDgwPDg4MDQ0PERYTDxAVEQ0NExoTFRcY"
        "GRkZDxIbHRsYHRYYGRj/2wBDAQQEBAYFBgsGBgsYEA0QGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgY"
        "GBgYGBgYGBj/wAARCADXALkDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUF"
        "BAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVW"
        "V1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi"
        "4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAEC"
        "AxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVm"
        "Z2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq"
        "8vP09fb3+Pn6/9oADAMBAAIRAxEAPwD6PHWloCk08Ka+2ufiCQgB44qVaQCnhORzUNmsVqOVanjQ56UiRE1cihNYykkdlCk2MjiJ"
        "NWUgz1BqxBbEnOKvxW3OSK4p1D16OFuZy2/PSpo7Ylvu1eeOKE7nYCq0upW0BO35zXlYrNKGH/iSsexhclrVn7kbky2/tTjb+1Z0"
        "mv7VzHHj61AfEkmP9WK8WpxTgov4j3Y8LYp/ZNV7bK4xVSS1OT8tVE8Uxq+2WFqtRa5p9y+0nY3vXVheIsHV2mjkxfDOKprm5NCB"
        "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"
    ),
    "pink": (
        "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAQDAwMDAgQDAwMEBAQFBgoGBgUFBgwICQcKDgwPDg4MDQ0PERYTDxAVEQ0NExoTFRcY"
        "GRkZDxIbHRsYHRYYGRj/2wBDAQQEBAYFBgsGBgsYEA0QGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgY"
        "GBgYGBgYGBj/wAARCADNALkDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUF"
        "BAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVW"
        "V1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi"
        "4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAEC"
        "AxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVm"
        "Z2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq"
        "8vP09fb3+Pn6/9oADAMBAAIRAxEAPwD7bAyalVfzpqjmplHtXiQTselMrXNurKZs4x1rjNb1IbiAcqp4rqNfvltLEoD8xFeY6xdb"
        "ycGnXrP4D18jy6NSo6skbXhy3Oq62JG+5HyR6/5xXpGY7a18wgKqjNcR8P4sWLzEfeI/nWh431Iw2EcUJIZ8jj61y4SnKvUVOPU4"
        "c/xPsqkuyM7VvFcjXb29ufXpWGdR1Wcn96QKrW8H8bZyeauYANfdYfhrCU1eavI/M8Rn1VzaTshm7UD1uSDSfZp2OPOY96tWlpcX"
        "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"
        "HM/NMJzSZzSE4pHA53FopN30o3fSghyJ85FNzikzRmuM6nIM08MR0OabnNITyBTuXCprqdTpOIdNBzyTk06W7255qpZybNMj/wB2"
        "qNxcEsQK5YP3z6ueM9nQjYu/bCW4NSC9PrWE1zt4oFyMZJr04u0TyHmclLRnRrfY70PqIC9f1rnPtyD5iagl1AEEg1ambQzaS3Z0"
        "R1M88/rUQ1TL435rlJ9SOeDjFNgvWZySaOdmizmSe53MWp+ZDnd0pj3xPeudtLk+WeakNycdaUZsyxGaTfU1XvW9aqyXWe9UGmJ/"
        "iqIyn1ocjzamPlLqWnuc96gaX3qEsT1pCc1NzgqVnJji2T1pM+9Nop3MGx2fejOabRSFcdRTaKdxEm/6Ub/pTM0ZrkOnmH7siljV"
        "pJljXOW4qPJ7Vf0aAy3+89FGaic+VXN8LTdasoGncqbayVVzwvNYN1eqB8pBFdHfOjQMjdxXI31lsYyRuzJ/d9Kww3vNs9jNrU7R"
        "RHLeASgAZBHNV3u32rg4OarSHaxYjcKrtv6tuyOhr0Oh8vKTuW2umC4zwCarveMQQDzURVjyc1G0ZJqkS6jFMrE8nk1YtpSMDFVl"
        "jxyx4p7ShcbMDFDEpu50NiwMDc5bNTEsTWTYXZDjJGD6Vq45zng1nF6nTUnzJWDnvRRRWq1MQoooo0ATODRmg9aSi4C5oBzSU4dK"
        "SAKKKKoBtFFFcpo2OXg5rd0ZfLtXk9awh0/Cuhsfl0kEdaxxK909bJ43qt9ivfTEcVh3Vwyg4J54rUvm3A5rAu3Jm2dhRh422JzS"
        "q3U1K7EDKkDPtUZUlqGJZ8mlArt6HjWGFARzQQBgYzipD0pjHGKaJkiCYAAkDsap43KKuTncOe1Vc80rmcixbtscAda6GFy8Cse3"
        "Fc3F/rlrZtZWFt+NSkb09Yl7tmm0hbCqB0pxHzVZVhKKcADxSY4zmgVhKKKKEIKKKKoAooopXA//2Q=="
    ),
    "pink_small": (
        "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAQDAwMDAgQDAwMEBAQFBgoGBgUFBgwICQcKDgwPDg4MDQ0PERYTDxAVEQ0NExoTFRcY"
        "GRkZDxIbHRsYHRYYGRj/2wBDAQQEBAYFBgsGBgsYEA0QGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgY"
        "GBgYGBgYGBj/wAARCADcANwDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUF"
        "BAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVW"
        "V1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi"
        "4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAEC"
        "AxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVm"
        "Z2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq"
        "8vP09fb3+Pn6/9oADAMBAAIRAxEAPwD3kygDimGWkKMe1IYzX6PdH5EmIzkjrXS213NBapHGQFwD0Fc4YjtHB61rJdIIVUgZAxWF"
        "eKkdmHrWNA6hOT98fkKDd3DY+YflVBbmMtxip1mjPpmuZwiuh1+1cna5bSeYnDEH8BU8cW4hj1NRwbGIrUgjj6nIxXNUmoq9jro0"
        "+Z2GxW2ccE1Z8mONcuwX0qNroB/KhUlz3qxbWMkuXuCee3pXz+NzTk0p6s+pwOSyqR56miKzXSg7Io9xoY3DL83y+wrRlgjiX5VF"
        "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"
        "zyub5p6suC+ZAKeupJ/FWUxJFRnrUPEyWxp9Wg1qdBHf2zn74BqYSK/3WBrlyOOODTllmUjEh496tY6S3MpYBPZnVDjpTgawYtSm"
        "QANzVlNWTjeMV1QxkJbnNLCzizWoqtDewSqMOo9qm81D0NdKqRezMXFrdGaxx3qJnOOtDHmo2Oa+dSPRjEC3vTCT60McCmg5FXYt"
        "ICxFN30uaQ4oKsKHPrT99RZFGRRzNByk2/3pwkqtupd1aKTJ5C2JPpR5nNVPMpRIK1VVi9mWjJijzOKqmT3pPM7Zp+1YezLJlpDK"
        "fWqxk560hcYqXWY/ZLsTmU1GZD61AXzSbj61lKozRUyUyZ71GXOetJnimHJNZubLUbDt5PekySaNvPWlwR0Gam49gyQKQdakWN3G"
        "cU8Wrk8cUXQ+dIhGelB684q4tk38TcVMLNMcnNS0jN1omYDk5Bwfap1ecLxIavLaxKeBzT/KUfwimpuOzMZVIvoQlhio885ppJzR"
        "k00WkDcikAxRk00sc9aq5SQZpCRSdaQ9KEVYMijIppPNGTTtcdgz6UZpmTSgkilsCQZOaAaSnDpRzDsgY8dKYGNOJNA5GaOYdrCF"
        "jmkJyKdjJqWGNWIzzSvYlzSK+ccUoUscDOa0lgiz92plijXooFS2ZutYzVtZSPSpEs/WtIAY6UmAD0pXM3WbKy2aAZNSLAijhRU3"
        "akqJGbnJjQi+lKFA6CloqLE6hSjGKSimKwvFGfSkooCx/9k="
    ),
    "purple": (
        "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAQDAwMDAgQDAwMEBAQFBgoGBgUFBgwICQcKDgwPDg4MDQ0PERYTDxAVEQ0NExoTFRcY"
        "GRkZDxIbHRsYHRYYGRj/2wBDAQQEBAYFBgsGBgsYEA0QGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgYGBgY"
        "GBgYGBgYGBj/wAARCADIAMgDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUF"
        "BAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVW"
        "V1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi"
        "4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAEC"
        "AxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVm"
        "Z2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq"
        "8vP09fb3+Pn6/9oADAMBAAIRAxEAPwD7K2+9G33pcUuB6GrufGWGbR70YqTaPekC0uYagMxShakCU9UHpTuUqZEEFPWPNSrH7VMs"
        "dF+xtGkVxHThDReXVrp9s091IqKO5PX8K8+1z4mGJmj0uAALnLtzXZhcDWxT/drQ66eGcjv3TaD83H4CqqQC5l4OYl6n1rxOTxZ4"
        "g1fUorSPUWQyvtVUY17rp1t9j0KCFyWk2jJJ5NeZn2CeCjab1PbwOCUZJsrXWI0woAHYCsi4kJBx1rR1KXZHnNcrcaqYJSzFevQ1"
        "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"
    ),
}

EGG_TEMPLATES = {}
for _k, _b in EGG_TPL_B64.items():
    try:
        EGG_TEMPLATES[_k] = cv2.imdecode(np.frombuffer(base64.b64decode(_b), np.uint8), cv2.IMREAD_COLOR)
    except Exception:
        pass

EGG_BOMB_KEY = "purple"          # 紫色星星 = 炸弹，绝不点击
# 560/3尺度是召回底线：真机帧上再缩图或减尺度都会漏蛋。速度靠灰度匹配提升
# （模板与工作图都预转灰度），实测比彩色匹配快 2.3 倍且召回完全一致。
EGG_WORK_W = 560                 # 检测工作图宽度
# 模板源自 1920 宽截图；工作图始终只取输入的左侧 72%。
# 全屏最大化时，彩蛋在工作图里的像素尺寸与屏幕分辨率无关，因此模板应一次性
# 缩放到固定工作尺寸（不要先按分辨率缩模板再缩放工作图，那会丢细节）。
EGG_TPL_WORK_SCALE = EGG_WORK_W / (0.72 * 1920.0)
EGG_SCALES = (0.75, 1.0, 1.25)
EGG_THRESHOLD = 0.76

# 灰度模板按工作图宽度缓存；每轮检测只把工作图转一次灰度，不再重采样模板。
EGG_TPL_CACHE = {}


def _egg_templates_for_width(work_w):
    cached = EGG_TPL_CACHE.get(work_w)
    if cached is not None:
        return cached
    base_scale = work_w / (0.72 * 1920.0)
    scaled = {}
    for name, tpl in EGG_TEMPLATES.items():
        if tpl is None or tpl.size == 0:
            continue
        gray = cv2.cvtColor(tpl, cv2.COLOR_BGR2GRAY)
        bw = max(10, int(tpl.shape[1] * base_scale))
        bh = max(10, int(tpl.shape[0] * base_scale))
        for scale in EGG_SCALES:
            scaled[(name, scale)] = cv2.resize(
                gray, (max(10, int(bw * scale)), max(10, int(bh * scale)))
            )
    EGG_TPL_CACHE[work_w] = scaled
    return scaled


def egg_game_active(img_bgr):
    """轻量门控：判断当前是否为彩蛋游戏画面。只做像素统计，几乎零开销。
    游戏画面左 72% 是大面积青蓝天空/草地，且左上角有橙色倒计时徽章。
    """
    h, w = img_bgr.shape[:2]
    if h < 200 or w < 300:
        return False
    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    region = hsv[int(0.06*h):int(0.94*h), 0:int(0.72*w)]
    if region.size == 0:
        return False
    cyan = np.count_nonzero((region[:,:,0] >= 75) & (region[:,:,0] <= 105) & (region[:,:,1] > 55))
    if cyan / max(1, region.shape[0]*region.shape[1]) < 0.28:
        return False
    badge = hsv[int(0.06*h):int(0.20*h), 0:int(0.14*w)]
    if badge.size == 0:
        return False
    orange = np.count_nonzero((badge[:,:,0] >= 5) & (badge[:,:,0] <= 25) &
                              (badge[:,:,1] > 120) & (badge[:,:,2] > 140))
    return orange / max(1, badge.shape[0]*badge.shape[1]) >= 0.012


def detect_eggs(img_bgr):
    """返回 (好蛋中心[(x,y,score)], 炸弹中心[(x,y)])，坐标为输入图的物理像素。
    先按宽度归一化到 EGG_WORK_W（尺度因此与屏幕分辨率无关），多尺度模板匹配 + NMS，
    最后排除炸弹附近的好蛋：宁可漏点，绝不误点 bad-boom。
    """
    H0, W0 = img_bgr.shape[:2]
    oy = int(0.06 * H0)
    crop = img_bgr[oy:int(0.94*H0), 0:int(0.72*W0)]
    if crop.size == 0:
        return [], []
    # 统一归一化到固定小图：真机 2560×1600 实测全尺寸检测一轮 3.5 秒，
    # 5 秒游戏根本来不及点击；小图 + 灰度匹配约 0.1 秒/轮。真实屏幕是原生渲染，
    # 归一化不会像"缩放过的合成图再缩小"那样丢细节。
    work_w = EGG_WORK_W
    sc = work_w / crop.shape[1]
    work = cv2.resize(crop, (work_w, max(1, int(crop.shape[0]*sc))))
    work = cv2.cvtColor(work, cv2.COLOR_BGR2GRAY)
    H, W = work.shape[:2]
    good, bad = [], []
    templates = _egg_templates_for_width(work_w)
    for (name, _scale), tt in templates.items():
        if tt.shape[0] > H or tt.shape[1] > W:
            continue
        res = cv2.matchTemplate(work, tt, cv2.TM_CCOEFF_NORMED)
        ys, xs = np.where(res >= EGG_THRESHOLD)
        for x, y in zip(xs, ys):
            cx, cy = x + tt.shape[1]//2, y + tt.shape[0]//2
            (bad if name == EGG_BOMB_KEY else good).append((cx, cy, float(res[y, x])))

    def _nms(items, dist):
        items.sort(key=lambda p: -p[2])
        out = []
        for p in items:
            if all(abs(p[0]-q[0]) > dist or abs(p[1]-q[1]) > dist for q in out):
                out.append(p)
        return out

    bad = _nms(bad, 26)
    good = [g for g in good if all(abs(g[0]-b[0]) > 45 or abs(g[1]-b[1]) > 45 for b in bad)]
    good = _nms(good, 26)
    out_good = [(int(cx/sc), int(oy + cy/sc), score) for cx, cy, score in good]
    out_bad = [(int(cx/sc), int(oy + cy/sc)) for cx, cy, _ in bad]
    return out_good, out_bad




# ---- 自动点击中间（西瓜三选一 / 猴子红包）：独立于抢彩蛋的课堂动画点击 ----
# 模板截自真实课堂动画：melon=中间西瓜（草帽+脸，1920 宽截图）；monkey=猴子头部（2557 宽截图）。
# 这两个场景与彩蛋游戏无关，由主界面独立开关（middle_click）控制。
MIDDLE_TPL_B64 = {
    "melon": (
        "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",
        1920.0,
    ),
    "monkey": (
        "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se9chRStrcweGg6iq21QUUUUzcKKKKACiiigAooooAKKKKACiiigAr0v4PvJ/bV6gzsMOTXnVpaz3t2ltbRtJI5wFUZr3fwN4UHhrSXechruf75H8I9KipJKOp5ma1oxouD3Z1dFFFcR8wFFFFABRRRQAUUUUAFFFFABRRRQAUUUUAFFFFABRRRQAUUUUAFFFFABRRRQAUUUUAFFFFABRRRQAUUUUAFFFFABRRRQAUUUUAFFFFABRRRQAUUUUAFFFFABRRRQAUUUUAFFFFABRRRjNABRVO71XTbDP2y9hix2Zua5q/8AiX4ds2ZIna4Yf3elWqcmaQo1KnwRbNbxF4W0zxLaCO9UpKv3Jl6j6+teUa38M9f0wvLZxrfQDnMX3gPcVrX3xev/ADCthYwIvZnyTWTP8UfE0wI82NAeMKK6YRktz18JQxtHSNrdmcZLFLDKY5o2jcdVYYIplWL28mv7x7mc5dutV60Peje2u4UUUUDCiiigAooooAKKKKACiiigAooooAKKKKAHIjyOERSzHoBXVaJ8Pdf1iRWMItoOpllOOPauWileGUSRnDDoa6a0+IPiWzt1hhvSEXoDQ/I5sR7dq1G3zPWfDXgfSfDmJo83N13lcdPoK6avFrb4teIYiBNFbzDvuWug074tWcnGo2QjPrGTXPOnJu58/XwOKbc5q7PSaKwbDxl4d1GMNFqCIx/hkODW5FLHNGJIZFdT0KnNYuDW6OCUJQdpKw6iiipJCiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAoqOe4gtojJcTJEgGSXOK4nWvifpGnlorBDdyjjd/DVxpuWxpSozqu0Fc7rBPasvUfEeh6VkX2pQRsP4A2T+VeK6z8QPEWrO6fbWt4D0jiG3j8K5eSWSVy8sjOx7sc1tGgup61HJ5PWrK3oev6p8W9Ph3x6XZSTsOkj8LXF6n8RfEepAqLgWy+kPFclRWqilsenSy+hT2jd+ZPc3t3eSeZdXMkrerNmoKKKo7EktEFFFFAwooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooAUMVOVJB9q1LHxJrenMv2XUZlVf4d2RWVRQTKEZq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",
        2557.0,
    ),
}

MIDDLE_TEMPLATES = {}
for _k, (_b, _sw) in MIDDLE_TPL_B64.items():
    try:
        MIDDLE_TEMPLATES[_k] = (
            cv2.imdecode(np.frombuffer(base64.b64decode(_b), np.uint8), cv2.IMREAD_COLOR),
            _sw,
        )
    except Exception:
        pass

MIDDLE_WORK_W = 640              # 全帧归一化工作图宽度
MIDDLE_SCALES = (0.8, 1.0, 1.2)
MIDDLE_KEEP = 0.72               # 西瓜聚类收集阈值
MIDDLE_STRONG = 0.85             # 少于 3 个命中时的高分门槛（模板即中间西瓜的脸）
MIDDLE_MONKEY_THR = 0.80
_MIDDLE_CACHE = {}


def _middle_templates_for_width(work_w):
    """按工作图宽度缓存灰度多尺度模板（源图宽度不同，分别归一）。"""
    cached = _MIDDLE_CACHE.get(work_w)
    if cached is not None:
        return cached
    scaled = {}
    for name, (tpl, src_w) in MIDDLE_TEMPLATES.items():
        if tpl is None or tpl.size == 0:
            continue
        gray = cv2.cvtColor(tpl, cv2.COLOR_BGR2GRAY)
        base = work_w / src_w
        bw = max(10, int(tpl.shape[1] * base))
        bh = max(10, int(tpl.shape[0] * base))
        for scale in MIDDLE_SCALES:
            scaled[(name, scale)] = cv2.resize(
                gray, (max(10, int(bw * scale)), max(10, int(bh * scale))))
    _MIDDLE_CACHE[work_w] = scaled
    return scaled


def detect_middle_click(img_bgr):
    """识别「点中间」类课堂动画，返回 (物理x, 物理y, 类型) 或 None。

    西瓜三选一：收集 >=MIDDLE_KEEP 的命中并 NMS；>=3 个取 x 中位数（真中间）；
    1~2 个时仅当最高分 >=MIDDLE_STRONG 才点——模板本身就是中间西瓜的脸，
    实测中间 0.93 / 左 0.74 / 右 0.57，高分命中即中间瓜。
    猴子红包：单命中（实测 0.99）即点其中心。
    """
    H0, W0 = img_bgr.shape[:2]
    if H0 < 240 or W0 < 400:
        return None
    work_w = MIDDLE_WORK_W
    sc = work_w / W0
    work = cv2.cvtColor(cv2.resize(img_bgr, (work_w, max(1, int(H0 * sc)))),
                        cv2.COLOR_BGR2GRAY)
    H, W = work.shape[:2]
    templates = _middle_templates_for_width(work_w)
    melon_hits, monkey_best = [], None
    for (name, _s), tt in templates.items():
        if tt.shape[0] > H or tt.shape[1] > W:
            continue
        res = cv2.matchTemplate(work, tt, cv2.TM_CCOEFF_NORMED)
        if name == "monkey":
            _mn, mx, _ml, loc = cv2.minMaxLoc(res)
            if mx >= MIDDLE_MONKEY_THR and (monkey_best is None or mx > monkey_best[2]):
                monkey_best = (loc[0] + tt.shape[1] // 2,
                               loc[1] + tt.shape[0] // 2, float(mx))
            continue
        ys, xs = np.where(res >= MIDDLE_KEEP)
        for x, y in zip(xs, ys):
            melon_hits.append((x + tt.shape[1] // 2, y + tt.shape[0] // 2,
                               float(res[y, x])))

    def _nms(items, dist):
        items.sort(key=lambda p: -p[2])
        out = []
        for p in items:
            if all(abs(p[0] - q[0]) > dist or abs(p[1] - q[1]) > dist for q in out):
                out.append(p)
        return out

    if monkey_best is not None:
        return (int(monkey_best[0] / sc), int(monkey_best[1] / sc), "monkey")
    melon_hits = _nms(melon_hits, 30)
    if not melon_hits:
        return None
    if len(melon_hits) >= 3:
        pick = sorted(melon_hits, key=lambda p: p[0])[len(melon_hits) // 2]
    else:
        pick = melon_hits[0]
        if pick[2] < MIDDLE_STRONG:
            return None
    return (int(pick[0] / sc), int(pick[1] / sc), "melon")


DEFAULT_CONFIG = {
    "sound": "chime",          # off / system / chime
    "check_interval": 1.5,     # 秒
    "repeat_interval": 3,      # 分钟，0 表示不重复提醒
    "auto_answer": "off",      # off / A / B，超时自动选择的固定选项
    "auto_delay": 10,          # 秒，题目出现后多久自动选择
    "egg_catch": False,        # 自动抢彩蛋开关，默认关闭
    "egg_interval": 0.15,      # 抢彩蛋检测/点击间隔，秒
    "egg_priority": "score",   # score=按匹配分数 / near=先点离上一发最近的
    "middle_click": False,     # 动画自动点击：西瓜三选一点中间、猴子红包点中心（独立于抢彩蛋）
    "coin_total": 0,           # 累计领取金币：彩蛋每个 1 枚，三瓜两枣每次点击 30 枚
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
        # v3.5c：检测提速后旧默认间隔 0.30 已不合算，老配置一次性迁到新默认
        if cfg.get("egg_interval") == 0.30:
            cfg["egg_interval"] = 0.15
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


def egg_click_at(x, y):
    """抢彩蛋专用快速点击：按下/抬起间隔缩短到 20ms，5 秒限时内尽量多点几个。

    与 click_at 分开是因为做题自动提交需要稳（80ms），抢彩蛋要快。
    """
    try:
        user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
        user32.SetCursorPos(int(x), int(y))
        user32.mouse_event.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                      wintypes.DWORD, ctypes.c_void_p]
        user32.mouse_event(0x0002, 0, 0, 0, 0)   # LEFTDOWN
        time.sleep(0.02)
        user32.mouse_event(0x0004, 0, 0, 0, 0)   # LEFTUP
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


# ---------- 设计令牌：全 UI 颜色的唯一来源，界面代码不再出现散落的十六进制值 ----------
BLUE = "#2196F3"         # 主色（图标、描边、开关）
BLUE_DARK = "#1976D2"    # 主色加深（按钮底，白字 4.6:1 过 AA）
BLUE_DEEP = "#1565C0"    # 主色最深（按钮按下）
BLUE_LIGHT = "#E8F4FE"   # 主色浅底（悬停、选中）
BG = "#F7FBFF"           # 窗口底色
CARD = "#FFFFFF"         # 卡片底色
TEXT = "#263238"         # 主文字（白底 13.3:1）
MUTED = "#5A6B7A"        # 次要文字（白底 5.5:1，过 WCAG AA 4.5:1）
LINE = "#E4EFF8"         # 分隔线 / 描边
LINE_STRONG = "#C9DCEE"   # 弹窗分隔线（白底上需比 LINE 更明确）
WARN_TINT = "#FFF8F0"   # 设置页警示卡浅底
WARN_TEXT = "#C62828"   # 警示卡标题红
WARN_ACCENT = "#FFE0B2" # 警示卡单选钮选中色
OK_TINT = "#F1FBF5"     # 设置页绿色卡浅底
MIDDLE_TINT = "#EDF3FE"  # 设置页「动画自动点击」卡浅蓝底
OK_TEXT = "#2E7D32"    # 绿色卡标题绿
OK_ACCENT = "#C8E6C9"   # 绿色卡单选钮选中色
DANGER_TINT = "#FFF5F4"  # 状态卡"发现题目"浅红底
DANGER = "#FF5A52"       # 状态图标红
DANGER_HALO = "#FDDDDB"  # 状态图标红晕
OK = "#22B573"           # 状态图标绿
OK_HALO = "#D6F1E4"      # 状态图标绿晕
# 尺度令牌：圆角取 4/8/12/16 刻度；间距只用 4/8/12/16/24
FONT_NAME = "Microsoft YaHei"
RADIUS_CARD = 16
RADIUS_BTN = 12
GAP_BLOCK = 16           # 块外间距（卡片之间）
EDGE_CONTROL = "#6E8090"  # 交互控件边界色（对浅底 ≥3:1，WCAG 1.4.11）
SWITCH_OFF = "#C3D2E2"   # 开关关闭态轨道（白卡上边界可辨）
FOCUS_RING = "#1565C0"   # 焦点环（白底 5.7:1 / 浅蓝底 5.2:1）

# 提醒弹窗专用令牌：红色按"描边/标题/按钮/按下"四个角色分层，
# 原实现同一屏里混了 #E53935 / #c62828 / #d32f2f 三个红，层级不清。
POPUP_RING = "#E53935"      # 呼吸描边红（醒目，不承载文字）
POPUP_RING_ALT = "#FFC44D"  # 呼吸描边闪烁态（琥珀，弱于正红，长时间不刺眼）
DANGER_TEXT = "#D32F2F"     # 弹窗标题红（白底 4.9:1，过 WCAG AA）
DANGER_BTN = "#C62828"      # 弹窗主按钮底（白字 6.0:1）
DANGER_BTN_HOVER = "#D32F2F"
DANGER_BTN_PRESS = "#A71E1E"
POPUP_R = 14                # 弹窗圆角
POPUP_BORDER = 2            # 呼吸描边宽度


def _sys_anim_enabled():
    """读系统「减少动态效果」设置；用户关闭动画时全部降级为直接呈现。"""
    try:
        v = ctypes.c_int(1)
        ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(v), 0)
        return bool(v.value)
    except Exception:
        return True


# ---------- 液态玻璃渲染：对自绘渐变底做真高斯模糊，叠加色调 / 亮边 / 高光 / 软阴影 ----------

def _hex_rgb(value):
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def _rgb_hex(r, g, b):
    return "#%02X%02X%02X" % (max(0, min(255, int(r))), max(0, min(255, int(g))),
                              max(0, min(255, int(b))))


def _lerp_color(c1, c2, t):
    a, b = _hex_rgb(c1), _hex_rgb(c2)
    return _rgb_hex(*(a[i] + (b[i] - a[i]) * t for i in range(3)))


def _make_bg_gradient(w, h):
    """液态玻璃底图：柔和蓝白纵向渐变 + 左上柔光晕。"""
    top, bottom = (234, 244, 253), (214, 234, 250)
    col = Image.new("RGB", (1, h))
    px = col.load()
    for y in range(h):
        t = y / max(h - 1, 1)
        px[0, y] = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
    img = col.resize((w, h))
    glow = Image.new("L", (w, h), 0)
    ImageDraw.Draw(glow).ellipse([-int(w * 0.3), -int(h * 0.4), int(w * 0.72), int(h * 0.42)], fill=80)
    glow = glow.filter(ImageFilter.GaussianBlur(int(h * 0.16)))
    return Image.composite(Image.new("RGB", (w, h), (255, 255, 255)), img, glow)


GLASS_PAD = 14  # 卡片图外扩边距，容纳软阴影


def _glass_card(bg_blurred, x, y, w, h, r=16, tint=(255, 255, 255), frost=0.70):
    """磨砂玻璃卡片。bg_blurred 为整窗渐变的模糊版；
    frost=0 全透出模糊底，frost=1 纯色实体。返回 RGBA 图（含 pad 边距与软阴影）。"""
    W, H = w + GLASS_PAD * 2, h + GLASS_PAD * 2
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    # 软阴影：带蓝灰色调比纯黑自然
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle(
        [GLASS_PAD + 1, GLASS_PAD + 5, GLASS_PAD + w - 1, GLASS_PAD + h + 5],
        radius=r, fill=(40, 70, 110, 62))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(6)))
    # 卡体：真实模糊的背景区域 + 色调叠加
    body = bg_blurred.crop((x, y, x + w, y + h)).convert("RGBA")
    body = Image.blend(body, Image.new("RGBA", (w, h), tint + (255,)), frost)
    # 斜向高光带（玻璃受光面）
    sheen = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(sheen).polygon(
        [(0, 0), (int(w * 0.62), 0), (int(w * 0.16), h), (0, h)], fill=(255, 255, 255, 36))
    sheen = sheen.filter(ImageFilter.GaussianBlur(8))
    body.alpha_composite(sheen)
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, w - 1, h - 1], radius=r, fill=255)
    img.paste(body, (GLASS_PAD, GLASS_PAD), mask)
    # 亮边：外圈 1px 亮线 + 内圈柔光，模拟玻璃折射轮廓
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([GLASS_PAD, GLASS_PAD, GLASS_PAD + w - 1, GLASS_PAD + h - 1],
                        radius=r, outline=(255, 255, 255, 170), width=1)
    d.rounded_rectangle([GLASS_PAD + 2, GLASS_PAD + 2, GLASS_PAD + w - 3, GLASS_PAD + h - 3],
                        radius=max(r - 2, 4), outline=(255, 255, 255, 80), width=1)
    return img


def _frost_hex(bg_blurred, x, y, w, h, tint, frost):
    """取样磨砂卡体的平均色（供叠在卡面上的原生控件做背景色）。"""
    body = bg_blurred.crop((x, y, x + w, y + h)).convert("RGB")
    r, g, b = body.resize((1, 1), Image.BILINEAR).getpixel((0, 0))
    tr, tg, tb = tint
    return _rgb_hex(r + (tr - r) * frost, g + (tg - g) * frost, b + (tb - b) * frost)


def _draw_lamp_pil(draw, ox, oy, found):
    """状态灯图标画在玻璃卡图内。ox/oy 为灯 40x40 区域左上角在图内的坐标。"""
    color = _hex_rgb(DANGER if found else OK)
    halo = _hex_rgb(DANGER_HALO if found else OK_HALO)
    draw.ellipse([ox + 4, oy + 4, ox + 36, oy + 36], fill=halo + (255,))
    draw.ellipse([ox + 9, oy + 9, ox + 31, oy + 31], fill=color + (255,))
    if found:
        draw.ellipse([ox + 18.6, oy + 13.5, ox + 21.4, oy + 22.5], fill=(255, 255, 255, 255))
        draw.ellipse([ox + 18.6, oy + 24.5, ox + 21.4, oy + 27.3], fill=(255, 255, 255, 255))
    else:
        draw.line([ox + 14.5, oy + 20.5, ox + 18.5, oy + 24.5, ox + 25.5, oy + 15.5],
                  fill=(255, 255, 255, 255), width=3, joint="curve")


def _round_rect(canvas, x1, y1, x2, y2, r, fill, outline=""):
    """在 Canvas 上画圆角矩形（用矩形+圆形拼合）。"""
    canvas.create_rectangle(x1 + r, y1, x2 - r, y2, fill=fill, outline=outline)
    canvas.create_rectangle(x1, y1 + r, x2, y2 - r, fill=fill, outline=outline)
    canvas.create_oval(x1, y1, x1 + 2 * r, y1 + 2 * r, fill=fill, outline=outline)
    canvas.create_oval(x2 - 2 * r, y1, x2, y1 + 2 * r, fill=fill, outline=outline)
    canvas.create_oval(x1, y2 - 2 * r, x1 + 2 * r, y2, fill=fill, outline=outline)
    canvas.create_oval(x2 - 2 * r, y2 - 2 * r, x2, y2, fill=fill, outline=outline)


# ---------------- 提醒弹窗渲染管线 ----------------

def _popup_dpi_scale(widget):
    """系统 DPI 缩放比（96 DPI = 1.0）。几何尺寸随屏幕密度放大，
    字号用点数交给 Tk 自己缩放，两者比例始终一致，不会出现字挤或字溢。"""
    try:
        s = float(widget.tk.call("tk", "scaling"))
    except Exception:
        s = 1.333
    return max(0.85, min(1.75, s / 1.333))


def _measure_popup_frame(popup):
    """量出 Windows 窗口装饰（标题栏 + 边框）占用的额外尺寸与客户区偏移。

    Tk on Windows 的 wm geometry 宽高含装饰，直接设 WxH 会让客户区短一截，
    Canvas 底部就露出生后的窗口内容。先量一次差值，后面按差值补偿。
    """
    try:
        hwnd = int(popup.winfo_id())
        parent = ctypes.windll.user32.GetParent(hwnd)
        if parent:
            hwnd = parent
        u = ctypes.windll.user32
        ext = wintypes.RECT()
        u.GetWindowRect(hwnd, ctypes.byref(ext))
        cl = wintypes.RECT()
        u.GetClientRect(hwnd, ctypes.byref(cl))
        pt = wintypes.POINT(0, 0)
        u.ClientToScreen(hwnd, ctypes.byref(pt))
        dw = (ext.right - ext.left) - (cl.right - cl.left)
        dh = (ext.bottom - ext.top) - (cl.bottom - cl.top)
        return dw, dh, pt.x - ext.left, pt.y - ext.top
    except Exception:
        return 0, 0, 0, 0


def _popup_fit_scale(sw, scale):
    """按屏幕可用宽度收敛缩放比。

    小笔记本、竖屏显示器或分屏时，弹窗按比例缩小而不是溢出屏幕外。
    """
    max_w = max(220, sw - 64)
    s = min(scale, max_w / 424.0)
    return max(0.75, min(1.75, s))


def _fit_popup(popup, W, H, x, y):
    """把弹窗客户区放到 W×H、屏幕逻辑坐标 (x, y)。

    Tk on Windows 的 geometry 宽高就是客户区尺寸；但 +x/+y 指的是窗口外部原点，
    而 Win11 的 DWM 阴影会让客户区原点右移/下移一点，这里只补偿位置偏移，
    尺寸不补偿（补了会把画布挤小，Canvas 反而画不满）。

    返回 (宽, 高, 外部x, 外部y)，供滑入动画复用同一组尺寸，
    只改 x 就能平移，不会让窗口在动画中忽大忽小。
    """
    try:
        popup.geometry("%dx%d+%d+%d" % (W, H, 0, 0))
        popup.update_idletasks()
        popup.update()
        _dw, _dh, ox, oy = _measure_popup_frame(popup)
        ext_x, ext_y = int(x - ox), int(y - oy)
        popup.geometry("%dx%d+%d+%d" % (W, H, ext_x, ext_y))
        # 窗口管理器重定位是异步的：按实测差值迭代收敛，确保客户区落在目标坐标
        for _ in range(3):
            popup.update_idletasks()
            popup.update()
            time.sleep(0.02)
            dx = int(x - popup.winfo_rootx())
            dy = int(y - popup.winfo_rooty())
            if dx == 0 and dy == 0:
                break
            ext_x += dx
            ext_y += dy
            popup.geometry("%dx%d+%d+%d" % (W, H, ext_x, ext_y))
        return W, H, ext_x, ext_y
    except Exception:
        popup.geometry("%dx%d+%d+%d" % (W, H, x, y))
        return W, H, x, y





def _render_popup_icon(px):
    """提醒图标：红色圆底 + 白色感叹号。

    原实现用 Unicode "⚠"，Windows 会把它渲染成彩色 emoji，跟红色主题不搭，
    且不同系统/字体下形态不一致，改为自绘。
    """
    img = Image.new("RGBA", (px, px), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([0, 0, px - 1, px - 1], fill=_hex_rgb(POPUP_RING) + (255,))
    cx = px / 2.0
    bar_w = max(2.0, px * 0.11)
    d.rounded_rectangle([cx - bar_w / 2, px * 0.25, cx + bar_w / 2, px * 0.56],
                        radius=bar_w / 2, fill=(255, 255, 255, 255))
    dot_r = max(1.8, px * 0.075)
    d.ellipse([cx - dot_r, px * 0.67 - dot_r, cx + dot_r, px * 0.67 + dot_r],
              fill=(255, 255, 255, 255))
    return img


def _render_popup_bg(w, h, r=POPUP_R, icon_px=0, icon_x=0, icon_y=0,
                     ring_color=POPUP_RING, ring_w=POPUP_BORDER):
    """弹窗底图：白色圆角卡 + 顶部浅红晕 + 多层模拟软阴影 + 图标 + 呼吸描边环。

    阴影用多层外扩浅色描边模拟——Tk 的 PhotoImage 不支持 alpha 通道，
    直接叠带透明度的图会露底色。
    描边环也在 PIL 里画：用 Tk 的 create_arc 拼圆角描边会在四角留缺口。
    """
    img = Image.new("RGB", (w, h), (247, 251, 255))
    d = ImageDraw.Draw(img)
    for exp, col in ((9, (226, 234, 243)), (6, (234, 240, 247)), (3, (241, 246, 251))):
        d.rounded_rectangle([-exp, -exp, w - 1 + exp, h - 1 + exp],
                            radius=r + exp, outline=col, width=2)
    d.rounded_rectangle([1, 1, w - 2, h - 2], radius=r, fill=(255, 255, 255))

    # 顶部浅红晕：一点警示氛围，不整片通红
    glow = Image.new("L", (w, h), 0)
    ImageDraw.Draw(glow).ellipse([-w * 0.28, -h * 0.80, w * 0.94, h * 0.30], fill=130)
    glow = glow.filter(ImageFilter.GaussianBlur(max(8, int(h * 0.18))))
    body = Image.composite(Image.new("RGB", (w, h), (255, 245, 244)), img, glow)

    # 图标直接画进底图，边缘抗锯齿更干净
    if icon_px > 0:
        icon = _render_popup_icon(icon_px)
        body.paste(icon, (int(icon_x), int(icon_y)), icon)

    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([1, 1, w - 2, h - 2], radius=r, fill=255)
    out = Image.composite(body, img, mask)

    # 呼吸描边环（贴卡片内缘，不越出图片边界）
    if ring_color:
        ImageDraw.Draw(out).rounded_rectangle(
            [1, 1, w - 2, h - 2], radius=r, outline=_hex_rgb(ring_color), width=ring_w)
    return out


def _render_switch_track(w, h, color):
    """抗锯齿开关轨道：4× 超采样后缩小。

    Tkinter 原生 Canvas 在 Windows 无抗锯齿，轨道靠矩形+椭圆拼合，
    放大后边缘全是锯齿。PIL 超采样渲染再缩回，边缘平滑。
    """
    ss = 4
    img = Image.new("RGB", (w * ss, h * ss), (255, 255, 255))
    ImageDraw.Draw(img).rounded_rectangle(
        [0, 0, w * ss - 1, h * ss - 1], radius=h * ss // 2,
        fill=_hex_rgb(color))
    return img.resize((w, h), Image.LANCZOS)


def _render_switch_knob(d=18):
    """抗锯齿开关滑块：白圆 + 浅灰描边，透明底。"""
    ss = 4
    img = Image.new("RGBA", (d * ss, d * ss), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse([1, 1, d * ss - 2, d * ss - 2],
                 fill=(255, 255, 255, 255), outline=_hex_rgb(EDGE_CONTROL) + (255,),
                 width=1 * ss)
    return img.resize((d, d), Image.LANCZOS)


def _render_popup_button(w, h, r, fill, focus=False):
    """弹窗主按钮：圆角实心红 + 顶部微高光。

    focus=True 时在四周留 3px 画焦点环。四态统一按 pad 外扩，
    切换时按钮本体不会跳动。
    """
    pad = 4
    img = Image.new("RGB", (w + pad * 2, h + pad * 2), (255, 255, 255))
    d = ImageDraw.Draw(img)
    if focus:
        d.rounded_rectangle([0, 0, w + pad * 2 - 1, h + pad * 2 - 1],
                            radius=r + pad, outline=_hex_rgb(FOCUS_RING), width=2)
    d.rounded_rectangle([pad, pad, pad + w - 1, pad + h - 1], radius=r,
                         fill=_hex_rgb(fill))
    hl = Image.new("L", (w, h), 0)
    ImageDraw.Draw(hl).rounded_rectangle([1, 1, w - 2, int(h * 0.55)],
                                         radius=r, fill=24)
    hi = Image.composite(Image.new("RGB", (w, h), (255, 255, 255)),
                         img.crop((pad, pad, pad + w, pad + h)), hl)
    img.paste(hi, (pad, pad))
    return img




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
        self.egg_hits = 0              # 本次运行累计抢到的好蛋数
        try:
            self.coin_total = max(0, int(self.config.get("coin_total", 0)))
        except Exception:
            self.coin_total = 0
        self.egg_recent = []           # [(x, y, t)] 近期点过的位置，避免动画残留重复点
        self.egg_in_game = False       # 当前是否处于彩蛋游戏画面

        self.root = tk.Tk()
        self.root.title(f"{APP_NAME} v{VERSION}")
        try:
            self._icon_img = make_icon_image()
            self._icon_photo = ImageTk.PhotoImage(self._icon_img)
            self.root.iconphoto(True, self._icon_photo)
        except Exception:
            pass
        self.root.geometry("460x500")
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)

        self.status_var = tk.StringVar(value="状态：监控中，未发现题目")
        self.status_title = tk.StringVar(value="正在监控中")
        self.status_desc = tk.StringVar(value=f"每 {self.config.get('check_interval', 1.5)} 秒检测一次，发现题目立即提醒")
        self.autostart_var = tk.BooleanVar(value=self.is_autostart())
        self.egg_var = tk.BooleanVar(value=bool(self.config.get("egg_catch", False)))
        self.middle_var = tk.BooleanVar(value=bool(self.config.get("middle_click", False)))
        self.egg_desc = tk.StringVar(value=self._egg_desc_text())

        self.build_ui()
        self.root.after(200, self.process_queue)

    def build_ui(self):
        """液态玻璃主界面：单画布 + 渐变底 + 真磨砂卡片 + 短时缓动动画。"""
        self.CARD_COLOR = CARD
        W, H = 460, 500
        self._ui_imgs = []            # PhotoImage 引用，防 GC
        self._buttons = {}
        self._switches = {}
        self._status_found = False
        self._status_anim = None
        self._anim = _sys_anim_enabled()  # 系统开启「减少动态效果」时全部动画降级为直接呈现

        bg = _make_bg_gradient(W, H)
        self._bg_blur = bg.filter(ImageFilter.GaussianBlur(16))
        self.cv = tk.Canvas(self.root, width=W, height=H, highlightthickness=0, bd=0)
        self.cv.pack(fill=tk.BOTH, expand=True)
        ph = ImageTk.PhotoImage(bg)
        self._ui_imgs.append(ph)
        self.cv.create_image(0, 0, image=ph, anchor="nw")

        # ---- 品牌区 ----
        self.cv.create_oval(22, 24, 64, 66, fill=BLUE, outline="")
        self.cv.create_rectangle(33, 37, 53, 53, fill="#ffffff", outline="")
        self.cv.create_line(43, 37, 43, 53, fill=BLUE, width=2)
        self.cv.create_line(32, 55, 54, 55, fill="#ffffff", width=2)
        self.cv.create_text(78, 26, anchor="nw", text=APP_NAME,
                            font=(FONT_NAME, 16, "bold"), fill=TEXT)
        self.cv.create_text(78, 52, anchor="nw", text="自动识别题目 · 及时提醒作答",
                            font=(FONT_NAME, 9), fill=MUTED)
        self.cv.create_text(440, 30, anchor="ne", text="v" + VERSION,
                            font=(FONT_NAME, 9), fill=MUTED)
        self.cv.create_line(20, 80, 440, 80, fill="#C6DCF0")

        # ---- 状态卡片（整卡 + 状态灯预渲染成两帧，切换时交叉淡化）----
        card_idle = _glass_card(self._bg_blur, 20, 94, 420, 70, r=RADIUS_CARD, frost=0.70)
        _draw_lamp_pil(ImageDraw.Draw(card_idle), 30, 29, False)
        card_found = _glass_card(self._bg_blur, 20, 94, 420, 70, r=16,
                                 tint=(255, 232, 229), frost=0.58)
        _draw_lamp_pil(ImageDraw.Draw(card_found), 30, 29, True)
        self._card_idle_img, self._card_found_img = card_idle, card_found
        self._status_cur_img = card_idle
        self._card_photo = ImageTk.PhotoImage(card_idle)
        self._ui_imgs.append(self._card_photo)
        self._card_item = self.cv.create_image(20 - GLASS_PAD, 94 - GLASS_PAD,
                                               image=self._card_photo, anchor="nw")

        self._t_status_title = self.cv.create_text(
            86, 111, anchor="nw", text=self.status_title.get(),
            font=(FONT_NAME, 13, "bold"), fill=TEXT)
        self._t_status_desc = self.cv.create_text(
            86, 136, anchor="nw", text=self.status_desc.get(),
            font=(FONT_NAME, 9), fill=MUTED)

        # ---- 累计金币（状态卡右侧，图标来自游戏资源，内嵌进 exe）----
        if COIN_ICON is not None:
            try:
                _coin_ph = ImageTk.PhotoImage(COIN_ICON.resize((24, 24), Image.LANCZOS))
                self._ui_imgs.append(_coin_ph)
                self.cv.create_image(352, 117, image=_coin_ph, anchor="nw")
                self._t_coin = self.cv.create_text(
                    382, 129, anchor="center", text=str(self.coin_total),
                    font=(FONT_NAME, 13, "bold"), fill="#C77800")
            except Exception:
                pass

        # ---- 设置卡片 / 抢彩蛋卡片 ----
        self._paste_card(self._bg_blur, 20, 180, 420, 56, r=RADIUS_CARD)
        self._paste_card(self._bg_blur, 20, 252, 420, 56, r=RADIUS_CARD)
        self.cv.create_text(36, 192, anchor="nw", text="开机自动启动",
                            font=(FONT_NAME, 10, "bold"), fill=TEXT)
        self.cv.create_text(36, 214, anchor="nw", text="开机后自动在托盘运行",
                            font=(FONT_NAME, 9), fill=MUTED)
        self._create_switch(374, 194, bool(self.autostart_var.get()), "autostart")
        self.cv.create_text(36, 264, anchor="nw", text="自动抢彩蛋",
                            font=(FONT_NAME, 10, "bold"), fill=TEXT)
        self._t_egg_desc = self.cv.create_text(36, 286, anchor="nw", text=self.egg_desc.get(),
                                               font=(FONT_NAME, 9), fill=MUTED)
        self._create_switch(374, 266, bool(self.egg_var.get()), "egg")

        # ---- 动画自动点击卡片（独立于抢彩蛋）----
        self._paste_card(self._bg_blur, 20, 324, 420, 56, r=RADIUS_CARD)
        self.cv.create_text(36, 336, anchor="nw", text="动画自动点击",
                            font=(FONT_NAME, 10, "bold"), fill=TEXT)
        self.cv.create_text(36, 358, anchor="nw", text="三瓜两枣 · 30金币自动点击",
                            font=(FONT_NAME, 9), fill=MUTED)
        self._create_switch(374, 338, bool(self.middle_var.get()), "middle")

        # ---- 操作按钮 ----
        self._glass_button(20, 396, 132, 42, "立即提醒", self.manual_remind,
                           primary=True, font=(FONT_NAME, 11, "bold"))
        self._glass_button(164, 396, 132, 42, "设置", self.open_settings,
                           font=(FONT_NAME, 11))
        self._glass_button(308, 396, 132, 42, "最小化到托盘", self.hide_to_tray,
                           font=(FONT_NAME, 11))

        self.cv.create_text(20, 454, anchor="nw",
                            text="关闭窗口最小化到托盘 · 右键托盘图标退出 · 仅弹窗无声音",
                            font=(FONT_NAME, 9), fill=MUTED)

        # ---- 文案变量接到画布文本 ----
        self.status_title.trace_add(
            "write", lambda *_: self.cv.itemconfig(self._t_status_title, text=self.status_title.get()))
        self.status_desc.trace_add(
            "write", lambda *_: self.cv.itemconfig(self._t_status_desc, text=self.status_desc.get()))
        self.egg_desc.trace_add(
            "write", lambda *_: self.cv.itemconfig(self._t_egg_desc, text=self.egg_desc.get()))
        self._apply_status_style(bool(self.prompt_active))

        # ---- 键盘可达性：Tab 循环移动焦点，空格/回车激活，焦点环可视化 ----
        self._focusables = [
            ("switch", "autostart", (370, 190, 430, 226)),
            ("switch", "egg", (370, 262, 430, 298)),
            ("switch", "middle", (370, 334, 430, 370)),
            ("button", "btn_20_396", (17, 393, 155, 441)),
            ("button", "btn_164_396", (161, 393, 299, 441)),
            ("button", "btn_308_396", (305, 393, 443, 441)),
        ]
        self._focus_idx = -1
        self._focus_item = None
        self.root.bind("<Tab>", self._focus_next)
        self.root.bind("<Return>", self._focus_activate)
        self.root.bind("<space>", self._focus_activate)

        # ---- 窗口淡入 ----
        if self._anim:
            try:
                self.root.attributes("-alpha", 0.0)
            except Exception:
                pass

            def _fade(i=0):
                try:
                    self.root.attributes("-alpha", min((i + 1) / 5.0, 1.0))
                except Exception:
                    return
                if i < 4:
                    self.root.after(30, _fade, i + 1)

            self.root.after(30, _fade)

    def _focus_next(self, _e=None):
        """Tab：焦点在 开关×2 + 按钮×3 间循环。"""
        self._focus_idx = (self._focus_idx + 1) % len(self._focusables)
        self._focus_draw()
        return "break"  # 阻止 Tk 默认焦点遍历

    def _focus_draw(self):
        if self._focus_item:
            self.cv.delete(self._focus_item)
            self._focus_item = None
        if self._focus_idx < 0:
            return
        x1, y1, x2, y2 = self._focusables[self._focus_idx][2]
        self._focus_item = self.cv.create_rectangle(
            x1, y1, x2, y2, outline=FOCUS_RING, width=2, dash=(4, 3))

    def _focus_activate(self, _e=None):
        if self._focus_idx < 0:
            return
        kind, key, _bb = self._focusables[self._focus_idx]
        if kind == "switch":
            self._switches[key]["cmd"]()
        else:
            self._buttons[key]["cmd"]()

    def _paste_card(self, bg_blur, x, y, w, h, r=RADIUS_CARD, tint=(255, 255, 255), frost=0.70):
        """生成磨砂卡片并贴到主画布。"""
        p = ImageTk.PhotoImage(_glass_card(bg_blur, x, y, w, h, r=r, tint=tint, frost=frost))
        self._ui_imgs.append(p)
        return self.cv.create_image(x - GLASS_PAD, y - GLASS_PAD, image=p, anchor="nw")

    def _apply_status_style(self, found):
        """发现题目→浅红玻璃卡 + 红色感叹号；监控中→白玻璃卡 + 绿色对勾。
        整卡（含状态灯）预渲染成两帧，切换时 150ms 交叉淡化。"""
        if self._status_found == found:
            return
        self._status_found = found
        tgt = self._card_found_img if found else self._card_idle_img
        cur = self._status_cur_img
        if self._status_anim:
            for aid in self._status_anim:
                try:
                    self.root.after_cancel(aid)
                except Exception:
                    pass
        item = self._card_item
        if not self._anim:
            ph = ImageTk.PhotoImage(tgt)
            self._ui_imgs.append(ph)
            self.cv.itemconfig(item, image=ph)
            self._status_cur_img = tgt
            return

        def step(t, cur=cur):
            ph = ImageTk.PhotoImage(Image.blend(cur, tgt, t))
            self._ui_imgs.append(ph)
            self.cv.itemconfig(item, image=ph)

        self._status_anim = [self.root.after(i * 25, step, i / 6.0) for i in range(1, 7)]
        self._status_cur_img = tgt

    def _create_switch(self, x, y, on, name):
        """在主画布创建玻璃开关。轨道/滑块均为 PIL 4× 超采样渲染，边缘平滑。"""
        color = BLUE if on else SWITCH_OFF
        x1, y1, w, h = x + 1, y + 4, 50, 22
        tag = "sw_" + name

        # 轨道两态预渲染，切换时换图；不再用矩形+椭圆拼合（Windows 下锯齿明显）
        track_pils = {"on": _render_switch_track(w, h, BLUE),
                      "off": _render_switch_track(w, h, SWITCH_OFF)}
        track_photos = {k: ImageTk.PhotoImage(v) for k, v in track_pils.items()}
        self._ui_imgs.extend(track_photos.values())
        ids = [self.cv.create_image(x1, y1, image=track_photos["on" if on else "off"],
                                    anchor="nw", tags=tag)]

        knob_photo = ImageTk.PhotoImage(_render_switch_knob(18))
        self._ui_imgs.append(knob_photo)
        pos = 30 if on else 4
        knob = self.cv.create_image(x + pos, y + 6, image=knob_photo,
                                    anchor="nw", tags=tag)
        handler = {"autostart": self._on_toggle, "egg": self._on_egg_toggle,
                   "middle": self._on_middle_toggle}[name]
        self._switches[name] = {"ids": ids, "knob": knob, "x": x, "y": y,
                                "pos": pos, "color": color, "on": on, "anim": None,
                                "cmd": handler, "track_photos": track_photos}
        self.cv.tag_bind(tag, "<Button-1>", handler)
        self.cv.tag_bind(tag, "<Enter>", lambda e: self.cv.configure(cursor="hand2"))
        self.cv.tag_bind(tag, "<Leave>", lambda e: self.cv.configure(cursor=""))

    def _set_switch(self, name, on):
        """开关缓动：滑块位移 + 轨道变色，约 120ms。"""
        sw = self._switches[name]
        if sw["on"] == on:
            return
        sw["on"] = on
        if sw["anim"]:
            for aid in sw["anim"]:
                try:
                    self.root.after_cancel(aid)
                except Exception:
                    pass
        x, y = sw["x"], sw["y"]
        p0, p1 = sw["pos"], (30 if on else 4)
        knob, ids = sw["knob"], sw["ids"]
        photos = sw["track_photos"]

        def set_track(key):
            for iid in ids:
                self.cv.itemconfig(iid, image=photos[key])

        if not self._anim:
            self.cv.coords(knob, x + p1, y + 6)
            set_track("on" if on else "off")
            sw["pos"], sw["color"] = p1, (BLUE if on else SWITCH_OFF)
            sw["anim"] = None
            return

        def frame(i):
            t = i / 5.0
            px = p0 + (p1 - p0) * t
            self.cv.coords(knob, x + px, y + 6)
            # 轨道在中点换图：位移过半时切色，视觉上更自然
            set_track("on" if (t >= 0.5) == on else "off")
            if i < 5:
                sw["anim"] = self.root.after(24, frame, i + 1)
            else:
                sw["anim"] = None

        frame(1)
        sw["pos"], sw["color"] = p1, (BLUE if on else SWITCH_OFF)

    def _glass_button(self, x, y, w, h, text, command, primary=False,
                      font=(FONT_NAME, 11)):
        """玻璃按钮：预渲染 常态/悬停/按下 三态，悬停约 66ms 交叉淡化。"""
        if primary:
            states = [((13, 71, 161), 0.92), ((10, 60, 143), 0.93), ((8, 50, 122), 0.94)]
            fill = "#ffffff"
        else:
            states = [((255, 255, 255), 0.62), ((255, 255, 255), 0.78), ((255, 255, 255), 0.86)]
            fill = MUTED
        imgs = [_glass_card(self._bg_blur, x, y, w, h, r=RADIUS_BTN, tint=t, frost=f) for t, f in states]
        photos = [ImageTk.PhotoImage(i) for i in imgs]
        self._ui_imgs.extend(photos)
        tag = "btn_%d_%d" % (x, y)
        cid = self.cv.create_image(x - GLASS_PAD, y - GLASS_PAD, image=photos[0], anchor="nw", tags=tag)
        self.cv.create_text(x + w / 2, y + h / 2, text=text, font=font, fill=fill,
                            anchor="center", tags=tag)
        self._buttons[tag] = {"imgs": imgs, "cur": imgs[0], "cid": cid, "state": 0,
                              "anim": None, "cmd": command}

        def press(_e=None):
            self._btn_face(tag, 2)
            command()

        self.cv.tag_bind(tag, "<Enter>", lambda e: self._btn_face(tag, 1))
        self.cv.tag_bind(tag, "<Leave>", lambda e: self._btn_face(tag, 0))
        self.cv.tag_bind(tag, "<Button-1>", press)
        self.cv.tag_bind(tag, "<Enter>", lambda e: (self._btn_face(tag, 1),
                                                    self.cv.configure(cursor="hand2")))
        self.cv.tag_bind(tag, "<Leave>", lambda e: (self._btn_face(tag, 0),
                                                    self.cv.configure(cursor="")))

    def _btn_face(self, tag, state):
        info = self._buttons[tag]
        if info["anim"]:
            for aid in info["anim"]:
                try:
                    self.root.after_cancel(aid)
                except Exception:
                    pass
        tgt = info["imgs"][state]
        cur = info["cur"]
        if cur is tgt:
            return
        info["cur"] = tgt
        cid = info["cid"]
        if not self._anim:
            ph = ImageTk.PhotoImage(tgt)
            self._ui_imgs.append(ph)
            self.cv.itemconfig(cid, image=ph)
            return

        def step(t, cur=cur):
            ph = ImageTk.PhotoImage(Image.blend(cur, tgt, t))
            self._ui_imgs.append(ph)
            self.cv.itemconfig(cid, image=ph)

        info["anim"] = [self.root.after(i * 22, step, i / 3.0) for i in range(1, 4)]

    def _egg_desc_text(self):
        if not self.egg_var.get():
            return "关闭 · 不干预屏幕点击"
        return "已抢到 %d 个 · 自动避开炸弹" % self.egg_hits

    def _on_toggle(self, _event=None):
        val = not self.autostart_var.get()
        self.autostart_var.set(val)
        self._set_switch("autostart", val)
        self.set_autostart(val)

    def _on_middle_toggle(self, _event=None):
        val = not self.middle_var.get()
        self.middle_var.set(val)
        self._set_switch("middle", val)
        self.config["middle_click"] = val
        save_config(self.config)

    def _middle_click_tick(self, mid, now_t, img_size):
        """动画自动点击状态机，每轮检测调用一次。

        mid 为 detect_middle_click 结果（None 或 (x, y, kind)）。
        - 西瓜：同一轮动画内同位置（±80px）只点一次；动画消失 2 秒后视为
          新一轮，清空位置记忆——否则 90 秒记忆会吞掉后续轮次导致金币漏算。
        - 猴子接红包：共 3 次，首点后隔 3 秒补点两次；场景消失超过 6 秒取消
          剩余补点，避免在已切换的页面上盲点。
        """
        # 场景消失 2 秒 → 新一轮，清空同位置记忆（关键：防漏算）
        if mid:
            self.middle_last_seen = now_t
        elif now_t - getattr(self, "middle_last_seen", 0) > 2.0:
            self.middle_hist = []
        self.middle_hist = [r for r in getattr(self, "middle_hist", [])
                            if now_t - r[2] < 90]
        pending = getattr(self, "monkey_pending", 0)
        if mid:
            self.monkey_last_seen = now_t
        if mid and mid[2] == "monkey" and pending > 0:
            # 猴子连点进行中：到点就补点（不查 middle_hist，属于同一轮）
            if now_t >= getattr(self, "monkey_next_t", 0):
                focus_class_window()
                lx, ly = phys_to_logical(mid[0], mid[1], img_size)
                if click_at(lx, ly):
                    pending -= 1
                    self.monkey_pending = pending
                    self.monkey_next_t = now_t + 3
                    self.msg_queue.put(
                        ("status", "状态：猴子红包点击 %d/3" % (3 - pending)))
                    self.msg_queue.put(("coin_add", 30))
        elif mid:
            fresh = all(abs(mid[0] - rx) > 80 or abs(mid[1] - ry) > 80
                        for rx, ry, _t in self.middle_hist)
            if fresh:
                focus_class_window()
                lx, ly = phys_to_logical(mid[0], mid[1], img_size)
                if click_at(lx, ly):
                    self.middle_hist.append((mid[0], mid[1], now_t))
                    if mid[2] == "monkey":
                        self.monkey_pending = 2
                        self.monkey_next_t = now_t + 3
                        self.msg_queue.put(("status", "状态：猴子红包点击 1/3"))
                        self.msg_queue.put(("coin_add", 30))
                    else:
                        self.msg_queue.put(("status", "状态：已自动点击动画（西瓜·中间）"))
                        self.msg_queue.put(("coin_add", 30))
        elif pending > 0 and now_t - getattr(self, "monkey_last_seen", 0) > 6:
            self.monkey_pending = 0

    def _on_egg_toggle(self, _event=None):
        val = not self.egg_var.get()
        self.egg_var.set(val)
        self._set_switch("egg", val)
        self.config["egg_catch"] = val
        save_config(self.config)
        self.egg_hits = 0
        self.egg_recent = []
        self.egg_desc.set(self._egg_desc_text())
        try:
            if self.tray_icon is not None:
                self.tray_icon.update_menu()
        except Exception:
            pass

    def is_autostart(self):
        try:
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ,
            )
            try:
                value, _ = winreg.QueryValueEx(key, APP_NAME)
                return bool(value)
            except FileNotFoundError:
                # 旧版用旧软件名注册，迁移前先认出来，避免升级后开关被误判为关闭
                value, _ = winreg.QueryValueEx(key, OLD_APP_NAME)
                return bool(value)
        except Exception:
            return False
        finally:
            try:
                winreg.CloseKey(key)
            except Exception:
                pass

    def set_autostart(self, enable):
        try:
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_WRITE,
            )
            # 无论本次开关如何，都清掉旧软件名留下的项：否则开机时会同时
            # 启动旧版和新版两个实例，且旧 exe 可能已不存在。
            try:
                winreg.DeleteValue(key, OLD_APP_NAME)
            except FileNotFoundError:
                pass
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

        # 尺寸随屏幕密度缩放；屏幕放不下时自动收小（分屏 / 小笔记本）
        scale = _popup_dpi_scale(popup)
        sw = popup.winfo_screenwidth()
        sh = popup.winfo_screenheight()
        scale = _popup_fit_scale(sw, scale)
        S = scale
        W = int(424 * S)
        H = int(200 * S)

        # 停靠右上角。原实现居中且 520x300，正好压在网课正中的题目和选项上；
        # 挪到角落后遮挡面积减少约一半，且不挡住需要作答的区域。
        x = max(8, sw - W - 28)
        y = 28
        if y + H > sh - 56:
            y = max(8, sh - H - 56)

        # 补偿 Windows 窗口装饰，保证客户区正好 W×H
        EXT_W, EXT_H, EXT_X, EXT_Y = _fit_popup(popup, W, H, x, y)

        cv = tk.Canvas(popup, width=W, height=H, highlightthickness=0, bd=0, bg=BG)
        cv.pack(fill=tk.BOTH, expand=True)
        photos = []

        # ---- 底图：白圆角卡 + 顶部浅红晕 + 软阴影 + 图标 ----
        # 呼吸描边环直接画进底图：Tk 的 create_arc 拼圆角描边会在四角留缺口。
        # 红/琥珀两版预生成，运行时换图即可闪烁。
        icon_px = int(44 * S)
        bg_items = {}
        for key, ring_col in (("r", POPUP_RING), ("a", POPUP_RING_ALT)):
            pil = _render_popup_bg(W, H, int(POPUP_R * S), icon_px,
                                   int(32 * S), int(34 * S), ring_col)
            ph = ImageTk.PhotoImage(pil)
            photos.append(ph)
            bg_items[key] = ph
        bg_item = cv.create_image(0, 0, image=bg_items["r"], anchor="nw")

        # ---- 文字层级：标签 / 主标题 / 说明，三级递进 ----
        tx = int(92 * S)
        cv.create_text(tx, int(20 * S), anchor="nw", text="做题提醒",
                       font=(FONT_NAME, 10, "bold"), fill=DANGER_TEXT)
        cv.create_text(tx, int(40 * S), anchor="nw", text="该做题啦！",
                       font=(FONT_NAME, 24, "bold"), fill=DANGER_TEXT)
        cv.create_text(tx, int(82 * S), anchor="nw",
                       text="检测到老师发布的新题目，请立即作答",
                       font=(FONT_NAME, 11), fill=MUTED)

        cv.create_line(int(32 * S), int(118 * S), W - int(32 * S), int(118 * S),
                       fill=LINE_STRONG, width=1)

        # ---- 主按钮：右对齐（信息型弹窗惯例），四态（常态/悬停/按下/键盘焦点）----
        bw, bh = int(112 * S), int(40 * S)
        bx, by = W - int(32 * S) - bw, int(136 * S)
        faces = {
            "n": _render_popup_button(bw, bh, int(RADIUS_BTN * S), DANGER_BTN),
            "h": _render_popup_button(bw, bh, int(RADIUS_BTN * S), DANGER_BTN_HOVER),
            "p": _render_popup_button(bw, bh, int(RADIUS_BTN * S), DANGER_BTN_PRESS),
            "f": _render_popup_button(bw, bh, int(RADIUS_BTN * S),
                                      DANGER_BTN_HOVER, focus=True),
        }
        btn_photos = {}
        for key, val in faces.items():
            btn_photos[key] = ImageTk.PhotoImage(val)
            photos.append(btn_photos[key])

        # 按钮图四周预留 4px 焦点环边距，贴图时相应外移
        btn_img = cv.create_image(bx - 4, by - 4, image=btn_photos["n"],
                                  anchor="nw", tags="pbtn")
        cv.create_text(bx + bw / 2.0, by + bh / 2.0, text="知道了",
                       font=(FONT_NAME, 11, "bold"), fill="#ffffff",
                       anchor="center", tags="pbtn")

        state = {"s": "n"}
        pressed = {"v": False}

        def set_face(s):
            if state["s"] == s:
                return
            state["s"] = s
            cv.itemconfig(btn_img, image=btn_photos[s])

        # 焦点环只在键盘导航（Tab）时出现，鼠标点击不显示——避免鼠标操作时
        # 按钮四周多出一圈蓝环影响观感
        kbd = {"v": False}

        def on_enter(_e=None):
            set_face("f" if kbd["v"] else "h")
            cv.configure(cursor="hand2")

        def on_leave(_e=None):
            pressed["v"] = False
            set_face("f" if kbd["v"] else "n")
            cv.configure(cursor="")

        def on_press(_e=None):
            kbd["v"] = False
            pressed["v"] = True
            set_face("p")

        def on_release(_e=None):
            if pressed["v"]:
                pressed["v"] = False
                self.close_popup(popup)

        def on_tab(_e=None):
            kbd["v"] = True
            set_face("f")

        cv.tag_bind("pbtn", "<Enter>", on_enter)
        cv.tag_bind("pbtn", "<Motion>", on_enter)
        cv.tag_bind("pbtn", "<Leave>", on_leave)
        cv.tag_bind("pbtn", "<Button-1>", on_press)
        cv.tag_bind("pbtn", "<ButtonRelease-1>", on_release)
        cv.bind("<Tab>", on_tab)
        cv.bind("<Return>", lambda e: self.close_popup(popup))
        cv.bind("<KP_Enter>", lambda e: self.close_popup(popup))
        cv.bind("<space>", lambda e: self.close_popup(popup))
        cv.bind("<Escape>", lambda e: self.close_popup(popup))

        popup.protocol("WM_DELETE_WINDOW", lambda: self.close_popup(popup))
        popup._popup_photos = photos        # 防 GC：PhotoImage 必须持有引用

        # 淡入 + 右上滑入，与主界面动效语言一致
        try:
            popup.attributes("-alpha", 0.0)
        except Exception:
            pass
        if getattr(self, "_anim", True):
            def enter(i=0):
                if not popup.winfo_exists():
                    return
                t = min((i + 1) / 6.0, 1.0)
                try:
                    popup.attributes("-alpha", t)
                    popup.geometry("%dx%d+%d+%d"
                                   % (EXT_W, EXT_H,
                                      EXT_X + int((1 - t) * 22 * S), EXT_Y))
                except Exception:
                    return
                if i < 5:
                    popup.after(28, enter, i + 1)
            popup.after(30, enter)
        else:
            try:
                popup.attributes("-alpha", 1.0)
            except Exception:
                pass

        cv.focus_set()
        popup.focus_force()
        popup.lift()
        self.flash_popup(popup, cv, bg_item, bg_items, 0)

    def flash_popup(self, popup, cv, bg_item, bg_items, count):
        """呼吸描边：红↔琥珀交替，24 次（约 8 秒）后固定为红色。"""
        if not popup.winfo_exists() or count >= 24:
            return
        try:
            key = "a" if count % 2 == 0 else "r"
            cv.itemconfig(bg_item, image=bg_items[key])
        except Exception:
            return
        popup.after(340, lambda: self.flash_popup(popup, cv, bg_item, bg_items, count + 1))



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
                bar, text="", font=(FONT_NAME, 13, "bold"),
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
            # 必须清空引用：否则下次 show_countdown 对已销毁窗口调
            # winfo_exists() 抛 TclError，会打断整条消息循环
            self.countdown_win = None
            self.countdown_label = None
            self.countdown_win = None
            self.countdown_label = None

    def process_queue(self):
        try:
            while True:
                kind, data = self.msg_queue.get_nowait()
                # 每条消息单独捕获：任何一条处理失败（如弹窗/倒计时异常）
                # 都不能中断整个循环，否则后续 coin_add 等消息会永久积压。
                try:
                    self._handle_msg(kind, data)
                except Exception:
                    pass
        except queue.Empty:
            pass
        if self.running:
            self.root.after(200, self.process_queue)

    def _handle_msg(self, kind, data):
        if kind == "status":
            self.status_var.set(data)
            found = "发现题目" in data
            self._apply_status_style(found)
            self.status_title.set("发现题目，请及时作答" if found else "正在监控中")
            _ci = self.config.get("check_interval", 1.5)
            self.status_desc.set("检测到老师发题，请立即作答" if found else f"每 {_ci} 秒检测一次，发现题目立即提醒")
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
        elif kind == "egg_hits":
            if self.egg_var.get():
                self.egg_desc.set("已抢到 %d 个 · 自动避开炸弹" % data)
        elif kind == "coin_add":
            self.coin_total += int(data or 0)
            self.config["coin_total"] = self.coin_total
            save_config(self.config)
            if hasattr(self, "_t_coin"):
                self.cv.itemconfig(self._t_coin, text=str(self.coin_total))
        elif kind == "callback":
            data()

    def monitor(self):
        """每 1.5 秒全屏截图，检测底部橙色提交按钮。

        注意：不能用窗口 bbox 截图——DPI 缩放下 GetWindowRect 返回逻辑像素，
        ImageGrab 截取物理像素，两者不一致会把底部题目条截掉。
        """
        while not self.stop_event.is_set():
            detected = False
            submit_box = None
            circles = []
            arr = None
            img_size = (user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
            try:
                img = ImageGrab.grab()  # 全屏物理像素
                img_size = img.size
                arr = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
                submit_box = find_submit_button(arr, require_bottom=True)
                if submit_box is not None:
                    circles = find_option_circles(arr, submit_box)
                    # 「举手」按钮与「提交」模板外观相近（实测分数 0.889），
                    # 但它旁边永远没有选项圆圈。新题目必须提交按钮和圆圈同时
                    # 出现才认定；已处于提醒状态后只看提交按钮——孩子选中选项
                    # 后圆圈会变色，若仍要求圆圈会把提醒提前关掉。
                    if circles or self.prompt_active:
                        detected = True
            except Exception:
                pass

            # ---- 自动抢彩蛋：与做题检测共用同一张截图 ----
            egg_on = bool(self.config.get("egg_catch", False))
            if egg_on and arr is not None:
                try:
                    # 门控只做像素统计，缩到 480 宽足够，省下大图 HSV 转换开销
                    gate = cv2.resize(arr, (480, max(1, int(480 * arr.shape[0] / arr.shape[1]))))
                    in_game = egg_game_active(gate)
                except Exception:
                    in_game = False
                if in_game:
                    if not self.egg_in_game:
                        # 刚进入游戏：把网课窗口切到前台，保证点击落在游戏画面上
                        focus_class_window()
                    self.egg_in_game = True
                    try:
                        good, _bombs = detect_eggs(arr)
                    except Exception:
                        good = []
                    prio = str(self.config.get("egg_priority", "score"))
                    if prio == "near" and self.egg_recent:
                        px, py, _ = self.egg_recent[-1]
                        good.sort(key=lambda p: (p[0] - px) ** 2 + (p[1] - py) ** 2)
                    else:
                        good.sort(key=lambda p: -p[2])
                    now_t = time.time()
                    # 只保留 0.6 秒内的点击记录：避开爆炸动画期间的重复点，
                    # 又不会把随后在同一位置新冒出的蛋误屏蔽太久（游戏仅 5 秒）
                    self.egg_recent = [r for r in self.egg_recent if now_t - r[2] < 0.6]
                    clicked = 0
                    for cx, cy, _score in good[:3]:
                        if any(abs(cx - rx) < 85 and abs(cy - ry) < 85
                               for rx, ry, _ in self.egg_recent):
                            continue
                        lx, ly = phys_to_logical(cx, cy, img_size)
                        if egg_click_at(lx, ly):
                            self.egg_recent.append((cx, cy, now_t))
                            self.egg_hits += 1
                            clicked += 1
                    if clicked:
                        self.msg_queue.put(("egg_hits", self.egg_hits))
                        self.msg_queue.put(("coin_add", clicked))
                else:
                    self.egg_in_game = False
            else:
                self.egg_in_game = False

            # ---- 动画自动点击（西瓜三选一 / 猴子红包）：独立开关，与抢彩蛋互不依赖 ----
            if arr is not None and bool(self.config.get("middle_click", False)):
                try:
                    mid = detect_middle_click(arr)
                except Exception:
                    mid = None
                self._middle_click_tick(mid, time.time(), img_size)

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
            if egg_on:
                # 抢彩蛋是 5 秒限时，检测一轮约 0.1 秒，等待也要短才能多跑轮次
                try:
                    egg_wait = max(0.05, min(1.0, float(self.config.get("egg_interval", 0.15))))
                except Exception:
                    egg_wait = 0.15
                wait_sec = min(wait_sec, egg_wait)
            if getattr(self, "monkey_pending", 0) > 0:
                # 猴子红包补点等待中：缩短循环间隔，保证 3 秒节奏
                wait_sec = min(wait_sec, 0.4)
            self.stop_event.wait(wait_sec)

    def open_settings(self):
        """液态玻璃设置页：与主界面同一套渐变底 + 磨砂卡 + 自绘控件。"""
        old = getattr(self, "_settings_win", None)
        if old is not None:
            try:
                if old.winfo_exists():
                    old.lift()
                    old.focus_force()
                    return
            except Exception:
                pass

        win = tk.Toplevel(self.root)
        self._settings_win = win
        win.title("设置")
        W, H = 400, 730
        win.geometry("%dx%d" % (W, H))
        win.resizable(False, False)
        try:
            win.iconphoto(True, self._icon_photo)
        except Exception:
            pass
        win.transient(self.root)
        win.protocol("WM_DELETE_WINDOW", lambda: self._close_settings(win))

        cv = tk.Canvas(win, width=W, height=H, highlightthickness=0, bd=0, bg=BG)
        cv.pack(fill=tk.BOTH, expand=True)
        imgs = []                     # PhotoImage 引用，防 GC
        self._set_cv = cv
        self._set_imgs = imgs
        self._set_radios = {}

        bg = _make_bg_gradient(W, H)
        blur = bg.filter(ImageFilter.GaussianBlur(16))
        self._set_blur = blur
        ph = ImageTk.PhotoImage(bg)
        imgs.append(ph)
        cv.create_image(0, 0, image=ph, anchor="nw")

        def card(x, y, w, h, tint=(255, 255, 255), frost=0.72):
            img = _glass_card(blur, x, y, w, h, r=RADIUS_CARD, tint=tint, frost=frost)
            p = ImageTk.PhotoImage(img)
            imgs.append(p)
            cv.create_image(x - GLASS_PAD, y - GLASS_PAD, image=p, anchor="nw")

        def label(x, y, text, size=10, bold=False, color=TEXT, anchor="nw"):
            return cv.create_text(
                x, y, anchor=anchor, text=text,
                font=(FONT_NAME, size, "bold") if bold else (FONT_NAME, size),
                fill=color)

        def pick(group, value):
            for val, (outer, dot, _txt) in self._set_radios.get(group, []):
                if val == value:
                    cv.itemconfig(dot, state="normal")
                    cv.itemconfig(outer, outline=BLUE, width=2)
                else:
                    cv.itemconfig(dot, state="hidden")
                    cv.itemconfig(outer, outline=EDGE_CONTROL, width=1.5)

        def radio(group, value, x, y, text, var, size=10):
            tag = "r_%s_%s" % (group, value)
            outer = cv.create_oval(x - 7, y - 7, x + 7, y + 7,
                                   outline=EDGE_CONTROL, width=1.5, tags=tag)
            dot = cv.create_oval(x - 4, y - 4, x + 4, y + 4,
                                 fill=BLUE, outline="", state="hidden", tags=tag)
            txt = cv.create_text(x + 16, y, anchor="w", text=text,
                                 font=(FONT_NAME, size), fill=TEXT, tags=tag)
            self._set_radios.setdefault(group, []).append((value, (outer, dot, txt)))
            cv.tag_bind(tag, "<Button-1>",
                        lambda e, g=group, v=value, vr=var: (vr.set(v), pick(g, v)))
            cv.tag_bind(tag, "<Enter>", lambda e: cv.configure(cursor="hand2"))
            cv.tag_bind(tag, "<Leave>", lambda e: cv.configure(cursor=""))
            pick(group, var.get())

        def number(x, y, w, var, from_, to, step, tint_rgb, size=10):
            face = _frost_hex(blur, x, y, w, 28, tint_rgb, 0.72)
            sp = tk.Spinbox(
                cv, from_=from_, to=to, increment=step, textvariable=var,
                width=1, font=(FONT_NAME, size), bg=face, fg=TEXT,
                relief=tk.FLAT, bd=0, highlightthickness=1,
                highlightbackground=LINE, buttonbackground=face, cursor="hand2")
            cv.create_window(x, y, window=sp, anchor="nw", width=w, height=28)
            return sp

        def button(x, y, w, h, text, cmd, primary=False):
            face = BLUE_DARK if primary else "#F3F7FC"
            hot = BLUE_DEEP if primary else BLUE_LIGHT
            faces = [_render_popup_button(w, h, RADIUS_BTN, face),
                     _render_popup_button(w, h, RADIUS_BTN, hot)]
            photos = [ImageTk.PhotoImage(i) for i in faces]
            imgs.extend(photos)
            tag = "sb_%d_%d" % (x, y)
            item = cv.create_image(x, y, image=photos[0], anchor="nw", tags=tag)
            cv.create_text(x + w / 2.0, y + h / 2.0, text=text, anchor="center",
                           font=(FONT_NAME, 11, "bold") if primary else (FONT_NAME, 11),
                           fill="#ffffff" if primary else TEXT, tags=tag)
            cv.tag_bind(tag, "<Button-1>",
                        lambda e: (cv.itemconfig(item, image=photos[1]), cmd()))
            cv.tag_bind(tag, "<ButtonRelease-1>",
                        lambda e: cv.itemconfig(item, image=photos[0]))
            cv.tag_bind(tag, "<Enter>", lambda e: cv.configure(cursor="hand2"))
            cv.tag_bind(tag, "<Leave>", lambda e: (cv.itemconfig(item, image=photos[0]),
                                                   cv.configure(cursor="")))

        def switch(x, y, on, cmd):
            tag = "ss_%d_%d" % (x, y)
            # 轨道/滑块 PIL 超采样渲染（与主界面同一套抗锯齿绘制）
            photos = {
                "on": ImageTk.PhotoImage(_render_switch_track(48, 20, BLUE)),
                "off": ImageTk.PhotoImage(_render_switch_track(48, 20, SWITCH_OFF)),
            }
            knob_photo = ImageTk.PhotoImage(_render_switch_knob(18))
            imgs.extend(photos.values())
            imgs.append(knob_photo)
            parts = []

            def draw(state):
                for i in parts:
                    cv.delete(i)
                parts[:] = []
                parts.append(cv.create_image(x, y + 4,
                                             image=photos["on" if state else "off"],
                                             anchor="nw"))
                kx = x + 30 if state else x + 4
                parts.append(cv.create_image(kx, y + 5, image=knob_photo, anchor="nw"))

            state = {"v": on}
            draw(on)
            hit = cv.create_rectangle(x - 4, y, x + 52, y + 28,
                                      fill="", outline="", tags=tag)

            def toggle(_e=None):
                state["v"] = not state["v"]
                draw(state["v"])
                cmd()

            cv.tag_bind(tag, "<Button-1>", toggle)
            cv.tag_bind(tag, "<Enter>", lambda e: cv.configure(cursor="hand2"))
            cv.tag_bind(tag, "<Leave>", lambda e: cv.configure(cursor=""))
            return hit

        # ---- 标题区（与主界面品牌区同一视觉语言）----
        cv.create_oval(22, 18, 58, 54, fill=BLUE, outline="")
        cv.create_rectangle(30, 27, 50, 43, fill="#ffffff", outline="")
        cv.create_line(40, 27, 40, 43, fill=BLUE, width=2)
        cv.create_line(29, 45, 51, 45, fill="#ffffff", width=2)
        label(68, 18, "设置", size=17, bold=True)
        label(68, 48, "调整提醒方式与检测节奏", size=9, color=MUTED)
        cv.create_line(20, 80, 380, 80, fill="#C6DCF0")

        # ---- 提醒声音 ----
        card(20, 92, 360, 118)
        label(38, 104, "提醒声音", size=12, bold=True)
        sound_var = tk.StringVar(value=self.config.get("sound", "chime"))
        for i, (val, text) in enumerate((("off", "关闭（静音）"),
                                         ("system", "系统提示音"),
                                         ("chime", "叮咚双音"))):
            radio("sound", val, 48, 138 + i * 24, text, sound_var)

        # ---- 检测节奏 ----
        card(20, 222, 360, 116)
        label(38, 234, "检测间隔（秒）", size=11, bold=True)
        check_var = tk.StringVar(value=str(self.config.get("check_interval", 1.5)))
        number(250, 230, 110, check_var, 0.5, 30.0, 0.5, (255, 255, 255))
        label(38, 262, "屏幕检测频率，越小反应越快", size=9, color=MUTED)
        label(38, 286, "重复提醒间隔（分钟）", size=11, bold=True)
        repeat_var = tk.StringVar(value=str(self.config.get("repeat_interval", 3)))
        number(250, 282, 110, repeat_var, 0, 60, 1, (255, 255, 255))
        label(38, 314, "题目未做时每隔多久再提醒一次，0 为不重复", size=9, color=MUTED)

        # ---- 超时自动答题 ----
        card(20, 350, 360, 112, tint=_hex_rgb(WARN_TINT))
        label(38, 362, "超时自动答题", size=12, bold=True, color=WARN_TEXT)
        label(38, 384, "超时未作答时自动选择固定选项并提交", size=9, color=MUTED)
        answer_var = tk.StringVar(value=str(self.config.get("auto_answer", "off")))
        for i, (val, text) in enumerate((("off", "关闭"), ("A", "选 A"), ("B", "选 B"),
                                         ("C", "选 C"), ("D", "选 D"))):
            radio("answer", val, 48 + i * 64, 410, text, answer_var, size=9)
        label(38, 438, "等待(秒)", size=9)
        delay_var = tk.StringVar(value=str(self.config.get("auto_delay", 10)))
        number(108, 434, 90, delay_var, 2, 120, 1, _hex_rgb(WARN_TINT), size=9)

        # ---- 自动抢彩蛋 ----
        card(20, 474, 360, 118, tint=_hex_rgb(OK_TINT))
        label(38, 486, "自动抢彩蛋", size=12, bold=True, color=OK_TEXT)
        label(38, 508, "仅点好蛋，自动避开炸弹；开关在主界面", size=9, color=MUTED)
        label(38, 532, "点击间隔（秒）", size=9)
        egg_interval_var = tk.StringVar(value=str(self.config.get("egg_interval", 0.15)))
        number(140, 528, 90, egg_interval_var, 0.05, 1.0, 0.05, _hex_rgb(OK_TINT), size=9)
        label(38, 562, "优先顺序", size=9)
        egg_prio_var = tk.StringVar(value=str(self.config.get("egg_priority", "score")))
        radio("eggprio", "score", 148, 562, "识别最准", egg_prio_var, size=9)
        radio("eggprio", "near", 258, 562, "就近连点", egg_prio_var, size=9)

        # ---- 动画自动点击 ----
        card(20, 604, 360, 64, tint=_hex_rgb(MIDDLE_TINT))
        label(38, 616, "动画自动点击", size=12, bold=True)
        label(38, 638, "三瓜两枣 · 30金币自动点击", size=9, color=MUTED)
        switch(320, 620, bool(self.middle_var.get()), self._on_middle_toggle)

        # ---- 试听 / 保存 ----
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
            try:
                egg_iv = float(egg_interval_var.get())
                if egg_iv < 0.05 or egg_iv > 1.0:
                    raise ValueError
            except Exception:
                egg_iv = 0.30
            egg_prio = egg_prio_var.get()
            if egg_prio not in ("score", "near"):
                egg_prio = "score"
            # update 而非整体赋值：保留 coin_total 等本页未展示的累计字段
            self.config.update({
                "sound": sound_var.get(), "check_interval": ci, "repeat_interval": ri,
                "auto_answer": ans, "auto_delay": delay,
                "egg_catch": bool(self.egg_var.get()),
                "egg_interval": egg_iv, "egg_priority": egg_prio,
                "middle_click": bool(self.middle_var.get()),
                "coin_total": self.coin_total,
            })
            save_config(self.config)
            self.question_start_time = time.time()
            self.auto_answered = False
            self.msg_queue.put(("countdown_hide", None))
            try:
                found = self.prompt_active
                self._apply_status_style(found)
                self.status_title.set("发现题目，请及时作答" if found else "正在监控中")
                self.status_desc.set(
                    "检测到老师发题，请立即作答" if found
                    else "每 %g 秒检测一次，发现题目立即提醒" % ci)
            except Exception:
                pass
            self._close_settings(win)

        self._settings_save = do_save   # 暴露给自动化测试直接调用，避免依赖合成鼠标事件
        button(20, 682, 100, 34, "试听", try_sound)
        button(280, 682, 100, 34, "保存", do_save, primary=True)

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
            pystray.MenuItem(
                "自动抢彩蛋",
                lambda: self.msg_queue.put(("callback", self._on_egg_toggle)),
                checked=lambda item: bool(self.config.get("egg_catch", False)),
            ),
            pystray.MenuItem(
                "动画自动点击",
                lambda: self.msg_queue.put(("callback", self._on_middle_toggle)),
                checked=lambda item: bool(self.config.get("middle_click", False)),
            ),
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

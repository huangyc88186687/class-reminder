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

APP_NAME = "网课做题提醒"
VERSION = "3.7"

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
        "UZHwea8OeLr1FdysfVYPK8PTXuxuQFXB/wBa9JkjrPIPxpks4XOTVOS6HY5NYSlUf2mevHAUn9hGgs5j5EhY/wC0amjvSB++UMPV"
        "a5+S7IPSo/trA4yR9KSxFenrFiq5BQqx+E6xGhnbCMCT2qOS361zsV6SdgbHuK17PVQX2SjKjjNexhM3lLSqrHyOZ8LTopzpbA8J"
        "x0qBo+Oe1ajvE4LA5FUZpYl5Jr6OjW51ofD4ig6btJWZWyR0XIp4x07monvLf+L9KhOoWwPJrqjFvZHnyaTLq04Zqj/adsP4sUo1"
        "S2x1FHs5djNzRoIKnRwq4IrKGrWoP3qf/bNmP4/wqHRm+hcake5cflyaZuPZTisi48QBWIht2YepFZxvdVmYuscu3theKuNFr4tD"
        "im5Sl7quKtuvUjk077Og4rYOnzITmLP0OaZ9lIGSh/EYrpWIi+p0PCNbmV5CbcUC2U1pi3G7AXNTJak/wUpYhDjhmZkVom77tX4L"
        "OMn7tXorXBHy1pQWoA3bRXJUxNtTtoYJtopwWSAgnio55iz+TCCOxIqTUr0Q/JGATjn2qjZCa+lEcIxz8x9K+RzPNXOTpQZ+iZHk"
        "EYR+sVVp2ZegKRJj+LuTWhb3ZERz61o2WgW6Rh5CzPjkZ4rQjsrWPgxD8a8ZVvZ6Ht1MXS2SOSvdTlVtsVvLIT0KiseRtYunyto6"
        "j1xXorx2MZwyouaYbnT4RtLqM1jVxke4o5iqa92J54ul6s/3oZDTm0jU8f8AHs/5V3/9pWCniVfzpRqljjBlT86w+u09rmizarfR"
        "Hmk2l6kv/LrIfwqtJY38YLNayV6p9tsXU4kSnebYOOTEfqK0WIi9pG0c9qR3R460s8T7ZYnj9yKswXip1avU5LLS7gjdFE34Vn33"
        "hexuISEiVP8AdGKqTcldM7FnlOorSjY5Sx1AMctyvpWoYIp4t6YNY9/oE2mMZYmZox1z2qXStUVG8tyCpPJr1MuzSVCShLY8PO8k"
        "pY2DrUFqOuLHBIx1rPls8kmuvMAnUPGNwI4wKpPpk0hISJvx4r7WjjItXTPzDE5fJO1tjlmtVHUUw26jrXSSaOynNxIkA9WOai8j"
        "SoG/eSPM3qgGK61ik9tTkjlVSeysYH2YEgKCSeMAVai0K5lUShAqA8s5rUe9gjYG1tUjYdHI5qCW6ubhy0spbPXFL2lWWzsd1HIk"
        "veqMVdP0i1QNMxupeoWPpUraq6YWCJYowOFUAgVTK4PBx7inx2k8qbo4mI6dKiUIrWoz2KWEpUlaMTJh1C/tRiK6kUfnVyHxHewg"
        "q6xzn1lqOe2xnAqmYDuzzXXKnTmtUfMXmjci8RwtxcWSr7xf/XrQt9W0yRuYp092IrlUh3NzzWlbWwOOK5qmGgldM6KU22tDroJd"
        "NkIxchfYijUrq2tbQiKZZCw7DpWXbwhUyeMVkareD5gp9q+XzbEfV1yp6s+24dy1YqqpNaIo3d6ZZ/IU5ZzjNeg+HtMS10yPcAZC"
        "MsfevL9GX7V4khj5OGBNewmVLfTXbIBVCc18eptz03Z9pnrWHSpx2M7XNdj0uHGfmrjrnxPfzsPK3YPoazL26l1TUpWdiVDYGTUq"
        "RhFAGK+xwXDNGpBVMTq30PyzH59KFRwp7Erahq0rbmlx9TTGe/lw0k+Me9KcgDbkn0rd0nQbm+Aef5U68d69F5PgsOr2OCnm2Iry"
        "tEwVhvXBVZST609bPUMcOc/WvRrfQLeGILtB+oqC/t7SwtXkfaGA4rGMcK3yxgn8j0Je3hHnlNo8/ZL6Btv2jGfelWXVAfklyKti"
        "N9S1ICEE5OABXULosFhpnmzNyoyff2qsTluDsoyjqzCjja805J6I48anqluwDFjxnIrY0vxezSiC5XB96yLqUTXDMowueB6Csy9t"
        "iyGaM4ZR2rKfDOHnG9PRl0eIKkZ8rV0enTrDdwBhhkYV53q9v/ZmrHb9x/yrpPCeoNcaUY5eXTjmsnx2gWzWdeBu6ivjcTSlSqSp"
        "vofpuRYn2rjbZmroOqyLbiDcBnoa0rma4YEeaSK880S9ZZFJY4+td7bSi5tQQRkCvfyfFL+HM5OIcp9jUdSC0ZmTqz8OS31NUXTa"
        "TxWxPGQazplI6frX19KXY+V5bLQrHrRvVV9/T1qaG1uLiQCKMsPUV0mneH1g2y3QVm6gdqjEYyFNeZPMupl6bost6gkmbZHnPTmu"
        "uht7e3gWJI+BVae/srQbfMUkfwKaqHUtQlO+3sW8vtnivncRXr4h3eiMJ1V0OauYlAOce1VVhR+BVjUUaG7MZBAzwSelFshMoAA5"
        "96+mVS0U7nzHNeViJbLnIq/bWpBAxVyO2OQCBV+K12qWxwOtctfEpK9z0qFG7SMy+f7Na9R0rhtTuwWYg9T0rodfvh5joDwOK4e8"
        "m3scGvgsbWeIrOT6H7Xwvlyo0Y6HReB4xP4k8zqFFeh+ILsWuhTZ7rtri/hvCCJ5jgsGxn8K6HxmSmgZLHlhXDgpKWLjF9zweK63"
        "LObXQ42yUiEkj7xq3hdm7dznGKq2jD7IhHPFbWi2Ud7eAS8Ipya/XJyUKal5H4brWre91Zs6B4dM8iXVyPk6getdpDAkI2qAB6Yq"
        "G3lgjhVI/ugYFSGdD3r5jEVZ1ZNs+5wOGo0IK25LI6pCWbgCvO9c1B9Q1gQRFmUcAA10PiXVvIsvIiPzuO3YetZ/hrTU/wCPu4UF"
        "iflzW2HgqcHNnDj67rVfZQ2NbQdGFjaCV1Blbnp0rN8Y6gURLIHG7kkfWuomuI47ctkAKK811e6N5qbyE8ZwM+la4OEsRV55dDPH"
        "1YYeiqcCiclvYU1uUx2xS5GetBxtPI6V9D1TPl4VOVOxZ8JTldXlhPQ1o+MIRLoMgHOOf0rnNBLf8JMNpI+ldhrsRl0eZf8AYP8A"
        "KvzXiJxp4vTqfrfCVZuMG+h5Np95hgA2CK7/AMN6hulEbH7wrzFcwXbIP4WxXWaHd7ZkIOOa82lUdOamj9TzbCRr4fboekT2xZQy"
        "jr71DHpcO/fdy4A/hXnNa+mJDfacHzyOtX/ssKJ8sY/Gvq4ZlKUE0fiuLpVIVHAxlmeBPL06zznuwxTha6hdSZuLlY17qlahBHTg"
        "Uo6YxxXLUxjb0Wp5/sZN+8ykmlWaDPlhn6hm5NWYpUMeNxyODRcyi3tizd+F+tMtIGFqC+AxyTXPOvOXxHTGCSsipf6PBe5Zhhs5"
        "os9EhhnWQgEDsRWmMnpmplHPIr0vrM+WxyQoQvewn2O3fnYAfYVXvbUQ2MkgPAUmtCIVDqKB9NmT1Q1zVar5WerhacXOOh45rEm6"
        "Zjnqa5acjc1busybLl06YOK56RtxPFfN31bP2vLIqNKNtjufh1MEE8eeS2RXc6rYR6lYNbP3GR9a8a0TUpNN1JHDYBPNerafrcVx"
        "CpLgnFfOVcTPC4jmZ8xxDlcpVHJq6Zw01jqGjztCYmaPs2Ks2OtfZkO5WBPtXoPmWsw+dUb/AHgDUTWmnSMGMEXthRX2NHjpRpqF"
        "SNz8uq8Iv2jlCVjmI/FyBcbyuPapE8Vo2f3tb7aVpr9LaM/QCmHQtLkOWt1U+1bw4yw0t6f4ifD+Kjoqhx91raXd8rM+SOK0IvEs"
        "UKiNZMY9K3f+Ee0gciHmm/8ACPaTuz5VdEuMsJayh+JlHhvFRbanqYN74oVoTGshO7isN7+InLOSfpXff2BpAP8AqQakGiaSF4tl"
        "qoccYakvdh+JjPhXE1f4kzzwXsRGFLH8KBLNcN5VvBIzEcHtmvSI9N06LlbeL8VFSGKyjG4RxKR6KK563iHSSfLGzHS4NnzLmndH"
        "NeGdDmsWa9u1AkPY1p65J5WkzM2AcGrM2p28UZyRxXn/AI08RCS1MMD8H0NfFYnNpZhX9o9z9HyHJ3RcaUFojh5XD30rerVs6VKV"
        "kBrnoCSck8mtzTiN6iveTXs0mfpuKp/u0vI9j8HXIezaMsea6d+fpXK+B4QbNpzxg4rqZZVHQM2f7or1sLFuCPxfOVH6xKxEwqrc"
        "3S2y4Kl3PRE5JqaRLqReMRqfTkmmxWscLbuS3qetbSgo6s8NrUqW8E1zP593nC/cjH9av5Pt+FHO7/CnbfasJybepaRUEV1HjbJv"
        "A9anSWdcGWMY9RTgTxUqjPWvS5rrU4qcHfQkinQ9mH1Fc5428Q/2RobmIhpXGAM10q7cYIrmNd0O01a7V7v541G3aOK4MfXjSpPU"
        "+gyiMfaxlU2R4XL4kjvJ3Sdws5PAPGaRbpSOa7rxX8ONDurAy20bQTrwjgmvDdW1TUfDGsmxvovNj/hccZFfPUvfSkfs+UV6WNg1"
        "BWaO63hjxWhZajc2qkRy8elcLY+K9OuFVTL5bt2NbsF/E43LKhHsaMThqVdWmrno4jBO1pR0O2i8TXCoAQ2fY1Mviif+6351yaXi"
        "7c1YjuUbvXAskwr6Hkyy2nu4nWReKZwCcGrC+KpmPLY9q5eCZCDnFW1lj9FrN8PUL3i7HDUy+jf4ToP+EomJ++Pyp/8Awk8mPvD8"
        "qw0kiA/hpxmixwFo/wBXqX8xg8DR/lNd/FE2PvfpUB8UTepNZMksfoKrSSxhTwKl8O0X8TuaQwFF7RNmXxXOFOFY/jWfN4tuSfli"
        "c/8AAqxp7pFzWdLdZOVBP4VS4ewqWp6FLKqT15TWvfEWoTxlFBUmsCeWV2zK24n3oe5ABLMB9ay7rVLKAHzbgK3sc13YfBUaHwo9"
        "fD4OFN6RNBCQau29yLdhLI2FHvXHSeI42O20Qv23f/WrvvCXho6o0dxqjmQN8yoPl4r0rc0bk5jONGDlM7nwB4ndb0Ws2PKkb5RX"
        "r6BSmVAANeXWfh3T7aZHt0Mbqcg5r0vTzvsY8tuIXk12YGvdch+R57Tpzqe1gtx7KMZxULqelWyvy1GycdK7Jxuz5t0yoFpSPapt"
        "nNJtrGSZk42Ky4IzUiVEDxUsfWu1nHSJWIERJrCu5sZ+bvkVr3b7LVmPAHWuH1bXbC2id3n5GcLXy2fQnNqMT6nJsO6q0RW8Tayl"
        "pp6x8b2YDivMvGej2Wo26ahPDvKfIAO+am1TVZNU1QSOTsHA+lalyBLoLKRkbCanB05QpWkfpGAwksDyyW7PJbrwnayYe2YxkVnj"
        "w5q1vJut5nf/AIEeK7BCW6GrkH3sEYq1ScldH2UsW4R95nGrN4ksx87Myjtirlt4ivYhiW0dm9a7RI0c8qpqdLGCXrEg/CiNKV9T"
        "leNg1do5WPxS6kB7Zlq6niu3A+d/wxXSLoVhJ96BSPWnjwlo8gy1tz9a09m+h59TFUb7HPL4rsu81KfFdgB/rq6H/hDdHP8Ay7fr"
        "SHwXpB/5dv1NP2cjL63Q7HMv4sszkLOahfxVEY/kjZ/xrqh4M0dTn7N+ppT4a0qLO22GaXs31Lji6H8pwdx4qkJ2x2LH35rPfVtd"
        "uWxaRFM9ivSvRzpNjH9yBR+FQvawRn5UA/Cj2djvp4unb3YnnMun6/eEecxweuDiprfwozN5lxMxA6g8128iAA7QKrPwlTy2OpYl"
        "y2RS0bw7ZHUIxEgJQ7jXoml3i2eprF0VlwM1zHh8D+0HkB/hxU2o3Ekd8hQ8r0rrgvcPDxsXiZuD2PU7W43uOa7DQrnehjNeVaDr"
        "sM8SxTNtkA/OvR/DUySylkOQBg1yYOE4YjyPz/OMK6aaa2OpI5pjLUoAxSMK+kaPkraEJUZpNtSkUmKzcCOUyhUqYqJetSLWz2PI"
        "pPULxd+mzD1UivEPEKlZ2Q9ia9zK7oWX1rxrxbbmPVp1xgAmvKzNaJo+/wCD6qU3FnBnP2kc966huNBfJ/gP8q510Xzhk856Vv3j"
        "LB4bdiw+6Rz9K46b93U/ScVPnlCJw1vjBHOecV2umQ6NJYRGaKQybfmIUnmuItiCoGetdnpfidrKzS3+yI20Yya5ZYudBvkjzDzn"
        "DVasUqRa1GDS0ss2kbhwe6kVRtiMHA59KvX2vNqNv5RhRPpVOHAPFa0a86q5pxszgwdGrSp2qF+DPpWlFjHSsuM4Ump45JZGwnyj"
        "1rpiRWi2aOVHBIzS7k6b1/OoVsjIuZC0hPQqKVrAL0hlz2JBrRSTOJ1IJ2bHvt2npVGXpUrLLCOoceneoGcSA9jSk1Y6KSuVJaoz"
        "9avSHrVGbrWTZ6lEoy1Tl4ByeKuS9TVC5OBUNHqUtTR8N83UvU1JqQ/08cVQ8OXflak8THhxxWnqQP2xT6iuiPwHE4yhiLPqS6aM"
        "SAjg5r2XwJHusGc5zurx/TEJnVfevdPCVv5OjLxjPNXhFzT1PkeK6iVOy6nRDpQRk0Ac0mTXsH53uJ3xS4FGMnNLilYLGKvrUqkV"
        "EOmKeoNK9zwaejLKHmvM/HdntvS+MBua9JjPrXI+OLcSQLL6CuHMYOVO66H1nDVf2eJSPFnhb+04x15qv4xv2hig05TjeN1axXbq"
        "gcjgZrhPEWoDU/GDKBlbcGPNeQnaCP2fCU/bV4t7Fm1PyDHStaAZxmsezG1AOwrXgOQKxh36np4mLu7F+PqK0IOgqhFjIq/B2rqg"
        "23qeTW0LkZ3OIx35rotB0WTUbnA4iBwSK522A3Mxz0r1nwhaR2+hLKo5cbs1utNT5jOsVLD03y7s0LPSbDT4wm0dO9TyRWM48soo"
        "B45FZVzf+ZekZOFOKjnuBkEHtxzXj1M9jCpy20R8h7KpNqTk7sy/EHhkQRm7tFzjkqO9cFcKUlLAbcnkV7JBItzppSTBIGCa8q8Q"
        "xCHUrhVxjdXsRqKvBTWzPfyXE1JzdKb2MWUiqUx+birB/wBWM1Xk9anksfZ0kU5O9Z12TitGQ8VmXZ5qWtD06Ku0ZsF19m1CJyf4"
        "wD9K628k814pF6EVw16uYyVOGHI+tdZo0v23Q4izBmXgkVVN3VmaY6mly1TqNCh865TA6kAV7xo8PkaXCv8As1454RtS9/CuM4YV"
        "7bCgSFV9BXXg4a3R+T8U1r1FAlJ5pKByPelA45r0z5IBS0UUDZkkqKaG/Kh+lR14CrT7nV9Vp9idWGeKxPFqb9BZwudpycVqg4PW"
        "mXkK3NnJEwBDKRW/tJSjZs2wsIUa0Zroz581i/gtllmzjKkAe9ec2EUkk89xIPnlfcc165r/AISuJdQaFYSwLfLgdan1b4df2foM"
        "N3BExYL+8GO9eVyTk32R+u4HOsJhoRi370jzWBSmBnitS2Py024sTE/QjBpY12cZopI9ideNWzizSi6jmtGDGOTWTExABPStCB8E"
        "c11xWp5taJo27ESNH6rXqfhC+SfShbk4KLtrydWwRIvat3StVmsZhJE+BjJWtlG+jPmc3wbxMLLc7HVYJrS/Z40LxtySByKzknnu"
        "pgkcb4zySMVq6f4ms7qPM5CsOoPep7nWdMgjaSPy89eDXhVeHKc6rqKWjPnYOtTtT5CdW+w6UxLZOMkmvMNauPOvJpAfvEmtzWvE"
        "n2qMxxErGeCRXKzSCZwAMAV9BTpqlTVOOyPcyjBSpt1JrVlUN+7A6VBIeOtTynAqnKRg5OKGfU00V5ue9Zd2ecZ5rQduScE1UaEy"
        "y9KxnsehSfLqYc8ZeM1qeE5vJlktH4Qndk10vh7wnJq+pJCISUyNzYrV1bwK+ka6kcKP5bcg4/SsZcyXOkceMznDyl9WlLU7HwFF"
        "5mrABQVC7s16sMY4rjPAWjmw01ppV+cnI+ldn06V7WDTVO76n5DnlZVcVLleiHDAozTM04dBXXc8hDqKKKBmSw4qPbU1RtgCvmrn"
        "oJjDTlximkigMAK1jKwNCfZLd5RI0akjkGrE0MdxbmJ1BBG3pUasMVIrYrqptdSZSlu3seV+LvB4glM1tEdrdgOlecanHHpsbSSK"
        "xI6KBzX0zcQx3MJR1zmvL/GHgd3V57ZCwPJArlr0eV80T7PIM9XMqVdnjll4ijmuDBcxiHJ+U5610UL/ACAk8eornNa8NPbTHKlS"
        "OfcVBp2qXVj+5u1zED97PIFc8KyvZn6FUpU6seei7o7iKUKOtWlfJDKxz6Vh2l5DOoMcoYHsTzWnC+FzXfBprQ8etS6NGgLggYde"
        "npTXuiR8qn61X84Y5oMo7CrOX6uuw4uzD5qjdgi4pGlyMCqk8oBwzbfc0M6KdN7DnkBOCfpWbfXkVpAZZevYetQ3usQwjbFh5Oma"
        "xhbXmp3G6QsQTwK5KlW2x6eHw7+KWiNKw1IXsuyaMRjsRXW6P4fnvrlBGm8k8baZ4U8GT3sgIhJUHkkV7h4e8PWmkWqhQDIepI6U"
        "6NOdR67HzOf57Twl6dB3Ynhzw9b6PYqBGPNbG44rWuNPtbsgzwhyOhNWuppele1GnC1rH5dVxNSpUdST1GRRJCgjjUKo7U/AoJ9K"
        "TJxzWmysYN3eooHFOAGKaOlPHShDQUUUVQzL7VGwqXHGaYw4618wdyIGODTc1IwqMjBq4s1Q8GnK1RZFGcHg1sp2E4llXGacwSVS"
        "rgEVVDe9SK/HWuiNXTUjktqjn9b8GWGpo0qRqJMdMda8o1/4d3tqXdYdy+wr3sSc80jrDKhWRAw9DWVShCpsexl+fYrBPR3R8swe"
        "Gb5brejPGFPNdJFaskQXJbA6mvbbnw5pt0rL5Kx57r3rIm8E2wJEJP41CpSp7H0a4qhWd6mh5X5LU4RNjoa9EfwRPu+Qx496afBF"
        "2O8dNc5p/b+Hf2jz4RZOMGs7VdGubyNWhLjH8I716zb+CCGzcMP+A1r23hSwg5bc59DT5ZvQyfElOm7x1PCNN8H3dw4VLd2yecjp"
        "XpXhv4eCBllu1AA7V6DBY2lt/q4lX6CrDSAD5QKmOFinzNnm5hxPicSuWGiI7SytdPt/KgjCj2qVpm98VC0p7iomlJHSuh1OVWR8"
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



DEFAULT_CONFIG = {
    "sound": "chime",          # off / system / chime
    "check_interval": 1.5,     # 秒
    "repeat_interval": 3,      # 分钟，0 表示不重复提醒
    "auto_answer": "off",      # off / A / B，超时自动选择的固定选项
    "auto_delay": 10,          # 秒，题目出现后多久自动选择
    "egg_catch": False,        # 自动抢彩蛋开关，默认关闭
    "egg_interval": 0.15,      # 抢彩蛋检测/点击间隔，秒
    "egg_priority": "score",   # score=按匹配分数 / near=先点离上一发最近的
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
WARN_TINT = "#FFF8F0"   # 设置页警示卡浅底
WARN_TEXT = "#C62828"   # 警示卡标题红
WARN_ACCENT = "#FFE0B2" # 警示卡单选钮选中色
OK_TINT = "#F1FBF5"     # 设置页绿色卡浅底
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
        self.root.geometry("460x428")
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)

        self.status_var = tk.StringVar(value="状态：监控中，未发现题目")
        self.status_title = tk.StringVar(value="正在监控中")
        self.status_desc = tk.StringVar(value=f"每 {self.config.get('check_interval', 1.5)} 秒检测一次，发现题目立即提醒")
        self.autostart_var = tk.BooleanVar(value=self.is_autostart())
        self.egg_var = tk.BooleanVar(value=bool(self.config.get("egg_catch", False)))
        self.egg_desc = tk.StringVar(value=self._egg_desc_text())

        self.build_ui()
        self.root.after(200, self.process_queue)

    def build_ui(self):
        """液态玻璃主界面：单画布 + 渐变底 + 真磨砂卡片 + 短时缓动动画。"""
        self.CARD_COLOR = CARD
        W, H = 460, 428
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
        self.cv.create_text(78, 26, anchor="nw", text="网课做题提醒",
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

        # ---- 操作按钮 ----
        self._glass_button(20, 324, 132, 42, "立即提醒", self.manual_remind,
                           primary=True, font=(FONT_NAME, 11, "bold"))
        self._glass_button(164, 324, 132, 42, "设置", self.open_settings,
                           font=(FONT_NAME, 11))
        self._glass_button(308, 324, 132, 42, "最小化到托盘", self.hide_to_tray,
                           font=(FONT_NAME, 11))

        self.cv.create_text(20, 382, anchor="nw",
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
            ("button", "btn_20_324", (17, 321, 155, 369)),
            ("button", "btn_164_324", (161, 321, 299, 369)),
            ("button", "btn_308_324", (305, 321, 443, 369)),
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
        """在主画布创建玻璃开关。轨道圆角矩形拼合，滑块可 120ms 缓动。"""
        color = BLUE if on else SWITCH_OFF
        x1, y1, x2, y2 = x + 1, y + 4, x + 51, y + 26
        tag = "sw_" + name
        ids = [
            self.cv.create_rectangle(x1 + 11, y1, x2 - 11, y2, fill=color, outline="", tags=tag),
            self.cv.create_rectangle(x1, y1 + 11, x2, y2 - 11, fill=color, outline="", tags=tag),
            self.cv.create_oval(x1, y1, x1 + 22, y1 + 22, fill=color, outline="", tags=tag),
            self.cv.create_oval(x2 - 22, y1, x2, y1 + 22, fill=color, outline="", tags=tag),
            self.cv.create_oval(x1, y2 - 22, x1 + 22, y2, fill=color, outline="", tags=tag),
            self.cv.create_oval(x2 - 22, y2 - 22, x2, y2, fill=color, outline="", tags=tag),
        ]
        pos = 30 if on else 4
        knob = self.cv.create_oval(x + pos, y + 6, x + pos + 18, y + 24,
                                   fill="#ffffff", outline=EDGE_CONTROL, tags=tag)
        handler = self._on_toggle if name == "autostart" else self._on_egg_toggle
        self._switches[name] = {"ids": ids, "knob": knob, "x": x, "y": y,
                                "pos": pos, "color": color, "on": on, "anim": None,
                                "cmd": handler}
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
        c0, c1 = sw["color"], (BLUE if on else SWITCH_OFF)
        knob, ids = sw["knob"], sw["ids"]
        if not self._anim:
            self.cv.coords(knob, x + p1, y + 6, x + p1 + 18, y + 24)
            for iid in ids:
                self.cv.itemconfig(iid, fill=c1)
            sw["pos"], sw["color"] = p1, c1
            sw["anim"] = None
            return

        def frame(i):
            t = i / 5.0
            px = p0 + (p1 - p0) * t
            self.cv.coords(knob, x + px, y + 6, x + px + 18, y + 24)
            col = _lerp_color(c0, c1, t)
            for iid in ids:
                self.cv.itemconfig(iid, fill=col)
            if i < 5:
                sw["anim"] = self.root.after(24, frame, i + 1)
            else:
                sw["anim"] = None

        frame(1)
        sw["pos"], sw["color"] = p1, c1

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
        return "已抢到 %d 个 · 自动避开紫色炸弹" % self.egg_hits

    def _on_toggle(self, _event=None):
        val = not self.autostart_var.get()
        self.autostart_var.set(val)
        self._set_switch("autostart", val)
        self.set_autostart(val)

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
        tk.Label(banner, text="⚠  做 题 提 醒  ⚠", font=(FONT_NAME, 18, "bold"),
                 fg="#FFFFFF", bg="#E53935").pack(expand=True)

        content = tk.Frame(body, bg="#FFFFFF")
        content.pack(fill=tk.BOTH, expand=True, pady=14)

        tk.Label(content, text="该做题啦！", font=(FONT_NAME, 34, "bold"),
                 fg="#E53935", bg="#FFFFFF").pack()
        tk.Label(content, text="检测到老师发布的新题目，请立即作答",
                 font=(FONT_NAME, 12), fg=MUTED, bg="#FFFFFF").pack(pady=(6, 0))

        btn = tk.Button(
            content, text="知 道 了", font=(FONT_NAME, 13, "bold"),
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
            self.countdown_win = None
            self.countdown_label = None

    def process_queue(self):
        try:
            while True:
                kind, data = self.msg_queue.get_nowait()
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
                        self.egg_desc.set("已抢到 %d 个 · 自动避开紫色炸弹" % data)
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
                else:
                    self.egg_in_game = False
            else:
                self.egg_in_game = False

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
        win.geometry("400x646")
        win.resizable(False, False)
        win.configure(bg="#F7FBFF")
        try:
            win.iconphoto(True, self._icon_photo)
        except Exception:
            pass
        win.transient(self.root)
        win.protocol("WM_DELETE_WINDOW", lambda: self._close_settings(win))

        tk.Label(win, text="设置", font=(FONT_NAME, 16, "bold"),
                 fg=TEXT, bg="#F7FBFF").place(x=24, y=20)
        tk.Label(win, text="调整提醒方式与检测节奏", font=(FONT_NAME, 9),
                 fg=MUTED, bg="#F7FBFF").place(x=24, y=48)
        sep = tk.Frame(win, bg=LINE, height=1)
        sep.place(x=24, y=74, width=352)

        # 声音设置
        c1 = tk.Canvas(win, width=352, height=124, highlightthickness=0, bd=0, bg="#F7FBFF")
        c1.place(x=24, y=90)
        _round_rect(c1, 0, 0, 352, 124, 10, CARD)
        tk.Label(win, text="提醒声音", font=(FONT_NAME, 11, "bold"),
                 fg=TEXT, bg=CARD).place(x=40, y=102)
        sound_var = tk.StringVar(value=self.config.get("sound", "chime"))
        sounds = [("off", "关闭（静音）"), ("system", "系统提示音"), ("chime", "叮咚双音")]
        for i, (val, label) in enumerate(sounds):
            tk.Radiobutton(win, text=label, variable=sound_var, value=val,
                           font=(FONT_NAME, 10), fg=TEXT, bg=CARD,
                           activebackground=CARD, selectcolor="#E8F4FE",
                           highlightthickness=0).place(x=56, y=128 + i * 26)

        # 间隔设置
        c2 = tk.Canvas(win, width=352, height=116, highlightthickness=0, bd=0, bg="#F7FBFF")
        c2.place(x=24, y=226)
        _round_rect(c2, 0, 0, 352, 116, 10, CARD)
        tk.Label(win, text="检测间隔（秒）", font=(FONT_NAME, 10, "bold"),
                 fg=TEXT, bg=CARD).place(x=40, y=238)
        check_var = tk.StringVar(value=str(self.config.get("check_interval", 1.5)))
        tk.Spinbox(win, from_=0.5, to=30.0, increment=0.5, textvariable=check_var,
                   width=8, font=(FONT_NAME, 10),
                   relief=tk.FLAT, highlightbackground=LINE, highlightthickness=1).place(x=270, y=234)
        tk.Label(win, text="屏幕检测频率，越小反应越快", font=(FONT_NAME, 9),
                 fg=MUTED, bg=CARD).place(x=40, y=262)

        tk.Label(win, text="重复提醒间隔（分钟）", font=(FONT_NAME, 10, "bold"),
                 fg=TEXT, bg=CARD).place(x=40, y=292)
        repeat_var = tk.StringVar(value=str(self.config.get("repeat_interval", 3)))
        tk.Spinbox(win, from_=0, to=60, increment=1, textvariable=repeat_var,
                   width=8, font=(FONT_NAME, 10),
                   relief=tk.FLAT, highlightbackground=LINE, highlightthickness=1).place(x=270, y=288)
        tk.Label(win, text="题目未做时每隔多久再提醒一次，0 为不重复",
                 font=(FONT_NAME, 9), fg=MUTED, bg=CARD).place(x=40, y=316)

        # 超时自动答题设置
        c3 = tk.Canvas(win, width=352, height=110, highlightthickness=0, bd=0, bg="#F7FBFF")
        c3.place(x=24, y=350)
        _round_rect(c3, 0, 0, 352, 110, 10, WARN_TINT)
        tk.Label(win, text="超时自动答题", font=(FONT_NAME, 11, "bold"),
                 fg=WARN_TEXT, bg=WARN_TINT).place(x=40, y=362)
        tk.Label(win, text="超时未作答时自动选择固定选项并提交", font=(FONT_NAME, 9),
                 fg=MUTED, bg=WARN_TINT).place(x=40, y=384)
        answer_var = tk.StringVar(value=str(self.config.get("auto_answer", "off")))
        for i, (val, label) in enumerate([("off", "关闭"), ("A", "选 A"), ("B", "选 B"),
                                          ("C", "选 C"), ("D", "选 D")]):
            tk.Radiobutton(win, text=label, variable=answer_var, value=val,
                           font=(FONT_NAME, 9), fg=TEXT, bg=WARN_TINT,
                           activebackground=WARN_TINT, selectcolor=WARN_ACCENT,
                           highlightthickness=0).place(x=30 + i * 65, y=408)
        delay_var = tk.StringVar(value=str(self.config.get("auto_delay", 10)))
        tk.Label(win, text="等待(秒)", font=(FONT_NAME, 9),
                 fg=TEXT, bg=WARN_TINT).place(x=40, y=434)
        tk.Spinbox(win, from_=2, to=120, increment=1, textvariable=delay_var,
                   width=7, font=(FONT_NAME, 9),
                   relief=tk.FLAT, highlightbackground=LINE, highlightthickness=1).place(x=105, y=430)

        # 抢彩蛋设置
        c4 = tk.Canvas(win, width=352, height=118, highlightthickness=0, bd=0, bg="#F7FBFF")
        c4.place(x=24, y=470)
        _round_rect(c4, 0, 0, 352, 118, 10, OK_TINT)
        tk.Label(win, text="自动抢彩蛋", font=(FONT_NAME, 11, "bold"),
                 fg=OK_TEXT, bg=OK_TINT).place(x=40, y=482)
        tk.Label(win, text="仅点好蛋，自动避开紫色炸弹；开关在主界面",
                 font=(FONT_NAME, 9), fg=MUTED, bg=OK_TINT).place(x=40, y=504)
        egg_interval_var = tk.StringVar(value=str(self.config.get("egg_interval", 0.15)))
        tk.Label(win, text="点击间隔（秒）", font=(FONT_NAME, 9),
                 fg=TEXT, bg=OK_TINT).place(x=40, y=528)
        tk.Spinbox(win, from_=0.05, to=1.00, increment=0.05, textvariable=egg_interval_var,
                   width=7, font=(FONT_NAME, 9),
                   relief=tk.FLAT, highlightbackground=LINE, highlightthickness=1).place(x=140, y=524)
        egg_prio_var = tk.StringVar(value=str(self.config.get("egg_priority", "score")))
        tk.Label(win, text="优先顺序", font=(FONT_NAME, 9),
                 fg=TEXT, bg=OK_TINT).place(x=40, y=556)
        for i, (val, label) in enumerate([("score", "识别最准"), ("near", "就近连点")]):
            tk.Radiobutton(win, text=label, variable=egg_prio_var, value=val,
                           font=(FONT_NAME, 9), fg=TEXT, bg=OK_TINT,
                           activebackground=OK_TINT, selectcolor=OK_ACCENT,
                           highlightthickness=0).place(x=140 + i * 100, y=552)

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
            try:
                egg_iv = float(egg_interval_var.get())
                if egg_iv < 0.05 or egg_iv > 1.0:
                    raise ValueError
            except Exception:
                egg_iv = 0.30
            egg_prio = egg_prio_var.get()
            if egg_prio not in ("score", "near"):
                egg_prio = "score"
            self.config = {
                "sound": sound_var.get(), "check_interval": ci, "repeat_interval": ri,
                "auto_answer": ans, "auto_delay": delay,
                "egg_catch": bool(self.egg_var.get()),
                "egg_interval": egg_iv, "egg_priority": egg_prio,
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
                self._apply_status_style(found)
                self.status_title.set("发现题目，请及时作答" if found else "正在监控中")
                self.status_desc.set(
                    "检测到老师发题，请立即作答" if found
                    else "每 %g 秒检测一次，发现题目立即提醒" % ci
                )
            except Exception:
                pass
            self._close_settings(win)

        tk.Button(win, text="试听", command=try_sound, font=(FONT_NAME, 10),
                  bg=CARD, fg=MUTED, relief=tk.FLAT, bd=0, cursor="hand2",
                  highlightbackground=LINE, highlightthickness=1).place(x=24, y=600, width=90, height=34)
        tk.Button(win, text="保存", command=do_save, font=(FONT_NAME, 11, "bold"),
                  bg=BLUE_DARK, fg="#ffffff", activebackground=BLUE_DEEP, activeforeground="#ffffff",
                  relief=tk.FLAT, bd=0, cursor="hand2").place(x=286, y=600, width=90, height=34)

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

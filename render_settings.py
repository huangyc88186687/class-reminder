# -*- coding: utf-8 -*-
"""渲染玻璃设置页并截图核对布局。"""
import ctypes
import importlib.util
import time

from PIL import ImageGrab

u = ctypes.windll.user32
_full = ImageGrab.grab()
S = _full.size[0] / float(u.GetSystemMetrics(0))

spec = importlib.util.spec_from_file_location("cr", "main.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
m.play_sound = lambda *a, **k: None

app = m.ReminderApp()
app.root.geometry("+3200+3200")   # 主窗移出屏幕，但保持 mapped（设置页 transient 到它需要父窗可见）


def shot():
    try:
        app.open_settings()
        win = app._settings_win
        win.attributes("-topmost", True)
        win.lift()
        win.focus_force()
        win.update_idletasks()
        win.update()
        time.sleep(0.6)
        win.lift()
        win.update()
        print("rootxy=(%s,%s)" % (win.winfo_rootx(), win.winfo_rooty()))
        x, y = win.winfo_rootx(), win.winfo_rooty()
        w, h = win.winfo_width(), win.winfo_height()
        box = tuple(int(v * S) for v in (x, y, x + w, y + h))
        img = ImageGrab.grab(bbox=box)
        img.save("egg_samples/settings_v40.png")
        print("settings ->", img.size, "client=%dx%d logical" % (w, h))
        print("widgets:", len(win.winfo_children()))
    except Exception:
        import traceback
        traceback.print_exc()
    finally:
        app.root.quit()


app.root.after(800, shot)
app.root.mainloop()

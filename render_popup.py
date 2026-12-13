# -*- coding: utf-8 -*-
"""渲染提醒弹窗视觉稿：常态 / 悬停 两态截图。

三个坑：
1) Tk 的 winfo_rootx/width 返回逻辑坐标，ImageGrab 按物理像素裁剪，需乘 S。
2) Tk on Windows 的 geometry 含标题栏边框，抓客户区才能看清真实布局。
3) 淡入动画期间整窗半透明，截图会发白，抓图前强制 alpha=1。
"""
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

m.play_sound = lambda *a, **k: None      # 静音，渲染不发声

app = m.ReminderApp()
app.root.withdraw()
app._anim = False          # 渲染时关掉淡入动画，直接看终态（否则 update() 每次只推进一帧）


def grab_popup(popup, name, settle=0.9):
    popup.update_idletasks()
    popup.update()
    time.sleep(settle)
    try:
        popup.attributes("-alpha", 1.0)
    except Exception:
        pass
    popup.update()
    x, y = popup.winfo_rootx(), popup.winfo_rooty()
    w, h = popup.winfo_width(), popup.winfo_height()
    box = tuple(int(v * S) for v in (x, y, x + w, y + h))
    img = ImageGrab.grab(bbox=box)
    img.save("egg_samples/%s.png" % name)
    print("%s -> %s  client=%dx%d (logical)" % (name, img.size, w, h))


def shot():
    try:
        app.show_popup()
        popup = app.current_popup
        popup.update()

        sc = m._popup_dpi_scale(popup)
        print("physical=%s logical=%s S=%.3f scale=%.2f"
              % (_full.size, (u.GetSystemMetrics(0), u.GetSystemMetrics(1)), S, sc))
        print("tk geometry=%s  rootxy=(%s,%s)"
              % (popup.winfo_geometry(), popup.winfo_rootx(), popup.winfo_rooty()))

        grab_popup(popup, "popup_v39_normal")

        # 悬停态：合成光标移动不产生 Tk 事件，直接注入 Motion 到按钮坐标
        cv = popup.winfo_children()[0]
        sc = m._popup_dpi_scale(popup)
        bx = popup.winfo_width() - int(32 * sc) - int(112 * sc) // 2
        by = int(136 * sc) + int(40 * sc) // 2
        cv.event_generate("<Motion>", x=bx, y=by)
        popup.update()
        time.sleep(0.3)
        grab_popup(popup, "popup_v39_hover", settle=0.3)

        # 键盘焦点态：Tab 触发焦点环
        cv.event_generate("<Tab>")
        popup.update()
        time.sleep(0.3)
        grab_popup(popup, "popup_v39_focus", settle=0.3)
    except Exception:
        import traceback
        traceback.print_exc()
    finally:
        try:
            app.root.quit()
        except Exception:
            pass


app.root.after(900, shot)
app.root.mainloop()

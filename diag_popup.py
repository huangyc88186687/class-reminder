# -*- coding: utf-8 -*-
"""提醒弹窗功能冒烟测试（v3.9）。

覆盖：客户区几何、位置不越界、悬停/按下/焦点四态换图、
呼吸闪烁换图、Esc/Enter/点击三种关闭方式、小屏收缩逻辑。
"""
import importlib.util
import time

spec = importlib.util.spec_from_file_location("cr", "main.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

m.play_sound = lambda *a, **k: None

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print("%-34s %s %s" % (name, "PASS" if cond else "FAIL", detail))


# ---------- 纯逻辑：小屏收缩 ----------
check("小屏 800 宽不缩放", m._popup_fit_scale(800, 1.0) == 1.0,
      "-> %.2f" % m._popup_fit_scale(800, 1.0))
check("窄屏 480 宽自动缩小", m._popup_fit_scale(480, 1.0) < 1.0,
      "-> %.2f" % m._popup_fit_scale(480, 1.0))
check("高 DPI 2.0 受屏宽约束", m._popup_fit_scale(1707, 2.0) == 1.75,
      "-> %.2f" % m._popup_fit_scale(1707, 2.0))

app = m.ReminderApp()
app.root.withdraw()
app._anim = False        # 测静态几何时关掉滑入动画，否则测到的是动画中途的位置


def run():
    try:
        app.show_popup()
        popup = app.current_popup
        popup.update()
        time.sleep(0.3)
        popup.update()

        sw = popup.winfo_screenwidth()
        sh = popup.winfo_screenheight()
        cw, ch = popup.winfo_width(), popup.winfo_height()
        rx, ry = popup.winfo_rootx(), popup.winfo_rooty()

        # 1) 客户区尺寸 = 设计尺寸（Windows 边框取整允许 ±2）
        check("客户区宽度 ≈ 424 逻辑", abs(cw - 424) <= 2, "实际 %d" % cw)
        check("客户区高度 ≈ 200 逻辑", abs(ch - 200) <= 2, "实际 %d" % ch)

        # 2) 停靠右上角且不越界
        check("位于屏幕右半区", rx > sw // 2, "rootx=%d sw=%d" % (rx, sw))
        check("右边界不超出屏幕", rx + cw <= sw, "%d <= %d" % (rx + cw, sw))
        check("上边界在可视区内", 0 <= ry < sh, "rooty=%d" % ry)
        check("右边距 ≈ 28 逻辑", abs((sw - (rx + cw)) - 28) <= 16,
              "右边距 %d" % (sw - (rx + cw)))

        # 3) 四态换图（按 pbtn tag 定位按钮图，不能取第一个 image——那是底图）
        cv = popup.winfo_children()[0]
        btn_item = None
        for it in cv.find_all():
            try:
                if cv.type(it) == "image" and "pbtn" in cv.gettags(it):
                    btn_item = it
                    break
            except Exception:
                continue
        check("定位到按钮贴图 item", btn_item is not None)
        base_img = cv.itemcget(btn_item, "image")

        sc = m._popup_dpi_scale(popup)
        bx = popup.winfo_width() - int(32 * sc) - int(112 * sc) // 2
        by = int(136 * sc) + int(40 * sc) // 2

        cv.event_generate("<Motion>", x=bx, y=by)
        popup.update()
        hover_img = cv.itemcget(btn_item, "image")
        check("悬停切换按钮贴图", hover_img != base_img)

        cv.event_generate("<Tab>")
        popup.update()
        focus_img = cv.itemcget(btn_item, "image")
        check("Tab 显示焦点环贴图", focus_img != hover_img)

        # 4) 呼吸闪烁换图（底图 red/amber 交替，周期 340ms）
        bg_item = None
        for it in cv.find_all():
            if cv.type(it) == "image" and "pbtn" not in cv.gettags(it):
                bg_item = it
                break
        bg1 = cv.itemcget(bg_item, "image")
        time.sleep(0.42)
        popup.update()
        bg2 = cv.itemcget(bg_item, "image")
        check("呼吸描边在换图", bg1 != bg2)

        # 5) Esc 关闭
        popup.event_generate("<KeyPress-Escape>")
        popup.update()
        check("Esc 可关闭弹窗", not popup.winfo_exists())

        # 6) Enter 关闭
        app.show_popup()
        popup = app.current_popup
        popup.update()
        popup.event_generate("<KeyPress-Return>")
        popup.update()
        check("Enter 可关闭弹窗", not popup.winfo_exists())

        # 7) 点击按钮关闭（事件要打在按钮所在坐标上）
        app.show_popup()
        popup = app.current_popup
        popup.update()
        cv2 = popup.winfo_children()[0]
        sc = m._popup_dpi_scale(popup)
        bx = popup.winfo_width() - int(32 * sc) - int(112 * sc) // 2
        by = int(136 * sc) + int(40 * sc) // 2
        cv2.event_generate("<Button-1>", x=bx, y=by)
        popup.update()
        cv2.event_generate("<ButtonRelease-1>", x=bx, y=by)
        popup.update()
        check("点击按钮可关闭弹窗", not popup.winfo_exists())
    except Exception:
        import traceback
        traceback.print_exc()
        results.append(("运行异常", False, ""))
    finally:
        try:
            app.root.quit()
        except Exception:
            pass


app.root.after(800, run)
app.root.mainloop()

fails = [r for r in results if not r[1]]
print("\n%d 项通过 / %d 项失败" % (len(results) - len(fails), len(fails)))
if fails:
    print("失败项：", [r[0] for r in fails])

# -*- coding: utf-8 -*-
"""单元测试：直接调用真实方法 _middle_click_tick，验证猴子 3 连点节奏与取消逻辑。"""
import importlib.util

spec = importlib.util.spec_from_file_location("cr", "main.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class FakeQ:
    def __init__(self):
        self.msgs = []

    def put(self, item):
        self.msgs.append(item)


app = object.__new__(m.ReminderApp)   # 跳过 __init__（不建窗口）
app.middle_hist = []
app.msg_queue = FakeQ()

events = []   # (t, "CLICK"/...)
T = [0.0]
m.focus_class_window = lambda: None
m.phys_to_logical = lambda x, y, s: (x, y)
m.click_at = lambda lx, ly: events.append((T[0], "CLICK(%d,%d)" % (lx, ly))) or True

MONKEY = (100, 100, "monkey")
MELON = (500, 400, "melon")
IMG = (1920, 1080)

# 场景1：猴子 3 连点节奏（首点后 3.2 / 6.4 各补一次）
app._middle_click_tick(MONKEY, 0.0, IMG)
assert events == [(0.0, "CLICK(100,100)")], events
assert app.monkey_pending == 2 and app.monkey_next_t == 3.0
for t in (0.4, 0.8, 1.2, 1.6, 2.0, 2.4, 2.8):
    T[0] = t
    app._middle_click_tick(MONKEY, t, IMG)
assert len(events) == 1, events
T[0] = 3.2
app._middle_click_tick(MONKEY, 3.2, IMG)
assert events[-1] == (3.2, "CLICK(100,100)") and app.monkey_pending == 1
assert app.msg_queue.msgs[-2] == ("status", "状态：猴子红包点击 2/3")
assert app.msg_queue.msgs[-1] == ("coin_add", 30)
for t in (3.6, 4.0, 4.4, 4.8, 5.2, 5.6, 6.0):
    T[0] = t
    app._middle_click_tick(MONKEY, t, IMG)
assert len(events) == 2, events
T[0] = 6.4
app._middle_click_tick(MONKEY, 6.4, IMG)
assert events[-1] == (6.4, "CLICK(100,100)") and app.monkey_pending == 0
assert app.msg_queue.msgs[-2] == ("status", "状态：猴子红包点击 3/3")
assert app.msg_queue.msgs[-1] == ("coin_add", 30)
assert [e[0] for e in events] == [0.0, 3.2, 6.4]
print("场景1 OK：猴子点击时刻", [e[0] for e in events])

# 场景2：首点后场景消失 6 秒 → 取消补点
events[:] = []
app.middle_hist = []
app.monkey_pending = 0
app._middle_click_tick(MONKEY, 100.0, IMG)
assert app.monkey_pending == 2
app._middle_click_tick(None, 105.0, IMG)
assert app.monkey_pending == 2          # 消失 5 秒，还在宽限内
app._middle_click_tick(None, 106.5, IMG)
assert app.monkey_pending == 0          # 消失 6.5 秒，取消
T[0] = 107.0
app._middle_click_tick(None, 107.0, IMG)
assert len(events) == 1                 # 取消后不再点击
print("场景2 OK：场景消失超 6 秒取消补点")

# 场景3：西瓜只点一次（90 秒位置记忆）
events[:] = []
app.middle_hist = []
app.monkey_pending = 0
T[0] = 200.0
app._middle_click_tick(MELON, 200.0, IMG)
T[0] = 201.5
app._middle_click_tick(MELON, 201.5, IMG)
T[0] = 203.0
app._middle_click_tick(MELON, 203.0, IMG)
assert [e[0] for e in events] == [200.0], events
print("场景3 OK：西瓜 90 秒内只点一次")

# 场景4：新一轮猴子在 90 秒后可重新触发
T[0] = 300.0
app._middle_click_tick(MONKEY, 300.0, IMG)
assert app.monkey_pending == 2
print("场景4 OK：新一轮猴子正常触发")
print("ALL_PASS")

# -*- coding: utf-8 -*-
"""截图：整套页面（含多选状态）。"""

import os
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from manager.ui import kit  # noqa: E402
from manager.ui.app import App  # noqa: E402
from PIL import ImageGrab  # noqa: E402

OUT = os.path.join(BASE, "docs", "screenshots")


def pump(app, seconds):
    deadline = time.time() + seconds
    while time.time() < deadline:
        app.update()
        time.sleep(0.01)


def snapshot(app, name):
    app.update_idletasks()
    app.update()
    time.sleep(0.3)
    app.update()
    import ctypes
    from ctypes import wintypes
    hwnd = ctypes.windll.user32.GetParent(app.winfo_id()) or app.winfo_id()
    rect = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
    image = ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom))
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, name)
    image.save(path)
    print("saved", path, image.size)


def main():
    kit.enable_dpi_awareness()
    app = App()
    sw, sh = app.winfo_screenwidth(), app.winfo_screenheight()
    app.geometry(f"{min(1500, sw - 120)}x{min(920, sh - 120)}+30+20")
    app.deiconify()
    app.lift()
    app.attributes("-topmost", True)
    app.focus_force()
    app.update()
    pump(app, 0.8)

    # 多选任务：选中前两个任务
    order = list(app.store.order)
    if len(order) >= 2:
        import types
        ctrl = types.SimpleNamespace(state=0x0004)
        app._select_task(order[0])
        app._select_task(order[1], ctrl)

    task = app.current_task
    if task is not None:
        task.user = "孟玉珍"
        task.set_courses([
            {"courseId": "267311512", "clazzId": "1", "cpi": "1", "title": "美术鉴赏", "teacher": "李松"},
            {"courseId": "266551162", "clazzId": "1", "cpi": "1", "title": "程序设计基础", "teacher": "赵一鸣"},
            {"courseId": "266516341", "clazzId": "1", "cpi": "1", "title": "数据库技术应用", "teacher": "栗国保"},
            {"courseId": "266471871", "clazzId": "1", "cpi": "1", "title": "习近平新时代中国特色社会主义思想概论Ⅰ", "teacher": "王洁"},
        ])
        points = [{"id": str(i), "title": f"1.{i} 章节标题示例", "has_finished": i % 4 == 0}
                  for i in range(1, 13)]
        for course in task.courses:
            task.chapters[str(course["courseId"])] = [dict(p) for p in points]
        task.status[task.point_key("267311512", "2")] = "running"
        task.stats = {"done": 9, "failed": 1, "skipped": 0, "total": 48, "not_open": 2}
        task.phase = "running"
        task.current_job = "1.3 视频：艺术的分类"
        task.video = {"label": "视频", "cur": 46, "total": 180}
        for index in range(12):
            task.logs.append((time.time(), "INFO", f"当前章节: 1.{index} 章节标题示例"))
        task.logs.append((time.time(), "WARNING", "章节未开放: 3.1 阅读"))
        app.pages["courses"].update_task(task)
        app.pages["overview"].update_task(task)

    app.tabbar.select("overview")
    app._switch_tab("overview")
    pump(app, 0.5)
    snapshot(app, "overview.png")

    app.tabbar.select("courses")
    app._switch_tab("courses")
    pump(app, 0.3)
    page = app.pages["courses"]
    if page.rows:
        page.select_all()
    pump(app, 0.4)
    snapshot(app, "courses.png")

    if len(order) >= 2:
        import types
        plain = types.SimpleNamespace(state=0)
        app._select_task(order[0], plain)
        pump(app, 0.3)
        snapshot(app, "tasks_multi.png")

    app.tabbar.select("exam")
    app._switch_tab("exam")
    pump(app, 0.3)
    snapshot(app, "exam.png")

    app.tabbar.select("settings")
    app._switch_tab("settings")
    pump(app, 0.4)
    snapshot(app, "settings.png")

    app.destroy()
    return 0


if __name__ == "__main__":
    sys.exit(main())

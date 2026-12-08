# -*- coding: utf-8 -*-
"""截图：考试作答状态（假数据）。"""

import os
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from manager.ui import kit  # noqa: E402
from manager.ui.app import App  # noqa: E402
from PIL import ImageGrab  # noqa: E402

OUT = os.path.join(BASE, "docs", "screenshots")


def main():
    kit.enable_dpi_awareness()
    app = App()
    screen_w, screen_h = app.winfo_screenwidth(), app.winfo_screenheight()
    app.geometry(f"{min(1280, screen_w - 160)}x{min(860, screen_h - 160)}+30+20")
    app.deiconify()
    app.lift()
    app.attributes("-topmost", True)
    app.update()
    for _ in range(80):
        app.update()
        time.sleep(0.01)

    task = app.current_task
    task.user = "孟玉珍"
    task.set_courses([{"courseId": "267311512", "clazzId": "1", "cpi": "1",
                       "title": "美术鉴赏", "teacher": "李松"}])
    task.exams = {"267311512": [
        {"exam_id": "10849355", "relation_id": "1", "name": "美术鉴赏期末考试",
         "status": "待做", "deadline": "2027-01-08 23:59", "course_id": "267311512"},
        {"exam_id": "10849356", "relation_id": "2", "name": "美术鉴赏阶段测验",
         "status": "已完成", "deadline": "2026-12-01 23:59", "score": 84.0,
         "course_id": "267311512"},
    ]}
    task.exam_open = {
        "session_id": "267311512:10849355",
        "exam_id": "10849355",
        "course_id": "267311512",
        "name": "美术鉴赏期末考试",
        "question": {
            "index": 3, "total": 40, "qid": "q3", "type": "1", "type_name": "多选题",
            "stem": "关于美术作品的题材与形式，下列说法正确的是：",
            "options": [
                {"value": "A", "text": "题材是作品表现的内容"},
                {"value": "B", "text": "形式是作品的组织方式"},
                {"value": "C", "text": "题材与形式互不影响"},
                {"value": "D", "text": "形式包括构图、色彩与笔触"},
            ],
            "remain": "2680", "manual_hints": ["诚信"],
        },
    }
    app._select(task.name)
    app.tabbar.select("exam")
    app._switch_tab("exam")
    app.update()
    page = app.pages["exam"]
    page.update_task(task)
    page._build_question(task.exam_open["question"])
    for var in list(page._option_vars.values())[:2]:
        if hasattr(var, "set"):
            var.set(True)
    page.suggest_label.configure(text="硅基流动大模型 建议：A, B, D")
    app.update()
    for _ in range(30):
        app.update()
        time.sleep(0.02)

    import ctypes
    from ctypes import wintypes
    hwnd = ctypes.windll.user32.GetParent(app.winfo_id()) or app.winfo_id()
    rect = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
    image = ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom))
    path = os.path.join(OUT, "exam_question.png")
    image.save(path)
    print("saved", path, image.size)
    app.destroy()
    return 0


if __name__ == "__main__":
    sys.exit(main())

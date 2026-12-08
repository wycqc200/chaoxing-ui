# -*- coding: utf-8 -*-
"""截图：题库区（公用+专属）与「应用到全部任务」弹窗。"""

import os
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from manager.ui import kit  # noqa: E402
from manager.ui.app import App  # noqa: E402
from manager.ui.dialogs import ApplyDialog  # noqa: E402
from PIL import ImageGrab  # noqa: E402

OUT = os.path.join(BASE, "docs", "screenshots")


def grab_widget(widget, name):
    import ctypes
    from ctypes import wintypes
    widget.update_idletasks()
    widget.update()
    hwnd = ctypes.windll.user32.GetParent(widget.winfo_id()) or widget.winfo_id()
    rect = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
    image = ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom))
    path = os.path.join(OUT, name)
    image.save(path)
    print("saved", path, image.size)


def main():
    kit.enable_dpi_awareness()
    app = App()
    sw, sh = app.winfo_screenwidth(), app.winfo_screenheight()
    app.geometry(f"{min(1280, sw - 160)}x{min(860, sh - 160)}+30+20")
    app.deiconify()
    app.lift()
    app.attributes("-topmost", True)
    app.update()
    for _ in range(80):
        app.update()
        time.sleep(0.01)

    task = app.current_task
    task.profile["tiku"]["provider"] = "DeepSeek"
    task.profile["tiku"]["deepseek_key"] = "sk-************************"
    task.profile["tiku"]["deepseek_thinking"] = True
    app.pages["settings"].load(task)
    app.tabbar.select("settings")
    app._switch_tab("settings")
    page = app.pages["settings"]
    page.provider_var.set("DeepSeek 官方")
    page._on_provider_selected()
    page.scroll.canvas.yview_moveto(0.52)
    page.scroll._draw_thumb()
    for _ in range(40):
        app.update()
        time.sleep(0.02)
    grab_widget(app, "settings_tiku_deepseek.png")

    dialog = ApplyDialog(app, app.store.order, lambda parts: None)
    dialog.show()
    for _ in range(20):
        app.update()
        time.sleep(0.02)
    grab_widget(dialog, "apply_all.png")
    dialog.destroy()
    app.destroy()
    return 0


if __name__ == "__main__":
    sys.exit(main())

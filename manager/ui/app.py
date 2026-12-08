# -*- coding: utf-8 -*-
"""主窗口：深色侧栏 + 自绘标签页 + 内核控制台（含考试）。"""

import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from urllib.parse import urlencode

from .. import paths, profile as profile_mod
from ..agent_client import AgentClient
from ..task_store import PHASE_COLOR, PHASE_LABEL, Task, TaskStore
from . import kit
from .kit import Btn, Pill, TabBar
from .dialogs import (AnswerDialog, ApplyDialog, ExamVerifyDialog, InputDialog,
                      show_help)
from .pages import CoursePage, ExamPage, LogPage, OverviewPage, SettingsPage

TABS = [("overview", "概览"), ("courses", "课程"), ("exam", "考试"),
        ("logs", "日志"), ("settings", "设置")]

EXAM_NOTES_URL = "https://mooc1.chaoxing.com/exam-ans/exam/test/examcode/examnotes"


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("学习通任务管理器")
        try:
            self.tk.call("tk", "scaling", self.winfo_fpixels("1i") / 72.0)
        except tk.TclError:
            pass
        self.ui_scale = kit.dpi_scale(self)
        # Tk 在 DPI 缩放下的 winfo_screen* 会带系数，这里直接问 Windows 要物理像素
        try:
            import ctypes
            screen_w = ctypes.windll.user32.GetSystemMetrics(0)
            screen_h = ctypes.windll.user32.GetSystemMetrics(1)
        except Exception:
            screen_w = self.winfo_screenwidth()
            screen_h = self.winfo_screenheight()
        width = min(int(1500 * self.ui_scale), max(1000, screen_w - 80))
        height = min(int(920 * self.ui_scale), max(680, screen_h - 120))
        self.geometry(f"{width}x{height}+{max(0, (screen_w - width) // 2)}+20")
        self.minsize(min(int(1240 * self.ui_scale), width),
                     min(int(740 * self.ui_scale), height))
        self.configure(bg=kit.BG)
        kit.style_ttk(self)

        self.store = TaskStore()
        self.inbox = queue.Queue()
        self._ui_calls = queue.Queue()
        self.current_task = None
        self.selected_tasks = set()
        self._auto_synced = set()
        self._snapshot_dirty = set()
        self._last_snapshot = {}
        self.pages = {}
        self.nav_rows = {}
        self._nav_order = None
        self._header_cache = {}
        self._ticks = 0

        self._build_layout()
        self._bootstrap()
        self.refresh_task_list()
        self._pump()
        if paths.NOTICE:
            self.set_status(paths.NOTICE)
            self.after(600, lambda: self._notice(paths.NOTICE, "数据目录"))
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<F5>", lambda _e: self.action_refresh_courses())
        self.bind("<Control-s>", lambda _e: self.action_save_settings())

    # ================================================================ 布局
    def _build_layout(self):
        sidebar = tk.Frame(self, bg=kit.SIDEBAR, width=int(252 * self.ui_scale))
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        brand = tk.Frame(sidebar, bg=kit.SIDEBAR, padx=18, pady=18)
        brand.pack(fill="x")
        tk.Label(brand, text="学习通", bg=kit.SIDEBAR, fg="#ffffff",
                 font=(kit.FAMILY, 16, "bold"), anchor="w").pack(anchor="w")
        tk.Label(brand, text="任务管理器 · 内核直连", bg=kit.SIDEBAR, fg=kit.SIDEBAR_MUTED,
                 font=kit.FONT_SM, anchor="w").pack(anchor="w")

        action_row = tk.Frame(sidebar, bg=kit.SIDEBAR, padx=14)
        action_row.pack(fill="x")
        Btn(action_row, "＋ 新建任务", kind="primary", command=self.action_new_task,
            outer=kit.SIDEBAR).pack(fill="x")

        tk.Label(sidebar, text="任务列表（Ctrl / Shift 可多选）", bg=kit.SIDEBAR,
                 fg=kit.SIDEBAR_MUTED, font=kit.FONT_SM, anchor="w",
                 padx=18).pack(anchor="w", pady=(16, 4))
        self.nav_area = kit.ScrollArea(sidebar, bg=kit.SIDEBAR)
        self.nav_area.pack(fill="both", expand=True, padx=(8, 4))

        footer = tk.Frame(sidebar, bg=kit.SIDEBAR, padx=12, pady=10)
        footer.pack(fill="x", side="bottom")
        Btn(footer, "复制", kind="sidebar", height=30, command=self.action_duplicate,
            outer=kit.SIDEBAR).pack(side="left", expand=True, fill="x")
        Btn(footer, "删除", kind="sidebar", height=30, command=self.action_delete,
            outer=kit.SIDEBAR).pack(side="left", expand=True, fill="x", padx=4)
        Btn(footer, "说明", kind="sidebar", height=30,
            command=lambda: show_help(self), outer=kit.SIDEBAR).pack(side="left",
                                                                   expand=True, fill="x")

        main = tk.Frame(self, bg=kit.BG)
        main.pack(side="left", fill="both", expand=True)

        header = tk.Frame(main, bg=kit.SURFACE, padx=22, pady=14)
        header.pack(fill="x")
        info = tk.Frame(header, bg=kit.SURFACE)
        info.pack(side="left", fill="x", expand=True)
        self.title_label = tk.Label(info, text="未选择任务", bg=kit.SURFACE, fg=kit.TEXT,
                                    font=(kit.FAMILY, 16, "bold"), anchor="w")
        self.title_label.pack(anchor="w")
        meta = tk.Frame(info, bg=kit.SURFACE)
        meta.pack(anchor="w", pady=(6, 0))
        self.phase_pill = kit.Pill(meta, "未连接", "neutral", outer=kit.SURFACE)
        self.phase_pill.pack(side="left")
        self.user_label = tk.Label(meta, text="", bg=kit.SURFACE, fg=kit.TEXT_MUTED,
                                   font=kit.FONT_SM)
        self.user_label.pack(side="left", padx=10)
        self.busy_label = tk.Label(meta, text="", bg=kit.SURFACE, fg=kit.TEXT_FAINT,
                                   font=kit.FONT_SM)
        self.busy_label.pack(side="left", padx=6)
        self.model_pill = kit.Pill(meta, "模型 —", "neutral", outer=kit.SURFACE)
        self.model_pill.pack(side="left", padx=6)
        self.model_pill.bind("<Button-1>", lambda _e: self._jump_to_settings())
        self.model_pill.configure(cursor="hand2")
        self.selection_label = tk.Label(meta, text="", bg=kit.SURFACE, fg=kit.PRIMARY,
                                        font=(kit.FAMILY, 8, "bold"))
        self.selection_label.pack(side="left", padx=6)

        actions = tk.Frame(header, bg=kit.SURFACE)
        actions.pack(side="right")
        self.btn_login = kit.Btn(actions, "登录 / 刷新课程", command=self.action_refresh_courses,
                                 outer=kit.SURFACE)
        self.btn_login.pack(side="left", padx=3)
        self.btn_start = kit.Btn(actions, "开始学习", kind="primary",
                                 command=self.action_start_selected, outer=kit.SURFACE)
        self.btn_start.pack(side="left", padx=3)
        self.btn_pause = kit.Btn(actions, "暂停", command=self.action_pause, outer=kit.SURFACE)
        self.btn_pause.pack(side="left", padx=3)
        self.btn_resume = kit.Btn(actions, "继续", command=self.action_resume, outer=kit.SURFACE)
        self.btn_resume.pack(side="left", padx=3)
        self.btn_stop = kit.Btn(actions, "停止", kind="danger", command=self.action_stop,
                                outer=kit.SURFACE)
        self.btn_stop.pack(side="left", padx=3)

        tab_wrap = tk.Frame(main, bg=kit.BG, padx=20, pady=12)
        tab_wrap.pack(fill="x")
        self.tabbar = kit.TabBar(tab_wrap, TABS, command=self._switch_tab, bg=kit.BG)
        self.tabbar.pack(anchor="w")

        self.page_container = tk.Frame(main, bg=kit.BG)
        self.page_container.pack(fill="both", expand=True, padx=18, pady=(12, 6))
        for key, _label in TABS:
            page = self._make_page(key, self.page_container)
            page.place(relx=0, rely=0, relwidth=1, relheight=1)
            self.pages[key] = page
        self.pages["overview"].lift()

        status = tk.Frame(main, bg=kit.SURFACE, padx=20, pady=6)
        status.pack(fill="x")
        self.status_var = tk.StringVar(value="就绪")
        tk.Label(status, textvariable=self.status_var, bg=kit.SURFACE, fg=kit.TEXT_MUTED,
                 font=kit.FONT_SM).pack(side="left")
        self.tick_var = tk.StringVar(value="")
        tk.Label(status, textvariable=self.tick_var, bg=kit.SURFACE, fg=kit.TEXT_FAINT,
                 font=kit.FONT_SM).pack(side="right")

    def _make_page(self, key, master):
        mapping = {
            "overview": OverviewPage,
            "courses": CoursePage,
            "exam": ExamPage,
            "logs": LogPage,
            "settings": SettingsPage,
        }
        return mapping[key](self, master)

    def _switch_tab(self, key):
        page = self.pages.get(key)
        if page is not None:
            page.lift()
            if self.current_task is not None:
                page.update_task(self.current_task)

    # ================================================================ 启动
    def _bootstrap(self):
        paths.ensure_dirs()
        if os.listdir(paths.ROAMING_DIR):
            return
        prof = profile_mod.load_template() or profile_mod.migrate_root_config()
        if not prof:
            return
        try:
            task = self.store.create("default", template=prof)
            if profile_mod.load_template() is not None:
                task.profile = profile_mod.clear_account(task.profile)
                self.store.save(task.name)
            self.set_status("已按默认模板创建任务「default」")
        except Exception:
            pass

    # ================================================================ 侧栏
    def refresh_task_list(self, keep_selection=True):
        selected = self.current_task.name if self.current_task else None
        self.store.scan()
        if self.store.order != self._nav_order:
            self._rebuild_nav()
        self.selected_tasks &= set(self.store.order)
        for name, row in self.nav_rows.items():
            task = self.store.get(name)
            if task is None:
                continue
            overall = task.overall()
            row.set_content(name, PHASE_LABEL.get(task.phase, task.phase),
                            f"{overall['percent']}%")
        if not self.store.order:
            self._set_current(None)
            return
        target = selected if keep_selection and selected in self.store.order else self.store.order[0]
        if not self.selected_tasks:
            self.selected_tasks = {target}
        self._set_current(target)

    def _rebuild_nav(self):
        for child in list(self.nav_area.body.winfo_children()):
            child.destroy()
        self.nav_rows.clear()
        for name in self.store.order:
            row = kit.NavRow(self.nav_area.body, name, "", "",
                             command=lambda event=None, n=name: self._select_task(n, event))
            row.pack(fill="x", pady=1)
            self.nav_rows[name] = row
        self._nav_order = list(self.store.order)

    def _select(self, name):
        self.selected_tasks = {name}
        self._paint_nav_selection()
        if self.current_task and self.current_task.name == name:
            self._refresh_header(self.current_task)
            return
        self._set_current(name)

    def _select_task(self, name, event=None):
        ctrl = bool(event and (getattr(event, "state", 0) & 0x0004))
        shift = bool(event and (getattr(event, "state", 0) & 0x0001))
        order = list(self.store.order)
        if shift and self.current_task and self.current_task.name in order and name in order:
            a = order.index(self.current_task.name)
            b = order.index(name)
            self.selected_tasks |= set(order[min(a, b):max(a, b) + 1])
        elif ctrl:
            if name in self.selected_tasks and len(self.selected_tasks) > 1:
                self.selected_tasks.discard(name)
            else:
                self.selected_tasks.add(name)
        else:
            self.selected_tasks = {name}
        if not self.selected_tasks:
            self.selected_tasks = {name}
        self._paint_nav_selection()
        if self.current_task is None or self.current_task.name != name:
            self._set_current(name)
        else:
            self._refresh_header(self.current_task)
            self._update_selection_label()

    def _paint_nav_selection(self):
        for key, row in self.nav_rows.items():
            row.set_selected(key in self.selected_tasks)
        self._update_selection_label()

    def _update_selection_label(self):
        if not hasattr(self, "selection_label"):
            return
        count = len(self.selected_tasks)
        self.selection_label.configure(
            text=f"已选 {count} 个任务" if count > 1 else "")

    def _set_current(self, name):
        task = self.store.get(name) if name else None
        self.current_task = task
        if task is not None and task.name not in self.selected_tasks:
            self.selected_tasks = {task.name}
        self._paint_nav_selection()
        if task is None:
            self.title_label.configure(text="未选择任务")
            self.user_label.configure(text="")
            self.phase_pill.set("未连接", "neutral")
            settings = self.pages["settings"]
            # 没有任务时也让设置页显示一份默认表单，用户可以先填、保存时再建任务
            if getattr(settings, "_task_name", None) is not None or not getattr(settings, "vars", None):
                settings.load(None)
            for page in self.pages.values():
                page.update_task(None)
            self._update_buttons()
            return
        self.title_label.configure(text=task.name)
        self._header_cache.clear()
        self._refresh_header(task)
        self.pages["settings"].load(task)
        for page in self.pages.values():
            page.update_task(task)
        self._update_buttons()
        self._maybe_auto_sync(task)

    # ------------------------------------------------------------ 自动同步
    def _maybe_auto_sync(self, task):
        if task is None or task.name in self._auto_synced:
            return
        if task.is_running():
            return
        if task.client is not None and task.client.is_alive():
            self._auto_synced.add(task.name)
            return
        problems = profile_mod.validate(task.profile)
        if any(level == "error" for level, _ in problems):
            return
        self._auto_synced.add(task.name)
        self.after(350, lambda: self._auto_sync(task))

    def _auto_sync(self, task):
        if task is None or self.store.get(task.name) is not task:
            return
        if task.is_running():
            return
        self.set_status(f"{task.name}: 正在自动同步账号与章节 ...")

        def start(ok):
            if not ok:
                self.set_status(f"{task.name}: 内核启动失败，可手动点「登录 / 刷新课程」")
                return

            def finish(success):
                if success:
                    self._persist(task, force=True)
                    chapters = sum(len(points) for points in task.chapters.values())
                    self.set_status(f"{task.name}: 已同步 {len(task.courses)} 门课程"
                                    + (f" / {chapters} 个章节（快照）" if chapters else "")
                                    + "，章节按需读取")
                    if self.current_task is task:
                        self.pages["courses"].update_task(task)
                        self.pages["overview"].update_task(task)
                else:
                    self.set_status(f"{task.name}: 自动同步失败，可手动点「登录 / 刷新课程」")
                self._refresh_header(task)

            self._run_steps(task, self._standard_steps(task, interactive=False), finish)

        self._ensure_client(task, start)

    def _persist(self, task, force=False):
        """把课程/章节/进度快照写盘，下次打开立刻能看到。"""
        if task is None or not task.chapters and not task.courses:
            return
        now = time.time()
        if not force and now - self._last_snapshot.get(task.name, 0) < 3:
            self._snapshot_dirty.add(task.name)
            return
        self._last_snapshot[task.name] = now
        self._snapshot_dirty.discard(task.name)
        self.store.save_snapshot(task)

    def _refresh_header(self, task=None):
        task = task or self.current_task
        if task is None:
            return
        phase = task.phase
        tone = {"running": "success", "paused": "warn", "error": "danger",
                "finished": "primary", "ready": "success"}.get(phase, "neutral")
        self.phase_pill.set(PHASE_LABEL.get(phase, phase), tone)
        username = str(task.profile["common"].get("username") or "").strip()
        self.user_label.configure(text=task.user
                                  or (f"未登录 · {username}" if username else "未登录"))
        self.busy_label.configure(text=task.busy or "")
        if task.busy != getattr(task, "_busy_text", ""):
            task._busy_text = task.busy
            task._busy_ts = time.time() if task.busy else 0.0
        if task.tiku_name:
            model = task.tiku_model or ""
            text = task.tiku_name if not model else f"{task.tiku_name} · {model}"
            self.model_pill.set(text, "primary")
        else:
            chain = profile_mod.provider_chain(task.profile)
            label = "、".join(profile_mod.PROVIDER_LABEL.get(n, n) for n in chain[:2]) or "未配置"
            self.model_pill.set(f"模型 · {label}", "neutral")
        if self.nav_rows.get(task.name):
            overall = task.overall()
            self.nav_rows[task.name].set_content(
                task.name, PHASE_LABEL.get(phase, phase), f"{overall['percent']}%")
        self._update_buttons()

    def _update_buttons(self):
        task = self.current_task
        running = bool(task and task.is_running())
        paused = bool(task and task.phase == "paused")
        busy = False
        if task is not None and task.busy:
            alive = task.client is not None and task.client.is_alive()
            started = float(getattr(task, "_busy_ts", 0) or 0)
            if not alive:
                # 内核不在跑，busy 一定是上次流程遗留的，直接清掉，否则按钮永远灰着
                task.busy = ""
            elif started and time.time() - started > 180:
                task.add_log("WARNING",
                             f"操作「{task.busy}」超过 180 秒未返回，已自动解锁按钮")
                task.busy = ""
            else:
                busy = True
        self.btn_login.set_enabled(task is not None and not running and not busy)
        self.btn_start.set_enabled(task is not None and not running and not busy)
        self.btn_pause.set_enabled(task is not None and task.phase == "running")
        self.btn_resume.set_enabled(paused)
        self.btn_stop.set_enabled(running)

    def set_status(self, text):
        self.status_var.set(text)

    def _jump_to_settings(self):
        if self.current_task is None:
            return
        self.tabbar.select("settings")
        self._switch_tab("settings")

    def report_callback_exception(self, exc, value, tb):
        import traceback as _tb
        text = "".join(_tb.format_exception(exc, value, tb))
        if self.current_task is not None:
            self.current_task.add_log("ERROR", f"界面异常: {value}")
            for line in text.strip().splitlines()[-6:]:
                self.current_task.add_log("ERROR", line)
        try:
            sys.stderr.write(text)
        except Exception:
            pass
        self.set_status(f"界面异常: {value}")

    # ================================================================ 任务管理
    def action_new_task(self):
        name = simpledialog.askstring("新建任务", "任务名称（建议英文/数字）:", parent=self)
        if not name:
            return
        template = profile_mod.load_template()
        from_template = template is not None
        if template is None and self.current_task is not None:
            template = self.current_task.profile
        try:
            task = self.store.create(name, template=template)
            if from_template:
                task.profile = profile_mod.clear_account(task.profile)
                self.store.save(name)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("新建失败", str(exc), parent=self)
            return
        self.refresh_task_list(keep_selection=False)
        self._select(name)
        self.tabbar.select("settings")
        self._switch_tab("settings")
        if from_template:
            self.set_status(f"已按默认模板创建任务 {name}（账号已留空，请填写）")
        else:
            self.set_status(f"已创建任务 {name}，请填写账号并保存设置")

    def action_duplicate(self):
        if self.current_task is None:
            return
        name = simpledialog.askstring("复制任务", "新任务名称:", parent=self,
                                      initialvalue=f"{self.current_task.name}_copy")
        if not name:
            return
        try:
            self.store.duplicate(self.current_task.name, name)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("复制失败", str(exc), parent=self)
            return
        self.refresh_task_list(keep_selection=False)
        self._select(name)
        self.set_status(f"已复制为 {name}")

    def action_delete(self):
        tasks = self._selected_task_objects()
        if not tasks:
            return
        names = "、".join(task.name for task in tasks)
        if not messagebox.askyesno(
                "删除任务",
                f"确认删除 {len(tasks)} 个任务及其目录？\n{names}",
                parent=self):
            return
        for task in tasks:
            self.store.delete(task.name)
        self.current_task = None
        self.selected_tasks = set()
        self.refresh_task_list(keep_selection=False)
        self.set_status(f"已删除 {len(tasks)} 个任务")

    def action_rescan(self):
        before = len(self.store.tasks)
        self.refresh_task_list()
        migrated = len(self.store.tasks) - before
        self.set_status(f"扫描完成，共 {len(self.store.order)} 个任务"
                        + (f"，迁移 {migrated} 个旧配置" if migrated > 0 else ""))

    # ================================================================ 内核
    def _ensure_client(self, task, callback):
        if task.client and task.client.is_alive():
            callback(True)
            return
        task.busy = "启动内核"
        task.phase = "starting"
        task.reset_for_connect()
        self._refresh_header(task)
        self.set_status("正在启动内核进程 ...")

        def worker():
            ok = False
            client = None
            try:
                client = AgentClient(
                    task.name,
                    on_event=lambda event, n=task.name: self.inbox.put((n, event["ev"], event["data"])),
                    on_exit=lambda code, n=task.name: self.inbox.put((n, "agent_exit", {"code": code})),
                )
                ok = client.start(40)
                task.client = client
            except Exception as exc:  # noqa: BLE001
                task.add_log("ERROR", f"内核启动失败: {exc}")
            if not ok:
                task.busy = ""
                task.phase = "error"
            self._schedule_ui(lambda: (self._refresh_header(task), callback(ok)))

        threading.Thread(target=worker, daemon=True).start()

    def _run_steps(self, task, steps, done=None):
        if not steps:
            if done:
                done(True)
            return
        step = steps[0]
        task.busy = step.get("busy", "")
        self._refresh_header(task)
        label = step.get("name", step["cmd"])

        def callback(ok, data, error):
            def finish():
                task.busy = ""
                self._refresh_header(task)
                if not ok:
                    task.add_log("ERROR", f"{label} 失败: {error}")
                    self.set_status(f"{label} 失败: {error}")
                    if step.get("on_fail"):
                        step["on_fail"](data, error)
                    if done:
                        done(False)
                    return
                handler = step.get("on_ok")
                if handler:
                    try:
                        handled = handler(data or {})
                    except Exception as exc:  # noqa: BLE001
                        task.add_log("ERROR", f"处理 {label} 结果失败: {exc}")
                        handled = None
                    if handled is False:
                        if done:
                            done(False)
                        return
                self._run_steps(task, steps[1:], done)
            self._schedule_ui(finish)

        if task.client is None or not task.client.is_alive():
            self.set_status("内核未运行")
            if done:
                done(False)
            return
        raw_args = step.get("args") or {}
        try:
            payload = raw_args() if callable(raw_args) else raw_args
        except Exception as exc:  # noqa: BLE001
            task.add_log("ERROR", f"构造 {label} 参数失败: {exc}")
            if done:
                done(False)
            return
        task.client.send(step["cmd"], payload, callback)

    def _login_step(self, task, use_cookies=False, interactive=True):
        def on_login(data):
            if data.get("need_manual"):
                if interactive:
                    self._open_login_verify(task, data["need_manual"])
                else:
                    task.add_log("WARNING", "登录需要滑块验证，等待手动处理")
                    self.set_status(f"{task.name}: 登录需要滑块验证，点「登录 / 刷新课程」处理")
                return False
            task.user = data.get("user") or task.user
            return None

        return {"cmd": "login", "name": "登录", "busy": "登录中",
                "args": {"use_cookies": bool(use_cookies)}, "on_ok": on_login}

    def _courses_step(self, task):
        def on_courses(data):
            task.set_courses(data.get("courses", []))

        return {"cmd": "courses", "name": "读取课程", "busy": "读取课程",
                "on_ok": on_courses}

    def _login_steps(self, task, interactive=True):
        return [self._login_step(task, interactive=interactive),
                self._courses_step(task)]

    def _chapter_step(self, task, course_ids=None):
        def on_chapters(data):
            for cid, points in (data.get("chapters") or {}).items():
                task.chapters[str(cid)] = points

        step = {"cmd": "chapters", "name": "读取章节", "busy": "读取章节",
                "on_ok": on_chapters}
        if course_ids:
            step["args"] = {"course_ids": [str(cid) for cid in course_ids]}
        return step

    def _standard_steps(self, task, interactive=True):
        # 章节按需加载：登录 + 课程名，具体章节等用户选中/开始学习时再取
        return self._login_steps(task, interactive=interactive)

    def _open_login_verify(self, task, info):
        data = (info or {}).get("data") or {}
        url = data.get("login_url") or ("https://passport2.chaoxing.com/login"
                                        "?refer=https%3A%2F%2Fi.chaoxing.com&fid=-1&newversion=true")
        user = str(task.profile["common"].get("username") or "")
        pwd = str(task.profile["common"].get("password") or "")

        def submit(values):
            cookies = values.get("cookies") or []
            if not cookies or not (task.client and task.client.is_alive()):
                return
            self.set_status("已取得登录状态，正在重试登录 ...")

            def imported(ok, _data, _error):
                self._schedule_ui(lambda: self._after_login_captcha(task))

            task.client.send("import_cookies", {"cookies": cookies}, imported)

        ExamVerifyDialog(
            self,
            f"登录验证 · {task.name}",
            "登录需要完成验证",
            "验证窗口会自动填好账号密码并点击登录；出现滑块时先自动拖动，失败就在窗口里手动拖。"
            "登录成功后工具会自动导入登录状态并继续。",
            url, submit, mode="login", login=(user, pwd)).show()

    def _after_login_captcha(self, task):
        if task.client is None or not task.client.is_alive():
            return
        self.set_status("验证完成，正在用登录状态重试 ...")

        def finish(success):
            if success:
                self.set_status(f"{task.name}: 登录成功，课程已刷新（章节按需读取）")
                self.pages["courses"].update_task(task)
                self.pages["overview"].update_task(task)
            self._refresh_header(task)

        self._run_steps(task, [self._login_step(task, use_cookies=True),
                               self._courses_step(task)], finish)

    def _prepare(self, task, error_hint="请先在「设置」里补全账号后保存"):
        try:
            draft = self.pages["settings"].collect(task)
            if self.pages["settings"].chain:
                draft["tiku"]["provider"] = ",".join(self.pages["settings"].chain)
            problems = profile_mod.validate(draft)
            errors = [m for level, m in problems if level == "error"]
            if not errors:
                task.profile = profile_mod.normalize(draft)
                self.store.save(task.name)
        except Exception:
            problems = profile_mod.validate(task.profile)
            errors = [m for level, m in problems if level == "error"]
        if errors:
            messagebox.showerror("配置不完整", "\n".join(errors) + f"\n\n{error_hint}", parent=self)
            self.tabbar.select("settings")
            self._switch_tab("settings")
            return False
        return True

    # ================================================================ 学习控制
    def action_refresh_courses(self):
        task = self.current_task
        if task is None or not self._prepare(task):
            return
        self.set_status("正在登录并读取课程列表（章节按需读取）...")

        def start(ok):
            if not ok:
                messagebox.showerror("内核启动失败", "无法启动内核进程，请检查 Python 环境。", parent=self)
                return

            def finish(success):
                if success:
                    self.set_status(f"课程已更新：{len(task.courses)} 门（章节按需读取）")
                self._refresh_header(task)

            self._run_steps(task, self._standard_steps(task), finish)

        self._ensure_client(task, start)

    def action_fetch_chapters(self, course_ids=None, all_courses=False):
        """按需读取章节：all_courses=True 取全部，否则只取传入的课程。"""
        task = self.current_task
        if task is None:
            return
        ids = None if all_courses else [str(cid) for cid in (course_ids or [])]
        if not all_courses and not ids:
            self.set_status("先在左侧勾选课程，再读取章节")
            return

        def send_chapters():
            if task.client is None or not task.client.is_alive():
                return
            args = {} if all_courses else {"course_ids": ids}
            task.busy = "读取章节"
            self._refresh_header(task)

            def callback(ok, data, error):
                def finish():
                    task.busy = ""
                    self._refresh_header(task)
                    if not ok:
                        task.add_log("ERROR", f"读取章节失败: {error}")
                        self.set_status(f"读取章节失败：{error}")
                        return
                    for cid, points in (data or {}).get("chapters", {}).items():
                        task.chapters[str(cid)] = points
                    task.snapshot_at = time.time()
                    self._persist(task, force=True)
                    count = len((data or {}).get("chapters") or {})
                    self.set_status(
                        f"章节已更新：{count} 门课程"
                        + ("" if all_courses else f"（选中 {len(ids)} 门）"))
                    self.pages["courses"].update_task(task)
                    self.pages["overview"].update_task(task)
                self._schedule_ui(finish)

            task.client.send("chapters", args, callback)

        if task.client and task.client.is_alive():
            send_chapters()
            return
        if not self._prepare(task):
            return

        def start(ok):
            if not ok:
                messagebox.showerror("内核启动失败", "无法启动内核进程，请检查 Python 环境。",
                                     parent=self)
                return
            steps = self._login_steps(task) + [self._chapter_step(task, ids)]
            self._run_steps(task, steps, lambda _ok: self._refresh_header(task))

        self._ensure_client(task, start)

    def action_fetch_all_chapters(self):
        self.action_fetch_chapters(all_courses=True)

    def action_fetch_selected_chapters(self):
        if self.current_task is None:
            return
        self.action_fetch_chapters(self.pages["courses"].selected_course_ids())

    def maybe_fetch_chapters(self, course_ids):
        """课程页勾选/选中的课程如果还没有章节数据，自动补取一次（防抖）。"""
        task = self.current_task
        if task is None or not course_ids:
            return
        if task.client is None or not task.client.is_alive():
            return
        missing = [str(cid) for cid in course_ids if str(cid) not in task.chapters]
        if not missing:
            return
        key = (task.name, tuple(sorted(missing)))
        now = time.time()
        if getattr(self, "_chap_req", None) == key and now - getattr(self, "_chap_ts", 0) < 6:
            return
        self._chap_req = key
        self._chap_ts = now
        self.action_fetch_chapters(missing)

    def _start_run_for(self, task, course_ids, mode="study"):
        if task is None or not self._prepare(task):
            return

        def start(ok):
            if not ok:
                messagebox.showerror("内核启动失败",
                                     f"任务 {task.name} 的内核启动失败，请检查 Python 环境。",
                                     parent=self)
                return
            steps = self._standard_steps(task)
            if course_ids:
                steps.append(self._chapter_step(task, course_ids))
            steps.append({"cmd": "start", "name": "启动学习", "busy": "启动学习",
                          "args": {"course_ids": course_ids, "mode": mode},
                          "on_ok": lambda _d: task.begin_run()})

            def finish(success):
                if success:
                    self.set_status(f"{task.name}: 学习任务已下发，进度实时刷新中")
                self._refresh_header(task)

            self._run_steps(task, steps, finish)

        self._ensure_client(task, start)

    def _start_run(self, course_ids, mode="study"):
        self._start_run_for(self.current_task, course_ids, mode)

    def _selected_task_objects(self):
        names = [name for name in self.store.order if name in self.selected_tasks]
        tasks = [self.store.get(name) for name in names]
        tasks = [task for task in tasks if task is not None]
        return tasks or ([self.current_task] if self.current_task else [])

    def action_start_selected(self):
        tasks = self._selected_task_objects()
        if not tasks:
            return
        current_ids = self.pages["courses"].selected_course_ids()
        started = 0
        for task in tasks:
            if task is self.current_task:
                ids = current_ids
            else:
                ids = []  # 其它任务按“全部课程”启动
            self._start_run_for(task, ids, "study")
            started += 1
        if started > 1:
            self.set_status(f"已对 {started} 个任务下发学习；课程页的选择只作用于当前任务")

    def action_start_all(self):
        self._start_run([], "study")

    def action_start_count(self):
        tasks = self._selected_task_objects()
        current_ids = self.pages["courses"].selected_course_ids()
        for task in tasks:
            ids = current_ids if task is self.current_task else []
            self._start_run_for(task, ids, "count")

    def action_pause(self):
        tasks = [task for task in self._selected_task_objects()
                 if task.client and task.client.is_alive()]
        for task in tasks:
            task.client.pause()
        if tasks:
            self.set_status(f"已在章节边界暂停 {len(tasks)} 个任务（当前任务点会先跑完）")

    def action_resume(self):
        tasks = [task for task in self._selected_task_objects()
                 if task.client and task.client.is_alive()]
        for task in tasks:
            task.client.resume()
        if tasks:
            self.set_status(f"已继续 {len(tasks)} 个任务")

    def action_stop(self):
        tasks = [task for task in self._selected_task_objects()
                 if task.client and task.client.is_alive()]
        if not tasks:
            return
        names = "、".join(task.name for task in tasks[:6])
        if not messagebox.askyesno(
                "停止任务",
                f"确认停止 {len(tasks)} 个任务？\n{names}\n已完成的章节不会回滚。",
                parent=self):
            return
        for task in tasks:
            task.client.stop()
        self.set_status(f"正在停止 {len(tasks)} 个任务 ...")


    # ================================================================ 考试
    def _exam_course(self, task, course_id=None):
        course_id = course_id or self.pages["exam"]._selected_course_id(task)
        if not course_id and task.courses:
            return task.courses[0]
        return task.course_match(course_id) if course_id else None

    def _exam_course_ids(self, task):
        course = self._exam_course(task)
        return [course["courseId"]] if course else []

    @staticmethod
    def _exam_notes_url(task, course, exam_id):
        params = {
            "courseId": course.get("courseId"),
            "classId": course.get("clazzId"),
            "examId": exam_id,
            "cpi": course.get("cpi") or "",
        }
        return "https://mooc1.chaoxing.com/exam-ans/exam/test/examcode/examnotes?" + urlencode(params)

    def action_exam_refresh(self):
        task = self.current_task
        if task is None or not self._prepare(task):
            return

        def start(ok):
            if not ok:
                return
            steps = self._login_steps(task)
            steps.append({"cmd": "exams", "name": "读取考试", "busy": "读取考试",
                          "args": lambda: {"course_ids": self._exam_course_ids(task)},
                          "on_ok": lambda d: self._on_exams(task, d)})

            def finish(success):
                if success:
                    count = sum(len(v) for v in task.exams.values())
                    task.exam_status = f"共 {count} 场考试"
                    self.set_status(task.exam_status)
                self._refresh_header(task)
                self.pages["exam"].update_task(task)

            self._run_steps(task, steps, finish)

        self._ensure_client(task, start)

    def _on_exams(self, task, data):
        exams = data.get("exams") or {}
        errors = data.get("errors") or {}
        for cid, items in exams.items():
            task.exams[str(cid)] = items
        task.exam_errors = errors
        if errors:
            for cid, message in errors.items():
                task.add_log("WARNING", f"考试列表失败 {cid}: {message}")

    def action_exam_open(self):
        task = self.current_task
        if task is None:
            return
        exam = self.pages["exam"].selected_exam(task)
        course = self._exam_course(task)
        if exam is None or course is None:
            messagebox.showinfo("提示", "请先刷新考试列表并选中一场考试。", parent=self)
            return
        self._open_exam(task, course, exam)

    def _open_exam(self, task, course, exam, validate="", signcode="", enc="",
                   cookies=None):
        if task.client is None or not task.client.is_alive():
            messagebox.showinfo("提示", "请先「登录 / 刷新课程」。", parent=self)
            return

        def proceed():
            task.busy = "进入考试"
            self._refresh_header(task)

            def callback(ok, data, error):
                def finish():
                    task.busy = ""
                    self._refresh_header(task)
                    data_ = data or {}
                    if data_.get("need_manual"):
                        self._show_exam_manual(task, course, exam, data_["need_manual"])
                        return
                    if not ok:
                        messagebox.showerror("进入考试失败", str(error), parent=self)
                        return
                    question = data_.get("question") or {}
                    task.exam_open = {
                        "session_id": data_.get("session_id"),
                        "question": question,
                        "exam_id": str(exam.get("exam_id")),
                        "course_id": str(course.get("courseId")),
                        "name": exam.get("name"),
                        "total": data_.get("total") or question.get("total") or 0,
                        "index": question.get("index") or 1,
                        "statuses": data_.get("statuses") or {},
                        "auto_running": False,
                    }
                    task.exam_status = f"考试中：{exam.get('name')}"
                    self.tabbar.select("exam")
                    self._switch_tab("exam")
                    self.pages["exam"].set_auto_status("")
                    self.pages["exam"].update_task(task)
                self._schedule_ui(finish)

            task.client.send("exam_open",
                             {"course_id": course.get("courseId"),
                              "exam_id": exam.get("exam_id"),
                              "validate": validate, "signcode": signcode,
                              "enc": enc}, callback)

        if cookies and task.client and task.client.is_alive():
            self.set_status("正在同步验证窗口的登录状态 ...")

            def imported(ok, data, error):
                self._schedule_ui(proceed)

            task.client.send("import_cookies", {"cookies": cookies}, imported)
        else:
            proceed()

    def _show_exam_manual(self, task, course, exam, manual):
        message = manual.get("message") or "需要手动完成验证"
        notes_url = (manual.get("data") or {}).get("notes_url") or self._exam_notes_url(
            task, course, exam.get("exam_id"))

        def submit(values):
            if message and values.get("validate"):
                task.add_log("INFO", f"考试验证：{message}")
            self._open_exam(task, course, exam,
                            validate=values.get("validate", ""),
                            signcode=values.get("signcode", ""),
                            enc=values.get("enc", ""),
                            cookies=values.get("cookies") or [])

        ExamVerifyDialog(
            self,
            f"考试验证 · {task.name}",
            f"进入考试需要验证：{exam.get('name') or ''}",
            "点「打开验证窗口」后，在页面里完成滑块 / 诚信签名。工具会先尝试自动拖动，"
            "失败就手动拖；抓到 captchavalidate / enc / cookie 后自动继续。",
            notes_url, submit).show()

    def _exam_session(self, task):
        return (task.exam_open or {}).get("session_id")

    def _apply_exam_payload(self, task, data):
        data = data or {}
        open_ = task.exam_open or {}
        if data.get("statuses") is not None:
            open_["statuses"] = data.get("statuses") or {}
        if data.get("total"):
            open_["total"] = data.get("total")
        if data.get("index"):
            open_["index"] = data.get("index")
        if data.get("question"):
            open_["question"] = data["question"]
            question = data["question"]
            open_["index"] = question.get("index") or open_.get("index")
            open_["total"] = question.get("total") or open_.get("total")
            task.exam_status = (f"第 {question.get('index')}/"
                                f"{question.get('total') or '?'} 题")
        task.exam_open = open_
        return open_

    def _exam_auto_running(self, task):
        return bool((task.exam_open or {}).get("auto_running")) if task else False

    def _guard_auto(self, task):
        if self._exam_auto_running(task):
            messagebox.showinfo("自动答题中", "自动答题正在运行，请先点「停止自动」。",
                                parent=self)
            return True
        return False

    def action_exam_prev(self):
        task = self.current_task
        if task is None or self._guard_auto(task):
            return
        open_ = task.exam_open or {}
        question = open_.get("question") or {}
        index = int(question.get("index") or open_.get("index") or 0)
        if index <= 1:
            self.set_status("已经是第一题")
            return
        self.action_exam_goto(index - 1)

    def action_exam_goto(self, index):
        task = self.current_task
        if task is None or self._guard_auto(task):
            return
        session_id = self._exam_session(task)
        if not session_id or not (task.client and task.client.is_alive()):
            return
        task.busy = f"跳到第 {index} 题"
        self._refresh_header(task)

        def callback(ok, data, error):
            def finish():
                task.busy = ""
                self._refresh_header(task)
                if not ok:
                    messagebox.showerror("跳题失败", str(error), parent=self)
                    return
                self._apply_exam_payload(task, data or {})
                self.pages["exam"].update_task(task)
                self.set_status(f"已跳到第 {index} 题")
            self._schedule_ui(finish)

        task.client.send("exam_goto",
                         {"session_id": session_id, "index": int(index)}, callback)

    def action_exam_auto_start(self):
        task = self.current_task
        if task is None:
            return
        if self._guard_auto(task):
            return
        session_id = self._exam_session(task)
        if not session_id or not (task.client and task.client.is_alive()):
            messagebox.showinfo("提示", "请先进入考试。", parent=self)
            return
        page = self.pages["exam"]
        try:
            delay = float(page.auto_delay.get() or 3)
        except ValueError:
            delay = 3.0
        delay = max(1.0, min(30.0, delay))
        submit = bool(page.auto_submit.get())
        if submit and not messagebox.askyesno(
                "自动交卷", "自动答题结束后会立即交卷，确认开启？", parent=self):
            return

        def callback(ok, data, error):
            def finish():
                if not ok:
                    messagebox.showerror("自动答题启动失败", str(error), parent=self)
                    return
                open_ = task.exam_open or {}
                open_["auto_running"] = True
                task.exam_open = open_
                page.set_auto_status(f"自动答题运行中（间隔 {delay:g}s）")
                self.set_status("自动答题已启动")
            self._schedule_ui(finish)

        task.client.send("exam_auto",
                         {"session_id": session_id, "delay": delay, "submit": submit},
                         callback)

    def action_exam_auto_stop(self):
        task = self.current_task
        session_id = self._exam_session(task)
        if not session_id or not (task.client and task.client.is_alive()):
            return
        task.client.send("exam_auto_stop", {"session_id": session_id})
        self.pages["exam"].set_auto_status("正在停止自动答题 ...")

    def action_exam_save_next(self):
        task = self.current_task
        if task is None or self._guard_auto(task):
            return
        session_id = self._exam_session(task)
        if not session_id or not (task.client and task.client.is_alive()):
            return
        answer = self.pages["exam"].collected_answer()
        task.busy = "保存答案"
        self._refresh_header(task)

        def callback(ok, data, error):
            def finish():
                task.busy = ""
                self._refresh_header(task)
                data_ = data or {}
                if not ok:
                    messagebox.showerror("保存失败", str(error), parent=self)
                    return
                self._apply_exam_payload(task, data_)
                if data_.get("finished"):
                    task.exam_status = "已答完，请检查后交卷"
                if not data_.get("saved"):
                    messagebox.showwarning("未保存", data_.get("message") or "保存未成功",
                                           parent=self)
                self.pages["exam"]._built_qid = None
                self.pages["exam"].update_task(task)
            self._schedule_ui(finish)

        task.client.send("exam_answer",
                         {"session_id": session_id, "answer": answer, "next": True}, callback)

    def action_exam_suggest(self):
        task = self.current_task
        if task is None or self._guard_auto(task):
            return
        session_id = self._exam_session(task)
        if not session_id or not (task.client and task.client.is_alive()):
            return

        def callback(ok, data, error):
            def finish():
                if not ok:
                    self.set_status(f"题库作答失败: {error}")
                    return
                values = (data or {}).get("values") or []
                self.pages["exam"].apply_suggestion(values)
                source = (data or {}).get("source") or "题库"
                self.pages["exam"].suggest_label.configure(
                    text=f"{source} 建议：{', '.join(values) if values else '无'}"
                         f"　{(data or {}).get('message') or ''}")
                self.set_status(f"{source} 已给出建议答案")
            self._schedule_ui(finish)

        task.client.send("exam_suggest", {"session_id": session_id}, callback)

    def action_exam_submit(self):
        task = self.current_task
        if task is None or self._guard_auto(task):
            return
        session_id = self._exam_session(task)
        if not session_id or not (task.client and task.client.is_alive()):
            return
        if not messagebox.askyesno("交卷", "确认交卷？交卷后不可撤销（平台可能限制 10 分钟内交卷）。",
                                   parent=self):
            return
        answer = self.pages["exam"].collected_answer()
        task.busy = "交卷中"
        self._refresh_header(task)

        def callback(ok, data, error):
            def finish():
                task.busy = ""
                self._refresh_header(task)
                data_ = data or {}
                if not ok:
                    messagebox.showerror("交卷失败", str(error), parent=self)
                    return
                if data_.get("ok"):
                    task.exam_status = "已交卷"
                    task.exam_open = {}
                    messagebox.showinfo("交卷成功", "考试已提交，可在考试列表查看成绩。", parent=self)
                    self.action_exam_refresh()
                else:
                    message = data_.get("message") or "交卷未成功"
                    if data_.get("wait_seconds"):
                        message += f"\n\n平台限制进入后 10 分钟才能交卷，请 {data_['wait_seconds']} 秒后重试。"
                    messagebox.showwarning("交卷未成功", message, parent=self)
            self._schedule_ui(finish)

        task.client.send("exam_submit", {"session_id": session_id, "answer": answer}, callback)

    def action_exam_open_manual(self):
        task = self.current_task
        exam = self.pages["exam"].selected_exam(task) if task else None
        course = self._exam_course(task) if task else None
        if exam is None or course is None:
            messagebox.showinfo("提示", "请先选中一场考试。", parent=self)
            return
        self._show_exam_manual(task, course, exam, {"kind": "manual",
                                                    "message": "需要手动处理的环节"})

    # ================================================================ 设置
    def action_save_settings(self):
        task = self.current_task
        settings = self.pages["settings"]
        draft = False
        if task is None:
            # 还没建任务：先用默认档案承接当前表单，校验通过后再按名字创建
            task = Task(name="", profile=profile_mod.default_profile())
            draft = True
        try:
            prof = settings.collect(task)
            problems = profile_mod.validate(prof)
        except Exception as exc:  # noqa: BLE001
            import traceback as _tb
            task.add_log("ERROR", f"读取表单失败: {type(exc).__name__}: {exc}")
            task.add_log("ERROR", _tb.format_exc().strip().splitlines()[-1])
            settings.show_save_error(f"读取表单失败：{exc}")
            self._alert("保存失败", f"读取表单时出错：\n{type(exc).__name__}: {exc}")
            return
        settings.show_result(problems)
        errors = [m for level, m in problems if level == "error"]
        if errors:
            self.tabbar.select("settings")
            self._switch_tab("settings")
            self._alert("校验未通过", "\n".join(errors))
            return
        if draft:
            if not self._create_task_from_form(prof):
                return
            return
        task.profile = profile_mod.normalize(prof)
        try:
            self.store.save(task.name)
        except Exception as exc:  # noqa: BLE001
            import traceback as _tb
            detail = _tb.format_exc().strip().splitlines()[-1]
            task.add_log("ERROR", f"保存设置失败: {type(exc).__name__}: {exc}")
            task.add_log("ERROR", f"数据目录: {paths.BASE_DIR}")
            settings.show_save_error(f"保存失败：{exc}")
            self.set_status(f"保存失败：{exc}")
            self._alert("保存失败",
                        f"{type(exc).__name__}: {exc}\n\n数据目录：{paths.BASE_DIR}\n"
                        f"{detail}\n\n"
                        "常见原因：程序目录只读（Program Files / 受控文件夹访问），"
                        "或磁盘已满、被杀毒软件拦截。可把 exe 放到可写目录再试。")
            return
        self._auto_synced.discard(task.name)
        path = paths.profile_path(task.name)
        settings.show_saved(f"设置已保存到 {path}")
        task.add_log("INFO", f"设置已保存：{path}")
        self.set_status("设置已保存")
        self._refresh_header(task)
        self._update_buttons()
        if task.client and task.client.is_alive():
            task.client.push_profile(profile_mod.to_core_profile(task.profile))

            def reload_done(ok, data, error):
                def finish():
                    if ok and data:
                        task.tiku_name = data.get("name") or task.tiku_name
                        task.tiku_model = data.get("model") or task.tiku_model
                        task.tiku_thinking = bool(data.get("thinking"))
                        if "submit" in data:
                            task.tiku_submit = bool(data.get("submit"))
                        message = (f"设置已保存，题库已切换为 {task.tiku_name}"
                                   + (f" · {task.tiku_model}" if task.tiku_model else ""))
                        settings.show_saved(message)
                        self.set_status(message)
                    else:
                        settings.show_saved("设置已保存；题库热更新失败，下次登录生效")
                        self.set_status("设置已保存；题库热更新失败，下次登录生效")
                    self._refresh_header(task)
                self._schedule_ui(finish)

            task.client.send("reload_tiku", {}, reload_done)

    def _create_task_from_form(self, prof):
        """没有任务时点「保存并应用」：弹名称、建任务、把当前表单存进去。"""
        username = str(prof["common"].get("username") or "").strip()
        suggestion = f"任务{username[-4:]}" if username else "default"
        name = simpledialog.askstring("新建任务",
                                      "还没有任务，输入任务名称后保存配置：",
                                      initialvalue=suggestion, parent=self)
        if name is None:
            self.set_status("已取消新建任务")
            return False
        name = name.strip()
        if not name:
            self.set_status("已取消：没有填写任务名称")
            return False
        if self.store.get(name) is not None:
            self._alert("任务已存在", f"任务「{name}」已存在，请在左侧选中它后再保存。")
            return False
        try:
            task = self.store.create(name)
        except Exception as exc:  # noqa: BLE001
            self._alert("新建任务失败", f"{type(exc).__name__}: {exc}\n\n"
                                        f"数据目录：{paths.BASE_DIR}")
            return False
        task.profile = profile_mod.normalize(prof)
        try:
            self.store.save(task.name)
        except Exception as exc:  # noqa: BLE001
            self._alert("保存失败", f"{type(exc).__name__}: {exc}\n\n"
                                    f"数据目录：{paths.BASE_DIR}")
            return False
        self.refresh_task_list()
        self._set_current(task.name)
        path = paths.profile_path(task.name)
        self.pages["settings"].show_saved(f"设置已保存到 {path}")
        task.add_log("INFO", f"新建任务并保存配置：{task.name}")
        self.set_status(f"已新建任务「{task.name}」并保存配置")
        self._update_buttons()
        return True

    def _alert(self, title, message):
        """把主窗提到前面再弹窗，避免提示框藏在别的窗口后面（表现为“点了没反应”）。"""
        try:
            self.deiconify()
            self.lift()
            self.focus_force()
            self.bell()
        except tk.TclError:
            pass
        messagebox.showerror(title, message, parent=self)

    def _notice(self, message, title="提示"):
        try:
            self.deiconify()
            self.lift()
        except tk.TclError:
            pass
        messagebox.showwarning(title, message, parent=self)

    def action_test_model(self):
        task = self.current_task
        if task is None or not self._prepare(task):
            return
        self.set_status("正在测试模型连接 ...")

        def start(ok):
            if not ok:
                return

            steps = self._login_steps(task)[:1]
            steps.append({"cmd": "reload_tiku", "name": "加载模型配置", "busy": "加载模型",
                          "on_ok": lambda data: self._apply_tiku_info(task, data)})
            steps.append({
                "cmd": "check_model", "name": "测试模型", "busy": "测试模型",
                "on_ok": lambda data: self._on_model_check(task, data),
            })
            self._run_steps(task, steps, lambda _s: self._refresh_header(task))

        self._ensure_client(task, start)

    def _apply_tiku_info(self, task, data):
        data = data or {}
        task.tiku_name = data.get("name") or task.tiku_name
        task.tiku_model = data.get("model") or task.tiku_model
        task.tiku_thinking = bool(data.get("thinking"))
        if "submit" in data:
            task.tiku_submit = bool(data.get("submit"))
        self._refresh_header(task)

    def _on_model_check(self, task, data):
        data = data or {}
        task.tiku_name = data.get("name") or task.tiku_name
        task.tiku_model = data.get("model") or task.tiku_model
        if "submit" in data:
            task.tiku_submit = bool(data.get("submit"))
        self._refresh_header(task)
        ok = data.get("ok")
        endpoint = data.get("endpoint") or ""
        messagebox.showinfo(
            "模型测试",
            f"{'✓ 连接正常' if ok else '✗ 连接失败'}\n\n"
            f"题库：{task.tiku_name or '—'}\n"
            f"模型：{task.tiku_model or '—'}\n"
            f"自动提交：{'开' if task.tiku_submit else '关'}\n"
            + (f"端点：{endpoint}\n" if endpoint else "")
            + f"{data.get('message') or ''}",
            parent=self,
        )

    def action_validate_settings(self):
        task = self.current_task
        if task is None:
            return
        problems = profile_mod.validate(self.pages["settings"].collect(task))
        self.pages["settings"].show_result(problems)
        self.tabbar.select("settings")
        self._switch_tab("settings")
        if not problems:
            self.set_status("配置校验通过")

    # ================================================================ 批量与模板
    def _draft_profile(self, task):
        draft = self.pages["settings"].collect(task)
        problems = profile_mod.validate(draft)
        errors = [message for level, message in problems if level == "error"]
        if errors:
            messagebox.showerror("当前配置有误", "\n".join(errors), parent=self)
            self.pages["settings"].show_result(problems)
            return None
        return profile_mod.normalize(draft)

    def action_apply_all(self):
        task = self.current_task
        if task is None:
            return
        draft = self._draft_profile(task)
        if draft is None:
            return

        def do_apply(parts):
            updated = self.store.apply_profile_parts(
                draft, parts, include_account=("account" in parts))
            self.pages["settings"].load(task)
            self.refresh_task_list()
            labels = "、".join(profile_mod.PART_LABELS.get(part, part) for part in parts)
            self.set_status(f"已把 {labels} 应用到 {len(updated)} 个任务")

        ApplyDialog(self, self.store.order, do_apply).show()

    def action_save_template(self):
        task = self.current_task
        if task is None:
            return
        draft = self._draft_profile(task)
        if draft is None:
            return
        path = profile_mod.save_template(draft)
        self.pages["settings"].template_label.configure(
            text=profile_mod.template_summary())
        self.set_status(f"已保存默认模板：{path}")

    def action_load_template(self):
        task = self.current_task
        if task is None:
            return
        template = profile_mod.load_template()
        if template is None:
            messagebox.showinfo("没有模板", "还没有默认模板，先在设置页点「设为默认模板」。",
                                parent=self)
            return
        if not messagebox.askyesno(
                "从模板载入",
                "用默认模板覆盖当前任务的题库 / 学习参数 / 通知配置？\n账号不受影响。",
                parent=self):
            return
        task.profile = profile_mod.merge_into(task.profile, template,
                                              ("tiku", "learn", "notification"))
        self.store.save(task.name)
        if task.client and task.client.is_alive():
            task.client.push_profile(profile_mod.to_core_profile(task.profile))
            task.client.send("reload_tiku", {})
        self.pages["settings"].load(task)
        self.refresh_all()
        self.set_status("已从默认模板载入配置")

    # ================================================================ 事件泵
    def _pump(self):
        try:
            while True:
                name, ev, data = self.inbox.get_nowait()
                task = self.store.get(name)
                if task is None:
                    continue
                task.handle_event(ev, data)
                self._side_effect(task, ev, data)
        except queue.Empty:
            pass
        self._drain_ui_calls()
        self._ticks += 1
        if self._ticks % 3 == 0:
            try:
                self._refresh_dynamic()
            except tk.TclError:
                return
        self.after(120, self._pump)

    def _schedule_ui(self, func):
        """后台线程不能直接碰 Tk，把回调塞进队列由主线程执行。"""
        self._ui_calls.put(func)

    def _drain_ui_calls(self):
        while True:
            try:
                func = self._ui_calls.get_nowait()
            except queue.Empty:
                return
            try:
                func()
            except tk.TclError:
                return
            except Exception:
                import traceback as _tb
                _tb.print_exc()

    def _refresh_dynamic(self):
        task = self.current_task
        if task is None:
            return
        current = self.tabbar.current() or "overview"
        page = self.pages.get(current)
        if page is not None:
            page.update_task(task)
        self._refresh_header(task)
        self.tick_var.set(task.last_tick[:150])
        now = time.time()
        for name in list(self._snapshot_dirty):
            other = self.store.get(name)
            if other is None:
                self._snapshot_dirty.discard(name)
            elif now - self._last_snapshot.get(name, 0) >= 3:
                self._persist(other, force=True)

    def _side_effect(self, task, ev, data):
        if ev in ("ask", "input"):
            self._focus_task(task)
        if ev == "ask":
            questions = data.get("questions") or []

            def submit(answers, t=task, tok=data.get("token")):
                if t.client and t.client.is_alive():
                    t.client.answer(tok, answers or [])
                t.add_log("INFO", f"界面答题已提交 {len(answers or [])} 题")

            AnswerDialog(self, task.name, questions, submit).show()
        elif ev == "input":
            def submit(value, t=task):
                if t.client and t.client.is_alive():
                    t.client.submit_input(value)

            InputDialog(self, task.name, data.get("prompt") or "", list(task.logs), submit).show()
        elif ev == "finished":
            self.set_status(f"任务 {task.name} 已完成")
            self._persist(task, force=True)
            self.bell()
        elif ev == "state":
            phase = data.get("phase")
            if phase == "error":
                message = task.last_error or "运行出错，详见日志"
                if message != getattr(task, "_shown_error", None):
                    task._shown_error = message
                    messagebox.showerror("内核报错", message, parent=self)
            if phase in ("finished", "stopped", "error"):
                self._persist(task, force=True)
                self._refresh_header(task)
            elif phase == "ready":
                self._persist(task)
        elif ev == "chapters":
            self._persist(task)
        elif ev == "chapter":
            self._persist(task)
        elif ev == "exam_auto":
            open_ = task.exam_open or {}
            open_["statuses"] = data.get("statuses") or open_.get("statuses") or {}
            if data.get("index"):
                open_["index"] = data.get("index")
            if data.get("total"):
                open_["total"] = data.get("total")
            task.exam_open = open_
            page = self.pages["exam"]
            page.set_auto_status(
                f"自动答题 {data.get('index')}/{data.get('total')}"
                f"（{data.get('status')}：{(data.get('answer') or '—')[:24]}）")
            if self.current_task is task:
                page.update_task(task)
        elif ev == "exam_question":
            open_ = task.exam_open or {}
            question = data.get("question") or {}
            open_["question"] = question
            open_["index"] = question.get("index") or open_.get("index")
            open_["total"] = question.get("total") or open_.get("total")
            open_["statuses"] = data.get("statuses") or open_.get("statuses") or {}
            task.exam_open = open_
            task.exam_status = (f"第 {question.get('index')}/"
                                f"{question.get('total') or '?'} 题")
            if self.current_task is task:
                self.pages["exam"]._built_qid = None
                self.pages["exam"].update_task(task)
        elif ev == "exam_auto_done":
            open_ = task.exam_open or {}
            open_["auto_running"] = False
            task.exam_open = open_
            if data.get("error"):
                self.set_status(f"自动答题异常：{data['error']}")
                self.pages["exam"].set_auto_status("自动答题异常，详见日志")
            elif data.get("stopped"):
                self.set_status("自动答题已停止")
                self.pages["exam"].set_auto_status("已停止自动答题")
            elif data.get("submitted"):
                self.set_status("自动答题完成并已交卷")
                self.pages["exam"].set_auto_status("已完成并自动交卷")
                task.exam_open = {}
            else:
                self.set_status("自动答题完成，请检查后交卷")
                self.pages["exam"].set_auto_status("自动答题完成，等待交卷")
            self.pages["exam"].update_task(task)
        elif ev == "agent_exit":
            task.client = None
            task.busy = ""
            if task.phase in ("starting", "running", "paused", "ready"):
                task.phase = "error"
                task.last_error = task.last_error or "内核进程已退出"
            self._refresh_header(task)

    def _focus_task(self, task):
        if self.current_task is not None and self.current_task.name == task.name:
            return
        if task.name in self.nav_rows:
            self._set_current(task.name)

    # ================================================================ 退出
    def _on_close(self):
        for name in list(self.store.tasks):
            task = self.store.tasks[name]
            self._persist(task, force=True)
            if task.client:
                try:
                    task.client.close()
                except Exception:
                    pass
        try:
            if self.current_task:
                profile_mod.write_config_ini(self.current_task.name, self.current_task.profile)
        except Exception:
            pass
        self.destroy()


def main():
    paths.ensure_dirs()
    kit.enable_dpi_awareness()
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()

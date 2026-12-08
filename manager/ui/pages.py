# -*- coding: utf-8 -*-
"""主页面：概览 / 课程 / 考试 / 日志 / 设置（自绘控件，增量刷新）。"""

import os
import subprocess
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from .. import paths, profile as profile_mod
from ..task_store import PHASE_LABEL, POINT_STATUS_LABEL
from . import kit
from .kit import Bar, Btn, Check, Field, Pill, ScrollArea, Surface, Switch


class BasePage(tk.Frame):
    def __init__(self, app, master):
        super().__init__(master, bg=kit.BG)
        self.app = app

    def activate(self, task):
        self.update_task(task)

    def update_task(self, task):
        pass


# ================================================================== 概览
class OverviewPage(BasePage):
    def __init__(self, app, master):
        super().__init__(app, master)
        scale = getattr(app, "ui_scale", 1.0)
        self._cache = {}
        self._tail_len = 0

        cards = tk.Frame(self, bg=kit.BG)
        cards.pack(fill="x")
        self.card_values = {}
        specs = [("user", "账号"), ("courses", "课程"), ("points", "章节完成"),
                 ("percent", "总进度"), ("elapsed", "运行时长")]
        for index, (key, title) in enumerate(specs):
            card = Surface(cards, padding=(16, 10), height=int(82 * scale))
            card.grid(row=0, column=index, sticky="nsew", padx=(0, 10))
            cards.grid_columnconfigure(index, weight=1, uniform="card")
            tk.Label(card.body, text=title, bg=kit.SURFACE, fg=kit.TEXT_MUTED,
                     font=kit.FONT_SM, anchor="w").pack(anchor="w")
            value = tk.Label(card.body, text="—", bg=kit.SURFACE, fg=kit.TEXT,
                             font=(kit.FAMILY, 15, "bold"), anchor="w")
            value.pack(anchor="w", pady=(4, 0))
            self.card_values[key] = value

        progress_card = Surface(self, padding=(18, 12), height=int(74 * scale))
        progress_card.pack(fill="x", pady=(12, 0))
        row = tk.Frame(progress_card.body, bg=kit.SURFACE)
        row.pack(fill="x")
        tk.Label(row, text="总进度", bg=kit.SURFACE, fg=kit.TEXT,
                 font=kit.FONT_LG).pack(side="left")
        self.progress_label = tk.Label(row, text="—", bg=kit.SURFACE, fg=kit.TEXT_MUTED,
                                       font=kit.FONT)
        self.progress_label.pack(side="right")
        self.progress_bar = Bar(progress_card.body, height=10)
        self.progress_bar.pack(fill="x", pady=(10, 2))

        bottom = tk.Frame(self, bg=kit.BG)
        bottom.pack(fill="x", pady=(12, 0))
        bottom.grid_columnconfigure(0, weight=3)
        bottom.grid_columnconfigure(1, weight=2)

        current_card = Surface(bottom, padding=(18, 14), height=int(168 * scale))
        current_card.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        tk.Label(current_card.body, text="当前任务点", bg=kit.SURFACE, fg=kit.TEXT_MUTED,
                 font=kit.FONT_SM, anchor="w").pack(anchor="w")
        self.job_label = tk.Label(current_card.body, text="—", bg=kit.SURFACE, fg=kit.TEXT,
                                  font=kit.FONT_LG, anchor="w", justify="left",
                                  wraplength=520)
        self.job_label.pack(anchor="w", pady=(4, 8))
        self.video_bar = Bar(current_card.body, height=8)
        self.video_bar.pack(fill="x")
        self.video_label = tk.Label(current_card.body, text="等待开始", bg=kit.SURFACE,
                                    fg=kit.TEXT_MUTED, font=kit.FONT_SM, anchor="w")
        self.video_label.pack(anchor="w", pady=(6, 0))

        stat_card = Surface(bottom, padding=(18, 14), height=int(168 * scale))
        stat_card.grid(row=0, column=1, sticky="nsew")
        tk.Label(stat_card.body, text="本次统计", bg=kit.SURFACE, fg=kit.TEXT_MUTED,
                 font=kit.FONT_SM, anchor="w").pack(anchor="w")
        pills = tk.Frame(stat_card.body, bg=kit.SURFACE)
        pills.pack(anchor="w", pady=(8, 0))
        self.stat_pills = {}
        for key, title, tone in (("done", "成功", "success"), ("failed", "失败", "danger"),
                                 ("not_open", "未开放", "warn"), ("skipped", "跳过", "neutral")):
            pill = Pill(pills, f"{title} 0", tone)
            pill.pack(side="left", padx=(0, 6))
            self.stat_pills[key] = (pill, title)
        self.phase_label = tk.Label(stat_card.body, text="阶段：未连接", bg=kit.SURFACE,
                                    fg=kit.TEXT_MUTED, font=kit.FONT_SM, anchor="w",
                                    justify="left")
        self.phase_label.pack(anchor="w", pady=(10, 0))

        log_card = Surface(self, padding=(18, 12), stretch=True)
        log_card.pack(fill="both", expand=True, pady=(12, 0))
        tk.Label(log_card.body, text="最近输出", bg=kit.SURFACE, fg=kit.TEXT_MUTED,
                 font=kit.FONT_SM, anchor="w").pack(anchor="w")
        self.tail = tk.Text(log_card.body, height=6, bg=kit.SURFACE_ALT, fg=kit.TEXT,
                            font=kit.FONT_MONO, relief="flat", bd=0, wrap="none",
                            padx=8, pady=6)
        self.tail.pack(fill="both", expand=True, pady=(6, 0))
        self.tail.configure(state="disabled")

    def _set(self, key, widget, value):
        if self._cache.get(key) != value:
            self._cache[key] = value
            widget.configure(text=value)

    def update_task(self, task):
        if task is None:
            for key, wid in self.card_values.items():
                self._set(key, wid, "—")
            self.progress_label.configure(text="—")
            self.progress_bar.set(0)
            self.job_label.configure(text="未选择任务")
            self.video_bar.set(0)
            self.video_label.configure(text="")
            self.phase_label.configure(text="阶段：未连接")
            return

        overall = task.overall()
        username = str(task.profile["common"].get("username") or "").strip()
        account = task.user or (f"未登录 · {username}" if username else "未登录")
        self._set("user", self.card_values["user"], account)
        self._set("courses", self.card_values["courses"], str(overall["courses"]))
        self._set("points", self.card_values["points"],
                  f"{overall['points_done']}/{overall['points_total']}")
        self._set("percent", self.card_values["percent"], f"{overall['percent']}%")
        self._set("elapsed", self.card_values["elapsed"], task.elapsed())

        self.progress_bar.set(overall["percent"] / 100.0)
        self._set("progress", self.progress_label,
                  f"{overall['points_done']} / {overall['points_total']} 章节 · "
                  f"{overall['percent']}%")

        self._set("job", self.job_label, task.current_job or "—")
        video = task.video or {}
        total = video.get("total") or 0
        cur = video.get("cur") or 0
        if total:
            self.video_bar.set(min(1.0, cur / total))
            self._set("video", self.video_label, f"{video.get('label', '')} · {cur}/{total}s")
        else:
            self.video_bar.set(0)
            self._set("video", self.video_label, video.get("label") or "等待开始")

        stats = task.stats or {}
        for key, (pill, title) in self.stat_pills.items():
            pill.set(f"{title} {stats.get(key, 0)}")

        phase_text = f"阶段：{PHASE_LABEL.get(task.phase, task.phase)}"
        phase_text += f"　自动提交：{'开' if task.tiku_submit else '关'}"
        if task.busy:
            phase_text += f"　·　{task.busy}"
        self._set("phase", self.phase_label, phase_text)

        lines = list(task.logs)
        if len(lines) != self._tail_len:
            self._tail_len = len(lines)
            text = "\n".join(f"{level:>7} │ {msg}" for _ts, level, msg in lines[-8:])
            self.tail.configure(state="normal")
            self.tail.delete("1.0", "end")
            self.tail.insert("end", text)
            self.tail.see("end")
            self.tail.configure(state="disabled")


# ================================================================== 课程
class CoursePage(BasePage):
    def __init__(self, app, master):
        super().__init__(app, master)
        scale = getattr(app, "ui_scale", 1.0)
        self.rows = {}
        self.selected_cids = set()
        self.focus_cid = None
        self._structure = None
        self._chapter_sig = None
        self._rendered_status = {}
        self._syncing = False

        wrap = tk.Frame(self, bg=kit.BG)
        wrap.pack(fill="both", expand=True)
        wrap.grid_columnconfigure(0, weight=0, minsize=int(340 * scale))
        wrap.grid_columnconfigure(1, weight=1)
        wrap.grid_rowconfigure(0, weight=1)

        left = Surface(wrap, padding=(14, 12), stretch=True)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        head = tk.Frame(left.body, bg=kit.SURFACE)
        head.pack(fill="x")
        tk.Label(head, text="我的课程", bg=kit.SURFACE, fg=kit.TEXT,
                 font=kit.FONT_LG).pack(side="left")
        self.count_pill = Pill(head, "0 门", "primary")
        self.count_pill.pack(side="right")

        tools = tk.Frame(left.body, bg=kit.SURFACE)
        tools.pack(fill="x", pady=(8, 0))
        Btn(tools, "全选", kind="ghost", height=26, command=self.select_all,
            outer=kit.SURFACE).pack(side="left")
        Btn(tools, "清空", kind="ghost", height=26, command=self.clear_selection,
            outer=kit.SURFACE).pack(side="left", padx=6)
        self.selection_label = tk.Label(tools, text="已选 0 门", bg=kit.SURFACE,
                                        fg=kit.TEXT_FAINT, font=kit.FONT_SM)
        self.selection_label.pack(side="right")

        search_row = tk.Frame(left.body, bg=kit.SURFACE)
        search_row.pack(fill="x", pady=(8, 8))
        self.filter_var = tk.StringVar()
        self.filter_entry = Field(search_row, self.filter_var, width=24)
        self.filter_entry.pack(fill="x")
        self.filter_var.trace_add("write", lambda *_: self._rebuild_rows(self.app.current_task))

        self.course_area = ScrollArea(left.body, bg=kit.SURFACE)
        self.course_area.pack(fill="both", expand=True)

        right = Surface(wrap, padding=(16, 12), stretch=True)
        right.grid(row=0, column=1, sticky="nsew")
        bar = tk.Frame(right.body, bg=kit.SURFACE)
        bar.pack(fill="x")
        self.course_title = tk.Label(bar, text="课程", bg=kit.SURFACE, fg=kit.TEXT,
                                     font=kit.FONT_LG, anchor="w")
        self.course_title.pack(side="left")
        self.course_pill = Pill(bar, "未加载", "neutral")
        self.course_pill.pack(side="left", padx=10)

        Btn(bar, "增加学习次数", kind="ghost", command=self.app.action_start_count,
            outer=kit.SURFACE).pack(side="right")
        Btn(bar, "取全部章节", kind="ghost", command=self.app.action_fetch_all_chapters,
            outer=kit.SURFACE).pack(side="right", padx=(0, 8))
        Btn(bar, "取选中章节", kind="ghost", command=self.app.action_fetch_selected_chapters,
            outer=kit.SURFACE).pack(side="right", padx=(0, 8))
        self.start_btn = Btn(bar, "学习选中课程", kind="primary",
                             command=self.app.action_start_selected, outer=kit.SURFACE)
        self.start_btn.pack(side="right", padx=8)
        Btn(bar, "刷新课程", command=self.app.action_refresh_courses,
            outer=kit.SURFACE).pack(side="right")

        self.summary = tk.Label(right.body, text="", bg=kit.SURFACE, fg=kit.TEXT_MUTED,
                                font=kit.FONT_SM, anchor="w")
        self.summary.pack(anchor="w", pady=(8, 6))

        tree_wrap = tk.Frame(right.body, bg=kit.SURFACE)
        tree_wrap.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(tree_wrap, columns=("state", "progress"),
                                 show="tree headings", selectmode="browse")
        self.tree.heading("#0", text="章节", anchor="w")
        self.tree.heading("state", text="状态", anchor="w")
        self.tree.heading("progress", text="完成", anchor="center")
        self.tree.column("#0", width=330, minwidth=180, anchor="w", stretch=True)
        self.tree.column("state", width=140, anchor="w", stretch=False)
        self.tree.column("progress", width=60, anchor="center", stretch=False)
        scroll = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.tree.tag_configure("success", foreground=kit.SUCCESS)
        self.tree.tag_configure("running", foreground=kit.INFO)
        self.tree.tag_configure("failed", foreground=kit.DANGER)
        self.tree.tag_configure("not_open", foreground=kit.WARN)
        self.tree.tag_configure("pending", foreground=kit.TEXT)

    # ------------------------------------------------------------ 左侧课程行
    @staticmethod
    def _structure_of(task):
        return tuple((str(c.get("courseId")), str(c.get("title"))) for c in task.courses)

    def _rebuild_rows(self, task):
        if task is None:
            return
        for child in list(self.course_area.body.winfo_children()):
            child.destroy()
        self.rows.clear()
        needle = self.filter_var.get().strip().lower()
        shown = 0
        for course in task.courses:
            cid = str(course.get("courseId"))
            title = str(course.get("title") or cid)
            if needle and needle not in title.lower():
                continue
            if cid in self.rows:
                continue  # 同一 courseId 的多个班级只展示一行
            shown += 1
            row = tk.Frame(self.course_area.body, bg=kit.SURFACE, padx=10, pady=8,
                           cursor="hand2")
            row.pack(fill="x", pady=2)
            top = tk.Frame(row, bg=kit.SURFACE)
            top.pack(fill="x")
            var = tk.BooleanVar(value=cid in self.selected_cids)
            check = Check(top, var, outer=kit.SURFACE, size=16,
                          command=lambda c=cid: self._on_check(c))
            check.pack(side="left", padx=(0, 8))
            short_title = title if len(title) <= 20 else title[:20] + "…"
            name = tk.Label(top, text=short_title, bg=kit.SURFACE, fg=kit.TEXT,
                            font=kit.FONT, anchor="w", justify="left")
            name.pack(side="left", fill="x", expand=True)
            pct = tk.Label(top, text="0%", bg=kit.SURFACE, fg=kit.TEXT_MUTED,
                           font=kit.FONT_SM)
            pct.pack(side="right")
            sub = tk.Label(row, text="", bg=kit.SURFACE, fg=kit.TEXT_MUTED,
                           font=kit.FONT_SM, anchor="w")
            sub.pack(fill="x", pady=(2, 4))
            bar = Bar(row, height=6, width=250)
            bar.pack(fill="x")
            self.rows[cid] = {"frame": row, "name": name, "pct": pct, "sub": sub,
                              "bar": bar, "var": var}
            for widget in (row, top, name, sub, pct, bar):
                widget.bind("<Button-1>", lambda e, c=cid: self.select_course(c, e))
                widget.bind("<Control-Button-1>", lambda e, c=cid: self.select_course(c, e))
                widget.bind("<Shift-Button-1>", lambda e, c=cid: self.select_course(c, e))
                widget.bind("<Enter>", lambda _e, c=cid: self._hover(c, True))
                widget.bind("<Leave>", lambda _e, c=cid: self._hover(c, False))
        self.count_pill.set(f"{shown} 门")
        if self.focus_cid not in self.rows:
            self.focus_cid = next(iter(self.rows), None)
        if not self.selected_cids and self.focus_cid:
            self.selected_cids = {self.focus_cid}
        self._sync_checks()
        self._paint_rows(task)

    def _sync_checks(self):
        self._syncing = True
        try:
            for cid, row in self.rows.items():
                want = cid in self.selected_cids
                if row["var"].get() != want:
                    row["var"].set(want)
        finally:
            self._syncing = False

    def _hover(self, cid, inside):
        row = self.rows.get(cid)
        if not row or cid in self.selected_cids:
            return
        self._paint_row_bg(row, kit.SURFACE_ALT if inside else kit.SURFACE)

    @staticmethod
    def _paint_row_bg(row, color):
        for widget in (row["frame"], row["name"].master, row["name"], row["sub"],
                       row["pct"]):
            try:
                widget.configure(bg=color)
            except tk.TclError:
                pass

    def _paint_rows(self, task):
        for cid, row in self.rows.items():
            done, total, percent = task.course_stats(cid)
            row["pct"].configure(text=f"{percent}%")
            row["sub"].configure(text=task.course_status_text(cid))
            row["bar"].set(percent / 100.0,
                           kit.SUCCESS if total and done >= total else kit.PRIMARY)
            self._paint_row_bg(row, kit.PRIMARY_SOFT if cid in self.selected_cids
                               else kit.SURFACE)
            row["name"].configure(font=(kit.FAMILY, 9, "bold")
                                  if cid == self.focus_cid else kit.FONT)
        count = len(self.selected_cids)
        self.selection_label.configure(text=f"已选 {count} 门")
        if hasattr(self, "start_btn") and count:
            self.start_btn.set_text(f"学习选中 {count} 门")

    def _on_check(self, cid):
        if self._syncing:
            return
        row = self.rows.get(cid)
        if row is None:
            return
        if row["var"].get():
            self.selected_cids.add(cid)
        else:
            self.selected_cids.discard(cid)
        if not self.selected_cids:
            self.selected_cids = {cid}
            row["var"].set(True)
        self.focus_cid = cid
        self._chapter_sig = None
        task = self.app.current_task
        if task:
            self._paint_rows(task)
            self._render_chapters(task)
        self.app.maybe_fetch_chapters([cid])

    def select_course(self, cid, event=None):
        ctrl = bool(event and (event.state & 0x0004))
        shift = bool(event and (event.state & 0x0001))
        order = list(self.rows)
        if shift and self.focus_cid in order and cid in order:
            a = order.index(self.focus_cid)
            b = order.index(cid)
            self.selected_cids |= set(order[min(a, b):max(a, b) + 1])
        elif ctrl:
            if cid in self.selected_cids and len(self.selected_cids) > 1:
                self.selected_cids.discard(cid)
            else:
                self.selected_cids.add(cid)
        else:
            self.selected_cids = {cid}
        if not self.selected_cids:
            self.selected_cids = {cid}
        self.focus_cid = cid
        self._chapter_sig = None
        self._sync_checks()
        task = self.app.current_task
        if task:
            self._paint_rows(task)
            self._render_chapters(task)
        self.app.maybe_fetch_chapters([cid])

    def select_all(self):
        self.selected_cids = set(self.rows)
        self._sync_checks()
        task = self.app.current_task
        if task:
            self._paint_rows(task)

    def clear_selection(self):
        if self.focus_cid:
            self.selected_cids = {self.focus_cid}
        else:
            self.selected_cids = set()
        self._sync_checks()
        task = self.app.current_task
        if task:
            self._paint_rows(task)

    # ------------------------------------------------------------ 右侧章节
    def _render_chapters(self, task):
        course = next((c for c in task.courses
                       if str(c.get("courseId")) == str(self.focus_cid)), None)
        if course is None:
            self.course_title.configure(text="尚未同步课程")
            self.summary.configure(text="正在自动同步账号与章节 ... 也可以点右上角「刷新课程」")
            self.tree.delete(*self.tree.get_children(""))
            return
        cid = str(course.get("courseId"))
        title = str(course.get("title"))
        self.course_title.configure(text=title if len(title) <= 22 else title[:22] + "…")
        done, total, percent = task.course_stats(course["courseId"])
        self.course_pill.set(task.course_status_text(course["courseId"]),
                             "success" if total and done >= total else "info")
        extra = ""
        if len(self.selected_cids) > 1:
            extra += f"　·　已勾选 {len(self.selected_cids)} 门将一起学习"
        if task.snapshot_at:
            extra += "　·　上次同步 " + time.strftime("%m-%d %H:%M",
                                                       time.localtime(task.snapshot_at))
        self.summary.configure(
            text=f"{done}/{total} 章节已完成 · {percent}%　教师：{course.get('teacher') or '—'}{extra}")

        points = task.course_points(course["courseId"])
        sig = (cid, len(points))
        if sig != self._chapter_sig:
            self._chapter_sig = sig
            self._rendered_status = {}
            self.tree.delete(*self.tree.get_children(""))
            for point in points:
                pid = str(point.get("id"))
                self.tree.insert("", "end", iid=pid,
                                 text=str(point.get("title") or pid), values=("", ""))
        for point in points:
            pid = str(point.get("id"))
            if not self.tree.exists(pid):
                continue
            status = "success" if point.get("has_finished") else task.point_status(
                course["courseId"], point.get("id"))
            if self._rendered_status.get(pid) == status:
                continue
            self._rendered_status[pid] = status
            label = POINT_STATUS_LABEL.get(status, status)
            if point.get("need_unlock") and status != "success":
                label = "需解锁"
            tag = ("success" if status == "success" else
                   "failed" if status == "failed" else
                   "not_open" if status == "not_open" else
                   "running" if status == "running" else "pending")
            self.tree.item(pid, values=(label, "✔" if status == "success" else ""),
                           tags=(tag,))

    def update_task(self, task):
        if task is None:
            for child in list(self.course_area.body.winfo_children()):
                child.destroy()
            self.rows.clear()
            self.tree.delete(*self.tree.get_children(""))
            self.course_title.configure(text="课程")
            return
        structure = self._structure_of(task)
        if structure != self._structure:
            self._structure = structure
            self._rebuild_rows(task)
        else:
            self._paint_rows(task)
        self._render_chapters(task)

    def selected_course_ids(self):
        return [cid for cid in self.rows if cid in self.selected_cids]


# ================================================================== 考试
class ExamPage(BasePage):
    def __init__(self, app, master):
        super().__init__(app, master)
        scale = getattr(app, "ui_scale", 1.0)
        self._courses_sig = None
        self._exams_sig = None
        self._option_vars = {}
        self._built_qid = None

        top = Surface(self, padding=(16, 12), height=int(118 * scale))
        top.pack(fill="x")
        row = tk.Frame(top.body, bg=kit.SURFACE)
        row.pack(fill="x")
        tk.Label(row, text="课程", bg=kit.SURFACE, fg=kit.TEXT,
                 font=kit.FONT).pack(side="left")
        self.course_var = tk.StringVar()
        self.course_combo = ttk.Combobox(row, textvariable=self.course_var, width=32,
                                         state="readonly")
        self.course_combo.pack(side="left", padx=8)
        self.course_combo.bind("<<ComboboxSelected>>", lambda _e: self.app.action_exam_refresh())
        Btn(row, "刷新考试列表", kind="primary", command=self.app.action_exam_refresh,
            outer=kit.SURFACE).pack(side="left")
        self.exam_status_label = tk.Label(row, text="", bg=kit.SURFACE, fg=kit.TEXT_MUTED,
                                          font=kit.FONT_SM)
        self.exam_status_label.pack(side="right")
        tk.Label(top.body,
                 text="进入考试若需要滑块 / 人脸 / 诚信签名，会弹出「考试验证」窗口："
                      "在工具内置的验证页里手动完成后，captchavalidate、_signcode、enc 和登录 cookie 会自动抓取并继续。",
                 bg=kit.SURFACE, fg=kit.TEXT_FAINT, font=kit.FONT_SM, justify="left",
                 wraplength=820, anchor="w").pack(anchor="w", pady=(6, 0))

        list_card = Surface(self, padding=(16, 10), height=int(210 * scale))
        list_card.pack(fill="x", pady=(12, 0))
        head = tk.Frame(list_card.body, bg=kit.SURFACE)
        head.pack(fill="x")
        tk.Label(head, text="考试列表", bg=kit.SURFACE, fg=kit.TEXT,
                 font=kit.FONT_LG).pack(side="left")
        Btn(head, "手动处理 / 打开官方页面", kind="ghost",
            command=self.app.action_exam_open_manual, outer=kit.SURFACE).pack(side="right")
        Btn(head, "进入考试", kind="primary", command=self.app.action_exam_open,
            outer=kit.SURFACE).pack(side="right", padx=8)

        tree_wrap = tk.Frame(list_card.body, bg=kit.SURFACE)
        tree_wrap.pack(fill="both", expand=True, pady=(8, 0))
        self.exam_tree = ttk.Treeview(tree_wrap, columns=("status", "deadline", "score"),
                                      show="tree headings", height=5, selectmode="browse")
        self.exam_tree.heading("#0", text="考试", anchor="w")
        self.exam_tree.heading("status", text="状态", anchor="w")
        self.exam_tree.heading("deadline", text="截止时间", anchor="w")
        self.exam_tree.heading("score", text="分数", anchor="center")
        self.exam_tree.column("#0", width=380, minwidth=220, anchor="w", stretch=True)
        self.exam_tree.column("status", width=120, anchor="w", stretch=False)
        self.exam_tree.column("deadline", width=150, anchor="w", stretch=False)
        self.exam_tree.column("score", width=70, anchor="center", stretch=False)
        scroll = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.exam_tree.yview)
        self.exam_tree.configure(yscrollcommand=scroll.set)
        self.exam_tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        q_card = Surface(self, padding=(18, 14), stretch=True)
        q_card.pack(fill="both", expand=True, pady=(12, 0))
        q_body = q_card.body
        q_body.grid_columnconfigure(0, weight=1)
        q_body.grid_columnconfigure(1, weight=0, minsize=int(230 * scale))
        q_body.grid_rowconfigure(1, weight=1)
        qhead = tk.Frame(q_body, bg=kit.SURFACE)
        qhead.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.q_index = tk.Label(qhead, text="未进入考试", bg=kit.SURFACE, fg=kit.TEXT,
                                font=kit.FONT_LG)
        self.q_index.pack(side="left")
        self.q_meta = Pill(qhead, "—", "neutral")
        self.q_meta.pack(side="left", padx=10)
        self.q_remain = tk.Label(qhead, text="", bg=kit.SURFACE, fg=kit.TEXT_MUTED,
                                 font=kit.FONT_SM)
        self.q_remain.pack(side="right")

        body = ScrollArea(q_body, bg=kit.SURFACE)
        body.grid(row=1, column=0, sticky="nsew", pady=(10, 0))
        self.q_body = body.body
        self.q_stem = tk.Label(self.q_body, text="选择一场考试后点击「进入考试」。",
                               bg=kit.SURFACE, fg=kit.TEXT, font=kit.FONT,
                               justify="left", anchor="w", wraplength=820)
        self.q_stem.pack(anchor="w", fill="x")
        self.option_area = tk.Frame(self.q_body, bg=kit.SURFACE)
        self.option_area.pack(fill="x", pady=(10, 0))
        self.manual_area = tk.Frame(self.q_body, bg=kit.SURFACE)
        self.manual_area.pack(fill="x", pady=(10, 0))

        # 答题卡
        self.card_panel = tk.Frame(q_body, bg=kit.SURFACE, padx=10, pady=8,
                                   highlightthickness=1,
                                   highlightbackground=kit.BORDER)
        self.card_panel.grid(row=1, column=1, sticky="nsew", padx=(12, 0), pady=(10, 0))
        card_head = tk.Frame(self.card_panel, bg=kit.SURFACE)
        card_head.pack(fill="x")
        tk.Label(card_head, text="答题卡", bg=kit.SURFACE, fg=kit.TEXT,
                 font=kit.FONT_LG).pack(side="left")
        self.card_count = tk.Label(card_head, text="0/0", bg=kit.SURFACE,
                                   fg=kit.TEXT_MUTED, font=kit.FONT_SM)
        self.card_count.pack(side="right")
        self.card_hint = tk.Label(self.card_panel, text="进入考试后显示题号状态",
                                  bg=kit.SURFACE, fg=kit.TEXT_FAINT, font=kit.FONT_SM,
                                  anchor="w", justify="left", wraplength=210)
        self.card_hint.pack(anchor="w", pady=(2, 6))
        self.card_area = ScrollArea(self.card_panel, bg=kit.SURFACE)
        self.card_area.pack(fill="both", expand=True)
        self._card_sig = None

        footer = tk.Frame(q_body, bg=kit.SURFACE)
        footer.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        row1 = tk.Frame(footer, bg=kit.SURFACE)
        row1.pack(fill="x")
        Btn(row1, "上一题", command=self.app.action_exam_prev,
            outer=kit.SURFACE).pack(side="left")
        Btn(row1, "题库/大模型作答", command=self.app.action_exam_suggest,
            outer=kit.SURFACE).pack(side="left", padx=8)
        Btn(row1, "交卷", kind="danger", command=self.app.action_exam_submit,
            outer=kit.SURFACE).pack(side="right")
        Btn(row1, "保存并下一题", kind="primary", command=self.app.action_exam_save_next,
            outer=kit.SURFACE).pack(side="right", padx=8)

        row2 = tk.Frame(footer, bg=kit.SURFACE)
        row2.pack(fill="x", pady=(8, 0))
        self.auto_btn = Btn(row2, "自动答题", kind="soft",
                            command=self.app.action_exam_auto_start, outer=kit.SURFACE)
        self.auto_btn.pack(side="left")
        self.auto_stop_btn = Btn(row2, "停止自动", kind="ghost",
                                 command=self.app.action_exam_auto_stop, outer=kit.SURFACE)
        self.auto_stop_btn.pack(side="left", padx=8)
        tk.Label(row2, text="间隔", bg=kit.SURFACE, fg=kit.TEXT_MUTED,
                 font=kit.FONT_SM).pack(side="left", padx=(8, 2))
        self.auto_delay = tk.Spinbox(row2, from_=1, to=30, increment=1, width=4,
                                     font=kit.FONT_SM, relief="flat",
                                     highlightthickness=1,
                                     highlightbackground=kit.BORDER)
        self.auto_delay.delete(0, "end")
        self.auto_delay.insert(0, "3")
        self.auto_delay.pack(side="left")
        tk.Label(row2, text="秒/题", bg=kit.SURFACE, fg=kit.TEXT_MUTED,
                 font=kit.FONT_SM).pack(side="left", padx=(2, 10))
        self.auto_submit = tk.BooleanVar(value=False)
        Check(row2, self.auto_submit, text="答完自动交卷", outer=kit.SURFACE,
              size=16).pack(side="left")
        self.auto_label = tk.Label(row2, text="", bg=kit.SURFACE, fg=kit.TEXT_MUTED,
                                   font=kit.FONT_SM)
        self.auto_label.pack(side="left", padx=10)
        self.suggest_label = tk.Label(row2, text="", bg=kit.SURFACE, fg=kit.TEXT_FAINT,
                                      font=kit.FONT_SM)
        self.suggest_label.pack(side="right")

    # ------------------------------------------------------------ 列表
    def _sync_courses(self, task):
        sig = tuple((str(c.get("courseId")), str(c.get("title"))) for c in task.courses)
        if sig == self._courses_sig:
            return
        self._courses_sig = sig
        labels = [str(c.get("title")) for c in task.courses]
        self.course_combo.configure(values=labels)
        if labels and (not self.course_var.get() or self.course_var.get() not in labels):
            current_cid = (task.exam_open or {}).get("course_id")
            picked = 0
            for index, course in enumerate(task.courses):
                if str(course.get("courseId")) == str(current_cid):
                    picked = index
                    break
            self.course_var.set(labels[picked])
            self.course_combo.current(picked)

    def selected_exam(self, task):
        selection = self.exam_tree.selection()
        if not selection:
            return None
        course_id, exam_id = selection[0].split("|", 1)
        for exam in task.exams.get(course_id, []):
            if str(exam.get("exam_id")) == exam_id:
                return exam
        return None

    def _selected_course_id(self, task):
        label = self.course_var.get()
        for course in task.courses:
            if str(course.get("title")) == label:
                return str(course.get("courseId"))
        return None

    def _sync_exams(self, task):
        course_id = self._selected_course_id(task)
        exams = task.exams.get(str(course_id), []) if course_id else []
        sig = (course_id, tuple((e.get("exam_id"), e.get("status"), e.get("score"),
                                 e.get("deadline")) for e in exams))
        if sig == self._exams_sig:
            return
        self._exams_sig = sig
        self.exam_tree.delete(*self.exam_tree.get_children(""))
        for exam in exams:
            iid = f"{course_id}|{exam.get('exam_id')}"
            self.exam_tree.insert(
                "", "end", iid=iid, text=str(exam.get("name")),
                values=(exam.get("status") or "—", (exam.get("deadline") or "")[:16],
                        exam.get("score") if exam.get("score") is not None else "—"))
        if exams:
            self.exam_tree.selection_set(f"{course_id}|{exams[0].get('exam_id')}")

    # ------------------------------------------------------------ 题面
    def _build_question(self, question):
        qid = question.get("qid")
        if qid == self._built_qid:
            return
        self._built_qid = qid
        self._option_vars.clear()
        for child in list(self.option_area.winfo_children()):
            child.destroy()

        self.q_index.configure(text=f"第 {question.get('index')} / "
                                    f"{question.get('total') or '?'} 题")
        self.q_meta.set(question.get("type_name") or question.get("type") or "题目", "info")
        self.q_remain.configure(text=f"剩余 {question.get('remain') or '—'} 秒")
        self.q_stem.configure(text=question.get("stem") or "")
        self.suggest_label.configure(text="")

        options = question.get("options") or []
        multiple = "多选" in (question.get("type_name") or "")
        saved = str(question.get("saved_answer") or "")
        saved_letters = {ch.upper() for ch in saved if ch.isalpha()}
        if options:
            for option in options:
                row = tk.Frame(self.option_area, bg=kit.SURFACE)
                row.pack(fill="x", pady=2)
                value = str(option["value"])
                var = tk.BooleanVar(value=(value.upper() in saved_letters))
                self._option_vars[value] = var
                Check(row, var, text=f"{option['value']}. {option['text']}",
                      outer=kit.SURFACE, size=17).pack(anchor="w")
            if not multiple:
                for var in self._option_vars.values():
                    var.trace_add("write", self._enforce_single)
        else:
            row = tk.Frame(self.option_area, bg=kit.SURFACE)
            row.pack(fill="x", pady=(4, 0))
            tk.Label(row, text="答案", bg=kit.SURFACE, fg=kit.TEXT_MUTED,
                     font=kit.FONT_SM).pack(side="left")
            self._option_vars["__text__"] = tk.StringVar(value=saved)
            Field(row, self._option_vars["__text__"], width=60).pack(
                side="left", padx=8, fill="x", expand=True)
            if saved:
                tk.Label(row, text="（已保存）", bg=kit.SURFACE, fg=kit.TEXT_FAINT,
                         font=kit.FONT_SM).pack(side="left", padx=4)

        for child in list(self.manual_area.winfo_children()):
            child.destroy()
        hints = question.get("manual_hints") or []
        if hints:
            Pill(self.manual_area, "本页含诚信/签名相关字段：" + "、".join(hints[:3]),
                 "warn", outer=kit.SURFACE).pack(anchor="w")

    def _enforce_single(self, *_args):
        changed = [value for value, var in self._option_vars.items() if var.get()]
        if len(changed) <= 1:
            return
        keep = changed[-1]
        for value, var in self._option_vars.items():
            if value != keep and var.get():
                var.set(False)

    def _sync_question(self, task):
        question = (task.exam_open or {}).get("question")
        if not question:
            return
        if question.get("qid") != self._built_qid:
            self._build_question(question)

    def collected_answer(self):
        if "__text__" in self._option_vars:
            return self._option_vars["__text__"].get().strip()
        values = [value for value, var in self._option_vars.items() if var.get()]
        return "".join(sorted(values)) if values else ""

    def apply_suggestion(self, values):
        for value, var in self._option_vars.items():
            if value == "__text__":
                continue
            var.set(value in values)
        if "__text__" in self._option_vars and values:
            self._option_vars["__text__"].set(values[0])

    # ------------------------------------------------------------ 答题卡
    def _render_answer_card(self, task):
        open_ = task.exam_open or {}
        question = open_.get("question") or {}
        total = int(open_.get("total") or question.get("total") or 0)
        current = int(question.get("index") or open_.get("index") or 0)
        statuses = open_.get("statuses") or {}
        sig = (total, current, tuple(sorted((str(k), v) for k, v in statuses.items())))
        if sig == self._card_sig:
            return
        self._card_sig = sig
        for child in list(self.card_area.body.winfo_children()):
            child.destroy()
        if not total:
            self.card_count.configure(text="0/0")
            self.card_hint.configure(text="进入考试后显示题号状态")
            return
        answered = sum(1 for value in statuses.values() if value == "answered")
        skipped = sum(1 for value in statuses.values() if value == "skipped")
        self.card_count.configure(text=f"{answered}/{total}")
        self.card_hint.configure(
            text=f"已答 {answered}　未答 {max(0, total - answered - skipped)}"
                 f"　当前第 {current} 题，点题号可直接跳转")
        columns = 8
        for column in range(columns):
            self.card_area.body.grid_columnconfigure(column, weight=1)
        for number in range(1, total + 1):
            state = statuses.get(str(number)) or statuses.get(number)
            if number == current:
                bg, fg = "#dbeafe", "#1d4ed8"
            elif state == "answered":
                bg, fg = "#dcfce7", "#166534"
            elif state == "skipped":
                bg, fg = "#fef3c7", "#92400e"
            elif state == "failed":
                bg, fg = "#fee2e2", "#991b1b"
            else:
                bg, fg = "#f1f5f9", "#64748b"
            button = tk.Button(self.card_area.body, text=str(number), width=3,
                               font=kit.FONT_SM, bg=bg, fg=fg, relief="flat", bd=0,
                               activebackground=bg, activeforeground=fg,
                               cursor="hand2",
                               command=lambda n=number: self.app.action_exam_goto(n))
            button.grid(row=(number - 1) // columns, column=(number - 1) % columns,
                        padx=1, pady=1, sticky="ew")

    def set_auto_status(self, text):
        self.auto_label.configure(text=text)

    def update_task(self, task):
        if task is None:
            return
        self._sync_courses(task)
        self._sync_exams(task)
        self._sync_question(task)
        self._render_answer_card(task)
        if task.exam_status:
            self.exam_status_label.configure(text=task.exam_status)
        if not task.exam_open:
            self.q_index.configure(text="未进入考试")
            self.q_meta.set("—", "neutral")
            self.q_remain.configure(text="")


# ================================================================== 日志
class LogPage(BasePage):
    LEVELS = ["全部", "INFO", "WARNING", "ERROR", "DEBUG"]

    def __init__(self, app, master):
        super().__init__(app, master)
        self._task_name = None
        self._rendered = 0

        bar = tk.Frame(self, bg=kit.BG)
        bar.pack(fill="x", pady=(0, 8))
        self.level_var = tk.StringVar(value="全部")
        combo = ttk.Combobox(bar, textvariable=self.level_var, values=self.LEVELS,
                             width=10, state="readonly")
        combo.pack(side="left")
        combo.bind("<<ComboboxSelected>>", lambda _e: self.rerender())
        self.filter_var = tk.StringVar()
        Field(bar, self.filter_var, width=24).pack(side="left", padx=8)
        self.filter_var.trace_add("write", lambda *_: self.rerender())
        self.autoscroll = tk.BooleanVar(value=True)
        Check(bar, self.autoscroll, text="自动滚动", outer=kit.BG).pack(side="left", padx=6)
        Btn(bar, "清空视图", kind="ghost", command=self.clear, outer=kit.BG).pack(side="right")
        Btn(bar, "导出", command=self.export, outer=kit.BG).pack(side="right", padx=8)

        card = Surface(self, padding=(14, 12), stretch=True)
        card.pack(fill="both", expand=True)
        self.text = tk.Text(card.body, bg="#0b1120", fg="#e2e8f0", insertbackground="#e2e8f0",
                            font=kit.FONT_MONO, relief="flat", bd=0, wrap="word",
                            padx=10, pady=8)
        self.text.pack(fill="both", expand=True)
        for level, color in (("INFO", "#e2e8f0"), ("OUT", "#94a3b8"), ("DEBUG", "#64748b"),
                             ("TRACE", "#475569"), ("WARNING", "#fbbf24"),
                             ("ERR", "#f87171"), ("ERROR", "#f87171"),
                             ("CRITICAL", "#ef4444"), ("SUCCESS", "#4ade80")):
            self.text.tag_configure(level, foreground=color)

    def _match(self, level, msg):
        wanted = self.level_var.get()
        if wanted != "全部":
            if wanted == "ERROR" and level not in ("ERR", "ERROR", "CRITICAL"):
                return False
            if wanted == "WARNING" and level not in ("WARNING", "ERR", "ERROR"):
                return False
            if wanted not in ("ERROR", "WARNING") and level != wanted:
                return False
        needle = self.filter_var.get().strip()
        return not needle or needle.lower() in msg.lower()

    def update_task(self, task):
        if task is None:
            return
        if task.name != self._task_name:
            self._task_name = task.name
            self._rendered = 0
            self.rerender()
            return
        entries = list(task.logs)[self._rendered:]
        if not entries:
            return
        self._rendered = len(task.logs)
        for _ts, level, msg in entries:
            if self._match(level, msg):
                self.text.insert("end", f"{level:>7} │ {msg}\n", level)
        if int(self.text.index("end-1c").split(".")[0]) > 2500:
            self.text.delete("1.0", "800.0")
        if self.autoscroll.get():
            self.text.see("end")

    def rerender(self):
        task = self.app.store.get(self._task_name) if self._task_name else None
        self.text.delete("1.0", "end")
        if task is None:
            return
        for _ts, level, msg in list(task.logs)[-1500:]:
            if self._match(level, msg):
                self.text.insert("end", f"{level:>7} │ {msg}\n", level)
        self._rendered = len(task.logs)
        if self.autoscroll.get():
            self.text.see("end")

    def clear(self):
        self.text.delete("1.0", "end")

    def export(self):
        task = self.app.store.get(self._task_name) if self._task_name else None
        if task is None:
            return
        path = filedialog.asksaveasfilename(defaultextension=".log",
                                            initialfile=f"{task.name}.log",
                                            filetypes=[("日志", "*.log"), ("文本", "*.txt")])
        if not path:
            return
        with open(path, "w", encoding="utf-8") as handle:
            for ts, level, msg in task.logs:
                handle.write(f"{ts:.0f} [{level}] {msg}\n")
        self.app.set_status(f"日志已导出: {path}")


# ================================================================== 设置
class SettingsPage(BasePage):
    def __init__(self, app, master):
        super().__init__(app, master)
        self.vars = {}
        self.chain = []
        self._task_name = None
        self._cards = []

        bar = tk.Frame(self, bg=kit.BG)
        bar.pack(fill="x", pady=(0, 8))
        Btn(bar, "保存并应用", kind="primary", command=app.action_save_settings,
            outer=kit.BG).pack(side="left")
        Btn(bar, "仅校验", command=app.action_validate_settings,
            outer=kit.BG).pack(side="left", padx=8)
        Btn(bar, "测试模型", command=app.action_test_model,
            outer=kit.BG).pack(side="left")
        Btn(bar, "恢复默认", kind="ghost", command=self.reset_defaults,
            outer=kit.BG).pack(side="left", padx=8)
        Btn(bar, "打开任务目录", kind="ghost", command=self.open_dir,
            outer=kit.BG).pack(side="right")
        self.result_label = tk.Label(bar, text="", bg=kit.BG, fg=kit.TEXT_MUTED,
                                     font=kit.FONT_SM, justify="left")
        self.result_label.pack(side="right", padx=10)
        self.saved_label = tk.Label(self, text="", bg=kit.BG, fg=kit.SUCCESS,
                                    font=kit.FONT_SM, anchor="w", justify="left")
        self.saved_label.pack(fill="x", pady=(0, 6))

        batch = tk.Frame(self, bg=kit.BG)
        batch.pack(fill="x", pady=(0, 8))
        Btn(batch, "应用到全部任务", command=app.action_apply_all,
            outer=kit.BG).pack(side="left")
        Btn(batch, "设为默认模板", command=app.action_save_template,
            outer=kit.BG).pack(side="left", padx=8)
        Btn(batch, "从模板载入", kind="ghost", command=app.action_load_template,
            outer=kit.BG).pack(side="left")
        self.template_label = tk.Label(batch, text=profile_mod.template_summary(),
                                       bg=kit.BG, fg=kit.TEXT_FAINT, font=kit.FONT_SM)
        self.template_label.pack(side="right", padx=6)

        self.scroll = ScrollArea(self, bg=kit.BG)
        self.scroll.pack(fill="both", expand=True)
        self.load(None)

    # ------------------------------------------------------------ 构建
    def _section(self, title, subtitle=""):
        card = Surface(self.scroll.body, padding=(18, 12))
        card.pack(fill="x", pady=(0, 10), padx=1)
        self._cards.append(card)
        head = tk.Frame(card.body, bg=kit.SURFACE)
        head.pack(fill="x")
        tk.Label(head, text=title, bg=kit.SURFACE, fg=kit.TEXT,
                 font=kit.FONT_LG).pack(anchor="w")
        if subtitle:
            tk.Label(head, text=subtitle, bg=kit.SURFACE, fg=kit.TEXT_FAINT,
                     font=kit.FONT_SM, justify="left", anchor="w",
                     wraplength=880).pack(anchor="w", pady=(2, 0))
        return card.body

    def _field_row(self, parent, field):
        row = tk.Frame(parent, bg=kit.SURFACE)
        row.pack(fill="x", pady=6)
        row.grid_columnconfigure(0, minsize=250)
        row.grid_columnconfigure(1, weight=1)
        left = tk.Frame(row, bg=kit.SURFACE)
        left.grid(row=0, column=0, sticky="nw")
        tk.Label(left, text=field.label + (" *" if field.required else ""),
                 bg=kit.SURFACE, fg=kit.TEXT, font=kit.FONT, anchor="w",
                 justify="left", wraplength=236).pack(anchor="w")
        if field.hint:
            tk.Label(left, text=field.hint, bg=kit.SURFACE, fg=kit.TEXT_FAINT,
                     font=kit.FONT_SM, anchor="w", justify="left",
                     wraplength=236).pack(anchor="w")
        right = tk.Frame(row, bg=kit.SURFACE)
        right.grid(row=0, column=1, sticky="nw")
        return right

    def _pending_value(self, field):
        task = self.app.store.get(self._task_name) if self._task_name else None
        if task is None:
            return profile_mod.default_profile()[field.section].get(field.key, "")
        return task.profile[field.section].get(field.key, "")

    def _add_field(self, parent, field):
        key = (field.section, field.key)
        existing = self.vars.get(key)
        value = existing.get() if existing is not None else self._pending_value(field)
        right = self._field_row(parent, field)
        if field.kind == "bool":
            var = existing if isinstance(existing, tk.BooleanVar) else tk.BooleanVar(value=bool(value))
            Switch(right, var, outer=kit.SURFACE).pack(side="left")
            tk.Label(right, text="启用", bg=kit.SURFACE, fg=kit.TEXT_MUTED,
                     font=kit.FONT_SM).pack(side="left", padx=8)
        elif field.kind == "choice":
            var = existing if isinstance(existing, tk.StringVar) else tk.StringVar(value=str(value))
            ttk.Combobox(right, textvariable=var, values=field.choices, width=20,
                         state="readonly").pack(side="left")
        elif field.kind == "model_select":
            var = existing if isinstance(existing, tk.StringVar) else tk.StringVar(value=str(value))
            combo = ttk.Combobox(right, textvariable=var, values=field.choices,
                                 width=34, state="normal")
            combo.pack(side="left")
            tk.Label(right, text="可选/可自填", bg=kit.SURFACE, fg=kit.TEXT_FAINT,
                     font=kit.FONT_SM).pack(side="left", padx=8)
        elif field.kind == "secret":
            var = existing if isinstance(existing, tk.StringVar) else tk.StringVar(value=str(value))
            holder = tk.Frame(right, bg=kit.SURFACE)
            holder.pack(side="left", fill="x", expand=True)
            widget = Field(holder, var, width=46, show="•")
            widget.pack(fill="x")
            show = tk.BooleanVar(value=False)
            Check(right, show, text="显示", outer=kit.SURFACE,
                  command=lambda w=widget, v=show: w.get_entry().configure(
                      show="" if v.get() else "•")).pack(side="left", padx=8)
        else:
            var = existing if isinstance(existing, tk.StringVar) else tk.StringVar(value=str(value))
            Field(right, var, width=46).pack(side="left", fill="x", expand=True)
        self.vars[key] = var

    # ------------------------------------------------------------ 题库区
    def _tiku_section(self):
        body = self._section(
            "题库与答题",
            "公用项常驻；切到哪个题库类型，下面只显示它自己的专属配置。")
        self._tiku_card = self._cards[-1]

        for field in profile_mod.common_tiku_fields():
            if field.kind == "provider_chain":
                continue
            self._add_field(body, field)

        self._provider_chain_widget(body)

        switch = tk.Frame(body, bg=kit.SURFACE)
        switch.pack(fill="x", pady=(10, 0))
        tk.Label(switch, text="专属配置所属题库", bg=kit.SURFACE, fg=kit.TEXT,
                 font=kit.FONT).pack(side="left")
        self.provider_var = tk.StringVar()
        self.provider_combo = ttk.Combobox(switch, textvariable=self.provider_var,
                                           values=[label for _n, label, _r in profile_mod.PROVIDERS],
                                           width=20, state="readonly")
        self.provider_combo.pack(side="left", padx=8)
        self.provider_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_provider_selected())
        tk.Label(switch, text="切换即等于把该题库设为主题库", bg=kit.SURFACE,
                 fg=kit.TEXT_FAINT, font=kit.FONT_SM).pack(side="left", padx=6)

        self.provider_panel = tk.Frame(body, bg=kit.SURFACE)
        self.provider_panel.pack(fill="x", pady=(6, 0))

    def _provider_chain_widget(self, body):
        row = tk.Frame(body, bg=kit.SURFACE)
        row.pack(fill="x", pady=(8, 0))
        left = tk.Frame(row, bg=kit.SURFACE)
        left.pack(side="left", fill="y")
        tk.Label(left, text="可用题库", bg=kit.SURFACE, fg=kit.TEXT_MUTED,
                 font=kit.FONT_SM).pack(anchor="w")
        self.available = tk.Listbox(left, height=7, width=20, exportselection=False,
                                    relief="flat", bd=0, highlightthickness=1,
                                    highlightbackground=kit.BORDER, font=kit.FONT,
                                    bg=kit.SURFACE, fg=kit.TEXT,
                                    selectbackground=kit.PRIMARY_SOFT,
                                    selectforeground=kit.TEXT)
        for _name, label, _req in profile_mod.PROVIDERS:
            self.available.insert("end", label)
        self.available.pack()
        self.available.bind("<Double-Button-1>", lambda _e: self.chain_add())

        mid = tk.Frame(row, bg=kit.SURFACE)
        mid.pack(side="left", padx=12)
        Btn(mid, "添加 →", kind="ghost", height=28, command=self.chain_add,
            outer=kit.SURFACE).pack(pady=2)
        Btn(mid, "← 移除", kind="ghost", height=28, command=self.chain_remove,
            outer=kit.SURFACE).pack(pady=2)
        Btn(mid, "上移", kind="ghost", height=28, command=lambda: self.chain_move(-1),
            outer=kit.SURFACE).pack(pady=2)
        Btn(mid, "下移", kind="ghost", height=28, command=lambda: self.chain_move(1),
            outer=kit.SURFACE).pack(pady=2)

        right = tk.Frame(row, bg=kit.SURFACE)
        right.pack(side="left", fill="both", expand=True)
        tk.Label(right, text="回退顺序（第一行是主题库，点一行可切换下方专属配置）",
                 bg=kit.SURFACE, fg=kit.TEXT_MUTED, font=kit.FONT_SM).pack(anchor="w")
        self.chain_box = tk.Listbox(right, height=7, exportselection=False, relief="flat",
                                    bd=0, highlightthickness=1,
                                    highlightbackground=kit.BORDER, font=kit.FONT,
                                    bg=kit.SURFACE, fg=kit.TEXT,
                                    selectbackground=kit.PRIMARY_SOFT,
                                    selectforeground=kit.TEXT)
        self.chain_box.pack(fill="both", expand=True)
        self.chain_box.bind("<<ListboxSelect>>", lambda _e: self._on_chain_selected())

    def _label_to_key(self, label):
        for name, text, _req in profile_mod.PROVIDERS:
            if text == label:
                return name
        return None

    def _sync_provider_combo(self):
        if not hasattr(self, "provider_combo"):
            return
        if not self.provider_key:
            self.provider_key = "SiliconFlow"
        self.provider_var.set(profile_mod.PROVIDER_LABEL.get(self.provider_key,
                                                             self.provider_key))

    def _on_provider_selected(self):
        key = self._label_to_key(self.provider_var.get())
        if not key:
            return
        self.provider_key = key
        self.chain = [key] + [name for name in self.chain if name != key]
        self._refresh_chain()
        self._render_provider_panel()
        self.app.set_status(f"主题库已切换为 {profile_mod.PROVIDER_LABEL.get(key, key)}")

    def _on_chain_selected(self):
        selection = self.chain_box.curselection()
        if not selection:
            return
        index = selection[0]
        if index >= len(self.chain):
            return
        self.provider_key = self.chain[index]
        self._sync_provider_combo()
        self._render_provider_panel()

    def _render_provider_panel(self):
        if not hasattr(self, "provider_panel"):
            return
        for child in list(self.provider_panel.winfo_children()):
            child.destroy()
        key = self.provider_key or "SiliconFlow"
        head = tk.Frame(self.provider_panel, bg=kit.SURFACE)
        head.pack(fill="x", pady=(4, 2))
        Pill(head, profile_mod.PROVIDER_LABEL.get(key, key), "primary",
             outer=kit.SURFACE).pack(side="left")
        tk.Label(head, text=profile_mod.PROVIDER_HINTS.get(key, ""), bg=kit.SURFACE,
                 fg=kit.TEXT_FAINT, font=kit.FONT_SM, justify="left", anchor="w",
                 wraplength=640).pack(side="left", padx=8)
        fields = profile_mod.provider_fields(key)
        if not fields:
            tk.Label(self.provider_panel, text="该题库没有额外配置项。", bg=kit.SURFACE,
                     fg=kit.TEXT_MUTED, font=kit.FONT_SM).pack(anchor="w", pady=6)
        for field in fields:
            self._add_field(self.provider_panel, field)
        card = getattr(self, "_tiku_card", None)
        if card is not None:
            self.provider_panel.update_idletasks()
            card.fit_content(extra=4)
            self.scroll._on_body()

    def _notify_section(self):
        body = self._section("外部通知")
        field = next(f for f in profile_mod.FIELDS
                     if f.section == "notification" and f.key == "provider")
        right = self._field_row(body, field)
        var = tk.StringVar(value=str(self._pending_value(field) or "ServerChan"))
        ttk.Combobox(right, textvariable=var, values=profile_mod.NOTIFY_PROVIDERS,
                     width=20, state="readonly").pack(side="left")
        self.vars[("notification", "provider")] = var

    # ------------------------------------------------------------ 数据
    def load(self, task):
        self.vars.clear()
        self._cards = []
        for child in list(self.scroll.body.winfo_children()):
            child.destroy()
        self._task_name = task.name if task else None

        account = self._section("账号与学习", "账号只保存在本机任务目录；支持 cookies 登录。")
        for field in profile_mod.SECTION_FIELDS["common"]:
            self._add_field(account, field)

        if task:
            self.chain = profile_mod.provider_chain(task.profile)
        else:
            template = profile_mod.load_template()
            self.chain = profile_mod.provider_chain(template) if template else ["SiliconFlow"]
        self.provider_key = self.chain[0] if self.chain else "SiliconFlow"

        self._tiku_section()
        self._notify_section()

        self._refresh_chain()
        self._sync_provider_combo()
        self._render_provider_panel()
        self.result_label.configure(text="")
        self.saved_label.configure(text="")
        self.scroll.body.update_idletasks()
        for card in self._cards:
            card.fit_content(extra=4)
        self.scroll._on_body()

    def _refresh_chain(self):
        self.chain_box.delete(0, "end")
        for name in self.chain:
            self.chain_box.insert("end", profile_mod.PROVIDER_LABEL.get(name, name))

    def _after_chain_change(self):
        if not self.chain:
            self.chain = [self.provider_key or "SiliconFlow"]
        if self.provider_key not in self.chain:
            self.provider_key = self.chain[0]
        self._refresh_chain()
        self._sync_provider_combo()
        self._render_provider_panel()

    def chain_add(self):
        selection = self.available.curselection()
        if not selection:
            return
        name = profile_mod.PROVIDERS[selection[0]][0]
        if name not in self.chain:
            self.chain.append(name)
        if len(self.chain) == 1 or self.provider_key is None:
            self.provider_key = name
        self._after_chain_change()
        self.app.set_status(f"已加入题库：{profile_mod.PROVIDER_LABEL.get(name, name)}")

    def chain_remove(self):
        selection = self.chain_box.curselection()
        if selection:
            self.chain.pop(selection[0])
            self._after_chain_change()

    def chain_move(self, delta):
        selection = self.chain_box.curselection()
        if not selection:
            return
        index = selection[0]
        target = index + delta
        if 0 <= target < len(self.chain):
            self.chain[index], self.chain[target] = self.chain[target], self.chain[index]
            self._after_chain_change()
            self.chain_box.selection_set(target)

    def collect(self, task):
        prof = profile_mod.normalize(task.profile)
        for (section, key), var in self.vars.items():
            value = var.get()
            prof[section][key] = value if isinstance(value, bool) else str(value).strip()
        prof["tiku"]["provider"] = ",".join(self.chain)
        return prof

    def update_task(self, task):
        if task is not None and task.name != self._task_name:
            self.load(task)

    def show_result(self, problems):
        if not problems:
            self.result_label.configure(text="✓ 校验通过", fg=kit.SUCCESS)
            return
        lines = [("✗ " if level == "error" else "! ") + message for level, message in problems]
        color = kit.DANGER if any(level == "error" for level, _ in problems) else kit.WARN
        self.result_label.configure(text="　".join(lines), fg=color)

    def show_saved(self, text=""):
        if text:
            import time as _time
            self.saved_label.configure(
                text=f"✓ {text}（{_time.strftime('%H:%M:%S')}）", fg=kit.SUCCESS)
        else:
            self.saved_label.configure(text="")

    def show_save_error(self, text):
        self.saved_label.configure(text=f"✗ {text}", fg=kit.DANGER)

    def reset_defaults(self):
        task = self.app.store.get(self._task_name) if self._task_name else None
        if task is None:
            return
        if not messagebox.askyesno("恢复默认", "将丢弃当前表单内容，恢复默认设置？", parent=self):
            return
        task.profile = profile_mod.default_profile()
        self.load(task)
        self.app.set_status("已恢复默认设置（尚未保存）")

    def open_dir(self):
        if not self._task_name:
            return
        folder = paths.task_dir(self._task_name)
        os.makedirs(folder, exist_ok=True)
        try:
            os.startfile(folder)  # noqa: S606
        except Exception:
            subprocess.Popen(["explorer", folder])

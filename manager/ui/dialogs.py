# -*- coding: utf-8 -*-
"""弹窗：界面答题、内核输入桥、考试手动环节、使用说明（自绘控件版）。"""

import os
import tkinter as tk
import webbrowser
from tkinter import messagebox

from .. import paths
from . import kit
from .exam_browser import ExamVerifyController
from .kit import Bar, Btn, Check, Field, Pill, ScrollArea, Surface


class _Dialog(tk.Toplevel):
    def __init__(self, master, title, width=760, height=560):
        super().__init__(master)
        self.title(title)
        self.configure(bg=kit.BG)
        self.geometry(f"{width}x{height}")
        self.minsize(560, 380)
        self.transient(master)
        self.resizable(True, True)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _center(self):
        self.update_idletasks()
        master = self.master
        try:
            x = master.winfo_rootx() + (master.winfo_width() - self.winfo_width()) // 2
            y = master.winfo_rooty() + (master.winfo_height() - self.winfo_height()) // 3
            self.geometry(f"+{max(0, x)}+{max(0, y)}")
        except tk.TclError:
            pass

    def _on_close(self):
        self.destroy()

    def show(self):
        self._center()
        self.grab_set()
        self.focus_force()
        return self


class AnswerDialog(_Dialog):
    """章节检测题目：选项点选 + 文本输入，交给内核的「界面答题」provider。"""

    def __init__(self, master, task_name, questions, on_submit):
        super().__init__(master, f"界面答题 · {task_name} · 共 {len(questions)} 题", 800, 640)
        self.on_submit = on_submit
        self.questions = questions or []
        self.option_vars = []
        self.text_vars = []

        head = tk.Frame(self, bg=kit.BG)
        head.pack(fill="x", padx=20, pady=(16, 6))
        tk.Label(head, text="内核正在等你的答案", bg=kit.BG, fg=kit.TEXT,
                 font=kit.FONT_XL).pack(anchor="w")
        tk.Label(head, text="选择题点选选项（多选可多选）；判断题点 对/错 或直接输入；"
                            "填空题填文本；留空表示交给随机答案。",
                 bg=kit.BG, fg=kit.TEXT_MUTED, font=kit.FONT_SM).pack(anchor="w", pady=(2, 0))

        area = ScrollArea(self, bg=kit.BG)
        area.pack(fill="both", expand=True, padx=16, pady=6)
        for index, question in enumerate(self.questions):
            self._build_question(area.body, index, question)

        footer = tk.Frame(self, bg=kit.BG)
        footer.pack(fill="x", padx=20, pady=(6, 16))
        Btn(footer, "全部留空（跳过）", kind="ghost", command=self._submit_blank,
            outer=kit.BG).pack(side="left")
        Btn(footer, "提交答案", kind="primary", command=self._submit, outer=kit.BG).pack(side="right")
        tk.Label(footer, text="Ctrl+Enter 提交", bg=kit.BG, fg=kit.TEXT_FAINT,
                 font=kit.FONT_SM).pack(side="right", padx=10)
        self.bind("<Control-Return>", lambda _e: self._submit())

    def _build_question(self, master, index, question):
        card = Surface(master, padding=(16, 12))
        card.pack(fill="x", pady=(0, 10), padx=1)
        title = (f"{index + 1}. [{question.get('type_name') or question.get('type', '')}] "
                 f"{question.get('title', '')}")
        tk.Label(card.body, text=title, bg=kit.SURFACE, fg=kit.TEXT, font=kit.FONT,
                 justify="left", anchor="w", wraplength=700).pack(anchor="w")

        options = question.get("options") or []
        values = tk.BooleanVar(value=False)
        vars_list = []
        if options:
            for option in options:
                letter = str(option).strip()[:1].upper()
                var = tk.BooleanVar(value=False)
                vars_list.append((letter, var))
                Check(card.body, var, text=str(option), outer=kit.SURFACE,
                      size=17).pack(anchor="w", pady=1)
        self.option_vars.append(vars_list)

        row = tk.Frame(card.body, bg=kit.SURFACE)
        row.pack(fill="x", pady=(6, 0))
        tk.Label(row, text="答案", bg=kit.SURFACE, fg=kit.TEXT_MUTED,
                 font=kit.FONT_SM).pack(side="left")
        text_var = tk.StringVar()
        self.text_vars.append(text_var)
        Field(row, text_var, width=48).pack(side="left", padx=8, fill="x", expand=True)
        del values

    def _answers(self, blank=False):
        if blank:
            return ["" for _ in self.questions]
        answers = []
        for index, question in enumerate(self.questions):
            text = self.text_vars[index].get().strip()
            if text:
                answers.append(text)
                continue
            letters = "".join(letter for letter, var in self.option_vars[index] if var.get())
            answers.append(letters)
        return answers

    def _submit(self):
        answers = self._answers()
        try:
            self.on_submit(answers)
        finally:
            self.grab_release()
            self.destroy()

    def _submit_blank(self):
        try:
            self.on_submit(self._answers(blank=True))
        finally:
            self.grab_release()
            self.destroy()

    def _on_close(self):
        self._submit_blank()


class InputDialog(_Dialog):
    """内核 input() 桥接。"""

    def __init__(self, master, task_name, prompt, log_tail, on_submit):
        super().__init__(master, f"内核等待输入 · {task_name}", 720, 480)
        self.on_submit = on_submit

        head = tk.Frame(self, bg=kit.BG)
        head.pack(fill="x", padx=20, pady=(16, 4))
        tk.Label(head, text="内核正在等你输入", bg=kit.BG, fg=kit.TEXT,
                 font=kit.FONT_XL).pack(anchor="w")
        tk.Label(head, text=prompt or "（无提示）", bg=kit.BG, fg=kit.TEXT_MUTED,
                 font=kit.FONT_SM, justify="left", wraplength=660,
                 anchor="w").pack(anchor="w", pady=(4, 0))

        card = Surface(self, padding=(14, 10))
        card.pack(fill="both", expand=True, padx=16, pady=8)
        tail = tk.Text(card.body, height=9, bg="#0b1120", fg="#e2e8f0", relief="flat",
                       bd=0, font=kit.FONT_MONO, wrap="word", padx=10, pady=8)
        tail.pack(fill="both", expand=True)
        for _ts, level, msg in (log_tail or [])[-60:]:
            tail.insert("end", f"[{level}] {msg}\n")
        tail.see("end")
        tail.configure(state="disabled")

        row = tk.Frame(self, bg=kit.BG)
        row.pack(fill="x", padx=20)
        tk.Label(row, text="输入", bg=kit.BG, fg=kit.TEXT_MUTED, font=kit.FONT_SM).pack(side="left")
        self.var = tk.StringVar()
        field = Field(row, self.var, width=60)
        field.pack(side="left", padx=8, fill="x", expand=True)
        field.get_entry().bind("<Return>", lambda _e: self._submit())
        field.get_entry().focus_set()

        footer = tk.Frame(self, bg=kit.BG)
        footer.pack(fill="x", padx=20, pady=(10, 16))
        Btn(footer, "留空继续", kind="ghost", command=self._submit_blank, outer=kit.BG).pack(side="left")
        Btn(footer, "提交", kind="primary", command=self._submit, outer=kit.BG).pack(side="right")

    def _submit(self):
        try:
            self.on_submit(self.var.get())
        finally:
            self.grab_release()
            self.destroy()

    def _submit_blank(self):
        try:
            self.on_submit("")
        finally:
            self.grab_release()
            self.destroy()

    def _on_close(self):
        self._submit_blank()


class ManualDialog(_Dialog):
    """验证码 / 诚信签名等需要用户手动完成的环节。"""

    def __init__(self, master, title, message, fields, on_submit, open_url=None,
                 url_label="打开官方页面"):
        super().__init__(master, title, 700, 420)
        self.on_submit = on_submit
        self.vars = {}

        head = tk.Frame(self, bg=kit.BG)
        head.pack(fill="x", padx=20, pady=(16, 4))
        tk.Label(head, text=title, bg=kit.BG, fg=kit.TEXT, font=kit.FONT_XL).pack(anchor="w")
        tk.Label(head, text=message, bg=kit.BG, fg=kit.TEXT_MUTED, font=kit.FONT_SM,
                 justify="left", wraplength=640, anchor="w").pack(anchor="w", pady=(6, 0))

        card = Surface(self, padding=(18, 14))
        card.pack(fill="both", expand=True, padx=16, pady=8)
        for key, label, hint in fields:
            row = tk.Frame(card.body, bg=kit.SURFACE)
            row.pack(fill="x", pady=6)
            left = tk.Frame(row, bg=kit.SURFACE, width=190)
            left.pack(side="left", fill="y")
            left.pack_propagate(False)
            tk.Label(left, text=label, bg=kit.SURFACE, fg=kit.TEXT, font=kit.FONT,
                     anchor="w").pack(anchor="w")
            if hint:
                tk.Label(left, text=hint, bg=kit.SURFACE, fg=kit.TEXT_FAINT,
                         font=kit.FONT_SM, anchor="w", justify="left",
                         wraplength=180).pack(anchor="w")
            var = tk.StringVar()
            self.vars[key] = var
            Field(row, var, width=52).pack(side="left", fill="x", expand=True)

        footer = tk.Frame(self, bg=kit.BG)
        footer.pack(fill="x", padx=20, pady=(4, 16))
        if open_url:
            Btn(footer, url_label, kind="ghost",
                command=lambda: webbrowser.open(open_url), outer=kit.BG).pack(side="left")
        Btn(footer, "取消", kind="ghost", command=self.destroy, outer=kit.BG).pack(side="right")
        Btn(footer, "继续", kind="primary", command=self._submit, outer=kit.BG).pack(side="right", padx=8)

    def _submit(self):
        values = {key: var.get().strip() for key, var in self.vars.items()}
        try:
            self.on_submit(values)
        finally:
            self.grab_release()
            self.destroy()


class ApplyDialog(_Dialog):
    """把当前任务的配置批量应用到全部任务。"""

    OPTIONS = [
        ("tiku", "题库与答题配置", "题库链、Key、模型、覆盖率、判断题词表等", True),
        ("learn", "学习参数", "倍速、并发、重试、重做、学习次数", True),
        ("notification", "外部通知", "推送服务与 URL", True),
        ("account", "账号与密码", "会覆盖所有任务的登录账号，谨慎勾选", False),
    ]

    def __init__(self, master, task_names, on_submit):
        super().__init__(master, "应用到全部任务", 640, 460)
        self.on_submit = on_submit
        self.vars = {}

        head = tk.Frame(self, bg=kit.BG)
        head.pack(fill="x", padx=20, pady=(16, 4))
        tk.Label(head, text="应用到全部任务", bg=kit.BG, fg=kit.TEXT,
                 font=kit.FONT_XL).pack(anchor="w")
        tk.Label(head, text=f"将当前表单内容写入 {len(task_names)} 个任务："
                            + "、".join(task_names[:6]) + ("…" if len(task_names) > 6 else ""),
                 bg=kit.BG, fg=kit.TEXT_MUTED, font=kit.FONT_SM, justify="left",
                 wraplength=560, anchor="w").pack(anchor="w", pady=(4, 0))

        card = Surface(self, padding=(18, 14))
        card.pack(fill="both", expand=True, padx=16, pady=8)
        for key, title, hint, default in self.OPTIONS:
            var = tk.BooleanVar(value=default)
            self.vars[key] = var
            row = tk.Frame(card.body, bg=kit.SURFACE)
            row.pack(fill="x", pady=6)
            Check(row, var, text=title, outer=kit.SURFACE, size=17).pack(side="left")
            tk.Label(row, text=hint, bg=kit.SURFACE, fg=kit.TEXT_FAINT,
                     font=kit.FONT_SM).pack(side="left", padx=10)

        footer = tk.Frame(self, bg=kit.BG)
        footer.pack(fill="x", padx=20, pady=(4, 16))
        Btn(footer, "取消", kind="ghost", command=self.destroy, outer=kit.BG).pack(side="right")
        Btn(footer, "开始应用", kind="primary", command=self._submit,
            outer=kit.BG).pack(side="right", padx=8)

    def _submit(self):
        parts = [key for key, var in self.vars.items() if var.get()]
        if not parts:
            messagebox.showwarning("没有选择", "至少勾选一项要应用的内容。", parent=self)
            return
        try:
            self.on_submit(parts)
        finally:
            self.grab_release()
            self.destroy()


class ExamVerifyDialog(_Dialog):
    """验证窗口：内置浏览器里手动完成滑块/签名；登录模式还负责把 cookie 交回内核。"""

    def __init__(self, master, title, heading, description, page_url, on_submit,
                 mode="exam", login=None):
        super().__init__(master, title, 760, 420)
        self.page_url = page_url
        self.on_submit = on_submit
        self.mode = mode
        self.login = login
        self.controller = None
        self._poll_id = None
        self._captured = {"enc": "", "cookies": []}

        head = tk.Frame(self, bg=kit.BG)
        head.pack(fill="x", padx=20, pady=(16, 4))
        tk.Label(head, text=heading, bg=kit.BG, fg=kit.TEXT,
                 font=kit.FONT_XL, anchor="w", justify="left",
                 wraplength=700).pack(anchor="w")
        tk.Label(head, text=description, bg=kit.BG, fg=kit.TEXT_MUTED,
                 font=kit.FONT_SM, justify="left", wraplength=700,
                 anchor="w").pack(anchor="w", pady=(4, 0))

        card = Surface(self, padding=(18, 14))
        card.pack(fill="both", expand=True, padx=16, pady=8)
        self.status = tk.Label(card.body, text="尚未开始验证", bg=kit.SURFACE,
                               fg=kit.TEXT_MUTED, font=kit.FONT_SM, anchor="w",
                               justify="left", wraplength=660)
        self.status.pack(anchor="w")

        self.vars = {}
        if mode == "exam":
            for key, label, hint in (
                    ("validate", "captchavalidate", "浏览器完成滑块后自动填入"),
                    ("signcode", "诚信签名 _signcode", "有签名要求时自动填入，没有可留空")):
                row = tk.Frame(card.body, bg=kit.SURFACE)
                row.pack(fill="x", pady=6)
                left = tk.Frame(row, bg=kit.SURFACE, width=200)
                left.pack(side="left", fill="y")
                left.pack_propagate(False)
                tk.Label(left, text=label, bg=kit.SURFACE, fg=kit.TEXT,
                         font=kit.FONT, anchor="w").pack(anchor="w")
                tk.Label(left, text=hint, bg=kit.SURFACE, fg=kit.TEXT_FAINT,
                         font=kit.FONT_SM, anchor="w", justify="left",
                         wraplength=190).pack(anchor="w")
                var = tk.StringVar()
                self.vars[key] = var
                Field(row, var, width=52).pack(side="left", fill="x", expand=True)

        self.browser_hint = tk.Label(card.body, text="", bg=kit.SURFACE,
                                     fg=kit.TEXT_FAINT, font=kit.FONT_SM,
                                     anchor="w", justify="left", wraplength=660)
        self.browser_hint.pack(anchor="w", pady=(6, 0))

        footer = tk.Frame(self, bg=kit.BG)
        footer.pack(fill="x", padx=20, pady=(4, 16))
        self.browser_btn = Btn(footer, "打开验证窗口", kind="primary",
                               command=self.open_browser, outer=kit.BG)
        self.browser_btn.pack(side="left")
        Btn(footer, "在系统浏览器打开", kind="ghost",
            command=lambda: webbrowser.open(self.page_url), outer=kit.BG).pack(side="left", padx=8)
        Btn(footer, "取消", kind="ghost", command=self._cancel, outer=kit.BG).pack(side="right")
        if mode == "exam":
            Btn(footer, "继续", kind="primary", command=self._submit,
                outer=kit.BG).pack(side="right", padx=8)
        self.protocol("WM_DELETE_WINDOW", self._cancel)

    # ------------------------------------------------------------------ 浏览器
    def _browser_rect(self):
        root = self.winfo_toplevel()
        try:
            app = root.master.winfo_toplevel() if root.master else root
            x = app.winfo_rootx() + int(320 * kit.dpi_scale(app))
            y = app.winfo_rooty() + int(110 * kit.dpi_scale(app))
            width = max(720, app.winfo_width() - int(360 * kit.dpi_scale(app)))
            height = max(520, app.winfo_height() - int(190 * kit.dpi_scale(app)))
        except tk.TclError:
            x, y, width, height = 200, 120, 900, 700
        return (width, height, x, y)

    def open_browser(self):
        if self.controller is not None:
            return
        self.browser_btn.set_enabled(False)
        self._set_status("正在启动验证窗口 ...")
        profile_dir = os.path.join(paths.BASE_DIR, "browser_profile")
        self.controller = ExamVerifyController(
            self.page_url, profile_dir, self._browser_rect(),
            on_result=self._on_browser_result,
            on_status=lambda msg: self._set_status(msg),
            on_error=self._on_browser_error,
            mode=self.mode,
            login=self.login,
        )
        self.controller.start()
        self._poll()
        self.lift()
        try:
            self.attributes("-topmost", True)
        except tk.TclError:
            pass

    def _poll(self):
        if self.controller is None:
            return
        self.controller.poll()
        self._poll_id = self.after(300, self._poll)

    def _stop_poll(self):
        if self._poll_id:
            try:
                self.after_cancel(self._poll_id)
            except tk.TclError:
                pass
            self._poll_id = None

    def _on_browser_result(self, result):
        self._stop_poll()
        validate = (result or {}).get("validate") or ""
        signcode = (result or {}).get("signcode") or ""
        enc = (result or {}).get("enc") or ""
        cookies = (result or {}).get("cookies") or []
        if self.vars:
            if validate:
                self.vars["validate"].set(validate)
            if signcode:
                self.vars["signcode"].set(signcode)
        self._captured = {"enc": enc, "cookies": cookies, "validate": validate,
                          "signcode": signcode}
        self.browser_hint.configure(
            text=f"已抓取：validate {'✓' if validate else '—'}，"
                 f"signcode {'✓' if signcode else '—'}，"
                 f"enc {'✓' if enc else '—'}，cookie {len(cookies)} 条")
        if self.mode == "login":
            if cookies:
                self._set_status("已拿到登录 cookie，正在继续 ...")
                self.after(200, self._submit)
            else:
                self.browser_btn.set_enabled(True)
                self.controller = None
                self._set_status("没拿到 cookie，请重试登录")
            return
        self._set_status("已拿到验证字段，正在继续进入考试 ...")
        if validate or enc:
            self.after(300, self._submit)
        else:
            self.browser_btn.set_enabled(True)
            self.controller = None
            self._set_status("没有抓到字段：请重试，或手动填写后点「继续」")

    def _on_browser_error(self, message):
        self._stop_poll()
        self.browser_btn.set_enabled(True)
        self.controller = None
        self._set_status(f"验证窗口失败：{message}")

    def _set_status(self, text):
        self.status.configure(text=text)

    # ------------------------------------------------------------------ 提交
    def _submit(self):
        values = {
            "validate": self.vars["validate"].get().strip() if self.vars else "",
            "signcode": self.vars["signcode"].get().strip() if self.vars else "",
            "enc": self._captured.get("enc", ""),
            "cookies": self._captured.get("cookies", []),
        }
        if self.mode == "login" and not values["cookies"]:
            messagebox.showwarning("还没登录", "验证窗口里还没有完成登录。", parent=self)
            return
        if self.mode == "exam" and not values["validate"] and not values["enc"]:
            messagebox.showwarning("还没验证", "validate / enc 都为空，先完成滑块或手动粘贴。",
                                   parent=self)
            return
        self._shutdown()
        try:
            self.on_submit(values)
        finally:
            self.grab_release()
            self.destroy()

    def _cancel(self):
        self._shutdown()
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()

    def _shutdown(self):
        self._stop_poll()
        if self.controller is not None:
            self.controller.cancel()
            self.controller = None



HELP_TEXT = """工作流
1. 左侧「新建任务」→「设置」填账号/题库，点「保存并应用」。
   如果还没建任务，直接点「保存并应用」会先弹窗让你输入任务名称，自动建好任务再保存。
2. 点选任务时会自动在后台登录并同步课程名；章节按需读取：点课程 / 勾选课程时自动取，
   也可以点「取选中章节」「取全部章节」。
3. 「课程」页勾选要学的课程（每行左侧 ✓，可点「全选」）→「学习选中 N 门」一次学多门。
4. 「考试」页选课程 →「刷新考试列表」→ 选中考试 → 「进入考试」。
   右侧「答题卡」按颜色显示已答 / 跳过 / 失败 / 当前题，点题号可直接跳转；
   底部有「上一题」「保存并下一题」「自动答题」（可设间隔秒数、答完自动交卷，运行中可停止）。
5. 需要滑块 / 签名时会弹出「考试验证」窗口：点「打开验证窗口」，在工具内置的验证页里
   登录并手动完成验证，工具会自动抓取 captchavalidate、_signcode、enc 和登录 cookie 并继续。
   验证页由本机 Chrome/Edge 承载，登录状态会记在 browser_profile 里，下次不用重复登录。

进度与快照
* 每次同步后会把账号名、课程、章节、完成状态写到任务目录的 snapshot.json，
  下次打开即使还没联网，也能看到「哪些课刷完了、哪些没刷」。
* 账号卡显示真实姓名（登录后）；未同步时显示「未登录 · 手机号」。

多选
* 左侧任务列表：点=只选一个，Ctrl+点=加选/取消，Shift+点=区间选择；顶部显示「已选 N 个任务」。
  开始 / 暂停 / 继续 / 停止 / 删除 都对选中的任务批量生效。
  批量启动时当前任务用课程页勾选的课程，其它任务按全部课程启动。
* 课程列表：每门课左侧有 ✓；点行=只选这门，Ctrl+点=加选，Shift+点=区间；
  「学习选中 N 门」一次性下发。

其它
* 任务目录：roaming/<任务名>/（task.json、config.ini、cookies.txt、chaoxing.log）。
* 设置页「题库与答题」：上面是公用项（提交、覆盖率、间隔、判断题词表等）常驻；
  下面的专属项随「专属配置所属题库」切换，切到哪个题库就只显示它自己的 Key/模型/Endpoint。
* 设置页第二行：「应用到全部任务」把题库/学习参数/通知（可选账号）批量写入所有任务；
  「设为默认模板」保存到 template.json；新建任务时优先套用模板并清空账号。
* 快捷键：F5 刷新课程，Ctrl+S 保存设置。
* 高级选项（重做次数、覆盖率、题库链顺序等）都在「设置」页。
"""


def show_help(master):
    dialog = _Dialog(master, "使用说明", 740, 620)
    card = Surface(dialog, padding=(18, 14))
    card.pack(fill="both", expand=True, padx=16, pady=16)
    text = tk.Text(card.body, bg=kit.SURFACE, fg=kit.TEXT, font=kit.FONT, relief="flat",
                   bd=0, wrap="word", padx=4, pady=4)
    text.pack(fill="both", expand=True)
    text.insert("1.0", HELP_TEXT)
    text.configure(state="disabled")
    Btn(dialog, "知道了", kind="primary", command=dialog.destroy,
        outer=kit.BG).pack(pady=(0, 16))
    return dialog.show()

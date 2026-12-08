# -*- coding: utf-8 -*-
"""自检脚本：不联网，验证档案层、内核协议、界面渲染、考试解析。

    python 自检.py
"""

import json
import os
import shutil
import sys
import tempfile
import time
import tkinter as tk

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

from manager import paths, profile as profile_mod           # noqa: E402
from manager.agent_client import AgentClient                 # noqa: E402
from manager.task_store import Task, TaskStore               # noqa: E402

OK = "✓"
FAIL = "✗"
problems = []


def check(name, condition, detail=""):
    if condition:
        print(f"{OK} {name}")
    else:
        print(f"{FAIL} {name} {detail}")
        problems.append(name)


def test_profile():
    print("\n[1] 档案与校验")
    prof = profile_mod.default_profile()
    check("默认档案三节齐全", set(prof) >= {"common", "tiku", "notification"})
    bad = profile_mod.normalize({"common": {"username": "", "password": "", "speed": "7"}})
    errs = [m for level, m in profile_mod.validate(bad) if level == "error"]
    check("空账号被拦截", any("账号" in m for m in errs), str(errs))
    check("非法倍速被拦截", any("倍速" in m for m in errs), str(errs))
    good = profile_mod.normalize({
        "common": {"username": "13800000000", "password": "x", "speed": "2", "jobs": "1"},
        "tiku": {"provider": "UI", "submit": False, "cover_rate": "0.3", "delay": "0.0"},
        "notification": {"provider": "ServerChan", "url": ""},
    })
    errs = [m for level, m in profile_mod.validate(good) if level == "error"]
    check("UI 题库链无需 Key", not errs, str(errs))
    check("转内核类型正确",
          profile_mod.to_core_profile(good)["tiku"]["submit"] == "false")

    task = "_selftest_task"
    shutil.rmtree(paths.task_dir(task), ignore_errors=True)
    profile_mod.save_profile(task, good)
    check("task.json 落盘", os.path.exists(paths.profile_path(task)))
    check("config.ini 同步生成", os.path.exists(paths.config_ini_path(task)))
    back, migrated = profile_mod.migrate_from_ini(task)
    check("config.ini 可回读", migrated and back["common"]["username"] == "13800000000")
    shutil.rmtree(paths.task_dir(task), ignore_errors=True)


def test_store():
    print("\n[2] 任务仓库")
    store = TaskStore()
    name = "_selftest_store"
    shutil.rmtree(paths.task_dir(name), ignore_errors=True)
    store.create(name)
    check("创建任务", os.path.isdir(paths.task_dir(name)))
    store.duplicate(name, name + "_copy")
    check("复制任务", store.get(name + "_copy") is not None)
    store.delete(name + "_copy")
    store.delete(name)
    check("删除任务", not os.path.exists(paths.task_dir(name)))


def test_agent():
    print("\n[3] 内核协议")
    name = "_selftest_agent"
    shutil.rmtree(paths.task_dir(name), ignore_errors=True)
    os.makedirs(paths.task_dir(name), exist_ok=True)
    prof = profile_mod.default_profile()
    prof["common"]["username"] = "13800000000"
    prof["common"]["password"] = "x"
    profile_mod.save_profile(name, prof)

    events = []
    client = AgentClient(name, on_event=lambda e: events.append(e))
    started = client.start(40)
    check("内核进程启动", started)
    if not started:
        client.close()
        shutil.rmtree(paths.task_dir(name), ignore_errors=True)
        return

    box = {}

    def cb(key):
        def inner(ok, data, error):
            box[key] = (ok, data, error)
        return inner

    client.send("ping", {}, cb("ping"))
    deadline = time.time() + 10
    while time.time() < deadline and "ping" not in box:
        time.sleep(0.05)
    check("ping 有回执", box.get("ping", (False,))[0])

    client.send("chapters", {}, cb("chapters"))
    client.send("exams", {}, cb("exams"))
    time.sleep(1.2)
    check("未登录时命令返回错误",
          box.get("chapters", (True,))[0] is False and box.get("exams", (True,))[0] is False,
          str(box.get("chapters")) + str(box.get("exams")))
    check("事件流含 ready", any(e.get("ev") == "ready" for e in events))

    client.close()
    time.sleep(0.3)
    shutil.rmtree(paths.task_dir(name), ignore_errors=True)


def _fake_task():
    task = Task(name="_ui", profile=profile_mod.default_profile())
    task.courses = [{"courseId": "1", "clazzId": "2", "cpi": "3", "title": "测试课程",
                     "teacher": "某老师"}]
    task.chapters = {"1": [{"id": "10", "title": "第一章 绪论", "has_finished": False},
                           {"id": "11", "title": "第二章 方法", "has_finished": True}]}
    task.status[task.point_key("1", "10")] = "running"
    task.stats = {"done": 1, "failed": 0, "skipped": 0, "total": 2, "not_open": 0}
    task.user = "测试用户"
    task.video = {"label": "1.1 视频", "cur": 30, "total": 120}
    task.current_job = "1.1 视频"
    task.logs.append((time.time(), "INFO", "测试日志一行"))
    task.exams = {"1": [{"exam_id": "99", "name": "期中考试", "status": "待做",
                         "deadline": "2027-01-08 23:59", "relation_id": "5",
                         "course_id": "1"}]}
    return task


def test_ui():
    print("\n[4] 界面渲染")
    from manager.ui import kit
    from manager.ui.pages import CoursePage, ExamPage, LogPage, OverviewPage, SettingsPage

    root = tk.Tk()
    root.withdraw()
    kit.style_ttk(root)
    task = _fake_task()

    class DummyApp:
        current_task = task
        store = None

        def action_refresh_courses(self):
            pass

        def action_start_selected(self):
            pass

        def action_start_all(self):
            pass

        def action_start_count(self):
            pass

        def action_save_settings(self):
            pass

        def action_validate_settings(self):
            pass

        def action_fetch_selected_chapters(self):
            pass

        def action_fetch_all_chapters(self):
            pass

        def maybe_fetch_chapters(self, _ids):
            pass

        def action_test_model(self):
            pass

        def action_apply_all(self):
            pass

        def action_save_template(self):
            pass

        def action_load_template(self):
            pass

        def action_exam_refresh(self):
            pass

        def action_exam_open(self):
            pass

        def action_exam_open_manual(self):
            pass

        def action_exam_save_next(self):
            pass

        def action_exam_prev(self):
            pass

        def action_exam_goto(self, _index):
            pass

        def action_exam_auto_start(self):
            pass

        def action_exam_auto_stop(self):
            pass

        def action_exam_suggest(self):
            pass

        def action_exam_submit(self):
            pass

        def set_status(self, _text):
            pass

    app = DummyApp()
    app.store = TaskStore()
    holder = tk.Frame(root)
    holder.pack(fill="both", expand=True)
    overview = OverviewPage(app, holder)
    courses = CoursePage(app, holder)
    exam = ExamPage(app, holder)
    logs = LogPage(app, holder)
    settings = SettingsPage(app, holder)
    for page in (overview, courses, exam, logs, settings):
        page.update_task(task) if page is not overview else page.update_task(task)
    root.update()

    check("概览渲染", overview.card_values["points"].cget("text") == "1/2",
          overview.card_values["points"].cget("text"))
    check("课程行渲染", len(courses.rows) == 1, str(list(courses.rows)))
    courses.select_course("1")
    root.update()
    check("章节列表渲染", len(courses.tree.get_children("")) == 2)
    check("章节状态着色",
          courses.tree.item("10", "tags") == ("running",),
          str(courses.tree.item("10", "tags")))
    check("考试列表渲染", len(exam.exam_tree.get_children("")) == 1)
    check("设置项渲染", len(settings.vars) > 10, str(len(settings.vars)))
    check("设置回填", settings.collect(task)["tiku"]["provider"] == "SiliconFlow",
          settings.collect(task)["tiku"]["provider"])

    check("默认展示硅基流动专属项", ("tiku", "siliconflow_key") in settings.vars)
    check("默认不展示 DeepSeek 专属项", ("tiku", "deepseek_key") not in settings.vars)
    settings.provider_var.set("DeepSeek 官方")
    settings._on_provider_selected()
    root.update()
    check("切到 DeepSeek 后显示其专属项", ("tiku", "deepseek_key") in settings.vars)
    root.update()
    expected_rows = 1 + len(profile_mod.provider_fields("DeepSeek"))
    actual_rows = len(settings.provider_panel.winfo_children())
    check("专属面板只显示 DeepSeek 项", actual_rows == expected_rows,
          f"{actual_rows} vs {expected_rows}")
    check("主题库同步到链首", settings.collect(task)["tiku"]["provider"].split(",")[0] == "DeepSeek",
          settings.collect(task)["tiku"]["provider"])
    settings.vars[("tiku", "deepseek_model")].set("deepseek-reasoner")
    settings.provider_var.set("硅基流动")
    settings._on_provider_selected()
    root.update()
    check("切回后仍保留 DeepSeek 已填值",
          settings.collect(task)["tiku"]["deepseek_model"] == "deepseek-reasoner",
          settings.collect(task)["tiku"]["deepseek_model"])
    check("公用项常驻", all(("tiku", key) in settings.vars
                          for key in ("submit", "cover_rate", "delay", "true_list")))

    var = tk.BooleanVar(value=False)
    box = kit.Check(courses, var)
    box._toggle()
    check("复选框点击变 ✓", var.get() is True)
    check("复选框绘制勾选标记", any(box.itemcget(i, "fill") == "#ffffff"
                              for i in box.find_all()), "no check stroke")
    root.destroy()


def test_duplicate_courses():
    print("\n[5] 重复课程回归")
    from manager.ui import kit
    from manager.ui.pages import CoursePage

    root = tk.Tk()
    root.withdraw()
    kit.style_ttk(root)
    task = Task(name="_dup", profile=profile_mod.default_profile())
    dup = {"courseId": "1", "clazzId": "2", "cpi": "3", "title": "重复课程"}
    other = {"courseId": "9", "clazzId": "8", "cpi": "7", "title": "另一门课"}
    check("课程去重", len(task.set_courses([dup, dict(dup), other])) == 2)
    task.courses = [dup, dict(dup), other]
    task.chapters = {"1": [{"id": "10", "title": "第一章", "has_finished": False}],
                     "9": [{"id": "20", "title": "第二章", "has_finished": True}]}

    class DummyApp:
        current_task = task

        def action_refresh_courses(self):
            pass

        def action_start_selected(self):
            pass

        def action_start_all(self):
            pass

        def action_start_count(self):
            pass

        def action_fetch_selected_chapters(self):
            pass

        def action_fetch_all_chapters(self):
            pass

        def maybe_fetch_chapters(self, _ids):
            pass

        def set_status(self, _text):
            pass

    page = CoursePage(DummyApp(), root)
    page.pack(fill="both", expand=True)
    crashed = None
    rows = filtered = 0
    try:
        page.update_task(task)
        page.update_task(task)
        root.update()
        rows = len(page.rows)
        page.filter_var.set("另一门")
        page._rebuild_rows(task)
        filtered = len(page.rows)
        page.filter_var.set("")
        page._rebuild_rows(task)
    except Exception as exc:  # noqa: BLE001
        crashed = exc
    check("重复课程不崩溃", crashed is None, repr(crashed))
    check("未过滤 2 行（同 courseId 合并）", rows == 2, str(rows))
    check("过滤生效", filtered == 1, str(filtered))
    root.destroy()


def test_exam_parse():
    print("\n[6] 考试题面解析")
    if paths.CORE_DIR not in sys.path:
        sys.path.insert(0, paths.CORE_DIR)
    from exam import ExamClient

    html = """
    <html><body>
      <h3 class="mark_name">1. 以下属于面向对象特征的是</h3>
      <form id="submitTest">
        <input name="questionId" value="q1"/>
        <input name="typeq1" value="0"/>
        <input name="typeNameq1" value="单选题"/>
        <input name="answerq1" value=""/>
        <input name="answersq1" value=""/>
        <input name="remainTime" value="600"/>
        <input name="encLastUpdateTime" value="111"/>
        <input name="enc" value="enc-abc"/>
        <input name="classId" value="2"/>
        <input name="courseId" value="1"/>
        <input name="testPaperId" value="99"/>
      </form>
      <span data="A" qid="q1"></span><div class="answer_p">封装</div>
      <span data="B" qid="q1"></span><div class="answer_p">编译</div>
      <div>题量: 5</div>
    </body></html>
    """
    client = ExamClient(chaoxing=None)
    page = client.parse_page(html, "http://example/x")
    check("解析出题号", page and page["qid"] == "q1", str(page and page.get("qid")))
    check("解析出题型", page and page["type_name"] == "单选题")
    check("解析出选项", page and [o["value"] for o in page["options"]] == ["A", "B"],
          str(page and page["options"]))
    check("解析出题量与链路",
          page["total"] == 5 and page["enc"] == "enc-abc" and page["remainTime"] == "600")

    empty = client.parse_page("<html>考试已提交</html>", "http://example/y")
    check("无表单返回 None", empty is None)


def test_dialogs():
    print("\n[7] 弹窗构建")
    from manager.ui import kit
    from manager.ui.dialogs import AnswerDialog, InputDialog, ManualDialog

    root = tk.Tk()
    root.withdraw()
    kit.style_ttk(root)

    got = {}
    dialog = AnswerDialog(root, "任务", [
        {"title": "以下属于面向对象特征的是", "type_name": "多选题",
         "options": ["A. 封装", "B. 继承", "C. 编译"]},
        {"title": "Python 是解释型语言", "type_name": "判断题", "options": []},
    ], lambda answers: got.update(answers=answers))
    dialog.update()
    dialog.option_vars[0][0][1].set(True)
    dialog.option_vars[0][1][1].set(True)
    dialog.text_vars[1].set("对")
    dialog._submit()
    check("答题弹窗提交", got.get("answers") == ["AB", "对"], str(got.get("answers")))

    dialog = InputDialog(root, "任务", "请输入", [(time.time(), "INFO", "上一行")],
                         lambda value: got.update(input=value))
    dialog.update()
    dialog.var.set("hello")
    dialog._submit()
    check("输入弹窗提交", got.get("input") == "hello", str(got.get("input")))

    dialog = ManualDialog(root, "需要滑块验证", "请在浏览器完成",
                          [("validate", "captchavalidate", "复制请求里的值")],
                          lambda values: got.update(manual=values),
                          open_url="https://example.com")
    dialog.update()
    dialog.vars["validate"].set("validate_x_y")
    dialog._submit()
    check("手动环节弹窗", got.get("manual") == {"validate": "validate_x_y"},
          str(got.get("manual")))
    root.destroy()


def test_deepseek():
    print("\n[8] DeepSeek 与模型选择")
    import tempfile
    from manager import profile as pm

    deepseek_field = next((f for f in pm.FIELDS
                           if f.section == "tiku" and f.key == "deepseek_model"), None)
    check("DeepSeek 模型字段存在", deepseek_field is not None)
    check("模型可选 flash / v4-pro",
          deepseek_field is not None and {"deepseek-flash", "deepseek-v4-pro"}
          <= set(deepseek_field.choices),
          str(deepseek_field.choices if deepseek_field else None))
    check("模型字段可自填", deepseek_field is not None and deepseek_field.kind == "model_select")
    defaults = pm.default_profile()["tiku"]
    check("默认模型 deepseek-flash", defaults["deepseek_model"] == "deepseek-flash",
          defaults["deepseek_model"])
    check("默认端点 api.deepseek.com",
          defaults["deepseek_endpoint"] == "https://api.deepseek.com/chat/completions",
          defaults["deepseek_endpoint"])
    check("默认思考强度 high", defaults["deepseek_reasoning_effort"] == "high")
    effort_fields = pm.provider_fields("DeepSeek")
    check("思考强度可选 high/medium/low",
          any(f.key == "deepseek_reasoning_effort" and set(f.choices) == {"high", "medium", "low"}
              for f in effort_fields))

    prof = pm.default_profile()
    prof["common"]["username"] = "13800000000"
    prof["common"]["password"] = "x"
    prof["tiku"]["provider"] = "DeepSeek"
    prof["tiku"]["deepseek_key"] = ""
    errs = [m for level, m in pm.validate(prof) if level == "error"]
    check("缺少 DeepSeek Key 被拦截", any("DeepSeek" in m for m in errs), str(errs))
    prof["tiku"]["deepseek_key"] = "sk-test"
    errs = [m for level, m in pm.validate(prof) if level == "error"]
    check("填 Key 后校验通过", not errs, str(errs))

    if paths.CORE_DIR not in sys.path:
        sys.path.insert(0, paths.CORE_DIR)
    previous = os.getcwd()
    workdir = tempfile.mkdtemp()
    os.chdir(paths.CORE_DIR)
    try:
        from api.answer import PROVIDER_REGISTRY, Tiku
        check("内核注册表含 DeepSeek", "DeepSeek" in PROVIDER_REGISTRY)

        conf = dict(pm.TIKU_DEFAULTS)
        conf.update({"provider": "DeepSeek", "deepseek_key": "sk-test",
                     "deepseek_model": "deepseek-flash", "deepseek_thinking": "true",
                     "deepseek_reasoning_effort": "medium"})
        deepseek = Tiku.get_tiku_from_config(conf, config_path=os.path.join(
            workdir, "config.ini"))
        deepseek.init_tiku()
        payload = deepseek._build_payload(
            {"title": "测试", "type": "single", "options": "A. 对\nB. 错"})
        check("思考参数写入请求",
              payload.get("thinking") == {"type": "enabled"}
              and payload.get("reasoning_effort") == "medium", str(payload))
        check("请求模型为 deepseek-flash", payload.get("model") == "deepseek-flash")

        conf_reasoner = dict(conf)
        conf_reasoner["deepseek_model"] = "deepseek-reasoner"
        reasoner = Tiku.get_tiku_from_config(conf_reasoner, config_path=os.path.join(
            workdir, "config.ini"))
        reasoner.init_tiku()
        payload_r = reasoner._build_payload(
            {"title": "测试", "type": "single", "options": "A. 对\nB. 错"})
        check("reasoner 不重复传 thinking", "thinking" not in payload_r, str(payload_r))

        from api.answer import DeepSeek
        check("base_url 自动补全",
              DeepSeek.endpoint_candidates("https://api.deepseek.com")[0]
              == "https://api.deepseek.com/chat/completions",
              str(DeepSeek.endpoint_candidates("https://api.deepseek.com")))
        check("/v1 自动补全",
              DeepSeek.endpoint_candidates("https://api.deepseek.com/v1")[0]
              == "https://api.deepseek.com/v1/chat/completions")
        check("完整地址原样保留",
              DeepSeek.endpoint_candidates("https://api.deepseek.com/chat/completions/")[0]
              == "https://api.deepseek.com/chat/completions")
        check("Anthropic base 回退 OpenAI 兼容",
              DeepSeek.endpoint_candidates("https://api.deepseek.com/anthropic")[0]
              == "https://api.deepseek.com/chat/completions")
        check("404 时保留备用候选",
              len(DeepSeek.endpoint_candidates("https://api.deepseek.com")) >= 2)

        os.chdir(workdir)

        class FakeTiku(Tiku):
            def __init__(self):
                super().__init__(os.path.join(workdir, "missing.ini"))
                self.name = "测试题库"
                self.DISABLE = False
                self.skip_answer_validation = True

            def _query(self, q_info):
                return "A"

        fake = FakeTiku()
        answer = fake.query({"id": "1", "title": "缓存未命中的测试题",
                             "type": "single", "options": "A. 对\nB. 错"})
        check("query 缓存未命中仍返回答案（回归）", answer == "A", repr(answer))
    finally:
        os.chdir(previous)
        shutil.rmtree(workdir, ignore_errors=True)


def test_template():
    print("\n[9] 模板与批量应用")
    from manager import profile as pm
    from manager.task_store import TaskStore

    src = pm.default_profile()
    src["tiku"]["provider"] = "DeepSeek"
    src["tiku"]["deepseek_key"] = "sk-template"
    src["common"]["username"] = "template@x"
    src["common"]["speed"] = "2"

    dst = pm.default_profile()
    dst["common"]["username"] = "13800000000"
    dst["common"]["password"] = "pwd"
    dst["common"]["speed"] = "1"
    dst["tiku"]["provider"] = "SiliconFlow"

    merged = pm.merge_into(dst, src, ("tiku", "learn"))
    check("题库被模板覆盖", merged["tiku"]["provider"] == "DeepSeek")
    check("学习参数被覆盖", merged["common"]["speed"] == "2")
    check("账号保持原样", merged["common"]["username"] == "13800000000")

    cleared = pm.clear_account(merged)
    check("新建任务清空账号",
          cleared["common"]["username"] == "" and cleared["common"]["password"] == "")

    had_template = os.path.exists(pm.template_path())
    backup = None
    if had_template:
        with open(pm.template_path(), "r", encoding="utf-8") as handle:
            backup = handle.read()
    try:
        path = pm.save_template(src)
        check("模板落盘", os.path.exists(path))
        loaded = pm.load_template()
        check("模板可回读", loaded is not None and loaded["tiku"]["provider"] == "DeepSeek")
        check("模板摘要含时间", "默认模板" in pm.template_summary())
    finally:
        if backup is not None:
            with open(pm.template_path(), "w", encoding="utf-8") as handle:
                handle.write(backup)
        elif os.path.exists(pm.template_path()):
            os.remove(pm.template_path())

    store = TaskStore()
    names = ["_tpl_a", "_tpl_b"]
    for name in names:
        shutil.rmtree(paths.task_dir(name), ignore_errors=True)
        store.create(name)
        task = store.get(name)
        task.profile["common"]["username"] = f"user_{name}"
        pm.save_profile(name, task.profile)
    updated = store.apply_profile_parts(src, ["tiku"], include_account=False)
    check("批量应用覆盖所有任务", set(names) <= set(updated), str(updated))
    check("批量应用不覆盖账号",
          pm.load_profile("_tpl_a")["common"]["username"] == "user__tpl_a",
          pm.load_profile("_tpl_a")["common"]["username"])
    check("批量应用写入题库",
          pm.load_profile("_tpl_b")["tiku"]["provider"] == "DeepSeek")
    for name in names:
        store.delete(name)


def test_multiselect():
    print("\n[10] 多选")
    import types
    from manager.ui import kit
    from manager.ui.pages import CoursePage

    ctrl = types.SimpleNamespace(state=0x0004)
    plain = types.SimpleNamespace(state=0)

    root = tk.Tk()
    root.withdraw()
    kit.style_ttk(root)

    task = Task(name="_multi", profile=profile_mod.default_profile())
    task.courses = [
        {"courseId": "1", "clazzId": "1", "cpi": "1", "title": "课程一"},
        {"courseId": "2", "clazzId": "1", "cpi": "1", "title": "课程二"},
        {"courseId": "3", "clazzId": "1", "cpi": "1", "title": "课程三"},
    ]
    task.chapters = {cid: [{"id": "10", "title": "第一章", "has_finished": False}]
                     for cid in ("1", "2", "3")}

    class DummyApp:
        current_task = task
        store = None

        def action_refresh_courses(self):
            pass

        def action_start_selected(self):
            pass

        def action_start_all(self):
            pass

        def action_start_count(self):
            pass

        def action_fetch_selected_chapters(self):
            pass

        def action_fetch_all_chapters(self):
            pass

        def maybe_fetch_chapters(self, _ids):
            pass

        def set_status(self, _text):
            pass

    app = DummyApp()
    app.store = TaskStore()
    page = CoursePage(app, root)
    page.pack(fill="both", expand=True)
    page.update_task(task)
    root.update()
    check("默认选中一门", page.selected_course_ids() == ["1"], str(page.selected_course_ids()))
    page.select_course("2", ctrl)
    check("Ctrl 加选课程", set(page.selected_course_ids()) == {"1", "2"},
          str(page.selected_course_ids()))
    page.select_course("3", ctrl)
    check("继续加选", set(page.selected_course_ids()) == {"1", "2", "3"},
          str(page.selected_course_ids()))
    page.select_course("2", plain)
    check("普通点击只选一门", page.selected_course_ids() == ["2"],
          str(page.selected_course_ids()))
    page.select_all()
    check("全选课程", len(page.selected_course_ids()) == 3, str(page.selected_course_ids()))
    page.clear_selection()
    check("清空回到焦点课程", page.selected_course_ids() == [page.focus_cid],
          str(page.selected_course_ids()))
    root.destroy()

    from manager.ui.app import App

    ui = App()
    ui.withdraw()
    created = []
    try:
        for suffix in ("a", "b", "c"):
            name = f"_ms_{suffix}"
            shutil.rmtree(paths.task_dir(name), ignore_errors=True)
            ui.store.create(name)
            created.append(name)
        ui.refresh_task_list(keep_selection=False)
        order = ui.store.order
        check("任务列表至少三项", len(order) >= 3, str(order))
        ui._select_task(order[0])
        ui._select_task(order[1], ctrl)
        check("Ctrl 加选任务",
              ui.selected_tasks == {order[0], order[1]}, str(ui.selected_tasks))
        ui._select_task(order[2], ctrl)
        check("三个任务同时选中", len(ui.selected_tasks) == 3, str(ui.selected_tasks))
        check("多选提示", "3" in ui.selection_label.cget("text"),
              ui.selection_label.cget("text"))
        check("批量操作对象", len(ui._selected_task_objects()) == 3,
              str(len(ui._selected_task_objects())))
        ui._select_task(order[1], plain)
        check("普通点击重置选择", ui.selected_tasks == {order[1]}, str(ui.selected_tasks))
    finally:
        for name in created:
            ui.store.delete(name)
        ui.destroy()


def test_snapshot():
    print("\n[11] 快照与离线显示")
    from manager.task_store import SNAPSHOT_NAME, TaskStore

    name = "_snap_test"
    shutil.rmtree(paths.task_dir(name), ignore_errors=True)
    store = TaskStore()
    store.create(name)
    task = store.get(name)
    task.user = "测试用户"
    task.courses = [{"courseId": "1", "clazzId": "2", "cpi": "3", "title": "课程"}]
    task.chapters = {"1": [{"id": "10", "title": "第一章", "has_finished": True},
                           {"id": "11", "title": "第二章", "has_finished": False}]}
    task.status[("1", "11")] = "running"
    task.stats = {"done": 1, "failed": 0, "skipped": 0, "total": 2, "not_open": 0}
    path = store.save_snapshot(task)
    check("快照落盘", bool(path) and os.path.exists(path), str(path))
    check("快照文件名固定",
          os.path.basename(path or "") == SNAPSHOT_NAME, os.path.basename(path or ""))

    fresh = TaskStore()
    fresh.scan()
    loaded = fresh.get(name)
    check("重扫后账号来自快照", loaded.user == "测试用户", loaded.user)
    check("重扫后课程来自快照", len(loaded.courses) == 1, str(len(loaded.courses)))
    check("重扫后章节来自快照", len(loaded.chapters.get("1", [])) == 2,
          str(loaded.chapters))
    check("重扫后章节状态来自快照",
          loaded.status.get(("1", "11")) == "running", str(loaded.status))
    check("快照时间有效", loaded.snapshot_at > 0)
    fresh.delete(name)


def test_submit_flag():
    print("\n[12] 章节检测自动提交")
    import tempfile
    from manager import profile as pm

    if paths.CORE_DIR not in sys.path:
        sys.path.insert(0, paths.CORE_DIR)
    from api.answer import Tiku

    conf_path = os.path.join(paths.CORE_DIR, "config_template.ini")
    base = dict(pm.TIKU_DEFAULTS)
    base.update({"provider": "TikuManual", "cover_rate": "0.3"})

    def build(submit):
        conf = dict(base)
        conf["submit"] = submit
        tiku = Tiku.get_tiku_from_config(conf, config_path=conf_path)
        tiku.init_tiku()
        return tiku

    on_bool = build(True)
    check("布尔 submit=True 生效", on_bool.SUBMIT is True, str(on_bool.SUBMIT))
    check("开启后 pyFlag 为空（真提交）", on_bool.get_submit_params() == "",
          repr(on_bool.get_submit_params()))
    on_text = build("True")
    check("字符串 'True' 也生效", on_text.SUBMIT is True, str(on_text.SUBMIT))
    off = build(False)
    check("关闭时 pyFlag=1（只保存）", off.get_submit_params() == "1",
          repr(off.get_submit_params()))

    import agent as agent_mod
    workdir = tempfile.mkdtemp(prefix="cxsubmit_")
    try:
        profile = pm.default_profile()
        profile["tiku"]["submit"] = True
        profile["tiku"]["provider"] = "SiliconFlow"
        profile["tiku"]["siliconflow_key"] = "sk-test"
        profile_path = os.path.join(workdir, "task.json")
        with open(profile_path, "w", encoding="utf-8") as handle:
            json.dump(profile, handle, ensure_ascii=False)
        kernel = agent_mod.KernelAgent(workdir, profile_path)
        _, tiku_conf, _ = kernel.build_configs()
        check("内核配置里 submit 归一到小写 true",
              tiku_conf.get("submit") == "true", repr(tiku_conf.get("submit")))
        check("布尔项统一成字符串",
              tiku_conf.get("check_llm_connection") in ("true", "false"),
              repr(tiku_conf.get("check_llm_connection")))
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def test_import_cookies():
    print("\n[13] 验证窗口 cookie 导入")
    name = "_cookie_test"
    shutil.rmtree(paths.task_dir(name), ignore_errors=True)
    os.makedirs(paths.task_dir(name), exist_ok=True)
    prof = profile_mod.default_profile()
    prof["common"]["username"] = "13800000000"
    prof["common"]["password"] = "x"
    profile_mod.save_profile(name, prof)

    client = AgentClient(name, on_event=lambda e: None)
    if not client.start(60):
        check("内核启动（cookie 测试）", False)
        shutil.rmtree(paths.task_dir(name), ignore_errors=True)
        return
    box = {}

    def cb(ok, data, error):
        box["r"] = (ok, data, error)

    client.send("import_cookies", {"cookies": [
        {"name": "_uid", "value": "123456", "domain": ".chaoxing.com", "path": "/"},
        {"name": "fid", "value": "1024", "domain": ".chaoxing.com", "path": "/"},
    ]}, cb)
    deadline = time.time() + 15
    while time.time() < deadline and "r" not in box:
        time.sleep(0.1)
    ok, data, err = box.get("r", (False, None, "timeout"))
    check("import_cookies 回执", ok and (data or {}).get("count") == 2, str(box.get("r")))
    cookie_file = os.path.join(paths.task_dir(name), "cookies.txt")
    content = ""
    if os.path.exists(cookie_file):
        content = open(cookie_file, encoding="utf-8").read()
    check("cookie 落盘", "_uid=123456" in content and "fid=1024" in content, content[:120])
    client.close()
    time.sleep(0.3)
    shutil.rmtree(paths.task_dir(name), ignore_errors=True)


def test_exam_nav_and_auto():
    print("\n[14] 考试答题卡 / 跳题 / 自动答题")
    if paths.CORE_DIR not in sys.path:
        sys.path.insert(0, paths.CORE_DIR)
    from exam import ExamClient

    client = ExamClient(chaoxing=None)
    calls = []

    class FakeResp:
        text = ""
        url = "http://example/x"

    def fake_get(url, params=None, referer=None, allow_redirects=True):
        calls.append(dict(params or {}))
        return FakeResp()

    client._get = fake_get
    client.parse_page = lambda html, url: {"qid": "q1", "total": 10}
    state = {"course_id": "1", "class_id": "2", "exam_id": "3", "cpi": "4",
             "lu": "lu", "rt": "rt", "enc": "enc", "referer": "ref", "openc": ""}
    client.fetch_at(state, 3)
    check("跳题请求 start=target-1", calls[-1].get("start") == 2, str(calls[-1].get("start")))
    client.fetch_at(state, 1)
    check("回到第 1 题 start=0", calls[-1].get("start") == 0, str(calls[-1].get("start")))
    client.fetch_at(state, 10)
    check("跳到最后一题 start=9", calls[-1].get("start") == 9, str(calls[-1].get("start")))

    import agent as agent_mod
    fmt = agent_mod.KernelAgent._format_exam_answer
    check("多选答案拼接", fmt(None, {"values": ["B", "A"], "qtype": "multiple"}, {}) == "AB")
    check("单选取首值", fmt(None, {"values": ["B"], "qtype": "single"}, {}) == "B")
    check("判断原样", fmt(None, {"values": ["true"], "qtype": "judgement"}, {}) == "true")
    check("无答案为空", fmt(None, {"values": [], "qtype": "single"}, {}) == "")

    page_state = {"index": 1, "total": 20}
    question = agent_mod.KernelAgent._exam_question(None, page_state, {"qid": "x"}, 5)
    check("指定题号生效", question["index"] == 5 and page_state["index"] == 5,
          str(question["index"]))
    question = agent_mod.KernelAgent._exam_question(None, page_state, {"qid": "x"}, 99)
    check("题号上限收敛", question["index"] == 20, str(question["index"]))

    from manager.ui import kit
    from manager.ui.pages import ExamPage

    root = tk.Tk()
    root.withdraw()
    kit.style_ttk(root)
    task = _fake_task()
    task.exam_open = {
        "session_id": "s1", "exam_id": "99", "course_id": "1", "name": "期中考试",
        "total": 20, "index": 3,
        "question": {"index": 3, "total": 20, "qid": "q3", "type": "single",
                     "type_name": "单选题", "stem": "题干", "options":
                     [{"value": "A", "text": "选项A"}, {"value": "B", "text": "选项B"}],
                     "remain": "600", "manual_hints": []},
        "statuses": {"1": "answered", "2": "skipped", "4": "failed"},
    }

    class DummyApp:
        current_task = task
        store = None

        def action_fetch_selected_chapters(self):
            pass

        def action_fetch_all_chapters(self):
            pass

        def maybe_fetch_chapters(self, _ids):
            pass

        def action_exam_refresh(self):
            pass

        def action_exam_open(self):
            pass

        def action_exam_open_manual(self):
            pass

        def action_exam_save_next(self):
            pass

        def action_exam_prev(self):
            pass

        def action_exam_goto(self, _index):
            pass

        def action_exam_auto_start(self):
            pass

        def action_exam_auto_stop(self):
            pass

        def action_exam_suggest(self):
            pass

        def action_exam_submit(self):
            pass

        def set_status(self, _text):
            pass

    app = DummyApp()
    app.store = TaskStore()
    page = ExamPage(app, root)
    page.update_task(task)
    root.update()
    buttons = [child for child in page.card_area.body.winfo_children()
               if isinstance(child, tk.Button)]
    check("答题卡题号数量", len(buttons) == 20, str(len(buttons)))
    by_text = {button.cget("text"): button for button in buttons}
    check("已答/跳过/失败状态渲染",
          by_text["1"].cget("bg") == "#dcfce7"
          and by_text["2"].cget("bg") == "#fef3c7"
          and by_text["4"].cget("bg") == "#fee2e2",
          f'{by_text["1"].cget("bg")},{by_text["2"].cget("bg")},{by_text["4"].cget("bg")}')
    check("当前题高亮", by_text["3"].cget("bg") == "#dbeafe",
          by_text["3"].cget("bg"))
    check("自动答题默认间隔", page.auto_delay.get() == "3", page.auto_delay.get())
    check("自动交卷默认关闭", page.auto_submit.get() is False)
    root.destroy()


def test_paths_and_save_errors():
    print("\n[15] 数据目录回退 / 保存异常")
    import manager.paths as p

    orig = (p.BASE_DIR, p.ROAMING_DIR, p.SETTINGS_PATH, p.UI_STATE_PATH,
            p.APPDATA_DIR, p.NOTICE)
    temp = tempfile.mkdtemp(prefix="cxpath_")
    try:
        blocker = os.path.join(temp, "blocker")
        with open(blocker, "w", encoding="utf-8") as handle:
            handle.write("x")
        p.BASE_DIR = os.path.join(blocker, "data")
        p.ROAMING_DIR = os.path.join(p.BASE_DIR, "roaming")
        p.SETTINGS_PATH = os.path.join(p.BASE_DIR, "editor_settings.ini")
        p.UI_STATE_PATH = os.path.join(p.BASE_DIR, "ui_state.json")
        p.APPDATA_DIR = os.path.join(temp, "appdata_data")
        p.NOTICE = ""
        p.ensure_dirs()
        check("不可写目录回退到 APPDATA",
              os.path.abspath(p.BASE_DIR) == os.path.abspath(p.APPDATA_DIR), p.BASE_DIR)
        check("回退时给出提示", bool(p.NOTICE), p.NOTICE)
        check("回退后 roaming 可写", _writable_probe(p.ROAMING_DIR), p.ROAMING_DIR)
    finally:
        p.BASE_DIR, p.ROAMING_DIR, p.SETTINGS_PATH, p.UI_STATE_PATH, p.APPDATA_DIR, p.NOTICE = orig
        p.ensure_dirs()
        shutil.rmtree(temp, ignore_errors=True)

    from manager import profile as pm
    orig_save = pm.save_profile

    def boom(*_args, **_kwargs):
        raise PermissionError("拒绝访问")

    name = f"_save_fail_{int(time.time())}"
    store = TaskStore()
    name = store.create(name).name
    pm.save_profile = boom
    try:
        try:
            store.save(name)
            raised = False
        except PermissionError:
            raised = True
        check("保存失败向外抛异常（由界面弹窗提示）", raised)
    finally:
        pm.save_profile = orig_save
        store.delete(name)


def _writable_probe(path):
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, ".probe")
        with open(probe, "w", encoding="utf-8") as handle:
            handle.write("ok")
        os.remove(probe)
        return True
    except Exception:  # noqa: BLE001
        return False


def test_save_without_task():
    print("\n[16] 没有任务时保存 → 自动新建任务")
    import manager.paths as p
    from manager.ui import app as app_mod

    orig = (p.BASE_DIR, p.ROAMING_DIR, p.SETTINGS_PATH, p.UI_STATE_PATH,
            p.APPDATA_DIR, p.NOTICE)
    temp = tempfile.mkdtemp(prefix="cxnotask_")
    try:
        p.BASE_DIR = temp
        p.ROAMING_DIR = os.path.join(temp, "roaming")
        p.SETTINGS_PATH = os.path.join(temp, "editor_settings.ini")
        p.UI_STATE_PATH = os.path.join(temp, "ui_state.json")
        p.APPDATA_DIR = os.path.join(temp, "apdata")
        p.NOTICE = ""
        p.ensure_dirs()

        from manager.ui.app import App
        old_ask = app_mod.simpledialog.askstring
        old_notice = App._notice
        old_sync = App._maybe_auto_sync
        app_mod.simpledialog.askstring = lambda *a, **k: "auto_task"
        App._notice = lambda *a, **k: None
        App._maybe_auto_sync = lambda *a, **k: None
        app = App()
        app.withdraw()
        app.update()
        check("没有任务时设置页仍有表单", bool(app.pages["settings"].vars))
        settings = app.pages["settings"]
        settings.vars[("common", "username")].set("13800000000")
        settings.vars[("common", "password")].set("secret")
        settings.chain = ["TikuManual"]
        settings.provider_key = "TikuManual"
        app.action_save_settings()
        app.update()
        created = os.path.join(p.ROAMING_DIR, "auto_task", "task.json")
        check("保存后自动建任务",
              app.current_task is not None and app.current_task.name == "auto_task",
              str(app.store.order))
        check("配置文件落盘", os.path.exists(created), created)
        app.destroy()
    finally:
        app_mod.simpledialog.askstring = old_ask
        App._notice = old_notice
        App._maybe_auto_sync = old_sync
        p.BASE_DIR, p.ROAMING_DIR, p.SETTINGS_PATH, p.UI_STATE_PATH, p.APPDATA_DIR, p.NOTICE = orig
        p.ensure_dirs()
        shutil.rmtree(temp, ignore_errors=True)


def test_chapter_on_demand():
    print("\n[17] 章节按需加载")
    from manager.ui.app import App

    task = _fake_task()
    stub = App.__new__(App)
    steps = stub._standard_steps(task)
    check("默认步骤只有登录+课程", [s["cmd"] for s in steps] == ["login", "courses"],
          str([s["cmd"] for s in steps]))
    step = stub._chapter_step(task, ["1", "2"])
    check("按课程取章节带 course_ids",
          (step.get("args") or {}).get("course_ids") == ["1", "2"], str(step.get("args")))
    full = stub._chapter_step(task)
    check("全量取章节不带参数", "args" not in full, str(full.get("args")))


def test_captcha_helpers():
    print("\n[18] 滑块辅助")
    import threading
    from PIL import Image
    from manager.ui.exam_browser import ExamVerifyController

    image = Image.new("L", (260, 120), 200)
    pixels = image.load()
    for x in range(150, 190):
        for y in range(20, 100):
            pixels[x, y] = 40
    gap = ExamVerifyController._detect_gap(image)
    check("缺口检测落在暗带附近", gap is not None and 120 <= gap <= 200, str(gap))

    controller = ExamVerifyController("http://example/", tempfile.gettempdir(),
                                      (400, 300, 0, 0),
                                      on_result=lambda _data: None,
                                      mode="login")
    controller._collect_cookies = lambda: [
        {"name": "_uid", "value": "12345", "domain": ".chaoxing.com", "path": "/"}]
    controller._browser = None
    got = {}

    def on_result(data):
        got.update(data)

    controller.on_result = on_result
    watcher = threading.Thread(target=controller._watch_login, daemon=True)
    watcher.start()
    deadline = time.time() + 6
    while time.time() < deadline and not got:
        controller.poll()
        time.sleep(0.1)
    check("登录 cookie 触发完成",
          bool(got.get("cookies")) and got["cookies"][0]["name"] == "_uid",
          str(got.get("cookies")))
    controller.cancel()


def test_live_success():
    print("\n[19] 直播时长提交判定")
    if paths.CORE_DIR not in sys.path:
        sys.path.insert(0, paths.CORE_DIR)
    from api.live import Live

    check("老接口 @success", Live._is_success("@success") is True)
    payload = ('{"result":1,"msg":"","legacy":"@success","data":{"accepted":true,'
               '"live":{"duration":3490,"livestatus":4}}}')
    check("新接口 JSON accepted", Live._is_success(payload) is True)
    check("legacy 为 @success", Live._is_success('{"legacy":"@success"}') is True)
    check("result=0 判失败", Live._is_success('{"result":0,"msg":"fail"}') is False)
    check("空响应判失败", Live._is_success("") is False)
    check("HTML 判失败", Live._is_success("<html>login</html>") is False)
    check("时长- temp.data.duration",
          Live._extract_duration({"temp": {"data": {"duration": 3490}}}) == 3490)
    check("时长- data.live.duration",
          Live._extract_duration({"data": {"live": {"duration": 1200}}}) == 1200)
    check("时长- 顶层字符串",
          Live._extract_duration({"duration": "600"}) == 600)
    check("时长- 找不到返回 0", Live._extract_duration({"msg": "ok"}) == 0)
    check("时长- 毫秒字段换算",
          Live._extract_duration({"data": {"playbackTimelong": 3540000}}) == 3540)
    check("m3u8 分片累计",
          Live._sum_extinf("#EXTINF:10.5,\nseg1.ts\n#EXTINF:9.5,\nseg2.ts\n") == 20)
    check("m3u8 无分片返回 0", Live._sum_extinf("#EXTM3U\n") == 0)

    from api.live_process import LiveProcessor

    class FakeLive:
        name = "测试直播"

        def __init__(self, duration):
            self.duration = duration
            self.calls = 0

        def get_status(self):
            return {"duration": self.duration, "duration_source": "playlist"}

        def do_finish(self):
            self.calls += 1
            return True

    original_sleep = time.sleep
    time.sleep = lambda _seconds: None
    try:
        fake = FakeLive(3540)
        LiveProcessor.run_live(fake, 1.0)
        check("59 分钟按 59 次提交（不再走 30 分钟兜底）", fake.calls == 59, str(fake.calls))
        fake = FakeLive(3491)
        LiveProcessor.run_live(fake, 1.0)
        check("58 分钟按 59 次提交", fake.calls == 59, str(fake.calls))
        fake = FakeLive(3491)
        LiveProcessor.run_live(fake, 2.0)
        check("倍速 2 也按 59 次提交（不折算）", fake.calls == 59, str(fake.calls))
    finally:
        time.sleep = original_sleep


def test_read_job():
    print("\n[20] 阅读任务点（insertreadV2）")
    if paths.CORE_DIR not in sys.path:
        sys.path.insert(0, paths.CORE_DIR)
    from api import decode
    from api.base import StudyResult

    card = {
        "type": "read", "job": True, "jobid": "read-249705972",
        "jtoken": "test-jtoken",
        "otherInfo": "nodeId_1267707171-cpi_488759259",
        "mid": "test-mid",
        "enc": "test-enc", "aid": 2450226288,
        "property": {"title": "习近平法治思想学习纲要", "read": True,
                     "module": "insertreadV2", "jobid": "read-249705972",
                     "id": "249705972", "_jobid": "read-249705972"},
        "isPassed": False,
    }
    job = decode._process_read_task(card)
    check("read 卡片能解析成任务",
          job is not None and job["type"] == "read", str(job))
    check("从 otherInfo 提取 knowledgeid",
          (job or {}).get("knowledgeid") == "1267707171", str((job or {}).get("knowledgeid")))

    class FakeResp:
        status_code = 200

        def __init__(self, payload):
            self._payload = payload
            self.text = json.dumps(payload)

        def json(self):
            return self._payload

    class FakeSession:
        def __init__(self, payload):
            self.payload = payload

        def get(self, *args, **kwargs):
            return FakeResp(self.payload)

    import api.base as base_mod
    original = base_mod.SessionManager.get_session
    try:
        base_mod.SessionManager.get_session = staticmethod(
            lambda: FakeSession({"status": True, "msg": "阅读任务完成"}))
        result = base_mod.Chaoxing.study_read(
            None, {"courseId": "268257356", "clazzId": "157595723"},
            dict(job), {"knowledgeid": "1267707171"})
        check("readv2 成功返回 SUCCESS", result == StudyResult.SUCCESS, str(result))
        base_mod.SessionManager.get_session = staticmethod(
            lambda: FakeSession({"status": False, "msg": "无效的请求参数"}))
        result = base_mod.Chaoxing.study_read(
            None, {"courseId": "1", "clazzId": "2"}, dict(job), {})
        check("参数无效时不算成功", result != StudyResult.SUCCESS, str(result))
    finally:
        base_mod.SessionManager.get_session = original


def test_llm_answer_parsing():
    print("\n[21] 大模型作答解析（简答题）")
    if paths.CORE_DIR not in sys.path:
        sys.path.insert(0, paths.CORE_DIR)
    from api import answer as answer_mod
    from api.answer import SiliconFlow

    single = {"type": "single", "title": "t", "options": ["A", "B"]}
    short = {"type": "completion", "title": "简答题", "options": []}
    check("代码块 JSON",
          SiliconFlow._extract_answer('```json\n{"Answer": ["A"]}\n```', single) == "A")
    check("裸 JSON 字符串",
          SiliconFlow._extract_answer('{"Answer": "正确"}', single) == "正确")
    check("说明文字里夹 JSON",
          SiliconFlow._extract_answer('好的，答案是 {"Answer": ["B"]} 以上', single) == "B")
    check("简答题纯文本兜底",
          SiliconFlow._extract_answer("答案：不是。鼻导管吸氧时吸入的是混合气体，氧浓度约 30%~50%。",
                                      short).startswith("不是"))
    check("选择题纯文本不硬凑",
          SiliconFlow._extract_answer("我觉得是 A 吧", single) is None)
    check("空内容返回 None", SiliconFlow._extract_answer("", short) is None)

    class FakeResponse:
        status_code = 200

        def __init__(self, payload):
            self._payload = payload
            self.text = json.dumps(payload)

        def json(self):
            return self._payload

    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(dict(json or {}))
        if len(calls) == 1:
            return FakeResponse({"choices": [{"message": {"content": ""}}]})
        return FakeResponse({"choices": [{"message": {
            "content": "{\"Answer\": [\"不是纯氧，鼻导管吸氧为混合气体\"]}"}}]})

    original = answer_mod.requests.post
    answer_mod.requests.post = fake_post
    try:
        conf = dict(profile_mod.TIKU_DEFAULTS)
        conf.update({"provider": "SiliconFlow",
                     "siliconflow_key": "sk-test",
                     "siliconflow_endpoint": "https://api.siliconflow.cn/v1/chat/completions"})
        tiku = answer_mod.SiliconFlow()
        tiku.config_set(conf)
        tiku.init_tiku()
        result = tiku._query({"type": "completion", "title": "简答题",
                              "options": []})
        check("空内容自动重试并取到答案", result and "不是纯氧" in result, str(result))
        check("重试时加大了 max_tokens",
              len(calls) == 2 and calls[1].get("max_tokens", 0) > calls[0].get("max_tokens", 0),
              f"{calls[0].get('max_tokens')} -> {calls[1].get('max_tokens')}")
        check("简答题系统提示要求分点/字数",
              "30~300" in calls[0]["messages"][0]["content"])
    finally:
        answer_mod.requests.post = original


def main():
    test_profile()
    test_store()
    test_agent()
    test_ui()
    test_duplicate_courses()
    test_exam_parse()
    test_dialogs()
    test_deepseek()
    test_template()
    test_multiselect()
    test_snapshot()
    test_submit_flag()
    test_import_cookies()
    test_exam_nav_and_auto()
    test_paths_and_save_errors()
    test_save_without_task()
    test_chapter_on_demand()
    test_captcha_helpers()
    test_live_success()
    test_read_job()
    test_llm_answer_parsing()
    print()
    if problems:
        print(f"{FAIL} 共 {len(problems)} 项未通过: {', '.join(problems)}")
        return 1
    print(f"{OK} 全部自检通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

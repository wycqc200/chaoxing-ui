# -*- coding: utf-8 -*-
"""协议化内核代理 (agent).

把 base/ 内核（Chaoxing / Tiku / 刷课调度）包装成一个可被 UI 完全掌控的常驻进程：

    标准输入  <-  {"id": 1, "cmd": "login", "args": {...}}          每条一行 JSON
    标准输出  ->  {"type": "reply", "id": 1, "ok": true, "data": {}}   命令响应
                  {"type": "event", "ev": "log", "data": {...}}      结构化事件

内核自身所有 print()/loguru 日志/tqdm 进度条都被改写为事件，UI 不再需要
解析 chaoxing.log 末尾两行这种脆弱的文本协议。

同时负责：
  * 每任务独立工作目录（cookies.txt / chaoxing.log / cache 全部隔离）
  * 全局取消 (stop) / 章节边界暂停 (pause)
  * 内核 input() 桥接 -> UI 弹窗
  * 注册 "UI" 题库 provider，让章节检测题目直接弹到界面上作答
"""

import argparse
import builtins
import json
import os
import queue
import re
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def _ensure_stdio():
    """PyInstaller 的 windowed 模式会把 sys.stdin/stdout/stderr 置为 None。

    内核进程是被 UI 以管道方式启动的，OS 句柄仍然有效，这里把 fd 0/1/2 重新包成文件对象，
    JSON 行协议才能正常工作。
    """
    for name, fd, mode in (("stdin", 0, "r"), ("stdout", 1, "w"), ("stderr", 2, "w")):
        if getattr(sys, name) is not None:
            continue
        try:
            setattr(sys, name, open(fd, mode, encoding="utf-8", errors="replace",
                                    buffering=1, closefd=False))
        except OSError:
            pass
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    if sys.stdin is None:
        sys.stdin = open(os.devnull, "r", encoding="utf-8")


_ensure_stdio()

# 保存真实的标准流，之后 sys.stdout/stderr 会被事件化
_RAW_STDOUT = sys.stdout
_RAW_STDIN = sys.stdin

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]")

def as_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


DEFAULT_TIKU_CONF = {
    "provider": "SiliconFlow",
    "check_llm_connection": "false",
    "submit": "false",
    "cover_rate": "0.3",
    "delay": "0.0",
    "tokens": "",
    "likeapi_search": "false",
    "likeapi_vision": "true",
    "likeapi_model": "glm-4.5-air",
    "likeapi_retry": "true",
    "likeapi_retry_times": "3",
    "url": "",
    "go_authorization": "",
    "go_min_interval": "1.0",
    "go_retry_times": "3",
    "go_retry_backoff": "1.2",
    "endpoint": "",
    "key": "",
    "model": "",
    "min_interval_seconds": "3",
    "http_proxy": "",
    "siliconflow_key": "",
    "siliconflow_model": "deepseek-ai/DeepSeek-V3.2",
    "siliconflow_endpoint": "https://api.siliconflow.cn/v1/chat/completions",
    "deepseek_key": "",
    "deepseek_model": "deepseek-flash",
    "deepseek_endpoint": "https://api.deepseek.com/chat/completions",
    "deepseek_thinking": "false",
    "deepseek_reasoning_effort": "high",
    "deepseek_temperature": "0.3",
    "deepseek_max_tokens": "2048",
    "deepseek_min_interval": "1.0",
    "manual_mode_default": "batch",
    "manual_mode_separator": ";",
    "true_list": "正确,对,√,是",
    "false_list": "错误,错,×,否,不对,不正确",
}


class Cancelled(BaseException):
    """用户主动停止。继承 BaseException，避免被内核的 except Exception 吞掉。"""


class Bridge:
    def __init__(self):
        self.lock = threading.Lock()
        self.cancel = threading.Event()
        self.pause = threading.Event()
        self.pause.set()  # set == 未暂停
        self.input_queue = queue.Queue()
        self.ask_replies = {}
        self._seq = 0
        self._partial = ""
        self.shutting_down = False
        self._rfile = _RAW_STDIN
        self._wfile = _RAW_STDOUT
        self._conn = None

    # ------------------------------------------------------------------ 通道
    def attach_socket(self, port, timeout=60.0):
        """监听本机端口并等界面连上来（打包成 windowed exe 后没有可靠的标准流）。"""
        import socket
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", int(port)))
        server.listen(1)
        server.settimeout(timeout)
        try:
            conn, _addr = server.accept()
        finally:
            server.close()
        conn.settimeout(None)
        self._conn = conn
        self._rfile = conn.makefile("r", encoding="utf-8", errors="replace", newline="\n")
        self._wfile = conn.makefile("w", encoding="utf-8", newline="\n", buffering=1)

    # ------------------------------------------------------------------ 输出
    def _write(self, obj):
        try:
            with self.lock:
                self._wfile.write(json.dumps(obj, ensure_ascii=False) + "\n")
                self._wfile.flush()
        except Exception:
            pass

    def emit(self, ev, **data):
        self._write({"type": "event", "ev": ev, "data": data, "ts": time.time()})

    def reply(self, rid, ok, data=None, error=None):
        self._write({"type": "reply", "id": rid, "ok": ok, "data": data, "error": error})

    def next_token(self):
        self._seq += 1
        return self._seq

    # ------------------------------------------------------------------ 日志
    def log(self, level, msg):
        msg = _ANSI_RE.sub("", str(msg)).rstrip()
        if not msg:
            return
        self.emit("log", level=level, msg=msg)

    def console_write(self, text):
        """stdout 捕获：普通行 -> log，\\r 覆盖行 -> tick"""
        text = _ANSI_RE.sub("", text)
        if not text:
            return
        buf = self._partial + text
        if "\n" in buf:
            *lines, tail = buf.split("\n")
            for line in lines:
                if line.strip():
                    self.log("OUT", line)
            self._partial = tail
            if tail.strip():
                self.emit("tick", text=tail.strip())
        else:
            self._partial = buf
            stripped = buf.replace("\r", "").strip()
            if stripped:
                self.emit("tick", text=stripped)

    # ------------------------------------------------------------------ 暂停/取消
    def check_cancel(self):
        if self.cancel.is_set():
            raise Cancelled()

    def wait_if_paused(self):
        while not self.pause.wait(0.2):
            self.check_cancel()
        self.check_cancel()

    def wait_blocking(self, timeout=0.2):
        """可被取消打断的 sleep"""
        self.check_cancel()
        deadline = time.time() + timeout
        while time.time() < deadline:
            self.check_cancel()
            time.sleep(min(0.1, max(0, deadline - time.time())))

    # ------------------------------------------------------------------ 输入桥
    def request_input(self, prompt):
        token = self.next_token()
        self.emit("input", token=token, prompt=str(prompt))
        while True:
            self.check_cancel()
            try:
                value = self.input_queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if value is None:
                raise Cancelled()
            return value

    def request_answers(self, questions):
        token = self.next_token()
        slot = queue.Queue()
        self.ask_replies[token] = slot
        self.emit("ask", token=token, questions=questions)
        try:
            while True:
                self.check_cancel()
                try:
                    return slot.get(timeout=0.2)
                except queue.Empty:
                    continue
        finally:
            self.ask_replies.pop(token, None)

    def deliver_input(self, value):
        self.input_queue.put(value)

    def deliver_answers(self, token, answers):
        slot = self.ask_replies.get(token)
        if slot is not None:
            slot.put(answers)


BRIDGE = Bridge()


class EventWriter:
    """把 sys.stdout / sys.stderr 的所有输出转成日志事件。"""

    def __init__(self, stream_name, bridge):
        self.stream_name = stream_name
        self.bridge = bridge

    def write(self, text):
        if not text:
            return 0
        if isinstance(text, bytes):
            text = text.decode("utf-8", "replace")
        if self.stream_name == "stdout":
            self.bridge.console_write(text)
        else:
            for line in str(text).splitlines():
                if line.strip():
                    self.bridge.log("ERR", line)
        return len(text)

    def flush(self):
        return None

    def isatty(self):
        return False

    def fileno(self):
        try:
            return _RAW_STDOUT.fileno()
        except Exception:
            raise OSError("no fileno")

    encoding = "utf-8"
    errors = "replace"


class ProgressShim:
    """替换 api.base.tqdm，把视频播放进度变成 progress 事件。"""

    format_sizeof = staticmethod(lambda *a, **k: "")

    def __init__(self, total=None, initial=0, desc="", **kwargs):
        self.total = total or 0
        self.n = initial or 0
        self.desc = desc or ""
        self.leave = kwargs.get("leave", True)
        self.closed = False
        self._emit()

    def _emit(self):
        BRIDGE.emit("progress", scope="video", label=self.desc,
                    cur=int(self.n), total=int(self.total))

    def refresh(self):
        BRIDGE.check_cancel()
        self._emit()

    def update(self, n=1):
        self.n += n
        self.refresh()

    def set_description(self, desc=None, refresh=True):
        if desc is not None:
            self.desc = desc
        if refresh:
            self._emit()

    def set_postfix(self, *a, **k):
        return None

    def clear(self):
        self._emit()

    def close(self):
        self.closed = True
        self._emit()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
        return False


# ====================================================================== 内核加载
class KernelAgent:
    def __init__(self, workdir, profile_path):
        self.workdir = os.path.abspath(workdir)
        self.profile_path = os.path.abspath(profile_path)
        self.profile = self._load_profile()
        self.chaoxing = None
        self.tiku = None
        self.courses = []
        self.points = {}          # course_key -> [points]
        self.phase = "idle"
        self.run_thread = None
        self.user_name = ""
        self.stats = {"done": 0, "failed": 0, "skipped": 0, "total": 0, "not_open": 0}
        self._core = {}
        self.exam_client = None
        self.exam_sessions = {}

    # ---------------------------------------------------------------- 基础设施
    def _load_profile(self):
        with open(self.profile_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def import_core(self):
        if self._core:
            return self._core

        sys.stdout = EventWriter("stdout", BRIDGE)
        sys.stderr = EventWriter("stderr", BRIDGE)

        # 导入期把 cwd 放在内核目录：resource/font_map_table.json 等相对资源才能找到。
        # 导入完成后切回任务目录，保证 cookies.txt / cache.json / chaoxing.log 按任务隔离。
        previous_cwd = os.getcwd()
        os.chdir(HERE)
        try:
            from api.logger import logger
            logger.remove()
            logger.add(lambda m: BRIDGE.log(m.record["level"].name, m.record["message"]),
                       colorize=False, enqueue=False)
            logger.add(os.path.join(self.workdir, "chaoxing.log"), rotation="10 MB",
                       level="TRACE", encoding="utf-8")

            from api import base as core_base
            from api.answer import PROVIDER_REGISTRY, TikuManual
            from api.base import Chaoxing, Account, StudyResult
            import main as core_main
        finally:
            os.chdir(self.workdir)

        core_base.tqdm = ProgressShim

        class TikuUI(TikuManual):
            """界面答题：把整批题目推到 UI，收回答案后复用内核校验逻辑。"""

            is_manual = True

            def __init__(self, config_path=None):
                super().__init__(config_path)
                self.name = "界面答题"

            def _query_all(self, q_list, query_delay=0.0):
                questions = []
                for q in q_list:
                    options = []
                    raw = q.get("options")
                    if isinstance(raw, str):
                        options = [o.strip() for o in raw.split("\n") if o.strip()]
                    elif isinstance(raw, (list, tuple)):
                        options = [str(o).strip() for o in raw if str(o).strip()]
                    questions.append({
                        "title": q.get("title", ""),
                        "type": q.get("type", ""),
                        "type_name": self._get_type_display(q.get("type", "")),
                        "options": options,
                    })
                answers = BRIDGE.request_answers(questions)
                if not isinstance(answers, list):
                    answers = []
                answers = (answers + [None] * len(q_list))[: len(q_list)]
                normalized = []
                for raw, q in zip(answers, q_list):
                    if raw is None:
                        normalized.append(None)
                        continue
                    text = str(raw).strip()
                    if not text:
                        normalized.append(None)
                        continue
                    ok, err = self._validate_user_input(text, q)
                    if not ok:
                        BRIDGE.log("WARNING", f"界面答案不合规({err})，按跳过处理: {text}")
                        normalized.append(None)
                        continue
                    normalized.append(self._normalize_user_input(text, q))
                return normalized

        PROVIDER_REGISTRY["UI"] = TikuUI

        self._core = {
            "logger": logger,
            "base": core_base,
            "Chaoxing": Chaoxing,
            "Account": Account,
            "StudyResult": StudyResult,
            "main": core_main,
            "PROVIDER_REGISTRY": PROVIDER_REGISTRY,
        }
        builtins.input = lambda prompt="": BRIDGE.request_input(prompt)
        return self._core

    # ---------------------------------------------------------------- 配置构建
    @staticmethod
    def _conf_value(value):
        if isinstance(value, bool):
            return "true" if value else "false"
        return "" if value is None else str(value)

    def build_configs(self):
        p = self.profile
        common = p.get("common", {})
        tiku = dict(DEFAULT_TIKU_CONF)
        tiku.update({k: self._conf_value(v) for k, v in p.get("tiku", {}).items()})
        notification = p.get("notification", {}) or {}
        return common, tiku, notification

    def ensure_chaoxing(self):
        core = self.import_core()
        if self.chaoxing is not None:
            return self.chaoxing
        common, tiku_conf, _ = self.build_configs()

        username = str(common.get("username", "")).strip()
        password = str(common.get("password", "")).strip()
        if (not username or not password) and not as_bool(common.get("use_cookies")):
            raise RuntimeError("账号或密码为空")

        account = core["Account"](username, password)

        # provider 解析（含 UI 界面答题）交给内核注册表
        from api.answer import Tiku
        tiku = Tiku.get_tiku_from_config(tiku_conf, config_path=self.config_ini_path())
        tiku.init_tiku()
        self.tiku = tiku
        info = self.tiku_info()
        BRIDGE.log("INFO", f"题库: {info['name']}"
                           + (f" · 模型 {info['model']}" if info["model"] else ""))
        BRIDGE.log("INFO", "章节检测自动提交: "
                           + ("开启（答完即提交）" if info["submit"] else "关闭（只保存不提交）"))
        BRIDGE.emit("tiku", **info)

        query_delay = float(tiku_conf.get("delay", 0) or 0)
        try:
            work_max_retries = max(1, int(common.get("work_max_retries", 3) or 3))
        except (TypeError, ValueError):
            work_max_retries = 3
        self.chaoxing = core["Chaoxing"](
            account=account,
            tiku=tiku,
            query_delay=query_delay,
            work_max_retries=work_max_retries,
            work_redo_enabled=as_bool(common.get("work_redo_enabled")),
        )
        return self.chaoxing

    def config_ini_path(self):
        return os.path.join(self.workdir, "config.ini")

    def tiku_info(self):
        tiku = self.tiku
        if tiku is None:
            return {"name": "", "model": "", "providers": []}
        model = (getattr(tiku, "model_name", None) or getattr(tiku, "model", None) or "")
        chain = []
        providers = getattr(tiku, "providers", None)
        if providers:
            chain = [getattr(p, "name", type(p).__name__) for p in providers]
        return {
            "name": getattr(tiku, "name", type(tiku).__name__),
            "model": str(model),
            "endpoint": str(getattr(tiku, "api_endpoint", "")
                            or getattr(tiku, "endpoint", "") or ""),
            "providers": chain,
            "thinking": bool(getattr(tiku, "thinking", False)),
            "submit": bool(getattr(tiku, "SUBMIT", False)),
            "cover_rate": float(getattr(tiku, "COVER_RATE", 0) or 0),
        }

    def effective_speed(self):
        common = self.profile.get("common", {})
        try:
            speed = float(common.get("speed", 1.0) or 1.0)
        except (TypeError, ValueError):
            speed = 1.0
        return min(2.0, max(1.0, speed))

    # ---------------------------------------------------------------- 命令实现
    def set_state(self, phase, **extra):
        self.phase = phase
        BRIDGE.emit("state", phase=phase, **extra)

    def cmd_ping(self, _args):
        return {"pid": os.getpid(), "cwd": os.getcwd(), "phase": self.phase,
                "python": sys.version.split()[0]}

    def cmd_login(self, args):
        core = self.import_core()
        common, tiku_conf, _ = self.build_configs()
        use_cookies = bool(common.get("use_cookies", False)) or bool(args.get("use_cookies", False))

        self.set_state("initializing")
        chaoxing = self.ensure_chaoxing()

        provider = str(tiku_conf.get("provider", ""))
        check_llm = str(tiku_conf.get("check_llm_connection", "false")).lower() == "true"
        if check_llm and any(name.strip() in ("AI", "SiliconFlow") for name in provider.split(",")):
            BRIDGE.log("INFO", f"正在验证大模型配置 (provider={provider}) ...")
            if not self.tiku.check_llm_connection():
                BRIDGE.log("WARNING", "大模型连接检查失败：章节检测将退化为随机/回退题库，界面仍可继续运行")

        BRIDGE.log("INFO", f"正在登录学习通 (账号: {common.get('username', '')}) ...")
        try:
            state = chaoxing.login(login_with_cookies=use_cookies)
        except Exception as exc:  # noqa: BLE001
            if exc.__class__.__name__ == "NeedManual":
                BRIDGE.log("WARNING", f"登录需要人工验证：{getattr(exc, 'message', exc)}")
                self.set_state("idle", message="登录需要验证码")
                return {"need_manual": {
                    "kind": getattr(exc, "kind", "login_captcha"),
                    "message": getattr(exc, "message", str(exc)),
                    "data": getattr(exc, "data", {}),
                }}
            raise
        if not state.get("status"):
            self.set_state("error", message=state.get("msg", "登录失败"))
            raise RuntimeError(state.get("msg") or "登录失败")

        try:
            self.user_name = core["Chaoxing"].get_name()
        except Exception:
            self.user_name = ""
        BRIDGE.log("INFO", f"登录成功: {self.user_name or common.get('username', '')}")
        self.set_state("logged_in", user=self.user_name)
        return {"user": self.user_name}

    def cmd_courses(self, _args):
        if self.chaoxing is None:
            raise RuntimeError("尚未登录")
        self.set_state("fetching_courses")
        raw_courses = self.chaoxing.get_course_list()
        courses = []
        seen = set()
        for course in raw_courses:
            key = (str(course.get("courseId")), str(course.get("clazzId")))
            if key in seen:
                continue
            seen.add(key)
            courses.append({
                "courseId": course.get("courseId"),
                "clazzId": course.get("clazzId"),
                "cpi": course.get("cpi"),
                "title": course.get("title"),
                "teacher": course.get("teacher"),
                "desc": course.get("desc", ""),
            })
        self.courses = courses
        self.set_state("ready", user=self.user_name, course_count=len(self.courses))
        return {"courses": self.courses}

    def cmd_chapters(self, args):
        if self.chaoxing is None:
            raise RuntimeError("尚未登录")
        wanted = args.get("course_ids") or [c["courseId"] for c in self.courses]
        self.set_state("fetching_chapters")
        out = {}
        for course in self.courses:
            if course["courseId"] not in wanted:
                continue
            BRIDGE.log("INFO", f"读取章节: {course['title']}")
            try:
                data = self.chaoxing.get_course_point(course["courseId"], course["clazzId"], course["cpi"])
                points = data.get("points", [])
            except Exception as exc:
                BRIDGE.log("ERROR", f"读取章节失败 {course['title']}: {exc}")
                points = []
            self.points[course["courseId"]] = points
            out[course["courseId"]] = points
            BRIDGE.emit("chapters", course_id=course["courseId"], points=points)
        self.set_state("ready", user=self.user_name, course_count=len(self.courses))
        return {"chapters": out}

    # ---------------------------------------------------------------- 调度
    def cmd_start(self, args):
        if self.chaoxing is None:
            raise RuntimeError("尚未登录")
        if self.run_thread and self.run_thread.is_alive():
            raise RuntimeError("任务已在运行")
        course_ids = args.get("course_ids") or []
        mode = args.get("mode", "study")
        BRIDGE.cancel.clear()
        BRIDGE.pause.set()
        self.run_thread = threading.Thread(
            target=self._run_guarded, args=(course_ids, mode), daemon=True,
            name="study-runner")
        self.run_thread.start()
        return {"started": True}

    def _run_guarded(self, course_ids, mode):
        finished = False
        try:
            self.stats = {"done": 0, "failed": 0, "skipped": 0, "total": 0, "not_open": 0}
            self.set_state("running")
            if mode == "count":
                self._run_learning_count(course_ids)
            else:
                self._run_study(course_ids)
            finished = True
            self.set_state("finished", stats=self.stats)
            BRIDGE.emit("finished", stats=self.stats)
        except Cancelled:
            BRIDGE.log("WARNING", "任务已被用户停止")
            self.set_state("stopped", stats=self.stats)
        except BaseException as exc:  # noqa: BLE001
            BRIDGE.log("ERROR", f"运行失败: {type(exc).__name__}: {exc}")
            BRIDGE.log("ERROR", traceback.format_exc())
            self.set_state("error", message=str(exc))
        finally:
            BRIDGE.cancel.clear()
            BRIDGE.pause.set()
            if finished:
                self._notify("所有课程学习任务已完成")
                if as_bool(self.profile.get("common", {}).get("add_learning_count")):
                    try:
                        BRIDGE.log("INFO", "刷课完成，开始增加章节学习次数 ...")
                        self._run_learning_count(course_ids)
                    except Cancelled:
                        BRIDGE.log("WARNING", "增加学习次数被用户停止")
                    except BaseException as exc:  # noqa: BLE001
                        BRIDGE.log("ERROR", f"增加学习次数失败: {exc}")

    def selected_courses(self, course_ids):
        if course_ids:
            return [c for c in self.courses if c["courseId"] in course_ids]
        return list(self.courses)

    def course_match(self, course_id):
        for course in self.courses:
            if str(course.get("courseId")) == str(course_id):
                return course
        return None

    def _run_study(self, course_ids):
        courses = self.selected_courses(course_ids)
        if not courses:
            raise RuntimeError("没有可学习的课程")
        tasks = []
        total_points = 0
        for order, course in enumerate(courses):
            points = self.points.get(course["courseId"])
            if points is None:
                BRIDGE.log("INFO", f"读取章节: {course['title']}")
                data = self.chaoxing.get_course_point(course["courseId"], course["clazzId"], course["cpi"])
                points = data.get("points", [])
                self.points[course["courseId"]] = points
                BRIDGE.emit("chapters", course_id=course["courseId"], points=points)
            for index, point in enumerate(points):
                tasks.append({"order": order, "index": index, "course": course, "point": point})
            total_points += len(points)
            BRIDGE.emit("course_begin", course_id=course["courseId"], title=course["title"],
                        point_total=len(points))

        self.stats["total"] = len(tasks)
        BRIDGE.emit("stats", **self.stats)
        if not tasks:
            BRIDGE.log("WARNING", "所选课程没有任何章节任务点")
            return

        self._schedule(tasks)

    def _schedule(self, tasks):
        common = self.profile.get("common", {})
        jobs = max(1, int(common.get("jobs", 1) or 1))
        retry_interval = float(common.get("retry_interval", 1.0) or 0)
        max_tries = 5

        pending = list(tasks)
        lock = threading.Lock()
        retry_list = []
        done_event = threading.Event()
        active = {"count": 0}
        retry_cond = threading.Condition()
        stopping = {"flag": False}

        def bump(field):
            with lock:
                self.stats[field] = self.stats.get(field, 0) + 1
                snapshot = dict(self.stats)
            BRIDGE.emit("stats", **snapshot)

        def worker():
            while True:
                with retry_cond:
                    while not pending and not retry_list and not stopping["flag"]:
                        retry_cond.wait(0.2)
                    if stopping["flag"]:
                        return
                    if pending:
                        task = pending.pop(0)
                    elif retry_list:
                        task = retry_list.pop(0)
                    else:
                        continue
                try:
                    result = self._process_point(task)
                except Cancelled:
                    with retry_cond:
                        stopping["flag"] = True
                    return
                except Exception as exc:  # noqa: BLE001
                    BRIDGE.log("ERROR", f"章节处理异常 {task['point'].get('title')}: {exc}")
                    result = "failed"

                if result == "success":
                    bump("done")
                elif result == "not_open":
                    bump("not_open")
                    task["tries"] = task.get("tries", 0) + 1
                    if task["tries"] < max_tries:
                        BRIDGE.wait_blocking(max(0.5, retry_interval))
                        with retry_cond:
                            retry_list.append(task)
                            retry_cond.notify_all()
                elif result == "skipped":
                    bump("skipped")
                else:
                    bump("failed")
                    task["tries"] = task.get("tries", 0) + 1
                    if task["tries"] < max_tries:
                        BRIDGE.wait_blocking(max(0.5, retry_interval))
                        with retry_cond:
                            retry_list.append(task)
                            retry_cond.notify_all()

                with retry_cond:
                    if not pending and not retry_list:
                        retry_cond.notify_all()

        threads = [threading.Thread(target=worker, daemon=True, name=f"worker-{i}") for i in range(jobs)]
        for t in threads:
            t.start()

        while True:
            BRIDGE.check_cancel()
            BRIDGE.wait_if_paused()
            with retry_cond:
                remaining = len(pending) + len(retry_list)
            if remaining == 0:
                time.sleep(max(0.2, retry_interval))
                with retry_cond:
                    if not pending and not retry_list:
                        break
            time.sleep(0.15)

        with retry_cond:
            stopping["flag"] = True
            retry_cond.notify_all()
        BRIDGE.log("INFO", f"调度结束: 成功 {self.stats['done']} / 失败 {self.stats['failed']} "
                           f"/ 未开放 {self.stats['not_open']}")

    def _emit_point(self, task, status, result=""):
        BRIDGE.emit("chapter", course_id=task["course"]["courseId"],
                    course_title=task["course"]["title"],
                    point_id=str(task["point"].get("id")),
                    title=task["point"].get("title"),
                    status=status, result=str(result))

    def _process_point(self, task):
        core = self._core
        course = task["course"]
        point = task["point"]
        self._emit_point(task, "running")
        BRIDGE.log("INFO", f'当前章节: {point.get("title")}')

        if point.get("has_finished"):
            BRIDGE.log("INFO", f'章节：{point.get("title")} 已完成所有任务点')
            task["point"]["has_finished"] = True
            self._emit_point(task, "success", "already")
            return "success"

        self.chaoxing.rate_limiter.limit_rate(random_time=True, random_min=0, random_max=0.2)
        jobs, job_info = self.chaoxing.get_job_list(course, point)
        if job_info.get("notOpen", False):
            BRIDGE.log("WARNING", f'章节未开放: {point.get("title")}')
            self._emit_point(task, "not_open")
            return "not_open"

        failed = False
        speed = self.effective_speed()
        for job in jobs:
            BRIDGE.wait_if_paused()
            BRIDGE.emit("job", course_id=course["courseId"], point_id=str(point.get("id")),
                        title=job.get("name") or job.get("title") or job.get("type"),
                        job_type=job.get("type"))
            result = core["main"].process_job(self.chaoxing, course, job, job_info, speed)
            if result.is_failure():
                failed = True

        if failed:
            self._emit_point(task, "failed", "error")
            return "failed"
        point["has_finished"] = True
        self._emit_point(task, "success")
        return "success"

    def _run_learning_count(self, course_ids):
        core = self._core
        from api.process import increase_learning_count_for_course
        common = self.profile.get("common", {})
        config = {"target_count": int(common.get("target_count", 100) or 100)}
        courses = self.selected_courses(course_ids)
        self.stats["total"] = len(courses)
        BRIDGE.emit("stats", **self.stats)
        for course in courses:
            BRIDGE.check_cancel()
            BRIDGE.wait_if_paused()
            BRIDGE.emit("course_begin", course_id=course["courseId"], title=course["title"], point_total=0)
            increase_learning_count_for_course(self.chaoxing, course, config)
            self.stats["done"] += 1
            BRIDGE.emit("stats", **self.stats)

    def _notify(self, message):
        try:
            from api.notification import Notification
            _, _, notification_conf = self.build_configs()
            if not notification_conf.get("url"):
                return
            notification = Notification()
            notification.config_set(notification_conf)
            service = notification.get_notification_from_config()
            service.init_notification()
            service.send(f"chaoxing : {message}")
        except Exception as exc:  # noqa: BLE001
            BRIDGE.log("DEBUG", f"通知发送失败: {exc}")

    # ---------------------------------------------------------------- 考试
    def ensure_exam(self):
        if self.chaoxing is None:
            raise RuntimeError("尚未登录")
        if getattr(self, "exam_client", None) is None:
            from exam import ExamClient
            self.exam_client = ExamClient(self.chaoxing)
        return self.exam_client

    def cmd_exams(self, args):
        client = self.ensure_exam()
        wanted = args.get("course_ids") or []
        courses = self.selected_courses(wanted)
        if not courses:
            raise RuntimeError("请先刷新课程列表")
        result = {}
        errors = {}
        for course in courses:
            if wanted and course["courseId"] not in wanted:
                continue
            BRIDGE.log("INFO", f"读取考试列表: {course['title']}")
            BRIDGE.emit("state", phase="fetching_exams", stats=self.stats)
            try:
                result[course["courseId"]] = client.list_exams(course)
            except Exception as exc:  # noqa: BLE001
                errors[course["courseId"]] = f"{type(exc).__name__}: {exc}"
                BRIDGE.log("ERROR", f"考试列表失败 {course['title']}: {exc}")
        BRIDGE.emit("state", phase="ready", stats=self.stats)
        return {"exams": result, "errors": errors}

    def cmd_exam_open(self, args):
        client = self.ensure_exam()
        course = self.course_match(args.get("course_id"))
        if course is None:
            raise RuntimeError("课程不存在，请先刷新课程")
        exam_id = str(args.get("exam_id"))
        session_id = f"{args.get('course_id')}:{exam_id}"
        try:
            state, page = client.start(course, exam_id,
                                       validate=args.get("validate") or "",
                                       signcode=args.get("signcode") or "",
                                       retake=bool(args.get("retake")),
                                       enc_override=args.get("enc") or "")
        except Exception as exc:  # noqa: BLE001
            from exam import NeedManual
            if isinstance(exc, NeedManual):
                return {"need_manual": {"kind": exc.kind, "message": exc.message,
                                        "data": exc.data}}
            raise
        self.exam_sessions[session_id] = {
            "state": state,
            "page": page,
            "statuses": {},
            "auto_stop": threading.Event(),
            "auto_running": False,
        }
        BRIDGE.log("INFO", f"进入考试 {exam_id}，共 {state['total']} 题，剩余 {state['rt']} 秒")
        return {"session_id": session_id, "question": self._exam_question(state, page, 1),
                "total": state.get("total") or 0, "statuses": {}}

    def _exam_question(self, state, page, index=None):
        if index is not None:
            state["index"] = int(index)
        else:
            state["index"] = state.get("index", 0) + 1
        total = state.get("total") or page.get("total") or 0
        if total:
            state["index"] = min(state["index"], int(total))
        return {
            "index": state["index"],
            "total": total,
            "qid": page.get("qid"),
            "type": page.get("qtype"),
            "type_name": page.get("type_name"),
            "stem": page.get("stem"),
            "options": page.get("options"),
            "remain": page.get("remainTime") or state.get("rt"),
            "manual_hints": page.get("manual_hints") or [],
            "saved_answer": page.get("saved_answer") or "",
        }

    def _exam_session(self, session_id):
        session = self.exam_sessions.get(str(session_id))
        if session is None:
            raise RuntimeError("考试会话不存在，请重新进入考试")
        return session

    def _exam_payload(self, session):
        state = session["state"]
        return {"index": state.get("index", 0),
                "total": state.get("total") or 0,
                "statuses": dict(session.get("statuses") or {})}

    def _format_exam_answer(self, suggestion, page):
        values = suggestion.get("values") or []
        qtype = suggestion.get("qtype") or ""
        if qtype == "multiple":
            return "".join(sorted(str(v) for v in values))
        if values:
            return str(values[0])
        return ""

    def cmd_exam_goto(self, args):
        client = self.ensure_exam()
        session = self._exam_session(args.get("session_id"))
        state = session["state"]
        total = int(state.get("total") or 0)
        target = int(args.get("index") or 1)
        if total and not (1 <= target <= total):
            raise RuntimeError(f"题号超出范围：1~{total}")
        page = client.fetch_at(state, target)
        if page is None:
            raise RuntimeError(f"第 {target} 题拉取失败（平台可能不允许回退到该题）")
        session["page"] = page
        BRIDGE.log("INFO", f"跳到第 {target} 题")
        return {"question": self._exam_question(state, page, target),
                **self._exam_payload(session)}

    def cmd_exam_answer(self, args):
        client = self.ensure_exam()
        session = self._exam_session(args.get("session_id"))
        state, page = session["state"], session["page"]
        index = state.get("index", 1)
        answer = args.get("answer")
        if answer is not None:
            payload = client.save(state, page, answer, temp_save=True)
            if payload.get("status") != "success":
                message = str(payload.get("msg") or payload.get("status") or "保存失败")
                return {"saved": False, "message": message, "fatal":
                        ("时间已用完" in message or "已提交" in message),
                        **self._exam_payload(session)}
            state["saved"] = state.get("saved", 0) + 1
            session["statuses"][index] = "answered"
            BRIDGE.log("INFO", f"第 {index} 题已保存（剩余 {state['rt']} 秒）")

        if not args.get("next", True):
            return {"saved": True, "question": None, **self._exam_payload(session)}

        total = int(state.get("total") or 0)
        if total and index >= total:
            return {"saved": True, "finished": True, **self._exam_payload(session)}
        time.sleep(0.8)
        next_page = client.fetch_at(state, index + 1)
        if next_page is None:
            return {"saved": True, "finished": bool(total),
                    "message": "下一题拉取失败", **self._exam_payload(session)}
        session["page"] = next_page
        return {"saved": True, "question": self._exam_question(state, next_page, index + 1),
                **self._exam_payload(session)}

    # ---------------------------------------------------------------- 自动答题
    def cmd_exam_auto(self, args):
        session = self._exam_session(args.get("session_id"))
        if session.get("auto_running"):
            raise RuntimeError("自动答题已在运行")
        session["auto_running"] = True
        session["auto_stop"] = threading.Event()
        threading.Thread(target=self._exam_auto_worker,
                         args=(str(args.get("session_id")), session, args),
                         daemon=True).start()
        return {"started": True}

    def cmd_exam_auto_stop(self, args):
        session = self._exam_session(args.get("session_id"))
        session["auto_stop"].set()
        return {"stopped": True}

    def _exam_auto_worker(self, session_id, session, args):
        client = self.ensure_exam()
        state = session["state"]
        stop = session["auto_stop"]
        delay = max(0.5, float(args.get("delay") or 3))
        submit_when_done = bool(args.get("submit"))
        BRIDGE.log("INFO", f"开始自动答题：间隔 {delay:.1f} 秒，"
                           + ("答完自动交卷" if submit_when_done else "答完等待手动交卷"))
        try:
            while not stop.is_set():
                page = session["page"]
                index = state.get("index", 1)
                total = int(state.get("total") or 0)
                suggestion = self._suggest_exam_answer(page)
                answer = self._format_exam_answer(suggestion, page)
                if answer:
                    payload = client.save(state, page, answer, temp_save=True)
                    if str(payload.get("status")) != "success":
                        message = str(payload.get("msg") or payload.get("status"))
                        BRIDGE.log("WARNING", f"第 {index} 题保存失败：{message}")
                        session["statuses"][index] = "failed"
                        BRIDGE.emit("exam_auto", index=index, total=total,
                                    status="failed", answer=answer,
                                    message=message,
                                    statuses=dict(session["statuses"]))
                        break
                    session["statuses"][index] = "answered"
                    BRIDGE.log("INFO", f"自动答题 {index}/{total}：{answer}")
                else:
                    session["statuses"][index] = "skipped"
                    BRIDGE.log("WARNING", f"第 {index} 题没有拿到答案，留空")
                BRIDGE.emit("exam_auto", index=index, total=total,
                            status=session["statuses"][index], answer=answer,
                            source=suggestion.get("source", ""),
                            statuses=dict(session["statuses"]))
                if total and index >= total:
                    break
                if stop.wait(delay):
                    break
                next_page = client.fetch_at(state, index + 1)
                if next_page is None:
                    BRIDGE.log("WARNING", "下一题拉取失败，自动答题结束")
                    break
                session["page"] = next_page
                question = self._exam_question(state, next_page, index + 1)
                BRIDGE.emit("exam_question", question=question,
                            statuses=dict(session["statuses"]))
            if stop.is_set():
                BRIDGE.emit("exam_auto_done", stopped=True, submitted=False,
                            statuses=dict(session["statuses"]))
                return
            submitted = False
            if submit_when_done:
                result = client.submit(state, session["page"])
                submitted = bool(result.get("ok"))
                BRIDGE.log("INFO" if submitted else "WARNING",
                           "自动交卷成功" if submitted
                           else f"自动交卷失败：{result.get('message')}")
            BRIDGE.emit("exam_auto_done", stopped=False, submitted=submitted,
                        statuses=dict(session["statuses"]))
        except Exception as exc:  # noqa: BLE001
            BRIDGE.log("ERROR", f"自动答题异常：{type(exc).__name__}: {exc}")
            BRIDGE.emit("exam_auto_done", stopped=True, submitted=False,
                        error=str(exc), statuses=dict(session["statuses"]))
        finally:
            session["auto_running"] = False

    def cmd_exam_submit(self, args):
        client = self.ensure_exam()
        session = self._exam_session(args.get("session_id"))
        state, page = session["state"], session["page"]
        answer = args.get("answer")
        if answer is not None:
            client.save(state, page, answer, temp_save=True)
        result = client.submit(state, page)
        if result["ok"]:
            BRIDGE.log("INFO", "考试已交卷")
        else:
            BRIDGE.log("WARNING", f"交卷未成功: {result['message']}")
        self.exam_sessions.pop(str(args.get("session_id")), None)
        return result

    def cmd_exam_suggest(self, args):
        session = self._exam_session(args.get("session_id"))
        page = session["page"]
        suggestion = self._suggest_exam_answer(page)
        return suggestion

    def cmd_import_cookies(self, args):
        """把内置验证浏览器里的登录 cookie 导入内核会话。"""
        core = self.import_core()
        from api.base import SessionManager
        session = SessionManager.get_session()
        cookies = args.get("cookies") or []
        added = 0
        for cookie in cookies:
            name = cookie.get("name")
            value = cookie.get("value")
            if not name or value is None:
                continue
            domain = cookie.get("domain") or ".chaoxing.com"
            path = cookie.get("path") or "/"
            try:
                session.cookies.set(name, value, domain=domain, path=path)
            except Exception:  # noqa: BLE001
                try:
                    session.cookies.set(name, value)
                except Exception:
                    continue
            added += 1
        try:
            from api.cookies import save_cookies
            save_cookies(session)
        except Exception:
            pass
        BRIDGE.log("INFO", f"已从验证窗口导入 {added} 条 cookie")
        if added:
            try:
                self.chaoxing.account.isSuccess = True
            except Exception:
                pass
        return {"count": added}

    def _suggest_exam_answer(self, page):
        """用题库链给出建议答案：返回选项 value 列表（判断题 true/false）。"""
        if self.tiku is None:
            return {"values": [], "source": "", "message": "题库未初始化"}
        info = self.tiku_info()
        source = (f"{info['name']} · {info['model']}" if info.get("model") else info.get("name")) or "题库"
        type_name = (page.get("type_name") or "").lower()
        options = page.get("options") or []
        if "判断" in type_name:
            qtype = "judgement"
        elif "多选" in type_name:
            qtype = "multiple"
        elif "单选" in type_name or "选择" in type_name:
            qtype = "single"
        else:
            qtype = "completion"

        option_text = "\n".join(f"{opt['value']}. {opt['text']}" for opt in options)
        q_info = {
            "id": page.get("qid"),
            "title": page.get("stem") or "",
            "type": qtype,
            "options": option_text,
        }
        try:
            answer = self.tiku.query(q_info)
        except Exception as exc:  # noqa: BLE001
            return {"values": [], "source": source,
                    "message": f"题库查询异常: {exc}"}
        if not answer:
            return {"values": [], "source": source,
                    "message": "题库未给出答案"}
        answer = str(answer).strip()
        values = []
        if qtype == "judgement":
            truth = self.tiku.judgement_select(answer)
            values = [opt["value"] for opt in options
                      if str(opt["value"]).lower() == ("true" if truth else "false")][:1]
            if not values:
                values = ["true" if truth else "false"]
        elif qtype in ("single", "multiple"):
            letters = re.findall(r"[A-Za-z]", answer.upper())
            for opt in options:
                value = str(opt["value"])
                if value.upper() in letters:
                    values.append(value)
            if not values:
                for opt in options:
                    if opt["text"] and opt["text"][:6] in answer:
                        values.append(opt["value"])
        else:
            values = [answer]
        return {"values": values, "raw": answer, "source": source,
                "qtype": qtype}

    def cmd_exam_result(self, args):
        client = self.ensure_exam()
        course = self.course_match(args.get("course_id"))
        if course is None:
            raise RuntimeError("课程不存在")
        return client.result(course, {"exam_id": args.get("exam_id"),
                                      "relation_id": args.get("relation_id")})

    def cmd_reload_tiku(self, _args):
        """设置里改了题库/模型后热更新，不用重新登录。"""
        if self.chaoxing is None:
            raise RuntimeError("尚未登录")
        self.profile = self._load_profile()
        common, tiku_conf, _ = self.build_configs()
        from api.answer import Tiku
        tiku = Tiku.get_tiku_from_config(tiku_conf, config_path=self.config_ini_path())
        tiku.init_tiku()
        self.tiku = tiku
        self.chaoxing.tiku = tiku
        info = self.tiku_info()
        BRIDGE.log("INFO", f"题库已切换: {info['name']}"
                           + (f" · 模型 {info['model']}" if info["model"] else ""))
        BRIDGE.emit("tiku", **info)
        return info

    def cmd_check_model(self, _args):
        if self.tiku is None:
            raise RuntimeError("题库尚未初始化")
        checker = getattr(self.tiku, "check_llm_connection", None)
        if checker is None:
            return {"ok": False, "message": "当前题库不支持连接检查"}
        ok = bool(checker())
        return {"ok": ok, "message": "连接正常" if ok else "连接失败，详见日志",
                **self.tiku_info()}

    # ---------------------------------------------------------------- 快照
    def cmd_snapshot(self, _args):
        return {
            "phase": self.phase,
            "user": self.user_name,
            "courses": self.courses,
            "chapters": {k: v for k, v in self.points.items()},
            "stats": self.stats,
        }

    def cmd_state(self, _args):
        return {"phase": self.phase, "stats": self.stats, "user": self.user_name}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workdir", required=True)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--port", type=int, default=0,
                        help="监听本机端口与界面通信；0 表示退回标准输入输出")
    args = parser.parse_args()

    os.makedirs(args.workdir, exist_ok=True)
    boot_log = os.path.join(args.workdir, "agent_boot.log")

    def boot(message):
        try:
            with open(boot_log, "a", encoding="utf-8") as handle:
                handle.write(f"{time.strftime('%H:%M:%S')} {message}\n")
        except Exception:
            pass

    try:
        boot(f"start frozen={getattr(sys, 'frozen', False)} port={args.port} argv={sys.argv}")
        if args.port:
            boot("listening")
            BRIDGE.attach_socket(args.port)
            boot("client connected")
        agent = KernelAgent(args.workdir, args.profile)
        boot("agent ready")

        BRIDGE.emit("ready", pid=os.getpid(), workdir=agent.workdir, port=args.port)
        boot("ready emitted")
    except BaseException as exc:  # noqa: BLE001
        boot(f"crash before loop: {type(exc).__name__}: {exc}")
        try:
            with open(boot_log, "a", encoding="utf-8") as handle:
                handle.write(traceback.format_exc())
        except Exception:
            pass
        raise

    handlers = {
        "ping": agent.cmd_ping,
        "login": agent.cmd_login,
        "courses": agent.cmd_courses,
        "chapters": agent.cmd_chapters,
        "start": agent.cmd_start,
        "exams": agent.cmd_exams,
        "exam_open": agent.cmd_exam_open,
        "exam_goto": agent.cmd_exam_goto,
        "exam_answer": agent.cmd_exam_answer,
        "exam_auto": agent.cmd_exam_auto,
        "exam_auto_stop": agent.cmd_exam_auto_stop,
        "exam_submit": agent.cmd_exam_submit,
        "exam_suggest": agent.cmd_exam_suggest,
        "exam_result": agent.cmd_exam_result,
        "reload_tiku": agent.cmd_reload_tiku,
        "check_model": agent.cmd_check_model,
        "import_cookies": agent.cmd_import_cookies,
        "snapshot": agent.cmd_snapshot,
        "state": agent.cmd_state,
    }

    def run_async(rid, handler, c_args):
        try:
            data = handler(c_args or {})
            BRIDGE.reply(rid, True, data)
        except Cancelled:
            BRIDGE.reply(rid, False, error="cancelled")
        except Exception as exc:  # noqa: BLE001
            BRIDGE.log("ERROR", f"{type(exc).__name__}: {exc}")
            BRIDGE.reply(rid, False, error=f"{type(exc).__name__}: {exc}")

    while True:
        line = BRIDGE._rfile.readline()
        if not line:
            break
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            BRIDGE.log("ERROR", f"无法解析的命令: {line[:200]}")
            continue

        rid = msg.get("id")
        cmd = msg.get("cmd")
        c_args = msg.get("args") or {}

        if cmd == "shutdown":
            BRIDGE.reply(rid, True, {"bye": True})
            break
        if cmd == "pause":
            BRIDGE.pause.clear()
            BRIDGE.emit("state", phase="paused", stats=agent.stats)
            BRIDGE.reply(rid, True, {"paused": True})
            continue
        if cmd == "resume":
            BRIDGE.pause.set()
            BRIDGE.emit("state", phase="running", stats=agent.stats)
            BRIDGE.reply(rid, True, {"resumed": True})
            continue
        if cmd == "stop":
            BRIDGE.cancel.set()
            BRIDGE.pause.set()
            BRIDGE.emit("state", phase="stopping", stats=agent.stats)
            BRIDGE.reply(rid, True, {"stopping": True})
            continue
        if cmd == "input":
            BRIDGE.deliver_input(c_args.get("value", ""))
            BRIDGE.reply(rid, True, {})
            continue
        if cmd == "answer":
            BRIDGE.deliver_answers(c_args.get("token"), c_args.get("answers") or [])
            BRIDGE.reply(rid, True, {})
            continue
        if cmd == "update_profile":
            agent.profile = c_args.get("profile") or agent.profile
            BRIDGE.reply(rid, True, {"updated": True})
            continue

        handler = handlers.get(cmd)
        if handler is None:
            BRIDGE.reply(rid, False, error=f"未知命令: {cmd}")
            continue

        threading.Thread(target=run_async, args=(rid, handler, c_args), daemon=True).start()

    BRIDGE.shutting_down = True
    BRIDGE.cancel.set()
    BRIDGE.pause.set()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass

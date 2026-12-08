# -*- coding: utf-8 -*-
"""任务状态机：把内核事件沉淀成 UI 可以直接渲染的状态。"""

import json
import os
import shutil
import time
from collections import deque
from dataclasses import dataclass, field

from . import paths, profile as profile_mod

SNAPSHOT_NAME = "snapshot.json"

PHASE_LABEL = {
    "offline": "未连接",
    "starting": "启动中",
    "idle": "待登录",
    "initializing": "初始化",
    "logged_in": "已登录",
    "fetching_courses": "取课程",
    "fetching_chapters": "取章节",
    "ready": "就绪",
    "running": "学习中",
    "paused": "已暂停",
    "stopping": "停止中",
    "stopped": "已停止",
    "finished": "已完成",
    "error": "出错",
}

PHASE_COLOR = {
    "offline": "#8b8b8b",
    "starting": "#c08a12",
    "idle": "#c08a12",
    "initializing": "#c08a12",
    "logged_in": "#1f7a3f",
    "fetching_courses": "#2a6fb0",
    "fetching_chapters": "#2a6fb0",
    "ready": "#1f7a3f",
    "running": "#1f7a3f",
    "paused": "#a85c00",
    "stopping": "#a85c00",
    "stopped": "#8b8b8b",
    "finished": "#1565c0",
    "error": "#b3261e",
}

POINT_STATUS_LABEL = {
    "pending": "未开始",
    "running": "进行中",
    "success": "已完成",
    "failed": "失败",
    "not_open": "未开放",
    "skipped": "跳过",
}

LOG_LEVEL_ORDER = {"TRACE": 5, "DEBUG": 10, "SUCCESS": 25, "INFO": 20,
                   "OUT": 20, "WARNING": 30, "ERR": 40, "ERROR": 40, "CRITICAL": 50}


@dataclass
class Task:
    name: str
    profile: dict
    phase: str = "offline"
    user: str = ""
    courses: list = field(default_factory=list)
    chapters: dict = field(default_factory=dict)      # courseId -> [point]
    status: dict = field(default_factory=dict)        # (courseId, point_id) -> "success"...
    stats: dict = field(default_factory=lambda: {"done": 0, "failed": 0, "skipped": 0,
                                                 "total": 0, "not_open": 0})
    logs: deque = field(default_factory=lambda: deque(maxlen=4000))
    video: dict = field(default_factory=dict)
    current_job: str = ""
    last_tick: str = ""
    running_courses: set = field(default_factory=set)
    client: object = None
    busy: str = ""
    started_at: float = 0.0
    finished_at: float = 0.0
    last_error: str = ""
    exams: dict = field(default_factory=dict)        # courseId -> [exam]
    exam_errors: dict = field(default_factory=dict)
    exam_open: dict = field(default_factory=dict)    # 当前打开的考试会话
    exam_status: str = ""
    tiku_name: str = ""
    tiku_model: str = ""
    tiku_thinking: bool = False
    tiku_submit: bool = False
    snapshot_at: float = 0.0

    # ------------------------------------------------------------------ 计算
    def point_key(self, course_id, point_id):
        return (str(course_id), str(point_id))

    def set_courses(self, courses):
        """课程列表去重（同一 courseId+clazzId 只保留一次，避免树节点 iid 冲突）。"""
        result = []
        seen = set()
        for course in courses or []:
            key = (str(course.get("courseId")), str(course.get("clazzId")))
            if key in seen:
                continue
            seen.add(key)
            result.append(course)
        self.courses = result
        return result

    def course_match(self, course_id, clazz_id=None):
        for course in self.courses:
            if str(course.get("courseId")) != str(course_id):
                continue
            if clazz_id is not None and str(course.get("clazzId")) != str(clazz_id):
                continue
            return course
        return None

    def point_status(self, course_id, point_id):
        return self.status.get(self.point_key(course_id, point_id), "pending")

    def course_points(self, course_id):
        return self.chapters.get(str(course_id)) or self.chapters.get(course_id) or []

    def course_stats(self, course_id):
        points = self.course_points(course_id)
        total = len(points)
        done = 0
        for point in points:
            if point.get("has_finished"):
                done += 1
            elif self.point_status(course_id, point.get("id")) == "success":
                done += 1
        percent = int(done * 100 / total) if total else 0
        return done, total, percent

    def course_status_text(self, course_id):
        points = self.course_points(course_id)
        if not points:
            return "未加载章节"
        statuses = [self.point_status(course_id, p.get("id")) for p in points]
        if "running" in statuses:
            current = next(p for p in points
                           if self.point_status(course_id, p.get("id")) == "running")
            return f"学习中: {current.get('title', '')[:24]}"
        done, total, percent = self.course_stats(course_id)
        if done >= total:
            return "已完成"
        failed = sum(1 for s in statuses if s == "failed")
        if failed:
            return f"失败 {failed} 个章节"
        return f"{done}/{total} 章节"

    def overall(self):
        courses = self.courses
        total_points = done_points = 0
        for course in courses:
            done, total, _ = self.course_stats(course["courseId"])
            done_points += done
            total_points += total
        percent = int(done_points * 100 / total_points) if total_points else 0
        return {
            "courses": len(courses),
            "points_total": total_points,
            "points_done": done_points,
            "percent": percent,
        }

    def is_running(self):
        return self.phase in ("running", "paused", "stopping")

    def elapsed(self):
        if not self.started_at:
            return "—"
        end = self.finished_at or time.time()
        seconds = max(0, int(end - self.started_at))
        hours, rem = divmod(seconds, 3600)
        minutes, secs = divmod(rem, 60)
        if hours:
            return f"{hours}:{minutes:02}:{secs:02}"
        return f"{minutes:02}:{secs:02}"

    # ------------------------------------------------------------------ 事件
    def add_log(self, level, msg):
        level = str(level)
        for line in str(msg).splitlines():
            if line.strip():
                self.logs.append((time.time(), level, line))

    def reset_runtime(self):
        self.courses = []
        self.chapters = {}
        self.status = {}
        self.stats = {"done": 0, "failed": 0, "skipped": 0, "total": 0, "not_open": 0}
        self.video = {}
        self.current_job = ""
        self.running_courses = set()
        self.user = ""
        self.phase = "idle"
        self.started_at = 0.0
        self.finished_at = 0.0
        self.last_error = ""
        self.exams = {}
        self.exam_errors = {}
        self.exam_open = {}
        self.exam_status = ""

    def reset_for_connect(self):
        """重新连接内核时只重置运行态，保留上次同步的课程/章节快照，避免界面瞬间清空。"""
        self.phase = "starting"
        self.busy = ""
        self.current_job = ""
        self.video = {}
        self.last_error = ""
        self._shown_error = None

    def begin_run(self):
        """开始新一轮学习：保留课程/章节结构，重置运行态。"""
        self.status = {}
        for points in self.chapters.values():
            for point in points:
                point.pop("_live", None)
        self.stats = {"done": 0, "failed": 0, "skipped": 0, "total": 0, "not_open": 0}
        self.video = {}
        self.current_job = ""
        self.running_courses = set()
        self.started_at = time.time()
        self.finished_at = 0.0
        self.last_error = ""

    def handle_event(self, ev, data):
        if ev == "ready":
            self.phase = "idle"
        elif ev == "log":
            self.add_log(data.get("level", "INFO"), data.get("msg", ""))
        elif ev == "state":
            phase = data.get("phase")
            if phase:
                if phase in ("running",) and not self.started_at:
                    self.started_at = time.time()
                self.phase = phase
            if data.get("user") is not None:
                self.user = data.get("user") or self.user
            if data.get("stats"):
                self.stats = data.get("stats")
            if data.get("message"):
                self.last_error = data.get("message")
            if phase in ("finished", "stopped", "error"):
                self.finished_at = time.time()
                self.current_job = ""
        elif ev == "stats":
            self.stats = {k: data.get(k, self.stats.get(k, 0)) for k in
                          ("done", "failed", "skipped", "total", "not_open")}
        elif ev == "chapters":
            self.chapters[str(data.get("course_id"))] = data.get("points") or []
        elif ev == "chapter":
            key = self.point_key(data.get("course_id"), data.get("point_id"))
            self.status[key] = data.get("status", "pending")
            if data.get("status") == "success":
                for point in self.course_points(data.get("course_id")):
                    if str(point.get("id")) == str(data.get("point_id")):
                        point["has_finished"] = True
        elif ev == "course_begin":
            self.running_courses.add(str(data.get("course_id")))
        elif ev == "progress":
            self.video = {"label": data.get("label", ""), "cur": data.get("cur", 0),
                          "total": data.get("total", 0) or 0}
        elif ev == "job":
            self.current_job = data.get("title") or ""
        elif ev == "tick":
            self.last_tick = data.get("text", "")
        elif ev == "ask":
            pass  # 由 App 弹窗处理
        elif ev == "tiku":
            self.tiku_name = data.get("name") or ""
            self.tiku_model = data.get("model") or ""
            self.tiku_thinking = bool(data.get("thinking"))
            self.tiku_submit = bool(data.get("submit"))
        elif ev == "input":
            pass  # 由 App 弹窗处理
        elif ev == "agent_exit":
            self.phase = "offline"
            self.client = None
            self.current_job = ""
            self.finished_at = self.finished_at or time.time()
            self.add_log("WARNING", "内核进程已退出")
        elif ev == "raw":
            self.add_log("DEBUG", data.get("text", ""))


class TaskStore:
    def __init__(self):
        self.tasks = {}
        self.order = []

    # ------------------------------------------------------------------ 快照
    @staticmethod
    def snapshot_path(name):
        return os.path.join(paths.task_dir(name), SNAPSHOT_NAME)

    @staticmethod
    def load_snapshot(name):
        path = TaskStore.snapshot_path(name)
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as handle:
                return json.load(handle)
        except Exception:
            return None

    @staticmethod
    def apply_snapshot(task, data):
        if not isinstance(data, dict):
            return
        task.user = data.get("user") or task.user
        courses = data.get("courses")
        if isinstance(courses, list) and courses:
            task.courses = courses
        chapters = data.get("chapters")
        if isinstance(chapters, dict) and chapters:
            task.chapters = {str(key): value for key, value in chapters.items()}
        status = {}
        for key, value in (data.get("status") or {}).items():
            if "|" not in str(key):
                continue
            course_id, point_id = str(key).split("|", 1)
            status[(course_id, point_id)] = value
        if status:
            task.status = status
        if isinstance(data.get("stats"), dict):
            task.stats = data["stats"]
        task.snapshot_at = float(data.get("saved_at") or 0)
        for points in task.chapters.values():
            for point in points:
                point.setdefault("has_finished", False)

    @staticmethod
    def save_snapshot(task):
        if task is None:
            return None
        data = {
            "user": task.user,
            "courses": task.courses,
            "chapters": task.chapters,
            "status": {f"{cid}|{pid}": value for (cid, pid), value in task.status.items()},
            "stats": task.stats,
            "saved_at": time.time(),
        }
        path = TaskStore.snapshot_path(task.name)
        try:
            os.makedirs(paths.task_dir(task.name), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False)
            task.snapshot_at = data["saved_at"]
            return path
        except Exception:
            return None

    # ------------------------------------------------------------------ 磁盘
    def scan(self):
        paths.ensure_dirs()
        names = []
        for item in os.listdir(paths.ROAMING_DIR):
            folder = os.path.join(paths.ROAMING_DIR, item)
            if not os.path.isdir(folder):
                continue
            names.append(item)
        names.sort(key=str.lower)
        self.order = names
        for name in names:
            if name not in self.tasks:
                prof = profile_mod.load_profile(name)
                if not profile_mod.has_profile(name):
                    migrated, ok = profile_mod.migrate_from_ini(name)
                    if ok:
                        profile_mod.save_profile(name, migrated)
                        prof = migrated
                task = Task(name=name, profile=prof)
                snapshot = self.load_snapshot(name)
                if snapshot:
                    self.apply_snapshot(task, snapshot)
                self.tasks[name] = task
            else:
                self.tasks[name].profile = profile_mod.load_profile(name)
        for name in list(self.tasks):
            if name not in names:
                self.tasks.pop(name, None)
        return self.order

    def create(self, name, template=None):
        name = name.strip()
        if not name:
            raise ValueError("任务名称不能为空")
        if os.path.exists(paths.task_dir(name)):
            raise ValueError("同名任务已存在")
        os.makedirs(paths.task_dir(name), exist_ok=True)
        prof = profile_mod.normalize(template) if template else profile_mod.default_profile()
        profile_mod.save_profile(name, prof)
        task = Task(name=name, profile=prof)
        self.tasks[name] = task
        if name not in self.order:
            self.order.append(name)
        return task

    def duplicate(self, src_name, dst_name):
        src = self.get(src_name)
        if src is None:
            raise ValueError("源任务不存在")
        dst_name = dst_name.strip()
        if not dst_name:
            raise ValueError("新任务名称不能为空")
        if os.path.exists(paths.task_dir(dst_name)):
            raise ValueError("同名任务已存在")
        shutil.copytree(paths.task_dir(src_name), paths.task_dir(dst_name))
        shutil.rmtree(os.path.join(paths.task_dir(dst_name), "__pycache__"), ignore_errors=True)
        for leftover in ("cookies.txt", "chaoxing.log", "cache.json"):
            try:
                os.remove(os.path.join(paths.task_dir(dst_name), leftover))
            except OSError:
                pass
        prof = profile_mod.load_profile(dst_name)
        profile_mod.save_profile(dst_name, prof)
        task = Task(name=dst_name, profile=prof)
        self.tasks[dst_name] = task
        self.order.append(dst_name)
        return task

    def delete(self, name):
        task = self.get(name)
        if task and task.client:
            try:
                task.client.close()
            except Exception:
                pass
        shutil.rmtree(paths.task_dir(name), ignore_errors=True)
        self.tasks.pop(name, None)
        if name in self.order:
            self.order.remove(name)

    def get(self, name):
        return self.tasks.get(name)

    def save(self, name):
        task = self.get(name)
        if task is None:
            return
        task.profile = profile_mod.save_profile(name, task.profile)
        if task.client and task.client.is_alive():
            task.client.push_profile(profile_mod.to_core_profile(task.profile))

    def apply_profile_parts(self, source_profile, parts, include_account=False,
                            touch_running=True):
        """把 source 的题库/学习参数/通知应用到所有任务，返回被更新的任务名。"""
        updated = []
        for name, task in self.tasks.items():
            merged = profile_mod.merge_into(task.profile, source_profile, parts,
                                            include_account=include_account)
            task.profile = profile_mod.save_profile(name, merged)
            updated.append(name)
            if touch_running and task.client and task.client.is_alive():
                task.client.push_profile(profile_mod.to_core_profile(task.profile))
                task.client.send("reload_tiku", {})
        return updated

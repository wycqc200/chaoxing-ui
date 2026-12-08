# -*- coding: utf-8 -*-
"""内核进程客户端：命令/事件走本机 TCP，全异步，不阻塞 Tk 主线程。

为什么不用标准输入输出：打包成 windowed exe 后子进程没有可靠的 stdio，
本机回环 socket 在开发模式和 exe 模式下行为一致。
"""

import json
import os
import socket
import subprocess
import threading
import time

from . import paths


def _free_port():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class AgentClient:
    def __init__(self, task_name, on_event=None, on_exit=None):
        self.task_name = task_name
        self.workdir = paths.task_dir(task_name)
        self.profile_path = paths.profile_path(task_name)
        self.on_event = on_event or (lambda event: None)
        self.on_exit = on_exit or (lambda code: None)

        self._proc = None
        self._sock = None
        self._rfile = None
        self._lock = threading.Lock()
        self._send_lock = threading.Lock()
        self._pending = {}
        self._next_id = 0
        self._threads = []
        self.ready = threading.Event()
        self.closed = False
        self.port = None
        self.cwd = None

    # ------------------------------------------------------------------ 生命周期
    def start(self, timeout=60):
        if self._proc and self._proc.poll() is None and self._sock is not None:
            return True
        os.makedirs(self.workdir, exist_ok=True)
        self.port = _free_port()
        cmd = paths.agent_command(self.workdir, self.profile_path, self.port)

        flags = 0
        if os.name == "nt":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        self._proc = subprocess.Popen(
            cmd, cwd=self.workdir, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            creationflags=flags, env=env,
        )
        self.closed = False
        self.ready.clear()

        deadline = time.time() + timeout
        sock = None
        while time.time() < deadline:
            if self._proc.poll() is not None:
                break
            try:
                sock = socket.create_connection(("127.0.0.1", self.port), timeout=1.0)
                break
            except OSError:
                time.sleep(0.15)
        if sock is None:
            self._collect_stderr()
            return False

        sock.settimeout(None)
        self._sock = sock
        self._rfile = sock.makefile("r", encoding="utf-8", errors="replace", newline="\n")

        for target in (self._read_events, self._read_stderr):
            thread = threading.Thread(target=target, daemon=True)
            thread.start()
            self._threads.append(thread)
        return self.ready.wait(30)

    def _collect_stderr(self):
        try:
            if self._proc and self._proc.stderr:
                text = self._proc.stderr.read()
                if text:
                    self.on_event({"ev": "log",
                                   "data": {"level": "ERR", "msg": text.decode(
                                       "utf-8", "replace")[:2000]}})
        except Exception:
            pass

    def is_alive(self):
        return (bool(self._proc) and self._proc.poll() is None
                and self._sock is not None)

    def close(self, force=True):
        self.closed = True
        if not self._proc:
            return
        if self._proc.poll() is not None:
            return
        try:
            self.send("shutdown")
        except Exception:
            pass
        deadline = time.time() + 3
        while time.time() < deadline and self._proc.poll() is None:
            time.sleep(0.05)
        try:
            if self._sock:
                self._sock.close()
        except Exception:
            pass
        if self._proc.poll() is None and force:
            try:
                self._proc.kill()
            except Exception:
                pass

    # ------------------------------------------------------------------ 收发
    def _read_events(self):
        rfile = self._rfile
        while True:
            try:
                line = rfile.readline()
            except (OSError, ValueError):
                break
            if not line:
                break
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except Exception:
                self.on_event({"ev": "raw", "data": {"text": line}})
                continue
            if msg.get("type") == "reply":
                rid = msg.get("id")
                with self._lock:
                    cb = self._pending.pop(rid, None)
                if cb:
                    try:
                        cb(msg.get("ok", False), msg.get("data"), msg.get("error"))
                    except Exception:
                        pass
                continue
            if msg.get("type") == "event":
                ev = msg.get("ev")
                data = msg.get("data") or {}
                if ev == "ready":
                    self.cwd = data.get("workdir")
                    self.ready.set()
                self.on_event({"ev": ev, "data": data})
        code = self._proc.poll() if self._proc else None
        if not self.closed:
            self.on_event({"ev": "agent_exit", "data": {"code": code}})
            self.on_exit(code)

    def _read_stderr(self):
        stream = self._proc.stderr if self._proc else None
        if stream is None:
            return
        try:
            for line in iter(stream.readline, b""):
                if isinstance(line, bytes):
                    line = line.decode("utf-8", "replace")
                text = line.rstrip()
                if text:
                    self.on_event({"ev": "log", "data": {"level": "ERR", "msg": text}})
        except Exception:
            pass

    def send(self, cmd, args=None, callback=None):
        if not self.is_alive():
            if callback:
                callback(False, None, "内核进程未运行")
            return -1
        with self._lock:
            self._next_id += 1
            rid = self._next_id
            self._pending[rid] = callback
        payload = {"id": rid, "cmd": cmd, "args": args or {}}
        data = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        try:
            with self._send_lock:
                self._sock.sendall(data)
        except OSError as exc:
            with self._lock:
                self._pending.pop(rid, None)
            if callback:
                callback(False, None, f"发送失败: {exc}")
            return -1
        return rid

    def call(self, cmd, args=None, callback=None, timeout=None):
        sentinel = {}

        def _cb(ok, data, error):
            sentinel["ok"], sentinel["data"], sentinel["error"] = ok, data, error
            if callback:
                callback(ok, data, error)

        self.send(cmd, args, _cb if timeout is None else callback)
        return sentinel

    # ------------------------------------------------------------------ 语义封装
    def login(self, callback=None):
        return self.send("login", {}, callback)

    def courses(self, callback=None):
        return self.send("courses", {}, callback)

    def chapters(self, course_ids=None, callback=None):
        return self.send("chapters", {"course_ids": course_ids or []}, callback)

    def start_run(self, course_ids, mode="study", callback=None):
        return self.send("start", {"course_ids": course_ids, "mode": mode}, callback)

    def pause(self):
        return self.send("pause")

    def resume(self):
        return self.send("resume")

    def stop(self):
        return self.send("stop")

    def push_profile(self, profile):
        return self.send("update_profile", {"profile": profile})

    def answer(self, token, answers):
        return self.send("answer", {"token": token, "answers": answers})

    def submit_input(self, value):
        return self.send("input", {"value": value})

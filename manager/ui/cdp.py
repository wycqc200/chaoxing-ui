# -*- coding: utf-8 -*-
"""极简 Chrome DevTools Protocol 客户端（纯标准库，无第三方依赖）。

用途：把系统 Chrome/Edge 以 app 模式拉起，监听考试页发出的 examcheck 请求，
自动抓取 captchavalidate / _signcode / enc，并把登录 cookie 交回工具。
"""

import base64
import json
import os
import socket
import struct
import threading
import time
import urllib.request
from urllib.parse import urlparse


class CDPError(Exception):
    pass


class WebSocket:
    """RFC6455 最小实现：只处理文本帧、ping/pong、close。"""

    def __init__(self, url, timeout=10):
        parsed = urlparse(url)
        if parsed.scheme != "ws":
            raise CDPError(f"只支持 ws://，收到 {url}")
        host = parsed.hostname
        port = parsed.port or 80
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        self._sock = socket.create_connection((host, port), timeout=timeout)
        self._sock.settimeout(timeout)
        self._lock = threading.Lock()
        key = base64.b64encode(os.urandom(16)).decode()
        request = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "Origin: http://localhost\r\n"
            "\r\n"
        )
        self._sock.sendall(request.encode())
        header = b""
        while b"\r\n\r\n" not in header:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise CDPError("握手失败：连接被关闭")
            header += chunk
        status_line = header.split(b"\r\n", 1)[0].decode("latin-1")
        if "101" not in status_line:
            raise CDPError(f"握手失败：{status_line}")
        self._buffer = header.split(b"\r\n\r\n", 1)[1]

    # ------------------------------------------------------------------ 发送
    def send_text(self, text):
        data = text.encode("utf-8")
        header = bytearray()
        header.append(0x81)  # FIN + text
        mask_bit = 0x80
        length = len(data)
        if length < 126:
            header.append(mask_bit | length)
        elif length < 65536:
            header.append(mask_bit | 126)
            header.extend(struct.pack(">H", length))
        else:
            header.append(mask_bit | 127)
            header.extend(struct.pack(">Q", length))
        mask = os.urandom(4)
        header.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        with self._lock:
            self._sock.sendall(bytes(header) + masked)

    def _read_exact(self, count):
        while len(self._buffer) < count:
            chunk = self._sock.recv(65536)
            if not chunk:
                raise CDPError("连接已关闭")
            self._buffer += chunk
        data, self._buffer = self._buffer[:count], self._buffer[count:]
        return data

    def recv_message(self):
        fragments = []
        opcode = None
        while True:
            head = self._read_exact(2)
            fin = bool(head[0] & 0x80)
            op = head[0] & 0x0F
            masked = bool(head[1] & 0x80)
            length = head[1] & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._read_exact(8))[0]
            mask = self._read_exact(4) if masked else None
            payload = self._read_exact(length) if length else b""
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))

            if op == 0x8:  # close
                raise CDPError("对端关闭连接")
            if op == 0x9:  # ping
                self._send_pong(payload)
                continue
            if op == 0xA:  # pong
                continue
            if op in (0x1, 0x2):
                opcode = op
                fragments = [payload]
            elif op == 0x0:
                fragments.append(payload)
            if fin:
                break
        data = b"".join(fragments)
        return data.decode("utf-8", "replace")

    def _send_pong(self, payload):
        header = bytearray([0x8A])
        length = len(payload)
        header.append(0x80 | length if length < 126 else 0x80 | 126)
        if length >= 126:
            header.extend(struct.pack(">H", length))
        mask = os.urandom(4)
        header.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        with self._lock:
            self._sock.sendall(bytes(header) + masked)

    def close(self):
        try:
            self._sock.close()
        except OSError:
            pass


class CDPSession:
    def __init__(self, ws_url):
        self.ws = WebSocket(ws_url)
        self._id = 0
        self._lock = threading.Lock()
        self._callbacks = {}
        self._event_handlers = {}
        self._closed = False
        self._thread = threading.Thread(target=self._read_loop, daemon=True)
        self._thread.start()

    def send(self, method, params=None, callback=None):
        with self._lock:
            self._id += 1
            msg_id = self._id
            if callback:
                self._callbacks[msg_id] = callback
        self.ws.send_text(json.dumps({"id": msg_id, "method": method,
                                      "params": params or {}}))
        return msg_id

    def on(self, event, handler):
        self._event_handlers.setdefault(event, []).append(handler)

    def _read_loop(self):
        try:
            while not self._closed:
                raw = self.ws.recv_message()
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if "id" in msg and ("result" in msg or "error" in msg):
                    with self._lock:
                        cb = self._callbacks.pop(msg.get("id"), None)
                    if cb:
                        try:
                            cb(msg.get("result"), msg.get("error"))
                        except Exception:
                            pass
                    continue
                method = msg.get("method")
                if method:
                    for handler in list(self._event_handlers.get(method, [])):
                        try:
                            handler(msg.get("params") or {})
                        except Exception:
                            pass
        except Exception:
            self._closed = True

    def close(self):
        self._closed = True
        self.ws.close()


# ---------------------------------------------------------------------- 浏览器
BROWSER_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
]


def find_browser():
    for path in BROWSER_CANDIDATES:
        if path and os.path.exists(path):
            return path
    return None


class BrowserSession:
    """拉起浏览器 app 窗口并连接 CDP。"""

    def __init__(self, url, profile_dir, window=(900, 720, 200, 120), log=None):
        self.url = url
        self.profile_dir = profile_dir
        self.window = window
        self.log = log or (lambda _msg: None)
        self.proc = None
        self.cdp = None
        self.port = None

    def start(self, timeout=25):
        import subprocess
        exe = find_browser()
        if not exe:
            raise CDPError("没有找到 Chrome / Edge，无法打开内置验证页")
        os.makedirs(self.profile_dir, exist_ok=True)
        width, height, x, y = self.window
        args = [
            exe,
            f"--app={self.url}",
            f"--user-data-dir={self.profile_dir}",
            "--remote-debugging-port=0",
            "--remote-allow-origins=*",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=TranslateUI",
            f"--window-size={width},{height}",
            f"--window-position={x},{y}",
        ]
        creation = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.proc = subprocess.Popen(args, creationflags=creation)
        self.log("已启动内置浏览器，等待调试端口 ...")

        port_file = os.path.join(self.profile_dir, "DevToolsActivePort")
        deadline = time.time() + timeout
        while time.time() < deadline:
            if os.path.exists(port_file):
                try:
                    with open(port_file, "r", encoding="utf-8") as handle:
                        lines = [line.strip() for line in handle if line.strip()]
                    if lines:
                        self.port = int(lines[0])
                        break
                except (OSError, ValueError):
                    pass
            if self.proc.poll() is not None:
                raise CDPError("浏览器启动后立即退出")
            time.sleep(0.2)
        if not self.port:
            raise CDPError("读取调试端口超时")

        target = self._wait_page_target(timeout)
        self.cdp = CDPSession(target["webSocketDebuggerUrl"])
        self.log("已连接内置浏览器")
        return self.cdp

    def _wait_page_target(self, timeout):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{self.port}/json", timeout=3) as resp:
                    targets = json.loads(resp.read().decode("utf-8"))
                for item in targets:
                    if item.get("type") == "page":
                        return item
            except Exception:
                pass
            time.sleep(0.2)
        raise CDPError("没有找到可用的页面目标")

    def close(self):
        if self.cdp:
            try:
                self.cdp.close()
            except Exception:
                pass
            self.cdp = None
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=3)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None

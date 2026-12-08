# -*- coding: utf-8 -*-
"""验证窗口：用本机 Chrome/Edge（CDP）承载登录页 / 考试页。

- 登录模式：自动填账号密码、自动点登录；检测到滑块时先尝试自动拖动，
  失败就留给你手动拖；登录成功后把 cookie 交回内核。
- 考试模式：沿用原来的逻辑，抓 captchavalidate / _signcode / enc / cookie；
  抓到前也会先尝试自动滑一次。
"""

import io
import json
import queue
import threading
import time
from urllib.parse import parse_qs, urlparse

from .cdp import BrowserSession, CDPError, find_browser

LOGIN_SUCCESS_COOKIES = ("_uid",)

FIND_SLIDER_JS = r"""
(() => {
  const nodes = [...document.querySelectorAll('div,section,canvas,img')];
  const cand = nodes.filter(el => {
    const sig = ((el.id || '') + ' ' + (el.className || '')).toLowerCase();
    if (!/slide|slider|verify|captcha|puzzle|jigsaw|handler|nc_/.test(sig)) return false;
    const r = el.getBoundingClientRect();
    return r.width > 140 && r.height > 50;
  });
  if (!cand.length) return null;
  cand.sort((a, b) => {
    const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
    return rb.width * rb.height - ra.width * ra.height;
  });
  const r = cand[0].getBoundingClientRect();
  return {x: r.left, y: r.top, w: r.width, h: r.height,
          tag: cand[0].tagName, cls: (cand[0].className || '').toString().slice(0, 60)};
})()
"""

HAS_SLIDER_JS = r"""
(() => {
  const nodes = [...document.querySelectorAll('div,canvas,img')];
  return nodes.some(el => {
    const sig = ((el.id || '') + ' ' + (el.className || '')).toLowerCase();
    const r = el.getBoundingClientRect();
    return /slide|slider|verify|captcha|puzzle|jigsaw|handler/.test(sig)
           && r.width > 140 && r.height > 50;
  });
})()
"""

FILL_LOGIN_JS = r"""
(() => {
  const user = %s, pwd = %s;
  const pick = (sels) => { for (const s of sels) { const el = document.querySelector(s); if (el) return el; } return null; };
  const u = pick(['#phone', 'input[name="uname"]', '#uname', 'input[name="phone"]', 'input[type="tel"]']);
  const p = pick(['#pwd', 'input[name="password"]', '#password', 'input[type="password"]']);
  if (!u || !p) return {ok: false, reason: 'no-input'};
  const setVal = (el, v) => {
    el.focus();
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
    setter.call(el, v);
    el.dispatchEvent(new Event('input', {bubbles: true}));
    el.dispatchEvent(new Event('change', {bubbles: true}));
  };
  setVal(u, user); setVal(p, pwd);
  return {ok: true};
})()
"""

CLICK_LOGIN_JS = r"""
(() => {
  const pick = () => {
    const sels = ['#loginBtn', '#login-btn', '.login-btn', 'button[type="submit"]',
                  'a#login', '[class*="login"] button'];
    for (const s of sels) { const el = document.querySelector(s); if (el) return el; }
    const btns = [...document.querySelectorAll('button, a')];
    return btns.find(b => /登录|登陆|login/i.test((b.innerText || '').trim())) || null;
  };
  const el = pick();
  if (!el) return {ok: false};
  el.click();
  return {ok: true, text: (el.innerText || '').trim().slice(0, 20)};
})()
"""

COOKIE_JS = "document.cookie"


class ExamVerifyController:
    def __init__(self, notes_url, profile_dir, window_rect, on_result,
                 on_status=None, on_error=None, mode="exam", login=None,
                 auto_slide=True):
        self.notes_url = notes_url
        self.profile_dir = profile_dir
        self.window_rect = window_rect
        self.on_result = on_result
        self.on_status = on_status or (lambda _msg: None)
        self.on_error = on_error or (lambda _msg: None)
        self.mode = mode
        self.login = login
        self.auto_slide = auto_slide
        self.events = queue.Queue()
        self.result = {"validate": "", "signcode": "", "enc": "", "cookies": []}
        self._browser = None
        self._session = None
        self._finished = False
        self._thread = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ 生命周期
    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        try:
            if not find_browser():
                raise CDPError("没有找到 Chrome / Edge，无法打开验证窗口")
            self._browser = BrowserSession(
                self.notes_url, self.profile_dir,
                window=self.window_rect,
                log=lambda msg: self._emit("status", msg))
            self._emit("status", "正在打开验证窗口 ...")
            session = self._browser.start()
            self._session = session
            session.send("Network.enable")
            session.send("Page.enable")
            session.send("Runtime.enable")
            session.on("Network.requestWillBeSent", self._on_request)
            session.on("Network.responseReceived", self._on_response)
            self._emit("status", "验证窗口已打开")
            if self.login:
                threading.Thread(target=self._autofill_login, daemon=True).start()
            if self.auto_slide:
                threading.Thread(target=self._auto_attempt, daemon=True).start()
            if self.mode == "login":
                threading.Thread(target=self._watch_login, daemon=True).start()
            self._watchdog()
        except Exception as exc:  # noqa: BLE001
            self._emit("error", f"{type(exc).__name__}: {exc}")

    def _watchdog(self):
        deadline = time.time() + 300
        while time.time() < deadline and not self._finished:
            time.sleep(0.5)
        if not self._finished:
            self._emit("error", "等待验证超时（5 分钟），可以重试或手动处理")
            self.cancel()

    def cancel(self):
        self._finished = True
        if self._browser:
            self._browser.close()
            self._browser = None

    # ------------------------------------------------------------------ CDP 工具
    def _eval(self, expression, callback=None):
        if not self._session:
            return

        def handle(result, error):
            if callback is None:
                return
            if error:
                callback(None)
                return
            value = (result or {}).get("result", {}).get("value")
            callback(value)

        self._session.send("Runtime.evaluate",
                           {"expression": expression, "returnByValue": True},
                           handle)

    def _mouse(self, kind, x, y, button="left"):
        if not self._session:
            return
        params = {"type": kind, "x": x, "y": y, "button": button, "clickCount": 1}
        if kind == "mouseMoved":
            params.pop("clickCount", None)
        self._session.send("Input.dispatchMouseEvent", params)

    # ------------------------------------------------------------------ 登录
    def _autofill_login(self):
        time.sleep(2.5)
        if self._finished:
            return
        user, pwd = self.login or ("", "")
        js = FILL_LOGIN_JS % (json.dumps(user), json.dumps(pwd))
        box = {}

        def filled(value):
            box["filled"] = value
            self._emit("status", "已自动填入账号密码" if (value or {}).get("ok")
                       else "没找到账号/密码输入框，请手动登录")
            time.sleep(0.8)
            self._eval(CLICK_LOGIN_JS, lambda r: self._emit(
                "status", f"已自动点击登录（{r.get('text')}）" if (r or {}).get("ok")
                else "请手动点击登录"))

        self._eval(js, filled)

    def _watch_login(self):
        while not self._finished:
            time.sleep(2)
            cookies = self._collect_cookies()
            names = {cookie.get("name") for cookie in cookies}
            if any(name in names for name in LOGIN_SUCCESS_COOKIES):
                self.result["cookies"] = cookies
                self._emit("status", "检测到登录成功，正在导入登录状态 ...")
                self._finish()

    # ------------------------------------------------------------------ 自动滑块
    def _auto_attempt(self):
        time.sleep(4)
        for attempt in range(1, 3):
            if self._finished:
                return
            geom = {}
            done = threading.Event()

            def got(value, ev=done, box=geom):
                box.update(value or {})
                ev.set()

            self._eval(FIND_SLIDER_JS, got)
            done.wait(3)
            if not geom:
                self._emit("status", "没检测到滑块，等待手动操作")
                return
            self._emit("status",
                       f"发现滑块（{geom.get('cls') or geom.get('tag')}），"
                       f"第 {attempt} 次尝试自动拖动 ...")
            if self._try_drag(geom):
                time.sleep(3)
                still = {}
                ev = threading.Event()
                self._eval(HAS_SLIDER_JS, lambda v: (still.update({"v": v}), ev.set()))
                ev.wait(3)
                if not still.get("v"):
                    self._emit("status", "自动拖动后滑块已消失，继续 ...")
                    return
                self._emit("status", "自动拖动未通过，等待你手动拖动")
            else:
                self._emit("status", "自动拖动失败，请在窗口里手动完成")
            time.sleep(1)

    def _try_drag(self, geom):
        """截取滑块区域，按缺口位置拖一次。"""
        try:
            from PIL import Image
        except Exception:
            self._emit("status", "缺少 Pillow，跳过自动拖动")
            return False
        clip = {"x": max(0, geom["x"]), "y": max(0, geom["y"]),
                "width": max(1, geom["w"]), "height": max(1, geom["h"]),
                "scale": 1}
        shot = {}
        ev = threading.Event()

        def got(result, error):
            if result and result.get("data"):
                import base64
                shot["png"] = base64.b64decode(result["data"])
            ev.set()

        self._session.send("Page.captureScreenshot",
                           {"format": "png", "clip": clip}, got)
        ev.wait(8)
        if not shot.get("png"):
            return False
        image = Image.open(io.BytesIO(shot["png"])).convert("L")
        gap = self._detect_gap(image)
        if gap is None:
            return False
        start_x = geom["x"] + 12
        y = geom["y"] + geom["h"] - max(10, geom["h"] * 0.12)
        target_x = start_x + gap
        self._mouse("mousePressed", start_x, y)
        steps = 18
        for index in range(1, steps + 1):
            ratio = index / steps
            # 先快后慢，模拟人手
            eased = 1 - (1 - ratio) ** 2
            self._mouse("mouseMoved", start_x + gap * eased, y)
            time.sleep(0.02)
        self._mouse("mouseReleased", target_x, y)
        return True

    @staticmethod
    def _detect_gap(image):
        width, height = image.size
        if width < 80 or height < 40:
            return None
        top = int(height * 0.15)
        bottom = int(height * 0.75)
        columns = []
        pixels = image.load()
        for x in range(0, width, 2):
            total = 0
            count = 0
            for y in range(top, bottom, 4):
                total += pixels[x, y]
                count += 1
            columns.append((x, total / max(1, count)))
        if len(columns) < 10:
            return None
        diffs = []
        for index in range(1, len(columns) - 1):
            prev = columns[index - 1][1]
            cur = columns[index][1]
            nxt = columns[index + 1][1]
            diffs.append((cur - (prev + nxt) / 2, columns[index][0]))
        diffs.sort()
        darkest = diffs[:3]
        scores = []
        for value, x in darkest:
            scores.append((-value, x))
        best = max(scores, default=None)
        if not best or best[0] < 6:
            return None
        # 扣掉滑块起始留白，并限制在图片宽度内
        return max(10, min(best[1] - 10, width - 30))

    # ------------------------------------------------------------------ 考试
    @staticmethod
    def _parse_params(url):
        try:
            query = parse_qs(urlparse(url).query)
        except Exception:
            return {}
        return {key: values[0] for key, values in query.items() if values}

    def _on_request(self, params):
        url = (params.get("request") or {}).get("url") or ""
        if not url:
            return
        lower = url.lower()
        if "captchavalidate=" in lower or "_signcode=" in lower:
            query = self._parse_params(url)
            validate = query.get("captchavalidate", "")
            signcode = query.get("_signcode", "")
            if validate and not self.result["validate"]:
                self.result["validate"] = validate
                self._emit("status", "已捕获 captchavalidate")
            if signcode:
                self.result["signcode"] = signcode
            if self.result["validate"]:
                self._finish_soon()
        if "reversionteststartnew" in lower and "enc=" in lower:
            enc = self._parse_params(url).get("enc", "")
            if enc:
                self.result["enc"] = enc

    def _on_response(self, params):
        url = (params.get("response") or {}).get("url") or ""
        if "examcheck" not in url.lower():
            return
        request_id = params.get("requestId")
        if not request_id or not self._session:
            return

        def handle(result, error):
            if error or not result:
                return
            body = result.get("body") or ""
            try:
                data = json.loads(body)
            except ValueError:
                return
            if data.get("status") and data.get("enc"):
                self.result["enc"] = data["enc"]
                self._emit("status", "已捕获 examcheck enc")

        self._session.send("Network.getResponseBody", {"requestId": request_id}, handle)

    def _finish_soon(self):
        if self._finished:
            return
        threading.Thread(target=self._finish, daemon=True).start()

    def _collect_cookies(self):
        cookies = []
        if not self._session:
            return cookies
        done = threading.Event()

        def collect(result, error):
            if result and isinstance(result.get("cookies"), list):
                for cookie in result["cookies"]:
                    domain = str(cookie.get("domain") or "")
                    if "chaoxing" not in domain:
                        continue
                    cookies.append({
                        "name": cookie.get("name"),
                        "value": cookie.get("value"),
                        "domain": domain,
                        "path": cookie.get("path") or "/",
                    })
            done.set()

        try:
            self._session.send("Network.getAllCookies", {}, collect)
            done.wait(3)
        except Exception:
            pass
        return cookies

    def _finish(self):
        with self._lock:
            if self._finished:
                return
            self._finished = True
        if not self.result.get("cookies"):
            self.result["cookies"] = self._collect_cookies()
        if self._browser:
            self._browser.close()
            self._browser = None
        self._emit("result", dict(self.result))

    # ------------------------------------------------------------------ 事件队列
    def _emit(self, kind, payload):
        self.events.put((kind, payload))

    def poll(self):
        items = []
        while True:
            try:
                items.append(self.events.get_nowait())
            except queue.Empty:
                break
        for kind, payload in items:
            if kind == "status":
                self.on_status(payload)
            elif kind == "error":
                self.on_error(payload)
            elif kind == "result":
                self.on_result(payload)
        return bool(items)

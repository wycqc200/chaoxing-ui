# -*- coding: utf-8 -*-
"""考试（exam-ans）协议封装。

流程与页面一致：
    exam-list            考试列表（携带 examEnc）
    examnotes            进入前说明页：answerId / 跳转地址 / 是否需要滑块
    examcheck            换 enc（需要时带 captchavalidate / _signcode）
    reVersionTestStartNew 渲染当前题
    reVersionSubmitTestNew 逐题保存（tempSave=true）/ 交卷（tempSave=false）

滑块验证码、人脸、诚信签名一律不代做：检测到就抛 NeedManual，由界面提示用户
自行在官方页面处理，或把页面给出的 validate / signcode 粘回来继续。
"""

import re
import time
from urllib.parse import parse_qsl, urljoin, urlparse

from bs4 import BeautifulSoup

from api.base import SessionManager
from api.logger import logger

EXAM_LIST_URL = "https://mooc1.chaoxing.com/exam-ans/mooc2/exam/exam-list"
EXAM_NOTES_URL = "https://mooc1.chaoxing.com/exam-ans/exam/test/examcode/examnotes"
EXAM_CHECK_URL = "https://mooc1.chaoxing.com/exam-ans/exam/test/examcheck"
EXAM_START_URL = "https://mooc1.chaoxing.com/exam-ans/exam/test/reVersionTestStartNew"
EXAM_SUBMIT_URL = "https://mooc1.chaoxing.com/exam-ans/exam/test/reVersionSubmitTestNew"
EXAM_LOOK_URL = "https://mooc1.chaoxing.com/exam-ans/exam/test/look"
COURSE_PAGE_URL = "https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/studentcourse"

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/118.0.0.0 Safari/537.36"),
    "Referer": "https://mooc2-ans.chaoxing.com/",
    "X-Requested-With": "XMLHttpRequest",
}

CAPTCHA_HINTS = ("captcha", "verify", "验证码", "滑块")
SIGN_HINTS = ("诚信", "签名", "承诺书", "signcode", "signature")


class ExamError(Exception):
    """普通失败（可以重试或换考场）。"""


try:
    from .api.errors import NeedManual
except ImportError:  # 直接以脚本/顶层模块方式导入时
    from api.errors import NeedManual

__all__ = ["ExamClient", "ExamError", "NeedManual", "EXAM_NOTES_URL", "EXAM_CHECK_URL"]


def _soup(html):
    try:
        return BeautifulSoup(html, "lxml")
    except Exception:
        return BeautifulSoup(html, "html.parser")


class ExamClient:
    def __init__(self, chaoxing):
        self.cx = chaoxing
        self._params_cache = {}

    # ---------------------------------------------------------------- 基础
    @property
    def session(self):
        return SessionManager.get_session()

    def _get(self, url, params=None, referer=None, allow_redirects=True):
        headers = dict(HEADERS)
        if referer:
            headers["Referer"] = referer
        return self.session.get(url, params=params, headers=headers, timeout=15,
                                allow_redirects=allow_redirects)

    def _post(self, url, data, referer=None):
        headers = dict(HEADERS)
        headers["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
        if referer:
            headers["Referer"] = referer
        return self.session.post(url, data=data, headers=headers, timeout=20)

    def course_params(self, course):
        """考试列表要的参数：courseid/clazzid/cpi/ut/t/stuenc + examEnc。"""
        key = (str(course.get("courseId")), str(course.get("clazzId")))
        if key in self._params_cache:
            return dict(self._params_cache[key])

        course_id = str(course.get("courseId"))
        clazz_id = str(course.get("clazzId"))
        cpi = str(course.get("cpi") or "")
        params = {
            "courseid": course_id,
            "clazzid": clazz_id,
            "cpi": cpi,
            "ut": "s",
            "t": str(int(time.time() * 1000)),
            "stuenc": "",
        }
        exam_enc = ""
        try:
            resp = self._get(COURSE_PAGE_URL, params=params)
            soup = _soup(resp.text)
            hidden = {}
            for el in soup.find_all("input"):
                name = (el.get("id") or el.get("name") or "").lower()
                value = el.get("value")
                if name and value not in (None, ""):
                    hidden[name] = value
            exam_enc = hidden.get("examenc", "") or ""
            for src, dst in (("courseid", "courseid"), ("clazzid", "clazzid"),
                             ("cpi", "cpi"), ("enc", "stuenc"),
                             ("heardut", "ut"), ("t", "t")):
                if hidden.get(src):
                    params[dst] = hidden[src]
            # 新版 vue 课程页没有隐藏域，只能从跳转后的 URL 取
            if not hidden:
                query = dict(parse_qsl(urlparse(resp.url).query))
                params["courseid"] = query.get("courseId", params["courseid"])
                params["clazzid"] = query.get("clazzId", params["clazzid"])
                params["cpi"] = query.get("cpi", params["cpi"])
                params["stuenc"] = query.get("enc", params["stuenc"])
                exam_enc = query.get("examEnc", "") or exam_enc
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"读取课程参数失败（考试列表可能不可用）: {exc}")

        params["examEnc"] = exam_enc
        self._params_cache[key] = dict(params)
        return params

    # ---------------------------------------------------------------- 考试列表
    def list_exams(self, course):
        params = self.course_params(course)
        resp = self._get(EXAM_LIST_URL, params=params,
                         referer="https://mooc2-ans.chaoxing.com/")
        text = resp.text or ""
        if "参数传递不正确" in text and params.get("examEnc"):
            params.pop("examEnc", None)
            resp = self._get(EXAM_LIST_URL, params=params,
                             referer="https://mooc2-ans.chaoxing.com/")
            text = resp.text or ""

        soup = _soup(text)
        exams = []
        for li in soup.find_all("li"):
            name_el = li.select_one("p.overHidden2")
            if name_el is None:
                continue
            status_el = li.select_one("p.status")
            match = None
            for el in li.select("[onclick]"):
                match = re.search(
                    r"goTest\('(\d+)',(\d+),(\d+),'([^']*)',(\d+),(true|false),'([^']*)'",
                    el.get("onclick") or "")
                if match:
                    break
            if match is None:
                continue
            exam = {
                "exam_id": match.group(2),
                "relation_id": match.group(3),
                "deadline": match.group(4),
                "paper_id": match.group(5),
                "enc": match.group(7) if not match.group(7).startswith("$") else "",
                "name": name_el.get_text(strip=True),
                "status": status_el.get_text(strip=True) if status_el is not None else "",
                "course_id": str(course.get("courseId")),
                "course_title": course.get("title"),
            }
            num = li.select_one(".numspan")
            if num is not None:
                score = re.search(r"([\d.]+)", num.get_text())
                if score:
                    exam["score"] = float(score.group(1))
            exams.append(exam)
        if not exams and ("登录" in text or "passport" in text):
            raise ExamError("考试列表未登录或会话失效，请重新登录")
        return exams

    # ---------------------------------------------------------------- 进入考试
    def open_notes(self, course, exam_id, retake=False):
        params = {
            "courseId": str(course.get("courseId")),
            "classId": str(course.get("clazzId")),
            "examId": str(exam_id),
            "cpi": str(course.get("cpi") or ""),
        }
        if retake:
            params["reset"] = "true"
        resp = self._get(EXAM_NOTES_URL, params=params,
                         referer="https://mooc1.chaoxing.com/")
        soup = _soup(resp.text)

        def hidden(eid):
            el = soup.find("input", id=eid)
            return el.get("value", "") if el else None

        answer_id = hidden("answerId")
        start_btn = soup.find(id="startBtn")
        if not answer_id or start_btn is None:
            text = soup.get_text(" ", strip=True)[:200]
            raise ExamError(f"考试说明页解析失败（可能未开放/次数用完）：{text}")

        jump_tpl = urljoin(resp.url, start_btn.get("data") or start_btn.get("href") or "")
        need_captcha = hidden("captchaCheck") == "1"
        manual = []
        page_text = soup.get_text(" ", strip=True)
        for hint in SIGN_HINTS:
            if hint in page_text:
                manual.append(hint)
        return {
            "answer_id": answer_id,
            "jump_tpl": jump_tpl,
            "openc": dict(parse_qsl(urlparse(jump_tpl).query)).get("openc", ""),
            "need_captcha": need_captcha,
            "captcha_id": hidden("captchaCaptchaId") or "",
            "manual_hints": manual,
            "notes_url": resp.url,
        }

    def check(self, course, exam_id, notes, validate="", signcode=""):
        if notes.get("need_captcha") and not validate:
            raise NeedManual(
                "captcha",
                "本场考试进入前需要滑块验证码；工具不代过验证码。"
                "请在浏览器打开考试说明页完成验证，或把抓到的 captchavalidate 粘回来。",
                {"captcha_id": notes.get("captcha_id"), "notes_url": notes.get("notes_url")},
            )
        params = {
            "view": "json",
            "answerId": notes["answer_id"],
            "examId": str(exam_id),
            "classId": str(course.get("clazzId")),
            "courseId": str(course.get("courseId")),
            "cpi": str(course.get("cpi") or ""),
            "code": "",
            "sdlkey": "",
            "facekey": "",
            "captchavalidate": validate or "",
            "_signcode": signcode or "",
        }
        resp = self._get(EXAM_CHECK_URL, params=params, referer=notes.get("notes_url"))
        try:
            data = resp.json()
        except ValueError:
            text = resp.text or ""
            if any(hint in text for hint in CAPTCHA_HINTS):
                raise NeedManual("captcha", "验证码校验未通过，请手动完成滑块后重试",
                                 {"notes_url": notes.get("notes_url")}) from None
            raise ExamError(f"examcheck 返回非 JSON：{text[:160]}") from None
        if not data.get("status"):
            message = str(data.get("msg") or resp.text[:160])
            if any(hint in message for hint in CAPTCHA_HINTS):
                raise NeedManual("captcha", f"验证码未通过：{message}",
                                 {"notes_url": notes.get("notes_url")})
            if any(hint in message for hint in SIGN_HINTS):
                raise NeedManual("sign", f"需要诚信签名/承诺确认：{message}",
                                 {"notes_url": notes.get("notes_url")})
            raise ExamError(f"examcheck 未通过：{message}")
        return data.get("enc", "")

    def start(self, course, exam_id, validate="", signcode="", retake=False,
              enc_override=""):
        notes = self.open_notes(course, exam_id, retake=retake)
        enc = enc_override or self.check(course, exam_id, notes,
                                         validate=validate, signcode=signcode)
        jump_url = notes["jump_tpl"].replace("enc=?", "enc=" + enc)
        resp = self._get(jump_url, referer=notes["notes_url"])
        page = self.parse_page(resp.text, jump_url)
        if not page:
            text = _soup(resp.text).get_text(" ", strip=True)[:200]
            raise ExamError(f"答题页解析失败（可能已交卷或限时已用完）：{text}")
        state = {
            "course_id": str(course.get("courseId")),
            "class_id": str(course.get("clazzId")),
            "cpi": str(course.get("cpi") or ""),
            "exam_id": str(exam_id),
            "openc": notes.get("openc", ""),
            "answer_id": notes["answer_id"],
            "lu": page.get("encLastUpdateTime", ""),
            "rt": page.get("remainTime", ""),
            "enc": page.get("enc", ""),
            "referer": jump_url,
            "total": page.get("total") or 0,
            "enter_time": time.time(),
            "index": 0,
            "saved": 0,
        }
        return state, page

    # ---------------------------------------------------------------- 题面
    def parse_page(self, html, page_url):
        soup = _soup(html)
        form = soup.find("form", id="submitTest")
        if form is None:
            return None
        fields = []
        for inp in form.find_all("input"):
            name = inp.get("name")
            if name:
                fields.append((name, inp.get("value", "")))
        fd = dict(fields)
        qid = fd.get("questionId")
        if not qid:
            return None

        stem_el = soup.select_one("h3.mark_name")
        stem = stem_el.get_text(" ", strip=True) if stem_el is not None else ""
        options = []
        for span in soup.select("span[data][qid]"):
            answer_p = span.find_next("div", class_="answer_p")
            options.append({
                "value": span.get("data", ""),
                "text": answer_p.get_text(" ", strip=True) if answer_p is not None else "",
            })

        stem, options = self._decode_font(html, stem, options)

        total_match = re.search(r"题量[:：]\s*(\d+)", html)
        manual_hints = []
        page_text = soup.get_text(" ", strip=True)
        for hint in SIGN_HINTS:
            if hint in page_text:
                manual_hints.append(hint)
        if soup.find("input", id=re.compile(r"signcode", re.I)):
            manual_hints.append("signcode")

        return {
            "page_url": page_url,
            "fields": fields,
            "fd": fd,
            "qid": qid,
            "qtype": fd.get("type" + qid, ""),
            "type_name": fd.get("typeName" + qid, ""),
            "stem": stem,
            "options": options,
            "saved_answer": fd.get("answer" + qid, "") or fd.get("answers" + qid, ""),
            "total": int(total_match.group(1)) if total_match else 0,
            "remainTime": fd.get("remainTime", ""),
            "encLastUpdateTime": fd.get("encLastUpdateTime", ""),
            "enc": fd.get("enc", ""),
            "manual_hints": manual_hints,
        }

    @staticmethod
    def _decode_font(html, stem, options):
        try:
            from api.font_decoder import FontDecoder
            decoder = FontDecoder(html)
            stem = decoder.decode(stem)
            options = [{"value": opt["value"], "text": decoder.decode(opt["text"])}
                       for opt in options]
        except Exception as exc:  # noqa: BLE001
            logger.debug(f"考试字体解密跳过: {exc}")
        return stem, options

    def fetch_at(self, state, target):
        """渲染第 target 题（1 起）。start 表示“前面已有几题”，所以 target=start+1。

        同一接口既能前进也能回退：页面上的 getTheNextQuestion(-1) 也是走这里。
        """
        start = max(0, int(target) - 1)
        params = {
            "keyboardDisplayRequiresUserAction": 1,
            "getTheNextQuestion": 1,
            "courseId": state["course_id"],
            "classId": state["class_id"],
            "tId": state["exam_id"],
            "p": 1,
            "start": start,
            "remainTimeParam": state["rt"],
            "relationAnswerLastUpdateTime": state["lu"],
            "enc": state["enc"],
            "monitorStatus": 0,
            "monitorOp": -1,
            "examsystem": 0,
            "qbanksystem": 0,
            "qbankbackurl": "",
            "cpi": state["cpi"],
            "openc": state["openc"],
            "newMooc": "true",
            "webSnapshotMonitor": 0,
        }
        resp = self._get(EXAM_START_URL, params=params, referer=state["referer"])
        page = self.parse_page(resp.text, resp.url)
        if page:
            state["referer"] = resp.url
        return page

    # ---------------------------------------------------------------- 保存/交卷
    def save(self, state, page, answer, temp_save=True):
        fd = page["fd"]
        url = EXAM_SUBMIT_URL + (
            "?classId=%s&courseId=%s&testPaperId=%s&testUserRelationId=%s"
            "&cpi=%s&tempSave=%s&pos=&version=1"
        ) % (
            fd.get("classId", state["class_id"]),
            fd.get("courseId", state["course_id"]),
            fd.get("testPaperId", state["exam_id"]),
            fd.get("testUserRelationId", ""),
            fd.get("cpi", state["cpi"]),
            "true" if temp_save else "false",
        )
        data = []
        for key, value in page["fields"]:
            if key == "tempSave":
                value = "true" if temp_save else "false"
            elif answer is not None and key in ("answer" + page["qid"], "answers" + page["qid"]):
                value = answer
            data.append((key, value))
        resp = self._post(url, data, referer=page["page_url"])
        try:
            payload = resp.json()
        except ValueError:
            payload = {"status": f"http{resp.status_code}", "msg": (resp.text or "")[:160]}
        parts = str(payload.get("data") or "").split("|")
        if payload.get("status") == "success" and len(parts) == 3:
            state["lu"], state["rt"], state["enc"] = parts[0], parts[1], parts[2]
        return payload

    def submit(self, state, page):
        payload = self.save(state, page, None, temp_save=False)
        status = str(payload.get("status"))
        message = str(payload.get("msg") or "")
        ok = status in ("submitted", "forceSubmitted") or "提交成功" in message
        wait = 0
        if not ok and "10分钟" in message:
            wait = max(0, int(605 - (time.time() - state.get("enter_time", time.time()))))
        return {"ok": ok, "status": status, "message": message, "wait_seconds": wait,
                "payload": payload}

    def result(self, course, exam):
        url = EXAM_LOOK_URL + "?courseId=%s&classId=%s&examId=%s&examAnswerId=%s&cpi=%s" % (
            course.get("courseId"), course.get("clazzId"), exam.get("exam_id"),
            exam.get("relation_id"), course.get("cpi") or "")
        resp = self._get(url, referer="https://mooc1.chaoxing.com/")
        text = resp.text or ""
        score = re.search(r"最终成绩<b[^>]*>([\d.]+)</b>分", text)
        retake = re.search(r"允许重考(?:<[^>]*>)?(\d+)(?:</[^>]*>)?次，已重考(?:<[^>]*>)?(\d+)", text)
        return {
            "score": float(score.group(1)) if score else None,
            "retake_left": (int(retake.group(1)) - int(retake.group(2))) if retake else None,
        }

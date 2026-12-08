# -*- coding: utf-8 -*-
import json
import re
import time

from api.base import SessionManager
from api.config import GlobalConst as gc
from api.logger import logger


class Live:
    def __init__(self, attachment: dict, defaults: dict, course_id: str):
        self.attachment = attachment
        self.defaults = defaults  # 包含用户ID、课程ID等信息
        self.course_id = course_id  # 课程ID
        self.name = self.attachment.get("property", {}).get("title", "未知直播")  # 直播名称
        self.headers = gc.HEADERS.copy()
        self.headers.update({
            "Referer": "https://mooc1.chaoxing.com/ananas/modules/live/index.html?v=2022-1214-1139"
        })
        self._duration_cache = 0

    def do_finish(self):
        """提交直播观看时长（核心方法）"""
        # 从直播信息中提取关键参数
        stream_name = self.attachment.get("property", {}).get("streamName")
        vdoid = self.attachment.get("property", {}).get("vdoid")
        user_id = self.defaults.get("userid")

        if not all([stream_name, vdoid, user_id]):
            logger.error("缺少直播必要参数，无法提交时长")
            return False

        # 构造时长记录请求URL（超星直播时长记录接口）
        url = f"https://zhibo.chaoxing.com/saveTimePc?streamName={stream_name}&vdoid={vdoid}&userId={user_id}&isStart=0&t={int(time.time() * 1000)}&courseId={self.course_id}"

        # 发送请求记录时长
        session = SessionManager.get_session()
        try:
            response = session.get(url, headers=self.headers, timeout=10)
            response.raise_for_status()
            logger.debug(f"直播时长提交响应: {response.text}")
            return self._is_success(response.text)
        except Exception as e:
            logger.error(f"提交直播时长失败: {str(e)}")
            return False

    @staticmethod
    def _is_success(text: str) -> bool:
        """兼容两种成功响应：

        - 老接口直接返回 ``@success``
        - 现在返回 JSON：``{"result":1,"legacy":"@success","data":{"accepted":true}}``
        """
        body = (text or "").strip()
        if not body:
            return False
        if body.lstrip("@").lower() in ("success", "ok", "true"):
            return True
        try:
            payload = json.loads(body)
        except (ValueError, TypeError):
            return False
        if not isinstance(payload, dict):
            return False
        if payload.get("result") in (1, "1", True):
            return True
        legacy = str(payload.get("legacy") or "").lstrip("@").lower()
        if legacy in ("success", "ok"):
            return True
        data = payload.get("data")
        if isinstance(data, dict):
            if data.get("accepted") is True:
                return True
            if data.get("success") is True:
                return True
        return False

    @staticmethod
    def _extract_duration(payload) -> int:
        """从直播状态 JSON 里尽量找到总时长（秒）。

        优先 ``duration``（秒）；没有再退回 ``playbackTimelong`` / ``timeLong``
        这类毫秒字段（>20000 视为毫秒）。
        """
        def from_value(value):
            if isinstance(value, (int, float)) and value > 0:
                return int(value)
            if isinstance(value, str) and value.replace(".", "", 1).isdigit():
                return int(float(value))
            return 0

        stack = [payload]
        while stack:
            current = stack.pop()
            if isinstance(current, dict):
                for key in ("duration", "liveDuration", "totalDuration", "totaltime"):
                    seconds = from_value(current.get(key))
                    if seconds > 0:
                        return seconds
                for key in ("playbackTimelong", "playbackTimelongMs", "timeLong",
                            "videoDuration", "liveTimelong"):
                    raw = from_value(current.get(key))
                    if raw > 20000:  # 毫秒
                        return raw // 1000
                    if raw > 0:
                        return raw
                stack.extend(current.values())
            elif isinstance(current, list):
                stack.extend(current)
        return 0

    @staticmethod
    def _sum_extinf(playlist: str) -> int:
        """累加 m3u8 里的 #EXTINF 时长（秒）。"""
        total = 0.0
        for line in (playlist or "").splitlines():
            line = line.strip()
            if not line.startswith("#EXTINF:"):
                continue
            value = line[len("#EXTINF:"):].split(",")[0].strip()
            try:
                total += float(value)
            except ValueError:
                continue
        return int(round(total))

    def _duration_from_playlist(self) -> int:
        """回放兜底：抓直播页里的 record m3u8，累加分片时长。

        页面 id 有两种可能（直播间 id / 任务 id），两个都试，谁先拿到分片时长用谁。
        """
        property_ = self.attachment.get("property", {}) or {}
        job_raw = str(self.attachment.get("jobid") or property_.get("_jobid") or "")
        candidates = []
        for value in (job_raw.split("-")[-1], property_.get("liveId")):
            value = str(value or "").strip()
            if value and value not in candidates:
                candidates.append(value)
        if not candidates:
            return 0
        job_id = job_raw or f"live-{candidates[0]}"
        user_id = self.defaults.get("userid") or ""
        clazz_id = self.defaults.get("clazzId") or ""
        knowledge_id = self.defaults.get("knowledgeid") or ""
        session = SessionManager.get_session()
        for live_id in candidates:
            page_url = (f"https://zhibo.chaoxing.com/{live_id}?courseId={self.course_id}"
                        f"&classId={clazz_id}&knowledgeId={knowledge_id}&jobId={job_id}"
                        f"&userId={user_id}&isjob=true")
            try:
                page = session.get(page_url, headers=self.headers, timeout=15)
                if page.status_code != 200:
                    continue
                urls = re.findall(r"urls\s*=\s*'([^']+?\.m3u8[^']*)'", page.text)
                if not urls:
                    urls = re.findall(r"https?://[^\s'\"]+\.m3u8[^\s'\"]*", page.text)
                record = next((url for url in urls if "/record/" in url),
                              urls[0] if urls else "")
                if not record:
                    continue
                playlist = session.get(record, timeout=15).text
                total = self._sum_extinf(playlist)
                if not total:
                    variants = re.findall(r"^(?!#)(\S+\.m3u8.*)$", playlist, re.M)
                    for variant in variants[:1]:
                        if not variant.startswith("http"):
                            base = record.rsplit("/", 1)[0]
                            variant = f"{base}/{variant.strip()}"
                        total = self._sum_extinf(session.get(variant, timeout=15).text)
                        if total:
                            break
                if total:
                    self._duration_cache = total
                    return total
            except Exception as exc:  # noqa: BLE001
                logger.debug(f"从播放列表解析直播时长失败（id={live_id}）: {exc}")
        return 0

    def get_status(self) -> dict | None:
        """获取直播状态（总时长等信息）"""
        live_id = self.attachment.get("property", {}).get("liveId")
        user_id = self.defaults.get("userid")
        clazz_id = self.defaults.get("clazzId")
        knowledge_id = self.defaults.get("knowledgeid")

        if not all([live_id, user_id, clazz_id, knowledge_id]):
            logger.error("缺少直播状态查询必要参数")
            return None

        job_id = (self.attachment.get("jobid")
                  or (self.attachment.get("property", {}) or {}).get("_jobid") or "")
        status_url = (f"https://mooc1.chaoxing.com/ananas/live/liveinfo"
                      f"?liveid={live_id}&userid={user_id}&clazzid={clazz_id}"
                      f"&knowledgeid={knowledge_id}&courseid={self.course_id}"
                      f"&jobid={job_id}&ut=s")

        session = SessionManager.get_session()
        payload = None
        try:
            response = session.get(status_url, headers=self.headers, timeout=10)
            response.raise_for_status()
            payload = json.loads(response.text)
        except Exception as e:
            logger.warning(f"获取直播状态失败，尝试从播放列表解析时长: {e}")
            payload = {}

        info_duration = self._extract_duration(payload)
        playlist_duration = self._duration_cache or self._duration_from_playlist()
        if not playlist_duration and info_duration:
            self._duration_cache = info_duration
        # 回放的 m3u8 时长是媒体真实长度，优先用它；纯直播没有分片时长再退回 info
        duration = playlist_duration or info_duration
        if playlist_duration:
            logger.info(f"播放列表时长 {playlist_duration} 秒，接口时长 {info_duration} 秒")
        payload["duration"] = duration
        payload["duration_source"] = ("playlist" if playlist_duration
                                      else ("info" if info_duration else ""))
        logger.info(f"直播总时长: {duration or 0} 秒"
                    f"（{round(duration / 60) if duration else 0} 分钟，"
                    f"来源 {payload['duration_source'] or '默认'}）")
        return payload

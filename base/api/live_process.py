import time

from api.live import Live
from api.logger import logger


class LiveProcessor:
    @staticmethod
    def run_live(live: Live, speed: float = 1.0):
        """循环提交直播时长，直到达到总时长"""
        # 获取直播状态（包含总时长）
        live_status = live.get_status()
        if not live_status:
            logger.error("直播状态获取失败，无法继续")
            return False

        # 解析直播总时长（单位：秒）
        duration = 0
        source = ""
        try:
            duration = int(live_status.get("duration") or 0)
            source = str(live_status.get("duration_source") or "")
            if not duration:
                duration = int((live_status.get("temp", {}) or {}).get("data", {})
                               .get("duration", 0) or 0)
                source = source or "info"
            if not duration:
                duration = Live._extract_duration(live_status)
                source = source or "info"
            if not duration:
                source = "fallback"
                logger.error(
                    "无法获取直播总时长（liveinfo 与 m3u8 都没给），"
                    "按 30 分钟兜底，可能刷不满；可在日志里核对直播地址")
                duration = 30 * 60
        except Exception as e:
            logger.error(f"解析直播时长失败: {str(e)}")
            return False

        # 直播按“真实观看时间”记账：倍速只影响播放，不影响平台累计时长，
        # 所以这里不能用 duration / speed 折算，否则 58 分钟的直播只会提交 30 次。
        total_minutes = (int(duration) + 59) // 60  # 向上取整
        logger.info(f"开始刷取直播'{live.name}'：总时长 {duration} 秒 "
                    f"（{total_minutes} 分钟，来源 {source or 'unknown'}，"
                    f"配置倍速 {speed:g} 不参与折算，按真实时间提交）")

        # 循环提交时长（每 59 秒一次，模拟持续观看）
        for i in range(total_minutes):
            logger.info(f"直播'{live.name}'已观看{i + 1}/{total_minutes}分钟")
            success = live.do_finish()  # 提交当前时长
            if not success:
                logger.warning(f"第{i + 1}分钟时长提交失败，将重试")
                # 失败重试一次
                time.sleep(5)
                live.do_finish()

            time.sleep(60)

        logger.success(f"直播'{live.name}'时长刷取完成")
        return True

# -*- coding: utf-8 -*-
"""任务档案 (profile)：界面唯一的配置真相源。

* 每个任务一个 JSON（roaming/<任务>/task.json）
* 保存时同时生成内核可读的 config.ini（兼容旧工具/旧习惯）
* 旧版 config.ini 可自动迁移成 profile
"""

import configparser
import copy
import json
import os
from dataclasses import dataclass, field as dc_field

from . import paths

COMMON_DEFAULTS = {
    "username": "",
    "password": "",
    "use_cookies": False,
    "course_list": "",
    "speed": "1",
    "jobs": "1",
    "notopen_action": "retry",
    "retry_interval": "1.0",
    "work_redo_enabled": False,
    "work_max_retries": "3",
    "add_learning_count": False,
    "target_count": "100",
}

TIKU_DEFAULTS = {
    "provider": "SiliconFlow",
    "check_llm_connection": False,
    "submit": False,
    "cover_rate": "0.3",
    "delay": "0.0",
    "tokens": "",
    "likeapi_search": False,
    "likeapi_vision": True,
    "likeapi_model": "glm-4.5-air",
    "likeapi_retry": True,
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
    "deepseek_thinking": False,
    "deepseek_reasoning_effort": "high",
    "deepseek_temperature": "0.3",
    "deepseek_max_tokens": "2048",
    "deepseek_min_interval": "1.0",
    "manual_mode_default": "batch",
    "manual_mode_separator": ";",
    "true_list": "正确,对,√,是",
    "false_list": "错误,错,×,否,不对,不正确",
}

NOTIFICATION_DEFAULTS = {
    "provider": "ServerChan",
    "url": "",
    "tg_chat_id": "",
}

PROVIDERS = [
    ("SiliconFlow", "硅基流动", ["siliconflow_key"]),
    ("DeepSeek", "DeepSeek 官方", ["deepseek_key"]),
    ("UI", "界面答题", []),
    ("AI", "OpenAI 兼容", ["endpoint", "key", "model"]),
    ("TikuGo", "GO题", []),
    ("TikuYanxi", "言溪题库", ["tokens"]),
    ("TikuLike", "LIKE 知识库", ["tokens"]),
    ("TikuAdapter", "TikuAdapter", ["url"]),
    ("TikuManual", "命令行手动", []),
]
PROVIDER_LABEL = {name: label for name, label, _ in PROVIDERS}
PROVIDER_REQUIRED = {name: req for name, _, req in PROVIDERS}
PROVIDER_REQUIRED_LABEL = {
    "siliconflow_key": "硅基流动 API Key",
    "deepseek_key": "DeepSeek API Key",
    "endpoint": "AI Endpoint",
    "key": "AI Key",
    "model": "AI 模型名",
    "tokens": "题库 Token",
    "url": "题库 URL",
}

DEEPSEEK_MODELS = [
    "deepseek-flash",
    "deepseek-v4-pro",
    "deepseek-chat",
    "deepseek-reasoner",
]
DEEPSEEK_EFFORTS = ["high", "medium", "low"]
SILICONFLOW_MODELS = [
    "deepseek-ai/DeepSeek-V3.2",
    "deepseek-ai/DeepSeek-R1",
    "Pro/deepseek-ai/DeepSeek-V3.2",
    "deepseek-ai/DeepSeek-V3",
]

NOTIFY_PROVIDERS = ["ServerChan", "Qmsg", "Bark", "Telegram"]


@dataclass
class Field:
    key: str
    section: str
    label: str
    kind: str = "str"          # str / secret / bool / int / float / choice / provider_chain / model_select
    hint: str = ""
    choices: list = dc_field(default_factory=list)
    minimum: float = None
    maximum: float = None
    required: bool = False
    group: str = "common"      # common = 常驻；其余为题库类型专属（SiliconFlow / DeepSeek / ...）


FIELDS = [
    Field("username", "common", "手机号 / 账号", required=True),
    Field("password", "common", "密码", "secret", required=True),
    Field("use_cookies", "common", "用 cookies.txt 登录", "bool",
          hint="勾选后忽略账号密码，直接使用任务目录下的 cookies.txt"),
    Field("speed", "common", "视频倍速", "choice", choices=["1", "2"],
          hint="超星上限 2 倍速"),
    Field("jobs", "common", "并发章节数", "int", minimum=1, maximum=8,
          hint="建议 1~2，过高容易触发风控"),
    Field("retry_interval", "common", "失败/未开放重试间隔(秒)", "float", minimum=0, maximum=60),
    Field("work_redo_enabled", "common", "章节检测答错自动重做", "bool",
          hint="仅允许作答一次的课程请关闭"),
    Field("work_max_retries", "common", "最大重做次数", "int", minimum=1, maximum=10),
    Field("add_learning_count", "common", "刷完后增加章节学习次数", "bool"),
    Field("target_count", "common", "章节学习次数目标", "int", minimum=1, maximum=10000),

    # ---- 题库：公共项（常驻显示）----
    Field("provider", "tiku", "题库类型 / 回退顺序", "provider_chain",
          hint="第一个是主题库；后面的按顺序回退"),
    Field("submit", "tiku", "自动提交章节检测", "bool",
          hint="关闭时只保存搜到的答案，不提交"),
    Field("cover_rate", "tiku", "最低题库覆盖率(0~1)", "float", minimum=0, maximum=1),
    Field("delay", "tiku", "搜题间隔(秒)", "float", minimum=0, maximum=60),
    Field("min_interval_seconds", "tiku", "大模型请求间隔(秒)", "float", minimum=0, maximum=120,
          hint="硅基流动 / DeepSeek / AI 共用"),
    Field("check_llm_connection", "tiku", "启动时校验大模型连接", "bool",
          hint="会消耗极少量 token"),
    Field("tokens", "tiku", "题库 Token（逗号分隔）", "secret",
          hint="言溪 / LIKE 共用"),
    Field("true_list", "tiku", "判断题「正确」词表", "str"),
    Field("false_list", "tiku", "判断题「错误」词表", "str"),

    # ---- 题库：专属项（随题库类型切换显示）----
    Field("siliconflow_key", "tiku", "API Key", "secret", group="SiliconFlow",
          hint="cloud.siliconflow.cn/account/ak"),
    Field("siliconflow_model", "tiku", "模型", "model_select", group="SiliconFlow",
          choices=SILICONFLOW_MODELS, hint="可直接输入任意模型名"),
    Field("siliconflow_endpoint", "tiku", "Endpoint", "str", group="SiliconFlow"),

    Field("deepseek_key", "tiku", "API Key", "secret", group="DeepSeek",
          hint="platform.deepseek.com 申请，形如 sk-..."),
    Field("deepseek_model", "tiku", "模型", "model_select", group="DeepSeek",
          choices=DEEPSEEK_MODELS,
          hint="deepseek-flash（V4.1 Flash，快）/ deepseek-v4-pro（强推理）"),
    Field("deepseek_thinking", "tiku", "启用思考模式", "bool", group="DeepSeek",
          hint="发送 thinking=enabled；旧名 deepseek-reasoner 无需开启"),
    Field("deepseek_reasoning_effort", "tiku", "思考强度", "choice", group="DeepSeek",
          choices=DEEPSEEK_EFFORTS, hint="thinking 开启时生效，high 最准也最慢"),
    Field("deepseek_endpoint", "tiku", "Endpoint", "str", group="DeepSeek",
          hint="https://api.deepseek.com/chat/completions；填 base_url 会自动补全"),
    Field("deepseek_temperature", "tiku", "温度(0~2)", "float", group="DeepSeek",
          minimum=0, maximum=2),

    Field("endpoint", "tiku", "Endpoint", "str", group="AI",
          hint="OpenAI 兼容，通常带 /v1"),
    Field("key", "tiku", "API Key", "secret", group="AI"),
    Field("model", "tiku", "模型", "str", group="AI"),
    Field("http_proxy", "tiku", "请求代理", "str", group="AI"),

    Field("go_authorization", "tiku", "Authorization", "secret", group="TikuGo",
          hint="公众号「一之哥哥」申请，可留空"),
    Field("go_min_interval", "tiku", "最小请求间隔(秒)", "float", group="TikuGo", minimum=0),
    Field("go_retry_times", "tiku", "重试次数", "int", group="TikuGo", minimum=0),
    Field("go_retry_backoff", "tiku", "退避倍数", "float", group="TikuGo", minimum=1),

    Field("likeapi_model", "tiku", "模型", "model_select", group="TikuLike",
          choices=["glm-4.5-air", "glm-4.5", "gpt-4o-mini"],
          hint="LIKE 知识库可用模型"),
    Field("likeapi_search", "tiku", "启用联网搜索", "bool", group="TikuLike"),
    Field("likeapi_vision", "tiku", "启用视觉能力", "bool", group="TikuLike"),
    Field("likeapi_retry", "tiku", "自动重试", "bool", group="TikuLike"),
    Field("likeapi_retry_times", "tiku", "最大重试次数", "int", group="TikuLike",
          minimum=0),

    Field("url", "tiku", "TikuAdapter 地址", "str", group="TikuAdapter",
          hint="自建 tikuAdapter 的地址"),

    Field("manual_mode_default", "tiku", "默认输入模式", "choice",
          choices=["batch", "single"], group="TikuManual",
          hint="batch 一次输入所有题 / single 一题一输入"),
    Field("manual_mode_separator", "tiku", "批量答案分隔符", "str", group="TikuManual",
          hint="分号 ; 、逗号 , 、space 或 newline"),

    Field("provider", "notification", "推送服务", "choice", choices=NOTIFY_PROVIDERS),
    Field("url", "notification", "推送 URL", "str"),
]

SECTION_TITLES = {
    "common": "账号与学习",
    "tiku": "题库与答题",
    "notification": "外部通知",
}

SECTION_FIELDS = {"common": [], "tiku": [], "notification": []}
for _f in FIELDS:
    SECTION_FIELDS[_f.section].append(_f)


def common_tiku_fields():
    """题库里常驻显示的公共项。"""
    return [f for f in SECTION_FIELDS["tiku"] if f.group == "common"]


def provider_fields(name):
    """某个题库类型的专属配置项。"""
    return [f for f in SECTION_FIELDS["tiku"] if f.group == name]


PROVIDER_HINTS = {
    "SiliconFlow": "硅基流动：填 API Key 即可，模型可用 DeepSeek-V3.2 / R1。",
    "DeepSeek": "DeepSeek 官方：base_url api.deepseek.com；flash 快、v4-pro 强推理，可开思考模式。",
    "UI": "界面答题：不调用任何接口，章节检测/考试题直接弹窗让你作答。",
    "AI": "任意 OpenAI 兼容服务，需要 Endpoint、Key、模型名。",
    "TikuGo": "GO题：可留空 Authorization，限流时按间隔重试。",
    "TikuYanxi": "言溪题库：Token 在公用项「题库 Token」里填。",
    "TikuLike": "LIKE 知识库：Token 在公用项里填，可联网/看图。",
    "TikuAdapter": "TikuAdapter：填自建服务地址。",
    "TikuManual": "命令行手动：内核 input() 会桥接到界面弹窗。",
}


def default_profile():
    return {
        "version": 2,
        "common": copy.deepcopy(COMMON_DEFAULTS),
        "tiku": copy.deepcopy(TIKU_DEFAULTS),
        "notification": copy.deepcopy(NOTIFICATION_DEFAULTS),
    }


def normalize(profile):
    base = default_profile()
    if not isinstance(profile, dict):
        return base
    for section in base:
        if section == "version":
            continue
        incoming = profile.get(section) or {}
        if isinstance(incoming, dict):
            base[section].update({k: v for k, v in incoming.items() if v is not None})
    base["common"]["course_list"] = _as_text(base["common"].get("course_list", ""))
    return base


def _as_text(value):
    if isinstance(value, (list, tuple)):
        return ",".join(str(v).strip() for v in value if str(v).strip())
    return "" if value is None else str(value)


def as_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def to_core_profile(profile):
    """把 UI profile 变成内核期望的类型（bool/str 混合）。"""
    prof = normalize(profile)
    common = prof["common"]
    core_common = {
        "username": str(common.get("username", "")).strip(),
        "password": str(common.get("password", "")).strip(),
        "use_cookies": as_bool(common.get("use_cookies")),
        "course_list": _as_text(common.get("course_list", "")),
        "speed": str(common.get("speed", "1")),
        "jobs": str(common.get("jobs", "1")),
        "notopen_action": "retry",
        "retry_interval": str(common.get("retry_interval", "1.0")),
        "work_redo_enabled": as_bool(common.get("work_redo_enabled")),
        "work_max_retries": str(common.get("work_max_retries", "3")),
        "add_learning_count": as_bool(common.get("add_learning_count")),
        "target_count": str(common.get("target_count", "100")),
    }
    tiku = {k: _as_text(v) if not isinstance(v, bool) else ("true" if v else "false")
            for k, v in prof["tiku"].items()}
    notif = {k: _as_text(v) for k, v in prof["notification"].items()}
    return {"version": 2, "common": core_common, "tiku": tiku, "notification": notif}


def load_profile(task_name):
    path = paths.profile_path(task_name)
    if not os.path.exists(path):
        return default_profile()
    try:
        with open(path, "r", encoding="utf-8") as f:
            return normalize(json.load(f))
    except Exception:
        return default_profile()


def save_profile(task_name, profile):
    prof = normalize(profile)
    os.makedirs(paths.task_dir(task_name), exist_ok=True)
    with open(paths.profile_path(task_name), "w", encoding="utf-8") as f:
        json.dump(prof, f, ensure_ascii=False, indent=2)
    write_config_ini(task_name, prof)
    return prof


def write_config_ini(task_name, profile):
    """生成内核/旧工具都能读的 config.ini。"""
    prof = to_core_profile(profile)
    parser = configparser.ConfigParser()
    parser.optionxform = str
    parser.add_section("common")
    for key in [
        "use_cookies", "username", "password", "course_list", "speed", "jobs",
        "notopen_action", "retry_interval", "work_redo_enabled", "work_max_retries",
        "add_learning_count", "target_count",
    ]:
        value = prof["common"].get(key, "")
        if isinstance(value, bool):
            value = "true" if value else "false"
        parser.set("common", key, str(value))
    parser.add_section("tiku")
    for key, value in prof["tiku"].items():
        parser.set("tiku", key, str(value))
    parser.add_section("notification")
    for key, value in prof["notification"].items():
        parser.set("notification", key, str(value))
    path = paths.config_ini_path(task_name)
    with open(path, "w", encoding="utf-8") as f:
        parser.write(f)
    return path


def migrate_from_ini(task_name):
    """把旧版 config.ini 迁移成 profile；返回 (profile, 是否迁移)。"""
    ini_path = paths.config_ini_path(task_name)
    if not os.path.exists(ini_path):
        return default_profile(), False
    return _parse_ini_file(ini_path), True


def migrate_root_config():
    """把项目根目录下的旧 config.ini 迁移成 profile（首次启动时导入为默认任务）。"""
    ini_path = os.path.join(paths.BASE_DIR, paths.LEGACY_CONFIG_NAME)
    if not os.path.exists(ini_path):
        return None
    prof = _parse_ini_file(ini_path)
    if not str(prof["common"].get("username", "")).strip():
        return None
    return prof


def _parse_ini_file(ini_path):
    parser = configparser.ConfigParser()
    try:
        parser.read(ini_path, encoding="utf-8")
    except Exception:
        parser.read(ini_path, encoding="gbk", errors="ignore")
    prof = default_profile()
    bool_keys = {"use_cookies", "work_redo_enabled", "add_learning_count",
                 "submit", "check_llm_connection", "likeapi_search",
                 "likeapi_vision", "likeapi_retry"}
    for section in ("common", "tiku", "notification"):
        if not parser.has_section(section):
            continue
        for key, value in parser.items(section):
            if key not in prof[section]:
                continue
            if key in bool_keys:
                prof[section][key] = as_bool(value)
            else:
                prof[section][key] = value
    if not prof["tiku"].get("provider"):
        prof["tiku"]["provider"] = TIKU_DEFAULTS["provider"]
    return prof


def has_profile(task_name):
    return os.path.exists(paths.profile_path(task_name))


def provider_chain(profile):
    raw = str(normalize(profile)["tiku"].get("provider", "") or "")
    return [name.strip() for name in raw.split(",") if name.strip()]


# ------------------------------------------------------------------ 模板与批量应用
ACCOUNT_KEYS = {"username", "password", "use_cookies", "course_list"}
LEARN_KEYS = {"speed", "jobs", "retry_interval", "work_redo_enabled",
              "work_max_retries", "add_learning_count", "target_count"}
PART_LABELS = {
    "tiku": "题库与答题配置",
    "learn": "学习参数（倍速/并发/重试/次数）",
    "notification": "外部通知",
    "account": "账号与密码（危险）",
}


def template_path():
    return os.path.join(paths.BASE_DIR, "template.json")


def load_template():
    path = template_path()
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return normalize(json.load(handle))
    except Exception:
        return None


def save_template(profile):
    prof = normalize(profile)
    path = template_path()
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(prof, handle, ensure_ascii=False, indent=2)
    return path


def template_summary():
    path = template_path()
    if not os.path.exists(path):
        return "未设置默认模板"
    stamp = os.path.getmtime(path)
    import time as _time
    return f"默认模板：{_time.strftime('%Y-%m-%d %H:%M', _time.localtime(stamp))}"


def merge_into(target, source, parts=("tiku", "learn", "notification"),
               include_account=False):
    """把 source 的指定部分合并进 target，返回新的 profile（不动其它字段）。"""
    result = normalize(target)
    source = normalize(source)
    parts = set(parts)
    if "tiku" in parts:
        result["tiku"] = copy.deepcopy(source["tiku"])
    if "notification" in parts:
        result["notification"] = copy.deepcopy(source["notification"])
    if "learn" in parts:
        for key in LEARN_KEYS:
            result["common"][key] = source["common"].get(key, result["common"].get(key))
    if include_account or "account" in parts:
        for key in ACCOUNT_KEYS:
            result["common"][key] = source["common"].get(key, result["common"].get(key))
    return normalize(result)


def clear_account(profile):
    """新建任务用模板时清空账号，避免把一个人帐号带给所有任务。"""
    prof = normalize(profile)
    for key in ACCOUNT_KEYS:
        prof["common"][key] = False if key == "use_cookies" else ""
    return normalize(prof)


def validate(profile):
    """返回 [(level, message)]，level ∈ error/warn。"""
    prof = to_core_profile(profile)
    common = prof["common"]
    tiku = prof["tiku"]
    problems = []

    if not as_bool(common["use_cookies"]):
        if not common["username"]:
            problems.append(("error", "手机号 / 账号不能为空"))
        if not common["password"]:
            problems.append(("error", "密码不能为空"))

    try:
        speed = float(common["speed"])
        if speed not in (1.0, 2.0):
            problems.append(("error", "视频倍速只能是 1 或 2"))
    except ValueError:
        problems.append(("error", "视频倍速必须是数字"))

    def _num(value, name, lo, hi, integer=False):
        try:
            num = float(value)
        except (TypeError, ValueError):
            problems.append(("error", f"{name} 必须是数字"))
            return
        if integer and num != int(num):
            problems.append(("error", f"{name} 必须是整数"))
            return
        if lo is not None and num < lo:
            problems.append(("error", f"{name} 不能小于 {lo}"))
        if hi is not None and num > hi:
            problems.append(("error", f"{name} 不能大于 {hi}"))

    _num(common["jobs"], "并发章节数", 1, 8, integer=True)
    _num(common["retry_interval"], "重试间隔", 0, 60)
    _num(common["work_max_retries"], "最大重做次数", 1, 10, integer=True)
    _num(common["target_count"], "学习次数目标", 1, 10000, integer=True)
    _num(tiku["cover_rate"], "最低覆盖率", 0, 1)
    _num(tiku["delay"], "搜题间隔", 0, 60)

    chain = provider_chain(profile)
    if not chain:
        problems.append(("error", "题库链不能为空"))
    unknown = [name for name in chain if name not in PROVIDER_LABEL]
    if unknown:
        problems.append(("error", f"未知题库: {', '.join(unknown)}"))
    for name in chain:
        for key in PROVIDER_REQUIRED.get(name, []):
            if not str(tiku.get(key, "")).strip():
                problems.append(("error", f"{PROVIDER_LABEL.get(name, name)} 需要填写 {PROVIDER_REQUIRED_LABEL.get(key, key)}"))

    if "DeepSeek" in chain:
        _num(tiku.get("deepseek_temperature", "0.3"), "DeepSeek 温度", 0, 2)
        if str(tiku.get("deepseek_reasoning_effort", "high")).lower() not in DEEPSEEK_EFFORTS:
            problems.append(("error", "DeepSeek 思考强度只能是 high / medium / low"))
        if "reasoner" in str(tiku.get("deepseek_model", "")).lower() \
                and str(tiku.get("deepseek_thinking", "false")) == "true":
            problems.append(("warn", "deepseek-reasoner 本身就会思考，deepseek_thinking 可以关掉"))

    if str(tiku.get("submit", "false")) == "true" and float(tiku.get("cover_rate", 0) or 0) <= 0:
        problems.append(("warn", "开启自动提交但覆盖率为 0，可能会提交空答案"))

    if not str(prof["notification"].get("url", "")).strip():
        problems.append(("warn", "未填写推送 URL，任务结束时不会发送外部通知"))

    if int(float(common["jobs"])) > 2:
        problems.append(("warn", "并发章节数大于 2 容易触发超星风控"))
    return problems


def export_summary(profile):
    prof = to_core_profile(profile)
    chain = " → ".join(PROVIDER_LABEL.get(n, n) for n in provider_chain(profile))
    return {
        "账号": prof["common"]["username"] or "(空)",
        "题库链": chain or "(空)",
        "倍速": prof["common"]["speed"],
        "并发": prof["common"]["jobs"],
    }

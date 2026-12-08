# -*- coding: utf-8 -*-
"""路径常量：UI 与内核（base/）分层放置，任务数据全部落在 roaming/ 下。

打包成 exe 后：
    程序资源在 sys._MEIPASS（由 PyInstaller 解包），
    用户数据（roaming / template.json / 日志）放在 exe 旁边的「学习通管理器数据」目录，
    避免解包目录每次运行都被清空。
"""

import os
import sys

FROZEN = bool(getattr(sys, "frozen", False))

if FROZEN:
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
    BASE_DIR = os.path.join(APP_DIR, "学习通管理器数据")
    CORE_DIR = getattr(sys, "_MEIPASS", APP_DIR)
    AGENT_PATH = None
else:
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    CORE_DIR = os.path.join(BASE_DIR, "base")
    AGENT_PATH = os.path.join(CORE_DIR, "agent.py")

ROAMING_DIR = os.path.join(BASE_DIR, "roaming")
SETTINGS_PATH = os.path.join(BASE_DIR, "editor_settings.ini")
UI_STATE_PATH = os.path.join(BASE_DIR, "ui_state.json")
PROFILE_NAME = "task.json"
LEGACY_CONFIG_NAME = "config.ini"

# 程序目录不可写时的后备数据目录（一些电脑把 exe 放在 Program Files / 只读盘符 /
# 被 Windows 受控文件夹访问限制的目录，此时写 task.json 会抛权限异常）
APPDATA_DIR = os.path.join(
    os.environ.get("APPDATA") or os.path.expanduser("~"), "学习通管理器数据")
NOTICE = ""


def _writable(path):
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, ".write_probe")
        with open(probe, "w", encoding="utf-8") as handle:
            handle.write("ok")
        os.remove(probe)
        return True
    except Exception:  # noqa: BLE001
        return False


def ensure_dirs():
    """确保数据目录可写；不可写时自动切到 %APPDATA%，并给出提示。"""
    global BASE_DIR, ROAMING_DIR, SETTINGS_PATH, UI_STATE_PATH, NOTICE
    if not _writable(BASE_DIR):
        if os.path.abspath(APPDATA_DIR) != os.path.abspath(BASE_DIR) and _writable(APPDATA_DIR):
            NOTICE = ("程序目录不可写（可能在 Program Files 或受保护目录），"
                      f"数据已改存到：{APPDATA_DIR}")
            BASE_DIR = APPDATA_DIR
            ROAMING_DIR = os.path.join(BASE_DIR, "roaming")
            SETTINGS_PATH = os.path.join(BASE_DIR, "editor_settings.ini")
            UI_STATE_PATH = os.path.join(BASE_DIR, "ui_state.json")
        else:
            NOTICE = f"数据目录不可写：{BASE_DIR}，保存设置可能失败"
    try:
        os.makedirs(ROAMING_DIR, exist_ok=True)
    except Exception:  # noqa: BLE001
        pass


def task_dir(name):
    return os.path.join(ROAMING_DIR, name)


def profile_path(name):
    return os.path.join(task_dir(name), PROFILE_NAME)


def config_ini_path(name):
    return os.path.join(task_dir(name), LEGACY_CONFIG_NAME)


def pythonw():
    """优先用 pythonw 启动内核，避免弹出黑色控制台。"""
    exe = sys.executable
    if not exe:
        return "python"
    folder, name = os.path.split(exe)
    if name.lower() == "python.exe":
        candidate = os.path.join(folder, "pythonw.exe")
        if os.path.exists(candidate):
            return candidate
    return exe


def agent_command(workdir, profile, port):
    """启动内核进程的命令行。

    开发模式：python(w) -u base/agent.py --workdir ... --profile ... --port ...
    打包模式：同一个 exe 带 --agent 参数重新启动，进入内核模式（无新窗口）。
    """
    if FROZEN:
        return [sys.executable, "--agent", "--workdir", workdir,
                "--profile", profile, "--port", str(port)]
    return [pythonw(), "-u", AGENT_PATH, "--workdir", workdir,
            "--profile", profile, "--port", str(port)]

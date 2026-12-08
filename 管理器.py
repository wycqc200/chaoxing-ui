# -*- coding: utf-8 -*-
"""学习通任务管理器 · 入口。

两种启动模式：
    默认          打开界面
    --agent ...   内核模式（打包成 exe 后由界面用同一 exe 重新启动，走 JSON 管道）

架构：
    base/           内核（Chaoxing API、题库、刷课调度）
    base/agent.py   内核代理：JSON 事件流 + 命令通道
    manager/        UI 层：任务档案、内核客户端、任务状态机、界面
    roaming/<任务>/ 每个任务的运行目录（task.json / config.ini / cookies.txt / chaoxing.log）
"""

import os
import sys
import traceback

FROZEN = bool(getattr(sys, "frozen", False))
BASE = os.path.dirname(os.path.abspath(__file__))
if not FROZEN and BASE not in sys.path:
    sys.path.insert(0, BASE)


def _fix_stdio():
    """windowed 打包时 sys.stdout/stderr 可能是 None，避免 print 直接崩。"""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def run_agent_mode():
    """--agent：把当前进程变成内核代理（供界面以子进程方式驱动）。"""
    core = os.path.join(BASE, "base")
    if not FROZEN and os.path.isdir(core) and core not in sys.path:
        sys.path.insert(0, core)
    import agent  # noqa: E402

    agent.main()
    return 0


def main():
    if "--agent" in sys.argv:
        sys.argv.remove("--agent")
        return run_agent_mode()

    _fix_stdio()

    try:
        import tkinter  # noqa: F401
    except Exception:
        print("当前环境缺少 tkinter，无法启动界面。")
        return 1

    from manager import paths
    paths.ensure_dirs()

    try:
        from manager.ui.app import main as run_ui
    except Exception:
        traceback.print_exc()
        return 1

    run_ui()
    return 0


if __name__ == "__main__":
    sys.exit(main())

# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：单文件 windowed exe，内置内核代理（--agent 模式）。

    pyinstaller --noconfirm --clean build_app.spec
"""

import os
import shutil
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.abspath(SPEC))


def _r(*parts):
    return os.path.join(ROOT, *parts)


def _python_prefix():
    candidates = [os.path.dirname(sys.executable), sys.base_prefix, sys.prefix]
    for candidate in candidates:
        if candidate and os.path.isdir(os.path.join(candidate, "tcl")):
            return candidate
    return sys.base_prefix


def _extract_lib(zip_name, inner_dir, dest):
    """Python 3.14 的 Tcl/Tk 9 把脚本库塞进 zip；解出来还原成 PyInstaller 要求的目录名。"""
    tcl_root = os.path.join(_python_prefix(), "tcl")
    zip_path = os.path.join(tcl_root, zip_name)
    if not os.path.exists(zip_path):
        return []
    out = tempfile.mkdtemp(prefix="pytk_")
    with zipfile.ZipFile(zip_path) as archive:
        for name in archive.namelist():
            if not name.startswith(inner_dir + "/") or name.endswith("/"):
                continue
            rel = name[len(inner_dir) + 1:]
            target = os.path.join(out, rel.replace("/", os.sep))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with archive.open(name) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
    return [((out, dest))]


tcl_datas = _extract_lib("libtcl9.0.4.zip", "tcl_library", "_tcl_data")
tk_datas = _extract_lib("libtk9.0.4.zip", "tk_library", "_tk_data")


hidden = [
    "agent",
    "exam",
    "main",
    "_tkinter",
    "tkinter",
    "tkinter.ttk",
    "tkinter.font",
    "tkinter.messagebox",
    "tkinter.simpledialog",
    "tkinter.filedialog",
    "tkinter.scrolledtext",
    "api",
    "api.answer",
    "api.answer_check",
    "api.base",
    "api.captcha",
    "api.cipher",
    "api.config",
    "api.cookies",
    "api.cxsecret_font",
    "api.decode",
    "api.errors",
    "api.exceptions",
    "api.font_decoder",
    "api.live",
    "api.live_process",
    "api.logger",
    "api.notification",
    "api.process",
    "manager",
    "manager.agent_client",
    "manager.paths",
    "manager.profile",
    "manager.task_store",
    "manager.ui",
    "manager.ui.app",
    "manager.ui.cdp",
    "manager.ui.exam_browser",
    "manager.ui.dialogs",
    "manager.ui.kit",
    "manager.ui.pages",
    "PIL.Image",
]

excludes = [
    "ddddocr",
    "onnxruntime",
    "cv2",
    "numpy",
    "flask",
    "celery",
    "sqlalchemy",
    "matplotlib",
    "pandas",
    "scipy",
    "IPython",
    "pytest",
    "unittest",
    "pydoc",
]

datas = [
    (_r("base", "resource", "font_map_table.json"), "resource"),
] + tcl_datas + tk_datas

a = Analysis(
    [_r("管理器.py")],
    pathex=[ROOT, _r("base")],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="学习通管理器",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=_r("assets", "app.ico"),
)

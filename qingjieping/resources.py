"""资源路径与用户数据目录。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from . import APP_ID


def resource_path(relative: str) -> Path:
    """返回打包后（PyInstaller）或源码运行时的资源绝对路径。"""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / relative
    return Path(__file__).resolve().parent.parent / relative


def data_dir() -> Path:
    """返回配置与日志目录，可用 QINGJIEPING_DATA_DIR 覆盖（便于测试或便携使用）。"""
    override = os.environ.get("QINGJIEPING_DATA_DIR")
    if override:
        base = Path(override).expanduser()
    else:
        appdata = os.environ.get("APPDATA")
        base = (Path(appdata) / APP_ID) if appdata else (Path.home() / f".{APP_ID.lower()}")
    base.mkdir(parents=True, exist_ok=True)
    return base

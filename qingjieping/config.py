"""配置加载与保存。"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Dict, Optional

from .hotkey import parse_hotkey
from .resources import data_dir

DEFAULT_CONFIG: Dict[str, object] = {
    "region_hotkey": "Ctrl+Alt+A",
    "fullscreen_hotkey": "Ctrl+Alt+F",
    "show_toast": True,
}


def config_path() -> Path:
    return data_dir() / "config.json"


def normalize_config(raw: object) -> Dict[str, object]:
    cfg: Dict[str, object] = dict(DEFAULT_CONFIG)
    if isinstance(raw, dict):
        for key, default in DEFAULT_CONFIG.items():
            value = raw.get(key)
            if isinstance(value, type(default)):
                cfg[key] = value

    for key in ("region_hotkey", "fullscreen_hotkey"):
        text = cfg[key]
        if key == "fullscreen_hotkey" and isinstance(text, str) and text.strip() == "":
            cfg[key] = ""
            continue
        spec = parse_hotkey(text)
        if spec is not None:
            cfg[key] = spec.text
        else:
            cfg[key] = DEFAULT_CONFIG[key]

    if cfg["fullscreen_hotkey"] and cfg["fullscreen_hotkey"] == cfg["region_hotkey"]:
        fallback = DEFAULT_CONFIG["fullscreen_hotkey"]
        cfg["fullscreen_hotkey"] = fallback if fallback != cfg["region_hotkey"] else ""
    return cfg


def load_config(path: Optional[Path] = None) -> Dict[str, object]:
    file = Path(path) if path is not None else config_path()
    try:
        raw = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = None
    return normalize_config(raw)


def save_config(config: Dict[str, object], path: Optional[Path] = None) -> None:
    file = Path(path) if path is not None else config_path()
    file.parent.mkdir(parents=True, exist_ok=True)
    normalized = normalize_config(config)
    # 保留“全屏快捷键留空（关闭）”这一合法设置
    if isinstance(config.get("fullscreen_hotkey"), str) and config["fullscreen_hotkey"].strip() == "":
        normalized["fullscreen_hotkey"] = ""
    data = {
        "region_hotkey": normalized["region_hotkey"],
        "fullscreen_hotkey": normalized["fullscreen_hotkey"],
        "show_toast": bool(normalized["show_toast"]),
    }
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    tmp = file.with_name(file.name + ".tmp")
    try:
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, file)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass

"""全局快捷键的解析、格式化与录制辅助。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

# RegisterHotKey / GetAsyncKeyState 修饰键位
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

MODIFIER_ORDER = (
    ("Ctrl", MOD_CONTROL),
    ("Alt", MOD_ALT),
    ("Shift", MOD_SHIFT),
    ("Win", MOD_WIN),
)

_MOD_ALIASES = {
    "ctrl": "Ctrl",
    "control": "Ctrl",
    "alt": "Alt",
    "shift": "Shift",
    "win": "Win",
    "windows": "Win",
    "super": "Win",
    "meta": "Win",
}

# 支持的按键：显示名称 -> 虚拟键码
VK_BY_NAME: Dict[str, int] = {}
for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
    VK_BY_NAME[_c] = ord(_c)
for _i in range(1, 25):
    VK_BY_NAME[f"F{_i}"] = 0x70 + (_i - 1)
VK_BY_NAME.update(
    {
        "PrintScreen": 0x2C,
        "ScrollLock": 0x91,
        "Pause": 0x13,
        "Insert": 0x2D,
        "Delete": 0x2E,
        "Home": 0x24,
        "End": 0x23,
        "PageUp": 0x21,
        "PageDown": 0x22,
        "Up": 0x26,
        "Down": 0x28,
        "Left": 0x25,
        "Right": 0x27,
        "Space": 0x20,
    }
)

NAME_BY_VK: Dict[int, str] = {vk: name for name, vk in VK_BY_NAME.items()}

_KEY_ALIASES: Dict[str, str] = {name.lower(): name for name in VK_BY_NAME}
_KEY_ALIASES.update(
    {
        "print": "PrintScreen",
        "prtsc": "PrintScreen",
        "prtscn": "PrintScreen",
        "printscr": "PrintScreen",
        "sysrq": "PrintScreen",
        "sysreq": "PrintScreen",
        "prior": "PageUp",
        "pgup": "PageUp",
        "next": "PageDown",
        "pgdn": "PageDown",
        "pgdown": "PageDown",
        "scrolllock": "ScrollLock",
        "scroll": "ScrollLock",
        "spacebar": "Space",
        "ins": "Insert",
        "del": "Delete",
        "esc": "UnsupportedEscape",
    }
)

# Tk keysym 与内部按键名的对应
_KEYSYM_NAMES: Dict[str, str] = {
    "Prior": "PageUp",
    "Next": "PageDown",
    "Print": "PrintScreen",
    "Sys_Req": "PrintScreen",
    "Scroll_Lock": "ScrollLock",
    "Insert": "Insert",
    "Delete": "Delete",
    "Home": "Home",
    "End": "End",
    "Pause": "Pause",
    "Up": "Up",
    "Down": "Down",
    "Left": "Left",
    "Right": "Right",
    "space": "Space",
}

_MODIFIER_KEYSYMS = {
    "Control_L", "Control_R", "Alt_L", "Alt_R", "Shift_L", "Shift_R",
    "Win_L", "Win_R", "Super_L", "Super_R", "Meta_L", "Meta_R",
    "ISO_Level3_Shift", "Mode_switch",
}
_MODIFIER_VKS = {0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5}


class InvalidHotkey(ValueError):
    """用户录制或输入了不可用的快捷键组合。"""


@dataclass(frozen=True)
class HotkeySpec:
    modifiers: int
    vk: int
    text: str

    @property
    def register_modifiers(self) -> int:
        return self.modifiers | MOD_NOREPEAT


def format_modifiers(modifiers: int) -> str:
    return "+".join(name for name, bit in MODIFIER_ORDER if modifiers & bit)


def standalone_allowed(key_name: str) -> bool:
    """没有修饰键时，只允许功能键与 PrintScreen 单独作为全局快捷键。"""
    vk = VK_BY_NAME.get(key_name)
    return vk is not None and (0x70 <= vk <= 0x87 or key_name == "PrintScreen")


def make_hotkey(modifiers: int, key_name: str) -> HotkeySpec:
    canonical = _KEY_ALIASES.get(key_name.strip().lower())
    if canonical is None or canonical not in VK_BY_NAME:
        raise InvalidHotkey("不支持的按键，请换一个组合。")
    mods = modifiers & (MOD_ALT | MOD_CONTROL | MOD_SHIFT | MOD_WIN)
    if mods == 0 and not standalone_allowed(canonical):
        raise InvalidHotkey("需要同时按下 Ctrl、Alt、Shift 或 Win 中的一个修饰键。")
    text = "+".join(x for x in (format_modifiers(mods), canonical) if x)
    return HotkeySpec(modifiers=mods, vk=VK_BY_NAME[canonical], text=text)


def parse_hotkey(text: object) -> Optional[HotkeySpec]:
    """解析配置文本；无效时返回 None。"""
    if not isinstance(text, str):
        return None
    raw = text.strip()
    if not raw:
        return None
    tokens = [part.strip() for part in raw.split("+")]
    if any(not part for part in tokens):
        return None
    modifiers = 0
    key_name: Optional[str] = None
    for token in tokens:
        low = token.lower()
        if low in _MOD_ALIASES:
            canonical_mod = _MOD_ALIASES[low]
            bit = dict((name, bit) for name, bit in MODIFIER_ORDER)[canonical_mod]
            modifiers |= bit
            continue
        canonical = _KEY_ALIASES.get(low)
        if canonical is None:
            canonical = next((name for name in VK_BY_NAME if name.lower() == low), None)
        if canonical is None or canonical not in VK_BY_NAME or key_name is not None:
            return None
        key_name = canonical
    if key_name is None:
        return None
    try:
        return make_hotkey(modifiers, key_name)
    except InvalidHotkey:
        return None


def is_modifier_event(keysym: str, keycode: int) -> bool:
    return keysym in _MODIFIER_KEYSYMS or keycode in _MODIFIER_VKS


def key_name_from_event(keysym: str, keycode: int) -> Optional[str]:
    """将 Tk 键盘事件转换为内部按键名，无法识别时返回 None。"""
    if keysym in _KEYSYM_NAMES:
        return _KEYSYM_NAMES[keysym]
    if keysym and len(keysym) == 1 and keysym.isascii() and keysym.isalnum():
        return keysym.upper()
    upper = keysym.upper() if keysym else ""
    if upper in VK_BY_NAME:
        return upper
    if upper.startswith("KP_") and upper[3:] in VK_BY_NAME:
        return upper[3:]
    if keycode in NAME_BY_VK:
        return NAME_BY_VK[keycode]
    return None

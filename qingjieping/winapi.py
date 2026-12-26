"""Win32 基础能力：DPI、显示器、剪贴板、前台窗口、单实例与开机自启。"""
from __future__ import annotations

import ctypes
import io
import os
import struct
import sys
import time
import winreg
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

from . import APP_ID
from .hotkey import MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

# ---------------------------------------------------------------- 基础类型

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(
    LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

MONITOR_DEFAULTTONEAREST = 2

CF_DIB = 8
GMEM_MOVEABLE = 0x0002
ERROR_ALREADY_EXISTS = 183


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD),
    ]


@dataclass(frozen=True)
class MonitorArea:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top


@dataclass(frozen=True)
class MonitorInfo:
    monitor: MonitorArea
    work: MonitorArea


# ---------------------------------------------------------------- 函数原型

def _proto(func, argtypes, restype):
    func.argtypes = argtypes
    func.restype = restype
    return func


_proto(user32.GetSystemMetrics, [ctypes.c_int], ctypes.c_int)
_proto(user32.MonitorFromPoint, [POINT, wintypes.DWORD], wintypes.HMONITOR)
_proto(user32.GetMonitorInfoW, [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)], wintypes.BOOL)
_proto(user32.GetCursorPos, [ctypes.POINTER(POINT)], wintypes.BOOL)
_proto(user32.GetDoubleClickTime, [], wintypes.UINT)
_proto(user32.GetAsyncKeyState, [ctypes.c_int], ctypes.c_short)
_proto(user32.GetForegroundWindow, [], wintypes.HWND)
_proto(user32.SetForegroundWindow, [wintypes.HWND], wintypes.BOOL)
_proto(user32.IsWindow, [wintypes.HWND], wintypes.BOOL)
_proto(user32.GetParent, [wintypes.HWND], wintypes.HWND)
_proto(user32.GetWindowThreadProcessId, [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD)
_proto(user32.AttachThreadInput, [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL], wintypes.BOOL)
_proto(user32.BringWindowToTop, [wintypes.HWND], wintypes.BOOL)
_proto(user32.SetFocus, [wintypes.HWND], wintypes.HWND)
_proto(user32.AllowSetForegroundWindow, [wintypes.DWORD], wintypes.BOOL)
_proto(kernel32.GetCurrentThreadId, [], wintypes.DWORD)
_proto(user32.MessageBoxW, [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT], ctypes.c_int)

_proto(user32.OpenClipboard, [wintypes.HWND], wintypes.BOOL)
_proto(user32.EmptyClipboard, [], wintypes.BOOL)
_proto(user32.SetClipboardData, [wintypes.UINT, wintypes.HANDLE], wintypes.HANDLE)
_proto(user32.CloseClipboard, [], wintypes.BOOL)
_proto(user32.RegisterClipboardFormatW, [wintypes.LPCWSTR], wintypes.UINT)

_proto(kernel32.GlobalAlloc, [wintypes.UINT, ctypes.c_size_t], wintypes.HGLOBAL)
_proto(kernel32.GlobalLock, [wintypes.HGLOBAL], wintypes.LPVOID)
_proto(kernel32.GlobalUnlock, [wintypes.HGLOBAL], wintypes.BOOL)
_proto(kernel32.GlobalFree, [wintypes.HGLOBAL], wintypes.HGLOBAL)

_proto(kernel32.CreateMutexW, [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR], wintypes.HANDLE)
_proto(kernel32.CloseHandle, [wintypes.HANDLE], wintypes.BOOL)
_proto(kernel32.GetModuleHandleW, [wintypes.LPCWSTR], wintypes.HMODULE)
_proto(user32.FindWindowW, [wintypes.LPCWSTR, wintypes.LPCWSTR], wintypes.HWND)
_proto(user32.PostMessageW, [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM], wintypes.BOOL)


# ---------------------------------------------------------------- DPI 与显示器

def enable_dpi_awareness() -> None:
    """在创建任何窗口前开启 Per-Monitor V2 DPI 感知，保证坐标与物理像素一致。"""
    try:
        func = user32.SetProcessDpiAwarenessContext
        func.argtypes = [ctypes.c_void_p]
        func.restype = wintypes.BOOL
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 == -4
        if func(ctypes.c_void_p(-4)):
            return
    except (AttributeError, OSError):
        pass
    try:
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
        func = shcore.SetProcessDpiAwareness
        func.argtypes = [ctypes.c_int]
        func.restype = ctypes.c_long
        if func(2) == 0:  # PROCESS_PER_MONITOR_DPI_AWARE
            return
    except (AttributeError, OSError):
        pass
    try:
        func = user32.SetProcessDPIAware
        func.argtypes = []
        func.restype = wintypes.BOOL
        func()
    except (AttributeError, OSError):
        pass


def _area(rect: RECT) -> MonitorArea:
    return MonitorArea(int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))


def get_virtual_screen() -> Tuple[int, int, int, int]:
    """返回整个虚拟桌面的 (x, y, width, height)，多屏时 x/y 可能为负。"""
    x = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    y = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    w = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    h = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    if w <= 0 or h <= 0:
        w = user32.GetSystemMetrics(0) or 1920
        h = user32.GetSystemMetrics(1) or 1080
        x, y = 0, 0
    return int(x), int(y), int(w), int(h)


def get_cursor_pos() -> Tuple[int, int]:
    pt = POINT()
    if user32.GetCursorPos(ctypes.byref(pt)):
        return int(pt.x), int(pt.y)
    return 0, 0


def get_double_click_seconds() -> float:
    """返回系统双击时间阈值（秒），异常时退回 Windows 默认值 0.5 秒。"""
    try:
        ms = int(user32.GetDoubleClickTime())
    except Exception:
        ms = 500
    if ms <= 0:
        ms = 500
    return max(0.15, min(1.0, ms / 1000.0))


def get_double_click_distance() -> Tuple[int, int]:
    """返回系统双击允许的位置偏差（像素，SM_CXDOUBLECLK / SM_CYDOUBLECLK）。"""
    try:
        cx = int(user32.GetSystemMetrics(36))
        cy = int(user32.GetSystemMetrics(37))
    except Exception:
        cx = cy = 0
    return max(4, cx if cx > 0 else 4), max(4, cy if cy > 0 else 4)


def _default_monitor_info() -> MonitorInfo:
    x, y, w, h = get_virtual_screen()
    area = MonitorArea(x, y, x + w, y + h)
    return MonitorInfo(area, area)


def get_monitor_at(x: int, y: int) -> MonitorInfo:
    hmon = user32.MonitorFromPoint(POINT(int(x), int(y)), MONITOR_DEFAULTTONEAREST)
    if hmon:
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            return MonitorInfo(_area(info.rcMonitor), _area(info.rcWork))
    return _default_monitor_info()


def get_monitor_at_cursor() -> MonitorInfo:
    x, y = get_cursor_pos()
    return get_monitor_at(x, y)


# ---------------------------------------------------------------- 修饰键 / 前台窗口

def get_active_modifiers() -> int:
    mods = 0
    if user32.GetAsyncKeyState(0x11) & 0x8000:  # VK_CONTROL
        mods |= MOD_CONTROL
    if user32.GetAsyncKeyState(0x12) & 0x8000:  # VK_MENU (Alt)
        mods |= MOD_ALT
    if user32.GetAsyncKeyState(0x10) & 0x8000:  # VK_SHIFT
        mods |= MOD_SHIFT
    if (user32.GetAsyncKeyState(0x5B) & 0x8000) or (user32.GetAsyncKeyState(0x5C) & 0x8000):
        mods |= MOD_WIN
    return mods


def get_foreground_window():
    return user32.GetForegroundWindow()


def set_foreground_window(hwnd) -> bool:
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    return bool(user32.SetForegroundWindow(hwnd))


def is_window(hwnd) -> bool:
    return bool(hwnd and user32.IsWindow(hwnd))


def toplevel_hwnd(winfo_id: int) -> int:
    """由 Tk 的 winfo_id() 取得真正的顶层窗口句柄（跳过 Tk 的包装子窗口）。"""
    inner = int(winfo_id)
    parent = user32.GetParent(inner)
    return int(parent) if parent else inner


def force_foreground_window(hwnd) -> bool:
    """把本进程的窗口带到前台并激活。

    托盘回调、托盘菜单或二次启动触发设置窗口时，Windows 的前台锁定策略可能
    只允许窗口显示在最上层，却不让它获得键盘焦点。这里临时附加输入线程，
    确保设置窗口真正成为前台窗口（由用户的点击/启动操作触发，符合预期）。
    """
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    hwnd = int(hwnd)
    fg = user32.GetForegroundWindow()
    if fg and int(fg) == hwnd:
        return True
    current_tid = int(kernel32.GetCurrentThreadId())
    fg_tid = int(user32.GetWindowThreadProcessId(fg, None)) if fg else 0
    attached = []
    try:
        if fg_tid and fg_tid != current_tid:
            if user32.AttachThreadInput(current_tid, fg_tid, True):
                attached.append(fg_tid)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        user32.SetFocus(hwnd)
    except Exception:
        pass
    finally:
        for tid in reversed(attached):
            user32.AttachThreadInput(current_tid, tid, False)
    fg_now = user32.GetForegroundWindow()
    return bool(fg_now and int(fg_now) == hwnd)


# ---------------------------------------------------------------- 剪贴板

class ClipboardError(RuntimeError):
    pass


def _dib_bytes(image) -> bytes:
    """将图像转换为 CF_DIB 所需的 BITMAPINFOHEADER + 像素数据。"""
    rgb = image.convert("RGB")
    buf = io.BytesIO()
    rgb.save(buf, format="BMP")
    raw = buf.getvalue()
    # 跳过 14 字节的 BITMAPFILEHEADER，剩余部分即 CF_DIB（BITMAPINFOHEADER + 像素）
    if len(raw) <= 14 + 40:
        raise ClipboardError("无法生成位图数据")
    dib = raw[14:]
    if struct.unpack_from("<I", dib, 0)[0] < 40:
        raise ClipboardError("无法生成位图数据")
    return dib


def _png_bytes(image) -> bytes:
    rgb = image.convert("RGB")
    buf = io.BytesIO()
    rgb.save(buf, format="PNG", optimize=False)
    return buf.getvalue()


def set_clipboard_image(image, retries: int = 20, delay: float = 0.03) -> None:
    """把图像写入剪贴板（PNG + CF_DIB），随后可直接在任意程序里 Ctrl+V 粘贴。"""
    if image is None or getattr(image, "width", 0) <= 0 or getattr(image, "height", 0) <= 0:
        raise ClipboardError("截图内容为空")
    # 在打开剪贴板前完成耗时的编码，减少剪贴板被占用的时间
    png = _png_bytes(image)
    dib = _dib_bytes(image)
    png_format = int(user32.RegisterClipboardFormatW("PNG"))

    opened = False
    for attempt in range(max(1, retries)):
        if user32.OpenClipboard(None):
            opened = True
            break
        if attempt + 1 < retries:
            time.sleep(delay)
    if not opened:
        raise ClipboardError("剪贴板正被其他程序占用")

    try:
        if not user32.EmptyClipboard():
            raise ClipboardError("无法清空剪贴板")
        formats = []
        if png_format:
            formats.append((png_format, png))
        formats.append((CF_DIB, dib))
        for fmt, data in formats:
            handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
            if not handle:
                raise ClipboardError("内存不足，无法写入剪贴板")
            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                kernel32.GlobalFree(handle)
                raise ClipboardError("无法锁定剪贴板内存")
            try:
                ctypes.memmove(pointer, data, len(data))
            finally:
                kernel32.GlobalUnlock(handle)
            if not user32.SetClipboardData(fmt, handle):
                kernel32.GlobalFree(handle)
                raise ClipboardError("写入剪贴板失败")
            # 成功后内存所有权归系统，不能手动释放
    finally:
        user32.CloseClipboard()


# ---------------------------------------------------------------- 单实例

def acquire_single_instance(mutex_name: str):
    """获取命名互斥量；已有实例时返回 None。"""
    handle = kernel32.CreateMutexW(None, False, mutex_name)
    if not handle:
        return None
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return handle


def release_single_instance(handle) -> None:
    if handle:
        kernel32.CloseHandle(handle)


def signal_existing_instance(class_name: str, message: int, timeout: float = 1.5) -> bool:
    """通知已运行实例（通过隐藏窗口类名），常用于二次启动时打开设置。"""
    deadline = time.monotonic() + timeout
    while True:
        hwnd = user32.FindWindowW(class_name, None)
        if hwnd:
            # 若本进程有前台权限，授权现有实例把设置窗口切到前台
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value:
                user32.AllowSetForegroundWindow(pid.value)
            return bool(user32.PostMessageW(hwnd, message, 0, 0))
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)


def show_native_error(title: str, text: str) -> None:
    """在 Tk 尚不可用时用原生消息框提示错误。"""
    MB_OK = 0x0
    MB_ICONERROR = 0x10
    MB_SETFOREGROUND = 0x10000
    try:
        user32.MessageBoxW(None, text, title, MB_OK | MB_ICONERROR | MB_SETFOREGROUND)
    except Exception:
        pass


# ---------------------------------------------------------------- 开机自启动

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = APP_ID


def build_startup_command() -> str:
    """返回写入 HKCU Run 的命令：打包后为 exe 自身，源码运行时为 pythonw + main.py。"""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    argv0 = Path(sys.argv[0])
    if argv0.suffix.lower() == ".py" and argv0.exists():
        script = argv0.resolve()
    else:
        script = Path(__file__).resolve().parent.parent / "main.py"
    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe")
    interpreter = pythonw if pythonw.exists() else python
    return f'"{interpreter}" "{script}"'


def _run_key_path(run_key: Optional[str]) -> str:
    return run_key or os.environ.get("QINGJIEPING_RUN_KEY") or RUN_KEY_PATH


def is_startup_enabled(run_key: Optional[str] = None, value_name: Optional[str] = None) -> bool:
    path = _run_key_path(run_key)
    name = value_name or RUN_VALUE_NAME
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_QUERY_VALUE) as key:
            value, _kind = winreg.QueryValueEx(key, name)
            return bool(str(value).strip())
    except OSError:
        return False


def set_startup_enabled(enabled: bool, run_key: Optional[str] = None, value_name: Optional[str] = None) -> None:
    path = _run_key_path(run_key)
    name = value_name or RUN_VALUE_NAME
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, build_startup_command())
        else:
            try:
                winreg.DeleteValue(key, name)
            except FileNotFoundError:
                pass

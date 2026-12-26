"""系统托盘图标、隐藏消息窗口、全局快捷键注册与原生托盘菜单。"""
from __future__ import annotations

import ctypes
import queue
from ctypes import wintypes
from pathlib import Path
from typing import Dict, Optional

from . import APP_NAME
from .hotkey import HotkeySpec
from .winapi import POINT, WNDPROC, _proto, kernel32, user32

shell32 = ctypes.WinDLL("shell32", use_last_error=True)

CLASS_NAME = "QingJiePingTrayWindow"

WM_NULL = 0x0000
WM_CLOSE = 0x0010
WM_CONTEXTMENU = 0x007B
WM_HOTKEY = 0x0312
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_APP = 0x8000
WM_TRAY_CALLBACK = WM_APP + 1
WM_SHOW_SETTINGS = WM_APP + 3

NIN_SELECT = 0x0400
NIN_KEYSELECT = 0x0401

NIM_ADD = 0
NIM_MODIFY = 1
NIM_DELETE = 2

NIF_MESSAGE = 0x0001
NIF_ICON = 0x0002
NIF_TIP = 0x0004

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
LR_SHARED = 0x8000
SM_CXSMICON = 49
SM_CYSMICON = 50

MF_STRING = 0x0000
MF_GRAYED = 0x0001
MF_CHECKED = 0x0008
MF_SEPARATOR = 0x0800

TPM_RIGHTBUTTON = 0x0002
TPM_NONOTIFY = 0x0080
TPM_RETURNCMD = 0x0100

MSGFLT_ALLOW = 1

CMD_CAPTURE_REGION = 1001
CMD_CAPTURE_FULLSCREEN = 1002
CMD_SETTINGS = 1003
CMD_TOGGLE_STARTUP = 1004
CMD_EXIT = 1005


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", wintypes.BYTE * 8),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


_proto(user32.RegisterClassExW, [ctypes.POINTER(WNDCLASSEXW)], wintypes.ATOM)
_proto(user32.UnregisterClassW, [wintypes.LPCWSTR, wintypes.HINSTANCE], wintypes.BOOL)
_proto(
    user32.CreateWindowExW,
    [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    ],
    wintypes.HWND,
)
_proto(user32.DestroyWindow, [wintypes.HWND], wintypes.BOOL)
_proto(user32.DefWindowProcW, [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM], ctypes.c_ssize_t)
_proto(user32.RegisterWindowMessageW, [wintypes.LPCWSTR], wintypes.UINT)
_proto(user32.ChangeWindowMessageFilterEx, [wintypes.HWND, wintypes.UINT, wintypes.DWORD, wintypes.LPVOID], wintypes.BOOL)
_proto(
    user32.LoadImageW,
    [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT],
    wintypes.HANDLE,
)
_proto(user32.LoadIconW, [wintypes.HINSTANCE, wintypes.LPVOID], wintypes.HICON)
_proto(user32.DestroyIcon, [wintypes.HICON], wintypes.BOOL)
_proto(shell32.Shell_NotifyIconW, [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)], wintypes.BOOL)
_proto(user32.RegisterHotKey, [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT], wintypes.BOOL)
_proto(user32.UnregisterHotKey, [wintypes.HWND, ctypes.c_int], wintypes.BOOL)
_proto(user32.PeekMessageW, [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT], wintypes.BOOL)
_proto(user32.TranslateMessage, [ctypes.POINTER(wintypes.MSG)], wintypes.BOOL)
_proto(user32.DispatchMessageW, [ctypes.POINTER(wintypes.MSG)], ctypes.c_ssize_t)
_proto(user32.CreatePopupMenu, [], wintypes.HMENU)
_proto(user32.AppendMenuW, [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR], wintypes.BOOL)
_proto(
    user32.TrackPopupMenu,
    [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.LPVOID],
    wintypes.UINT,
)
_proto(user32.DestroyMenu, [wintypes.HMENU], wintypes.BOOL)


class TrayIcon:
    """隐藏顶层窗口 + 托盘图标。事件通过队列交给 Tk 主线程处理。"""

    def __init__(self, events: "queue.Queue", icon_path: Optional[Path] = None):
        self.events = events
        self.hwnd = None
        self._class_atom = 0
        self._hinstance = kernel32.GetModuleHandleW(None)
        self._nid = NOTIFYICONDATAW()
        self._hicon = None
        self._owned_icon = False
        self._icon_added = False
        self._registered: Dict[int, HotkeySpec] = {}
        self._closed = False

        # 保持回调引用，避免被垃圾回收
        self._wndproc_ref = WNDPROC(self._wndproc)
        self._taskbar_created_msg = int(user32.RegisterWindowMessageW("TaskbarCreated"))

        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.style = 0
        wc.lpfnWndProc = self._wndproc_ref
        wc.cbClsExtra = 0
        wc.cbWndExtra = 0
        wc.hInstance = self._hinstance
        wc.hIcon = None
        wc.hCursor = None
        wc.hbrBackground = None
        wc.lpszMenuName = None
        wc.lpszClassName = CLASS_NAME
        wc.hIconSm = None
        atom = user32.RegisterClassExW(ctypes.byref(wc))
        if not atom:
            raise OSError(f"RegisterClassExW 失败（错误码 {ctypes.get_last_error()}）")
        self._class_atom = int(atom)

        hwnd = user32.CreateWindowExW(
            0, CLASS_NAME, APP_NAME, 0, 0, 0, 0, 0, None, None, self._hinstance, None
        )
        if not hwnd:
            err = ctypes.get_last_error()
            self._cleanup_class()
            raise OSError(f"创建后台消息窗口失败（错误码 {err}）")
        self.hwnd = hwnd

        # 允许来自资源管理器（较低完整性级别）的 TaskbarCreated 广播
        try:
            if self._taskbar_created_msg:
                user32.ChangeWindowMessageFilterEx(hwnd, self._taskbar_created_msg, MSGFLT_ALLOW, None)
        except Exception:
            pass

        self._load_icon(icon_path)
        self._setup_nid()
        self.add_icon()

    # ------------------------------------------------------------ 初始化辅助
    def _load_icon(self, icon_path: Optional[Path]) -> None:
        cx = int(user32.GetSystemMetrics(SM_CXSMICON)) or 16
        cy = int(user32.GetSystemMetrics(SM_CYSMICON)) or 16
        hicon = None
        if icon_path:
            try:
                path = Path(icon_path)
                if path.exists():
                    hicon = user32.LoadImageW(None, str(path), IMAGE_ICON, cx, cy, LR_LOADFROMFILE)
            except OSError:
                hicon = None
        if hicon:
            self._hicon = hicon
            self._owned_icon = True
        else:
            # 兜底使用系统默认应用程序图标（共享句柄，不销毁）
            fallback = user32.LoadIconW(None, ctypes.c_void_p(32512))
            self._hicon = fallback or None
            self._owned_icon = False

    def _setup_nid(self) -> None:
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY_CALLBACK
        nid.hIcon = self._hicon
        nid.szTip = APP_NAME
        self._nid = nid

    def _cleanup_class(self) -> None:
        if self._class_atom:
            user32.UnregisterClassW(CLASS_NAME, self._hinstance)
            self._class_atom = 0

    # ------------------------------------------------------------ 窗口消息
    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            msg = int(msg)
            if msg == WM_TRAY_CALLBACK:
                event = int(lparam) & 0xFFFF
                if event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK, NIN_SELECT, NIN_KEYSELECT):
                    self.events.put_nowait(("tray_left",))
                elif event in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    self.events.put_nowait(("tray_menu",))
                return 0
            if msg == WM_HOTKEY:
                self.events.put_nowait(("hotkey", int(wparam)))
                return 0
            if msg == WM_SHOW_SETTINGS:
                self.events.put_nowait(("show_settings",))
                return 0
            if msg == WM_CLOSE:
                self.events.put_nowait(("exit",))
                return 0
            if self._taskbar_created_msg and msg == self._taskbar_created_msg:
                self.events.put_nowait(("taskbar_created",))
                return 0
        except Exception:
            pass
        return int(user32.DefWindowProcW(hwnd, msg, wparam, lparam))

    def pump(self) -> None:
        """只抽取属于隐藏窗口的消息，让托盘/热键事件在 Tk 定时器里及时得到处理。"""
        if not self.hwnd:
            return
        msg = wintypes.MSG()
        while user32.PeekMessageW(ctypes.byref(msg), self.hwnd, 0, 0, 1):  # PM_REMOVE
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    # ------------------------------------------------------------ 托盘图标
    def _add_icon(self) -> bool:
        if not self.hwnd:
            return False
        ok = bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self._nid)))
        self._icon_added = ok
        return ok

    def add_icon(self) -> bool:
        if self._closed:
            return False
        return self._add_icon()

    def update_tooltip(self, text: str) -> None:
        if self._closed:
            return
        self._nid.szTip = (text or APP_NAME)[:127]
        if self._icon_added:
            if not shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self._nid)):
                self._icon_added = False
        if not self._icon_added:
            self._add_icon()

    # ------------------------------------------------------------ 全局快捷键
    @property
    def registered(self) -> Dict[int, HotkeySpec]:
        return self._registered

    def register_hotkey(self, hotkey_id: int, spec: HotkeySpec) -> bool:
        if not self.hwnd or self._closed:
            return False
        if hotkey_id in self._registered:
            self.unregister_hotkey(hotkey_id)
        ok = bool(user32.RegisterHotKey(self.hwnd, int(hotkey_id), spec.register_modifiers, spec.vk))
        if ok:
            self._registered[hotkey_id] = spec
        return ok

    def unregister_hotkey(self, hotkey_id: int) -> None:
        if hotkey_id in self._registered:
            if self.hwnd:
                user32.UnregisterHotKey(self.hwnd, int(hotkey_id))
            self._registered.pop(hotkey_id, None)

    def unregister_all(self) -> None:
        for hotkey_id in list(self._registered):
            self.unregister_hotkey(hotkey_id)

    # ------------------------------------------------------------ 托盘右键菜单
    def show_context_menu(
        self,
        *,
        region_hint: str = "",
        fullscreen_hint: str = "",
        capture_enabled: bool = True,
        settings_open: bool = False,
        autostart_enabled: bool = False,
    ) -> Optional[int]:
        if not self.hwnd or self._closed:
            return None
        menu = user32.CreatePopupMenu()
        if not menu:
            return None
        try:
            capture_flag = MF_STRING if capture_enabled else (MF_STRING | MF_GRAYED)
            region_label = "区域截屏" + (f"\t{region_hint}" if region_hint else "")
            full_label = "全屏截屏（当前屏幕）" + (f"\t{fullscreen_hint}" if fullscreen_hint else "")
            startup_flags = MF_STRING | (MF_CHECKED if autostart_enabled else 0)
            if settings_open:
                startup_flags |= MF_GRAYED
            user32.AppendMenuW(menu, capture_flag, CMD_CAPTURE_REGION, region_label)
            user32.AppendMenuW(menu, capture_flag, CMD_CAPTURE_FULLSCREEN, full_label)
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(menu, MF_STRING, CMD_SETTINGS, "设置…")
            user32.AppendMenuW(menu, startup_flags, CMD_TOGGLE_STARTUP, "开机自动启动")
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(menu, MF_STRING, CMD_EXIT, "退出")

            previous = user32.GetForegroundWindow()
            user32.SetForegroundWindow(self.hwnd)
            pt = POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            command = int(
                user32.TrackPopupMenu(
                    menu,
                    TPM_RIGHTBUTTON | TPM_NONOTIFY | TPM_RETURNCMD,
                    pt.x, pt.y, 0, self.hwnd, None,
                )
            )
            # 托盘菜单的经典收尾，确保点击菜单外部时能正常收起
            user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
            if previous and previous != self.hwnd:
                user32.SetForegroundWindow(previous)
            return command or None
        finally:
            user32.DestroyMenu(menu)

    # ------------------------------------------------------------ 清理
    def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.unregister_all()
        if self._icon_added:
            try:
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid))
            except Exception:
                pass
            self._icon_added = False
        if self.hwnd:
            try:
                user32.DestroyWindow(self.hwnd)
            except Exception:
                pass
            self.hwnd = None
        self._cleanup_class()
        if self._hicon and self._owned_icon:
            user32.DestroyIcon(self._hicon)
        self._hicon = None
        self._owned_icon = False

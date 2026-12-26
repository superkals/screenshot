"""右下角无焦点提示浮层（不抢占当前输入焦点）。"""
from __future__ import annotations

import ctypes
import tkinter as tk
from ctypes import wintypes
from tkinter import font as tkfont
from typing import Callable, List, Optional

from .winapi import MonitorArea, gdi32, user32, _proto

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WS_EX_NOACTIVATE = 0x08000000

_proto(user32.GetParent, [wintypes.HWND], wintypes.HWND)
_proto(user32.GetWindowLongW, [wintypes.HWND, ctypes.c_int], ctypes.c_long)
_proto(user32.SetWindowLongW, [wintypes.HWND, ctypes.c_int, ctypes.c_long], ctypes.c_long)
_proto(user32.SetWindowRgn, [wintypes.HWND, wintypes.HRGN, wintypes.BOOL], ctypes.c_int)
_proto(
    gdi32.CreateRoundRectRgn,
    [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int],
    wintypes.HRGN,
)
_proto(gdi32.DeleteObject, [wintypes.HGDIOBJ], wintypes.BOOL)

_BG = "#111827"
_ACCENTS = {
    "success": "#22C55E",
    "error": "#EF4444",
    "info": "#3B82F6",
}


def _wrap_text(text: str, font: tkfont.Font, max_width: int) -> List[str]:
    lines: List[str] = []
    current = ""
    for ch in text:
        if ch == "\n":
            lines.append(current)
            current = ""
            continue
        candidate = current + ch
        if current and font.measure(candidate) > max_width:
            lines.append(current)
            current = ch
        else:
            current = candidate
    lines.append(current)
    return lines or [""]


class Toast:
    """自动消失的提示条；使用 WS_EX_NOACTIVATE，不抢走用户正在使用的窗口焦点。"""

    def __init__(
        self,
        root: tk.Misc,
        title: str,
        subtitle: str,
        *,
        kind: str = "success",
        duration_ms: int = 2000,
        work_area: MonitorArea,
        font_family: str,
        scale: float,
        on_close: Optional[Callable[[], None]] = None,
    ):
        self.on_close = on_close
        self._closed = False
        self._after_id = None
        self._s = max(1.0, min(float(scale), 4.0))

        accent = _ACCENTS.get(kind, _ACCENTS["info"])
        self._f_title = tkfont.Font(
            root=root, family=font_family, size=-self._px(15), weight="bold"
        )
        self._f_sub = tkfont.Font(root=root, family=font_family, size=-self._px(12))
        lines = _wrap_text(subtitle, self._f_sub, self._px(360))
        title_w = self._f_title.measure(title)
        line_widths = [self._f_sub.measure(line) for line in lines]
        text_w = max([title_w] + line_widths)

        w = max(self._px(340), text_w + self._px(56) + self._px(22))
        h = max(self._px(84), self._px(51) + (len(lines) - 1) * self._px(19) + self._px(27))

        margin = self._px(18)
        x = work_area.right - w - margin
        y = work_area.bottom - h - margin
        if x < work_area.left + self._px(8):
            x = work_area.left + self._px(8)
        if y < work_area.top + self._px(8):
            y = work_area.top + self._px(8)

        self.top = tk.Toplevel(root)
        self.top.withdraw()
        self.top.overrideredirect(True)
        self.top.configure(bg=_BG)
        self.top.geometry(f"{w}x{h}+{x}+{y}")

        canvas = tk.Canvas(
            self.top, width=w, height=h, bg=_BG, highlightthickness=0, bd=0
        )
        canvas.pack(fill="both", expand=True)

        cx = self._px(29)
        cy = h / 2.0
        radius = self._px(15)
        canvas.create_oval(cx - radius, cy - radius, cx + radius, cy + radius, fill=accent, outline="")
        self._draw_symbol(canvas, kind, cx, cy, radius)

        canvas.create_text(
            self._px(56), self._px(27), text=title, anchor="w",
            font=self._f_title, fill="#F8FAFC",
        )
        for index, line in enumerate(lines):
            canvas.create_text(
                self._px(56), self._px(51) + index * self._px(19), text=line, anchor="w",
                font=self._f_sub, fill="#CBD5E1",
            )

        self.top.update_idletasks()
        self._apply_window_style(w, h)
        try:
            self.top.attributes("-topmost", True)
        except tk.TclError:
            pass
        self.top.deiconify()
        self.top.update_idletasks()
        try:
            self._after_id = self.top.after(max(400, int(duration_ms)), self.close)
        except tk.TclError:
            self._after_id = None

    # ------------------------------------------------------------ 绘制与窗口样式
    def _px(self, value: float) -> int:
        return max(1, int(round(value * self._s)))

    def _draw_symbol(self, canvas: tk.Canvas, kind: str, cx: float, cy: float, r: float) -> None:
        width = max(2, self._px(2))
        if kind == "success":
            canvas.create_line(
                cx - r * 0.42, cy + r * 0.02,
                cx - r * 0.10, cy + r * 0.34,
                cx + r * 0.48, cy - r * 0.36,
                fill="#FFFFFF", width=width, capstyle="round", joinstyle="round",
            )
        elif kind == "error":
            canvas.create_line(
                cx, cy - r * 0.48, cx, cy + r * 0.12,
                fill="#FFFFFF", width=width, capstyle="round",
            )
            dot = max(1.5, r * 0.15)
            canvas.create_oval(
                cx - dot, cy + r * 0.42 - dot, cx + dot, cy + r * 0.42 + dot,
                fill="#FFFFFF", outline="",
            )
        else:
            dot = max(1.5, r * 0.16)
            canvas.create_oval(
                cx - dot, cy - r * 0.50 - dot, cx + dot, cy - r * 0.50 + dot,
                fill="#FFFFFF", outline="",
            )
            canvas.create_line(
                cx, cy - r * 0.18, cx, cy + r * 0.46,
                fill="#FFFFFF", width=width, capstyle="round",
            )

    def _apply_window_style(self, w: int, h: int) -> None:
        try:
            inner = self.top.winfo_id()
            hwnd = user32.GetParent(inner) or inner
            ex_style = int(user32.GetWindowLongW(hwnd, GWL_EXSTYLE))
            ex_style = (ex_style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex_style)
            diameter = self._px(16) * 2
            region = gdi32.CreateRoundRectRgn(0, 0, w + 1, h + 1, diameter, diameter)
            if region:
                # 成功后 region 归系统所有；失败才需要自行释放
                if not user32.SetWindowRgn(hwnd, region, True):
                    gdi32.DeleteObject(region)
        except Exception:
            pass

    # ------------------------------------------------------------ 关闭
    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._after_id is not None:
            try:
                self.top.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        try:
            self.top.destroy()
        except tk.TclError:
            pass
        callback = self.on_close
        self.on_close = None
        if callback is not None:
            try:
                callback()
            except Exception:
                pass

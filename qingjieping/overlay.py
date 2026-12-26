"""全屏截图遮罩：先框选区域，再进入带工具栏的标注编辑模式。"""
from __future__ import annotations

import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog
from tkinter import font as tkfont
from typing import Callable, List, Optional, Tuple

from PIL import Image, ImageTk

from .editor import (
    COLOR_HEX,
    COLOR_KEYS,
    DEFAULT_COLOR,
    DEFAULT_TOOL,
    DEFAULT_WIDTH,
    TOOL_ORDER,
    WIDTH_KEYS,
    EditorToolbar,
    arrow_wing_points,
    is_double_click,
    render_annotations,
    shape_is_valid,
    stroke_width,
)
from .winapi import (
    MonitorArea,
    get_double_click_distance,
    get_double_click_seconds,
)

RESAMPLE = Image.Resampling.LANCZOS

_DIM_COLOR = (7, 11, 22)
_ACCENT = "#3B82F6"
_CANVAS_BG = "#0B1220"


class RegionOverlay:
    """冻结屏幕画面：框选区域后进入标注编辑，完成后回调合成图像；取消时回调 None。"""

    MIN_SELECTION = 3

    def __init__(
        self,
        root: tk.Misc,
        image: Image.Image,
        bounds: MonitorArea,
        on_complete: Callable[[Optional[Image.Image]], None],
        *,
        font_family: str,
        scale: float,
        hint_monitor: Optional[MonitorArea] = None,
        start_in_edit: bool = False,
    ):
        self._on_complete: Optional[Callable[[Optional[Image.Image]], None]] = on_complete
        self._bounds = bounds
        self._vw = bounds.width
        self._vh = bounds.height
        self._s = max(1.0, min(float(scale), 4.0))
        self._done = False
        self._mode = "select"
        self._start_in_edit = bool(start_in_edit)

        # 选区阶段状态
        self._dragging = False
        self._has_selection = False
        self._start: Tuple[int, int] = (0, 0)
        self._cur: Tuple[int, int] = (0, 0)
        self._sel_photo = None
        self._crop_after_id = None
        self._last_crop_time = 0.0

        # 编辑阶段状态
        self._selection: Tuple[int, int, int, int] = (0, 0, 0, 0)
        self._tool = DEFAULT_TOOL
        self._color_key = DEFAULT_COLOR
        self._width_key = DEFAULT_WIDTH
        self._shapes: List[dict] = []
        self._active_shape: Optional[dict] = None
        self._hover_key: Optional[str] = None
        self._status_after_id = None
        # 双击完成检测
        self._last_click_time = 0.0
        self._last_click_pos: Optional[Tuple[int, int]] = None
        self._click_dragged = False
        self._click_shape: Optional[dict] = None

        self._image: Optional[Image.Image] = image.convert("RGB")
        if self._image.size != (self._vw, self._vh):
            self._image = self._image.resize((self._vw, self._vh), RESAMPLE)

        self._font_hint = tkfont.Font(root=root, family=font_family, size=-self._px(13))
        self._font_badge = tkfont.Font(
            root=root, family=font_family, size=-self._px(13), weight="bold"
        )
        self._font_status = tkfont.Font(root=root, family=font_family, size=-self._px(12))

        self.top = tk.Toplevel(root)
        self.top.withdraw()
        self.top.overrideredirect(True)
        self.top.configure(bg=_CANVAS_BG)
        self.top.geometry(f"{self._vw}x{self._vh}+{bounds.left}+{bounds.top}")
        try:
            self.top.attributes("-topmost", True)
        except tk.TclError:
            pass

        self.canvas = tk.Canvas(
            self.top,
            width=self._vw,
            height=self._vh,
            highlightthickness=0,
            bd=0,
            bg=_CANVAS_BG,
            cursor="crosshair",
        )
        self.canvas.pack(fill="both", expand=True)

        # 底层：压暗后的冻结屏幕
        dim = Image.blend(
            self._image, Image.new("RGB", self._image.size, _DIM_COLOR), 0.50
        )
        self._dim_photo = ImageTk.PhotoImage(dim, master=self.top)
        self.canvas.create_image(0, 0, image=self._dim_photo, anchor="nw")

        # 选区/编辑区域的原始亮图
        self._sel_item = self.canvas.create_image(0, 0, anchor="nw", state="hidden")

        # 未开始拖拽时的十字辅助线
        self._guide_v = self.canvas.create_line(
            0, 0, 0, self._vh, fill="#93C5FD", width=1, dash=(4, 4), state="hidden"
        )
        self._guide_h = self.canvas.create_line(
            0, 0, self._vw, 0, fill="#93C5FD", width=1, dash=(4, 4), state="hidden"
        )

        self._border = self.canvas.create_rectangle(
            0, 0, 0, 0, outline=_ACCENT, width=self._px(2), state="hidden"
        )

        if not self._start_in_edit:
            self._draw_hint(hint_monitor or bounds)

        self.top.bind("<ButtonPress-1>", self._on_press)
        self.top.bind("<Double-Button-1>", self._on_double_click)
        self.top.bind("<B1-Motion>", self._on_drag)
        self.top.bind("<ButtonRelease-1>", self._on_release)
        self.top.bind("<Motion>", self._on_motion)
        self.top.bind("<ButtonPress-3>", self._on_right_click)
        self.top.bind("<Escape>", self._on_cancel)
        self.top.bind("<Control-z>", self._on_undo_key)
        self.top.bind("<Control-Z>", self._on_undo_key)
        self.top.bind("<Control-s>", self._on_save_key)
        self.top.bind("<Control-S>", self._on_save_key)
        self.top.bind("<Return>", self._on_return_key)
        self.top.bind("<KP_Enter>", self._on_return_key)
        self.top.bind("<KeyPress>", self._on_key_press)

        self._toolbar = EditorToolbar(self.canvas, root, font_family, self._s)

        self.top.deiconify()
        self.top.update_idletasks()
        try:
            self.top.lift()
            self.top.focus_force()
            self.top.grab_set()
        except tk.TclError:
            pass
        if self._start_in_edit:
            self._enter_edit_mode(0, 0, self._vw, self._vh)
        # 窗口刚映射时个别系统会延后一帧才允许抢焦点，补一次
        self.top.after(30, self._ensure_focus)

    # ------------------------------------------------------------ 通用辅助
    def _px(self, value: float) -> int:
        return max(1, int(round(value * self._s)))

    def _clamp_xy(self, x: int, y: int) -> Tuple[int, int]:
        return max(0, min(self._vw - 1, int(x))), max(0, min(self._vh - 1, int(y)))

    def _round_rect(self, x1, y1, x2, y2, radius, **kwargs):
        r = max(0.0, min(float(radius), (x2 - x1) / 2.0, (y2 - y1) / 2.0))
        points = [
            x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
            x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
            x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
        ]
        return self.canvas.create_polygon(points, smooth=True, splinesteps=24, **kwargs)

    def _place_centered(self, center_x: float, top_y: float, w: int, h: int) -> Tuple[int, int]:
        margin = self._px(10)
        max_x = self._vw - w - margin
        x = int(round(center_x - w / 2.0))
        x = max(margin, min(x, max_x)) if max_x >= margin else margin
        max_y = self._vh - h - margin
        y = int(round(top_y))
        y = max(margin, min(y, max_y)) if max_y >= margin else margin
        return x, y

    def _draw_hint(self, monitor: MonitorArea) -> None:
        text = "拖动鼠标框选截图区域   ·   Esc / 右键取消"
        tw = self._font_hint.measure(text)
        h = self._px(36)
        w = tw + self._px(40)
        center_x = (monitor.left + monitor.right) / 2.0 - self._bounds.left
        top_y = monitor.top - self._bounds.top + self._px(28)
        x, y = self._place_centered(center_x, top_y, w, h)
        self._round_rect(
            x, y, x + w, y + h, h / 2.0,
            fill="#0F172A", outline="#334155", width=1, tags="hint",
        )
        self.canvas.create_text(
            x + w / 2.0, y + h / 2.0, text=text, font=self._font_hint,
            fill="#F8FAFC", tags="hint",
        )

    def _draw_badge(self, left: int, top: int, w: int, h: int) -> None:
        self.canvas.delete("badge")
        text = f"{w} × {h}"
        tw = self._font_badge.measure(text)
        bw = max(self._px(72), tw + self._px(20))
        bh = self._px(28)
        gap = self._px(8)
        margin = self._px(6)
        bx = left
        by = top - gap - bh
        if by < margin:
            by = top + gap
        max_x = self._vw - bw - margin
        max_y = self._vh - bh - margin
        bx = max(margin, min(bx, max_x)) if max_x >= margin else margin
        by = max(margin, min(by, max_y)) if max_y >= margin else margin
        self._round_rect(
            bx, by, bx + bw, by + bh, bh / 2.0,
            fill="#2563EB", outline="#FFFFFF", width=1, tags="badge",
        )
        self.canvas.create_text(
            bx + bw / 2.0, by + bh / 2.0, text=text, font=self._font_badge,
            fill="#FFFFFF", tags="badge",
        )

    def _rect_metrics(self) -> Tuple[int, int, int, int]:
        x0, y0 = self._start
        x1, y1 = self._cur
        left, top = min(x0, x1), min(y0, y1)
        right, bottom = max(x0, x1), max(y0, y1)
        return left, top, right - left, bottom - top

    # ------------------------------------------------------------ 选区刷新
    def _refresh_crop(self) -> None:
        if self._crop_after_id is not None:
            try:
                self.top.after_cancel(self._crop_after_id)
            except tk.TclError:
                pass
            self._crop_after_id = None
        if self._done or self._image is None or not self._dragging:
            return
        left, top, w, h = self._rect_metrics()
        if w < 1 or h < 1:
            self.canvas.itemconfigure(self._sel_item, state="hidden")
            self._sel_photo = None
            return
        crop = self._image.crop((left, top, left + w, top + h))
        photo = ImageTk.PhotoImage(crop, master=self.top)
        self.canvas.coords(self._sel_item, left, top)
        self.canvas.itemconfigure(self._sel_item, image=photo, state="normal")
        self._sel_photo = photo
        self._last_crop_time = time.perf_counter()

    def _schedule_crop(self) -> None:
        if self._crop_after_id is None and self._dragging and not self._done:
            self._crop_after_id = self.top.after(24, self._deferred_crop)

    def _deferred_crop(self) -> None:
        self._crop_after_id = None
        if not self._done and self._dragging and self._has_selection:
            self._refresh_crop()

    def _cancel_crop_timer(self) -> None:
        if self._crop_after_id is not None:
            try:
                self.top.after_cancel(self._crop_after_id)
            except tk.TclError:
                pass
            self._crop_after_id = None

    def _update_drag_view(self) -> None:
        left, top, w, h = self._rect_metrics()
        if w >= 1 and h >= 1:
            self._has_selection = True
            self.canvas.coords(self._border, left, top, left + w, top + h)
            self.canvas.itemconfigure(self._border, state="normal")
            self._draw_badge(left, top, w, h)
            now = time.perf_counter()
            if now - self._last_crop_time >= 0.022:
                self._refresh_crop()
            else:
                self._schedule_crop()
        else:
            self._has_selection = False
            self.canvas.itemconfigure(self._border, state="hidden")
            self.canvas.delete("badge")
            self.canvas.itemconfigure(self._sel_item, state="hidden")
            self._sel_photo = None

    # ------------------------------------------------------------ 编辑模式
    def _enter_edit_mode(self, left: int, top: int, w: int, h: int) -> None:
        if self._done or self._image is None or w < 1 or h < 1:
            return
        self._mode = "edit"
        self._dragging = False
        self._has_selection = True
        self._selection = (int(left), int(top), int(w), int(h))
        self._cancel_crop_timer()
        self._tool = DEFAULT_TOOL
        self._color_key = DEFAULT_COLOR
        self._width_key = DEFAULT_WIDTH
        self._shapes = []
        self._active_shape = None
        self._hover_key = None
        self._last_click_time = 0.0
        self._last_click_pos = None
        self._click_dragged = False
        self._click_shape = None

        self.canvas.itemconfigure("hint", state="hidden")
        self.canvas.itemconfigure(self._guide_v, state="hidden")
        self.canvas.itemconfigure(self._guide_h, state="hidden")
        self.canvas.delete("badge")

        crop = self._image.crop((left, top, left + w, top + h))
        photo = ImageTk.PhotoImage(crop, master=self.top)
        self.canvas.coords(self._sel_item, left, top)
        self.canvas.itemconfigure(self._sel_item, image=photo, state="normal")
        self._sel_photo = photo
        self.canvas.coords(self._border, left, top, left + w, top + h)
        self.canvas.itemconfigure(self._border, state="normal")
        self.canvas.configure(cursor="crosshair")
        self._redraw_toolbar()

    def _redraw_toolbar(self) -> None:
        if self._done or self._mode != "edit":
            return
        left, top, w, h = self._selection
        self._toolbar.draw(
            sel_left=left, sel_top=top, sel_w=w, sel_h=h,
            bounds_w=self._vw, bounds_h=self._vh,
            tool=self._tool, color_key=self._color_key, width_key=self._width_key,
            can_undo=bool(self._shapes), hover_key=self._hover_key,
        )
        self.canvas.tag_raise("toolbar")

    def _raise_toolbar(self) -> None:
        self.canvas.tag_raise("toolbar")

    def _point_in_image(self, x: int, y: int) -> bool:
        left, top, w, h = self._selection
        return left <= x < left + w and top <= y < top + h

    def _clamp_rel(self, x: int, y: int) -> Tuple[int, int]:
        left, top, w, h = self._selection
        rx = max(0, min(w - 1, int(x) - left))
        ry = max(0, min(h - 1, int(y) - top))
        return rx, ry

    def _apply_active_shape(self) -> None:
        shape = self._active_shape
        if shape is None:
            return
        left, top, _w, _h = self._selection
        tool = shape["tool"]
        if tool == "pen":
            flat: List[float] = []
            for px, py in shape["points"]:
                flat.extend((left + px, top + py))
            if len(flat) < 4:
                flat.extend(flat[:2])  # Tk 直线至少需要两个坐标点
            self.canvas.coords(shape["_items"][0], *flat)
            return
        (ax, ay), (bx, by) = shape["start"], shape["end"]
        if tool in ("rect", "ellipse"):
            self.canvas.coords(shape["_items"][0], left + ax, top + ay, left + bx, top + by)
            return
        if tool == "arrow":
            self.canvas.coords(shape["_items"][0], left + ax, top + ay, left + bx, top + by)
            wings = arrow_wing_points(ax, ay, bx, by, shape["width"])
            head = shape["_items"][1]
            if wings is None:
                self.canvas.coords(head, left + bx, top + by, left + bx, top + by, left + bx, top + by)
            else:
                w1, tip, w2 = wings
                self.canvas.coords(
                    head, left + w1[0], top + w1[1], left + tip[0], top + tip[1], left + w2[0], top + w2[1]
                )

    def _reset_click_state(self) -> None:
        self._last_click_time = 0.0
        self._last_click_pos = None
        self._click_dragged = False

    def _is_double_click(self, now: float, pos: Tuple[int, int]) -> bool:
        if self._last_click_pos is None:
            return False
        tol_x, tol_y = get_double_click_distance()
        return is_double_click(
            self._last_click_time,
            self._last_click_pos,
            now,
            pos,
            interval=get_double_click_seconds(),
            tol_x=tol_x,
            tol_y=tol_y,
            dragged=self._click_dragged,
        )

    def _discard_click_shape(self) -> None:
        """双击完成时丢弃第一下点击可能留下的微小标注。"""
        shape = self._click_shape
        self._click_shape = None
        self._reset_click_state()
        if shape is not None and shape in self._shapes:
            self._shapes.remove(shape)
            for item in shape.get("_items", []):
                try:
                    self.canvas.delete(item)
                except tk.TclError:
                    pass

    def _edit_press(self, event):
        if self._active_shape is not None:
            return "break"
        hit = self._toolbar.hit_test(event.x, event.y)
        if hit is not None:
            self._reset_click_state()
            self._handle_toolbar_hit(hit)
            return "break"
        if not self._point_in_image(event.x, event.y):
            self._reset_click_state()
            return "break"
        now = time.monotonic()
        pos = (int(event.x), int(event.y))
        if self._is_double_click(now, pos):
            self._discard_click_shape()
            self._complete_edit()
            return "break"
        self._last_click_time = now
        self._last_click_pos = pos
        self._click_dragged = False
        self._click_shape = None
        if self._hover_key is not None:
            self._hover_key = None
            self._redraw_toolbar()

        left, top, _w, _h = self._selection
        rel = self._clamp_rel(event.x, event.y)
        width = stroke_width(self._s, self._width_key)
        color = COLOR_HEX.get(self._color_key, COLOR_HEX[DEFAULT_COLOR])
        tool = self._tool
        x0, y0 = left + rel[0], top + rel[1]

        if tool == "pen":
            shape = {"tool": "pen", "color": color, "width": width, "points": [rel]}
            items = [
                self.canvas.create_line(
                    x0, y0, x0, y0, fill=color, width=width, capstyle="round", joinstyle="round"
                )
            ]
        else:
            shape = {"tool": tool, "color": color, "width": width, "start": rel, "end": rel}
            if tool == "rect":
                items = [self.canvas.create_rectangle(x0, y0, x0, y0, outline=color, width=width)]
            elif tool == "ellipse":
                items = [self.canvas.create_oval(x0, y0, x0, y0, outline=color, width=width)]
            elif tool == "arrow":
                items = [
                    self.canvas.create_line(x0, y0, x0, y0, fill=color, width=width, capstyle="round"),
                    self.canvas.create_line(
                        x0, y0, x0, y0, x0, y0, fill=color, width=width, capstyle="round", joinstyle="round"
                    ),
                ]
            else:  # pragma: no cover - 工具集合受控
                return "break"
        shape["_items"] = items
        self._active_shape = shape
        self._apply_active_shape()
        self._raise_toolbar()
        return "break"

    def _edit_drag(self, event):
        shape = self._active_shape
        if shape is None:
            return "break"
        if (
            not self._click_dragged
            and self._last_click_pos is not None
            and (
                abs(event.x - self._last_click_pos[0]) > 2
                or abs(event.y - self._last_click_pos[1]) > 2
            )
        ):
            self._click_dragged = True
        rel = self._clamp_rel(event.x, event.y)
        if shape["tool"] == "pen":
            last = shape["points"][-1]
            if abs(rel[0] - last[0]) + abs(rel[1] - last[1]) >= 2:
                shape["points"].append(rel)
                self._apply_active_shape()
        else:
            if rel != shape["end"]:
                shape["end"] = rel
                self._apply_active_shape()
        return "break"

    def _edit_release(self, event):
        shape = self._active_shape
        if shape is None:
            return "break"
        rel = self._clamp_rel(event.x, event.y)
        if shape["tool"] == "pen":
            last = shape["points"][-1]
            if abs(rel[0] - last[0]) + abs(rel[1] - last[1]) >= 1:
                shape["points"].append(rel)
        else:
            shape["end"] = rel
        self._apply_active_shape()
        self._active_shape = None
        if shape_is_valid(shape):
            self._shapes.append(shape)
            self._click_shape = shape
            self._redraw_toolbar()
        else:
            self._click_shape = None
            for item in shape.get("_items", []):
                self.canvas.delete(item)
        return "break"

    def _edit_motion(self, event):
        if self._active_shape is not None:
            return
        hit = self._toolbar.hit_test(event.x, event.y)
        key = hit[0] if hit is not None else None
        if hit is not None:
            cursor = "hand2"
        else:
            tb_x, tb_y, tb_w, tb_h = self._toolbar.x, self._toolbar.y, self._toolbar.width, self._toolbar.height
            in_toolbar = tb_x <= event.x < tb_x + tb_w and tb_y <= event.y < tb_y + tb_h
            if in_toolbar:
                cursor = "arrow"
            elif self._point_in_image(event.x, event.y):
                cursor = "crosshair"
            else:
                cursor = "arrow"
        if key != self._hover_key:
            self._hover_key = key
            self._redraw_toolbar()
        try:
            if str(self.canvas.cget("cursor")) != cursor:
                self.canvas.configure(cursor=cursor)
        except tk.TclError:
            pass

    def _undo_last_shape(self) -> bool:
        if self._active_shape is not None or not self._shapes:
            return False
        shape = self._shapes.pop()
        for item in shape.get("_items", []):
            self.canvas.delete(item)
        return True

    def _set_tool(self, tool: str) -> None:
        if tool in TOOL_ORDER:
            self._tool = tool

    def _handle_toolbar_hit(self, hit: Tuple[str, str, Optional[str]]) -> None:
        key, action, value = hit
        if action == "tool" and value in TOOL_ORDER:
            self._tool = str(value)
            self._hover_key = key
            self._redraw_toolbar()
        elif action == "color" and value in COLOR_KEYS:
            self._color_key = str(value)
            self._hover_key = key
            self._redraw_toolbar()
        elif action == "width" and value in WIDTH_KEYS:
            self._width_key = str(value)
            self._hover_key = key
            self._redraw_toolbar()
        elif action == "undo":
            if self._undo_last_shape():
                self._hover_key = key if self._shapes else None
                self._redraw_toolbar()
        elif action == "save":
            self._hover_key = None
            self._save_to_file()
        elif action == "cancel":
            self._finish(None)
        elif action == "ok":
            self._complete_edit()

    # ------------------------------------------------------------ 保存 / 完成 / 状态提示
    def _render_current(self) -> Optional[Image.Image]:
        if self._image is None:
            return None
        left, top, w, h = self._selection
        base = self._image.crop((left, top, left + w, top + h))
        return render_annotations(base, self._shapes)

    def _complete_edit(self) -> None:
        if self._done or self._mode != "edit" or self._active_shape is not None:
            return
        result = self._render_current()
        self._finish(result)

    def _clear_status(self) -> None:
        if self._status_after_id is not None:
            try:
                self.top.after_cancel(self._status_after_id)
            except tk.TclError:
                pass
            self._status_after_id = None
        try:
            self.canvas.delete("status")
        except tk.TclError:
            pass

    def _show_status(self, text: str, *, error: bool = False) -> None:
        self._clear_status()
        if self._done:
            return
        left, top, w, _h = self._selection
        tw = self._font_status.measure(text)
        pad_x = self._px(16)
        bh = self._px(32)
        bw = min(self._vw - self._px(16), tw + pad_x * 2)
        cx = left + w / 2.0
        x = max(self._px(8), min(int(round(cx - bw / 2.0)), self._vw - bw - self._px(8)))
        y = top - bh - self._px(10) if top >= bh + self._px(18) else top + self._px(10)
        y = max(self._px(8), min(y, self._vh - bh - self._px(8)))
        self._round_rect(
            x, y, x + bw, y + bh, bh / 2.0,
            fill="#0F172A", outline="#334155", width=1, tags="status",
        )
        self.canvas.create_text(
            x + bw / 2.0, y + bh / 2.0, text=text, font=self._font_status,
            fill="#FCA5A5" if error else "#86EFAC", tags="status",
        )
        self.canvas.tag_raise("status")
        self._status_after_id = self.top.after(1800, self._clear_status)

    def _restore_edit_focus(self) -> None:
        if self._done:
            return
        try:
            self.top.focus_force()
        except tk.TclError:
            pass

    def _save_to_file(self) -> None:
        if self._done or self._mode != "edit" or self._active_shape is not None:
            return
        self._clear_status()
        result = self._render_current()
        if result is None:
            return
        default_name = f"截图_{time.strftime('%Y%m%d_%H%M%S')}.png"
        try:
            path = filedialog.asksaveasfilename(
                parent=self.top,
                title="保存截图",
                initialfile=default_name,
                defaultextension=".png",
                filetypes=[("PNG 图片", "*.png"), ("JPEG 图片", "*.jpg;*.jpeg"), ("BMP 图片", "*.bmp")],
            )
        except Exception as exc:
            self._restore_edit_focus()
            self._show_status(f"无法打开保存对话框：{exc}", error=True)
            return
        self._restore_edit_focus()
        if self._hover_key is not None:
            self._hover_key = None
            self._redraw_toolbar()
        if not path:
            return
        try:
            target = Path(path)
            suffix = target.suffix.lower()
            if not suffix:
                target = target.with_suffix(".png")
                suffix = ".png"
            fmt = "JPEG" if suffix in (".jpg", ".jpeg") else "BMP" if suffix == ".bmp" else "PNG"
            result.save(target, format=fmt)
        except Exception as exc:
            self._show_status(f"保存失败：{exc}", error=True)
            return
        self._show_status(f"已保存：{target.name}")

    # ------------------------------------------------------------ 键盘快捷键
    def _on_key_press(self, event):
        if self._done or self._mode != "edit":
            return None
        keysym = event.keysym
        mapping = {
            "1": "rect",
            "2": "ellipse",
            "3": "arrow",
            "4": "pen",
        }
        if keysym in mapping and self._active_shape is None:
            self._set_tool(mapping[keysym])
            self._hover_key = None
            self._redraw_toolbar()
            return "break"
        return None

    def _on_undo_key(self, _event=None):
        if self._done or self._mode != "edit":
            return "break"
        if self._undo_last_shape():
            self._hover_key = None
            self._redraw_toolbar()
            self._show_status("已撤销上一步标注")
        return "break"

    def _on_save_key(self, _event=None):
        if self._done or self._mode != "edit":
            return "break"
        self._save_to_file()
        return "break"

    def _on_return_key(self, _event=None):
        if self._done or self._mode != "edit":
            return "break"
        self._complete_edit()
        return "break"

    # ------------------------------------------------------------ 双击完成
    def _on_double_click(self, event):
        """编辑模式下双击截图区域等同于点击“完成”。"""
        if self._done:
            return "break"
        if self._mode != "edit":
            return "break"
        try:
            hit = self._toolbar.hit_test(event.x, event.y)
        except tk.TclError:
            return "break"
        if hit is not None or not self._point_in_image(event.x, event.y):
            return "break"
        active = self._active_shape
        if active is not None:
            for item in active.get("_items", []):
                try:
                    self.canvas.delete(item)
                except tk.TclError:
                    pass
            self._active_shape = None
        self._discard_click_shape()
        self._complete_edit()
        return "break"

    # ------------------------------------------------------------ 选区阶段事件
    def _ensure_focus(self) -> None:
        if self._done:
            return
        try:
            self.top.lift()
            self.top.focus_force()
        except tk.TclError:
            pass

    def _on_press(self, event):
        if self._done:
            return "break"
        if self._mode == "edit":
            return self._edit_press(event)
        self._dragging = True
        self._has_selection = False
        self._last_crop_time = 0.0
        self._start = self._clamp_xy(event.x, event.y)
        self._cur = self._start
        self._cancel_crop_timer()
        self.canvas.itemconfigure("hint", state="hidden")
        self.canvas.itemconfigure(self._guide_v, state="hidden")
        self.canvas.itemconfigure(self._guide_h, state="hidden")
        self.canvas.itemconfigure(self._sel_item, state="hidden")
        self.canvas.itemconfigure(self._border, state="hidden")
        self.canvas.delete("badge")
        self._sel_photo = None
        try:
            self.top.focus_force()
        except tk.TclError:
            pass
        return "break"

    def _on_drag(self, event):
        if self._done:
            return "break"
        if self._mode == "edit":
            return self._edit_drag(event)
        if not self._dragging:
            return "break"
        self._cur = self._clamp_xy(event.x, event.y)
        self._update_drag_view()
        return "break"

    def _on_release(self, event):
        if self._done:
            return "break"
        if self._mode == "edit":
            return self._edit_release(event)
        if not self._dragging:
            return "break"
        self._cur = self._clamp_xy(event.x, event.y)
        self._dragging = False
        self._cancel_crop_timer()
        left, top, w, h = self._rect_metrics()
        if w < self.MIN_SELECTION or h < self.MIN_SELECTION:
            self._reset_to_idle()
            return "break"
        if self._image is None:
            self._finish(None)
            return "break"
        self._enter_edit_mode(left, top, w, h)
        return "break"

    def _on_motion(self, event):
        if self._done:
            return
        if self._mode == "edit":
            self._edit_motion(event)
            return
        if self._dragging:
            return
        x, y = self._clamp_xy(event.x, event.y)
        self.canvas.coords(self._guide_v, x, 0, x, self._vh)
        self.canvas.coords(self._guide_h, 0, y, self._vw, y)
        self.canvas.itemconfigure(self._guide_v, state="normal")
        self.canvas.itemconfigure(self._guide_h, state="normal")

    def _on_right_click(self, _event=None):
        if self._done:
            return "break"
        if self._mode == "edit":
            return "break"
        self._finish(None)
        return "break"

    def _on_cancel(self, _event=None):
        self._finish(None)
        return "break"

    def _reset_to_idle(self) -> None:
        self._dragging = False
        self._has_selection = False
        self._cancel_crop_timer()
        self._sel_photo = None
        self.canvas.itemconfigure(self._sel_item, state="hidden")
        self.canvas.itemconfigure(self._border, state="hidden")
        self.canvas.itemconfigure(self._guide_v, state="hidden")
        self.canvas.itemconfigure(self._guide_h, state="hidden")
        self.canvas.delete("badge")
        self.canvas.itemconfigure("hint", state="normal")

    # ------------------------------------------------------------ 结束
    def close(self, silent: bool = False) -> None:
        """从外部关闭遮罩（例如程序退出）；silent=True 时不触发回调。"""
        if silent:
            self._on_complete = None
        self._finish(None)

    def _finish(self, result: Optional[Image.Image]) -> None:
        if self._done:
            return
        self._done = True
        self._mode = "done"
        self._dragging = False
        self._active_shape = None
        self._cancel_crop_timer()
        if self._status_after_id is not None:
            try:
                self.top.after_cancel(self._status_after_id)
            except tk.TclError:
                pass
            self._status_after_id = None
        try:
            self.top.grab_release()
        except tk.TclError:
            pass
        try:
            self.top.destroy()
        except tk.TclError:
            pass
        self._sel_photo = None
        self._dim_photo = None
        self._image = None
        self._shapes = []
        callback = self._on_complete
        self._on_complete = None
        if callback is not None:
            callback(result)

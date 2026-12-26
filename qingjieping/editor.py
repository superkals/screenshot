"""截图标注：数据模型、抗锯齿栅格化与编辑工具栏（纯 Canvas 绘制）。"""
from __future__ import annotations

import math
import tkinter as tk
from tkinter import font as tkfont
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw

TOOL_ORDER: Tuple[str, ...] = ("rect", "ellipse", "arrow", "pen")
TOOL_LABELS: Dict[str, str] = {
    "rect": "矩形",
    "ellipse": "椭圆",
    "arrow": "箭头",
    "pen": "画笔",
}
DEFAULT_TOOL = "rect"

# (key, hex, 名称)
COLOR_OPTIONS: Tuple[Tuple[str, str, str], ...] = (
    ("red", "#EF4444", "红色"),
    ("amber", "#FBBF24", "黄色"),
    ("green", "#22C55E", "绿色"),
    ("blue", "#3B82F6", "蓝色"),
    ("black", "#111827", "黑色"),
    ("white", "#F8FAFC", "白色"),
)
COLOR_HEX: Dict[str, str] = {key: value for key, value, _name in COLOR_OPTIONS}
COLOR_KEYS = tuple(key for key, _value, _name in COLOR_OPTIONS)
DEFAULT_COLOR = "red"

# (key, 基准线宽)
WIDTH_OPTIONS: Tuple[Tuple[str, float], ...] = (
    ("thin", 2.0),
    ("medium", 4.0),
    ("thick", 6.0),
)
WIDTH_VALUES: Dict[str, float] = {key: value for key, value in WIDTH_OPTIONS}
WIDTH_KEYS = tuple(key for key, _value in WIDTH_OPTIONS)
DEFAULT_WIDTH = "medium"

# 工具栏配色
_BAR_BG = "#111827"
_BAR_BORDER = "#334155"
_BAR_TEXT = "#E2E8F0"
_BAR_MUTED = "#64748B"
_BAR_HOVER = "#1F2937"
_BAR_ACTIVE = "#334155"
_BAR_PRIMARY = "#2563EB"
_BAR_PRIMARY_HOVER = "#3B82F6"
_BAR_SEP = "#334155"

_MIN_SELECTION = 3


def stroke_width(scale: float, width_key: str) -> int:
    """把线宽档位换算成截图物理像素宽度（至少 2px）。"""
    return max(2, int(round(WIDTH_VALUES.get(width_key, WIDTH_VALUES[DEFAULT_WIDTH]) * max(0.5, scale))))


def normalize_rect(a: Tuple[float, float], b: Tuple[float, float]) -> Tuple[float, float, float, float]:
    x0, y0 = a
    x1, y1 = b
    return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


def arrow_wing_points(
    x0: float, y0: float, x1: float, y1: float, width: float
) -> Optional[List[Tuple[float, float]]]:
    """返回箭头两条翼线的折线 [wing1, tip, wing2]；线段过短时返回 None。"""
    dx, dy = x1 - x0, y1 - y0
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return None
    head = min(max(11.0, width * 3.6 + 4.0), length * 0.78)
    spread = head * 0.56
    ux, uy = dx / length, dy / length
    px, py = -uy, ux
    bx, by = x1 - ux * head, y1 - uy * head
    wing1 = (bx + px * spread, by + py * spread)
    wing2 = (bx - px * spread, by - py * spread)
    return [wing1, (x1, y1), wing2]


def shape_is_valid(shape: dict) -> bool:
    tool = shape.get("tool")
    if not shape.get("color") or int(shape.get("width", 0)) < 1:
        return False
    if tool in ("rect", "ellipse"):
        (x0, y0), (x1, y1) = shape["start"], shape["end"]
        return abs(x1 - x0) >= _MIN_SELECTION or abs(y1 - y0) >= _MIN_SELECTION
    if tool == "arrow":
        (x0, y0), (x1, y1) = shape["start"], shape["end"]
        return math.hypot(x1 - x0, y1 - y0) >= 5.0
    if tool == "pen":
        points = shape.get("points") or []
        if len(points) < 2:
            return False
        return any(
            math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]) >= 1.5
            for i in range(1, len(points))
        )
    return False


def is_double_click(
    last_time: float,
    last_pos: Optional[Tuple[float, float]],
    now: float,
    pos: Tuple[float, float],
    *,
    interval: float,
    tol_x: float,
    tol_y: float,
    dragged: bool = False,
) -> bool:
    """判断本次鼠标按下与上一次是否构成双击（时间、位置与拖动判定）。"""
    if last_pos is None or dragged:
        return False
    if now - last_time > interval:
        return False
    return abs(pos[0] - last_pos[0]) <= tol_x and abs(pos[1] - last_pos[1]) <= tol_y


# ------------------------------------------------------------------ 最终栅格化
_SS = 2  # 2 倍超采样后再缩放，得到平滑的标注边缘


def _hex_to_rgba(color: str) -> Tuple[int, int, int, int]:
    value = color.lstrip("#")
    if len(value) == 8:
        return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4, 6))  # type: ignore[return-value]
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16), 255


def _pil_line_round(
    draw: ImageDraw.ImageDraw,
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    fill: Tuple[int, int, int, int],
    width: int,
) -> None:
    if p0 == p1:
        radius = max(width / 2.0, 0.6)
        draw.ellipse((p0[0] - radius, p0[1] - radius, p0[0] + radius, p0[1] + radius), fill=fill)
        return
    draw.line([p0, p1], fill=fill, width=width)
    radius = width / 2.0
    for x, y in (p0, p1):
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=fill)


def _pil_polyline_round(
    draw: ImageDraw.ImageDraw,
    points: Sequence[Tuple[float, float]],
    fill: Tuple[int, int, int, int],
    width: int,
) -> None:
    if not points:
        return
    radius = width / 2.0
    if len(points) > 1:
        draw.line(list(points), fill=fill, width=width, joint="curve")
    # 每个顶点补圆，保证拐角和端点都是圆润的
    for x, y in points:
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=fill)


def _draw_shape_ss(draw: ImageDraw.ImageDraw, shape: dict, ss: int) -> None:
    fill = _hex_to_rgba(str(shape["color"]))
    width = max(1, int(round(float(shape["width"]) * ss)))
    tool = shape["tool"]

    if tool in ("rect", "ellipse"):
        x0, y0, x1, y1 = normalize_rect(shape["start"], shape["end"])
        if x1 - x0 < 0.5 or y1 - y0 < 0.5:
            return
        # Pillow 的轮廓线画在矩形/椭圆包围盒内侧；向外扩半个线宽，
        # 让最终成图与 Tk 画布上以路径为中心的预览描边一致。
        half = width / 2.0
        box = [x0 * ss - half, y0 * ss - half, x1 * ss + half, y1 * ss + half]
        if tool == "rect":
            draw.rectangle(box, outline=fill, width=width)
        else:
            draw.ellipse(box, outline=fill, width=width)
        return

    if tool == "arrow":
        (x0, y0), (x1, y1) = shape["start"], shape["end"]
        _pil_line_round(draw, (x0 * ss, y0 * ss), (x1 * ss, y1 * ss), fill, width)
        wings = arrow_wing_points(x0, y0, x1, y1, float(shape["width"]))
        if wings:
            tip = (x1 * ss, y1 * ss)
            for wing in (wings[0], wings[2]):
                _pil_line_round(draw, (wing[0] * ss, wing[1] * ss), tip, fill, width)
        return

    if tool == "pen":
        points = [(float(x) * ss, float(y) * ss) for x, y in shape.get("points", [])]
        if points:
            _pil_polyline_round(draw, points, fill, width)


def render_annotations(base_image: Image.Image, shapes: Sequence[dict]) -> Image.Image:
    """把标注按顺序叠加到截图上，返回新的 RGB 图像。"""
    base = base_image.convert("RGB")
    if not shapes:
        return base.copy()
    width, height = base.size
    overlay = Image.new("RGBA", (width * _SS, height * _SS), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for shape in shapes:
        _draw_shape_ss(draw, shape, _SS)
    overlay = overlay.resize((width, height), Image.Resampling.LANCZOS)
    return Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")


# ------------------------------------------------------------------ 工具栏
def _rounded_rect_points(x1: float, y1: float, x2: float, y2: float, radius: float) -> List[float]:
    r = max(0.0, min(float(radius), (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    return [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]


class _Item:
    __slots__ = ("key", "action", "value", "width", "enabled", "x", "y", "row")

    def __init__(self, key: str, action: str, value: Optional[str], width: int, enabled: bool = True):
        self.key = key
        self.action = action
        self.value = value
        self.width = width
        self.enabled = enabled
        self.x = 0
        self.y = 0
        self.row = 0


class EditorToolbar:
    """截图编辑器底部的悬浮工具栏。

    全部由 Canvas 图元绘制，点击/悬停通过记录的区域做命中测试，
    便于在同一个全屏窗口里同时处理绘制和按钮操作。
    """

    def __init__(self, canvas: tk.Canvas, root: tk.Misc, font_family: str, scale: float):
        self.canvas = canvas
        self.scale = max(1.0, min(float(scale), 4.0))
        self.pad = self._px(8)
        self.btn_h = self._px(34)
        self.gap = self._px(2)
        self.group_gap = self._px(4)
        self.sep_margin = self._px(7)
        self.row_gap = self._px(4)
        self.radius = self._px(10)
        self.margin = self._px(10)
        self.place_gap = self._px(10)
        self._font = tkfont.Font(root=root, family=font_family, size=-self._px(12))
        self._font_bold = tkfont.Font(root=root, family=font_family, size=-self._px(12), weight="bold")
        self.regions: List[Tuple[int, int, int, int, str, str, Optional[str]]] = []
        self.width = 0
        self.height = 0
        self.x = 0
        self.y = 0

    def _px(self, value: float) -> int:
        return max(1, int(round(value * self.scale)))

    # ------------------------------------------------------------ 布局
    def _build_groups(self, tool: str, color_key: str, width_key: str, can_undo: bool) -> List[List[_Item]]:
        px = self._px
        tool_w = px(34)
        tools = [
            _Item(f"tool:{name}", "tool", name, tool_w)
            for name in TOOL_ORDER
        ]
        colors = [
            _Item(f"color:{key}", "color", key, px(26))
            for key in COLOR_KEYS
        ]
        widths = [
            _Item(f"width:{key}", "width", key, px(28))
            for key in WIDTH_KEYS
        ]
        undo = _Item("undo", "undo", None, self._font.measure("撤销") + px(16), enabled=can_undo)
        actions = [
            _Item("cancel", "cancel", None, self._font.measure("取消") + px(18)),
            _Item("save", "save", None, self._font.measure("保存") + px(18)),
            _Item("ok", "ok", None, self._font_bold.measure("完成") + px(22)),
        ]
        return [tools, colors, widths, [undo], actions]

    def _layout(self, groups: List[List[_Item]], max_width: int) -> Tuple[int, int, List[Tuple[int, int]]]:
        """返回 (工具栏宽, 高, 分隔线列表[(行号, 相对内容区中心的 x)])。"""
        pad = self.pad
        group_widths = []
        for items in groups:
            gap = self.group_gap if items and items[0].action in ("cancel", "save", "ok") else self.gap
            group_widths.append(sum(item.width for item in items) + gap * max(0, len(items) - 1))
        sep_w = max(1, self._px(1))
        sep_total = self.sep_margin * 2 + sep_w

        rows: List[List[Tuple[int, int]]] = [[]]  # 每行: [(组号, 组起始 x)]
        separators: List[Tuple[int, int]] = []
        cursor_x = 0
        for gi, gw in enumerate(group_widths):
            current = rows[-1]
            if current and cursor_x + sep_total + gw > max_width:
                rows.append([])
                current = rows[-1]
                cursor_x = 0
            if current:
                separators.append((len(rows) - 1, cursor_x + self.sep_margin + sep_w // 2))
                cursor_x += sep_total
            start_x = cursor_x
            current.append((gi, start_x))
            gap = self.group_gap if groups[gi] and groups[gi][0].action in ("cancel", "save", "ok") else self.gap
            item_x = start_x
            for item in groups[gi]:
                item.x = item_x
                item.row = len(rows) - 1
                item_x += item.width + gap
            cursor_x = start_x + gw

        row_count = len(rows)
        content_w = max(
            start_x + group_widths[gi] for row in rows for gi, start_x in row
        )
        total_w = content_w + pad * 2
        total_h = pad * 2 + row_count * self.btn_h + (row_count - 1) * self.row_gap
        return total_w, total_h, separators

    def _position(self, tb_w: int, tb_h: int, sel_left: int, sel_top: int, sel_w: int, sel_h: int,
                  bounds_w: int, bounds_h: int) -> Tuple[int, int]:
        margin = self.margin
        gap = self.place_gap
        max_x = bounds_w - margin - tb_w
        x = int(round(sel_left + sel_w / 2.0 - tb_w / 2.0))
        if max_x >= margin:
            x = max(margin, min(x, max_x))
        else:
            x = max(0, margin)
        below = sel_top + sel_h + gap
        above = sel_top - gap - tb_h
        max_y = bounds_h - margin - tb_h
        if below + tb_h <= bounds_h - margin:
            y = below
        elif above >= margin:
            y = above
        else:
            y = sel_top + sel_h - tb_h - gap
        if max_y >= margin:
            y = max(margin, min(y, max_y))
        else:
            y = max(0, margin if margin < bounds_h - tb_h else bounds_h - tb_h)
        return x, y

    # ------------------------------------------------------------ 绘制
    def draw(
        self,
        *,
        sel_left: int,
        sel_top: int,
        sel_w: int,
        sel_h: int,
        bounds_w: int,
        bounds_h: int,
        tool: str,
        color_key: str,
        width_key: str,
        can_undo: bool,
        hover_key: Optional[str] = None,
    ) -> Tuple[int, int, int, int]:
        canvas = self.canvas
        px = self._px
        canvas.delete("toolbar")
        self.regions = []
        groups = self._build_groups(tool, color_key, width_key, can_undo)
        max_width = max(px(240), bounds_w - self.margin * 2)
        tb_w, tb_h, separators = self._layout(groups, max_width)
        self.width, self.height = tb_w, tb_h
        self.x, self.y = self._position(tb_w, tb_h, sel_left, sel_top, sel_w, sel_h, bounds_w, bounds_h)
        ox, oy = self.x, self.y
        self._draw_round_rect(ox, oy, ox + tb_w, oy + tb_h, self.radius, fill=_BAR_BG, outline=_BAR_BORDER, width=1)

        pad = self.pad
        # 分隔线
        sep_w = max(1, px(1))
        for row, rel_x in separators:
            sx = ox + pad + rel_x
            sy0 = oy + pad + row * (self.btn_h + self.row_gap) + px(8)
            sy1 = oy + pad + row * (self.btn_h + self.row_gap) + self.btn_h - px(8)
            canvas.create_line(sx, sy0, sx, sy1, fill=_BAR_SEP, width=sep_w, tags="toolbar")

        for items in groups:
            for item in items:
                bx = ox + pad + item.x
                by = oy + pad + item.row * (self.btn_h + self.row_gap)
                self._draw_item(item, bx, by, tool, color_key, width_key, hover_key)
                if item.enabled:
                    self.regions.append(
                        (bx, by, bx + item.width, by + self.btn_h, item.key, item.action, item.value)
                    )
        return self.x, self.y, self.width, self.height

    def _draw_round_rect(self, x1, y1, x2, y2, radius, **kwargs):
        kwargs["tags"] = "toolbar"
        return self.canvas.create_polygon(
            _rounded_rect_points(x1, y1, x2, y2, radius), smooth=True, splinesteps=18, **kwargs
        )

    def _cell_bg(self, x: int, y: int, w: int, hovered: bool, active: Optional[str] = None) -> None:
        if not hovered and not active:
            return
        fill = active or _BAR_HOVER
        inset = self._px(1)
        self._draw_round_rect(
            x + inset, y + inset, x + w - inset, y + self.btn_h - inset,
            self._px(7), fill=fill, outline="",
        )

    def _draw_item(self, item: _Item, x: int, y: int, tool: str, color_key: str,
                   width_key: str, hover_key: Optional[str]) -> None:
        canvas = self.canvas
        px = self._px
        cx = x + item.width / 2.0
        cy = y + self.btn_h / 2.0
        hovered = bool(item.enabled and hover_key == item.key)
        color_hex = COLOR_HEX.get(color_key, COLOR_HEX[DEFAULT_COLOR])
        action, value = item.action, item.value

        if action == "tool":
            active = value == tool
            self._cell_bg(x, y, item.width, hovered, active=_BAR_PRIMARY if active else None)
            self._draw_tool_icon(str(value), cx, cy, "#FFFFFF" if active else _BAR_TEXT)
            return

        if action == "color":
            active = value == color_key
            self._cell_bg(x, y, item.width, hovered, active=_BAR_ACTIVE if active else None)
            swatch = COLOR_HEX.get(str(value), "#EF4444")
            radius = px(8)
            outline = "#94A3B8" if str(value) == "black" else "#475569"
            canvas.create_oval(cx - radius, cy - radius, cx + radius, cy + radius, fill=swatch, outline=outline,
                               width=max(1, px(1)), tags="toolbar")
            if active:
                ring = radius + px(2)
                canvas.create_oval(cx - ring, cy - ring, cx + ring, cy + ring, outline="#F8FAFC",
                                   width=max(1, px(2)), tags="toolbar")
            return

        if action == "width":
            active = value == width_key
            self._cell_bg(x, y, item.width, hovered, active=_BAR_ACTIVE if active else None)
            base = WIDTH_VALUES.get(str(value), 4.0)
            radius = max(px(2.8), px(base * 1.15))
            fill = color_hex if active or hovered else _BAR_TEXT
            canvas.create_oval(cx - radius, cy - radius, cx + radius, cy + radius, fill=fill, outline="",
                               tags="toolbar")
            return

        if action == "undo":
            if not item.enabled:
                self._draw_text("撤销", x + item.width / 2.0, cy, self._font, _BAR_MUTED)
                return
            self._cell_bg(x, y, item.width, hovered)
            self._draw_text("撤销", x + item.width / 2.0, cy, self._font, _BAR_TEXT)
            return

        if action == "ok":
            hovered = hover_key == "ok"
            inset = px(2)
            self._draw_round_rect(
                x + inset, y + inset, x + item.width - inset, y + self.btn_h - inset, px(8),
                fill=_BAR_PRIMARY_HOVER if hovered else _BAR_PRIMARY, outline="",
            )
            self._draw_text("完成", x + item.width / 2.0, cy, self._font_bold, "#FFFFFF")
            return

        if action in ("cancel", "save"):
            self._cell_bg(x, y, item.width, hovered)
            self._draw_text("取消" if action == "cancel" else "保存", x + item.width / 2.0, cy, self._font, _BAR_TEXT)
            return

    def _draw_text(self, text: str, cx: float, cy: float, font: tkfont.Font, fill: str) -> None:
        self.canvas.create_text(cx, cy, text=text, font=font, fill=fill, anchor="center", tags="toolbar")

    def _draw_tool_icon(self, tool: str, cx: float, cy: float, color: str) -> None:
        canvas = self.canvas
        px = self._px
        width = max(1, px(1.7))
        if tool == "rect":
            w, h = px(15), px(11)
            canvas.create_rectangle(cx - w / 2.0, cy - h / 2.0, cx + w / 2.0, cy + h / 2.0,
                                    outline=color, width=width, tags="toolbar")
        elif tool == "ellipse":
            w, h = px(16), px(12)
            canvas.create_oval(cx - w / 2.0, cy - h / 2.0, cx + w / 2.0, cy + h / 2.0,
                               outline=color, width=width, tags="toolbar")
        elif tool == "arrow":
            r = px(7.5)
            tip = (cx + r * 0.9, cy - r * 0.9)
            tail = (cx - r * 0.9, cy + r * 0.9)
            wing1 = (tip[0] - px(6.2), tip[1] + px(1.4))
            wing2 = (tip[0] - px(1.4), tip[1] + px(6.2))
            canvas.create_line(tail[0], tail[1], tip[0], tip[1], fill=color, width=width,
                               capstyle="round", tags="toolbar")
            canvas.create_line(wing1[0], wing1[1], tip[0], tip[1], wing2[0], wing2[1], fill=color,
                               width=width, capstyle="round", joinstyle="round", tags="toolbar")
        elif tool == "pen":
            r = px(7)
            pts = [
                cx - r, cy + px(3),
                cx - r * 0.45, cy - px(4),
                cx - r * 0.05, cy + px(3),
                cx + r * 0.4, cy - px(3),
                cx + r, cy + px(1),
            ]
            canvas.create_line(*pts, fill=color, width=width, capstyle="round", joinstyle="round",
                               smooth=True, splinesteps=12, tags="toolbar")

    # ------------------------------------------------------------ 命中测试
    def hit_test(self, x: int, y: int) -> Optional[Tuple[str, str, Optional[str]]]:
        """返回 (key, action, value)；命中按钮内部区域时有效。"""
        for x1, y1, x2, y2, key, action, value in self.regions:
            if x1 <= x < x2 and y1 <= y < y2:
                return key, action, value
        return None

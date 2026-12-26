"""标注渲染与编辑器工具栏单元测试。"""
from __future__ import annotations

import math
import sys
import tkinter as tk
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from qingjieping import editor  # noqa: E402


def _is_reddish(pixel):
    r, g, b = pixel[:3]
    return r > 170 and g < 130 and b < 130


def _is_bluish(pixel):
    r, g, b = pixel[:3]
    return b > 170 and r < 130


def _is_greenish(pixel):
    r, g, b = pixel[:3]
    return g > 150 and r < 130 and b < 140


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.base = Image.new("RGB", (120, 90), (255, 255, 255))

    def test_no_shapes_returns_new_rgb_copy(self):
        out = editor.render_annotations(self.base, [])
        self.assertEqual(out.size, (120, 90))
        self.assertEqual(out.mode, "RGB")
        self.assertIsNot(out, self.base)

    def test_rectangle_border_and_inside(self):
        shape = {"tool": "rect", "color": "#EF4444", "width": 4, "start": (20, 20), "end": (100, 70)}
        out = editor.render_annotations(self.base, [shape])
        self.assertEqual(out.size, (120, 90))
        self.assertEqual(out.mode, "RGB")
        # 左边框中点、上边框中点被上色，内部和外部保持白色
        for point in ((20, 45), (60, 20), (100, 45), (60, 70)):
            self.assertTrue(_is_reddish(out.getpixel(point)), f"{point} -> {out.getpixel(point)}")
        self.assertEqual(out.getpixel((60, 45)), (255, 255, 255))
        self.assertEqual(out.getpixel((5, 5)), (255, 255, 255))
        self.assertEqual(self.base.getpixel((20, 45)), (255, 255, 255))  # 原图不被修改

    def test_reversed_drag_coordinates(self):
        shape = {"tool": "rect", "color": "#EF4444", "width": 4, "start": (100, 70), "end": (20, 20)}
        out = editor.render_annotations(self.base, [shape])
        self.assertTrue(_is_reddish(out.getpixel((20, 45))))
        self.assertEqual(out.getpixel((60, 45)), (255, 255, 255))

    def test_ellipse_outline_center_untouched(self):
        shape = {"tool": "ellipse", "color": "#3B82F6", "width": 4, "start": (15, 15), "end": (105, 75)}
        out = editor.render_annotations(self.base, [shape])
        # 椭圆中心保持白色；上下左右边界中点附近应为蓝色（描边以包围盒边线为中心）
        self.assertEqual(out.getpixel((60, 45)), (255, 255, 255))
        for point in ((60, 16), (60, 74), (16, 45), (104, 45)):
            self.assertTrue(_is_bluish(out.getpixel(point)), f"{point} -> {out.getpixel(point)}")
        # 四个角之后、内接椭圆之外的点保持白色
        self.assertEqual(out.getpixel((18, 18)), (255, 255, 255))
        self.assertEqual(out.getpixel((45, 30)), (255, 255, 255))

    def test_arrow_shaft_head_and_outside(self):
        shape = {"tool": "arrow", "color": "#EF4444", "width": 4, "start": (20, 70), "end": (100, 20)}
        out = editor.render_annotations(self.base, [shape])
        # 杆的中点应为红色
        self.assertTrue(_is_reddish(out.getpixel((60, 45))), out.getpixel((60, 45)))
        wings = editor.arrow_wing_points(20, 70, 100, 20, 4)
        self.assertIsNotNone(wings)
        wing1, tip, wing2 = wings
        self.assertEqual(tip, (100, 20))
        self.assertAlmostEqual(math.hypot(wing1[0] - tip[0], wing1[1] - tip[1]),
                               math.hypot(wing2[0] - tip[0], wing2[1] - tip[1]), places=5)
        # 箭头两条翼线的中点也应被上色
        for wing in (wing1, wing2):
            mx = int(round((wing[0] + tip[0]) / 2.0))
            my = int(round((wing[1] + tip[1]) / 2.0))
            self.assertTrue(_is_reddish(out.getpixel((mx, my))), (mx, my, out.getpixel((mx, my))))
        # 远离箭头的区域保持白色
        self.assertEqual(out.getpixel((10, 10)), (255, 255, 255))

    def test_pen_polyline(self):
        shape = {
            "tool": "pen", "color": "#22C55E", "width": 4,
            "points": [(20, 20), (50, 45), (80, 20), (100, 50)],
        }
        out = editor.render_annotations(self.base, [shape])
        for point in ((35, 32), (65, 32), (90, 35), (20, 20), (100, 50)):
            px = out.getpixel(point)
            self.assertTrue(_is_greenish(px), f"{point} -> {px}")
        self.assertEqual(out.getpixel((5, 5)), (255, 255, 255))

    def test_later_shapes_draw_on_top(self):
        blue_rect = {"tool": "rect", "color": "#3B82F6", "width": 8, "start": (20, 20), "end": (100, 70)}
        red_rect = {"tool": "rect", "color": "#EF4444", "width": 8, "start": (20, 20), "end": (100, 70)}
        out = editor.render_annotations(self.base, [blue_rect, red_rect])
        self.assertTrue(_is_reddish(out.getpixel((20, 45))))

    def test_stroke_edges_are_antialiased(self):
        shape = {"tool": "rect", "color": "#EF4444", "width": 4, "start": (20, 20), "end": (100, 70)}
        out = editor.render_annotations(self.base, [shape])
        # 超采样 + LANCZOS 缩小后，边缘像素应是介于红色与白色之间的过渡色
        edge = out.getpixel((17, 45))
        self.assertNotEqual(edge, (255, 255, 255))
        self.assertNotEqual(edge, (239, 68, 68))

    def test_shape_validation(self):
        valid_rect = {"tool": "rect", "color": "#EF4444", "width": 4, "start": (0, 0), "end": (10, 0)}
        self.assertTrue(editor.shape_is_valid(valid_rect))
        self.assertFalse(editor.shape_is_valid({**valid_rect, "end": (1, 1)}))
        self.assertFalse(editor.shape_is_valid({**valid_rect, "width": 0}))
        self.assertTrue(editor.shape_is_valid({"tool": "arrow", "color": "#fff", "width": 2, "start": (0, 0), "end": (9, 0)}))
        self.assertFalse(editor.shape_is_valid({"tool": "arrow", "color": "#fff", "width": 2, "start": (0, 0), "end": (2, 0)}))
        self.assertTrue(editor.shape_is_valid({"tool": "pen", "color": "#fff", "width": 2, "points": [(0, 0), (0, 0), (5, 0)]}))
        self.assertFalse(editor.shape_is_valid({"tool": "pen", "color": "#fff", "width": 2, "points": [(0, 0)]}))
        self.assertFalse(editor.shape_is_valid({"tool": "unknown", "color": "#fff", "width": 2}))

    def test_helpers(self):
        self.assertEqual(editor.normalize_rect((10, 5), (2, 20)), (2, 5, 10, 20))
        self.assertIsNone(editor.arrow_wing_points(10, 10, 10, 10, 4))
        self.assertEqual(editor.stroke_width(1.0, "medium"), 4)
        self.assertEqual(editor.stroke_width(1.5, "thick"), 9)
        self.assertEqual(editor.stroke_width(1.0, "thin"), 2)
        self.assertEqual(editor.stroke_width(2.0, "thin"), 4)

    def test_double_click_detection(self):
        check = editor.is_double_click
        kwargs = dict(interval=0.5, tol_x=4, tol_y=4)
        self.assertTrue(check(1.0, (100, 100), 1.25, (102, 99), **kwargs))
        self.assertFalse(check(1.0, (100, 100), 1.6, (100, 100), **kwargs))
        self.assertFalse(check(1.0, (100, 100), 1.2, (110, 100), **kwargs))
        self.assertFalse(check(1.0, (100, 100), 1.2, (100, 110), **kwargs))
        self.assertFalse(check(1.0, None, 1.1, (100, 100), **kwargs))
        self.assertFalse(check(1.0, (100, 100), 1.1, (100, 100), dragged=True, **kwargs))


class ToolbarTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:  # pragma: no cover - 无图形环境
            self.skipTest(f"Tk unavailable: {exc}")
        self.root.withdraw()
        self.canvas = tk.Canvas(self.root, width=2560, height=1080)
        self.canvas.pack()
        self.root.update_idletasks()
        self.family = "Microsoft YaHei UI"
        self.toolbar = editor.EditorToolbar(self.canvas, self.root, self.family, 1.0)
        self.bounds = (2560, 1080)

    def tearDown(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def draw(self, **kwargs):
        params = dict(
            sel_left=400, sel_top=240, sel_w=500, sel_h=400,
            bounds_w=self.bounds[0], bounds_h=self.bounds[1],
            tool="rect", color_key="red", width_key="medium", can_undo=True, hover_key=None,
        )
        params.update(kwargs)
        return self.toolbar.draw(**params)

    def regions(self):
        return {
            key: (x1, y1, x2, y2, action, value)
            for x1, y1, x2, y2, key, action, value in self.toolbar.regions
        }

    def click_center(self, key):
        x1, y1, x2, y2, _action, _value = self.regions()[key]
        return (x1 + x2) // 2, (y1 + y2) // 2

    def test_all_buttons_layout_and_hit_test(self):
        x, y, w, h = self.draw(can_undo=True)
        self.assertEqual((self.toolbar.x, self.toolbar.y), (x, y))
        self.assertGreater(w, 500)
        self.assertEqual(h, 50)
        self.assertEqual(y, 650)  # 选区下方 10px
        self.assertGreaterEqual(x, 10)
        self.assertLessEqual(x + w, 2560 - 10)

        regions = self.regions()
        expected_keys = {
            "tool:rect", "tool:ellipse", "tool:arrow", "tool:pen",
            "color:red", "color:amber", "color:green", "color:blue", "color:black", "color:white",
            "width:thin", "width:medium", "width:thick",
            "undo", "cancel", "save", "ok",
        }
        self.assertEqual(set(regions), expected_keys)

        for key, (x1, y1, x2, y2, action, value) in regions.items():
            cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
            hit = self.toolbar.hit_test(cx, cy)
            self.assertIsNotNone(hit, key)
            self.assertEqual(hit[0], key)
            self.assertEqual(hit[1], action)
            self.assertEqual(hit[2], value)
            self.assertGreaterEqual(x1, 0)
            self.assertGreaterEqual(y1, 0)
            self.assertLessEqual(x2, 2560)
            self.assertLessEqual(y2, 1080)

        # 按钮之间不重叠，且点击工具栏空白/外部不会命中
        rects = [(r[0], r[1], r[2], r[3]) for r in regions.values()]
        for i, a in enumerate(rects):
            for b in rects[i + 1:]:
                overlap = a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
                self.assertFalse(overlap, (a, b))
        self.assertIsNone(self.toolbar.hit_test(0, 0))
        self.assertIsNone(self.toolbar.hit_test(x + w - 2, y + h - 2))

    def test_undo_disabled_removes_hit_region(self):
        self.draw(can_undo=False)
        self.assertNotIn("undo", self.regions())
        self.draw(can_undo=True)
        self.assertIn("undo", self.regions())

    def test_placement_below_above_and_inside(self):
        # 选区靠顶部：放在下方
        x, y, w, h = self.draw(sel_left=100, sel_top=20, sel_w=300, sel_h=100)
        self.assertEqual(y, 20 + 100 + 10)
        # 选区靠底部、下方放不下而上侧有空间：放在上方
        x, y, w, h = self.draw(sel_left=100, sel_top=700, sel_w=300, sel_h=340)
        self.assertEqual(y, 700 - 10 - h)
        # 全屏选区：工具栏放在底部内部并水平居中
        x, y, w, h = self.draw(sel_left=0, sel_top=0, sel_w=2560, sel_h=1080)
        self.assertEqual((x, y), ((2560 - w) // 2, 1080 - 10 - h))
        self.assertGreaterEqual(y, 0)
        self.assertLessEqual(y + h, 1080)

    def test_wrapping_on_narrow_screen(self):
        self.bounds = (480, 700)
        x, y, w, h = self.draw(sel_left=40, sel_top=80, sel_w=360, sel_h=200)
        self.assertGreater(h, 50)  # 一行放不下，自动换行
        self.assertLessEqual(w, 480 - 20)
        self.assertGreaterEqual(x, 0)
        self.assertLessEqual(x + w, 480)
        self.assertGreaterEqual(y, 0)
        self.assertLessEqual(y + h, 700)
        regions = self.regions()
        self.assertEqual(len(regions), 17)
        for key in ("tool:rect", "color:black", "width:thick", "undo", "save", "cancel", "ok"):
            cx, cy = self.click_center(key)
            hit = self.toolbar.hit_test(cx, cy)
            self.assertEqual(hit[0], key)

    def test_hover_redraw_keeps_regions_valid(self):
        self.draw(hover_key="tool:pen")
        x1, y1, x2, y2, _a, _v = self.regions()["tool:pen"]
        self.assertEqual(self.toolbar.hit_test((x1 + x2) // 2, (y1 + y2) // 2)[0], "tool:pen")
        self.draw(hover_key="ok")
        x1, y1, x2, y2, _a, _v = self.regions()["ok"]
        self.assertEqual(self.toolbar.hit_test((x1 + x2) // 2, (y1 + y2) // 2)[0], "ok")


if __name__ == "__main__":
    unittest.main(verbosity=2)

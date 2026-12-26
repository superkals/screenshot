"""核心逻辑单元测试（不依赖桌面交互）。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
import winreg
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from qingjieping import config as config_mod  # noqa: E402
from qingjieping import hotkey  # noqa: E402
from qingjieping import winapi  # noqa: E402


class HotkeyTests(unittest.TestCase):
    def test_parse_basic(self):
        spec = hotkey.parse_hotkey("Ctrl+Alt+A")
        self.assertIsNotNone(spec)
        self.assertEqual(spec.modifiers, hotkey.MOD_CONTROL | hotkey.MOD_ALT)
        self.assertEqual(spec.vk, ord("A"))
        self.assertEqual(spec.text, "Ctrl+Alt+A")

    def test_parse_normalizes_order_case_spaces(self):
        spec = hotkey.parse_hotkey(" alt + ctrl + shift + win + f5 ")
        self.assertEqual(spec.text, "Ctrl+Alt+Shift+Win+F5")
        self.assertEqual(spec.modifiers, 0xF)

    def test_parse_aliases(self):
        self.assertEqual(hotkey.parse_hotkey("Ctrl+Alt+PrtScn").text, "Ctrl+Alt+PrintScreen")
        self.assertEqual(hotkey.parse_hotkey("Ctrl+Shift+PgUp").text, "Ctrl+Shift+PageUp")
        self.assertEqual(hotkey.parse_hotkey("Ctrl+Shift+Next").text, "Ctrl+Shift+PageDown")

    def test_standalone_keys(self):
        self.assertEqual(hotkey.parse_hotkey("F1").text, "F1")
        self.assertEqual(hotkey.parse_hotkey("f12").text, "F12")
        self.assertEqual(hotkey.parse_hotkey("PrintScreen").text, "PrintScreen")
        self.assertIsNone(hotkey.parse_hotkey("A"))
        self.assertIsNone(hotkey.parse_hotkey("5"))
        self.assertIsNone(hotkey.parse_hotkey("Delete"))

    def test_invalid(self):
        for text in ["", "   ", "Ctrl", "Ctrl+Alt", "Ctrl+Alt+", "Ctrl+Alt+A+B", "Ctrl+Alt+中文", "Ctrl+Alt+Esc", "Hyper+A", None, 123]:
            self.assertIsNone(hotkey.parse_hotkey(text), msg=repr(text))

    def test_make_hotkey_validation(self):
        with self.assertRaises(hotkey.InvalidHotkey):
            hotkey.make_hotkey(0, "A")
        with self.assertRaises(hotkey.InvalidHotkey):
            hotkey.make_hotkey(hotkey.MOD_CONTROL, "NotAKey")
        spec = hotkey.make_hotkey(hotkey.MOD_WIN | hotkey.MOD_SHIFT, "S")
        self.assertEqual(spec.text, "Shift+Win+S")

    def test_key_name_from_tk_event(self):
        self.assertEqual(hotkey.key_name_from_event("b", 66), "B")
        self.assertEqual(hotkey.key_name_from_event("F1", 112), "F1")
        self.assertEqual(hotkey.key_name_from_event("Prior", 33), "PageUp")
        self.assertEqual(hotkey.key_name_from_event("Print", 44), "PrintScreen")
        self.assertEqual(hotkey.key_name_from_event("exclam", 49), "1")
        self.assertIsNone(hotkey.key_name_from_event("??", 229))
        self.assertIsNone(hotkey.key_name_from_event("??", 25226))


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "nested" / "config.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_defaults_when_missing_or_corrupt(self):
        self.assertEqual(config_mod.load_config(self.path), config_mod.DEFAULT_CONFIG)
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(config_mod.load_config(self.path), config_mod.DEFAULT_CONFIG)

    def test_save_and_load_roundtrip(self):
        cfg = {
            "region_hotkey": "Ctrl+Shift+B",
            "fullscreen_hotkey": "",
            "show_toast": False,
        }
        config_mod.save_config(cfg, self.path)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["region_hotkey"], "Ctrl+Shift+B")
        self.assertEqual(data["fullscreen_hotkey"], "")
        self.assertIs(data["show_toast"], False)
        self.assertEqual(config_mod.load_config(self.path), cfg)
        self.assertFalse(self.path.with_name("config.json.tmp").exists())

    def test_normalize_invalid_and_conflict(self):
        cfg = config_mod.normalize_config(
            {"region_hotkey": "Ctrl+Alt+F", "fullscreen_hotkey": "Ctrl+Alt+F", "show_toast": "yes"}
        )
        self.assertEqual(cfg["region_hotkey"], "Ctrl+Alt+F")
        self.assertEqual(cfg["fullscreen_hotkey"], "")
        self.assertIs(cfg["show_toast"], True)

        cfg = config_mod.normalize_config({"region_hotkey": "bad", "fullscreen_hotkey": "Ctrl+Alt+F"})
        self.assertEqual(cfg["region_hotkey"], "Ctrl+Alt+A")
        self.assertEqual(cfg["fullscreen_hotkey"], "Ctrl+Alt+F")

        cfg = config_mod.normalize_config({"region_hotkey": "ctrl+alt+x"})
        self.assertEqual(cfg["region_hotkey"], "Ctrl+Alt+X")


class WinapiTests(unittest.TestCase):
    def test_virtual_screen(self):
        vx, vy, vw, vh = winapi.get_virtual_screen()
        self.assertGreater(vw, 0)
        self.assertGreater(vh, 0)
        mon = winapi.get_monitor_at(vx + 1, vy + 1)
        self.assertGreater(mon.monitor.width, 0)
        self.assertGreater(mon.work.width, 0)
        self.assertLessEqual(mon.work.width, mon.monitor.width)

    def test_dib_conversion(self):
        image = Image.new("RGB", (17, 9), (12, 34, 56))
        dib = winapi._dib_bytes(image)
        self.assertEqual(int.from_bytes(dib[0:4], "little"), 40)
        self.assertEqual(int.from_bytes(dib[4:8], "little"), 17)
        self.assertEqual(int.from_bytes(dib[8:12], "little"), 9)
        self.assertGreater(len(dib), 40 + 17 * 9 * 3)

    def test_double_click_settings(self):
        seconds = winapi.get_double_click_seconds()
        self.assertGreaterEqual(seconds, 0.15)
        self.assertLessEqual(seconds, 1.0)
        tol_x, tol_y = winapi.get_double_click_distance()
        self.assertGreaterEqual(tol_x, 4)
        self.assertGreaterEqual(tol_y, 4)

    def test_startup_registry_isolated(self):
        key_path = rf"Software\QingJiePingUnitTest_{os.getpid()}"
        try:
            winapi.set_startup_enabled(True, run_key=key_path, value_name="TestValue")
            self.assertTrue(winapi.is_startup_enabled(run_key=key_path, value_name="TestValue"))
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                command, kind = winreg.QueryValueEx(key, "TestValue")
            self.assertEqual(kind, winreg.REG_SZ)
            self.assertIn("main.py", command.lower())
            winapi.set_startup_enabled(False, run_key=key_path, value_name="TestValue")
            self.assertFalse(winapi.is_startup_enabled(run_key=key_path, value_name="TestValue"))
        finally:
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)
            except OSError:
                pass


if __name__ == "__main__":
    unittest.main(verbosity=2)

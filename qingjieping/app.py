"""应用主控：托盘事件循环、热键调度、截屏、剪贴板与设置交互。"""
from __future__ import annotations

import queue
import signal
import sys
import time
import traceback
import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox
from typing import List, Optional, Tuple

from PIL import Image, ImageGrab

from . import APP_NAME
from .config import load_config, save_config
from .hotkey import parse_hotkey
from .overlay import RegionOverlay
from .resources import data_dir, resource_path
from .settings_ui import SettingsDialog
from .toast import Toast
from .tray import (
    CLASS_NAME,
    CMD_CAPTURE_FULLSCREEN,
    CMD_CAPTURE_REGION,
    CMD_EXIT,
    CMD_SETTINGS,
    CMD_TOGGLE_STARTUP,
    WM_SHOW_SETTINGS,
    TrayIcon,
)
from .winapi import (
    MonitorArea,
    acquire_single_instance,
    enable_dpi_awareness,
    get_foreground_window,
    get_monitor_at_cursor,
    get_virtual_screen,
    is_startup_enabled,
    release_single_instance,
    set_clipboard_image,
    set_foreground_window,
    set_startup_enabled,
    show_native_error,
    signal_existing_instance,
)

MUTEX_NAME = "Local\\QingJiePing.SingleInstance"
HK_REGION = 1
HK_FULLSCREEN = 2


def _log_error(text: str) -> None:
    try:
        path = data_dir() / "error.log"
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}]\n{text}\n")
    except OSError:
        pass


class Application:
    def __init__(self):
        self._closing = False
        self._startup_hint_shown = False
        self._hotkey_failures: List[Tuple[str, str]] = []
        self._prev_foreground = None
        self.events: "queue.Queue[tuple]" = queue.Queue()
        self.config = load_config()
        self.overlay: Optional[RegionOverlay] = None
        self.toast: Optional[Toast] = None
        self.settings: Optional[SettingsDialog] = None

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(APP_NAME)
        try:
            self.root.configure(bg="#F3F5FA")
        except tk.TclError:
            pass
        self.scale = max(1.0, min(self.root.winfo_fpixels("1i") / 96.0, 4.0))
        self.font_family = self._choose_font()
        self.icon_path = resource_path("assets/app.ico")
        self.header_icon_path = resource_path("assets/app_256.png")
        try:
            if self.icon_path.exists():
                self.root.iconbitmap(str(self.icon_path))
        except tk.TclError:
            pass
        self.root.report_callback_exception = self._tk_exception

        try:
            self.tray = TrayIcon(self.events, icon_path=self.icon_path)
        except Exception:
            try:
                self.root.destroy()
            except Exception:
                pass
            raise

        self._hotkey_failures = self._restore_hotkeys()
        self.root.after(15, self._pump_events)
        self.root.after(350, self._show_startup_hint)
        try:
            signal.signal(signal.SIGINT, self._on_sigint)
        except (ValueError, OSError):
            pass

    # ------------------------------------------------------------ 启动与主循环
    def _choose_font(self) -> str:
        try:
            families = set(tkfont.families(self.root))
        except tk.TclError:
            families = set()
        for candidate in ("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", "TkDefaultFont"):
            if candidate in families:
                return candidate
        return "TkDefaultFont"

    def run(self) -> None:
        try:
            self.root.mainloop()
        finally:
            if not self._closing:
                self.shutdown()

    def _on_sigint(self, *_args) -> None:
        if not self._closing:
            try:
                self.root.after(0, self.shutdown)
            except tk.TclError:
                pass

    def _tk_exception(self, exc, val, tb) -> None:
        text = "".join(traceback.format_exception(exc, val, tb))
        _log_error(text)
        if self._closing:
            return
        try:
            messagebox.showerror(APP_NAME, f"程序遇到一点问题：\n{val}", parent=self.root)
        except Exception:
            pass

    def _pump_events(self) -> None:
        if self._closing:
            return
        try:
            self.tray.pump()
            while True:
                try:
                    event = self.events.get_nowait()
                except queue.Empty:
                    break
                self._handle_event(event)
                if self._closing:
                    return
        except Exception:
            self._tk_exception(*sys.exc_info())
        finally:
            if not self._closing:
                try:
                    self.root.after(15, self._pump_events)
                except tk.TclError:
                    pass

    def _handle_event(self, event: tuple) -> None:
        kind = event[0]
        if kind == "hotkey":
            if self.overlay is not None or self.settings is not None:
                return
            if event[1] == HK_REGION:
                self._start_region_capture()
            elif event[1] == HK_FULLSCREEN:
                self._start_fullscreen_capture()
        elif kind == "tray_left":
            self._open_settings()
        elif kind == "tray_menu":
            self._show_tray_menu()
        elif kind == "show_settings":
            self._open_settings()
        elif kind == "taskbar_created":
            self.tray.add_icon()
            self._update_tooltip()
        elif kind == "exit":
            self.shutdown()

    # ------------------------------------------------------------ 提示浮层
    def _toast_work_area(self) -> MonitorArea:
        try:
            return get_monitor_at_cursor().work
        except Exception:
            x, y, w, h = get_virtual_screen()
            return MonitorArea(x, y, x + w, y + h)

    def _show_toast(self, title: str, subtitle: str, *, kind: str = "success", duration_ms: int = 2000) -> None:
        self._dismiss_toast()
        try:
            toast = Toast(
                self.root, title, subtitle,
                kind=kind,
                duration_ms=duration_ms,
                work_area=self._toast_work_area(),
                font_family=self.font_family,
                scale=self.scale,
            )
        except Exception:
            _log_error("显示提示浮层失败:\n" + traceback.format_exc())
            return
        self.toast = toast
        toast.on_close = lambda: self._on_toast_closed(toast)

    def _on_toast_closed(self, toast: Optional[Toast]) -> None:
        if self.toast is toast:
            self.toast = None

    def _dismiss_toast(self) -> None:
        toast = self.toast
        self.toast = None
        if toast is not None:
            try:
                toast.close()
            except Exception:
                pass

    def _show_error_toast(self, title: str, subtitle: str) -> None:
        self._show_toast(title, subtitle, kind="error", duration_ms=5000)

    def _prepare_capture(self) -> None:
        """截图前收起可能遮挡画面的提示浮层，并等待它从屏幕上消失。"""
        if self.toast is None:
            return
        self._dismiss_toast()
        try:
            self.root.update_idletasks()
        except tk.TclError:
            pass
        time.sleep(0.045)

    def _show_startup_hint(self) -> None:
        if self._closing or self._startup_hint_shown:
            return
        self._startup_hint_shown = True
        if self.overlay is not None or self.settings is not None:
            return
        if self._hotkey_failures:
            labels = []
            for kind, text in self._hotkey_failures:
                prefix = "区域快捷键" if kind == "region" else "全屏快捷键"
                labels.append(f"{prefix} {text}")
            subtitle = "、".join(labels) + " 未能生效，可能已被占用；点击托盘图标打开设置更换"
            self._show_error_toast("部分快捷键未能生效", subtitle)
            return
        region = self.tray.registered.get(HK_REGION)
        if region is not None:
            subtitle = f"按 {region.text} 框选并标注，点“完成”或按 Enter 复制后 Ctrl+V 粘贴"
        else:
            subtitle = "点击托盘图标打开设置，指定截屏快捷键"
        self._show_toast("轻截屏已在后台运行", subtitle, kind="info", duration_ms=3200)

    # ------------------------------------------------------------ 全局快捷键
    def _restore_hotkeys(self) -> List[Tuple[str, str]]:
        self.tray.unregister_all()
        failures: List[Tuple[str, str]] = []

        region_text = str(self.config.get("region_hotkey") or "")
        region_spec = parse_hotkey(region_text)
        if region_spec is None or not self.tray.register_hotkey(HK_REGION, region_spec):
            failures.append(("region", region_text))

        full_text = str(self.config.get("fullscreen_hotkey") or "")
        if full_text:
            full_spec = parse_hotkey(full_text)
            if full_spec is None or not self.tray.register_hotkey(HK_FULLSCREEN, full_spec):
                failures.append(("fullscreen", full_text))

        self._hotkey_failures = failures
        self._update_tooltip()
        return failures

    def _update_tooltip(self) -> None:
        region = self.tray.registered.get(HK_REGION)
        if region is not None:
            tip = f"{APP_NAME} · 区域截屏 {region.text}"
        else:
            tip = f"{APP_NAME} · 点击图标设置快捷键"
        self.tray.update_tooltip(tip)

    # ------------------------------------------------------------ 托盘菜单
    def _show_tray_menu(self) -> None:
        region = self.tray.registered.get(HK_REGION)
        full = self.tray.registered.get(HK_FULLSCREEN)
        settings_open = self.settings is not None
        try:
            autostart = is_startup_enabled()
        except Exception:
            autostart = False
        command = self.tray.show_context_menu(
            region_hint=region.text if region is not None else "",
            fullscreen_hint=full.text if full is not None else "",
            capture_enabled=(self.settings is None and self.overlay is None),
            settings_open=settings_open,
            autostart_enabled=autostart,
        )
        if command == CMD_CAPTURE_REGION:
            self._start_region_capture()
        elif command == CMD_CAPTURE_FULLSCREEN:
            self._start_fullscreen_capture()
        elif command == CMD_SETTINGS:
            self._open_settings()
        elif command == CMD_TOGGLE_STARTUP:
            self._toggle_autostart_from_tray(autostart)
        elif command == CMD_EXIT:
            self.shutdown()

    def _toggle_autostart_from_tray(self, currently_enabled: bool) -> None:
        target = not currently_enabled
        try:
            set_startup_enabled(target)
        except OSError:
            self._show_error_toast("无法修改开机自动启动", "请检查系统权限后重试")
            return
        if target:
            self._show_toast(
                "已开启开机自动启动", "下次登录 Windows 后会在系统托盘后台运行",
                kind="success", duration_ms=2200,
            )
        else:
            self._show_toast(
                "已关闭开机自动启动", "下次登录 Windows 时不再自动运行",
                kind="info", duration_ms=2200,
            )

    # ------------------------------------------------------------ 截屏
    def _grab_virtual_screen(self) -> Tuple[Image.Image, int, int, int, int]:
        vx, vy, vw, vh = get_virtual_screen()
        image = ImageGrab.grab(all_screens=True)
        if image.mode != "RGB":
            image = image.convert("RGB")
        return image, vx, vy, vw, vh

    def _start_region_capture(self) -> None:
        if self._closing or self.overlay is not None or self.settings is not None:
            return
        self._prepare_capture()
        self._prev_foreground = get_foreground_window()
        try:
            image, vx, vy, vw, vh = self._grab_virtual_screen()
            bounds = MonitorArea(vx, vy, vx + vw, vy + vh)
            hint_monitor = get_monitor_at_cursor().monitor
            try:
                self.root.update_idletasks()
            except tk.TclError:
                pass
            self.overlay = RegionOverlay(
                self.root, image, bounds,
                on_complete=self._on_capture_complete,
                font_family=self.font_family,
                scale=self.scale,
                hint_monitor=hint_monitor,
            )
        except Exception:
            _log_error("区域截屏启动失败:\n" + traceback.format_exc())
            self.overlay = None
            self._restore_foreground()
            self._show_error_toast("截屏失败", "无法启动截图选区，请稍后重试")

    def _restore_foreground(self) -> None:
        previous = self._prev_foreground
        self._prev_foreground = None
        if not previous:
            return
        try:
            set_foreground_window(previous)
        except Exception:
            pass

    def _on_capture_complete(self, image: Optional[Image.Image]) -> None:
        """选区/全屏编辑完成后回调：image 为带标注的最终图像，取消时为 None。"""
        self.overlay = None
        self._restore_foreground()
        if image is None:
            return
        try:
            set_clipboard_image(image)
        except Exception:
            _log_error("写入剪贴板失败:\n" + traceback.format_exc())
            self._show_error_toast("无法复制到剪贴板", "剪贴板可能被其他程序占用，请稍后重试")
            return
        if bool(self.config.get("show_toast", True)):
            w, h = image.size
            self._show_toast(
                "截图已复制到剪贴板", f"{w} × {h} 像素，按 Ctrl+V 即可粘贴",
                kind="success", duration_ms=2000,
            )

    def _start_fullscreen_capture(self) -> None:
        if self._closing or self.overlay is not None or self.settings is not None:
            return
        self._prepare_capture()
        self._prev_foreground = get_foreground_window()
        try:
            monitor = get_monitor_at_cursor().monitor
            full, vx, vy, vw, vh = self._grab_virtual_screen()
            sx = full.width / float(vw)
            sy = full.height / float(vh)
            box = (
                int(round((monitor.left - vx) * sx)),
                int(round((monitor.top - vy) * sy)),
                int(round((monitor.right - vx) * sx)),
                int(round((monitor.bottom - vy) * sy)),
            )
            box = (
                max(0, box[0]), max(0, box[1]),
                min(full.width, box[2]), min(full.height, box[3]),
            )
            if box[2] <= box[0] or box[3] <= box[1]:
                raise RuntimeError("无法定位当前显示器")
            image = full.crop(box)
            bounds = MonitorArea(monitor.left, monitor.top, monitor.right, monitor.bottom)
            if image.size != (bounds.width, bounds.height):
                image = image.resize((bounds.width, bounds.height), Image.Resampling.LANCZOS)
            try:
                self.root.update_idletasks()
            except tk.TclError:
                pass
            self.overlay = RegionOverlay(
                self.root, image, bounds,
                on_complete=self._on_capture_complete,
                font_family=self.font_family,
                scale=self.scale,
                start_in_edit=True,
            )
        except Exception:
            _log_error("全屏截屏启动失败:\n" + traceback.format_exc())
            self.overlay = None
            self._restore_foreground()
            self._show_error_toast("截屏失败", "无法获取屏幕画面，请稍后重试")

    # ------------------------------------------------------------ 设置窗口
    def _open_settings(self) -> None:
        if self._closing or self.overlay is not None:
            return
        if self.settings is not None:
            self.settings.bring_to_front()
            return
        self._dismiss_toast()
        # 设置期间暂停全局热键，避免录制组合键时被本程序抢先响应
        self.tray.unregister_all()
        try:
            autostart = is_startup_enabled()
        except Exception:
            autostart = False
        try:
            dialog = SettingsDialog(
                self.root,
                region_hotkey=str(self.config.get("region_hotkey") or ""),
                fullscreen_hotkey=str(self.config.get("fullscreen_hotkey") or ""),
                show_toast=bool(self.config.get("show_toast", True)),
                autostart_enabled=autostart,
                font_family=self.font_family,
                scale=self.scale,
                icon_path=self.icon_path,
                header_icon_path=self.header_icon_path,
                on_save=self._save_settings,
                on_cancel=self._on_settings_cancelled,
                on_closed=self._on_settings_closed,
            )
        except Exception:
            _log_error("打开设置窗口失败:\n" + traceback.format_exc())
            self._restore_hotkeys()
            self._show_error_toast("无法打开设置", "请稍后重试")
            return
        self.settings = dialog

    def _on_settings_closed(self) -> None:
        self.settings = None

    def _on_settings_cancelled(self) -> None:
        failures = self._restore_hotkeys()
        if failures and not self._closing:
            self._show_error_toast("部分快捷键未能恢复", "可能已被其他程序占用，请重新打开设置指定")

    def _save_settings(self, region_text: str, full_text: str, show_toast: bool, autostart: bool) -> Tuple[bool, str]:
        region_text = (region_text or "").strip()
        full_text = (full_text or "").strip()

        if not region_text:
            return False, "请为区域截屏设置一个快捷键。"
        region_spec = parse_hotkey(region_text)
        if region_spec is None:
            return False, "区域截屏快捷键格式无效，请重新录制。"
        full_spec = parse_hotkey(full_text) if full_text else None
        if full_text and full_spec is None:
            return False, "全屏截屏快捷键格式无效，请重新录制。"
        if full_spec is not None and (full_spec.modifiers, full_spec.vk) == (region_spec.modifiers, region_spec.vk):
            return False, "区域截屏和全屏截屏不能使用相同的快捷键。"

        # 此时设置窗口打开期间全局热键处于暂停状态，重新注册前先清空
        self.tray.unregister_all()
        new_specs = {HK_REGION: region_spec}
        if full_spec is not None:
            new_specs[HK_FULLSCREEN] = full_spec

        old_autostart = is_startup_enabled()
        startup_changed = bool(autostart) != old_autostart
        if startup_changed:
            try:
                set_startup_enabled(bool(autostart))
            except OSError:
                return False, "无法修改开机自动启动设置，请检查系统权限后重试。"

        for hotkey_id, spec in new_specs.items():
            if not self.tray.register_hotkey(hotkey_id, spec):
                self.tray.unregister_all()
                if startup_changed:
                    try:
                        set_startup_enabled(old_autostart)
                    except OSError:
                        pass
                return False, f"快捷键 {spec.text} 无法注册，可能已被系统或其他程序占用，请更换组合。"

        new_config = dict(self.config)
        new_config.update(
            {
                "region_hotkey": region_spec.text,
                "fullscreen_hotkey": full_spec.text if full_spec is not None else "",
                "show_toast": bool(show_toast),
            }
        )
        try:
            save_config(new_config)
        except OSError:
            self.tray.unregister_all()
            if startup_changed:
                try:
                    set_startup_enabled(old_autostart)
                except OSError:
                    pass
            return False, "无法保存设置文件，请检查磁盘空间或写入权限后重试。"

        self.config = new_config
        self._hotkey_failures = []
        self._update_tooltip()
        summary = f"区域截屏 {region_spec.text}"
        if full_spec is not None:
            summary += f" · 全屏截屏 {full_spec.text}"
        else:
            summary += " · 全屏快捷键未启用"
        self._show_toast("设置已保存", summary, kind="success", duration_ms=2200)
        return True, ""

    # ------------------------------------------------------------ 退出
    def shutdown(self) -> None:
        if self._closing:
            return
        self._closing = True
        try:
            if self.overlay is not None:
                overlay = self.overlay
                self.overlay = None
                try:
                    overlay.close(silent=True)
                except Exception:
                    pass
            if self.toast is not None:
                toast = self.toast
                self.toast = None
                try:
                    toast.close()
                except Exception:
                    pass
            if getattr(self, "tray", None) is not None:
                try:
                    self.tray.shutdown()
                except Exception:
                    pass
        finally:
            self.settings = None
            try:
                self.root.quit()
            except Exception:
                pass
            try:
                self.root.destroy()
            except Exception:
                pass


def main() -> int:
    enable_dpi_awareness()
    mutex = acquire_single_instance(MUTEX_NAME)
    if mutex is None:
        # 已有实例在后台运行：请它打开设置窗口，自己安静退出
        if signal_existing_instance(CLASS_NAME, WM_SHOW_SETTINGS):
            return 0
        show_native_error(APP_NAME, f"{APP_NAME} 已在后台运行。\n请在系统托盘中找到它的图标。")
        return 0
    try:
        app = Application()
        app.run()
        return 0
    except Exception as exc:
        _log_error("启动或运行失败:\n" + traceback.format_exc())
        show_native_error(APP_NAME, f"{APP_NAME} 启动失败：\n{exc}")
        return 1
    finally:
        release_single_instance(mutex)

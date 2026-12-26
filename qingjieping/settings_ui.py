"""设置窗口：录制快捷键、通知开关、开机自启动。"""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont
from tkinter import ttk
from typing import Callable, Optional, Tuple

from PIL import Image, ImageTk

from . import APP_NAME
from . import hotkey
from .winapi import force_foreground_window, get_active_modifiers, get_monitor_at_cursor, toplevel_hwnd

RESAMPLE = Image.Resampling.LANCZOS

_BG = "#F3F5FA"
_CARD = "#FFFFFF"
_BORDER = "#E2E8F0"
_TEXT = "#0F172A"
_MUTED = "#64748B"
ACCENT = "#2563EB"
_ACCENT_HOVER = "#1D4ED8"
_DANGER = "#DC2626"
_FIELD_BORDER = "#94A3B8"
_TRACK = "#F1F5F9"


class HotkeyRecorder(tk.Frame):
    """可聚焦的快捷键录入框：获得焦点后直接按下组合键即可录制。"""

    def __init__(
        self,
        master: tk.Misc,
        *,
        value: str,
        allow_empty: bool,
        field_width: int,
        field_height: int,
        px: Callable[[float], int],
        font: tkfont.Font,
        on_change: Callable[[str], None],
        on_error: Callable[[str], None],
        on_interact: Callable[[], None],
    ):
        super().__init__(
            master,
            bg=_CARD,
            highlightthickness=px(1),
            highlightbackground=_FIELD_BORDER,
            highlightcolor=ACCENT,
            takefocus=1,
            width=field_width,
            height=field_height,
            bd=0,
            cursor="hand2",
        )
        self.pack_propagate(False)
        self._px = px
        self._value = value or ""
        self._allow_empty = allow_empty
        self._on_change = on_change
        self._on_error = on_error
        self._on_interact = on_interact
        self._recording = False

        self._label = tk.Label(
            self, text="", font=font, bg=_CARD, fg=_TEXT, anchor="w", cursor="hand2"
        )
        self._label.pack(fill="both", expand=True, padx=px(11))

        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        self.bind("<KeyPress>", self._on_key_press)
        self.bind("<Button-1>", self._on_click)
        self._label.bind("<Button-1>", self._on_click)
        self._render_value()

    # ------------------------------------------------------------ 属性
    @property
    def value(self) -> str:
        return self._value

    # ------------------------------------------------------------ 显示
    def _render_value(self) -> None:
        if self._value:
            self._label.configure(text=self._value, fg=_TEXT)
        else:
            self._label.configure(text="未设置", fg=_MUTED)

    def _show_invalid(self, text: str, message: str) -> None:
        self.configure(highlightcolor=_DANGER)
        self._label.configure(text=text, fg=_DANGER)
        self._on_error(message)

    def _on_click(self, _event):
        self.focus_set()
        return "break"

    def _on_focus_in(self, _event=None):
        if self._recording:
            return
        self._recording = True
        self.configure(highlightcolor=ACCENT)
        self._label.configure(text="请按下快捷键…", fg=_MUTED)
        self._on_interact()

    def _on_focus_out(self, _event=None):
        if not self._recording:
            return
        self._recording = False
        self.configure(highlightcolor=ACCENT)
        self._render_value()

    # ------------------------------------------------------------ 键盘录制
    def _on_key_press(self, event):
        if not self._recording:
            self.focus_set()
            return "break"
        keysym = event.keysym
        # 允许 Tab 继续在控件间移动焦点
        if keysym in ("Tab", "ISO_Left_Tab"):
            return None
        if keysym == "Escape":
            self._recording = False
            self.configure(highlightcolor=ACCENT)
            self._render_value()
            self._on_error("")
            try:
                self.winfo_toplevel().focus_set()
            except tk.TclError:
                pass
            return "break"
        if keysym in ("Return", "KP_Enter"):
            return "break"

        mods = get_active_modifiers()
        if hotkey.is_modifier_event(keysym, event.keycode):
            mod_text = hotkey.format_modifiers(mods)
            if mod_text:
                self._label.configure(text=f"{mod_text} + …", fg=_TEXT)
            else:
                self._label.configure(text="请按下快捷键…", fg=_MUTED)
            return "break"

        if keysym == "BackSpace":
            if mods == 0:
                self._handle_clear()
            else:
                self._show_invalid("BackSpace  ✕", "Backspace 不能用于组合键，只能用于清除快捷键。")
            return "break"

        key_name = hotkey.key_name_from_event(keysym, event.keycode)
        if key_name is None:
            return "break"

        if key_name == "Delete" and mods == 0:
            self._handle_clear()
            return "break"

        try:
            spec = hotkey.make_hotkey(mods, key_name)
        except hotkey.InvalidHotkey as exc:
            mod_text = hotkey.format_modifiers(mods)
            combo = f"{mod_text} + {key_name}" if mod_text else key_name
            self._show_invalid(f"{combo}  ✕", str(exc))
            return "break"

        self._value = spec.text
        self.configure(highlightcolor=ACCENT)
        self._label.configure(text=spec.text, fg=_TEXT)
        self._on_error("")
        self._on_change(spec.text)
        return "break"

    def _handle_clear(self) -> None:
        if self._allow_empty:
            self._value = ""
            self.configure(highlightcolor=ACCENT)
            self._render_value()
            self._on_error("")
            self._on_change("")
        else:
            self._show_invalid("不能为空", "区域截屏快捷键不能为空，请按下新的组合键。")


class SettingsDialog:
    """非模态设置窗口；打开期间由调用方暂停全局热键，关闭时恢复或应用新热键。"""

    def __init__(
        self,
        root: tk.Tk,
        *,
        region_hotkey: str,
        fullscreen_hotkey: str,
        show_toast: bool,
        autostart_enabled: bool,
        font_family: str,
        scale: float,
        icon_path: Optional[Path],
        header_icon_path: Optional[Path],
        on_save: Callable[[str, str, bool, bool], Tuple[bool, str]],
        on_cancel: Callable[[], None],
        on_closed: Callable[[], None],
    ):
        self.root = root
        self._on_save = on_save
        self._on_cancel = on_cancel
        self._on_closed = on_closed
        self._s = max(1.0, min(float(scale), 4.0))
        self._closed = False
        self._saved = False
        self._header_photo = None
        self._font_family = font_family
        self._icon_path = Path(icon_path) if icon_path else None

        self._init_fonts()
        self._build(region_hotkey, fullscreen_hotkey, show_toast, autostart_enabled, header_icon_path)
        self._center_and_show()

    # ------------------------------------------------------------ 尺寸与字体
    def _px(self, value: float) -> int:
        return max(1, int(round(value * self._s)))

    def _init_fonts(self) -> None:
        px = self._px
        fam = self._font_family
        self._f_title = tkfont.Font(root=self.root, family=fam, size=-px(24), weight="bold")
        self._f_subtitle = tkfont.Font(root=self.root, family=fam, size=-px(12))
        self._f_section = tkfont.Font(root=self.root, family=fam, size=-px(14), weight="bold")
        self._f_body = tkfont.Font(root=self.root, family=fam, size=-px(13))
        self._f_hint = tkfont.Font(root=self.root, family=fam, size=-px(11))
        self._f_note = tkfont.Font(root=self.root, family=fam, size=-px(12))
        self._f_field = tkfont.Font(root=self.root, family=fam, size=-px(13))
        self._f_button = tkfont.Font(root=self.root, family=fam, size=-px(13))
        self._f_button_bold = tkfont.Font(root=self.root, family=fam, size=-px(13), weight="bold")

    # ------------------------------------------------------------ 构建界面
    def _build(
        self,
        region_hotkey: str,
        fullscreen_hotkey: str,
        show_toast: bool,
        autostart_enabled: bool,
        header_icon_path: Optional[Path],
    ) -> None:
        px = self._px
        top = tk.Toplevel(self.root)
        self.top = top
        top.withdraw()
        top.title(f"{APP_NAME} · 设置")
        top.configure(bg=_BG)
        top.resizable(False, False)
        if self._icon_path and self._icon_path.exists():
            try:
                top.iconbitmap(str(self._icon_path))
            except tk.TclError:
                pass

        outer = tk.Frame(top, bg=_BG, padx=px(24), pady=px(16))
        outer.pack(fill="both", expand=True)

        # 头部：图标 + 名称 + 一句话说明
        header = tk.Frame(outer, bg=_BG)
        header.pack(fill="x")
        if header_icon_path and Path(header_icon_path).exists():
            try:
                img = Image.open(header_icon_path).convert("RGBA")
                img = img.resize((px(46), px(46)), RESAMPLE)
                self._header_photo = ImageTk.PhotoImage(img, master=top)
                tk.Label(header, image=self._header_photo, bg=_BG).pack(
                    side="left", padx=(0, px(12))
                )
            except Exception:
                self._header_photo = None
        header_text = tk.Frame(header, bg=_BG)
        header_text.pack(side="left", fill="x", expand=True)
        tk.Label(
            header_text, text=APP_NAME, font=self._f_title, bg=_BG, fg=_TEXT, anchor="w"
        ).pack(anchor="w")
        tk.Label(
            header_text,
            text="框选截屏 · 自动复制到剪贴板 · 随时 Ctrl+V 粘贴",
            font=self._f_subtitle,
            bg=_BG,
            fg=_MUTED,
            anchor="w",
        ).pack(anchor="w", pady=(px(2), 0))

        # 快捷键卡片
        card1 = self._card(outer, pady=(px(16), px(10)))
        tk.Label(
            card1, text="快捷键", font=self._f_section, bg=_CARD, fg=_TEXT, anchor="w"
        ).pack(anchor="w")
        rows = tk.Frame(card1, bg=_CARD)
        rows.pack(fill="x", pady=(px(10), 0))
        rows.grid_columnconfigure(0, weight=1)
        self.region_rec = self._add_hotkey_row(
            rows, 0, "区域截屏", "框选任意区域，截屏后自动复制",
            region_hotkey, allow_empty=False, top_pad=0,
        )
        self.full_rec = self._add_hotkey_row(
            rows, 1, "全屏截屏", "截取当前屏幕，可留空不启用",
            fullscreen_hotkey, allow_empty=True, top_pad=px(10),
        )
        help_text = (
            "点击输入框后按下组合键，需包含 Ctrl / Alt / Shift / Win；\n"
            "F1–F24、PrintScreen 可单独用；全屏按 Backspace/Delete 清除。"
        )
        tk.Label(
            card1,
            text=help_text,
            font=self._f_hint,
            bg=_CARD,
            fg=_MUTED,
            justify="left",
            anchor="w",
            wraplength=px(430),
        ).pack(fill="x", anchor="w", pady=(px(10), 0))

        # 常规卡片
        card2 = self._card(outer, pady=(0, px(4)))
        tk.Label(
            card2, text="常规", font=self._f_section, bg=_CARD, fg=_TEXT, anchor="w"
        ).pack(anchor="w")
        style = ttk.Style(top)
        try:
            style.configure(
                "Settings.TCheckbutton",
                background=_CARD,
                foreground=_TEXT,
                font=self._f_body,
            )
            style.map(
                "Settings.TCheckbutton",
                background=[("active", _CARD)],
                foreground=[("disabled", _MUTED)],
            )
        except tk.TclError:
            pass
        self.show_var = tk.BooleanVar(master=top, value=bool(show_toast))
        self.auto_var = tk.BooleanVar(master=top, value=bool(autostart_enabled))
        self.show_chk = ttk.Checkbutton(
            card2,
            text="截屏后显示“已复制到剪贴板”提示",
            variable=self.show_var,
            style="Settings.TCheckbutton",
            takefocus=True,
            cursor="hand2",
            command=self.clear_error,
        )
        self.show_chk.pack(anchor="w", pady=(px(10), 0))
        self.auto_chk = ttk.Checkbutton(
            card2,
            text="开机自动启动（登录 Windows 后在系统托盘后台运行）",
            variable=self.auto_var,
            style="Settings.TCheckbutton",
            takefocus=True,
            cursor="hand2",
            command=self.clear_error,
        )
        self.auto_chk.pack(anchor="w", pady=(px(8), 0))

        # 错误提示：平时只占一行高度，出现较长提示时窗口自动向下扩展
        self.error_label = tk.Label(
            outer,
            text="",
            font=self._f_note,
            bg=_BG,
            fg=_DANGER,
            anchor="w",
            justify="left",
            wraplength=px(430),
        )
        self.error_label.pack(fill="x", pady=(px(4), 0))

        # 底部操作区
        footer = tk.Frame(outer, bg=_BG)
        footer.pack(fill="x")
        tk.Label(
            footer, text="保存后立即生效", font=self._f_hint, bg=_BG, fg=_MUTED
        ).pack(side="left")
        buttons = tk.Frame(footer, bg=_BG)
        buttons.pack(side="right")
        self.cancel_btn = self._make_button(buttons, "取消", self._dismiss, primary=False)
        self.cancel_btn.pack(side="left", padx=(0, px(10)))
        self.save_btn = self._make_button(buttons, "保存并应用", self._save, primary=True)
        self.save_btn.pack(side="left")

        top.protocol("WM_DELETE_WINDOW", self._dismiss)
        top.bind("<Escape>", self._on_escape)
        top.bind("<Return>", self._on_return)

    def _card(self, parent: tk.Misc, pady) -> tk.Frame:
        px = self._px
        card = tk.Frame(
            parent,
            bg=_CARD,
            highlightbackground=_BORDER,
            highlightcolor=_BORDER,
            highlightthickness=px(1),
            bd=0,
        )
        card.pack(fill="x", pady=pady)
        inner = tk.Frame(card, bg=_CARD)
        inner.pack(fill="both", expand=True, padx=px(18), pady=px(12))
        return inner

    def _add_hotkey_row(
        self,
        parent: tk.Misc,
        row: int,
        title: str,
        desc: str,
        value: str,
        *,
        allow_empty: bool,
        top_pad: int,
    ) -> HotkeyRecorder:
        px = self._px
        left = tk.Frame(parent, bg=_CARD)
        left.grid(row=row, column=0, sticky="w", pady=(top_pad, 0))
        tk.Label(
            left, text=title, font=self._f_body, bg=_CARD, fg=_TEXT, anchor="w"
        ).pack(anchor="w")
        tk.Label(
            left, text=desc, font=self._f_hint, bg=_CARD, fg=_MUTED, anchor="w"
        ).pack(anchor="w", pady=(px(2), 0))
        recorder = HotkeyRecorder(
            parent,
            value=value,
            allow_empty=allow_empty,
            field_width=px(224),
            field_height=px(40),
            px=px,
            font=self._f_field,
            on_change=self._on_hotkey_changed,
            on_error=self.show_error,
            on_interact=self.clear_error,
        )
        recorder.grid(row=row, column=1, sticky="e", pady=(top_pad, 0))
        return recorder

    def _make_button(self, parent: tk.Misc, text: str, command, *, primary: bool) -> tk.Button:
        px = self._px
        if primary:
            button = tk.Button(
                parent,
                text=text,
                command=command,
                font=self._f_button_bold,
                bg=ACCENT,
                fg="#FFFFFF",
                activebackground=_ACCENT_HOVER,
                activeforeground="#FFFFFF",
                bd=0,
                relief="flat",
                highlightthickness=px(1),
                highlightbackground=ACCENT,
                highlightcolor="#93C5FD",
                padx=px(18),
                pady=px(8),
                cursor="hand2",
                takefocus=True,
            )
            normal, hover = ACCENT, _ACCENT_HOVER
        else:
            button = tk.Button(
                parent,
                text=text,
                command=command,
                font=self._f_button,
                bg=_CARD,
                fg=_TEXT,
                activebackground=_TRACK,
                activeforeground=_TEXT,
                bd=0,
                relief="flat",
                highlightthickness=px(1),
                highlightbackground=_FIELD_BORDER,
                highlightcolor=ACCENT,
                padx=px(16),
                pady=px(8),
                cursor="hand2",
                takefocus=True,
            )
            normal, hover = _CARD, _TRACK
        button.bind("<Enter>", lambda _e, b=button, c=hover: b.configure(bg=c))
        button.bind("<Leave>", lambda _e, b=button, c=normal: b.configure(bg=c))
        return button

    # ------------------------------------------------------------ 显示与聚焦
    def _center_and_show(self) -> None:
        top = self.top
        top.update_idletasks()
        width = top.winfo_reqwidth()
        height = top.winfo_reqheight()
        work = get_monitor_at_cursor().work
        x = work.left + max(0, (work.width - width) // 2)
        y = work.top + max(0, (work.height - height) // 3)
        top.geometry(f"+{x}+{y}")
        top.deiconify()
        top.lift()
        try:
            top.focus_force()
        except tk.TclError:
            pass
        top.after(60, self._initial_focus)

    def _initial_focus(self) -> None:
        if self._closed:
            return
        try:
            if not self.top.winfo_exists():
                return
        except tk.TclError:
            return
        self.bring_to_front()
        self.region_rec.focus_set()

    def bring_to_front(self) -> None:
        """把已打开的设置窗口带到前台（用于托盘再次点击或二次启动）。"""
        if self._closed:
            return
        try:
            if not self.top.winfo_exists():
                return
            self.top.deiconify()
            self.top.lift()
            self.top.attributes("-topmost", True)
            try:
                force_foreground_window(toplevel_hwnd(self.top.winfo_id()))
            except Exception:
                pass
            self.top.focus_force()
            self.top.after(250, self._drop_topmost)
        except tk.TclError:
            pass

    def _drop_topmost(self) -> None:
        if self._closed:
            return
        try:
            self.top.attributes("-topmost", False)
        except tk.TclError:
            pass

    # ------------------------------------------------------------ 回调与按钮
    def _on_hotkey_changed(self, _value: str) -> None:
        self.clear_error()

    def clear_error(self, *_args) -> None:
        try:
            self.error_label.configure(text="")
        except (AttributeError, tk.TclError):
            pass

    def show_error(self, message: str) -> None:
        try:
            self.error_label.configure(text=message or "")
        except tk.TclError:
            pass

    def _on_escape(self, _event=None):
        self._dismiss()
        return "break"

    def _on_return(self, _event=None):
        self._save()
        return "break"

    def _save(self) -> None:
        if self._closed:
            return
        self.clear_error()
        try:
            ok, message = self._on_save(
                self.region_rec.value,
                self.full_rec.value,
                bool(self.show_var.get()),
                bool(self.auto_var.get()),
            )
        except Exception as exc:  # 防御：保存逻辑出错时不让窗口静默失败
            self.show_error(f"保存设置时出错：{exc}")
            return
        if not ok:
            self.show_error(message or "保存失败，请检查设置。")
            return
        self._saved = True
        self._close()

    def _dismiss(self) -> None:
        if self._closed:
            return
        self._close()

    def _close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.top.destroy()
        except tk.TclError:
            pass
        try:
            if not self._saved:
                self._on_cancel()
        finally:
            try:
                self._on_closed()
            except Exception:
                pass

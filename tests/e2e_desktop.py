"""端到端桌面验证：真实全局热键、鼠标框选、剪贴板、设置录制、托盘回调与重启持久化。

需要交互式 Windows 桌面，运行时会模拟键盘鼠标并临时改写剪贴板：
    python tests/e2e_desktop.py python     # 验证源码运行
    python tests/e2e_desktop.py exe        # 验证 dist/ 下打包后的 exe
截图产物输出到 _e2e_artifacts/，便于人工检查界面。
"""
import ctypes
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import winreg
from ctypes import wintypes
from pathlib import Path

from PIL import Image, ImageChops, ImageGrab

ROOT = Path(__file__).resolve().parent.parent
ART = ROOT / "_e2e_artifacts"
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# ------------------------------------------------------------------ Win32 原型
for name, argtypes, restype in [
    ("FindWindowW", [ctypes.c_wchar_p, ctypes.c_wchar_p], ctypes.c_void_p),
    ("GetWindowTextW", [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int], ctypes.c_int),
    ("GetClassNameW", [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int], ctypes.c_int),
    ("GetWindowRect", [ctypes.c_void_p, ctypes.POINTER(wintypes.RECT)], ctypes.c_int),
    ("IsWindowVisible", [ctypes.c_void_p], ctypes.c_int),
    ("IsWindow", [ctypes.c_void_p], ctypes.c_int),
    ("GetWindowThreadProcessId", [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD),
    ("PostMessageW", [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t], ctypes.c_int),
    ("GetForegroundWindow", [], ctypes.c_void_p),
    ("SetCursorPos", [ctypes.c_int, ctypes.c_int], ctypes.c_int),
    ("GetCursorPos", [ctypes.c_void_p], ctypes.c_int),
    ("GetClipboardSequenceNumber", [], wintypes.DWORD),
    ("OpenClipboard", [ctypes.c_void_p], ctypes.c_int),
    ("EmptyClipboard", [], ctypes.c_int),
    ("CloseClipboard", [], ctypes.c_int),
    ("IsClipboardFormatAvailable", [ctypes.c_uint], ctypes.c_int),
    ("GetClipboardData", [ctypes.c_uint], ctypes.c_void_p),
    ("RegisterClipboardFormatW", [ctypes.c_wchar_p], ctypes.c_uint),
    ("SendInput", [ctypes.c_uint, ctypes.c_void_p, ctypes.c_int], ctypes.c_uint),
]:
    fn = getattr(user32, name)
    fn.argtypes = argtypes
    fn.restype = restype

kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
kernel32.GlobalUnlock.restype = ctypes.c_int

# mouse_event: (flags, dx, dy, data, extra)
user32.mouse_event.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_size_t]
user32.mouse_event.restype = None

ULONG_PTR = ctypes.c_size_t


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort), ("dwFlags", ctypes.c_uint),
        ("time", ctypes.c_uint), ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", ctypes.c_uint),
        ("dwFlags", ctypes.c_uint), ("time", ctypes.c_uint), ("dwExtraInfo", ULONG_PTR),
    ]


class INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("_pad", ctypes.c_byte * 32)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint), ("u", INPUTUNION)]


def key_event(vk, up=False):
    scan = user32.MapVirtualKeyW(vk, 0)
    inp = INPUT(type=1, u=INPUTUNION(ki=KEYBDINPUT(vk, scan, 0x0002 if up else 0, 0, 0)))
    if user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) != 1:
        raise RuntimeError(f"SendInput key failed vk={vk} err={ctypes.get_last_error()}")


def tap(vk, hold=0.03, settle=0.12):
    key_event(vk)
    time.sleep(hold)
    key_event(vk, True)
    time.sleep(settle)


def type_unicode(text: str, settle: float = 0.02) -> None:
    """向当前焦点控件输入任意字符（用于原生保存对话框的文件名输入框）。"""
    for ch in text:
        for up in (False, True):
            flags = 0x0004 | (0x0002 if up else 0)  # KEYEVENTF_UNICODE | KEYEVENTF_KEYUP
            inp = INPUT(type=1, u=INPUTUNION(ki=KEYBDINPUT(0, ord(ch), flags, 0, 0)))
            if user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) != 1:
                raise RuntimeError(f"SendInput unicode failed ch={ch!r} err={ctypes.get_last_error()}")
            time.sleep(0.004)
        time.sleep(settle)


def pixel_near(pixel, hex_color: str, tol: int = 45) -> bool:
    value = hex_color.lstrip("#")
    target = (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))
    return all(abs(int(pixel[i]) - target[i]) <= tol for i in range(3))


def find_save_dialog(pid):
    for w in visible_windows(pid):
        if w["class"] == "#32770" and "保存截图" in w["title"]:
            return w
    return None


def send_combo(*vks, settle=0.15):
    for vk in vks:
        key_event(vk)
        time.sleep(0.03)
    for vk in reversed(vks):
        key_event(vk, True)
        time.sleep(0.03)
    time.sleep(settle)


VK_TAB, VK_BACK, VK_SPACE, VK_ESCAPE, VK_RETURN = 0x09, 0x08, 0x20, 0x1B, 0x0D
VK_CONTROL, VK_MENU = 0x11, 0x12
VK_UP, VK_DOWN = 0x26, 0x28

ENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_ssize_t)


def windows_of(pid):
    result = []

    def callback(hwnd, _):
        wpid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
        if wpid.value == pid:
            title = ctypes.create_unicode_buffer(256)
            cls = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, title, 256)
            user32.GetClassNameW(hwnd, cls, 256)
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            result.append({
                "hwnd": int(hwnd), "title": title.value, "class": cls.value,
                "visible": bool(user32.IsWindowVisible(hwnd)),
                "rect": (rect.left, rect.top, rect.right, rect.bottom),
            })
        return 1

    user32.EnumWindows(ENUMPROC(callback), 0)
    return result


def visible_windows(pid):
    return [w for w in windows_of(pid) if w["visible"]]


def virtual_screen():
    return tuple(
        int(user32.GetSystemMetrics(i)) for i in (76, 77, 78, 79)
    )


def screen_rect():
    vx, vy, vw, vh = virtual_screen()
    return (vx, vy, vx + vw, vy + vh)


def find_overlay(pid):
    target = screen_rect()
    for w in visible_windows(pid):
        if w["class"] == "TkTopLevel" and w["rect"] == target:
            return w
    return None


def find_settings(pid):
    for w in visible_windows(pid):
        if w["class"] == "TkTopLevel" and "设置" in w["title"]:
            return w
    return None


def find_toast(pid):
    for w in visible_windows(pid):
        r = w["rect"]
        if w["class"] == "TkTopLevel" and w["title"] == "轻截屏" and 60 <= r[3] - r[1] <= 180 and 200 <= r[2] - r[0] <= 700:
            return w
    return None


def wait_for(fn, timeout=4.0, interval=0.04, desc="condition"):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = fn()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError(f"timeout waiting for {desc}")


def wait_gone(fn, timeout=4.0, interval=0.05, desc="window"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not fn():
            return
        time.sleep(interval)
    raise AssertionError(f"timeout waiting for {desc} to disappear")


def wait_overlay_gone(pid, timeout=4.0):
    wait_gone(lambda: find_overlay(pid), timeout=timeout, desc="overlay")


def cursor_pos():
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def drag(x1, y1, x2, y2, *, steps=8, hold=0.14, on_hold=None, step_pause=0.025):
    user32.SetCursorPos(x1, y1)
    time.sleep(0.15)
    user32.mouse_event(0x0002, 0, 0, 0, 0)  # LEFTDOWN
    time.sleep(0.10)
    for i in range(1, steps + 1):
        user32.SetCursorPos(x1 + int(round((x2 - x1) * i / steps)), y1 + int(round((y2 - y1) * i / steps)))
        time.sleep(step_pause)
    time.sleep(hold)
    if on_hold is not None:
        on_hold()
    user32.mouse_event(0x0004, 0, 0, 0, 0)  # LEFTUP
    time.sleep(0.08)


def click_at(x, y):
    user32.SetCursorPos(x, y)
    time.sleep(0.12)
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.06)
    user32.mouse_event(0x0004, 0, 0, 0, 0)


def get_clipboard_image():
    clip = ImageGrab.grabclipboard()
    return clip if isinstance(clip, Image.Image) else None


def read_dib_header():
    if not user32.OpenClipboard(None):
        return None
    try:
        handle = user32.GetClipboardData(8)
        if not handle:
            return None
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return None
        try:
            raw = ctypes.string_at(ptr, 20)
        finally:
            kernel32.GlobalUnlock(handle)
        bi_size, width, height, planes, bit_count = struct.unpack("<IiiHH", raw[:16])
        return {"biSize": bi_size, "width": width, "height": height, "planes": planes, "bitCount": bit_count}
    finally:
        user32.CloseClipboard()


def clear_clipboard():
    if user32.OpenClipboard(None):
        try:
            user32.EmptyClipboard()
        finally:
            user32.CloseClipboard()


def clipboard_initially_empty():
    if get_clipboard_image() is not None:
        return False
    # 文本或其他格式存在时也视为非空
    for fmt in (13, 1, 15):  # CF_UNICODETEXT, CF_TEXT, CF_HDROP
        if user32.IsClipboardFormatAvailable(fmt):
            return False
    return True


def image_diff_ratio(a, b):
    if a.size != b.size:
        return 1.0
    diff = ImageChops.difference(a.convert("RGB"), b.convert("RGB"))
    hist = diff.convert("L").histogram()
    changed = sum(hist) - hist[0]
    return changed / float(a.size[0] * a.size[1])


def png_format_id():
    return user32.RegisterClipboardFormatW("PNG")


def save_crop(path, rect, margin=8):
    screen = ImageGrab.grab()
    left = max(0, rect[0] - margin)
    top = max(0, rect[1] - margin)
    right = min(screen.width, rect[2] + margin)
    bottom = min(screen.height, rect[3] + margin)
    screen.crop((left, top, right, bottom)).save(path)


class AppProcess:
    def __init__(self, env, entry, tag):
        self.env = env
        self.entry = entry
        self.tag = tag
        self.data_dir = Path(env["QINGJIEPING_DATA_DIR"])
        self.out_path = self.data_dir / f"stdout_{tag}.txt"
        self.err_path = self.data_dir / f"stderr_{tag}.txt"
        self.out = open(self.out_path, "w", encoding="utf-8")
        self.err = open(self.err_path, "w", encoding="utf-8")
        self.proc = subprocess.Popen(
            entry, cwd=str(ROOT), env=env, stdout=self.out, stderr=self.err,
            creationflags=0x08000000,
        )
        self.pid = self.proc.pid
        self.hwnd = None
        # PyInstaller onefile 会由引导进程再启动真正的 Python 子进程，托盘窗口属于子进程
        self._is_exe = str(entry[0]).lower().endswith(".exe")
        self._wait_tray()

    def _wait_tray(self):
        deadline = time.time() + (15 if self._is_exe else 6)
        while time.time() < deadline:
            hwnd = user32.FindWindowW("QingJiePingTrayWindow", None)
            if hwnd:
                wpid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
                # 测试进程在两次启动之间保证没有遗留实例；exe 模式下窗口 PID 是子进程 PID
                if wpid.value == self.pid or self._is_exe:
                    self.pid = int(wpid.value)
                    self.hwnd = int(hwnd)
                    return
            if self.proc.poll() is not None:
                raise AssertionError(f"app exited early rc={self.proc.returncode}: {self.read_err()}")
            time.sleep(0.05)
        raise AssertionError("tray window not found")

    def alive(self):
        return self.proc.poll() is None

    def read_err(self):
        self.out.flush(); self.err.flush()
        text = self.err_path.read_text(encoding="utf-8", errors="replace")
        if (self.data_dir / "error.log").exists():
            text += "\n--- error.log ---\n" + (self.data_dir / "error.log").read_text(encoding="utf-8", errors="replace")
        return text[-4000:]

    def assert_no_error_log(self):
        log = self.data_dir / "error.log"
        assert not log.exists(), f"unexpected error.log:\n{log.read_text(encoding='utf-8', errors='replace')}"

    def close(self):
        if self.hwnd and user32.IsWindow(self.hwnd):
            user32.PostMessageW(self.hwnd, 0x0010, 0, 0)  # WM_CLOSE
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.pid)], capture_output=True)
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
        self.out.close(); self.err.close()


def wait_clipboard_change(seq0, timeout=3.0):
    def check():
        if user32.GetClipboardSequenceNumber() == seq0:
            return None
        img = get_clipboard_image()
        return img
    return wait_for(check, timeout=timeout, desc="clipboard image")


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "python"
    if mode == "exe":
        exe = next((ROOT / "dist").glob("*.exe"), None)
        assert exe is not None, "dist exe not found"
        base_cmd = [str(exe)]
    else:
        base_cmd = [sys.executable, str(ROOT / "main.py")]

    ART.mkdir(exist_ok=True)
    for old in ART.glob("*.png"):
        old.unlink()
    data_dir = Path(tempfile.mkdtemp(prefix="qjp_e2e_"))
    run_key_path = rf"Software\QingJiePingE2E_{os.getpid()}"
    env = os.environ.copy()
    env["QINGJIEPING_DATA_DIR"] = str(data_dir)
    env["QINGJIEPING_RUN_KEY"] = run_key_path
    initial_empty = clipboard_initially_empty()
    monitor_rect = screen_rect()
    print("mode", mode, "cmd", base_cmd, "data", data_dir, "screen", monitor_rect, "clip_empty", initial_empty, flush=True)

    app = None
    try:
        # ---------------------------------------------------------- 启动
        app = AppProcess(env, base_cmd, "one")
        print("[1] app started pid", app.pid, "tray hwnd", app.hwnd, flush=True)
        time.sleep(4.3)  # 等启动提示自动消失

        # ---------------------------------------------------------- 托盘右键菜单
        user32.SetCursorPos(1200, 500)
        time.sleep(0.1)
        prev_fg = user32.GetForegroundWindow()
        user32.PostMessageW(app.hwnd, 0x8001, 1, 0x0205)  # WM_RBUTTONUP
        wait_for(lambda: any(w["class"] == "#32768" for w in windows_of(app.pid)), timeout=2.0, desc="tray popup menu")
        time.sleep(0.25)
        ImageGrab.grab(bbox=(850, 420, 1650, 900)).save(ART / "01_tray_menu.png")
        tap(VK_ESCAPE, settle=0.3)
        wait_gone(lambda: any(w["class"] == "#32768" for w in windows_of(app.pid)), timeout=2.0, desc="tray popup menu")
        assert app.alive() and user32.GetForegroundWindow() == prev_fg, "tray menu did not restore foreground"
        app.assert_no_error_log()
        print("[2] tray right-click menu opens, Esc closes, foreground restored", flush=True)

        # ---------------------------------------------------------- 区域截屏 + 标注编辑
        base = ImageGrab.grab()
        assert base.size == (monitor_rect[2], monitor_rect[3]), f"unexpected screen {base.size}"
        seq0 = user32.GetClipboardSequenceNumber()
        prev_fg = user32.GetForegroundWindow()
        send_combo(VK_CONTROL, VK_MENU, ord("A"))
        overlay = wait_for(lambda: find_overlay(app.pid), timeout=4.0, desc="region overlay")
        wait_for(lambda: user32.GetForegroundWindow() == overlay["hwnd"], timeout=2.0, desc="overlay foreground")
        time.sleep(0.45)
        ImageGrab.grab().save(ART / "02_overlay_idle.png")
        assert user32.GetClipboardSequenceNumber() == seq0

        shot_holder = {}

        def on_hold():
            ImageGrab.grab().save(ART / "03_overlay_dragging.png")
            shot_holder["seq_hold"] = user32.GetClipboardSequenceNumber()

        drag(400, 240, 900, 640, on_hold=on_hold, hold=0.18)
        assert shot_holder["seq_hold"] == seq0, "clipboard changed before selection release"
        # 松开鼠标后进入编辑模式：遮罩仍在、剪贴板不变
        time.sleep(0.55)
        assert find_overlay(app.pid) is not None, "selection release should enter editor instead of closing overlay"
        assert user32.GetClipboardSequenceNumber() == seq0, "clipboard changed before finishing edit"
        ImageGrab.grab().save(ART / "04_editor_idle.png")

        # 默认矩形工具：红色矩形 (rel 60,60 - 200,140)
        drag(460, 300, 600, 380)
        # 数字键 4 切到画笔并自由划线 (rel 300,60 - 400,80)
        tap(ord("4"), settle=0.15)
        drag(700, 300, 800, 320, steps=10)
        # 数字键 3 切到箭头 (rel 60,260 - 200,320)
        tap(ord("3"), settle=0.15)
        drag(460, 500, 600, 560)
        # 数字键 2 切到椭圆绘制 (rel 250,210 - 400,340)，随后 Ctrl+Z 撤销它
        tap(ord("2"), settle=0.15)
        drag(650, 450, 800, 580)
        time.sleep(0.3)
        ImageGrab.grab().save(ART / "05_editor_annotated.png")
        send_combo(VK_CONTROL, ord("Z"), settle=0.35)
        ImageGrab.grab().save(ART / "06_editor_after_undo.png")
        assert user32.GetClipboardSequenceNumber() == seq0, "editing must not touch clipboard"
        assert find_overlay(app.pid) is not None, "Ctrl+Z must keep editor open"
        # 回车完成：合成标注并复制到剪贴板
        tap(VK_RETURN, settle=0.35)
        clip = wait_clipboard_change(seq0, timeout=3.0)
        wait_overlay_gone(app.pid)
        time.sleep(0.15)
        assert clip.size == (500, 400), f"region clip size {clip.size}"
        assert clip.mode == "RGB", f"region clip mode {clip.mode}"
        expected = base.crop((400, 240, 900, 640))
        ratio = image_diff_ratio(clip, expected)
        assert 0.004 <= ratio <= 0.10, f"annotated clip change ratio out of range: {ratio:.4%}"
        # 已知标注像素：矩形左边框、画笔线中点、箭杆中点均为红色
        for label, point in (("rect border", (60, 100)), ("pen midpoint", (350, 70)), ("arrow shaft", (130, 290))):
            px = clip.getpixel(point)
            assert pixel_near(px, "#EF4444", 65), f"{label} at {point} expected red, got {px}"
        # 被撤销的椭圆顶部不应出现红色；矩形内部与外部也未污染
        undone_px = clip.getpixel((325, 210))
        assert not pixel_near(undone_px, "#EF4444", 80), f"undone ellipse still visible: {undone_px}"
        assert not pixel_near(clip.getpixel((130, 100)), "#EF4444", 60), "rectangle interior should stay clean"
        assert user32.IsClipboardFormatAvailable(8), "CF_DIB missing"
        assert user32.IsClipboardFormatAvailable(png_format_id()), "PNG clipboard format missing"
        header = read_dib_header()
        assert header and header["biSize"] >= 40 and header["width"] == 500 and abs(header["height"]) == 400, header
        wait_for(lambda: user32.GetForegroundWindow() == prev_fg, timeout=2.0, desc="foreground restore after region capture")
        clip.save(ART / "07_clipboard_region_annotated.png")
        toast = wait_for(lambda: find_toast(app.pid), timeout=1.5, desc="capture toast")
        assert user32.GetForegroundWindow() == prev_fg, "toast stole foreground"
        save_crop(ART / "08_toast_region.png", toast["rect"])
        print(f"[3] region edit: rect+pen+arrow kept, ellipse undone via Ctrl+Z; 500x400 changed={ratio:.4%} DIB={header}", flush=True)
        wait_gone(lambda: find_toast(app.pid), timeout=4.0, desc="capture toast")

        # ---------------------------------------------------------- 取消与单击重置
        seq_cancel = user32.GetClipboardSequenceNumber()
        prev_fg = user32.GetForegroundWindow()
        send_combo(VK_CONTROL, VK_MENU, ord("A"))
        overlay = wait_for(lambda: find_overlay(app.pid), timeout=3.0, desc="overlay for cancel")
        wait_for(lambda: user32.GetForegroundWindow() == overlay["hwnd"], timeout=2.0, desc="overlay foreground")
        time.sleep(0.4)
        tap(VK_ESCAPE, settle=0.25)
        wait_overlay_gone(app.pid)
        time.sleep(0.25)
        assert user32.GetClipboardSequenceNumber() == seq_cancel, "Esc cancel still modified clipboard"
        assert user32.GetForegroundWindow() == prev_fg, "Esc cancel did not restore foreground"

        send_combo(VK_CONTROL, VK_MENU, ord("A"))
        overlay = wait_for(lambda: find_overlay(app.pid), timeout=3.0, desc="overlay for tiny click")
        time.sleep(0.45)
        click_at(1000, 500)
        time.sleep(0.35)
        still = find_overlay(app.pid)
        assert still is not None and still["hwnd"] == overlay["hwnd"], "tiny click should reset selection instead of closing overlay"
        assert user32.GetClipboardSequenceNumber() == seq_cancel, "tiny click changed clipboard"
        ImageGrab.grab().save(ART / "09_overlay_after_tiny_click.png")
        tap(VK_ESCAPE, settle=0.3)
        wait_overlay_gone(app.pid)
        assert user32.GetForegroundWindow() == prev_fg, "second Esc cancel did not restore foreground"

        # 进入编辑模式后按 Esc 取消：不复制、不改剪贴板
        seq_edit_cancel = user32.GetClipboardSequenceNumber()
        prev_fg = user32.GetForegroundWindow()
        send_combo(VK_CONTROL, VK_MENU, ord("A"))
        overlay = wait_for(lambda: find_overlay(app.pid), timeout=3.0, desc="overlay for edit cancel")
        wait_for(lambda: user32.GetForegroundWindow() == overlay["hwnd"], timeout=2.0, desc="edit cancel overlay foreground")
        time.sleep(0.4)
        drag(500, 300, 620, 380)
        time.sleep(0.5)
        assert find_overlay(app.pid) is not None, "should be in edit mode before Esc"
        tap(ord("4"), settle=0.15)
        drag(530, 320, 590, 350)
        time.sleep(0.2)
        tap(VK_ESCAPE, settle=0.35)
        wait_overlay_gone(app.pid)
        time.sleep(0.2)
        assert user32.GetClipboardSequenceNumber() == seq_edit_cancel, "Esc in editor should not copy"
        assert user32.GetForegroundWindow() == prev_fg, "editor Esc did not restore foreground"
        print("[4] Esc cancels selection/editor, tiny click resets overlay, clipboard untouched", flush=True)

        # ---------------------------------------------------------- 全屏截屏（当前屏幕）+ 标注编辑
        base2 = ImageGrab.grab()
        seq_full0 = user32.GetClipboardSequenceNumber()
        prev_fg = user32.GetForegroundWindow()
        user32.SetCursorPos(1000, 500)
        time.sleep(0.15)
        send_combo(VK_CONTROL, VK_MENU, ord("F"))
        overlay = wait_for(lambda: find_overlay(app.pid), timeout=3.5, desc="fullscreen editor overlay")
        wait_for(lambda: user32.GetForegroundWindow() == overlay["hwnd"], timeout=2.5, desc="fullscreen editor foreground")
        time.sleep(0.45)
        assert user32.GetClipboardSequenceNumber() == seq_full0, "fullscreen capture copied before finishing edit"
        ImageGrab.grab().save(ART / "10_fullscreen_editor_idle.png")
        # 默认矩形画框，再切箭头画一条
        drag(200, 150, 700, 420)
        tap(ord("3"), settle=0.15)
        drag(800, 500, 1100, 300, steps=10)
        time.sleep(0.3)
        ImageGrab.grab().save(ART / "11_fullscreen_editor_drawn.png")
        assert user32.GetClipboardSequenceNumber() == seq_full0
        tap(VK_RETURN, settle=0.35)
        full_clip = wait_clipboard_change(seq_full0, timeout=3.5)
        wait_overlay_gone(app.pid)
        time.sleep(0.15)
        assert full_clip.size == (monitor_rect[2], monitor_rect[3]), f"full clip {full_clip.size}"
        ratio_full = image_diff_ratio(full_clip, base2)
        # 桌面上可能有正在刷新的窗口（终端/聊天面板），全屏比较放宽到 25%；
        # 若截错屏幕、全黑或截到遮罩，差异会远高于此阈值。
        assert ratio_full <= 0.25, f"full clip differs too much from screen: {ratio_full:.4%}"
        assert pixel_near(full_clip.getpixel((200, 285)), "#EF4444", 65), full_clip.getpixel((200, 285))
        assert pixel_near(full_clip.getpixel((950, 400)), "#EF4444", 65), full_clip.getpixel((950, 400))
        header = read_dib_header()
        assert header and header["width"] == full_clip.size[0] and abs(header["height"]) == full_clip.size[1], header
        wait_for(lambda: user32.GetForegroundWindow() == prev_fg, timeout=2.0, desc="foreground after fullscreen edit")
        full_clip.save(ART / "12_clipboard_fullscreen_annotated.png")
        toast = wait_for(lambda: find_toast(app.pid), timeout=1.5, desc="fullscreen toast")
        assert user32.GetForegroundWindow() == prev_fg, "fullscreen toast stole foreground"
        save_crop(ART / "13_toast_fullscreen.png", toast["rect"])
        print(f"[5] fullscreen edit: rect+arrow copied {full_clip.size} diff={ratio_full:.4%} fg restored toast={toast['rect']}", flush=True)
        wait_gone(lambda: find_toast(app.pid), timeout=4.0, desc="fullscreen toast")

        # 全屏编辑模式 Esc 取消
        seq_full_cancel = user32.GetClipboardSequenceNumber()
        prev_fg = user32.GetForegroundWindow()
        send_combo(VK_CONTROL, VK_MENU, ord("F"))
        overlay = wait_for(lambda: find_overlay(app.pid), timeout=3.5, desc="fullscreen editor for cancel")
        wait_for(lambda: user32.GetForegroundWindow() == overlay["hwnd"], timeout=2.5, desc="fullscreen cancel foreground")
        time.sleep(0.4)
        tap(VK_ESCAPE, settle=0.35)
        wait_overlay_gone(app.pid)
        time.sleep(0.2)
        assert user32.GetClipboardSequenceNumber() == seq_full_cancel, "Esc in fullscreen editor should not copy"
        assert user32.GetForegroundWindow() == prev_fg, "fullscreen editor Esc did not restore foreground"
        print("[5b] fullscreen editor Esc cancels without copying", flush=True)

        # ---------------------------------------------------------- 编辑模式下双击鼠标完成
        seq_dc = user32.GetClipboardSequenceNumber()
        prev_fg = user32.GetForegroundWindow()
        base_dc = ImageGrab.grab()
        send_combo(VK_CONTROL, VK_MENU, ord("A"))
        overlay = wait_for(lambda: find_overlay(app.pid), timeout=3.0, desc="overlay for double click")
        wait_for(lambda: user32.GetForegroundWindow() == overlay["hwnd"], timeout=2.0, desc="double click overlay foreground")
        time.sleep(0.4)
        drag(500, 300, 700, 420)            # 选区 200x120
        time.sleep(0.5)
        assert find_overlay(app.pid) is not None, "should be in edit mode before double click"
        drag(520, 330, 640, 390)            # 默认矩形 rel (20,30)-(140,90)
        time.sleep(0.25)
        click_at(600, 360)                  # 第一下点击只算普通点击，不完成
        time.sleep(0.08)
        assert user32.GetClipboardSequenceNumber() == seq_dc, "single click in editor must not finish"
        assert find_overlay(app.pid) is not None, "single click closed editor"
        click_at(600, 360)                  # 第二下构成双击 -> 等同于点击“完成”
        dc_clip = wait_clipboard_change(seq_dc, timeout=3.0)
        wait_overlay_gone(app.pid)
        wait_for(lambda: user32.GetForegroundWindow() == prev_fg, timeout=2.0, desc="foreground after double click finish")
        assert dc_clip.size == (200, 120), dc_clip.size
        ref_dc = base_dc.crop((500, 300, 700, 420))
        ratio_dc = image_diff_ratio(dc_clip, ref_dc)
        assert 0.01 <= ratio_dc <= 0.20, f"expected annotated double-click result, change ratio={ratio_dc:.4%}"
        assert pixel_near(dc_clip.getpixel((20, 60)), "#EF4444", 70), dc_clip.getpixel((20, 60))
        click_px = dc_clip.getpixel((100, 60))
        ref_px = ref_dc.getpixel((100, 60))
        assert all(abs(int(click_px[i]) - int(ref_px[i])) <= 40 for i in range(3)), f"double-click left stray mark: {click_px} vs {ref_px}"
        dc_clip.save(ART / "12b_clipboard_double_click_done.png")
        print(f"[5c] double click finishes edit: 200x120 changed={ratio_dc:.4%} fg restored", flush=True)
        wait_gone(lambda: find_toast(app.pid), timeout=4.0, desc="double click toast")

        # ---------------------------------------------------------- 设置窗口：左键托盘回调 + 录制新快捷键
        user32.PostMessageW(app.hwnd, 0x8001, 1, 0x0202)  # 托盘左键
        settings = wait_for(lambda: find_settings(app.pid), timeout=3.0, desc="settings window")
        wait_for(lambda: user32.GetForegroundWindow() == settings["hwnd"], timeout=2.0, desc="settings foreground")
        time.sleep(0.45)
        save_crop(ART / "09_settings_open.png", settings["rect"])

        send_combo(VK_CONTROL, VK_MENU, ord("B"))
        time.sleep(0.2)
        save_crop(ART / "10_settings_recorded.png", settings["rect"])
        tap(VK_TAB, settle=0.15)      # -> 全屏截屏输入框
        tap(VK_BACK, settle=0.15)     # 清除全屏快捷键
        tap(VK_TAB, settle=0.12)      # -> 截屏后显示提示
        tap(VK_TAB, settle=0.12)      # -> 开机自动启动
        tap(VK_SPACE, settle=0.15)    # 勾选开机自动启动（写入隔离的测试注册表键）
        tap(VK_TAB, settle=0.12)      # -> 取消
        tap(VK_TAB, settle=0.12)      # -> 保存并应用
        save_crop(ART / "11_settings_before_save.png", find_settings(app.pid)["rect"])
        tap(VK_SPACE, settle=0.5)     # 保存
        try:
            wait_gone(lambda: find_settings(app.pid), timeout=3.0, desc="settings after save")
        except AssertionError:
            current = find_settings(app.pid)
            if current:
                save_crop(ART / "99_settings_stuck.png", current["rect"])
            raise
        time.sleep(0.35)
        cfg_path = data_dir / "config.json"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        assert cfg == {"region_hotkey": "Ctrl+Alt+B", "fullscreen_hotkey": "", "show_toast": True}, cfg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key_path) as key:
            run_cmd, run_type = winreg.QueryValueEx(key, "QingJiePing")
        assert run_type == winreg.REG_SZ, (run_type, run_cmd)
        if mode == "exe":
            assert run_cmd.strip('"').lower() == str(Path(base_cmd[0])).lower(), run_cmd
        else:
            assert "pythonw" in run_cmd.lower() and "main.py" in run_cmd.lower(), run_cmd
        app.assert_no_error_log()
        print("[6] settings saved via keyboard recording:", cfg, "| run:", run_cmd, flush=True)
        wait_gone(lambda: find_toast(app.pid), timeout=4.0, desc="settings-saved toast")

        # ---------------------------------------------------------- 新快捷键生效 + 工具栏鼠标点击编辑
        base3 = ImageGrab.grab()
        seq_new = user32.GetClipboardSequenceNumber()
        prev_fg = user32.GetForegroundWindow()
        send_combo(VK_CONTROL, VK_MENU, ord("B"))
        overlay = wait_for(lambda: find_overlay(app.pid), timeout=3.0, desc="overlay via new hotkey")
        wait_for(lambda: user32.GetForegroundWindow() == overlay["hwnd"], timeout=2.0, desc="new overlay foreground")
        time.sleep(0.4)
        drag(600, 300, 750, 400)          # 选区 150x100
        time.sleep(0.55)
        assert find_overlay(app.pid) is not None, "new hotkey selection should enter editor"
        assert user32.GetClipboardSequenceNumber() == seq_new, "editor must not copy before finishing"
        # 选区中心 x=675、下沿 y=400；工具栏宽 650 高 50，x=350,y=410
        tb_x, tb_y = 350, 410
        cy = tb_y + 25
        click_at(tb_x + 25 + 36 * 3, cy)   # 画笔
        click_at(tb_x + 178 + 28 * 3, cy)  # 蓝色
        click_at(tb_x + 360 + 30 * 2, cy)  # 粗线宽
        time.sleep(0.2)
        ImageGrab.grab().save(ART / "14_editor_toolbar_clicks.png")
        drag(620, 330, 720, 360, steps=10)  # rel (20,30) -> (120,60) 蓝色粗线
        time.sleep(0.25)
        ImageGrab.grab(bbox=(330, 285, 1010, 465)).save(ART / "15_editor_blue_thick_pen.png")
        assert user32.GetClipboardSequenceNumber() == seq_new
        click_at(tb_x + 650 - 31, cy)       # 点击“完成”
        new_clip = wait_clipboard_change(seq_new, timeout=3.0)
        wait_overlay_gone(app.pid)
        assert new_clip.size == (150, 100), f"new hotkey clip {new_clip.size}"
        ratio_new = image_diff_ratio(new_clip, base3.crop((600, 300, 750, 400)))
        assert 0.01 <= ratio_new <= 0.20, f"expected blue pen annotations, change ratio={ratio_new:.4%}"
        stroke_px = new_clip.getpixel((70, 45))
        assert pixel_near(stroke_px, "#3B82F6", 75), f"expected blue thick pen stroke, got {stroke_px}"
        wait_for(lambda: user32.GetForegroundWindow() == prev_fg, timeout=2.0, desc="foreground after new hotkey edit")
        new_clip.save(ART / "16_clipboard_new_hotkey_blue_pen.png")
        print(f"[7] new hotkey Ctrl+Alt+B + toolbar clicks (pen/blue/thick/done) works: 150x100 changed={ratio_new:.4%}", flush=True)
        wait_gone(lambda: find_toast(app.pid), timeout=4.0, desc="new hotkey toast")

        seq_old = user32.GetClipboardSequenceNumber()
        send_combo(VK_CONTROL, VK_MENU, ord("A"))
        time.sleep(0.7)
        assert find_overlay(app.pid) is None, "old hotkey Ctrl+Alt+A still triggers overlay"
        assert user32.GetClipboardSequenceNumber() == seq_old, "old hotkey still captured"
        print("[8] old hotkey Ctrl+Alt+A inactive after change", flush=True)

        # ---------------------------------------------------------- 编辑器 Ctrl+S 保存到文件（剪贴板不变）
        seq_save = user32.GetClipboardSequenceNumber()
        prev_fg = user32.GetForegroundWindow()
        send_combo(VK_CONTROL, VK_MENU, ord("B"))
        overlay = wait_for(lambda: find_overlay(app.pid), timeout=3.0, desc="overlay for save test")
        wait_for(lambda: user32.GetForegroundWindow() == overlay["hwnd"], timeout=2.0, desc="save test overlay foreground")
        time.sleep(0.4)
        drag(500, 300, 700, 420)            # 选区 200x120
        time.sleep(0.55)
        assert find_overlay(app.pid) is not None
        drag(540, 330, 640, 380)            # 默认矩形 rel (40,30)-(140,80)
        tap(ord("4"), settle=0.15)
        drag(560, 400, 660, 405)            # 画笔 rel (60,100)-(160,105)
        time.sleep(0.25)
        save_path = data_dir / "editor_saved.png"
        send_combo(VK_CONTROL, ord("S"), settle=0.5)
        wait_for(lambda: find_save_dialog(app.pid), timeout=4.0, desc="native save dialog")
        time.sleep(0.5)
        send_combo(VK_CONTROL, ord("A"), settle=0.15)   # 全选文件名输入框默认内容
        type_unicode(str(save_path))
        time.sleep(0.25)
        tap(VK_RETURN, settle=0.4)
        wait_gone(lambda: find_save_dialog(app.pid), timeout=4.0, desc="native save dialog")
        wait_for(save_path.exists, timeout=2.0, desc="saved PNG file")
        time.sleep(0.35)
        with Image.open(save_path) as saved_im:
            assert saved_im.format == "PNG", saved_im.format
            saved_rgb = saved_im.convert("RGB")
        assert saved_rgb.size == (200, 120), saved_rgb.size
        assert pixel_near(saved_rgb.getpixel((40, 55)), "#EF4444", 70), saved_rgb.getpixel((40, 55))
        assert not pixel_near(saved_rgb.getpixel((100, 55)), "#EF4444", 60), "rect interior should stay clean"
        saved_rgb.save(ART / "17_editor_saved_file.png")
        ImageGrab.grab().save(ART / "18_editor_save_status.png")
        assert find_overlay(app.pid) is not None, "editor should remain open after saving a file"
        assert user32.GetClipboardSequenceNumber() == seq_save, "saving a file must not modify clipboard"
        assert user32.GetForegroundWindow() == overlay["hwnd"], "focus should return to editor after save dialog"
        tap(VK_ESCAPE, settle=0.35)
        wait_overlay_gone(app.pid)
        time.sleep(0.2)
        assert user32.GetClipboardSequenceNumber() == seq_save, "Esc after file save should not copy"
        assert user32.GetForegroundWindow() == prev_fg, "editor Esc after file save did not restore foreground"
        app.assert_no_error_log()
        print("[8b] editor Ctrl+S saves annotated PNG via native dialog; Esc cancels without clipboard", flush=True)

        # ---------------------------------------------------------- 二次启动打开设置 + Esc 取消并恢复热键
        second = subprocess.run(base_cmd, cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=15,
                                creationflags=0x08000000)
        assert second.returncode == 0, f"second instance failed rc={second.returncode} err={second.stderr}"
        settings = wait_for(lambda: find_settings(app.pid), timeout=4.0, desc="settings from second instance")
        wait_for(lambda: user32.GetForegroundWindow() == settings["hwnd"], timeout=2.5, desc="settings foreground from second instance")
        time.sleep(0.45)
        save_crop(ART / "13_settings_reopened.png", settings["rect"])
        tap(VK_ESCAPE, settle=0.2)    # 取消录制
        tap(VK_ESCAPE, settle=0.4)    # 关闭设置（不保存）
        wait_gone(lambda: find_settings(app.pid), timeout=3.0, desc="settings closed by Esc")
        time.sleep(0.35)
        assert json.loads(cfg_path.read_text(encoding="utf-8")) == cfg, "cancel unexpectedly changed config"
        seq_restore = user32.GetClipboardSequenceNumber()
        send_combo(VK_CONTROL, VK_MENU, ord("B"))
        overlay = wait_for(lambda: find_overlay(app.pid), timeout=3.0, desc="overlay after settings cancel")
        time.sleep(0.35)
        tap(VK_ESCAPE, settle=0.3)
        wait_overlay_gone(app.pid)
        assert user32.GetClipboardSequenceNumber() == seq_restore, "Esc after settings cancel changed clipboard"
        print("[9] second instance opens settings; Esc Esc cancels and restores hotkeys", flush=True)

        # ---------------------------------------------------------- 托盘菜单项：选择“区域截屏”
        user32.SetCursorPos(1200, 500)
        time.sleep(0.1)
        seq_menu = user32.GetClipboardSequenceNumber()
        user32.PostMessageW(app.hwnd, 0x8001, 1, 0x0205)
        wait_for(lambda: any(w["class"] == "#32768" for w in windows_of(app.pid)), timeout=2.0, desc="tray menu for command")
        time.sleep(0.2)
        tap(VK_DOWN, settle=0.15)
        tap(VK_RETURN, settle=0.35)
        overlay = wait_for(lambda: find_overlay(app.pid), timeout=3.0, desc="overlay from tray menu command")
        time.sleep(0.4)
        tap(VK_ESCAPE, settle=0.3)
        wait_overlay_gone(app.pid)
        assert user32.GetClipboardSequenceNumber() == seq_menu
        assert app.alive(), "tray menu command crashed app"
        app.assert_no_error_log()
        print("[10] tray menu item starts region capture; Esc cancels", flush=True)

        # ---------------------------------------------------------- 重复快捷键错误提示 + 取消恢复
        user32.PostMessageW(app.hwnd, 0x8001, 1, 0x0202)  # 托盘左键打开设置
        settings = wait_for(lambda: find_settings(app.pid), timeout=3.0, desc="settings for conflict test")
        wait_for(lambda: user32.GetForegroundWindow() == settings["hwnd"], timeout=2.0, desc="conflict settings foreground")
        time.sleep(0.45)
        send_combo(VK_CONTROL, VK_MENU, ord("F"))   # 区域截屏草稿改为 Ctrl+Alt+F
        time.sleep(0.15)
        tap(VK_TAB, settle=0.15)                    # -> 全屏截屏输入框
        send_combo(VK_CONTROL, VK_MENU, ord("F"))   # 全屏截屏草稿也设为 Ctrl+Alt+F
        time.sleep(0.15)
        for _ in range(4):                          # -> 提示 / 自启 / 取消 / 保存
            tap(VK_TAB, settle=0.1)
        tap(VK_SPACE, settle=0.45)                  # 尝试保存：应被重复快捷键校验拦截
        still_open = find_settings(app.pid)
        assert still_open is not None, "duplicate hotkeys should block save and keep settings open"
        save_crop(ART / "15_settings_conflict_error.png", still_open["rect"])
        assert json.loads(cfg_path.read_text(encoding="utf-8")) == cfg, "failed save must not change config"
        assert app.alive()
        tap(VK_ESCAPE, settle=0.45)                 # 关闭设置并恢复已保存热键
        wait_gone(lambda: find_settings(app.pid), timeout=3.0, desc="settings after conflict cancel")
        time.sleep(0.35)
        assert json.loads(cfg_path.read_text(encoding="utf-8")) == cfg
        seq_conflict = user32.GetClipboardSequenceNumber()
        send_combo(VK_CONTROL, VK_MENU, ord("B"))
        overlay = wait_for(lambda: find_overlay(app.pid), timeout=3.0, desc="hotkey after conflict cancel")
        time.sleep(0.35)
        tap(VK_ESCAPE, settle=0.3)
        wait_overlay_gone(app.pid)
        assert user32.GetClipboardSequenceNumber() == seq_conflict
        app.assert_no_error_log()
        print("[11] duplicate hotkeys rejected with error message; cancel keeps saved config and hotkeys", flush=True)

        # ---------------------------------------------------------- 通过托盘菜单“退出”清理退出
        user32.SetCursorPos(1200, 500)
        time.sleep(0.1)
        user32.PostMessageW(app.hwnd, 0x8001, 1, 0x0205)
        wait_for(lambda: any(w["class"] == "#32768" for w in windows_of(app.pid)), timeout=2.0, desc="tray menu for exit")
        time.sleep(0.2)
        tap(VK_UP, settle=0.15)                       # 选中最后一项“退出”
        tap(VK_RETURN, settle=0.2)
        try:
            app.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            raise AssertionError("tray menu Exit did not terminate app")
        assert app.proc.returncode == 0, f"tray exit code {app.proc.returncode}: {app.read_err()}"
        app.out.close(); app.err.close()
        app = None
        print("[12] tray menu Exit shuts down cleanly rc=0", flush=True)

        # ---------------------------------------------------------- 重启加载已保存配置
        app2 = AppProcess(env, base_cmd, "two")
        app = app2
        time.sleep(4.3)
        base4 = ImageGrab.grab()
        seq_re = user32.GetClipboardSequenceNumber()
        send_combo(VK_CONTROL, VK_MENU, ord("B"))
        overlay = wait_for(lambda: find_overlay(app2.pid), timeout=3.5, desc="overlay after restart")
        wait_for(lambda: user32.GetForegroundWindow() == overlay["hwnd"], timeout=2.0, desc="restart overlay foreground")
        time.sleep(0.4)
        drag(200, 200, 290, 260)
        time.sleep(0.55)
        assert find_overlay(app2.pid) is not None, "restart selection should enter editor"
        tap(VK_RETURN, settle=0.35)
        re_clip = wait_clipboard_change(seq_re, timeout=3.0)
        wait_overlay_gone(app2.pid)
        assert re_clip.size == (90, 60), re_clip.size
        ratio_re = image_diff_ratio(re_clip, base4.crop((200, 200, 290, 260)))
        assert ratio_re <= 0.01, ratio_re
        re_clip.save(ART / "19_clipboard_after_restart.png")
        print(f"[13] relaunch loads saved Ctrl+Alt+B: 90x60 diff={ratio_re:.4%}", flush=True)
        assert find_overlay(app2.pid) is None
        app2.assert_no_error_log()
        app2.close()
        assert app2.proc.returncode == 0, f"second app exit code {app2.proc.returncode}: {app2.read_err()}"
        app = None
        print("ALL E2E CHECKS PASSED", flush=True)
    except Exception:
        if app is not None:
            try:
                app.out.flush(); app.err.flush()
            except Exception:
                pass
            print("--- app stderr/error ---\n" + app.read_err(), flush=True)
            try:
                wins = visible_windows(app.pid)
            except Exception:
                wins = []
            print("--- visible windows ---", wins, flush=True)
            if app.alive():
                ImageGrab.grab().save(ART / "99_failure_desktop.png")
                try:
                    rect = screen_rect()
                    ImageGrab.grab(bbox=rect).save(ART / "99_failure_screen.png")
                except Exception:
                    pass
        raise
    finally:
        if app is not None:
            app.close()
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, run_key_path)
        except OSError:
            pass
        if initial_empty:
            clear_clipboard()
        if sys.exc_info()[0] is None:
            shutil.rmtree(data_dir, ignore_errors=True)
        else:
            print("kept data dir for debugging:", data_dir, flush=True)


if __name__ == "__main__":
    main()

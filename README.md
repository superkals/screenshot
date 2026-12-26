# 轻截屏

一款用于 Windows 的后台截屏工具：运行后常驻系统托盘，通过自定义的全局快捷键完成区域截屏或全屏截屏，支持在截屏画面上进行简单标注编辑，完成后自动把图片复制到剪贴板，可直接在聊天窗口、文档、画图等程序中 `Ctrl+V` 粘贴。

## 功能特性

- **后台常驻**：运行后只在系统托盘显示图标，不显示控制台窗口。
- **自定义快捷键**：可分别设置区域截屏和全屏截屏快捷键；全屏截屏快捷键可以留空停用。
- **区域截屏**：拖动鼠标框选区域，松开左键后进入编辑模式。
- **全屏截屏**：截取鼠标所在的当前显示器，并直接进入编辑模式。
- **标注编辑**：提供矩形、椭圆、箭头、画笔四种工具，6 种颜色、3 档线宽，支持撤销、保存到文件、直接完成。
- **双击完成**：编辑模式下在截图区域内双击鼠标，等同于点击“完成”。
- **自动复制**：点击“完成”或按 `Enter` 后，合成后的截屏图片自动写入剪贴板（同时提供 PNG 与 CF_DIB 格式），无需手动保存。
- **焦点恢复**：截屏开始与完成后尽量恢复截屏前的前台窗口，不打断当前工作。
- **设置持久化**：快捷键、提示开关等配置保存在用户配置目录；开机自动启动通过当前用户注册表 `Run` 项实现。
- **多屏坐标支持**：按虚拟桌面坐标处理多显示器布局（包括负坐标）。

## 快速开始

### 直接运行打包版

```powershell
.\dist\轻截屏.exe
```

双击后程序驻留在系统托盘。如果 Windows 11 折叠了托盘图标，也可以再次双击 `轻截屏.exe`，会直接打开设置窗口。

### 使用源码运行

要求：Windows 10/11、Python 3.9 及以上。

```powershell
pip install -r requirements.txt
python main.py
```

`requirements.txt` 中 `Pillow` 为运行依赖，`pyinstaller` 仅在打包 exe 时需要。

## 使用方式

### 默认快捷键

| 截图方式 | 默认快捷键 |
| --- | --- |
| 区域截屏 | `Ctrl+Alt+A` |
| 全屏截屏（当前显示器） | `Ctrl+Alt+F` |

快捷键可在设置窗口中自定义：点击输入框后直接按下新的组合键，需要带 `Ctrl / Alt / Shift / Win` 之一；`F1`–`F24`、`PrintScreen` 可以单独使用。全屏快捷键聚焦后按 `Backspace` 或 `Delete` 可清除停用。若快捷键已被系统或其他程序占用、两个快捷键重复，界面会显示错误提示且不会破坏原配置。

### 截屏流程

1. 按区域截屏快捷键，屏幕画面冻结并压暗，拖动鼠标框选区域。
2. 松开左键后进入标注编辑模式，截图区域保持高亮，工具栏出现在选区附近（自动避让屏幕边缘，选区过窄时换行）。
3. 使用工具栏或键盘标注，点击“完成”、按 `Enter` 或在截图区域内双击鼠标即可完成并复制到剪贴板。
4. 按 `Esc` 或点击“取消”放弃本次截屏，不修改剪贴板。

选区阶段：`Esc` 或鼠标右键取消；只点击不拖动不会误截屏，会重置当前选区。

### 编辑模式操作

| 操作 | 说明 |
| --- | --- |
| `1` / `2` / `3` / `4` | 切换矩形 / 椭圆 / 箭头 / 画笔 |
| 工具栏 | 选择工具、颜色、线宽，撤销、保存、取消、完成 |
| `Ctrl+Z` | 撤销上一步标注 |
| `Ctrl+S` | 打开保存对话框，保存当前标注结果为 PNG / JPEG / BMP |
| `Enter` 或双击截图区域 | 完成编辑并复制到剪贴板 |
| `Esc` | 取消本次截屏 |

### 托盘操作

- **左键单击**：打开设置窗口。
- **右键菜单**：区域截屏、全屏截屏、设置、开机自动启动（勾选开关）、退出。

## 配置与数据目录

- 配置文件：`%APPDATA%\QingJiePing\config.json`
- 错误日志：`%APPDATA%\QingJiePing\error.log`
- 可通过环境变量 `QINGJIEPING_DATA_DIR` 指定数据目录（便于测试或便携使用）。

配置项示例：

```json
{
  "region_hotkey": "Ctrl+Alt+A",
  "fullscreen_hotkey": "Ctrl+Alt+F",
  "show_toast": true
}
```

开机自动启动写入当前用户注册表：

```text
HKCU\Software\Microsoft\Windows\CurrentVersion\Run
```

值名称为 `QingJiePing`，指向打包后的 exe 或源码运行时的 `pythonw.exe main.py`。

## 项目结构

```text
截屏/
├─ main.py                    程序入口，调用 qingjieping.app.main()
├─ requirements.txt           依赖清单（Pillow；打包需要 pyinstaller）
├─ build.ps1                  PyInstaller 打包脚本，输出 dist\轻截屏.exe
├─ assets/
│  ├─ app.ico                 多尺寸应用图标（窗口/tray/exe 图标）
│  └─ app_256.png             256×256 图标
├─ qingjieping/               应用核心包
│  ├─ __init__.py             应用名称、标识、版本号
│  ├─ app.py                  主控：事件循环、热键调度、截屏调度、剪贴板、设置交互
│  ├─ tray.py                 系统托盘图标、隐藏消息窗口、全局热键注册、原生右键菜单
│  ├─ hotkey.py               快捷键解析、规范化、校验与 Tk 键名映射
│  ├─ config.py               配置加载、规范化与原子保存
│  ├─ winapi.py               Win32 能力封装：DPI、显示器、剪贴板、前台窗口、单实例、开机自启
│  ├─ overlay.py              全屏选区遮罩与标注编辑交互（选择、绘制、撤销、保存、完成/取消）
│  ├─ editor.py               标注数据模型、工具栏绘制/命中测试、抗锯齿栅格化与双击判定
│  ├─ toast.py                右下角无焦点提示浮层（复制成功、错误提示等）
│  ├─ settings_ui.py          设置窗口：快捷键录制、提示开关、开机自启、保存应用
│  └─ resources.py            资源路径与用户数据目录定位
├─ tests/
│  ├─ test_core.py            快捷键解析、配置、剪贴板位图转换、开机自启等单元测试
│  ├─ test_editor.py          标注渲染、工具栏布局与交互、双击判定单元测试
│  └─ e2e_desktop.py          真实桌面端到端验证（模拟全局热键与鼠标操作）
└─ tools/
   └─ make_icon.py            生成 assets 下的 ico/png 图标
```

## 程序结构与运行流程

```text
main.py
  └─ app.Application
       ├─ enable_dpi_awareness()  → 单实例互斥 → 系统托盘 + RegisterHotKey
       ├─ 托盘/热键消息 → 事件队列 → 主线程 Tk 事件循环
       ├─ 区域截屏：ImageGrab 截取虚拟桌面 → RegionOverlay 选区 → 标注编辑
       ├─ 全屏截屏：取当前鼠标所在显示器 → RegionOverlay 直接进入编辑
       ├─ 完成：editor.render_annotations 合成标注 → winapi.set_clipboard_image
       └─ 设置：SettingsDialog 录制快捷键 → save_config → 重新注册热键
```

核心模块分工：

- `app.py` 是调度中心：在后台线程运行托盘 Win32 消息循环，把热键、托盘菜单、二次启动等事件通过队列交给 Tk 主线程处理；负责截屏、剪贴板写入、焦点恢复与提示浮层。
- `tray.py` 使用 Win32 `Shell_NotifyIconW` 创建托盘图标，通过隐藏窗口接收托盘与热键消息，并用原生 `TrackPopupMenu` 显示右键菜单。
- `overlay.py` 是一个覆盖整个虚拟桌面的无边框顶层窗口，内部包含选区遮罩和编辑模式两套状态机：选区阶段显示十字辅助线与尺寸标签，编辑阶段显示工具栏并实时预览标注。
- `editor.py` 与界面无关的部分（渲染、数据校验、双击判定、工具栏布局/命中测试）尽量保持纯函数，方便单元测试；最终成图使用 2 倍超采样 + LANCZOS 缩放得到平滑描边。
- `winapi.py` 统一封装 ctypes 调用，剪贴板同时写入 PNG 与 `CF_DIB` 以兼容不同粘贴目标；多屏和负坐标均基于虚拟桌面坐标处理。
- `toast.py` 使用无焦点顶层窗口显示短时提示，不抢占当前前台窗口。

## 打包

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

产物为 `dist\轻截屏.exe`（单文件、无控制台）。脚本使用 `--windowed --onefile`，并排除 `numpy / pandas / matplotlib / scipy / tensorflow` 等无关依赖以减小体积。

## 测试

```powershell
# 单元测试（快捷键、配置、剪贴板、标注渲染、工具栏、双击判定等）
python -m unittest discover -s tests -v

# 真实桌面端到端验证（会模拟键鼠并临时改写剪贴板，需要可交互桌面）
python tests/e2e_desktop.py python   # 验证源码运行
python tests/e2e_desktop.py exe      # 验证 dist\轻截屏.exe
```

端到端脚本覆盖：托盘菜单、区域框选、取消、全屏截屏、标注绘制与撤销、双击完成、剪贴板内容与像素校验、焦点恢复、快捷键自定义与冲突拦截、设置持久化、重启后配置生效等。截图产物输出到 `_e2e_artifacts/`（已在 `.gitignore` 中忽略）。

## 说明

- 当前在 Windows 10、单屏 2560×1080、100% 缩放下完成完整验证；代码按虚拟桌面坐标支持多显示器，但混合 DPI 场景未在本机实机覆盖。
- 打包后的 exe 体积较大（约 17.5 MB），因此 `dist/`、`build/` 与缓存目录不纳入版本控制，可通过 `build.ps1` 本地重新生成。

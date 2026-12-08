"""纯客户端启动入口：本地 FastAPI 服务 + Edge 应用模式独立窗口（V2.11.6）。

与 V1.0 launcher.py 的区别：
- 不打开系统浏览器，改为弹出一个独立桌面窗口（无地址栏、无标签页）
- 服务在后台线程运行，主窗口关闭时自动停止服务
- 全部逻辑本地运行，数据不出本机

打包：PyInstaller DesktopClient.spec

【B-05 修复】PyInstaller --windowed 打包后双击运行没有控制台，
sys.stdin/stdout/stderr 均为 None。uvicorn 日志初始化会调用
sys.stdout.isatty()，logging 也会访问 stderr，不补齐会抛
AttributeError: 'NoneType' object has no attribute 'isatty'，
进而导致服务起不来、程序弹 "RuntimeError: lost sys.stdin" 崩溃。
因此必须在任何三方库使用标准流之前，把它们指向 os.devnull。
同时窗口模式下没有控制台，input() 永远不可用，改用系统弹窗 + 日志文件。
"""
import os
import sys
import socket
import subprocess
import threading
import time
from pathlib import Path


# ---------------------------------------------------------------------------
# 关键修复：窗口模式下标准流为 None，必须在使用前补齐
# ---------------------------------------------------------------------------
def _ensure_std_streams():
    """windowed 模式下 sys.std* 为 None，补齐为 devnull 流，避免三方库崩溃。"""
    if sys.stdin is None:
        sys.stdin = open(os.devnull, "r", encoding="utf-8", errors="replace")
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8", errors="replace")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8", errors="replace")


_ensure_std_streams()

# 关键：数据目录必须在 import app.main 之前设置
if getattr(sys, "frozen", False):
    exe_dir = Path(sys.executable).resolve().parent
else:
    exe_dir = Path(__file__).resolve().parent.parent

_env_dir = os.environ.get("LOCALAI_APP_DIR")
if _env_dir:
    app_dir = Path(_env_dir).resolve()
elif (exe_dir / "portable.marker").exists():
    app_dir = exe_dir
else:
    local_appdata = os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))
    app_dir = Path(local_appdata) / "LocalAIRecruit"

os.environ["LOCALAI_APP_DIR"] = str(app_dir)

# 将 backend 目录加入导入路径（源码模式）
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

HOST = "127.0.0.1"
PORT = 8000
URL = f"http://{HOST}:{PORT}"
LOG_PATH = app_dir / "desktop.log"


def log_line(msg: str):
    """同时打印（源码/终端模式可见）并追加到日志文件（窗口模式下唯一可查记录）。"""
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    try:
        print(line)
    except Exception:
        pass
    try:
        app_dir.mkdir(parents=True, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def show_error(msg: str):
    """窗口模式没有控制台，用系统原生弹窗告知用户，同时写日志。"""
    log_line("ERROR: " + msg.replace("\n", " | "))
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, msg, "本地AI招聘助手 - 启动提示", 0x10)
    except Exception:
        pass


def is_port_open(host: str, port: int) -> bool:
    """检测端口是否已被占用（服务已在运行）"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def wait_for_server(host: str, port: int, timeout: int = 40) -> bool:
    """等待服务真正就绪（用 HTTP 请求，而非仅 TCP 端口连通）

    端口开启不等于服务可用：数据库迁移、模型初始化期间端口已监听但 HTTP 不响应。
    必须等首页返回 200 才能打开窗口，否则用户会看到空白页。
    用首页（纯静态文件）判断，不用 /api/health——后者会同步探测 Ollama，
    网络慢时会阻塞数秒甚至超时，拖累窗口打开。
    """
    import requests
    url = f"http://{host}:{port}/"
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            resp = requests.get(url, timeout=2)
            if resp.status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(0.3)
    return False


def check_ollama():
    """检测本地大模型状态（仅提示，不阻塞）"""
    try:
        import requests
        resp = requests.get("http://127.0.0.1:11434/api/tags", timeout=2)
        if resp.status_code == 200:
            models = [m["name"] for m in resp.json().get("models", [])]
            if any("qwen" in m for m in models):
                return "本地大模型已就绪，AI 匹配理由可用"
            return "Ollama 已运行但未装 qwen 模型，AI 理由不可用"
    except Exception:
        pass
    return "未检测到 Ollama，AI 理由生成不可用（其他功能正常）"


def run_server(server_holder: dict):
    """在后台线程运行 uvicorn 服务"""
    import uvicorn
    from app.main import app

    # log_config=None：窗口模式没有真实终端，禁用 uvicorn 自带日志配置，
    # 避免其对 sys.stdout 的 isatty() 探测（B-05 根因），与上方 _ensure_std_streams 双保险
    config = uvicorn.Config(
        app, host=HOST, port=PORT, log_level="warning", log_config=None
    )
    server = uvicorn.Server(config)
    server_holder["server"] = server
    server.run()


def find_edge() -> str | None:
    """定位 Edge（Chromium 内核）可执行文件。"""
    import shutil
    cands = []
    for env in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if not base:
            continue
        cands.append(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
    cands.append(Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
    for c in cands:
        if c.exists():
            return str(c)
    return shutil.which("msedge")


def open_edge_app_window() -> bool:
    """用 Edge 应用模式打开独立窗口（无地址栏、无标签页）。

    为什么不用 pywebview：本机 WebView2 控件在 WinForms 宿主里排版异常
    （页面只按约 6px 宽度渲染，窗口大面积白屏），换 Edge 应用模式可稳定渲染。
    独立 --user-data-dir 保证是我们独占的进程，窗口关闭后即可感知。
    """
    edge = find_edge()
    if not edge:
        return False
    profile = app_dir / "window_profile"
    args = [
        edge,
        f"--app={URL}",
        "--window-size=1440,900",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-sync",
        "--no-service-autorun",
        "--disable-background-networking",
        "--disable-features=msImplicitSignin,msEdgeSyncPromo,msSyncPromo,msPersonalizationHub",
    ]
    try:
        log_line("使用 Edge 应用模式打开独立窗口。")
        proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        proc.wait()
        return True
    except Exception as e:
        log_line(f"Edge 应用模式启动失败：{e}")
        return False


def open_pywebview_window():
    """兜底方案：pywebview 窗口。"""
    try:
        import webview
    except ImportError:
        return False
    webview.create_window(
        title="本地AI招聘助手",
        url=URL,
        width=1280,
        height=860,
        min_size=(900, 600),
        resizable=True,
        fullscreen=False,
        background_color="#0B1220",
        confirm_close=True,
        text_select=True,
    )
    webview.start(gui="edgechromium")
    return True


def main():
    log_line("=" * 50)
    log_line("  本地AI招聘助手 LocalAI Recruit V2.11.6（桌面版）")
    log_line("=" * 50)
    log_line(f"数据目录: {app_dir / 'data'}")
    log_line(f"模型状态: {check_ollama()}")

    already_running = is_port_open(HOST, PORT)
    server_holder = {}

    if already_running:
        log_line("检测到服务已在运行，直接打开窗口。")
    else:
        log_line("正在启动本地服务...")
        t = threading.Thread(target=run_server, args=(server_holder,), daemon=True)
        t.start()
        if not wait_for_server(HOST, PORT, timeout=30):
            show_error(
                "本地服务启动失败：端口 8000 无响应。\n\n"
                "可能原因：端口被其他程序占用，或依赖缺失。\n"
                "详细日志：" + str(LOG_PATH)
            )
            return
        log_line("服务已就绪。")

    # 启动桌面窗口：优先 Edge 应用模式，失败再退回 pywebview
    log_line("正在打开桌面窗口，关闭窗口即可退出程序。")
    opened = open_edge_app_window()
    if not opened:
        opened = open_pywebview_window()
    if not opened:
        show_error("无法打开桌面窗口：未找到可用的 Edge 浏览器内核。\n"
                   "请安装 Microsoft Edge 后重试。")

    # 窗口已关闭，停止服务
    if not already_running and "server" in server_holder:
        log_line("正在停止本地服务...")
        server_holder["server"].should_exit = True
        time.sleep(0.5)
    log_line("程序已退出。")


if __name__ == "__main__":
    main()

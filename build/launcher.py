"""exe 专用启动入口。

与 backend/run.py 的区别：
1. 直接传入 app 对象（避免 PyInstaller 下字符串导入 "app.main:app" 失败）
2. 自动从 exe 所在目录派生数据目录，通过环境变量告知 config
3. 启动后自动打开系统浏览器
4. 检测 Ollama 状态并给出提示
"""
import os
import sys
import threading
import webbrowser
from pathlib import Path

# 关键：数据目录必须在 import app.main 之前设置。
# 安装版：数据写到 %LOCALAPPDATA%\LocalAIRecruit（避免 Program Files 无写权限）；
# 环境变量 LOCALAI_APP_DIR 可覆盖；便携版（ Portable 标记文件存在）写到 exe 同目录。
if getattr(sys, "frozen", False):
    exe_dir = Path(sys.executable).resolve().parent
else:
    exe_dir = Path(__file__).resolve().parent.parent

_env_dir = os.environ.get("LOCALAI_APP_DIR")
if _env_dir:
    app_dir = Path(_env_dir).resolve()
elif (exe_dir / "portable.marker").exists():
    # 便携模式：数据跟 exe 放在一起
    app_dir = exe_dir
else:
    # 安装模式：数据放用户目录
    local_appdata = os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))
    app_dir = Path(local_appdata) / "LocalAIRecruit"

os.environ["LOCALAI_APP_DIR"] = str(app_dir)

# 将 backend 目录加入导入路径（打包时 app 模块在根目录）
sys.path.insert(0, str(app_dir / "backend"))

import requests
import uvicorn


def check_ollama():
    """检测 Ollama 是否可用，给出友好提示"""
    try:
        resp = requests.get("http://127.0.0.1:11434/api/tags", timeout=3)
        if resp.status_code == 200:
            models = [m["name"] for m in resp.json().get("models", [])]
            if any("qwen" in m for m in models):
                print("[OK] 检测到本地大模型，AI 功能可用。")
                return
            print("[提示] Ollama 已运行，但未发现 qwen 模型。")
            print("       请执行: ollama pull qwen2.5:7b")
            return
    except requests.RequestException:
        pass
    print("[提示] 未检测到 Ollama 服务。")
    print("       匹配理由生成等 AI 功能需要 Ollama；")
    print("       其余功能（导入/去重/导出）不受影响。")
    print("       安装 Ollama 后重新启动本程序即可。")


def open_browser_delayed():
    """延迟打开浏览器，等服务就绪"""
    import time
    time.sleep(2.5)
    webbrowser.open("http://127.0.0.1:8000")


if __name__ == "__main__":
    print("=" * 50)
    print("  本地AI招聘助手 LocalAI Recruit V1.0")
    print("=" * 50)
    print(f"数据目录: {app_dir / 'data'}")
    print()
    check_ollama()
    print()
    print("服务地址: http://127.0.0.1:8000")
    print("按 Ctrl+C 停止服务")
    print("=" * 50)

    threading.Thread(target=open_browser_delayed, daemon=True).start()

    from app.main import app  # noqa: E402
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="info")

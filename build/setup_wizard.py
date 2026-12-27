"""LocalAI Recruit 安装向导（纯 Python 标准库，无第三方 GUI 依赖）。

方案：启动本地 HTTP 服务（127.0.0.1:8765），用浏览器展示安装向导界面，
通过 AJAX 调用后端 API 完成目录选择/文件复制/快捷方式创建。
这样不依赖 tkinter，也不依赖 Inno Setup。
"""
import os
import sys
import json
import shutil
import subprocess
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

APP_NAME = "本地AI招聘助手"
APP_VERSION = "1.0.0"
EXE_NAME = "LocalAIRecruit.exe"
PORT = 8765

INSTALL_DIR = [None]  # 用列表持有可变状态
DESKTOP_SHORTCUT = [True]


def resource_path():
    """内置资源目录（PyInstaller _MEIPASS 或源码目录）"""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "payload"
    return Path(__file__).parent / "payload"


def default_install_dir():
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    return str(Path(pf) / "LocalAIRecruit")


def create_shortcut(target_exe, shortcut_path):
    """PowerShell 创建 .lnk 快捷方式"""
    ps = f'''
$WshShell = New-Object -ComObject WScript.Shell
$sc = $WshShell.CreateShortcut("{shortcut_path}")
$sc.TargetPath = "{target_exe}"
$sc.WorkingDirectory = "{Path(target_exe).parent}"
$sc.Description = "{APP_NAME} V{APP_VERSION}"
$sc.Save()
'''
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                       check=True, capture_output=True, timeout=15)
        return True
    except Exception:
        return False


def do_install(target_str, desktop):
    """执行安装，返回 (success, message)"""
    target = Path(target_str)
    src = resource_path()
    if not src.exists():
        return False, f"找不到内置安装文件：{src}"
    try:
        target.mkdir(parents=True, exist_ok=True)
        files = [f for f in src.rglob("*") if f.is_file()]
        for item in files:
            rel = item.relative_to(src)
            dst = target / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, dst)

        exe_path = target / EXE_NAME

        # 开始菜单
        start_menu = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / APP_NAME
        start_menu.mkdir(parents=True, exist_ok=True)
        create_shortcut(exe_path, start_menu / f"{APP_NAME}.lnk")

        # 桌面
        if desktop:
            desk = Path(os.environ.get("USERPROFILE", "")) / "Desktop"
            if desk.exists():
                create_shortcut(exe_path, desk / f"{APP_NAME}.lnk")

        # 卸载批处理
        uninst = target / "uninstall.bat"
        with open(uninst, "w", encoding="utf-8") as f:
            f.write("@echo off\n")
            f.write(f'taskkill /F /IM {EXE_NAME} >nul 2>&1\n')
            f.write(f'rd /S /Q "{target}"\n')
            f.write(f'del /F /Q "{start_menu}\\{APP_NAME}.lnk" >nul 2>&1\n')
            f.write("echo 卸载完成。用户数据保留在 %LOCALAPPDATA%\\LocalAIRecruit\\data\n")
            f.write("pause\n")

        # 注册表卸载项
        try:
            import winreg
            key = winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                                   r"Software\Microsoft\Windows\CurrentVersion\Uninstall\LocalAIRecruit")
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, f"{APP_NAME} V{APP_VERSION}")
            winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, APP_VERSION)
            winreg.SetValueEx(key, "UninstallString", 0, winreg.REG_SZ, f'"{uninst}"')
            winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ, str(target))
            winreg.CloseKey(key)
        except Exception:
            pass

        INSTALL_DIR[0] = str(target)
        return True, f"安装完成！共复制 {len(files)} 个文件到 {target}"
    except PermissionError:
        return False, "权限不足：请以管理员身份运行，或选择其他安装目录。"
    except Exception as e:
        return False, f"安装失败：{e}"


PAGE = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>本地AI招聘助手 安装向导</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:"Microsoft YaHei",sans-serif;background:#f5f7fa;display:flex;justify-content:center;align-items:center;min-height:100vh}
.card{background:#fff;border-radius:12px;box-shadow:0 8px 32px rgba(0,0,0,.1);width:560px;padding:36px}
h1{font-size:22px;color:#1a1a2e;margin-bottom:6px}
.sub{color:#666;font-size:13px;margin-bottom:28px}
label{display:block;font-size:14px;font-weight:bold;margin-bottom:8px;color:#333}
.row{display:flex;gap:8px;margin-bottom:20px}
input[type=text]{flex:1;padding:11px;border:1px solid #dcdfe6;border-radius:6px;font-size:14px}
button{padding:11px 20px;border:none;border-radius:6px;cursor:pointer;font-size:14px}
.btn-browse{background:#e4e7ed;color:#333}
.btn-main{background:#409eff;color:#fff;width:100%;font-size:16px;padding:14px}
.btn-main:hover{background:#337ecc}
.note{background:#f4f4f5;border-left:3px solid #909399;padding:10px 14px;font-size:12px;color:#606266;margin:16px 0;line-height:1.7}
.chk{display:flex;align-items:center;gap:8px;font-size:14px;margin-bottom:20px}
#status{margin-top:18px;font-size:14px;line-height:1.6;display:none;padding:14px;border-radius:6px}
.ok{background:#f0f9eb;color:#67c23a}
.err{background:#fef0f0;color:#f56c6c}
.spin{color:#409eff}
</style></head><body>
<div class="card">
<h1>本地AI招聘助手 V1.0</h1>
<div class="sub">基于本地大模型 · 数据不出本机 · 安装向导</div>
<label>安装目录</label>
<div class="row"><input type="text" id="dir" value="__DEFAULT_DIR__"><button class="btn-browse" onclick="alert('可直接编辑路径文本框')">浏览</button></div>
<div class="chk"><input type="checkbox" id="desk" checked><label for="desk" style="margin:0;font-weight:normal">创建桌面快捷方式</label></div>
<div class="note">• 安装到 Program Files 需以管理员身份运行<br>• 用户数据保存在 %LOCALAPPDATA%\\LocalAIRecruit\\data，卸载时保留<br>• 运行需要本机已安装 Ollama（AI 功能）</div>
<button class="btn-main" id="go" onclick="start()">立即安装</button>
<div id="status"></div>
</div>
<script>
function start(){
  var dir=document.getElementById('dir').value.trim();
  var desk=document.getElementById('desk').checked;
  var st=document.getElementById('status');
  var btn=document.getElementById('go');
  st.style.display='block';st.className='spin';st.textContent='正在安装，请稍候...';btn.disabled=true;
  fetch('/install?dir='+encodeURIComponent(dir)+'&desktop='+desk)
    .then(r=>r.json()).then(d=>{
      btn.disabled=false;
      if(d.ok){st.className='ok';st.textContent=d.msg+'\\n\\n可以关闭本窗口。程序已添加到开始菜单。';
        fetch('/launch?dir='+encodeURIComponent(dir));}
      else{st.className='err';st.textContent=d.msg;}
    }).catch(e=>{btn.disabled=false;st.className='err';st.textContent='请求失败：'+e;});
}
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)

        if parsed.path == "/install":
            directory = params.get("dir", [default_install_dir()])[0]
            desktop = params.get("desktop", ["true"])[0] == "true"
            ok, msg = do_install(directory, desktop)
            body = json.dumps({"ok": ok, "msg": msg}, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/launch":
            directory = params.get("dir", [""])[0]
            exe = Path(directory) / EXE_NAME
            try:
                subprocess.Popen([str(exe)], shell=False)
            except Exception:
                pass
            body = b'{}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(body)
            return

        # 首页
        html = PAGE.replace("__DEFAULT_DIR__", default_install_dir()).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(html)))
        self.end_headers()
        self.wfile.write(html)


if __name__ == "__main__":
    print("=" * 50)
    print(f"  {APP_NAME} V{APP_VERSION} 安装向导")
    print("=" * 50)
    print(f"payload: {resource_path()}")
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    webbrowser.open(f"http://127.0.0.1:{PORT}")
    print(f"浏览器已打开 http://127.0.0.1:{PORT}")
    print("按 Ctrl+C 退出安装向导")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n安装向导已退出")

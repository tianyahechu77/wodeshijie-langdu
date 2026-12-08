# -*- coding: utf-8 -*-
"""我的世界聊天朗读 · 控制面板（本地网页版）

启动后会在本机开一个小服务（只监听 127.0.0.1），并用默认浏览器打开面板。
面板能：开/关朗读、切换跟随游戏启动、调音量/语速/音调、调各种时间参数、
看运行状态和日志。保存的设置在 1 秒内被朗读器热加载。
"""
import ctypes
import json
import os
import socket
import subprocess
import sys
import webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse

基目录 = Path(__file__).resolve().parent
配置文件 = 基目录 / "config.json"
示例配置 = 基目录 / "config.example.json"
主程序 = 基目录 / "朗读主程序.py"
日志文件 = 基目录 / "logs" / "mchat.log"
页面文件 = 基目录 / "控制面板.html"
监听脚本 = 基目录 / "tools" / "WMI监听.ps1"
跟随脚本 = 基目录 / "tools" / "跟随游戏.vbs"
启动目录 = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
跟随落地 = 启动目录 / "跟随游戏朗读.lnk"
跟随状态文件 = 基目录 / "tools" / "跟随启动状态.txt"
任务名 = "MC聊天朗读_随游戏"
端口 = 8765
无窗口 = 0x08000000
创建参数 = {"creationflags": 无窗口} if os.name == "nt" else {}


默认补充 = {
    "ui_enabled": True,
    "ui_auto": True,
    "ui_auto_interval_ms": 1600,
    "ui_dedup_seconds": 45,
    "ui_max_chars": 90,
    "ui_hotkey": "F9",
    "read_player_names": True,
}


def 读配置() -> dict:
    配置 = dict(默认补充)
    配置.update(读JSON(示例配置))
    配置.update(读JSON(配置文件))
    return 配置


def 读JSON(路径) -> dict:
    return json.loads(Path(路径).read_text(encoding="utf-8")) if Path(路径).exists() else {}


def 存配置(改项: dict) -> dict:
    配置 = 读配置()
    配置.update(改项)
    配置文件.write_text(json.dumps(配置, ensure_ascii=False, indent=2), encoding="utf-8")
    return 配置


def 跑(cmd) -> str:
    try:
        编码 = "gbk" if os.name == "nt" else "utf-8"
        结果 = subprocess.run(cmd, capture_output=True, text=True,
                            encoding=编码, errors="replace", **创建参数)
        return (结果.stdout or "") + (结果.stderr or "")
    except Exception as e:
        return f"执行失败：{e}"


def 进程活着(号: int) -> bool:
    if os.name != "nt":
        return False
    句柄 = ctypes.windll.kernel32.OpenProcess(0x1000, False, 号)
    if not 句柄:
        return False
    ctypes.windll.kernel32.CloseHandle(句柄)
    return True


def 朗读器进程号():
    try:
        号 = int((基目录 / "run.pid").read_text(encoding="utf-8").strip())
        return 号 if 进程活着(号) else None
    except Exception:
        return None


def 游戏在跑() -> bool:
    out = 跑(["tasklist", "/FI", "IMAGENAME eq Minecraft.Windows.exe", "/NH"])
    return "minecraft.windows" in out.lower()


def 跟随已开() -> bool:
    if 跟随落地.exists():
        return True
    try:
        return 跟随状态文件.read_text(encoding="utf-8").strip() == "on"
    except Exception:
        return False


def 跟随进程在跑() -> bool:
    out = 跑(["wmic", "process", "where", "name='wscript.exe'", "get", "commandline"])
    return "跟随游戏朗读" in out


def 读日志(行数=14) -> str:
    try:
        全部 = 日志文件.read_text(encoding="utf-8", errors="ignore").splitlines()
        return "\n".join(全部[-行数:])
    except Exception:
        return "（暂无日志，游戏和朗读器都还没跑起来）"


def 开启跟随() -> str:
    """在登录启动项里放一个快捷方式，指向轻量守护脚本（不需要管理员）。"""
    try:
        if not 跟随脚本.exists():
            return "缺少 tools\\跟随游戏.vbs"
        启动目录.mkdir(parents=True, exist_ok=True)
        ps = (
            '$w=New-Object -ComObject WScript.Shell;'
            f'$l=$w.CreateShortcut("{跟随落地}");'
            '$l.TargetPath="C:\\Windows\\System32\\wscript.exe";'
            f"$l.Arguments='\"{跟随脚本}\"';"
            f'$l.WorkingDirectory="{基目录}";'
            '$l.Save()'
        )
        跑(["powershell", "-NoProfile", "-Command", ps])
        if not 跟随进程在跑():
            subprocess.Popen(["wscript.exe", str(跟随脚本)], **创建参数)
        return "已开启：游戏一启动就自动朗读（守护脚本很轻，内存几 MB，几乎不占 CPU）"
    except Exception as e:
        return f"开启失败：{e}"


def 关闭跟随() -> str:
    try:
        out = 跑(["wmic", "process", "where", "name='wscript.exe'", "get", "ProcessId,CommandLine"])
        for line in out.splitlines():
            if "跟随游戏朗读" in line:
                pid = line.strip().split()[-1]
                if pid.isdigit():
                    跑(["taskkill", "/PID", pid, "/F"])
        if 跟随落地.exists():
            跟随落地.unlink()
        return "已关闭：游戏启动不再自动带朗读"
    except Exception as e:
        return f"关闭失败：{e}"


def 启动朗读():
    if 朗读器进程号() is not None:
        return
    if not 主程序.exists():
        return
    脚本 = Path(sys.executable)
    pyw = 脚本.with_name("pythonw.exe")
    if not pyw.exists():
        pyw = 脚本
    subprocess.Popen([str(pyw), str(主程序)], cwd=str(基目录), **创建参数)


def 停止朗读():
    号 = 朗读器进程号()
    if not 号:
        return
    # 安全闸：PID 会被系统回收复用，万一 run.pid 里的号已经变成了别的程序
    # （比如游戏），绝不能照着号就砍。先核对命令行确实是朗读器。
    信息 = 跑(["wmic", "process", "where", f"ProcessId={号}", "get", "CommandLine"])
    if "run_reader" not in 信息 and "朗读主程序" not in 信息:
        return
    跑(["taskkill", "/PID", str(号), "/F"])


def 试听(文本: str):
    if not 主程序.exists():
        return
    脚本 = Path(sys.executable).with_name("pythonw.exe")
    if not 脚本.exists():
        脚本 = Path(sys.executable)
    subprocess.Popen([str(脚本), str(主程序), "--say", 文本], cwd=str(基目录), **创建参数)


class 处理器(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _发(self, 内容, 类型="application/json; charset=utf-8", 码=200):
        self.send_response(码)
        self.send_header("Content-Type", 类型)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(内容)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path in ("/", "/index.html"):
            try:
                self._发(页面文件.read_bytes(), "text/html; charset=utf-8")
            except Exception:
                self._发("找不到 控制面板.html".encode(), "text/plain; charset=utf-8", 404)
            return
        if u.path == "/api/state":
            配置 = 读配置()
            配置["_状态"] = {
                "朗读器": 朗读器进程号() is not None,
                "游戏": 游戏在跑(),
                "跟随启动": 跟随已开(),
                "任务存在": 任务名 in 跑(["schtasks", "/query", "/tn", 任务名, "/fo", "LIST"]),
                "目录": str(基目录),
            }
            配置["_日志"] = 读日志()
            self._发(json.dumps(配置, ensure_ascii=False).encode())
            return
        self._发(b"{}", "application/json", 404)

    def do_POST(self):
        u = urlparse(self.path)
        长度 = int(self.headers.get("Content-Length") or 0)
        数据 = json.loads(self.rfile.read(长度) or b"{}")
        结果 = {"ok": True, "提示": ""}
        try:
            if u.path == "/api/config":
                结果["配置"] = 存配置(数据)
            elif u.path == "/api/action":
                动作 = 数据.get("act")
                if 动作 == "start":
                    启动朗读()
                    结果["提示"] = "已启动朗读器"
                elif 动作 == "stop":
                    停止朗读()
                    结果["提示"] = "已停止朗读器"
                elif 动作 == "say":
                    试听(数据.get("text") or "我是晓晓，现在开始朗读啦。")
                    结果["提示"] = "正在试听"
                elif 动作 == "follow_on":
                    结果["提示"] = 开启跟随()
                elif 动作 == "follow_off":
                    结果["提示"] = 关闭跟随()
                else:
                    结果["ok"] = False
                    结果["提示"] = "未知动作"
            else:
                结果["ok"] = False
                结果["提示"] = "未知接口"
        except Exception as e:
            结果 = {"ok": False, "提示": f"出错：{e}"}
        self._发(json.dumps(结果, ensure_ascii=False).encode())


def 主():
    口 = 端口
    while 口 < 端口 + 20:
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", 口))
            break
        except OSError:
            口 += 1
        finally:
            s.close()
    srv = ThreadingHTTPServer(("127.0.0.1", 口), 处理器)
    webbrowser.open(f"http://127.0.0.1:{口}/")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    主()

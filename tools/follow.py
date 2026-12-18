# -*- coding: utf-8 -*-
"""随游戏启动（不开机自启）。

原理：在「启动」目录放一个快捷方式（跟随游戏朗读.lnk），指向
tools\\跟随游戏.vbs。开机后这个轻量守护脚本只做一件事：每 6 秒看
一眼 Minecraft.Windows.exe 在不在跑，在跑而朗读器不在，才拉起朗读器。
不需要管理员权限，也不改注册表、不建计划任务。

控制面板里的「跟随游戏启动」开关和 启用跟随启动.bat / 关闭跟随启动.bat 都调用这里。
"""
import os
import subprocess
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
BASE = TOOLS.parent
跟随脚本 = TOOLS / "跟随游戏.vbs"
启动目录 = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
跟随落地 = 启动目录 / "跟随游戏朗读.lnk"
无窗口 = 0x08000000
创建参数 = {"creationflags": 无窗口} if os.name == "nt" else {}


def _跑(cmd, 编码: str = None) -> str:
    try:
        if not 编码:
            编码 = "gbk" if os.name == "nt" else "utf-8"
        结果 = subprocess.run(cmd, capture_output=True, text=True,
                              encoding=编码, errors="replace", timeout=20)
        return (结果.stdout or "") + (结果.stderr or "")
    except Exception:
        return ""


def 进程列表(名字: str = "wscript.exe") -> list:
    """返回 [(pid, 命令行), ...]。用 PowerShell CIM 查询，兼容没有 wmic 的 Win11。"""
    ps = (
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
        "Get-CimInstance Win32_Process -Filter \"Name='%s'\" | "
        "ForEach-Object { \"$($_.ProcessId)`t$($_.CommandLine)\" }" % 名字
    )
    输出 = _跑(["powershell", "-NoProfile", "-Command", ps], 编码="utf-8")
    结果 = []
    for 行 in 输出.splitlines():
        if "\t" in 行:
            号, 命令 = 行.split("\t", 1)
            if 号.strip().isdigit():
                结果.append((int(号.strip()), 命令))
    return 结果


def 跟随进程在跑() -> bool:
    for _号, 命令 in 进程列表("wscript.exe"):
        if "跟随游戏" in 命令:
            return True
    return False


def 跟随已开() -> bool:
    return 跟随落地.exists()


def 开启() -> str:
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
            f'$l.WorkingDirectory="{BASE}";'
            '$l.Save()'
        )
        _跑(["powershell", "-NoProfile", "-Command", ps])
        if not 跟随已开():
            return "开启失败：没能写入启动项快捷方式"
        if not 跟随进程在跑():
            subprocess.Popen(["wscript.exe", str(跟随脚本)], cwd=str(BASE), **创建参数)
        return "已开启：游戏一启动就自动朗读（守护脚本很轻，内存几 MB，几乎不占 CPU）"
    except Exception as e:
        return f"开启失败：{e}"


def 关闭() -> str:
    try:
        for 号, 命令 in 进程列表("wscript.exe"):
            if "跟随游戏" in 命令:
                _跑(["taskkill", "/PID", str(号), "/F"])
        if 跟随落地.exists():
            跟随落地.unlink()
        return "已关闭：游戏启动不再自动带朗读"
    except Exception as e:
        return f"关闭失败：{e}"


def 状态() -> dict:
    return {"跟随启动": 跟随已开(), "守护进程": 跟随进程在跑(), "脚本": str(跟随脚本), "启动项": str(跟随落地)}
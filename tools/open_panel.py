# -*- coding: utf-8 -*-
"""打开控制面板：已经有面板在跑就直接打开浏览器，没有才启动一个新的。

以前的做法是每次点“打开控制面板.bat”都新起一个面板进程，
旧面板没死就会一路换端口（8765→8766→…），次数多了端口耗尽就再也打不开。
"""
import http.client
import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

基目录 = Path(__file__).resolve().parent.parent
起始口 = 8765
端口上限 = 8785
无窗口 = 0x08000000


def 活着(口: int) -> bool:
    try:
        c = http.client.HTTPConnection("127.0.0.1", 口, timeout=1.2)
        c.request("GET", "/")
        r = c.getresponse()
        r.read()
        c.close()
        return r.status == 200
    except Exception:
        return False


def 找面板():
    for 口 in range(起始口, 端口上限 + 1):
        if 活着(口):
            return 口
    return None


def 开浏览器(url: str):
    try:
        if webbrowser.open(url):
            return
    except Exception:
        pass
    try:
        os.startfile(url)   # noqa: S606
    except Exception:
        pass


口 = 找面板()
if 口:
    开浏览器(f"http://127.0.0.1:{口}/")
    sys.exit(0)

脚本 = 基目录 / ".venv" / "Scripts" / "pythonw.exe"
if not 脚本.exists():
    脚本 = 基目录 / ".venv" / "Scripts" / "python.exe"
if not 脚本.exists():
    sys.exit(2)

subprocess.Popen([str(脚本), str(基目录 / "控制面板.py")],
                 cwd=str(基目录), creationflags=无窗口)

for _ in range(60):
    time.sleep(0.25)
    口 = 找面板()
    if 口:
        开浏览器(f"http://127.0.0.1:{口}/")
        sys.exit(0)

sys.exit(1)

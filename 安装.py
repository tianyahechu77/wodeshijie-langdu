# -*- coding: utf-8 -*-
"""
开机自启安装 / 卸载
    python 安装.py install     安装（开机自启，游戏一开就自动开始朗读）
    python 安装.py uninstall   卸载
    python 安装.py check       查看状态
"""
import base64
import json
import os
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
LNK_NAME = "MC聊天朗读.lnk"


def find_pythonw() -> str | None:
    cand = BASE / "runtime_path.txt"
    if cand.exists():
        p = cand.read_text(encoding="utf-8").strip()
        if p and Path(p).exists():
            return p
    # 1) 当前解释器同目录的 pythonw
    exe = Path(sys.executable)
    pw = exe.with_name("pythonw.exe")
    if pw.exists():
        return str(pw)
    # 2) 沙箱/便携运行时自带的 pythonw（例如豆包桌面端；没有就自动跳过，可删）
    import glob
    for d in glob.glob(os.path.expandvars(r"%LOCALAPPDATA%\Doubao\User Data\sandbox_runtime\bases\*\python\pythonw.exe")):
        if Path(d).exists():
            return d
    # 3) PATH 里的 pythonw
    try:
        out = subprocess.run(["where", "pythonw"], capture_output=True, text=True).stdout.strip().splitlines()
        if out:
            return out[0]
    except Exception:
        pass
    return None


def startup_dir() -> Path:
    return Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup"


def ps(script: str):
    b64 = base64.b64encode(script.encode("utf-16-le")).decode()
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", b64],
                          capture_output=True, text=True)


def install():
    pyw = find_pythonw()
    if not pyw:
        print("没找到 pythonw.exe，无法安装。请先确认 Python 可用。")
        return 1
    (BASE / "runtime_path.txt").write_text(pyw, encoding="utf-8")
    lnk = startup_dir() / LNK_NAME
    script = (
        "$ErrorActionPreference='Stop';"
        "$ws=New-Object -ComObject WScript.Shell;"
        f"$s=$ws.CreateShortcut('{lnk}');"
        f"$s.TargetPath='{pyw}';"
        f"$s.Arguments='\"{BASE / 'mchat.py'}\"';"
        f"$s.WorkingDirectory='{BASE}';"
        "$s.WindowStyle=7;"
        "$s.Description='网易我的世界 聊天朗读';"
        "$s.Save();"
        "Write-Output 'ok'"
    )
    r = ps(script)
    if "ok" not in (r.stdout or ""):
        print("创建快捷方式失败：", r.stdout, r.stderr)
        return 1
    print("已安装开机自启：", lnk)
    print("运行时会：", pyw)
    # 立刻启动一份
    subprocess.Popen([pyw, str(BASE / "mchat.py")], cwd=str(BASE), close_fds=True,
                     creationflags=0x00000008 | 0x00000200)  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    print("已在后台启动，游戏一开就会自动朗读聊天。")
    return 0


def uninstall():
    lnk = startup_dir() / LNK_NAME
    pidf = BASE / "run.pid"
    if pidf.exists():
        try:
            pid = int(pidf.read_text().strip())
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
            pidf.unlink(missing_ok=True)
            print("已停止当前运行实例")
        except Exception:
            pass
    if lnk.exists():
        lnk.unlink()
        print("已移除开机自启：", lnk)
    else:
        print("没有找到开机自启项")
    return 0


def check():
    lnk = startup_dir() / LNK_NAME
    pidf = BASE / "run.pid"
    print("开机自启项：", "已安装 -> " + str(lnk) if lnk.exists() else "未安装")
    if pidf.exists():
        pid = pidf.read_text().strip()
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True)
        alive = "python" in (r.stdout or "").lower()
        print("运行实例：", f"pid={pid} {'运行中' if alive else '（进程已不在，残留 pid 文件）'}")
    else:
        print("运行实例：未运行")
    print("运行时 pythonw：", find_pythonw() or "未找到")
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    sys.exit({"install": install, "uninstall": uninstall, "check": check}.get(cmd, check)())

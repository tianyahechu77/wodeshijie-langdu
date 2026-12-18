# -*- coding: utf-8 -*-
"""双击 .bat 后统一从这里进来（bat 本身保持纯 ASCII，避免编码问题）。

用法：
    python tools\\launcher.py install      创建 .venv 并安装依赖（= 一键安装）
    python tools\\launcher.py start        立刻启动朗读器（后台、无窗口）
    python tools\\launcher.py stop         停掉朗读器
    python tools\\launcher.py status       诊断：游戏/区域/OCR 状态
    python tools\\launcher.py say 文字     试听一句话
    python tools\\launcher.py calibrate    校准聊天区域
    python tools\\launcher.py follow_on    开启「跟随游戏启动」
    python tools\\launcher.py follow_off   关闭「跟随游戏启动」
"""
import os
import subprocess
import sys
import time
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
BASE = TOOLS.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

无窗口 = 0x08000000
创建参数 = {"creationflags": 无窗口} if os.name == "nt" else {}


def _pythonw() -> str:
    """优先用和当前解释器同目录的 pythonw（无窗口），没有就退回 python。"""
    当前 = Path(sys.executable)
    候选 = [当前.with_name("pythonw.exe"),
            BASE / ".venv" / "Scripts" / "pythonw.exe"]
    for p in 候选:
        if p.exists():
            return str(p)
    return str(当前)


def _读pid() -> int:
    try:
        return int((BASE / "run.pid").read_text(encoding="utf-8").strip())
    except Exception:
        return 0


def _朗读器在跑() -> int:
    import follow
    号 = _读pid()
    if not 号:
        return 0
    for 名 in ("pythonw.exe", "python.exe"):
        for pid, 命令 in follow.进程列表(名):
            if pid == 号 and ("run_reader" in 命令 or "朗读主程序" in 命令):
                return 号
    return 0


def 启动():
    在跑 = _朗读器在跑()
    if 在跑:
        print(f"朗读器已经在运行（进程号 {在跑}），不用重复启动。")
        return 0
    subprocess.Popen([_pythonw(), str(TOOLS / "run_reader.pyw")], cwd=str(BASE), **创建参数)
    for _ in range(20):
        time.sleep(0.3)
        if _朗读器在跑():
            print("已启动（后台运行，无窗口）。")
            print(r"日志在 logs\mchat.log；想调声音/开关请双击「打开控制面板.bat」。")
            return 0
    print("已发出启动指令，但没等到进程。请双击「诊断.bat」看看哪里出了问题。")
    return 1


def 停止():
    import follow
    for 名 in ("pythonw.exe", "python.exe"):
        for pid, 命令 in follow.进程列表(名):
            if "run_reader" in 命令 or "朗读主程序" in 命令:
                subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                               capture_output=True)
    if _读pid() and not _朗读器在跑():
        try:
            (BASE / "run.pid").unlink()
        except Exception:
            pass
        print("已停止朗读器。")
    else:
        print("没有在运行的朗读器。")


def 跟随(开: bool):
    import follow
    print(follow.开启() if 开 else follow.关闭())


def main() -> int:
    动作 = sys.argv[1] if len(sys.argv) > 1 else "status"
    if 动作 == "install":
        return subprocess.run([sys.executable, str(BASE / "安装.py")], cwd=str(BASE)).returncode
    if 动作 == "start":
        return 启动()
    if 动作 == "stop":
        停止()
        return 0
    if 动作 == "follow_on":
        跟随(True)
        return 0
    if 动作 == "follow_off":
        跟随(False)
        return 0
    if 动作 == "status":
        return subprocess.run([sys.executable, str(BASE / "朗读主程序.py"), "--status"],
                              cwd=str(BASE)).returncode
    if 动作 == "calibrate":
        return subprocess.run([sys.executable, str(BASE / "校准聊天区域.py")],
                              cwd=str(BASE)).returncode
    if 动作 == "say":
        文字 = " ".join(sys.argv[2:]).strip()
        if not 文字:
            try:
                文字 = input("请输入要试听的文字：").strip()
            except EOFError:
                文字 = ""
        if not 文字:
            print("没有输入文字。")
            return 1
        return subprocess.run([sys.executable, str(BASE / "朗读主程序.py"), "--say", 文字],
                              cwd=str(BASE)).returncode
    print("未知动作：", 动作)
    return 1


if __name__ == "__main__":
    sys.exit(main())
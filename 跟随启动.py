# -*- coding: utf-8 -*-
"""让朗读工具随《我的世界》启动：不开机自启。

用法：
    python 跟随启动.py install      # 建立“先起朗读器、再起游戏”的入口（桌面 + 开始菜单）
    python 跟随启动.py uninstall    # 还原成原来的游戏入口
    python 跟随启动.py check        # 查看当前状态

可选配置（写在 config.json 里）：
    "game_launcher": 游戏启动器 exe 绝对路径（优先用）
    "game_path":     游戏本体 exe 绝对路径（没有启动器时直接启动游戏）
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
MCHAT = BASE / "朗读主程序.py"
VBS = BASE / "跟游戏启动.vbs"
RUNTIME = BASE / "runtime_path.txt"
CFG = BASE / "config.json"
STARTUP = Path(os.environ["APPDATA"]) / r"Microsoft\Windows\Start Menu\Programs\Startup\MC聊天朗读.lnk"
SM = Path(os.environ["APPDATA"]) / r"Microsoft\Windows\Start Menu\Programs"
SM_GAME = SM / "网易发烧游戏.lnk"
SM_BACKUP = SM / "网易发烧游戏_原始.lnk"
DESKTOP_LNK = Path(os.environ["USERPROFILE"]) / r"Desktop\我的世界（带朗读）.lnk"


def load_cfg():
    try:
        return json.loads(CFG.read_text(encoding="utf-8"))
    except Exception:
        return {}


def game_launcher():
    p = load_cfg().get("game_launcher") or r"C:\FeverApps\FeverGamesLauncher.exe"
    return Path(p) if Path(p).exists() else None


def game_path():
    p = load_cfg().get("game_path") or r"C:\FeverApps\MCBedrock\Minecraft.Windows.exe"
    return Path(p) if Path(p).exists() else None


def find_pythonw():
    venv_pyw = BASE / ".venv" / "Scripts" / "pythonw.exe"
    if venv_pyw.exists():
        return str(venv_pyw)
    if RUNTIME.exists():
        p = RUNTIME.read_text(encoding="utf-8", errors="ignore").strip()
        if p and Path(p).exists():
            return p
    import glob
    base = os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Doubao\User Data\sandbox_runtime\bases")
    for p in glob.glob(os.path.join(base, "*", "python", "pythonw.exe")):
        return p
    return os.path.join(os.path.dirname(sys.executable), "pythonw.exe")


def write_vbs():
    pyw = find_pythonw()
    target = game_launcher() or game_path()
    if not target:
        raise SystemExit("没找到游戏或启动器，请在 config.json 里填 game_launcher / game_path")
    body = (
        'Q = Chr(34)\r\n'
        'Set sh = CreateObject("WScript.Shell")\r\n'
        f'sh.Run Q & "{pyw}" & Q & " " & Q & "{MCHAT}" & Q, 0, False\r\n'
        'WScript.Sleep 800\r\n'
        f'sh.Run Q & "{target}" & Q, 1, False\r\n'
        'Set sh = Nothing\r\n'
    )
    VBS.write_text(body, encoding="utf-8-sig")


def make_lnk(path, desc):
    icon = game_path() or game_launcher() or BASE
    ps = (
        '$s=(New-Object -ComObject WScript.Shell).CreateShortcut("%s");'
        '$s.TargetPath="%s";'
        '$s.Arguments=\'//B //Nologo "%s"\';'
        '$s.WorkingDirectory="%s";'
        '$s.IconLocation="%s,0";'
        '$s.Description="%s";'
        '$s.Save()'
    ) % (
        str(path),
        os.path.join(os.environ["SystemRoot"], "System32", "wscript.exe"),
        str(VBS),
        str(BASE),
        str(icon),
        desc,
    )
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                   check=True, capture_output=True)


def install():
    if STARTUP.exists():
        STARTUP.unlink()
        print("[1] 已删除开机自启项")
    else:
        print("[1] 开机自启项本来就不存在")

    write_vbs()
    print(f"[2] 已生成 {VBS.name}")

    make_lnk(DESKTOP_LNK, "我的世界（自动朗读聊天）")
    print(f"[3] 已创建桌面快捷方式：{DESKTOP_LNK.name}")

    if SM_GAME.exists():
        if not SM_BACKUP.exists():
            shutil.copy2(SM_GAME, SM_BACKUP)
        SM_GAME.unlink()
        make_lnk(SM_GAME, "网易发烧游戏（带聊天朗读）")
        print("[4] 开始菜单游戏入口已改为带朗读（原入口备份为 网易发烧游戏_原始.lnk）")
    else:
        print("[4] 未找到开始菜单里的游戏入口，跳过")

    print("\n完成：从这两个入口进游戏，朗读器会跟着起来；游戏关了 5 分钟内它自己退出，平时不驻留。")


def uninstall():
    if SM_BACKUP.exists():
        if SM_GAME.exists():
            SM_GAME.unlink()
        shutil.copy2(SM_BACKUP, SM_GAME)
        SM_BACKUP.unlink()
        print("[1] 开始菜单游戏入口已还原")
    if DESKTOP_LNK.exists():
        DESKTOP_LNK.unlink()
        print("[2] 已删除桌面快捷方式")
    if VBS.exists():
        VBS.unlink()
        print("[3] 已删除跟游戏启动脚本")
    print("\n恢复原状：朗读器不再跟随游戏，需要用时双击“启动朗读.bat”。")


def check():
    print("开机自启项     :", "存在(不想要)" if STARTUP.exists() else "无(正确)")
    print("跟游戏启动脚本 :", "存在" if VBS.exists() else "无")
    print("桌面快捷方式   :", "存在" if DESKTOP_LNK.exists() else "无")
    print("开始菜单入口   :", "已改为带朗读" if SM_BACKUP.exists() else "原样")
    print("游戏启动器     :", game_launcher() or "未找到")
    print("游戏本体       :", game_path() or "未找到")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    {"install": install, "uninstall": uninstall, "check": check}.get(cmd, check)()



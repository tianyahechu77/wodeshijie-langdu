# -*- coding: utf-8 -*-
"""一键安装：建虚拟环境 .venv → 装依赖 → 自检 → 创建桌面「朗读控制面板」快捷方式。

一般不用直接运行：双击「一键安装.bat」即可（它会自动找到系统里的 Python）。
也可以手动：python 安装.py
重复运行是安全的：已建好的 .venv 不会重建，只会补装缺的依赖。
"""
import os
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
VENV = BASE / ".venv"
VENV_PY = VENV / "Scripts" / "python.exe"
REQ = BASE / "requirements.txt"
MIRROR = "https://pypi.tuna.tsinghua.edu.cn/simple"
必需模块 = ["edge_tts", "pygame", "rapidocr_onnxruntime", "onnxruntime", "numpy", "PIL"]


def _在虚拟环境里() -> bool:
    try:
        return Path(sys.prefix).resolve() == VENV.resolve()
    except Exception:
        return False


def _跑(args) -> int:
    print(">", " ".join(str(a) for a in args))
    try:
        return subprocess.run(args, cwd=str(BASE)).returncode
    except Exception as e:
        print("执行失败：", e)
        return 1


def _版本() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"


def _建桌面快捷方式():
    """在桌面放一个「朗读控制面板.lnk」，双击就能调音量/语速。"""
    try:
        桌面 = Path(os.environ.get("USERPROFILE", "")) / "Desktop"
        if not 桌面.exists():
            return
        目标 = BASE / "打开控制面板.bat"
        快捷 = 桌面 / "朗读控制面板.lnk"
        ps = (
            '$w=New-Object -ComObject WScript.Shell;'
            f'$s=$w.CreateShortcut("{快捷}");'
            f'$s.TargetPath="{目标}";'
            f'$s.WorkingDirectory="{BASE}";'
            f'$s.IconLocation="{BASE / "打开控制面板.bat"},0";'
            '$s.Description="我的世界聊天朗读 · 控制面板";'
            '$s.Save()'
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       capture_output=True, timeout=20)
        print(f"[4] 桌面快捷方式：{快捷.name}")
    except Exception as e:
        print("[4] 桌面快捷方式没建成（不影响使用）：", e)


def main() -> int:
    print("=" * 52)
    print("  MC 聊天朗读 · 一键安装")
    print("=" * 52)
    print("Python:", sys.executable, f"({_版本()})")
    if sys.version_info < (3, 9):
        print("Python 版本太旧，请安装 3.9 以上的 64 位 Python。")
        return 1

    # 1) 虚拟环境
    if _在虚拟环境里():
        python = sys.executable
        print("[1] 已经在 .venv 里，跳过创建")
    else:
        if not VENV_PY.exists():
            print("[1] 正在创建虚拟环境 .venv ...")
            if _跑([sys.executable, "-m", "venv", str(VENV)]) != 0 or not VENV_PY.exists():
                print("创建虚拟环境失败。请确认安装 Python 时带了 pip 和 venv 组件。")
                return 1
        else:
            print("[1] .venv 已存在，跳过创建")
        python = str(VENV_PY)

    # 2) 依赖
    print("[2] 正在安装依赖（首次约几分钟，请耐心等）...")
    rc = _跑([python, "-m", "pip", "install", "-r", str(REQ)])
    if rc != 0:
        print("默认源没装上，换清华镜像再试一次 ...")
        rc = _跑([python, "-m", "pip", "install", "-r", str(REQ), "-i", MIRROR])
    if rc != 0:
        print("依赖安装失败。请检查网络后重新双击「一键安装.bat」。")
        return 1

    # 3) 自检（用 .venv 里的 python 导入一遍）
    print("[3] 自检：导入关键模块 ...")
    code = "import " + ", ".join(必需模块) + "; print('IMPORT_OK')"
    r = subprocess.run([python, "-c", code], cwd=str(BASE), capture_output=True,
                       text=True, encoding="gbk", errors="replace")
    if "IMPORT_OK" not in (r.stdout or ""):
        print("自检没通过：")
        print((r.stdout or "") + (r.stderr or ""))
        return 1
    print("    自检通过：依赖都能正常导入")

    # 4) 桌面快捷方式
    _建桌面快捷方式()

    print()
    print("安装完成！接下来：")
    print("  1) 双击「试听.bat」听一下声音（第一次要联网合成）")
    print("  2) 进游戏后双击「启动朗读.bat」，或打开「朗读控制面板」把「跟随游戏启动」打开")
    print("  3) 声音大小、语速、时间参数都在控制面板里调，改完自动生效")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
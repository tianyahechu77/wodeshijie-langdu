# -*- coding: utf-8 -*-
"""兼容入口：install / uninstall 现在等同于“随游戏启动”，不再写开机自启。
    python 安装.py install     开启随游戏启动
    python 安装.py uninstall   还原成原来的游戏入口
    python 安装.py check       查看状态
"""
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
sys.exit(subprocess.run([sys.executable, str(BASE / "跟随启动.py"), cmd]).returncode)

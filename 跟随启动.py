# -*- coding: utf-8 -*-
"""让朗读工具随《我的世界》启动（不开机自启）——命令行入口。

用法：
    python 跟随启动.py install     开启随游戏启动
    python 跟随启动.py uninstall   关闭随游戏启动
    python 跟随启动.py check       查看当前状态

实际实现都在 tools\\follow.py（控制面板的开关也是调用它）：
在「启动」目录放一个快捷方式，指向 tools\\跟随游戏.vbs 守护脚本；
游戏一启动，守护脚本就把朗读器拉起来。不需要管理员权限。
平时也可以直接双击「启用跟随启动.bat」/「关闭跟随启动.bat」。
"""
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE / "tools"))
import follow  # noqa: E402


def check():
    s = follow.状态()
    print("跟随游戏启动   :", "已开启" if s["跟随启动"] else "未开启")
    print("守护脚本在跑   :", "是" if s["守护进程"] else "否")
    print("守护脚本       :", s["脚本"])
    print("启动项快捷方式 :", s["启动项"])


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    if cmd == "install":
        print(follow.开启())
    elif cmd == "uninstall":
        print(follow.关闭())
    else:
        check()
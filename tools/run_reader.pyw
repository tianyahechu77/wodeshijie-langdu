# -*- coding: utf-8 -*-
import runpy, pathlib
base = pathlib.Path(__file__).resolve().parent.parent
runpy.run_path(str(base / "朗读主程序.py"), run_name="__main__")

# -*- coding: utf-8 -*-
"""
网易我的世界（基岩版）聊天朗读工具 —— 核心程序

设计要点：
1. 零侵入：不注入游戏、不读游戏内存、不挂钩子、不弹窗、不抢前台，只做屏幕局部截图 + OCR。
2. 跟随游戏：本进程常驻（开机自启），每 5 秒轻量检测一次游戏进程；游戏没开时几乎不耗 CPU。
3. 只朗读汉字：OCR 出的文本只保留汉字（及少量停顿标点），英文/数字/符号/指令全部丢弃。
4. 重复降频：同一条消息在窗口期内只读一次；刷屏消息超过阈值自动闭嘴；半截重复行跳过。
5. 不影响游戏：进程与 OCR 线程都降到 BELOW_NORMAL 优先级；只在游戏前台时工作；
   用「亮像素签名」做变化检测，画面没变化就不跑 OCR；OCR 触发最小间隔可配。

用法：
    python 朗读主程序.py            # 正常运行（被 pythonw 拉起时不弹控制台）
    python 朗读主程序.py --status   # 打印一次环境自检
    python 朗读主程序.py --say 你好   # 直接朗读一段文字（试听）
    python 朗读主程序.py --sim "小明：在吗"  # 模拟一条聊天消息，走完过滤+去重+朗读全流程
"""
from __future__ import annotations

import ctypes
import io
import json
import logging
import math
import os

os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')   # 限制 BLAS 线程，少抢 CPU/内存
os.environ.setdefault('OMP_NUM_THREADS', '1')
os.environ.setdefault('KMP_DUPLICATE_LIB_OK', 'TRUE')
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import hashlib
from ctypes import wintypes
from logging.handlers import RotatingFileHandler
from pathlib import Path

BASE = Path(__file__).resolve().parent
CFG_PATH = BASE / "config.json"
CACHE_DIR = BASE / "cache_voice"
LOG_DIR = BASE / "logs"
PID_FILE = BASE / "run.pid"

# --------------------------------------------------------------------------------------
# 默认配置
# --------------------------------------------------------------------------------------
DEFAULT_CONFIG = {
    "_说明": "改完保存即可生效（程序会热加载）。region 为相对游戏窗口的比例：",
    "region": {"x1": 0.0, "y1": 0.0, "x2": 0.46, "y2": 0.32},
    "left_margin_ratio": 0.10,
    "ocr_backend": "auto",          # auto / rapid / win
    "upscale": 2,
    "scan_interval_ms": 400,
    "ocr_min_interval_ms": 900,
    "signature_diff_threshold": 25,
    "bright_pixel_min": 80,
    "foreground_only": True,
    "game_exe": "Minecraft.Windows.exe",
    "voice": "zh-CN-XiaoxiaoNeural",
    "rate": "-5%",
    "volume": "-35%",
    "pitch": "+0Hz",
    "min_utter_gap_ms": 250,
    "dedup_seconds": 8,
    "seen_ttl_seconds": 16,
    "spam_window_seconds": 90,
    "spam_max_times": 2,
    "max_queue": 8,
    "max_lag_seconds": 8,           # 排队超过这么多秒还没念的就作废，保证念的是最新的
    "read_player_names": True,  # 名字里的英文/数字照样读出来
    "min_hanzi": 2,
    "max_chars": 60,
    "ignore_keywords": [
        "游玩的天数", "位置", "服务器公告", "网络延迟", "检测到", "禁止外挂", "加群", "充值", "代练", "出售外挂"
    ],
    "announce_start": True,
    "exit_after_game_gone_seconds": 180,
    "log_debug": True,
    "synth_timeout_s": 12,          # 单句语音合成最多等多少秒
    "ocr_retry_seconds": 60,        # OCR 引擎加载失败后隔多久重试（多数是内存不足）

    # ---- 屏幕文字朗读（装备、物品属性、菜单等；给不识字的小孩用）----
    "ui_enabled": True,
    "ui_region": {"x1": 0.22, "y1": 0.08, "x2": 0.96, "y2": 0.97},
    "ui_auto": True,               # 区域里出现新文字就自动念（悬浮看物品属性时很有用）
    "ui_auto_interval_ms": 1600,
    "ui_dedup_seconds": 6,
    "ui_max_chars": 90,
    "ui_hotkey": "F9",             # 按下可把整屏文字一次念出来
    # ---- 鼠标提示框（物品 / 装备 / 附魔书属性）：整块合成一句念完整 ----
    "tip_enabled": True,
    "tip_interval_ms": 900,
    "tip_w": 430,                  # 提示框截取宽（像素），要能装下多行属性
    "tip_h": 440,                  # 提示框截取高
    "tip_offset_x": -6,
    "tip_offset_y": -8,
    "tip_up": 3,                   # 放大倍数（小灰字才认得出）
    "tip_line_chars": 120,
    "tip_max_chars": 260,          # 一整块提示框最多念多少字
    "tip_dedup_seconds": 3,        # 同一块提示框多久内不重复念（调小=会重复念，孩子听得清）
    "ui_ignore_keywords": [
        "首充", "资源刷新", "性能压力", "掉落物", "实体", "游玩的天数", "位置", "延迟",
        "内存", "帧率", "在线", "公告", "商城", "地皮", "公会", "排行", "决斗", "菜单",
        "材质", "主页", "Minecraft", "战力",
        "输入响应", "图形模式切换", "能见度", "超大的", "区块"
    ]
}


def _deep_merge(base: dict, patch: dict) -> dict:
    out = dict(base)
    for k, v in (patch or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config() -> dict:
    if CFG_PATH.exists():
        try:
            cfg = json.loads(CFG_PATH.read_text(encoding="utf-8"))
        except Exception:
            cfg = {}
    else:
        cfg = {}
    merged = _deep_merge(DEFAULT_CONFIG, cfg)
    if not CFG_PATH.exists():
        try:
            CFG_PATH.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
    return merged


# --------------------------------------------------------------------------------------
# 日志
# --------------------------------------------------------------------------------------
_log = logging.getLogger("mchat")
_log.setLevel(logging.INFO)


def init_log(debug: bool):
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    if _log.handlers:
        for h in list(_log.handlers):
            _log.removeHandler(h)
    fh = RotatingFileHandler(LOG_DIR / "mchat.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    _log.addHandler(fh)
    _log.setLevel(logging.DEBUG if debug else logging.INFO)
    if sys.stderr and sys.stderr.isatty():
        sh = logging.StreamHandler()
        sh.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        _log.addHandler(sh)


# --------------------------------------------------------------------------------------
# Win32 基础：DPI、优先级、进程/窗口枚举、屏幕截取
# --------------------------------------------------------------------------------------
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# 常规 API 原型
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetDC.restype = wintypes.HDC
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetSystemMetrics.argtypes = [ctypes.c_int]

gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]

kernel32.GetCurrentProcess.restype = wintypes.HANDLE
kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.GetCurrentThread.restype = wintypes.HANDLE
kernel32.SetThreadPriority.argtypes = [wintypes.HANDLE, ctypes.c_int]
kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]

TH32CS_SNAPPROCESS = 0x00000002
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
THREAD_PRIORITY_BELOW_NORMAL = -1
SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
DIB_RGB_COLORS = 0


def set_dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def lower_priority():
    try:
        kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), BELOW_NORMAL_PRIORITY_CLASS)
    except Exception:
        pass


def lower_thread_priority():
    try:
        kernel32.SetThreadPriority(kernel32.GetCurrentThread(), THREAD_PRIORITY_BELOW_NORMAL)
    except Exception:
        pass


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260),
    ]


def find_game_pids(exe_name: str) -> list[int]:
    pids = []
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == wintypes.HANDLE(-1).value:
        return pids
    try:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = kernel32.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            if pe.szExeFile.lower() == exe_name.lower():
                pids.append(int(pe.th32ProcessID))
            ok = kernel32.Process32NextW(snap, ctypes.byref(pe))
    finally:
        kernel32.CloseHandle(snap)
    return pids


def find_windows_of_pid(pid: int) -> list[tuple[int, wintypes.RECT]]:
    """返回该进程所有可见窗口 (hwnd, rect)，按面积降序"""
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _cb(hwnd, lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        p = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value != pid:
            return True
        r = wintypes.RECT()
        if user32.GetWindowRect(hwnd, ctypes.byref(r)):
            w, h = r.right - r.left, r.bottom - r.top
            if w > 200 and h > 200:
                found.append((int(hwnd), r))
        return True

    user32.EnumWindows(_cb, 0)
    found.sort(key=lambda t: (t[1].right - t[1].left) * (t[1].bottom - t[1].top), reverse=True)
    return found


def foreground_pid() -> int:
    hwnd = user32.GetForegroundWindow()
    p = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
    return int(p.value)


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


gdi32.GetDIBits.restype = ctypes.c_int
gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                            ctypes.c_void_p, ctypes.POINTER(_BITMAPINFO), wintypes.UINT]
gdi32.BitBlt.restype = wintypes.BOOL
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP


class ScreenGrabber:
    """GDI BitBlt 截取屏幕局部区域（无边框全屏窗口也能正常抓到）"""

    def __init__(self):
        self._screen_dc = None
        self._mem_dc = None
        self._bmp = None
        self._size = (0, 0)

    def _ensure(self, w: int, h: int):
        if self._screen_dc is None:
            self._screen_dc = user32.GetDC(None)
        if self._size != (w, h):
            if self._bmp:
                gdi32.DeleteObject(self._bmp)
                self._bmp = None
            if self._mem_dc is None:
                self._mem_dc = gdi32.CreateCompatibleDC(self._screen_dc)
            self._bmp = gdi32.CreateCompatibleBitmap(self._screen_dc, w, h)
            gdi32.SelectObject(self._mem_dc, self._bmp)
            self._size = (w, h)

    def grab(self, x: int, y: int, w: int, h: int):
        from PIL import Image
        w, h = max(1, int(w)), max(1, int(h))
        self._ensure(w, h)
        if not gdi32.BitBlt(self._mem_dc, 0, 0, w, h, self._screen_dc, x, y, SRCCOPY | CAPTUREBLT):
            return None
        bi = _BITMAPINFO()
        bi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bi.bmiHeader.biWidth = w
        bi.bmiHeader.biHeight = -h
        bi.bmiHeader.biPlanes = 1
        bi.bmiHeader.biBitCount = 32
        bi.bmiHeader.biCompression = 0  # BI_RGB
        buf = (ctypes.c_ubyte * (w * h * 4))()
        if not gdi32.GetDIBits(self._mem_dc, self._bmp, 0, h, buf, ctypes.byref(bi), DIB_RGB_COLORS):
            return None
        return Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1)


# --------------------------------------------------------------------------------------
# 文本清洗：只留汉字
# --------------------------------------------------------------------------------------
_HAN = re.compile(r"[\u4e00-\u9fff]")
_PAUSE = "，。！？、；"


def clean_text(raw: str) -> str:
    """把 OCR 结果压成「只含汉字 + 停顿标点」的朗读文本"""
    if not raw:
        return ""
    s = raw.replace("\u3000", " ")
    # 去掉 OCR 在汉字之间插入的空格
    s = re.sub(r"(?<=[\u4e00-\u9fff])[ \t]+(?=[\u4e00-\u9fff])", "", s)
    s = re.sub(r"\s+", " ", s)
    s = s.replace(":", "，").replace("：", "，")
    out = []
    for ch in s:
        if "\u4e00" <= ch <= "\u9fff" or ch in _PAUSE:
            out.append(ch)
    t = "".join(out)
    t = re.sub(f"[{_PAUSE}]{{2,}}", "，", t).strip(_PAUSE)
    return t


def hanzi_count(t: str) -> int:
    return len(_HAN.findall(t))


界面按钮词 = {
    "全部", "确定", "确认", "取消", "关闭", "返回", "上一页", "下一页", "搜索",
    "背包", "物品", "整理背包", "整理箱子", "排序", "装备", "卸下", "丢弃", "使用",
    "是", "否", "更多", "设置", "退出", "继续", "开始", "分享", "详情", "购买",
    "领取", "一键放入", "一键取出", "物品栏", "箱子", "存入", "取出", "确认放入",
}


罗马数字表 = {
    "I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6,
    "VII": 7, "VIII": 8, "IX": 9, "X": 10,
}
全角罗马 = {
    "Ⅰ": "1", "Ⅱ": "2", "Ⅲ": "3", "Ⅳ": "4", "Ⅴ": "5", "Ⅵ": "6",
    "Ⅶ": "7", "Ⅷ": "8", "Ⅸ": "9", "Ⅹ": "10",
}


def 罗马数字转阿拉伯(s: str) -> str:
    """把附魔等级这类罗马数字换成阿拉伯数字：锋利 IV -> 锋利 4。"""
    for k, v in 全角罗马.items():
        s = s.replace(k, v)

    def 换(m):
        v = 罗马数字表.get(m.group(1), m.group(1))
        return " " + str(v)

    return re.sub(r"(?<![A-Za-z])(I{1,3}|IV|VI{0,3}|IX|X)(?![A-Za-z])", 换, s)


# 提示框行末的等级：罗马数字经常被 OCR 认成 l / 1 / | / 小写 i 等
_等级尾正则 = re.compile(
    r"(?<=[\u4e00-\u9fff])[ \t]*"
    r"([0-9Il|｜丨iIvVxXⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]{1,6})[ \t.。]*$"
)


def 等级归一(tok: str):
    """把单独的等级记号（含 OCR 常见误认）转成数字字符串，认不出返回 None。"""
    tok = (tok or "").strip(" \t.。,，、:：")
    if not tok:
        return None
    for k, v in 全角罗马.items():
        tok = tok.replace(k, v)
    if tok.isdigit():
        # 纯 1 串多半是 I/II/III/IIII 被认成了 1/11/111/1111
        if set(tok) == {"1"} and 1 <= len(tok) <= 4:
            return str(len(tok))
        return tok if len(tok) <= 4 else None
    norm = tok
    for ch in ("l", "|", "｜", "丨", "i"):
        norm = norm.replace(ch, "I")
    norm = norm.replace("!", "I").replace("1", "I")
    norm = norm.replace("v", "V").replace("x", "X")
    if norm in 罗马数字表:
        return str(罗马数字表[norm])
    if norm == "IIII":
        return "4"
    return None


def clean_tip_line(raw: str, maxlen: int = 120) -> str:
    """提示框/界面行：先把行末罗马等级转成阿拉伯数字，再走普通清洗。

    先处理行末等级是为了抢在 clean_ui_text 之前把 'l' / '1' / '|' 这类
    OCR 误认形态纠正回来（普通清洗会直接把字母丢掉，只剩附魔名）。
    """
    if not raw:
        return ""
    s = raw.replace("\u3000", " ").replace("：", " ").replace(":", " ").strip()
    m = _等级尾正则.search(s)
    if m:
        lv = 等级归一(m.group(1))
        if lv is not None:
            s = s[:m.start()].rstrip() + " " + lv
    return clean_ui_text(s, maxlen)


def _列连续段(v):
    out = []
    st = None
    for i, b in enumerate(v):
        if b and st is None:
            st = i
        if not b and st is not None:
            out.append((st, i - 1))
            st = None
    if st is not None:
        out.append((st, len(v) - 1))
    return out


def _罗马字形类别(sub):
    """按 Minecraft 像素字的形状认 I / V / X 三种字形。"""
    h, w = sub.shape
    if h <= 0 or w <= 0:
        return None
    ratio = w / float(h)
    # I：上下两条横杠、中间一根竖杠（普通竖线/汉字偏旁没有上下横杠）
    if 0.22 <= ratio <= 0.65:
        top = sub[:max(1, int(round(h * 0.20))), :]
        bot = sub[int(round(h * 0.80)):, :]
        mid = sub[int(round(h * 0.35)):int(round(h * 0.65)), :]
        tc = (top.sum(axis=0) > 0).mean() if top.size else 0.0
        bc = (bot.sum(axis=0) > 0).mean() if bot.size else 0.0
        mc = (mid.sum(axis=0) > 0).mean() if mid.size else 0.0
        if tc >= 0.72 and bc >= 0.72 and mc <= 0.62:
            return "I"
    # V：上面两笔分开、下面并成一笔；X 上下都是分开的
    if 0.50 <= ratio <= 1.20:
        top = sub[:max(1, int(round(h * 0.30))), :]
        bot = sub[int(round(h * 0.70)):, :]
        rt = _列连续段((top.sum(axis=0) > 0).tolist())
        rb = _列连续段((bot.sum(axis=0) > 0).tolist())
        if len(rt) >= 2 and len(rb) == 1:
            return "V"
        if len(rt) >= 2 and len(rb) >= 2:
            return "X"
    return None


def 视觉尾罗马(img2, left, top, right, bottom, up: int = 3):
    """从行尾像素形状认罗马等级（只返回 1~10，认不出返回 None）。

    RapidOCR 的检测模型经常漏掉细细的 I / II / III，识别模型也会把 IV 认成 I、
    把 V 直接吞掉；但 Minecraft 像素字的 I/V 形状很固定，按字形兜底最稳。
    """
    try:
        import numpy as np
        import cv2
    except Exception:
        return None
    W, H = img2.size
    row_h = max(1.0, float(bottom) - float(top))
    pad = max(3, int(row_h * 0.12))
    x0 = max(0, int(left) - pad)
    x1 = min(W, int(right) + int(55 * up))
    y0 = max(0, int(top) - pad)
    y1 = min(H, int(bottom) + pad)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    gray = np.array(img2.crop((x0, y0, x1, y1)).convert("L"))
    if gray.size == 0:
        return None
    lo, hi = float(np.percentile(gray, 20)), float(np.percentile(gray, 98))
    if hi - lo < 35:
        return None
    thr = lo + max(30.0, (hi - lo) * 0.45)
    mask = (gray >= thr).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    comps = []
    for j in range(1, n):
        x, y, w, h, area = (int(stats[j, k]) for k in range(5))
        if area < max(12, row_h * row_h * 0.025):
            continue
        if h < row_h * 0.40 or h > row_h * 1.35:
            continue
        comps.append((x, y, w, h, j))
    if not comps:
        return None
    comps.sort(key=lambda c: c[0])
    seq = []
    prev_x = None
    for x, y, w, h, j in reversed(comps):
        sub = (lab[y:y + h, x:x + w] == j)
        k = _罗马字形类别(sub)
        if not k:
            break
        if prev_x is not None and prev_x - (x + w) > max(8, row_h * 0.5):
            break
        seq.insert(0, k)
        prev_x = x
        if len(seq) >= 5:
            break
    s = "".join(seq)
    return 罗马数字表.get(s)


def clean_ui_text(raw: str, maxlen: int = 90) -> str:
    """屏幕文字（物品/装备/属性）用：保留汉字、数字和 + % 这类符号。

    例：「耐久 200/200」→「耐久 200 200」；「攻击力 +7」→「攻击力 +7」。
    斜杠按停顿处理，避免 TTS 念出奇怪的读法。
    """
    if not raw:
        return ""
    s = 罗马数字转阿拉伯(raw.replace("\u3000", " ").replace("：", " ").replace(":", " "))
    s = re.sub(r"(?<=[\u4e00-\u9fff])[ \t]+(?=[\u4e00-\u9fff])", "", s)
    s = re.sub(r"\s+", " ", s)
    out = []
    for ch in s:
        if "\u4e00" <= ch <= "\u9fff" or ch.isdigit() or ch in "+%" or ch == " ":
            out.append(ch)
        elif ch in "/｜|":
            out.append(" ")
    t = re.sub(r"\s+", " ", "".join(out)).strip()
    return t[:maxlen]


def normalize_key(t: str) -> str:
    """去重用的指纹：只留汉字"""
    return "".join(_HAN.findall(t))


# ---- 玩家名字：允许英文/数字，其余部分依旧只读汉字 ----
_NAME_DECOR = re.compile(r"^[\[\(【（][^\]\)】）]{0,6}[\]\)】）]")
_CHAT_COLON = re.compile(r"^([^:：]{1,20})[:：](.*)$")
_KILL = re.compile(r"^([^\s]{1,20}?)被([^\s]{1,20}?)击败")
_JOIN = re.compile(r"^([^\s]{1,20}?)(?:加入|加人|退出|退人)了游戏")
_COMMON_SYS = (
    "加入了游戏", "退出了游戏", "加入了", "退出了", "被", "击败", "死亡",
    "离开了", "掉线", "被踢出", "上线", "下线"
)


def clean_name(s: str, maxlen: int = 20) -> str:
    """名字保留汉字/字母/数字/下划线，去掉装饰符号"""
    if not s:
        return ""
    t = "".join(ch for ch in s.strip() if ("\u4e00" <= ch <= "\u9fff") or ch.isalnum() or ch in "_-")
    return t[:maxlen]


def speak_text(raw: str, max_chars: int = 60) -> str:
    """
    把一行聊天转成朗读文本：
      · 玩家名字（含英文/数字 ID）完整保留
      · 消息正文仍然只保留汉字
    支持形式：名字：内容 / [队伍] 名字：内容 / 名字加入了游戏 / A被B击败了 …
    """
    s = _NAME_DECOR.sub("", (raw or "").strip()).strip()
    if not s:
        return ""

    # 1) 名字：内容
    m = _CHAT_COLON.match(s)
    if m:
        nm, body = clean_name(m.group(1)), clean_text(m.group(2))
        if nm and body:
            return f"{nm}，{body}"[:max_chars]
        return body or nm

    # 2) A 被 B 击败了
    m = _KILL.match(s)
    if m:
        a, b = clean_name(m.group(1)), clean_name(m.group(2))
        if a and b:
            return f"{a}被{b}击败了"[:max_chars]

    # 3) A 加入/退出了游戏
    m = _JOIN.match(s)
    if m:
        a = clean_name(m.group(1))
        verb = "加入了游戏" if s[m.end(1):m.end(1) + 1] == "加" else "退出了游戏"
        if a:
            return f"{a}{verb}"[:max_chars]

    # 4) 其它系统消息：开头若是玩家名（后面紧跟系统动词），名字整段保留
    body = clean_text(s)
    for kw in _COMMON_SYS:
        idx = s.find(kw)
        if 0 < idx <= 20:
            nm = clean_name(s[:idx])
            if nm:
                return f"{nm}{body}"[:max_chars]
    return body[:max_chars]


# --------------------------------------------------------------------------------------
# OCR 后端
# --------------------------------------------------------------------------------------
class OCR:
    def __init__(self, backend: str = "auto"):
        self.rapid = None
        self.win = None
        self.backend = None
        os.environ.setdefault("OMP_NUM_THREADS", "2")
        if backend in ("auto", "rapid"):
            try:
                from rapidocr_onnxruntime import RapidOCR  # noqa
                self.rapid = RapidOCR()
                self.backend = "rapid"
            except Exception as e:
                _log.warning("RapidOCR 不可用: %s", e)
        if self.backend is None and backend in ("auto", "win"):
            try:
                from winrt.windows.media.ocr import OcrEngine
                from winrt.windows.globalization import Language
                eng = OcrEngine.try_create_from_language(Language("zh-Hans-CN"))
                if eng is not None:
                    self.win = eng
                    self.backend = "win"
            except Exception as e:
                _log.warning("Windows OCR 不可用: %s", e)
        _log.info("OCR 后端 = %s", self.backend)

    # 统一输出：[(x1, y1, x2, y2, text), ...]
    def read(self, img) -> list[tuple[float, float, float, float, str]]:
        if self.backend == "rapid":
            return self._rapid(img)
        if self.backend == "win":
            return self._win(img)
        return []

    def read_lines(self, imgs) -> list[tuple[str, float]]:
        """对已经切好的单行图只跑识别模型（不跑检测）。

        提示框里的附魔等级字很小，检测模型经常把罗马数字漏掉或单独切出去；
        整行裁出来直接识别，就能把名字和等级一起读出来。
        """
        if not imgs:
            return []
        if self.backend == "rapid" and self.rapid is not None:
            import numpy as np
            arrs = [np.array(im.convert("RGB"))[:, :, ::-1].copy() for im in imgs]
            try:
                rec_res, _ = self.rapid.text_recognizer(arrs)
                return [(str(t), float(s)) for t, s in rec_res]
            except Exception as e:
                _log.warning("行识别失败: %s", e)
                return []
        out = []
        for im in imgs:
            boxes = self.read(im)
            txt = "".join(b[4] for b in sorted(boxes, key=lambda b: b[0]))
            out.append((txt, 1.0 if txt else 0.0))
        return out

    # ---- RapidOCR ----
    def _rapid(self, img):
        import numpy as np
        arr = np.array(img.convert("RGB"))[:, :, ::-1].copy()
        res, _ = self.rapid(arr)
        boxes = []
        for item in (res or []):
            box, text = item[0], item[1]
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            boxes.append((min(xs), min(ys), max(xs), max(ys), text))
        return boxes

    # ---- Windows 内置 OCR ----
    def _win(self, img):
        import asyncio
        from winrt.windows.graphics.imaging import BitmapDecoder
        from winrt.windows.storage.streams import InMemoryRandomAccessStream, DataWriter

        async def run():
            buf = io.BytesIO()
            img.convert("RGB").save(buf, "PNG")
            s = InMemoryRandomAccessStream()
            w = DataWriter(s)
            w.write_bytes(buf.getvalue())
            await w.store_async()
            w.detach_stream()
            s.seek(0)
            dec = await BitmapDecoder.create_async(s)
            bmp = await dec.get_software_bitmap_async()
            res = await self.win.recognize_async(bmp)
            out = []
            for ln in res.lines:
                for wd in ln.words:
                    r = wd.bounding_rect
                    out.append((r.x, r.y, r.x + r.width, r.y + r.height, wd.text))
            return out

        try:
            return asyncio.run(run())
        except Exception as e:
            _log.warning("Windows OCR 失败: %s", e)
            return []


Y_TOL = 0.75  # 同一行判定的纵向容差（相对行高）


def group_lines(boxes, left_margin: float) -> list[tuple[float, str]]:
    """把 OCR 的词/片段按行聚类，返回 [(行中心y, 文本)]，只保留左边距附近起头的行"""
    items = [b for b in boxes if b[0] <= left_margin and b[4].strip()]
    if not items:
        return []
    items.sort(key=lambda b: ((b[1] + b[3]) / 2.0, b[0]))
    groups = []  # [{cy, n, items[]}]
    for b in items:
        h = max(b[3] - b[1], 6)
        cy = (b[1] + b[3]) / 2.0
        placed = False
        for g in groups:
            if abs(cy - g["cy"] / g["n"]) <= max(h * Y_TOL, 6.0):
                g["items"].append(b)
                g["cy"] += cy
                g["n"] += 1
                placed = True
                break
        if not placed:
            groups.append({"cy": cy, "n": 1, "items": [b]})
    out = []
    for g in groups:
        g["items"].sort(key=lambda b: b[0])
        txt = "".join(i[4] for i in g["items"])
        out.append((g["cy"] / g["n"], txt))
    out.sort(key=lambda t: t[0])
    return out


# --------------------------------------------------------------------------------------
# 语音合成与播放
# --------------------------------------------------------------------------------------
class Speaker(threading.Thread):
    def __init__(self, cfg: dict):
        super().__init__(daemon=True, name="Speaker")
        self.cfg = cfg
        self.q: queue.Queue = queue.Queue()
        self.stop_flag = threading.Event()
        self.edge_down_until = 0.0
        self._mixer_ready = False      # 音频输出当前是否已打开（只在播放期间为 True）
        self._mixer_failed = False     # 设备不可用时置位，避免每次朗读都重试
        self._lock = threading.Lock()
        self.last_play_end = 0.0

    def enqueue(self, text: str, low: bool = False) -> bool:
        """low=True 表示界面文字这类"可有可无"的内容：
        队列一满就直接丢掉自己，绝不挤掉聊天消息。"""
        maxq = int(self.cfg.get("max_queue", 8))
        if low and self.q.qsize() >= maxq:
            _log.debug("队列满，丢弃界面文字: %s", text)
            return False
        while self.q.qsize() >= maxq:
            try:
                old = self.q.get_nowait()
                _log.info("队列满，丢弃较早消息: %s", old[1] if isinstance(old, tuple) else old)
            except queue.Empty:
                break
        self.q.put((time.time(), text, low))
        return True

    def say_now(self, text: str, block: bool = True):
        self.q.put((time.time(), text, False))

    # ---------------- 线程主体 ----------------
    def run(self):
        lower_thread_priority()
        # 注意：音频输出不在这里初始化。常驻打开的输出流会让声卡驱动一直申请
        # SYSTEM 电源请求，系统因此永不进入睡眠；改为播放时才开、播完即释放。
        while not self.stop_flag.is_set():
            try:
                item = self.q.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                if isinstance(item, tuple):
                    ts, text, low = item
                else:
                    ts, text, low = time.time(), item, False
                lag = float(self.cfg.get("max_lag_seconds", 8))
                if text and time.time() - ts > lag:
                    _log.debug("过期丢弃(%d秒前): %s", int(time.time() - ts), text)
                    continue
                if low:
                    # 界面文字一次可能扫出好几行：合并成一句再合成，
                    # 既少占队列，也少一次合成，播放不再越积越多
                    合并 = [text]
                    while len(合并) < 4:
                        try:
                            下一条 = self.q.get_nowait()
                        except queue.Empty:
                            break
                        if isinstance(下一条, tuple):
                            ts2, t2, low2 = 下一条
                        else:
                            ts2, t2, low2 = time.time(), 下一条, False
                        if (not low2) or (time.time() - ts2 > lag):
                            self.q.put(下一条)
                            break
                        合并.append(t2)
                    text = "，".join([x for x in 合并 if x])
                self._speak(text)
            except Exception as e:
                _log.error("朗读失败: %s", e)

    # ---------------- 音频设备：按需打开 / 播完释放 ----------------
    def _ensure_mixer(self) -> bool:
        if self._mixer_ready:
            return True
        if self._mixer_failed:
            return False
        try:
            import pygame
            pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=512)
            self._mixer_ready = True
            return True
        except Exception as e:
            _log.error("音频设备初始化失败: %s", e)
            self._mixer_failed = True
            return False

    def _release_mixer(self):
        """关闭输出流，交还音频设备（否则会一直挡住系统睡眠）"""
        if not self._mixer_ready:
            return
        try:
            import pygame
            try:
                if hasattr(pygame.mixer.music, "unload"):
                    pygame.mixer.music.unload()
            except Exception:
                pass
            pygame.mixer.quit()
        except Exception as e:
            _log.warning("释放音频设备失败: %s", e)
        finally:
            self._mixer_ready = False

    def _speak(self, text: str):
        if not text:
            return
        gap = float(self.cfg.get("min_utter_gap_ms", 250)) / 1000.0
        since = time.time() - self.last_play_end
        if since < gap:
            time.sleep(gap - since)
        audio = self._synth(text)
        if audio is None:
            return
        self._play(audio)
        self.last_play_end = time.time()

    # ---------------- 合成 ----------------
    def _params(self):
        """把 rate/volume/pitch 收拾成 edge-tts 认的格式（必须带 + 或 -，否则合成直接报错）"""
        def 规范(v, 单位, 默认):
            s = str(v if v is not None else "").strip().replace(" ", "")
            if not s:
                return 默认
            if s[0] not in "+-":
                s = "+" + s
            if not s.endswith(单位):
                s = s + 单位
            return s
        return (规范(self.cfg.get("rate"), "%", "+0%"),
                规范(self.cfg.get("volume"), "%", "+0%"),
                规范(self.cfg.get("pitch"), "Hz", "+0Hz"))

    def _cache_path(self, text: str) -> Path:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        rate, volume, pitch = self._params()
        key = f"{self.cfg['voice']}|{rate}|{volume}|{pitch}|{text}"
        h = hashlib.sha1(key.encode("utf-8")).hexdigest()[:20]
        return CACHE_DIR / f"{h}.mp3"

    def _TrimCache(self):
        try:
            files = sorted(CACHE_DIR.glob("*.mp3"), key=lambda p: p.stat().st_mtime)
            while len(files) > 400:
                p = files.pop(0)
                p.unlink(missing_ok=True)
        except Exception:
            pass

    def _synth(self, text: str):
        path = self._cache_path(text)
        if path.exists() and path.stat().st_size > 0:
            return path
        if time.time() >= self.edge_down_until:
            import asyncio
            import edge_tts

            async def go():
                rate, volume, pitch = self._params()
                c = edge_tts.Communicate(
                    text, self.cfg["voice"], rate=rate,
                    volume=volume, pitch=pitch)
                await c.save(str(path))

            async def go_限时():
                # 网络挂起时 edge-tts 能卡好几分钟，必须自己给它一个上限
                await asyncio.wait_for(
                    go(), timeout=float(self.cfg.get("synth_timeout_s", 12)))

            for 次 in range(3):
                try:
                    asyncio.run(go_限时())
                except Exception as e:
                    _log.warning("edge-tts 第 %d 次合成失败: %s", 次 + 1, e)
                    time.sleep(0.8)
                    continue
                if path.exists() and path.stat().st_size > 2000:
                    self._TrimCache()
                    return path
                _log.warning("edge-tts 第 %d 次返回空音频", 次 + 1)
                time.sleep(0.8)
            _log.warning("edge-tts 连续失败，15 秒内改用系统语音")
            self.edge_down_until = time.time() + 15
        # 兜底：Windows 系统语音（直接合成 WAV）
        return self._synth_sapi(text)

    def _synth_sapi(self, text: str):
        """离线兜底：System.Speech 合成 wav"""
        wav = CACHE_DIR / (hashlib.sha1(("sapi2|" + text).encode()).hexdigest()[:20] + ".wav")
        if wav.exists() and wav.stat().st_size > 0:
            return wav
        script = (
            "$ErrorActionPreference='Stop';"
            "Add-Type -AssemblyName System.Speech;"
            "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
            "$v=$s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -like 'zh-*' } | Select-Object -First 1;"
            "if($v){$s.SelectVoice($v.VoiceInfo.Name)};"
            "$s.Rate=-1;$s.Volume=85;"
            f"$t=[IO.File]::ReadAllText('{str(BASE / '_tts_text.txt')}',[Text.Encoding]::UTF8);"
            f"$s.SetOutputToWaveFile('{str(wav)}');$s.Speak($t);$s.Dispose()"
        )
        (BASE / "_tts_text.txt").write_text(text, encoding="utf-8")
        try:
            subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                           creationflags=0x08000000, timeout=20, check=False)
        except Exception as e:
            _log.error("SAPI 兜底失败: %s", e)
            return None
        return wav if wav.exists() and wav.stat().st_size > 0 else None

    # ---------------- 播放 ----------------
    def _play_gain(self) -> float:
        """把配置里的音量（-100%..0%）换成播放增益 0.05..1.0。
        语音本身按正常音量合成（更自然），只在播放时压低，避免发闷/破音。"""
        try:
            v = int(str(self.cfg.get("volume", "0%")).replace("%", ""))
        except Exception:
            v = 0
        return 1.0

    def _play(self, audio: Path):
        if not self._ensure_mixer():
            # 没有音频设备时，交回系统播放器
            try:
                os.startfile(str(audio))
                time.sleep(1.0)
            except Exception as e:
                _log.error("系统播放失败: %s", e)
            return
        import pygame
        with self._lock:
            try:
                # 声卡偶发卡住时 get_busy 会一直为真，不加时限整个朗读线程就死在这儿，
                # 表现就是“排着队却一句也不读”。按文件大小估个时长，超了强停。
                字节 = audio.stat().st_size if audio.exists() else 0
                估计 = max(3.0, 字节 / 4000.0)
                上限 = 估计 * 1.8 + 3.0
                起 = time.time()
                pygame.mixer.music.load(str(audio))
                pygame.mixer.music.set_volume(self._play_gain())
                pygame.mixer.music.play()
                while pygame.mixer.music.get_busy() and not self.stop_flag.is_set():
                    if time.time() - 起 > 上限:
                        _log.warning("播放超时(%d秒)，强制停止", int(上限))
                        try:
                            pygame.mixer.music.stop()
                        except Exception:
                            pass
                        break
                    time.sleep(0.05)
            finally:
                # 播完必须释放：常驻输出流会让驱动持续申请电源请求，系统因此不睡眠
                self._release_mixer()


# --------------------------------------------------------------------------------------
# 主引擎
# --------------------------------------------------------------------------------------

def 取鼠标位置():
    """拿到鼠标屏幕坐标，用来判断提示框该去哪儿找。"""
    pt = wintypes.POINT()
    if user32.GetCursorPos(ctypes.byref(pt)):
        return int(pt.x), int(pt.y)
    return None


class Engine:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.grabber = ScreenGrabber()
        self._ocr = None
        self._ocr_backend = cfg.get("ocr_backend", "auto")
        self.speaker = Speaker(cfg)
        self.speaker.start()
        self.seen: dict[str, float] = {}
        self.spoken: dict[str, float] = {}
        self.spam: dict[str, list] = {}
        self.last_sig = None
        self.last_ocr_ts = 0.0
        self._ocr_retry_ts = 0.0
        self.game_pid = 0
        self.game_rect = None
        # 屏幕文字（装备/属性/菜单）朗读状态
        self.ui_sig = None
        self.ui_last = 0.0
        self.ui_last_ts = 0.0
        self.tip_last = 0.0
        self.tip_key = ""
        self.tip_spoken: dict[str, float] = {}
        self.ui_spoken: dict[str, float] = {}

    # ---- OCR 引擎按需加载 / 释放（游戏不在时不吃内存）----
    def ensure_ocr(self):
        if self._ocr is None:
            ocr = OCR(self._ocr_backend)
            if ocr.backend is None:
                # 常见原因：可用内存/页面文件不足，numpy 或模型加载失败。
                # 不能就此认定“以后都用不了”，否则会出现“进程在跑但一直不出声”的哑状态。
                self._ocr_retry_ts = time.time() + float(self.cfg.get("ocr_retry_seconds", 60))
                _log.warning("OCR 加载失败，约 %d 秒后重试（多半是内存不足，可先关掉占内存的其它程序）",
                             int(self.cfg.get("ocr_retry_seconds", 60)))
                return None
            self._ocr = ocr
        return self._ocr

    def release_ocr(self):
        if self._ocr is not None:
            _log.info("游戏已退出较久，释放 OCR 引擎占用的内存")
            self._ocr = None
            import gc
            gc.collect()

    # ---- 游戏状态 ----
    def refresh_game(self) -> bool:
        pids = find_game_pids(self.cfg.get("game_exe", "Minecraft.Windows.exe"))
        if not pids:
            self.game_pid, self.game_rect = 0, None
            return False
        self.game_pid = pids[0]
        wins = find_windows_of_pid(self.game_pid)
        self.game_rect = wins[0][1] if wins else None
        return self.game_rect is not None

    def is_foreground(self) -> bool:
        return foreground_pid() == self.game_pid

    # ---- 计算截图区域（屏幕坐标）----
    def crop_box(self):
        r = self.game_rect
        if r is None:
            return None
        sw = user32.GetSystemMetrics(0)
        sh = user32.GetSystemMetrics(1)
        gw, gh = r.right - r.left, r.bottom - r.top
        reg = self.cfg["region"]
        x1 = int(r.left + gw * float(reg["x1"]))
        y1 = int(r.top + gh * float(reg["y1"]))
        x2 = int(r.left + gw * float(reg["x2"]))
        y2 = int(r.top + gh * float(reg["y2"]))
        # 夹到屏幕内，避免抓到屏幕外导致黑边/失败
        x1, x2 = max(0, x1), min(sw, x2)
        y1, y2 = max(0, y1), min(sh, y2)
        if x2 - x1 < 100 or y2 - y1 < 60:
            return None
        return x1, y1, x2 - x1, y2 - y1

    # ---- 通用：按比例取屏幕区域 ----
    def region_box(self, reg: dict):
        r = self.game_rect
        if r is None or not reg:
            return None
        sw = user32.GetSystemMetrics(0)
        sh = user32.GetSystemMetrics(1)
        gw, gh = r.right - r.left, r.bottom - r.top
        x1 = int(r.left + gw * float(reg.get("x1", 0.0)))
        y1 = int(r.top + gh * float(reg.get("y1", 0.0)))
        x2 = int(r.left + gw * float(reg.get("x2", 1.0)))
        y2 = int(r.top + gh * float(reg.get("y2", 1.0)))
        x1, x2 = max(0, x1), min(sw, x2)
        y1, y2 = max(0, y1), min(sh, y2)
        if x2 - x1 < 80 or y2 - y1 < 40:
            return None
        return x1, y1, x2 - x1, y2 - y1

    # ---- 屏幕文字：OCR 一块区域，不限制左边距（整块都读）----
    def ocr_box_lines(self, box):
        if box is None or self._ocr is None:
            return []
        img = self.grabber.grab(*box)
        if img is None:
            return []
        up = float(self.cfg.get("upscale", 2))
        # 区域很大时不再放大：整屏/背包面板本身字就够大，放大反而拖慢且识别更差
        if box[2] >= 900:
            up = 1.0
        if up > 1:
            from PIL import Image
            size = (int(img.width * up), int(img.height * up))
            img2 = img.resize(size, Image.LANCZOS)
        else:
            img2 = img
        boxes = self._ocr.read(img2)
        return group_lines(boxes, img2.width * 1.05)

    def handle_ui_line(self, raw: str, force: bool = False) -> str | None:
        cfg = self.cfg
        text = clean_tip_line(raw, int(cfg.get("ui_max_chars", 90)))
        if not text or hanzi_count(text) < 1:
            return None
        是按钮 = text in 界面按钮词 or any(
            (w in text and len(text) <= len(w) + 4) for w in 界面按钮词
        )
        if 是按钮:
            if cfg.get("log_debug"):
                _log.debug("跳过(按钮词): %s", text)
            return None
        for kw in cfg.get("ui_ignore_keywords") or []:
            if kw and kw in text:
                if cfg.get("log_debug"):
                    _log.debug("跳过(界面忽略词 %s): %s", kw, text)
                return None
        key = normalize_key(text) + "|" + str(len(text))
        now = time.time()
        if not force and now - self.ui_spoken.get(key, 0) < float(cfg.get("ui_dedup_seconds", 45)):
            if cfg.get("log_debug"):
                _log.debug("跳过(界面重复): %s", text)
            return None
        self.ui_spoken[key] = now
        for k in [k for k, v in self.ui_spoken.items() if v < now - 600]:
            self.ui_spoken.pop(k, None)
        if self.speaker.enqueue(text, low=True):
            _log.info("朗读(屏幕): %s", text)
            return text
        _log.debug("跳过(界面队列满): %s", text)
        return None

    def tick_ui(self, now: float):
        """背包/装备/菜单等界面文字：区域里出现新文字就念出来"""
        cfg = self.cfg
        if not cfg.get("ui_enabled", True):
            return
        if self._ocr is None:
            return
        if float(cfg.get("ui_auto_interval_ms", 1600)) / 1000.0 > now - self.ui_last:
            return
        self.ui_last = now
        box = self.region_box(cfg.get("ui_region") or {})
        if box is None:
            return
        img = self.grabber.grab(*box)
        if img is None:
            return
        sig, thin = self.chat_signal(img)
        diff = 999 if self.ui_sig is None else sum(1 for a, b in zip(sig, self.ui_sig) if a ^ b)
        self.ui_sig = sig
        if thin < int(cfg.get("bright_pixel_min", 80)):
            return
        if diff < int(cfg.get("ui_diff_threshold", 18)):
            return
        if (now - self.ui_last_ts) * 1000 < float(cfg.get("ui_min_interval_ms", 1200)):
            return
        self.ui_last_ts = now
        for _y, raw in self.ocr_box_lines(box):
            self.handle_ui_line(raw)

    def _read_tip_block(self, x, y, w, h, up, cx, cy, flip_y) -> list[str]:
        """截一块鼠标附近的图，找出紧贴鼠标、行距紧凑的那一整块文字（提示框）"""
        cfg = self.cfg
        img = self.grabber.grab(x, y, w, h)
        if img is None:
            return []
        if up > 1:
            from PIL import Image
            img2 = img.resize((img.width * up, img.height * up), Image.LANCZOS)
        else:
            img2 = img
        boxes = self._ocr.read(img2)
        if not boxes:
            return []
        rel_my = (cy - y) * up
        rows = []
        for b in boxes:
            if not b[4].strip():
                continue
            bh = max(b[3] - b[1], 6)
            bcy = (b[1] + b[3]) / 2.0
            for g in rows:
                if abs(bcy - g["cy"] / g["n"]) <= max(bh * Y_TOL, 6.0):
                    g["items"].append(b)
                    g["cy"] += bcy
                    g["n"] += 1
                    break
            else:
                rows.append({"cy": bcy, "n": 1, "items": [b]})
        if not rows:
            return []
        rows.sort(key=lambda g: g["cy"] / g["n"])
        # 从最贴近鼠标的那一行开始，向外收“行距紧凑”的连续块
        if flip_y:
            start = max(range(len(rows)),
                        key=lambda i: max(b[3] for b in rows[i]["items"]))
            序列 = list(reversed(rows[: start + 1]))
        else:
            start = min(range(len(rows)),
                        key=lambda i: min(b[1] for b in rows[i]["items"]))
            序列 = rows[start:]
        first = 序列[0]
        块 = [first]
        prev_cy = first["cy"] / first["n"]
        prev_h = max(first["items"][0][3] - first["items"][0][1], 6)
        for g in 序列[1:]:
            gcy = g["cy"] / g["n"]
            gh = max(g["items"][0][3] - g["items"][0][1], 6)
            if abs(gcy - prev_cy) <= max(prev_h, gh) * 1.9:   # 行距紧凑才算同一块
                块.append(g)
                prev_cy, prev_h = gcy, gh
            else:
                break
        块.sort(key=lambda g: g["cy"] / g["n"])
        块顶 = min(i[1] for g in 块 for i in g["items"])
        块底 = max(i[3] for g in 块 for i in g["items"])
        if flip_y:
            if not (-25 <= rel_my - 块底 <= 70 * up / 3.0):
                return []
        else:
            if not (-25 <= 块顶 - rel_my <= 70 * up / 3.0):
                return []
        行们 = []
        行信息 = []
        裁剪图 = []
        for g in 块:
            g["items"].sort(key=lambda b: b[0])
            raw = "".join(i[4] for i in g["items"])
            left = min(i[0] for i in g["items"])
            top = min(i[1] for i in g["items"])
            right = max(i[2] for i in g["items"])
            bottom = max(i[3] for i in g["items"])
            # 整行裁出来（右侧多留一点，给被检测漏掉的罗马等级），只跑识别模型再认一遍
            pad_y = max(2, int(3 * up))
            pad_l = max(2, int(4 * up))
            pad_r = max(4, int(60 * up))
            x0 = max(0, int(left) - pad_l)
            y0 = max(0, int(top) - pad_y)
            x1 = min(img2.width, int(right) + pad_r)
            y1 = min(img2.height, int(bottom) + pad_y)
            裁剪图.append(img2.crop((x0, y0, x1, y1)))
            行信息.append((raw, (left, top, right, bottom)))
        二次 = self._ocr.read_lines(裁剪图)

        def 有数字尾(s: str) -> bool:
            return bool(re.search(r"\d+$", s or ""))

        maxlen = int(cfg.get("tip_line_chars", 120))
        候选 = []
        for idx, (raw, bbox) in enumerate(行信息):
            t1 = clean_tip_line(raw, maxlen)
            t2 = ""
            if idx < len(二次):
                rt, sc = 二次[idx]
                if sc >= 0.25:
                    t2 = clean_tip_line(rt, maxlen)
            v = 视觉尾罗马(img2, bbox[0], bbox[1], bbox[2], bbox[3], up)
            t = t1
            if t2 and t2 != t1:
                k1, k2 = normalize_key(t1), normalize_key(t2)
                if not t1:
                    t = t2
                elif k2 and k1 == k2:
                    if v is not None:
                        # 名字一致：取更完整的一版，等级统一交给视觉字形判定
                        if len(t2) >= len(t1) or 有数字尾(t2):
                            t = t2
                    elif not 有数字尾(t2) and not 有数字尾(t1) and len(t2) > len(t1):
                        t = t2
                elif k2 and k2 in k1:
                    # 二次识别的中文更干净（比如把罗马数字误认成的“川”去掉了）
                    if v is not None or (not 有数字尾(t2) and hanzi_count(t2) <= hanzi_count(t1)):
                        t = t2
                elif hanzi_count(t2) > hanzi_count(t1) and not 有数字尾(t2):
                    t = t2
            if v is not None and hanzi_count(t) >= 1:
                base = re.sub(r"\s*\d+$", "", t).strip()
                t = (base + " " + str(v)).strip()
            候选.append((t, raw, v))

        待定等级 = None
        for t, raw, v in 候选:
            if not t:
                continue
            if hanzi_count(t) < 1:
                # 等级被单独切成了一行：拼回上一行（或留给下一行）
                raw_tok = raw.strip(" \t.。,，:：")
                lv = 等级归一(raw_tok) or 等级归一(t)
                if lv is None and v is not None:
                    lv = str(v)
                if lv:
                    if 行们 and not 有数字尾(行们[-1]):
                        行们[-1] = (行们[-1] + " " + lv).strip()
                    else:
                        待定等级 = lv
                continue
            if t in 界面按钮词 or any(
                (w2 in t and len(t) <= len(w2) + 4) for w2 in 界面按钮词
            ):
                continue
            if any(kw and kw in t for kw in (cfg.get("ui_ignore_keywords") or [])):
                continue
            if 待定等级 and not 有数字尾(t):
                t = (t + " " + 待定等级).strip()
            if 待定等级:
                待定等级 = None
            if t not in 行们:
                行们.append(t)
        return 行们

    def tick_tip(self, now: float):
        """鼠标跟前的提示框（物品/附魔书/装备属性）：小范围放大识别，认得清小灰字"""
        cfg = self.cfg
        if not cfg.get("tip_enabled", True):
            return
        if self._ocr is None or self.game_rect is None:
            return
        if (now - self.tip_last) * 1000 < float(cfg.get("tip_interval_ms", 900)):
            return
        self.tip_last = now
        pos = 取鼠标位置()
        if pos is None:
            return
        cx, cy = pos
        r = self.game_rect
        if not (r.left <= cx <= r.right and r.top <= cy <= r.bottom):
            return
        w = int(cfg.get("tip_w", 340))
        h = int(cfg.get("tip_h", 400))
        ox = int(cfg.get("tip_offset_x", 6))
        oy = int(cfg.get("tip_offset_y", 6))
        # 提示框可能在鼠标右下，也可能因贴边翻到左上：两种都试一次，先右下
        pw = int(cfg.get("tip_probe_w", 240))
        ph = int(cfg.get("tip_probe_h", 200))
        up = int(cfg.get("tip_up", 3))
        if w * up > 1300:
            up = max(1, 1300 // w)
        行们 = []
        for flip_x, flip_y in ((False, False), (True, True)):
            x = (cx - pw - ox) if flip_x else (cx + ox)
            y = (cy - ph - oy) if flip_y else (cy + oy)
            if flip_x:
                x -= w - pw
            if flip_y:
                y -= h - ph
            x = max(r.left, min(x, r.right - w))
            y = max(r.top, min(y, r.bottom - h))
            行们 = self._read_tip_block(x, y, w, h, up, cx, cy, flip_y)
            if 行们:
                break
        if not 行们:
            return
        整句 = "，".join(行们)[: int(cfg.get("tip_max_chars", 260))]
        key = normalize_key(整句) + "|" + str(len(整句))
        now2 = time.time()
        if now2 - self.tip_spoken.get(key, 0) < float(cfg.get("tip_dedup_seconds", 20)):
            return
        self.tip_spoken[key] = now2
        for t in 行们:  # 同步给界面去重表，防止 tick_ui 再念一遍
            self.ui_spoken[normalize_key(t) + "|" + str(len(t))] = now2
        for k in [k for k, v in self.tip_spoken.items() if v < now2 - 600]:
            self.tip_spoken.pop(k, None)
        # 低优先级：主城满屏飘着的玩家名/招牌不能把聊天挤掉（挤掉了听着就像“不朗读了”）
        if self.speaker.enqueue(整句, low=True):
            _log.info("朗读(提示框) %d行: %s", len(行们), 整句)

    def read_all_screen(self):
        """热键：把整屏能看到的文字一次念出来（给不识字的小孩）"""
        if self.game_rect is None:
            self.refresh_game()
        if self.game_rect is None:
            return
        if self._ocr is None:
            try:
                self.ensure_ocr()
            except Exception:
                return
            if self._ocr is None:
                return
        lines = self.ocr_box_lines(self.region_box({"x1": 0.0, "y1": 0.0, "x2": 1.0, "y2": 1.0}))
        texts = []
        for _y, raw in lines:
            t = clean_tip_line(raw)
            if not t or hanzi_count(t) < 1:
                continue
            if any(kw and kw in t for kw in (self.cfg.get("ui_ignore_keywords") or [])):
                continue
            texts.append(t)
        if not texts:
            self.speaker.enqueue("屏幕上没有找到能读的字")
            return
        joined = "，".join(texts)[:240]
        _log.info("朗读(整屏): %s", joined)
        self.speaker.enqueue(joined)

    # ---- 聊天文字信号：聊天字是「细的白色笔画」，用腐蚀差分把它和亮色地形区分开 ----
    @staticmethod
    def chat_signal(img):
        """
        返回 (签名bytes, 笔画像素数)
        做法：取左边缘一条窄带 -> 近白掩膜 -> 3x3 腐蚀 -> 差分
        只有 1~2 像素宽的白色笔画会在腐蚀后消失，大块亮色（沙子/云/岩浆）不会，因此
        用差分像素数就能判断「这一带有像文字的东西」，且代价只有几毫秒。
        """
        from PIL import Image, ImageFilter, ImageChops
        w, h = img.width, img.height
        strip = img.crop((0, 0, int(w * 0.60), h)).convert("L")
        mask = strip.point(lambda p: 255 if p >= 215 else 0)
        eroded = mask.filter(ImageFilter.MinFilter(3))
        thin = ImageChops.subtract(mask, eroded)
        count = thin.histogram()[255]
        small = thin.resize((48, 24), Image.BILINEAR)
        sig = bytes(1 if p > 30 else 0 for p in small.getdata())
        return sig, count

    # ---- 单轮扫描 ----
    def tick(self):
        box = self.crop_box()
        if box is None:
            return
        img = self.grabber.grab(*box)
        if img is None:
            return
        now = time.time()
        sig, thin = self.chat_signal(img)
        diff = 999 if self.last_sig is None else sum(1 for a, b in zip(sig, self.last_sig) if a ^ b)
        self.last_sig = sig
        if thin < int(self.cfg.get("bright_pixel_min", 8)):
            return  # 这一带没有像聊天文字的东西（聊天框不可见/已淡出）
        if diff < int(self.cfg.get("signature_diff_threshold", 45)):
            return
        if (now - self.last_ocr_ts) * 1000 < float(self.cfg.get("ocr_min_interval_ms", 900)):
            return
        self.last_ocr_ts = now
        # 放大提升小字识别率
        up = int(self.cfg.get("upscale", 2))
        if up > 1:
            from PIL import Image
            img2 = img.resize((img.width * up, img.height * up), Image.LANCZOS)
        else:
            img2 = img
        boxes = self._ocr.read(img2) if self._ocr is not None else []
        left_margin = img2.width * float(self.cfg.get("left_margin_ratio", 0.22))
        lines = group_lines(boxes, left_margin)
        if self.cfg.get("log_debug"):
            for y, t in lines:
                _log.debug("OCR 行 y=%.0f : %s", y, t)
        # 从下往上（新的在最下面）依次处理
        for _y, raw in reversed(lines):
            self.handle_line(raw, from_ocr=True)

    # ---- 一行文本的处理：清洗 → 忽略词 → 去重 → 刷屏抑制 → 入队 ----
    def handle_line(self, raw: str, from_ocr: bool = True) -> str | None:
        cfg = self.cfg
        text = speak_text(raw, int(cfg.get("max_chars", 60))) if cfg.get("read_player_names", True) else clean_text(raw)
        if not text:
            return None
        if hanzi_count(text) < int(cfg.get("min_hanzi", 2)):
            if cfg.get("log_debug"):
                _log.debug("跳过(汉字过少): %s", raw)
            return None
        maxc = int(cfg.get("max_chars", 60))
        if len(text) > maxc:
            text = text[:maxc]
        for kw in cfg.get("ignore_keywords") or []:
            if kw and kw in text:
                if cfg.get("log_debug"):
                    _log.debug("跳过(忽略词 %s): %s", kw, text)
                return None
        key = normalize_key(text)
        now = time.time()
        # 已展示过（同一帧里反复 OCR）
        seen_ttl = float(cfg.get("seen_ttl_seconds", 16))
        if from_ocr and self.seen.get(key, 0) > now - seen_ttl:
            return None
        self.seen[key] = now
        # 重复朗读降频
        dedup = float(cfg.get("dedup_seconds", 18))
        if now - self.spoken.get(key, 0) < dedup:
            if cfg.get("log_debug"):
                _log.debug("跳过(重复): %s", text)
            return None
        # 近似重复：OCR 抖动导致字符个别不同，也和刚读过的内容高度相似则跳过
        import difflib
        for prev, ts in list(self.spoken.items()):
            if now - ts > dedup or prev == key:
                continue
            if difflib.SequenceMatcher(None, prev, key).ratio() >= 0.85:
                if cfg.get("log_debug"):
                    _log.debug("跳过(近似重复 %.2f): %s ← %s",
                               difflib.SequenceMatcher(None, prev, key).ratio(), text, prev)
                return None
        # 刷屏抑制
        sw = float(cfg.get("spam_window_seconds", 90))
        smax = int(cfg.get("spam_max_times", 2))
        rec = self.spam.get(key)
        if rec is None or now - rec[1] > sw:
            rec = [0, now]
        rec[0] += 1
        self.spam[key] = rec
        if rec[0] > smax:
            if cfg.get("log_debug"):
                _log.debug("跳过(刷屏 %d 次): %s", rec[0], text)
            return None
        self.spoken[key] = now
        self._prune(now)
        if self.speaker.enqueue(text):
            _log.info("朗读: %s", text)
        else:
            _log.info("跳过(队列满): %s", text)
        return text

    def _prune(self, now: float):
        for d, ttl in ((self.seen, 60), (self.spoken, 120), (self.spam, 300)):
            for k in [k for k, v in d.items() if (v if isinstance(v, float) else v[1]) < now - ttl]:
                d.pop(k, None)


# --------------------------------------------------------------------------------------
# 入口
# --------------------------------------------------------------------------------------
def single_instance() -> bool:
    name = "Local\\MCChatReader_Singleton"
    h = kernel32.CreateMutexW(None, True, name)
    if not h:
        return True
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        return False
    return True


VK_MAP = {"F7": 0x76, "F8": 0x77, "F9": 0x78, "F10": 0x79, "F11": 0x7A, "F12": 0x7B}


def hotkey_loop(eng: "Engine", vk: int):
    """监听热键（默认 F9）：按一下就把整屏文字念一遍。

    只用 GetAsyncKeyState 轮询，不装键盘钩子、不注入，游戏检测不到。
    """
    try:
        user32.GetAsyncKeyState.restype = ctypes.c_short
        user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    except Exception:
        pass
    was_down = False
    while True:
        try:
            down = bool(user32.GetAsyncKeyState(vk) & 0x8000)
            if down and not was_down:
                threading.Thread(target=eng.read_all_screen, daemon=True).start()
            was_down = down
        except Exception:
            pass
        time.sleep(0.1)


def run_daemon():
    if not single_instance():
        print("已有实例在运行，本次退出。")
        return 0
    PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    cfg = load_config()
    init_log(bool(cfg.get("log_debug")))
    lower_priority()
    _log.info("=== 启动 MC 聊天朗读 ===")
    eng = Engine(cfg)

    if cfg.get("announce_start"):
        eng.speaker.enqueue("朗读服务已启动")

    vk = VK_MAP.get(str(cfg.get("ui_hotkey", "F9")).upper())
    if cfg.get("ui_enabled", True) and vk:
        threading.Thread(target=hotkey_loop, args=(eng, vk), daemon=True).start()
        _log.info("热键已启用：按 %s 念整屏文字", cfg.get("ui_hotkey", "F9"))

    cfg_mtime = CFG_PATH.stat().st_mtime if CFG_PATH.exists() else 0
    idle_sleep = 5.0
    in_game = False
    idle_since = 0.0
    gone_since = time.time()
    try:
        while True:
            # 配置热加载
            try:
                m = CFG_PATH.stat().st_mtime
                if m != cfg_mtime:
                    cfg_mtime = m
                    newcfg = load_config()
                    eng.cfg = newcfg
                    eng.speaker.cfg = newcfg
                    eng._ocr_backend = newcfg.get("ocr_backend", "auto")
                    _log.info("配置已热加载")
            except Exception:
                pass

            ok = eng.refresh_game()
            if not ok:
                if in_game:
                    _log.info("游戏已退出，进入待机")
                    in_game = False
                    idle_since = time.time()
                # 长时间见不到游戏就自行退出：平时不占任何资源，下次开游戏再起
                limit = float(eng.cfg.get("exit_after_game_gone_seconds", 180))
                if time.time() - gone_since > limit:
                    _log.info("已经 %d 秒没见到游戏，自动退出", int(time.time() - gone_since))
                    break
                # 游戏退出 2 分钟后释放 OCR 引擎内存
                if idle_since and time.time() - idle_since > 120 and eng._ocr is not None:
                    eng.release_ocr()
                    idle_since = time.time() + 3600
                time.sleep(idle_sleep)
                continue
            idle_since = 0.0
            gone_since = time.time()
            if not in_game:
                _log.info("检测到游戏进程 pid=%s，开始跟随", eng.game_pid)
                in_game = True
            # 预热 OCR 引擎（后台线程，避免第一条消息撞上模型加载）
            if eng._ocr is None and not getattr(eng, "_preloading", False) and time.time() >= getattr(eng, "_ocr_retry_ts", 0.0):
                eng._preloading = True

                def _preload():
                    lower_thread_priority()
                    try:
                        if eng.ensure_ocr() is not None:
                            _log.info("OCR 引擎预热完成")
                    except Exception as e:
                        _log.error("预热 OCR 失败: %s", e)
                    finally:
                        eng._preloading = False

                threading.Thread(target=_preload, daemon=True).start()
            if cfg.get("foreground_only", True) and not eng.is_foreground():
                time.sleep(0.8)
                continue
            # 看门狗：朗读线程万一被异常打死，就地重启，不然会一直“只入队不出声”
            if not eng.speaker.is_alive():
                _log.warning("朗读线程已停止，正在重启")
                try:
                    eng.speaker = Speaker(cfg)
                    eng.speaker.start()
                except Exception as e:
                    _log.error("重启朗读线程失败: %s", e)
            eng.tick()
            try:
                eng.tick_ui(time.time())
            except Exception as e:
                _log.debug("界面朗读出错: %s", e)
            try:
                eng.tick_tip(time.time())
            except Exception as e:
                _log.debug("提示框朗读出错: %s", e)
            time.sleep(float(cfg.get("scan_interval_ms", 400)) / 1000.0)
    except KeyboardInterrupt:
        pass
    finally:
        eng.speaker.stop_flag.set()
        PID_FILE.unlink(missing_ok=True)
        _log.info("已退出")
    return 0


def status():
    cfg = load_config()
    init_log(False)
    print("配置文件:", CFG_PATH)
    print("截图区域(比例):", cfg["region"])
    eng = Engine.__new__(Engine)  # 不启动说话线程
    eng.cfg = cfg
    eng.grabber = ScreenGrabber()
    eng._ocr = OCR(cfg.get("ocr_backend", "auto"))
    pid = find_game_pids(cfg.get("game_exe"))
    print("游戏进程:", pid or "未运行")
    if pid:
        wins = find_windows_of_pid(pid[0])
        print("窗口:", [(w[0], (w[1].left, w[1].top, w[1].right, w[1].bottom)) for w in wins][:3])
        eng.game_pid = pid[0]
        eng.game_rect = wins[0][1] if wins else None
        box = eng.crop_box()
        print("实际截取区域:", box)
        if box:
            img = eng.grabber.grab(*box)
            if img is not None:
                img.resize((img.width * 2, img.height * 2)).save(BASE / "_status_crop.png")
                lines = group_lines(eng._ocr.read(img.resize((img.width * 2, img.height * 2))), img.width * 2 * 0.22)
                print("当前区域识别到 %d 行：" % len(lines))
                for y, t in lines:
                    print(f"  y={y:6.0f}  {t}  -> 朗读文本: {clean_text(t)}")
    return 0


def 单实例锁():
    """同一个时间只允许一个朗读器在跑：两个实例会抢 OCR、抢声卡，
    表现就是“读一会儿就不读了”。进程退出时锁自动释放。"""
    if os.name != "nt":
        return None
    import msvcrt
    lock_path = BASE / "run.lock"
    f = open(lock_path, "a+b")
    try:
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        f.close()
        return False
    return f      # 必须一直持有引用，不能关


def main():
    set_dpi_aware()
    args = sys.argv[1:]
    if not args:
        lock = 单实例锁()
        if lock is False:
            return 0     # 已经有一个在跑，静默退出，别再添一个
        return run_daemon()
    cmd = args[0]
    cfg = load_config()
    if cmd == "--status":
        return status()
    if cmd == "--say":
        init_log(False)
        sp = Speaker(cfg)
        text = " ".join(args[1:])
        audio = sp._synth(text)
        if audio:
            print("合成完成:", audio)
            sp._play(audio)      # _play 内部按需开设备、播完释放
        return 0
    if cmd == "--screen":
        init_log(bool(cfg.get("log_debug")))
        eng = Engine(cfg)
        eng.refresh_game()
        if eng.game_rect is None:
            print("没检测到游戏窗口")
            return 1
        eng.ensure_ocr()
        lines = eng.ocr_box_lines(eng.region_box({"x1": 0.0, "y1": 0.0, "x2": 1.0, "y2": 1.0}))
        print("识别到 %d 行：" % len(lines))
        for _y, t in lines:
            print("  ", t, "->", clean_ui_text(t))
        eng.read_all_screen()
        time.sleep(10)
        return 0
    if cmd == "--sim":
        init_log(bool(cfg.get("log_debug")))
        eng = Engine(cfg)
        for raw in args[1:]:
            r = eng.handle_line(raw, from_ocr=False)
            print("输入:", raw, "-> 朗读:", r)
        time.sleep(6)
        return 0
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main())

















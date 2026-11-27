# -*- coding: utf-8 -*-
"""
聊天区域校准工具
  python 校准聊天区域.py             # 抓一张当前的左下角大区域截图并识别，输出到 _校准/
  python 校准聊天区域.py --watch 90  # 连续监视 90 秒，自动把「出现白色聊天文字」的画面存下来
用来看：聊天文字实际落在画面的什么位置、字号多少，据此调整 config.json 里的 region。
"""
import sys
import time
from pathlib import Path
from PIL import Image, ImageDraw

import mchat

OUT = mchat.BASE / "_校准"
OUT.mkdir(exist_ok=True)


def bright_mask(img, th=200):
    g = img.convert("L")
    return g.point(lambda p: 255 if p > th else 0)


def main():
    mchat.set_dpi_aware()
    cfg = mchat.load_config()

    n = 0
    watch = 0
    if "--watch" in sys.argv:
        watch = int(sys.argv[sys.argv.index("--watch") + 1])

    eng = mchat.Engine.__new__(mchat.Engine)
    eng.cfg = cfg
    eng.grabber = mchat.ScreenGrabber()
    eng.ocr = mchat.OCR(cfg.get("ocr_backend", "auto"))
    eng.game_pid = 0
    eng.game_rect = None

    if not eng.refresh_game():
        print("游戏没在运行。")
        return 1
    sw = mchat.user32.GetSystemMetrics(0)
    sh = mchat.user32.GetSystemMetrics(1)
    r = eng.game_rect
    gw, gh = r.right - r.left, r.bottom - r.top

    # 大范围：左半屏 + 下半屏（覆盖聊天框可能出现的全部位置）
    x1, y1 = max(0, int(r.left)), int(r.top + gh * 0.45)
    x2, y2 = min(sw, int(r.left + gw * 0.62)), min(sh, int(r.top + gh * 0.995))
    box = (x1, y1, x2 - x1, y2 - y1)
    print("监视区域:", box, "游戏窗口:", (r.left, r.top, r.right, r.bottom))

    saved = 0
    t0 = time.time()
    while True:
        img = eng.grabber.grab(*box)
        if img is None:
            print("抓屏失败")
            return 1
        mask = bright_mask(img)
        # 只看左侧 75%（避开血条/快捷栏）
        left = mask.crop((0, 0, int(img.width * 0.75), img.height))
        count = sum(1 for p in left.getdata() if p)
        tag = time.strftime("%H%M%S")
        if watch == 0:
            img.save(OUT / f"当前_{tag}.png")
            up = img.resize((img.width * 2, img.height * 2), Image.LANCZOS)
            boxes = eng.ocr.read(up)
            lines = mchat.group_lines(boxes, up.width * 0.22)
            print(f"识别到 {len(lines)} 行（白点数 {count}）：")
            for y, t in lines:
                print(f"  y={y:6.0f}/{up.height}  x起点附近  {t}")
            # 标注图
            vis = img.convert("RGB").copy()
            d = ImageDraw.Draw(vis)
            d.rectangle([0, 0, vis.width - 1, vis.height - 1], outline=(0, 255, 0), width=2)
            for b in boxes:
                d.rectangle([b[0] / 2, b[1] / 2, b[2] / 2, b[3] / 2], outline=(255, 0, 0), width=1)
            vis.save(OUT / f"标注_{tag}.png")
            print("已保存:", OUT / f"标注_{tag}.png")
            return 0
        if count > 60:
            img.save(OUT / f"聊天_{tag}.png")
            saved += 1
            print(f"[{int(time.time()-t0):3d}s] 白点 {count} -> 保存 聊天_{tag}.png")
        if time.time() - t0 > watch:
            print(f"监视结束，共保存 {saved} 张到 {OUT}")
            return 0
        time.sleep(0.8)


if __name__ == "__main__":
    sys.exit(main())

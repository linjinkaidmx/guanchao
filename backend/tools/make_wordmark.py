# -*- coding: utf-8 -*-
"""从定稿组合标中裁出「观潮」二字，抠成透明底深绿字标。

用法：先准备好定稿原图 _tmp_src.png（2119x1113），再运行本脚本。
输出 _wordmark.png，供页面左上角品牌区使用。
"""
import os

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "_tmp_src.png")
OUT = os.path.join(ROOT, "_wordmark.png")

BG_L = 247.0   # 米白底亮度
FG_L = 56.6    # 深绿字亮度
BOX_RATIO = (556, 160, 1064, 402)  # 以 1200x630 为基准的裁切框，四周留余量


def main():
    src = Image.open(SRC).convert("RGB")
    k = src.width / 1200.0
    box = tuple(int(v * k) for v in BOX_RATIO)
    crop = src.crop(box)

    g = crop.convert("L")
    span = BG_L - FG_L

    def to_alpha(v):
        a = (BG_L - v) * 255.0 / span
        if a < 14:  # 背景渐变与压缩噪点截零，避免裁切框被撑满
            return 0
        return min(255, int(round(a)))

    alpha = g.point(to_alpha)

    out = Image.new("RGBA", crop.size, (23, 73, 60, 0))
    out.putalpha(alpha)

    bbox = alpha.getbbox()
    pad = 6
    box2 = (max(0, bbox[0] - pad), max(0, bbox[1] - pad),
            min(out.width, bbox[2] + pad), min(out.height, bbox[3] + pad))
    out = out.crop(box2)
    out.save(OUT, "PNG", optimize=True)
    print("wordmark", out.size)


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""按定稿组合标的视觉基准，用几何方式重绘图标并导出多档尺寸。"""
import math
import os

from PIL import Image, ImageDraw

W = 1024
BG = (23, 73, 60, 255)
FG = (255, 255, 255, 255)
OUT = os.path.dirname(os.path.abspath(__file__))


def _catmull(points, samples=24):
    """Catmull-Rom 插值，生成平滑曲线上的点。"""
    pts = []
    p = [points[0]] + list(points) + [points[-1]]
    for i in range(len(p) - 3):
        p0, p1, p2, p3 = p[i], p[i + 1], p[i + 2], p[i + 3]
        for s in range(samples):
            t = s / samples
            t2, t3 = t * t, t * t * t
            x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t +
                       (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 +
                       (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
            y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t +
                       (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 +
                       (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
            pts.append((x, y))
    pts.append(points[-1])
    return pts


def _spiral(cx, cy, r0, r1, turns, width0, width1, samples=90, start=math.pi):
    pts = []
    for i in range(samples + 1):
        t = i / samples
        ang = start - turns * 2 * math.pi * t
        r = r0 + (r1 - r0) * t
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang), width0 + (width1 - width0) * t))
    return pts


def draw_icon():
    img = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, W - 1, W - 1], radius=224, fill=BG)

    # 主浪：从左下起，抬到中段峰，略回落后再起，末端接入漩涡
    main = _catmull([
        (150, 596), (258, 542), (386, 510), (508, 514),
        (588, 538), (632, 572), (650, 596),
    ], samples=28)
    n = len(main)
    for i in range(n - 1):
        w = 42 - (18 * i / max(1, n - 1))
        d.line([main[i], main[i + 1]], fill=FG, width=int(round(w)))
        d.ellipse([main[i][0] - w / 2, main[i][1] - w / 2,
                   main[i][0] + w / 2, main[i][1] + w / 2], fill=FG)

    # 漩涡：起点对准主浪末端，向右上卷一圈半
    spr = _spiral(712, 606, 64, 9, 1.25, 34, 9, samples=130)
    for i in range(len(spr) - 1):
        a = spr[i]
        b = spr[i + 1]
        w = max(5, int(round((a[2] + b[2]) / 2)))
        d.line([(a[0], a[1]), (b[0], b[1])], fill=FG, width=w)
        d.ellipse([a[0] - w / 2, a[1] - w / 2, a[0] + w / 2, a[1] + w / 2], fill=FG)
    return img


icon = draw_icon()
for size in (512, 192, 180, 32):
    icon.resize((size, size), Image.LANCZOS).save(
        os.path.join(OUT, "_icon_%d.png" % size), "PNG")
    print("icon", size)

icon.resize((256, 256), Image.LANCZOS).save(
    os.path.join(OUT, "_icon_48.ico"), "ICO",
    sizes=[(16, 16), (32, 32), (48, 48)])
print("ico ok")

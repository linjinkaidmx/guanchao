# -*- coding: utf-8 -*-
"""观潮品牌图标：按定稿组合标视觉基准几何重绘，按目标尺寸分别渲染。

小尺寸（<=48）单独走"一线一点"简化版，避免 1024 缩 32 时线宽不足糊成一团。
"""
import io
import math
import os
import struct

from PIL import Image, ImageDraw

BG = (23, 73, 60, 255)
FG = (255, 255, 255, 255)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN_PTS = [
    (150, 596), (258, 542), (386, 510), (508, 514),
    (588, 538), (632, 572), (650, 596),
]


def _catmull(points, samples=28):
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


def _spiral(cx, cy, r0, r1, turns, width0, width1, samples=140, start=math.pi):
    pts = []
    for i in range(samples + 1):
        t = i / samples
        ang = start - turns * 2 * math.pi * t
        r = r0 + (r1 - r0) * t
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang),
                    width0 + (width1 - width0) * t))
    return pts


def render(size, boost=1.0, turns=1.25, r0=64, dot=False):
    """在 size*ss 画布上绘制后缩回 size，ss 取 2~4 保证边缘干净。"""
    ss = 4 if size <= 96 else 2
    S = size * ss
    k = S / 1024.0
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, S - 1, S - 1], radius=int(round(224 * k)), fill=BG)

    main = _catmull(MAIN_PTS)
    n = len(main)
    for i in range(n - 1):
        w = (42 - 18 * i / max(1, n - 1)) * boost * k
        seg = max(1, int(round(w)))
        a = (main[i][0] * k, main[i][1] * k)
        b = (main[i + 1][0] * k, main[i + 1][1] * k)
        d.line([a, b], fill=FG, width=seg)
        r = w / 2.0
        d.ellipse([a[0] - r, a[1] - r, a[0] + r, a[1] + r], fill=FG)

    if dot:
        # 小尺寸：漩涡退化为一个实心圆点，保持"一线一点"的识别特征
        cx, cy, r = 712 * k, 606 * k, 60 * boost * k
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=FG)
    else:
        spr = _spiral(712, 606, r0, 9, turns, 34 * boost, 9 * boost)
        for i in range(len(spr) - 1):
            a, b = spr[i], spr[i + 1]
            w = max(1, int(round((a[2] + b[2]) / 2 * k)))
            pa = (a[0] * k, a[1] * k)
            pb = (b[0] * k, b[1] * k)
            d.line([pa, pb], fill=FG, width=w)
            r = max(1.0, (a[2] + b[2]) / 4.0 * k)
            d.ellipse([pa[0] - r, pa[1] - r, pa[0] + r, pa[1] + r], fill=FG)

    if ss == 1:
        return img
    return img.resize((size, size), Image.LANCZOS)


def write_ico(path, frames):
    """frames: [(size, Image)]，写成多档 PNG-in-ICO。"""
    datas = []
    for s, im in frames:
        buf = io.BytesIO()
        im.save(buf, "PNG")
        datas.append((s, buf.getvalue()))
    head = struct.pack("<HHH", 0, 1, len(datas))
    offset = 6 + 16 * len(datas)
    entries = b""
    for s, data in datas:
        w = 0 if s >= 256 else s
        entries += struct.pack("<BBBBHHII", w, w, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    with open(path, "wb") as f:
        f.write(head + entries + b"".join(x[1] for x in datas))


def main():
    # 大盘：保留完整漩涡
    for size in (512, 192, 180):
        render(size).save(os.path.join(ROOT, "_icon_%d.png" % size), "PNG")
        print("icon", size)

    # 小盘：简化 + 加粗，保证 16px 可辨
    small = {16: 1.75, 32: 1.45, 48: 1.35}
    frames = []
    for size, boost in small.items():
        im = render(size, boost=boost, dot=True)
        frames.append((size, im))
        if size == 32:
            im.save(os.path.join(ROOT, "_icon_32.png"), "PNG")
    write_ico(os.path.join(ROOT, "_favicon.ico"), sorted(frames, key=lambda x: -x[0]))
    print("ico ok", [s for s, _ in frames])


if __name__ == "__main__":
    main()

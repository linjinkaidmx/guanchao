# -*- coding: utf-8 -*-
"""从定稿组合标裁出圆角图标块，导出多档 PNG 与多尺寸 ICO。

组合标原图放在 _src_combo.png（2119x1113）。图标块底色为深墨绿，
裁出后按圆角矩形做 alpha，得到可叠加在任意背景上的透明图标。
"""
import io
import os
import struct

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "tools", "ref", "combo-mark.png")

GREEN = (23, 73, 60)
ROUGH_BOX = (270, 235, 940, 895)   # 粗裁框，留余量，脚本内再精定
RADIUS_RATIO = 0.215               # 圆角半径占边长的比例，与组合标一致


def find_block(crop):
    """用"接近深绿"的像素定位图标块外接框。"""
    diff = ImageChops.difference(crop, Image.new("RGB", crop.size, GREEN)).convert("L")
    mask = diff.point(lambda v: 255 if v < 34 else 0)
    bbox = mask.getbbox()
    if not bbox:
        raise RuntimeError("未找到深绿图标块")
    return bbox


def rounded_alpha(size, radius_ratio, ss=4):
    """超采样画圆角矩形，作为透明图标的 alpha。"""
    S = size * ss
    m = Image.new("L", (S, S), 0)
    ImageDraw.Draw(m).rounded_rectangle(
        [0, 0, S - 1, S - 1], radius=int(round(size * radius_ratio * ss)), fill=255)
    return m.resize((size, size), Image.LANCZOS)


def write_ico(path, frames):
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


def boost_white(im, gain=0):
    """小尺寸下白色主体偏细，按像素膨胀让它实一点，避免缩到 16px 碎成点。"""
    if gain <= 0:
        return im
    lum = im.convert("L")
    m = lum.point(lambda v: 255 if v > 150 else 0)
    m = m.filter(ImageFilter.MaxFilter(2 * gain + 1))
    out = im.copy()
    out.paste((255, 255, 255, 255), mask=m)
    return out


def main():
    src = Image.open(SRC).convert("RGB")
    crop = src.crop(ROUGH_BOX)
    bbox = find_block(crop)
    print("block bbox in crop:", bbox)

    x0, y0, x1, y1 = bbox
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    half = min(x1 - x0, y1 - y0) // 2 - 2
    square = crop.crop((cx - half, cy - half, cx + half, cy + half))
    print("square:", square.size)

    master = 1024
    art = square.resize((master, master), Image.LANCZOS).convert("RGBA")
    art.putalpha(rounded_alpha(master, RADIUS_RATIO, ss=2))
    art.save(os.path.join(ROOT, "_icon_1024.png"), "PNG")

    for size in (512, 192, 180, 48):
        art.resize((size, size), Image.LANCZOS).save(
            os.path.join(ROOT, "_icon_%d.png" % size), "PNG")

    # 32 保持原样；16 先缩到 32 加粗一次再缩下去，锯齿被缩放平均掉，浪形更完整
    im32 = art.resize((32, 32), Image.LANCZOS)
    im32.save(os.path.join(ROOT, "_icon_32.png"), "PNG")
    boost_white(im32, gain=1).resize((16, 16), Image.LANCZOS).save(
        os.path.join(ROOT, "_icon_16.png"), "PNG")

    frames = [(s, Image.open(os.path.join(ROOT, "_icon_%d.png" % s)))
              for s in (48, 32, 16)]
    write_ico(os.path.join(ROOT, "_favicon.ico"), frames)
    print("ico ok 16/32/48")


if __name__ == "__main__":
    main()

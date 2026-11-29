from PIL import Image

SRC = r"E:\tongzhou\backend\static\m\assets\kanshan\views\pose-green.jpg"
DST = r"E:\tongzhou\backend\static\m\img\kanshan-reader.png"

im = Image.open(SRC).convert("RGBA")
w, h = im.size
pix = im.load()

for y in range(h):
    for x in range(w):
        r, g, b, a = pix[x, y]
        # 绿幕：保留白色身体、黑色四肢；只去掉高绿、低红蓝的背景
        if g > 105 and g > 1.32 * max(r, b) and r < 145 and b < 145:
            pix[x, y] = (r, g, b, 0)
        elif g > max(r, b) + 8:
            # 边缘去绿溢，避免白边/绿边
            pix[x, y] = (r, max(r, b) + 2, b, a)

bbox = im.getbbox()
if not bbox:
    raise SystemExit("empty cutout")
im = im.crop(bbox)

pad = 18
canvas = Image.new("RGBA", (im.width + pad * 2, im.height + pad * 2), (0, 0, 0, 0))
canvas.paste(im, (pad, pad), im)
canvas.save(DST, "PNG", optimize=True)
print(f"saved {DST} {canvas.width}x{canvas.height}")

"""Generate the sample listing pictures for the 启元 vacuum cup.

Run from the project root: python apps/ecom/listings/make_assets.py
Output goes to worker/assets so the pictures travel with the flow package.
Every picture is drawn here. No external images are used.
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).with_name("worker") / "assets"
FONTS = Path("C:/Windows/Fonts")
SS = 2  # supersampling

BRAND = (32, 112, 104)
INK = (38, 38, 42)
GREY = (100, 100, 106)
SOFT = (241, 245, 243)
BODIES = {
    "white": ((246, 240, 228), (206, 196, 178), (186, 176, 160)),
    "black": ((52, 56, 66), (26, 28, 34), (120, 126, 140)),
}


def font(size, bold=False):
    for name in ("msyhbd.ttc" if bold else "msyh.ttc", "simhei.ttf"):
        if (FONTS / name).exists():
            return ImageFont.truetype(str(FONTS / name), int(size * SS))
    return ImageFont.load_default()


def canvas(w, h, color=(255, 255, 255)):
    return Image.new("RGB", (w * SS, h * SS), color)


def finish(img, name):
    OUT.mkdir(parents=True, exist_ok=True)
    img.resize((img.width // SS, img.height // SS), Image.LANCZOS).save(OUT / name, "JPEG", quality=90, optimize=True)


def centered(d, x, y, text, f, fill):
    box = d.textbbox((0, 0), text, font=f)
    d.text((x * SS - (box[2] - box[0]) / 2, y * SS), text, font=f, fill=fill)


def cup(img, cx, cy, s, body="white"):
    """A vacuum cup centred at (cx, cy); about 170*s wide and 520*s tall."""
    light, dark, accent = BODIES[body]
    X = lambda v: cx * SS + v * s * SS  # noqa: E731
    Y = lambda v: cy * SS + v * s * SS  # noqa: E731
    shadow = Image.new("L", img.size, 0)
    ImageDraw.Draw(shadow).ellipse((X(-120), Y(240), X(120), Y(275)), fill=120)
    img.paste((160, 160, 160), (0, 0), shadow.filter(ImageFilter.GaussianBlur(14 * s * SS)))
    d = ImageDraw.Draw(img)
    # body
    d.rounded_rectangle((X(-85), Y(-170), X(85), Y(260)), radius=int(40 * s * SS), fill=light, outline=dark,
                        width=max(2, int(3 * s * SS)))
    # highlight
    d.rounded_rectangle((X(-62), Y(-140), X(-46), Y(220)), radius=int(8 * s * SS),
                        fill=tuple(min(255, c + 22) for c in light))
    # steel ring and lid
    d.rectangle((X(-86), Y(-190), X(86), Y(-168)), fill=(196, 200, 206))
    d.rounded_rectangle((X(-82), Y(-265), X(82), Y(-188)), radius=int(22 * s * SS), fill=dark)
    d.rounded_rectangle((X(-50), Y(-280), X(50), Y(-258)), radius=int(10 * s * SS), fill=accent)
    # brand mark, vertical
    f = ImageFont.truetype(str(FONTS / "msyhbd.ttc"), max(8, int(30 * s * SS))) if (FONTS / "msyhbd.ttc").exists() \
        else ImageFont.load_default()
    for i, ch in enumerate("启元"):
        box = d.textbbox((0, 0), ch, font=f)
        d.text((X(0) - (box[2] - box[0]) / 2, Y(-40 + i * 42)), ch, font=f, fill=BRAND if body == "white" else (214, 220, 228))


def badge(d, x, y, text, size=30, fill=BRAND):
    f = font(size, True)
    box = d.textbbox((0, 0), text, font=f)
    pad = 18 * SS
    d.rounded_rectangle((x * SS, y * SS, x * SS + box[2] - box[0] + pad * 2, y * SS + box[3] - box[1] + pad * 1.4),
                        radius=12 * SS, fill=fill)
    d.text((x * SS + pad, y * SS + pad * 0.7 - box[1]), text, font=f, fill=(255, 255, 255))


def main_images():
    img = canvas(800, 800)
    cup(img, 400, 450, 0.95)
    d = ImageDraw.Draw(img)
    centered(d, 400, 40, "启元 316不锈钢保温杯", font(44, True), INK)
    centered(d, 400, 104, "500ml · 12小时长效保温 · 一键弹盖", font(28), GREY)
    finish(img, "main_1.jpg")

    img = canvas(800, 800, SOFT)
    cup(img, 250, 450, 0.85)
    d = ImageDraw.Draw(img)
    d.text((40 * SS, 40 * SS), "长效保温保冷", font=font(50, True), fill=BRAND)
    for i, (t, c) in enumerate((("保温 12h", BRAND), ("保冷 24h", INK), ("真空双层", BRAND), ("不烫手", INK))):
        badge(d, 500, 200 + i * 110, t, 32, c)
    finish(img, "main_2.jpg")

    img = canvas(800, 800, (250, 250, 250))
    d = ImageDraw.Draw(img)
    S = SS
    d.ellipse((220 * S, 250 * S, 580 * S, 360 * S), fill=(196, 200, 206))
    d.ellipse((250 * S, 262 * S, 550 * S, 348 * S), fill=(150, 156, 164))
    d.rectangle((220 * S, 305 * S, 580 * S, 620 * S), fill=(214, 218, 224))
    d.ellipse((220 * S, 560 * S, 580 * S, 680 * S), fill=(214, 218, 224))
    d.text((40 * S, 40 * S), "316 不锈钢内胆", font=font(50, True), fill=INK)
    d.text((40 * S, 112 * S), "耐腐蚀 · 无异味 · 易清洗", font=font(30), fill=GREY)
    badge(d, 290, 700, "食品级 316", 32)
    finish(img, "main_3.jpg")

    img = canvas(800, 800)
    cup(img, 260, 460, 0.8, "white")
    cup(img, 540, 460, 0.8, "black")
    d = ImageDraw.Draw(img)
    d.text((40 * SS, 40 * SS), "两色可选", font=font(50, True), fill=INK)
    centered(d, 260, 700, "奶油白", font(32, True), BRAND)
    centered(d, 540, 700, "星空黑", font(32, True), BRAND)
    finish(img, "main_4.jpg")

    img = canvas(800, 800)  # white background, no text
    cup(img, 400, 410, 1.15)
    finish(img, "main_5.jpg")


def sku_images():
    for key, body, label in (("sku_white", "white", "奶油白 500ml"), ("sku_black", "black", "星空黑 500ml")):
        img = canvas(800, 800)
        cup(img, 400, 380, 0.95, body)
        centered(ImageDraw.Draw(img), 400, 700, label, font(40, True), INK)
        finish(img, key + ".jpg")


def detail_images():
    specs = [("品牌", "启元"), ("型号", "QY-BW500"), ("容量", "500ml"), ("内胆材质", "316 不锈钢"),
             ("外壳材质", "304 不锈钢"), ("杯盖", "PP 食品级"), ("保温性能", "6小时 ≥ 60℃"),
             ("颜色", "奶油白 / 星空黑"), ("尺寸", "约 Φ70 × 230 mm"), ("净重", "约 300 g")]
    img = canvas(750, 1000, SOFT)
    cup(img, 375, 430, 0.95)
    d = ImageDraw.Draw(img)
    centered(d, 375, 50, "一杯热水 · 暖一整天", font(46, True), BRAND)
    centered(d, 375, 780, "真空断热  温度在握", font(40, True), INK)
    centered(d, 375, 850, "双层真空结构，长效锁温", font(26), GREY)
    finish(img, "detail_1.jpg")

    img = canvas(750, 1000)
    d = ImageDraw.Draw(img)
    centered(d, 375, 50, "产品参数", font(48, True), INK)
    for i, (k, v) in enumerate(specs):
        y = 160 + i * 80
        d.rectangle((50 * SS, y * SS, 700 * SS, (y + 70) * SS), fill=SOFT if i % 2 == 0 else (255, 255, 255))
        d.text((80 * SS, (y + 16) * SS), k, font=font(28, True), fill=GREY)
        d.text((300 * SS, (y + 16) * SS), v, font=font(28), fill=INK)
    finish(img, "detail_2.jpg")

    img = canvas(750, 1000)
    d = ImageDraw.Draw(img)
    centered(d, 375, 50, "细节看得见", font(48, True), INK)
    points = ("一键弹盖", "硅胶密封圈", "防滑杯底", "便携提手", "宽口易洗", "防漏设计")
    for i, m in enumerate(points):
        x, y = 70 + (i % 2) * 320, 170 + (i // 2) * 260
        d.rounded_rectangle((x * SS, y * SS, (x + 290) * SS, (y + 220) * SS), radius=24 * SS,
                            fill=SOFT, outline=(220, 228, 224), width=2 * SS)
        d.ellipse(((x + 105) * SS, (y + 30) * SS, (x + 185) * SS, (y + 110) * SS), fill=BRAND)
        centered(d, x + 145, y + 140, m, font(34, True), INK)
    finish(img, "detail_3.jpg")

    img = canvas(750, 1000, SOFT)
    d = ImageDraw.Draw(img)
    centered(d, 375, 50, "包装清单与售后", font(48, True), INK)
    lines = ["保温杯 ×1", "备用密封圈 ×1", "说明书 ×1", "", "全国包邮 · 48小时内发货",
             "支持7天无理由退货", "质量问题30天包换"]
    for i, line in enumerate(lines):
        d.text((90 * SS, (180 + i * 90) * SS), line, font=font(34, i >= 4), fill=BRAND if i >= 4 else INK)
    finish(img, "detail_4.jpg")


if __name__ == "__main__":
    for old in OUT.glob("*.jpg"):
        old.unlink()
    main_images()
    sku_images()
    detail_images()
    print("\n".join(sorted(p.name for p in OUT.iterdir())))

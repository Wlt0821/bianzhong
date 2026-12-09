"""从设计图里裁出界面素材。

素材来源：
    assets_src/design.png  界面设计稿（参考用，顶部徽标、头像可裁）
    assets_src/sheet.png   素材页（角色、山水横幅、面板、迷你播放器）

用法：
    python tools/make_assets.py
产物：
    assets/logo.png       左上圆形徽标（带金边，正方）
    assets/character.png  编钟机器人角色（白底抠成透明）
    assets/hero.png       青绿山水 + 编钟挂架横幅
    assets/cover.png      歌单缩略图（从横幅裁一块，做圆形/圆角封面）
"""

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "assets_src"
OUT = ROOT / "assets"
OUT.mkdir(exist_ok=True)


def crop(name: str, box: tuple[int, int, int, int]) -> Image.Image:
    """按像素框裁一块，并打印尺寸方便核对。"""
    im = Image.open(SRC / name)
    out = im.crop(box)
    return out


def key_white(im: Image.Image, threshold: int = 236, soft: int = 40) -> Image.Image:
    """把接近纯白的背景抠成透明（软过渡，避免锯齿）。"""
    im = im.convert("RGBA")
    px = im.load()
    w, h = im.size
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            m = min(r, g, b)
            if m >= threshold:
                px[x, y] = (r, g, b, 0)
            elif m >= threshold - soft:
                # 过渡带：越白越透明
                k = (threshold - m) / float(soft)
                px[x, y] = (r, g, b, int(255 * k))
    return im


def main() -> None:
    # 1) 徽标：设计稿左上圆形编钟机器人头像
    logo = crop("design.png", (24, 20, 156, 152))
    logo.save(OUT / "logo.png")

    # 2) 角色：素材页左上的机器人，白底抠透明
    ch = crop("sheet.png", (8, 0, 512, 572))
    key_white(ch).save(OUT / "character.png")
    ch.save(OUT / "character_raw.png")

    # 3) 横幅：青绿山水 + 远处编钟挂架
    hero = crop("sheet.png", (556, 36, 1668, 578))
    hero.save(OUT / "hero.png")

    # 4) 封面：横幅右下有编钟挂架的一块，裁成正方形做歌单缩略图
    cover = crop("sheet.png", (1090, 60, 1420, 390))
    cover.save(OUT / "cover.png")

    for p in sorted(OUT.glob("*.png")):
        im = Image.open(p)
        print(f"{p.name:16s} {im.size[0]}x{im.size[1]} {im.mode} {p.stat().st_size // 1024}KB")


if __name__ == "__main__":
    main()

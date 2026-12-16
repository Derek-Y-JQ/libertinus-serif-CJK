"""
Render the before/after comparison sheet (specimens/comparison_sheet.png).

For each of the six styles it shows Libertinus Serif next to the upstream CJK master
and next to the built Libertinus Serif CJK glyphs, at display size and in running text.

    uv run python -m scripts.specimen --dist dist --out specimens/comparison_sheet.png
"""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from PIL import Image, ImageDraw, ImageFont

DISPLAY = "永書道漢的"
LATIN = "Hen"
RUNNING = [
    ("Riemannian ", "lat"),
    ("流形上的", "cjk"),
    (" geodesic ", "lat"),
    ("测地线与曲率张量，", "cjk"),
    ("Libertinus ", "lat"),
    ("書籍排版，鬱龍。", "cjk"),
]

STYLES = [
    ("Regular", "vf", 435),
    ("Italic", "kai", "Light"),
    ("Semibold", "vf", 605),
    ("SemiboldItalic", "kai", "Regular"),
    ("Bold", "vf", 685),
    ("BoldItalic", "kai", "Medium"),
]

INK = (24, 22, 20)
LABEL = (128, 36, 30)
PAPER = (251, 249, 244)


def _upstream(kind: str, arg, sources: Path, tmp: Path) -> str:
    if kind == "kai":
        return str(sources / f"LXGWWenKai-{arg}.ttf")
    out = tmp / f"SHS-{arg}.ttf"
    if not out.exists():
        vf = TTFont(str(sources / "SourceHanSerifSC-VF.ttf"))
        opt = subset.Options()
        opt.layout_features = []
        sub = subset.Subsetter(opt)
        sub.populate(text=DISPLAY + "".join(t for t, k in RUNNING if k == "cjk"))
        sub.subset(vf)
        instantiateVariableFont(vf, {"wght": arg}, inplace=True)
        vf.save(str(out))
    return str(out)


def _row(draw, y, label, lat_path, cjk_path, width):
    lab = ImageFont.truetype(lat_path, 26)
    draw.text((40, y), label, font=lab, fill=LABEL)
    big_l = ImageFont.truetype(lat_path, 150)
    big_c = ImageFont.truetype(cjk_path, 150)
    draw.text((40, y + 34), LATIN, font=big_l, fill=INK)
    x = 40 + draw.textlength(LATIN + " ", font=big_l)
    draw.text((x, y + 34), DISPLAY, font=big_c, fill=INK)
    sm = {"lat": ImageFont.truetype(lat_path, 34), "cjk": ImageFont.truetype(cjk_path, 34)}
    x = 40
    for text, kind in RUNNING:
        draw.text((x, y + 214), text, font=sm[kind], fill=INK)
        x += draw.textlength(text, font=sm[kind])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist", type=Path, default=Path("dist"))
    ap.add_argument("--sources", type=Path, default=Path("sources"))
    ap.add_argument("--out", type=Path, default=Path("specimens/comparison_sheet.png"))
    args = ap.parse_args()

    row_h, width = 280, 1900
    img = Image.new("RGB", (width, 110 + row_h * 2 * len(STYLES)), PAPER)
    draw = ImageDraw.Draw(img)
    title = ImageFont.truetype(str(args.sources / "LibertinusSerif-Semibold.otf"), 36)
    draw.text((40, 30), "Libertinus Serif CJK — upstream master vs. rebuilt glyphs", font=title, fill=LABEL)

    with tempfile.TemporaryDirectory() as tmp:
        y = 100
        for style, kind, arg in STYLES:
            lat = str(args.sources / f"LibertinusSerif-{style}.otf")
            up = _upstream(kind, arg, args.sources, Path(tmp))
            built = str(args.dist / "standalone" / f"LibertinusSerifCJK-{style}.ttf")
            src_name = f"Source Han Serif wght {arg}" if kind == "vf" else f"LXGW WenKai {arg}"
            _row(draw, y, f"{style} · before: {src_name}", lat, up, width)
            y += row_h
            _row(draw, y, f"{style} · after: Libertinus Serif CJK", lat, built, width)
            y += row_h
            draw.line((40, y - 18, width - 40, y - 18), fill=(220, 212, 200), width=2)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    img.save(args.out)
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()

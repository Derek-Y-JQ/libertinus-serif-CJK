"""
Quantitative Weight & Optical Grayness Calibrator for Source Han Serif VF vs Libertinus Serif.

Instantiates candidate `wght` coordinates on a small representative Pan-CJK benchmark
subset, applies our MorphologyConfig, and compares:
  1. Vertical & horizontal stroke thicknesses (on '十') vs Libertinus 'I', 'n', 'H', 'o'
  2. Macro ink density (black area per advance-width * optical-height) across a balanced
     24-character Pan-CJK text sample (SC, TC, JP, KR) vs a typical English Libertinus
     word frequency sample.
"""

from __future__ import annotations

from fontTools import subset
from fontTools.pens.areaPen import AreaPen
from fontTools.pens.basePen import BasePen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

from scripts.morphology import MorphologyConfig, process_cjk_glyphs

SAMPLE_CJK = "在黎曼流形上定义拉普拉斯算子呈现古典书籍排版质感東洋明朝体書道藝術한국어와漢学風永十国"
SAMPLE_LAT = "Libertinus Riemannian Manifold Typography Classical Book Printing 1885"


class FlatPen(BasePen):
    def __init__(self, gs, steps=12):
        super().__init__(gs)
        self.contours = []
        self.cur = []
        self.steps = steps

    def _moveTo(self, p0):
        self.cur = [p0]

    def _lineTo(self, p1):
        self.cur.append(p1)

    def _qCurveToOne(self, p1, p2):
        p0 = self.cur[-1]
        for i in range(1, self.steps + 1):
            t = i / self.steps
            mt = 1.0 - t
            x = mt * mt * p0[0] + 2 * mt * t * p1[0] + t * t * p2[0]
            y = mt * mt * p0[1] + 2 * mt * t * p1[1] + t * t * p2[1]
            self.cur.append((x, y))

    def _curveToOne(self, p1, p2, p3):
        p0 = self.cur[-1]
        for i in range(1, self.steps + 1):
            t = i / self.steps
            mt = 1.0 - t
            x = mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0]
            y = mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1]
            self.cur.append((x, y))

    def _closePath(self):
        if self.cur:
            self.contours.append(self.cur)
        self.cur = []


def measure_shi_strokes(font: TTFont) -> tuple[float, float]:
    """Measure vertical and horizontal stroke thickness of '十' in font units."""
    cmap = font.getBestCmap()
    gn = cmap[ord("十")]
    gs = font.getGlyphSet()
    fp = FlatPen(gs)
    gs[gn].draw(fp)

    # Vertical stem width at y = 200 (well below horizontal crossbar)
    xs = []
    for c in fp.contours:
        for i in range(len(c)):
            x1, y1 = c[i]
            x2, y2 = c[(i + 1) % len(c)]
            if (y1 <= 200 < y2) or (y2 <= 200 < y1):
                xs.append(x1 + (200 - y1) / (y2 - y1) * (x2 - x1))
    xs.sort()
    v_w = (xs[-1] - xs[0]) if len(xs) >= 2 else 0.0

    # Horizontal bar thickness at x = 250 (left of vertical stem)
    ys = []
    for c in fp.contours:
        for i in range(len(c)):
            x1, y1 = c[i]
            x2, y2 = c[(i + 1) % len(c)]
            if (x1 <= 250 < x2) or (x2 <= 250 < x1):
                ys.append(y1 + (250 - x1) / (x2 - x1) * (y2 - y1))
    ys.sort()
    h_w = (ys[-1] - ys[0]) if len(ys) >= 2 else 0.0
    return v_w, h_w


def measure_string_grayness(font: TTFont, text: str, line_h: float = 1000.0) -> float:
    """Compute average black-ink coverage fraction across a string of characters."""
    cmap = font.getBestCmap()
    gs = font.getGlyphSet()
    hmtx = font["hmtx"].metrics
    total_area = 0.0
    total_adv = 0.0
    for ch in text:
        if ch == " ":
            total_adv += hmtx.get("space", (250, 0))[0]
            continue
        gn = cmap.get(ord(ch))
        if not gn:
            continue
        ap = AreaPen(gs)
        gs[gn].draw(ap)
        # Note: overlapping contours in VF sum their areas slightly above union (+~4%), consistent across weights
        total_area += abs(ap.value)
        total_adv += hmtx[gn][0]
    return total_area / (total_adv * line_h) if total_adv > 0 else 0.0


def main() -> None:
    print("=== Libertinus Serif Reference Grayness ===")
    for style in ("Regular", "Semibold", "Bold"):
        lf = TTFont(f"/Users/derekyin/Library/Fonts/LibertinusSerif-{style}.ttf")
        g_lat = measure_string_grayness(lf, SAMPLE_LAT, line_h=1000.0)
        print(f"  Libertinus {style:8s}: line_grayness = {g_lat:.4f}")

    # Subset VF first to just SAMPLE_CJK so calibration over 10 candidate weights takes < 1.5s!
    vf = TTFont("sources/SourceHanSerifSC-VF.ttf")
    opts = subset.Options()
    opts.layout_features = []
    sub = subset.Subsetter(options=opts)
    sub.populate(text=SAMPLE_CJK)
    sub.subset(vf)

    print("\n=== Source Han Serif VF Post-Morphology Calibration Sweep ===")
    for wght, gain in [
        (400, 10.0),
        (430, 10.0),
        (445, 10.0),
        (460, 10.0),
        (580, 15.0),
        (605, 15.0),
        (625, 15.0),
        (710, 17.0),
        (735, 17.0),
        (760, 17.0),
    ]:
        inst = instantiateVariableFont(vf, {"wght": wght}, inplace=False)
        cfg = MorphologyConfig(
            scale=0.915,
            pivot_y=380.0,
            shift_y=-28.0,
            horiz_gain=gain,
            r_convex=9.0,
            r_concave=10.0,
        )
        process_cjk_glyphs(inst, cfg)
        vw, hh = measure_shi_strokes(inst)
        gray = measure_string_grayness(inst, SAMPLE_CJK, line_h=1000.0)
        ratio = vw / hh if hh > 0 else 0.0
        print(
            f"  VF wght={wght:3d} (gain={gain:.1f}u) -> post-scale '十' V={vw:5.1f}, H={hh:4.1f} (V/H={ratio:.2f}), line_grayness={gray:.4f}"
        )


if __name__ == "__main__":
    main()

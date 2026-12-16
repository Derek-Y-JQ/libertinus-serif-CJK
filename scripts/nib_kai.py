"""
Broad-nib Kai italic for Libertinus Serif CJK.

LXGW WenKai is drawn with an almost monoline pen (vertical 58u vs horizontal 55u in
the Light master), while Libertinus Serif Italic is a chancery hand written with a
broad nib. To give the CJK italic the same pen, every glyph is rebuilt as:

  1. erode: the WenKai outline is thinned by a round pen to a narrow core skeleton;
  2. nib sweep: the core is swept with a flat nib (Minkowski sum with a segment of
     length ``nib_length`` at ``nib_angle``), which produces thick verticals, thin
     horizontals and diagonal stress following the nib, like the Latin italic;
  3. a light corner softening, optical scale and baseline shift.

Thin features that the erosion would delete (dots, short ticks) are protected: if a
glyph loses contours, it is retried with half the erosion, then left un-eroded.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Set

import pathops
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables import ttProgram

from scripts.morphology import classify_target_cjk_glyphs, soften_contour_corners
from scripts.stroke_ops import (
    clockwise,
    dilate,
    erode,
    glyph_to_path,
    minkowski_segment,
    path_to_segments,
    path_to_ttglyph,
    segments_to_path,
)


@dataclass(frozen=True)
class NibKaiConfig:
    # Round-pen erosion of the WenKai master (font units)
    erode: float = 20.0
    # Broad nib: length and angle from the horizontal (degrees, counter-clockwise)
    nib_length: float = 62.0
    nib_angle: float = 23.0
    # Corner softening on the nib-cut terminals
    r_convex: float = 5.0
    r_concave: float = 3.0
    # Minimum area kept by opening(erode, dilate) before the erosion is reduced
    min_opening_ratio: float = 0.965
    # Optical body scale and baseline alignment (same as the previous Kai pipeline)
    scale: float = 0.955
    pivot_y: float = 354.0
    shift_y: float = -6.0


def _transform_path(path, cfg: NibKaiConfig, pivot_x: float):
    s = cfg.scale
    return path.transform(
        s, 0, 0, s, pivot_x * (1 - s), cfg.pivot_y * (1 - s) + cfg.shift_y
    )


def nib_glyph_path(path, cfg: NibKaiConfig):
    """
    Return the broad-nib version of a single glyph outline (untransformed).

    The erosion depth adapts per glyph: dense characters such as 書 or 鬱 have thinner
    horizontals than simple ones, so the largest erosion whose morphological opening
    still restores the glyph (no stroke lost) is used. The nib is lengthened by the
    erosion it could not take so vertical stems keep the same weight.
    """
    base = clockwise(path)
    base_area = abs(base.area) or 1.0
    a = math.radians(cfg.nib_angle)
    ca, sa = math.cos(a), math.sin(a)
    core, e_used = base, 0.0
    for frac in (1.0, 0.75, 0.55, 0.35):
        e = cfg.erode * frac
        try:
            cand = erode(base, e)
            if abs(cand.area) < 1e-3:
                continue
            restored = dilate(cand, e)
        except pathops.PathOpsError:
            continue
        if abs(restored.area) / base_area >= cfg.min_opening_ratio:
            core, e_used = cand, e
            break
    length = max(0.0, cfg.nib_length - 2.0 * (cfg.erode - e_used) / max(ca, 0.3))
    if e_used == 0.0:
        length = 0.0
    swept = minkowski_segment(core, length * ca, length * sa) if length > 0 else core
    return clockwise(swept)


def process_nib_kai_glyphs(
    font: TTFont, cfg: NibKaiConfig, glyph_filter: Set[str] | None = None
) -> int:
    glyf = font["glyf"]
    hmtx = font["hmtx"].metrics
    gs = font.getGlyphSet()
    targets = glyph_filter if glyph_filter is not None else classify_target_cjk_glyphs(font)
    cos_thresh = math.cos(math.radians(22.0))

    # Build all outlines from the untouched glyph set first: composites reference
    # base glyphs that are themselves targets and must not be processed twice.
    new_glyphs: Dict[str, object] = {}
    failed: list = []
    for gname in targets:
        if gname not in glyf or glyf[gname].numberOfContours == 0:
            continue
        try:
            path = glyph_to_path(gs, gname)
        except Exception as exc:  # unreadable source glyph: leave it untouched
            print(f"  [nib_kai] cannot draw {gname}: {exc!r}")
            continue
        try:
            swept = nib_glyph_path(path, cfg)
            soft = segments_to_path(
                [
                    soften_contour_corners(segs, cfg.r_convex, cfg.r_concave, cos_thresh, 0.36)
                    for segs in path_to_segments(swept)
                ]
            )
        except pathops.PathOpsError:
            # Skia could not resolve this outline: keep the WenKai glyph as drawn
            soft = path
            failed.append(gname)
        adv_w = hmtx.get(gname, (1000, 0))[0]
        final = _transform_path(soft, cfg, 0.5 * adv_w)
        new_glyphs[gname] = path_to_ttglyph(final)

    empty_prog = ttProgram.Program()
    for gname, g in new_glyphs.items():
        g.program = empty_prog
        glyf[gname] = g
        g.recalcBounds(glyf)
        adv_w = hmtx.get(gname, (1000, 0))[0]
        hmtx[gname] = (adv_w, getattr(g, "xMin", 0))

    for tbl in ("fpgm", "prep", "cvt "):
        if tbl in font:
            del font[tbl]
    gasp = newTable("gasp")
    gasp.gaspRange = {0xFFFF: 0x000A}
    font["gasp"] = gasp
    if failed:
        print(f"  [nib_kai] {len(failed)} glyph(s) kept un-nibbed (boolean op failure)")
    return len(new_glyphs)

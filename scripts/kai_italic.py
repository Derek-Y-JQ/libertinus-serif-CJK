"""
Humanist Kai Italic Companion Processor for Libertinus Serif CJK & Hybrid.

Harmonizes SIL OFL 1.1 LXGW WenKai (Light / Regular / Medium, 1000 UPM, full Pan-CJK
BMP + Ext-A + Kana + 11,172 Hangul) into the three italic weights of Libertinus Serif:
  - Italic          (400) <- LXGWWenKai-Light   + calibrated stroke warmth (+1.30u)
  - SemiboldItalic  (600) <- LXGWWenKai-Regular + calibrated stroke warmth (+1.55u)
  - BoldItalic      (700) <- LXGWWenKai-Medium  + calibrated stroke warmth (+0.75u)

Applies density-adaptive miter-clamped contour normal offset, optical body scale (0.955),
vertical baseline alignment (-6.0u around y=354), and locks vertical line metrics
(894 / -246 / 0) to Libertinus Serif so inline `\textit{}` / `<em>` transitions never
cause weight jumps or line-height jitter.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Set

import numpy as np
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables import _g_l_y_f, ttProgram

from scripts.morphology import classify_target_cjk_glyphs


@dataclass(frozen=True)
class KaiConfig:
    scale: float = 0.955
    pivot_y: float = 354.0
    shift_y: float = -6.0
    stroke_offset: float = 1.30


def _offset_and_transform_contour_np(
    pts_arr: np.ndarray,
    eff_offset: float,
    scale: float,
    pivot_x: float,
    pivot_y: float,
    shift_y: float,
) -> np.ndarray:
    """
    Vectorized miter-clamped outward normal offset + affine scale & baseline shift
    on a single TrueType control polygon (N x 2 float64).
    """
    n = len(pts_arr)
    if n < 3 or abs(eff_offset) < 0.05:
        out = np.empty_like(pts_arr)
        out[:, 0] = (pts_arr[:, 0] - pivot_x) * scale + pivot_x
        out[:, 1] = (pts_arr[:, 1] - pivot_y) * scale + pivot_y + shift_y
        return np.rint(out).astype(np.int32)

    # Forward edge vectors e_i = P_{(i+1)%n} - P_i
    nxt = np.roll(pts_arr, -1, axis=0)
    dx = nxt[:, 0] - pts_arr[:, 0]
    dy = nxt[:, 1] - pts_arr[:, 1]
    lengths = np.hypot(dx, dy)

    # Guard zero-length edges by inheriting previous valid tangent
    valid = lengths > 0.25
    if not np.any(valid):
        out = np.empty_like(pts_arr)
        out[:, 0] = (pts_arr[:, 0] - pivot_x) * scale + pivot_x
        out[:, 1] = (pts_arr[:, 1] - pivot_y) * scale + pivot_y + shift_y
        return np.rint(out).astype(np.int32)

    ux = np.where(valid, dx / np.where(valid, lengths, 1.0), 0.0)
    uy = np.where(valid, dy / np.where(valid, lengths, 1.0), 0.0)
    # Fill rare zero-length steps from neighbor
    if not np.all(valid):
        for idx in np.where(~valid)[0]:
            ux[idx] = ux[idx - 1]
            uy[idx] = uy[idx - 1]

    # Outward unit normal for CW TrueType outer contours (and into-hole for CCW counters): (-uy, +ux)
    nx_out = -uy
    ny_out = ux

    nx_prev = np.roll(nx_out, 1)
    ny_prev = np.roll(ny_out, 1)

    bx = nx_prev + nx_out
    by = ny_prev + ny_out
    blen = np.hypot(bx, by)
    b_valid = blen > 1e-4
    bx = np.where(b_valid, bx / np.where(b_valid, blen, 1.0), nx_out)
    by = np.where(b_valid, by / np.where(b_valid, blen, 1.0), ny_out)

    cos_half = np.maximum(0.55, bx * nx_out + by * ny_out)
    miter = np.minimum(1.32, 1.0 / cos_half)

    shifted_x = pts_arr[:, 0] + (eff_offset * miter) * bx
    shifted_y = pts_arr[:, 1] + (eff_offset * miter) * by

    out = np.empty_like(pts_arr)
    out[:, 0] = (shifted_x - pivot_x) * scale + pivot_x
    out[:, 1] = (shifted_y - pivot_y) * scale + pivot_y + shift_y
    return np.rint(out).astype(np.int32)


def process_kai_glyphs(
    font: TTFont,
    cfg: KaiConfig,
    glyph_filter: Set[str] | None = None,
) -> int:
    """
    Harmonize all CJK / Kana / Hangul / fullwidth Kai glyphs in-place.
    Vectorized with NumPy to process ~46,000 glyphs in a few seconds.
    """
    glyf = font["glyf"]
    hmtx = font["hmtx"].metrics
    targets = glyph_filter if glyph_filter is not None else classify_target_cjk_glyphs(font)
    empty_prog = ttProgram.Program()
    modified = 0

    for gname in targets:
        if gname not in glyf:
            continue
        g = glyf[gname]
        if g.numberOfContours == 0:
            continue

        adv_w = hmtx.get(gname, (1000, 0))[0]
        pivot_x = 0.5 * adv_w

        if g.isComposite():
            for comp in g.components:
                if hasattr(comp, "x") and hasattr(comp, "y") and not hasattr(comp, "transform"):
                    comp.x = int(round(comp.x * cfg.scale))
                    comp.y = int(round(comp.y * cfg.scale))
            g.program = empty_prog
            modified += 1
            continue

        coords = g.coordinates
        end_pts = g.endPtsOfContours
        total_pts = len(coords)
        if total_pts < 3:
            continue

        # Taper stroke_offset smoothly on ultra-dense multi-stroke glyphs (>150 pts)
        eff_offset = cfg.stroke_offset / (1.0 + max(0.0, total_pts - 150.0) / 200.0)

        arr = np.asarray(coords, dtype=np.float64)
        out_chunks = []
        start = 0
        for end in end_pts:
            sub_arr = arr[start : end + 1]
            start = end + 1
            out_chunks.append(
                _offset_and_transform_contour_np(
                    sub_arr, eff_offset, cfg.scale, pivot_x, cfg.pivot_y, cfg.shift_y
                )
            )

        merged_pts = np.vstack(out_chunks)
        g.coordinates = _g_l_y_f.GlyphCoordinates(merged_pts.tolist())
        g.program = empty_prog
        g.recalcBounds(glyf)
        hmtx[gname] = (adv_w, g.xMin)
        modified += 1

    for gname in targets:
        if gname in glyf and glyf[gname].isComposite():
            g = glyf[gname]
            g.recalcBounds(glyf)
            adv_w = hmtx.get(gname, (1000, 0))[0]
            hmtx[gname] = (adv_w, g.xMin)

    for tbl in ("fpgm", "prep", "cvt "):
        if tbl in font:
            del font[tbl]

    gasp = newTable("gasp")
    gasp.gaspRange = {0xFFFF: 0x000A}
    font["gasp"] = gasp
    return modified

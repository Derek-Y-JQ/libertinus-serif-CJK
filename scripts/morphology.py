"""
Humanist CJK Glyph Morphology Processor for Libertinus Serif CJK.

Transforms modern high-contrast, sharp-cornered CJK Songti/Mincho TrueType outlines
into a warmer, 19th-century book-serif companion harmonized with Libertinus Serif:
  1. Transitive CJK glyph classification across cmap + GSUB (locl, vert, variants),
     strictly excluding proportional Western glyphs and Box-Drawing characters.
  2. Contour canonicalization: strips zero-length cu2qu off-curve handles so sharp
     uroko tips are never masked, and expands implicit TrueType midpoints.
  3. Density-adaptive horizontal stroke warmth: gently thickens horizontal stroke
     edges to bridge modern Songti's razor-thin horizontals toward Libertinus Serif,
     automatically tapering down on dense multi-horizontal characters.
  4. De-Casteljau quadratic Bezier corner & uroko filleting: softens sharp outer
     beaks/uroko triangles (r_convex) and harsh inner 90-degree corners (r_concave)
     with G1-smooth quadratic arcs bounded strictly inside local corner triangles.
  5. Optical face scaling & vertical baseline alignment inside the 1000-UPM em-box,
     preserving standard fullwidth/halfwidth advance widths for TeX, Typst, and CSS.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, List, Set, Tuple

from fontTools.ttLib import TTFont
from fontTools.ttLib.tables import _g_l_y_f, ttProgram


@dataclass(frozen=True)
class MorphologyConfig:
    """Parameters governing CJK glyph harmonization with Libertinus Serif."""

    # Optical body scale around (advanceWidth / 2, pivot_y)
    scale: float = 0.915
    pivot_y: float = 380.0
    # Vertical optical baseline shift (in 1000-UPM font units, after scaling)
    shift_y: float = -28.0
    # Exact horizontal-stroke thickening (font units): Minkowski sum with a vertical
    # segment, so horizontals gain this much while vertical stem widths are unchanged.
    horiz_gain: float = 10.0
    # Convex corner / beak fillet radius (font units before scaling)
    r_convex: float = 14.0
    # Concave fillet radius: brackets every stem/stroke junction like Libertinus serifs
    r_concave: float = 16.0
    # Minimum turning angle (degrees) to treat an on-curve vertex as a corner
    min_corner_deg: float = 22.0
    # Maximum fraction of an adjacent segment arm that a corner fillet may consume
    max_arm_frac: float = 0.40
    # Uroko (triangular end-of-horizontal beak) size factor, 1.0 = Source Han size
    uroko_scale: float = 0.6
    # Slanted pen entry at the left end of horizontals, as a fraction of stroke height
    # (top-left corner pushed left, bottom-left corner pulled right)
    entry_slant: float = 0.45


def is_cjk_target_codepoint(cp: int) -> bool:
    """Return True if Unicode codepoint belongs to CJK ideographs, kana, hangul, or CJK symbols."""
    # Never touch Box Drawing, Block Elements, or Geometric Shapes used for TUI alignment
    if 0x2500 <= cp <= 0x25FF:
        return False
    return (
        (0x1100 <= cp <= 0x11FF)      # Hangul Jamo
        or (0x2E80 <= cp <= 0x33FF)   # CJK Radicals, Kangxi, Symbols & Punct, Kana, Bopomofo, Enclosed
        or (0x3400 <= cp <= 0x4DBF)   # CJK Unified Ideographs Ext A
        or (0x4E00 <= cp <= 0x9FFF)   # CJK Unified Ideographs
        or (0xA960 <= cp <= 0xA97F)   # Hangul Jamo Ext-A
        or (0xAC00 <= cp <= 0xD7FF)   # Hangul Syllables & Jamo Ext-B
        or (0xF900 <= cp <= 0xFAFF)   # CJK Compatibility Ideographs
        or (0xFE10 <= cp <= 0xFE1F)   # Vertical Forms
        or (0xFE30 <= cp <= 0xFE6F)   # CJK Compatibility Forms & Small Form Variants
        or (0xFF01 <= cp <= 0xFF60)   # Fullwidth ASCII & Punctuation
        or (0xFFE0 <= cp <= 0xFFEE)   # Fullwidth Symbol Variants
        or (0x1B000 <= cp <= 0x1B16F) # Kana Supplement / Extended
        or (0x20000 <= cp <= 0x323AF) # CJK Unified Ideographs Ext B..H
        or (0xE0100 <= cp <= 0xE01EF) # IVS selectors
    )


def is_excluded_codepoint(cp: int) -> bool:
    """Codepoints that must NEVER undergo CJK body scaling/shifting."""
    if cp < 0x1100:
        return True  # Latin, Greek, Cyrillic, general Western scripts
    if 0x2500 <= cp <= 0x259F:
        return True  # Box Drawing & Block Elements
    return False


def collect_gsub_pairs(font: TTFont) -> List[Tuple[str, str]]:
    """Extract directed (input_glyph -> output_glyph) pairs across GSUB lookups."""
    pairs: List[Tuple[str, str]] = []
    if "GSUB" not in font or not font["GSUB"].table.LookupList:
        return pairs

    def visit_subtable(st) -> None:
        lt = getattr(st, "LookupType", None)
        # Unwrap ExtensionSubst (type 7)
        if hasattr(st, "ExtSubTable"):
            visit_subtable(st.ExtSubTable)
            return
        if hasattr(st, "mapping") and isinstance(st.mapping, dict):
            for k, v in st.mapping.items():
                if isinstance(v, str):
                    pairs.append((k, v))
                elif isinstance(v, (list, tuple)):
                    for item in v:
                        if isinstance(item, str):
                            pairs.append((k, item))
        if hasattr(st, "alternates") and isinstance(st.alternates, dict):
            for k, vals in st.alternates.items():
                for v in vals:
                    pairs.append((k, v))

    for lookup in font["GSUB"].table.LookupList.Lookup:
        for st in lookup.SubTable:
            visit_subtable(st)
    return pairs


def classify_target_cjk_glyphs(font: TTFont) -> Set[str]:
    """
    Identify all CJK glyphs (including unencoded Pan-CJK locl/vert/variant glyphs)
    that should receive CJK humanist harmonization.
    """
    cmap = font.getBestCmap() or {}
    cjk_seeds: Set[str] = set()
    excluded: Set[str] = {".notdef", ".null", "nonmarkingreturn", "space"}

    for cp, gname in cmap.items():
        if is_excluded_codepoint(cp):
            excluded.add(gname)
        elif is_cjk_target_codepoint(cp):
            cjk_seeds.add(gname)

    # Propagate through GSUB (so JP/TC/HK/KR locl variants & vertical forms match identically)
    pairs = collect_gsub_pairs(font)
    adj: dict[str, List[str]] = {}
    for src, dst in pairs:
        adj.setdefault(src, []).append(dst)

    # Propagate exclusions first for box-drawing / strictly proportional Latin
    hmtx = font["hmtx"].metrics
    target: Set[str] = set(cjk_seeds)
    queue = list(cjk_seeds)
    while queue:
        cur = queue.pop()
        for nxt in adj.get(cur, ()):
            if nxt not in target and nxt not in excluded:
                # Guard against fwid->pwid mapping into proportional Latin
                w = hmtx.get(nxt, (1000, 0))[0]
                if w in (1000, 500) or (900 <= w <= 1000) or nxt in cjk_seeds:
                    target.add(nxt)
                    queue.append(nxt)

    # Also include any unencoded CID/glyphs in Source Han Serif with width == 1000
    # that were not reachable from Western cmap (e.g. unencoded Adobe-Japan1/CNS1/GB1/KR kanji)
    western_reachable = set(excluded)
    w_queue = list(excluded)
    while w_queue:
        cur = w_queue.pop()
        for nxt in adj.get(cur, ()):
            if nxt not in western_reachable and nxt not in cjk_seeds:
                western_reachable.add(nxt)
                w_queue.append(nxt)

    for gname in font.getGlyphOrder():
        if gname in target or gname in western_reachable:
            continue
        w = hmtx.get(gname, (0, 0))[0]
        if w == 1000:
            target.add(gname)

    return target


# ---------------------------------------------------------------------------
# Contour Canonicalization & Geometry Transformation
# ---------------------------------------------------------------------------

Segment = Tuple[Tuple[float, float], Tuple[float, float] | None, Tuple[float, float]]


def canonicalize_contour(
    pts: List[Tuple[float, float]], flags: List[int]
) -> List[Segment]:
    """
    Convert a raw TrueType contour into an ordered cycle of explicit segments:
      (P_start, Q_ctrl_or_None, P_end)
    while removing zero-length / sub-unit duplicate handles produced by cu2qu
    (which otherwise mask sharp uroko corners).
    """
    n = len(pts)
    if n < 3:
        return []

    # 1. Clean degenerate adjacent points: if an off-curve point sits on top of
    #    an adjacent on-curve point (dist < 1.0), drop the redundant off-curve point.
    cleaned_pts: List[Tuple[float, float]] = []
    cleaned_on: List[bool] = []

    for i in range(n):
        p = (float(pts[i][0]), float(pts[i][1]))
        on = bool(flags[i] & 1)
        if cleaned_pts:
            prev_p = cleaned_pts[-1]
            prev_on = cleaned_on[-1]
            dx = p[0] - prev_p[0]
            dy = p[1] - prev_p[1]
            if dx * dx + dy * dy < 1.0:
                if on and not prev_on:
                    # Replace previous zero-offset off-curve with this explicit on-curve
                    cleaned_pts[-1] = p
                    cleaned_on[-1] = True
                # Otherwise skip duplicate point
                continue
        cleaned_pts.append(p)
        cleaned_on.append(on)

    # Wrap-around duplicate check
    while len(cleaned_pts) >= 3:
        p0, p_last = cleaned_pts[0], cleaned_pts[-1]
        dx, dy = p0[0] - p_last[0], p0[1] - p_last[1]
        if dx * dx + dy * dy < 1.0:
            if cleaned_on[-1] and not cleaned_on[0]:
                cleaned_pts[0] = p_last
                cleaned_on[0] = True
            cleaned_pts.pop()
            cleaned_on.pop()
        else:
            break

    m = len(cleaned_pts)
    if m < 3:
        return []

    # 2. Ensure contour starts at an explicit on-curve point (insert implicit midpoint if all off-curve)
    if not any(cleaned_on):
        mid = (
            0.5 * (cleaned_pts[-1][0] + cleaned_pts[0][0]),
            0.5 * (cleaned_pts[-1][1] + cleaned_pts[0][1]),
        )
        exp_pts = [mid]
        exp_on = [True]
        start_idx = 0
    else:
        first_on = cleaned_on.index(True)
        cleaned_pts = cleaned_pts[first_on:] + cleaned_pts[:first_on]
        cleaned_on = cleaned_on[first_on:] + cleaned_on[:first_on]
        exp_pts = []
        exp_on = []
        start_idx = 0

    # 3. Expand consecutive off-curve points by inserting implicit TrueType midpoints
    for i in range(start_idx, m):
        p = cleaned_pts[i]
        on = cleaned_on[i]
        if exp_pts and (not exp_on[-1]) and (not on):
            mid = (0.5 * (exp_pts[-1][0] + p[0]), 0.5 * (exp_pts[-1][1] + p[1]))
            exp_pts.append(mid)
            exp_on.append(True)
        exp_pts.append(p)
        exp_on.append(on)

    # Check wrap-around between last point and exp_pts[0] (which is on-curve)
    # Build elementary segments
    segments: List[Segment] = []
    k = 0
    total = len(exp_pts)
    while k < total:
        # exp_on[k] is guaranteed True
        p_start = exp_pts[k]
        nxt = (k + 1) % total
        if exp_on[nxt]:
            segments.append((p_start, None, exp_pts[nxt]))
            k += 1
        else:
            q_ctrl = exp_pts[nxt]
            end_idx = (k + 2) % total
            segments.append((p_start, q_ctrl, exp_pts[end_idx]))
            k += 2

    return segments


def soften_contour_corners(
    segs: List[Segment],
    r_convex: float,
    r_concave: float,
    cos_threshold: float,
    max_arm_frac: float,
) -> List[Segment]:
    """
    Fillet sharp on-curve corners into G1-smooth quadratic Bezier arcs using
    exact de Casteljau / polar blossom subdivision.
    """
    n = len(segs)
    if n < 2:
        return segs

    # Signed shoelace area of on-curve polygon to confirm winding (TrueType outer = CW => area < 0)
    area2 = 0.0
    for i in range(n):
        x0, y0 = segs[i][0]
        x1, y1 = segs[i][2]
        area2 += x0 * y1 - x1 * y0
    # Note: In standard Y-up coordinates, CW contour has area2 < 0, and turning right (cross < 0)
    # is a convex outer corner; for a CCW inner hole (area2 > 0), turning right (cross < 0)
    # protrudes INTO the ink/hole boundary in the same consistent local sense.

    tau_end_prev = [0.0] * n   # trim at end of segs[i-1] (approaching vertex i)
    tau_start_cur = [0.0] * n  # trim at start of segs[i] (leaving vertex i)
    fillet_active = [False] * n

    for i in range(n):
        prev_p0, prev_q, p_v = segs[i - 1]
        _pv2, cur_q, next_p1 = segs[i]

        in_anchor = prev_q if prev_q is not None else prev_p0
        out_anchor = cur_q if cur_q is not None else next_p1

        vin_x = p_v[0] - in_anchor[0]
        vin_y = p_v[1] - in_anchor[1]
        lin = math.hypot(vin_x, vin_y)

        vout_x = out_anchor[0] - p_v[0]
        vout_y = out_anchor[1] - p_v[1]
        lout = math.hypot(vout_x, vout_y)

        if lin < 1.5 or lout < 1.5:
            continue

        ux_in, uy_in = vin_x / lin, vin_y / lin
        ux_out, uy_out = vout_x / lout, vout_y / lout

        cos_ang = max(-1.0, min(1.0, ux_in * ux_out + uy_in * uy_out))
        if cos_ang > cos_threshold:
            continue  # Already smooth

        cross = ux_in * uy_out - uy_in * ux_out
        is_convex = cross < 0.0
        r_base = r_convex if is_convex else r_concave
        if r_base <= 0.2:
            continue

        # Scale radius gently with sharpness: 90-deg corner -> sin(45)=0.71, 150-deg spike -> sin(75)=0.97
        sharpness = math.sqrt(max(0.0, 0.5 * (1.0 - cos_ang)))
        r = r_base * (0.50 + 0.75 * sharpness)

        # For a quadratic Bezier B(t), |B'(0)| = 2|Q - P0|, so physical arc trim for parameter u is ~2*u*leg
        phys_cap_in = (2.0 * lin if prev_q is not None else lin) * max_arm_frac
        phys_cap_out = (2.0 * lout if cur_q is not None else lout) * max_arm_frac

        d_in = min(r, phys_cap_in)
        d_out = min(r, phys_cap_out)
        # Keep corner fillet symmetric so unequal segment lengths don't skew the rounded cap
        d_sym_in = min(d_in, 1.45 * d_out)
        d_sym_out = min(d_out, 1.45 * d_in)
        if d_sym_in < 0.9 or d_sym_out < 0.9:
            continue

        t_in = d_sym_in / (2.0 * lin if prev_q is not None else lin)
        t_out = d_sym_out / (2.0 * lout if cur_q is not None else lout)
        t_in = min(max_arm_frac, t_in)
        t_out = min(max_arm_frac, t_out)

        tau_end_prev[i] = t_in
        tau_start_cur[i] = t_out
        fillet_active[i] = True

    # Trim each segment [u0, u1] via exact de Casteljau blossom, and record endpoint tangent anchors
    trimmed_segs: List[Segment] = []
    start_tangents: List[Tuple[float, float]] = []
    end_tangents: List[Tuple[float, float]] = []

    for i in range(n):
        p0, q, p1 = segs[i]
        u0 = tau_start_cur[i]
        v1 = tau_end_prev[(i + 1) % n]
        u1 = 1.0 - v1

        if q is None:
            a = ((1.0 - u0) * p0[0] + u0 * p1[0], (1.0 - u0) * p0[1] + u0 * p1[1])
            b = ((1.0 - u1) * p0[0] + u1 * p1[0], (1.0 - u1) * p0[1] + u1 * p1[1])
            trimmed_segs.append((a, None, b))
            start_tangents.append(p0)
            end_tangents.append(p1)
        else:
            mu0 = 1.0 - u0
            mu1 = 1.0 - u1
            a = (
                mu0 * mu0 * p0[0] + 2.0 * u0 * mu0 * q[0] + u0 * u0 * p1[0],
                mu0 * mu0 * p0[1] + 2.0 * u0 * mu0 * q[1] + u0 * u0 * p1[1],
            )
            b = (
                mu1 * mu1 * p0[0] + 2.0 * u1 * mu1 * q[0] + u1 * u1 * p1[0],
                mu1 * mu1 * p0[1] + 2.0 * u1 * mu1 * q[1] + u1 * u1 * p1[1],
            )
            w_q = mu0 * u1 + u0 * mu1
            q_mid = (
                mu0 * mu1 * p0[0] + w_q * q[0] + u0 * u1 * p1[0],
                mu0 * mu1 * p0[1] + w_q * q[1] + u0 * u1 * p1[1],
            )
            trimmed_segs.append((a, q_mid, b))
            # Blossom tangent anchors b(u0, 0) and b(u1, 1)
            c_start = (mu0 * p0[0] + u0 * q[0], mu0 * p0[1] + u0 * q[1])
            c_end = (mu1 * q[0] + u1 * p1[0], mu1 * q[1] + u1 * p1[1])
            start_tangents.append(c_start)
            end_tangents.append(c_end)

    # Assemble final cycle with quadratic fillets inserted at active corners
    out: List[Segment] = []
    for i in range(n):
        if fillet_active[i]:
            b_prev = trimmed_segs[i - 1][2]
            a_cur = trimmed_segs[i][0]
            c_in = end_tangents[i - 1]
            c_out = start_tangents[i]
            # Midpoint of blossom tangent anchors sits strictly inside local corner hull
            q_fillet = (0.5 * (c_in[0] + c_out[0]), 0.5 * (c_in[1] + c_out[1]))
            out.append((b_prev, q_fillet, a_cur))
        out.append(trimmed_segs[i])

    return out


# ---------------------------------------------------------------------------
# Structural stroke reshaping (operates on raw Source Han Serif outlines)
# ---------------------------------------------------------------------------


def _is_hline(seg: Segment, direction: int, min_len: float = 40.0) -> bool:
    p0, q, p1 = seg
    if q is not None:
        return False
    dx = p1[0] - p0[0]
    dy = p1[1] - p0[1]
    return dx * direction > min_len and abs(dy) <= 0.12 * abs(dx)


def _map_points(seg: Segment, fn) -> Segment:
    p0, q, p1 = seg
    return (fn(p0), fn(q) if q is not None else None, fn(p1))


def reshape_horizontal_strokes(
    segs: List[Segment], uroko_scale: float, entry_slant: float
) -> List[Segment]:
    """
    Make Source Han Serif horizontals read like Libertinus strokes:
      * shrink the uroko (the triangular beak at the right end of a horizontal)
        towards the stroke end, so it becomes a small bracketed terminal;
      * slant the left end into a pen-entry wedge.
    Both edits are local to a single horizontal stroke and are skipped whenever the
    expected outline pattern (flat top edge going right, flat bottom edge going left)
    is not found, so non-horizontal strokes are untouched.
    """
    n = len(segs)
    if n < 4:
        return segs
    segs = list(segs)

    # --- Uroko: top edge (+x) -> rising beak -> ... -> bottom edge (-x)
    if uroko_scale < 0.999:
        i = 0
        while i < n:
            top = segs[i - 1]
            rise = segs[i]
            a = rise[0]
            peak = rise[2]
            if (
                _is_hline(top, +1)
                and rise[1] is None
                and 10.0 <= peak[1] - a[1] <= 120.0
                and 5.0 <= peak[0] - a[0] <= 140.0
            ):
                # walk forward to the bottom edge
                j, steps = i + 1, 0
                while steps < 7 and not _is_hline(segs[j % n], -1):
                    j += 1
                    steps += 1
                bottom = segs[j % n]
                if steps < 7 and _is_hline(bottom, -1):
                    b = bottom[0]
                    thick = a[1] - b[1]
                    region = [segs[k % n] for k in range(i, j)]
                    xs = [pt[0] for sg in region for pt in (sg[0], sg[1], sg[2]) if pt is not None]
                    xr = max(xs)
                    if 8.0 <= thick <= 90.0 and min(xs) >= a[0] - 2.0 and xr - b[0] < 80.0:
                        s_ = uroko_scale

                        def fn(pt, a=a, xr=xr, s_=s_):
                            x = xr - (xr - pt[0]) * s_
                            y = a[1] + (pt[1] - a[1]) * s_ if pt[1] > a[1] else pt[1]
                            return (x, y)

                        new_a = fn(a)
                        p0t, qt, _ = top
                        segs[(i - 1) % n] = (p0t, qt, new_a)
                        for k in range(i, j):
                            sg = segs[k % n]
                            if k == i:
                                segs[k % n] = (new_a, None, fn(sg[2]))
                            else:
                                segs[k % n] = _map_points(sg, fn)
                        # last region segment must still end exactly at b
                        lp0, lq, _ = segs[(j - 1) % n]
                        segs[(j - 1) % n] = (lp0, lq, b)
                        i = j
                        continue
            i += 1

    # --- Entry wedge: bottom edge (-x) -> short left side -> top edge (+x)
    if entry_slant > 0.0:
        for i in range(n):
            bottom = segs[i - 1]
            side = segs[i]
            top = segs[(i + 1) % n]
            if not (_is_hline(bottom, -1) and _is_hline(top, +1)):
                continue
            bl, q, tl = side
            if q is not None:
                continue
            h = tl[1] - bl[1]
            if not (8.0 <= h <= 90.0 and abs(tl[0] - bl[0]) <= 0.8 * h):
                continue
            new_tl = (tl[0] - entry_slant * h, tl[1])
            new_bl = (bl[0] + 0.5 * entry_slant * h, bl[1])
            segs[i - 1] = (bottom[0], None, new_bl)
            segs[i] = (new_bl, None, new_tl)
            segs[(i + 1) % n] = (new_tl, None, top[2])
    return segs


def _harmonize_glyph_path(path, cfg: "MorphologyConfig", cos_thresh: float):
    """Reshape strokes, thicken horizontals, then fillet corners and bracket joins."""
    from scripts import stroke_ops as so

    original = so.path_to_segments(path)
    n_ref = so.contour_count(so.clockwise(path))
    contours = [
        reshape_horizontal_strokes(segs, cfg.uroko_scale, cfg.entry_slant) for segs in original
    ]
    shaped = so.clockwise(so.segments_to_path(contours))
    # A reshaped stroke end may touch a neighbouring stroke (or open a sliver). Revert
    # reshaped contours one at a time until the topology matches the source glyph.
    changed = [k for k in range(len(contours)) if contours[k] != original[k]]
    while so.contour_count(shaped) != n_ref and changed:
        k = changed.pop()
        contours[k] = original[k]
        shaped = so.clockwise(so.segments_to_path(contours))

    # Density-adaptive horizontal gain: dense glyphs (書, 量, 鬱) get less, and the
    # gain is halved again if any counter would close up.
    horiz_span = 0.0
    for segs in so.path_to_segments(shaped):
        for p0, _q, p1 in segs:
            dx, dy = abs(p1[0] - p0[0]), abs(p1[1] - p0[1])
            if dx > 60.0 and dx > 2.2 * dy:
                horiz_span += dx
    est_h_strokes = max(1.0, horiz_span / 1600.0)
    gain = cfg.horiz_gain / (1.0 + 0.07 * max(0.0, est_h_strokes - 4.0))
    # Strokes that nearly touch may merge (harmless at text size), but no counter may
    # close up; pin-hole counters enclosed by the thickening are filled.
    holes_ref = so.hole_count(shaped)
    thick = shaped
    while gain >= 1.0:
        cand = so.drop_specks(so.clockwise(so.minkowski_segment(shaped, 0.0, gain)), 120.0)
        if so.hole_count(cand) >= holes_ref:
            thick = cand
            break
        gain *= 0.5

    soft = [
        soften_contour_corners(segs, cfg.r_convex, cfg.r_concave, cos_thresh, cfg.max_arm_frac)
        for segs in so.path_to_segments(thick)
    ]
    return so.segments_to_path(soft)


def process_cjk_glyphs(
    font: TTFont,
    cfg: MorphologyConfig,
    glyph_filter: Set[str] | None = None,
) -> int:
    """
    Apply the Libertinus-harmonized Songti transformation in-place to target glyphs.
    Returns the number of modified glyphs.
    """
    from scripts import stroke_ops as so

    glyf = font["glyf"]
    hmtx = font["hmtx"].metrics
    gs = font.getGlyphSet()
    targets = glyph_filter if glyph_filter is not None else classify_target_cjk_glyphs(font)
    cos_thresh = math.cos(math.radians(cfg.min_corner_deg))
    s = cfg.scale

    # Build every new outline from the untouched glyph set first (composites are
    # decomposed so no base glyph is transformed twice).
    new_glyphs = {}
    failed = []
    for gname in targets:
        if gname not in glyf or glyf[gname].numberOfContours == 0:
            continue
        try:
            path = so.glyph_to_path(gs, gname)
        except Exception as exc:  # unreadable source glyph: leave it untouched
            print(f"  [morphology] cannot draw {gname}: {exc!r}")
            continue
        if not list(path.contours):
            continue
        try:
            out = _harmonize_glyph_path(path, cfg, cos_thresh)
        except Exception:  # pathops.PathOpsError: keep the source outline for this glyph
            out = path
            failed.append(gname)
        adv_w = hmtx.get(gname, (1000, 0))[0]
        pivot_x = 0.5 * adv_w
        out = out.transform(s, 0, 0, s, pivot_x * (1 - s), cfg.pivot_y * (1 - s) + cfg.shift_y)
        new_glyphs[gname] = so.path_to_ttglyph(out)

    empty_prog = ttProgram.Program()
    for gname, g in new_glyphs.items():
        g.program = empty_prog
        glyf[gname] = g
        g.recalcBounds(glyf)
        adv_w = hmtx.get(gname, (1000, 0))[0]
        hmtx[gname] = (adv_w, getattr(g, "xMin", 0))
    modified = len(new_glyphs)
    if failed:
        print(f"  [morphology] {len(failed)} glyph(s) kept unreshaped (boolean op failure)")

    # Strip font-wide hinting bytecode tables if present and configure modern symmetric anti-aliasing gasp
    for tbl in ("fpgm", "prep", "cvt "):
        if tbl in font:
            del font[tbl]

    from fontTools.ttLib import newTable
    gasp = newTable("gasp")
    gasp.gaspRange = {0xFFFF: 0x000A}  # Symmetric smoothing + grayscale (crisp book rendering on Win/Linux/Web)
    font["gasp"] = gasp

    return modified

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
    # Horizontal stroke half-edge expansion (adds up to ~2 * horiz_warmth to simple horizontals)
    horiz_warmth: float = 1.65
    # Convex corner / uroko fillet radius (font units before scaling)
    r_convex: float = 8.5
    # Concave inner-corner micro-fillet radius (font units before scaling)
    r_concave: float = 2.8
    # Minimum turning angle (degrees) to treat an on-curve vertex as a corner
    min_corner_deg: float = 22.0
    # Maximum fraction of an adjacent segment arm that a corner fillet may consume
    max_arm_frac: float = 0.36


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


def apply_horizontal_warmth(
    contours: List[List[Segment]], base_warmth: float
) -> List[List[Segment]]:
    """
    Gently thicken horizontal edges to reduce modern Songti's extreme stroke contrast.
    Automatically tapers down on dense multi-horizontal glyphs (e.g. 書, 量, 鬱)
    so counters remain open and breathable.
    """
    if base_warmth <= 0.0:
        return contours

    # Estimate horizontal edge density in this glyph
    horiz_span = 0.0
    for segs in contours:
        for p0, _q, p1 in segs:
            dx = abs(p1[0] - p0[0])
            dy = abs(p1[1] - p0[1])
            if dx > 60.0 and dx > 2.2 * dy:
                horiz_span += dx

    # Simple char like '一' or '十' has horiz_span ~ 1700 (top+bottom of 1 stroke).
    # Dense char like '書' (8+ horizontals) has horiz_span ~ 10000+.
    est_h_strokes = max(1.0, horiz_span / 1600.0)
    # Taper smoothly: full warmth for 1-3 horizontals, ~45% for 8 horizontals, ~25% for 14+
    effective_warmth = base_warmth / (1.0 + 0.18 * max(0.0, est_h_strokes - 2.0))
    if effective_warmth < 0.15:
        return contours

    warmed: List[List[Segment]] = []
    for segs in contours:
        n = len(segs)
        if n < 2:
            warmed.append(segs)
            continue

        # Compute per-vertex vertical shift from adjacent horizontal tangent tendency.
        # In CW outer contours (and CCW inner holes!), top edge runs +x (shift +y)
        # and bottom edge runs -x (shift -y): dy = warmth * tx * |tx|.
        v_shifts: List[float] = []
        for i in range(n):
            prev_p0, prev_q, p_cur = segs[i - 1]
            _p_cur2, cur_q, next_p1 = segs[i]

            vin_x = p_cur[0] - (prev_q[0] if prev_q is not None else prev_p0[0])
            vin_y = p_cur[1] - (prev_q[1] if prev_q is not None else prev_p0[1])
            lin = math.hypot(vin_x, vin_y) or 1.0

            vout_x = (cur_q[0] if cur_q is not None else next_p1[0]) - p_cur[0]
            vout_y = (cur_q[1] if cur_q is not None else next_p1[1]) - p_cur[1]
            lout = math.hypot(vout_x, vout_y) or 1.0

            tx_in = vin_x / lin
            tx_out = vout_x / lout
            # Pick dominant horizontal influence if vertex bounds a horizontal run
            dy_in = tx_in * abs(tx_in)
            dy_out = tx_out * abs(tx_out)
            if abs(dy_in) >= abs(dy_out):
                dy = effective_warmth * dy_in
            else:
                dy = effective_warmth * dy_out
            v_shifts.append(dy)

        new_segs: List[Segment] = []
        for i in range(n):
            p0, q, p1 = segs[i]
            dy0 = v_shifts[i]
            dy1 = v_shifts[(i + 1) % n]
            np0 = (p0[0], p0[1] + dy0)
            np1 = (p1[0], p1[1] + dy1)
            if q is None:
                nq = None
            else:
                # Shift control point along chord tangent
                cdx = p1[0] - p0[0]
                cdy = p1[1] - p0[1]
                clen = math.hypot(cdx, cdy) or 1.0
                ctx = cdx / clen
                dq = effective_warmth * ctx * abs(ctx)
                nq = (q[0], q[1] + 0.5 * (dy0 + dy1) * 0.5 + 0.5 * dq)
            new_segs.append((np0, nq, np1))
        warmed.append(new_segs)

    return warmed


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


def encode_truetype_contours(
    contours: List[List[Segment]],
    scale: float,
    pivot_x: float,
    pivot_y: float,
    shift_y: float,
) -> Tuple[_g_l_y_f.GlyphCoordinates, List[int], bytearray]:
    """
    Encode canonical segments back into compact TrueType glyf coordinates, endPts, and flags
    (collapsing implicit midpoints between consecutive off-curve points when exact,
    and applying affine scale + vertical baseline shift).
    """
    all_pts: List[Tuple[int, int]] = []
    all_flags = bytearray()
    end_pts: List[int] = []

    def xform(pt: Tuple[float, float]) -> Tuple[int, int]:
        x = (pt[0] - pivot_x) * scale + pivot_x
        y = (pt[1] - pivot_y) * scale + pivot_y + shift_y
        return (int(round(x)), int(round(y)))

    for segs in contours:
        if not segs:
            continue
        m = len(segs)
        # Pre-transform points and omit TrueType implicit on-curve midpoints between consecutive quads
        x_p0 = [xform(s[0]) for s in segs]
        x_q = [xform(s[1]) if s[1] is not None else None for s in segs]

        c_pts: List[Tuple[int, int]] = []
        c_flags: List[int] = []
        for idx in range(m):
            tp0 = x_p0[idx]
            prev_q = x_q[(idx - 1) % m]
            cur_q = x_q[idx]
            # If surrounded by two off-curve points and tp0 is within 1 unit of their midpoint, omit tp0
            omit_on = False
            if prev_q is not None and cur_q is not None:
                mx = 0.5 * (prev_q[0] + cur_q[0])
                my = 0.5 * (prev_q[1] + cur_q[1])
                if abs(tp0[0] - mx) <= 1.0 and abs(tp0[1] - my) <= 1.0:
                    omit_on = True
            if not omit_on:
                if not c_pts or c_pts[-1] != tp0 or c_flags[-1] != 1:
                    c_pts.append(tp0)
                    c_flags.append(1)
            if cur_q is not None:
                c_pts.append(cur_q)
                c_flags.append(0)
        if len(c_pts) >= 3:
            all_pts.extend(c_pts)
            all_flags.extend(c_flags)
            end_pts.append(len(all_pts) - 1)

    return _g_l_y_f.GlyphCoordinates(all_pts), end_pts, all_flags


def process_cjk_glyphs(
    font: TTFont,
    cfg: MorphologyConfig,
    glyph_filter: Set[str] | None = None,
) -> int:
    """
    Apply humanist CJK morphology transformation in-place to target glyphs in `font`.
    Returns the number of modified glyphs.
    """
    glyf = font["glyf"]
    hmtx = font["hmtx"].metrics
    targets = glyph_filter if glyph_filter is not None else classify_target_cjk_glyphs(font)
    cos_thresh = math.cos(math.radians(cfg.min_corner_deg))

    modified = 0
    empty_prog = ttProgram.Program()

    for gname in targets:
        if gname not in glyf:
            continue
        g = glyf[gname]
        if g.numberOfContours == 0:
            continue

        adv_w = hmtx.get(gname, (1000, 0))[0]
        pivot_x = 0.5 * adv_w

        if g.isComposite():
            # Scale pure-translation component offsets consistently; components themselves are transformed
            for comp in g.components:
                if hasattr(comp, "x") and hasattr(comp, "y"):
                    if not hasattr(comp, "transform"):
                        comp.x = int(round(comp.x * cfg.scale))
                        comp.y = int(round(comp.y * cfg.scale))
            g.program = empty_prog
            modified += 1
            continue

        # Extract raw contours
        coords = g.coordinates
        end_pts = g.endPtsOfContours
        flags = g.flags

        raw_contours: List[List[Segment]] = []
        start = 0
        for end in end_pts:
            c_pts = coords[start : end + 1]
            c_flg = flags[start : end + 1]
            start = end + 1
            segs = canonicalize_contour(c_pts, c_flg)
            if segs:
                raw_contours.append(segs)

        if not raw_contours:
            continue

        # 1. Density-adaptive horizontal stroke warmth
        warm_contours = apply_horizontal_warmth(raw_contours, cfg.horiz_warmth)

        # 2. De-Casteljau quadratic corner & uroko filleting
        soft_contours = [
            soften_contour_corners(
                segs, cfg.r_convex, cfg.r_concave, cos_thresh, cfg.max_arm_frac
            )
            for segs in warm_contours
        ]

        # 3. Optical face scaling & vertical baseline alignment
        new_coords, new_ends, new_flags = encode_truetype_contours(
            soft_contours, cfg.scale, pivot_x, cfg.pivot_y, cfg.shift_y
        )
        if not new_ends:
            continue

        g.coordinates = new_coords
        g.endPtsOfContours = new_ends
        g.flags = new_flags
        g.numberOfContours = len(new_ends)
        g.program = empty_prog
        g.recalcBounds(glyf)
        # Update LSB in hmtx to match new xMin
        hmtx[gname] = (adv_w, g.xMin)
        modified += 1

    # Recalculate composite bounds after all simple components are updated
    for gname in targets:
        if gname in glyf and glyf[gname].isComposite():
            g = glyf[gname]
            g.recalcBounds(glyf)
            adv_w = hmtx.get(gname, (1000, 0))[0]
            hmtx[gname] = (adv_w, g.xMin)

    # Strip font-wide hinting bytecode tables if present and configure modern symmetric anti-aliasing gasp
    for tbl in ("fpgm", "prep", "cvt "):
        if tbl in font:
            del font[tbl]

    from fontTools.ttLib import newTable
    gasp = newTable("gasp")
    # 0x000F = GASP_GRIDFIT | GASP_DOGRAY | GASP_SYMMETRIC_GRIDFIT | GASP_SYMMETRIC_SMOOTHING
    gasp.gaspRange = {0xFFFF: 0x000A}  # Symmetric smoothing + grayscale (crisp book rendering on Win/Linux/Web)
    font["gasp"] = gasp

    return modified

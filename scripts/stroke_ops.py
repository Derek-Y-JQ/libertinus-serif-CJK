"""
Outline-level stroke operations shared by the upright Songti and the broad-nib Kai pipelines.

All operations work on exact quadratic TrueType outlines through skia-pathops boolean
operations, so curves stay curves and results are overlap-free:

  * ``minkowski_segment``: Minkowski sum of a glyph with a line segment (a "pen" of
    zero width and length ``|v|``). With a vertical segment this thickens horizontal
    strokes by exactly ``|v|`` while leaving vertical stem widths untouched; with an
    oblique segment it simulates a broad-nib pen.
  * ``erode``: inward offset by a round pen (shape minus its stroked boundary band).
"""

from __future__ import annotations

import math
from typing import List, Optional, Sequence, Tuple

import pathops
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.ttGlyphPen import TTGlyphPen

Pt = Tuple[float, float]
Seg = Tuple[Pt, Optional[Pt], Pt]  # (start, quad control or None, end)


# ---------------------------------------------------------------------------
# Conversions
# ---------------------------------------------------------------------------


def glyph_to_path(glyph_set, gname: str) -> pathops.Path:
    path = pathops.Path()
    glyph_set[gname].draw(path.getPen(glyphSet=glyph_set))
    return path


def path_to_segments(path: pathops.Path) -> List[List[Seg]]:
    """Split a pathops path into closed contours of line / quadratic segments."""
    contours: List[List[Seg]] = []
    cur: List[Seg] = []
    start: Optional[Pt] = None
    last: Optional[Pt] = None
    for verb, pts in path.segments:
        if verb == "moveTo":
            start = last = tuple(pts[0])
            cur = []
        elif verb == "lineTo":
            p = tuple(pts[0])
            if p != last:
                cur.append((last, None, p))
            last = p
        elif verb == "qCurveTo" and pts[-1] is None:
            # closed contour made only of off-curve points (TrueType implied on-curves)
            offs = [tuple(p) for p in pts[:-1]]
            m = len(offs)
            ons = [
                (0.5 * (offs[k][0] + offs[(k + 1) % m][0]), 0.5 * (offs[k][1] + offs[(k + 1) % m][1]))
                for k in range(m)
            ]
            cur = [(ons[k - 1], offs[k], ons[k]) for k in range(m)]
            start = last = ons[-1]
        elif verb == "qCurveTo":
            # pathops may emit implied-on-curve TrueType runs
            offs = [tuple(p) for p in pts[:-1]]
            end = tuple(pts[-1]) if pts[-1] is not None else start
            for i, q in enumerate(offs):
                if i + 1 < len(offs):
                    nq = offs[i + 1]
                    on = (0.5 * (q[0] + nq[0]), 0.5 * (q[1] + nq[1]))
                else:
                    on = end
                cur.append((last, q, on))
                last = on
        elif verb == "curveTo":
            # Should not normally occur (stroker output is converted below), degrade to quads
            p1, p2, p3 = (tuple(p) for p in pts)
            q = (
                0.25 * (3 * (p1[0] + p2[0]) - last[0] - p3[0]),
                0.25 * (3 * (p1[1] + p2[1]) - last[1] - p3[1]),
            )
            cur.append((last, q, p3))
            last = p3
        elif verb in ("closePath", "endPath"):
            if cur and last != start:
                cur.append((last, None, start))
            if len(cur) >= 2:
                contours.append(cur)
            cur = []
            last = start
    return contours


def segments_to_path(contours: Sequence[Sequence[Seg]]) -> pathops.Path:
    path = pathops.Path()
    pen = path.getPen()
    for segs in contours:
        if not segs:
            continue
        pen.moveTo(segs[0][0])
        for p0, q, p1 in segs:
            if q is None:
                pen.lineTo(p1)
            else:
                pen.qCurveTo(q, p1)
        pen.closePath()
    return path


def path_to_ttglyph(path: pathops.Path):
    tp = TTGlyphPen(None)
    path.draw(Cu2QuPen(tp, 1.0, reverse_direction=False))
    return tp.glyph()


def union(paths: Sequence[pathops.Path]) -> pathops.Path:
    """Union of many paths; falls back to incremental unions when Skia gives up."""
    builder = pathops.OpBuilder(fix_winding=True, keep_starting_points=False)
    for p in paths:
        builder.add(p, pathops.PathOp.UNION)
    try:
        return builder.resolve()
    except pathops.PathOpsError:
        pass
    acc = pathops.Path()
    for p in paths:
        for dx in (0.0, 0.013, -0.029):
            cand = p if dx == 0.0 else p.transform(1, 0, 0, 1, dx, dx * 0.7)
            try:
                acc = pathops.op(acc, cand, pathops.PathOp.UNION, fix_winding=True)
                break
            except pathops.PathOpsError:
                continue
    return acc


def difference(a: pathops.Path, b: pathops.Path) -> pathops.Path:
    """a minus b; retried with a tiny shift of b if Skia's boolean engine gives up."""
    for d in (0.0, 0.011, -0.023):
        cand = b if d == 0.0 else b.transform(1, 0, 0, 1, d, 0.7 * d)
        try:
            return pathops.op(a, cand, pathops.PathOp.DIFFERENCE, fix_winding=True)
        except pathops.PathOpsError:
            continue
    raise pathops.PathOpsError("difference did not succeed")


def clockwise(path: pathops.Path) -> pathops.Path:
    """Return an overlap-free copy with TrueType (clockwise outer) winding."""
    for d in (0.0, 0.009):
        out = pathops.Path()
        out.addPath(path if d == 0.0 else path.transform(1, 0, 0, 1, d, d))
        try:
            out.simplify(fix_winding=True, keep_starting_points=False, clockwise=True)
            return out
        except pathops.PathOpsError:
            continue
    raise pathops.PathOpsError("simplify did not succeed")


# ---------------------------------------------------------------------------
# Minkowski sum with a segment
# ---------------------------------------------------------------------------


def _translate(path: pathops.Path, dx: float, dy: float) -> pathops.Path:
    return path.transform(1, 0, 0, 1, dx, dy)


def _split_quad(p0: Pt, q: Pt, p1: Pt, t: float) -> Tuple[Seg, Seg]:
    a = (p0[0] + (q[0] - p0[0]) * t, p0[1] + (q[1] - p0[1]) * t)
    b = (q[0] + (p1[0] - q[0]) * t, q[1] + (p1[1] - q[1]) * t)
    m = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
    return (p0, a, m), (m, b, p1)


def _monotone_runs(path: pathops.Path, vx: float, vy: float) -> List[List[Seg]]:
    """
    Split every contour into maximal runs that are monotone along the normal of v.
    The sweep of such a run along v is a simple region, so one band per run suffices.
    """
    nx, ny = -vy, vx
    runs: List[List[Seg]] = []
    for segs in path_to_segments(path):
        pieces: List[Tuple[Seg, int]] = []
        for p0, q, p1 in segs:
            if abs(p1[0] - p0[0]) + abs(p1[1] - p0[1]) < 0.05 and q is None:
                continue
            parts: List[Seg]
            if q is None:
                parts = [(p0, None, p1)]
            else:
                # d/dt (B(t)·n) = 2[(q-p0) + t(p1 - 2q + p0)]·n
                a = (q[0] - p0[0]) * nx + (q[1] - p0[1]) * ny
                b = (p1[0] - 2 * q[0] + p0[0]) * nx + (p1[1] - 2 * q[1] + p0[1]) * ny
                parts = [(p0, q, p1)]
                if abs(b) > 1e-9:
                    t = -a / b
                    if 1e-3 < t < 1 - 1e-3:
                        parts = list(_split_quad(p0, q, p1, t))
            for part in parts:
                d = (part[2][0] - part[0][0]) * nx + (part[2][1] - part[0][1]) * ny
                sgn = 0 if abs(d) < 1e-6 else (1 if d > 0 else -1)
                pieces.append((part, sgn))
        if not pieces:
            continue
        # rotate so that the cycle starts at a sign change
        k0 = 0
        for k in range(len(pieces)):
            if pieces[k][1] != 0 and pieces[k - 1][1] != 0 and pieces[k][1] != pieces[k - 1][1]:
                k0 = k
                break
        pieces = pieces[k0:] + pieces[:k0]
        cur: List[Seg] = []
        cur_sgn = 0
        for part, sgn in pieces:
            if sgn != 0 and cur_sgn != 0 and sgn != cur_sgn:
                runs.append(cur)
                cur, cur_sgn = [], 0
            cur.append(part)
            if sgn != 0:
                cur_sgn = sgn
        if cur:
            runs.append(cur)
    return runs


def boundary_sweep(path: pathops.Path, vx: float, vy: float) -> List[pathops.Path]:
    """Bands swept by the outline boundary moving along the segment -v/2 .. +v/2."""
    hx, hy = 0.5 * vx, 0.5 * vy
    bands: List[pathops.Path] = []
    for run in _monotone_runs(path, vx, vy):
        band = pathops.Path()
        pen = band.getPen()
        pen.moveTo((run[0][0][0] - hx, run[0][0][1] - hy))
        for p0, q, p1 in run:
            if q is None:
                pen.lineTo((p1[0] - hx, p1[1] - hy))
            else:
                pen.qCurveTo((q[0] - hx, q[1] - hy), (p1[0] - hx, p1[1] - hy))
        pen.lineTo((run[-1][2][0] + hx, run[-1][2][1] + hy))
        for p0, q, p1 in reversed(run):
            if q is None:
                pen.lineTo((p0[0] + hx, p0[1] + hy))
            else:
                pen.qCurveTo((q[0] + hx, q[1] + hy), (p0[0] + hx, p0[1] + hy))
        pen.closePath()
        bands.append(band)
    return bands


def minkowski_segment(path: pathops.Path, vx: float, vy: float) -> pathops.Path:
    """
    Exact Minkowski sum of ``path`` with the segment from -v/2 to +v/2:
    P (+) S = (P - v/2) U (P + v/2) U sweep(dP).
    """
    if abs(vx) < 1e-6 and abs(vy) < 1e-6:
        return path
    hx, hy = 0.5 * vx, 0.5 * vy
    paths = [_translate(path, -hx, -hy), _translate(path, hx, hy)]
    paths.extend(boundary_sweep(path, vx, vy))
    return union(paths)


def erode_segment(path: pathops.Path, vx: float, vy: float) -> pathops.Path:
    """Minkowski difference with the segment -v/2 .. +v/2 (thins strokes across v by |v|)."""
    if abs(vx) < 1e-6 and abs(vy) < 1e-6:
        return path
    return difference(path, union(boundary_sweep(path, vx, vy)))


# ---------------------------------------------------------------------------
# Round-pen erosion
# ---------------------------------------------------------------------------


def erode(path: pathops.Path, r: float) -> pathops.Path:
    """Inward offset of every edge by ``r`` (round joins)."""
    if r <= 0:
        return path
    return difference(path, _stroked(path, r))


def _stroked(path: pathops.Path, r: float) -> pathops.Path:
    band = pathops.Path()
    band.addPath(path)
    band.stroke(2.0 * r, pathops.LineCap.ROUND_CAP, pathops.LineJoin.ROUND_JOIN, 4.0)
    band.convertConicsToQuads()
    return band


def dilate(path: pathops.Path, r: float) -> pathops.Path:
    if r <= 0:
        return path
    return union([path, _stroked(path, r)])


def contour_count(path: pathops.Path) -> int:
    return sum(1 for _ in path.contours)


def hole_count(path: pathops.Path) -> int:
    """Number of counters (anti-clockwise contours) of a ``clockwise()``-normalized path."""
    return sum(1 for c in path.contours if not c.clockwise)


def drop_specks(path: pathops.Path, min_area: float) -> pathops.Path:
    """Remove tiny contours (pin-hole counters or ink specks) created by offsetting."""
    out = pathops.Path()
    for c in path.contours:
        if abs(c.area) >= min_area:
            out.addPath(c)
    return out


def unit(angle_deg: float) -> Pt:
    a = math.radians(angle_deg)
    return math.cos(a), math.sin(a)

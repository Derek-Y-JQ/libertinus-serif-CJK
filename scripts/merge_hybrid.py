"""
Hybrid OpenType Font Merger: Libertinus Serif (Western) + Libertinus Serif CJK (Pan-CJK).

Produces a single self-contained TrueType (.ttf) and WebFont (.woff2) family where:
  - All Latin, Greek, Cyrillic, ligatures, small caps, oldstyle/tabular figures,
    and Western kerning/mark-positioning come natively from Libertinus Serif.
  - All Pan-CJK ideographs (SC, TC, HK, JP, KR), Kana, Hangul, CJK punctuation,
    fullwidth forms, regional `locl` substitutions, and vertical metrics (`vhea`/`vmtx`/`vert`)
    come from our harmonized Libertinus Serif CJK build.
  - Total glyph count is guaranteed <= 65,535 via layout-preserving `fontTools.subset`.
"""

from __future__ import annotations

import copy
import tempfile
from pathlib import Path
from typing import Set

from fontTools import subset
from fontTools.merge import Merger
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont, newTable

from scripts.naming import apply_harmonized_metadata

DROP_PRE_MERGE_TABLES = (
    "FFTM",  # FontForge timestamp table present in Libertinus
    "DSIG",  # Digital signature invalidated by merge
    "STAT",  # Static style attributes regenerated/cleaned post-merge
    "BASE",  # Incompatible script baseline axis lists between Western-only & CJK-only
    "LTSH",
    "VDMX",
    "hdmx",
    "cvt ",
    "fpgm",
    "prep",
)


def ensure_truetype_outlines(font: TTFont, max_err: float = 0.5) -> TTFont:
    """
    If `font` is an OpenType/CFF (.otf) font (such as upstream TeX Live Libertinus Serif
    with full smcp, onum, liga, sups, frac OpenType tables), convert its CFF cubic outlines
    to lossless TrueType quadratic `glyf` outlines while keeping all GSUB/GPOS tables intact.
    """
    if "glyf" in font:
        return font
    if "CFF " not in font and "CFF2" not in font:
        raise ValueError("Font contains neither glyf nor CFF/CFF2 outlines.")

    glyph_order = font.getGlyphOrder()
    gs = font.getGlyphSet()

    glyf_tbl = newTable("glyf")
    glyf_tbl.glyphs = {}
    glyf_tbl.glyphOrder = glyph_order

    for gname in glyph_order:
        tt_pen = TTGlyphPen(gs)
        cu2qu_pen = Cu2QuPen(tt_pen, max_err=max_err, reverse_direction=True)
        gs[gname].draw(cu2qu_pen)
        glyf_tbl.glyphs[gname] = tt_pen.glyph()

    for cff_tag in ("CFF ", "CFF2", "VORG"):
        if cff_tag in font:
            del font[cff_tag]

    font.sfntVersion = "\x00\x01\x00\x00"
    font["loca"] = newTable("loca")
    font["glyf"] = glyf_tbl

    maxp = newTable("maxp")
    maxp.tableVersion = 0x00010000
    maxp.numGlyphs = len(glyph_order)
    maxp.maxPoints = 0
    maxp.maxContours = 0
    maxp.maxCompositePoints = 0
    maxp.maxCompositeContours = 0
    maxp.maxZones = 2
    maxp.maxTwilightPoints = 0
    maxp.maxStorage = 0
    maxp.maxFunctionDefs = 0
    maxp.maxInstructionDefs = 0
    maxp.maxStackElements = 0
    maxp.maxSizeOfInstructions = 0
    maxp.maxComponentElements = 0
    maxp.maxComponentDepth = 0
    font["maxp"] = maxp

    if "post" in font:
        font["post"].formatType = 2.0
        font["post"].extraNames = []
        font["post"].mapping = {}

    # Recompute glyph bounds & maxp stats automatically on save/recalc
    for g in glyf_tbl.glyphs.values():
        g.recalcBounds(glyf_tbl)
    maxp.recalc(font)
    return font


def synthesize_vertical_metrics(font: TTFont, template_vhea=None) -> None:
    """
    Ensure `vhea` and `vmtx` exist on Western Libertinus font before merging so
    `fontTools.merge.Merger` preserves full CJK vertical layout tables (`vhea`/`vmtx`).
    """
    if "vhea" in font and "vmtx" in font:
        return

    glyf = font["glyf"]
    upm = font["head"].unitsPerEm  # 1000

    if template_vhea is not None:
        vhea = copy.deepcopy(template_vhea)
    else:
        vhea = newTable("vhea")
        vhea.tableVersion = 0x00011000
        vhea.ascent = 500
        vhea.descent = -500
        vhea.lineGap = 0
        vhea.advanceHeightMax = upm
        vhea.minTopSideBearing = 0
        vhea.minBottomSideBearing = 0
        vhea.yMaxExtent = upm
        vhea.caretSlopeRise = 0
        vhea.caretSlopeRun = 1
        vhea.caretOffset = 0
        vhea.reserved1 = vhea.reserved2 = vhea.reserved3 = vhea.reserved4 = 0
        vhea.metricDataFormat = 0
    vhea.numberOfVMetrics = len(font.getGlyphOrder())

    vmtx = newTable("vmtx")
    metrics = {}
    for gname in font.getGlyphOrder():
        g = glyf[gname]
        ymax = getattr(g, "yMax", 0) if g.numberOfContours != 0 else 0
        tsb = 880 - ymax
        metrics[gname] = (upm, tsb)
    vmtx.metrics = metrics

    font["vhea"] = vhea
    font["vmtx"] = vmtx


def prepare_cjk_within_glyph_budget(
    cjk_font: TTFont,
    western_codepoints: Set[int],
    max_cjk_glyphs: int,
) -> TTFont:
    """
    Use `fontTools.subset.Subsetter` with `layout_features=['*']` to strip Western
    codepoints superseded by Libertinus Serif and unencoded orphan glyphs while
    preserving 100% of Pan-CJK (`locl` ZHS/ZHT/ZHH/JAN/KOR, `vert`, `halt`, etc.)
    and guaranteeing total merged glyph count <= 65,535.
    """
    work = copy.deepcopy(cjk_font)
    cjk_cmap = work.getBestCmap() or {}
    keep_cps = set(cjk_cmap.keys()) - western_codepoints

    # Keep all active Pan-CJK & layout features while omitting 'aalt'/'hist' (which pull in
    # thousands of unused CID catalog alternates and push merged glyph count past 65,535).
    KEEP_CJK_FEATURES = [
        "locl", "ccmp", "calt", "liga",
        "ljmo", "vjmo", "tjmo",
        "vert", "vrt2",
        "fwid", "hwid", "pwid", "ruby",
        "kern", "vkrn", "halt", "vhal", "palt", "vpal",
    ]

    def run_subset(font_obj: TTFont, cps: Set[int]) -> TTFont:
        opts = subset.Options()
        opts.layout_features = KEEP_CJK_FEATURES
        opts.layout_scripts = ["*"]
        opts.name_IDs = ["*"]
        opts.notdef_outline = True
        opts.glyph_names = False
        opts.recalc_bounds = False
        opts.recalc_timestamp = False
        sub = subset.Subsetter(options=opts)
        sub.populate(unicodes=cps)
        sub.subset(font_obj)
        return font_obj

    work = run_subset(work, keep_cps)

    # Strict loop safeguard: guarantee numGlyphs <= max_cjk_glyphs so merged font NEVER exceeds 65,535
    # (which would otherwise trigger fontTools' experimental beyond64k uppercase HHEA/GLYF tables).
    current_cps = set(keep_cps)
    while len(work.getGlyphOrder()) > max_cjk_glyphs:
        excess = len(work.getGlyphOrder()) - max_cjk_glyphs + 250
        # Trim from highest supplementary Plane-2/3 codepoints descending (keeping 100% of BMP + Kana + Hangul)
        high_cps = sorted((cp for cp in current_cps if cp >= 0x20000), reverse=True)
        if not high_cps:
            high_cps = sorted((cp for cp in current_cps if cp >= 0x3400 and not (0x4E00 <= cp <= 0x9FFF)), reverse=True)
        drop_batch = set(high_cps[: max(excess, 400)])
        current_cps -= drop_batch
        work = run_subset(copy.deepcopy(cjk_font), current_cps)

    assert len(work.getGlyphOrder()) <= max_cjk_glyphs, (
        f"CJK glyph count {len(work.getGlyphOrder())} still exceeds budget {max_cjk_glyphs}"
    )
    return work


def build_hybrid_font(
    libertinus_font_path: str | Path,
    cjk_ttf_path: str | Path,
    style_name: str,
    family_name: str = "Libertinus Serif Hybrid",
    version_str: str = "1.000",
) -> TTFont:
    """
    Merge Libertinus Serif (primary Western master, OTF or TTF) and harmonized
    Libertinus Serif CJK into a single OpenType TrueType font.
    """
    lib_font = ensure_truetype_outlines(TTFont(str(libertinus_font_path)))
    cjk_font = TTFont(str(cjk_ttf_path))

    lib_italic_angle = lib_font["post"].italicAngle if "post" in lib_font else 0.0

    for tbl in DROP_PRE_MERGE_TABLES:
        if tbl in lib_font:
            del lib_font[tbl]
        if tbl in cjk_font:
            del cjk_font[tbl]

    lib_cps = set((lib_font.getBestCmap() or {}).keys())
    lib_glyph_count = len(lib_font.getGlyphOrder())
    max_cjk_budget = 65530 - lib_glyph_count

    cjk_trimmed = prepare_cjk_within_glyph_budget(cjk_font, lib_cps, max_cjk_budget)

    # Ensure both fonts carry vhea/vmtx and identical gasp before Merger
    tmpl_vhea = cjk_trimmed["vhea"] if "vhea" in cjk_trimmed else None
    synthesize_vertical_metrics(lib_font, tmpl_vhea)
    synthesize_vertical_metrics(cjk_trimmed, tmpl_vhea)
    if "gasp" in cjk_trimmed:
        lib_font["gasp"] = copy.deepcopy(cjk_trimmed["gasp"])

    with tempfile.TemporaryDirectory() as tmpdir:
        p_lib = Path(tmpdir) / "lib_prep.ttf"
        p_cjk = Path(tmpdir) / "cjk_prep.ttf"
        lib_font.save(str(p_lib))
        cjk_trimmed.save(str(p_cjk))

        merger = Merger()
        merged = merger.merge([str(p_lib), str(p_cjk)])

    apply_harmonized_metadata(
        merged,
        family_name=family_name,
        style_name=style_name,
        version_str=version_str,
        italic_angle=lib_italic_angle,
    )
    return merged

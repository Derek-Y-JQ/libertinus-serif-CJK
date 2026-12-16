"""
Master Build Pipeline for Libertinus Serif CJK & Libertinus Serif Hybrid (6-Style Family).

Builds all six core styles harmonized with Libertinus Serif:
  - Regular         (400, normal) <- Source Han Serif VF (wght=435), horizontals +10u, small uroko, bracketed joins
  - Italic          (400, italic) <- LXGW WenKai Light   rebuilt with a broad nib (erode 20u, nib 62u @ 23deg)
  - Semibold        (600, normal) <- Source Han Serif VF (wght=605), horizontals +15u
  - SemiboldItalic  (600, italic) <- LXGW WenKai Regular broad nib (erode 27u, nib 94u @ 20deg)
  - Bold            (700, normal) <- Source Han Serif VF (wght=685), horizontals +17u
  - BoldItalic      (700, italic) <- LXGW WenKai Medium  broad nib (erode 33u, nib 107u @ 20deg)
"""

from __future__ import annotations

import argparse
import concurrent.futures
import os
import re
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path

import brotli
import fontTools.ttLib.woff2 as ft_woff2
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

from scripts.merge_hybrid import build_hybrid_font
from scripts.morphology import MorphologyConfig, classify_target_cjk_glyphs, process_cjk_glyphs
from scripts.naming import apply_harmonized_metadata
from scripts.nib_kai import NibKaiConfig, process_nib_kai_glyphs


def _resolve_libertinus_master(style: str) -> str:
    """Prefer full-featured upstream OpenType (.otf) master with smcp/onum/liga."""
    candidates = [
        f"sources/LibertinusSerif-{style}.otf",
        f"/usr/local/texlive/2026/texmf-dist/fonts/opentype/public/libertinus-fonts/LibertinusSerif-{style}.otf",
        f"/usr/local/texlive/2025/texmf-dist/fonts/opentype/public/libertinus-fonts/LibertinusSerif-{style}.otf",
        f"/Users/derekyin/Library/Fonts/LibertinusSerif-{style}.ttf",
    ]
    for c in candidates:
        if Path(c).exists():
            return c
    return candidates[0]


def _resolve_wenkai_master(weight_tag: str) -> str:
    """Resolve SIL OFL 1.1 LXGW WenKai source TTF from sources/ or local Fonts."""
    candidates = [
        f"sources/LXGWWenKai-{weight_tag}.ttf",
        f"/Users/derekyin/Library/Fonts/LXGWWenKai-{weight_tag}.ttf",
    ]
    for c in candidates:
        if Path(c).exists():
            return c
    return candidates[0]


@dataclass(frozen=True)
class StyleBuildPreset:
    style_name: str
    is_italic: bool
    libertinus_font: str
    # Upright Songti VF settings
    vf_wght: float | None = None
    morphology: MorphologyConfig | None = None
    # Italic Kai settings
    kai_master_weight: str | None = None
    kai_cfg: NibKaiConfig | None = None


ALL_STYLES_ORDER = [
    "Regular",
    "Italic",
    "Semibold",
    "SemiboldItalic",
    "Bold",
    "BoldItalic",
]

DEFAULT_PRESETS: dict[str, StyleBuildPreset] = {
    "Regular": StyleBuildPreset(
        style_name="Regular",
        is_italic=False,
        vf_wght=435.0,
        morphology=MorphologyConfig(
            scale=0.915,
            pivot_y=380.0,
            shift_y=-28.0,
            horiz_gain=10.0,
            r_convex=9.0,
            r_concave=10.0,
            min_corner_deg=24.0,
            max_arm_frac=0.40,
        ),
        libertinus_font=_resolve_libertinus_master("Regular"),
    ),
    "Italic": StyleBuildPreset(
        style_name="Italic",
        is_italic=True,
        kai_master_weight="Light",
        kai_cfg=NibKaiConfig(erode=20.0, nib_length=62.0, nib_angle=23.0),
        libertinus_font=_resolve_libertinus_master("Italic"),
    ),
    "Semibold": StyleBuildPreset(
        style_name="Semibold",
        is_italic=False,
        vf_wght=605.0,
        morphology=MorphologyConfig(
            scale=0.915,
            pivot_y=380.0,
            shift_y=-28.0,
            horiz_gain=15.0,
            r_convex=9.0,
            r_concave=10.0,
            min_corner_deg=24.0,
            max_arm_frac=0.40,
        ),
        libertinus_font=_resolve_libertinus_master("Semibold"),
    ),
    "SemiboldItalic": StyleBuildPreset(
        style_name="SemiboldItalic",
        is_italic=True,
        kai_master_weight="Regular",
        kai_cfg=NibKaiConfig(erode=27.0, nib_length=94.0, nib_angle=20.0),
        libertinus_font=_resolve_libertinus_master("SemiboldItalic"),
    ),
    "Bold": StyleBuildPreset(
        style_name="Bold",
        is_italic=False,
        vf_wght=685.0,
        morphology=MorphologyConfig(
            scale=0.915,
            pivot_y=380.0,
            shift_y=-28.0,
            horiz_gain=17.0,
            r_convex=9.0,
            r_concave=10.0,
            min_corner_deg=24.0,
            max_arm_frac=0.40,
        ),
        libertinus_font=_resolve_libertinus_master("Bold"),
    ),
    "BoldItalic": StyleBuildPreset(
        style_name="BoldItalic",
        is_italic=True,
        kai_master_weight="Medium",
        kai_cfg=NibKaiConfig(erode=33.0, nib_length=107.0, nib_angle=20.0),
        libertinus_font=_resolve_libertinus_master("BoldItalic"),
    ),
}


_ORIG_BROTLI_COMPRESS = brotli.compress


def _fast_font_brotli(data, mode=brotli.MODE_FONT, quality=5, lgwin=22, lgblock=0):
    return _ORIG_BROTLI_COMPRESS(data, mode=mode, quality=5, lgwin=lgwin, lgblock=lgblock)


def save_woff2_fast(ttf_path: Path, woff2_path: Path) -> None:
    """Compress a static TTF into WOFF2 using fast MODE_FONT Brotli quality=5."""
    ft_woff2.brotli.compress = _fast_font_brotli
    font = TTFont(str(ttf_path))
    font.flavor = "woff2"
    font.save(str(woff2_path))


def build_single_style(
    preset: StyleBuildPreset,
    vf_source_path: Path,
    out_root: Path,
    build_woff2: bool = True,
    reuse_standalone: bool = False,
    version_str: str = "1.000",
) -> dict[str, str]:
    """Worker entrypoint to build Standalone + Hybrid + WOFF2 for a single style."""
    t0 = time.time()
    style = preset.style_name

    standalone_dir = out_root / "standalone"
    hybrid_dir = out_root / "hybrid"
    web_dir = out_root / "web"
    for d in (standalone_dir, hybrid_dir, web_dir):
        d.mkdir(parents=True, exist_ok=True)

    standalone_ttf = standalone_dir / f"LibertinusSerifCJK-{style}.ttf"
    if reuse_standalone and standalone_ttf.exists():
        static_cjk = TTFont(str(standalone_ttf))
        t_inst = t_cjk = time.time()
    elif not preset.is_italic:
        # Upright Songti from Source Han Serif Pan-CJK VF
        vf = TTFont(str(vf_source_path))
        targets = classify_target_cjk_glyphs(vf)
        assert preset.vf_wght is not None and preset.morphology is not None
        static_cjk = instantiateVariableFont(vf, {"wght": preset.vf_wght}, inplace=False)
        t_inst = time.time()

        process_cjk_glyphs(static_cjk, preset.morphology, targets)
        apply_harmonized_metadata(
            static_cjk,
            family_name="Libertinus Serif CJK",
            style_name=style,
            version_str=version_str,
            italic_angle=0.0,
        )
        static_cjk.save(str(standalone_ttf))
        t_cjk = time.time()
    else:
        # Italic Kai from SIL OFL 1.1 LXGW WenKai
        assert preset.kai_master_weight is not None and preset.kai_cfg is not None
        kai_src = _resolve_wenkai_master(preset.kai_master_weight)
        static_cjk = TTFont(kai_src)
        targets = classify_target_cjk_glyphs(static_cjk)
        t_inst = time.time()

        process_nib_kai_glyphs(static_cjk, preset.kai_cfg, targets)
        apply_harmonized_metadata(
            static_cjk,
            family_name="Libertinus Serif CJK",
            style_name=style,
            version_str=version_str,
            italic_angle=0.0,
        )
        static_cjk.save(str(standalone_ttf))
        t_cjk = time.time()

    # Build Hybrid Merged Font (Libertinus Serif + Libertinus Serif CJK)
    lib_master = (
        preset.libertinus_font
        if Path(preset.libertinus_font).exists()
        else _resolve_libertinus_master(style)
    )
    hybrid_font = build_hybrid_font(
        libertinus_font_path=lib_master,
        cjk_ttf_path=standalone_ttf,
        style_name=style,
        family_name="Libertinus Serif Hybrid",
        version_str=version_str,
    )
    hybrid_ttf = hybrid_dir / f"LibertinusSerifHybrid-{style}.ttf"
    hybrid_font.save(str(hybrid_ttf))
    t_hyb = time.time()

    standalone_woff2 = web_dir / f"LibertinusSerifCJK-{style}.woff2"
    hybrid_woff2 = web_dir / f"LibertinusSerifHybrid-{style}.woff2"
    if build_woff2:
        save_woff2_fast(standalone_ttf, standalone_woff2)
        save_woff2_fast(hybrid_ttf, hybrid_woff2)
    t_end = time.time()

    src_desc = (
        f"Kai-{preset.kai_master_weight}"
        if preset.is_italic
        else f"VF-{preset.vf_wght:.0f}"
    )
    return {
        "style": style,
        "source": src_desc,
        "standalone_glyphs": str(static_cjk["maxp"].numGlyphs),
        "hybrid_glyphs": str(hybrid_font["maxp"].numGlyphs),
        "timing": (
            f"load={t_inst-t0:.1f}s, morph={t_cjk-t_inst:.1f}s, "
            f"merge={t_hyb-t_cjk:.1f}s, woff2={t_end-t_hyb:.1f}s, total={t_end-t0:.1f}s"
        ),
    }


def write_web_stylesheet(web_dir: Path) -> Path:
    """Generate complete 6-style CSS @font-face definitions (Regular/Semibold/Bold x Upright/Italic)."""
    entries = [
        ("Regular", 400, "normal"),
        ("Italic", 400, "italic"),
        ("Semibold", 600, "normal"),
        ("SemiboldItalic", 600, "italic"),
        ("Bold", 700, "normal"),
        ("BoldItalic", 700, "italic"),
    ]
    blocks = ["/* Libertinus Serif CJK & Hybrid 6-Style WebFont Stylesheet (SIL OFL 1.1) */\n"]
    for fam_title, file_prefix in [
        ("Libertinus Serif Hybrid", "LibertinusSerifHybrid"),
        ("Libertinus Serif CJK", "LibertinusSerifCJK"),
    ]:
        blocks.append(f"/* {fam_title} */")
        for suffix, weight, fstyle in entries:
            blocks.append(
                f'@font-face {{\n'
                f'  font-family: "{fam_title}";\n'
                f'  src: url("./{file_prefix}-{suffix}.woff2") format("woff2");\n'
                f'  font-weight: {weight};\n'
                f'  font-style: {fstyle};\n'
                f'  font-display: swap;\n'
                f'}}'
            )
        blocks.append("")

    blocks.append(
        """/* Editorial & Academic Typography Utility Class */
.libertinus-editorial {
  font-family: "Libertinus Serif Hybrid", "Libertinus Serif", "Libertinus Serif CJK", Georgia, serif;
  font-kerning: normal;
  font-variant-ligatures: common-ligatures contextual;
  line-height: 1.74;
  text-autospace: normal;
}
"""
    )
    css_path = web_dir / "libertinus-cjk.css"
    css_path.write_text("\n".join(blocks), encoding="utf-8")
    return css_path


def resolve_font_version() -> str:
    """
    Font version string (head.fontRevision / name ID 5), e.g. "2.000".
    A release tag such as v2.1.0 (GITHUB_REF_NAME in CI) wins over pyproject.toml.
    """
    ref = os.environ.get("GITHUB_REF_NAME", "")
    m = re.fullmatch(r"v(\d+)\.(\d+)(?:\.(\d+))?", ref)
    if not m:
        with open("pyproject.toml", "rb") as f:
            ver = tomllib.load(f)["project"]["version"]
        m = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?", ver)
    major, minor, patch = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    return f"{major}.{minor * 100 + patch:03d}" if patch else f"{major}.{minor:03d}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Build 6-style Libertinus Serif CJK & Hybrid families.")
    parser.add_argument(
        "--vf",
        type=Path,
        default=Path("sources/SourceHanSerifSC-VF.ttf"),
        help="Path to Pan-CJK Source Han Serif Variable TTF master.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("dist"),
        help="Output distribution directory (default: dist).",
    )
    parser.add_argument(
        "--styles",
        nargs="+",
        choices=ALL_STYLES_ORDER,
        default=ALL_STYLES_ORDER,
        help="Styles to build.",
    )
    parser.add_argument(
        "--no-woff2",
        action="store_true",
        help="Skip WOFF2 compression.",
    )
    parser.add_argument(
        "--reuse-standalone",
        action="store_true",
        help="Reuse existing standalone TTFs if already built.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=3,
        help="Number of parallel worker processes.",
    )
    args = parser.parse_args()

    presets = [DEFAULT_PRESETS[s] for s in args.styles]
    version_str = resolve_font_version()
    t_start = time.time()
    print(f"Building {len(presets)} styles (version {version_str}) -> {args.out}/ using {args.workers} workers...")

    with concurrent.futures.ProcessPoolExecutor(max_workers=min(args.workers, len(presets))) as pool:
        futs = {
            pool.submit(
                build_single_style,
                preset,
                args.vf,
                args.out,
                not args.no_woff2,
                args.reuse_standalone,
                version_str,
            ): preset.style_name
            for preset in presets
        }
        for fut in concurrent.futures.as_completed(futs):
            res = fut.result()
            print(
                f"  [DONE] {res['style']:14s} ({res['source']}) | "
                f"Standalone={res['standalone_glyphs']}g, Hybrid={res['hybrid_glyphs']}g | {res['timing']}"
            )

    if not args.no_woff2:
        css_path = write_web_stylesheet(args.out / "web")
        print(f"Generated 6-style WebFont stylesheet: {css_path}")

    print(f"All builds completed in {time.time() - t_start:.1f}s.")


if __name__ == "__main__":
    main()

"""
Download upstream SIL OFL 1.1 master fonts into `sources/` for reproducible builds
(used on fresh clones and in GitHub Actions CI).

Upstream Masters (all SIL Open Font License 1.1):
  1. Libertinus Serif v7.051 (.otf: Regular, Italic, Semibold, SemiboldItalic, Bold, BoldItalic)
  2. Adobe Source Han Serif VF v2.003R (SourceHanSerifSC-VF.ttf, 65,535-glyph Pan-CJK Variable Font)
  3. LXGW WenKai v1.530 (LXGWWenKai-Light.ttf, Regular.ttf, Medium.ttf)
"""

from __future__ import annotations

import subprocess
from pathlib import Path

SOURCES_DIR = Path("sources")

UPSTREAM_FILES: dict[str, str] = {
    "SourceHanSerifSC-VF.ttf": (
        "https://raw.githubusercontent.com/adobe-fonts/source-han-serif/release/"
        "Variable/TTF/SourceHanSerifSC-VF.ttf"
    ),
    "LXGWWenKai-Light.ttf": (
        "https://github.com/lxgw/LxgwWenKai/releases/download/v1.530/LXGWWenKai-Light.ttf"
    ),
    "LXGWWenKai-Regular.ttf": (
        "https://github.com/lxgw/LxgwWenKai/releases/download/v1.530/LXGWWenKai-Regular.ttf"
    ),
    "LXGWWenKai-Medium.ttf": (
        "https://github.com/lxgw/LxgwWenKai/releases/download/v1.530/LXGWWenKai-Medium.ttf"
    ),
    "LibertinusSerif-Regular.otf": (
        "https://raw.githubusercontent.com/alerque/libertinus/v7.051/static/OTF/LibertinusSerif-Regular.otf"
    ),
    "LibertinusSerif-Italic.otf": (
        "https://raw.githubusercontent.com/alerque/libertinus/v7.051/static/OTF/LibertinusSerif-Italic.otf"
    ),
    "LibertinusSerif-Semibold.otf": (
        "https://raw.githubusercontent.com/alerque/libertinus/v7.051/static/OTF/LibertinusSerif-Semibold.otf"
    ),
    "LibertinusSerif-SemiboldItalic.otf": (
        "https://raw.githubusercontent.com/alerque/libertinus/v7.051/static/OTF/LibertinusSerif-SemiboldItalic.otf"
    ),
    "LibertinusSerif-Bold.otf": (
        "https://raw.githubusercontent.com/alerque/libertinus/v7.051/static/OTF/LibertinusSerif-Bold.otf"
    ),
    "LibertinusSerif-BoldItalic.otf": (
        "https://raw.githubusercontent.com/alerque/libertinus/v7.051/static/OTF/LibertinusSerif-BoldItalic.otf"
    ),
}


def main() -> None:
    SOURCES_DIR.mkdir(parents=True, exist_ok=True)
    for fname, url in UPSTREAM_FILES.items():
        dest = SOURCES_DIR / fname
        if dest.exists() and dest.stat().st_size > 0:
            print(f"[SKIP] {dest} already exists ({dest.stat().st_size / 1e6:.1f} MB)")
            continue
        print(f"[GET]  {fname} <- {url}")
        subprocess.run(
            ["curl", "-fL", "--retry", "3", "-o", str(dest), url],
            check=True,
        )
    print("All upstream SIL OFL 1.1 masters are ready in sources/.")


if __name__ == "__main__":
    main()

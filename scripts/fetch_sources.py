"""
Download upstream SIL OFL 1.1 master fonts into `sources/` for reproducible builds
(used on fresh clones and in GitHub Actions CI).

Upstream Masters (all SIL Open Font License 1.1):
  1. Libertinus Serif v7.051 (.otf: Regular, Italic, Semibold, SemiboldItalic, Bold, BoldItalic)
  2. Adobe Source Han Serif VF v2.003R (SourceHanSerifSC-VF.ttf, 65,535-glyph Pan-CJK Variable Font)
  3. LXGW WenKai v1.530 (LXGWWenKai-Light.ttf, Regular.ttf, Medium.ttf)
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

SOURCES_DIR = Path("sources")

DIRECT_FILES: dict[str, str] = {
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
}

LIBERTINUS_RELEASE_ZIP = (
    "https://github.com/alerque/libertinus/releases/download/v7.051/Libertinus-7.051.zip"
)
LIBERTINUS_STYLES = [
    "Regular",
    "Italic",
    "Semibold",
    "SemiboldItalic",
    "Bold",
    "BoldItalic",
]


def main() -> None:
    SOURCES_DIR.mkdir(parents=True, exist_ok=True)

    for fname, url in DIRECT_FILES.items():
        dest = SOURCES_DIR / fname
        if dest.exists() and dest.stat().st_size > 0:
            print(f"[SKIP] {dest} already exists ({dest.stat().st_size / 1e6:.1f} MB)")
            continue
        print(f"[GET]  {fname} <- {url}")
        subprocess.run(["curl", "-fL", "--retry", "3", "-o", str(dest), url], check=True)

    missing_lib = [
        s for s in LIBERTINUS_STYLES if not (SOURCES_DIR / f"LibertinusSerif-{s}.otf").exists()
    ]
    if missing_lib:
        print(f"[GET]  Libertinus-7.051.zip <- {LIBERTINUS_RELEASE_ZIP}")
        with tempfile.TemporaryDirectory() as tmp:
            zpath = Path(tmp) / "Libertinus.zip"
            subprocess.run(
                ["curl", "-fL", "--retry", "3", "-o", str(zpath), LIBERTINUS_RELEASE_ZIP],
                check=True,
            )
            with zipfile.ZipFile(zpath) as zf:
                for s in missing_lib:
                    member = f"Libertinus-7.051/static/OTF/LibertinusSerif-{s}.otf"
                    dest = SOURCES_DIR / f"LibertinusSerif-{s}.otf"
                    with zf.open(member) as src_f, open(dest, "wb") as dst_f:
                        shutil.copyfileobj(src_f, dst_f)
                    print(f"  Extracted {dest}")

    print("All upstream SIL OFL 1.1 masters are ready in sources/.")


if __name__ == "__main__":
    main()

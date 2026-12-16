"""
OpenType Metadata, Vertical Metrics Harmonization, and SIL OFL 1.1 Licensing Builder
for all 6 family styles: Regular, Italic, Semibold, SemiboldItalic, Bold, BoldItalic.
"""

from __future__ import annotations

from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._n_a_m_e import table__n_a_m_e

OFL_COPYRIGHT = (
    "Copyright 2012-2026 The Libertinus Project Authors; "
    "Copyright 2014-2024 Adobe (http://www.adobe.com/); "
    "Copyright 2020-2025 Fontworks Inc. & LXGW WenKai Contributors. "
    "Harmonized Pan-CJK companion build under SIL Open Font License 1.1."
)

OFL_LICENSE_DESC = (
    "This Font Software is licensed under the SIL Open Font License, Version 1.1. "
    "This license is available with a FAQ at: https://openfontlicense.org"
)

OFL_URL = "https://openfontlicense.org"

STYLE_SPECS = {
    "Regular": {
        "usWeightClass": 400,
        "is_bold": False,
        "is_italic": False,
        "ribbi_subfamily": "Regular",
        "typo_subfamily": "Regular",
        "display_suffix": "",
        "panose_weight": 5,
    },
    "Italic": {
        "usWeightClass": 400,
        "is_bold": False,
        "is_italic": True,
        "ribbi_subfamily": "Italic",
        "typo_subfamily": "Italic",
        "display_suffix": " Italic",
        "panose_weight": 5,
    },
    "Semibold": {
        "usWeightClass": 600,
        "is_bold": False,
        "is_italic": False,
        "ribbi_subfamily": "Regular",
        "typo_subfamily": "Semibold",
        "display_suffix": " Semibold",
        "panose_weight": 7,
    },
    "SemiboldItalic": {
        "usWeightClass": 600,
        "is_bold": False,
        "is_italic": True,
        "ribbi_subfamily": "Italic",
        "typo_subfamily": "Semibold Italic",
        "display_suffix": " Semibold Italic",
        "panose_weight": 7,
    },
    "Bold": {
        "usWeightClass": 700,
        "is_bold": True,
        "is_italic": False,
        "ribbi_subfamily": "Bold",
        "typo_subfamily": "Bold",
        "display_suffix": " Bold",
        "panose_weight": 8,
    },
    "BoldItalic": {
        "usWeightClass": 700,
        "is_bold": True,
        "is_italic": True,
        "ribbi_subfamily": "Bold Italic",
        "typo_subfamily": "Bold Italic",
        "display_suffix": " Bold Italic",
        "panose_weight": 8,
    },
}


def apply_harmonized_metadata(
    font: TTFont,
    family_name: str,
    style_name: str,
    version_str: str = "1.000",
    italic_angle: float | None = None,
) -> None:
    """
    Configure clean OpenType name, OS/2, head, hhea, and post tables harmonized
    with Libertinus Serif (asc=894, desc=-246, gap=0, xHeight=429, capHeight=658)
    across all 6 upright & italic styles.
    """
    spec = STYLE_SPECS[style_name]
    ps_family = family_name.replace(" ", "")
    ps_name = f"{ps_family}-{style_name}"
    full_name = f"{family_name}{spec['display_suffix']}"

    is_semibold_group = style_name in ("Semibold", "SemiboldItalic")
    ribbi_family = f"{family_name} Semibold" if is_semibold_group else family_name
    ribbi_subfamily = spec["ribbi_subfamily"]

    unique_id = f"{version_str};LIBC;{ps_name}"

    name_tbl = table__n_a_m_e()
    name_tbl.names = []

    records = {
        0: OFL_COPYRIGHT,
        1: ribbi_family,
        2: ribbi_subfamily,
        3: unique_id,
        4: full_name,
        5: f"Version {version_str}",
        6: ps_name,
        8: "Libertinus CJK Harmonization Pipeline",
        9: "Libertinus Project, Adobe Source Han Serif & LXGW WenKai Authors",
        10: "Humanist Pan-CJK Serif & Kai Italic companion harmonized with Libertinus Serif.",
        13: OFL_LICENSE_DESC,
        14: OFL_URL,
    }
    if is_semibold_group:
        records[16] = family_name
        records[17] = spec["typo_subfamily"]

    for name_id, val in sorted(records.items()):
        name_tbl.setName(val, name_id, 3, 1, 0x0409)
    font["name"] = name_tbl

    head = font["head"]
    head.fontRevision = float(version_str)
    mac_style = 0
    if spec["is_bold"]:
        mac_style |= 0x01
    if spec["is_italic"]:
        mac_style |= 0x02
    head.macStyle = mac_style

    hhea = font["hhea"]
    hhea.ascent = 894
    hhea.descent = -246
    hhea.lineGap = 0

    os2 = font["OS/2"]
    os2.version = max(getattr(os2, "version", 4), 4)
    os2.usWeightClass = spec["usWeightClass"]
    os2.usWidthClass = 5
    os2.fsType = 0
    os2.sTypoAscender = 894
    os2.sTypoDescender = -246
    os2.sTypoLineGap = 0
    os2.usWinAscent = max(894, min(1020, head.yMax if head.yMax > 0 else 894))
    os2.usWinDescent = max(246, min(320, abs(head.yMin) if head.yMin < 0 else 246))
    os2.sxHeight = 429
    os2.sCapHeight = 658

    # fsSelection: ITALIC=0x01, BOLD=0x20, REGULAR=0x40, USE_TYPO_METRICS=0x80
    fs_sel = 0x80
    if spec["is_italic"]:
        fs_sel |= 0x01
    if spec["is_bold"]:
        fs_sel |= 0x20
    if style_name == "Regular":
        fs_sel |= 0x40
    os2.fsSelection = fs_sel

    if hasattr(os2, "panose"):
        os2.panose.bFamilyType = 2
        os2.panose.bSerifStyle = 2
        os2.panose.bWeight = spec["panose_weight"]

    if "post" in font:
        font["post"].isFixedPitch = 0
        font["post"].formatType = 3.0
        if italic_angle is not None:
            font["post"].italicAngle = italic_angle
        elif not spec["is_italic"]:
            font["post"].italicAngle = 0.0

    if "STAT" in font and "fvar" not in font:
        del font["STAT"]

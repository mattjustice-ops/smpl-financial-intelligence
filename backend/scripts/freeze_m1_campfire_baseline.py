"""Re-freeze docs/commentary/baselines/m1-campfire-floor fixture paragraphs.

Run from backend/:

    .venv312/Scripts/python.exe scripts/freeze_m1_campfire_baseline.py

Does not overwrite july_live_why.md (owner paste). Diff fixtures/ after M2 writer
changes to see whether the Campfire floor still holds.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
sys.path.insert(0, str(BACKEND))

from app.services.commentary.revenue_rollup import RevenueSectionIn, analyze_revenue_rollup  # noqa: E402
from app.services.reporting.export.mda_variance_package import _fmt, _paragraph  # noqa: E402

FIX = BACKEND / "tests" / "fixtures" / "commentary"
OUT = ROOT / "docs" / "commentary" / "baselines" / "m1-campfire-floor"
FIXTURE_OUT = OUT / "fixtures"

FILES = [
    "july_cogs_section.json",
    "july_revenue_section.json",
    "close_b_cogs_section.json",
    "close_b_revenue_section.json",
    "close_b_sm_section.json",
]


def main() -> None:
    FIXTURE_OUT.mkdir(parents=True, exist_ok=True)
    manifest: dict = {
        "source": "StandardPackage analyze_revenue_rollup client=None",
        "paragraphs": {},
        "identity_bridges": "identity_bridges_mda.txt",
        "fmt_samples": {"_fmt(9419000)": _fmt(94_190_00), "_fmt(190000000)": _fmt(1_900_000_00)},
    }
    for name in FILES:
        section = RevenueSectionIn.model_validate(json.loads((FIX / name).read_text(encoding="utf-8")))
        result = analyze_revenue_rollup(section, client=None)
        paragraph = (result.paragraph or "").strip() + "\n"
        stem = name.replace("_section.json", "")
        (FIXTURE_OUT / f"{stem}.txt").write_text(paragraph, encoding="utf-8")
        manifest["paragraphs"][stem] = {
            "fixture": name,
            "section_id": section.section_id,
            "period": section.period,
            "chars": len(paragraph.strip()),
        }
        print(f"wrote fixtures/{stem}.txt ({len(paragraph.strip())} chars)")

    bridges = [
        _paragraph(
            "Gross profit",
            5_960_000_00,
            5_542_290_00,
            [
                {"label": "revenue", "exact": 511_900_00, "shown": 511_900_00, "raw": 511_900_00},
                {"label": "cost of revenue", "exact": -94_190_00, "shown": -94_190_00, "raw": 94_190_00},
            ],
            "Jul 2026",
        ),
        _paragraph(
            "Operating expenses",
            4_450_000_00,
            4_461_380_00,
            [
                {"label": "research and development", "exact": -222_650_00, "shown": -222_650_00, "raw": -222_650_00},
                {"label": "general and administrative", "exact": -95_740_00, "shown": -95_740_00, "raw": -95_740_00},
                {"label": "sales and marketing", "exact": 307_020_00, "shown": 307_020_00, "raw": 307_020_00},
            ],
            "Jul 2026",
        ),
        _paragraph(
            "Net income",
            1_270_000_00,
            926_800_00,
            [
                {"label": "revenue", "exact": 511_900_00, "shown": 511_900_00, "raw": 511_900_00},
                {"label": "operating expenses", "exact": 11_380_00, "shown": 11_380_00, "raw": 11_380_00},
                {"label": "cost of revenue", "exact": -94_190_00, "shown": -94_190_00, "raw": 94_190_00},
                {"label": "tax", "exact": -85_880_00, "shown": -85_880_00, "raw": 85_880_00},
            ],
            "Jul 2026",
        ),
    ]
    (OUT / "identity_bridges_mda.txt").write_text("\n\n".join(bridges) + "\n", encoding="utf-8")
    (OUT / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {OUT / 'identity_bridges_mda.txt'}")
    print(f"wrote {OUT / 'MANIFEST.json'}")


if __name__ == "__main__":
    main()

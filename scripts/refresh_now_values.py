"""Re-price the "now" columns (KTC / FAAB Value today) of a folder of export sheets, in place.

The League site workflow runs it on the build's sheets before each deploy (.github/workflows/site.yml), so
"now" follows a FAAB rebuild between builds. It rewrites the CSVs it is pointed at: never commit the result
(CI owns exports/). See lib/lotg_support/now_values.py.

    python scripts/refresh_now_values.py --exports exports --side path/to/raw/faab_derived [--no-ktc]
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "lib"), str(ROOT / "src")]

from lotg_support import ktc  # noqa: E402
from lotg_support import now_values as NV  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--exports", type=Path, required=True)
    ap.add_argument("--side", type=Path, default=None, help="the build's raw/faab_derived (trades need it)")
    ap.add_argument("--no-ktc", action="store_true", help="FAAB values only (no network)")
    a = ap.parse_args(argv)
    t0 = time.time()
    directory = None
    if not a.no_ktc:
        try:
            directory = ktc.load_directory(ROOT)
        except Exception as e:           # KTC keeps the build's values
            print(f"KTC directory not fetched ({type(e).__name__}: {e}); KTC now stays at the build's values")
    try:
        faab = NV.FaabNow.load()
    except Exception as e:
        faab = None
        print(f"FAAB values not loaded ({type(e).__name__}: {e}); FAAB Value now stays at the build's values")
    n = NV.refresh(a.exports, a.side, faab, directory)
    print(f"now columns: {n or 'none on these sheets'} cells changed; KTC players {len(directory or [])}, "
          f"FAAB as of {faab.day if faab else '-'}; {time.time() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""FAAB readiness scoreboard (Oliver's 2026-12-10 targets) — a thin CLI over lotg_support.faab_scoreboard.

    python scripts/faab_scoreboard.py                         # score the committed history.csv against every target
    python scripts/faab_scoreboard.py --side DIR              # + the O-Score must (42b) and the derived column tests
                                                              #   (DIR = exports/raw/faab_derived of a LOTG_outputs artifact)
    python scripts/faab_scoreboard.py --rule-rows F --params P.json   # re-value the whole history with P first
                                                              #   (F = the rebuild's faab_rule_rows artifact, ~15 s)
    python scripts/faab_scoreboard.py --base-params data/faab_value/params.json ...   # show the base's value beside each
    python scripts/faab_scoreboard.py --columns-detail        # every column test, not only the misses
    python scripts/faab_scoreboard.py --json out.json --md out.md
    python scripts/faab_scoreboard.py ktc-refs                # refresh KTC's side: scoreboard_ktc.csv and scoreboard_ktc_metrics.json (needs the KTC cache)

Targets and directions: data/faab_value/scoreboard_targets.json. Notes: plan/notes/FAAB_VALUE_SYSTEM.md ("Readiness
scoreboard").
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "lib"), str(ROOT / "src")]

from lotg_support import faab_scoreboard as S  # noqa: E402
from lotg_support import faab_history as FH  # noqa: E402
from lotg_support import faab_value as F  # noqa: E402


def _index(a, params, E):
    if a.rule_rows:
        return S.index_from_rule_rows(E, params)
    return FH.FaabIndex.load()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", default="score", choices=["score", "ktc-refs"])
    ap.add_argument("--params", help="params.json to score (default the committed one)")
    ap.add_argument("--rule-rows", help="the rebuild's rule_rows.parquet: re-value the history with --params")
    ap.add_argument("--base-params", help="also score these params (with --rule-rows) and show them as 'was'")
    ap.add_argument("--side", help="exports/raw/faab_derived of a build artifact (O-Score must + derived columns)")
    ap.add_argument("--no-columns", action="store_true")
    ap.add_argument("--columns-detail", action="store_true")
    ap.add_argument("--json"); ap.add_argument("--md")
    a = ap.parse_args(argv)
    t0 = time.time(); log = lambda m: print(m, file=sys.stderr, flush=True)
    if a.cmd == "ktc-refs":
        from lotg_support import faab_scoreboard_ktc as SK
        n = SK.refresh(log=log); SK.metric_refs(log=log); print(f"KTC refs: {n} rows ({time.time() - t0:.0f}s)"); return
    ctx = S.Context.load(); log(f"context {time.time() - t0:.1f}s")
    E = S.load_rule_rows(a.rule_rows) if a.rule_rows else None
    p = F.load_params(a.params)
    base = None
    if a.base_params:
        pb = F.load_params(a.base_params)
        base = S.scoreboard(ctx, _index(a, pb, E), pb, columns=not a.no_columns, side_dir=a.side, log=log)
        log(f"base scored {time.time() - t0:.1f}s")
    Sb = S.scoreboard(ctx, _index(a, p, E), p, columns=not a.no_columns, side_dir=a.side, log=log)
    txt = S.report(Sb, base, columns_detail=a.columns_detail)
    det = Sb.attrs.get("details", {})
    if det.get("42_fails"):
        txt += "\n\nfailing calls: " + "; ".join(det["42_fails"])
    if "42b_rows" in det:
        txt += f"\nO-Score must (X = {det['42b_X']}): " + "; ".join(
            f"{r['label']} KTC #{r['ktc_rank']} FAAB #{r['faab_rank']}" for r in det["42b_rows"])
    txt += f"\n\n({time.time() - t0:.0f}s)"
    print(txt)
    if a.md:
        Path(a.md).write_text("```\n" + txt + "\n```\n")
    if a.json:
        out = dict(summary=S.summary(Sb), rows=json.loads(Sb.to_json(orient="records")), details={k: v for k, v in det.items() if k != "42_fails"} | {"42_fails": det.get("42_fails", [])})
        Path(a.json).write_text(json.dumps(out, indent=1, default=str))


if __name__ == "__main__":
    main()

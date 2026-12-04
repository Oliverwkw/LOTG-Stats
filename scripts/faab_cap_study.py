"""Study (not for main): score one FAAB rebuild's output (OUT, from `faab_rebuild.py --out OUT`) against the committed
values, with the committed params. Prints the fit's terms, failed calls, far-off trades, how far last week's board
moved, day-to-day volatility of the history, and named players' daily base / value paths.

    FAAB_BASE_CAP=0.5,0.35,75 python scripts/faab_rebuild.py --out /tmp/cap && python scripts/faab_cap_study.py /tmp/cap
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib")); sys.path.insert(0, str(ROOT / "scripts"))

from lotg_support import faab_calls as LC  # noqa: E402
from lotg_support import faab_trials as FT  # noqa: E402
from lotg_support import faab_value as F  # noqa: E402
from lotg_support import faab_votes as FV  # noqa: E402

NAMES = ["Justin Herbert", "Chuba Hubbard", "Colston Loveland", "Josh Allen", "Bijan Robinson", "Jaxson Dart"]


def hist(d):
    h = pd.read_csv(Path(d) / "history.csv", dtype={"sid": str}); h["date"] = pd.to_datetime(h.date); return h


def main(out):
    out = Path(out); p = F.load_params()
    ev = F.Evidence.load(out); ref = pd.read_csv(F.DATA / f"reviewed_board_{LC.CALLS_DATE}.csv").set_index("name").V
    votes = FV.VoteTerm(FV.read_responses(FV.RESPONSES), ev.as_of, ev.vote_dates) if FV.RESPONSES.exists() else None
    obj = F.objective(ev, ref, votes)
    s = FT.score(ev, obj, p); d = s["d"]
    print(f"as of {ev.as_of.date()} | total {d['total']:.4f} calls {d['calls']:.4f} trades {d['trades']:.4f} cuts {d['cuts']:.4f} "
          f"votes {d['votes']:.4f} | far25 {s['far25']} far100 {s['far100']} | calls passed {len(d['tests']) - len(s['failed'])}/{len(d['tests'])}")
    print("failed calls:", sorted(s["failed"]))
    H, H0 = hist(out), hist(F.DATA)
    b = json.load(open(ROOT / "docs" / "rate" / "board.json")); sid = {x["name"]: x["sid"] for x in b["players"]}
    # last week's boards (each of the last 8 days) against the committed history: top-200 by committed value
    for day in sorted(H0.date.unique())[-8:]:
        a = H0[H0.date == day].set_index("sid").value; c = H[H.date == day].set_index("sid").value
        top = a.sort_values(ascending=False).index[:200]; r = (c.reindex(top) / a.reindex(top).clip(lower=1) - 1).abs()
        print(f"board {pd.Timestamp(day).date()}: top-200 median |change| {r.median():.1%}, 90th {r.quantile(.9):.1%}, max {r.max():.1%}")
    # volatility: in-season (Sept-Jan) steps of players worth $200+, 2021 on
    for tag, X in (("committed", H0), ("this run", H)):
        X = X[(X.date >= "2021-09-01")].sort_values(["sid", "date"])
        prev = X.groupby("sid").value.shift(); dd = X.groupby("sid").date.diff().dt.days
        m = (prev >= 200) & X.date.dt.month.isin([9, 10, 11, 12, 1]) & (dd == 1)
        st = (X.value[m] / prev[m] - 1).abs()
        w = X.groupby("sid").value.shift(7); m7 = (w >= 200) & X.date.dt.month.isin([9, 10, 11, 12, 1])
        w7 = (X.value[m7] / w[m7] - 1).abs()
        print(f"volatility {tag}: daily steps {m.sum()}, >25% {(st > .25).mean():.2%}, >50% {(st > .5).mean():.2%} | "
              f"7-day >50% {(w7 > .5).mean():.2%}, >100% {(w7 > 1).mean():.2%}")
    base = None
    for f in (ROOT / ".cache" / "faab" / "pipeline" / "base.parquet",):
        if f.exists(): base = pd.read_parquet(f)
    raw = ROOT / ".cache" / "faab" / "pipeline" / "raw.parquet"
    cols = ["sid", "date", "V_raw", "injury", "e_x_cur_games", "e_x_cur_ppr_pg", "e_x_l0_ppr_pg", "e_x_cur_xfp_pg", "e_x_cur_exempt", "e_x_team_win_cur"]
    R = pd.read_parquet(raw) if raw.exists() else None
    if R is not None: R = R[[c for c in cols if c in R.columns]]
    for n in NAMES:
        s_ = sid.get(n)
        if s_ is None: continue
        a = H0[(H0.sid == s_) & (H0.date >= "2026-11-10")].set_index("date").value.rename("committed")
        c = H[(H.sid == s_) & (H.date >= "2026-11-10")].set_index("date").value.rename("run")
        t = pd.concat([a, c], axis=1)
        if base is not None:
            bb = base[(base.sid.astype(str) == s_) & (pd.to_datetime(base.date) >= "2026-11-10")].copy(); bb["date"] = pd.to_datetime(bb.date)
            bb = bb.set_index("date")[["L", "Ls", "Lf"]].apply(np.expm1).round(0).rename(columns=lambda x: "$" + x)
            t = t.join(bb, how="left")
        if R is not None:
            rr = R[(R.sid.astype(str) == s_) & (pd.to_datetime(R.date) >= "2026-11-10")].copy(); rr["date"] = pd.to_datetime(rr.date)
            t = t.join(rr.set_index("date").drop(columns="sid"), how="left")
        print(f"\n{n} ({s_})\n" + t.round(2).to_string())
        if raw.exists():        # the rule layer on each day's grid row: stage values and the biggest rule terms
            RR = pd.read_parquet(raw); RR = RR[(RR.sid.astype(str) == s_) & (pd.to_datetime(RR.date) >= "2026-11-15")].reset_index(drop=True)
            if len(RR):
                v, terms, st = F.apply_rules(RR, p, explain=True)
                for i in range(len(RR)):
                    top = sorted(((k, float(x[i])) for k, x in terms.items() if abs(float(x[i])) > 0.04), key=lambda z: -abs(z[1]))[:8]
                    print(f"  {pd.Timestamp(RR.date[i]).date()} inj={RR.injury[i]!s:5s} V_raw {st['base'][i]:7.0f} rules {st['rules'][i]:8.0f} final {st['final'][i]:7.0f} | "
                          + ", ".join(f"{k} x{np.exp(x):.2f}" for k, x in top))


if __name__ == "__main__":
    main(sys.argv[1])

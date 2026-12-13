"""team_week / team_year / team_all_time "% of league points".

The team's starters' points over every team's starters' points for the same
period — the denominator player_year / player_all_time's "% of league points"
already use. Checked from player_week (independent of the build's team-side
totals):

  * every period's 8 team shares sum to 1;
  * each team share = Σ its starters' player_week Points / Σ every starter's,
    so the semifinal +5 in PF is left out of both sides;
  * year / all-time re-divide the summed points (not a mean of weekly shares).

Completed seasons only (a season with a Final week). SKIPS when exports/ is
absent or does not carry the column yet (before the first CI build with it).

Run: python tests/test_team_league_points_share.py [exports_dir]
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
_COL = "% of league points"
# CSV shares carry 4 places; a sum of 8 rounded shares can drift by 8 × 0.00005.
_SUM_TOL = 0.0005
_ONE_TOL = 0.00006


def _exports_dir() -> Path:
    return Path(os.environ.get("LOTG_EXPORTS", _ROOT / "exports"))


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.replace({"N/A": None, "": None}), errors="coerce")


def _load(d: Path):
    need = ["player_week", "team_week", "team_year", "team_all_time"]
    if not all((d / f"{n}.csv").exists() for n in need):
        return None
    f = {n: pd.read_csv(d / f"{n}.csv", low_memory=False) for n in need}
    if any(_COL not in f[n].columns for n in ("team_week", "team_year", "team_all_time")):
        return None
    return f


def check(f) -> list:
    """(name, ok, detail) for each invariant."""
    pw, tw, ty, ta = f["player_week"], f["team_week"], f["team_year"], f["team_all_time"]
    done = sorted(int(y) for y in tw.loc[tw["Week Name"] == "Final", "Year"].unique())
    out = []

    st = pw[pw["Starter/Bench"] == "Starter"].copy()
    st["Points"] = _num(st["Points"]).fillna(0.0)
    st["Year"] = st["Year"].astype(int)
    st_done = st[st["Year"].isin(done)]

    # Week.
    w = tw[tw["Year"].astype(int).isin(done)].copy()
    w["Year"] = w["Year"].astype(int)
    w["share"] = _num(w[_COL])
    sums = w.groupby(["Year", "Week"])["share"].sum()
    out.append(("team_week shares sum to 1 each week", bool((sums - 1).abs().max() <= _SUM_TOL),
                f"{len(sums)} weeks, max |Σ-1| {(sums - 1).abs().max():.5f}"))
    own = st_done.groupby(["Team", "Year", "Week"])["Points"].sum()
    lg = st_done.groupby(["Year", "Week"])["Points"].sum()
    exp = (own / own.index.droplevel("Team").map(lg)).rename("exp")
    j = w.set_index(["Team", "Year", "Week"])["share"].to_frame().join(exp, how="outer")
    d = (j["share"] - j["exp"]).abs()
    out.append(("team_week = team starters' pts / league starters' pts",
                bool(j.notna().all().all() and d.max() <= _ONE_TOL),
                f"{len(j)} rows, {int(j.isna().any(axis=1).sum())} unmatched, max Δ {d.max():.6f}"))

    # Season.
    y = ty[ty["Year"].astype(int).isin(done)].copy()
    y["Year"] = y["Year"].astype(int)
    y["share"] = _num(y[_COL])
    ysum = y.groupby("Year")["share"].sum()
    out.append(("team_year shares sum to 1 each season", bool((ysum - 1).abs().max() <= _SUM_TOL),
                f"{len(ysum)} seasons, max |Σ-1| {(ysum - 1).abs().max():.5f}"))
    own_y = st_done.groupby(["Team", "Year"])["Points"].sum()
    lg_y = st_done.groupby("Year")["Points"].sum()
    exp_y = (own_y / own_y.index.droplevel("Team").map(lg_y)).rename("exp")
    jy = y.set_index(["Team", "Year"])["share"].to_frame().join(exp_y, how="outer")
    dy = (jy["share"] - jy["exp"]).abs()
    out.append(("team_year = Σ team starters' pts / Σ league's (not a mean of weeks)",
                bool(jy.notna().all().all() and dy.max() <= _ONE_TOL),
                f"{len(jy)} rows, max Δ {dy.max():.6f}"))

    # All time: every week in the export, the live season's finished weeks included
    # (team_all_time spans them), so compare on the full player_week.
    st_all = st.copy()
    a = ta.copy()
    a["share"] = _num(a[_COL])
    exp_a = st_all.groupby("Team")["Points"].sum() / st_all["Points"].sum()
    ja = a.set_index("Team")["share"].to_frame().join(exp_a.rename("exp"), how="outer")
    da = (ja["share"] - ja["exp"]).abs()
    out.append(("team_all_time shares sum to 1", bool(abs(a["share"].sum() - 1) <= _SUM_TOL),
                f"Σ {a['share'].sum():.5f}"))
    out.append(("team_all_time = Σ team starters' pts / Σ league's",
                bool(ja.notna().all().all() and da.max() <= _ONE_TOL),
                f"{len(ja)} teams, max Δ {da.max():.6f}"))
    return out


def test_team_league_points_share():
    f = _load(_exports_dir())
    if f is None:
        import pytest  # type: ignore
        pytest.skip(f"no built exports carrying team '{_COL}'")
    bad = [f"{n} ({d})" for n, ok, d in check(f) if not ok]
    assert not bad, "; ".join(bad)


if __name__ == "__main__":
    frames = _load(Path(sys.argv[1]) if len(sys.argv) > 1 else _exports_dir())
    if frames is None:
        print(f"No built exports carrying team '{_COL}'; skipping.")
        sys.exit(0)
    results = check(frames)
    for name, ok, detail in results:
        print(f"  {'PASS' if ok else 'FAIL':5} {name}  ({detail})")
    sys.exit(0 if all(ok for _n, ok, _d in results) else 1)

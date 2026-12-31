"""FAAB readiness scoreboard checks (lotg_support.faab_scoreboard).

- The targets file is well formed: every row has an id, a target and a known direction; the musts (42, 42b) exist.
- met() follows each direction (ge / le / abs_le / eq_all).
- The rule rows re-value exactly like the committed inputs (faab_history.values_of on inputs rows = the board's
  own rule pass), so a refit scored from the faab_rule_rows artifact sees the same values the rebuild would write.
- On the committed data, every core metric is computed (no metric silently missing) and every call passes.

Run: python tests/test_faab_scoreboard.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_ROOT / "lib"), str(_ROOT / "src")]

import numpy as np  # noqa: E402

from lotg_support import faab_scoreboard as S  # noqa: E402

_HAVE = (_ROOT / "exports" / "trades.csv").exists() and (_ROOT / "data" / "faab_value" / "history.csv").exists()


def test_targets_well_formed():
    T = S.load_targets()
    ids = [m["id"] for m in T["metrics"]] + [c["id"] for c in T["columns"]]
    assert len(ids) == len(set(ids)), "duplicate ids"
    for m in T["metrics"] + T["columns"]:
        assert m["dir"] in ("ge", "le", "abs_le", "eq_all"), m
        assert isinstance(m["target"], (int, float)), m
    musts = {m["id"] for m in T["metrics"] if m["dir"] == "eq_all"}
    assert musts == {"42_all", "42b"}, musts
    assert len(T["oscore_must"]["trades"]) == 4 and T["oscore_must"]["min_x"] == 6
    for c in T["columns"]:
        assert c["kind"] in ("spearman", "share_pos", "share_over100", "spread", "sd"), c
        if c["kind"] == "spearman" and not c.get("skip"):
            assert c["target"] <= 1.0, c          # an unreachable Spearman target must be skipped, not kept


def test_met_directions():
    assert S.met(0.3, 0.25, "ge") and not S.met(0.2, 0.25, "ge")
    assert S.met(0.2, 0.25, "le") and not S.met(0.3, 0.25, "le")
    assert S.met(-0.04, 0.05, "abs_le") and not S.met(-0.06, 0.05, "abs_le")
    assert S.met(True, 1, "eq_all") and not S.met(False, 1, "eq_all")
    assert S.met(float("nan"), 1, "ge") is None


def test_ktc_target():
    """Oliver 2026-12-31: a target holds unless KTC's own score beats it, then it is to beat KTC; c117 follows KTC either way"""
    ge, le, ab = dict(dir="ge"), dict(dir="le"), dict(dir="abs_le")
    assert S.ktc_target(ge, 0.25, 0.24) == (0.25, False) and S.ktc_target(ge, 0.25, 0.27) == (0.27, True)
    assert S.ktc_target(le, 0.10, 0.12) == (0.10, False) and S.ktc_target(le, 0.10, 0.08) == (0.08, True)
    assert S.ktc_target(ab, 0.07, -0.05) == (0.05, True) and S.ktc_target(ab, 0.07, -0.09) == (0.07, False)
    assert S.ktc_target(ge, 0.25, float("nan")) == (0.25, False) and S.ktc_target(ge, 0.25, None) == (0.25, False)
    assert S.ktc_target(dict(dir="le", ktc="follow"), 10, 12) == (12, True)
    assert S.ktc_target(dict(dir="le", ktc="excused"), 0.05, 0.02) == (0.05, False)   # KTC's list stops short: the number holds
    # beat = strictly better, except that a count of zero cannot be beaten
    assert not S.met(0.27, 0.27, "ge", beat=True) and S.met(0.28, 0.27, "ge", beat=True)
    assert not S.met(5, 5, "le", beat=True) and S.met(0, 0, "le", beat=True)
    assert not S.met(-0.05, 0.05, "abs_le", beat=True) and S.met(-0.04, 0.05, "abs_le", beat=True)
    # only the season-points total follows KTC
    assert [c["id"] for c in S.load_targets()["columns"] if c.get("ktc") == "follow"] == ["c117"]
    ids = {m["id"] for m in S.load_targets()["metrics"]}
    assert set(S.load_ktc_metrics()) <= ids and "36" not in S.load_ktc_metrics()


def test_ktc_is_scored_on_fixed_dollars():
    """KTC's order is priced on a stored curve, so a change to our own prices cannot move a "beat KTC" target"""
    import inspect
    from lotg_support import faab_scoreboard_ktc as SK
    if not SK.CURVE.exists():
        print("  SKIP - no curve"); return
    C = SK.Curve()
    for d in ("2021-09-07", "2025-11-04", "2027-11-02"):      # the last one is after the stored days: the average of that week of the year
        v = C(600, d); assert len(v) == 600 and (np.diff(v) >= 0).all() and 2000 < v[-1] < 6000 and v[0] < 5, d
    assert "H.value" not in inspect.getsource(SK.ktc_index), "KTC's prices must not read ours"


def test_rule_rows_value_like_the_inputs():
    if not _HAVE:
        print("  SKIP - no committed data"); return
    from lotg_support import faab_history as FH, faab_value as V
    R = V.load_inputs(); p = V.load_params()
    sub = R.head(3000).reset_index(drop=True)
    a = FH.values_of(sub, p).value.values
    b = np.round(V.with_links(sub, p), 1)
    assert np.allclose(a, b, equal_nan=True)


def test_scoreboard_on_committed_data():
    if not _HAVE:
        print("  SKIP - no committed data"); return
    from lotg_support import faab_history as FH, faab_value as V
    ctx = S.Context.load()
    p = V.load_params()
    Sb = S.scoreboard(ctx, FH.FaabIndex.load(), p, columns=False)
    core = Sb[(Sb.group != "columns") & (Sb.id != "42b")]
    missing = core[core.value.isna()].id.tolist()
    assert not missing, f"metrics not computed: {missing}"
    calls = Sb[Sb.id == "42_all"].met.iloc[0]
    assert calls, f"failing calls: {Sb.attrs['details'].get('42_fails')}"


def test_unowned_metrics():
    """24c-24f: a row for every unowned player-week, never owned that day; the shares follow the values"""
    if not _HAVE:
        print("  SKIP - no committed data"); return
    import pandas as pd
    from lotg_support import faab_history as FH, faab_unowned as UN, faab_value as V
    P = pd.read_parquet(UN.DATA / UN.POOL)
    assert set(P.pos) == {"QB", "RB", "WR", "TE"} and P.season.min() == 2022
    known = P[P.sid != ""]
    assert not known.duplicated(["date", "sid"]).any()
    assert (pd.to_datetime(P.date).dt.dayofweek == 1).all()
    # nobody in the pool is on a league roster that week (player_week, the week just played; moves on the Tuesday
    # itself or late Monday are allowed for)
    pw = pd.read_csv(_ROOT / "exports" / "player_week.csv", usecols=["Player ID", "Year", "Week"], dtype=str)
    own = set(zip(pw["Player ID"], pw.Year, pw.Week))
    done = known[known.season < known.season.max()]
    clash = [k in own for k in zip(done.sid, done.season.astype(str), done.week.astype(str))]
    assert np.mean(clash) < 0.01, np.mean(clash)
    T = {m["id"]: m for m in S.load_targets()["metrics"]}
    m = S.unowned_metrics(FH.FaabIndex.load(), V.load_params())
    for k in ("24c", "24d", "24e", "24f", "24g"):
        own = T[k].get("by_season", {}); ok = [x <= own.get(str(y), T[k]["target"]) for y, x in m[f"{k}_by_season"].items()]
        assert all(ok) == S.met(m[k], T[k]["target"], "le"), k          # met = every season meets its own target
    # the season targets are set for these roster sizes (taxi in, IR and the 2025+ supertaxi out): a new size needs a new target
    from lotg_support.acquisition import SUPERTAXI_FROM
    for y in m["24d_by_season"]:
        L = json.loads((_ROOT / "exports" / "snapshot" / f"season_{y}" / "league.json").read_text())
        spots = len(L["roster_positions"]) + int(L["settings"].get("taxi_slots") or 0) - (y >= SUPERTAXI_FROM)
        assert spots == {2022: 23, 2023: 25}.get(y, 28), f"{y}: {spots} roster spots; add a by_season target to 24d / 24f / 24g"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(name); fn()
    print("ok")

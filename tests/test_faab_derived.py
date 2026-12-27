"""The FAAB versions of the KTC-derived columns (lotg_support.faab_derived, the build's side output).

Static tests use synthetic frames; the data test reads exports/raw/faab_derived/ (written by the build; artifact only)
and skips when it is absent. Run directly (`python tests/test_faab_derived.py`) or via pytest.
"""
import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "lib"))
sys.path.insert(0, str(_ROOT / "src"))

from lotg_support import faab_derived as D  # noqa: E402


def test_transform():
    t = D.Transform()
    assert t.identity and t(250.0) == 250.0 and t(None) is None
    t = D.Transform(scale=2.0, power=0.5)
    assert abs(t(100.0) - 20.0) < 1e-12 and t(0.0) == 0.0 and t(-5.0) == 0.0


def test_asset_parsing():
    drafted = {(2024, "4.04"): "111", (2025, "2.09"): "222"}
    days = {2024: date(2024, 7, 13), 2025: date(2025, 7, 20)}
    a = D.Assets("Khalil Herbert; 2024 4.04(M. Lloyd); $15 FAAB; 2028 3(shmuel256); 2025 2.09", "9001",
                 drafted, days, date(2023, 5, 1))
    assert a.players == ["9001"] and a.faab == 15.0 and a.n == 5
    labels = [l for l, _ in a.picks]
    # before the season that sets the order a pick is valued at its round average (the KTC pass's rule)
    assert labels == ["2024 4.??", "2028 3.??", "2025 2.??"], labels
    assert a.picks[0][1] == ("111", date(2024, 7, 13)) and a.picks[1][1] is None
    b = D.Assets("2025 2.09(J. Doe); 2025 3.01", "", drafted, days, date(2025, 3, 2))
    # in the order-setting season a pick keeps its slot, unless the text shows no "(player)": the build then has no
    # slot for it either and uses the round average
    assert [l for l, _ in b.picks] == ["2025 2.09", "2025 3.??"] and b.players == []


def test_pick_specs_override_the_text():
    tr = pd.DataFrame({"Team": ["A"], "Date": ["2025-07-20 18:16:38"], "Assets received": ["2025 2.09"]})
    side = tr.assign(_fd_pk_recv='[["2025 2.??", ["333", "2025-07-20"]]]', _fd_pk_sent="[]")
    sides = [(D.Assets("2025 2.09", "", {}, {}, date(2025, 7, 20)), D.Assets("", "", {}, {}, date(2025, 7, 20)))]
    assert D.use_pick_specs(sides, tr, side) == 1
    assert sides[0][0].picks == [("2025 2.??", ("333", date(2025, 7, 20)))] and sides[0][1].picks == []


def test_oscore_rules():
    s = [pd.Series([0.0, 0.0, 5.0, 10.0]), pd.Series([1.0, 2.0, 3.0, None])]
    o = D.oscore(s, droppable=(1,))
    # an exact 0 sits at the bottom of its tie (min rank), the rest average; a droppable gap is skipped
    assert list(o) == [29.2, 45.8, 87.5, 100.0], list(o)
    assert pd.isna(D.oscore(s)[3])                                   # required component missing -> N/A


def test_newest_checkpoints_never_reach_an_oscore():
    """Oliver, 2026-12-24: the 3-year trade / add-drop and 5-year pick columns are shown, never graded"""
    import re
    for kind in ("ktc", "faab"):
        n = D.ktc_names(kind)
        assert {k: len(v) for k, v in n.items()} == {"trades": 4, "add_drops": 4, "net": 4, "picks": 6}, n
        assert not [c for v in n.values() for c in v if "3 years later" in c or "5 years after" in c], n
        assert n["trades"][0].endswith("2 years later") and n["picks"][0].endswith("4 years after draft day"), n
    # the build's own O-Score lists: every column named between the pick list and the manager skills
    src = (_ROOT / "src" / "lotg.py").read_text()
    a = src.index("    _pick_oscore_ktc = ["); b = src.index("_fd_out: Dict[str, pd.DataFrame]", a)
    c = src.index("def _fd_frame(", b)
    named = re.findall(r'"([^"\n]*(?:years? later|years? after draft day))"', src[a:c])
    assert "KTC value difference 2 years later" in named and len(named) >= 14, named
    assert not [x for x in named if x.startswith(("3", "5")) or "3 years later" in x or "5 years after" in x], named


def test_newest_checkpoints_have_twins():
    class V:
        def player(self, sid, d):
            return float(d.year)
    ad = pd.DataFrame([{"Date": "2021-10-05 12:00:00", "Season": 2021, "Player Added ID": "1", "Player Dropped ID": "2"}])
    t = D.add_drop_twins(ad, V(), date(2024, 10, 5))
    assert t.at[0, "FAAB Value of player added 3 years later"] == 2024.0
    assert "FAAB Value of player added 3 years later" not in D.add_drop_twins(ad, V(), date(2024, 10, 4))


def test_pick_adjust_window():
    rp = pd.DataFrame({"Number": ["1.01", "1.02", "1.03", "1.01", "1.02", "1.03"], "x": [10, 8, 6, 12, 6, 4]})
    out = D.pick_adjust_rookie(rp, "x")
    # 1.01 (the first pick): {1.01, 1.02}; 1.03 (the last): {1.01, 1.02, 1.03}
    assert abs(out[0] - (10 - (10 + 8 + 12 + 6) / 4)) < 1e-4
    assert abs(out[2] - (6 - 46 / 6)) < 1e-4


def _rookie_side():
    """the committed rookie picks in the side output's layout (None when exports/ is absent)"""
    f = _ROOT / "exports" / "rookie_picks.csv"
    if not f.exists():
        return None
    pk = pd.read_csv(f, dtype=str).rename(columns={"Team": "Final Team"})
    pk = pk[pk["O-Score"].notna() & pk.Year.astype(int).le(2025)].reset_index(drop=True)   # completed seasons
    pk["Non-rookie"] = False
    empty = pd.DataFrame(columns=["Avg net points adjusted by position", "Trade addition value", "Trade impact score",
                                  "Player addition value", "% of starts made while rostered", "Pure drop",
                                  "Dropped avg points", "Dropped total points"], dtype=object)
    return {"picks": pk, "trades": empty, "add_drops": empty}


def test_drafting_skill_is_value_over_slot_expectation():
    """per user 2026-12-27: a bad 1st hurts more than a bad 4th; a good 4th helps more than a 1st that does what 1sts do"""
    side = _rookie_side()
    if side is None:
        print("skip: no exports/")
        return
    o = D.oscores(side, "ktc")
    rd = side["picks"].Number.str[0].astype(int)
    g = o["picks_skill"] - 50.0
    first, fourth = g[rd == 1], g[rd == 4]
    assert first.quantile(.25) < fourth.quantile(.25) < 0, "bad 1st must cost more than a bad 4th"
    assert fourth.quantile(.75) > first.median(), "good 4th must gain more than a par 1st"
    # early picks are worth nothing by themselves (the O-Score's own mean is ~13 points higher for a 1st than a 4th)
    means = g.groupby(rd).mean()
    assert means.loc[[1, 2, 3, 4]].abs().max() < 6.0, means.to_dict()
    raw = o["picks"].groupby(rd).mean()
    assert abs(means[1] - means[4]) < raw[1] - raw[4]


def test_drafting_skill_grade_falls_back_and_leaves_the_oscore():
    side = _rookie_side()
    if side is None:
        print("skip: no exports/")
        return
    o = D.oscores(side, "ktc")
    old = dict(side, picks=side["picks"].drop(columns=[D.PICK_SKILL_STAT]))
    p = D.oscores(old, "ktc")
    assert p["picks"].equals(o["picks"]) and p["picks_skill"].equals(p["picks"])
    nr = dict(side, picks=side["picks"].assign(**{"Non-rookie": True}))
    q = D.oscores(nr, "ktc")
    assert q["picks_skill"].equals(q["picks"])        # startup / vet picks: the de-trended O-Score itself


def test_all_time_drafting_skill_splits_off_the_vet_drafts():
    """per user 2026-12-27: all-time Drafting skill = rookie drafts; a second column includes the startup + vet"""
    pk = pd.DataFrame({"Final Team": ["A"] * 3, "Year": ["2021", "2020", "2021 (vet)"], "Non-rookie": [False, True, True]})
    ad = pd.DataFrame({"Team": ["A"], "Season": ["2021"], "Pure drop": [False]})
    side = {"picks": pk, "trades": pd.DataFrame({"Team": ["A"], "Season": ["2021"]}), "add_drops": ad,
            "team_year": pd.DataFrame({"Team": ["A", "A"], "Year": ["2020", "2021"]}),
            "team_all_time": pd.DataFrame({"Team": ["A"], D.VET_SKILL: [None]})}
    one = pd.Series([50.0])
    osc = {"picks_skill": pd.Series([80.0, 20.0, 20.0]), "trades": one, "add_drops": one}
    ty, ta = D.skills(side, osc)
    assert ta.at[0, "Drafting skill"] == 55.0                  # (80 + 250) / 6
    assert ta.at[0, D.VET_SKILL] == 50.0                       # (80 + 10 + 10 + 250) / 7
    assert list(ty["Drafting skill"]) == [47.3, 52.3]          # 260 / 5.5; (80 + 10 + 250) / 6.5
    side["team_all_time"] = pd.DataFrame({"Team": ["A"]})      # a side output from before the split
    old = D.skills(side, osc)[1]
    assert old.at[0, "Drafting skill"] == 50.0 and D.VET_SKILL not in old


def test_build_and_mirror_grade_the_same_part():
    src = (_ROOT / "src" / "lotg.py").read_text()
    i = src.index("_pick_skill_stats = [")
    assert D.PICK_SKILL_STAT in src[i:i + 200]
    assert '("Drafting skill", _ph_skill,' in src and '("Drafting skill", _phf_skill,' in src


def test_side_output_reproduces_the_build():
    """every O-Score, Trade impact score and skill, KTC and FAAB, recomputed from the side output's components"""
    side = D.load_side()
    if not side or "picks" not in side:
        print("skip: no exports/raw/faab_derived (written by the CI build)")
        return
    res = D.reproduce(side)
    for kind, r in res.items():
        for k, n in r.items():
            assert n == 0, (kind, k, n)


def test_search_without_a_transform_reproduces_the_side_output():
    """the transform search recomputes every FAAB version from the history; with no transform it must land on the
    build's own numbers, or a transform's score would mix in the search's own drift"""
    side = D.load_side()
    if not side or "_fd_pk_recv" not in side.get("trades", pd.DataFrame()):
        print("skip: no exports/raw/faab_derived with pick specs (written by the CI build)")
        return
    # The build values everything as of its own UTC date, not the date this test
    # runs: build run 44203846607 wrote the side output on 2026-11-17 and ran this
    # test at 00:04 UTC on the 18th, so 61 trade O-Scores moved by a day of
    # history. Recompute on the build's day (inputs_manifest's written_at, or the
    # day before it: the FAAB passes run before the manifest is written) and
    # require one of them to reproduce the build exactly.
    days = [date.today()]
    try:
        import json
        wa = json.loads((D.EXPORTS / "raw" / "inputs_manifest.json").read_text())["written_at"]
        d0 = date.fromisoformat(str(wa)[:10])
        days = [d0, d0 - timedelta(days=1)]
    except Exception:
        pass
    fails = []
    for day in days:
        s = D.Search(D.EXPORTS, D.OUT, day)
        res = s.run(D.Transform())
        bad_cols = []
        for sh, df in res.items():
            for c in df.columns:
                fc = c + D.SUFFIX
                if fc not in s.side[sh]:
                    continue
                a, b = D._num(s.side[sh][fc]), D._num(df[c])
                bad = int((((a - b).abs() > 0.051) | (a.isna() != b.isna())).sum())
                if bad:
                    bad_cols.append((sh, c, bad))
        if not bad_cols:
            return
        fails.append((day.isoformat(), bad_cols))
    assert False, fails


if __name__ == "__main__":
    for _n, _f in list(globals().items()):
        if _n.startswith("test_") and callable(_f):
            _f()
            print("ok", _n)

"""The "now" columns (lotg_support.now_values): today's KTC / FAAB Value on every sheet with dated checkpoints."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

import pandas as pd

_ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(_ROOT / "lib"), str(_ROOT / "src"), str(_ROOT / "scripts")]

from lotg_support import now_values as NV  # noqa: E402

SHEETS = ("trades", "add_drops", "player_additions", "rookie_picks", "non_rookie_picks")


def _plan():
    from lotg_support.plan import load_plan_catalog
    return load_plan_catalog(_ROOT / "plan" / "LOTG Plan - Sheet1.csv")


def test_every_sheet_with_yearly_checkpoints_has_its_now_columns():
    """each family of "N years later / after" columns has a "now" member, right after the family's last one"""
    n = 0
    for sheet, cols in _plan().items():
        yearly = [c for c in cols if re.search(r"(KTC|FAAB Value).*\d years? (later|after)", c)]
        fams = {re.sub(r" (?:\d years? (?:later|after).*)$", "", c) for c in yearly}
        now = [c for c in cols if NV.is_now_column(c)]
        assert bool(yearly) == bool(now) == (sheet in SHEETS), (sheet, now)
        want = {f + (" to now" if f.endswith("change") else " now") for f in fams}
        assert want == set(now), (sheet, want ^ set(now))
        for c in now:
            last = max(i for i, y in enumerate(cols) if y in yearly)
            assert cols.index(c) > min(cols.index(y) for y in yearly) and cols.index(c) <= last + 4 + len(now), c
        n += len(now)
    assert n == 20, n


def test_is_now_column():
    assert NV.is_now_column("KTC now") and NV.is_now_column("Pick-adjusted Difference in FAAB Value now")
    assert NV.is_now_column("KTC value of player added now") and NV.is_now_column("FAAB Value change to now")
    for c in ("Assets retained now", "Player IDs retained now", "KTC on draft day", "KTC value difference 1 year later",
              "Price paid (FAAB)", "FAAB Value", ""):
        assert not NV.is_now_column(c), c


def test_now_columns_format_like_their_checkpoints():
    import lotg
    for now, dated in (("KTC now", "KTC at pickup"), ("KTC change to now", "KTC change 1 year after pickup"),
                       ("KTC value difference now", "KTC value difference 1 year later"),
                       ("Net KTC value now", "Net KTC value 1 year later"),
                       ("KTC value of player added now", "KTC value of player added 1 year later"),
                       ("Pick-adjusted Difference in KTC now", "Pick-adjusted Difference in KTC on draft day")):
        import formula_equations as FE
        for a, b in ((now, dated), (FE.faab_twin(now), FE.faab_twin(dated))):
            assert lotg._preserve_na(a) == lotg._preserve_na(b), a        # (the picks pass writes its own N/A)
            assert lotg._preserve_na(a) or "Pick-adjusted" in a, a
            assert lotg._col_topic(a) == lotg._col_topic(b), a
            assert lotg._column_kind(a) == lotg._column_kind(b), a


def test_left_out_of_digest_but_rankable_in_an_inquiry():
    from lotg_support import digest as D
    df = pd.DataFrame({"Team": ["a", "b", "c"], "KTC now": [1, 2, 3], "Net FAAB Value now": [1, 2, 3],
                       "KTC on draft day": [1, 2, 3], "Assets retained now": ["x", "y", "z"]})
    assert D.discover_numeric_columns(df, "Team") == ["KTC on draft day"]
    assert set(D.discover_numeric_columns(df, "Team", include_now=True)) == {"KTC now", "Net FAAB Value now", "KTC on draft day"}


def test_no_oscore_reads_a_now_column():
    src = (_ROOT / "src" / "lotg.py").read_text()
    for name in ("_pick_oscore_ktc", "_pick_oscore_stats"):
        m = re.search(rf"    {name} = \[(.*?)\]", src, re.S)
        assert m and " now" not in m.group(1), name
    for m in re.finditer(r"_add_oscore\((.*?)droppable|_add_oscore\((.*?)\)\n", src, re.S):
        assert not re.search(r"(KTC|FAAB Value)[^\"]* now\"", m.group(0)), m.group(0)[:200]


def test_volatile_and_audit():
    from lotg_support.volatile_columns import is_volatile_column
    assert is_volatile_column("KTC value difference now") and not is_volatile_column("KTC on draft day")
    import audit_weekly as A
    assert A.is_now_column("KTC now")


def test_lookups_are_not_recorded():
    from lotg_support import ktc
    before = list(ktc._PROVENANCE)
    with NV.unrecorded():
        ktc._PROVENANCE.append(("1", "2026-12-30", None, "trailing-edge-carry", 5.0))
    assert ktc._PROVENANCE == before


def test_ktc_margin_rules():
    a = lambda *v: [["p", str(i), x] for i, x in enumerate(v)]    # noqa: E731
    assert NV.ktc_margin(a(1000, 500), a(900), 2, 1) == round(1000 + 300 - 900, 1)
    assert NV.ktc_margin(a(1000, None), a(900), 2, 1) == 100           # an unpriced asset is left out
    assert NV.ktc_margin(a(None), a(900), 1, 1) is None                # a side with nothing priced is unknown
    assert NV.ktc_margin([], a(900), 0, 1) == -900                     # an empty side is 0
    assert NV.ktc_margin([], [], 0, 0) is None
    assert NV.ktc_margin(a(0.0), a(900), 1, 1) == -900                 # a real 0 counts


class _Idx:
    """a stand-in FaabIndex: player values by id, no picks"""
    last = "2026-12-30"
    draft_days = {}

    def __init__(self, v):
        self.v = v

    def player(self, sid, d):
        return self.v.get(str(sid))

    player_entering = player

    def pick(self, label, d, pid=None):
        return None


def test_faab_now_reads_the_board_first_and_never_goes_blank_late():
    f = NV.FaabNow(_Idx({"1": 10.0, "2": 20.0}), {"1": 11.0}, today=date(2027, 1, 9))
    assert f.player("1") == 11.0 and f.player("2") == 20.0 and f.player("3") is None and f.player(None) is None
    assert f.day == date(2026, 12, 30)                                 # the last date valued, not a future one
    assert NV.FaabNow(_Idx({}), {}, today=date(2026, 12, 1)).day == date(2026, 12, 1)


def _sheets(d: Path):
    trades = pd.DataFrame({"Team": ["A", "B"], "Date": ["2025-01-02"] * 2, "Assets received": ["P1", "P2; 2027 1"],
                           "KTC value difference at deal time": ["1.0", "-1.0"], "KTC value difference now": ["100.0", "7.0"],
                           "FAAB Value difference now": ["", ""]})
    trades.to_csv(d / "trades.csv", index=False)
    pd.DataFrame({"Team": ["A", "B"], "Player Added ID": ["1", ""], "Player Dropped ID": ["2", "9"], "Note": ["01", "x,y"],
                  "KTC value of player added now": ["1000.0", ""], "FAAB Value of player added now": ["1.0", ""],
                  "KTC value of player dropped now": ["900.0", "5.0"], "FAAB Value of player dropped now": ["", ""],
                  "Net KTC value now": ["100.0", "-5.0"], "Net FAAB Value now": ["1.0", ""]}).to_csv(d / "add_drops.csv", index=False)
    pd.DataFrame({"Player": ["P1"], "Player ID": ["1"], "KTC at pickup": ["400.0"], "KTC now": ["1000.0"],
                  "KTC change to now": ["600.0"], "FAAB Value at pickup": ["4.0"], "FAAB Value now": ["1.0"],
                  "FAAB Value change to now": ["-3.0"]}).to_csv(d / "player_additions.csv", index=False)
    side = d / "side"
    side.mkdir()
    p = lambda *x: json.dumps([list(y) for y in x])               # noqa: E731
    pd.DataFrame({"Team": ["A", "B"], "Date": ["2025-01-02"] * 2, "Assets received": ["P1", "P2; 2027 1"],
                  # B's stored assets do not rebuild its 7.0, so B is left alone
                  "_fd_now_recv": [p(["p", "1", 1000.0]), p(["p", "2", 900.0])],
                  "_fd_now_sent": [p(["p", "2", 900.0]), p(["p", "1", 1000.0])]}).to_csv(side / "trades.csv", index=False)
    return side


_DIR = [{"sleeper_id": "1", "position": "WR", "sf_trade_value": 2000}, {"sleeper_id": "2", "position": "RB", "sf_trade_value": 900},
        {"sleeper_id": None, "full_name": "2027 Early 1st", "position": "PI", "sf_trade_value": 5000}]


def test_a_player_ktc_dropped_yesterday_is_zero():
    row = lambda sid, v, day: {"sleeper_id": sid, "position": "TE", "sf_trade_value": v, "date": f"{day}T08:01:00Z"}  # noqa: E731
    d = [row("1", 9000, "2026-12-30"), row("2", 8000, "2026-12-30"), row("3", 441, "2026-12-29")]
    assert NV.directory_values(d)[0] == {"1": 9000.0, "2": 8000.0, "3": 0.0}
    d = [row("1", 9000, "2026-12-30"), row("2", 8000, "2026-12-29"), row("3", 441, "2026-12-29")]     # mid-scrape
    assert NV.directory_values(d)[0] == {"1": 9000.0, "2": 8000.0, "3": 441.0}


def test_refresh_reprices_only_the_now_cells():
    with tempfile.TemporaryDirectory() as t:
        d = Path(t)
        side = _sheets(d)
        old = {f: pd.read_csv(d / f"{f}.csv", dtype=str, keep_default_na=False) for f in ("trades", "add_drops", "player_additions")}
        n = NV.refresh(d, side, NV.FaabNow(_Idx({"1": 12.5})), _DIR)
        new = {f: pd.read_csv(d / f"{f}.csv", dtype=str, keep_default_na=False) for f in old}
        for f in old:
            keep = [c for c in old[f].columns if not NV.is_now_column(c)]
            assert old[f][keep].equals(new[f][keep]) and list(old[f].columns) == list(new[f].columns), f
        ad, pa, tr = new["add_drops"], new["player_additions"], new["trades"]
        assert ad["KTC value of player added now"].tolist() == ["2000.0", ""]
        assert ad["KTC value of player dropped now"].tolist() == ["900.0", "5.0"]      # 9 is off the list: the build's value
        assert ad["Net KTC value now"].tolist() == ["1100.0", "-5.0"]
        assert ad["FAAB Value of player added now"].tolist() == ["12.5", ""] and ad["Net FAAB Value now"].tolist() == ["12.5", ""]
        assert pa.loc[0, ["KTC now", "KTC change to now", "FAAB Value now", "FAAB Value change to now"]].tolist() \
            == ["2000.0", "1600.0", "12.5", "8.5"]
        assert tr["KTC value difference now"].tolist() == ["1100.0", "7.0"]
        assert n["trades"] == 1 and n["player_additions"] == 4
        # a second pass changes nothing; neither source = nothing moves
        assert not any(NV.refresh(d, side, NV.FaabNow(_Idx({"1": 12.5})), _DIR).values())
        assert not any(NV.refresh(d, side, None, None).values())


def test_refresh_skips_sheets_from_before_the_columns():
    with tempfile.TemporaryDirectory() as t:
        p = Path(t) / "trades.csv"
        p.write_text("Team,Date\nA,2025-01-02\n")
        assert NV.refresh(Path(t), None, None, _DIR) == {} and p.read_text() == "Team,Date\nA,2025-01-02\n"


def test_refresh_reproduces_the_build():
    """on the committed exports, a refresh from the build's own history leaves the pick arithmetic as the build wrote it"""
    exp = _ROOT / "exports"
    rp = pd.read_csv(exp / "rookie_picks.csv", dtype=str, keep_default_na=False) if (exp / "rookie_picks.csv").exists() else None
    if rp is None or "KTC now" not in rp.columns:
        print("SKIP: the committed exports predate the now columns")
        return
    from lotg_support import faab_derived as D
    early = D.early_class(rp, pd.read_csv(exp / "team_week.csv", usecols=["Year", "Week"]))
    for u in ("KTC", "FAAB Value"):
        want = pd.to_numeric(rp[f"Pick-adjusted Difference in {u} now"], errors="coerce")
        got = pd.to_numeric(pd.Series(D.pick_adjust_rookie(rp, f"{u} now", early), index=rp.index), errors="coerce")
        assert (want.isna() == got.isna()).all() and ((want - got).abs().fillna(0) <= 0.11).all(), u


def test_site_card_puts_now_after_the_last_checkpoint_reached():
    node = shutil.which("node")
    if not node:
        print("SKIP: node not installed")
        return
    from lotg_support import league_site as LS
    fn = re.search(r"^function withNow\(.*?^}\n", (_ROOT / "site" / "app.js").read_text(), re.S | re.M).group(0)
    meta = {"ktc": LS.KTC_TIMELINE, "faab": LS.FAAB_TIMELINE, "now": LS.NOW_COLUMNS}
    K, N = [c for _, c in LS.KTC_TIMELINE], LS.NOW_COLUMNS
    cases = {
        "new": [{K[0]: 5, N["ktc"]: 6}, {K[0]: -5, N["ktc"]: -6}],
        "two": [{K[0]: 5, K[1]: 1, K[2]: 2, N["ktc"]: 6}, {N["ktc"]: None}],
        "old": [{**{c: 1 for c in K}, N["ktc"]: 6, N["faab"]: 2}],
        "faab_only": [{K[1].replace("KTC value", "FAAB Value"): 3, N["faab"]: 2}],
        "before": [{K[0]: 5, K[1]: 6}],
    }
    js = fn + f"const M={json.dumps(meta)};const C={json.dumps(cases)};console.log(JSON.stringify(Object.fromEntries(" \
              "Object.entries(C).map(([k,s])=>{const m=withNow(M,{sides:s});return [k,[m.ktc.map(x=>x[0]),m.faab.map(x=>x[0])]]}))))"
    out = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=60, check=True).stdout)
    lab = [x for x, _ in LS.KTC_TIMELINE]
    at = {"new": 1, "two": 3, "old": 5, "faab_only": 2}
    for k, i in at.items():
        want = lab[:i] + ["Now"] + lab[i:]
        assert out[k] == [want, want], (k, out[k])
    assert out["before"] == [lab, lab]                                 # data from before the columns


def test_site_clock_and_lists():
    from lotg_support import league_site as LS
    plan = _plan()
    for sheet in SHEETS:
        for c in plan[sheet]:
            if NV.is_now_column(c):
                assert LS.column_clock(sheet, c) == "always", (sheet, c)
    assert set(LS.NOW_COLUMNS.values()) <= set(LS.TRADE_SIDE_COLUMNS)


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            print("ok", k)

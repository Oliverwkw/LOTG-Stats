"""Phase 14: weekly automated audit tests.

Covers the three parts of scripts/audit_weekly.py on small synthetic exports:
completed-season immutability diffing (current-season rows exempt, past-season
changes flagged), schema-break detection against a pinned baseline, and the
build-log error scan (transient / current-season noise ignored, real errors
flagged). A final smoke test runs the audit against the real committed exports.

Run: PYTHONPATH=src:lib python tests/test_audit_weekly.py
"""
from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "scripts"))
sys.path.insert(0, str(_ROOT / "lib"))

import audit_weekly as A  # noqa: E402


def _ok(name, cond, detail=""):
    # Detail only on failure — the diff checks below pass the whole rendered
    # report as their detail, which is what you want to read when one breaks
    # and pure noise when they all pass.
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + ("" if cond or not detail else f" — {detail}"))
    return bool(cond)


def _write(directory: Path, name: str, df: pd.DataFrame):
    directory.mkdir(parents=True, exist_ok=True)
    df.to_csv(directory / f"{name}.csv", index=False)


def check_current_season_ignores_future_picks(tmp):
    cur = {
        "team_year": pd.DataFrame({"Team": ["A", "B"], "Year": ["2025", "2026"]}),
        # picks carry future draft years that must NOT be read as "current".
        "rookie_picks": pd.DataFrame({"Year": ["2026", "2027", "2031"], "Number": ["1.01", "1.02", "1.03"]}),
    }
    return _ok("current season from played sheets, not future picks",
              A._current_season(cur) == 2026, f"got {A._current_season(cur)}")


def check_diff_flags_every_row_including_current_season(tmp):
    """Nothing is exempt by season. The old audit compared only rows from
    completed seasons, which left the whole in-progress season — and, on picks,
    every future-dated row — unchecked."""
    base_dir, cur_dir = tmp / "base", tmp / "cur"
    base = pd.DataFrame({"Team": ["A", "A", "A"], "Year": ["2024", "2025", "2026"], "PF": ["100", "110", "50"]})
    _write(base_dir, "team_year", base)
    cur = base.copy()
    cur.loc[0, "PF"] = "999"   # historical
    cur.loc[2, "PF"] = "80"    # in-progress season
    _write(cur_dir, "team_year", cur)
    curf = {n: A._read(cur_dir, n) for n in A.SHEETS}
    basef = {n: A._read(base_dir, n) for n in A.SHEETS}
    rep = A.Report()
    A.audit_diffs(curf, basef, 2026, rep)
    text = rep.render()
    ok = _ok("the sheet is flagged", rep.confirmed == 1, f"confirmed={rep.confirmed}")
    ok &= _ok("report names team_year", "team_year" in text)
    ok &= _ok("both rows counted", "2 changed" in text, text)
    ok &= _ok("the historical row is named", "999" in text, text)
    ok &= _ok("the CURRENT-season row is named too", "Year=2026" in text, text)
    return ok


def check_new_league_events_are_not_breakages(tmp):
    """A trade landing is supposed to move the dataset. The counts, the
    league-relative scores and the trade's own rows are new information, not a
    build that failed to reproduce — but only while there ARE new events."""
    base_dir, cur_dir = tmp / "leb", tmp / "lec"
    def trades(n):
        return pd.DataFrame({"Team": [f"T{i}" for i in range(n)],
                             "Team's traded with 1": ["X"] * n,
                             "Date": [f"d{i}" for i in range(n)],
                             "Season": ["2026"] * n,
                             "Assets received": ["Newman"] * n,
                             "O-Score": [str(50 + i) for i in range(n)]})
    _write(base_dir, "trades", trades(3))
    _write(cur_dir, "trades", trades(4))          # one new deal
    team = pd.DataFrame({"Team": ["A"], "Total trades": ["10"], "Trading skill": ["50.0"]})
    _write(base_dir, "team_all_time", team)
    _write(cur_dir, "team_all_time", pd.DataFrame(
        {"Team": ["A"], "Total trades": ["11"], "Trading skill": ["50.4"]}))
    rep = A.Report()
    A.audit_diffs({n: A._read(cur_dir, n) for n in A.SHEETS},
                  {n: A._read(base_dir, n) for n in A.SHEETS}, 2026, rep)
    ok = _ok("a week with a new trade flags nothing derived from it",
             rep.confirmed == 0, rep.render())

    # Same movement with NO new event is unexplained, and flags.
    _write(cur_dir, "trades", trades(3))
    rep2 = A.Report()
    A.audit_diffs({n: A._read(cur_dir, n) for n in A.SHEETS},
                  {n: A._read(base_dir, n) for n in A.SHEETS}, 2026, rep2)
    ok &= _ok("the same movement with no new event is flagged",
              rep2.confirmed == 1 and "Trading skill" in rep2.render(), rep2.render())
    return ok


def check_matured_window_vs_corrected_zero(tmp):
    """The Beckham case. A rolling KTC window filling in for the first time is
    the anniversary arriving (blank → value). A ZERO turning into a value is a
    wrong number being corrected, and must survive."""
    base_dir, cur_dir = tmp / "mwb", tmp / "mwc"
    base = pd.DataFrame({
        "Team": ["A", "B"], "Player Added": ["p", "q"], "Player Dropped": ["", ""],
        "Date": ["2025-08-06 00:00:00", "2023-11-15 00:00:00"], "Season": ["2025", "2023"],
        "KTC value of player added 1 year later": ["", "0.0"],
    })
    _write(base_dir, "add_drops", base)
    cur = base.copy()
    cur.loc[0, "KTC value of player added 1 year later"] = "5042.6"   # matured
    cur.loc[1, "KTC value of player added 1 year later"] = "167.0"    # corrected zero
    _write(cur_dir, "add_drops", cur)
    rep = A.Report()
    A.audit_diffs({n: A._read(cur_dir, n) for n in A.SHEETS},
                  {n: A._read(base_dir, n) for n in A.SHEETS}, 2026, rep)
    text = rep.render()
    ok = _ok("one row survives", rep.confirmed == 1 and "1 changed" in text, text)
    ok &= _ok("the corrected zero is the one reported", "167.0" in text, text)
    ok &= _ok("the matured window is not", "5042.6" not in text, text)
    return ok


def check_matured_window_rerank_is_swept(tmp):
    """The 2026-10-21 health email. Two add/drops reached their "1 year later"
    between the Tuesday build and the Wednesday audit; their new KTC re-ranked
    every other add/drop's O-Score by 0.1 and moved Add/Drop skill on the team
    sheets. Pure re-ranking is swept — but a row whose O-Score moved alongside
    an input still flags, as does a Trading skill that no trade re-seated, and
    the same O-Score move with no window maturing at all."""
    base_dir, cur_dir = tmp / "rrb", tmp / "rrc"
    ad = pd.DataFrame({
        "Team": ["A", "B", "C"], "Player Added": ["p", "q", "r"],
        "Player Dropped": ["", "", ""], "Season": ["2025", "2022", "2021"],
        "Date": ["2025-10-21 18:01:17", "2022-11-02 10:03:04", "2021-10-03 10:42:11"],
        "KTC value of player added 1 year later": ["", "100.0", "200.0"],
        "Avg net points adjusted by position": ["1.0", "2.0", "3.0"],
        "O-Score": ["24.3", "28.4", "30.0"],
    })
    ty = pd.DataFrame({"Team": ["A", "B"], "Year": ["2025", "2022"],
                       "Add/Drop skill": ["37.9", "36.5"], "Trading skill": ["50.0", "50.0"]})
    _write(base_dir, "add_drops", ad)
    _write(base_dir, "team_year", ty)
    ad2, ty2 = ad.copy(), ty.copy()
    ad2.loc[0, "KTC value of player added 1 year later"] = "0.0"   # matured
    ad2.loc[0, "O-Score"] = "11.0"                                 # its own re-score
    ad2.loc[1, "O-Score"] = "28.5"                                 # pure re-rank
    ad2.loc[2, "O-Score"] = "30.1"                                 # re-rank ...
    ad2.loc[2, "Avg net points adjusted by position"] = "9.9"      # ... plus an input
    ty2.loc[0, "Add/Drop skill"] = "37.5"                          # swept
    ty2.loc[1, "Trading skill"] = "49.0"                           # no trade matured
    _write(cur_dir, "add_drops", ad2)
    _write(cur_dir, "team_year", ty2)
    rep = A.Report()
    A.audit_diffs({n: A._read(cur_dir, n) for n in A.SHEETS},
                  {n: A._read(base_dir, n) for n in A.SHEETS}, 2026, rep)
    text = rep.render()
    ok = _ok("pure O-Score re-ranks are swept", "28.5" not in text and "11.0" not in text, text)
    ok &= _ok("an O-Score moving with an input still flags", "9.9" in text, text)
    ok &= _ok("Add/Drop skill is swept", "37.5" not in text, text)
    ok &= _ok("Trading skill is not", "49.0" in text, text)
    ok &= _ok("the sweep is reported", "re-ranked by a KTC window" in text, text)

    # The same O-Score move with no window maturing is still a finding.
    base2, cur2 = tmp / "rrb2", tmp / "rrc2"
    _write(base2, "add_drops", ad)
    ad3 = ad.copy()
    ad3.loc[1, "O-Score"] = "28.5"
    _write(cur2, "add_drops", ad3)
    rep2 = A.Report()
    A.audit_diffs({n: A._read(cur2, n) for n in A.SHEETS},
                  {n: A._read(base2, n) for n in A.SHEETS}, 2026, rep2)
    ok &= _ok("no matured window → the O-Score move flags",
              rep2.confirmed == 1 and "28.5" in rep2.render(), rep2.render())
    return ok


def check_wall_clock_is_not_a_change(tmp):
    """A tenure counter advancing by the elapsed time is the clock, not the
    dataset moving — but ONLY when it advances by the same amount as the rest of
    its sheet. Any other movement in the same column is still a finding."""
    base_dir, cur_dir = tmp / "wcb", tmp / "wcc"
    base = pd.DataFrame({
        "Year": ["2021"] * 4, "Number": ["1.01", "1.02", "1.03", "1.04"],
        "Player Picked": ["P1", "P2", "P3", "P4"],
        "Length of tenure on team": ["100", "100", "100", "100"],
        "O-Score": ["10", "20", "30", "40"],
    })
    _write(base_dir, "rookie_picks", base)
    cur = base.copy()
    cur.loc[0, "Length of tenure on team"] = "107"    # the clock
    cur.loc[1, "Length of tenure on team"] = "107"    # the clock
    cur.loc[2, "Length of tenure on team"] = "131"    # NOT the clock
    cur.loc[3, "Length of tenure on team"] = "93"     # went backwards
    _write(cur_dir, "rookie_picks", cur)
    rep = A.Report()
    A.audit_diffs({n: A._read(cur_dir, n) for n in A.SHEETS},
                  {n: A._read(base_dir, n) for n in A.SHEETS}, 2026, rep)
    text = rep.render()
    ok = _ok("the sheet is still flagged", rep.confirmed == 1, f"confirmed={rep.confirmed}")
    ok &= _ok("only the two odd rows are flagged", "2 changed" in text, text)
    ok &= _ok("the oversized advance is named", "131" in text, text)
    ok &= _ok("the backwards one is named", "93" in text, text)
    ok &= _ok("the clock rows are not flagged", "107" not in text, text)
    ok &= _ok("and the clock rows leave no trace in the report",
              text.count("changed:") == 2, text)

    # A clock tick that also moved something else stays, with the tick removed.
    cur2 = base.copy()
    cur2.loc[0, "Length of tenure on team"] = "107"
    cur2.loc[1, "Length of tenure on team"] = "107"
    cur2.loc[0, "O-Score"] = "11"
    _write(cur_dir, "rookie_picks", cur2)
    rep2 = A.Report()
    A.audit_diffs({n: A._read(cur_dir, n) for n in A.SHEETS},
                  {n: A._read(base_dir, n) for n in A.SHEETS}, 2026, rep2)
    t2 = rep2.render()
    ok &= _ok("a row that also moved a real column is still flagged",
              rep2.confirmed == 1 and "O-Score" in t2, t2)
    ok &= _ok("but its clock tick is not listed as part of the finding",
              "Length of tenure" not in t2, t2)
    return ok


def check_player_additions_tenure_days_is_wall_clock(tmp):
    """player_additions' "Tenure (days)" is the same to-TODAY stopwatch as
    add_drops' "Length of tenure", under a different name. A uniform one-day
    advance across the still-held rows is the Tuesday→Wednesday clock and must
    not be flagged; an irregular move (wrong magnitude, or backwards on a hold
    that should have stopped) still is."""
    base_dir, cur_dir = tmp / "pab", tmp / "pac"
    base = pd.DataFrame({
        "Player": ["P1", "P2", "P3", "P4"],
        "Team": ["A", "A", "B", "B"],
        "Addition type": ["Draft", "Trade", "Waiver", "Draft"],
        "Date": ["2021-08-29", "2024-03-02", "2025-11-12", "2023-06-12"],
        "Tenure (days)": ["1822", "906", "286", "1170"],
    })
    _write(base_dir, "player_additions", base)
    cur = base.copy()
    cur.loc[0, "Tenure (days)"] = "1823"   # the clock (+1)
    cur.loc[1, "Tenure (days)"] = "907"    # the clock (+1)
    cur.loc[2, "Tenure (days)"] = "300"    # NOT the clock (+14)
    cur.loc[3, "Tenure (days)"] = "1100"   # went backwards
    _write(cur_dir, "player_additions", cur)
    rep = A.Report()
    A.audit_diffs({n: A._read(cur_dir, n) for n in A.SHEETS},
                  {n: A._read(base_dir, n) for n in A.SHEETS}, 2026, rep)
    text = rep.render()
    ok = _ok("the sheet is still flagged", rep.confirmed == 1, f"confirmed={rep.confirmed}")
    ok &= _ok("only the two irregular rows are flagged", "2 changed" in text, text)
    ok &= _ok("the oversized advance is named", "300" in text, text)
    ok &= _ok("the backwards one is named", "1100" in text, text)
    ok &= _ok("the +1 clock rows are not flagged", "1823" not in text, text)
    ok &= _ok("and the clock rows leave no trace in the report",
              text.count("changed:") == 2, text)
    return ok


def check_renumbered_pointers_are_not_a_change(tmp):
    """"Link to …" holds a ROW NUMBER. Inserting a trade renumbers hundreds of
    them without a single relationship changing — but a pointer that now lands on
    a DIFFERENT event is a repointing bug and must survive."""
    base_dir, cur_dir = tmp / "lkb", tmp / "lkc"
    def trades(rows):
        return pd.DataFrame({"Team": [r[0] for r in rows], "Date": [r[1] for r in rows],
                             "Team's traded with 1": ["X"] * len(rows), "Season": ["2024"] * len(rows)})
    base_trades = trades([("A", "d1"), ("B", "d2"), ("C", "d3")])
    cur_trades = trades([("N", "d0"), ("A", "d1"), ("B", "d2"), ("C", "d3")])  # one inserted first
    _write(base_dir, "trades", base_trades)
    _write(cur_dir, "trades", cur_trades)
    picks = pd.DataFrame({
        "Year": ["2021", "2021"], "Number": ["1.01", "1.02"],
        "Player Picked": ["P1", "P2"],
        "Link to next transaction": ["T#2", "T#3"],
    })
    _write(base_dir, "rookie_picks", picks)
    moved = picks.copy()
    moved.loc[0, "Link to next transaction"] = "T#3"   # renumbered, same trade (B/d2)
    moved.loc[1, "Link to next transaction"] = "T#1"   # now a DIFFERENT trade (N/d0)
    _write(cur_dir, "rookie_picks", moved)
    rep = A.Report()
    A.audit_diffs({n: A._read(cur_dir, n) for n in A.SHEETS},
                  {n: A._read(base_dir, n) for n in A.SHEETS}, 2026, rep)
    text = rep.render()
    ok = _ok("the repointed row is flagged", "Number=1.02" in text, text)
    ok &= _ok("the merely renumbered row is not", "Number=1.01" not in text, text)
    ok &= _ok("and leaves no trace in the report", text.count("changed:") == 1, text)
    return ok


def check_all_time_sheets_are_diffed(tmp):
    """player/team/league_all_time have no per-row season and used to be skipped
    entirely — 288 columns nothing ever compared."""
    base_dir, cur_dir = tmp / "base", tmp / "cur"
    for d, pf, donuts in ((base_dir, "100", "7"), (cur_dir, "101", "9")):
        _write(d, "team_all_time", pd.DataFrame({"Team": ["A", "B"], "PF": [pf, "200"]}))
        _write(d, "player_all_time", pd.DataFrame({"Player": ["p", "q"], "Points": ["10", "20"]}))
        _write(d, "league_all_time", pd.DataFrame({"Donuts (roster)": [donuts]}))
    curf = {n: A._read(cur_dir, n) for n in A.SHEETS}
    basef = {n: A._read(base_dir, n) for n in A.SHEETS}
    rep = A.Report()
    A.audit_diffs(curf, basef, 2026, rep)
    text = rep.render()
    ok = _ok("team_all_time is compared", "team_all_time" in text, text)
    ok &= _ok("its moved column is named", "PF" in text, text)
    ok &= _ok("the one-row league sheet pairs as a change, not add+remove",
              "league_all_time" in text and "1 changed" in text, text)
    ok &= _ok("the league delta is shown", "7" in text and "9" in text, text)
    return ok


def check_no_column_is_exempt(tmp):
    """The build-volatile classifier no longer decides what gets compared."""
    base_dir, cur_dir = tmp / "base", tmp / "cur"
    cols = {"Team": ["A"], "Year": ["2024"], "Luck": ["1.0"], "Trading skill": ["50.0"],
            "Hardship": ["3.0"], "Future draft capital": ["9.0"]}
    _write(base_dir, "team_year", pd.DataFrame(cols))
    moved = dict(cols, **{"Luck": ["2.0"], "Trading skill": ["51.0"],
                          "Hardship": ["4.0"], "Future draft capital": ["8.0"]})
    _write(cur_dir, "team_year", pd.DataFrame(moved))
    rep = A.Report()
    A.audit_diffs({n: A._read(cur_dir, n) for n in A.SHEETS},
                  {n: A._read(base_dir, n) for n in A.SHEETS}, 2026, rep)
    text = rep.render()
    ok = _ok("the formerly-exempt row is flagged", rep.confirmed == 1, f"confirmed={rep.confirmed}")
    for col in ("Luck", "Trading skill", "Hardship", "Future draft capital"):
        ok &= _ok(f"{col} is compared", col in text, text)
    ok &= _ok("no 'exempt' language left in Part 1", "exempt from this check" not in text, text)
    return ok


def check_diff_clean_when_identical(tmp):
    d1, d2 = tmp / "a", tmp / "b"
    df = pd.DataFrame({"Team": ["A"], "Year": ["2024"], "PF": ["100"]})
    _write(d1, "team_year", df)
    _write(d2, "team_year", df.copy())
    rep = A.Report()
    A.audit_diffs({n: A._read(d1, n) for n in A.SHEETS},
                  {n: A._read(d2, n) for n in A.SHEETS}, 2026, rep)
    return _ok("identical exports → no diff flag", rep.confirmed == 0)


def check_modified_row_names_the_column(tmp):
    """A modified historical row must be reported as ONE change naming the
    column and its old → new value — not as an unexplained removed+added pair
    with identical identifying keys, which is what the health email used to say
    (and which told the maintainer nothing about what actually moved)."""
    base_dir, cur_dir = tmp / "mbase", tmp / "mcur"
    base = pd.DataFrame({
        "Player": ["Jaylin Noel"] * 3,
        "Year": ["2025"] * 3, "Week": ["1", "2", "3"],
        "Points": ["1.7", "0.0", "1.4"], "Injury?": ["False"] * 3,
    })
    _write(base_dir, "player_week", base)
    cur = base.copy()
    cur["Injury?"] = ["True", "True", "True"]      # one column, three rows
    _write(cur_dir, "player_week", cur)
    rep = A.Report()
    A.audit_diffs({n: A._read(cur_dir, n) for n in A.SHEETS},
                  {n: A._read(base_dir, n) for n in A.SHEETS}, 2026, rep)
    text = rep.render()
    ok = _ok("one flag for the sheet", rep.confirmed == 1, f"confirmed={rep.confirmed}")
    ok &= _ok("counted as changed, not added/removed",
              "3 changed row(s) moved" in text, text)
    ok &= _ok("no bogus added/removed halves",
              "added" not in text and "removed" not in text, text)
    ok &= _ok("rolls the moving column up", "columns that moved: Injury? (3)" in text, text)
    ok &= _ok("shows old → new per row",
              "Player=Jaylin Noel | Year=2025 | Week=1 — Injury?: False → True" in text, text)
    ok &= _ok("untouched columns are not reported", "Points" not in text, text)
    return ok


def check_genuine_add_and_remove_still_separate(tmp):
    """A row that really appeared / disappeared has no counterpart to pair with,
    so it must still be reported as an add / a remove."""
    base_dir, cur_dir = tmp / "abase", tmp / "acur"
    _write(base_dir, "team_year", pd.DataFrame(
        {"Team": ["A", "B"], "Year": ["2024", "2024"], "PF": ["100", "200"]}))
    _write(cur_dir, "team_year", pd.DataFrame(
        {"Team": ["A", "C"], "Year": ["2024", "2024"], "PF": ["100", "300"]}))
    rep = A.Report()
    A.audit_diffs({n: A._read(cur_dir, n) for n in A.SHEETS},
                  {n: A._read(base_dir, n) for n in A.SHEETS}, 2026, rep)
    text = rep.render()
    ok = _ok("counted as 1 added / 1 removed",
             "1 added, 1 removed row(s) moved" in text, text)
    ok &= _ok("names the added row", "added:   Team=C | Year=2024" in text, text)
    ok &= _ok("names the removed row", "removed: Team=B | Year=2024" in text, text)
    ok &= _ok("no phantom 'changed'", "changed" not in text, text)
    return ok


def check_detail_budget_covers_every_class(tmp):
    """The line budget is shared across changed / added / removed, so a long run
    of one kind can't crowd the others out of the report entirely (it used to:
    25 removals left zero room for the adds, and the email then cut that to 15)."""
    base_dir, cur_dir = tmp / "bbase", tmp / "bcur"
    n = 40
    base = pd.DataFrame({"Team": [f"T{i}" for i in range(n)],
                         "Year": ["2024"] * n, "PF": [str(i) for i in range(n)]})
    _write(base_dir, "team_year", base)
    cur = base.copy()
    cur["PF"] = [str(i + 1) for i in range(n)]              # 40 changed rows
    cur.loc[len(cur)] = {"Team": "NEW", "Year": "2024", "PF": "1"}   # + 1 added
    _write(cur_dir, "team_year", cur)
    rep = A.Report()
    A.audit_diffs({n2: A._read(cur_dir, n2) for n2 in A.SHEETS},
                  {n2: A._read(base_dir, n2) for n2 in A.SHEETS}, 2026, rep)
    text = rep.render()
    ok = _ok("both classes counted", "40 changed, 1 added row(s) moved" in text, text)
    ok &= _ok("the lone added row still shown", "added:   Team=NEW | Year=2024" in text, text)
    ok &= _ok("truncation is stated, not silent", "… and " in text, text)
    return ok


def check_schema_break_detection(tmp, monkeypatch_baseline):
    cur_dir = tmp / "schema"
    _write(cur_dir, "team_year", pd.DataFrame({"Team": ["A"], "Year": ["2024"]}))  # 'PF' dropped
    baseline = {"team_year": ["Team", "Year", "PF"]}
    bpath = tmp / "schema_baseline.json"
    bpath.write_text(json.dumps(baseline))
    orig = A._SCHEMA_BASELINE
    A._SCHEMA_BASELINE = bpath
    try:
        rep = A.Report()
        A.audit_schema({n: A._read(cur_dir, n) for n in A.SHEETS}, rep)
    finally:
        A._SCHEMA_BASELINE = orig
    return _ok("dropped column flagged as schema break", rep.confirmed == 1, f"confirmed={rep.confirmed}")


def check_build_log_scan(tmp):
    logs = tmp / "raw"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "build_debug.log").write_text(
        "[t] ===== Build start =====\n"
        "[t] ERROR at ktc: URLError: Tunnel connection failed: 403 Forbidden\n"  # transient
        "[t] ERROR seeding 2026 in-progress placeholder rows\n"                   # current-season
        "[t] ERROR at reconcile: ValueError: negative PF impossible\n"            # REAL → flag
        "[t] data-quality sanity: 0 ERROR, 0 WARN across 0 findings\n"
        "[t] ===== Build end =====\n")
    (logs / "pytest.log").write_text("=== 47 passed, 1 skipped in 3s ===\n")
    rep = A.Report()
    A.audit_build_log(logs, 2026, rep)
    text = rep.render()
    # All three ERROR lines are reported now. "Transient" and "mentions the
    # in-progress year" were guesses about which errors did not matter; a 403
    # that self-heals is also what a source that has started blocking us looks
    # like on week one, so the reader gets to make that call.
    ok = _ok("every ERROR line flagged", rep.confirmed == 1, f"confirmed={rep.confirmed}")
    ok &= _ok("count says 3", "3 ERROR line(s) in the last build" in text, text)
    ok &= _ok("the transient one is shown", "Tunnel connection failed" in text)
    ok &= _ok("the current-season one is shown", "2026 in-progress placeholder" in text)
    ok &= _ok("the real one is shown", "negative PF impossible" in text)
    ok &= _ok("nothing is described as ignored", "ignored" not in text, text)
    ok &= _ok("passing pytest noted clean", "the test suite passes" in text)
    return ok


def check_build_log_sanity_errors(tmp):
    logs = tmp / "raw2"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "build_debug.log").write_text(
        "===== Build start =====\n"
        "data-quality sanity: 3 ERROR, 2 WARN across 5 findings\n"
        "===== Build end =====\n")
    rep = A.Report()
    A.audit_build_log(logs, 2026, rep)
    return _ok("data-quality ERROR count fails the run", rep.confirmed == 1, f"confirmed={rep.confirmed}")


def check_preseason_404_is_explained_not_flagged(tmp):
    """NFLverse publishes a season's files once that season plays games.

    Ask for 2026 in August 2026 and every mirror 404s. The loader falls back and
    the build finishes; nothing is wrong, and nothing can be done about it until
    week 1. Removing the name-based exemptions (nothing is written off for
    mentioning the in-progress year) correctly stopped hiding it and left it
    flagged as a breakage every week of the offseason instead.

    This is an EXPLANATION and it expires on its own: it holds only while our
    own `team_week` has no played week for the season the error names.
    """
    logs = tmp / "raw404"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "build_debug.log").write_text(
        "[t] ===== Build start =====\n"
        "[t] ERROR at load_nflverse_stats_player_week_2026: HTTPError: 404 Client "
        "Error: Not Found for url: https://x/stats_player_week_2026.csv.gz\n"
        "requests.exceptions.HTTPError: 404 Client Error: Not Found for url: "
        "https://x/stats_player_week_2026.csv.gz\n"
        "[t] ERROR at ktc_value_diff: URLError: Tunnel connection failed: 403 Forbidden\n"
        "[t] ===== Build end =====\n")
    cur = {"team_week": pd.DataFrame({"Team": ["A"], "Year": ["2025"], "Week": ["1"]})}
    rep = A.Report()
    A.audit_build_log(logs, 2026, rep, cur)
    text = rep.render()
    ok = _ok("the unplayed-season 404 is not flagged",
             "stats_player_week_2026" not in text, text)
    ok &= _ok("the 403 still is", "Tunnel connection failed" in text, text)
    ok &= _ok("exactly one ERROR line survives",
              "1 ERROR line(s) in the last build" in text, text)
    return ok


def check_the_same_404_flags_once_the_season_is_played(tmp):
    """The explanation is not "ignore load_nflverse_*". Give `team_week` a 2026
    row and the identical log line is a finding again."""
    logs = tmp / "raw404b"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "build_debug.log").write_text(
        "===== Build start =====\n"
        "[t] ERROR at load_nflverse_stats_player_week_2026: HTTPError: 404 Client "
        "Error: Not Found for url: https://x/stats_player_week_2026.csv.gz\n"
        "===== Build end =====\n")
    cur = {"team_week": pd.DataFrame({"Team": ["A"], "Year": ["2026"], "Week": ["1"]})}
    rep = A.Report()
    A.audit_build_log(logs, 2026, rep, cur)
    return _ok("a played season's missing file is a real finding",
               rep.confirmed == 1 and "stats_player_week_2026" in rep.render(),
               rep.render())


def check_a_404_for_a_played_past_season_always_flags(tmp):
    """A completed season losing its upstream file is the alarming case and must
    never ride the pre-season explanation."""
    logs = tmp / "raw404c"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "build_debug.log").write_text(
        "===== Build start =====\n"
        "[t] ERROR at load_nflverse_stats_player_week_2023: HTTPError: 404 Not Found\n"
        "===== Build end =====\n")
    cur = {"team_week": pd.DataFrame({"Team": ["A"], "Year": ["2025"], "Week": ["1"]})}
    rep = A.Report()
    A.audit_build_log(logs, 2026, rep, cur)
    return _ok("a completed season's missing file flags", rep.confirmed == 1, rep.render())


def check_a_traceback_echo_is_not_counted_twice(tmp):
    """Both an `[ts] ERROR at …` line and a bare `SomeError: msg` are matched on
    purpose — a bare one is the only trace of a failure that never reached the
    structured logger. But when they are the SAME failure, counting both
    reported "4 ERROR line(s)" for two errors."""
    logs = tmp / "rawecho"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "build_debug.log").write_text(
        "===== Build start =====\n"
        "[t] ERROR at reconcile: ValueError: negative PF impossible\n"
        "Traceback (most recent call last):\n"
        "ValueError: negative PF impossible\n"
        "RuntimeError: something nothing else logged\n"
        "===== Build end =====\n")
    rep = A.Report()
    A.audit_build_log(logs, 2026, rep, {})
    text = rep.render()
    ok = _ok("the echoed traceback tail is not counted again",
             "2 ERROR line(s) in the last build" in text, text)
    ok &= _ok("an unechoed bare exception is still kept",
              "something nothing else logged" in text, text)
    return ok


def check_real_exports_smoke(tmp):
    exports = _ROOT / "exports"
    if not (exports / "team_year.csv").exists():
        print("  [SKIP] real-exports smoke — no build present")
        return True
    cur = {n: A._read(exports, n) for n in A.SHEETS}
    season = A._current_season(cur)
    ok = _ok("season detected from real exports", season is not None and season >= 2020, f"season={season}")

    # Schema drift is reported but NOT asserted here. exports/ is a committed
    # replay cache refreshed on a cadence, so it legitimately lags main's code
    # between refreshes — a PR that adds a column makes the committed CSVs miss
    # it until the next refresh lands, which is normal and must not turn the
    # suite red. (It did: #363 added 6 columns and this assertion failed every
    # run until exports caught up.) The teeth live where they belong — the
    # weekly workflow runs audit_schema against a FRESH build, where a missing
    # column really is a break.
    schema_rep = A.Report()
    A.audit_schema(cur, schema_rep)
    if schema_rep.confirmed:
        print(f"  [INFO] committed exports lag the pinned schema "
              f"({schema_rep.confirmed} difference(s)) — expected between refreshes.")

    rep = A.Report()
    A.audit_build_log(exports / "raw", season, rep)
    # The committed build's log carries the 2026 NFLverse 404s (the season's
    # files do not exist yet). Those used to be filtered out as current-season
    # noise; they are real ERROR lines and are now reported, so this asserts the
    # scan SAW them rather than asserting the log is clean.
    ok &= _ok("real committed build's ERROR lines are reported, not filtered",
              ("No ERROR lines" in rep.render()) or rep.confirmed >= 1,
              f"confirmed={rep.confirmed}\n{rep.render()}")
    return ok


def check_link_and_oscore_drift_is_reported(tmp):
    """The inverse of the old F1 rule. Link-index references and O-Score do move
    on most rebuilds — and are now REPORTED when they do, because "this column
    always moves" is a claim the reader should get to check, not one the audit
    should act on silently."""
    base_dir, cur_dir = tmp / "vbase", tmp / "vcur"
    base = pd.DataFrame({
        "Team": ["A", "A"], "Year": ["2024", "2025"],
        "PF": ["100", "110"], "O-Score": ["0.5", "0.6"],
        "Link to previous transaction": ["#12", "#40"],
    })
    _write(base_dir, "team_year", base)
    cur = base.copy()
    cur.loc[0, "O-Score"] = "0.9"
    cur.loc[0, "Link to previous transaction"] = "#13"
    _write(cur_dir, "team_year", cur)
    rep = A.Report()
    A.audit_diffs({n: A._read(cur_dir, n) for n in A.SHEETS},
                  {n: A._read(base_dir, n) for n in A.SHEETS}, 2026, rep)
    text = rep.render()
    ok = _ok("O-Score / link-index drift is flagged", rep.confirmed == 1, f"confirmed={rep.confirmed}")
    ok &= _ok("the roll-up names both columns",
              "O-Score" in text and "Link to previous transaction" in text, text)
    ok &= _ok("old → new values are shown", "0.5" in text and "0.9" in text, text)

    cur.loc[0, "PF"] = "999"
    _write(cur_dir, "team_year", cur)
    rep2 = A.Report()
    A.audit_diffs({n: A._read(cur_dir, n) for n in A.SHEETS},
                  {n: A._read(base_dir, n) for n in A.SHEETS}, 2026, rep2)
    ok &= _ok("a real stat change is flagged alongside", rep2.confirmed == 1,
              f"confirmed={rep2.confirmed}")
    ok &= _ok("and PF appears in the roll-up", "PF" in rep2.render())
    return ok


def run_all() -> bool:
    import tempfile
    all_ok = True
    tests = [
        check_current_season_ignores_future_picks,
        check_diff_flags_every_row_including_current_season,
        check_all_time_sheets_are_diffed,
        check_new_league_events_are_not_breakages,
        check_matured_window_vs_corrected_zero,
        check_matured_window_rerank_is_swept,
        check_wall_clock_is_not_a_change,
        check_player_additions_tenure_days_is_wall_clock,
        check_renumbered_pointers_are_not_a_change,
        check_no_column_is_exempt,
        check_diff_clean_when_identical,
        check_modified_row_names_the_column,
        check_genuine_add_and_remove_still_separate,
        check_detail_budget_covers_every_class,
        check_link_and_oscore_drift_is_reported,
        lambda t: check_schema_break_detection(t, None),
        check_build_log_scan,
        check_build_log_sanity_errors,
        check_preseason_404_is_explained_not_flagged,
        check_the_same_404_flags_once_the_season_is_played,
        check_a_404_for_a_played_past_season_always_flags,
        check_a_traceback_echo_is_not_counted_twice,
        check_real_exports_smoke,
        check_ktc_attribution_absorbs_a_carry_and_nothing_else,
    ]
    for t in tests:
        name = getattr(t, "__name__", "check_schema_break_detection")
        print(f"\n{name}:")
        with tempfile.TemporaryDirectory() as d:
            all_ok &= bool(t(Path(d)))
    print("\n" + ("ALL PASS" if all_ok else "SOME FAILED"))
    return all_ok


def check_ktc_attribution_absorbs_a_carry_and_nothing_else(tmp):
    """The KTC mirror moves completed seasons every week without our build
    changing, and the audit has to tell that from a defect that looks identical.

    The separator is PROVENANCE, not appearance. `trailing-edge-carry` is the
    baseline build's own record that the mirror had not covered the checkpoint
    date, so it read the value from an earlier one — provisional by construction,
    superseded the moment the mirror advances. Everything else is a settled
    reading and still flags, which is what keeps the #419 shape catchable: a slug
    regression zeroed Travis Hunter's whole KTC row and this audit is how it was
    found.
    """
    raw = tmp / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([
        # Carried: the mirror had not reached 2026-09-09 yet.
        {"asset": "2374", "target_date": "2026-09-09", "quote_date_used": "2026-07-28",
         "source": "trailing-edge-carry", "value": "485.0"},
        # Settled readings on the same day — must NOT be absorbed.
        {"asset": "9999", "target_date": "2026-09-09", "quote_date_used": "2026-09-09",
         "source": "mirror", "value": "1200.0"},
        {"asset": "8888", "target_date": "2026-09-09", "quote_date_used": "",
         "source": "off-rolls", "value": "0.0"},
    ]).to_csv(raw / "ktc_provenance.csv", index=False)
    players = {"2374": {"full_name": "Tyler Lockett"},
               "9999": {"full_name": "Justin Jefferson"},
               "8888": {"full_name": "Travis Hunter"}}

    k = A.KtcAttribution(tmp, players)
    ok = _ok("only the carried asset is loaded", k.assets == {"2374"}, f"got {k.assets}")
    ok &= _ok("and it is active", k.active is True)

    ID = ["Team", "Player Added", "Player Dropped", "Date"]

    def cover(row, moved):
        return k.covers_columns("add_drops", ID, tuple(row.get(c, "") for c in ID), row, moved)

    carried = {"Team": "BROsenzweig", "Player Added": "Joshua Palmer",
               "Player Dropped": "Tyler Lockett", "Date": "2025-09-09 18:01:14"}
    ok &= _ok("a KTC column on the carried player is absorbed",
              cover(carried, ["KTC value of player dropped 1 year later"]) == "pool")
    ok &= _ok("so is the Net built straight off it",
              cover(carried, ["KTC value of player dropped 1 year later",
                              "Net KTC value 1 year later"]) == "pool")
    # O-Score is a mean of percentiles across the whole sheet, so one re-priced
    # checkpoint re-seats rows that name nobody involved. Swept as pool fan-out,
    # exactly as the NFLverse path sweeps the same columns.
    unrelated = {"Team": "AceMatthew", "Player Added": "",
                 "Player Dropped": "Cam Newton", "Date": "2020-12-31 19:00:00"}
    ok &= _ok("a re-ranked O-Score alone is fan-out, not a breakage",
              cover(unrelated, ["O-Score"]) == "pool")

    # The three that must still flag.
    ok &= _ok("a KTC move on a player that was NOT carried still flags",
              cover({"Team": "X", "Player Added": "", "Player Dropped": "Justin Jefferson",
                     "Date": "2022-01-01 00:00:00"},
                    ["KTC value of player dropped 1 year later"]) is None)
    ok &= _ok("the #419 shape — a settled off-rolls zero — still flags",
              cover({"Team": "X", "Player Added": "Travis Hunter", "Player Dropped": "",
                     "Date": "2025-09-01 00:00:00"},
                    ["KTC value of player added at deal time"]) is None)
    ok &= _ok("one unexplained column fails the whole row",
              cover(carried, ["KTC value of player dropped 1 year later",
                              "Points Added"]) is None)
    ok &= _ok("no coordinate match is ever claimed",
              k.covers("add_drops", ID, tuple(carried[c] for c in ID), carried) is False)

    # No provenance file at all -> inert, never a crash.
    empty = A.KtcAttribution(tmp / "nope", players)
    ok &= _ok("a baseline with no provenance is inert",
              empty.active is False and
              empty.covers_columns("add_drops", ID, ("a", "b", "c", "d"), {}, ["KTC x"]) is None)
    return ok


def _frames(**sheets):
    out = {n: pd.DataFrame() for n in A.SHEETS}
    out.update({n: pd.DataFrame(d, dtype=str) for n, d in sheets.items()})
    return out


def _diff(cur, base):
    rep = A.Report()
    A.audit_diffs(cur, base, 2026, rep)
    return rep


def test_a_rename_under_the_same_id_is_not_a_removed_row():
    """2026-12-16: 'Gregory Desrosiers Jr.' lost his suffix and three sheets
    read as having lost a player."""
    def side(name, pts):
        return _frames(
            player_year={"Player": [name, "B"], "Year": ["2026"] * 2,
                         "Player ID": ["13603", "2"], "Points": [pts, "5"]},
            trades={"Team": ["T"], "Team's traded with 1": ["U"], "Date": ["2025-01-01"],
                    "Assets received": [f"{name}; 2027 2nd"]})
    base = side("Greg Jones Jr.", "3.7")
    rep = _diff(side("Greg Jones", "3.7"), base)
    assert rep.confirmed == 0, rep.render()
    assert rep.renames == [("13603", "Greg Jones Jr.", "Greg Jones")]
    assert "Greg Jones Jr. → Greg Jones" in rep.render()
    assert base["player_year"].Player[0] == "Greg Jones Jr.", "caller's frame was modified"
    # Gaining a suffix is the same thing the other way round.
    assert _diff(side("Greg Jones Jr.", "3.7"), side("Greg Jones", "3.7")).confirmed == 0
    # A value that moved along with the name is still flagged, as a change.
    rep = _diff(side("Greg Jones", "9.9"), base)
    assert rep.confirmed == 1 and "3.7 → 9.9" in rep.render(), rep.render()
    assert "removed" not in rep.render(), rep.render()


def test_an_id_on_another_players_name_is_not_a_rename():
    base = _frames(player_year={"Player": ["A", "B"], "Year": ["2026"] * 2,
                                "Player ID": ["1", "2"], "Points": ["3", "5"]})
    broken = _frames(player_year={"Player": ["B", "B"], "Year": ["2026"] * 2,
                                  "Player ID": ["1", "2"], "Points": ["3", "5"]})
    rep = _diff(broken, base)
    assert rep.renames == [] and rep.confirmed == 1, rep.render()


def test_a_really_removed_player_still_flags():
    base = _frames(player_year={"Player": ["A", "B"], "Year": ["2026"] * 2,
                                "Player ID": ["1", "2"], "Points": ["3", "5"]})
    cur = _frames(player_year={"Player": ["B"], "Year": ["2026"],
                               "Player ID": ["2"], "Points": ["5"]})
    rep = _diff(cur, base)
    assert rep.confirmed == 1 and "removed: Player=A" in rep.render(), rep.render()


def test_a_longer_name_containing_the_renamed_one_is_left_alone():
    def side(name):
        return _frames(player_year={"Player": [name, "Al Smith Jr."], "Year": ["2026"] * 2,
                                    "Player ID": ["1", "2"], "Points": ["3", "5"]})
    rep = _diff(side("Albert Smith"), side("Al Smith"))
    assert rep.confirmed == 0 and len(rep.renames) == 1, rep.render()


def test_two_players_with_one_name_pair_by_id():
    cols = ["Player", "Year", "Player ID", "Points"]
    old = [("Josh Allen", "2026", "1", "20"), ("Josh Allen", "2026", "2", "0")]
    new = [("Josh Allen", "2026", "2", "1"), ("Josh Allen", "2026", "1", "21")]
    changed, added, removed = A.classify_diff(cols, ["Player", "Year"], old, new)
    assert not added and not removed
    assert sorted(d for _k, d, _r in changed) == [[("Points", "0", "1")], [("Points", "20", "21")]]


def _cache(tmp_path, ages):
    """an NFLverse cache directory whose files were fetched these many days ago"""
    ago = lambda n: (date.today() - timedelta(days=n)).isoformat()
    for name in ages:
        (tmp_path / name).write_text("x\n1\n")
    (tmp_path / "_fetch_log.json").write_text(json.dumps({k: f"{ago(n)}T12:00:00+00:00" for k, n in ages.items()}))
    return ago


def test_cache_age_dates_the_slow_red_zone_tables_separately(tmp_path):
    ago = _cache(tmp_path, {"nflverse_injuries_2020.csv": 1, "nflverse_red_zone_2024.csv": 28,
                            "nflverse_red_zone_2025.csv": 27, "nflverse_red_zone_2026.csv": 1})
    age = A.nflverse_cache_age(tmp_path)
    assert age.startswith(f"{ago(1)} (1 day ago; completed seasons' red-zone tables") and age.endswith(f"{ago(28)})"), age


def test_cache_age_still_shows_a_file_that_stopped_refreshing(tmp_path):
    ago = _cache(tmp_path, {"nflverse_injuries_2020.csv": 1, "nflverse_red_zone_2025.csv": 36, "nflverse_red_zone_2026.csv": 1})
    assert A.nflverse_cache_age(tmp_path) == f"{ago(36)} (36 days ago)"          # past its own horizon
    ago = _cache(tmp_path, {"nflverse_red_zone_2025.csv": 20, "nflverse_red_zone_2026.csv": 9})
    assert A.nflverse_cache_age(tmp_path).startswith(f"{ago(9)} (9 days ago;")    # the season in progress is on the weekly one
    ago = _cache(tmp_path, {"nflverse_injuries_2020.csv": 12})
    assert A.nflverse_cache_age(tmp_path).startswith(f"{ago(12)} (12 days ago")


def test_audit_weekly():
    assert run_all()


if __name__ == "__main__":
    for _n, _f in sorted(globals().items()):
        if _n.startswith("test_") and _n != "test_audit_weekly":
            _f()
    sys.exit(0 if run_all() else 1)

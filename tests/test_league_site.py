"""The league website generator (`lotg_support.league_site`).

- numbers carry the workbook's format (decimals, fraction vs 0-100 percent);
- the digest email parses into its sections, edits flagged;
- a full build (no forecast) writes valid JSON for every page, and it
  reconciles with the exports: every trades row lands on exactly one trade
  side, the head-to-head matrix is antisymmetric and matches team_week, the
  standings' games equal the regular-season weeks played, every team and
  every player has a page and player keys are unique;
- the Data page holds every sheet of exports/ whole (rows, columns, cells) and
  its downloads are the committed CSVs;
- future picks held reproduce team_year's "Future draft capital";
- every record row links to a page that exists (player, team, trade, matchup,
  pick), and every team-week has its matchup file;
- the live layer gets the league id, a name for every rostered Sleeper id and
  the traded picks the build already counted;
- privacy: nothing in the output carries a private marker (DM/chat exports,
  negotiation notes, manager profiles, credentials), and the shell never
  shadows docs/rate/ (the rating page and its vote collection).

`python tests/test_league_site.py --check-dir DIR` runs only the privacy scan
on a built site (the Pages workflow does this before uploading).
Skips cleanly without `exports/`. Run: python tests/test_league_site.py
"""
from __future__ import annotations

import functools
import json
import re
import sys
import tempfile
from pathlib import Path

import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "lib"))

from lotg_support import league_site as S  # noqa: E402

_HAVE_EXPORTS = (_ROOT / "exports" / "team_week.csv").exists()

# Anything that would mean private material reached the public site.
PRIVATE_MARKERS = re.compile(
    r"negotiation[-_ ]styles|manager[-_ ]profiles|sleeper[-_]chat|direct message|"
    r"smtp|app[-_ ]password|DIGEST_(?:SMTP|PASS|KEY)|BEGIN (?:RSA|OPENSSH) PRIVATE|"
    r"\bghp_[A-Za-z0-9]{20,}|okeimweiss@", re.I)


def _skip(reason: str) -> bool:
    print(f"  SKIP — {reason}")
    return True


@functools.lru_cache(maxsize=1)
def _built() -> Path:
    out = Path(tempfile.mkdtemp(prefix="lotg_site_")) / "site"
    S.build(out, forecast=False)
    return out


def _load(rel: str):
    return json.loads((_built() / "data" / rel).read_text(encoding="utf-8"))


def privacy_problems(site_dir: Path) -> list:
    problems = []
    for f in Path(site_dir).rglob("*"):
        if f.is_file() and f.suffix == ".xlsx":      # the published workbook: scan its XML parts
            import zipfile
            with zipfile.ZipFile(f) as z:
                for n in z.namelist():
                    if n.endswith(".xml"):
                        m = PRIVATE_MARKERS.search(z.read(n).decode("utf-8", errors="ignore"))
                        if m:
                            problems.append(f"{f.relative_to(site_dir)}:{n}: {m.group(0)!r}")
            continue
        if not f.is_file() or f.suffix not in (".json", ".html", ".js", ".css", ".txt", ".md", ".csv"):
            continue
        if any(part in ("rate",) for part in f.relative_to(site_dir).parts[:1]):
            continue        # docs/rate/ is published today already; it is not generated here
        m = PRIVATE_MARKERS.search(f.read_text(encoding="utf-8", errors="ignore"))
        if m:
            problems.append(f"{f.relative_to(site_dir)}: {m.group(0)!r}")
    return problems


# ---------------------------------------------------------------- pure logic

def test_column_format_follows_the_workbook():
    assert S.column_format("Win %") == {"d": 2, "p": "x"}
    assert S.column_format("Tanking") == {"d": 4}
    assert S.column_format("Number of trades") == {"d": 0}
    assert S.column_format("PF") == {"d": 2}
    assert S.column_format("Starter boom %") == {"d": 2, "p": "%"}
    assert S.column_format("Date") == {}


def test_clean_is_json_safe():
    import numpy as np
    assert S._clean(float("nan")) is None
    assert S._clean(np.int64(3)) == 3
    assert S._clean(np.float64(2.0)) == 2
    assert S._clean("N/A") is None
    assert S._clean(np.bool_(True)) is True


def test_digest_parser_reads_sections_and_flags_edits():
    html = """<h1>LOTG weekly digest — 2026 season, week 7</h1>
    <p>League site: y<br>Rate the board: x</p><p>The lede &amp; more.</p>
    <h2>Records</h2><h3>Single-week records (this week)</h3>
    <ul><li>A: <ul><li>one</li><li>two</li></ul></li><li>B did it.</li></ul>
    <h2>Changes from edits, not new data</h2><h3>Trades</h3><ul><li>C moved.</li></ul>"""
    p = S._DigestParser()
    p.feed(html)
    p._flush()
    assert p.title.startswith("LOTG weekly digest")
    assert p.lede == "The lede & more."
    secs = [s for s in p.sections if s["items"]]
    assert secs[0]["title"] == "Single-week records (this week)" and secs[0]["group"] == "Records"
    assert secs[0]["items"] == ["A: · one · two", "B did it."]
    assert secs[-1]["edits"] is True and not secs[0]["edits"]


def test_board_keeps_ties_only_when_they_fit():
    s = pd.Series([10, 9, 9, 8, 7, 7, 6])
    assert [(v, r) for _i, v, r in S.board(s, ascending=False)] == [(10, 1), (9, 2), (9, 2), (8, 4)]
    assert [(v, r) for _i, v, r in S.board(pd.Series([1, 1, 2, 3, 4, 5]), ascending=True)] == \
        [(1, 1), (1, 1), (2, 3), (3, 4), (4, 5)]
    assert S.board(pd.Series([3, 3, 3, 3, 3, 3]), ascending=False) == []


def test_still_counting_is_per_cell():
    today = pd.Timestamp("2026-11-07")
    picks = pd.DataFrame({
        "Year": [2025, 2026, 2027], "Number": ["3.08", "4.08", "1.??"],
        "Player Picked": ["Jalen Milroe", "Michael Trigg", "Unknown"], "Team": ["A", "A", "B"],
        "Link to next transaction": ["", "#170", ""],
        "Number of trades": [11, 10, 2], "Length of tenure on team": [414, 56, None],
        "KTC on draft day": [1, 2, None], "KTC 1 year after draft day": [5, None, None],
        "KTC 2 years after draft day": [6, None, None]})
    c = S.Counting("rookie_picks", picks, 2026, set(), today=today)
    assert not c.counting(0, "Number of trades") and not c.counting(1, "Number of trades")   # used picks
    assert c.counting(2, "Number of trades")                                                # not used yet
    assert c.counting(0, "Length of tenure on team") and not c.counting(1, "Length of tenure on team")
    assert not c.counting(0, "KTC on draft day")                                            # locked at the move
    assert not c.counting(0, "KTC 1 year after draft day")      # 2026-08-28 has passed
    assert c.counting(0, "KTC 2 years after draft day")         # 2027-08-28 has not
    adds = pd.DataFrame({"Date": ["2026-10-01", "2024-01-05"], "Date dropped/traded": ["", "2024-02-01"],
                         "Season": [2026, 2023], "Tenure (days)": [37, 27], "Price paid (FAAB)": [5, 1]})
    a = S.Counting("player_additions", adds, 2026, set(), today=today)
    assert a.counting(0, "Tenure (days)") and not a.counting(1, "Tenure (days)")
    assert not a.counting(0, "Price paid (FAAB)")


def test_trade_columns_run_on_their_own_clocks():
    clock = lambda c: S.column_clock("trades", c)
    assert clock("KTC value difference at deal time") == clock("Pick value received") == "fixed"
    assert clock("Avg PPG of received players in 5 games before trade") == "fixed"
    assert clock("Points added") == clock("Avg PPG of received players on team") == "held"
    assert clock("Avg PPG of sent players over same time") == "sent"
    assert clock("Change in pick value at draft time") == "draft"
    assert clock("Wins added") == clock("Trade impact score") == clock("O-Score") == "always"
    assert clock("KTC value difference 1 year later") == "checkpoint"
    assert S.column_clock("player_additions", "Total weeks as team starter (all stints)") == "team_now"
    assert S.column_clock("rookie_picks", "Avg career PPG") == "career"
    assert S.column_clock("add_drops", "Weeks between pickup and start") == "first_start"
    today = pd.Timestamp("2026-11-07")
    t = pd.DataFrame({"Team": ["A", "B", "C"], "Date": ["2026-03-01", "2025-07-01", "2020-07-01"],
                      "Season": [2026, 2025, 2020],
                      "Assets received": ["2027 1(B); X", "Y", "$5 FAAB"], "Assets retained now": ["X", "", ""],
                      "Player IDs received": ["1", "2", ""]})
    c = S.Counting("trades", t, 2026, set(), today=today)
    assert c.counting(0, "Change in pick value at draft time")      # a 2027 pick not drafted yet
    assert not c.counting(1, "Change in pick value at draft time")
    assert c.counting(0, "Points added") and not c.counting(1, "Points added")   # held vs gone
    assert not c.counting(1, "Avg PPG of sent players over same time")          # players came back, gone
    assert not c.counting(2, "Avg PPG of sent players over same time")          # no players, but > 4 years
    assert c.counting(1, "Wins added") and not c.counting(1, "KTC value difference at deal time")


def test_week_kinds():
    assert S.week_kind("Week 15") == "reg"
    assert S.week_kind("Semifinal") == S.week_kind("Final") == "playoffs"
    assert S.week_kind("3rd Place") == "third"            # not playoffs (user, 2026-11-02)
    assert S.week_kind("Toilet Semis") == S.week_kind("Toilet Final") == "toilet"
    assert S.week_kind("Toilet Trash") == "trash"


def test_shell_does_not_shadow_the_rating_page():
    names = {f.name for f in S.SHELL.iterdir()}
    assert {"index.html", "app.js", "style.css"} <= names
    assert "rate" not in names and "data" not in names
    assert (_ROOT / "docs" / "rate" / "index.html").exists()


# ---------------------------------------------------------------- a real build

def _build_writes_every_page():
    meta = _load("meta.json")
    assert meta["teams"] and meta["season"] >= 2026
    for team in meta["teams"]:
        t = _load(f"team/{S.slug(team)}.json")
        assert t["team"] == team and t["seasons"]["rows"]
    for rel in ("home.json", "h2h.json", "trades.json", "draft.json", "search.json"):
        assert _load(rel) is not None
    for sheet in S.RECORD_SHEETS:
        r = _load(f"records/{sheet}.json")
        assert r["columns"], sheet


def _every_trade_row_is_one_side():
    rows = pd.read_csv(_ROOT / "exports" / "trades.csv")
    trades = _load("trades.json")["trades"]
    sides = [(s["team"], t["season"]) for t in trades for s in t["sides"]]
    assert len(sides) == len(rows)
    ids = [t["id"] for t in trades]
    assert len(set(ids)) == len(ids)
    for t in trades:
        assert len({s["team"] for s in t["sides"]}) == len(t["sides"]) >= 2, t["id"]


def _head_to_head_matches_team_week():
    m = _load("h2h.json")
    tw = pd.read_csv(_ROOT / "exports" / "team_week.csv", low_memory=False).dropna(subset=["Opponent"])
    # a 2026+ two-week final is ONE game (its legs carry the round's result):
    # count its first leg only, and a round with no result yet not at all
    res = tw["Win?"].astype(str).str.lower()
    leg = (pd.to_numeric(tw.Year) >= 2026) & tw["Week Name"].isin(["Final", "3rd Place", "Toilet Final", "Toilet Trash"])
    first = pd.to_numeric(tw.Week) == pd.to_numeric(tw.Week).where(leg).groupby([tw.Team, tw.Year]).transform("min")
    tw = tw[res.isin(["true", "false"]) & (~leg | first)]
    win = tw["Win?"].astype(str).str.lower().eq("true")
    for key, c in m["cells"].items():
        a, b = key.split("|")
        other = m["cells"][f"{b}|{a}"]
        assert (c["w"], c["l"]) == (other["l"], other["w"]), (a, b)
        mask = (tw.Team == a) & (tw.Opponent == b)
        assert c["w"] == int(win[mask].sum()) and c["w"] + c["l"] == int(mask.sum())
        assert sum(c[k + "w"] for k in S.WEEK_KINDS) == c["w"]
        assert sum(c[k + "l"] for k in S.WEEK_KINDS) == c["l"]
    # each week type's record, summed over opponents, is the build's own team record
    ta = pd.read_csv(_ROOT / "exports" / "team_all_time.csv").set_index("Team")
    for team in m["teams"]:
        for kind, col in S.KIND_RECORD.items():
            w = sum(v[kind + "w"] for k, v in m["cells"].items() if k.split("|")[0] == team)
            l = sum(v[kind + "l"] for k, v in m["cells"].items() if k.split("|")[0] == team)
            assert f"{w}-{l}" == str(ta.at[team, col]), (team, col)


def _standings_count_regular_season_games():
    meta, home = _load("meta.json"), _load("home.json")
    tw = pd.read_csv(_ROOT / "exports" / "team_week.csv", low_memory=False)
    cur = tw[(pd.to_numeric(tw.Year, errors="coerce") == meta["season"])
             & tw["Week Name"].astype(str).str.startswith("Week ")]
    games = cur.groupby("Team").size()
    maxpf = pd.to_numeric(cur["Max PF"], errors="coerce").groupby(cur.Team).sum()
    for r in home["standings"]:
        assert r["w"] + r["l"] == games[r["team"]]
        assert abs(r["max_pf"] - maxpf[r["team"]]) < 0.01 and r["max_pf"] >= r["pf"] - 0.01
    assert sorted(r["rank"] for r in home["standings"]) == list(range(1, len(games) + 1))


def _players_have_unique_pages():
    idx = _load("search.json")
    keys = [r[1] for r in idx if r[0] == "p"]
    assert len(keys) == len(set(keys))
    pa = pd.read_csv(_ROOT / "exports" / "player_all_time.csv")
    names = {r[2] for r in idx if r[0] == "p"}
    assert set(pa.Player.dropna()) <= names
    files = {f.stem for f in (_built() / "data" / "player").iterdir()}
    assert set(keys) == files


def _usage_reaches_player_and_team_pages():
    """lotg_support.usage: a player's Usage table is his player_year seasons with
    usage data, and the team pages carry the starters' xFP (skips on exports
    that predate the columns)."""
    py = pd.read_csv(_ROOT / "exports" / "player_year.csv", low_memory=False)
    if "xFP" not in py.columns:
        return _skip("exports have no usage columns yet")
    idx = _load("search.json")
    key_of = {r[2]: r[1] for r in idx if r[0] == "p"}
    weeks = pd.to_numeric(py["Weeks with usage data"], errors="coerce").fillna(0)
    best = py.sort_values("xFP", key=lambda s: pd.to_numeric(s, errors="coerce"), ascending=False)
    name = next(n for n in best.Player if n in key_of)
    p = _load(f"player/{key_of[name]}.json")
    assert p["usage"]["cols"][:2] == ["Year", "Weeks with usage data"], p["usage"]["cols"]
    assert len(p["usage"]["rows"]) == int((weeks[py.Player == name] > 0).sum())
    assert "xFP" in p["summary"] and "Points minus xFP" in p["summary"]
    assert S.column_format("Avg snap %") == {"d": 2, "p": "x"}
    t = _load(f"team/{S.slug(_load('meta.json')['teams'][0])}.json")
    assert "Starters' xFP" in t["seasons"]["cols"] and "Starters' xFP" in t["weeks"]["cols"]


def _every_export_cell_is_on_the_site():
    """The Data page carries every sheet in exports/, every row and every column,
    and the downloads are the committed CSVs byte for byte."""
    import filecmp
    ix = _load("sheets/index.json")["sheets"]
    sheets = sorted(p.stem for p in (_ROOT / "exports").glob("*.csv"))
    assert [m["sheet"] for m in ix] == sheets
    for m in ix:
        csv = _ROOT / "exports" / f"{m['sheet']}.csv"
        df = pd.read_csv(csv, low_memory=False)
        assert m["cols"] == [str(c) for c in df.columns], m["sheet"]
        # the column picker groups and searches by the workbook's header topics
        assert m["topics"] is None or len(m["topics"]) == len(m["cols"]), m["sheet"]
        rows = [r for _, key, _n in m["chunks"] for r in _load(f"sheets/{m['sheet']}/{key}.json")["rows"]]
        assert len(rows) == len(df) == m["rows"], m["sheet"]
        assert all(len(r) == len(m["cols"]) for r in rows), m["sheet"]
        # every non-empty cell survives (numbers to the workbook's places and beyond)
        filled = int(df.notna().sum().sum())
        kept = sum(1 for r in rows for v in r if v is not None)
        assert kept >= filled - int((df.astype(str) == "N/A").sum().sum()), m["sheet"]
        assert filecmp.cmp(csv, _built() / m["csv"], shallow=False), m["sheet"]


def _held_picks_match_future_draft_capital():
    """Every future pick is held by exactly one team, and each team's holdings,
    weighted as the build weighs them, equal team_year's "Future draft capital"
    for the current season (the build's own pick ledger)."""
    pk = _load("picks.json")
    held = [tuple(p) for ps in pk["held"].values() for p in ps]
    assert len(held) == len(set(held)) == len(pk["years"]) * pk["rounds"] * len(pk["held"])
    ty = pd.read_csv(_ROOT / "exports" / "team_year.csv")
    if "Future draft capital" not in ty.columns:
        return
    cur = ty[pd.to_numeric(ty.Year, errors="coerce") == pk["season"]].set_index("Team")["Future draft capital"]
    w = {int(k): v for k, v in pk["weights"].items()}
    for team, ps in pk["held"].items():
        assert abs(sum(w[r] for _y, r, _o in ps) - float(cur[team])) < 1e-6, team


def _record_boards_follow_the_digest():
    """At most 5 per end, every week sheet split by week type, and a trade on
    a board at most once."""
    for sheet in S.RECORD_SHEETS:
        r = _load(f"records/{sheet}.json")
        for c in r["columns"]:
            for scope, b in c["scopes"].items():
                for end, rows in b.items():
                    assert len(rows) <= S.RECORD_DEPTH, (sheet, c["col"], scope, end)
                    ranks = [x[3] for x in rows]
                    assert ranks == sorted(ranks) and all(x <= S.RECORD_DEPTH for x in ranks)
        if sheet in ("team_week", "player_week"):
            assert r["scopes"] == ["all", *S.WEEK_KINDS, *S.EXTRA_VIEWS]
    tr = _load("records/trades.json")
    for c in tr["columns"]:
        for b in c["scopes"].values():
            for rows in b.values():
                keys = [(x[1][2], frozenset(x[1][:2])) for x in rows]   # date + the two teams
                assert len(keys) == len(set(keys)), c["col"]
    ktc = next(c for c in tr["columns"] if c["col"] == "KTC value difference at deal time")
    assert ktc.get("mirror") and "lo" not in ktc["scopes"]["all"]


def _every_detail_link_resolves():
    """Each record-board row links to a page that exists: the player's file,
    the week file holding both sides of the matchup, the trade, the pick."""
    out = _built() / "data"
    trade_ids = {t["id"] for t in _load("trades.json")["trades"]}
    draft = _load("draft.json")
    rows = {"rookie_picks": len(draft["rookie"]["rows"]), "non_rookie_picks": len(draft.get("startup", {"rows": []})["rows"])}
    seen = 0
    for sheet in S.RECORD_SHEETS:
        for c in _load(f"records/{sheet}.json")["columns"]:
            for b in c["scopes"].values():
                for board_rows in b.values():
                    for x in board_rows:
                        link = x[4]
                        if not link:
                            continue
                        seen += 1
                        kind, *rest = link.split("/")
                        if kind == "player":
                            assert (out / "player" / f"{rest[0]}.json").exists(), link
                        elif kind == "team":
                            assert (out / "team" / f"{rest[0]}.json").exists(), link
                        elif kind == "trades":
                            assert int(rest[0]) in trade_ids, link
                        elif kind in ("game", "week"):
                            wk = json.loads((out / "week" / f"{rest[0]}-{rest[1]}.json").read_text())
                            if kind == "game":
                                team = next(t for t in wk["teams"] if S.slug(t) == rest[2])
                                assert wk["teams"][team]["opp"] in wk["teams"], link
                        elif kind == "pick":
                            assert int(rest[1]) < rows[rest[0]], link
                        else:
                            raise AssertionError(link)
    assert seen > 1000
    # every team-week has its week file, with that team's lineup
    tw = pd.read_csv(_ROOT / "exports" / "team_week.csv", low_memory=False)
    for (y, w), g in tw.groupby(["Year", "Week"]):
        wk = json.loads((out / "week" / f"{int(y)}-{int(w)}.json").read_text())
        assert set(g.Team.astype(str)) <= set(wk["teams"]), (y, w)


def _live_layer_has_what_it_needs():
    """The page reads rosters and traded picks from Sleeper itself; the build
    must hand it the league id, a name for every id Sleeper can return for a
    roster, and the traded picks it already counted (so only later moves apply)."""
    meta = _load("meta.json")
    league = json.loads((_ROOT / "exports" / "snapshot" / f"season_{meta['season']}" / "league.json").read_text())
    assert meta["league_id"] == str(league["league_id"])
    names = _load("nfl_players.json")
    rosters = json.loads((_ROOT / "exports" / "snapshot" / f"season_{meta['season']}" / "rosters.json").read_text())
    rostered = {p for r in rosters for p in (r.get("players") or [])}
    assert rostered <= set(names), sorted(rostered - set(names))[:5]
    assert all(v[0] for v in names.values())
    pk = _load("picks.json")
    teams = set(meta["teams"])
    assert all(y in pk["years"] and o in teams and t in teams for y, _r, o, t in pk["sleeper_at_build"])


def _record_watch_inputs_are_right():
    """The live watch's boards reproduce the sheets, its kickoffs use Sleeper's
    team codes, and held picks carry per-pick FAAB values where the index loads."""
    lw = _load("live_watch.json")
    tw = pd.read_csv(_ROOT / "exports" / "team_week.csv", low_memory=False)
    pw = pd.read_csv(_ROOT / "exports" / "player_week.csv", low_memory=False)
    B, stats = lw["boards"], {s["id"]: s for s in lw["stats"]}
    num = lambda c: pd.to_numeric(tw[c], errors="coerce")
    # every team / game stat's league board is its team_week column's top 5
    for sid, s in stats.items():
        if s["kind"] in ("team", "game") and f"{sid}|h|all" in B and s["col"] in tw.columns:
            v = num(s["col"]) if s["kind"] == "team" else num(s["col"])[tw["Win?"].astype(str) == "True"]
            assert B[f"{sid}|h|all"][1] == [round(float(x), 4) for x in v.dropna().sort_values(ascending=False).head(5)], sid
            assert B[f"{sid}|h|all"][0] == int(v.notna().sum()), sid
    st = pw[pw["Starter/Bench"] == "Starter"]
    assert abs(B["p_st_ALL|h|all"][1][0] - pd.to_numeric(st.Points, errors="coerce").max()) < 1e-6
    wr = st[st.Position == "WR"]
    assert abs(B["p_st_WR|h|all"][1][0] - pd.to_numeric(wr.Points, errors="coerce").max()) < 1e-6
    assert B["pf|h|loss"][1][0] == round(float(num("PF")[tw["Win?"].astype(str) == "False"].max()), 4)
    assert {k.split("|")[2] for k in B} <= {"all", "win", "loss", "rookie"}   # user: no season / franchise / career versions
    # projection, comeback and streak stats are on the watch [per user, 2026-11-17]
    for sid in ("sl_proj", "sl_bold", "sl_cb", "cb_m_0", "cb_po_2"):
        assert sid in stats and f"{sid}|h|all" in B, sid
    assert stats["sl_proj"]["dep"] == "proj_own"                 # counts until kickoff, then locks
    # % of league points waits on every team's games, once the build carries it
    if "% of league points" in tw.columns:
        assert stats["lg_pct"]["dep"] == "league" and "lg_pct|h|all" in B and "lg_pct|l|all" in B
    # the positional averages and roster splits are on the watch once the build carries them
    if "Avg points from QBs (roster)" in tw.columns:
        for sid in ("avg_QB", "rfrom_WR", "rpct_TE", "ravg_RB"):
            assert sid in stats and f"{sid}|h|all" in B, sid
    streak_ids = {sid for sid, x in stats.items() if x.get("streak")}
    assert len(streak_ids) >= 30
    for kind in ("team", "player"):
        for who, d in lw["streaks"][kind].items():
            assert set(d) <= streak_ids and all(v[2] > 0 for v in d.values()), (kind, who)
    last = tw[tw.Year == tw.Year.max()].sort_values("Week").groupby("Team").tail(1).set_index("Team")
    sid = next(k for k, x in stats.items() if x.get("streak") == "Win streak")
    for t, d in lw["streaks"]["team"].items():
        if sid in d:
            assert d[sid][2] == int(last.loc[t, "Win streak"]), t
    for k, (n, vals, rows) in B.items():
        assert n >= 10 and len(vals) == len(rows) == 5, k
        assert vals == sorted(vals, reverse=k.split("|")[1] == "h"), k
        rt = lw["rows_p"] if stats[k.split("|")[0]]["kind"] == "player" else lw["rows_t"]
        assert all(0 <= r < len(rt) for r in rows), k
    # the stats the page recomputes live match their columns on every finished week
    key = ["Team", "Year", "Week"]
    s_ = st.assign(Points=pd.to_numeric(st.Points, errors="coerce"))
    live = pd.DataFrame({"Bench points": pw[pw["Starter/Bench"] != "Starter"].assign(P=pd.to_numeric(pw.Points, errors="coerce")).groupby(key).P.sum(),
                         "Players over 20 pts (starters)": s_.groupby(key).Points.apply(lambda x: (x > 20).sum()),
                         "Number of WR started": s_.groupby(key).Position.apply(lambda x: (x == "WR").sum())}).reset_index()
    m = tw.merge(live, on=key, suffixes=("", "_live"))
    for c in ("Bench points", "Players over 20 pts (starters)", "Number of WR started"):
        assert (abs(pd.to_numeric(m[c], errors="coerce").fillna(0) - m[c + "_live"].fillna(0)) < 0.02).all(), c
    if "% of league points" in tw.columns:     # the page: starters' points / every team's that week
        own = s_.groupby(key).Points.sum()
        lg = (own / own.groupby(level=["Year", "Week"]).transform("sum")).rename("lg_live").reset_index()
        m2 = tw.merge(lg, on=key)
        assert (abs(pd.to_numeric(m2["% of league points"], errors="coerce") - m2["lg_live"]) < 1e-4).all()
    codes = {v[2] for v in _load("nfl_players.json").values() if v[2]}
    for wk, teams in lw["kickoffs"].items():
        assert set(teams) <= codes, (wk, set(teams) - codes)           # e.g. LA must read LAR
        assert len(teams) >= 24, wk                                     # at most 8 teams on bye
    po = lw["playoff"]          # the predictions page's calendar
    assert po["semifinal_week"] == po["regular_weeks"] + 1 and po["final_weeks"] and po["teams"] == 4
    assert po["final_weeks"][0] == po["semifinal_week"] + 1
    pk = _load("picks.json")
    held = {f"{y}|{r}|{o}" for ps in pk["held"].values() for y, r, o in ps}
    assert set(pk.get("values", {})) <= held


def _output_has_nothing_private():
    assert privacy_problems(_built()) == []
    # the generator names no private source in its code (docstrings aside)
    import ast
    tree = ast.parse(Path(S.__file__).read_text(encoding="utf-8"))
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body
            and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    strings = [n.value for n in ast.walk(tree)
               if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]
    assert "plan" not in strings
    assert not [x for x in strings if re.search(r"plan/|memory|sleeper-chat|negotiation|\.claude", x, re.I)]


def test_built_site_reconciles():
    """One build (about 15 s), every reconciliation on it. One test, so pytest-xdist
    workers do not each build the site again."""
    if not _HAVE_EXPORTS:
        return _skip("no exports/")
    for check in (_build_writes_every_page, _every_trade_row_is_one_side,
                  _head_to_head_matches_team_week, _standings_count_regular_season_games,
                  _players_have_unique_pages, _usage_reaches_player_and_team_pages,
                  _every_export_cell_is_on_the_site,
                  _held_picks_match_future_draft_capital, _record_boards_follow_the_digest,
                  _every_detail_link_resolves, _live_layer_has_what_it_needs,
                  _record_watch_inputs_are_right,
                  _output_has_nothing_private):
        check()


def test_replay_sims_follows_the_rules():
    """league_site.replay_sims (and site/app.js simulateFull, its line-for-line twin):
    W + ½T then PF then name; 1v4 / 2v3 with the bonus to the higher seed (a tie
    after it goes to him); the final summed over its weeks."""
    import numpy as np
    names = ["d", "c", "b", "a"]
    # week 1 played: 0 beat 1, 2 tied 3. Week 2 simulated: 0 beat 2, 1 beat 3.
    obs = {1: [10000, 9000, 8000, 8000]}
    pairs = {1: [(0, 1), (2, 3)], 2: [(0, 2), (1, 3)]}
    # sims x weeks(2, 3=semi, 4=final) x teams, hundredths
    sims = np.array([[[9000, 9500, 8000, 7000],          # wk2: 0 beats 2, 1 beats 3
                      [10000, 9000, 9000, 10500],          # semi: d 10000+500 = a 10500, tie to d; c+500 beats b
                      [12000, 11000, 0, 0]]])              # final: 0 beats 1
    out = S.replay_sims(sims, [2, 3, 4], [0, 1, 2, 3], names, obs, pairs, 2, 4, 3, [4], 500)
    assert out["d"]["seed1"] == 1 and out["d"]["wins"] == 2.0
    assert out["c"]["wins"] == 1.0 and out["b"]["wins"] == 0.5 and out["a"]["wins"] == 0.5
    assert all(out[t]["playoffs"] == 1 for t in names)
    # 0 (10000+500) >= 3 (10500): the higher seed takes the tie
    assert out["d"]["final"] == 1 and out["a"]["final"] == 0
    assert out["c"]["final"] == 1 and out["d"]["title"] == 1 and out["c"]["title"] == 0
    # seeds there: d, c, then b over a on PF (16000 v 15000). Make PF equal and the
    # name decides: "a" becomes seed 3 (v c), "b" seed 4 (v d)
    sims2 = sims.copy()
    sims2[0, 0, 3] = 8000                                  # a's PF -> 16000, still loses to c
    sims2[0, 1] = [0, 0, 100, 600]                         # semi scores: index 2 = b, 3 = a
    o2 = S.replay_sims(sims2, [2, 3, 4], [0, 1, 2, 3], names, obs, pairs, 2, 4, 3, [4], 500)
    # d (0 + 500) v b (100): d; c (0 + 500) v a (600): a
    assert o2["d"]["final"] == 1 and o2["a"]["final"] == 1 and o2["b"]["final"] == 0, o2


def test_site_forecast_is_its_own_odds():
    """The odds on the home page are counted from exactly the simulated seasons the
    predictions page replays, and they match the forecast's own float odds."""
    if not _HAVE_EXPORTS:
        return _skip("no exports/")
    import warnings
    from lotg_support import forecast as F
    year = int(S.Site().season)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        o = S.forecast_odds(year, sims=600)
    if not o or "error" in o:
        return _skip(f"forecast did not run: {o and o.get('error')}")
    arr, sim = o.pop("_sims"), o["sim"]
    assert arr.dtype.str == "<i2" and arr.shape == (600, len(sim["weeks"]), len(sim["teams"]))
    assert set(sim["rates"]) and 0 < sim["slope"] < 3
    fc = F.forecast(year, sims=600)
    own = {x.team: x for x in fc.odds}
    for r in o["odds"]:
        # rounding to a tenth of a point can flip a near-tie; 600 sims, allow 1.5 points
        assert abs(r["playoffs"] - own[r["team"]].playoffs) <= 1.5, (r, own[r["team"]].playoffs)
        assert abs(r["champion"] - own[r["team"]].champion) <= 1.5, (r, own[r["team"]].champion)


def test_shell_assets_are_versioned():
    """A deploy must not hide behind a browser's cached app.js: index.html asks
    for each asset with a hash of its contents."""
    import hashlib
    out = Path(tempfile.mkdtemp(prefix="lotg_shell_"))
    S.copy_shell(out)
    html_text = (out / "index.html").read_text(encoding="utf-8")
    for name in ("app.js", "style.css"):
        v = hashlib.sha1((S.SHELL / name).read_bytes()).hexdigest()[:10]
        assert f'"{name}?v={v}"' in html_text, name
    # and the build stamp every data request carries
    assert re.search(r'window\.SITE_BUILD="\d{14}"</script>\s*<script src="app\.js', html_text)


def test_player_pages_carry_game_logs_and_full_seasons():
    """Player pages: a game log newest first (rostered weeks carry the league team and role),
    and the seasons table has the whole NFL season's points."""
    out = _built()
    if out is None:
        return
    pages = list((out / "data" / "player").glob("*.json"))
    assert pages
    seen_log = 0
    for f in pages[:200]:
        p = json.loads(f.read_text(encoding="utf-8"))
        g = p.get("games")
        assert g is not None and "Points" in g["cols"] and "Role" in g["cols"], f.name
        keys = [(r[0], r[1]) for r in g["rows"]]
        assert keys == sorted(keys, reverse=True), f.name
        ri, ti = g["cols"].index("Role"), g["cols"].index("Team")
        for r in g["rows"]:
            assert (r[ti] is not None) == (r[ri] in ("Starter", "Bench")), (f.name, r)
        seen_log += bool(g["rows"])
        assert "Points (full season)" in p["seasons"]["cols"], f.name
    assert seen_log


def test_week_pages_flag_why_a_player_sat():
    """Matchup pages: each player carries Out / IR / Bye / Suspension (or none), from the
    player_week flags (IR = on NFL reserve that week, nflverse weekly rosters)."""
    out = _built()
    if out is None:
        return
    seen = set()
    for f in sorted((out / "data" / "week").glob("*.json"))[:40]:
        for side in json.loads(f.read_text(encoding="utf-8"))["teams"].values():
            for pl in side["players"]:
                assert len(pl) >= 9, f.name
                assert pl[8] in (None, "Out", "IR", "Bye", "Suspension"), (f.name, pl)
                seen.add(pl[8])
    assert {"Out", "Bye"} <= seen


def test_ktc_snapshot_keeps_players_and_generic_picks():
    """The trade calculator's KTC file: superflex value, month-ago value and position rank
    by Sleeper id; only the Early / Mid / Late round picks (not slot or 'pickNNNpi' rows)."""
    rows = [
        {"sleeper_id": "9221", "position": "RB", "sf_trade_value": 9998, "last_month_value_sf": 9999, "sf_position_rank": 1, "date": "2026-11-18T08:01:53Z"},
        {"sleeper_id": None, "position": "QB", "sf_trade_value": 500},
        {"full_name": "2027 Early 1st", "position": "PI", "sf_trade_value": 6648, "last_month_value_sf": 6891},
        {"full_name": "2026 Pick 1.01", "position": "PI", "sf_trade_value": 7000},
        {"full_name": "2026 pick101pi", "position": "PI", "sf_trade_value": 7000},
        {"sleeper_id": "1", "position": "K", "sf_trade_value": 1},
    ]
    k = S.ktc_snapshot_from(rows)
    assert k["players"] == {"9221": [9998, 9999, 1]}
    assert k["picks"] == {"2027 Early 1st": [6648, 6891]}
    assert k["as_of"] == "2026-11-18"
    assert S.ktc_snapshot_from([]) is None


def test_shell_keeps_its_basics():
    """The 2026-11 UX pass: the shell carries a skip link, a labelled search, the
    web-app manifest (copied with the shell), and every route the menu links to
    exists in app.js; every table header can be sorted from the keyboard."""
    out = Path(tempfile.mkdtemp(prefix="lotg_shell_"))
    S.copy_shell(out)
    html_text = (out / "index.html").read_text(encoding="utf-8")
    assert 'class="skip"' in html_text and 'for="q"' in html_text
    assert (out / "manifest.webmanifest").exists() and 'rel="manifest"' in html_text
    json.loads((out / "manifest.webmanifest").read_text(encoding="utf-8"))
    app = (S.SHELL / "app.js").read_text(encoding="utf-8")
    routes = re.search(r"const routes = \{(.*?)\};", app, re.S).group(1)
    for href in re.findall(r'href="#/([a-z]+)"', html_text):
        assert href == "mine" or re.search(rf"\b{href}\b", routes), href
    assert 'aria-sort=' in app and 'tabindex="${c.nosort ? -1 : 0}"' in app


def test_privacy_scan_catches_a_leak():
    d = Path(tempfile.mkdtemp(prefix="lotg_leak_"))
    (d / "data").mkdir()
    (d / "data" / "x.json").write_text('{"note": "see negotiation-styles.md"}')
    assert privacy_problems(d)


def test_an_undecided_game_is_neither_won_nor_lost():
    """Leg 1 of a 2026+ two-week final: a blank Win? is None, never a loss."""
    from lotg_support.league_site import _result
    assert [_result(v) for v in (True, "True", False, "false", float("nan"), None, "")] == \
        [True, True, False, False, None, None, None]


TESTS = [
    test_an_undecided_game_is_neither_won_nor_lost,
    test_column_format_follows_the_workbook,
    test_clean_is_json_safe,
    test_digest_parser_reads_sections_and_flags_edits,
    test_board_keeps_ties_only_when_they_fit,
    test_week_kinds,
    test_still_counting_is_per_cell,
    test_trade_columns_run_on_their_own_clocks,
    test_shell_does_not_shadow_the_rating_page,
    test_built_site_reconciles,
    test_shell_assets_are_versioned,
    test_privacy_scan_catches_a_leak,
]


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--check-dir":
        bad = privacy_problems(Path(sys.argv[2]))
        for b in bad:
            print("PRIVATE:", b)
        sys.exit(1 if bad else 0)
    for fn in TESTS:
        print(f"{fn.__name__}:")
        fn()
        print("  ok")
    print("\nall league-site checks passed")

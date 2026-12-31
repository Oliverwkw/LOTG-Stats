"""FAAB-unit values (`lotg_support.faab_value`) and rating-page votes (`lotg_support.faab_votes`).

- every rule's bounds and fitted strength respect its sign lock (an injury can only lower a value, ...);
- the committed params reproduce the board they were fitted on (top of the 2026-10-24 board) and beat the
  rules-off baseline on BOTH the league's trades and its cuts — the system has to explain history, not
  just the calls;
- the league calls still mostly pass (a regression floor, not a target);
- every trade/cut in evidence.json resolves to an inputs row;
- votes are a capped signal: one answer per team per question, own players halved, non-members quartered,
  one team's share capped, the term's weight grows with answers and teams and never passes VOTE_MAX;
- the page's board.json / questions.json are in sync with the committed inputs and params.

No network. Run: python tests/test_faab_value.py
"""
from __future__ import annotations

import csv
import io
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "lib"))

from lotg_support import faab_calls as LC  # noqa: E402
from lotg_support import faab_value as F  # noqa: E402
from lotg_support import faab_votes as FV  # noqa: E402

REF = F.DATA / f"reviewed_board_{LC.CALLS_DATE}.csv"


def test_sign_locks_hold_for_bounds_and_params():
    p = F.load_params()
    for k in F.RAISE_ONLY:
        assert F.BOUNDS[k][0] >= 0 and p[k] >= 0, k
    for k in F.LOWER_ONLY:
        assert F.BOUNDS[k][1] <= 0 and p[k] <= 0, k
    for k, (lo, hi) in F.BOUNDS.items():
        assert lo - 1e-9 <= p[k] <= hi + 1e-9, (k, p[k], lo, hi)


def test_board_reproduces_and_beats_rules_off_on_trades_and_cuts():
    R = F.load_inputs(); p = F.load_params()
    T = F.board(R, p, as_of=LC.CALLS_DATE).set_index("name").V
    # 704 = the reviewed board; the weekly rebuild can qualify more players as of
    # the calls date (2026-10-28: 706, Darius Cooper + Ryan Flournoy) but never drop one
    assert T.index.is_unique and len(T) >= 704, len(T)
    # the weekly rebuild rewrites inputs.csv, so no exact dollars: the top 3 stay these three, inside the top-3 call's band
    top3 = set(T.sort_values(ascending=False).index[:3])
    assert top3 == {"Jahmyr Gibbs", "Bijan Robinson", "Josh Allen"}, top3
    for n in top3:
        assert 3700 <= T[n] <= 4300 * np.exp(LC.RANGE_TOL), (n, T[n])      # his call's own tolerance
    ev = F.Evidence.load()
    fitted, off = F.apply_rules(ev.E, p), F.apply_rules(ev.E, dict(F.P0))
    assert F.trade_err(fitted, ev.trades)[0] < F.trade_err(off, ev.trades)[0]
    assert F.cut_err(fitted, ev.cuts) < F.cut_err(off, ev.cuts)
    assert len(ev.trades) >= 200 and len(ev.cuts) >= 1000
    # the summer unsigned flag marks only players off the Week-1 roster, not everyone between June 1 and kickoff
    summer = R[R.e_x_offseason > 0]
    assert len(summer) >= 100 and (summer.e_x_unsigned > 0).mean() < 0.15, (summer.e_x_unsigned > 0).mean()


def test_calls_regression_floor():
    ev = F.Evidence.load(); T = ev.Ts[ev.call_boards[LC.CALL_DATES[0]]]
    t = LC.calls(F.call_values(ev, F.load_params()), pd.read_csv(REF).set_index("name").V, set(T.name[T.pos == "QB"]))
    assert sum(x == 0 for _, x in t) >= 85, [n for n, x in t if x > 0]


def test_every_call_names_a_board_player():
    """a call whose name is not on its board is skipped without a word (Kenneth Walker vs Kenneth Walker III hid
    9 calls until 2026-11-22): every name a call reads must resolve"""
    ev = F.Evidence.load(); p = F.load_params(); T = ev.Ts[ev.call_boards[LC.CALL_DATES[0]]]
    LC.MISSING.clear()
    LC.calls(F.call_values(ev, p), pd.read_csv(REF).set_index("name").V, set(T.name[T.pos == "QB"]))
    LC.row_calls(ev.R, ev.values(p))
    assert not LC.MISSING, sorted(LC.MISSING)
    assert LC.resolve("Kenneth Walker", pd.Index(["Kenneth Walker III"])) == "Kenneth Walker III"


def test_evidence_resolves_to_inputs():
    R = F.load_inputs(); ev = json.load(open(F.DATA / "evidence.json"))
    keys = set(zip(R.sid, R.date))
    missing = [k for k in ev["cuts"] if tuple(k) not in keys] + [k for t in ev["trades"] for s in t["sides"] for k in s["players"] if tuple(k) not in keys]
    assert not missing, missing[:5]
    assert (R.date == ev["as_of"]).sum() > 600


def _votes(rows):
    buf = io.StringIO(); w = csv.writer(buf, lineterminator="\n")
    w.writerow(FV.FIELDS); w.writerows([[r.get(f, "") for f in FV.FIELDS] for r in rows])
    return FV.read_responses(buf.getvalue())


def _pair(team, q, ans, own="", t="10/27/2026 10:00:00"):
    return dict(timestamp=t, team=team, question_id=q, kind="pair", board_date="2026-10-24", player_a="A1", player_b="B1",
                shown_a=500, shown_b=500, answer=ans, own=own)


def test_votes_dedupe_own_guest_and_team_cap():
    df = FV.weighted(_votes([_pair("Oliverwkw", "q1", "B", t="10/27/2026 09:00:00"), _pair("Oliverwkw", "q1", "A"),
                             _pair("plehv79", "q1", "A", own="A"), _pair(FV.GUEST, "q1", "A"), _pair("Nobody", "q1", "A")]))
    assert len(df) == 3                                              # latest per team, unknown team dropped
    w = df.set_index("team").w
    assert w["plehv79"] < w["Oliverwkw"] and w[FV.GUEST] < w["plehv79"]
    many = FV.weighted(_votes([_pair("Oliverwkw", f"q{i}", "A") for i in range(50)] + [_pair(t, "q0", "A") for t in FV.TEAMS[:3]]))
    share = many.groupby("team").w.sum() / many.w.sum()
    assert share.max() <= FV.TEAM_CAP + 1e-4


def test_vote_strength_grows_needs_teams_and_is_capped():
    one = FV.weighted(_votes([_pair("Oliverwkw", f"q{i}", "A") for i in range(2000)]))
    eight = FV.weighted(_votes([_pair(t, f"q{i}", "A") for t in FV.TEAMS for i in range(400)]))
    few = FV.weighted(_votes([_pair(t, f"q{i}", "A") for t in FV.TEAMS for i in range(3)]))
    assert FV.strength(one) <= FV.VOTE_MAX / FV.FULL_TEAMS + 1e-9      # one team alone: a quarter of the cap at most
    assert FV.strength(few) < FV.strength(eight) < FV.VOTE_MAX
    assert FV.VOTE_MAX < F.W_TRADES and FV.VOTE_MAX < F.W_CUTS


def test_vote_loss_direction():
    C = FV.consensus(FV.weighted(_votes([_pair(t, "q1", "A") for t in FV.TEAMS])))
    c = C.iloc[0].to_dict()
    assert FV.q_loss(c, pd.Series({"A1": 600.0, "B1": 400.0})) == 0
    assert FV.q_loss(c, pd.Series({"A1": 400.0, "B1": 600.0})) > 0
    rows = [dict(timestamp="10/27/2026 10:00:00", team=t, question_id="p1", kind="pair", board_date="2026-10-24", player_a="A1",
                 player_b="B1", shown_a=1000, shown_b=900, verdict_a="lower", amount_a=500, verdict_b="higher") for t in FV.TEAMS]
    sig = FV.signals(_votes(rows))
    assert set(sig.question_id) == {"p1:a", "p1:b"}                  # no pick made -> two price checks, no pair signal
    pr = FV.consensus(FV.weighted(sig)).set_index("question_id")
    assert abs(pr.loc["p1:a", "target"] - 500) < 1 and abs(pr.loc["p1:b", "target"] - 1200) < 1


def test_price_verdicts_are_directions_amounts_are_targets():
    """'too low' / 'too high' say only that the shown value is not right in that direction (no cap, no minimum);
    a typed amount is a target (+-15%); 'about right' is +-15% of the value shown"""
    def check(verdict, amount=""):
        r = dict(timestamp="10/27/2026 10:00:00", team="Oliverwkw", question_id="v1", kind="pair", board_date="2026-10-24",
                 player_a="A1", player_b="B1", shown_a=300, shown_b=300, verdict_a=verdict, amount_a=amount)
        c = FV.consensus(FV.weighted(FV.signals(_votes([r])))).set_index("question_id").loc["v1:a"].to_dict()
        return lambda v: FV.q_loss(c, pd.Series({"A1": float(v)}))
    low = check("higher")
    assert low(301) == 0 and low(1000) == 0 and low(5000) == 0 and low(250) > 0
    high = check("lower")
    assert high(299) == 0 and high(50) == 0 and high(400) > 0
    right = check("right")
    assert right(320) == 0 and right(280) == 0 and right(400) > 0 and right(200) > 0
    typed = check("higher", "2000")
    assert typed(2100) == 0 and typed(1000) > 0 and typed(3000) > 0


def test_qb_rules_reach_only_their_players():
    """QB rules move only QBs; the IR healthy-role blend moves only players on IR/PUP; a QB opening needs a QB who
    has played well (a backup behind the same aging starter gets nothing)"""
    R = F.load_inputs(); p = F.load_params(); T = R[R.date == R.date.max()].reset_index(drop=True)
    X = F.characteristics(T, p["youth_age"]); qb = T.pos.values == "QB"
    for k in ("qb_pedigree", "qb_starter", "qb_played"):
        assert (X[k][~qb] == 0).all(), k
    for k in ("qb_pedigree", "qb_starter", "qb_opening"):
        assert k in F.RAISE_ONLY and F.BOUNDS[k][0] >= 0
    v1, v0 = F.apply_rules(T, p), F.apply_rules(T, dict(p, ir_no_double=0.0))
    moved = np.abs(v1 / np.maximum(v0, 1e-9) - 1) > 1e-9
    assert not moved[X["ir"] == 0].any()
    o = X["qb_played"] * X["opening"]
    assert ((o > 0) <= ((X["qb_played"] > 0) & (X["opening"] > 0))).all()
    # the QB opening fades out with experience: nothing from a QB's fifth season (exp 4) on
    assert (X["qb_early"][T.exp.fillna(0).values >= 4] == 0).all() and (X["qb_early"][T.exp.fillna(0).values <= 1] == 1).all()
    vq, vq0 = F.apply_rules(T, p), F.apply_rules(T, dict(p, qb_opening=0.0))
    assert not (np.abs(vq / np.maximum(vq0, 1e-9) - 1) > 1e-9)[(X["qb_early"] == 0) | ~qb].any()


def test_trade_note_rules_reach_only_their_players():
    """TE line: veteran TEs only; regression: only players past the age start; the replacement line spares 25-and-under (but not a WR who has had no starter's role);
    'no NFL team' never charges a player on a roster"""
    R = F.load_inputs(); p = F.load_params(); T = R.reset_index(drop=True)
    X = F.characteristics(T, p["youth_age"]); age = T.age.values; exp_ = T.exp.fillna(0).values; pos = T.pos.values
    assert np.isnan(X["te_x"][(pos != "TE") | (exp_ < 3)]).all()
    a0 = np.where(pos == "RB", 26.0, 28.0)
    assert (X["regress"][np.nan_to_num(age, nan=0) <= a0] == 0).all() and (X["regress"] >= 0).all() and (X["regress"] <= 1).all()
    assert "te_line" in F.LOWER_ONLY and F.BOUNDS["te_line"][1] <= 0 and 0 <= F.BOUNDS["regress"][0]
    # dud games: receivers only; peak share: young receivers only; slump: non-QBs in their first four seasons
    assert (X["duds"][~np.isin(pos, ["WR", "TE"])] == 0).all() and (X["peak_share"][~np.isin(pos, ["WR", "TE"]) | (np.nan_to_num(age, nan=99) >= 25)] == 0).all()
    assert (X["slump"][(pos == "QB") | (exp_ > 3)] == 0).all()
    assert "duds" in F.LOWER_ONLY and "slump" in F.LOWER_ONLY and "peak_share" in F.RAISE_ONLY
    _, terms, _ = F.apply_rules(T, p, explain=True)
    assert (terms["replacement line"][(np.nan_to_num(age, nan=99) <= 25) & (X["wr_no_role"] == 0)] == 0).all()   # a WR without a starter's role is not spared
    assert (terms["no NFL team"][X["rostered"] > 0] == 0).all()
    assert (terms["te_line"][np.isnan(X["te_x"])] == 0).all()
    # the old-player decline (old_cliff, rec_age) never reaches a QB or a player whose usage did not drop
    assert (X["old_cliff"][pos == "QB"] == 0).all() and (X["rec_age"][pos == "QB"] == 0).all()
    assert "old_cliff" in F.LOWER_ONLY and F.BOUNDS["rec_age"][0] >= 0
    # the boom-week boost reaches only TEs under 29; the WR no-role flag only WRs
    assert (X["boom_week"][(pos != "TE") | (np.nan_to_num(age, nan=99) >= 29)] == 0).all() and "boom_week" in F.RAISE_ONLY
    assert (X["wr_no_role"][pos != "WR"] == 0).all()
    # a fresh start (followed his coach) is offseason-only, non-QB, under 28
    assert (X["fresh"][(pos == "QB") | (np.nan_to_num(age, nan=99) >= 28) | (T.e_x_moved_off.fillna(0).values == 0)] == 0).all() and "fresh_start" in F.RAISE_ONLY
    # ... and only for a player who would otherwise be under FRESH_MAX
    T2 = T[X["fresh"] > 0].reset_index(drop=True)
    if len(T2):
        v_no, t_no, _ = F.apply_rules(T2, dict(p, fresh_start=0.0), explain=True)
        _, t2, _ = F.apply_rules(T2, p, explain=True)
        assert ((t2["fresh_start"] > 0) <= (v_no < F.FRESH_MAX)).all()
    assert (terms["boom_week"][X["boom_week"] == 0] == 0).all()


def test_winter_smooth_spreads_a_january_rollover():
    """after the fantasy season a mid-priced player's overnight reset is spread over weeks; expensive players, other
    months and the days from the end of March on are untouched, and no row uses a later one"""
    d = pd.date_range("2025-01-05", "2025-04-05"); n = len(d); roll = d >= pd.Timestamp("2025-01-20")
    R = pd.DataFrame(dict(sid=["a"] * n + ["b"] * n, date=list(d) * 2))
    V = np.r_[np.where(roll, 100.0, 120.0 * 3), np.where(roll, 2000.0, 3000.0)]
    out = F.winter_smooth(V, R); a, b = out[:n], out[n:]
    k = int(np.argmax(roll))
    assert a[k] > 250 and np.all(np.diff(a[k:]) <= 1e-9)          # no overnight crash, then a steady slide
    assert abs(a[-1] - 100) < 1e-6 and np.allclose(a[:3], V[:3])   # April = the plain value; before Jan 8 too
    assert np.allclose(b, V[n:])                                   # over $500: untouched
    cut = R.iloc[: k + 10]; assert np.allclose(F.winter_smooth(V[: k + 10], cut), out[: k + 10])
    S = R.assign(date=R.date + pd.DateOffset(months=8)); assert np.allclose(F.winter_smooth(V, S), V)


def test_rookie_backup_reaches_vet_rbs_and_follows_the_workload():
    """non-rookie RBs with a paid same-team rookie only; an early workload drop raises it, a kept workload late fades it,
    a rookie's low usage never matters (the rule reads the vet's own usage)"""
    R = F.load_inputs(); p = F.load_params(); T = R.reset_index(drop=True)
    X = F.characteristics(T, p["youth_age"]); pos = T.pos.values; exp_ = T.exp.fillna(0).values
    assert (X["rookie_backup"][~np.isin(pos, F.BACKUP_POS) | (exp_ < 1) | (T.e_x_rookie_backup.fillna(0).values == 0)] == 0).all()
    assert "rookie_backup" in F.LOWER_ONLY and F.BOUNDS["rookie_backup"][1] <= 0
    base = dict(pos="RB", exp=3.0, age=26.0, injury="", e_x_rookie_backup=250.0)
    rows = [dict(base, e_x_cur_games=np.nan, e_x_rookie_backup_held=np.nan),     # preseason: spend only
            dict(base, e_x_cur_games=2.0, e_x_rookie_backup_held=0.55),          # early, big drop: up to 1.5x
            dict(base, e_x_cur_games=2.0, e_x_rookie_backup_held=1.2),           # early, held: no change
            dict(base, e_x_cur_games=10.0, e_x_rookie_backup_held=1.0),          # late, held: faded out
            dict(base, e_x_cur_games=10.0, e_x_rookie_backup_held=0.6),          # late, lost the job: full
            dict(base, exp=0.0, e_x_cur_games=np.nan, e_x_rookie_backup_held=np.nan),   # a rookie himself: never
            dict(base, pos="WR", e_x_cur_games=np.nan, e_x_rookie_backup_held=np.nan)]
    x = F.characteristics(pd.DataFrame(rows))["rookie_backup"]
    assert np.allclose(x, [1.0, 1.5, 1.0, 0.0, 1.0, 0.0, 0.0])


def test_draft_comp_reaches_mid_priced_players_from_their_third_season():
    base = dict(pos="WR", age=24.0, injury="", e_x_draft_comp=1.0)
    x = F.characteristics(pd.DataFrame([dict(base, exp=e) for e in (0.0, 1.0, 2.0)] + [dict(base, exp=4.0, e_x_draft_comp=2.0)]))["draft_comp"]
    assert np.allclose(x, [0.0, 0.0, 1.0, 1.5])
    assert "draft_comp" in F.LOWER_ONLY and F.BOUNDS["draft_comp"][1] <= 0
    R = F.load_inputs(); p = F.load_params(); _, terms, st = F.apply_rules(R, p, explain=True)
    assert (terms["draft_comp"][(st["base"] <= 150) | (st["base"] >= 800)] == 0).all()   # gated to base $150-800


def test_cheap_deal_reaches_moved_vets_on_cheap_new_deals():
    """a veteran who moved on a cheap deal signed this season (Ekeler 2024: 1.7% of the cap) is docked; a big deal, a QB,
    a player who did not move, or no deal this season is not"""
    base = dict(pos="RB", age=29.0, exp=7.0, injury="", e_x_moved_off=1.0, e_x_vet_deal_cap=0.015)
    rows = [base, dict(base, e_x_vet_deal_cap=0.0225), dict(base, e_x_vet_deal_cap=0.05), dict(base, pos="QB"),
            dict(base, e_x_moved_off=0.0), dict(base, e_x_vet_deal_cap=np.nan), dict(base, pos="WR", e_x_vet_deal_cap=0.015)]
    x = F.characteristics(pd.DataFrame(rows))["cheap_deal"]
    assert np.allclose(x, [1.0, 0.5, 0.0, 0.0, 0.0, 0.0, 1.0])
    assert "cheap_deal" in F.LOWER_ONLY and F.BOUNDS["cheap_deal"][1] <= 0
    R = F.load_inputs(); p = F.load_params(); _, terms, st = F.apply_rules(R, p, explain=True)
    assert (terms["cheap_deal"][st["base"] <= 300] == 0).all()        # a cheap player's cheap deal is no news


def test_older_wr_team_share_is_capped():
    """a WR's share_talent multiplier is capped at share_old_cap from share_old_age (fading in over the 2 years before)"""
    p = F.load_params(); cap = np.log(p["share_old_cap"]); a = p["share_old_age"]
    R = pd.DataFrame([dict(pos=q, age=x, exp=8.0, injury="", V_raw=1500.0, e_x_l0_xfp_share=0.30, e_x_l1_xfp_share=0.30)
                      for q, x in (("WR", a - 3), ("WR", a - 1), ("WR", a + 1), ("RB", a + 1))])
    st = F.apply_rules(R, p, explain=True)[1]["share_talent"]
    assert st[0] > cap and cap < st[1] < st[0] and np.isclose(st[2], cap) and st[3] > cap


def test_undrafted_rookie_fades_out_as_he_plays():
    base = dict(pos="WR", age=22.0, exp=0.0, injury="", e_x_league_undrafted=1.0)
    rows = [dict(base, e_x_cur_games=g) for g in (0.0, 2.0, 4.0)] + [dict(base, exp=1.0), dict(base, e_x_league_undrafted=0.0)]
    x = F.characteristics(pd.DataFrame(rows))["undrafted"]
    assert np.allclose(x, [1.0, 0.5, 0.0, 0.0, 0.0])
    assert "undrafted" in F.LOWER_ONLY and F.BOUNDS["undrafted"][1] <= 0


def test_te_one_off_needs_a_move_and_fades_as_he_plays():
    base = dict(pos="TE", age=30.0, exp=8.0, injury="", e_x_te_one_off=1.0, e_x_moved_off=1.0)
    rows = [base, dict(base, e_x_moved_off=0.0), dict(base, e_x_moved_off=0.0, e_x_new_team=1.0, e_x_cur_games=2.0), dict(base, pos="WR")]
    assert np.allclose(F.characteristics(pd.DataFrame(rows))["te_one_off"], [1.0, 0.0, 0.5, 0.0])
    assert "te_one_off" in F.LOWER_ONLY


def test_team_q_lo_only_lowers_cheap_players_on_bad_teams():
    p = F.load_params(); R = F.load_inputs(); _, terms, st = F.apply_rules(R, p, explain=True)
    t = terms["team_q_lo"]
    assert (t <= 0).all() and (t[st["base"] >= 150] == 0).all() and (t < 0).any()
    assert "team_q_lo" in F.REG_KEYS and F.BOUNDS["team_q_lo"][0] >= 0


def test_qb_paid_is_a_moved_qb_on_a_big_new_deal_until_he_plays():
    base = dict(pos="QB", age=32.0, exp=9.0, injury="", e_x_moved_off=1.0, e_x_vet_deal_cap=0.167)
    rows = [base, dict(base, e_x_vet_deal_cap=0.115), dict(base, e_x_vet_deal_cap=0.05), dict(base, e_x_moved_off=0.0),
            dict(base, e_x_moved_off=0.0, e_x_new_team=1.0, e_x_cur_games=2.0), dict(base, pos="WR")]
    assert np.allclose(F.characteristics(pd.DataFrame(rows))["qb_paid"], [1.0, 0.5, 0.0, 0.0, 0.5, 0.0])
    assert "qb_paid" in F.RAISE_ONLY


def test_young_players_availability_drop_is_floored():
    p = F.load_params(); fl = np.log(p["avail_young_floor"]); a = p["avail_young_age"]
    base = dict(pos="RB", exp=2.0, injury="", V_raw=500.0, e_x_l0_games=2.0, e_x_l1_games=3.0)
    R = pd.DataFrame([dict(base, age=x) for x in (a - 1, a + 1, a + 3)])
    av = F.apply_rules(R, p, explain=True)[1]["availability"]
    assert np.isclose(av[0], fl) and fl > av[1] > av[2] and av[2] < fl


def test_ypc_bad_starts_in_the_third_season():
    base = dict(pos="RB", age=25.0, injury="", e_x_ypc_2y=3.7)
    x = F.characteristics(pd.DataFrame([dict(base, exp=e) for e in (1.0, 2.0, 3.0)]))["ypc_bad"]
    assert np.allclose(x, [0.0, 1.0, 1.0])


def test_current_usage_fades_in_over_four_games():
    """a TE's usage for the TE line moves from last season's to this season's a quarter per game, not all at once at 4"""
    base = dict(pos="TE", exp=5.0, age=28.0, e_x_l0_xfp_pg=8.0, e_x_l1_xfp_pg=8.0, e_x_cur_xfp_pg=14.0, injury="")
    T = pd.DataFrame([dict(base, e_x_cur_games=g) for g in (0, 1, 2, 4, 6)])
    T.loc[0, "e_x_cur_xfp_pg"] = np.nan
    tx = F.characteristics(T)["te_x"]
    assert tx[0] == 8.0 and tx[3] == 14.0 and tx[4] == 14.0
    assert tx[0] < tx[1] < tx[2] < tx[3]


def test_page_files_in_sync_with_inputs_and_params():
    R = F.load_inputs(); p = F.load_params(); T = F.board(R, p)
    b = json.load(open(_ROOT / "docs" / "rate" / "board.json"))
    q = json.load(open(_ROOT / "docs" / "rate" / "questions.json"))
    assert b["as_of"] == q["as_of"] == T.date.iloc[0]
    page = {x["sid"]: x["value"] for x in b["players"]}
    assert all(abs(page[s] - v) <= 1 for s, v in zip(T.sid, T.V)), "run: python scripts/faab_value.py publish"
    _, _, stages = F.apply_rules(T, p, explain=True)
    mine = [x["id"] for x in FV.questions(T, stages, T.date.iloc[0])]
    # values agree to the dollar across machines, but a pair on a closeness cut-off can flip: allow 3
    assert len(mine) == len(q["questions"]) and len(set(mine) ^ {x["id"] for x in q["questions"]}) <= 6, "run: python scripts/faab_value.py publish"
    ids = [x["id"] for x in q["questions"]]
    assert len(ids) == len(set(ids)) and all(x["kind"] == "pair" and x["a"] in page and x["b"] in page for x in q["questions"])
    slots = [p["value"] for p in b["picks"]]
    assert b["picks"][0]["slot"] == "1.01" and slots == sorted(slots, reverse=True)


def test_one_submission_gives_pair_and_two_price_signals():
    r = dict(_pair("Oliverwkw", "q9", "B", own="A"), verdict_a="right", verdict_b="", amount_b="$1,200", why="younger")
    sig = FV.signals(_votes([r])).set_index("question_id")
    assert list(sig.index) == ["q9", "q9:a", "q9:b"]
    assert sig.loc["q9:a", "own"] == "A" and sig.loc["q9:b", "own"] == "" and sig.loc["q9:b", "player_a"] == "B1"
    c = FV.consensus(FV.weighted(sig.reset_index())).set_index("question_id")
    assert abs(c.loc["q9:b", "target"] - 1200) < 1


def test_normalise_reads_form_headers():
    text = "Timestamp,Team,Question ID,Kind,Board date,Answer\n10/27/2026 10:00:00,Oliverwkw,abc,pair,2026-10-24,A\n"
    df = FV.read_responses(FV.normalise(text))
    assert df.loc[0, "team"] == "Oliverwkw" and df.loc[0, "question_id"] == "abc" and list(df.columns) == FV.FIELDS


def test_match_names_finds_near_misses():
    # fixed names, no data: the lookup must not depend on the weekly rebuild
    names = ["Kenneth Walker III", "P.J. Walker", "A.J. Brown", "Ja'Marr Chase", "Jaxson Dart", "Travis Etienne Jr.", "Trevor Etienne"]
    assert F.match_names(names, "a.j. brown") == ["A.J. Brown"]
    assert F.match_names(names, "aj brown") == ["A.J. Brown"]                   # punctuation ignored
    assert F.match_names(names, "Jamarr Chase") == ["Ja'Marr Chase"]
    assert F.match_names(names, "Kenneth Walker") == ["Kenneth Walker III"]     # substring before fuzzy
    assert F.match_names(names, "etienne") == ["Travis Etienne Jr.", "Trevor Etienne"]
    assert F.match_names(names, "Jaxon Dart")[0] == "Jaxson Dart"               # typo, best first
    names += ["Christian McCaffrey", "Luke McCaffrey", "Jaxon Smith-Njigba", "Brian Thomas Jr.", "De'Von Achane"]
    assert F.match_names(names, "CMC") == ["Christian McCaffrey"]               # initials, last word may run longer
    assert F.match_names(names, "jsn") == ["Jaxon Smith-Njigba"] and F.match_names(names, "BTJ") == ["Brian Thomas Jr."]
    assert F.match_names(names, "Deven Achaine")[0] == "De'Von Achane"
    assert F.match_names(names, "xqz") == [] and F.match_names(names, "") == []


TESTS = [test_sign_locks_hold_for_bounds_and_params, test_board_reproduces_and_beats_rules_off_on_trades_and_cuts,
         test_calls_regression_floor, test_evidence_resolves_to_inputs, test_votes_dedupe_own_guest_and_team_cap,
         test_vote_strength_grows_needs_teams_and_is_capped, test_vote_loss_direction, test_page_files_in_sync_with_inputs_and_params,
         test_one_submission_gives_pair_and_two_price_signals,
         test_normalise_reads_form_headers, test_match_names_finds_near_misses]



def test_each_call_group_is_judged_on_the_board_of_its_day():
    ev = F.Evidence.load()
    assert set(ev.call_boards) == set(LC.CALL_DATES) and all(gd <= d for d, gd in ev.call_boards.items())
    v = F.call_values(ev, F.load_params())[LC.CALL_DATES[0]]
    lo, hi = v.copy(), v.copy(); lo["Michael Wilson"], hi["Michael Wilson"] = 300.0, 500.0
    miss = lambda b: dict(LC.calls(b))["Michael Wilson up (>= $400)"]       # a second-review call (2026-10-25)
    assert miss(lo) > 0 and miss(hi) == 0
    # the 2026-10-25 call reads the 10-25 board, not the 10-24 one, and not a later one
    assert miss({"2026-10-24": lo, "2026-10-25": hi, "2026-10-26": lo}) == 0
    assert miss({"2026-10-24": hi, "2026-10-25": lo, "2026-10-26": hi}) > 0
    # no board for its day: the latest earlier one stands in
    assert miss({"2026-10-24": hi, "2026-10-28": lo}) == 0


def test_overtaken_reaches_aging_players_and_fades_as_he_plays():
    base = dict(pos="WR", age=31.0, exp=8.0, injury="", e_x_overtaken=1.0)
    rows = [base, dict(base, age=28.0), dict(base, age=26.0), dict(base, e_x_cur_games=4.0), dict(base, e_x_overtaken=0.0)]
    assert np.allclose(F.characteristics(pd.DataFrame(rows))["overtaken"], [1.0, 0.5, 0.0, 0.5, 0.0])
    assert "overtaken" in F.LOWER_ONLY and F.load_params()["overtaken"] < 0


def test_post_rules_dock_the_lesser_of_two_big_wrs_and_cap_fast_risers():
    R = pd.DataFrame(dict(sid=["a", "b", "c", "a"], date=["2024-05-07", "2024-05-07", "2024-05-07", "2024-04-02"], pos=["WR", "WR", "RB", "WR"],
                          e_x_cur_games=[0.0] * 4, e_x_l0_tgt_share=[0.30, 0.20, 0.10, 0.30], wr_mate=["b", "a", "", ""]))
    mate, lag = F.links(R)
    assert list(mate) == [1, 0, -1, -1] and list(lag) == [3, -1, -1, -1]
    V = np.array([3600.0, 2200.0, 1000.0, 1000.0])
    from lotg_support import faab_traits as FT
    ready, F.READY = F.READY, {}      # the readiness stage reads stats these bare rows lack (no draft pick = undrafted)
    traits, FT.ON = FT.ON, False      # and so does the trait stage (no top finish on record = never startable)
    try:
        out = F.post_rules(V, R, dict(wr_pair=-2.0), mate, lag)
        out2 = F.post_rules(V, R, dict(lag_cap=2.5, lag_floor=100.0), mate, lag)
    finally:
        F.READY = ready; FT.ON = traits
    assert np.allclose(out, [3600.0, 2200.0 * np.exp(-2.0 * 0.30), 1000.0, 1000.0])      # the lesser WR, by the other's share
    assert np.allclose(out2, [2500.0, 2200.0, 1000.0, 1000.0])                             # a's row 4 weeks earlier was $1,000
    assert "wr_pair" in F.LOWER_ONLY and F.load_params()["lag_cap"] >= 50          # the cap stays off until Oliver says


def test_wr_talent_is_receivers_only_and_young_qbs_rbs_have_their_own_upside_rule():
    R = F.load_inputs(); X = F.characteristics(R)
    assert (X["wr_talent"][~R.pos.isin(["WR", "TE"]).values] == 0).all()
    yu = X["young_upside"]
    assert (yu[~R.pos.isin(["QB", "RB"]).values] == 0).all() and (yu[R.exp.values > F.UPSIDE_EXP] == 0).all() and (yu > 0).any()
    assert "young_upside" in F.RAISE_ONLY


def test_young_elite_is_rbs_wrs_under_24_with_elite_production():
    base = dict(pos="WR", age=23.0, exp=2.0, injury="", e_x_gp_cur=6.0, e_x_ppg_cur=22.0, e_x_ppg_l0=15.0)
    rows = [base, dict(base, age=24.5), dict(base, age=25.5), dict(base, pos="QB"), dict(base, e_x_ppg_cur=16.0)]
    X = F.characteristics(pd.DataFrame(rows))["young_elite"]
    assert X[0] == 1.0 and 0 < X[1] < 1 and X[2] == 0 and X[3] == 0 and X[4] == 0, X
    assert "young_elite" in F.RAISE_ONLY


def test_te_top3_eases_the_te_line():
    R = F.load_inputs(); p = F.load_params()
    _, t1, _ = F.apply_rules(R, p, explain=True); _, t0, _ = F.apply_rules(R, dict(p, te_top3=0.0), explain=True)
    hit = np.nan_to_num(F.col(R, "e_x_te_top3")) > 0
    assert (t1["te_line"] >= t0["te_line"] - 1e-12).all() and (t1["te_line"][~hit] == t0["te_line"][~hit]).all()


def test_rookie_r1_is_a_late_round_rb_behind_a_first_round_rookie():
    base = dict(pos="RB", age=23.0, exp=1.0, injury="", e_x_draft_comp_r1=1.0, e_x_draft_pick=np.nan)
    rows = [base, dict(base, e_x_draft_pick=20.0), dict(base, exp=0.0), dict(base, pos="WR"), dict(base, e_x_draft_comp_r1=0.0)]
    assert np.allclose(F.characteristics(pd.DataFrame(rows))["rookie_r1"], [1, 0, 0, 0, 0])
    assert "rookie_r1" in F.LOWER_ONLY and F.load_params()["rookie_r1"] < 0


def test_r1_wr_is_a_veteran_wr_whose_team_took_a_first_round_wr():
    base = dict(pos="WR", age=28.0, exp=5.0, injury="", e_x_draft_comp_r1=1.0)
    rows = [base, dict(base, exp=1.0), dict(base, pos="TE"), dict(base, e_x_draft_comp_r1=0.0)]
    assert np.allclose(F.characteristics(pd.DataFrame(rows))["r1_wr"], [1, 0, 0, 0])
    assert "r1_wr" in F.LOWER_ONLY and F.load_params()["r1_wr"] < 0


def test_a_second_year_rbs_rookie_year_is_a_lighter_usage_prior():
    base = dict(pos="RB", age=23.0, exp=1.0, injury="", e_x_cur_games=4.0, e_x_cur_xfp_pg=19.5, e_x_l0_xfp_pg=4.2)
    rows = [base, dict(base, exp=2.0), dict(base, pos="WR")]
    u = F.characteristics(pd.DataFrame(rows))["usage"]
    assert u[0] > u[1] and u[2] < u[0] and F.ROOKIE_PRIOR["RB"] < 1.0


def _final(rows, v, **p):
    R = pd.DataFrame(rows); X = F.characteristics(R)
    return {k: np.asarray(x, dtype=float) for k, x in F.final_terms(R, np.asarray(v, dtype=float), dict(F.P0, **p), X).items()}


def test_vet_floor_lifts_cheap_veteran_starters_who_score():
    base = dict(pos="WR", age=29.0, exp=6.0, injury="", e_x_cur_off_pct=0.8, e_x_l0_off_pct=0.8, e_x_gp_cur=5.0, e_x_ppg_cur=10.0)
    rows = [base, dict(base, e_x_ppg_cur=6.0), dict(base, exp=2.0), dict(base, e_x_cur_off_pct=0.3, e_x_l0_off_pct=0.4), base,
            dict(base, pos="TE"), dict(base, e_x_gp_cur=1.0, e_x_ppg_cur=20.0, e_x_ppg_l0=9.5)]
    t = _final(rows, [5, 5, 5, 5, 60, 5, 5], vet_floor=0.8)["vet_floor"]
    assert t[0] > 0 and t[5] > 0 and t[6] > 0           # a starter at 10 PPR; a TE who scores; under 3 games: last season's 9.5
    assert (t[[1, 2, 3, 4]] == 0).all()                  # under 9 PPR, a young player, no starter's snaps, already over $40
    assert abs(np.exp(t[0]) * 5 - 5 ** 0.2 * 40 ** 0.8) < 1e-6    # closes 0.8 of the log gap to $40
    assert "vet_floor" in F.RAISE_ONLY


def test_value_bands_reach_only_their_position_and_price():
    rows = [dict(pos="WR", age=25.0, exp=3.0, injury="")] * 4 + [dict(pos="QB", age=27.0, exp=5.0, injury=""), dict(pos="RB", age=24.0, exp=2.0, injury=""),
                                                                  dict(pos="RB", age=24.0, exp=2.0, injury=""), dict(pos="TE", age=25.0, exp=3.0, injury="")]
    t = _final(rows, [1800, 900, 3000, 1100, 1800, 60, 200, 1800], wr_band=-0.25, qb_band=-0.1, rb_band=0.2)
    assert np.isclose(t["wr_band"][0], -0.25) and t["wr_band"][1] == 0 and t["wr_band"][2] == 0 and -0.25 < t["wr_band"][3] < 0
    assert np.isclose(t["qb_band"][4], -0.1) and np.isclose(t["rb_band"][5], 0.2) and t["rb_band"][6] == 0
    assert t["wr_band"][7] == 0 and t["qb_band"][7] == 0
    v = np.exp(np.linspace(np.log(500), np.log(4000), 200)); R = pd.DataFrame([dict(pos="WR", age=25.0, exp=3.0, injury="")] * 200)
    out = v * np.exp(F.final_terms(R, v, dict(F.P0, wr_band=-0.25), F.characteristics(R))["wr_band"])
    assert (np.diff(out) > 0).all()                       # a band never reorders players of one position


def test_rb_injuries_spare_an_rb_scoring_like_a_star_since_his_return():
    base = dict(pos="RB", age=27.0, exp=5.0, injury="", e_x_bodyparts_3y=3.0, e_x_gp_since_inj=4.0, e_x_ppg_since_inj=12.0)
    rows = [base, dict(base, age=24.0), dict(base, e_x_ppg_since_inj=19.5), dict(base, e_x_gp_since_inj=23.0, e_x_ppg_since_inj=14.8),
            dict(base, e_x_gp_since_inj=2.0, e_x_ppg_since_inj=30.0), dict(base, pos="WR")]
    t = _final(rows, [1000] * 6, rb_inj=-0.2)["rb_inj"]
    assert np.isclose(t[0], -0.3) and t[4] < 0                # 3 body parts (capped at 1.5); 2 games back is not enough
    assert t[1] == 0 and t[2] == 0 and t[3] == 0 and t[5] == 0  # young; 19.5 over 4 games; 14.8 over 23 (Walker 2026); a WR


def test_preseason_rb_duds_vet_rb_spike_qb_injuries():
    rb = dict(pos="RB", age=27.0, exp=5.0, injury="", e_x_duds_2y=4.0, e_x_gp_cur=1.0, e_x_cur_games=1.0)
    rows = [rb, dict(rb, e_x_gp_cur=4.0, e_x_cur_games=4.0), dict(rb, pos="WR"),
            dict(pos="QB", age=29.0, exp=7.0, injury="", e_x_inj_rate_2y=0.25), dict(pos="QB", age=29.0, exp=7.0, injury="", e_x_inj_rate_2y=0.0)]
    t = _final(rows, [500] * 5, rb_duds=-0.2, qb_inj=-0.1, spike_vet_rb=-0.2)
    assert np.isclose(t["rb_duds"][0], -0.3) and t["rb_duds"][1] == 0 and t["rb_duds"][2] == 0
    assert np.isclose(t["qb_inj"][3], -0.1) and t["qb_inj"][4] == 0 and (t["qb_inj"][:3] == 0).all()
    assert (t["spike_vet_rb"][1:] == 0).all()             # only RBs, before their 3rd game


def test_wr_backup_skips_rookie_wrs_and_small_spends():
    base = dict(pos="WR", age=27.0, exp=4.0, injury="", e_x_rookie_backup=250.0)
    rows = [base, dict(base, exp=0.0), dict(base, e_x_rookie_backup=60.0), dict(base, pos="RB")]
    t = _final(rows, [1000] * 4, wr_backup=-0.1)["wr_backup"]
    assert np.isclose(t[0], -0.1) and (t[1:] == 0).all()


def test_round5_rules_reach_only_their_players():
    b = dict(age=25.0, exp=2.0, injury="")
    rows = [dict(b, pos="WR", V_raw=335.0, e_x_tgt_lead_w=0.53, e_x_qb_base=629.0),       # McConkey: lead lost, good QB
            dict(b, pos="WR", V_raw=900.0, e_x_tgt_lead_w=1.0, e_x_qb_base=900.0),        # still leading: usage prices him
            dict(b, pos="WR", V_raw=335.0, e_x_tgt_lead_w=0.53, e_x_qb_base=300.0),       # weak QB
            dict(b, pos="RB", exp=1.0, e_x_touch20=1.0), dict(b, pos="RB", exp=1.0, e_x_touch20=4.0), dict(b, pos="RB", exp=0.0, e_x_touch20=0.0),
            dict(b, pos="RB", exp=1.0),
            dict(b, pos="TE", e_x_te_slide=2.0, e_x_te_was_top=1.0), dict(b, pos="TE", e_x_te_slide=2.0, e_x_te_was_top=0.0),
            dict(b, pos="TE", e_x_te_slide=2.0, e_x_te_was_top=1.0, e_x_te_recovered=1.0),
            dict(b, pos="QB", e_x_qb_hurt_top=4.0), dict(b, pos="QB", e_x_qb_hurt_top=1.0),
            dict(b, pos="QB", e_x_pass_ypg=186.6), dict(b, pos="QB", e_x_pass_ypg=260.0),
            dict(b, pos="QB", exp=0.0, e_x_big_games=0.0, e_x_league_draft_price=1234.7), dict(b, pos="QB", e_x_big_games=5.0, e_x_league_draft_price=1234.7)]
    T = _final(rows, [800, 800, 800, 800, 800, 800, 800, 1300, 1300, 1300, 2000, 2000, 2000, 2000, 2000, 2000],
               tgt_lead=0.5, rb_touch=-0.4, te_slide=-0.1, qb_tough=0.2, qb_ypg=-0.1, snap_cap=1.0)
    assert np.isclose(T["tgt_lead"][0], 0.5 * 0.53) and T["tgt_lead"][1] == 0 and T["tgt_lead"][2] == 0
    assert np.isclose(T["rb_touch"][3], -0.4 * 2 / 3) and (T["rb_touch"][4:7] == 0).all()      # no game log (row 6): off
    assert np.isclose(T["te_slide"][7], -0.2) and T["te_slide"][8] == 0 and T["te_slide"][9] == 0
    assert np.isclose(T["qb_tough"][10], 0.2) and T["qb_tough"][11] == 0
    assert np.isclose(T["qb_ypg"][12], -0.1 * (230 - 186.6) / 40) and T["qb_ypg"][13] == 0
    assert not T["snap_cap"].any()      # the unplayed-QB cap is applied to the finished value (test_unplayed_qb_cap_is_the_last_word)


def test_rb_hold_and_the_new_arrival_draft_comp_cut():
    b = dict(pos="RB", age=30.0, exp=8.0, injury="", V_raw=667.0, e_x_rb_prev_rank=11.0, e_x_rb_comp=0.0)
    rows = [b, dict(b, e_x_rb_comp=1.0), dict(b, e_x_rb_prev_rank=21.0), dict(b, V_raw=200.0), b, dict(b, pos="WR"), dict(pos="RB", age=30.0, exp=8.0, injury="", V_raw=667.0)]
    t = _final(rows, [48, 48, 48, 48, 900, 48, 48], rb_hold=0.6)["rb_hold"]
    assert np.isclose(t[0], 0.6) and (t[1:4] == 0).all() and t[4] == 0 and t[5] == 0 and t[6] == 0   # value $900: over the $600 cap
    d = dict(pos="RB", age=26.6, exp=5.0, injury="", V_raw=422.0, e_x_draft_comp=1.0, e_x_draft_comp_r1=0.0)
    R = pd.DataFrame([d, dict(d, e_x_moved_off=1.0), dict(d, e_x_moved_off=1.0, e_x_draft_comp_r1=1.0)])
    _, terms, _ = F.apply_rules(R, dict(F.load_params()), explain=True)
    dc = terms["draft_comp"]
    assert dc[0] < 0 and np.isclose(dc[1], dc[0] * (1 - F.DRAFT_COMP_NEW)) and np.isclose(dc[2], dc[0])


def test_target_lead_needs_a_typical_catch_rate():
    b = dict(age=24.0, exp=2.0, injury="", pos="WR", V_raw=335.0, e_x_tgt_lead_w=0.53, e_x_qb_base=629.0)
    rows = [dict(b, e_x_catch3=0.682), dict(b, e_x_catch3=0.601), dict(b, e_x_catch3=0.63), b, dict(b, pos="TE", e_x_catch3=0.709)]
    t = _final(rows, [800] * 5, tgt_lead=0.5)["tgt_lead"]
    assert np.isclose(t[0], 0.5 * 0.53) and t[1] == 0 and np.isclose(t[2], 0.5 * 0.53 * 0.5) and np.isclose(t[3], 0.5 * 0.53) and np.isclose(t[4], 0.5 * 0.53)


def test_summer_weight_fades_in_before_the_nfl_draft_and_ends_by_games():
    from lotg_support.faab_features import KO, NFL_DRAFT
    nd, ko = pd.Timestamp(NFL_DRAFT[2025]), pd.Timestamp(KO[2025])
    R = pd.DataFrame(dict(date=[nd - pd.Timedelta(days=F.SUMMER_FADE_IN + 1), nd - pd.Timedelta(days=F.SUMMER_FADE_IN / 2), nd,
                                ko + pd.Timedelta(days=F.SUMMER_END - 1), ko + pd.Timedelta(days=F.SUMMER_END), pd.Timestamp("2026-11-09")], e_x_team_games_cur=[0, 0, 0, 0, F.SUMMER_GAMES, 9]))
    w = F.summer_weight(R)
    assert w[0] == 0 and np.isclose(w[1], 0.5) and w[2] == 1 and w[3] == 1 and w[4] == 0 and w[5] == 0


def test_summer_can_end_at_the_league_draft():
    R = pd.DataFrame([dict(pos="WR", age=25.0, exp=2.0, injury="", e_x_offseason=1.0, e_x_league_draft_done=d) for d in (0.0, 1.0, np.nan)])
    old = F.SUMMER_TO_DRAFT
    try:
        F.SUMMER_TO_DRAFT = 1.0; assert list(F.characteristics(R)["summer"]) == [1, 0, 1]
        F.SUMMER_TO_DRAFT = 0.0; assert list(F.characteristics(R)["summer"]) == [1, 1, 1]
    finally:
        F.SUMMER_TO_DRAFT = old


def test_final_stage_is_in_the_explain_breakdown():
    R = F.load_inputs(); p = F.load_params()
    T = R[R.date == R.date.max()].drop_duplicates("name").head(50).reset_index(drop=True)
    out, terms, st = F.apply_rules(T, p, explain=True)
    assert "vet_floor" in terms and "top" in st
    fin = st["top"] * np.exp(sum(terms[k] for k in F.final_terms(T, st["top"], p, F.characteristics(T))))
    # the dollar floors lift a value after the final stage, never lower it; with their gates ramped (2026-11-24 smoothing)
    # a near miss gets part of a floor, so a lifted value lies between the final-stage value and the largest floor
    # (plus the small LOW_ADD bump). Only the caps lower: OLD_CAP (36+) and ROOKIE_SMALL_CAP (a rookie a few games in)
    fl = [F.QB_START_FLOOR, F.RB_JOB_FLOOR, F.QB_PAID_FLOOR, F.QB_YOUNG_FLOOR, F.WR_ROLE_FLOOR, F.RB_PROD_FLOOR, F.MID_TRADE_FLOOR,
          F.CUFF_PROVEN_FLOOR, F.HEIR_FLOOR, F.DC1_FLOOR, F.DC1_TE_FLOOR, F.DC2_FLOOR, F.TGT_FLOOR, F.PEAK_WIN_FLOOR, F.INJ_AHEAD_FLOOR,
          F.VET_RB_CAP, F.PROVEN_FLOOR, F.YP_CAP if F.YP_FLOOR else 0.0]
    lifted = out > fin * (1 + 1e-9) + 1e-9; lowered = out < fin * (1 - 1e-9) - 1e-9
    assert (out[lifted] <= max(fl) + F.LOW_ADD + 1e-6).all()
    may_cap = (np.nan_to_num(F.col(T, "exp"), nan=9) == 0) | (np.nan_to_num(F.col(T, "age")) >= F.OLD_CAP_AGE - 1)
    may_cap |= fin > min(F.WR_TOP_AT, F.RB_OLD_TOP_AT, F.RB_CEDE_AT)   # the top-end fades (elite WRs, older RBs, a back ceding work)
    # the low-end docks after the floors (2026-12-10 scoreboard rules): a QB without a job, a cheap player without usage
    may_cap |= (T.pos.values == "QB") * (fin < F.QBD_BAND[1]) * (F.QB_DEPTH > 0) | (T.pos.values != "QB") * (out < F.PRODL_BAND[1]) * (F.PROD_LOW > 0)
    assert may_cap[lowered].all()
    assert np.allclose(out[~lifted & ~lowered], fin[~lifted & ~lowered])


def test_a_quarterback_in_his_forties_is_a_one_year_asset():
    """(Oliver 2026-12-23, Tom Brady in January 2022) the cap fades in from 39 to 41, only lowers, and only for QBs"""
    R = pd.DataFrame({"date": pd.Timestamp("2022-01-15"), "pos": ["QB"] * 5 + ["WR", "QB"], "age": [38.9, 39.5, 40.0, 41.0, 44.5, 44.5, 44.5]})
    V = np.array([1500.0] * 6 + [40.0]); out = F.qb_last_year(V, R)
    assert out[0] == 1500 and out[5] == 1500 and out[6] == 40
    assert 1500 > out[1] > out[2] > out[3] and np.allclose(out[3:5], F.QB_OLD_CAP)
    aug = F.qb_last_year(V, R.assign(date=pd.Timestamp("2021-09-09")))   # the whole season still ahead
    assert aug[0] == 1500 and np.allclose(aug[3:5], F.QB_OLD_SEASON)
    I = F.load_inputs(); v = F.Evidence.load().values(F.load_params())
    m = ((I.name == "Tom Brady") & (I.date >= "2022-01-01") & (I.date <= "2022-01-31")).values
    assert m.any() and (v[m] < 100).all()


def _frame(n, **k):
    return pd.DataFrame(dict(dict(date=pd.Timestamp("2025-11-01"), injury="", exp=[2.0] * n), **k), index=range(n))


def test_swap_review_moves_only_the_players_it_describes():
    """(Oliver 2026-12-23) the rules on made-up players: the one it is about moves, a close look-alike does not"""
    te = _frame(3, pos="TE", age=[22.5, 22.5, 28.0], exp=[1.0, 1.0, 6.0], e_x_draft_pick=43.0, e_x_dc_rank=[1.0, 3.0, 1.0], e_x_ppg_cur=9.0, e_x_gp_cur=2.0)
    assert np.allclose(F.swap_review(np.array([5.0] * 3), te), [F.TE_ROPE, 5, 5])
    qb = _frame(5, pos="QB", age=[34.0, 34.0, 28.0, 34.0, 34.0], e_x_ppg_cur=[15.0, 20.0, 15.0, 15.0, 15.0], e_x_gp_cur=9.0, e_x_ppg_l0=15.0,
                e_x_team_games_cur=9.0, e_x_draft_pick=8.0, e_x_top12_6y=[2.0, 2.0, 2.0, 5.0, 2.0], e_x_aw_mvp=[0.0, 0.0, 0.0, 0.0, 1.0])
    v = F.swap_review(np.full(5, 1000.0), qb); assert v[0] < 200 and np.allclose(v[1:], 1000)        # a scorer, a young one, a proven one, an MVP
    bk = _frame(3, pos="QB", age=26.0, e_x_ppg_cur=16.0, e_x_gp_cur=[1.0, 8.0, 1.0], e_x_team_games_cur=9.0, e_x_draft_pick=178.0)
    assert np.allclose(F.swap_review(np.array([146.0, 146.0, 2000.0]), bk), [F.QB_BACKUP, 146, 2000])    # a hurt $2,000 starter keeps his price
    rb = _frame(3, pos="RB", age=23.0, exp=1.0, e_x_ppg_l0=1.0, e_x_ppg_cur=[3.0, 9.0, 3.0], e_x_gp_cur=4.0, e_x_team_games_cur=5.0, e_x_lead_out=[0.0, 0.0, 1.0])
    assert np.allclose(F.swap_review(np.array([61.0] * 3), rb), [F.RB_STALLED, 61, 61])
    sg = _frame(4, pos="RB", age=26.7, exp=4.0, e_x_ppg_cur=[9.1, 9.1, 18.0, 9.1], e_x_gp_cur=[2.0, 6.0, 2.0, 2.0], e_x_team_games_cur=6.0, e_x_dc_rank=2.0, e_x_best_rank_4y=[27.0, 27.0, 27.0, 6.0])
    assert np.allclose(F.swap_review(np.array([52.0] * 4), sg), [F.RB_STOPGAP, 52, 52, 52])      # a regular, a scorer, a once-top back
    fa = _frame(3, pos="RB", age=28.0, exp=6.0, e_x_ppg_l0=12.0, e_x_unsigned=[1.0, 0.0, 1.0], e_x_suspended=[0.0, 0.0, 1.0]).assign(date=pd.Timestamp("2023-09-05"))
    assert np.allclose(F.swap_review(np.array([122.0] * 3), fa), [F.UNSIGNED_PRE, 122, 122])
    ir = _frame(5, pos="QB", age=[29.9, 29.9, 29.9, 25.0, 29.9], exp=6.0, e_x_ppg_cur=16.0, e_x_gp_cur=6.0, e_x_team_games_cur=8.0, e_x_draft_pick=2.0, e_x_top12_6y=[1.0, 1.0, 1.0, 1.0, 4.0],
                e_x_new_team=[1.0, 0.0, 1.0, 1.0, 1.0], e_x_team_implied_cur=[20.6, 20.6, 24.0, 20.6, 20.6]).assign(injury="IR")
    assert np.allclose(F.swap_review(np.array([385.0] * 5), ir), [F.QB_IR, 385, 385, 385, 385])   # not new, a good team, young, a proven one
    assert np.allclose(F.swap_review(np.array([329.0] * 2), _frame(2, pos="WR", age=22.8, exp=1.0, e_x_jailed=[1.0, 0.0])), [F.JAILED, 329])


def test_swap_review_has_no_overnight_jumps():
    """a year of days for one of each kind of player with nothing else changing: no day moves a value by over ~20%"""
    D = pd.date_range("2025-06-01", "2026-08-31"); n = len(D)
    kinds = [dict(pos="QB", age=34.0, e_x_ppg_cur=15.0, e_x_gp_cur=9.0, e_x_ppg_l0=15.0, e_x_team_games_cur=9.0, e_x_draft_pick=8.0, e_x_top12_6y=2.0),
             dict(pos="RB", age=24.0, exp=2.0, e_x_ppg_cur=9.0, e_x_gp_cur=5.0, e_x_ppg_l0=3.0, e_x_team_games_cur=17.0, e_x_draft_pick=150.0, e_x_dc_rank=2.0, e_x_line=1.0, e_x_lead_out=1.0)]
    for k in kinds:
        v = F.swap_review(np.full(n, 100.0 if k["pos"] == "RB" else 900.0), _frame(n, **dict(dict(exp=2.0), **k)).assign(date=D))
        assert v.min() < 0.5 * v.max() and np.abs(np.diff(np.log(v))).max() < 0.22, (k["pos"], np.abs(np.diff(np.log(v))).max())


def test_soft_pair_calls_allow_twenty_percent():
    R = pd.DataFrame(dict(name=["A B", "C D"], date=["2026-01-10", "2026-01-13"]))
    loss = lambda a, b: LC.pair_calls(R, np.array([a, b]), (("2026-01-13", "A B", "C D"),))[0][1]
    assert loss(50, 40) == 0 and loss(41, 50) == 0 and loss(38, 50) > 0
    assert LC.pair_calls(R, np.array([1.0, 2.0]), (("2026-03-13", "A B", "C D"),)) == []


def test_rb_line_reads_the_backs_ahead():
    from lotg_support import faab_pipeline as P
    R = pd.DataFrame(dict(pos=["RB", "RB", "RB", "WR"], date="2026-10-07", injury=["Out", "Out", "", ""], e_x_ppg_cur=[12.0, 4.0, 3.0, 9.0], e_x_ppg_l0=[14.0, 5.0, 1.0, 9.0],
                          e_x_gp_cur=4.0, e_x_dc_team=7.0, e_x_dc_rank=[1.0, 3.0, 2.0, 1.0]))
    o = P.rb_line(R)
    assert o["e_x_line"][2] == 1 and o["e_x_lead_out"][2] == 1 and np.isnan(o["e_x_line"][3])
    lead = 4 / 7 * 12.0 + 3 / 7 * 14.0
    assert np.allclose(o["e_x_lead_ppg"][[1, 2]], lead) and o["e_x_lead_ppg"][0] < 5 and np.isnan(o["e_x_lead_ppg"][3])


def test_a_man_without_a_team_has_no_deal_in_the_history_rows_too():
    from lotg_support import faab_pipeline as P
    R = pd.DataFrame(dict(sid=["1", "2", "3"], gsis=["a", "b", "c"], date="2023-09-20", pos="RB", exp=5.0, injury="", e_x_ppg_cur=0.0, e_x_ppg_l0=12.0, e_x_gp_cur=0.0, e_x_free_agent=[1.0, 0.0, 1.0]))
    was = P.backup_columns
    try:      # backup_table hands backup_columns who has no team: without it the old deal stayed in every row the build reads
        P.backup_columns = lambda E, gsis, pa: P.no_deal(E.assign(e_x_contract_left=[1.0, 1.0, np.nan], e_x_deal_left=[2.0, 2.0, -3.0], e_x_dc_team=7.0, e_x_dc_rank=1.0))
        t = P.backup_table(R, None)["values"]
    finally:
        P.backup_columns = was
    assert t.e_x_contract_left.tolist()[:2] == [-1.0, 1.0] and np.isnan(t.e_x_contract_left[2]) and t.e_x_deal_left.tolist() == [-1.0, 2.0, -3.0]
    assert "e_x_free_agent" not in t


def test_backup_table_passes_the_leads_early_exit_to_rb_line():
    from lotg_support import faab_pipeline as P
    R = pd.DataFrame(dict(sid=["1", "2"], gsis=["a", "b"], date="2021-10-13", pos="RB", exp=[1.0, 3.0], injury="", e_x_ppg_cur=[12.0, 6.7], e_x_ppg_l0=[12.0, 5.0], e_x_gp_cur=5.0))
    was = P.backup_columns
    try:      # the early-exit inputs come out of backup_columns, not from the grid frame
        P.backup_columns = lambda E, gsis, pa: E.assign(e_x_dc_team=7.0, e_x_dc_rank=[1.0, 2.0], e_x_last_opp_ratio=[.5, 1.0], e_x_snap_jump=[-.3, .2], e_x_last_opp_days=2.0)
        assert P.backup_table(R, None)["values"].e_x_lead_left.tolist() == [0.0, 1.0]
    finally:
        P.backup_columns = was


def test_try_rule_scores_a_change_against_the_current_params():
    from lotg_support import faab_trials as FT
    ev = F.Evidence.load(); p = F.load_params()
    obj = F.objective(ev, pd.read_csv(REF).set_index("name").V)
    same = FT.trial(ev, obj, p, dict(p), boot=50)
    assert same["total"] == 0 and same["trades"] == 0 and same["rows_moved"] == 0 and not FT.passes(same)
    off = FT.trial(ev, obj, p, dict(p, wr_band=0.0), boot=50)
    assert off["rows_moved"] > 0 and off["far25"][0] == same["far25"][1]
    assert FT.parse_overrides(["vet_floor=0.8", "F.VET_FLOOR_PPG=9"]) == ({"vet_floor": 0.8}, {"VET_FLOOR_PPG": 9.0})



def test_vote_calls_name_board_players_and_read_their_own_day():
    """the unanimous 3+-team votes Oliver counts as calls (2026-11-10): every name is on its board, and each is judged there"""
    ev = F.Evidence.load(); v = F.call_values(ev, F.load_params())
    for d, kind, a, b in LC.VOTE_CALLS:
        B = v[max(k for k in v if k <= d)]
        assert a in B.index and (kind != "over" or b in B.index), (d, a, b)
    B = v[LC.CALL_DATES[0]].copy(); key = "votes 2026-10-24: DJ Moore about $266"
    B["DJ Moore"] = 260.0; assert dict(LC.calls(B))[key] == 0
    B["DJ Moore"] = 126.0; assert dict(LC.calls(B))[key] > 0


def test_out_spare_and_rookie_lost_are_on_at_olivers_strengths():
    assert F.OUT_CLEAN == 0.5 and F.OUT_LONG == 1.0 and F.ROOKIE_LOST == -0.4

def test_unsigned_cap_ramps_to_4_by_week_5():
    """Oliver 2026-12-13: unsigned in season by week 5 is worth very little, $4 at most; it ramps in from kickoff"""
    from lotg_support.faab_features import KO
    ko = KO[2026]
    d = [ko - pd.Timedelta(days=10), ko + pd.Timedelta(days=14), ko + pd.Timedelta(days=28), ko + pd.Timedelta(days=28)]
    R = pd.DataFrame(dict(date=d, e_x_unsigned=[1.0, 1.0, 1.0, 0.0]))
    out = F.unsigned_cap(np.array([200.0, 200.0, 200.0, 200.0]), R)
    assert abs(out[0] - 200) < 1e-6 and abs(out[1] - np.sqrt(200 * 4)) < 0.01 and abs(out[2] - 4) < 1e-9 and out[3] == 200, out


def test_cheap_late_career_players():
    """Tyler Lockett 2024, Kareem Hunt December 2025 (see WR_LATE_CAREER, RB_LATE_YEAR)"""
    f = lambda v, pos, day, **k: F.late_review(np.array([float(v)]), _frame(1, pos=pos, date=day, **dict(dict(exp=9.0, e_x_gp_cur=9.0, e_x_ppg_cur=8.0, e_x_ppg_l0=8.0), **k)))[0]
    assert np.isclose(f(25, "WR", "2024-11-10"), 25 * F.WR_LATE_CAREER) and f(25, "WR", "2024-11-10", e_x_ppg_cur=15.0) == 25 and f(25, "WR", "2024-11-10", exp=6.0) == 25
    hunt = lambda day, **k: f(30, "RB", day, **dict(dict(exp=8.0), **k))
    assert np.isclose(hunt("2025-12-15"), 30 * F.RB_LATE_YEAR) and hunt("2025-10-01") == 30 and hunt("2025-12-15", e_x_ppg_cur=14.0) == 30 and hunt("2026-02-27") > 29
    x = [f(v, "WR", "2024-11-10") for v in range(3, 90)]; assert all(a <= b for a, b in zip(x, x[1:])) and x[0] == 3 and x[-1] == 89        # never puts a cheaper one above a dearer one


def test_trade_calls_hold_at_deal_time():
    """trades Oliver called: the team loses at least that much on trade day, picks priced as they were known then"""
    import sys
    if str(Path(F.ROOT) / "src") not in sys.path: sys.path.append(str(Path(F.ROOT) / "src"))
    from lotg_support import faab_scoreboard as S
    if not (Path(F.ROOT) / "exports" / "trades.csv").exists(): return
    ctx = S.Context.load(); V = S.Vals(S.index_from_history(pd.read_csv(F.DATA / "history.csv", dtype={"sid": str})), ctx)
    for key, team, least, what in LC.TRADE_CALLS:
        r = [t for t in ctx.trades if t["key"] == key and t["team"] == team]
        assert len(r) == 1, key
        got, gave = (sum(V.side(r[0][k], r[0]["date"])[0]) for k in "AB")
        assert gave - got >= least, (what, round(gave - got))


def test_offseason_teams_follow_the_dates():
    """nobody reads as on his next team before he gets there: a free agent in between, a trade on its own day, a first list right after free agency opens counts from the opening"""
    from lotg_support import faab_features as X
    rt = pd.DataFrame([("dobbins", 2024, "LAC", "LAC"), ("dobbins", 2025, "DEN", "DEN"), ("traded", 2024, "CHI", "CHI"), ("traded", 2025, "PIT", "PIT"),
                       ("stays", 2024, "KC", "KC"), ("stays", 2025, "KC", "KC"), ("back", 2024, "CLE", "CLE"), ("back", 2025, "CLE", "CLE"), ("done", 2024, "NO", "NO")],
                      columns=["gsis", "season", "first_team", "last_team"]).set_index(["gsis", "season"])
    log = pd.DataFrame([("dobbins", "2024-09-06", "LAC"), ("dobbins", "2025-03-14", "FA"), ("dobbins", "2025-06-13", "DEN"), ("traded", "2024-01-05", "CHI"), ("traded", "2025-04-04", "PIT"),
                        ("stays", "2024-01-05", "KC"), ("back", "2024-01-05", "CLE"), ("back", "2025-03-14", "FA"), ("back", "2025-09-26", "CLE"), ("done", "2024-01-05", "NO")], columns=["gsis", "date", "team"])
    m = X.offseason_teams(rt, log, pd.DataFrame([("traded", "2025-03-16", "PIT")], columns=["gsis", "date", "team"])); day = lambda g, c: str(m.loc[(g, 2025), c])[:10]
    assert (day("dobbins", "left"), day("dobbins", "joined")) == ("2025-03-14", "2025-06-13")
    assert (day("traded", "left"), day("traded", "joined")) == ("2025-03-16", "2025-03-16")
    assert day("stays", "left") == day("stays", "joined") == "NaT"
    assert day("back", "left") == "2025-03-14" and day("back", "joined") == "NaT"                 # signed again only during the season (Kareem Hunt 2023)
    assert day("done", "left") == str(X.fa_open(2025))[:10]


def _rows(n, **k):
    b = dict(sid="1", date=pd.date_range("2025-10-01", periods=n), pos="RB", injury="", age=27.0, exp=4.0, e_x_gp_cur=3.0, e_x_team_games_cur=5.0, e_x_dc_team=1.0, e_x_dc_rank=1.0)
    return pd.DataFrame({**b, **k})


def test_a_passer_who_started_every_game_was_not_benched_in_january():
    """BENCH_FULL (Bo Nix, January 19, 2026, broken ankle in the playoffs, third on the chart: $1,532 to $852); Russell Wilson, sat down for the last two games of 2023, still was"""
    f = lambda day, gp, tg, l0: F.started_all(_rows(1, date=[pd.Timestamp(day)], e_x_gp_cur=gp, e_x_team_games_cur=tg, e_x_l0_games=l0))[0]
    assert f("2026-01-19", 17.0, 17.0, 17.0) == 1 and f("2026-02-05", 0.0, np.nan, 17.0) == 1 and f("2021-02-05", 0.0, np.nan, 16.0) == 1
    assert f("2024-01-20", 15.0, 17.0, 15.0) == 0 and 0 < f("2026-02-05", 0.0, np.nan, 16.5) < 1 and f("2026-10-05", 4.0, 4.0, 17.0) == 0


def test_a_banned_player_has_a_team():
    """BANNED_SIGNED (Calvin Ridley, autumn 2022): a suspension is not being unsigned; a free agent still is"""
    f = lambda ban: F.season_over(_rows(2, e_x_unsigned=1.0, e_x_suspended=ban)).e_x_unsigned.tolist()
    assert f(1.0) == [0, 0] and f(0.3) == [0, 0] and f(0.0) == [1, 1] and f(np.nan) == [1, 1]


def test_the_lift_for_a_back_who_won_the_job_ends_gently():
    """WON_JOB_V (Javonte Williams, September 2025, base $83 to $99 and price $1,286 to $590): a base that rises 10% costs him at most 6%"""
    lo, hi = F.WON_JOB_V
    assert 1.1 * np.exp(-F.AT_WON_JOB * np.log(1.1) / np.log(hi / lo)) > 0.94


def test_idle_guard_moves_a_hurt_player_slowly():
    """(Zach Ertz 2020) hurt, same tag, no game: at most IDLE_STEP a day; a new tag, a return or a cheap price goes through"""
    v = np.array([500.0, 700.0, 700.0]); s = np.exp(F.IDLE_STEP); g = lambda V, **k: F.idle_guard(np.array(V), _rows(len(V), **k))
    assert np.allclose(g(v, injury="IR"), [500, 500 * s, 500 * s * s])
    assert np.allclose(g([500, 300, 300], injury="IR"), [500, 500 / s, 500 / s / s])
    assert np.allclose(g(v), v)                                                                   # healthy
    assert np.allclose(g(v, injury=["Out", "IR", "IR"])[1], 700)                                  # news
    assert np.allclose(g(v, injury="IR", e_x_gp_cur=[3.0, 4.0, 4.0])[1], 700)                     # he played
    assert np.allclose(g([50, 90, 90], injury="IR"), [50, 90, 90])


def test_unsigned_cut_follows_the_calendar():
    """(Oliver 2026-12-26) nothing to mid-April, a hit by draft week, a serious one from June, only while he is on no team"""
    R = pd.DataFrame(dict(date=pd.to_datetime(["2026-04-01", "2026-04-15", "2026-04-25", "2026-06-01", "2026-08-01"]), e_x_unsigned=0.0, e_x_free_agent=1.0))
    assert np.allclose(F.unsigned_now(R) * F.UNSIGNED_OFF[1][-1], [0, 0, .25, .5, .5], atol=.01)
    assert not F.unsigned_now(R.assign(e_x_free_agent=0.0)).any()


def test_summer_cut_ends_by_games_and_slower_after_a_bad_start():
    """no release on a calendar day: in full before his team plays, gone after SUMMER_GAMES games, later for a man under last season's scoring"""
    n = 5; R = pd.DataFrame(dict(date=pd.to_datetime(["2025-09-01"] + ["2025-09-20"] * 4), e_x_team_games_cur=[0.0, 0.0, 1.0, 1.0, 3.0], e_x_ppg_cur=[np.nan, np.nan, 15.0, 7.5, 15.0], e_x_ppg_l0=15.0, e_x_l0_games=16.0))
    w = F.summer_weight(R)
    assert w[0] == w[1] == 1 and np.isclose(w[2], 1 - 1 / F.SUMMER_GAMES) and np.isclose(w[3], 1 - .5 / F.SUMMER_GAMES) and w[4] == 0


def test_played_age_is_level_through_the_end_of_january():
    """late in January the finished season's games stop counting as this season's; nobody gets a year younger for a week"""
    R = pd.DataFrame(dict(date=pd.to_datetime(["2026-01-10", "2026-01-28", "2026-02-02", "2026-08-01"]), age=[24.0, 24.05, 24.06, 24.56], e_x_team_games_cur=[17.0, 0.0, 0.0, 0.0]))
    assert np.allclose(F.played_age(R), 24.03, atol=.04)


def test_season_over_ends_last_springs_rookie_rules():
    """after the season a second-year player stops paying for his own class, and a rookie without a game is no longer one"""
    R = pd.DataFrame(dict(date=pd.to_datetime(["2025-12-20", "2026-01-30", "2026-02-20"]), exp=[0.0, 0.0, 1.0], e_x_draft_comp=1.0, e_x_rookie_backup=1.0))
    old, F.ROOK_OVER = F.ROOK_OVER, True
    try: out = F.season_over(R.copy())
    finally: F.ROOK_OVER = old
    assert out.exp.tolist() == [0, 1, 1] and out.e_x_draft_comp.tolist() == [1, 0, 0]


def test_second_round_notes():
    """RB_LET_GO, RB_IDLE and QB_STEP reach the players they describe and each leaves a neighbour alone"""
    b = dict(sid="1", date=pd.Timestamp("2025-11-10"), injury="", age=26.0, exp=5.0, e_x_ppg_l0=14.0, e_x_l0_games=15.0, e_x_ppg_cur=15.0, e_x_gp_cur=8.0, e_x_team_games_cur=9.0, e_x_dc_rank=1.0,
             e_x_draft_pick=10.0, e_x_contract_left=1.0, e_x_moved_off=0.0, e_x_new_team=1.0, e_x_vet_deal_cap=.028, e_x_cur_off_pct=.6, e_x_lead_out=0.0, e_x_last_snap_ratio=1.0)
    one = lambda v, **k: F.review_notes(np.array([float(v)]), pd.DataFrame([dict(b, **k)]))[0]
    assert one(2600, pos="RB") < 1250 and np.isclose(one(2600, pos="RB", e_x_ppg_cur=21.0), 2600) and np.isclose(one(2600, pos="RB", e_x_new_team=0.0), 2600)
    r = dict(pos="RB", exp=0.0, age=23.0, e_x_draft_pick=np.nan, e_x_new_team=0.0, e_x_vet_deal_cap=np.nan, e_x_ppg_l0=np.nan, e_x_l0_games=np.nan, e_x_ppg_cur=1.9, e_x_cur_off_pct=.25, e_x_dc_rank=2.0)
    assert one(140, **r) <= 10 and np.isclose(one(140, **{**r, "e_x_ppg_cur": 9.0}), 140) and np.isclose(one(140, **{**r, "e_x_draft_pick": 90.0}), 140)
    q = dict(pos="QB", exp=1.0, age=24.0, e_x_draft_pick=144.0, e_x_new_team=0.0, e_x_ppg_l0=10.6, e_x_l0_games=8.0, e_x_gp_cur=3.0, e_x_last_snap_ratio=20.0, e_x_dc_rank=2.0, e_x_ppg_cur=7.6)
    assert np.isclose(one(28, **q), F.NOTES["QB_STEP"]) and np.isclose(one(28, **{**q, "e_x_last_snap_ratio": 1.0}), 28)


def test_fourth_round_notes():
    """(Oliver's price review, 2026-12-26) each new floor and cap reaches the player it describes and leaves a neighbour alone"""
    b = dict(sid="1", date=pd.Timestamp("2025-11-10"), injury="", age=25.0, exp=2.0, e_x_ppg_l0=10.0, e_x_ppg_l1=np.nan, e_x_l0_games=15.0, e_x_ppg_cur=5.0, e_x_gp_cur=11.0, e_x_team_games_cur=11.0,
             e_x_dc_rank=2.0, e_x_draft_pick=107.0, e_x_moved_off=0.0, e_x_new_team=0.0, e_x_contract_left=2.0, e_x_vet_deal_cap=np.nan, e_x_lead_out=0.0, e_x_best_rank_4y=25.0)
    one = lambda v, **k: F.review_notes(np.array([float(v)]), pd.DataFrame([dict(b, **k)]))[0]
    N = F.NOTES
    lost = dict(pos="RB", e_x_form_last=5.0, e_x_cur_off_pct=.35, e_x_l0_off_pct=.65)
    assert np.isclose(one(100, **lost), 100 * (1 - N["RB_BENCHED"])) and np.isclose(one(100, **{**lost, "e_x_cur_off_pct": .6}), 100)
    rent = dict(pos="RB", date=pd.Timestamp("2025-08-10"), age=27.5, exp=4.0, e_x_team_games_cur=0.0, e_x_gp_cur=0.0, e_x_contract_left=0.0, e_x_rookie_backup=1500.0, e_x_vet_deal_cap=.02)
    assert one(130, **rent) < 100 and np.isclose(one(130, **{**rent, "e_x_rookie_backup": 300.0}), 130)
    hot = dict(pos="WR", e_x_draft_pick=np.nan, e_x_best_rank_4y=80.0, e_x_ppg_l0=6.0, e_x_l0_off_pct=.44, e_x_gp_cur=3.0, e_x_team_games_cur=3.0, e_x_cur_top_game_share=.6, e_x_max_2y=26.0)
    assert one(355, **hot) < 125 and np.isclose(one(355, **{**hot, "e_x_l0_off_pct": .7, "exp": 1.0}), 355)
    dealt = dict(pos="QB", age=28.8, exp=6.0, e_x_draft_pick=135.0, e_x_best_rank_4y=60.0, e_x_moved_cur=1.0)
    assert one(222, **dealt) < 150 and np.isclose(one(222, **{**dealt, "e_x_moved_cur": 0.0}), 222)
    wait = dict(pos="WR", date=pd.Timestamp("2020-09-24"), age=23.0, exp=0.0, e_x_draft_pick=59.0, e_x_gp_cur=0.0, e_x_team_games_cur=2.0, e_x_ppg_l0=np.nan, e_x_ppg_cur=np.nan)
    assert 125 < one(30, **wait) < one(60, **wait) and one(30, **{**wait, "e_x_draft_pick": 120.0}) == 30 and one(30, **{**wait, "injury": "IR"}) < 90 and one(30, **{**wait, "e_x_gp_cur": 1.0}) == 30
    soph = dict(pos="RB", date=pd.Timestamp("2021-07-06"), age=22.0, exp=1.0, e_x_draft_pick=52.0, e_x_gp_cur=0.0, e_x_team_games_cur=np.nan, e_x_ppg_l0=9.5, e_x_l0_off_pct=.4, e_x_form_last=12.0, e_x_ppg_cur=np.nan)
    assert 558 < one(200, **soph) < one(300, **soph) and one(200, **{**soph, "date": pd.Timestamp("2021-01-28")}) == 200 == one(200, **{**soph, "e_x_draft_pick": 100.0})
    hurt = {**soph, "date": pd.Timestamp("2021-10-12"), "e_x_team_games_cur": 5.0, "injury": "IR"}
    assert np.isclose(one(70, **hurt), N["RB_LOST_YEAR"]) and one(70, **{**hurt, "exp": 4.0}) == 70


def test_spring_floors_wait_for_free_agency_to_settle():
    """RB_TAKE comes in over March 21 to April 25 and needs snaps last season; QB_HEIR comes in once the old starter can sign elsewhere"""
    b = dict(pos="RB", injury="", age=25.0, exp=2.0, e_x_vacated=.3, e_x_recent_max3=30.0, e_x_l0_off_pct=.4, e_x_ppg_l0=8.0, e_x_ppg_l1=8.0, e_x_l0_games=10.0, e_x_draft_pick=251.0, e_x_moved_off=0.0, e_x_team_games_cur=0.0)
    f = lambda d, **k: F.preseason_backs(np.array([50.0]), pd.DataFrame([{**b, "date": pd.Timestamp(d), **k}]))[0]
    assert np.isclose(f("2025-03-18"), 50) and 51 < f("2025-04-08") < f("2025-05-01") and np.isclose(f("2025-05-01"), F.RB_TAKE) and np.isclose(f("2025-05-01", e_x_l0_off_pct=.04), 50)
    q = dict(pos="QB", injury="", exp=1.0, e_x_draft_pick=10.0, e_x_big_games=0.0, e_x_vacated=.25, e_x_dc_rank=np.nan, e_x_team_games_cur=0.0)
    h = lambda d: F.qb_heir(np.array([40.0]), pd.DataFrame([{**q, "date": pd.Timestamp(d)}]))[0]
    assert np.isclose(h("2025-03-10"), 40) and np.isclose(h("2025-04-15"), F.QB_HEIR + F.QB_HEIR_NEW)


def test_camp_season_enders_start_on_the_day_they_were_reported():
    """data/faab_value/camp_season_enders.csv: dated, sourced, before week 1, and over by the second week"""
    from lotg_support import faab_pipeline as P, faab_features as X
    H = pd.read_csv(F.DATA / "camp_season_enders.csv", parse_dates=["start"])
    assert len(H) and H.source.str.startswith("https://").all() and H.gsis_id.str.match(r"00-\d{7}$").all()
    assert all(r.start <= pd.Timestamp(X.KO_ALL[r.start.year]) for r in H.itertuples())
    d = pd.to_datetime(["2021-07-19", "2021-07-20", "2021-09-14", "2021-09-28"]).values
    assert P.camp_out(["00-0036414"] * 4, d, H).tolist() == [0, 1, 1, 0] and P.camp_out(["00-0000000"] * 4, d, H).sum() == 0


def test_the_next_passer_up_is_paid_once_he_plays():
    """a young backup passer keeps the full lift only when he played in his team's last game (LAST_GAME idle, next)"""
    b = dict(pos="QB", injury="", exp=1.0, e_x_team_games_cur=6.0, e_x_cur_games=1.0, e_x_dc_rank=2.0, e_x_lg_pts=0.0, e_x_lg_avg=0.0, e_x_lg_n=0.0, e_x_lg_days=2.0, e_x_lg_left=10.0, e_x_lg_xavg=0.0, e_x_lg_xfp=0.0)
    f = lambda **k: F.last_game_adjust(np.array([30.0]), pd.DataFrame([{**b, **k}]))[0]
    assert np.isclose(f(), 30 * np.exp(F.LAST_GAME["QB:idle"])) and f(e_x_lg_xfp=12.0) > f() and np.isclose(f(e_x_dc_rank=3.0), 30)


def test_back_hired_into_an_open_role_is_not_losing_it_to_young_teammates():
    """Derrick Henry 2024: signed for 3.1% of the cap where 16% of the offense had opened up"""
    R = pd.DataFrame(dict(e_x_moved_off=[1.0, 0.0, 1.0, 1.0], e_x_vacated=[.16, .16, .0, .16], e_x_vet_deal_cap=[.031, .031, .031, .005]))
    assert F.hired_role(R).tolist() == [1, 0, 0, 0]


if __name__ == "__main__":
    for fn in [v for k, v in list(globals().items()) if k.startswith("test_") and callable(v)]:
        print(f"{fn.__name__}:")
        fn()
        print("  ok")
    print("\nall faab value checks passed")


def test_rb_old_hi_docks_a_32_plus_rb_valued_over_1000():
    b = dict(pos="RB", age=32.8, exp=10.0, injury="", V_raw=950.0)
    rows = [b, dict(b, age=31.9), dict(b, pos="WR"), b, b]
    t = _final(rows, [1269, 1269, 1269, 875, 600], rb_old_hi=-0.1)["rb_old_hi"]
    assert np.isclose(t[0], -0.1) and t[1] == 0 and t[2] == 0 and np.isclose(t[3], -0.05, atol=0.01) and t[4] == 0
    assert F.load_params().get("rb_old_hi") == -0.1   # Oliver 2026-11-10 (Henry a mid-low first)


def test_depth_chart_benched_qb():
    """depth_chart reads the charts out by the date: Fields was the Jets' QB1 until his benching (2025-11-17), then QB2"""
    from lotg_support import faab_features as X, faab_frame as kp
    if kp._read("dc_2025.csv") is None:
        print("skip: no depth charts cached"); return
    import pandas as pd
    rk, pv = X.depth_chart(pd.DataFrame(dict(gsis=["00-0036945", "00-0036945"], date=["2025-11-10", "2025-11-19"])), seasons=[2025])
    assert list(rk) == [1, 2] and pv[1] == 1, (rk, pv)


def test_team_now_l0_mover():
    """team_now_l0 judges an offseason mover by his new team: Curtis Samuel (Washington 2023, 4-13) on Buffalo in June 2024"""
    import glob
    from lotg_support import faab_features as X
    fs = sorted(glob.glob(str(X.D.CACHE / "roster_weekly_*.parquet")))
    if not fs or not (X.D.CACHE / "games.parquet").exists():
        print("skip: no roster/schedule cache"); return
    import pandas as pd
    W = pd.concat([pd.read_parquet(f, columns=["season", "week", "team", "gsis_id", "game_type"]) for f in fs])
    W = W[W.game_type == "REG"].rename(columns={"gsis_id": "gsis"})
    w, im = X.team_now_l0(pd.DataFrame(dict(gsis=["00-0033282"], date=["2024-06-29"])), W)
    assert w[0] > 0.6 and im[0] > 25, (w, im)


def test_last_game_moves_only_cheap_players_and_ramps():
    def adj(V, term, pos="WR", **kw):
        d = dict(pos=pos, exp=1.0, injury="", e_x_lg_pts=0.0, e_x_lg_xfp=0.0, e_x_lg_avg=8.0, e_x_lg_xavg=8.0, e_x_lg_pts2=4.0, e_x_lg_n=8.0, e_x_lg_days=3.0, e_x_lg_left=8.0,
                 e_x_team_games_cur=9.0, e_x_gp_cur=9.0, e_x_cur_games=9.0, e_x_recent_max3=9.0, e_x_dc_rank=2.0)
        old = F.LAST_GAME; F.LAST_GAME = {f"{pos}:{term}": 0.4}
        try: return float(F.last_game_adjust(np.array([V]), pd.DataFrame([{**d, **kw}]))[0]) / V
        finally: F.LAST_GAME = old
    full = np.exp(0.4)
    assert abs(adj(30.0, "drop") - full) < 1e-9 and adj(200.0, "drop") == 1.0 and 1 < adj(70.0, "drop") < full      # cheap players, faded in
    assert 1 < adj(30.0, "drop", e_x_lg_pts=5.0) < full and adj(30.0, "drop", e_x_lg_pts=9.0) == 1.0                # by the size of the drop
    assert adj(30.0, "drop", injury="IR") == 1.0 == adj(30.0, "drop", e_x_lg_n=1.0, e_x_team_games_cur=9.0)         # not when hurt or just back
    assert adj(30.0, "drop", e_x_lg_days=36.0) == 1.0 == adj(30.0, "drop", e_x_lg_left=0.0) and adj(30.0, "drop", e_x_lg_pts=np.nan) == 1.0
    assert abs(adj(30.0, "pop", e_x_lg_pts=20.0) - full) < 1e-9 and adj(30.0, "pop", e_x_lg_pts=20.0, exp=3.0) == 1.0
    idle = dict(pos="QB", exp=2.0, e_x_dc_rank=2.0, e_x_cur_games=0.0, e_x_lg_pts=np.nan)
    assert abs(adj(30.0, "idle", **idle) - full) < 1e-9 and adj(30.0, "idle", **{**idle, "e_x_dc_rank": 3.0}) == 1.0


def test_fringe_form_ramps_and_leaves_stars_and_backups_alone():
    def adj(V, key, form="FRINGE_FORM", b=0.4, **kw):
        d = dict(pos=key.split(":")[0], exp=4.0, age=26.0, injury="", date="2025-10-15", e_x_lg_pts=20.0, e_x_lg_xfp=16.0, e_x_lg_avg=8.0, e_x_lg_xavg=8.0, e_x_lg_n=6.0, e_x_lg_days=3.0, e_x_lg_left=8.0, e_x_lg_exp=8.0,
                 e_x_team_games_cur=7.0, e_x_gp_cur=7.0, e_x_ppg_cur=9.0, e_x_cur_xfp_pg=9.0, e_x_snap_jump=0.0, e_x_new_team=0.0, e_x_draft_pick=200.0)
        old = F.FRINGE_FORM, F.EXPECTED_FORM; F.FRINGE_FORM, F.EXPECTED_FORM = {}, {}; setattr(F, form, {key: b})
        try: return float(F.fringe_form(np.array([V]), pd.DataFrame([{**d, **kw}]))[0]) / V
        finally: F.FRINGE_FORM, F.EXPECTED_FORM = old
    full = np.exp(0.4)
    assert abs(adj(30.0, "WR:xup") - full) < 1e-9 and 1 < adj(120.0, "WR:xup") < full and adj(200.0, "WR:xup") == 1.0   # cheap players, faded in
    assert 1 < adj(30.0, "WR:xup", e_x_lg_xfp=11.0) < full and adj(30.0, "WR:xup", e_x_lg_xfp=8.0) == 1.0               # by the size of the jump
    assert adj(30.0, "WR:xup", injury="Out") == 1.0 == adj(30.0, "WR:xup", date="2025-04-01", e_x_lg_days=90.0)         # not hurt, in season
    assert abs(adj(12.0, "TE:big") - full) < 1e-9 and 1 < adj(25.0, "TE:big") < full and adj(40.0, "TE:big") == 1.0     # one good game never lifts a TE past $40
    assert adj(40.0, "TE:hurt", b=-0.4, injury="IR") < 0.7                                                              # a cut still applies there
    x = dict(form="EXPECTED_FORM")
    assert abs(adj(30.0, "RB:su", **x) - full) < 1e-9 and 1 < adj(30.0, "RB:su", e_x_lg_exp=13.0, **x) < full and adj(130.0, "RB:su", **x) == 1.0
    assert adj(30.0, "RB:sd", **x) == 1.0 and abs(adj(30.0, "RB:sd", e_x_lg_xfp=1.0, **x) - full) < 1e-9 and adj(30.0, "RB:sd", e_x_lg_xfp=1.0, injury="Out", **x) == 1.0
    assert adj(30.0, "RB:su", e_x_lg_exp=np.nan, **x) == 1.0                                                            # no ranks that week, no change


def test_jump_ramp_holds_back_only_the_extreme_part():
    n = 30; R = pd.DataFrame(dict(sid=["1"] * n + ["2"] * n + ["3"] * n, date=list(pd.date_range("2025-10-01", periods=n)) * 3, e_x_team_games_cur=5.0)); k = np.arange(n) < 10
    V = np.r_[np.where(k, 20.0, 5.0), np.where(k, 20.0, 17.0), np.where(k, 400.0, 100.0)]
    old = F.JUMP_FREE; F.JUMP_FREE = 0.4
    try: out = F.jump_ramp(V, R); off = F.jump_ramp(V, R.assign(e_x_team_games_cur=0.0))
    finally: F.JUMP_FREE = old
    assert np.allclose(out[:10], 20.0) and 5.0 < out[10] < 20.0 * np.exp(-0.4) + 1e-9 and (np.diff(out[10:n]) <= 1e-9).all() and abs(out[n - 1] - 5.0) < 1e-9
    assert np.allclose(out[n:], V[n:]) and np.allclose(off, V)         # small moves, pricey players and the offseason pass through


def test_idle_cap_only_for_aging_backs_signed_in_midseason():
    def cap(V=100.0, **kw):
        d = dict(pos="RB", age=28.0, injury="", e_x_dc_rank=np.nan, e_x_new_team=1.0, e_x_suspended=0.0, e_x_unsigned=0.0, e_x_team_games_cur=9.0, e_x_gp_cur=0.0)
        return float(F.idle_cap(np.array([V]), pd.DataFrame([{**d, **kw}]))[0])
    assert abs(cap() - F.IDLE_CAP) < 1e-9 and cap(V=2.0) == 2.0
    assert F.IDLE_CAP < cap(e_x_team_games_cur=6.5) < 100 and F.IDLE_CAP < cap(age=26.0) < 100 and F.IDLE_CAP < cap(e_x_gp_cur=1.0) < 100
    for kw in (dict(pos="WR"), dict(injury="IR"), dict(e_x_dc_rank=2.0), dict(e_x_new_team=0.0), dict(e_x_gp_cur=2.0), dict(age=24.0), dict(e_x_suspended=1.0), dict(e_x_team_games_cur=4.0)): assert cap(**kw) == 100.0, kw
    new = lambda w: cap(e_x_new_team=np.nan, e_x_signed_week=w)          # no game for the new team yet: the week he joined a roster counts
    assert abs(new(9.0) - F.IDLE_CAP) < 1e-9 and new(1.0) == new(2.0) == new(np.nan) == 100.0 and F.IDLE_CAP < new(3.5) < 100
    fresh = cap(e_x_new_team=np.nan, e_x_signed_week=9.0, e_x_team_games_cur=np.nan)     # signed, his team has not played since: half the cap
    assert abs(fresh - np.sqrt(100.0 * F.IDLE_CAP)) < 1e-9
    two = lambda ppg: cap(e_x_gp_cur=2.0, e_x_ppg_cur=ppg)
    assert F.IDLE_CAP < two(2.0) < two(7.0) < two(17.0) == 100.0 == cap(e_x_gp_cur=4.0, e_x_ppg_cur=2.0)


def test_signed_week_shows_from_the_week_he_joins_a_roster():
    import tempfile
    from lotg_support import faab_features as X
    with tempfile.TemporaryDirectory() as t:
        pd.DataFrame([("a", 2023, 9, "DEV"), ("a", 2023, 10, "ACT"), ("a", 2023, 3, "RET"), ("b", 2023, 1, "ACT")],
                     columns=["gsis_id", "season", "week", "status"]).to_parquet(Path(t) / "roster_weekly_2023.parquet")
        f = lambda g, *d: list(X.signed_week(pd.DataFrame(dict(gsis=g, date=list(d))), cache=t))
        early, on, jan, feb, nxt = f("a", "2023-10-25", "2023-11-10", "2024-01-10", "2024-02-10", "2024-10-01")
        assert np.isnan([early, feb, nxt]).all() and on == jan == 9.0
        assert f("b", "2023-09-10") == [1.0] and np.isnan(f("c", "2023-11-10")).all()


def test_fringe_roles_floors_and_caps():
    def role(V, **kw):
        d = dict(pos="RB", age=25.0, exp=2.0, injury="", date="2024-10-15", e_x_dc_rank=9.0, e_x_draft_pick=150.0, e_x_gp_cur=4.0, e_x_team_games_cur=5.0)
        return float(F.fringe_roles(np.array([V]), pd.DataFrame([{**d, **kw}]))[0])
    third = dict(e_x_dc_rank=3.0, e_x_cur_off_pct=0.03, e_x_ppg_cur=1.0, exp=4.0)
    assert abs(role(50.0, **third) - F.ROLES["RB_THIRD"]) < 1e-9                                 # special teams only
    assert abs(role(150.0, **third) - 150.0) < 1e-6 and 10 < role(85.0, **third) < 85.0                     # the cap fades out as the price rises
    assert role(50.0, **{**third, "e_x_lg_xfp": 12.0}) == 50.0                                   # he had the ball last week
    assert role(50.0, **{**third, "exp": 0.0}) > 2 * F.ROLES["RB_THIRD"]                         # a rookie keeps more
    star = dict(pos="WR", e_x_aw_allpro1=0.16, e_x_gp_cur=0.0, age=30.0, exp=9.0)
    assert role(1.0, **star) == F.ROLES["STAR_ONCE"] and role(1.0, **{**star, "e_x_unsigned": 1.0}) == 1.0 == role(1.0, **{**star, "e_x_gp_cur": 3.0})
    new = dict(e_x_new_team_days=2.0, e_x_ppg_l0=11.0, exp=6.0, age=28.0)
    assert role(3.0, **new) == F.ROLES["RB_SIGNED"] and role(3.0, **{**new, "e_x_new_team_days": 60.0}) == 3.0 == role(3.0, **{**new, "e_x_new_team_days": np.nan})
    late = dict(pos="QB", exp=1.0, e_x_draft_pick=178.0, e_x_team_win_cur=0.1, e_x_dc_rank=1.0)
    assert F.ROLES["QB_LATE_PICK"] - 1e-6 <= role(290.0, **late) < 100 and abs(role(290.0, **{**late, "e_x_team_win_cur": 0.6}) - 290.0) < 1e-6
    assert np.isnan(role(np.nan)) and role(40.0) == 40.0


def test_next_man_part_time_and_crowded_receivers():
    def role(V, f=None, **kw):
        d = dict(pos="RB", age=26.5, exp=3.0, injury="", date="2021-10-13", e_x_dc_rank=2.0, e_x_draft_pick=260.0, e_x_gp_cur=5.0, e_x_team_games_cur=5.0,
                 e_x_lead_ppg=12.0, e_x_lead_left=1.0, e_x_ppg_cur=6.7, e_x_ypc_3s=3.9, e_x_cur_fpoe_pg=-2.0)
        return float((f or F.fringe_roles)(np.array([V]), pd.DataFrame([{**d, **kw}]))[0])
    assert abs(role(7.5) - F.ROLES["RB_NEXT_MAN"]) < 1e-6 and role(7.5, e_x_lead_left=0.0) < 7.6 and role(7.5, e_x_dc_rank=3.0) < 7.6
    wr = dict(pos="WR", exp=1.0, date="2020-09-30", e_x_cur_off_pct=.44, e_x_ppg_cur=8.5, e_x_lead_left=np.nan)
    assert role(100.0, **wr) <= F.ROLES["WR_PART"] + 1e-6 and role(100.0, **{**wr, "e_x_cur_off_pct": .8}) > 99.9 and role(200.0, **wr) > 199.9
    old = dict(f=F.wr_crowd, pos="WR", exp=6.0, date="2021-08-31", e_x_gp_cur=0.0, e_x_team_games_cur=np.nan, e_x_vacated=-.18)
    assert abs(role(200.0, **old) - 200 * (1 - F.WR_CROWD)) < 1e-6
    assert role(200.0, **{**old, "e_x_vacated": .1}) == 200.0 == role(200.0, **{**old, "exp": 1.0}) and role(400.0, **old) == 400.0


def test_fifth_round_notes():
    """(Oliver's price review, 2026-12-26) WR_UDFA, RB_REPLACED and ROOK_QUIET reach the players they describe and leave a neighbour alone"""
    b = dict(sid="1", date=pd.Timestamp("2023-10-10"), injury="", age=26.5, exp=4.0, e_x_ppg_l0=10.0, e_x_ppg_l1=9.0, e_x_l0_games=14.0, e_x_ppg_cur=14.0, e_x_gp_cur=4.0, e_x_team_games_cur=5.0,
             e_x_dc_rank=1.0, e_x_draft_pick=np.nan, e_x_moved_off=0.0, e_x_new_team=0.0, e_x_contract_left=2.0, e_x_vet_deal_cap=np.nan, e_x_lead_out=0.0, e_x_best_rank_4y=25.0, e_x_cur_off_pct=.8,
             e_x_l0_off_pct=.8, e_x_l0_tgt_share=.2, e_x_cur_tgt_share=.2, e_x_last_snap_ratio=1.0)
    one = lambda v, **k: F.review_notes(np.array([float(v)]), pd.DataFrame([dict(b, **k)]))[0]
    wr = dict(pos="WR")
    assert one(980, **wr) < 450 and np.isclose(one(980, **{**wr, "e_x_best_rank_4y": 4.0}), 980) and one(980, **{**wr, "e_x_draft_pick": 40.0}) > 450
    rb = dict(pos="RB", date=pd.Timestamp("2022-11-15"), exp=3.0, e_x_draft_pick=74.0, e_x_draft_comp=1.0, e_x_contract_left=0.0, e_x_ppg_cur=11.0, e_x_gp_cur=9.0, e_x_team_games_cur=9.0)
    assert one(390, **rb) < 220 and np.isclose(one(390, **{**rb, "e_x_draft_comp": 0.0}), 390) and np.isclose(one(390, **{**rb, "e_x_contract_left": 1.0}), 390)
    rk = dict(pos="WR", date=pd.Timestamp("2023-11-08"), age=22.0, exp=0.0, e_x_draft_pick=100.0, e_x_ppg_l0=np.nan, e_x_ppg_l1=np.nan, e_x_l0_games=np.nan, e_x_ppg_cur=2.5, e_x_gp_cur=8.0, e_x_team_games_cur=9.0,
              e_x_cur_off_pct=.3, e_x_best_rank_4y=np.nan, e_x_dc_rank=4.0)
    assert one(50, **rk) < 30 and all(np.isclose(one(50, **{**rk, **k}), 50) for k in (dict(e_x_draft_pick=30.0), dict(e_x_cur_off_pct=.6), dict(e_x_ppg_cur=8.0), dict(injury="IR")))


def test_sixth_round_notes():
    """(2026-12-26) WR_SLOW holds a first-round receiver whose rookie year went nowhere at about a second until he has a real sample, and the year of experience
    counts from the day last season's numbers roll over"""
    b = dict(sid="1", pos="WR", date=pd.Timestamp("2025-11-11"), injury="", age=24.1, exp=2.0, e_x_ppg_l0=11.6, e_x_ppg_l1=5.5, e_x_l0_games=15.0, e_x_ppg_cur=15.2, e_x_gp_cur=8.0, e_x_team_games_cur=9.0,
             e_x_dc_rank=1.0, e_x_draft_pick=21.0, e_x_moved_off=0.0, e_x_new_team=0.0, e_x_contract_left=1.0, e_x_vet_deal_cap=np.nan, e_x_lead_out=0.0, e_x_best_rank_4y=39.0, e_x_cur_off_pct=.79,
             e_x_l0_off_pct=.7, e_x_l0_tgt_share=.2, e_x_cur_tgt_share=.2, e_x_last_snap_ratio=1.0)
    one = lambda v, **k: F.review_notes(np.array([float(v)]), pd.DataFrame([dict(b, **k)]), dict(WR_NO15=0.0))[0]
    assert one(775) < 460 and all(np.isclose(one(775, **k), 775) for k in (dict(e_x_ppg_l1=9.0), dict(e_x_draft_pick=60.0), dict(e_x_ppg_cur=17.0, e_x_gp_cur=10.0)))
    d = pd.DataFrame(dict(date=pd.to_datetime(["2025-01-12", "2025-01-29", "2025-02-05", "2025-10-05"]), e_x_team_games_cur=[17.0, np.nan, np.nan, 5.0]))
    assert F.rolled_early(d).tolist() == [False, True, False, False]
    te = pd.DataFrame([dict(sid="1", pos="TE", date=pd.Timestamp(d), injury="", age=26.0, exp=4.0, e_x_offseason=1.0, e_x_gp_cur=0.0, e_x_ppg_l0=14.0, e_x_l0_games=16.0, e_x_draft_pick=86.0,
                            e_x_l0_off_pct=.8, e_x_dc_rank=1.0) for d in ("2022-07-10", "2022-08-20")])
    a, z = F.ready_adjust(np.array([1500.0, 1500.0]), te)
    assert z / a > .75                                            # (TE_FLAT) no 30% drop from July to August


def test_seventh_round_offseason():
    """(2026-12-26) prices that rose from January to April with no news: HEIR_TRIED, QB_YOUNG_LATE, RENTAL_END, QB_L1"""
    b = dict(sid="1", pos="QB", injury="", date=pd.Timestamp("2022-04-20"), age=25.0, exp=4.0, e_x_draft_pick=10.0, e_x_vacated=.25, e_x_big_games=16.0, e_x_career_over=0.0, e_x_team_games_cur=np.nan, e_x_dc_rank=np.nan)
    heir = lambda **k: float(F.qb_heir(np.array([5.0]), pd.DataFrame([dict(b, **k)]))[0])
    assert heir() == 5.0 and heir(e_x_big_games=2.0) == F.QB_HEIR + F.QB_HEIR_NEW and heir(exp=1.0) == F.QB_HEIR and heir(exp=1.0, e_x_career_over=1.0) == 5.0      # Josh Rosen; Jordan Love; Dwayne Haskins
    y = dict(sid="1", pos="QB", injury="", date=pd.Timestamp("2024-03-05"), age=23.5, exp=2.0, e_x_l0_games=17.0, e_x_ppg_l0=15.15, e_x_moved_off=0.0, e_x_vet_deal_cap=np.nan, e_x_team_games_cur=np.nan, e_x_gp_cur=0.0,
             e_x_l0_tgt_share=0.0, e_x_l0_off_pct=1.0, e_x_best_rank_4y=16.0, e_x_dc_rank=np.nan, e_x_ppg_l1=np.nan)
    young = lambda **k: float(F.preseason_vets(np.array([200.0]), pd.DataFrame([dict(y, **k)]))[0])
    assert young(e_x_draft_pick=144.0) < 215 and young(e_x_draft_pick=20.0) > 350                                                            # Sam Howell
    d = dict(sid="1", pos="QB", injury="", age=30.0, exp=7.0, e_x_draft_pick=135.0, e_x_top12_6y=0.0, e_x_ppg_l1=15.4, e_x_ppg_l0=np.nan, e_x_ppg_cur=np.nan, e_x_gp_cur=0.0, e_x_l0_games=2.0, e_x_team_games_cur=np.nan)
    assert float(F.swap_review(np.array([125.0]), pd.DataFrame([dict(d, date=pd.Timestamp("2025-01-28"))]))[0]) < 60                  # Joshua Dobbs


def test_eighth_round_known_absences():
    """(2026-12-26) LOST_BUILD, QB_LIVE_SAT, FREE_BUILD"""
    r = dict(sid="1", pos="WR", injury="IR", exp=0.0, e_x_gp_cur=0.0, e_x_inj_rate_2y=1.0, e_x_draft_pick=8.0)
    build = lambda day, **k: float(F.lost_build(pd.DataFrame([dict(r, date=pd.Timestamp(day), **k)]))[0])
    assert build("2026-09-15") < .1 < build("2026-10-06") < .9 and build("2026-11-10") == 1.0                    # Jordyn Tyson: the lost year builds with the weeks
    assert build("2026-09-15", e_x_draft_pick=120.0) == build("2026-09-15", exp=1.0) == build("2026-09-15", injury="") == build("2026-09-15", e_x_gp_cur=3.0) == 1.0
    q = dict(sid="1", pos="QB", injury="", date=pd.Timestamp("2024-11-28"), age=27.5, exp=5.0, e_x_team_games_cur=11.0, e_x_gp_cur=10.0, e_x_ppg_cur=13.5, e_x_cur_off_pct=.98, e_x_cur_tgt_share=0.0, e_x_dc_rank=1.0,
             e_x_ppg_l0=np.nan, e_x_l0_off_pct=np.nan, e_x_draft_pick=6.0, e_x_vet_deal_cap=.004)
    live = lambda d: float(F.still_wrs(np.array([20.0]), pd.DataFrame([dict(q, e_x_last_opp_days=d)]))[0])
    assert live(3.0) == live(14.0) > 50 and live(21.0) == 20.0                                                   # Daniel Jones, benched and released: a stale depth chart
    f = lambda d, **k: float(F.unsigned_now(pd.DataFrame([dict(dict(date=pd.Timestamp("2023-07-11"), e_x_unsigned=1.0, e_x_free_agent=1.0, e_x_free_days=d, e_x_offfield=0.0), **k)]))[0])
    assert .4 < f(F.FREE_BUILD / 2) < .6 and .65 < f(33.0) < .8 and f(90.0) == f(np.nan) == f(3.0, e_x_offfield=1.0) == 1.0                         # half of the way; Dalvin Cook, 33 days; free since March; retired


def test_ninth_round_bench_quarterbacks():
    """(2026-12-26) BENCH_QB: in season a passer behind a healthy starter is worth a bench spot"""
    q = dict(sid="1", pos="QB", injury="", date=pd.Timestamp("2025-10-07"), age=25.5, exp=1.0, e_x_team_games_cur=5.0, e_x_gp_cur=0.0, e_x_ppg_cur=np.nan, e_x_dc_rank=2.0, e_x_draft_pick=188.0, e_x_contract_left=2.0,
             e_x_moved_off=0.0, e_x_lg_days=np.nan, e_x_lg_xfp=np.nan, e_x_last_opp_days=np.nan)
    f = lambda v, **k: float(F.bench_qb(np.array([v]), pd.DataFrame([dict(q, **k)]))[0]); at = F.BENCH_QB[1]
    assert np.isclose(f(26.0), at) and f(5.0) == 5.0                                                             # Tanner McKee; never a raise
    assert at < f(85.0) < 85.0 and f(150.0) == 150.0                                                             # fades out: that price says more than bench
    assert f(26.0, e_x_dc_rank=1.0) == f(26.0, e_x_team_games_cur=0.0) == f(26.0, pos="WR") == 26.0
    assert f(26.0, date=pd.Timestamp("2026-01-12")) == 26.0                                                      # after our season: the next job
    assert f(26.0, e_x_draft_pick=12.0) == 26.0 and np.isclose(f(26.0, e_x_draft_pick=12.0, e_x_moved_off=1.0), at)   # an heir; Trey Lance, traded away
    assert f(26.0, e_x_lg_days=2.0, e_x_lg_xfp=12.0) == 26.0                                                     # Joe Flacco: he just played
    v = dict(e_x_dc_rank=1.0, age=30.0, e_x_ppg_cur=13.0, e_x_contract_left=0.0, e_x_last_opp_days=2.0, e_x_gp_cur=5.0)
    assert np.isclose(f(20.0, **v), at)                                                                          # Jacoby Brissett 2022
    assert f(20.0, **dict(v, e_x_contract_left=2.0)) == f(20.0, **dict(v, e_x_ppg_cur=18.0)) == f(20.0, **dict(v, age=25.0)) == f(20.0, **dict(v, e_x_last_opp_days=18.0)) == 20.0


def test_ninth_round_teammate_cut():
    """(2026-12-26) PAIR_LEAST, PAIR_EVEN: the lesser of two receivers on one team"""
    k = dict(pos="WR", e_x_cur_games=8.0); mate = np.array([1, 0]); lag = np.array([-1, -1]); seen = []
    keep = F.cold_starter
    F.cold_starter = lambda out, R: (seen.append(np.array(out)), out)[1]                                         # the stage right after the cut
    try:
        def cut(v, sh, other=.28):
            R = pd.DataFrame([dict(k, sid="1", e_x_cur_tgt_share=sh), dict(k, sid="2", e_x_cur_tgt_share=other)])
            seen.clear()
            try: F.post_rules(np.array([v, 3000.0]), R, dict(wr_pair=-2.9), mate, lag)
            except Exception:
                if not seen: raise
            return float(seen[0][0])
        assert np.isclose(cut(1450.0, .15), 1450.0) and np.isclose(cut(1800.0, .15), F.PAIR_LEAST)               # better is never cheaper than this
        assert cut(2600.0, .15) < cut(2600.0, .27) < cut(2600.0, .32) < 2600.0                                   # an even share of the targets: less of a cut
    finally:
        F.cold_starter = keep


def test_tenth_round_bench_players():
    """(2026-12-27) BENCH: listed behind others, healthy and barely used in season"""
    q = dict(sid="1", pos="WR", injury="", date=pd.Timestamp("2025-11-04"), age=23.5, exp=0.0, e_x_team_games_cur=8.0, e_x_dc_rank=3.0, e_x_draft_pick=105.0, e_x_cur_xfp_pg=1.0, e_x_lg_days=2.0, e_x_lg_xfp=0.0,
             e_x_lead_out=0.0, e_x_cuff_act=0.0)
    f = lambda v, **k: float(F.bench_idle(np.array([v]), pd.DataFrame([dict(q, **k)]))[0]); at = F.BENCH[1]
    assert np.isclose(f(12.8), at) and f(5.0) == 5.0                                                             # Danny Gray 2022; never a raise
    assert at < f(19.0) < 19.0 and f(40.0) == 40.0 and f(12.8, e_x_team_games_cur=1.0) == 12.8                   # fades out with the price; not after one game
    for k in (dict(e_x_dc_rank=1.0), dict(injury="IR"), dict(e_x_lg_xfp=9.0), dict(e_x_cur_xfp_pg=8.0), dict(e_x_draft_pick=40.0), dict(pos="QB"), dict(pos="RB", e_x_lead_out=1.0), dict(date=pd.Timestamp("2026-01-12"))):
        assert f(12.8, **k) == 12.8, k


def test_tenth_round_narrow_lead_and_soft_floor():
    """(2026-12-27) LEAD_WEEKS, LEAD_MISSED, SOFT_FLOOR"""
    lost = lambda w, tg=10.0, gp=9.0: float(F.lead_lost(pd.DataFrame([dict(e_x_team_games_cur=tg, e_x_gp_cur=gp, e_x_tgt_lead_w=w, e_x_wk_opp_ratio=1.8)]))[0])
    assert np.isclose(lost(1 - 1 / 17), 1) and np.isclose(lost(1 - 2 / 17), .5) and np.isclose(lost(1 - 3 / 17), 0)   # a week's fluke, then a teammate who has passed him (A.J. Brown 2025)
    assert lost(1 - 3 / 17, gp=7.0) == 1.0                                                                       # a real absence still counts
    keep = F.SOFT_STAGES
    def held(V, R): return np.maximum(V, 100.0)
    try:
        F.SOFT_STAGES = ("held",); out = F.softened(held, np.array([20.0, 60.0, 150.0]), None)
        assert out[0] < out[1] < 100.0 and out[2] == 150.0
        F.SOFT_STAGES = (); assert F.softened(held, np.array([20.0]), None)[0] == 100.0
    finally:
        F.SOFT_STAGES = keep


def test_eleventh_round_left_hurt_and_limits():
    """(2026-12-27) OLD_OUT_AGAIN, REPLACED_HOT, NO15_LEAST"""
    q = dict(sid="1", injury="", date=pd.Timestamp("2026-11-09"), e_x_team_games_cur=8.0, e_x_dc_rank=1.0, e_x_l0_games=15.0, e_x_moved_off=0.0)
    f = lambda v, **k: float(F.review_notes(np.array([v]), pd.DataFrame([dict(q, **k)]))[0])
    old = dict(pos="RB", age=28.7, exp=7.0, e_x_gp_cur=2.0, e_x_ppg_cur=21.7, e_x_ppg_l0=15.8, e_x_ppg_l1=17.2, e_x_draft_pick=24.0, e_x_contract_left=1.0, e_x_best_rank_4y=3.0)
    hurt = dict(old, e_x_last_opp_ratio=.18, e_x_last_snap_ratio=.24, e_x_last_opp_days=1.0)
    assert f(1370.0, **hurt) < .8 * f(1370.0, **old)                                                    # Josh Jacobs, November 9, 2026
    assert np.isclose(f(1370.0, **dict(hurt, e_x_last_opp_days=20.0)), f(1370.0, **old))                # old news
    assert np.isclose(f(1370.0, **dict(hurt, e_x_last_snap_ratio=.9)), f(1370.0, **old))                # few chances, but on the field
    rb = dict(pos="RB", age=25.4, exp=3.0, e_x_ppg_cur=14.5, e_x_ppg_l0=10.7, e_x_ppg_l1=6.4, e_x_draft_pick=126.0, e_x_draft_comp=1.0, e_x_contract_left=0.0, e_x_best_rank_4y=27.0)
    assert f(265.0, e_x_gp_cur=8.0, **rb) < 200 and f(265.0, e_x_gp_cur=2.0, **rb) > f(265.0, e_x_gp_cur=8.0, **rb)     # Chuba Hubbard, November 2, 2024
    assert f(382.0, e_x_gp_cur=9.0, **dict(rb, e_x_contract_left=3.0)) == 382.0                        # extended
    wr = dict(pos="WR", age=25.0, exp=3.0, e_x_gp_cur=16.0, e_x_team_games_cur=16.0, e_x_ppg_cur=13.6, e_x_ppg_l0=10.8, e_x_ppg_l1=8.9, e_x_draft_pick=43.0, e_x_best_rank_4y=36.0, e_x_l0_tgt_share=.24)
    a, b = (f(912.0, e_x_cur_tgt_share=s, **wr) for s in (.28, .20)); assert b < a < 912.0             # Wan'Dale Robinson, January 2026


def test_eleventh_round_extension_dates():
    """(2026-12-27) an extension signed during the season is not known before it is announced"""
    from lotg_support import faab_features as X
    late = X.extension_dates(); assert late and all(pd.Timestamp(t).year == y and pd.Timestamp(t).month >= 9 for (_, y), t in late.items())
    c = pd.DataFrame(dict(gsis_id=["00-0036555"] * 2, year_signed=[2021.0, 2024.0], years=[4.0, 4.0], apy_cap_pct=[.005, .032], draft_year=[2021.0, 2021.0]))
    rows = pd.DataFrame(dict(gsis=["00-0036555"] * 3, date=pd.to_datetime(["2024-10-20", "2024-11-06", "2024-11-07"])))
    assert X.contract_left(rows, c).tolist() == [0.0, 0.0, 3.0]                                          # Chuba Hubbard, November 7, 2024
    v = X.vet_deal_cap(rows, c); assert np.isnan(v[:2]).all() and v[2] == .032


def test_twelfth_round_plain_veterans():
    """(2026-12-27) WR_PLAIN, RB_PLAIN: proven mid-level veterans"""
    q = dict(sid="1", injury="", date=pd.Timestamp("2024-02-27"), e_x_gp_cur=0.0, e_x_team_games_cur=0.0, e_x_ppg_cur=0.0, e_x_moved_off=0.0, e_x_l0_games=16.0)
    f = lambda v, **k: float(F.review_notes(np.array([v]), pd.DataFrame([dict(q, **k)]))[0])
    wr = dict(pos="WR", age=27.3, exp=5.0, V_raw=150.0, e_x_ppg_l0=13.7, e_x_ppg_l1=13.0, e_x_draft_pick=260.0, e_x_best_rank_4y=28.0)
    assert 110 < f(390.0, **wr) < 190           # Jakobi Meyers, February 27, 2024: two 3rds at most, $110 to $190 (Oliver); UDFA_LATE goes a little under WR_PLAIN since 2026-12-31
    for k in (dict(e_x_draft_pick=12.0), dict(exp=3.0), dict(e_x_vet_deal_cap=.1), dict(e_x_ppg_l0=16.0), dict(e_x_best_rank_4y=8.0), dict(V_raw=400.0)):
        assert f(390.0, **{**wr, "e_x_draft_pick": 150.0, **k}) > 200, k
    rb = dict(pos="RB", age=25.1, exp=3.0, V_raw=144.0, e_x_ppg_l0=13.6, e_x_ppg_l1=8.7, e_x_draft_pick=70.0, e_x_best_rank_4y=27.0)
    assert F.RB_PLAIN < f(506.0, **rb) < 300 and f(506.0, **dict(rb, e_x_draft_pick=30.0)) == 506.0      # Darrell Henderson, September 8, 2022
    assert f(100.0, **rb) == 100.0                                                                       # never a raise


def test_thirteenth_round_lead_backs():
    """(2026-12-27) LEAD_BACK: a cheap back who leads his backfield"""
    q = dict(sid="1", pos="RB", injury="", age=27.0, e_x_gp_cur=10.0, e_x_team_games_cur=10.0, e_x_ppg_cur=11.6, e_x_dc_rank=1.0, e_x_cur_off_pct=.54, e_x_lead_out=0.0, e_x_best_rank_4y=32.0, e_x_last_snap_ratio=1.5)
    f = lambda v, **k: float(F.lead_back(np.array([v]), pd.DataFrame([dict(q, **k)]))[0])
    assert 50 < f(20.0) < f(50.0) < F.LEAD_BACK and f(200.0) == 200.0                                    # Jeff Wilson, November 19, 2022; not one flat price; never a cut
    for k in (dict(age=29.0), dict(pos="WR"), dict(injury="Out"), dict(e_x_dc_rank=2.0), dict(e_x_lead_out=1.0), dict(e_x_ppg_cur=8.0), dict(e_x_cur_off_pct=.4), dict(e_x_best_rank_4y=60.0), dict(e_x_last_snap_ratio=.8)):
        assert f(50.0, **k) == 50.0, k


def test_a_player_out_for_the_season_does_not_gain_value():
    """(Oliver 2026-12-27, Travis Etienne Jr. 2021) OUT_CEILING and OUT_KEEP: a lower first after the injury, never rising while he is hurt; handed over to his play the year after"""
    day = pd.date_range("2021-08-17", "2022-10-04", freq="7D"); n = len(day); T = pd.Timestamp; feb, ko = T("2022-02-01"), T("2022-09-08")
    v = np.where(day < T("2021-08-24"), 937.0, np.where(day == T("2021-08-31"), 918.0, np.where(day < T("2021-09-14"), 712.0, np.where(day < T("2021-09-28"), 654.0, np.where(day < feb, 753.0, np.where(day < ko, 400.0, 300.0))))))
    q = pd.DataFrame(dict(sid="1", date=day, injury=np.where((day >= T("2021-09-14")) & (day < feb), "IR", ""), exp=0.0, e_x_draft_pick=25.0, e_x_l0_games=0.0, e_x_unsigned=0.0, e_x_gp_cur=np.maximum((day - ko).days // 7 + 1, 0) * 1.0,
                          e_x_camp_ir=((day >= T("2021-08-24")) & (day < T("2021-09-14"))) * 1.0, e_x_year_out=np.where(day < T("2021-08-24"), 0, np.where(day < feb, 1.0, .5))))
    f = lambda **k: F.out_hold(v, q.assign(**k)); a = f(); hurt = q.e_x_year_out.values == 1; k = int(np.flatnonzero(day >= T("2022-05-10"))[0])
    assert a[0] == 937 and np.allclose(a[hurt], 937 * F.OUT_KEEP[0]) and np.isclose(a[k], 937 * F.OUT_KEEP[1]) and (np.diff(a) <= 1e-6).all()
    assert 300 < a[n - 3] < a[k] and a[n - 1] == 300                                                     # fades over his first four games
    b = f(e_x_draft_pick=200.0); assert (np.diff(b[hurt]) <= 1e-6).all() and np.isclose(b[hurt].min(), 654) and (b[~hurt] == v[~hurt]).all()      # everyone else: no rise, no floor
    assert (f(e_x_year_out=0.0) == v).all() and (F.out_hold(v / 20, q.assign(e_x_draft_pick=200.0)) == v / 20).all()        # a passing injury and a few dollars are left alone
    s = f(e_x_unsigned=(day >= T("2022-01-25")) * 1.0); assert (s[day >= feb] == v[day >= feb]).all()    # released: no floor


def test_nobody_out_for_the_season_rises_in_the_history():
    """every day of the committed history for the players in camp_season_enders.csv, from the first injured-reserve week to January 31"""
    H = pd.read_csv(F.DATA / "history.csv", dtype={"sid": str}); R = F.load_inputs()
    if "e_x_year_out" not in R: return                                                                   # until the first rebuild with it
    C = pd.read_csv(F.DATA / "camp_season_enders.csv", parse_dates=["start"]); sid = dict(zip(R.name, R.sid.astype(str)))
    for r in C.itertuples():
        end = {"Cam Akers": "2021-12-20"}.get(r.player_name, f"{r.start.year + 1}-01-31")               # he came back for the last game of 2021
        h = H[(H.sid == sid.get(r.player_name)) & (H.date >= f"{r.start.year}-09-21") & (H.date <= end)].sort_values("date").value.values
        if len(h) and h[0] >= F.OUT_V[1]: assert (h[1:] <= h[:-1] + 1).all(), r.player_name


def test_one_late_game_raises_a_price_only_so_far():
    """(Darnell Mooney, January 11, 2022) ONE_GAME"""
    d = pd.date_range("2022-01-09", periods=40, freq="D"); gp = np.where(np.arange(40) < 2, 16.0, 17.0); q = pd.DataFrame(dict(sid="1", date=d, injury="", e_x_gp_cur=gp, e_x_dc_rank=1.0, e_x_dc_team=5.0, e_x_unsigned=0.0, e_x_lead_out=0.0))
    v = np.where(gp == 16, 340.0, 700.0); f = lambda v=v, **k: F.one_game(np.asarray(v, float), q.assign(**k)); a = f()
    assert a[1] == 340 and np.isclose(a[2], 340 * (1 + F.ONE_GAME / 17)) and (np.diff(a) >= -1e-9).all() and a[-1] < 560      # up at once by its share; no game follows, so the rest comes in slowly (ONE_GAME_LAST)
    fall = f(date=pd.date_range("2021-11-07", periods=40, freq="D"), e_x_team_games_cur=10.0); assert np.isclose(fall[2], a[2]) and fall[-1] == 700      # in season the rest comes in over ONE_GAME_DAYS
    small = np.where(gp == 16, 340.0, 400.0); assert (f(small) == small).all()
    down = np.where(gp == 16, 340.0, 100.0); assert (f(down) == down).all()                              # never holds a fall
    for k in (dict(injury=np.where(gp == 16, "Out", "")), dict(e_x_dc_rank=np.where(gp == 16, 2.0, 1.0)), dict(e_x_lead_out=gp - 16), dict(e_x_gp_cur=gp - 14)): assert (f(**k) == v).all(), k
    assert (f(v / 10) == v / 10).all()                                                                   # a cheap player may double


def test_one_early_game_raises_a_known_player_only_so_far():
    """ONE_GAME_KNOWN (DJ Moore October 2021): not a cheap player, one in a new role, or one back to his own price of last month"""
    n = 20; gp = np.where(np.arange(n) < 6, 3.0, 4.0); q = dict(e_x_gp_cur=gp, e_x_team_games_cur=gp, e_x_l0_games=16.0, e_x_l0_off_pct=.8, e_x_cur_off_pct=.8); v = np.where(gp == 3, 1000.0, 4000.0)
    f = lambda V=v, **k: F.one_game(np.asarray(V, float), _rows(n, **dict(q, **k))); a = f()
    assert np.isclose(a[6], 1000 * (1 + F.ONE_GAME / F.ONE_GAME_KNOWN)) and (np.diff(a[6:]) > 0).all() and a[-1] > 3500
    assert np.allclose(f(v / 10), v / 10) and np.allclose(f(e_x_l0_off_pct=.4), v) and np.allclose(f(e_x_l0_games=np.nan), v)
    dip = np.r_[4000.0, 4000.0, np.full(4, 1000.0), np.full(14, 4000.0)]; assert np.allclose(f(dip), dip)


def test_one_game_by_a_journeyman_quarterback_raises_him_only_so_far():
    """ONE_GAME_QB (Taylor Heinicke, October 2021): from four years in the league, with no last season to speak of; not a young one, another position or a price under $20"""
    n = 20; gp = np.where(np.arange(n) < 6, 3.0, 4.0); q = dict(pos="QB", exp=6.0, e_x_gp_cur=gp, e_x_team_games_cur=gp, e_x_l0_games=np.nan, e_x_l0_off_pct=np.nan, e_x_cur_off_pct=.9); v = np.where(gp == 3, 40.0, 200.0)
    f = lambda V=v, **k: F.one_game(np.asarray(V, float), _rows(n, **dict(q, **k))); a = f()
    assert np.isclose(a[6], 40 * (1 + F.ONE_GAME / F.ONE_GAME_KNOWN)) and (np.diff(a[6:]) > 0).all() and a[-1] > 170
    assert np.allclose(f(exp=2.0), v) and np.allclose(f(pos="RB"), v) and np.allclose(f(v / 2.5), v / 2.5) and np.allclose(f(v[::-1]), v[::-1])


def test_one_bad_game_takes_only_so_much_off_a_healthy_player():
    """GAME_FALL (Tank Dell, October 2023): the rest waits for the next game; not after a tag, a benching or a first game, not a cheap player or an old passer"""
    n = 30; gp = np.where(np.arange(n) < 4, 3.0, 4.0); v = np.where(gp == 3, 900.0, 90.0); q = dict(e_x_gp_cur=gp, e_x_lg_pts=2.0, e_x_ppg_cur=9.0); f = lambda V=v, **k: F.one_fall(np.asarray(V, float), _rows(n, **{**q, **k})); a = f()
    assert (a[:4] == 900).all() and np.allclose(a[4:12], 900 * (1 - F.GAME_FALL)) and (np.diff(a[12:]) <= 1e-9).all() and np.isclose(a[-1], 90)      # nothing moves in a quiet week
    for k in (dict(injury=np.where(gp == 3, "", "Out")), dict(e_x_dc_rank=gp - 2), dict(e_x_gp_cur=gp - 3), dict(pos="QB", age=34.0), dict(pos="QB", e_x_dc_rank=2.0)): assert np.allclose(f(**k), v), k
    assert np.allclose(f(v / 7), v / 7) and np.allclose(f(v[::-1]), v[::-1])
    two = np.where(np.arange(n) < 11, gp, 5.0); b = f(e_x_gp_cur=two); assert np.isclose(b[11], 900 * (1 - F.GAME_FALL) ** 2)                      # another poor game: the next part
    c = f(e_x_gp_cur=two, e_x_lg_pts=np.where(two == 5, 20.0, 2.0)); assert np.allclose(c[4:18], 540)                                                # a good one: no fall
    gone = np.where(np.arange(n) < 8, 700.0, 3.0); gone[:4] = 900.0; assert np.allclose(f(gone)[8:], 3.0)                                            # released later


def test_a_poor_first_game_does_not_raise_a_price():
    """DEBUT (James Cook III, September 2022)"""
    n = 45; gp = np.where(np.arange(n) < 4, 0.0, 1.0); v = np.where(gp == 0, 320.0, 750.0); f = lambda V=v, **k: F.debut(np.asarray(V, float), _rows(n, **{**dict(e_x_gp_cur=gp, e_x_ppg_cur=1.0), **k})); a = f()
    assert np.allclose(a[:int(F.DEBUT_WAIT)], 320) and (np.diff(a) >= -1e-9).all() and np.isclose(a[-1], 750)
    assert np.allclose(f(e_x_ppg_cur=12.0), v) and np.allclose(f(v[::-1]), v[::-1]) and np.allclose(f(v / 20), v / 20)
    g2 = np.where(np.arange(n) < 11, gp, 2.0); b = f(e_x_gp_cur=g2, e_x_ppg_cur=np.where(g2 == 2, 9.0, 1.0)); assert np.allclose(b[11:], 750)        # a better second game


def test_a_backup_who_won_weeks_as_a_starter_keeps_a_price():
    """HANDCUFF (Alexander Mattison, November 2021)"""
    f = lambda v=16.0, **k: F.handcuff(np.array([v]), _rows(1, **{**dict(e_x_dc_rank=2.0, e_x_cur_big=2.0, age=23.0), **k}))[0]
    assert 70 < f() < F.HANDCUFF and f(200.0) == 200
    for k in (dict(e_x_cur_big=1.0), dict(e_x_dc_rank=3.0), dict(age=29.0), dict(injury="IR"), dict(pos="WR"), dict(e_x_team_games_cur=0.0)): assert f(**k) == 16, k
    late = [f(date=[pd.Timestamp(d)]) for d in ("2025-12-20", "2026-01-05", "2026-01-15", "2026-01-21")]      # fades out before the season's games become last season's
    assert late[0] == f() and (np.diff(late) < 0).all() and late[-1] < 20


def test_a_held_rise_is_not_let_in_by_a_bad_game_or_a_tag():
    """(James Conner 2021, Travis Kelce 2024) the seventeenth round's repairs to ONE_GAME"""
    d = pd.date_range("2024-11-10", periods=14, freq="D"); gp = np.repeat([9.0, 10.0, 11.0], [2, 7, 5]); q = pd.DataFrame(dict(sid="1", date=d, injury="", e_x_gp_cur=gp, e_x_dc_rank=1.0))
    v = np.repeat([400.0, 1800.0, 1300.0], [2, 7, 5]); a = F.one_game(v, q); assert a[2] < 700 and a[9] <= a[8] + 1e-9 and (a[9:] <= 1300).all()      # a dud lowers the raw price: no rise that morning
    tag = np.where(np.arange(14) == 5, "Questionable", ""); b = F.one_game(v, q.assign(injury=tag)); assert np.allclose(a[:9], b[:9])
    low = np.repeat([400.0, 1800.0, 300.0], [2, 3, 9]); g = np.repeat([9.0, 10.0], [2, 12]); c = F.one_game(low, q.assign(e_x_gp_cur=g)); assert np.allclose(c[5:], 300)              # never under both


def test_seventeenth_round_share_back_and_stopgap_passer():
    """SHARE_BACK (Jaylen Warren, November 2024) and QB_STOPGAP (Cam Newton, January 2021)"""
    b = dict(sid="1", pos="RB", injury="", age=26.06, e_x_gp_cur=8.0, e_x_team_games_cur=10.0, e_x_dc_rank=2.0, e_x_cur_off_pct=.3975, e_x_cur_xfp_pg=8.08, e_x_best_rank_4y=22.0, e_x_gp_since_inj=5.0, e_x_ppg_since_inj=8.18, e_x_ppg_cur=6.76)
    f = lambda v, **k: float(F.share_back(np.array([v]), pd.DataFrame([dict(b, **k)]))[0])
    assert 75 < f(56.0) < F.SHARE_BACK and f(200.0) == 200.0
    for k in (dict(pos="WR"), dict(injury="Out"), dict(age=28.0), dict(e_x_cur_off_pct=.3), dict(e_x_best_rank_4y=50.0), dict(e_x_ppg_since_inj=7.0), dict(e_x_dc_rank=3.0)): assert f(56.0, **k) == 56.0, k
    n = dict(sid="1", pos="QB", date=pd.Timestamp("2021-01-05"), age=31.6, e_x_vet_deal_cap=.009, e_x_contract_left=0.0, e_x_team_games_cur=16.0, e_x_gp_cur=15.0, e_x_cur_fpoe_pg=-2.5)
    g = lambda v, **k: float(F.qb_stopgap(np.array([v]), pd.DataFrame([dict(n, **k)]))[0])
    assert np.isclose(g(772.0), F.QB_STOPGAP[1]) and g(71.0) == 71.0
    for k in (dict(age=27.0), dict(e_x_vet_deal_cap=.017), dict(e_x_contract_left=1.0), dict(e_x_cur_fpoe_pg=.5), dict(e_x_vet_deal_cap=np.nan), dict(date=pd.Timestamp("2021-07-05"))): assert g(772.0, **k) == 772.0, k


def test_no_calendar_step_moves_a_price_overnight():
    """(Oliver 2026-12-27, "these no news jumps") the late-January switch and the three days before kickoff are spread over days"""
    ro = [r for r in F.rollovers().values() if r.year == 2024][0]; days = pd.date_range(ro - pd.Timedelta(days=2), periods=F.ROLL_END_DAYS + 6)
    R = pd.DataFrame(dict(sid="1", date=days, e_x_moved_off=0.0)); v = np.where(days < ro, 1500.0, 350.0); w = F.roll_ramp(v, R, F.ROLL_END_DAYS)
    assert w[0] == 1500 and np.isclose(w[-1], 350) and np.abs(np.diff(np.log(w))).max() < .03
    assert np.isclose(F.roll_ramp(v, R.assign(e_x_moved_off=1.0), F.ROLL_END_DAYS)[5], 350)          # a new team is news
    ko = pd.Timestamp(F._kickoffs()[2024]); q = F.load_inputs(); q = q[(q.pos == "TE") & (q.exp >= 2)].head(1); d = pd.date_range(ko - pd.Timedelta(days=20), ko - pd.Timedelta(days=3))
    q = pd.concat([q] * len(d), ignore_index=True).assign(date=d, e_x_offseason=[1.0] * (len(d) - 1) + [0.0], e_x_gp_cur=0.0, e_x_team_games_cur=np.nan)
    off = np.asarray(F.ready_terms(np.full(len(q), 300.0), q)["off"], float); assert off[0] == 1 and off[-1] == 0 and np.abs(np.diff(off)).max() <= 1 / F.OFF_LEAD + 1e-9


def test_injured_reserve_is_not_good_news():
    """IR_ENTRY (Kyler Murray, November 2025) and season_off, the offseason rules without an overnight start"""
    d = pd.date_range("2025-10-01", periods=60); v = np.r_[np.full(10, 1500.0), np.full(28, 900.0), np.full(22, 1430.0)]; tag = [""] * 10 + ["Out"] * 28 + ["IR"] * 22
    R = pd.DataFrame(dict(sid="1", date=d, injury=tag, e_x_team_games_cur=6.0)); w = F.ir_entry(v, R)
    assert np.isclose(w[38], 900) and (np.diff(w[38:]) > 0).all() and w[-1] < 1100 and (w[:38] == v[:38]).all()
    new = F.ir_entry(np.r_[np.full(10, 1500.0), np.full(3, 700.0), np.full(5, 1430.0)], R.head(18).assign(injury=[""] * 10 + ["Out"] * 3 + ["IR"] * 5)); assert np.isclose(new[13], 1350)
    assert (F.ir_entry(v, R.assign(e_x_team_games_cur=0.0)) == v).all() and (F.ir_entry(v / 30, R) == v / 30).all()
    s = pd.date_range("2024-05-01", "2024-09-02"); f = F.season_off(pd.DataFrame(dict(date=s, e_x_offseason=(s >= "2024-06-01") * 1.0, e_x_gp_cur=0.0)))
    assert f[0] == 0 and f[70] == 1 and np.abs(np.diff(f)).max() < .2 and f[-1] == 0


def test_a_price_with_no_news_stays_put():
    """CALM_TOTAL (Joshua Palmer, December 2022): no game, tag, chart or team news = the same price within 3% however many days pass; news opens it up; summer is left alone"""
    n = 16; v = np.r_[np.full(6, 300.0), 300 * 1.05 ** np.arange(1, 11)]; g = lambda V=v, **k: F.calm(np.asarray(V, float), _rows(n, **k)); c = F.CALM_TOTAL
    w = g(); assert np.allclose(w[:6], 300) and np.allclose(w[6:], 300 * np.exp(c))               # ten days of +5% come to 3% in all
    assert np.allclose(g(90000 / v)[6:], 300 / np.exp(c))
    new = [3.0] * 8 + [4.0] * 8
    w = g(e_x_gp_cur=new); assert np.allclose(w[8:12], v[8:12]) and (np.abs(np.log(w[12:] / w[11])) <= c + 1e-9).all()      # he played: four days to work through, then held again
    for k in (dict(injury=[""] * 6 + ["Out"] * 10), dict(e_x_dc_rank=[2.0] * 6 + [1.0] * 10)): assert np.allclose(g(**k)[:8], v[:8])
    w = g(e_x_team_games_cur=np.nan); assert np.allclose(w[6:], 300 * np.exp(c))                    # a man who is away from his team all season is held too
    assert not np.allclose(g(e_x_dc_rank=[np.nan] * 6 + [1.0] * 10), v)                           # a chart that only appears is no news
    assert np.allclose(g(v / 40), v / 40)                                                         # cheap
    k = _rows(12, date=pd.date_range("2024-08-30", periods=12), e_x_team_games_cur=[np.nan] * 11 + [1.0], e_x_gp_cur=[0.0] * 11 + [1.0])
    w = F.calm(np.r_[np.full(6, 200.0), np.full(6, 330.0)], k); assert np.allclose(w[6:11], 200 * np.exp(F.CALM_KICK)) and np.isclose(w[-1], 330)      # kickoff was September 5


def test_a_back_let_go_has_to_show_it_again():
    """RB_LET_GO_PRE (Todd Gurley, September 2020; Joe Mixon, September 2024)"""
    b = dict(sid="1", pos="RB", date=pd.Timestamp("2020-09-15"), injury="", age=26.1, exp=5.0, e_x_moved_off=1.0, e_x_new_team=1.0, e_x_vet_deal_cap=.028, e_x_ppg_l0=14.6, e_x_l0_games=15.0, e_x_dc_rank=1.0, e_x_cur_off_pct=.6)
    f = lambda gp, ppg, **k: float(F.review_notes(np.array([2000.0]), pd.DataFrame([dict(b, e_x_gp_cur=gp, e_x_team_games_cur=gp, e_x_ppg_cur=ppg, **k)]))[0])
    assert f(0.0, np.nan) < 700 and f(0.0, np.nan) < f(2.0, 14.0) < f(5.0, 14.0) < 1250
    assert f(1.0, 30.0) < f(3.0, 30.0) and np.isclose(f(3.0, 30.0), 2000) and np.isclose(f(0.0, np.nan, e_x_vet_deal_cap=.05), 2000)


def test_the_first_priced_day_is_no_news():
    """CALM_START (Gus Edwards, September 10, 2020, $41 to $60 overnight): prices stay within 3% of September 9 until the first game, cheap ones too; another year keeps the kickoff limit"""
    f = lambda d, v: F.calm(np.asarray(v, float), _rows(6, date=pd.date_range(d, periods=6), e_x_team_games_cur=[np.nan] * 5 + [1.0], e_x_gp_cur=[0.0] * 5 + [1.0]))
    for x in (10.0, 400.0):
        w = f("2020-09-09", [x] + [1.5 * x] * 5); assert np.allclose(w[1:5], x * np.exp(F.CALM_TOTAL)) and np.isclose(w[0], x) and np.isclose(w[5], 1.5 * x)
    assert np.isclose(f("2021-09-09", [400.0] + [600.0] * 5)[1], 600)


def test_a_late_pick_who_has_only_been_a_spare_loses_the_young_lift():
    """THIRD_LATE (Gus Edwards, September 2020)"""
    q = dict(pos="RB", exp=2.0, e_x_draft_pick=np.nan, e_x_l0_off_pct=.36, e_x_ppg_l0=5.8, e_x_best_rank_4y=52.0, e_x_cur_off_pct=.28, e_x_ppg_cur=4.5, e_x_dc_rank=2.0)
    f = lambda **k: F.third_late(pd.DataFrame([dict(q, **k)]))[0]
    assert np.isclose(f(), 1) and 0 < f(e_x_draft_pick=145.0) < 1
    for k in (dict(pos="WR"), dict(exp=1.0), dict(e_x_draft_pick=60.0), dict(e_x_l0_off_pct=.1), dict(e_x_l0_off_pct=.55), dict(e_x_ppg_l0=11.0), dict(e_x_ppg_l0=np.nan), dict(e_x_best_rank_4y=30.0),
              dict(e_x_cur_off_pct=.6), dict(e_x_ppg_cur=12.0), dict(e_x_dc_rank=1.0)): assert f(**k) == 0, k


def test_startup_draft_prices_pull_no_value():
    """STARTUP_DAY (Kenyan Drake's base $279 to $1,240 overnight, September 10, 2020); a later draft still pulls"""
    try: from lotg_support import faab_base as B
    except ImportError: return      # scipy / sklearn missing outside the FAAB jobs (build.yml, the health email); the FAAB smoke test runs it
    t = pd.DataFrame(dict(sid=["1", "1", "2", "2"], date=pd.to_datetime(["2020-09-09", "2020-09-10", "2021-08-25", "2021-08-26"]), L=5.0))
    o = B.smooth_route(t, pd.DataFrame(dict(sid=["1", "2"], date=pd.to_datetime(["2020-09-09", "2021-08-25"]), y=7.0)))
    assert np.isclose(o.Lf[1], 5) and o.Lf[3] > 6.5 and np.isclose(o.a_y[1], 7)


def test_the_hold_lets_go_slowly_after_the_season():
    """CALM_OUT (Darnell Mooney, January 2022): the night the season's numbers roll over a held price does not catch up at once"""
    n = 40; v = np.r_[np.full(8, 500.0), np.full(32, 650.0)]; tg = [17.0] * 14 + [np.nan] * 26
    f = lambda V=v, **k: F.calm(np.asarray(V, float), _rows(n, date=pd.date_range("2022-01-13", periods=n), e_x_team_games_cur=tg, e_x_gp_cur=[17.0] * 14 + [0.0] * 26, **k))
    w = f(); assert np.allclose(w[8:14], 500 * np.exp(F.CALM_TOTAL)) and np.abs(np.diff(np.log(w[8:]))).max() <= F.CALM_OUT + 1e-9 and np.isclose(w[-1], 650)
    assert np.isclose(f(exp=0.0)[14], 650) and np.isclose(f(v / 80)[14], 650 / 80)                  # not a rookie, not a cheap player


def test_one_weak_month_is_cut_once_for_a_receiver_who_plays_every_down():
    """ONE_CUT, GAME_FALL_WR (Oliver 2026-12-30 on Chase Claypool, October 4, 2022, $11: "Look into that $11"): only the deepest of several cuts for the same weak weeks stays"""
    b = dict(pos="WR", age=24.0, e_x_cur_off_pct=.88, e_x_gp_cur=4.0, e_x_team_games_cur=4.0); cuts = [np.log([.65]), np.log([.7]), np.log([.45]), np.log([1.1])]; v = np.array([80 * .65 * .7 * .45])
    f = lambda start=80.0, **k: F.one_cut(v, _rows(1, **{**b, **k}), cuts, np.array([start]))[0]
    assert np.isclose(f(), 80 * .45)                                                             # the raise is not touched
    for k in (dict(pos="RB"), dict(age=32.0), dict(e_x_cur_off_pct=.5), dict(injury="Out"), dict(e_x_gp_cur=1.0), dict(e_x_team_games_cur=0.0), dict(start=30.0)): assert np.isclose(f(**k), v[0]), k
    n = 12; gp = np.where(np.arange(n) < 4, 3.0, 4.0); p = np.where(gp == 3, 100.0, 40.0)
    g = lambda **k: F.one_fall(p, _rows(n, **{**b, "e_x_gp_cur": gp, "e_x_lg_pts": 0.0, "e_x_ppg_cur": 6.0, **k}))[4]
    assert np.isclose(g(), 60) and np.isclose(g(e_x_cur_off_pct=.3), 40)                         # one empty game takes 40% at most
    gp2 = np.r_[[3.0] * 4, [4.0] * 7, [5.0]]; p2 = np.r_[[100.0] * 4, [40.0] * 7, [15.0]]; two = F.one_fall(p2, _rows(n, **{**b, "e_x_gp_cur": gp2, "e_x_lg_pts": 0.0, "e_x_ppg_cur": 6.0}))
    assert np.isclose(two[10], 60) and two[11] < 20                                              # a second one in a row is no longer one game (Alec Pierce, October 22, 2024)


def test_a_good_game_for_this_season_holds_a_receiver_who_plays_every_down():
    """GAME_GUARD_WR (Chase Claypool, October 11, 2022): 10 points beat this season's 5.9 a game, though not last season's 11.1, so he does not fall from $74 to $48"""
    n = 12; k = np.arange(n) < 4; b = dict(pos="WR", age=24.0, e_x_cur_off_pct=.88, e_x_gp_cur=np.where(k, 4.0, 5.0), e_x_team_games_cur=np.where(k, 4.0, 5.0), e_x_ppg_cur=np.where(k, 5.9, 6.72), e_x_ppg_l0=11.1, e_x_l0_games=15.0)
    v = np.where(k, 74.0, 48.0); f = lambda **q: F.game_guard(v, _rows(n, **{**b, **q}))[4]
    assert f() > 70 and f(e_x_cur_off_pct=.5) < 55 and f(pos="TE") < 55 and f(e_x_ppg_cur=np.where(k, 5.9, 5.5)) < 55


def test_an_old_third_stringer_gets_no_veteran_minimum():
    """FRINGE_OLD, FRINGE_DEEP (Ameer Abdullah, December 2026, $5): the floor for past production goes with age for a man well down the chart"""
    b = dict(exp=8.0, e_x_ppg_cur=2.0, e_x_ppg_l0=8.0, e_x_ppg_l1=8.0, e_x_gp_cur=0.0, e_x_team_games_cur=np.nan, e_x_draft_pick=150.0)
    f = lambda **k: F.fringe_floor(np.array([0.2]), _rows(1, **{**b, **k}))[0]
    top = f(age=33.0, e_x_dc_rank=1.0); assert top > 4
    assert np.isclose(f(age=33.0, e_x_dc_rank=4.0), 0.2) and np.isclose(f(age=25.0, e_x_dc_rank=4.0), top) and np.isclose(f(age=33.0, e_x_dc_rank=4.0, pos="QB"), top) and np.isclose(f(age=33.0, e_x_dc_rank=np.nan), top)
    assert 1 < f(age=28.0, e_x_dc_rank=4.0) < top and 1 < f(age=33.0, e_x_dc_rank=3.0) < top


def test_a_back_without_a_team_gets_no_preseason_minimum():
    """BACK_SIGNED (James Robinson, September 4, 2023, $5 to a flat $40 a week after the Giants waived him); a ban is not being unsigned"""
    b = dict(date=[pd.Timestamp("2023-09-04")], age=25.0, exp=3.0, e_x_team_games_cur=np.nan, e_x_moved_off=1.0, e_x_vacated=0.0, e_x_recent_max3=10.0, e_x_l0_off_pct=.4, e_x_best_rank_4y=7.0, e_x_ppg_l0=6.0, e_x_ppg_l1=14.0)
    f = lambda **k: F.preseason_backs(np.array([6.0]), _rows(1, **{**b, **k}))[0]
    assert f(e_x_unsigned=0.0) > 60 and np.isclose(f(e_x_unsigned=1.0), 6) and f(e_x_unsigned=1.0, e_x_suspended=1.0) > 60


def test_february_tags_and_contract_ticks_are_not_news():
    """the injury tags end for everyone in mid February and a contract loses its year in March: neither lets a price move, and a cheap player is held too (Matthew Stafford, Mitchell Trubisky)"""
    n = 40; day = np.arange(n)
    def f(at, start="2023-02-01", v=(27.0, 60.0), **k):
        V = np.where(day < at, v[0], v[1]).astype(float)
        return F.calm(V, _rows(n, date=pd.date_range(start, periods=n), e_x_team_games_cur=np.nan, e_x_gp_cur=0.0, exp=8.0, **k))
    held = f(20)[20]; assert held < 40                                                           # nothing happened: no jump, though he costs $27
    tag = np.where(day < 20, "IR", ""); assert np.isclose(f(20, injury=tag)[20], held)            # his tag ends in February
    assert np.isclose(f(20, start="2023-10-01", injury=tag)[20], 60)                              # cleared in October is news
    years = np.where(day < 20, 3.0, 2.0); assert np.isclose(f(20, start="2023-02-15", e_x_contract_left=years)[20], f(20, start="2023-02-15")[20])
    gone = np.where(day < 20, 1.0, -1.0); assert np.isclose(f(20, start="2023-02-15", e_x_contract_left=gone)[20], 60)      # losing the contract is news


def test_a_man_without_a_team_keeps_no_held_price():
    """CALM_JOBLESS (Joe Mixon, April 2026; Dalvin Cook, July 2023): once he is out of a job the late-winter limit no longer holds his falls up"""
    n = 40; d = pd.date_range("2026-03-01", periods=n); v = np.r_[np.full(10, 500.0), np.full(30, 200.0)]; days = np.r_[np.full(10, np.nan), np.arange(30.0)]
    f = lambda free, V=v: F.calm(V, _rows(n, date=d, e_x_team_games_cur=np.nan, e_x_gp_cur=0.0, exp=8.0, e_x_free_agent=free * (np.arange(n) >= 10), e_x_free_days=days))
    held, out = f(0.0), f(1.0)
    assert held[20] > 300 and np.allclose(out[24:], 200) and (out <= held + 1e-9).all()
    up = np.r_[np.full(10, 200.0), np.full(30, 500.0)]; assert (f(1.0, up) <= f(0.0, up) + 1e-9).all() and f(1.0, up)[-1] < 230 < f(0.0, up)[-1]      # and his price does not climb while nobody signs him (CALM_JOBLESS_UP; Carson Wentz, spring 2023)


def test_dated_calls_hold_on_the_published_daily_prices():
    """the calls are scored on the inputs, which hold a player about once a month, so a rule that works from day to day can break one unseen (Joe Mixon, April 2026): read each on the published history too"""
    I = F.load_inputs().drop_duplicates("sid"); H = pd.read_csv(F.DATA / "history.csv", dtype={"sid": str}); H["name"] = H.sid.map(dict(zip(I.sid.astype(str), I.name)))
    H = H.dropna(subset=["name", "value"]); bad = [n for n, x in LC.row_calls(H, H.value.values) if x > 0]
    assert not bad, bad


def test_a_new_star_beside_him_counts_until_the_games_show_it():
    """CROWD_GAMES (Hunter Renfrow, September 2022, beside Davante Adams)"""
    f = lambda d, **k: float(F.crowd_season(pd.DataFrame([dict(dict(sid="1", pos="WR", date=pd.Timestamp(d), e_x_offseason=0.0, e_x_gp_cur=0.0, e_x_team_games_cur=np.nan, e_x_ppg_cur=np.nan, e_x_ppg_l0=15.0), **k)]))[0])
    assert f("2022-09-07") == f("2022-09-11") == 1                                                    # nothing new is known by kickoff
    assert np.isclose(f("2022-09-21", e_x_gp_cur=2.0, e_x_team_games_cur=2.0, e_x_ppg_cur=8.0), .5)       # half way through the four games
    assert f("2022-09-21", e_x_gp_cur=2.0, e_x_team_games_cur=2.0, e_x_ppg_cur=16.0) == 0                 # he scores as before: no cut
    assert f("2022-10-12", e_x_gp_cur=4.0, e_x_team_games_cur=4.0, e_x_ppg_cur=8.0) == 0 and f("2022-03-20") == 0


def test_one_missed_game_takes_only_so_much_off():
    """OUT_FALL, OUT_RISE and OUT_BACK (Leonard Fournette, October 2020; James Cook III, October 2024)"""
    inj = [""] * 5 + ["Out"] * 7 + [""] * 8; tg = [4.0] * 5 + [5.0] * 7 + [6.0] * 8; gp = [4.0] * 12 + [5.0] * 8
    f = lambda v, i=inj, **k: F.out_entry(np.asarray(v, float), _rows(20, date=pd.date_range("2024-10-02", periods=20), injury=i, e_x_team_games_cur=tg, e_x_gp_cur=gp, **k))
    w = f([900.0] * 5 + [400.0] * 15); assert np.allclose(w[:5], 900) and np.allclose(w[5:12], 900 * (1 - F.OUT_FALL)) and 400 < w[-1] < w[11]      # the first week, then easing once he is back
    assert np.allclose(f([900.0] * 5 + [700.0] * 15)[5:], 700) and np.allclose(f([100.0] * 5 + [40.0] * 15)[5:], 40)                          # a smaller cut and a cheap player: as they were
    up = [600.0] * 5 + [760.0] * 15; assert np.allclose(f(up)[5:12], 600) and np.isclose(f(up)[-1], 760) and np.allclose(f(up, pos="QB"), up)
    assert np.allclose(f([900.0] * 5 + [400.0] * 15, ["IR" if z == "Out" else z for z in inj])[5:12], 400)                                     # injured reserve is not one missed game


def test_an_extension_runs_on_from_the_old_deal():
    """e_x_deal_left (Cooper Kupp 2024: extended in 2022 with two seasons to go, signed through 2026) and what is left of the final-year cut (CONTRACT_SOFT)"""
    from lotg_support import faab_features as X
    d = lambda y, n, team="Rams", pct=.1, rnd=3.0: dict(gsis_id="00-1", year_signed=float(y), years=float(n), team=team, apy_cap_pct=pct, draft_round=rnd, draft_year=2017.0)
    f = lambda deals, day, e=True: float(X.contract_left(pd.DataFrame(dict(gsis=["00-1"], date=[day])), pd.DataFrame(deals), extend=e)[0])
    k = [d(2017, 4, pct=.006), d(2020, 3), d(2022, 3)]
    assert f(k, "2024-04-01") == 2 and f(k, "2024-04-01", e=False) == 0 and f(k, "2024-02-01") == 3
    assert f(k + [d(2025, 3, "Seahawks")], "2026-04-01") == 1                                   # a new team after a release: a new deal
    assert f([d(2017, 4, rnd=1.0), d(2019, 4, rnd=1.0)], "2020-04-01") == 5                              # the fifth-year option comes first
    R = _rows(2, e_x_contract_left=[0.0, 0.0], e_x_deal_left=[2.0, np.nan]); assert np.allclose(F.deal_left(R), [2, 0]) and 0 < F.CONTRACT_SOFT < 1


def test_a_second_back_does_not_live_on_his_big_weeks():
    """SPIKE_SECOND (Kenny Gainwell, December 2025)"""
    b = dict(sid="1", pos="RB", date=pd.Timestamp("2025-12-23"), exp=4.0, e_x_gp_cur=15.0, e_x_ppg_l0=3.7, e_x_ppg_l1=5.0, e_x_cur_off_pct=.47, e_x_l0_off_pct=.3, e_x_dc_rank=2.0)
    f = lambda **k: float(F.second_back(pd.DataFrame([dict(b, **k)]))[0])
    assert f() == 1 and f(e_x_dc_rank=1.0) == 0 and f(exp=2.0) == 0 and f(e_x_ppg_l0=10.0) == 0 and f(e_x_cur_off_pct=.7) == 0 and f(pos="WR") == 0
    assert f(e_x_gp_cur=0.0, exp=5.0, e_x_ppg_l0=13.0, e_x_ppg_l1=3.7, e_x_l0_off_pct=.5, e_x_dc_rank=np.nan) == 1      # and the winter after


def test_a_shared_backfield_forgets_two_big_games_by_summer():
    """SPIKE_SHARE (Ronald Jones 2021) and RB_SPIKY (Nyheim Miller-Hines 2021)"""
    b = dict(sid="1", pos="RB", date=pd.Timestamp("2021-08-15"), exp=3.0, e_x_l0_games=14.0, e_x_l0_off_pct=.48, e_x_gp_cur=0.0)
    f = lambda raw=189.0, **k: float(np.asarray(F.shared_summer(pd.DataFrame([dict(b, **k)]), np.array([raw])))[0])
    assert np.isclose(f(), 1) and 0 < f(date=pd.Timestamp("2021-04-01")) < 1
    for k in (dict(pos="WR"), dict(exp=1.0), dict(e_x_l0_off_pct=.6), dict(e_x_moved_off=1.0), dict(e_x_l1_games=4.0), dict(raw=700.0), dict(raw=60.0), dict(e_x_gp_cur=1.0, e_x_ppg_cur=16.0)): assert f(**k) == 0, k
    R = F.load_inputs(); s = R[(R.name == "Nyheim Miller-Hines") & (R.date.astype(str).str[:7] == "2021-08")].head(1).reset_index(drop=True)
    assert len(s) and F.review_notes(np.array([250.0]), s)[0] < 150 and F.review_notes(np.array([250.0]), s.assign(e_x_l0_off_pct=.6))[0] == 250


def test_the_young_breakout_lift_fades_with_games():
    """(Khalil Herbert, November 2022) recent_max_ago and boom_age"""
    from lotg_support import faab_features as X
    k = pd.to_datetime(["2022-09-19", "2022-09-26", "2022-10-03", "2022-10-10", "2022-10-17"])
    gl = pd.DataFrame(dict(gsis="a", season=2022, week=[2, 3, 4, 5, 6], known=k, ppr=[5.0, 30.9, 8.0, 2.0, 11.0], off_pct=[.6, .7, .8, .3, .4]))
    rows = pd.DataFrame(dict(gsis=["a"] * 4 + ["b"], date=pd.to_datetime(["2022-09-18", "2022-09-26", "2022-10-03", "2022-10-20", "2022-10-20"])))
    ago = X.recent_max_ago(rows, gl); assert np.isnan(ago[[0, 4]]).all() and ago[1:4].tolist() == [0, 1, 3]
    w = F.boom_age(pd.DataFrame(dict(e_x_recent_max_ago=[np.nan, 0.0, 2.0, 3.5, 5.0, 9.0]))); assert np.allclose(w, [1, 1, 1, .5, 0, 0]) and F.boom_age(pd.DataFrame(dict(a=[1]))) == 1.0


def test_khalil_herbert_falls_after_his_bad_game():
    """(Oliver's call, 2026-12-27) his price goes down after he scored 2.3 on November 6, 2022"""
    H = pd.read_csv(F.DATA / "history.csv", dtype={"sid": str}); R = F.load_inputs(); s = R[R.name == "Khalil Herbert"].sid.astype(str).iloc[0]; v = H[H.sid == s].set_index("date").value
    assert v["2022-11-08"] < v["2022-11-06"]


def test_a_proven_tight_end_is_not_rejudged_on_one_game():
    """(George Kittle, November 2022) TE_LINE_LAST and TE_LINE_HALF: smaller cuts and smaller swings, only with two strong seasons behind him"""
    R = F.load_inputs(); p = F.load_params(); m = (R.pos == "TE") & (R.exp >= 4) & (R.e_x_gp_cur >= 5) & R.e_x_cur_xfp_pg.between(7.5, 10.5) & (R.e_x_l0_xfp_pg >= 10)
    assert m.any(); Q = R[m].head(30).reset_index(drop=True); f = lambda **k: np.asarray([x for x in F.apply_rules(Q.assign(e_x_l0_games=16.0, **k), p, explain=True) if isinstance(x, dict)][0]["te_line"], float)
    good = dict(e_x_best_rank_4y=2.0, e_x_ppg_l0=14.5, e_x_ppg_l1=14.5, e_x_te_top3=0.0); a = f(**good)
    for k in (dict(e_x_best_rank_4y=14.0), dict(e_x_ppg_l1=11.0)):
        b = f(**dict(good, **k)); assert (a >= b - 1e-9).all() and (a > b + .1).any(), k


def test_reserve_codes_fills_a_missing_code_from_the_same_stay():
    try:
        from lotg_support.faab_formula import reserve_codes
    except ImportError:  # sklearn missing outside the FAAB jobs (build.yml); the FAAB smoke test runs it
        return
    r = pd.DataFrame([("a", 2, "A01"), ("a", 3, None), ("a", 4, None), ("a", 6, "R01"), ("b", 2, None), ("b", 7, "R01"), ("c", 5, "R59"),
                      ("d", 5, "R01"), ("d", 6, "R59"), ("d", 8, "R01")],
                     columns=["gsis_id", "week", "status_description_abbr"])
    assert reserve_codes(r).tolist()[:4] == ["R01"] * 4 and reserve_codes(r).tolist()[5:] == ["R01", "R59"] + ["R01"] * 3   # a COVID week inside a stay on injured reserve
    assert reserve_codes(r).iloc[4] not in ("R01", "R59")         # another stay's code says nothing about this one


def test_new_team_days_counts_from_the_week_he_joins_another_team():
    import tempfile
    from lotg_support import faab_features as X
    with tempfile.TemporaryDirectory() as t:
        pd.DataFrame([("a", 2023, 1, "DEN"), ("a", 2023, 9, "JAX"), ("b", 2023, 1, "DEN"), ("b", 2023, 9, "DEN")],
                     columns=["gsis_id", "season", "week", "team"]).assign(status="ACT").to_parquet(Path(t) / "roster_weekly_2023.parquet")
        f = lambda g, *d: list(X.new_team_days(pd.DataFrame(dict(gsis=g, date=list(d))), cache=t))
        before, first, later, feb = f("a", "2023-10-25", "2023-11-02", "2023-11-12", "2024-02-10")
        assert np.isnan([before, feb]).all() and first >= 0 and later - first == 10 and np.isnan(f("b", "2023-11-10")).all()


def test_open_job_raises_a_back_who_takes_an_open_job_early():
    def job(**kw):
        d = dict(pos="RB", e_x_lg_xfp=22.0, e_x_lg_exp=6.0, e_x_lg_xavg=np.nan, e_x_lg_pts=26.0, e_x_lead_ppg=1.3, e_x_team_games_cur=1.0, e_x_lg_days=2.0)
        return float(F.open_job(pd.DataFrame([{**d, **kw}]))[0])
    assert job() == 1.0 == job(e_x_lg_exp=np.nan, e_x_lg_xavg=6.0) and job(pos="WR") == 0.0
    assert 0 < job(e_x_lead_ppg=9.0) < 1 and job(e_x_lead_ppg=15.0) == 0.0              # an established starter in the way
    assert 0 < job(e_x_team_games_cur=4.0) < 1 and job(e_x_team_games_cur=10.0) == 0.0  # the first weeks only
    assert 0 < job(e_x_lg_exp=12.0) < 1 and job(e_x_lg_exp=20.0) == 0.0 == job(e_x_lg_pts=8.0) == job(e_x_lg_days=30.0)
    up = F.open_job_raise(np.array([80.0, 250.0, 500.0]), 1.0) / np.array([80.0, 250.0, 500.0])
    assert abs(up[0] - 1 - F.OPEN_RAISE) < 1e-9 and 1 < up[1] < up[0] and up[2] == 1.0
    n = 12; R = pd.DataFrame(dict(sid="1", date=pd.date_range("2025-09-10", periods=n), e_x_team_games_cur=1.0)); V = np.where(np.arange(n) < 6, 5.0, 40.0)
    held, free = F.jump_ramp(V, R), F.jump_ramp(V, R, np.ones(n))
    assert held[6] < 35 and np.allclose(free, V)                       # his rise is not spread over the week


def test_tiny_smooth_spreads_changes_under_a_few_dollars():
    n = 30; R = pd.DataFrame(dict(sid=["1"] * n + ["2"] * n, date=list(pd.date_range("2025-10-01", periods=n)) * 2))
    V = np.r_[np.where(np.arange(n) < 10, 1.0, 2.0), np.where(np.arange(n) < 10, 50.0, 100.0)]
    days, F.TINY_SMOOTH_DAYS = F.TINY_SMOOTH_DAYS, 14.0
    try: out = F.tiny_smooth(V, R)
    finally: F.TINY_SMOOTH_DAYS = days
    assert np.allclose(out[:10], 1.0) and 1.0 < out[10] < 1.2 and (np.diff(out[10:n]) > 0).all() and 1.5 < out[n - 1] < 2.0
    assert np.allclose(out[n:], V[n:])                                 # nothing above TINY_SMOOTH_MAX


def test_season_lean_cheap_capped_and_gone_by_kickoff():
    def lean(V, date, **kw):
        d = dict(pos="RB", exp=5.0, age=26.0, e_x_team_games_cur=np.nan, e_x_gp_cur=0.0, e_x_ppg_cur=np.nan, e_x_ppg_l0=15.0,
                 e_x_l0_games=16.0, e_x_ppg_main_qb=15.0, e_x_big_games=60.0, e_x_l0_off_pct=.7, e_x_cur_off_pct=np.nan, date=date)
        return float(F.season_lean(np.array([V]), pd.DataFrame([{**d, **kw}]))[0]) / V
    cap = np.exp(F.SEASON_LEAN_CAP) + 1e-9
    feb, jun = lean(50.0, "2025-02-01"), lean(50.0, "2025-06-01")
    assert 1.5 < feb <= cap and 1.0 < jun < feb                       # up after a good season, fading over the spring
    assert lean(50.0, "2025-09-20") == 1.0 and lean(50.0, "2024-12-20") == 1.0   # nothing in season
    assert lean(300.0, "2025-02-01") == 1.0                           # cheap players only
    assert lean(50.0, "2025-02-01", e_x_l0_games=1.0) == 1.0          # one game is not a season
    # late January, before the inputs roll over, it reads the season just played, not the one before
    assert lean(50.0, "2025-01-24", e_x_team_games_cur=17.0, e_x_gp_cur=14.0, e_x_ppg_cur=2.0) < 1.0
    # a WR's poor season marks him down from his third year on, not in his first
    wr = dict(pos="WR", e_x_ppg_l0=2.0)
    assert lean(50.0, "2025-02-01", exp=1.0, **wr) == 1.0 and 1 / cap <= lean(50.0, "2025-02-01", exp=4.0, **wr) < 0.7
    # no lift for a QB past 41
    qb = dict(pos="QB", e_x_ppg_l0=np.nan)
    assert lean(50.0, "2025-02-01", age=42.0, **qb) == 1.0 < lean(50.0, "2025-02-01", age=33.0, **qb)


def test_waiver_stage_moves_only_cheap_players_and_ramps():
    # a cheap proven veteran goes down, a cheap young WR goes up, a $500 player is untouched (cheap gate gone by $100)
    R = pd.DataFrame(dict(pos=["WR", "WR", "WR", "QB"], exp=[9.0, 1.0, 1.0, 3.0], e_x_big_games=[60.0, 0.0, 0.0, 10.0],
                          e_x_team_games_cur=[5.0] * 4, e_x_gp_cur=[5.0] * 4, e_x_cur_off_pct=[0.8] * 4,
                          e_x_dc_rank=[1.0, 1.0, 1.0, 2.0], e_x_recent_max3=[5.0] * 4))
    V = np.array([6.0, 6.0, 500.0, 6.0])
    out = F.waiver_adjust(V, R)
    assert out[0] < V[0] and out[1] > V[1] and out[2] == V[2] and out[3] > V[3]     # vet down, young WR up, star same, QB2 up
    T, G = F.waiver_terms(V, R)
    assert set(G) == {"c", "n", "ci", "ni", "sum", "a"} and all(((g >= 0) & (g <= 1)).all() for g in G.values())
    for k in F.WAIVER:
        P, term, g = k.split(":")
        assert term in T and g in G and P in ("ALL", "QB", "RB", "WR", "TE")
    # summer gate: an RB off a good season is marked down a little in July before his team plays, not in October
    R2 = pd.DataFrame(dict(pos=["RB", "RB"], exp=[3.0, 3.0], e_x_big_games=[0.0] * 2, e_x_team_games_cur=[0.0, 5.0],
                           e_x_gp_cur=[0.0, 5.0], e_x_cur_off_pct=[0.6] * 2, e_x_dc_rank=[1.0] * 2,
                           e_x_recent_max3=[25.0] * 2, e_x_ppg_l0=[16.0] * 2, e_x_l0_games=[16.0] * 2,
                           date=["2025-07-10", "2025-10-10"]))
    o2 = F.waiver_adjust(np.array([900.0, 900.0]), R2)
    assert o2[0] < 900.0 and o2[1] == 900.0 and o2[0] > 900.0 * np.exp(-0.11)
    # a proven prime QB in a slump keeps part of his value; an old one or a steady one is untouched
    R3 = pd.DataFrame(dict(pos=["QB"] * 3, exp=[6.0] * 3, age=[28.6, 33.0, 28.6], e_x_big_games=[0.0] * 3,
                           e_x_team_games_cur=[6.0] * 3, e_x_gp_cur=[6.0] * 3, e_x_cur_off_pct=[1.0] * 3,
                           e_x_dc_rank=[1.0] * 3, e_x_recent_max3=[25.0] * 3, e_x_ppg_l0=[18.0] * 3,
                           e_x_l0_games=[16.0] * 3, e_x_ppg_cur=[10.0, 10.0, 18.0], e_x_g15_3y=[30.0] * 3,
                           date=["2026-10-24"] * 3))
    o3 = F.waiver_adjust(np.array([600.0] * 3), R3)
    assert o3[0] > 600.0 and o3[1] == 600.0 and o3[2] == 600.0


def test_heir_qb_floor_fades_and_reaches_only_the_heir():
    """a first-round QB whose team let its starter go is held at QB_HEIR in summer, then the floor fades over his first starts"""
    n = 6
    R = pd.DataFrame({"pos": ["QB"] * 5 + ["WR"], "exp": [3.0] * n, "date": ["2023-07-01", "2023-07-01", "2023-07-01", "2023-09-18", "2023-10-20", "2023-07-01"], "injury": [""] * n,
                      "e_x_draft_pick": [26.0, 200.0, 26.0, 26.0, 26.0, 26.0], "e_x_big_games": [1.0] * n, "e_x_vacated": [.9, .9, 0.0, np.nan, np.nan, .9],
                      "e_x_dc_rank": [np.nan, np.nan, np.nan, 1.0, 1.0, np.nan], "e_x_team_games_cur": [0.0, 0.0, 0.0, 2.0, 6.0, 0.0]})
    out = F.qb_heir(np.array([3.0] * n), R)
    assert out[0] == F.QB_HEIR + F.QB_HEIR_NEW and list(out[[1, 2, 4, 5]]) == [3.0] * 4
    assert 3.0 < out[3] < F.QB_HEIR + F.QB_HEIR_NEW
    assert F.qb_heir(np.array([900.0] * n), R).tolist() == [900.0] * n      # a floor, never a cut


def test_unplayed_qb_cap_is_the_last_word():
    """a QB with almost no snaps is worth at most SNAP_CAP_LAST x his league rookie-draft price, never less because of it"""
    R = pd.DataFrame({"pos": ["QB", "QB", "QB", "QB", "WR"], "e_x_league_draft_price": [1200.0, 1200.0, 1200.0, np.nan, 1200.0], "e_x_big_games": [0.0, 0.0, 9.0, 0.0, 0.0]})
    out = F.snap_cap_last(np.array([1400.0, 500.0, 1400.0, 1400.0, 1400.0]), R)
    assert np.isclose(out[0], F.SNAP_CAP_LAST * 1200) and list(out[1:]) == [500.0, 1400.0, 1400.0, 1400.0]


def test_sit_qb_floor_reaches_only_a_first_rounder_behind_an_mvp():
    """a barely-played first-round QB behind a multiple MVP keeps SIT_QB; not behind an ordinary starter, a late pick, or on IR"""
    n = 6
    R = pd.DataFrame({"pos": ["QB"] * n, "exp": [1.0] * n, "injury": ["", "", "", "IR", "", ""], "e_x_draft_pick": [26.0, 26.0, 150.0, 26.0, 26.0, 26.0],
                      "e_x_big_games": [0.0, 0.0, 0.0, 0.0, 20.0, 0.0], "e_x_qb_ahead": [3.0, 0.0, 3.0, 3.0, 3.0, 1.0]})
    out = F.sit_qb(np.array([5.0] * n), R)
    assert out[0] == F.SIT_QB and list(out[1:5]) == [5.0] * 4 and 5.0 < out[5] < F.SIT_QB
    assert F.sit_qb(np.array([200.0] * n), R).tolist() == [200.0] * n       # no cut below SIT_CUT's floor


def test_sit_cut_needs_a_producing_mvp_ahead():
    """a rookie first-round QB behind an MVP (Ty Simpson) is cut toward $230, by 20% at most; not as the starter, behind a
    faded MVP, with none ahead, or drafted late"""
    b = dict(pos="QB", age=23.0, exp=0.0, injury="", e_x_draft_pick=13.0, e_x_big_games=0.0, e_x_qb_ahead=1.0, e_x_dc_rank=3.0, e_x_room_best=20.9)
    rows = [b, dict(b, e_x_dc_rank=1.0), dict(b, e_x_room_best=17.0), dict(b, e_x_qb_ahead=0.0), dict(b, e_x_draft_pick=80.0), dict(b, e_x_room_best=np.nan)]
    R = pd.DataFrame(rows); lo = F.SIT_CUT[1]
    assert F.sit_qb(np.full(6, 276.0), R).tolist() == [lo, 276.0, 276.0, 276.0, 276.0, lo]
    assert np.isclose(F.sit_qb(np.full(6, 1000.0), R)[0], 1000 * (1 - F.SIT_CUT[0]))


def test_qb_ahead_counts_mvps_known_that_day_and_reads_no_later_trade():
    from lotg_support import faab_features as X
    ro = pd.DataFrame([(g, y, w, t) for y, t in ((2022, "GB"), (2023, "NYJ")) for w in range(1, 18) for g in ("vet",)]
                      + [("kid", y, w, "GB") for y in (2022, 2023) for w in range(1, 18)], columns=["gsis", "season", "week", "team"])
    aw = pd.DataFrame(dict(gsis=["vet", "vet"], season=[2021, 2022], award=["mvp"] * 2, known=["2022-02-10", "2023-02-10"]))
    rows = pd.DataFrame(dict(gsis=["kid"] * 3 + ["vet", "kid"], pos=["QB"] * 4 + ["WR"], date=pd.to_datetime(["2022-10-20", "2023-04-10", "2023-10-20", "2022-10-20", "2022-10-20"])))
    out = X.qb_ahead(rows, ro, aw)
    assert out[0] == 1 and out[1] == 2 and out[2] == 0 and out[3] == 0 and np.isnan(out[4])


def test_few_row_ready_terms_reach_the_profiles_they_describe():
    """TE:te_share, RB:aw_r1 and RB:bk_boom lift the profile they are written for and leave its near misses alone"""
    b = dict(age=23.0, exp=0.0, date="2025-07-25", injury="", e_x_team_games_cur=0.0)
    rows = [dict(b, pos="TE", e_x_draft_pick=60.0, e_x_c_max_share=.30), dict(b, pos="TE", e_x_draft_pick=60.0, e_x_c_max_share=.15),
            dict(b, pos="RB", e_x_draft_pick=24.0, e_x_aw_doak_walker=1.0), dict(b, pos="RB", e_x_draft_pick=24.0),
            dict(b, pos="RB", exp=1.0, e_x_max_2y=27.0, e_x_l0_off_pct=.2, e_x_contract_left=2.0), dict(b, pos="RB", exp=1.0, e_x_max_2y=12.0, e_x_l0_off_pct=.2, e_x_contract_left=2.0)]
    T = F.ready_terms(np.array([20.0, 20.0, 600.0, 600.0, 80.0, 80.0]), pd.DataFrame(rows))
    assert T["te_share"][0] == 1 and T["te_share"][1] == 0
    assert T["aw_r1"][2] == 1 and T["aw_r1"][3] == 0
    assert T["bk_boom"][4] == 1 and T["bk_boom"][5] == 0


def test_step_in_floor_needs_a_lead_on_reserve_and_a_kept_role():
    """a back or receiver next in line behind a lead who opens on IR or PUP gets a floor; not a newcomer, a bigger man than
    the lead, one in a crowded room, or one hurt himself; gone by the team's fourth game"""
    b = dict(pos="RB", age=26.0, exp=3.0, injury="", e_x_lead_down=.132, e_x_lead_rest=.10, e_x_l0_xfp_share=.107, e_x_new_team=0.0, e_x_team_run=.35, e_x_max_2y=18.0, e_x_team_games_cur=0.0)
    w = dict(b, pos="WR", age=23.0, exp=1.0, e_x_lead_down=.176, e_x_lead_rest=.085, e_x_l0_xfp_share=.084, e_x_max_2y=15.5)
    rows = [b, dict(b, e_x_team_run=.25), w, dict(w, e_x_max_2y=10.0, e_x_lead_rest=.10), dict(b, e_x_lead_down=np.nan), dict(b, e_x_new_team=1.0),
            dict(b, e_x_l0_xfp_share=.14), dict(b, e_x_lead_rest=.16), dict(b, injury="IR"), dict(b, e_x_team_games_cur=4.0)]
    out = F.step_in(np.full(len(rows), 10.0), pd.DataFrame(rows))
    assert out[0] > out[1] > 40 and out[2] > out[3] > 50 and np.isclose(out[0], 2 * F.STEP_IN["RB"], atol=1)
    assert list(out[4:]) == [10.0] * 6
    assert F.step_in(np.full(len(rows), 900.0), pd.DataFrame(rows)).tolist() == [900.0] * len(rows)      # a floor, never a cut


def _room_cache(tmp):
    """two seasons of a small league: BAL's lead back opens 2021 on IR, NO's rookie class arrives"""
    ro, ep = [], []
    men = [("lead", "RB", "BAL", 2021, "RES", "1998-01-01", 30.0), ("next", "RB", "BAL", 2021, "ACT", "1995-01-01", 20.0), ("third", "RB", "BAL", 2021, "ACT", "1991-01-01", 10.0),
           ("mover", "RB", "BAL", 2021, "ACT", "1995-01-01", 25.0), ("kid", "RB", "BAL", 2021, "ACT", "2000-01-01", None), ("ace", "WR", "BAL", 2021, "ACT", "1995-01-01", 22.0)]
    for g, q, t, y, st, b, x in men:
        ro.append(dict(season=y, week=1, team=t, position=q, gsis_id=g, game_type="REG", status=st, birth_date=b))
        if x is not None:
            for w in range(8): ep.append(dict(season=2020, game_id=f"2020_{w:02d}", player_id=g, posteam="KC" if g == "mover" else "BAL", position=q, total_fantasy_points_exp=x, total_fantasy_points_exp_team=100.0))
    pd.DataFrame(ro).to_parquet(tmp / "roster_weekly_2021.parquet"); pd.DataFrame(ep).to_parquet(tmp / "ep_weekly_2020.parquet")


def test_lead_down_and_rookie_room_read_the_week_one_room():
    import tempfile
    from pathlib import Path
    from lotg_support import faab_features as X
    with tempfile.TemporaryDirectory() as t:
        t = Path(t); _room_cache(t)
        rows = pd.DataFrame(dict(gsis=["next", "next", "mover", "lead", "kid", "next"], pos=["RB"] * 6, exp=[3.0, 3.0, 3.0, 2.0, 0.0, 3.0],
                                 date=pd.to_datetime(["2021-08-28", "2021-08-20", "2021-08-28", "2021-08-28", "2021-08-28", "2021-11-20"])))
        down, rest = X.lead_down(rows, t)
        assert np.isclose(down[0], .30) and np.isclose(rest[0], .25)            # the lead is out; the best of the others
        assert np.isnan(down[1]) and np.isnan(down[5])                          # before the last preseason weekend, and a month in
        assert np.isnan(down[2]) and np.isnan(down[3])                          # came from another team; nobody else is down
        best, age, no1 = X.rookie_room(rows, t)
        assert np.isclose(best[4], .30) and np.isclose(no1[4], .22) and 24 < age[4] < 28 and np.isnan(best[0])


def test_rookie_open_floor_reads_the_room():
    """rookies drafted into an open room (Achane, Rice, Shough): each position's floor and its near misses"""
    b = dict(age=22.0, exp=0.0, injury="", e_x_team_games_cur=0.0)
    rb = dict(b, pos="RB", e_x_draft_pick=84.0, e_x_c_last_tgt_share=.134, e_x_room_best=.148, e_x_room_age=28.9, e_x_room_no1=.22, e_x_tnow_implied_l0=23.0)
    wr = dict(b, pos="WR", e_x_draft_pick=55.0, e_x_c_last_tgt_share=.24, e_x_room_best=.1226, e_x_room_age=26.7, e_x_room_no1=.2006, e_x_tnow_implied_l0=28.3)
    qb = dict(b, pos="QB", e_x_draft_pick=40.0, e_x_c_last_tgt_share=np.nan, e_x_room_best=12.2, e_x_room_age=25.0, e_x_room_no1=.2, e_x_tnow_implied_l0=20.0)
    rows = [rb, wr, qb, dict(rb, e_x_c_last_tgt_share=.06), dict(rb, e_x_room_best=.23), dict(wr, e_x_room_best=.20), dict(wr, e_x_tnow_implied_l0=20.0),
            dict(qb, e_x_room_best=17.0), dict(qb, e_x_draft_pick=5.0), dict(rb, exp=1.0), dict(wr, e_x_team_games_cur=4.0)]
    out = F.rookie_open(np.full(len(rows), 10.0), pd.DataFrame(rows))
    assert np.allclose(out[:3], [F.ROOKIE_OPEN["RB"], F.ROOKIE_OPEN["WR"], F.ROOKIE_OPEN["QB"]], rtol=.01)
    assert list(out[3:]) == [10.0] * 8
    first = dict(qb, e_x_draft_pick=1.0, e_x_room_best=10.9); burks = dict(wr, e_x_draft_pick=18.0, e_x_room_best=.18, e_x_vac_open=.237)
    rows = [first, dict(first, e_x_draft_pick=3.0), dict(first, e_x_room_best=15.0), burks, dict(burks, e_x_vac_open=.15), dict(burks, e_x_draft_pick=45.0), dict(burks, e_x_team_games_cur=4.0)]
    out = F.rookie_open(np.full(7, 700.0), pd.DataFrame(rows))
    assert np.allclose(out, [F.ROOKIE_OPEN["QB1"], 700, 700, 700 * (1 + F.ROOKIE_OPEN["WR1"]), 700, 700, 700])


def test_rookie_qb_target_boost_fades_into_the_season():
    """the top target of a top-two rookie QB keeps the boost on opening day and loses it over four games (Terry McLaurin 2024)"""
    d = pd.DataFrame([("2024-08-20", 1, 0, 2), ("2024-09-02", 0, 0, 2), ("2024-09-17", 0, 2, 2), ("2024-10-05", 0, 4, 2), ("2024-09-02", 0, 0, 3),
                      ("2024-09-02", 0, 0, 8), ("2024-02-10", 0, 0, 2)], columns=["date", "e_x_offseason", "e_x_team_games_cur", "e_x_rookie_qb_pick"])
    assert F.rqb_season(d).tolist() == [1.0, 1.0, .5, 0.0, .5, 0.0, 0.0]


def test_drafted_receiver_cut_halves_for_a_lone_number_one():
    """a team's only target loses half as much to a drafted receiver (Terry McLaurin 2022, Garrett Wilson 2026)"""
    d = pd.DataFrame([("WR", .077, .24), ("WR", .115, .24), ("WR", .16, .24), ("WR", .077, .15), ("RB", .077, .24), ("WR", np.nan, .24)], columns=["pos", "e_x_other_option", "e_x_l0_tgt_share"])
    assert np.allclose(F.lone_wr1(d), [1, .5, 0, 0, 0, 0])
    R0 = F.load_inputs(); p = F.load_params()
    i = np.where((R0.pos == "WR") & (R0.e_x_draft_comp == 1) & (R0.exp >= 3) & (R0.age > 28) & R0.V_raw.between(250, 550) & (R0.e_x_l0_tgt_share > .21))[0]
    assert len(i), "no veteran #1 with a drafted receiver in the inputs"
    R = pd.concat([R0.iloc[[i[0]]]] * 2, ignore_index=True); R["e_x_other_option"] = [.08, .20]
    R["e_x_draft_comp_r1"] = 1.0        # a first-round rookie: SECOND_ROOK already softens the cut for a later one
    v = F.apply_rules(R, p)
    assert v[0] > v[1] * 1.2


def test_pair_cut_is_shared_between_level_teammates():
    """two $2,000 receivers on one team: a $1 move does not hand the whole cut from one to the other"""
    R0 = F.load_inputs(); i = int(np.where((R0.pos == "WR") & (R0.V_raw > 1500) & (R0.injury.fillna("") == ""))[0][0])
    R = pd.concat([R0.iloc[[i]]] * 2, ignore_index=True).copy(); p = F.load_params(); mate, lag = np.array([1, 0]), np.array([-1, -1])
    for c in ("e_x_cur_tgt_share", "e_x_l0_tgt_share"): R[c] = .25
    f = lambda a, b: F.post_rules(np.array([a, b], dtype=float), R, p, mate, lag)
    x, y = f(2000, 2001), f(2001, 2000)
    assert np.allclose(x, y, rtol=.01) and np.isclose(x[0], x[1], rtol=.01)
    far = f(2000, 2600); alone = F.post_rules(np.array([2000.0, 2600.0]), R, p, np.array([-1, -1]), lag)
    assert np.isclose(far[1], alone[1]) and far[0] < x[0] < alone[0]          # a clear #2 takes all of it, the #1 none


def test_other_options_reads_the_room():
    """the best other receiver on his week-1 team, a tight end at three quarters, a rookie not at all"""
    import tempfile
    from lotg_support import faab_features as X
    ep = [dict(season=2021, game_id=f"g{g}", player_id=q, total_fantasy_points_exp=x, total_fantasy_points_exp_team=100.0)
          for q, x in (("a", 20.0), ("b", 8.0), ("t", 12.0)) for g in range(8)]
    ro = [dict(season=2022, week=1, team=t, position=q, gsis_id=i, game_type="REG", status="ACT") for i, q, t in (("a", "WR", "WAS"), ("b", "WR", "WAS"), ("t", "TE", "WAS"), ("r", "WR", "WAS"), ("z", "WR", "NYJ"))]
    with tempfile.TemporaryDirectory() as c:
        pd.DataFrame(ep).to_parquet(Path(c) / "ep_weekly_2021.parquet"); pd.DataFrame(ro).to_parquet(Path(c) / "roster_weekly_2022.parquet")
        rows = pd.DataFrame(dict(gsis=["a", "b", "z", "t", "a"], pos=["WR", "WR", "WR", "TE", "WR"], date=["2022-09-20", "2023-01-10", "2022-09-20", "2022-09-20", "2023-04-01"]))
        out = X.other_options(rows, c)
    assert np.allclose(out, [.09, .20, 0.0, np.nan, np.nan], equal_nan=True)


def test_preseason_passers_read_efficiency_and_the_job():
    """Oliver's 2020-21 passers: a fallen one is cut, a sharp one floored, an open job or a backup deal is read (see QB_SLIDE)"""
    q = dict(pos="QB", date="2020-09-01", age=30.0, exp=6.0, injury="", e_x_team_games_cur=0.0, e_x_l0_epa_db=.03, e_x_l1_epa_db=.19, e_x_ppg_l0=17.5, e_x_l0_games=16.0,
             e_x_tnow_win_l0=.44, e_x_aw_mvp=0.0, e_x_best_rank_4y=5.0, e_x_moved_off=0.0, e_x_draft_pick=40.0, e_x_big_games=60.0, e_x_vacated=0.0,
             e_x_vet_deal_cap=np.nan, e_x_dc_rank=np.nan, e_x_l0_off_pct=.9)
    f = lambda v, **k: F.preseason_roles(np.array([float(v)]), pd.DataFrame([dict(q, **k)]))[0]
    assert np.isclose(f(500), 500 * np.exp(F.QB_SLIDE))                                       # Matt Ryan 2020
    for k in (dict(exp=3.0), dict(e_x_tnow_win_l0=.7), dict(e_x_aw_mvp=.7), dict(e_x_l1_epa_db=.03), dict(e_x_ppg_l0=20.0, e_x_best_rank_4y=20.0), dict(e_x_team_games_cur=4.0), dict(date="2020-01-20"), dict(pos="RB")):
        assert np.isclose(f(500, **k), 500), k
    assert np.isclose(f(2600), 2600) and all(f(b) >= f(a) for a, b in zip(range(500, 3000, 50), range(550, 3050, 50)))   # never pays a dearer passer less
    sharp = dict(e_x_l0_epa_db=.22, e_x_l1_epa_db=.01)
    assert np.isclose(f(118, **sharp), F.QB_PROVEN) and np.isclose(f(118, age=41.0, **sharp), 118) and np.isclose(f(900, **sharp), 900)      # Matthew Stafford 2020
    job = dict(e_x_draft_pick=3.0, e_x_vacated=.2, e_x_l0_epa_db=0.0, e_x_l1_epa_db=0.0, age=24.0)
    assert np.isclose(f(10, **job), F.QB_JOB) and np.isclose(f(10, **dict(job, e_x_vacated=0.0)), 10)                                        # Sam Darnold 2021
    deal = dict(e_x_moved_off=1.0, e_x_vet_deal_cap=.006, e_x_l0_epa_db=.07, e_x_l1_epa_db=.07)
    assert np.isclose(f(943, **deal), F.QB_DEAL) and np.isclose(f(943, **dict(deal, e_x_dc_rank=1.0)), 943) and np.isclose(f(148, **dict(deal, e_x_vacated=.2)), 148)
    te = dict(pos="TE", e_x_l0_off_pct=.78, e_x_ppg_l0=8.55, e_x_best_rank_4y=8.0, e_x_vacated=.074, age=28.6)
    assert np.isclose(f(23, **te), F.TE_JOB) and np.isclose(f(23, **dict(te, e_x_vacated=0.0)), 23) and np.isclose(f(23, **dict(te, e_x_l0_off_pct=.5)), 23)   # Tyler Higbee 2021


def test_preseason_backs_floor_the_inheritor_and_the_young_starter():
    """Alexander Mattison 2023 and Saquon Barkley 2022 (see RB_TAKE and RB_WORK)"""
    q = dict(pos="RB", date="2022-07-05", age=25.0, injury="", e_x_team_games_cur=0.0, e_x_moved_off=0.0, e_x_dc_rank=np.nan, e_x_vacated=0.0, e_x_recent_max3=10.0,
             e_x_l0_off_pct=.62, e_x_best_rank_4y=1.0, e_x_ppg_l0=11.4, e_x_ppg_l1=np.nan, e_x_draft_pick=120.0)
    f = lambda v, **k: F.preseason_backs(np.array([float(v)]), pd.DataFrame([dict(q, **k)]))[0]
    assert np.isclose(f(50), F.RB_WORK) and np.isclose(f(900), 900) and np.isnan(f(np.nan))
    for k in (dict(pos="WR"), dict(age=29.0), dict(injury="IR"), dict(e_x_moved_off=1.0), dict(e_x_dc_rank=2.0), dict(e_x_team_games_cur=4.0), dict(date="2022-01-20"),
              dict(e_x_best_rank_4y=30.0), dict(e_x_l0_off_pct=.4), dict(e_x_ppg_l0=8.0)):
        assert np.isclose(f(50, **k), 50), k
    assert np.isclose(f(50, e_x_team_games_cur=2.0), max(50, F.RB_WORK / 2))
    assert np.isclose(f(50, e_x_draft_pick=2.0), F.RB_STAR) and np.isclose(f(50, e_x_draft_pick=48.0, e_x_best_rank_4y=10.0), F.RB_STAR_LO)     # Barkley 2022, Mixon 2021
    assert np.isclose(f(50, e_x_draft_pick=2.0, age=27.0), F.RB_STAR / 2) and np.isclose(f(3000, e_x_draft_pick=2.0), 3000)
    left = dict(e_x_moved_off=1.0, e_x_dc_rank=2.0, e_x_best_rank_4y=4.0, e_x_ppg_l0=8.4, e_x_ppg_l1=13.3, age=27.5)
    assert np.isclose(f(9, **left), F.RB_MOVED) and np.isclose(f(9, **dict(left, e_x_best_rank_4y=20.0)), 9) and np.isclose(f(9, **dict(left, age=29.0)), 9)   # White 2026
    took = dict(e_x_l0_off_pct=.25, e_x_best_rank_4y=39.0, e_x_ppg_l0=5.2, e_x_vacated=.17, e_x_recent_max3=26.3)
    assert np.isclose(f(5, **took), F.RB_TAKE) and np.isclose(f(5, **dict(took, e_x_vacated=.1)), 5) and np.isclose(f(5, **dict(took, e_x_recent_max3=12.0)), 5)


def test_young_receivers_and_a_hot_young_passer():
    """Rashid Shaheed 2025, Treylon Burks 2024, Jordan Love 2023 (see WR_AGAIN, WR_HOPE and QB_HOT)"""
    q = dict(pos="WR", date="2025-11-04", age=27.1, exp=3.0, injury="", e_x_team_games_cur=9.0, e_x_ppg_cur=11.6, e_x_ppg_l0=np.nan, e_x_ppg_l1=10.5, e_x_l0_off_pct=.76,
             e_x_l0_tgt_share=.23, e_x_draft_pick=np.nan, e_x_unsigned=0.0)
    f = lambda v, **k: F.young_wrs(np.array([float(v)]), pd.DataFrame([dict(q, **k)]))[0]
    assert np.isclose(f(23), F.WR_AGAIN) and np.isclose(f(300), 300) and np.isnan(f(np.nan))
    for k in (dict(pos="TE"), dict(age=29.0), dict(injury="IR"), dict(e_x_team_games_cur=2.0), dict(e_x_ppg_cur=9.0), dict(e_x_ppg_l1=8.0), dict(e_x_l0_tgt_share=.1)):
        assert np.isclose(f(23, **k), 23), k
    b = dict(date="2024-07-10", age=24.3, exp=2.0, e_x_team_games_cur=0.0, e_x_ppg_cur=np.nan, e_x_ppg_l0=4.4, e_x_ppg_l1=8.0, e_x_l0_off_pct=.64, e_x_l0_tgt_share=.11, e_x_draft_pick=18.0)
    assert np.isclose(f(5, **b), F.WR_HOPE)
    for k in (dict(exp=3.0), dict(e_x_draft_pick=40.0), dict(e_x_unsigned=1.0), dict(e_x_ppg_l1=5.0), dict(date="2024-01-10")): assert np.isclose(f(5, **dict(b, **k)), 5), k
    w = dict(b, age=25.3, e_x_draft_pick=34.0, e_x_ppg_l0=11.5, e_x_ppg_l1=11.2, e_x_l0_games=9.0, e_x_l0_off_pct=.72, e_x_l0_yprr=1.7)       # Christian Watson 2024
    w['e_x_best_rank_4y'] = 41.0
    assert np.isclose(f(76, **w), F.WR_FLASH) and np.isclose(f(300, **w), 300)
    assert np.isclose(f(76, **dict(w, e_x_best_rank_4y=63.0)), 76)                                                     # Rondale Moore 2023
    for k in (dict(age=27.5), dict(e_x_draft_pick=120.0), dict(e_x_ppg_l0=9.0), dict(e_x_l0_yprr=1.3), dict(e_x_l0_games=4.0), dict(e_x_l0_off_pct=.5), dict(exp=4.0), dict(injury="IR"), dict(e_x_unsigned=1.0), dict(date="2024-01-10")):
        assert np.isclose(f(76, **dict(w, **k)), 76), k
    j = dict(pos="QB", date="2023-09-28", age=24.9, injury="", e_x_dc_rank=1.0, e_x_ppg_cur=21.7, e_x_cur_games=3.0, e_x_draft_pick=26.0, e_x_team_games_cur=3.0)
    h = lambda v, **k: F.hot_young_qb(np.array([float(v)]), pd.DataFrame([dict(j, **k)]))[0]
    g = F.QB_HOT_GIVE; j["e_x_cur_games"] = 4.0
    assert np.isclose(h(58), F.QB_HOT * (1 - g) + g * 58) and np.isclose(h(900), 900) and np.isclose(h(58, e_x_cur_games=2.5), F.QB_HOT / 2 * (1 - g) + g * 58) and h(200) > h(58)
    for k in (dict(e_x_dc_rank=2.0), dict(age=28.0), dict(e_x_ppg_cur=16.0), dict(e_x_draft_pick=200.0), dict(injury="IR")): assert np.isclose(h(58, **k), 58), k


def test_starters_in_season_and_backs_who_keep_or_lost_the_job():
    """Jakobi Meyers 2025, Daniel Jones 2025, Rhamondre Stevenson 2026, A.J. Dillon 2025 (see WR_STILL, QB_NOW, RB_KEEP and RB_AWAY)"""
    one = lambda fn, q: lambda v, **k: fn(np.array([float(v)]), pd.DataFrame([dict(q, **k)]))[0]
    wr = one(F.still_wrs, dict(pos="WR", date="2025-11-11", age=29.0, injury="", e_x_team_games_cur=9.0, e_x_ppg_l0=14.5, e_x_l0_off_pct=.92, e_x_cur_off_pct=.86, e_x_cur_tgt_share=.21, e_x_ppg_cur=9.4))
    assert np.isclose(wr(9), F.WR_STILL) and np.isclose(wr(300), 300) and np.isnan(wr(np.nan))
    for k in (dict(pos="TE"), dict(age=32.0), dict(injury="IR"), dict(e_x_team_games_cur=2.0), dict(e_x_ppg_l0=11.0), dict(e_x_cur_off_pct=.6), dict(e_x_cur_tgt_share=.12), dict(e_x_ppg_cur=6.0)): assert np.isclose(wr(9, **k), 9), k
    qb = one(F.qb_now, dict(pos="QB", date="2025-11-25", age=28.5, injury="", e_x_dc_rank=1.0, e_x_ppg_cur=19.05, e_x_gp_cur=11.0))
    assert np.isclose(qb(274), F.QB_NOW) and np.isclose(qb(900), 900) and np.isclose(qb(10, e_x_gp_cur=6.0), F.QB_NOW / 2)
    for k in (dict(e_x_dc_rank=2.0), dict(age=33.0), dict(injury="IR"), dict(injury="Out"), dict(e_x_ppg_cur=16.0), dict(e_x_gp_cur=3.0)): assert np.isclose(qb(200, **k), 200), k
    rb = one(F.preseason_backs, dict(pos="RB", date="2026-09-01", age=28.5, exp=5.0, injury="", e_x_team_games_cur=0.0, e_x_moved_off=0.0, e_x_dc_rank=1.0, e_x_vacated=0.0, e_x_recent_max3=15.0, e_x_l0_off_pct=.594,
             e_x_best_rank_4y=20.0, e_x_ppg_l0=12.77, e_x_ppg_l1=11.7, e_x_l0_games=14.0, e_x_l0_tgt_share=.08, e_x_draft_pick=120.0, e_x_ppg_cur=np.nan))
    assert np.isclose(rb(16), F.RB_KEEP) and np.isclose(rb(300), 300)
    for k in (dict(e_x_dc_rank=2.0), dict(e_x_dc_rank=np.nan), dict(e_x_moved_off=1.0), dict(age=30.5), dict(e_x_ppg_l0=10.0), dict(e_x_l0_games=8.0), dict(e_x_l0_off_pct=.45), dict(e_x_team_games_cur=9.0)): assert np.isclose(rb(16, **k), 16), k
    away = dict(age=27.3, e_x_dc_rank=4.0, e_x_moved_off=1.0, e_x_l0_games=0.0, e_x_ppg_l0=np.nan, e_x_ppg_l1=7.8, e_x_l0_off_pct=np.nan)
    assert np.isclose(rb(57, **away), F.RB_AWAY) and np.isclose(rb(5, **away), 5)
    for k in (dict(e_x_dc_rank=2.0), dict(e_x_dc_rank=np.nan), dict(exp=2.0), dict(e_x_l0_games=5.0), dict(e_x_ppg_cur=9.0)): assert np.isclose(rb(57, **dict(away, **k)), 57), k


def test_older_tight_ends_and_backs_after_two_poor_seasons():
    """Darren Waller 2023, Javonte Williams 2025 (see TE_VET and RB_SPENT)"""
    q = dict(pos="TE", date="2023-09-09", age=31.0, exp=8.0, injury="", e_x_unsigned=0.0, e_x_dc_rank=1.0, e_x_team_games_cur=0.0, e_x_gp_cur=0.0, e_x_ppg_l0=10.6, e_x_ppg_l1=12.1, e_x_best_rank_4y=2.0, e_x_l0_games=9.0,
             e_x_l0_tgt_share=.15, e_x_l0_off_pct=.6)
    f = lambda v, **k: F.preseason_vets(np.array([float(v)]), pd.DataFrame([dict(q, **k)]))[0]
    assert np.isclose(f(28), F.TE_VET) and np.isclose(f(500), 500) and np.isnan(f(np.nan))
    for k in (dict(pos="WR"), dict(e_x_dc_rank=2.0), dict(age=33.0), dict(e_x_ppg_l0=9.0), dict(e_x_ppg_l1=6.0), dict(e_x_best_rank_4y=6.0), dict(e_x_l0_games=5.0), dict(injury="IR"), dict(e_x_unsigned=1.0), dict(e_x_team_games_cur=9.0), dict(date="2023-01-10")):
        assert np.isclose(f(28, **k), 28), k
    b = dict(pos="RB", date="2025-10-23", age=25.5, exp=4.0, e_x_team_games_cur=7.0, e_x_gp_cur=7.0, e_x_ppg_l0=9.3, e_x_ppg_l1=11.2)
    assert np.isclose(f(1640, **b), 1640 * (1 - F.RB_SPENT)) and np.isclose(f(700, **b), 700)
    for k in (dict(exp=2.0), dict(e_x_ppg_l1=15.0), dict(e_x_ppg_l0=np.nan), dict(e_x_gp_cur=2.0), dict(pos="WR")): assert np.isclose(f(1640, **dict(b, **k)), 1640), k


def test_the_veteran_floor_reads_the_depth_chart():
    """a deep receiver or a benched veteran quarterback gets none of it, a quarterback filling in this week keeps it (see VET_FLOOR_CHART)"""
    R = F.load_inputs(); p = F.load_params(); term = lambda X: np.asarray([x for x in F.apply_rules(X, p, explain=True) if isinstance(x, dict)][0]["vet_floor"], float)
    full = term(R.assign(e_x_dc_rank=1.0)); on = full > .3; wr, qb = on & (R["pos"] == "WR").values, on & (R["pos"] == "QB").values & (np.nan_to_num(np.asarray(R["age"], float)) >= 30)
    assert wr.any() and qb.any()
    assert np.allclose(term(R.assign(e_x_dc_rank=5.0))[wr], 0) and np.allclose(term(R.assign(e_x_dc_rank=3.0))[wr], full[wr])
    second = lambda days: term(R.assign(e_x_dc_rank=2.0, e_x_last_opp_days=days))[qb]
    assert np.allclose(second(12.0), 0) and (second(6.0) >= full[qb] - 1e-9).all()      # his price is lower as a backup, so the pull can be larger


def test_the_star_back_floor_reads_health_and_catches():
    """(Oliver 2026-12-24) Breece Hall 2026 came down after a healthy year of less scoring, Christian McCaffrey 2022 went up"""
    q = dict(pos="RB", date="2026-07-07", injury="", e_x_vacated=0.0, e_x_recent_max3=15.0, e_x_moved_off=0.0, e_x_dc_rank=1.0, e_x_team_games_cur=0.0, e_x_l0_off_pct=.64, e_x_best_rank_4y=2.0,
             e_x_draft_pick=36.0, e_x_ppg_l0=12.98, e_x_ppg_l1=15.06, e_x_l0_games=16.0, e_x_l0_tgt_share=.10, age=25.1)
    f = lambda v, **k: F.preseason_backs(np.array([float(v)]), pd.DataFrame([dict(q, **k)]))[0]
    assert np.isclose(f(545), 545) and f(545, e_x_l0_games=12.0) > 1800 and f(545, e_x_ppg_l0=15.0) > 1400
    assert np.isclose(f(545, e_x_l0_games=17.0, e_x_ppg_l0=15.0, e_x_ppg_l1=12.0), f(545, e_x_ppg_l0=15.0, e_x_ppg_l1=17.0, e_x_l0_games=10.0) * (1 - F.RB_STAR_WELL))       # Travis Etienne Jr. 2024
    top = dict(e_x_best_rank_4y=1.0, e_x_ppg_l0=np.nan, e_x_ppg_l1=np.nan, e_x_l0_games=7.0)
    assert np.isclose(f(500, **top), F.RB_STAR) and np.isclose(f(500, **dict(top, e_x_l0_tgt_share=.18)), F.RB_STAR * (1 + F.RB_STAR_PASS))


def test_young_top_receivers_and_productive_backs_before_a_season():
    """Courtland Sutton and Mark Ingram, September 2020 (see WR_YOUNG1, RB_PROD)"""
    q = dict(pos="WR", date="2020-09-09", injury="", exp=2.0, age=24.9, e_x_dc_rank=np.nan, e_x_team_games_cur=np.nan, e_x_gp_cur=0.0, e_x_ppg_l0=13.9, e_x_ppg_l1=8.5, e_x_l0_games=16.0,
             e_x_l0_tgt_share=.246, e_x_l0_off_pct=.92, e_x_best_rank_4y=19.0, e_x_moved_off=0.0)
    f = lambda v, **k: F.preseason_vets(np.array([float(v)]), pd.DataFrame([dict(q, **k)]))[0]
    assert np.isclose(f(180), F.WR_YOUNG1) and np.isclose(f(180, age=27.0), 180) and np.isclose(f(180, e_x_ppg_l0=11.5), 180) and np.isclose(f(180, e_x_team_games_cur=10.0), 180)
    rb = dict(pos="RB", age=30.7, e_x_ppg_l0=16.2, e_x_l0_tgt_share=.07, e_x_l0_off_pct=.48)
    assert np.isclose(f(15, **rb), F.RB_PROD) and np.isclose(f(15, **dict(rb, age=32.0)), 15) and np.isclose(f(15, **dict(rb, e_x_moved_off=1.0)), 15)


def test_young_starting_quarterbacks_before_a_season():
    """Jared Goff 2020 and 2021, not Jameis Winston as Drew Brees's backup (see QB_YOUNG_PROD)"""
    q = dict(pos="QB", date="2020-09-09", injury="", exp=4.0, age=25.9, e_x_dc_rank=np.nan, e_x_team_games_cur=np.nan, e_x_gp_cur=0.0, e_x_ppg_l0=17.0, e_x_ppg_l1=19.0, e_x_l0_games=16.0,
             e_x_l0_tgt_share=0.0, e_x_l0_off_pct=1.0, e_x_best_rank_4y=7.0, e_x_moved_off=0.0, e_x_vet_deal_cap=np.nan, e_x_draft_pick=1.0)
    f = lambda v, **k: F.preseason_vets(np.array([float(v)]), pd.DataFrame([dict(q, **k)]))[0]
    assert np.isclose(f(200), F.QB_YOUNG_PROD) and np.isclose(f(200, e_x_moved_off=1.0), F.QB_YOUNG_PROD) and np.isclose(f(60, e_x_moved_off=1.0, e_x_vet_deal_cap=.006), 60)
    assert np.isclose(f(200, age=29.0), 200) and np.isclose(f(200, e_x_ppg_l0=12.0, e_x_ppg_l1=12.0), 200) and np.isclose(f(200, e_x_team_games_cur=10.0), 200)


def test_young_players_keep_a_price_after_a_lost_or_down_year():
    """C.J. Stroud 2025, Kyle Pitts Sr. 2023, Jameson Williams and Cam Skattebo after their rookie years, not Rondale Moore 2023 (see QB_ONCE, TE_ONCE, ROOK_HURT, FLASH_RANK)"""
    q = dict(date="2025-08-28", injury="", exp=2.0, age=23.9, e_x_dc_rank=1.0, e_x_team_games_cur=np.nan, e_x_gp_cur=0.0, e_x_l0_games=17.0, e_x_l0_tgt_share=0.0, e_x_l0_off_pct=.93, e_x_moved_off=0.0,
             e_x_vet_deal_cap=np.nan)
    f = lambda v, **k: F.preseason_vets(np.array([float(v)]), pd.DataFrame([dict(q, **k)]))[0]
    qb = dict(pos="QB", e_x_draft_pick=2.0, e_x_ppg_l0=12.96, e_x_ppg_l1=18.4, e_x_best_rank_4y=9.0)
    assert np.isclose(f(268, **qb), F.QB_ONCE) and np.isclose(f(900, **qb), 900)
    for k in (dict(age=27.5), dict(e_x_ppg_l1=15.0), dict(e_x_dc_rank=2.0), dict(e_x_moved_off=1.0), dict(e_x_ppg_l0=9.0), dict(e_x_team_games_cur=10.0)): assert np.isclose(f(268, **dict(qb, **k)), 268), k
    te = dict(pos="TE", e_x_draft_pick=4.0, age=22.9, e_x_ppg_l0=7.6, e_x_ppg_l1=10.4, e_x_l0_games=10.0, e_x_l0_tgt_share=.26, e_x_best_rank_4y=6.0)
    assert np.isclose(f(227, **te), F.TE_ONCE)
    for k in (dict(e_x_draft_pick=40.0), dict(e_x_ppg_l1=8.5), dict(age=25.5), dict(e_x_l0_tgt_share=.12), dict(e_x_moved_off=1.0)): assert np.isclose(f(227, **dict(te, **k)), 227), k
    k0 = dict(date="2026-02-10", injury="IR", exp=1.0, e_x_team_games_cur=np.nan, e_x_unsigned=0.0, e_x_moved_off=0.0, e_x_dc_rank=np.nan, e_x_ppg_l1=np.nan, e_x_ppg_l0=2.0, e_x_l0_games=6.0, e_x_l0_off_pct=.2,
              e_x_l0_ryoe=np.nan, e_x_gp_cur=0.0, e_x_ppg_cur=np.nan, e_x_cur_off_pct=np.nan, e_x_cur_ryoe=np.nan, e_x_l0_yprr=np.nan)
    g = lambda v, **k: F.rookie_year(np.array([float(v)]), pd.DataFrame([dict(k0, **k)]))[0]
    assert np.isclose(g(236, pos="WR", e_x_draft_pick=12.0), F.ROOK_HURT + F.ROOK_HURT1) and np.isclose(g(44, pos="WR", e_x_draft_pick=43.0), F.ROOK_HURT) and np.isclose(g(44, pos="WR", e_x_draft_pick=70.0), 44)
    assert np.isclose(g(44, pos="WR", e_x_draft_pick=43.0, e_x_l0_games=12.0, e_x_ppg_l0=8.0, e_x_l0_off_pct=.4), 44) and np.isclose(g(44, pos="WR", e_x_draft_pick=43.0, e_x_moved_off=1.0), 44)
    rb = dict(pos="RB", e_x_draft_pick=105.0, e_x_ppg_l0=15.96, e_x_l0_games=8.0, e_x_l0_off_pct=.52)
    assert np.isclose(g(343, **rb), F.ROOK_RB_CUT) and np.isclose(g(343, **dict(rb, e_x_ppg_l0=9.0)), 343) and np.isclose(g(343, **dict(rb, e_x_l0_off_pct=.3)), 343)


def test_deals_and_draft_picks_set_a_price_before_a_season():
    """Drake Maye 2025, DJ Chark 2020, J.K. Dobbins 2022, Leonard Fournette 2020, Tony Pollard and Derrick Henry 2024, Dawson Knox 2022 (see QB_SOPH, WR_YOUNG2, RB_LOST, RB_CHEAP, TE_PAID)"""
    q = dict(date="2025-07-13", injury="", exp=1.0, age=22.9, e_x_dc_rank=np.nan, e_x_team_games_cur=np.nan, e_x_gp_cur=0.0, e_x_l0_games=13.0, e_x_l0_tgt_share=0.0, e_x_l0_off_pct=.8, e_x_moved_off=0.0,
             e_x_vet_deal_cap=np.nan, e_x_ppg_l1=np.nan, e_x_best_rank_4y=22.0, e_x_draft_pick=3.0)
    f = lambda v, **k: F.preseason_vets(np.array([float(v)]), pd.DataFrame([dict(q, **k)]))[0]
    qb = dict(pos="QB", e_x_ppg_l0=13.6)
    assert np.isclose(f(398, **qb), F.QB_SOPH)
    for k in (dict(e_x_draft_pick=15.0), dict(e_x_ppg_l0=9.8), dict(e_x_l0_games=9.0), dict(e_x_moved_off=1.0), dict(e_x_team_games_cur=10.0)): assert np.isclose(f(398, **dict(qb, **k)), 398), k
    assert np.isclose(f(150, pos="QB", exp=2.0, e_x_ppg_l0=12.0), 150)
    wr = dict(pos="WR", exp=2.0, age=24.0, e_x_draft_pick=61.0, e_x_ppg_l0=15.4, e_x_l0_games=15.0, e_x_l0_tgt_share=.22)
    assert np.isclose(f(149, **wr), F.WR_YOUNG2) and np.isclose(f(149, **dict(wr, e_x_draft_pick=120.0, e_x_l0_off_pct=.7)), 149) and np.isclose(f(149, **dict(wr, age=26.5)), 149)
    rb = dict(pos="RB", exp=2.0, age=23.5, e_x_draft_pick=55.0, e_x_ppg_l0=np.nan, e_x_ppg_l1=11.2, e_x_l0_games=0.0, e_x_best_rank_4y=24.0)
    assert np.isclose(f(76, **rb), F.RB_LOST) and np.isclose(f(76, **dict(rb, e_x_l0_games=8.0)), 76) and np.isclose(f(76, **dict(rb, e_x_ppg_l1=8.0)), 76) and np.isclose(f(76, **dict(rb, e_x_moved_off=1.0)), 76)
    mv = dict(pos="RB", exp=5.0, age=26.2, e_x_ppg_l0=13.0, e_x_ppg_l1=13.0, e_x_l0_games=17.0, e_x_moved_off=1.0, e_x_best_rank_4y=8.0)
    assert np.isclose(f(888, **dict(mv, e_x_vet_deal_cap=.01)), 888 * (1 - F.RB_CHEAP)) and np.isclose(f(200, **dict(mv, e_x_vet_deal_cap=.01)), 200 * (1 - F.RB_CHEAP))
    assert f(700, **dict(mv, e_x_vet_deal_cap=.028)) < 400 and np.isclose(f(240, **dict(mv, e_x_vet_deal_cap=.031)), 240)                                    # Tony Pollard; Derrick Henry
    for k in (dict(e_x_vet_deal_cap=np.nan), dict(e_x_vet_deal_cap=.05), dict(e_x_vet_deal_cap=.01, e_x_moved_off=0.0), dict(e_x_vet_deal_cap=.01, e_x_gp_cur=4.0)): assert np.isclose(f(700, **dict(mv, **k)), 700), k
    old = dict(mv, age=29.2, e_x_vet_deal_cap=.017)
    assert np.isclose(f(1100, **old), F.RB_MOVED_CAP[1]) and np.isclose(f(1100, **dict(old, age=27.2, e_x_vet_deal_cap=.028)), np.interp(27.2, [27, 29], F.RB_MOVED_CAP))
    assert np.isclose(f(240, **dict(old, e_x_ppg_l0=14.51, e_x_vet_deal_cap=.031)), 240) and np.isclose(f(60, **old), 60) and np.isclose(f(60, **dict(old, e_x_ppg_l0=9.0)), 60 * (1 - F.RB_CHEAP * (60 - 40) / 60 * .8))   # Derrick Henry; a cheap one
    jj = dict(pos="WR", exp=4.0, age=24.7, e_x_draft_pick=62.0, e_x_ppg_l0=14.6, e_x_l0_games=16.0, e_x_l0_tgt_share=.2, e_x_vet_deal_cap=.04)                    # JuJu Smith-Schuster 2021
    assert np.isclose(f(900, **jj), 900 * (1 - F.WR_CHEAP)) and np.isclose(f(900, **dict(jj, e_x_vet_deal_cap=.08)), 900) and np.isclose(f(900, **dict(jj, e_x_gp_cur=4.0)), 900)
    te = dict(pos="TE", date="2022-10-06", injury="", age=25.9, e_x_team_games_cur=4.0, e_x_gp_cur=4.0, e_x_cur_off_pct=.75, e_x_cur_tgt_share=.1, e_x_ppg_cur=5.8, e_x_ppg_l0=10.94, e_x_l0_off_pct=.87, e_x_dc_rank=1.0,
              e_x_vet_deal_cap=.062, e_x_draft_pick=96.0, exp=3.0)
    g = lambda v, **k: F.still_wrs(np.array([float(v)]), pd.DataFrame([dict(te, **k)]))[0]
    assert np.isclose(g(8), F.TE_PAID) and np.isclose(g(300), 300)
    for k in (dict(injury="IR"), dict(e_x_vet_deal_cap=.02), dict(e_x_dc_rank=2.0), dict(e_x_ppg_l0=8.0), dict(age=31.0), dict(e_x_cur_off_pct=.5)): assert np.isclose(g(8, **k), 8), k


def test_an_open_case_and_a_top_rookie_quarterback():
    """Deshaun Watson 2021 (see CASE_OPEN), Tua Tagovailoa 2020 (see QB_TOP_ROOK)"""
    from lotg_support import faab_pipeline as P
    cases = pd.DataFrame(dict(gsis_id=["a"], start=pd.to_datetime(["2021-03-17"]), end=pd.to_datetime(["2022-03-11"])))
    d = pd.to_datetime(["2021-03-16", "2021-03-17", "2022-03-10", "2022-03-11", "2021-06-01"]).values
    assert P.open_case(["a", "a", "a", "a", "b"], d, cases).tolist() == [0, 1, 1, 0, 0]
    assert np.allclose(F.swap_review(np.array([2000.0] * 2), _frame(2, pos="QB", age=26.0, exp=4.0, e_x_case=[1.0, 0.0])), [2000 * (1 - F.CASE_OPEN), 2000])
    q = dict(pos="QB", date="2020-10-01", injury="", exp=0.0, age=22.6, e_x_draft_pick=5.0, e_x_team_games_cur=3.0, e_x_gp_cur=0.0, e_x_cur_off_pct=np.nan, e_x_cur_tgt_share=np.nan, e_x_ppg_l0=np.nan,
             e_x_ppg_cur=np.nan, e_x_l0_off_pct=np.nan, e_x_dc_rank=2.0)
    f = lambda v, **k: F.still_wrs(np.array([float(v)]), pd.DataFrame([dict(q, **k)]))[0]
    assert np.isclose(f(30), F.QB_TOP_ROOK) and np.isclose(f(30, e_x_draft_pick=10.0), 30) and np.isclose(f(30, exp=1.0), 30) and np.isclose(f(900), 900)
    assert np.isclose(f(30, e_x_gp_cur=6.0), .6 * F.QB_TOP_ROOK)


def test_injured_reserve_in_camp_counts_before_week_one():
    """J.K. Dobbins, September 2021 (see CAMP_IR and faab_features.camp_ir)"""
    import tempfile
    from lotg_support import faab_features as X
    R = pd.DataFrame(dict(gsis_id=["a", "b", "c", "a"], season=[2021] * 4, week=[1, 1, 1, 2], status=["RES", "ACT", "RES", "ACT"], status_description_abbr=["R01", "A01", "R06", "A01"]))
    with tempfile.TemporaryDirectory() as t:
        R.to_parquet(f"{t}/roster_weekly_2021.parquet"); ko = pd.Timestamp(X.KO_ALL[2021])
        rows = pd.DataFrame(dict(gsis=["a", "a", "a", "a", "b", "c"], date=[ko - pd.Timedelta(days=n) for n in (10, 9, -6, -7, 2, 2)]))
        assert X.camp_ir(rows, t).tolist() == [0, 1, 1, 0, 0, 0]
    k = dict(age=22.7, exp=1.0, e_x_camp_ir=[1.0, 0.0])
    assert np.allclose(F.swap_review(np.array([1184.0] * 2), _frame(2, pos="RB", **k)), [1184 * (1 - F.CAMP_IR[0]), 1184])
    assert np.allclose(F.swap_review(np.array([1184.0] * 2), _frame(2, pos="WR", **k)), [1184 * (1 - F.CAMP_IR[1]), 1184])
    for off in (dict(injury="IR"), dict(e_x_pup_open=1.0), dict(e_x_suspended=.3)): assert np.allclose(F.swap_review(np.array([1184.0] * 2), _frame(2, pos="RB", **k, **off)), 1184), off


def test_a_bit_part_player_on_an_ending_deal_is_worth_the_weeks_left():
    """Mitchell Trubisky and Jeff Wilson, December 2020 (see RENTAL)"""
    q = dict(date="2020-12-16", age=26.5, exp=3.0, e_x_contract_left=0.0, e_x_team_games_cur=13.0, e_x_gp_cur=8.0, e_x_l0_games=15.0, e_x_ppg_l0=6.0, e_x_draft_pick=100.0)
    f = lambda v=74.0, pos="RB", ppg=9.0, **k: F.swap_review(np.array([v]), _frame(1, pos=pos, **dict(q, e_x_ppg_cur=ppg, **k)))[0]
    want = np.exp((1 - F.RENTAL) * np.log(74) + F.RENTAL * np.log(F.RENTAL_CAP))
    assert np.isclose(f(), want) and np.isclose(f(pos="QB", ppg=15.0, e_x_ppg_l0=13.5), want)
    assert np.isclose(f(20.0), 20) and np.isclose(f(400.0), 400)
    for off in (dict(ppg=14.0), dict(e_x_contract_left=2.0), dict(age=24.5), dict(injury="IR"), dict(e_x_team_games_cur=0.0), dict(pos="WR")):
        assert f(**off) > want + 1, off
    first = dict(pos="QB", ppg=15.0, e_x_draft_pick=1.0)                                             # Jared Goff 2022 kept his job, Mitchell Trubisky 2020 had lost his
    assert np.isclose(f(e_x_gp_cur=13.0, **first), 74) and np.isclose(f(e_x_gp_cur=8.0, **first), want)
    late = dict(e_x_team_games_cur=np.nan, e_x_gp_cur=0.0, ppg=np.nan, e_x_ppg_l0=9.0)               # the season's counts reset in late January; the price does not jump back
    assert np.isclose(f(date="2021-01-16", **late), want) and np.isclose(f(date="2021-02-15", **late), want) and np.isclose(f(date="2021-03-02", **late), want) and want < f(date="2021-03-30", **late) < 74 and np.isclose(f(date="2021-04-20", **late), 74)
    a = [f(e_x_team_games_cur=float(n)) for n in range(8)]
    assert all(x >= y for x, y in zip(a, a[1:])) and max(x / y for x, y in zip(a, a[1:])) < 1.25      # a ramp, not a step


def test_a_committed_quarterback_and_a_hurt_star_back():
    """Derek Carr 2023, Saquon Barkley December 2020 (see QB_COMMIT, RB_HURT_STAR)"""
    q = dict(exp=6.0, e_x_draft_pick=36.0, e_x_contract_left=3.0)
    f = lambda v, pos="QB", **k: F.late_review(np.array([float(v)]), _frame(1, pos=pos, **dict(q, **k)))[0]
    at, k = F.QB_COMMIT
    assert np.isclose(f(54), 54 ** (1 - k) * at ** k) and f(300) == 300 and f(15) == 15
    for off in (dict(e_x_contract_left=1.0), dict(exp=1.0), dict(e_x_draft_pick=199.0), dict(pos="WR")): assert f(54, **off) == 54, off
    x = [f(v) for v in range(10, 400, 5)]; assert all(a <= b for a, b in zip(x, x[1:]))          # never puts a cheaper one above a dearer one
    assert np.isclose(f(2600, pos="RB", exp=2.0, injury="IR"), 2600 * (1 - F.RB_HURT_STAR)) and f(2600, pos="RB", exp=2.0) == 2600 and f(400, pos="RB", injury="IR") == 400


def test_a_listed_receiver_in_his_prime():
    """DK Metcalf 2025, against Jerry Jeudy on a poor offense (see WR_PRIME)"""
    w = dict(exp=6.0, age=27.5, e_x_dc_rank=1.0, e_x_team_implied_cur=22.0, e_x_l0_off_pct=.9)
    f = lambda v, pos="WR", **k: F.late_review(np.array([float(v)]), _frame(1, pos=pos, **dict(w, **k)))[0]
    assert np.isclose(f(800), 800 * (1 + F.WR_PRIME)) and np.isclose(f(800, e_x_dc_rank=np.nan), f(800)) and f(3200) == 3200 and f(150) == 150
    for off in (dict(exp=5.0), dict(age=31.5), dict(e_x_dc_rank=2.0), dict(e_x_team_implied_cur=17.5), dict(pos="TE")): assert f(800, **off) == 800, off
    x = [f(v) for v in range(150, 3300, 25)]; assert all(a <= b for a, b in zip(x, x[1:]))
    assert f(800, date="2025-02-01") == 800 and 800 < f(800, date="2025-03-01") < f(800, date="2025-06-01") == f(800)     # a new season counts gradually


def test_a_cheap_starter_in_season_and_an_early_season_quarterback():
    """Dalton Schultz December 2020, Mitchell Trubisky September 2021 (see CHEAP)"""
    q = dict(date="2023-11-01", injury="", exp=4.0, e_x_dc_rank=1.0, e_x_ppg_cur=5.0)
    f = lambda v, pos="TE", **k: F.cheap_review(np.array([float(v)]), _frame(1, pos=pos, **dict(q, **k)))[0]
    assert np.isclose(f(8), 8 * F.CHEAP["TE_ONE"]) and np.isclose(f(8, "WR"), 8 * F.CHEAP["WR_ONE"]) and np.isclose(f(8, "WR", e_x_dc_rank=2.0), 8 * F.CHEAP["WR_TWO"])
    for off in (dict(e_x_dc_rank=2.0), dict(e_x_dc_rank=np.nan), dict(injury="IR"), dict(e_x_unsigned=1.0), dict(e_x_jailed=1.0), dict(date="2023-06-01"), dict(pos="RB")): assert f(8, **off) == 8, off
    g = lambda v, **k: f(v, "QB", **{"date": "2023-10-10", **k})
    assert np.isclose(g(30), 30 * F.CHEAP["QB_EARLY"]) and g(8) == 8 and np.isclose(g(80), 80) and np.isclose(g(30, date="2023-12-20"), 30)
    assert g(30, exp=1.0) == 30 and g(30, exp=9.0) == 30 and np.isclose(g(30, e_x_ppg_cur=20.0), 30) and np.isclose(g(30, e_x_ppg_cur=20.0, e_x_dc_rank=2.0), 30 * F.CHEAP["QB_EARLY"])
    x = _frame(4, pos=["TE", "WR", "QB", "RB"], **dict(q, date="2023-10-10"))
    for off in (0, 1): assert np.allclose(F.cheap_review(np.array([8.0, 8.0, 30.0, 8.0]), x, {n: off for n in F.CHEAP}), [8, 8, 30, 8]), off
    for h in (f, lambda v: f(v, "WR"), g):                                                      # never puts a cheaper one above a dearer one
        x = [h(v) for v in np.arange(1, 120, .5)]; assert all(a <= b + 1e-9 for a, b in zip(x, x[1:]))


def test_a_traded_first_round_receiver_loses_his_floor():
    """Jahan Dotson, August 2024 (see HOPE_MOVED)"""
    q = dict(pos="WR", date="2024-08-29", injury="", exp=2.0, age=24.4, e_x_draft_pick=16.0, e_x_team_games_cur=np.nan, e_x_gp_cur=0.0, e_x_ppg_cur=np.nan, e_x_ppg_l0=7.3, e_x_ppg_l1=10.9,
             e_x_l0_games=17.0, e_x_l0_tgt_share=.13, e_x_l0_off_pct=.83, e_x_l0_yprr=1.0, e_x_moved_off=0.0)
    f = lambda v, **k: F.young_wrs(np.array([float(v)]), pd.DataFrame([dict(q, **k)]))[0]
    assert np.isclose(f(35), F.WR_HOPE) and np.isclose(f(35, e_x_moved_off=1.0), 35)


def test_a_third_year_player_who_has_not_played_loses_the_young_lift():
    """Trey Sermon 2023, not a former starter or one playing now (see THIRD_UP)"""
    R = F.load_inputs(); p = F.load_params(); q = dict(pos="RB", exp=2.0, age=24.0, e_x_l0_off_pct=.05, e_x_ppg_l0=np.nan, e_x_gp_cur=0.0, e_x_cur_off_pct=np.nan, e_x_best_rank_4y=95.0, e_x_moved_off=0.0)
    up = lambda **k: np.asarray([x for x in F.apply_rules(R.head(3000).assign(**dict(q, **k)), p, explain=True) if isinstance(x, dict)][0]["young_upside"], float)
    old = up(e_x_best_rank_4y=30.0); on = old > .05
    assert on.any() and np.allclose(up()[on], 0) and (up(e_x_best_rank_4y=48.0)[on] < old[on]).all() and (up(e_x_cur_off_pct=.6)[on] > .05).all()


def test_a_hurt_top_rookie_back_and_a_weekly_starter_keep_a_price():
    """Jeremiyah Love on IR in November 2026, Baker Mayfield 2023 (see RB_TOP_HURT, QB_LIVE)"""
    q = dict(pos="RB", date="2026-11-11", injury="IR", exp=0.0, age=21.4, e_x_draft_pick=3.0, e_x_team_games_cur=9.0, e_x_gp_cur=6.0, e_x_cur_off_pct=.43, e_x_cur_tgt_share=.06, e_x_ppg_l0=np.nan,
             e_x_ppg_cur=8.9, e_x_l0_off_pct=np.nan, e_x_dc_rank=np.nan)
    f = lambda v, **k: F.still_wrs(np.array([float(v)]), pd.DataFrame([dict(q, **k)]))[0]
    assert np.isclose(f(880), F.RB_TOP_HURT) and np.isclose(f(880, injury=""), 880) and np.isclose(f(700, e_x_draft_pick=40.0), 700)
    assert np.isclose(f(100, e_x_team_games_cur=14.0), F.RB_TOP_HURT * (1 - F.RB_TOP_LATE)) and f(100, e_x_team_games_cur=12.5) > f(100, e_x_team_games_cur=14.0)
    qb = dict(pos="QB", injury="", exp=5.0, age=28.0, e_x_gp_cur=9.0, e_x_cur_off_pct=1.0, e_x_ppg_cur=15.0, e_x_dc_rank=1.0)
    assert np.isclose(f(48, **qb), F.QB_LIVE) and np.isclose(f(48, **dict(qb, e_x_dc_rank=2.0)), 48) and np.isclose(f(48, **dict(qb, e_x_ppg_cur=11.0)), 48)
    paid = dict(qb, e_x_ppg_cur=11.5, e_x_vet_deal_cap=.17, age=32.5)      # Derek Carr, October 2023
    assert np.isclose(f(13, **paid), F.QB_PAID) and np.isclose(f(13, **dict(paid, e_x_vet_deal_cap=.05)), 13) and np.isclose(f(13, **dict(paid, e_x_dc_rank=2.0)), 13) and np.isclose(f(13, **dict(paid, e_x_ppg_cur=8.9)), 13)


def test_an_out_tag_does_not_jump_with_the_first_missed_game():
    """Tyler Warren fell from $981 to $705 the day his first missed game was recorded (see OUT_CLEAN_TO)"""
    R = F.load_inputs(); p = F.load_params(); out = lambda rate: np.asarray([x for x in F.apply_rules(R.assign(injury="Out", e_x_inj_rate_2y=rate), p, explain=True) if isinstance(x, dict)][0]["inj_out"], float)
    a, b, c = out(0.0), out(.04), out(.08); on = (a < -.05) & (c < a - .05)
    assert on.any() and (b[on] < a[on]).all() and (b[on] > c[on]).all()


def test_the_all_pro_bonus_fades_for_an_old_back():
    """(Oliver 2026-12-24) Derrick Henry, July 2025 at 31.5: "Maybe 1500?" (see AW_NFL_OLD)"""
    R = F.load_inputs(); p = F.load_params(); keep = F.AW_NFL_OLD
    f = lambda: np.asarray([x for x in F.apply_rules(R, p, explain=True) if isinstance(x, dict)][0]["aw_nfl"], float)
    try:
        a = f(); F.AW_NFL_OLD = 0.0; b = f()
    finally: F.AW_NFL_OLD = keep
    rb = (R.pos == "RB").values & (b > 0); old = rb & (R.age >= 31.5).values
    assert old.any() and np.allclose(a[old], b[old] * (1 - keep)) and np.allclose(a[rb & (R.age <= 30).values], b[rb & (R.age <= 30).values])


def test_the_all_pro_bonus_fades_for_an_old_tight_end():
    """Travis Kelce, February 2025 at 35 (see AW_NFL_AGES)"""
    R = F.load_inputs(); p = F.load_params(); aw = lambda age: np.asarray([x for x in F.apply_rules(R.assign(pos="TE", age=age), p, explain=True) if isinstance(x, dict)][0]["aw_nfl"], float)
    a, b, c = aw(32.0), aw(34.0), aw(35.5); on = a > .1
    assert on.any() and (b[on] < a[on]).all() and (c[on] < b[on]).all() and np.isclose(np.median(c[on] / a[on]), 1 - F.AW_NFL_AGES["TE"][2])


def test_a_lead_back_is_not_cut_for_a_young_teammate():
    """Kenneth Walker III, summer 2025 (see RB_YOUNG_LEAD): the rule still reads a back who lost the job"""
    R = F.load_inputs(); p = F.load_params(); T = [x for x in F.apply_rules(R, p, explain=True) if isinstance(x, dict)][0]
    x = np.asarray(T["rb_young_comp"], float); lead = ((R.e_x_l0_off_pct >= .63) & (R.e_x_ppg_l0 >= 15)).values
    assert np.isclose(x[lead], 0).all() and x.min() < -.5


def test_a_playoff_injury_is_not_back_yet():
    """Zach Charbonnet, January 2026 (see POST_IR); a passer takes half"""
    R = F.load_inputs(); p = F.load_params(); f = lambda q: np.asarray([x for x in F.apply_rules(q, p, explain=True) if isinstance(x, dict)][0]["not_back"], float)
    m = (R.injury.fillna("") == "") & (R.e_x_gp_cur.fillna(0) == 0) & (R.e_x_susp_last.fillna(0) == 0); a = f(R.assign(e_x_post_ir=0.0)); b = f(R.assign(e_x_post_ir=1.0)); qb = (R.pos == "QB").values
    clean = m.values & np.isclose(a, 0)
    assert clean.any() and np.allclose(b[clean & ~qb], F.NOT_BACK) and np.allclose(b[clean & qb], F.NOT_BACK * F.POST_IR_QB)
    # his games stay on the books until February, and the cut must not wait for that (2026-12-31: he stood at $428 four days after a torn ACL). A game-week tag still prices its own injury
    played = ((R.e_x_gp_cur.fillna(0) > 0) & (R.injury.fillna("") == "") & (R.e_x_susp_last.fillna(0) == 0)).values; tag = R.injury.isin(F.NOT_BACK_SKIP).values
    assert played.any() and np.allclose(b[played & ~qb], F.NOT_BACK) and np.allclose(b[tag], a[tag])
    assert F.CALM_NEWS["e_x_post_ir"] == 0.0        # and it is news, so the limit on moves without news lets it through


def test_post_ir_reads_the_playoff_rosters(tmp_path=None):
    """on reserve in a playoff week, so hurt a round earlier: from the Monday after that round to the next kickoff; not if he already ended the season there"""
    import tempfile
    from pathlib import Path
    from lotg_support import faab_features as X
    d = Path(tempfile.mkdtemp()); r = []
    for g, reg, post in (("A", "ACT", "RES"), ("B", "RES", "RES"), ("C", "ACT", "ACT")):
        r += [dict(gsis_id=g, season=2025, week=18, team="SEA", game_type="REG", status=reg), dict(gsis_id=g, season=2025, week=21, team="SEA", game_type="CON", status=post)]
    pd.DataFrame(r).to_parquet(d / "roster_weekly_2025.parquet")
    q = pd.DataFrame([(g, t) for g in "ABC" for t in ("2026-01-18", "2026-01-19", "2026-08-01", "2026-09-10", "2025-08-01")], columns=["gsis", "date"])
    assert X.post_ir(q, d).reshape(3, 5).tolist() == [[0, 1, 1, 0, 0], [0] * 5, [0] * 5] and X.post_ir(q, d / "none").sum() == 0


def test_the_covid_list_is_not_injured_reserve():
    """status RES with code R59 (2020 and 2021): Alvin Kamara, Keenan Allen and Cooper Kupp in the last week of 2020 were not hurt"""
    import tempfile
    from pathlib import Path
    from lotg_support import faab_features as X
    d = Path(tempfile.mkdtemp()); c = dict(season=2020, week=17, team="NO", game_type="REG")
    pd.DataFrame([dict(c, gsis_id=g, status=s, status_description_abbr=k) for g, s, k in (("A", "RES", "R59"), ("B", "RES", "R01"), ("C", "ACT", "A01"))]
                 + [dict(c, gsis_id=g, week=18, game_type="WC", status="RES", status_description_abbr=k) for g, k in (("C", "R59"),)]).to_parquet(d / "roster_weekly_2020.parquet")
    q = pd.DataFrame(dict(gsis=list("ABC"), date="2021-05-04"))
    assert X.ended_ir(q, d)[0].tolist() == [0, 1, 0] and X.post_ir(q, d).tolist() == [0, 0, 0]


def test_a_second_round_rookie_joins_the_starters():
    """SECOND_ROOK (Cooper Kupp and Robert Woods, May 4, 2021, after the Rams took Tutu Atwell at pick 57)"""
    b = dict(pos="WR", e_x_l0_off_pct=.88, e_x_l0_tgt_share=.23, e_x_draft_comp=1.0, e_x_draft_comp_r1=0.0)
    f = lambda **k: float(F.second_rook(pd.DataFrame([dict(b, **k)]))[0])
    assert f() == 1 and f(e_x_draft_comp_r1=1.0) == 0 and f(pos="RB") == 0 and f(e_x_l0_off_pct=.6) == 0 and f(e_x_l0_tgt_share=.1) == 0
    assert 0 < f(e_x_l0_off_pct=.76) < 1 and 0 < f(e_x_l0_tgt_share=.17) < 1 and f(e_x_l0_off_pct=np.nan) == 0


def test_one_rule_can_only_cut_so_much():
    """(Oliver 2026-12-24, "95% cut from the YPC rule is concerning") RULE_MAX_CUT on every committed row"""
    R = F.load_inputs(); p = F.load_params(); T = [x for x in F.apply_rules(R, p, explain=True) if isinstance(x, dict)][0]
    for k, most in F.RULE_MAX_CUT.items():
        x = np.asarray(T[k], float); assert np.nanmin(x) >= np.log(1 - most) - 1e-9, k
        assert np.exp(np.nanmin(x)) < .55, k       # it still bites


def test_second_year_and_two_way_terms():
    """SOPH_IDLE / SOPH_UP / TWO_WAY_DEEP on every committed row: never more than their size, and only on the players they name"""
    R = F.load_inputs(); p = F.load_params(); T = [x for x in F.apply_rules(R, p, explain=True) if isinstance(x, dict)][0]
    exp_, gp = np.nan_to_num(np.asarray(R["exp"], float)), np.nan_to_num(np.asarray(R["e_x_gp_cur"], float))
    si, tw = np.asarray(T["soph_idle"], float), np.asarray(T["two_way_deep"], float)
    assert si.min() >= np.log(1 - F.SOPH_IDLE) - 1e-9 and tw.min() >= np.log(1 - F.TWO_WAY_DEEP) - 1e-9 and si.max() <= 1e-9 and tw.max() <= 1e-9
    assert (si < -.1).any() and (exp_[si < -1e-9] == 1).all() and (gp[si < -1e-9] < 3).all() and (np.asarray(R["e_x_draft_pick"], float)[si < -1e-9] > 20).sum() + np.isnan(np.asarray(R["e_x_draft_pick"], float)[si < -1e-9]).sum() == (si < -1e-9).sum()
    assert set(R["name"][tw < -1e-9]) <= {"Travis Hunter"} and ((gp[tw < -1e-9] < 2) | R["injury"].fillna("").isin(["IR", "PUP"]).values[tw < -1e-9]).all()      # or on IR late in the season (TWO_WAY_IR)


def test_third_year_slide_and_calendar_terms():
    """THIRD_IDLE, SPIKE_OFF, TE_SLIDE, TE_OFF_HI, CAL_RAMP: only on the players they name, and no step on June 1 or August 1"""
    R = F.load_inputs(); p = F.load_params(); T = [x for x in F.apply_rules(R, p, explain=True) if isinstance(x, dict)][0]
    exp_, gp = np.nan_to_num(np.asarray(R["exp"], float)), np.nan_to_num(np.asarray(R["e_x_gp_cur"], float)); ti = np.asarray(T["third_idle"], float)
    assert ti.min() >= np.log(1 - F.THIRD_IDLE) - 1e-9 and ti.max() <= 1e-9 and (exp_[ti < -1e-9] == 2).all() and (gp[ti < -1e-9] < 3).all() and set(R["pos"][ti < -1e-9]) <= {"RB", "WR"}
    sp = np.asarray(T["spike"], float); late = (exp_ == 2) & (gp == 0) & (np.nan_to_num(np.asarray(R["e_x_draft_pick"], float), nan=260.0) >= 75)
    assert late.any() and sp[late].max() <= F.SPIKE_OFF + 1e-9
    base = R[(R["pos"] == "TE") & (gp == 0)].iloc[[0]]; te = lambda **k: pd.concat([base.assign(**k)], ignore_index=True)
    lap = dict(e_x_ppg_l0=10.91, e_x_ppg_l1=14.08, e_x_draft_pick=34.0, e_x_gp_cur=0.0, exp=2.0)       # Sam LaPorta 2025
    w = lambda **k: float(F.te_slid(te(**dict(lap, **k)))[0])
    assert np.isclose(w(), 1.0) and w(e_x_ppg_l0=13.6, e_x_ppg_l1=18.0) == 0 and w(e_x_ppg_l1=11.0) == 0 and w(e_x_draft_pick=4.0) == 0 and w(e_x_gp_cur=3.0) == 0 and w(e_x_ppg_l0=np.nan) == 0
    # one tight end day by day through a summer: no overnight jump, and the lift is gone for a proven $1,200+ player but not for a rookie picked in the top five
    days = pd.date_range("2025-05-10", "2025-08-25").strftime("%Y-%m-%d"); v = lambda x, **k: np.array([float(F.ready_adjust(np.array([x]), te(date=d, e_x_offseason=1.0 * (d >= "2025-06-01"), e_x_team_games_cur=0.0, **dict(lap, e_x_ppg_l1=10.0, **k)))[0]) for d in days])
    for x in (50.0, 1500.0): assert np.abs(np.diff(np.log(v(x)))).max() < .05, x
    # (since TE_FLAT nobody at $1,500 gets the June lift, so the rookie comparisons are ties)
    j = list(days).index("2025-07-05"); lift = lambda x, **k: v(x, **k)[j] / x
    assert lift(1500.0) < lift(50.0) and lift(1500.0, exp=0.0) <= lift(1500.0, exp=0.0, e_x_draft_pick=4.0) and lift(1500.0) <= lift(1500.0, exp=1.0, e_x_draft_pick=4.0)


def test_job_notes_floors_and_caps():
    def job(V, jobs=None, **kw):
        d = dict(pos="RB", age=23.3, exp=1.0, injury="", date="2021-08-28", e_x_offseason=1.0, e_x_moved_off=0.0, e_x_unsigned=0.0, e_x_dc_rank=np.nan, e_x_draft_pick=62.0,
                 e_x_l0_off_pct=.14, e_x_l0_games=9.0, e_x_ppg_l0=4.5, e_x_vacated=.13, e_x_vet_deal_cap=np.nan, e_x_best_rank_4y=83.0, e_x_team_rank_l0=3.0,
                 e_x_team_games_cur=np.nan, e_x_gp_cur=0.0, e_x_recent_max3=20.0, e_x_cur_off_pct=np.nan, e_x_cur_xfp_pg=np.nan)
        return round(float(F.job_notes(np.array([V]), pd.DataFrame([{**d, **kw}]), jobs)[0]), 6)
    J = F.JOBS
    assert job(70.0) == J["RB_WAITING"] and job(300.0) == 300.0 and job(70.0, e_x_vacated=.05) == 70.0 == job(70.0, e_x_moved_off=1.0) == job(70.0, exp=2.0)
    te = dict(pos="TE", exp=2.0, e_x_draft_pick=50.0, e_x_l0_off_pct=.65, e_x_ppg_l0=7.6, e_x_team_rank_l0=1.0)
    assert job(16.0, **te) == J["TE_THIRD"] and job(16.0, jobs=dict(TE_WORKS=0.0), **{**te, "e_x_l0_off_pct": .45}) == 16.0 and job(16.0, **{**te, "injury": "IR"}) == 16.0
    wr = dict(pos="WR", age=27.3, exp=4.0, date="2026-08-25", e_x_dc_rank=1.0, e_x_l0_off_pct=.68, e_x_ppg_l0=13.2, e_x_vacated=.2, e_x_vet_deal_cap=.076)
    assert job(110.0, **wr) == J["WR_KEPT"] and job(110.0, **{**wr, "e_x_dc_rank": 2.0}) == 110.0 == job(110.0, **{**wr, "e_x_vet_deal_cap": .01})
    past = dict(pos="WR", age=26.0, exp=4.0, date="2026-08-25", e_x_dc_rank=6.0, e_x_l0_off_pct=.1, e_x_ppg_l0=1.1, e_x_vet_deal_cap=.008, e_x_best_rank_4y=107.0)
    assert abs(job(3.0, jobs=dict(BUST=0.0), **past) - J["PICK_PAST"]) < 1e-6 and job(3.0, **{**past, "e_x_best_rank_4y": 20.0}) == 3.0 == job(3.0, jobs=dict(BUST=0.0), **{**past, "e_x_l0_off_pct": .5})
    qb = dict(pos="QB", age=25.3, exp=4.0, date="2025-08-26", e_x_dc_rank=3.0, e_x_l0_off_pct=.33, e_x_l0_games=4.0, e_x_vet_deal_cap=.007, e_x_best_rank_4y=39.0)
    assert abs(job(5.3, jobs=dict(BUST=0.0), **qb) - J["QB_THIRD"]) < 1e-6 and job(5.3, **{**qb, "e_x_dc_rank": 2.0}) == 5.3 == job(5.3, **{**qb, "e_x_best_rank_4y": 14.0})
    new = dict(age=25.2, exp=4.0, date="2023-09-19", e_x_offseason=0.0, e_x_dc_rank=1.0, e_x_l0_off_pct=.25, e_x_vacated=np.nan, e_x_team_games_cur=2.0, e_x_gp_cur=2.0,
               e_x_cur_off_pct=.75, e_x_cur_xfp_pg=14.7)
    assert job(25.0, **new) == J["RB_STARTS"] and job(25.0, **{**new, "e_x_cur_off_pct": .5}) == 25.0 == job(25.0, **{**new, "e_x_team_games_cur": 6.0})
    assert np.isclose(job(25.0, **{**new, "injury": "Out"}), J["RB_STARTS"] * F.RB_STARTS_OUT) and job(25.0, **{**new, "e_x_dc_rank": 2.0}) == 25.0
    star = dict(pos="TE", age=27.9, exp=5.0, date="2020-09-01", e_x_dc_rank=1.0, e_x_l0_off_pct=.91, e_x_ppg_l0=13.8, e_x_ppg_l1=np.nan, e_x_best_rank_4y=3.0, e_x_moved_off=1.0)
    assert job(128.0, **star) == J["TE_PRIME"] and job(128.0, **{**star, "e_x_best_rank_4y": 9.0}) == 128.0 == job(128.0, **{**star, "age": 31.0}) == job(128.0, **{**star, "e_x_dc_rank": 2.0})
    lead = dict(age=27.2, exp=5.0, date="2026-08-27", e_x_dc_rank=1.0, e_x_l0_off_pct=.46, e_x_ppg_l0=8.4, e_x_ppg_l1=16.1, e_x_vacated=.17, e_x_best_rank_4y=14.0)
    assert job(47.0, **lead) == J["RB_AGAIN"] and job(47.0, **{**lead, "e_x_vacated": .02}) == 47.0 == job(47.0, **{**lead, "e_x_ppg_l1": 10.0}) == job(47.0, **{**lead, "e_x_moved_off": 1.0})
    bust = dict(pos="RB", age=27.6, exp=5.0, date="2026-08-27", e_x_dc_rank=6.0, e_x_l0_off_pct=.05, e_x_ppg_l0=1.0, e_x_ppg_l1=3.6, e_x_vet_deal_cap=.004, e_x_best_rank_4y=85.0, e_x_ppg_cur=np.nan)
    assert abs(job(3.0, **bust) - J["BUST"]) < 1e-6 and job(3.0, **{**bust, "e_x_best_rank_4y": 40.0}) == 3.0 == job(3.0, **{**bust, "exp": 2.0}) == job(3.0, **{**bust, "e_x_dc_rank": 1.0})
    assert job(15.0, **bust) == 15.0 == job(15.0, **{**bust, "e_x_ppg_l1": 7.0})
    works = dict(pos="TE", age=27.7, exp=5.0, date="2026-08-20", e_x_dc_rank=1.0, e_x_l0_off_pct=.5, e_x_ppg_l0=11.0, e_x_ppg_l1=10.0, e_x_best_rank_4y=9.0)
    assert job(6.0, **works) == J["TE_WORKS"] and 6.0 < job(6.0, **{**works, "e_x_ppg_l0": 7.6}) < J["TE_WORKS"]
    assert job(6.0, **{**works, "e_x_dc_rank": 2.0}) == 6.0 == job(6.0, **{**works, "age": 31.0}) == job(6.0, **{**works, "e_x_unsigned": 1.0}) == job(6.0, **{**works, "e_x_team_games_cur": 2.0})
    assert job(6.0, **{**works, "e_x_dc_rank": np.nan}) == J["TE_WORKS"] and job(6.0, **{**works, "e_x_dc_rank": np.nan, "e_x_l0_off_pct": .3}) == 6.0
    been = dict(pos="QB", age=26.9, exp=5.0, date="2026-08-20", e_x_dc_rank=3.0, e_x_l0_off_pct=.11, e_x_ppg_l0=np.nan, e_x_ppg_l1=np.nan, e_x_ppg_cur=np.nan, e_x_vet_deal_cap=.03,
                e_x_qb_full_4y=1.0, e_x_best_rank_4y=29.0)
    assert job(1.0, **been) == J["QB_BEEN"] and job(1.0, **{**been, "age": 33.5}) == 1.0 == job(1.0, **{**been, "e_x_dc_rank": 4.0}) == job(1.0, **{**been, "e_x_unsigned": 1.0})
    never = {**been, "e_x_dc_rank": 2.0, "e_x_qb_full_4y": 0.0, "e_x_best_rank_4y": 56.0}
    assert abs(job(3.2, **never) - J["QB_NEVER"]) < 1e-6 and job(3.2, **{**never, "exp": 3.0}) == 3.2 == job(3.2, **{**never, "e_x_best_rank_4y": 38.0}) and job(15.0, **never) == 15.0
    sits = {**been, "e_x_dc_rank": 2.0, "e_x_vet_deal_cap": np.nan, "e_x_ppg_l0": 15.9}
    assert abs(job(52.0, **sits) - J["QB_SITS"]) < 1e-6 and job(20.0, **sits) == 20.0 and job(52.0, **{**sits, "e_x_dc_rank": 1.0}) == 52.0 == job(52.0, **{**sits, "exp": 3.0})
    assert job(900.0, **sits) == 900.0 == job(900.0, **{**sits, "injury": "Out"}) and job(52.0, **{**sits, "injury": "Out"}) == 52.0 and np.isclose(job(90.0, **sits), 90 * F.QB_SITS_MIN)
    assert job(52.0, **{**sits, "e_x_vet_deal_cap": .1}) == 52.0 == job(52.0, **{**sits, "date": "2026-11-10", "e_x_offseason": 0.0, "e_x_team_games_cur": 9.0})
    live = {**bust, "date": "2023-09-12", "e_x_offseason": 0.0, "e_x_team_games_cur": 1.0, "e_x_gp_cur": 1.0, "e_x_ppg_cur": 3.0}
    assert job(1.0, **live) < .2 and job(6.6, **live) == 6.6 and job(1.0, **{**live, "e_x_team_games_cur": 17.0}) == 1.0
    qb = dict(live, pos="QB", e_x_best_rank_4y=75.0)
    assert job(1.0, jobs=dict(QB_NEVER=0.0), **{**qb, "e_x_dc_rank": 2.0}) == 1.0 and job(1.0, **{**qb, "e_x_dc_rank": 3.0}) < .2


def test_vacated_carries_past_kickoff():
    R = pd.DataFrame(dict(e_x_vacated=[.2, np.nan, np.nan], e_x_vacated_on=[.2, .17, np.nan]))
    assert np.array_equal(F.vacated(R), [.2, .17, np.nan], equal_nan=True)
    assert np.array_equal(F.vacated(R[["e_x_vacated"]]), [.2, np.nan, np.nan], equal_nan=True)
    d = dict(pos="RB", age=25.2, exp=4.0, injury="", date="2023-09-08", e_x_moved_off=0.0, e_x_dc_rank=1.0, e_x_recent_max3=25.0, e_x_l0_off_pct=.25, e_x_vacated=np.nan)
    take = lambda **k: round(float(F.preseason_backs(np.array([35.0]), pd.DataFrame([{**d, **k}]))[0]), 6)
    assert take() == 35.0 and abs(take(e_x_vacated_on=.18, e_x_team_games_cur=0.0) - F.RB_TAKE) < 1e-6
    assert 35.0 < take(e_x_vacated_on=.18, e_x_team_games_cur=2.0) < F.RB_TAKE and take(e_x_vacated_on=.18, e_x_team_games_cur=4.0) == 35.0


def test_rookie_year_floors_and_caps():
    """what a finished rookie year says (see ROOK_POOR): every named case at full size, and off outside its players and dates"""
    q = dict(date="2026-02-10", injury="", exp=1.0, e_x_team_games_cur=np.nan, e_x_unsigned=0.0, e_x_moved_off=0.0, e_x_dc_rank=np.nan, e_x_draft_pick=60.0, e_x_ppg_l1=np.nan, e_x_ppg_l0=10.0, e_x_l0_games=17.0,
             e_x_l0_off_pct=.7, e_x_l0_ryoe=np.nan, e_x_gp_cur=0.0, e_x_ppg_cur=np.nan, e_x_cur_off_pct=np.nan, e_x_cur_ryoe=np.nan)
    f = lambda v, **k: F.rookie_year(np.array([float(v)]), pd.DataFrame([dict(q, **k)]))[0]
    moore = dict(pos="WR", e_x_ppg_l0=3.1, e_x_l0_off_pct=.29, e_x_draft_pick=54.0)
    assert np.isclose(f(300, **moore), 300 * (1 - F.ROOK_POOR) * (1 - F.ROOK_POOR2)) and np.isclose(f(300, **dict(moore, e_x_ppg_l0=5.0)), 300 * (1 - F.ROOK_POOR)) and np.isclose(f(300, **dict(moore, e_x_ppg_l0=8.0)), 300)
    for k in (dict(e_x_draft_pick=np.nan), dict(e_x_ppg_l1=4.0), dict(exp=2.0), dict(e_x_team_games_cur=3.0), dict(e_x_l0_games=6.0), dict(exp=0.0, date="2025-07-01")): assert np.isclose(f(300, **dict(moore, **k)), 300), k
    live = dict(moore, exp=0.0, e_x_team_games_cur=15.0, e_x_gp_cur=15.0, e_x_ppg_cur=3.1, e_x_ppg_l0=np.nan, e_x_l0_games=np.nan)      # the same season while it runs: in from November to Christmas
    v = [f(300, **dict(live, date=d)) for d in pd.date_range("2025-10-25", "2025-12-31").strftime("%Y-%m-%d")]
    assert np.isclose(v[0], 300) and np.isclose(v[-1], f(300, **moore)) and np.abs(np.diff(np.log(v))).max() < .05
    hooker = dict(pos="QB", e_x_draft_pick=79.0, e_x_l0_games=0.0, e_x_ppg_l0=np.nan, e_x_l0_off_pct=np.nan)
    assert np.isclose(f(138, **hooker), F.ROOK_QB_NONE) and np.isclose(f(138, **dict(hooker, e_x_draft_pick=20.0)), 138) and np.isclose(f(138, **dict(hooker, e_x_dc_rank=1.0)), 138) and np.isclose(f(4, **hooker), 4)
    te = dict(pos="TE", e_x_ppg_l0=11.65, e_x_l0_off_pct=.76, e_x_draft_pick=67.0)                                                 # Harold Fannin Jr.
    assert np.isclose(f(43, **te), F.ROOK_TE_ON) and np.isclose(f(900, **te), 900) and np.isclose(f(43, **dict(te, e_x_ppg_l0=7.5)), 43) and np.isclose(f(43, **dict(te, e_x_unsigned=1.0)), 43)
    qb = dict(pos="QB", e_x_draft_pick=12.0, e_x_ppg_l0=18.7)                                                                     # Bo Nix; Tyler Shough
    assert np.isclose(f(438, **qb), F.ROOK_QB_ON + F.ROOK_QB_UP) and np.isclose(f(58, **dict(qb, e_x_draft_pick=40.0, e_x_ppg_l0=14.5, e_x_l0_games=11.0)), F.ROOK_QB_ON) and np.isclose(f(58, **dict(qb, e_x_dc_rank=2.0)), 58)
    rb = dict(pos="RB", e_x_draft_pick=84.0, e_x_l0_off_pct=.43, e_x_ppg_l0=17.3, e_x_l0_games=12.0, e_x_l0_ryoe=3.8)              # De'Von Achane; Tyrone Tracy Jr.; Kimani Vidal; Kaleb Johnson
    assert np.isclose(f(626, **rb), F.ROOK_RB_UP) and np.isclose(f(90, **dict(rb, e_x_l0_off_pct=.55, e_x_ppg_l0=10.5, e_x_l0_ryoe=.2)), F.ROOK_RB_ON) and np.isclose(f(3, **dict(rb, e_x_draft_pick=181.0, e_x_l0_off_pct=.28, e_x_ppg_l0=3.6, e_x_l0_ryoe=np.nan)), F.ROOK_RB_ROT)
    poor = dict(rb, e_x_l0_off_pct=.1, e_x_ppg_l0=2.0, e_x_l0_ryoe=-.8)
    assert np.isclose(f(100, **poor), 100 * (1 - F.ROOK_RB_POOR)) and np.isclose(f(100, **dict(poor, e_x_l0_ryoe=.5)), 100) and np.isclose(f(15, **poor), 15)


def test_summer_roles_floors_and_caps():
    """Nico Collins 2023, Javonte Williams 2025, Sam LaPorta 2026, Jaret Patterson 2024, Justin Fields 2024 (see WR_NEXT)"""
    q = dict(date="2025-07-08", injury="", age=24.4, exp=2.0, e_x_team_games_cur=0.0, e_x_unsigned=0.0, e_x_ppg_l0=9.71, e_x_ppg_l1=5.97, e_x_l0_off_pct=.72, e_x_l0_tgt_share=.19, e_x_l0_yprr=1.84,
             e_x_l0_games=10.0, e_x_best_rank_4y=77.0, e_x_draft_pick=89.0, e_x_moved_off=0.0, e_x_dc_rank=np.nan, e_x_vacated=0.0, e_x_vet_deal_cap=np.nan)
    f = lambda v, **k: F.summer_roles(np.array([float(v)]), pd.DataFrame([dict(q, **k)]))[0]
    assert np.isclose(f(10, pos="WR"), F.WR_NEXT) and np.isclose(f(500, pos="WR"), 500) and np.isnan(f(np.nan, pos="WR"))
    for k in (dict(age=27.0), dict(e_x_l0_tgt_share=.12), dict(injury="IR"), dict(date="2025-01-10"), dict(e_x_team_games_cur=9.0)): assert np.isclose(f(10, pos="WR", **k), 10), k
    b = dict(pos="RB", age=25.3, exp=4.0, e_x_moved_off=1.0, e_x_dc_rank=1.0, e_x_vacated=.16, e_x_ppg_l1=11.2, e_x_l0_games=17.0, e_x_best_rank_4y=17.0, e_x_draft_pick=35.0)
    assert np.isclose(f(19, **b), F.RB_OPEN) and np.isclose(f(19, **dict(b, e_x_dc_rank=2.0)), 19) and np.isclose(f(19, **dict(b, e_x_vacated=.05)), 19)
    te = dict(pos="TE", age=25.6, exp=3.0, e_x_best_rank_4y=1.0, e_x_ppg_l0=11.88, e_x_l0_off_pct=.91)
    assert np.isclose(f(80, **te), F.TE_STAR) and np.isclose(f(80, **dict(te, e_x_best_rank_4y=9.0)), 80)
    out = dict(pos="RB", exp=3.0, e_x_l0_games=0.0, e_x_best_rank_4y=74.0, e_x_draft_pick=np.nan, e_x_vet_deal_cap=0.0, e_x_ppg_l0=np.nan, e_x_ppg_l1=np.nan)
    assert np.isclose(f(37, **out), F.RB_DONE) and np.isclose(f(37, **dict(out, exp=2.0)), 37) and np.isclose(f(37, **dict(out, e_x_best_rank_4y=20.0)), 37) and np.isclose(f(1, **out), 1)
    third = dict(pos="QB", exp=3.0, e_x_l0_games=0.0, e_x_l0_off_pct=np.nan, e_x_best_rank_4y=67.0, e_x_dc_rank=4.0, e_x_vet_deal_cap=0.0)       # Hendon Hooker 2026
    assert np.isclose(f(13, **third), F.QB_NEVER) and np.isclose(f(13, **dict(third, exp=1.0)), F.QB_SAT) and np.isclose(f(13, **dict(third, e_x_dc_rank=1.0)), 13) and np.isclose(f(13, **dict(third, e_x_best_rank_4y=30.0)), 13)
    deep = dict(pos="RB", exp=4.0, e_x_l0_games=17.0, e_x_l0_off_pct=.22, e_x_ppg_l0=3.59, e_x_best_rank_4y=66.0, e_x_dc_rank=4.0, e_x_draft_pick=88.0, e_x_vet_deal_cap=0.0)       # Trey Sermon 2025
    assert np.isclose(f(8, **deep), F.RB_FOURTH) and np.isclose(f(8, **dict(deep, e_x_dc_rank=2.0)), 8) and np.isclose(f(8, **dict(deep, e_x_ppg_l0=8.0)), 8) and np.isclose(f(8, **dict(deep, exp=2.0)), 8)
    idle = dict(pos="TE", exp=5.0, e_x_l0_games=0.0, e_x_best_rank_4y=99.0, e_x_draft_pick=118.0, e_x_vet_deal_cap=0.0)       # Albert Okwuegbunam 2026
    assert np.isclose(f(8, **idle), F.WRTE_DONE) and np.isclose(f(8, **dict(idle, exp=2.0)), 8) and np.isclose(f(8, **dict(idle, e_x_l0_games=10.0)), 8) and np.isclose(f(8, **dict(idle, e_x_draft_pick=12.0)), 8) and np.isclose(f(8, **dict(idle, e_x_best_rank_4y=30.0)), 8)
    young = dict(pos="TE", age=24.9, exp=4.0, e_x_draft_pick=4.0, e_x_best_rank_4y=6.0, e_x_ppg_l0=7.7, e_x_l0_off_pct=.7)       # Kyle Pitts Sr. 2025
    assert np.isclose(f(25, **young), F.TE_YOUNG) and np.isclose(f(200, **young), 200)
    for k in (dict(age=27.0), dict(e_x_draft_pick=40.0), dict(e_x_best_rank_4y=10.0), dict(e_x_dc_rank=2.0), dict(exp=1.0), dict(injury="IR")): assert np.isclose(f(25, **dict(young, **k)), 25), k
    spare = dict(pos="QB", age=28.2, exp=4.0, e_x_dc_rank=2.0, e_x_best_rank_4y=28.0, e_x_l0_games=6.0, e_x_l0_off_pct=.285, e_x_vet_deal_cap=.013)       # Kenny Pickett 2026
    assert np.isclose(f(.7, **spare), F.QB2_PAST) and np.isclose(f(9, **spare), 9) and np.isclose(f(.7, **dict(spare, e_x_dc_rank=3.0)), .7) and np.isclose(f(.7, **dict(spare, age=33.0)), .7)
    past = dict(pos="RB", age=27.3, exp=4.0, e_x_dc_rank=3.0, e_x_best_rank_4y=26.0, e_x_l0_games=0.0, e_x_ppg_l0=np.nan, e_x_ppg_l1=np.nan, e_x_draft_pick=194.0, e_x_vet_deal_cap=.009)       # Elijah Mitchell 2025
    assert np.isclose(f(1.7, **past), F.RB_PAST) and np.isclose(f(1.7, **dict(past, e_x_dc_rank=4.0)), F.RB_PAST * 2 / 3) and np.isclose(f(1.7, **dict(past, e_x_dc_rank=np.nan)), 1.7) and np.isclose(f(1.7, **dict(past, age=30.5)), 1.7) and np.isclose(f(1.7, **dict(past, e_x_best_rank_4y=45.0)), 1.7)
    early = dict(deep, e_x_dc_rank=np.nan)       # Trey Sermon in June 2025, before the charts
    assert np.isclose(f(8, **early), F.RB_FOURTH) and np.isclose(f(8, **dict(early, e_x_l0_off_pct=.5)), 8) and np.isclose(f(40, **early), 40)
    y2 = dict(exp=1.0, e_x_ppg_l1=np.nan, e_x_best_rank_4y=40.0)       # second-year players (columns c57 and c58)
    shough = dict(y2, pos="QB", age=26.8, e_x_draft_pick=40.0, e_x_dc_rank=1.0, e_x_l0_games=11.0, e_x_ppg_l0=14.5, e_x_l0_off_pct=.83)
    assert np.isclose(f(26, **shough), F.QB_YOUNG_JOB)
    for k in (dict(e_x_dc_rank=2.0), dict(e_x_ppg_l0=10.0), dict(e_x_draft_pick=150.0), dict(exp=2.0)): assert f(26, **dict(shough, **k)) < 27, k
    brown = dict(y2, pos="RB", e_x_draft_pick=163.0, e_x_l0_games=11.0, e_x_ppg_l0=4.86, e_x_vacated=.093, e_x_l0_ryoe=.9)
    assert np.isclose(f(10, **brown), F.RB_NEXT_JOB)
    for k in (dict(e_x_l0_ryoe=-.6), dict(e_x_vacated=0.0), dict(e_x_dc_rank=2.0), dict(e_x_moved_off=1.0)): assert np.isclose(f(10, **dict(brown, **k)), 10), k
    etienne = dict(pos="RB", age=24.6, exp=2.0, e_x_draft_pick=25.0, e_x_dc_rank=1.0, e_x_ppg_l0=12.06, e_x_l0_off_pct=.59, e_x_l0_ryoe=.6, e_x_l0_games=17.0, e_x_best_rank_4y=17.0)       # Travis Etienne Jr. 2023
    assert np.isclose(f(211, **etienne), F.RB_LEAD_Y) and np.isclose(f(700, **etienne), 700)
    for k in (dict(e_x_dc_rank=2.0), dict(e_x_l0_off_pct=.45), dict(age=26.5), dict(e_x_l0_ryoe=-.3), dict(e_x_moved_off=1.0), dict(injury="IR")): assert np.isclose(f(211, **dict(etienne, **k)), 211), k
    collins = dict(y2, pos="WR", e_x_draft_pick=89.0, e_x_l0_games=14.0, e_x_ppg_l0=6.0, e_x_l0_off_pct=.61, e_x_l0_tgt_share=.13)
    assert np.isclose(f(5, **collins), F.WRTE_STARTED) and np.isclose(f(5, **dict(collins, e_x_l0_off_pct=.4)), 5) and np.isclose(f(5, **dict(collins, exp=2.0)), 5)
    etienne = dict(y2, pos="RB", e_x_draft_pick=25.0, e_x_l0_games=0.0, e_x_ppg_l0=np.nan)
    assert np.isclose(f(168, **etienne), F.RB_R1_BACK) and np.isclose(f(168, **dict(etienne, injury="IR")), 168) and np.isclose(f(168, **dict(etienne, e_x_draft_pick=88.0)), 168)
    milroe = dict(y2, pos="QB", e_x_draft_pick=92.0, e_x_l0_games=0.0, e_x_l0_off_pct=np.nan, e_x_dc_rank=2.0, e_x_ppg_l0=np.nan)
    assert np.isclose(f(24, **milroe), F.QB_SAT) and np.isclose(f(24, **dict(milroe, e_x_dc_rank=1.0)), 24) and np.isclose(f(24, **dict(milroe, e_x_draft_pick=26.0)), 24) and np.isclose(f(24, **dict(milroe, e_x_l0_games=1.0, e_x_l0_off_pct=1.0)), 24)
    fill = dict(pos="QB", date="2023-12-07", exp=0.0, e_x_draft_pick=135.0, e_x_gp_cur=6.0, e_x_ppg_cur=9.1, e_x_team_games_cur=12.0, e_x_dc_rank=1.0)       # Aidan O'Connell 2023
    assert np.isclose(f(80, **fill), F.QB_FILL_IN) and np.isclose(f(80, **dict(fill, e_x_ppg_cur=15.0)), 80) and np.isclose(f(80, **dict(fill, e_x_draft_pick=10.0)), 80)
    qb = dict(pos="QB", e_x_moved_off=1.0, e_x_vacated=-.03, e_x_best_rank_4y=6.0)
    assert np.isclose(f(1009, **qb), F.QB_CROWD) and np.isclose(f(1009, **dict(qb, e_x_vacated=.2)), 1009) and np.isclose(f(1009, **dict(qb, e_x_dc_rank=1.0)), 1009) and np.isclose(f(1009, **dict(qb, e_x_vet_deal_cap=.1)), 1009)
    assert np.isclose(f(361, **dict(qb, exp=6.0)), 361)       # Carson Wentz 2022, traded for to start


def test_a_new_team_counts_at_once_in_the_winter_stages():
    """the roll-over blend and the winter smoothing hold a stat change back, not a signing (Isaiah Likely, 2026-03-09)"""
    d = ["2026-01-25", "2026-03-03", "2026-03-09", "2026-03-10"]
    R = pd.DataFrame(dict(sid="1", date=pd.to_datetime(d), e_x_moved_off=[0.0, 0.0, 1.0, 1.0])); V = np.array([3.0, 3.0, 190.0, 190.0])
    new, old = F.winter_smooth(F.roll_ramp(V, R), R), F.winter_smooth(F.roll_ramp(V, R.assign(e_x_moved_off=0.0)), R.assign(e_x_moved_off=0.0))
    assert np.isclose(new[2], 190) and old[2] < 150


def test_vacated_role_counts_a_retired_player_as_gone():
    """Drew Brees stayed on the 2021 list as retired: his share of the offense is open"""
    import tempfile
    from lotg_support import faab_features as X
    ep = [dict(season=2020, game_id=f"g{g}", player_id=q, posteam="NO", total_fantasy_points_exp=x, total_fantasy_points_exp_team=100.0) for q, x in (("brees", 20.0), ("winston", 1.0)) for g in range(8)]
    ro = lambda y, st: [dict(season=y, week=1, team="NO", position="QB", gsis_id=q, game_type="REG", status=st if q == "brees" else "ACT", draft_number=1.0, rookie_year=2010) for q in ("brees", "winston")]
    got = {}; teams, X.RT = X.RT, None               # not the real teams, if another test has loaded them
    try:
        for st in ("ACT", "RET"):
            with tempfile.TemporaryDirectory() as c:
                pd.DataFrame(ep).to_parquet(Path(c) / "ep_weekly_2020.parquet")
                for y, t in ((2020, "ACT"), (2021, st)): pd.DataFrame(ro(y, t)).to_parquet(Path(c) / f"roster_weekly_{y}.parquet")
                got[st] = X.vacated_role(pd.DataFrame(dict(gsis=["winston"], pos=["QB"], date=["2021-08-28"])), c)[0]
    finally:
        X.RT = teams
    assert np.isclose(got["RET"], .20) and np.isclose(got["ACT"], 0)


def test_lead_wr_floor_needs_a_proven_durable_number_one():
    """a floor for a years-long #1 receiver on a bad offense (Terry McLaurin); each condition alone takes it away"""
    b = dict(pos="WR", age=27.0, injury="", e_x_l0_tgt_share=.22, e_x_l0_off_pct=.9, e_x_ppg_l0=12.5, e_x_ppg_l1=13.0, e_x_big_games=46.0, e_x_inj_rate_2y=.05,
             e_x_tnow_implied_l0=20.0, e_x_team_games_cur=0.0, e_x_ppg_cur=np.nan, e_x_draft_pick=76.0)
    rows = [b, dict(b, e_x_team_games_cur=9.0, e_x_ppg_cur=11.0), dict(b, pos="RB"), dict(b, age=31.0), dict(b, injury="IR"), dict(b, e_x_l0_tgt_share=.16),
            dict(b, e_x_l0_off_pct=.7), dict(b, e_x_ppg_l0=9.0), dict(b, e_x_ppg_l1=np.nan), dict(b, e_x_big_games=25.0), dict(b, e_x_inj_rate_2y=.4),
            dict(b, e_x_tnow_implied_l0=24.0), dict(b, e_x_team_games_cur=9.0, e_x_ppg_cur=6.0)]
    out = F.lead_wr(np.full(len(rows), 60.0), pd.DataFrame(rows))
    assert np.allclose(out, [F.LEAD_WR] * 2 + [60.0] * 11)
    assert F.lead_wr(np.full(len(rows), 900.0), pd.DataFrame(rows)).tolist() == [900.0] * len(rows)      # a floor, never a cut
    one = lambda **k: F.lead_wr(np.array([60.0]), pd.DataFrame([dict(b, **k)]))[0]
    assert np.isclose(one(e_x_draft_pick=np.nan), F.LEAD_WR * F.LEAD_WR_LATE)                            # undrafted (Jakobi Meyers)
    assert one(e_x_team_games_cur=9.0, e_x_ppg_cur=10.6, e_x_ppg_l0=15.8) == 60                         # far below last season (Michael Pittman Jr. 2024)
    hurt = dict(e_x_ppg_l0=np.nan, e_x_ppg_l1=14.8, e_x_inj_rate_2y=.26)
    assert np.isclose(one(age=26.2, **hurt), F.LEAD_WR) and one(age=29.0, **hurt) == 60                  # one lost year is forgiven young (Garrett Wilson 2026)
    half = F.lead_wr(np.array([60.0]), pd.DataFrame([dict(b, e_x_ppg_l0=10.95)]))[0]
    assert 60 < half < F.LEAD_WR                                                                         # the conditions ramp


def test_floor_call_reads_the_lowest_day():
    """Terry McLaurin's call covers every row from the startup draft to his trade, and one low day fails it"""
    a, z, name, lo, label = LC.FLOOR_CALLS[0]
    R = pd.DataFrame({"name": name, "date": pd.to_datetime(["2020-09-08", a, "2022-10-11", z, "2024-10-17"])})
    miss = lambda v: dict(LC.row_calls(R, np.array(v, dtype=float)))[label]
    assert miss([5, 400, 360, 500, 5]) == 0 and miss([5, 400, 60, 500, 5]) > 1
    R0 = F.load_inputs(); d = pd.to_datetime(R0.date)
    assert ((R0.name == name) & (d >= a) & (d <= z)).sum() >= 10


def test_early_exit_dock_fades_within_days():
    """a player who left his last game early is docked right after it, and no longer once twelve days bring no tag"""
    R0 = F.load_inputs(); p = F.load_params()
    i = int(np.where((R0.pos == "WR") & (R0.V_raw > 800) & (R0.injury.fillna("") == ""))[0][0])
    R = pd.concat([R0.iloc[[i]]] * 5, ignore_index=True)
    R["e_x_last_opp_ratio"] = [0.0, 0.0, 0.0, 0.0, 1.0]; R["e_x_last_opp_days"] = [0.0, sum(F.EXIT_DAYS) / 2, F.EXIT_DAYS[1], 40.0, 0.0]; R["e_x_last_snap_ratio"] = np.nan; R["age"] = 25.0
    t = F.apply_rules(R, p, explain=True)
    d = next(np.asarray(x["exit_early"]) for x in t if isinstance(x, dict) and "exit_early" in x)
    assert d[0] == F.EXIT and np.isclose(d[1], F.EXIT / 2) and not d[2:].any()
    R["e_x_last_opp_ratio"] = [F.EXIT_R - .06, F.EXIT_R, F.EXIT_R + .06, np.nan, 1.0]; R["e_x_last_opp_days"] = 0.0      # a ramp around EXIT_R, not a step
    t = F.apply_rules(R, p, explain=True)
    d = next(np.asarray(x["exit_early"]) for x in t if isinstance(x, dict) and "exit_early" in x)
    assert d[0] == F.EXIT and np.isclose(d[1], F.EXIT / 2) and not d[2:].any()


def test_early_exit_reads_snaps_and_age():
    """few touches on a full day's snaps is a quiet game, not an early exit (Dallas Goedert, Nov 2020); an old back pays more (Josh Jacobs)"""
    R0 = F.load_inputs(); p = F.load_params()
    i = int(np.where((R0.pos == "RB") & (R0.V_raw > 800) & (R0.injury.fillna("") == ""))[0][0])
    R = pd.concat([R0.iloc[[i]]] * 5, ignore_index=True); R["e_x_last_opp_ratio"] = 0.1; R["e_x_last_opp_days"] = 0.0; R["e_x_ppg_cur"] = 15.0
    R["age"] = [26.0, 26.0, 26.0, 29.0, 23.0]; R["e_x_last_snap_ratio"] = [0.3, 0.9, sum(F.EXIT_SNAP) / 2, 0.3, 0.3]
    d = next(np.asarray(x["exit_early"]) for x in F.apply_rules(R, p, explain=True) if isinstance(x, dict) and "exit_early" in x)
    assert np.allclose(d, [F.EXIT, 0, F.EXIT / 2, F.EXIT * F.EXIT_OLD, F.EXIT * F.EXIT_YOUNG])      # a young starter hardly pays (Travis Etienne Jr.)


def _games(pts, V, **more):
    """one player's daily rows: two a game (the day before it counts, the day it does)"""
    n = len(pts); gp = np.arange(4, 4 + n, dtype=float); tot = 40.0 + np.cumsum(pts)
    R = pd.DataFrame(dict(sid="1", date=pd.date_range("2025-10-01", periods=n), injury="", e_x_gp_cur=gp, e_x_ppg_cur=tot / gp, e_x_ppg_l0=10.0,
                          e_x_l0_games=16.0, e_x_dc_team=1.0, e_x_dc_rank=1.0))
    for k, v in more.items(): R[k] = v
    return F.game_guard(np.array(V, dtype=float), R)


def test_game_guard_holds_a_price_that_moves_against_the_game():
    """(Oliver 2026-12-26) no fall after a good game, no rise after a bad one, unless there is news"""
    assert np.allclose(_games([10, 25], [500, 400]), [500, 500])                     # a good game: the fall is held
    assert np.allclose(_games([10, 2], [500, 700]), [500, 500])                      # a bad one: the rise is held
    assert np.allclose(_games([10, 25], [500, 700]), [500, 700])                     # moves the game explains go through
    assert np.allclose(_games([10, 10], [500, 400]), [500, 400])                     # so does a normal game
    assert np.allclose(_games([10, 25, 10], [500, 400, 400]), [500, 500, 400])       # let go when his next game counts
    assert np.allclose(_games([10, 25], [500, 400], injury=["", "Out"]), [500, 400])         # news: he is hurt
    assert np.allclose(_games([10, 25], [500, 400], e_x_dc_rank=[1.0, 2.0]), [500, 400])     # news: he lost the job
    assert np.allclose(_games([10, 25], [50, 30]), [50, 30])                         # a bit player is left to the other rules (a back, receiver or tight end after a big game is not: GAME_LOW_BIG)


def test_game_guard_reads_rookies_missing_averages_and_the_days_between_games():
    """(2026-12-28, twenty-sixth round) GAME_FIRST, GAME_REST, GAME_NEWS"""
    n = 6; d = pd.date_range("2025-09-15", periods=n); gp = [1.0] + [2.0] * (n - 1)
    def run(V, second, **k):
        R = pd.DataFrame(dict(sid="1", date=d, injury="", e_x_gp_cur=gp, e_x_ppg_cur=[15.0] + [(15.0 + second) / 2] * (n - 1), e_x_ppg_l0=np.nan, e_x_l0_games=np.nan, e_x_dc_team=1.0, e_x_dc_rank=2.0))
        for a, b in k.items(): R[a] = b
        return F.game_guard(np.array(V, float), R)
    assert np.allclose(run([500] + [900] * 5, 2.0), 500)                                                  # a rookie's bad second game (Jayden Daniels, Mac Jones)
    assert np.allclose(run([300] + [1000] * 5, 6.0, e_x_l0_games=7.0), 300)                                # no average on file is not an average of nothing (Deebo Samuel Sr. 2021)
    assert np.allclose(run([500, 500, 500, 900, 900, 900], 2.0), 500)                                     # a rule that moves days later (Cooper Kupp, January 2025)
    assert np.allclose(run([500, 500, 500, 200, 200, 200], 30.0), 500)                                    # and after a good game (Javonte Williams 2025)
    assert np.allclose(run([500, 500, 500, 900, 900, 900], 2.0, e_x_dc_rank=[2, 2, 2, 4, 4, 4.0]), 500)     # a demotion frees no rise (Marvin Harrison Jr., January 2026)
    assert np.allclose(run([500, 500, 500, 900, 900, 900], 2.0, e_x_dc_rank=[2, 2, 2, 1, 1, 1.0])[3:], 900)    # a promotion does


def test_game_guard_watches_the_morning_after_and_lets_go():
    """(2026-12-26, ninth round) GAME_GUARD_DAY, TAG_LIFTED, GAME_FADE"""
    def run(vals, days, **k):
        n = len(vals); R = pd.DataFrame(dict(dict(sid=["1"] * n, date=pd.to_datetime(days), injury=[""] * n, e_x_gp_cur=[10.0] * n, e_x_ppg_cur=[12.0] * n, e_x_ppg_l0=[12.0] * n, e_x_l0_games=[16.0] * n,
                                             e_x_team_games_cur=[14.0] * n, e_x_lg_n=[10.0] * n, e_x_lg_days=[6.0] * n, e_x_lg_pts=[12.0] * n), **k))
        return F.game_guard(np.array(vals, dtype=float), R)
    lg = dict(e_x_lg_n=[10.0, 11.0], e_x_lg_days=[6.0, 0.0], e_x_lg_pts=[12.0, 0.0])
    assert np.allclose(run([1177, 1511], ["2025-12-28", "2025-12-29"], **lg), [1177, 1177])                      # Marvin Harrison Jr.: scoreless, his season line comes a day later
    assert np.allclose(run([1177, 1511], ["2026-01-11", "2026-01-12"], **lg), [1177, 1511])                      # a playoff game does not count
    assert np.allclose(run([420, 300], ["2026-11-20", "2026-11-21"], injury=["Out", ""]), [420, 420])            # cleared to play
    assert np.allclose(run([420, 300], ["2026-11-20", "2026-11-21"], injury=["Out", ""], e_x_dc_rank=[1.0, 2.0]), [420, 300])
    assert np.allclose(run([420, 300], ["2027-01-20", "2027-01-21"], injury=["Out", ""]), [420, 300])            # the season is over
    d = pd.date_range("2025-12-28", periods=60).strftime("%Y-%m-%d").tolist(); n = len(d)
    out = run([1177] + [1511] * (n - 1), d, e_x_lg_n=[10.0] + [11.0] * (n - 1), e_x_lg_days=[6.0] + list(range(n - 1)), e_x_lg_pts=[12.0] + [0.0] * (n - 1))
    assert np.allclose(out[1:14], 1177) and 1177 < out[25] < 1511 and np.isclose(out[50], 1511)                  # let go with no next game


def test_team_games_count_on_the_day_the_stats_do():
    """a Thursday game must not make its players look like men who missed one until Tuesday (2026-12-26)"""
    from lotg_support import faab_features as X
    got = X.stats_known(["2026-10-22", "2026-10-25", "2026-10-26"], 2026)            # Thursday, Sunday, Monday of one week
    assert set(got) == {pd.Timestamp("2026-10-27")}


def test_year3_draft_price_fades_by_games_played():
    """(Oliver 2026-12-25) nothing is lost before year 3 starts, all of it is gone after YEAR3_GAMES games; it takes production"""
    try: from lotg_support import faab_formula as FM
    except ImportError: return      # sklearn missing outside the FAAB jobs (build.yml, the health email); the FAAB smoke test runs it
    n = FM.YEAR3_GAMES
    d = pd.DataFrame(dict(st=[2, 2, 2, 1, 2, 2], pos=["WR", "WR", "WR", "WR", "WR", "RB"], c_gp=[np.nan, n / 2, n, np.nan, np.nan, np.nan], c_ppg=[np.nan, 14.0, 14.0, np.nan, np.nan, np.nan],
                          n_gp_l0=16.0, n_ppg_l0=[14.0, 14.0, 14.0, 14.0, 5.0, 14.0], n_gp_l1=16.0, n_ppg_l1=8.0))
    assert np.allclose(FM.Formula.year3(d), [1, .5, 0, 0, 0, FM.YEAR3_RB])


def test_review_calls_all_pass_and_open_ones_are_listed():
    """Oliver's price-review calls: every one in REVIEW_CALLS has a row and passes, and none sits in both lists"""
    R = F.load_inputs(); at = LC._row_value(R, np.ones(len(R)))
    new = [(d, n) for d, n, *_ in LC.REVIEW_CALLS if at(d, n) is None]          # a call added since the last rebuild is not in the inputs yet: it must be in the dated history
    if new:
        H = pd.read_csv(F.DATA / "history.csv", dtype={"sid": str}); H = set(zip(H.sid, H.date)); sid = dict(zip(R.name, R.sid.astype(str)))
        assert all((sid.get(n), d) in H for d, n in new), new
    assert not {(d, n) for d, n, *_ in LC.REVIEW_CALLS} & {(d, n) for d, n, *_ in LC.REVIEW_OPEN}


def test_cancer_list_is_dated_and_sourced():
    """a dated public list, not a name pin: every row has a source and the lift starts on its day"""
    from lotg_support import faab_pipeline as P
    L = pd.read_csv(F.DATA / "cancer_comebacks.csv")
    assert L.source.astype(str).str.startswith("http").all() and L.gsis_id.is_unique
    r = L.iloc[0]; day = np.datetime64(r.start)
    assert list(P.came_back([r.gsis_id, r.gsis_id, "x"], np.array([day - 1, day, day]), L)) == [0, 1, 0]


def test_the_end_of_the_roster_is_on_a_steeper_scale():
    """(Oliver 2026-12-26, unowned players) prices under EDGE_LINE shrink, keep their order and never jump; a passer nobody would start shrinks again, unless he just stepped in"""
    v = np.arange(0, 130, .5); n = len(v)
    b = dict(sid="1", date=pd.Timestamp("2025-11-11"), injury="", age=26.0, exp=3.0, e_x_l0_games=15.0, e_x_ppg_l0=6.0, e_x_draft_pick=120.0, e_x_dc_rank=2.0, e_x_lg_exp=2.0, e_x_lg_pts=0.0, e_x_lg_xfp=0.0, e_x_lg_days=2.0)
    f = lambda **k: F.low_curve(v, pd.DataFrame({**b, **k}, index=range(n)))
    wr, qb, spot = f(pos="WR"), f(pos="QB"), f(pos="QB", e_x_lg_pts=18.0, e_x_lg_xfp=16.0)
    for x in (wr, qb, spot): assert (np.diff(x) > 0).all() and np.diff(x).max() < 1.5 and (x <= v).all() and np.allclose(x[v <= F.EDGE_LOW], v[v <= F.EDGE_LOW])
    assert np.allclose(wr[v >= F.EDGE_LINE], v[v >= F.EDGE_LINE]) and wr[v == 15][0] < 10
    assert (qb < spot + 1e-9).all() and qb[v == 40][0] < 20 < spot[v == 40][0]
    dell = f(pos="WR", e_x_l0_games=0.0, e_x_gp_since_inj=4.0, e_x_ppg_since_inj=10.0); assert dell[v == 25][0] > 23
    young = f(pos="QB", e_x_draft_pick=4.0, exp=2.0, e_x_dc_rank=1.0); assert young[v == 25][0] > 22


def test_a_paid_receiver_and_a_quarterback_who_lost_his_first_season():
    """WR_PAID (Alec Pierce 2026), QB_LOST_HOLD (J.J. McCarthy 2024), QB_NOW_SPOT (Sam Darnold 2024), RB_CHEAP_ONCE (Ezekiel Elliott 2023, Zack Moss 2024)"""
    b = dict(sid="1", pos="WR", date=pd.Timestamp("2026-06-01"), injury="", age=26.1, exp=4.0, e_x_l0_tgt_share=.174, e_x_dc_rank=1.0, e_x_ppg_l0=12.2, e_x_ppg_l1=10.1, e_x_l0_games=15.0, e_x_team_games_cur=np.nan,
             e_x_gp_cur=0.0, e_x_draft_pick=53.0, e_x_moved_off=0.0, e_x_vet_deal_cap=.095, e_x_deal_left=3.0, e_x_contract_left=3.0, e_x_best_rank_4y=28.0, e_x_unsigned=0.0, e_x_l0_off_pct=.7, e_x_big_games=0.0)
    f = lambda v, **k: float(F.preseason_vets(np.array([v]), pd.DataFrame([dict(b, **k)]))[0])
    assert np.isclose(f(120.0), F.WR_PAID - F.WR_PAID_SOFT * (F.WR_PAID - 120)) and f(240.0) > f(120.0) and f(120.0, e_x_vet_deal_cap=.085) == f(120.0, e_x_deal_left=1.0) == 120.0
    hurt = f(60.0, date=pd.Timestamp("2026-11-24"), injury="IR", e_x_gp_cur=2.0, e_x_team_games_cur=10.0); assert 131 < hurt < 197
    assert np.isclose(hurt, f(60.0, date=pd.Timestamp("2026-11-24"), age=26.7, injury="IR", e_x_gp_cur=2.0, e_x_team_games_cur=10.0))      # turning 26 and a half in October is no news
    old = dict(pos="RB", date=pd.Timestamp("2023-09-01"), age=28.1, exp=7.0, e_x_moved_off=1.0, e_x_vet_deal_cap=.013, e_x_ppg_l0=12.4, e_x_ppg_l1=14.8, e_x_vacated=.085, e_x_deal_left=0.0)
    assert f(99.0, **old) > 95 and f(99.0, **dict(old, age=26.0)) < 50 and f(99.0, **dict(old, age=26.4, e_x_vacated=.227)) > 95 and f(600.0, **dict(old, age=26.0)) < 300
    q = dict(b, pos="QB", exp=0.0, e_x_draft_pick=10.0, e_x_ppg_l0=np.nan, e_x_l0_games=np.nan, injury="IR", date=pd.Timestamp("2024-12-15"), age=21.9)
    h = lambda v, **k: float(F.qb_lost_hold(np.array([v]), pd.DataFrame([dict(q, **k)]))[0])
    assert np.isclose(h(50.0), F.QB_LOST_HOLD[0]) and np.isclose(h(50.0, exp=1.0, injury="", date=pd.Timestamp("2025-08-01")), F.QB_LOST_HOLD[1]) and h(50.0, e_x_big_games=5.0) == 50.0 == h(50.0, e_x_draft_pick=80.0)
    s = dict(q, exp=6.0, injury="", age=27.5, e_x_ppg_cur=19.0, e_x_gp_cur=13.0, e_x_draft_pick=3.0)
    g = lambda **k: float(F.qb_now(np.array([100.0]), pd.DataFrame([dict(s, **k)]))[0])
    assert np.isclose(g(e_x_big_games=70.0, e_x_best_rank_4y=28.0), F.QB_NOW * (1 - F.QB_NOW_SPOT)) and np.isclose(g(e_x_big_games=70.0, e_x_best_rank_4y=9.0), F.QB_NOW) == np.isclose(g(e_x_big_games=10.0, e_x_best_rank_4y=28.0), F.QB_NOW)


def test_round_34_prices_from_the_review():
    """open_prices, one player for each rule, and a neighbour each rule must leave alone"""
    b = dict(sid="1", pos="WR", date=pd.Timestamp("2025-12-03"), injury="", age=28.4, exp=6.0, e_x_ppg_cur=13.0, e_x_ppg_l0=16.6, e_x_ppg_l1=19.0, e_x_gp_cur=11.0, e_x_l0_games=13.0, e_x_draft_pick=51.0,
             e_x_best_rank_4y=5.0, e_x_dc_rank=1.0, e_x_moved_off=0.0, e_x_l0_tgt_share=.2, e_x_cur_tgt_share=.25, e_x_cur_off_pct=.85, e_x_l0_td_share=.1, e_x_l0_yprr=1.5, e_x_lead_out=0.0, e_x_other_option=.2)
    f = lambda v, **k: round(float(F.open_prices(np.array([float(v)]), pd.DataFrame([dict(b, **k)]))[0]), 6)
    assert 850 < f(1700) < 1300 and f(1700, age=26.0) == f(1700, e_x_gp_cur=4.0, e_x_ppg_cur=17.0, e_x_ppg_l1=16.0) == 1700 and f(3000) == 3000 and f(500) == 500          # A.J. Brown
    kirk = dict(age=26.0, exp=4.0, e_x_best_rank_4y=30.0); assert 750 < f(1000, **kirk) < 830 and f(1000, **dict(kirk, e_x_best_rank_4y=12.0)) == 1000
    palmer = dict(age=23.2, exp=1.0, e_x_ppg_l0=6.0, e_x_ppg_cur=11.0, e_x_dc_rank=2.0, e_x_cur_tgt_share=.18, e_x_draft_pick=77.0); assert 200 < f(280, **palmer) < 225 and f(280, **dict(palmer, e_x_dc_rank=1.0)) == 280
    spring = dict(date=pd.Timestamp("2026-04-09"), e_x_gp_cur=0.0, e_x_ppg_cur=np.nan)
    qj = dict(spring, age=24.6, exp=3.0, e_x_best_rank_4y=36.0, e_x_draft_pick=21.0, e_x_ppg_l0=12.0, e_x_l0_tgt_share=.19, e_x_l0_td_share=.3); assert 250 < f(400, **qj) < 280 and f(400, **dict(qj, e_x_l0_td_share=.15)) == 400
    higgins = dict(age=21.8, exp=0.0, e_x_draft_pick=33.0, e_x_gp_cur=7.0, e_x_ppg_cur=14.5, e_x_ppg_l0=np.nan, e_x_ppg_l1=np.nan); assert f(250, **higgins) == F.ROOK_LEAD_WR and f(250, **dict(higgins, e_x_draft_pick=80.0)) == 250
    burden = dict(spring, age=22.3, exp=1.0, e_x_draft_pick=39.0, e_x_l0_yprr=2.8); assert f(400, **burden) == F.SOPH_WR and f(400, **dict(burden, e_x_l0_yprr=2.0)) == 400
    mooney = dict(spring, age=24.4, exp=2.0, e_x_draft_pick=173.0, e_x_ppg_l0=12.9, e_x_l0_games=17.0, e_x_l0_tgt_share=.26, e_x_other_option=.1); assert f(250, **mooney) == F.ALONE_WR and f(250, **dict(mooney, e_x_other_option=.18)) == 250
    herbert = dict(pos="RB", age=24.4, exp=1.0, e_x_draft_pick=217.0, e_x_gp_cur=4.0, e_x_ppg_l0=5.0, e_x_dc_rank=2.0, e_x_lead_out=1.0); assert 250 < f(350, **herbert) < 300 and f(350, **dict(herbert, e_x_lead_out=0.0)) == 350
    dell = dict(age=23.9, exp=0.0, e_x_draft_pick=69.0, e_x_gp_cur=3.0, e_x_ppg_cur=17.4, e_x_ppg_l0=np.nan, e_x_ppg_l1=np.nan, e_x_cur_tgt_share=.17); assert f(900, **dell) == F.ROOK_BURST and f(900, **dict(dell, e_x_cur_tgt_share=.3)) == 900
    nico = dict(age=25.6, exp=3.0, e_x_draft_pick=89.0, e_x_gp_cur=5.0, e_x_l0_games=15.0, e_x_ppg_cur=21.3, e_x_ppg_l0=17.4, e_x_ppg_l1=9.7); assert f(1500, **nico) == F.TWO_YEARS and f(1500, **dict(nico, e_x_ppg_l0=13.0)) == 1500
    assert np.isclose(f(105, pos="RB", exp=0.0, e_x_draft_pick=125.0, e_x_gp_cur=0.0, x_picked_up=1.0), F.PICKED_UP) and np.isclose(f(9, pos="QB", e_x_named_start=1.0), F.NAMED_QB) and f(9, pos="QB", e_x_named_start=0.0) == 9


def test_four_years_without_a_useful_season():
    """UDFA_LATE (Jakobi Meyers 2022-23), NO15_NEVER (Curtis Samuel, winter 2021): lower limits only once four seasons have been seen"""
    b = dict(sid="1", pos="WR", date=pd.Timestamp("2023-10-18"), injury="", age=26.9, exp=4.0, e_x_draft_pick=np.nan, e_x_best_rank_4y=28.0, e_x_gp_cur=5.0, e_x_team_games_cur=6.0, e_x_ppg_cur=13.0, e_x_ppg_l0=13.0,
             e_x_ppg_l1=11.6, e_x_l0_games=14.0, e_x_l0_tgt_share=.21, e_x_cur_tgt_share=.25, e_x_moved_off=0.0, e_x_vet_deal_cap=.05, V_raw=150.0)
    f = lambda **k: float(F.review_notes(np.array([900.0]), pd.DataFrame([dict(b, **k)]))[0])
    assert f() < f(exp=2.0) - 40
    late = dict(e_x_draft_pick=40.0, e_x_l0_tgt_share=.19, e_x_cur_tgt_share=.19, date=pd.Timestamp("2021-01-04"), exp=3.0, e_x_team_games_cur=17.0, e_x_gp_cur=15.0)
    assert f(**late, e_x_best_rank_4y=36.0) < .85 * f(**late, e_x_best_rank_4y=24.0) and np.isclose(f(**dict(late, exp=2.0), e_x_best_rank_4y=36.0), f(**dict(late, exp=2.0), e_x_best_rank_4y=24.0))


def test_undrafted_receivers_with_a_low_base_and_young_backs_after_a_lost_year():
    """UDFA_LOW (Rashid Shaheed, October 2024; not Jalen Coker, October 2026) and CHEAP_UPSIDE (J.K. Dobbins, August 2024)"""
    b = dict(sid="1", pos="WR", date=pd.Timestamp("2024-10-13"), injury="", age=26.1, exp=2.0, e_x_draft_pick=np.nan, e_x_best_rank_4y=42.0, e_x_gp_cur=5.0, e_x_team_games_cur=5.0, e_x_ppg_cur=14.7, e_x_ppg_l0=10.5,
             e_x_ppg_l1=10.0, e_x_l0_games=15.0, e_x_l0_tgt_share=.14, e_x_cur_tgt_share=.25, e_x_moved_off=0.0, e_x_vet_deal_cap=.02)
    f = lambda v=300.0, **k: float(F.review_notes(np.array([v]), pd.DataFrame([dict(b, **k)]))[0])
    assert f(V_raw=59.0) < .8 * f(V_raw=160.0) and f(V_raw=59.0) < f(V_raw=95.0) < f(V_raw=120.0) and np.isclose(f(V_raw=120.0), f(V_raw=160.0))
    assert np.isclose(f(V_raw=59.0, e_x_draft_pick=60.0), f(V_raw=160.0, e_x_draft_pick=60.0)) and np.isclose(f(120.0, V_raw=59.0), 120)
    assert np.isclose(f(V_raw=59.0, exp=1.0), f(V_raw=160.0, exp=1.0)) and np.isclose(f(V_raw=59.0, exp=3.0), f(V_raw=160.0, exp=3.0))
    q = dict(pos="RB", date="2024-08-04", injury="", exp=4.0, age=25.6, e_x_dc_rank=np.nan, e_x_team_games_cur=np.nan, e_x_gp_cur=0.0, e_x_l0_games=1.0, e_x_l0_tgt_share=.05, e_x_l0_off_pct=.47, e_x_moved_off=1.0, e_x_vet_deal_cap=.006,
             e_x_ppg_l0=np.nan, e_x_ppg_l1=10.2, e_x_best_rank_4y=24.0, e_x_draft_pick=55.0, e_x_ypc_2y=5.4)
    g = lambda **k: float(F.preseason_vets(np.array([110.0]), pd.DataFrame([dict(q, **k)]))[0])
    assert np.isclose(g(), 110 * (1 - F.RB_CHEAP * (1 - F.CHEAP_UPSIDE)))
    for k in (dict(age=27.0), dict(e_x_draft_pick=120.0), dict(e_x_ypc_2y=4.3), dict(e_x_l0_games=12.0)): assert np.isclose(g(**k), 110 * (1 - F.RB_CHEAP)), k


def test_the_offseason_hold_lets_go_over_weeks_not_in_a_night():
    """CALM_OUT_FADE (Leonard Fournette, July 18 to 25, 2023, $57 to $70 with no team and no news)"""
    d = pd.date_range("2023-06-06", periods=12, freq="7D"); f = lambda v: F.calm(np.asarray(v, float), _rows(12, date=d, e_x_team_games_cur=np.nan, e_x_gp_cur=0.0, exp=6.0, e_x_free_agent=1.0, e_x_free_days=np.arange(12) * 7.0 + 60))
    w = f(np.r_[60.0, np.full(11, 80.0)]); step = np.diff(np.log(w)); assert w[6] < 65 and np.isclose(w[-1], 80) and step.max() < .12 and step.min() > -1e-9
    was = F.CALM_OUT_FADE
    try: F.CALM_OUT_FADE = 0.0; o = f(np.r_[60.0, np.full(11, 80.0)])
    finally: F.CALM_OUT_FADE = was
    assert np.diff(np.log(o)).max() > .2


def test_after_a_game_a_price_moves_the_way_the_game_went():
    """GAME_DAY and GOOD_KEEP (James Conner, October 2020; J.D. McKissic, September 2021)"""
    n = 8; b = dict(date=pd.date_range("2021-10-10", periods=n), pos="RB", injury="", e_x_team_games_cur=4.0, e_x_ppg_l0=12.0, e_x_lg_n=[4.0] * 2 + [5.0] * 6, e_x_lg_avg=12.0); f = lambda v, pts, **k: F.good_keep(np.asarray(v, float), _rows(n, **{**b, "e_x_lg_pts": [12.0] * 2 + [pts] * 6, **k}))
    up, down = [500.0] * 2 + [800.0] * 6, [500.0] * 2 + [300.0] * 6
    assert f(up, 11.0)[2] < 520 and np.isclose(f(up, 20.0)[2], 800) and f(down, 20.0)[2] > 480 and np.isclose(f(down, 3.0)[2], 300)      # an ordinary game lifts nothing, a good one cuts nothing
    fade = [300.0] * 2 + [500.0] + [250.0] * 5; g = f(fade, 25.0); assert (g[3:] > 330).all() and np.isclose(f(fade, 25.0, injury=[""] * 3 + ["Out"] * 5)[4], 250)      # half of the fall after a good game, none with other news
    assert np.isclose(f(up, 11.0, e_x_gp_cur=[4.0] * 2 + [5.0] * 6)[2], 800)                                                       # Monday night: the season's numbers come with the game
    assert 500 < f(up, 13.5)[2] < 800                                                                                              # no step


def test_bad_news_never_lifts_a_price():
    """BAD_NEWS (Tyreek Hill, October 2025; Emari Demercado, December 1, 2023)"""
    n = 60; b = dict(date=pd.date_range("2023-11-01", periods=n), pos="RB", e_x_team_games_cur=9.0, e_x_gp_cur=8.0, e_x_lg_n=8.0, e_x_lg_pts=9.0, e_x_dc_team=1.0, e_x_vacated=0.0); v = np.r_[np.full(10, 100.0), np.full(n - 10, 180.0)]
    f = lambda inj="", dc=1.0, **k: F.bad_news(v, _rows(n, **{**b, "injury": inj, "e_x_dc_rank": dc, **k})); hurt = f(inj=[""] * 10 + ["IR"] * 50); drop = f(dc=[1.0] * 10 + [2.0] * 50)
    assert (hurt[10:] < 104).all() and drop[10] < 104 and np.abs(np.diff(np.log(drop[10:]))).max() < .03 and np.isclose(drop[-1], 180)      # held while he is out; after a drop on the chart it fades
    late = F.bad_news(np.r_[np.full(8, 100.0), np.full(2, 150.0), np.full(n - 10, 180.0)], _rows(n, **{**b, "injury": [""] * 10 + ["IR"] * 50, "e_x_dc_rank": 1.0, "e_x_lg_n": [8.0] * 8 + [9.0] * 52})); assert (late[10:] < 104).all()      # what the game he was hurt in had added goes too
    back = f(inj=[""] * 10 + ["Out"] * 10 + [""] * 40); assert back[19] < 104 and np.isclose(back[20], 180) and np.allclose(f(), v)


def test_a_first_game_back_and_a_tight_ends_one_bad_game():
    """GAME_FALL_BACK (George Kittle, October 21, 2025) and GAME_FALL_TE (Dallas Goedert, October 15, 2024)"""
    n = 8; b = dict(date=pd.date_range("2025-10-15", periods=n), pos="TE", age=27.0, e_x_dc_rank=1.0, e_x_dc_team=1.0, e_x_unsigned=0.0, e_x_ppg_cur=12.0, e_x_cur_off_pct=.8, e_x_lg_avg=12.0)
    g = dict(e_x_lg_n=[4.0] * 5 + [5.0] * 3, e_x_lg_days=[3.0, 4, 5, 6, 7, 0, 1, 2], e_x_lg_pts=[12.0] * 5 + [0.5] * 3, e_x_lg_xfp=[8.0] * 5 + [2.0] * 3, e_x_lg_pts2=[12.0] * 5 + [6.25] * 3, e_x_gp_cur=[4.0] * 6 + [5.0] * 2, e_x_team_games_cur=[5.0] * 6 + [6.0] * 2)
    f = lambda a, z, inj, **k: F.one_fall(np.r_[np.full(6, a), np.full(2, z)], _rows(n, **{**b, **g, "injury": inj, **k}))[-1]; tag = ["IR"] * 6 + [""] * 2
    assert 550 < f(1000.0, 280.0, tag) < 700 and 80 < f(150.0, 18.0, "") < 110 and np.isclose(f(150.0, 18.0, "", e_x_lg_pts2=[4.0] * 5 + [1.0] * 3), 18.0)      # not after two bad games in a row


def test_a_hold_for_missed_games_ends_with_the_season():
    """MISSED_OVER (Tyreek Hill, January 28, 2021, $2,367 to $808 to $2,926)"""
    n = 24; v = np.r_[np.full(6, 1000.0), np.full(n - 6, 1300.0)]; inj = [""] * 6 + ["Out"] * 6 + [""] * 12
    R = _rows(n, date=pd.date_range("2021-01-08", periods=n), pos="WR", injury=inj, e_x_gp_cur=[14.0] * 10 + [15.0] * 10 + [0.0] * 4, e_x_team_games_cur=[14.0] * 7 + [15.0] * 3 + [16.0] * 10 + [np.nan] * 4, e_x_ppg_cur=[20.0] * 20 + [np.nan] * 4)
    assert F.missed_rise(v, R).min() > 990


def test_a_retired_man_is_worth_next_to_nothing_all_year():
    """GONE_V (Tom Brady, retired February 1, 2023, still $168 on September 12)"""
    n = 80; d = pd.date_range("2023-01-20", periods=n); f = lambda x: F.gone(np.full(n, 90.0), _rows(n, date=d, pos="QB", e_x_retired=x)); on = (np.arange(n) >= 12).astype(float); w = f(on)
    assert np.allclose(w[:13], 90) and np.isclose(w[-1], F.GONE_V) and np.abs(np.diff(np.log(w))).max() < .08 and np.allclose(f(0.0), 90)      # it goes day by day: some come back
    assert np.isclose(f(np.where(np.arange(n) >= 60, 0.0, on))[-1], 90)                                                                          # and once he does, it is over


def test_a_price_settles_by_little_in_the_days_after_news():
    """CALM_SETTLE (Javonte Williams and Chase Brown, October 30, 2026)"""
    n = 12; g = [3.0] * 4 + [4.0] * 8; f = lambda v: F.calm(np.asarray(v, float), _rows(n, date=pd.date_range("2022-10-01", periods=n), e_x_gp_cur=g, e_x_team_games_cur=g)); v = lambda x, y: [x] * 5 + [y] * 7
    big, small = f(v(1000.0, 1400.0)), f(v(30.0, 42.0)); assert np.isclose(big[4], 1000) and big[5:8].max() < 1090 and big[-1] < 1130 and small[5] > 41      # from $60, in full from $140
    up = f([400.0] * 4 + [440.0, 480.0, 560.0, 400.0] + [400.0] * 4); assert np.allclose(up[:7], [400] * 4 + [440, 480, 560]) and up[7] > 510      # further the way the news took him it goes on (Romeo Doubs, October 2023); back again it does not


def test_a_banned_man_and_a_man_without_a_team_do_not_jump_in_season():
    """CALM_AWAY (Calvin Ridley, October 4, 2022, $1,000 to $1,365) and CALM_JOBLESS_DAYS (Antonio Brown, September 16, 2020, $442 to $12 overnight)"""
    n = 60; d = pd.date_range("2022-08-30", periods=n); f = lambda v, fa: F.calm(np.asarray(v, float), _rows(n, date=d, e_x_team_games_cur=np.nan, e_x_gp_cur=0.0, e_x_free_agent=fa))
    v = np.r_[np.full(35, 1000.0), np.full(25, 1365.0)]; c = np.exp(F.CALM_TOTAL); assert f(v, 0.0).max() <= 1000 * c * c + 1e-6      # banned, still under contract
    v = np.r_[np.full(9, 450.0), np.full(51, 12.0)]; w = f(v, 1.0); assert np.abs(np.diff(np.log(w))).max() < .45 and w[15] > 200 and np.isclose(w[-1], 12)      # nobody signs him


def test_the_rookie_passers_top_target_keeps_his_lift_through_august():
    """RQB_FROM (Calvin Ridley, August 25 to September 1, 2025, $223, $52, $216)"""
    d = ["2025-08-20", "2025-08-27", "2025-08-30", "2025-09-02"]; w = F.rqb_season(_rows(4, date=pd.to_datetime(d), e_x_rookie_qb_pick=1.0, e_x_team_games_cur=np.nan, e_x_gp_cur=0.0)); assert np.allclose(w, 1.0), w


def test_a_good_not_great_receiver_of_30_in_winter():
    """WR_OLD_WINTER (Courtland Sutton, January to March 2026): in with the last games, out by the draft; not a younger, better or once-great one"""
    b = dict(sid="1", pos="WR", date=pd.Timestamp("2026-02-10"), injury="", age=30.3, exp=8.0, e_x_draft_pick=40.0, e_x_best_rank_4y=15.0, e_x_gp_cur=0.0, e_x_team_games_cur=np.nan, e_x_ppg_cur=np.nan, e_x_ppg_l0=12.9,
             e_x_ppg_l1=15.0, e_x_l0_games=17.0, e_x_l0_tgt_share=.22, e_x_cur_tgt_share=np.nan, e_x_moved_off=0.0, e_x_vet_deal_cap=.08, V_raw=220.0)
    f = lambda v=210.0, **k: float(F.review_notes(np.array([v]), pd.DataFrame([dict(b, **k)]))[0]); off = f(e_x_best_rank_4y=9.0)
    assert f() < .72 * off and np.isclose(f(110.0), f(110.0, e_x_best_rank_4y=9.0))
    for k in (dict(age=29.0), dict(e_x_ppg_l0=15.0)): assert f(**k) > .9 * off, k
    assert f() < f(date=pd.Timestamp("2026-04-10")) < f(date=pd.Timestamp("2026-04-22"))
    s = dict(date=pd.Timestamp("2025-12-20"), e_x_ppg_cur=12.9, e_x_gp_cur=14.0)
    assert f(**s, e_x_team_games_cur=14.0) > f(**s, e_x_team_games_cur=15.0) > f(**s, e_x_team_games_cur=17.0)


def test_a_game_with_a_third_string_passer():
    """faab_features.third_qb and QB3_KEEP / QB3_EXIT (Jerry Jeudy, December 1, 2020): part of the loss after such a game is given back, for four games; a rise, a passer and an ordinary game are left alone"""
    from lotg_support import faab_features as X
    wk = pd.date_range("2020-09-14", periods=8, freq="7D"); L = []
    for i, k in enumerate(wk):          # the starter for two weeks, then a man who is on no chart
        g = dict(season=2020, game_id=f"g{i}", posteam="DEN", known=k)
        L += [dict(g, player_id="wr", pass_attempt=0.0), dict(g, player_id="q1" if i < 2 else "q9", pass_attempt=30.0), dict(g, player_id="q2", pass_attempt=10.0 if i == 2 else 0.0)]
    ch = pd.DataFrame(dict(season=2020, team="DEN", gsis=["q1", "q2"])); rows = pd.DataFrame(dict(gsis="wr", date=wk))
    q = lambda **k: X.third_qb(rows, charts=ch, games=pd.DataFrame(L), **k).tolist()
    assert np.allclose(q(picks={}), [0, 0, .75, 1, .5, 0, 0, 0], atol=1e-4) and max(q(picks={"q9": 20.0})) == 0
    assert X.third_qb(pd.DataFrame(dict(gsis="wr", date=pd.to_datetime(["2020-09-27", "2021-04-01"]))), charts=ch, games=pd.DataFrame(L), picks={}).tolist() == [0.0, 0.0]
    d = pd.date_range("2020-11-24", periods=43); gp = 10.0 + (np.arange(43) >= 7) + (np.arange(43) >= 14) + (np.arange(43) >= 21) + (np.arange(43) >= 28) + (np.arange(43) >= 35)
    b = dict(sid="1", pos="WR", date=d, e_x_gp_cur=gp, e_x_qb3=(gp == 11) * 1.0); v = np.where(gp == 10, 900.0, 700.0); f = lambda v=v, **k: F.third_qb_keep(v, pd.DataFrame({**b, **k}))
    y = f(); g = F.QB3_KEEP * np.log(900 / 700); assert np.isclose(y[7], 700 * np.exp(F.QB3_MOST * np.tanh(g / F.QB3_MOST))) and np.allclose(y[:7], 900) and y[7] == y[13] > y[14] > y[21] > y[28] >= y[35] and np.isclose(y[35], 700)
    assert f(np.where(gp == 10, 900.0, 300.0)).max() == 900 and f(np.where(gp == 10, 900.0, 300.0))[7] < 300 * np.exp(F.QB3_MOST) + 1e-6
    assert np.allclose(f(v / 45), v / 45)
    assert np.allclose(f(e_x_qb3=(gp == 11) * .2), v)
    d2 = pd.date_range("2020-12-29", periods=270); g2 = np.where(np.arange(270) < 5, 15.0, np.where(np.arange(270) < 30, 16.0, 0.0)) + (np.arange(270) >= 260); w = f(np.where(np.arange(270) < 5, 900.0, 700.0), date=d2, e_x_gp_cur=g2, e_x_qb3=(g2 == 16) * 1.0)
    assert w[6] > 750 and w[40] > 705 and np.allclose(w[90:], 700)          # over the winter it goes out by the day, and the next season's first game does not bring it back
    assert np.allclose(f(pos="QB"), v) and np.allclose(f(e_x_qb3=0.0), v) and np.allclose(f(np.where(gp == 10, 700.0, 900.0)), np.where(gp == 10, 700.0, 900.0))


def test_a_game_left_hurt():
    """left_game: LEFT_FALL (Amon-Ra St. Brown, October 2022), LEFT_RB and LEFT_STAR (Austin Ekeler, October 2020)"""
    d = pd.date_range("2022-10-23", periods=6); hurt = [9.0, .1, .1, .1, .1, .1]
    b = dict(sid="1", pos="WR", date=d, injury="", age=23.0, e_x_gp_cur=5.0, e_x_team_games_cur=5.0, e_x_last_opp_ratio=hurt, e_x_last_snap_ratio=hurt, e_x_last_opp_days=[7.0, 0, 1, 2, 3, 4], e_x_best_rank_4y=4.0, e_x_ppg_l0=19.0)
    f = lambda v, **k: F.left_game(np.array(v, float), pd.DataFrame({**b, **k}))
    v = [1600, 1350, 1350, 1300, 1300, 1300]
    assert np.allclose(f(v), [1600] + [1600 * (1 - F.LEFT_FALL)] * 5) and np.allclose(f(v, age=30.0), v) and np.allclose(f(v, e_x_last_opp_ratio=1.0), v)
    rb = dict(pos="RB"); v = [2400, 2270, 1360, 1360, 1200, 1200]; line = 2400 * (1 - F.LEFT_RB)
    assert np.allclose(f(v, **rb), [2400] + [line] * 5) and np.allclose(f(v, **rb, injury=["", "", "", "IR", "IR", "IR"])[3:], line)
    assert np.allclose(f(v, **rb, e_x_best_rank_4y=30.0), [2400, line, 1360, 1360, 1200, 1200])          # not proven: only the first day's cut
    assert np.allclose(f([900, 850, 600, 600, 600, 600], **rb), [900, 850, 600, 600, 600, 600]) and np.allclose(f([2400, 2270] + [2270] * 4, **rb, e_x_team_games_cur=17.0, e_x_best_rank_4y=30.0), [2400] + [2270] * 5)


def test_the_chart_is_behind_the_games():
    """x_started2 (Justin Fields, September 2024) and x_picked_up (Bucky Irving, September 2024), the second one never carried over from another player"""
    d = pd.date_range("2024-09-16", periods=8)
    q = pd.DataFrame(dict(sid="1", pos="QB", date=d, e_x_dc_rank=[1.0] * 4 + [2.0] * 4, e_x_lg_days=[1.0, 2, 3, 4, 5, 6, 0, 1], e_x_cur_off_pct=1.0, e_x_last_snap_ratio=1.0)); F.started_second(q)
    assert q.x_started2.tolist() == [0, 0, 0, 0, 0, 0, 1, 1]
    d = pd.date_range("2024-08-31", periods=7); a = pd.DataFrame(dict(sid="1", pos="RB", date=d, exp=0.0, e_x_gp_cur=0.0, e_x_dc_rank=2.0, e_x_league_undrafted=[1.0, 1, 1, 0, 0, 0, 0]))
    r = pd.concat([a, a.assign(sid="2", e_x_league_undrafted=0.0)], ignore_index=True); F.started_second(r)
    assert r.x_picked_up[r.sid == "1"].sum() >= 2 and r.x_picked_up[3] == 1 and not r.x_picked_up[r.sid == "2"].any() and not r.x_picked_up[:3].any()


def test_named_starters_are_dated_and_sourced():
    """a dated public list like the one of open cases: every row has a source, and it ends"""
    L = pd.read_csv(F.DATA / "named_starters.csv", parse_dates=["start", "end"])
    assert L.source.astype(str).str.startswith("http").all() and ((L.end - L.start).dt.days <= 7).all() and L.gsis_id.str.match(r"00-\d{7}$").all()


def test_one_player_stays_under_another_where_oliver_said_so():
    """BELOW_CALLS on the published daily prices (Sam Darnold under J.J. McCarthy, 2024)"""
    I = F.load_inputs().drop_duplicates("sid"); H = pd.read_csv(F.DATA / "history.csv", dtype={"sid": str}); H["name"] = H.sid.map(dict(zip(I.sid.astype(str), I.name)))
    for a, b, low, high, what in LC.BELOW_CALLS:
        q = H[H.date.between(a, b) & H.name.isin([low, high])].pivot_table(index="date", columns="name", values="value")[[low, high]].dropna()
        assert len(q) > 100 and (q[low] < q[high]).all(), (what, q[q[low] >= q[high]].index.tolist())


def test_a_player_is_worth_more_in_the_stretch_oliver_named():
    """OVER_SELF_CALLS on the published daily prices (Jake Browning while Joe Burrow was out, 2023)"""
    I = F.load_inputs().drop_duplicates("sid"); H = pd.read_csv(F.DATA / "history.csv", dtype={"sid": str}); H["name"] = H.sid.map(dict(zip(I.sid.astype(str), I.name)))
    for a, b, c, d, who, what in LC.OVER_SELF_CALLS:
        h = H[H.name == who]; x, y = h[h.date.between(a, b)].value, h[h.date.between(c, d)].value
        assert len(x) > 30 and len(y) > 30 and x.min() > y.max(), (what, x.min(), y.max())


def test_a_price_on_one_number_follows_the_games():
    """stuck: a held price moves with what his games did to his own numbers, within STUCK_MAX, and not in the offseason (Terry McLaurin, autumn 2024)"""
    d = pd.date_range("2024-09-12", periods=5); b = dict(sid="1", date=d, V_raw=[400.0, 400, 500, 500, 5000], e_x_team_games_cur=2.0); f = lambda v, **k: F.stuck(np.array(v, float), pd.DataFrame({**b, **k}))
    y = f([360.0] * 5); assert np.allclose(y[:2], 360) and np.allclose(y[2:4], 360 * 1.25 ** F.STUCK) and np.isclose(y[4], 360 * np.exp(F.STUCK_MAX))
    assert np.allclose(f([360.0] * 5, e_x_team_games_cur=0.0), 360) and np.allclose(f([50.0] * 5), 50) and np.allclose(f([360.0, 361, 362, 363, 364]), [360, 361, 362, 363, 364])
    two = pd.concat([pd.DataFrame(b), pd.DataFrame({**b, "sid": "2", "V_raw": 9.0})], ignore_index=True); assert np.allclose(F.stuck(np.full(10, 360.0), two)[5:], 360)      # nothing carried over between players


def test_tight_ends_do_not_drop_in_the_last_week_before_kickoff():
    """te_flat_on: the relief from the August cut goes out over TE_FLAT_DAYS days"""
    d = pd.date_range("2024-06-20", "2024-09-05"); off = (d < "2024-09-02") * 1.0
    w = F.te_flat_on(pd.DataFrame(dict(date=d, e_x_offseason=off)))
    assert w[0] == 1 and w[-1] == 0 and np.abs(np.diff(w)).max() <= 1 / F.TE_FLAT_DAYS + 1e-9


def test_quarterbacks_have_no_winter_lift():
    """no calendar lift for quarterbacks from January to April, which made them all fall 28% in May (Oliver, 2026-12-29)"""
    assert F.READY["QB:winter"] == 0


def test_a_second_year_passer_who_proves_it_gets_part_of_the_cut_back():
    """soph_proven (Justin Fields, December 2022): by his points and games, first-round picks only, and no step when the season turns over in late January"""
    f = lambda **k: float(F.soph_proven(pd.DataFrame({**dict(pos="QB", date=pd.to_datetime(["2022-12-16"]), e_x_team_games_cur=13.0, e_x_gp_cur=12.0, e_x_ppg_cur=20.5, e_x_ppg_l0=10.6, e_x_l0_games=12.0, e_x_draft_pick=11.0), **k}))[0])
    assert f() == F.SOPH_PROVEN and f(e_x_ppg_cur=15.0) == 0 and f(e_x_gp_cur=5.0) == 0 and f(e_x_draft_pick=150.0) == 0 and f(pos="WR") == 0 and 0 < f(e_x_ppg_cur=18.0) < F.SOPH_PROVEN
    assert f(date=pd.to_datetime(["2023-01-27"]), e_x_team_games_cur=np.nan, e_x_gp_cur=0.0, e_x_ppg_cur=np.nan, e_x_ppg_l0=20.5, e_x_l0_games=15.0) == F.SOPH_PROVEN


# --- the price review, forty-third round (2026-12-30) ---

def test_the_day_a_passer_signs_as_a_backup():
    """MOVED_SPARE, KEPT_SPARE and the smoothing of cheap backups (Mitchell Trubisky, March 2021; Jake Browning, March 2024)"""
    b = dict(pos="QB", date=pd.date_range("2021-03-26", periods=8), injury="", e_x_moved_off=[0.0] * 4 + [1.0] * 4, e_x_vet_deal_cap=.014, e_x_vacated=0.0, e_x_ppg_l0=15.4, e_x_dc_rank=np.nan, e_x_team_games_cur=0.0, exp=4.0, e_x_draft_pick=2.0)
    y = F.spare_qb(np.full(8, 66.0), _rows(8, **b)); assert np.allclose(y[:4], 66) and (y[4:] < 15).all()
    assert np.allclose(F.backup_smooth(np.array([66.0] * 4 + [8.0] * 4), _rows(8, **b))[4:], 8)                                  # his old price is not carried over
    assert F.backup_smooth(np.array([40.0] * 4 + [8.0] * 4), _rows(8, **{**b, "e_x_moved_off": 0.0}))[4] > 8                    # without the move it still is
    assert np.allclose(F.spare_qb(np.full(8, 66.0), _rows(8, **{**b, "e_x_vet_deal_cap": .08})), 66)                             # a starter's pay
    k = dict(pos="QB", date=pd.date_range("2024-03-16", periods=2), e_x_moved_off=0.0, e_x_vet_deal_cap=.005, e_x_vacated=0.0, e_x_dc_rank=np.nan, e_x_team_games_cur=0.0, exp=5.0, e_x_draft_pick=260.0, e_x_l0_games=9.0, e_x_starter_3y=0.0)
    f = lambda **q: float(F.spare_qb(np.full(2, 82.0), _rows(2, **{**k, **q}))[0]); assert f() < 15 and f(e_x_l0_games=16.0) == 82 and f(e_x_starter_3y=1.0) == 82 and f(e_x_draft_pick=20.0) == 82


def test_minimums_that_follow_a_players_own_price():
    """RB_LED, WORK_RB, WR_LOST, WR_FIRST, WR_DEAL: not flat (RB_LED_OWN of his price on top), and only where the reason holds"""
    rb = dict(date=pd.date_range("2025-04-14", periods=1), age=26.0, e_x_l0_xfp_pg=14.0, e_x_ppg_l0=14.0, e_x_ppg_l1=12.0, e_x_l0_games=16.0, e_x_starter_3y=2.0, e_x_ypc_2y=4.7, e_x_gp_cur=0.0, e_x_team_games_cur=0.0, e_x_best_rank_4y=12.0)
    f = lambda v=40.0, **k: float(F.led_backs(np.array([v]), _rows(1, **{**rb, **k}))[0])
    assert np.isclose(f(), F.RB_LED + F.RB_LED_OWN * 40) and f(60.0) > f(40.0) and f(e_x_starter_3y=0.0) == 40 and f(age=35.0) == 40 and f(injury="IR") == 40 and f(900.0) == 900 and 40 < f(age=32.0) < f()
    w = dict(e_x_cur_off_pct=.85, e_x_cur_xfp_pg=12.0, e_x_gp_cur=3.0, e_x_team_games_cur=3.0, e_x_starter_3y=2.0)
    g = lambda **k: float(F.work_backs(np.array([80.0]), _rows(1, **{**w, **k}))[0])
    assert np.isclose(g(), F.WORK_RB + F.RB_LED_OWN * 80) and g(e_x_cur_off_pct=.5) == 80 and g(e_x_starter_3y=0.0) == 80 and g(injury="Out") == 80 and g(e_x_gp_cur=1.0) == 80
    wr = dict(pos="WR", date=pd.date_range("2022-08-10", periods=1), e_x_team_games_cur=0.0, e_x_l0_games=10.0, e_x_l0_tgt_share=.2, exp=2.0, age=23.3, e_x_draft_pick=15.0, e_x_l0_yprr=1.95, e_x_l1_yprr=1.95, e_x_ppg_l1=8.0, e_x_l1_games=16.0)
    h = lambda **k: float(F.lost_season(np.array([100.0]), _rows(1, **{**wr, **k}))[0])
    assert np.isclose(h(), F.WR_FIRST + F.RB_LED_OWN * 100) and h(e_x_draft_pick=43.0) == 100 and h(e_x_l0_yprr=1.0, e_x_l1_yprr=1.0) == 100 and h(exp=4.0) == 100 and h(date=pd.date_range("2022-11-10", periods=1)) == 100
    paid = dict(exp=4.0, e_x_draft_pick=40.0, age=26.8, e_x_vet_deal_cap=.08, e_x_deal_left=3.0); assert np.isclose(h(**paid), F.WR_DEAL + F.RB_LED_OWN * 100) and h(**{**paid, "e_x_vet_deal_cap": .02}) == 100
    busy = {**paid, "age": 29.2, "e_x_l0_xfp_pg": 15.1}; assert np.isclose(h(**busy), (F.WR_DEAL + F.RB_LED_OWN * 100) * F.WR_DEAL_BUSY[2]) and h(**{**busy, "e_x_l0_xfp_pg": 12.0}) == 100 and h(**{**busy, "age": 31.0}) == 100      # Chris Godwin Jr., 2025
    lost = dict(exp=3.0, age=25.1, e_x_ppg_l1=14.0, e_x_l0_games=8.0, e_x_l0_yprr=1.0, e_x_l1_yprr=1.0); assert np.isclose(h(**lost), F.WR_LOST + F.RB_LED_OWN * 100) and h(**{**lost, "e_x_l0_games": 15.0}) == 100


def test_a_young_passer_who_won_the_job():
    """YOUNG_QB and YOUNG_QB_NEXT (Brock Purdy, never under $275 since February 13, 2023)"""
    q = dict(pos="QB", age=23.1, date=pd.date_range("2023-07-01", periods=1), e_x_cur_off_pct=np.nan, e_x_cur_epa_db=np.nan, e_x_l0_epa_db=.25, e_x_l0_games=9.0, e_x_ppg_l0=14.0, e_x_gp_cur=0.0, e_x_team_games_cur=0.0)
    f = lambda **k: float(F.work_backs(np.array([15.0]), _rows(1, **{**q, **k}))[0])
    assert f() >= 330 and f(e_x_l0_epa_db=.05) == 15 and f(age=30.0) == 15 and f(e_x_l0_games=3.0) == 15 and f(e_x_moved_off=1.0) == 15
    s = dict(date=pd.date_range("2023-10-31", periods=1), e_x_gp_cur=8.0, e_x_team_games_cur=8.0, e_x_ppg_cur=17.3, e_x_cur_epa_db=.2, age=23.8, e_x_l0_games=0.0); assert f(**s) >= 400 and f(**{**s, "e_x_cur_epa_db": -.1}) == 15


def test_older_receivers_and_tight_ends():
    """HOT_WR (Zay Jones), FADED_WR (Jarvis Landry, and the same price after the season's numbers roll over), OLD_THIRD (Allen Lazard), TE_LIMIT (David Njoku)"""
    b = dict(pos="WR", age=27.8, exp=5.0, e_x_gp_cur=15.0, e_x_ppg_l0=6.0, e_x_ppg_l1=5.0, e_x_best_rank_4y=50.0, e_x_vet_deal_cap=.03, e_x_ppg_cur=12.0)
    f = lambda **k: float(F.hot_wr(np.array([100.0]), _rows(1, **{**b, **k}))[0]); assert f() < 35 and f(age=24.0) == 100 and f(e_x_ppg_l0=12.0) == 100 and f(e_x_best_rank_4y=10.0) == 100 and f(e_x_vet_deal_cap=.08) == 100
    c = dict(pos="WR", age=28.1, e_x_gp_cur=10.0, e_x_ppg_cur=10.0, e_x_ppg_l0=14.8, e_x_ppg_l1=13.6); g = lambda v=700.0, **k: float(F.faded_wr(np.array([v]), _rows(1, **{**c, **k}))[0])
    assert 350 < g() < 500 and g(age=26.0) == 700 and g(e_x_ppg_cur=13.0) == 700 and g(e_x_ppg_l0=20.0) == 700 and g(300.0) == 300 and g(e_x_gp_cur=4.0) == 700
    assert np.isclose(g(), g(e_x_gp_cur=0.0, e_x_ppg_cur=np.nan, e_x_ppg_l0=10.0, e_x_ppg_l1=14.8, e_x_l0_games=16.0))
    d = dict(pos="WR", date=pd.date_range("2025-08-10", periods=1), age=29.7, e_x_dc_rank=3.0, e_x_best_rank_4y=40.0, e_x_vet_deal_cap=.01, e_x_team_games_cur=0.0); h = lambda **k: float(F.old_thirds(np.array([29.0]), _rows(1, **{**d, **k}))[0])
    assert h() < 15 and h(e_x_dc_rank=2.0) == 29 and h(age=27.0) == 29


def test_no_climb_on_missed_games():
    """MISSED_RISE (Chris Godwin Jr., September 2025) and MISSED_QB (Jake Browning, September 2024)"""
    n = 8; v = np.array([69.0, 69, 69, 190, 190, 303, 303, 303]); b = dict(pos="WR", injury=[""] * 2 + ["Out"] * 6, e_x_gp_cur=2.0, e_x_team_games_cur=[2.0, 2, 2, 3, 3, 4, 4, 4], e_x_ppg_cur=8.0, e_x_dc_rank=1.0)
    y = F.missed_rise(v, _rows(n, **b)); assert (y <= 69 * np.exp(F.MISSED_RISE) + 1e-6).all() and np.allclose(F.missed_rise(v, _rows(n, **{**b, "injury": ""})), v)
    q = {**b, "pos": "QB", "injury": "", "e_x_dc_rank": 2.0}; assert (F.missed_rise(v, _rows(n, **q)) <= 69 * np.exp(F.MISSED_RISE) + 1e-6).all() and np.allclose(F.missed_rise(v, _rows(n, **{**q, "e_x_dc_rank": 1.0})), v)


def test_a_player_who_left_his_team():
    """AWAY (Calvin Ridley, November 2021): a PUP tag after games played; a man on the list since the summer is untouched"""
    f = lambda **k: float(F.away(np.array([1000.0]), _rows(1, **{**dict(pos="WR", injury="PUP", date=pd.date_range("2021-12-04", periods=1), e_x_gp_cur=5.0, e_x_team_games_cur=11.0), **k}))[0])
    assert np.isclose(f(), 1000 * (1 - F.AWAY)) and f(e_x_gp_cur=0.0) == 1000 and f(injury="IR") == 1000 and 450 < f(e_x_team_games_cur=8.0) < 1000


def test_one_leap():
    """ONE_LEAP (Nico Collins, October 3, 2023, about $750): one game multiplies a price only so far, not for rookies and second-year players, nor on news"""
    n = 6; v = np.array([120.0, 120, 120, 1000, 1000, 1000]); b = dict(pos="WR", exp=2.0, date=pd.date_range("2023-09-30", periods=n), e_x_gp_cur=[3.0] * 3 + [4.0] * 3, e_x_team_games_cur=[3.0] * 3 + [4.0] * 3)
    y = F.one_game(v, _rows(n, **b)); assert np.isclose(y[3], 120 * F.ONE_LEAP) and (np.diff(y[3:]) >= 0).all() and y[5] < 1000
    assert np.allclose(F.one_game(v, _rows(n, **{**b, "exp": 1.0})), v) and np.allclose(F.one_game(v, _rows(n, **{**b, "e_x_dc_rank": [2.0] * 3 + [1.0] * 3})), v)


def test_a_backup_in_his_last_year():
    """WAIT_BACK (A.J. Dillon, summer 2023)"""
    b = dict(date=pd.date_range("2023-07-17", periods=1), exp=3.0, e_x_starter_3y=0.0, e_x_deal_left=0.0, e_x_ypc_2y=4.2, e_x_l0_games=17.0, e_x_team_games_cur=0.0); f = lambda v=243.0, **k: float(F.wait_backs(np.array([v]), _rows(1, **{**b, **k}))[0])
    assert 130 < f() < 160 and f(100.0) == 100 and f(e_x_starter_3y=1.0) == 243 and f(e_x_deal_left=2.0) == 243 and f(e_x_ypc_2y=5.0) == 243 and f(exp=1.0) == 243 and f(e_x_team_games_cur=3.0, date=pd.date_range("2023-09-27", periods=1)) == 243


def test_an_old_passers_best_season_and_a_young_backs_deal():
    """OLD_QB_HOT (Aaron Rodgers, December 2020): the age term goes for a passer of 38 and under in a season among the best; CHEAP_YOUNG (D'Andre Swift, June 2024) in the preseason trim of backs on small deals"""
    b = dict(pos="QB", date=pd.date_range("2020-12-16", periods=1), age=37.0, exp=15.0, e_x_ppg_cur=24.1, e_x_gp_cur=13.0, e_x_team_games_cur=13.0)
    f = lambda **k: float(F.ready_terms(np.array([1000.0]), _rows(1, **{**b, **k}))["old"][0])
    assert f() == 0 and f(e_x_ppg_cur=19.0) > .8 and f(age=43.0) == 1 and f(e_x_gp_cur=3.0) > .8 and 0 < f(e_x_ppg_cur=22.0) < f(e_x_ppg_cur=20.0)
    s = dict(date=pd.date_range("2024-06-15", periods=1), age=25.4, exp=4.0, e_x_ppg_l0=12.5, e_x_ppg_l1=13.6, e_x_l0_games=16.0, e_x_moved_off=1.0, e_x_vet_deal_cap=.031, e_x_vacated=.05, e_x_gp_cur=0.0, e_x_team_games_cur=0.0, e_x_l0_tgt_share=.09, e_x_dc_rank=np.nan, e_x_best_rank_4y=16.0)
    g = lambda **k: float(F.preseason_vets(np.array([530.0]), _rows(1, **{**s, **k}))[0])
    assert g(age=27.5) < g() - 20 and g(e_x_ppg_l1=8.0) < g() - 20


# --- the price review, forty-fourth round (2026-12-30) ---

def test_the_one_bad_game_limit_phases_in():
    """GAME_FALL_LOW (Rashid Shaheed 2023, Devaughn Vele 2024): backs and receivers who play, from $25 to $75, no step at $150; not tight ends, nor a back whose snaps are gone"""
    n = 6; gp = np.r_[[3.0] * 3, [4.0] * 3]; b = dict(pos="WR", date=pd.date_range("2024-11-30", periods=n), e_x_gp_cur=gp, e_x_team_games_cur=gp, e_x_cur_off_pct=.55, e_x_lg_pts=0.0, e_x_ppg_cur=6.0, age=25.0)
    f = lambda at, **k: float(F.one_fall(np.r_[[at] * 3, [at / 5] * 3], _rows(n, **{**b, **k}))[3]) / at
    kept = [f(x) for x in (20.0, 40.0, 60.0, 80.0, 100.0, 140.0, 160.0, 300.0)]; assert np.isclose(kept[0], .2) and np.allclose(kept[4:], 1 - F.GAME_FALL) and all(p <= q + 1e-9 for p, q in zip(kept, kept[1:]))
    assert np.isclose(f(90.0, pos="TE"), .2) and np.isclose(f(90.0, pos="RB", e_x_cur_off_pct=.3), .2) and f(90.0, pos="RB", e_x_cur_off_pct=.7) > .5


def test_a_good_game_does_not_lower_a_part_time_receiver():
    """GAME_GUARD_PART (Khalil Shakir, October 13, 2026): 11.0 points against an average of 7.7"""
    n = 6; gp = np.r_[[4.0] * 3, [5.0] * 3]; b = dict(pos="WR", date=pd.date_range("2026-10-10", periods=n), e_x_gp_cur=gp, e_x_team_games_cur=gp, e_x_ppg_cur=np.where(gp == 4, 7.65, 8.32), e_x_ppg_l0=11.0, e_x_l0_games=16.0, e_x_cur_off_pct=.64, e_x_cur_tgt_share=.19, age=26.7)
    f = lambda **k: float(F.game_guard(np.where(gp == 4, 70.0, 42.0), _rows(n, **{**b, **k}))[3])
    assert f() > 65 and f(e_x_cur_off_pct=.4) < 45 and f(e_x_cur_tgt_share=.08) < 45


def test_no_climb_on_the_list_before_his_first_game():
    """MISSED_NEW (Jameson Williams, September 2022): the ceiling is what the tag left him at, not his price before it"""
    v = np.array([955.0, 955, 819, 870, 920, 982]); q = dict(pos="WR", injury=[""] * 2 + ["PUP"] * 4, e_x_gp_cur=0.0, e_x_team_games_cur=[1.0, 1, 1, 2, 2, 3], e_x_ppg_cur=np.nan)
    y = F.missed_rise(v, _rows(6, **q)); assert np.allclose(y[:3], v[:3]) and (y[3:] <= 819 * np.exp(F.MISSED_RISE) + 1e-6).all()
    y = F.missed_rise(v, _rows(6, **{**q, "e_x_camp_ir": [0.0, 0, 1, 1, 0, 0]})); assert (y[3:] <= 819 * np.exp(F.MISSED_RISE) + 1e-6).all()      # the weekly tag taking over from the camp list


def test_being_named_the_starter_does_not_lower_a_backup():
    """BENCH_QB_HOT (Jake Browning, December 8, 2023): 26.7 points in his fourth game, listed first the next day"""
    b = dict(pos="QB", date=pd.date_range("2023-12-08", periods=1), exp=4.0, age=27.7, e_x_gp_cur=4.0, e_x_team_games_cur=12.0, e_x_ppg_cur=12.3, e_x_dc_rank=1.0, e_x_last_opp_days=3.0, e_x_contract_left=0.0, e_x_lg_pts=26.7)
    f = lambda **k: float(np.asarray(F.bench_qb(np.array([25.0]), _rows(1, **{**b, **k})))[0])
    assert np.isclose(f(), 25) and f(e_x_lg_pts=8.0) < 15 and f(e_x_gp_cur=8.0) < 15


def test_a_poor_playoff_game_raises_nothing():
    """PLAYOFF_POOR (Matthew Stafford, January 19, 2026: 10.2 points against 20.9 a game): the rise that came with it waits; a good game and other news let it through, a fall is not touched"""
    d = pd.date_range("2026-01-12", "2026-02-20"); after = (d >= "2026-01-19")
    def h(pts, V, team=0.0):
        R = pd.DataFrame(dict(sid="1", date=d, e_x_lg_pts=np.where(after, pts, 22.0), e_x_lg_avg=20.0, e_x_lg_n=np.where(after, 18.0, 17.0), e_x_lg_days=np.where(after, (d - pd.Timestamp("2026-01-18")).days, (d - pd.Timestamp("2026-01-11")).days), e_x_new_team=np.where(d >= "2026-02-01", team, 0.0)))
        return pd.Series(F.poor_playoffs(V, R), index=d)
    up = np.where(after, 430.0, 260.0); a = h(10.0, up); assert a["2026-01-18"] == 260 and a["2026-01-19"] < 260 * np.exp(F.CALM_TOTAL + F.PLAYOFF_DAY) + 5 and (a.diff().dropna() >= -1e-9).all()
    g = h(25.0, up); assert 260 * 1.15 < g["2026-01-19"] < 260 * (1 + F.PLAYOFF_GAMES) * 1.05 and g["2026-02-20"] > g["2026-01-19"] and np.allclose(h(25.0, up * 0 + np.where(after, 300.0, 260.0)), np.where(after, 300.0, 260.0)) and h(10.0, up, 1.0)["2026-02-02"] == 430 and np.allclose(h(10.0, np.where(after, 200.0, 260.0)), np.where(after, 200.0, 260.0))
    assert a["2026-01-19"] < h(20.5, up)["2026-01-19"] < 430          # between the two shares: part of it
    late = np.where(d >= "2026-02-04", 371.0, 26.0); assert np.allclose(h(10.0, late), late)          # Brock Purdy, February 2023: a rise two weeks after the game is not the game's
    dear = late * 50; b = h(10.0, dear); assert 1300 <= b["2026-02-20"] < 1300 * np.exp(F.CALM_TOTAL + 32 * F.PLAYOFF_DAY) + 1          # Colston Loveland, February 2026: at a high price it waits too


def test_the_limit_on_one_big_game_outlasts_the_daily_prices():
    """ONE_GAME_LAST: prices go from daily to weekly in late February, which ended the limit in one night (Colston Loveland, February 24, 2026, $2,015 to $2,500)"""
    d = pd.to_datetime(list(pd.date_range("2025-12-28", "2026-02-15")) + list(pd.date_range("2026-02-17", "2026-04-28", freq="7D"))); big = d >= "2026-01-05"
    R = _rows(len(d), pos="TE", date=d, e_x_gp_cur=np.where(big, 16.0, 15.0), e_x_team_games_cur=np.where(big, 17.0, 16.0), e_x_ppg_cur=10.0)
    y = F.one_game(np.where(big, 2000.0, 1000.0), R); assert y[-1] == 2000 and y[8] < 1500 and np.exp(np.diff(np.log(y[8:])).max()) < 1.08


def test_nfl_playoff_games_raise_a_price():
    """PLAYOFF_GAMES (Colston Loveland, January 2026): a good NFL playoff game raises a price, a poor one after it takes part back, the last regular week is not one, and it is gone by the next season"""
    def h(games, y=2026, v=1000.0, start=None, age=24.0, pos="TE"):
        d = pd.date_range(start or f"{y}-01-02", f"{y}-09-05"); n = np.zeros(len(d)) + 15.0; pts = np.zeros(len(d)); ago = np.zeros(len(d))
        for day, q in games: k = d > pd.Timestamp(day); n[k] += 1; pts[k] = q; ago[k] = (d[k] - pd.Timestamp(day)).days
        R = pd.DataFrame(dict(sid="1", date=d, pos=pos, age=age, e_x_lg_pts=pts, e_x_lg_avg=10.0, e_x_lg_n=n, e_x_lg_days=ago)); return pd.Series(F.playoff_games(np.full(len(d), v), R), index=d)
    a = h([("2026-01-10", 23.7)]); assert a["2026-01-10"] == 1000 and np.isclose(a["2026-01-11"], 1000 * (1 + F.PLAYOFF_GAMES))
    b = h([("2026-01-10", 23.7), ("2026-01-18", 9.6)]); assert 1000 < b["2026-01-20"] < a["2026-01-20"]
    assert (h([("2026-01-10", 6.0)]) == 1000).all() and (h([("2026-01-10", 23.7)], v=4000.0) == 4000).all()
    assert (h([("2026-01-10", 23.7)], age=31.4) == 1000).all() and h([("2026-01-10", 23.7)], age=31.4, pos="QB").max() > 1190      # Mike Evans, January 2025
    assert (h([("2026-01-04", 30.0)]) == 1000).all() and (h([("2022-01-09", 30.0)], y=2022) == 1000).all() and (h([("2021-01-03", 30.0)], y=2021) == 1000).all()
    assert h([("2021-01-09", 30.0)], y=2021).max() > 1190 and h([("2022-01-15", 30.0)], y=2022).max() > 1190
    assert (a.iloc[-5:] == 1000).all() and a.pct_change().iloc[20:].abs().max() < .005      # fades, never steps


def test_a_missed_opener_and_camp_lists_do_not_raise_a_price():
    """MISSED_EVE (Chris Godwin Jr., September 9, 2025: the tag and the rise came the same day) and CAMP_HOLD (Jameson Williams, September 2022: on the list since camp, no climb before the season)"""
    v = np.array([69.0, 69, 69, 190, 190, 196]); b = dict(pos="WR", injury=[""] * 3 + ["Out"] * 3, date=pd.date_range("2025-09-06", periods=6), e_x_gp_cur=0.0, e_x_team_games_cur=[0.0] * 3 + [1.0] * 3, e_x_ppg_cur=np.nan)
    assert (F.missed_rise(v, _rows(6, **b)) <= 69 * np.exp(F.MISSED_RISE) + 1e-6).all() and np.allclose(F.missed_rise(v, _rows(6, **{**b, "injury": ""})), v)
    u = np.array([805.0, 805, 840, 900, 955, 980]); c = dict(pos="WR", injury="", date=pd.date_range("2022-08-29", periods=6), e_x_gp_cur=0.0, e_x_team_games_cur=0.0, e_x_ppg_cur=np.nan, e_x_camp_ir=[0.0] + [1.0] * 5)
    assert (F.missed_rise(u, _rows(6, **c)) <= 805 * np.exp(F.MISSED_RISE) + 1e-6).all() and np.allclose(F.missed_rise(u, _rows(6, **{**c, "e_x_camp_ir": 0.0})), u) and np.allclose(F.missed_rise(u[::-1], _rows(6, **c)), u[::-1])


def test_an_average_game_does_not_lower_a_receiver_who_plays():
    """GAME_GOOD_NOW (Khalil Shakir, November 10, 2026): 9.8 points against 9.5 a game"""
    n = 6; gp = np.r_[[7.0] * 3, [8.0] * 3]; b = dict(pos="WR", date=pd.date_range("2026-11-07", periods=n), e_x_gp_cur=gp, e_x_team_games_cur=gp, e_x_ppg_l0=10.4, e_x_l0_games=16.0, e_x_cur_off_pct=.64, e_x_cur_tgt_share=.19, age=26.7)
    f = lambda p, **k: float(F.game_guard(np.where(gp == 7, 70.0, 42.0), _rows(n, **{**b, "e_x_ppg_cur": np.where(gp == 7, 9.5, (9.5 * 7 + p) / 8), **k}))[3])
    assert f(9.8) > 65 and f(7.0) < 45 and f(7.0) <= f(8.8) <= f(9.8)


def test_a_young_passer_who_keeps_his_job():
    """QB_KEPT_JOB (Bryce Young, $1,204 in February 2025 to $285 in July with no news)"""
    d = pd.date_range("2025-02-01", "2025-09-06"); v = np.interp(np.arange(len(d)), [14, 170], [1200.0, 285.0]); b = dict(sid="1", pos="QB", date=d, exp=2.0, e_x_draft_pick=1.0, e_x_l0_games=14.0, e_x_ppg_l0=13.93, e_x_l0_epa_db=-.06, e_x_team_games_cur=0.0, e_x_dc_rank=np.nan)
    f = lambda **k: pd.Series(F.qb_kept_job(v, _rows(len(d), **{**b, **k})), index=d)
    y = f(); assert np.isclose(y["2025-07-15"], 1200 * F.QB_KEPT_JOB, rtol=.02) and y.pct_change().abs().max() < .02 and np.isclose(y["2025-02-10"], 1200)
    for k in (dict(e_x_new_team=1.0), dict(e_x_rookie_qb_pick=5.0), dict(e_x_l0_epa_db=-.14), dict(e_x_draft_pick=100.0), dict(pos="WR"), dict(e_x_team_games_cur=3.0), dict(e_x_dc_rank=2.0)): assert np.allclose(f(**k), v), k


def test_last_seasons_record_is_last_seasons_in_february():
    """team_now_l0 rolls over in late January with the other last-season numbers (Darnell Mooney, February 2022, read Chicago's 2020 record until March 1)"""
    import tempfile
    from pathlib import Path
    from lotg_support import faab_features as X
    G = pd.DataFrame(dict(season=[2020, 2020, 2021, 2021], home_team=["CHI"] * 4, away_team=["GB"] * 4, home_score=[20.0, 20, 10, 10], away_score=[10.0, 10, 20, 20], total_line=44.0, spread_line=[2.0, 2, -4, -4]))
    W = pd.DataFrame(dict(gsis="1", season=2021, week=range(1, 19), team="CHI")); D_ = ["2022-01-10", "2022-02-14", "2022-03-14"]
    with tempfile.TemporaryDirectory() as t:
        G.to_parquet(Path(t) / "games.parquet"); w, im = X.team_now_l0(pd.DataFrame(dict(gsis="1", date=pd.to_datetime(D_))), W, cache=t)
    assert w[0] == 1 and im[0] == 23 and w[1] == 0 and im[1] == 20 and (np.isnan(w[2]) or w[2] == 0)


# --- the price review, forty-sixth round (2026-12-31) ---

def test_this_season_takes_over_gradually():
    """SWITCH_G: 20 points a game this season, 8 last season: no switch at the third game (Oliver: no sharp cutoffs); the cheapest keep it"""
    gp = np.arange(0.0, 8.0); n = len(gp); R = _rows(n, e_x_gp_cur=gp, e_x_team_games_cur=gp, e_x_ppg_cur=20.0, e_x_ppg_l0=8.0); ins = gp >= 1
    y = F.form_now(R, ins, gp, np.full(n, 300.0)); assert y[1] <= 11.1 and y[-1] == 20 and (np.diff(y) >= 0).all() and np.diff(y).max() < 7
    z = F.form_now(R, ins, gp, np.full(n, 5.0)); assert (z[:3] == 8).all() and (z[3:] == 20).all()
    q = F.form_now(_rows(n, e_x_ppg_cur=20.0, e_x_ppg_l0=np.nan), ins, gp, np.full(n, 300.0)); assert np.isnan(q[:3]).all() and (q[3:] == 20).all()


def test_one_bad_game_counts_from_the_day_it_is_read():
    """GAME_FALL_SEEN (Khalil Shakir, November 15 to 17, 2026): the game is read a day before it joins his season line; the limit covers both days, once"""
    b = dict(pos="WR", date=pd.date_range("2026-11-13", periods=6), e_x_gp_cur=[8.0] * 4 + [9.0] * 2, e_x_team_games_cur=[8.0] * 4 + [9.0] * 2, e_x_lg_n=[8.0] * 3 + [9.0] * 3, e_x_lg_days=[4.0, 5, 6, 1, 2, 3], e_x_lg_pts=7.5, e_x_ppg_cur=9.5, e_x_cur_off_pct=.62, age=26.7)
    y = F.one_fall(np.array([100.0, 100, 100, 27, 21, 21]), _rows(6, **b)); assert np.allclose(y[:3], 100) and (y[3:5] > 55).all() and y[3] < 65
    v = np.array([20.0, 20, 20, 20, 9, 9]); two = pd.concat([_rows(6, **b).assign(sid="1"), _rows(6, **{**b, "injury": [""] * 3 + ["Out"] + [""] * 2}).assign(sid="2")], ignore_index=True)
    assert F.one_fall(np.r_[np.full(6, 500.0), v], two)[6:].max() <= 20 + 1e-6                                      # after other news nothing is held, least of all the last man's price
    g = {**b, "date": pd.date_range("2026-11-13", periods=8), "e_x_gp_cur": [8.0] * 2 + [9.0] * 6, "e_x_team_games_cur": 9.0, "e_x_lg_n": [8.0] + [9.0] * 4 + [10.0] * 3, "e_x_lg_days": [6.0, 0, 1, 2, 3, 0, 1, 2], "e_x_lg_pts": [9.0] + [3.0] * 4 + [0.0] * 3, "e_x_lg_xfp": [9.0] + [5.0] * 4 + [0.0] * 3}
    w = F.one_fall(np.array([400.0] + [100.0] * 7), _rows(8, **g)); assert np.allclose(w[1:], 240)                  # a game he sat out starts no second fall (Aaron Jones Sr., November 24, 2023)


def test_repeat_concussions_lower_a_price():
    """CONCUSSIONS (Chris Olave, October 16, 2024): none for the first, more with each, gone after healthy games"""
    f = lambda n, g=0.0: float(F.concussed(np.array([1000.0]), pd.DataFrame(dict(e_x_conc=[n], e_x_conc_games=[g])))[0])
    assert f(0.0, np.nan) == f(1.0) == 1000 and np.isclose(f(2.0), 1000 * (1 - F.CONCUSSIONS[0])) and np.isclose(f(3.0), 1000 * (1 - F.CONCUSSIONS[1])) == np.isclose(f(5.0), f(3.0))
    x = [f(3.0, g) for g in range(0, 16)]; assert (np.diff(x) >= 0).all() and x[-1] == 1000 and max(np.diff(x)) < 20 and f(3.0) < f(2.5) < f(2.0)
    assert F.concussed(np.array([1000.0]), pd.DataFrame(dict(sid=["1"])))[0] == 1000


def test_concussions_are_counted_once_each(tmp_path=None):
    """weekly reports in a row are one concussion, a later one is new; the file adds those who went straight to injured reserve; games since the last one"""
    import tempfile
    from pathlib import Path
    from lotg_support import faab_features as X
    d = Path(tempfile.mkdtemp()); pd.DataFrame([dict(gsis_id="A", season=2024, week=w, report_primary_injury=i) for w, i in ((3, "Concussion"), (4, "Concussion"), (5, "Knee"), (12, "concussion"))]).to_parquet(d / "injuries_2024.parquet")
    gl = pd.DataFrame(dict(gsis="A", known=pd.to_datetime(["2024-10-15", "2024-10-22", "2024-12-10"]), off_pct=.8)); q = pd.DataFrame(dict(gsis=["A"] * 6 + ["B"], date=["2024-09-10", "2024-09-20", "2024-10-23", "2024-11-25", "2026-12-15", "2028-01-10", "2024-11-25"]))
    n, g = X.concussions(q, gl, cache=d); assert n[:4].tolist() == [0, 1, 1, 2] and 0 < n[4] < 2 and n[5] == n[6] == 0 and np.isnan(g[0]) and g[1:4].tolist() == [0, 2, 0] and np.isnan(g[6])
    n, g = X.concussions(q, gl, cache=d, extra=pd.DataFrame(dict(gsis_id=["B"], date=[pd.Timestamp("2024-11-04")]))); assert n[6] == 1 and g[6] == 0
    L = pd.read_csv(F.DATA / "concussions.csv", parse_dates=["date"]); assert L.source.str.startswith("https://").all() and L.gsis_id.str.match(r"00-\d{7}$").all()


def test_a_rookies_price_holds_in_january():
    """CALM_ROOK (Jerry Jeudy, January 29, 2021): a dear rookie's price does not fall overnight when last spring's pick at his position expires; a cheap one is priced again"""
    d = pd.date_range("2021-01-15", "2021-02-10"); off = d >= "2021-01-28"
    R = _rows(len(d), pos="WR", date=d, exp=0.0, injury="", e_x_gp_cur=np.where(off, 0.0, 16.0), e_x_team_games_cur=np.where(off, np.nan, 16.0), e_x_draft_comp=np.where(off, 0.0, 1.0), e_x_lg_n=15.0)
    f = lambda v: F.calm(np.where(off, .75, 1.0) * v, R); a = f(1100.0); assert a[off][0] > 1100 * .9 and np.isclose(f(400.0)[-1], 300)


def test_a_cheap_players_ceiling_follows_him_down():
    """MISSED_DAYS (J.D. McKissic, December 28, 2021)"""
    n = 12; v = np.array([40.0] * 3 + [15.0] * 6 + [38.0] * 3); tg = [10.0] * 3 + [11.0] * 6 + [12.0] * 3; b = dict(pos="RB", injury=[""] * 2 + ["IR"] * 10, e_x_gp_cur=9.0, e_x_team_games_cur=tg, e_x_ppg_cur=8.0, e_x_dc_rank=2.0)
    y = F.missed_rise(v, _rows(n, **b)); assert y[-1] < 20 and F.missed_rise(v * 10, _rows(n, **b))[-1] > 350


def test_a_big_first_game_holds_the_price():
    """GAME_LOW_BIG / GAME_ONE (J.K. Dobbins, September 9, 2024): the day after a 22.9-point first game a $50 back does not fall; after a poor one, or for a passer, nothing is held"""
    d = pd.date_range("2024-09-07", periods=3); v = np.array([50.0, 50.0, 35.0]); f = lambda pos, pts: F.game_guard(v, _rows(3, pos=pos, date=d, injury="", e_x_l0_games=1.0, e_x_ppg_l0=np.nan, e_x_ppg_cur=np.nan, e_x_gp_cur=0.0, e_x_team_games_cur=0.0,
        e_x_lg_n=[np.nan, np.nan, 0.0], e_x_lg_days=[np.nan, np.nan, 0.0], e_x_lg_pts=[np.nan, np.nan, pts]))[-1]
    assert np.isclose(f("RB", 22.9), 50) and np.isclose(f("RB", 9.0), 35) and np.isclose(f("QB", 22.9), 35) and 35 < f("RB", 17.0) < 50


def test_a_teammates_move_only_pulls_its_own_way():
    """CALM_WAY / CALM_SHIFT (Rashid Shaheed, March 2025): a teammate who leaves is no reason to fall, and one who comes lowers the price by that day's part alone"""
    d = pd.date_range("2025-02-20", periods=30); base = np.r_[np.full(10, 100.0), np.full(20, 50.0)]; b = dict(pos="WR", date=d, exp=3.0, injury="", e_x_gp_cur=0.0, e_x_team_games_cur=np.nan, e_x_lg_n=np.nan)
    f = lambda v, vac: F.calm(v, _rows(30, e_x_vacated=vac, **b)); quiet = f(base, 0.0); left = f(base, np.r_[np.zeros(10), np.full(20, .06)]); assert quiet[10] > 80 and np.allclose(left, quiet)
    came = f(np.r_[base[:20], np.full(10, 45.0)], np.r_[np.zeros(20), np.full(10, -.08)]); assert came[20] > 60 and came[20] < quiet[20]


def test_the_crowded_room_comes_in_over_weeks():
    """WR_CROWD_DAYS (Amari Cooper, May 7, 2024)"""
    d = pd.to_datetime(["2024-04-30", "2024-05-02", "2024-05-20", "2024-06-20"]); y = F.wr_crowd(np.full(4, 200.0), _rows(4, pos="WR", date=d, exp=8.0, e_x_gp_cur=0.0, e_x_team_games_cur=np.nan, e_x_vacated=-.2))
    assert y[0] == 200 and y[1] > 195 and 150 < y[2] < y[1] and np.isclose(y[3], 150)


def test_a_proven_backs_unsigned_ceiling_is_higher():
    """UNSIGNED_BACK (Oliver, December 31, 2026: Leonard Fournette 2023, Joe Mixon 2026): $8 for a back with a top-6 season in four years who has led a backfield; $4 for everyone else, and for him by December"""
    d = pd.to_datetime(["2023-10-18", "2023-10-18", "2023-10-18", "2023-10-18", "2023-10-18", "2023-12-28"]); k = dict(pos=["RB", "RB", "WR", "RB", "RB", "RB"], date=d, e_x_unsigned=1.0, age=[28.8, 28.8, 28.8, 34.0, 28.8, 28.8],
        e_x_best_rank_4y=[6.0, 40.0, 6.0, 6.0, 9.0, 6.0], e_x_starter_3y=[2.0, 2.0, 2.0, 2.0, 2.0, 2.0])
    y = F.unsigned_cap(np.full(6, 200.0), _rows(6, **k)); assert np.allclose(y[[1, 2, 3, 5]], 4) and 5 < y[0] < F.UNSIGNED_BACK and 4 < y[4] < y[0]
    early = F.unsigned_ceiling(_rows(1, pos="RB", e_x_unsigned=1.0, age=28.8, e_x_best_rank_4y=6.0, e_x_starter_3y=2.0), np.array([14.0])); assert np.isclose(early[0], F.UNSIGNED_BACK)


def test_nobodys_next_team_is_known_at_kickoff():
    """offseason_teams' first_week (Leonard Fournette, September 4, 2023): a man on no week-1 roster joins in the week he first is on one"""
    from lotg_support import faab_features as X
    rt = pd.DataFrame([("late", 2022, "TB", "TB"), ("late", 2023, "BUF", "BUF"), ("week1", 2022, "TB", "TB"), ("week1", 2023, "BUF", "BUF")], columns=["gsis", "season", "first_team", "last_team"]).set_index(["gsis", "season"])
    fw = pd.Series([1, 9, 1, 1], index=rt.index); z = pd.Timestamp(X.KO[2023]).normalize() - pd.Timedelta(days=3); m = X.offseason_teams(rt, first_week=fw)
    assert m.loc[("late", 2023), "joined"] == z + pd.Timedelta(days=56) and m.loc[("week1", 2023), "joined"] == z and m.loc[("late", 2023), "left"] < z
    assert X.offseason_teams(rt).loc[("late", 2023), "joined"] == z

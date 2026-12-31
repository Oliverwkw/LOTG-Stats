"""Dated stats features for the FAAB value base (the e_x_* columns): weekly usage, efficiency and status, team
strength, competition, durability, finishes and track record, awards, pre-NFL profile and off-field status, each
counted only from when it was known.

  build_store()            cached downloads (lotg_support.faab_data) -> parquet feature store in .cache/faab/xf/
  load_store(); add_x(df)  attach e_x_* columns to any frame with gsis + date, as known on that date

Moved from the research scripts (xfeat / awards / xfinish / xjoin) with paths parameterised and the logic unchanged,
so the base reproduces. Committed inputs: data/suspensions.csv, data/faab_value/offfield_events.csv (retirements,
legal, left-the-team, dated) and data/faab_value/awards.csv (the parsed awards; used when the Wikipedia pages are not
cached, and rewritten by build_store when a fresh parse finds at least as many rows).
"""
from __future__ import annotations

import glob
import json
import re
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd


COLLEGE_MIN = 1000      # players with college usage below which the feature store refuses to build (normal: ~2,250)


def id_str(x):
    """ids as plain integer strings ("4027873", never "4027873.0"); non-numeric ids kept as text, blanks None"""
    x = pd.Series(x)
    num = pd.to_numeric(x, errors="coerce")
    out = np.where(num.notna() & (num == num.round()), num.astype("Int64").astype(str), x.astype(str))
    # pd.isna(v): pandas 3's astype(str) keeps a missing value as NaN (not the text "None"), so a None id came back as nan
    return [None if (pd.isna(v) or v in ("nan", "None", "<NA>", "")) else v for v in out]

from . import faab_data as D
from . import faab_frame as kp

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "faab_value"
XF_DIR = D.CACHE / "xf"
KO_ALL = {2016: "2016-09-08", 2017: "2017-09-07", 2018: "2018-09-06", 2019: "2019-09-05", 2020: "2020-09-10", 2021: "2021-09-09",
          2022: "2022-09-08", 2023: "2023-09-07", 2024: "2024-09-05", 2025: "2025-09-04", 2026: "2026-09-10", 2027: "2027-09-09"}
KO = {k: pd.Timestamp(v) for k, v in KO_ALL.items()}


# ------------------------------------------------------------------ weekly / team / static
def build_week(X, FC, OUT, years):
    """xf_week / xf_team / xf_bodyparts / xf_roster_first / xf_last_season / xf_games / xf_static in OUT"""
    YEARS = years
    KO = {k: v for k, v in KO_ALL.items()}
    P = pd.read_parquet(f"{X}/players.parquet")
    PFR2G = dict(zip(P.pfr_id, P.gsis_id)); ESPN2G = dict(zip(id_str(P.espn_id), P.gsis_id))
    def key(d):
        """season / week as int, gsis as str, so every source joins"""
        d = d.copy()
        for c in ("season", "week"):
            if c in d: d[c] = pd.to_numeric(d[c], errors="coerce")
        d = d.dropna(subset=[c for c in ("season", "week") if c in d])
        for c in ("season", "week"):
            if c in d: d[c] = d[c].astype(int)
        if "gsis" in d: d["gsis"] = d.gsis.astype(str)
        return d
    def rd(f):
        try: return pd.read_parquet(f"{X}/{f}.parquet")
        except Exception: return None

    # ---------------------------------------------------------------- weekly
    wk = []
    for y in YEARS:
        e = rd(f"ep_weekly_{y}")
        if e is None: continue
        e = e[e.week <= 18]
        g = e.groupby(["player_id", "season", "week"]).agg(
            xfp=("total_fantasy_points_exp", "sum"), fp=("total_fantasy_points", "sum"),
            tgt=("rec_attempt", "sum"), car=("rush_attempt", "sum"), att=("pass_attempt", "sum"), ay=("rec_air_yards", "sum"),
            rz=("rec_touchdown_exp", "sum"), team=("posteam", "first"),
            tgt_t=("rec_attempt_team", "first"), car_t=("rush_attempt_team", "first"), ay_t=("rec_air_yards_team", "first"),
            xfp_t=("total_fantasy_points_exp_team", "first"), recyd=("rec_yards_gained", "sum")).reset_index().rename(columns={"player_id": "gsis"})
        wk.append(g)
    W = pd.concat(wk, ignore_index=True)
    # snaps (pfr ids) -> offense / defense / special teams
    sn, snap_tw = [], []
    for y in YEARS:
        try: s = pd.read_csv(f"{FC}/snap_{y}.csv", low_memory=False)
        except FileNotFoundError: continue
        s = s[s.game_type == "REG"]; s["gsis"] = s.pfr_player_id.map(PFR2G)
        snap_tw.append(s[["team", "season", "week"]].drop_duplicates())     # team-weeks whose snap counts are published
        sn.append(s.groupby(["gsis", "season", "week"]).agg(off=("offense_snaps", "sum"), off_pct=("offense_pct", "max"), dfn=("defense_snaps", "sum"),
                                                              dfn_pct=("defense_pct", "max"), st_pct=("st_pct", "max")).reset_index())
    W = key(W).merge(key(pd.concat(sn)), on=["gsis", "season", "week"], how="outer")
    # routes: pass plays on the field (participation; time_to_throw present = dropback)
    rt = []
    for y in YEARS:
        pp = rd(f"pbp_participation_{y}")
        if pp is None: continue
        pp = pp[pp.time_to_throw.notna() & pp.offense_players.notna()]
        wkn = pp.nflverse_game_id.str.split("_").str[1].astype(int)
        ex = pp.assign(week=wkn, season=y).assign(p=pp.offense_players.str.split(";")).explode("p")
        rt.append(ex.groupby(["p", "season", "week"]).size().rename("routes").reset_index().rename(columns={"p": "gsis"}))
    if rt: W = key(W).merge(key(pd.concat(rt)), on=["gsis", "season", "week"], how="left")
    # NGS (weekly rows week >= 1)
    for f, cols in [("ngs_receiving", {"avg_separation": "sep", "avg_yac_above_expectation": "yacoe"}),
                    ("ngs_rushing", {"rush_yards_over_expected_per_att": "ryoe", "percent_attempts_gte_eight_defenders": "box8"}),
                    ("ngs_passing", {"completion_percentage_above_expectation": "cpoe", "aggressiveness": "aggr", "avg_time_to_throw": "ttt"})]:
        n = rd(f); n = n[(n.week >= 1) & (n.season_type == "REG")].rename(columns={"player_gsis_id": "gsis", **cols})
        W = key(W).merge(key(n[["gsis", "season", "week"] + list(cols.values())].drop_duplicates(["gsis", "season", "week"])), on=["gsis", "season", "week"], how="left")
    # PFR advanced
    adv = []
    for y in range(2018, 2027):
        parts = []
        for t, cols in [("rec", {"receiving_broken_tackles": "brk_rec", "receiving_drop": "drops"}),
                        ("rush", {"rushing_broken_tackles": "brk_rush", "rushing_yards_after_contact": "yaco", "carries": "car_pfr"}),
                        ("pass", {"passing_bad_throws": "bad", "times_pressured": "press"})]:
            a = rd(f"advstats_week_{t}_{y}")
            if a is None: continue
            a = a[a.game_type == "REG"].assign(gsis=lambda d: d.pfr_player_id.map(PFR2G)).rename(columns=cols)
            parts.append(a[["gsis", "season", "week"] + list(cols.values())].groupby(["gsis", "season", "week"]).sum().reset_index())
        if parts:
            m = parts[0]
            for q in parts[1:]: m = m.merge(q, on=["gsis", "season", "week"], how="outer")
            adv.append(m)
    W = key(W).merge(key(pd.concat(adv)), on=["gsis", "season", "week"], how="left")
    # roster status and injury reports
    ro, ij = [], []
    for y in YEARS:
        r = rd(f"roster_weekly_{y}")
        if r is not None:
            r = r[r.game_type == "REG"] if "game_type" in r else r
            r = r.assign(status=covid_status(r))
            ro.append(r[["gsis_id", "season", "week", "status", "team"]].rename(columns={"gsis_id": "gsis", "team": "r_team"}).drop_duplicates(["gsis", "season", "week"]))
        i = rd(f"injuries_{y}")
        if i is not None:
            i = i[i.game_type == "REG"]
            ij.append(i[["gsis_id", "season", "week", "report_status", "report_primary_injury"]].rename(columns={"gsis_id": "gsis"}).drop_duplicates(["gsis", "season", "week"]))
    W = key(W).merge(key(pd.concat(ro)), on=["gsis", "season", "week"], how="outer").merge(pd.concat(ij), on=["gsis", "season", "week"], how="left")
    W = W[W.gsis.notna() & (W.gsis != "nan") & (W.gsis != "None")]
    # big weeks (20+ PPR; 25+ for QBs) from the weekly stat files
    bw = []
    for y in YEARS:
        try: w = pd.read_csv(f"{FC}/wk_{y}.csv", low_memory=False, usecols=["player_id", "position", "season", "week", "season_type", "fantasy_points_ppr", "attempts", "sacks_suffered", "passing_epa", "rushing_epa", "receiving_epa", "passing_tds", "rushing_tds", "receiving_tds", "carries", "rushing_yards", "targets", "receptions", "passing_yards"])
        except FileNotFoundError: continue
        w = w[w.season_type == "REG"]
        thr = np.where(w.position == "QB", 25.0, 20.0)
        bw.append(w.assign(gsis=w.player_id, big=(w.fantasy_points_ppr >= thr).astype(float), good=(w.fantasy_points_ppr >= thr * 0.75).astype(float),
                           dropbacks=w.attempts.fillna(0) + w.sacks_suffered.fillna(0), pass_epa=w.passing_epa, skill_epa=w.rushing_epa.fillna(0) + w.receiving_epa.fillna(0),
                           ppr=w.fantasy_points_ppr, ppr2=w.fantasy_points_ppr ** 2, td_pts=6 * (w.rushing_tds.fillna(0) + w.receiving_tds.fillna(0)) + 4 * w.passing_tds.fillna(0),
                           rush_car=w.carries, rush_yds=w.rushing_yards, gl_tgt=w.targets, rec=w.receptions, pass_yds=w.passing_yards)
                  [["gsis", "season", "week", "big", "good", "dropbacks", "pass_epa", "skill_epa", "ppr", "ppr2", "td_pts", "rush_car", "rush_yds", "gl_tgt", "rec", "pass_yds"]])
    W = key(W).merge(key(pd.concat(bw)), on=["gsis", "season", "week"], how="left")
    W["played"] = (W.off.fillna(0) + W.dfn.fillna(0) > 0) | W.xfp.notna()
    W["inj_out"] = W.report_status.isin(["Out", "Doubtful"]) | W.status.isin(["RES", "PUP"])
    W["on_ir"] = W.status.isin(["RES", "PUP"])
    W["exempt"] = W.status.isin(["EXE"])                        # excused absence (personal leave / exempt list)
    W["no_team"] = W.status.isna() & ~W.played
    # healthy scratch: no injury report at all (not even Questionable) and no offensive/defensive snap in a game his team
    # played with published snap counts: game-day inactive (INA), or active and dressed but used only on special teams
    # (Oliver 2026-11-24, Eli Stowers week 11: 0 offensive snaps, 20 on special teams, "should count as a healthy scratch
    # even if he was technically active"). Active with no snap of any kind is left out: that is a pregame injury
    # (Ladd McConkey week 9, back spasms). Defensive snaps count as playing (two-way players, Travis Hunter).
    stw = pd.concat(snap_tw).assign(snap_pub=True) if snap_tw else pd.DataFrame(columns=["team", "season", "week", "snap_pub"])
    pub = W[["r_team", "season", "week"]].merge(stw.rename(columns={"team": "r_team"}), on=["r_team", "season", "week"], how="left").snap_pub.fillna(False).astype(bool).values
    W["scratch"] = ((W.status == "INA") | ((W.status == "ACT") & (W.st_pct.fillna(0) > 0))) & W.report_status.isna() & ~W.inj_out & ~W.played & pub
    W["known"] = pd.to_datetime(W.season.map(KO)) + pd.to_timedelta(7 * (W.week - 1) + 5, unit="D")

    # season-to-date per player: sums and weighted means
    W = W.sort_values(["gsis", "season", "week"])
    SUMS = ["exempt", "ppr", "ppr2", "td_pts", "dropbacks", "pass_epa", "skill_epa", "big", "good", "xfp", "fp", "tgt", "car", "att", "ay", "rz", "tgt_t", "car_t", "ay_t", "xfp_t", "recyd", "off", "dfn", "routes",
            "brk_rec", "brk_rush", "drops", "yaco", "car_pfr", "bad", "press", "played", "inj_out", "on_ir", "no_team", "scratch"]
    for c in SUMS:
        if c in W: W[c] = W[c].astype(float)
    g = W.groupby(["gsis", "season"])
    C = W[["gsis", "season", "week", "known"]].copy()
    for c in SUMS:   # running season totals, carried through weeks with no row from that source
        if c in W: C[c] = g[c].cumsum(); C[c] = C[c].groupby([W.gsis, W.season]).ffill()
    for c, wcol in [("sep", "tgt"), ("yacoe", "tgt"), ("ryoe", "car"), ("box8", "car"), ("cpoe", "att"), ("aggr", "att"), ("ttt", "att"),
                    ("off_pct", None), ("dfn_pct", None), ("st_pct", None)]:
        if c not in W: continue
        w = W[wcol].fillna(0) if wcol else W[c].notna().astype(float)
        num = (W[c].fillna(0) * w).groupby([W.gsis, W.season]).cumsum(); den = w.where(W[c].notna(), 0).groupby([W.gsis, W.season]).cumsum()
        C[c] = num / den.replace(0, np.nan)
    _ir = W.on_ir.fillna(0).astype(bool); _prev = _ir.groupby([W.gsis, W.season]).shift().fillna(False).astype(bool)
    C["ppr_max"] = W.ppr.fillna(0).groupby([W.gsis, W.season]).cummax()        # best single game so far this season
    C["ir_onsets"] = (_ir & ~_prev).astype(float).groupby([W.gsis, W.season]).cumsum()
    C["body_parts"] = W.groupby(["gsis", "season"]).report_primary_injury.transform(lambda s: s.where(W.loc[s.index, "inj_out"]).expanding().apply(lambda _: 0, raw=True)) if False else np.nan
    bp = W[W.inj_out.fillna(0).astype(bool) & W.report_primary_injury.notna()].groupby(["gsis", "season"]).report_primary_injury.nunique().rename("bp_season")
    C["weeks"] = C.week
    tm = W.dropna(subset=["team"]).drop_duplicates(["team", "season", "week"])[["team", "season", "week", "xfp_t"]].sort_values(["team", "season", "week"])
    tm["t_xfp_cum"] = tm.groupby(["team", "season"]).xfp_t.cumsum(); tm["t_games"] = tm.groupby(["team", "season"]).cumcount() + 1
    tm[["team", "season", "week", "t_xfp_cum", "t_games"]].to_parquet(f"{OUT}/xf_team.parquet")
    C["team"] = W.groupby(["gsis", "season"]).team.ffill().values
    pos_of = dict(zip(P.gsis_id.astype(str), P.position)); bd = dict(zip(P.gsis_id.astype(str), pd.to_datetime(P.birth_date, errors="coerce")))
    K = C[["gsis", "season", "week", "known", "team"]].copy(); K["off_pct"] = C.off_pct; K["pos"] = K.gsis.map(pos_of)
    K = K.dropna(subset=["team", "off_pct"]); K = K[K.pos.isin(["QB", "RB", "WR", "TE"])]
    K["r"] = K.groupby(["team", "season", "week", "pos"]).off_pct.rank(ascending=False, method="first")
    top = K[K.r <= 2].pivot_table(index=["team", "season", "week", "pos"], columns="r", values=["off_pct", "gsis"], aggfunc="first")
    top.columns = [f"{a}{int(b)}" for a, b in top.columns]; top = top.reset_index()
    K = K.merge(top, on=["team", "season", "week", "pos"], how="left")
    K["comp_gsis"] = np.where(K.gsis == K.gsis1, K.gsis2, K.gsis1); K["comp_share"] = np.where(K.gsis == K.gsis1, K.off_pct2, K.off_pct1)
    K["comp_age"] = (K.known - K.comp_gsis.map(bd)).dt.days / 365.25
    C = C.merge(K[["gsis", "season", "week", "comp_share", "comp_age"]], on=["gsis", "season", "week"], how="left")
    C.to_parquet(f"{OUT}/xf_week.parquet"); bp.reset_index().to_parquet(f"{OUT}/xf_bodyparts.parquet")
    gl_cols = [c for c in ["gsis", "season", "week", "known", "team", "ppr", "off_pct", "rush_car", "rush_yds", "gl_tgt", "rec", "pass_yds"] if c in W]
    W.loc[W.played.astype(bool), gl_cols].to_parquet(f"{OUT}/xf_gamelog.parquet")      # one row per game played (game_form)
    W.loc[W.inj_out.fillna(False).astype(bool), ["gsis", "season", "week", "known"]].to_parquet(f"{OUT}/xf_injweeks.parquet")   # weeks out / on IR (since_injury)
    print("weekly", C.shape, "players", C.gsis.nunique())

    # ---------------------------------------------------------------- roster presence: first week on any NFL roster each season, last season on one
    # (2026-12-13, step 2 class D) a week listed as reserve/retired (RET) or released (CUT) is not a roster week: Drew
    # Brees (RET, NO, all 2021) and Derek Carr (RET, NO, all 2025) kept "last roster season" a year past retiring, so
    # neither read as out of the league
    OFF_ROSTER = ("RET", "CUT")
    RETIRED = []                                                             # (gsis, season) seen only as RET / CUT
    RP = []
    for y in YEARS:
        r = rd(f"roster_weekly_{y}")
        if r is None: continue
        r = r[(r.game_type == "REG") if "game_type" in r else slice(None)]
        if "status" in r:
            off = r.status.isin(OFF_ROSTER)
            RETIRED.append(r.loc[off, ["gsis_id"]].assign(season=y)); r = r[~off]
        r = r.sort_values("week"); g_ = r.groupby("gsis_id")
        RP.append(pd.DataFrame({"first_week": g_.week.min(), "first_team": g_.team.first(), "last_team": g_.team.last()}).reset_index().assign(season=y).rename(columns={"gsis_id": "gsis"}))
    RP = pd.concat(RP); RP.to_parquet(f"{OUT}/xf_roster_first.parquet")
    RW = []                                                                   # every REG week's team (rookie_backup_spend)
    for y in YEARS:
        r = rd(f"roster_weekly_{y}")
        if r is None: continue
        r = r[(r.game_type == "REG") if "game_type" in r else slice(None)]
        if "status" in r: r = r[~r.status.isin(OFF_ROSTER)]
        RW.append(r[["gsis_id", "season", "week", "team"] + [c for c in ("draft_club",) if c in r]].rename(columns={"gsis_id": "gsis"}))
    pd.concat(RW).dropna(subset=["gsis"]).astype({"gsis": str}).to_parquet(f"{OUT}/xf_roster_team.parquet")
    LSx = RP.groupby("gsis").season.max()
    if RETIRED:                                   # only ever listed RET / CUT in these seasons: out since before the first one
        RT_ = pd.concat(RETIRED).rename(columns={"gsis_id": "gsis"}).dropna(subset=["gsis"]).groupby("gsis").season.min() - 1
        LSx = pd.concat([LSx, RT_[~RT_.index.isin(LSx.index)]])
    LSx.rename("last_roster_season").rename_axis("gsis").reset_index().to_parquet(f"{OUT}/xf_last_season.parquet"); print("roster presence", RP.shape)

    # ---------------------------------------------------------------- team strength by date (schedules + betting lines)
    G = rd("games"); G = G[G.season >= 2015]
    G["gameday"] = pd.to_datetime(G.gameday)
    rows = []
    for side, opp in (("home", "away"), ("away", "home")):
        sp = np.where(side == "home", -G.spread_line, G.spread_line)       # spread_line > 0 = home favoured
        rows.append(pd.DataFrame({"team": G[f"{side}_team"], "season": G.season, "game_type": G.game_type, "gameday": G.gameday,
                                  "pts": G[f"{side}_score"], "opp_pts": G[f"{opp}_score"], "implied": G.total_line / 2 - sp / 2 * (1 if side == "home" else 1),
                                  "coach": G[f"{side}_coach"] if f"{side}_coach" in G else None}))
    T = pd.concat(rows, ignore_index=True)
    T["implied"] = np.where(T.team.isin(G.home_team), T.implied, T.implied)
    T["win"] = (T.pts > T.opp_pts).astype(float).where(T.pts.notna())
    depth = {"WC": 1, "DIV": 2, "CON": 3, "SB": 4}
    T["depth"] = T.game_type.map(depth).fillna(0) + ((T.game_type == "SB") & (T.win == 1)).astype(float)
    T.to_parquet(f"{OUT}/xf_games.parquet"); print("team-games", T.shape)

    # ---------------------------------------------------------------- pre-NFL static
    cb = rd("combine"); dp = rd("draft_picks")
    st = P[["gsis_id", "birth_date", "college_name", "college_conference", "draft_year", "draft_pick", "espn_id", "pfr_id", "position"]].rename(columns={"gsis_id": "gsis"})
    cb = cb.assign(gsis=cb.pfr_id.map(PFR2G))
    def ht_in(h):
        try: a, b = str(h).split("-"); return int(a) * 12 + int(b)
        except Exception: return np.nan
    cb["ht_in"] = cb.ht.map(ht_in)
    cb["speed"] = cb.wt * 200 / cb.forty ** 4
    st = st.merge(cb.dropna(subset=["gsis"])[["gsis", "ht_in", "wt", "forty", "vertical", "broad_jump", "cone", "shuttle", "speed"]].drop_duplicates("gsis"), on="gsis", how="left")
    st = st.merge(dp.dropna(subset=["gsis_id"])[["gsis_id", "age"]].rename(columns={"gsis_id": "gsis", "age": "draft_age"}).drop_duplicates("gsis"), on="gsis", how="left")
    P5 = {"SEC", "Big Ten", "Big 12", "ACC", "Pac-12"}
    st["p5"] = st.college_conference.isin(P5).astype(float)
    # college usage (ESPN ids carry over from college to the NFL)
    us = pd.concat([pd.read_parquet(f) for f in glob.glob(f"{X}/cfb/usage_players_*.parquet")], ignore_index=True)
    us = us[us.player_id.notna()]                    # (a blank id matched whichever NFL player has a blank ESPN id)
    # (2026-12-04: sportsdataverse's refreshed files carry player_id as a float, 4027873.0, which matched no ESPN id
    # and silently dropped every college-usage row) both sides as plain integer strings
    us["gsis"] = pd.Series(id_str(us.player_id), index=us.index).map(ESPN2G); us = us.dropna(subset=["gsis"])
    # one row per player and season: his team's row, the one with the most opportunities (an all-star game is a row
    # of its own; picking between them by sort order changed past values whenever nflverse's player table changed)
    us = (us.assign(_o=us.opportunities.astype(float).fillna(-1), _t=us.touches.astype(float).fillna(-1), _p=us.pos_team.astype(str))
          .sort_values(["gsis", "season", "_o", "_t", "_p"], kind="mergesort").drop_duplicates(["gsis", "season"], keep="last")
          .drop(columns=["_o", "_t", "_p"]))
    us = us.merge(st[["gsis", "birth_date", "draft_year"]], on="gsis", how="left")
    us = us[us.season < us.draft_year.fillna(9999)]
    us["age_s"] = (pd.to_datetime(us.season.astype(str) + "-09-01") - pd.to_datetime(us.birth_date)).dt.days / 365.25
    us["share"] = us[["target_share", "touch_share"]].max(axis=1)
    last = us.sort_values(["gsis", "season"], kind="mergesort").groupby("gsis").tail(1).set_index("gsis")
    bo = us[us.share >= 0.20].sort_values(["gsis", "season"], kind="mergesort").groupby("gsis").head(1).set_index("gsis").age_s
    cu = pd.DataFrame({"c_last_tgt_share": last.target_share, "c_last_touch_share": last.touch_share, "c_last_epa_opp": last.epa_per_opportunity,
                       "c_max_share": us.groupby("gsis").share.max(), "c_breakout_age": bo, "c_seasons": us.groupby("gsis").season.nunique(),
                       "c_rz_share": last.rz_touches / last.team_touches.replace(0, np.nan)})
    st = st.merge(cu, left_on="gsis", right_index=True, how="left")
    st.to_parquet(f"{OUT}/xf_static.parquet"); print("static", st.shape, "with college usage", st.c_max_share.notna().sum(), "with combine", st.forty.notna().sum())
    # a source whose format changes must stop the rebuild, not quietly value everyone without it (2026-12-04: 2,247 -> 0)
    if len(us) and st.c_max_share.notna().sum() < COLLEGE_MIN:
        raise RuntimeError(f"college usage matched only {st.c_max_share.notna().sum()} players (< {COLLEGE_MIN}): check the "
                           "sportsdataverse usage files' ids / columns")


# ------------------------------------------------------------------ awards (Wikipedia)
def build_awards(X, OUT):
    """xf_awards.parquet: (gsis, season, award, known) from the cached Wikipedia wikitext"""
    P = pd.read_parquet(f"{X}/players.parquet")
    def norm(s):
        s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
        s = re.sub(r"\(.*?\)", "", s); s = re.sub(r"\b(jr|sr|ii|iii|iv)\b\.?", "", s.lower())
        return re.sub(r"[^a-z]", "", s)
    P["k"] = P.display_name.map(norm)
    P["ck"] = P.college_name.fillna("").map(norm)
    BY = P.groupby("k")
    def wt(f):
        t = json.load(open(f))["parse"]["wikitext"]["*"]
        t = re.sub(r"\{\{sortname\|([^|}]+)\|([^|}]+)(?:\|[^}]*)?\}\}", lambda m: f"[[{m.group(1)} {m.group(2)}]]", t)   # {{sortname|First|Last}} -> [[First Last]]
        return re.sub(r"<ref[^>]*?/>|<ref.*?</ref>", "", t, flags=re.S)
    def links(txt): return [m.split("|")[-1] for m in re.findall(r"\[\[([^\]]+)\]\]", txt) if not m.startswith(("File:", "Image:"))]
    def match(name, season, college=None, pos=None):
        k = norm(name)
        if k not in BY.groups: return None
        c = BY.get_group(k)
        if college is not None:   # a college award goes to someone drafted 1-4 years later
            c = c[c.draft_year.between(season + 1, season + 4)]
            if norm(college) and len(c) > 1: c = c[c.ck.str.contains(norm(college)[:6])] if c.ck.str.contains(norm(college)[:6]).any() else c
            if not len(c): return None
        else:
            c = c[(c.rookie_season.fillna(0) <= season) & (c.last_season.fillna(9999) >= season)] if len(c) > 1 else c
        if pos is not None and len(c) > 1: c = c[c.position.isin(pos)] if c.position.isin(pos).any() else c
        return c.gsis_id.iloc[0] if len(c) == 1 or (len(c) > 1 and c.gsis_id.nunique() == 1) else (c.gsis_id.iloc[0] if len(c) else None)
    rows = []
    FANT = {"QB", "RB", "WR", "TE", "FB"}
    # All-Pro by season page
    for f in sorted(glob.glob(f"{X}/wiki/*_All-Pro_Team.json")):
        y = int(re.search(r"(\d{4})_All", f).group(1)); t = wt(f)
        for line in t.split("\n|-"):
            if not re.search(r"Quarterback|Running back|Wide receiver|Tight end", line): continue
            cells = line.split("\n|")
            for cell in cells[1:]:
                for chunk in re.split(r"<br\s*/?>", cell):
                    ls = links(chunk)
                    if not ls: continue
                    name = ls[0]; tag = re.search(r"\((AP[^)]*)\)", chunk)
                    if not tag: continue
                    tier = "allpro2" if "AP-2" in tag.group(1) else ("allpro1" if re.search(r"\bAP\b(?!-)", tag.group(1)) else None)
                    if tier:
                        g = match(name, y)
                        if g: rows.append((g, y, tier, f"{y + 1}-01-15"))
    # AP season awards and college awards: rows with a year then a player link
    AW = {"AP_NFL_Most_Valuable_Player": ("mvp", False), "AP_NFL_Offensive_Player_of_the_Year": ("opoy", False),
          "AP_NFL_Offensive_Rookie_of_the_Year": ("oroy", False), "AP_NFL_Comeback_Player_of_the_Year": ("cpoy", False),
          "List_of_Heisman_Trophy_winners": ("heisman", True), "Biletnikoff_Award": ("biletnikoff", True), "Doak_Walker_Award": ("doak_walker", True),
          "John_Mackey_Award": ("mackey", True), "Davey_O_Brien_Award": ("obrien", True), "Maxwell_Award": ("maxwell", True), "Walter_Camp_Award": ("walter_camp", True)}
    for page, (aw, college) in AW.items():
        try: t = wt(f"{X}/wiki/{page}.json")
        except Exception: continue
        for line in t.split("\n|-"):
            ym = re.search(r"\b(20[01]\d|202[0-6])\b", line)
            if not ym: continue
            y = int(ym.group(1))
            if y < 2010: continue
            ls = [l for l in links(line[ym.end():]) if not re.search(r"season|football|NFL|team|College|University|\d{4}", l)]
            if not ls: continue
            g = match(ls[0], y, college=(ls[1] if college and len(ls) > 1 else ("" if college else None)))
            if g:
                rows.append((g, y, aw, f"{y}-12-15" if college else f"{y + 1}-02-10"))
                if aw == "heisman" and re.search(r"\]\]\s*/\s*\[\[", line): rows.append((g, y, "multi_position", f"{y}-12-15"))   # e.g. CB/WR
    # Heisman finalists from season pages (where they exist)
    for f in sorted(glob.glob(f"{X}/wiki/*_Heisman_Trophy.json")):
        try: t = wt(f)
        except Exception: continue
        y = int(re.search(r"(\d{4})_Heis", f).group(1))
        for line in t.split("\n|-")[:12]:
            ls = [l for l in links(line) if not re.search(r"season|football|team|College|University|\d{4}", l)]
            if ls:
                g = match(ls[0], y, college="")
                if g: rows.append((g, y, "heisman_finalist", f"{y}-12-15"))
    A = pd.DataFrame(rows, columns=["gsis", "season", "award", "known"]).drop_duplicates(["gsis", "season", "award"])
    A.to_parquet(f"{OUT}/xf_awards.parquet")
    return A


# ------------------------------------------------------------------ finishes
def build_finish(FC, OUT, last):
    """xf_finish.parquet: finishes and track record known after each completed season, through last"""
    s = []
    for y in range(2014, last + 1):
        try: d = pd.read_csv(f"{FC}/sp_{y}.csv", low_memory=False, usecols=["player_id", "position", "season", "games", "fantasy_points_ppr"])
        except FileNotFoundError: continue
        s.append(d[d.position.isin(["QB", "RB", "WR", "TE"])])
    S = pd.concat(s).groupby(["player_id", "season", "position"], as_index=False).sum()
    S["ppg"] = S.fantasy_points_ppr / S.games.replace(0, np.nan)
    S = S[S.games >= 8].copy(); S["rank"] = S.groupby(["season", "position"]).ppg.rank(ascending=False)
    rows = []
    for g, d in S.groupby("player_id"):
        d = d.set_index("season").sort_index()
        for y in range(int(d.index.min()), last + 1):
            rk = {yy: d["rank"].get(yy, np.nan) for yy in range(y - 9, y + 1)}
            def streak(k):
                n = 0
                for yy in range(y, y - 10, -1):
                    if rk.get(yy, np.nan) <= k: n += 1
                    else: break
                return n
            pos = d.position.iloc[0]; start = {"QB": 16, "RB": 24, "WR": 30, "TE": 12}.get(pos, 24)
            rows.append((g, y, streak(2), streak(5), streak(12), sum(rk.get(yy, 99) <= 12 for yy in range(y - 5, y + 1)), sum(rk.get(yy, 99) <= 5 for yy in range(y - 5, y + 1)),
                         sum(rk.get(yy, 99) <= start for yy in range(y - 2, y + 1))))
    F = pd.DataFrame(rows, columns=["gsis", "season", "streak2", "streak5", "streak12", "top12_6y", "top5_6y", "starter_3y"])
    F.to_parquet(f"{OUT}/xf_finish.parquet")
    return F


# ------------------------------------------------------------------ as known on a date (xjoin)
def load_store(XF=None):
    """read the feature store built by build_store() into this module (add_x reads it)"""
    global C, FIN, BP, ST, TM, TMF, FN, GT, GT_SEAS, RF, RT, LS, SUSP, OFF, AW, GL, RW, IW
    XF = str(XF or XF_DIR)
    C = pd.read_parquet(f"{XF}/xf_week.parquet"); C["known"] = pd.to_datetime(C.known); C["gsis"] = C.gsis.astype(str)
    FIN = C.sort_values("week").groupby(["gsis", "season"]).tail(1).set_index(["gsis", "season"])     # each season's final state
    BP = pd.read_parquet(f"{XF}/xf_bodyparts.parquet").set_index(["gsis", "season"]).bp_season
    ST = pd.read_parquet(f"{XF}/xf_static.parquet"); ST["gsis"] = ST.gsis.astype(str); ST = ST.drop_duplicates("gsis").set_index("gsis")
    TM = pd.read_parquet(f"{XF}/xf_team.parquet"); TM["known"] = TM.season.map(KO) + pd.to_timedelta(7 * (TM.week - 1) + 5, unit="D")
    TMF = TM.sort_values("week").groupby(["team", "season"]).tail(1).set_index(["team", "season"])
    FN = pd.read_parquet(f"{XF}/xf_finish.parquet"); FN["gsis"] = FN.gsis.astype(str); FN = FN.set_index(["gsis", "season"])
    GT = pd.read_parquet(f"{XF}/xf_games.parquet"); GT["gameday"] = pd.to_datetime(GT.gameday); GT["team"] = GT.team.replace(TEAM_FIX)
    GT_SEAS = GT.groupby(["team", "season"]).agg(win_pct=("win", "mean"), depth=("depth", "max"), implied=("implied", "mean"))
    RF = pd.read_parquet(f"{XF}/xf_roster_first.parquet"); RF["gsis"] = RF.gsis.astype(str); RF = RF.set_index(["gsis", "season"])
    # a club keeps one name through a move (Oakland to Las Vegas 2020): its players did not change teams
    RT = RF[[c for c in ("first_team", "last_team") if c in RF]].replace(TEAM_FIX); RF = RF.first_week
    LS = pd.read_parquet(f"{XF}/xf_last_season.parquet"); LS["gsis"] = LS.gsis.astype(str); LS = LS.set_index("gsis").last_roster_season
    RW = pd.read_parquet(f"{XF}/xf_roster_team.parquet") if Path(f"{XF}/xf_roster_team.parquet").exists() else None
    if RW is not None: RW["team"] = RW.team.replace(TEAM_FIX)
    GL = pd.read_parquet(f"{XF}/xf_gamelog.parquet") if Path(f"{XF}/xf_gamelog.parquet").exists() else None
    if GL is not None: GL["gsis"] = GL.gsis.astype(str); GL["known"] = pd.to_datetime(GL.known)
    IW = pd.read_parquet(f"{XF}/xf_injweeks.parquet") if Path(f"{XF}/xf_injweeks.parquet").exists() else None
    if IW is not None: IW["gsis"] = IW.gsis.astype(str); IW["known"] = pd.to_datetime(IW.known)
    SUSP = pd.read_csv(ROOT / "data" / "suspensions.csv")
    OFF = pd.read_csv(DATA / "offfield_events.csv", parse_dates=["start", "end"])
    AW = (pd.read_parquet(f"{XF}/xf_awards.parquet") if Path(f"{XF}/xf_awards.parquet").exists() else pd.read_csv(DATA / "awards.csv")); AW["known"] = pd.to_datetime(AW.known); AW["gsis"] = AW.gsis.astype(str)


def _rates(s):
    """derived per-game / share / rate stats from a frame of season totals and means"""
    pl = s.played.replace(0, np.nan); out = {}
    mx = s.ppr_max.fillna(0) if "ppr_max" in s else 0.0
    xs = np.maximum(mx - s.ppr / pl, 0).fillna(0)      # how far the best game sits above the player's own average
    fp_r = s.fp - 0.5 * xs                             # ... counted at half (one game can't carry a season; no bias for the rest)
    out["xfp_pg"] = s.xfp / pl; out["fpoe_pg"] = (fp_r - s.xfp) / pl
    out["tgt_share"] = s.tgt / s.tgt_t.replace(0, np.nan); out["ay_share"] = s.ay / s.ay_t.replace(0, np.nan)
    out["car_share"] = s.car / s.car_t.replace(0, np.nan); out["xfp_share"] = s.xfp / s.xfp_t.replace(0, np.nan)
    out["wopr"] = 1.5 * out["tgt_share"] + 0.7 * out["ay_share"]
    out["routes_pg"] = s.routes / pl; out["yprr"] = s.recyd / s.routes.replace(0, np.nan); out["tprr"] = s.tgt / s.routes.replace(0, np.nan)
    out["off_pct"] = s.off_pct; out["dfn_pct"] = s.dfn_pct; out["st_pct"] = s.st_pct
    out["def_share"] = s.dfn / (s.off.fillna(0) + s.dfn.fillna(0)).replace(0, np.nan)
    for c in ["sep", "yacoe", "ryoe", "box8", "cpoe", "aggr", "ttt"]: out[c] = s[c]
    touches = (s.tgt.fillna(0) + s.car.fillna(0)).replace(0, np.nan)
    out["brk_rate"] = (s.brk_rec.fillna(0) + s.brk_rush.fillna(0)) / touches
    out["drop_rate"] = s.drops / s.tgt.replace(0, np.nan); out["yaco_att"] = s.yaco / s.car_pfr.replace(0, np.nan)
    out["bad_rate"] = s.bad / s.att.replace(0, np.nan); out["press_rate"] = s.press / s.att.replace(0, np.nan)
    out["games"] = s.played
    out["fpoe_touch"] = (fp_r - s.xfp) / (s.tgt.fillna(0) + s.car.fillna(0)).replace(0, np.nan)   # efficiency: points over expected per touch
    n_ = s.played.where(s.played >= 3); ppr_r = s.ppr - 0.5 * xs; mu = ppr_r / n_
    out["ppr_cv"] = np.sqrt(np.maximum((s.ppr2 - mx ** 2 + (mx - 0.5 * xs) ** 2) / n_ - mu ** 2, 0)) / mu.where(mu > 2)
    out["top_game_share"] = mx / s.ppr.where((s.ppr > 20) & (s.played >= 3))      # share of the season's points from its best game      # week-to-week volatility (low lows)
    out["td_share"] = s.td_pts / s.ppr.where(s.ppr > 20)                                   # share of fantasy points from touchdowns
    out["epa_db"] = s.pass_epa / s.dropbacks.where(s.dropbacks >= 50)         # passing EPA per dropback (QB quality)
    out["skill_epa_pg"] = s.skill_epa / pl
    out["big"] = s.big; out["good"] = s.good; out["big_rate"] = s.big / pl; out["good_rate"] = s.good / pl
    return pd.DataFrame(out, index=s.index)

def rostered_recent(date_v, fw_l0, fw_cur, ko_cur, in_season):
    """1 when the player has a team, whatever the depth charts say: in the season, on an NFL roster (any status:
    active, reserve/IR, suspended, practice squad) this season by the date; in the offseason, on one last season (a year
    on IR or suspended is not "no NFL team"). `fw_l0` / `fw_cur` are his first regular-season roster weeks of those
    seasons (NaN = not on one)."""
    date_v = np.asarray(date_v, dtype="datetime64[ns]"); fw_l0 = np.asarray(fw_l0, dtype=float); fw_cur = np.asarray(fw_cur, dtype=float)
    ko_cur = np.asarray(ko_cur, dtype="datetime64[ns]")
    on_cur = np.asarray(in_season, dtype=bool) & ~np.isnan(fw_cur) & (date_v >= ko_cur + ((np.nan_to_num(fw_cur) - 1) * 7 - 3).astype("timedelta64[D]"))
    return np.where(np.asarray(in_season, dtype=bool), on_cur, ~np.isnan(fw_l0)).astype(float)


DUD_PTS, FULL_SNAPS = 5.0, 0.5


# The day teams may start talking to free agents (the Monday before the league year): signings are reported from noon that
# day, so a new team counts from here, not from a fixed March 15 (Isaiah Likely to the Giants was reported on 2026-03-09).
FA_OPEN = {2020: "2020-03-16", 2021: "2021-03-15", 2022: "2022-03-14", 2023: "2023-03-13", 2024: "2024-03-11", 2025: "2025-03-10", 2026: "2026-03-09"}


def fa_open(y):
    """the day free agency opens in year y (a year not in FA_OPEN: the second Monday of March)"""
    y = int(y)
    if y in FA_OPEN: return pd.Timestamp(FA_OPEN[y])
    d = pd.Timestamp(f"{y}-03-01"); return d + pd.Timedelta(days=(7 - d.dayofweek) % 7 + 7)


# ------------------------------------------------------------------ whose team a player is on between two seasons
# (Oliver 2026-12-26) A price may only know what was public that day. The weekly NFL rosters start in week 1, so from March on a player used to be read as already on
# his week-1 team: J.K. Dobbins was priced as a Bronco in March 2025 and signed on June 10. FantasyPros' rankings, archived weekly by DynastyProcess
# (db_fpecr, December 2019 on), list each player's team that day, or FA for a free agent: they date every departure and every signing. nflverse's list of trades
# gives a trade its own day.
TEAM_LOG = DATA / "team_log.csv"
RELEASES = DATA / "releases.csv"      # the day men with a real role were let go, from the news: the archive behind team_log is weekly at best and misses weeks (Dalvin Cook, June 8, 2023: a free agent on June 16 there)
TEAM_DATES = True          # False = the week-1 team from March on, as before
RT = None
LOG_FIX = {"GBP": "GB", "JAC": "JAX", "KCC": "KC", "LAR": "LA", "LVR": "LV", "OAK": "LV", "NEP": "NE", "NOS": "NO", "SFO": "SF", "TBB": "TB"}


def build_team_log(cache=None, ids=None):
    """gsis, date, team: each day the archive shows a player on another team than the time before (FA = on none). ids: DynastyProcess' player ids"""
    f = Path(cache or D.CACHE) / "db_fpecr.parquet"
    if not f.exists(): return None
    e = pd.read_parquet(f, columns=["id", "pos", "tm", "scrape_date"]); e = e[e.pos.isin(["QB", "RB", "WR", "TE"])].dropna(subset=["id", "tm"])
    ids = pd.read_csv(ROOT / "exports" / "snapshot" / "dynastyprocess_playerids.csv", low_memory=False) if ids is None else ids
    m = ids.dropna(subset=["fantasypros_id", "gsis_id"]); m = dict(zip(m.fantasypros_id.astype(float).astype(int).astype(str), m.gsis_id.astype(str)))
    e = e.assign(gsis=e.id.astype(str).map(m), date=pd.to_datetime(e.scrape_date).dt.normalize(), team=e.tm.replace(LOG_FIX)).dropna(subset=["gsis"])
    n = e.groupby(["gsis", "date", "team"]).size().reset_index(name="n").sort_values(["gsis", "date", "n"], kind="mergesort").drop_duplicates(["gsis", "date"], keep="last")
    last = n.groupby("gsis").date.max()
    n = n[(n.gsis != n.gsis.shift()) | (n.team != n.team.shift())][["gsis", "date", "team"]]
    # the day after the last list he is on: retired, or out of the rankings
    end = last[last < last.max() - pd.Timedelta(days=60)]; end = pd.DataFrame(dict(gsis=end.index, date=(end + pd.Timedelta(days=14)).values, team="-"))
    return pd.concat([n, end]).sort_values(["gsis", "date"], ignore_index=True)


def offseason_teams(rt, log=None, trades=None, first_week=None):
    """one row per (gsis, season) with a team at the end of the season before: old and new (his first team that season, None without one), left = the day he was no longer on
    the old one, joined = the day he was on the new one; between the two he is a free agent. A player who stays has left = joined = NaT unless the archive shows him as a
    free agent first. Dates come from the archive, a trade's from the trade; what neither shows counts from the day the week-1 rosters are known (joining) or free
    agency opens (leaving). rt: (gsis, season) -> first_team, last_team. log: build_team_log's rows. trades: gsis, date, team (the one that got him).
    first_week: his first week on a roster that season (as rt): a man who was on none in week 1 joined that week, and nobody knew his next team at kickoff (Leonard Fournette,
    September 4, 2023: Buffalo signed him on October 31)"""
    a = rt[["first_team"]].reset_index().rename(columns={"first_team": "new"}); b = rt[["last_team"]].reset_index().rename(columns={"last_team": "old"}); b["season"] = b.season + 1
    M = b.merge(a, on=["gsis", "season"], how="left"); M = M[M.season.isin(list(KO))].reset_index(drop=True)
    L = {} if log is None else {g: (v.date.values.astype("datetime64[D]"), v.team.values) for g, v in log.assign(date=pd.to_datetime(log.date)).sort_values(["gsis", "date"]).groupby("gsis")}
    T = {} if trades is None else {k: v for k, v in trades.assign(y=pd.to_datetime(trades.date).dt.year).sort_values("date").groupby(["gsis", "y"])}
    left, join = [], []; nat = np.datetime64("NaT", "D"); fw = np.ones(len(M)) if first_week is None else np.nan_to_num(first_week.reindex(pd.MultiIndex.from_frame(M[["gsis", "season"]])).values.astype(float), nan=1.0)
    for g, y, old, new, w in zip(M.gsis, M.season, M.old, M.new, fw):
        a, z = np.datetime64(f"{int(y)}-02-01"), np.datetime64(KO[int(y)], "D") - np.timedelta64(3, "D"); fa = np.datetime64(fa_open(y), "D")
        lg = L.get(g); has = lg is not None and lg[0][0] <= a; new = None if new is None or pd.isna(new) else new
        l_ = j_ = nat; dealt = False
        if has:
            k = (lg[0] >= a) & (lg[0] <= z); d_, t_ = lg[0][k], lg[1][k]
            off = np.flatnonzero(t_ != old)
            if len(off): l_ = max(d_[off[0]], fa) if t_[off[0]] in ("FA", "-") else d_[off[0]]
            on = np.flatnonzero(t_ == new) if new is not None else []
            if len(on) and new != old: j_ = d_[on[0]]
            elif len(on) and len(off) and on[-1] > off[0]: j_ = d_[on[-1]]                                      # back with his old team
            elif new == old and len(t_) and t_[-1] == "FA":                                                       # still a free agent that week
                nx = lg[0][lg[0] > z]; j_ = z if len(nx) and nx[0] <= z + np.timedelta64(10, "D") else nat        # (Kareem Hunt 2023: back in Cleveland on September 20)
            elif new == old: l_ = nat                                                                            # another club's page for a while, never a free agent who came back
        t = T.get((g, int(y)))
        if t is not None and new is not None and new != old:
            q = t[t.team == new]; q = q[pd.to_datetime(q.date).values.astype("datetime64[D]") >= np.datetime64(f"{int(y)}-01-20")]
            if len(q): j_ = l_ = np.datetime64(pd.Timestamp(q.date.iloc[0]), "D"); dealt = True                 # a trade has its own date
        if new is not None and new != old:
            if not dealt and not np.isnat(j_) and fa <= j_ <= fa + np.timedelta64(5, "D"): j_ = fa      # on the first list after free agency opened: deals are struck that Monday
            if np.isnat(j_): j_ = z + np.timedelta64(int(7 * (w - 1)), "D")
            l_ = min(max(fa, a), j_) if np.isnat(l_) else min(l_, j_)
        elif new is None and np.isnat(l_): l_ = fa
        elif new is not None and w > 1 and not np.isnat(l_) and np.isnat(j_): j_ = z + np.timedelta64(int(7 * (w - 1)), "D")      # back with his old team during the season
        left.append(l_); join.append(j_)
    M["left"] = np.array(left, dtype="datetime64[ns]"); M["joined"] = np.array(join, dtype="datetime64[ns]")
    return M.set_index(["gsis", "season"])


_OT = [None, None]


def between(gsis, season, dates):
    """(team, free agent, day he joined) on each date before the season's week-1 rosters are known, from offseason_teams. team = None for a free agent; a player with no
    team at the end of the season before (a rookie) reads his first team, as before."""
    if _OT[0] is not RT: _OT[:] = [RT, offseason_teams(RT, *team_dates(), first_week=RF)]
    m = _OT[1].reindex(pd.MultiIndex.from_arrays([np.asarray(gsis).astype(str), np.asarray(season).astype(int)])); d = np.asarray(dates, dtype="datetime64[ns]")
    old, new = m.old.values.astype(object), m.new.values.astype(object); l_, j_ = m.left.values.astype("datetime64[ns]"), m.joined.values.astype("datetime64[ns]")
    gone = ~np.isnat(l_) & (d >= l_); back = ~np.isnat(j_) & (d >= j_); none = pd.isna(m.old).values
    team = np.where(~gone, old, np.where(back, new, None)); f = RT.first_team.reindex(m.index).values.astype(object)
    return np.where(none, f, team), gone & ~back & ~none, j_


def free_days(gsis, season, dates):
    """days since a free agent left his last team (his release or the end of his deal), from offseason_teams; NaN when the day is not known. Call it after `between`"""
    m = _OT[1].reindex(pd.MultiIndex.from_arrays([np.asarray(gsis).astype(str), np.asarray(season).astype(int)])); l_ = m.left.values.astype("datetime64[ns]")
    return np.where(np.isnat(l_), np.nan, (np.asarray(dates, dtype="datetime64[ns]") - l_) / np.timedelta64(1, "D"))


def team_dates(cache=None):
    """(team log, trades) for offseason_teams: the committed log, nflverse's trades from the cache"""
    log = pd.read_csv(TEAM_LOG, dtype=str) if TEAM_LOG.exists() else None
    if log is not None and RELEASES.exists(): log = pd.concat([log, pd.read_csv(RELEASES, dtype=str).rename(columns=dict(gsis_id="gsis")).assign(team="FA")[["gsis", "date", "team"]]], ignore_index=True)
    f = Path(cache or D.CACHE) / "trades.parquet"
    if not f.exists(): return log, None
    t = pd.read_parquet(f, columns=["trade_date", "received", "pfr_id"]).dropna(); ids = pd.read_csv(ROOT / "exports" / "snapshot" / "dynastyprocess_playerids.csv", low_memory=False, usecols=["pfr_id", "gsis_id"]).dropna()
    t["gsis"] = t.pfr_id.map(dict(zip(ids.pfr_id, ids.gsis_id.astype(str))))
    return log, t.dropna().assign(team=lambda x: x.received.replace(TEAM_FIX)).rename(columns={"trade_date": "date"})[["gsis", "date", "team"]]


def offseason_move(date_v, up_s, first_team_up, last_team_prev, no_cur_team=None):
    """1 from the day free agency opens (FA_OPEN) until the upcoming season's kickoff when the player's Week-1 team differs from the
    last team he was on the season before (a signing or an offseason trade). The Week-1 roster stands in for the
    signing, the same small hindsight as the 'unsigned' flag; in season, e_x_new_team covers it. `no_cur_team` (True
    where e_x_new_team is not known yet: no game of his in the stats so far) keeps the flag on past kickoff, up to 5
    weeks, so the days between kickoff and his first game are not a gap."""
    date_v = np.asarray(date_v, dtype="datetime64[ns]")
    opens = {y: fa_open(y) for y in np.unique(np.asarray(up_s, dtype=int))}; opened = pd.to_datetime([opens[int(y)] for y in up_s]).values
    ko = np.array([KO.get(int(y), pd.Timestamp(f"{int(y)}-09-08")) for y in up_s], dtype="datetime64[ns]")
    a, b = pd.Series(first_team_up), pd.Series(last_team_prev)
    moved = (a.notna() & b.notna() & (a.astype(str) != b.astype(str))).values
    open_ = (date_v < ko) if no_cur_team is None else ((date_v < ko) | (np.asarray(no_cur_team, dtype=bool) & (date_v < ko + np.timedelta64(35, "D"))))
    return (moved & (date_v >= opened) & open_).astype(float)


def coach_follow(up_s, first_team_up, last_team_prev, gt):
    """1 when the player changed teams for the upcoming season (Week-1 team differs from his last team the season
    before) and his new team's head coach in its first game is the coach his old team had in its last game (he
    followed his coach: Likely BAL -> NYG with John Harbaugh, 2026). `gt`: team games with season, gameday, coach."""
    up_s = np.asarray(up_s, dtype=int); a, b = pd.Series(first_team_up).astype(object), pd.Series(last_team_prev).astype(object)
    if gt is None or "coach" not in gt or gt.coach.isna().all(): return np.zeros(len(up_s))
    g = gt[gt.game_type == "REG"].dropna(subset=["coach"]).sort_values("gameday")
    first = g.groupby(["team", "season"]).coach.first(); last = g.groupby(["team", "season"]).coach.last()
    cf = first.reindex(pd.MultiIndex.from_arrays([a.values, up_s])).values
    cl = last.reindex(pd.MultiIndex.from_arrays([b.values, up_s - 1])).values
    moved = a.notna().values & b.notna().values & (a.astype(str).values != b.astype(str).values)
    return (moved & pd.notna(cf) & pd.notna(cl) & (cf.astype(str) == cl.astype(str))).astype(float)


ROOKIE_W1_MULT = 4.0      # a Week-1 waiver bid (100-dollar budget) counts 4x a rookie-draft dollar: Oliver, 2026-11-08


_TEAM_PREP: dict = {}


def _team_prep(roster):
    """team_on's roster tables (each week's team from when it is known, each season's first team), built once per
    roster frame: rookie_backup_spend calls team_on once per rookie, and the prep was ~0.5 s a call"""
    hit = _TEAM_PREP.get(id(roster))
    if hit is not None and hit[0] is roster:
        return hit[1]
    r = roster.dropna(subset=["gsis", "team"]).copy(); r["gsis"] = r.gsis.astype(str); r["season"] = r.season.astype(int)
    r["known"] = r.season.map(lambda y: KO.get(int(y), pd.Timestamp(f"{int(y)}-09-08"))) + pd.to_timedelta(7 * (r.week.astype(int) - 1) - 3, unit="D")
    r = r.sort_values(["season", "week"])
    first = r.groupby(["gsis", "season"]).team.first()
    out = (r.sort_values("known")[["gsis", "season", "known", "team"]], first)
    _TEAM_PREP.clear(); _TEAM_PREP[id(roster)] = (roster, out)
    return out


def team_on(gsis, dates, roster):
    """each player's NFL team on each date: the latest REG roster week known by then (a week's roster counts from 3 days
    before its kickoff week), else, only before week 1's roster is known, the team he was publicly on that day (between; None for a
    free agent; a rookie's is his first roster week that season). Once the season's rosters are out, a player on none of them yet has no team: a
    free agent who signs in week 14 does not carry that team back to September (Joe Mixon, SEA practice squad
    2026 week 14). The season is the one whose rosters count from March 1. roster: gsis, season, week, team."""
    d = pd.DataFrame({"gsis": pd.Series(gsis).astype(str).values, "date": pd.to_datetime(pd.Series(dates)).values, "_i": np.arange(len(gsis))})
    d["s"] = np.where(d.date.dt.month >= 3, d.date.dt.year, d.date.dt.year - 1)
    rk, first = _team_prep(roster)
    m = kp.merge_asof(d.sort_values("date"), rk, left_on="date", right_on="known",
                      by="gsis", direction="backward").set_index("_i").sort_index()
    t = np.where(m.season.values == d.s.values, m.team.values, None)
    f = first.reindex(pd.MultiIndex.from_arrays([d.gsis.values, d.s.values])).values
    w1 = np.array([KO.get(int(y), pd.Timestamp(f"{int(y)}-09-08")) for y in d.s.values], dtype="datetime64[ns]") - np.timedelta64(3, "D")
    pre = d.date.values.astype("datetime64[ns]") < w1
    if TEAM_DATES and RT is not None:      # before week 1's roster is known: the team he was publicly on that day, None for a free agent
        f = np.where(pre, f, None); f[pre] = between(d.gsis.values[pre], d.s.values[pre], d.date.values[pre])[0]; f = np.where(pd.isna(f), None, f)
    f = np.where(pre, f, None)
    return np.where(pd.notna(t), t, f).astype(object)


BACKUP_USE = {"RB": ("rush_car", "gl_tgt", "off_pct"), "TE": ("gl_tgt", "off_pct"), "QB": ("off_pct",)}
BACKUP_FLOOR = {"rush_car": 2.0, "gl_tgt": 1.0, "off_pct": 0.1}      # a last-season figure under this per game is not compared


def rookie_backup_spend(rows, adds, info, roster, gl=None, w1_mult=ROOKIE_W1_MULT):
    """what the league spent on each player's same-team, same-position rookies of this season, by the date, and whether
    the player is keeping his own workload.
    rows: sid, gsis, date, pos. adds: the league's acquisitions (sid, date, type, price). info: sid, gsis, pos, dyear
    (rookie season). gl: one row per game played (gsis, season, known, rush_car, gl_tgt, off_pct).
    A rookie's spend = his largest price this season up to the date: a rookie-draft price, or a waiver bid (x w1_mult in the
    first 10 days of the season, x1 after). Trades and free-agent adds do not count. A rookie's own row is 0.
    Held = the player's own per-game carries, targets and snap share this season so far, each over his per-game figure
    last season (RB all three, TE targets + snaps, QB snaps; a last-season figure under BACKUP_FLOOR is skipped; each ratio
    capped at 1.5), averaged; NaN where no spend, no game yet this season, or nothing to compare. Returns (spend, held)."""
    rows = rows.reset_index(drop=True); out = np.zeros(len(rows)); nan = np.full(len(rows), np.nan)
    dt = pd.to_datetime(rows.date).values; di = pd.DatetimeIndex(dt); s_row = np.where(di.month >= 3, di.year, di.year - 1)
    a = adds[adds.type.isin(["Draft", "Waiver"])].copy(); a["sid"] = a.sid.astype(str); a["date"] = pd.to_datetime(a.date)
    inf = info.dropna(subset=["dyear"]).drop_duplicates("sid").assign(sid=lambda x: x.sid.astype(str)).set_index("sid")
    a = a[a.sid.isin(inf.index)]
    a["s"] = np.where(a.date.dt.month >= 3, a.date.dt.year, a.date.dt.year - 1)
    a = a[a.s.values == inf.dyear.reindex(a.sid).values.astype(float)]          # acquired in his rookie season
    if not len(a): return out, nan
    ko = a.s.map(lambda y: KO.get(int(y), pd.Timestamp(f"{int(y)}-09-08")))
    a["spend"] = np.where(a.type.eq("Waiver"), a.price.astype(float) * np.where(a.date < ko + pd.Timedelta(days=10), w1_mult, 1.0), a.price.astype(float))
    a = a[a.spend > 0]
    if not len(a): return out, nan
    gs_row = rows.gsis.astype(str).values
    team_row = team_on(gs_row, dt, roster)
    r_pos = rows.pos.values; r_sid = rows.sid.astype(str).to_numpy(dtype=object)
    parts = []
    by_sp = pd.DataFrame(dict(s=s_row, p=r_pos)).groupby(["s", "p"]).indices      # rows of each (season, position), ascending
    for (s, sid), g in a.groupby(["s", "sid"]):
        pos, gs = inf.pos.get(sid), inf.gsis.get(sid)
        if pos is None or pd.isna(gs): continue
        m = by_sp.get((s, pos), np.zeros(0, dtype=np.intp)); m = m[r_sid[m] != sid]
        if not len(m): continue
        g = g.sort_values("date"); got = np.maximum.accumulate(g.spend.values)
        k = np.searchsorted(g.date.values.astype("datetime64[ns]"), dt[m].astype("datetime64[ns]"), side="right")
        paid = np.where(k > 0, got[np.clip(k - 1, 0, None)], 0.0)
        ud, inv = np.unique(dt[m], return_inverse=True)        # the rookie's team is a function of the date: once per date
        parts.append((m, paid, str(gs), ud, inv.ravel()))
    if parts:            # every rookie's team on his dates in one team_on call (it is row by row), added in the same order
        tall = team_on(np.concatenate([np.full(len(p[3]), p[2]) for p in parts]), np.concatenate([p[3] for p in parts]), roster)
        at = 0
        for m, paid, _, ud, inv in parts:
            tr = tall[at:at + len(ud)][inv]; at += len(ud)
            out[m] += paid * ((tr == team_row[m]) & pd.notna(tr))
    held = nan.copy()
    if gl is None: return out, held
    gls = gl.assign(gsis=gl.gsis.astype(str)); gix = gls.groupby(["gsis", "season"]).indices
    G, GK = {}, {}

    ucols = sorted({c for v in BACKUP_USE.values() for c in v})

    def grp(key):        # each (player, season)'s games, sorted by when known: built when a row first reads it
        if key not in G:  # (known in that order, each usage column as float with blanks 0, the sorted known dates)
            ix = gix.get(key)
            if ix is None: G[key] = None
            else:
                g = gls.iloc[np.sort(ix)].sort_values("known"); kn = pd.to_datetime(g.known).values
                G[key] = (kn, {c: g[c].astype(float).fillna(0).to_numpy() for c in ucols}); GK[key] = np.sort(kn)
        return G[key]
    memo = {}            # a row reads his games known by the date: each (player, season, position, games known) once
    r_pos = np.asarray(rows.pos.values, dtype=object)
    for i in np.where(out > 0)[0]:
        pi = r_pos[i]; cols = BACKUP_USE.get(pi)
        if not cols: continue
        k1 = (gs_row[i], s_row[i]); g1, g0 = grp(k1), grp((gs_row[i], s_row[i] - 1))
        if g1 is None or g0 is None: continue
        mk = (gs_row[i], s_row[i], pi, int(np.searchsorted(GK[k1], dt[i], side="right")))
        if mk not in memo:
            keep = g1[0] <= dt[i]
            r_ = [min(float(np.nanmean(g1[1][c][keep])) / v0, 1.5) for c in cols
                  for v0 in [float(np.nanmean(g0[1][c]))] if v0 >= BACKUP_FLOOR[c]] if keep.any() else []
            memo[mk] = float(np.mean(r_)) if r_ else None
        if memo[mk] is not None: held[i] = memo[mk]
    return out, held


NFL_DRAFT = {2020: "2020-04-23", 2021: "2021-04-29", 2022: "2022-04-28", 2023: "2023-04-27", 2024: "2024-04-25", 2025: "2025-04-24", 2026: "2026-04-23"}


DEPARTED_PPG = {"QB": 16.0, "RB": 13.0, "WR": 13.0, "TE": 10.5}   # last-season PPR/game ~ a $200 base value (inputs, 2026-11-08)


def departed(dp, roster, gl, min_games=6):
    """(team, position, season) where a player left in the offseason who was worth replacing: on the team's roster in
    his last REG week of season-1, not on its roster in his first week of the season (another team, or none), and
    DEPARTED_PPG+ PPR per game over 6+ games in season-1. gl: one row per game played (gsis, season, ppr)."""
    r = roster.dropna(subset=["gsis", "team"]).assign(gsis=lambda x: x.gsis.astype(str)).sort_values(["season", "week"])
    last = r.groupby(["gsis", "season"]).team.last(); first = r.groupby(["gsis", "season"]).team.first()
    pos = dp.dropna(subset=["gsis_id"]).assign(gsis_id=lambda x: x.gsis_id.astype(str)).drop_duplicates("gsis_id").set_index("gsis_id").position
    g = gl.assign(gsis=gl.gsis.astype(str)).groupby(["gsis", "season"]).ppr.agg(["mean", "count"])
    out = set(); seasons = set(r.season.astype(int))
    for (gs, y), t in last.items():
        if y + 1 not in seasons: continue                                       # next season's rosters not out yet
        q = g.loc[(gs, y)] if (gs, y) in g.index else None
        ps = pos.get(gs)
        if q is None or q["count"] < min_games or ps not in DEPARTED_PPG or q["mean"] < DEPARTED_PPG[ps]: continue
        if first.get((gs, y + 1)) != t: out.add((t, ps, y + 1))
    return out


def nfl_draft_comp(rows, dp, roster, max_round=2, gone=None):
    """same-team, same-position rookies the NFL took in rounds 1-2 (max_round) this season (from the NFL draft to the end of the
    season, i.e. the season whose rosters count from March 1), counted per row. rows: sid, gsis, date, pos. dp: the
    dynastyprocess ids (gsis_id, position, draft_year, draft_round). roster: gsis, season, week, team, draft_club
    (nflverse weekly rosters; a rookie's team = his draft club, else his first roster team). A player's own row is 0.
    gone: departed()'s set; a rookie whose team lost a same-position player worth replacing that offseason replaced
    him, and does not count."""
    rows = rows.reset_index(drop=True); out = np.zeros(len(rows))
    dt = pd.to_datetime(rows.date).values; di = pd.DatetimeIndex(dt); s_row = np.where(di.month >= 3, di.year, di.year - 1)
    d = dp.dropna(subset=["gsis_id", "draft_year", "draft_round"]).copy()
    d = d[(d.draft_round.astype(float) >= 1) & (d.draft_round.astype(float) <= max_round) & d.position.isin(["QB", "RB", "WR", "TE"])]
    d["gsis_id"] = d.gsis_id.astype(str); d["draft_year"] = d.draft_year.astype(int)
    r = roster.dropna(subset=["gsis"]).assign(gsis=lambda x: x.gsis.astype(str))
    club = r.dropna(subset=["draft_club"]).groupby("gsis").draft_club.first() if "draft_club" in r else pd.Series(dtype=object)
    first = r.sort_values(["season", "week"]).groupby(["gsis", "season"]).team.first()
    team_row = team_on(rows.gsis.astype(str).values, dt, roster)
    gs_row = rows.gsis.astype(str).values
    for x in d.itertuples():
        t = club.get(x.gsis_id) if x.gsis_id in club.index else first.get((x.gsis_id, x.draft_year))
        nd = NFL_DRAFT.get(x.draft_year)
        if t is None or pd.isna(t) or nd is None or (gone and (t, x.position, x.draft_year) in gone): continue
        m = (s_row == x.draft_year) & (dt >= np.datetime64(pd.Timestamp(nd))) & (rows.pos.values == x.position) & (gs_row != x.gsis_id) & (team_row == t)
        out[m] += 1.0
    return out


def ypc_with_current(rows, gl):
    """yards per carry over the last two complete seasons AND this season's games known by the date (100+ carries
    between them); NaN otherwise. gl: one row per game played (gsis, season, known, rush_car, rush_yds)."""
    rows = rows.reset_index(drop=True); out = np.full(len(rows), np.nan)
    g = gl.dropna(subset=["rush_car"]).assign(gsis=lambda x: x.gsis.astype(str), known=lambda x: pd.to_datetime(x.known))
    # per player: his games' season, known date, carries and yards as arrays, in the frame's order (the order the
    # sums below have always added them in)
    se_, kw_ = g.season.values, g.known.values.astype("datetime64[ns]")
    car_, yds_ = g.rush_car.to_numpy(dtype=float), g.rush_yds.fillna(0).to_numpy(dtype=float)
    kn = {k: (se_[ix], kw_[ix], car_[ix], yds_[ix]) for k, ix in g.groupby("gsis").indices.items()}
    dt = pd.to_datetime(rows.date).values.astype("datetime64[ns]"); di = pd.DatetimeIndex(dt); s_row = np.where(di.month >= 3, di.year, di.year - 1)
    memo = {}            # the rows read depend only on (player, season, this season's games known): each once
    for i, (gs, y) in enumerate(zip(rows.gsis.astype(str).to_numpy(dtype=object), s_row)):
        v = kn.get(gs)
        if v is None: continue
        se, kw, car, yds = v
        mk = (gs, y, int(((se == y) & (kw <= dt[i])).sum()))
        r = memo.get(mk, memo)
        if r is memo:
            sel = (se >= y - 2) & (se <= y) & ((se < y) | (kw <= dt[i]))
            c = float(car[sel].sum())
            r = memo[mk] = float(yds[sel].sum()) / c if c >= 100 else None
        if r is not None: out[i] = r
    return out


def overtaken_by_rookie(rows, gl, roster, dp, min_games=8, own_min=4, gap=4.0):
    """last season (season-1), a same-team, same-position ROOKIE outscored the player: (rookie PPR/g - his PPR/g) /
    gap, capped at 1; 0 when no rookie did (rookie: 8+ games, his draft year = season-1, on the player's last team of
    season-1; the player: 4+ games). rows: gsis, date, pos. gl: one row per game (gsis, season, ppr). roster: gsis,
    season, week, team. dp: dynastyprocess ids (gsis_id, position, draft_year)."""
    rows = rows.reset_index(drop=True); out = np.zeros(len(rows))
    di = pd.DatetimeIndex(pd.to_datetime(rows.date).values); s_row = np.where(di.month >= 3, di.year, di.year - 1)
    g = gl.assign(gsis=gl.gsis.astype(str)).groupby(["gsis", "season"]).ppr.agg(["mean", "count"])
    r = roster.dropna(subset=["gsis", "team"]).assign(gsis=lambda x: x.gsis.astype(str)).sort_values(["season", "week"])
    last = r.groupby(["gsis", "season"]).team.last()
    d = dp.dropna(subset=["gsis_id", "draft_year"]).assign(gsis_id=lambda x: x.gsis_id.astype(str)).drop_duplicates("gsis_id")
    best = {}                                                   # (team, pos, season) -> the best rookie's PPR/g
    for x in d.itertuples():
        y = int(x.draft_year); q = g.loc[(x.gsis_id, y)] if (x.gsis_id, y) in g.index else None
        t = last.get((x.gsis_id, y))
        if q is None or q["count"] < min_games or t is None: continue
        k = (t, x.position, y); best[k] = max(best.get(k, 0.0), float(q["mean"]))
    memo = {}            # a row reads only (player, season, position): each once
    gsv, posv = rows.gsis.to_numpy(dtype=object), rows.pos.to_numpy(dtype=object)      # numpy: no per-row column lookups
    for i in range(len(rows)):
        gs, y = str(gsv[i]), int(s_row[i]) - 1
        mk = (gs, y, posv[i]); r = memo.get(mk, memo)
        if r is memo:
            r = None
            q = g.loc[(gs, y)] if (gs, y) in g.index else None
            t = last.get((gs, y))
            if not (q is None or q["count"] < own_min or t is None):
                b = best.get((t, posv[i], y), 0.0)
                if not (d.draft_year[d.gsis_id == gs] == y).any():                 # not a rookie himself
                    r = float(np.clip((b - q["mean"]) / gap, 0, 1))
            memo[mk] = r
        if r is not None: out[i] = r
    return out


def te_top3(rows, gl, pos=None, top=3):
    """a TE who finished a season in the top `top` TEs by total PPR: 1 for last season (season-1), 0.5 for the one
    before, else 0 (the larger). rows: gsis, date, pos. gl: one row per game (gsis, season, ppr, and position unless
    `pos`, a gsis -> position map, is given)."""
    rows = rows.reset_index(drop=True); out = np.zeros(len(rows))
    g = gl.assign(gsis=gl.gsis.astype(str))
    te = g.gsis.map(pos).eq("TE") if pos is not None else g.position.eq("TE")
    t = g[te.values].groupby(["season", "gsis"]).ppr.sum().reset_index()
    t["rk"] = t.groupby("season").ppr.rank(ascending=False, method="first")
    best = {(g, int(y)) for g, y, r in zip(t.gsis, t.season, t.rk) if r <= top}
    di = pd.DatetimeIndex(pd.to_datetime(rows.date).values); s_row = np.where(di.month >= 3, di.year, di.year - 1)
    for i in np.where(rows.pos.values == "TE")[0]:
        g, y = str(rows.gsis.values[i]), int(s_row[i])
        out[i] = 1.0 if (g, y - 1) in best else (0.5 if (g, y - 2) in best else 0.0)
    return out


TE_BIG, TE_MID = 11.0, 10.0      # PPR per game: a TE's big season / a mid-or-worse one (8+ games)


def te_one_off(rows, gl, roster, min_games=8):
    """a TE whose last season (season-1) was his one big year (TE_BIG+ PPR a game) on a team he had just joined, after
    mid-or-worse seasons (under TE_MID, 8+ games) in the five before it: (count - 1) / 2, capped at 1 (3+ = full), else
    0. rows: gsis, date, pos. gl: one row per game played (gsis, season, ppr). roster: gsis, season, week, team."""
    rows = rows.reset_index(drop=True); out = np.zeros(len(rows))
    di = pd.DatetimeIndex(pd.to_datetime(rows.date).values); s_row = np.where(di.month >= 3, di.year, di.year - 1)
    g = gl.assign(gsis=gl.gsis.astype(str)).groupby(["gsis", "season"]).ppr.agg(["mean", "count"])
    r = roster.dropna(subset=["gsis", "team"]).assign(gsis=lambda x: x.gsis.astype(str)).sort_values(["season", "week"])
    first = r.groupby(["gsis", "season"]).team.first(); last = r.groupby(["gsis", "season"]).team.last()
    gsv = rows.gsis.values; memo = {}
    for i in np.where(rows.pos.values == "TE")[0]:      # a function of (player, season): each once
        gs, y = str(gsv[i]), int(s_row[i])
        if (gs, y) in memo: out[i] = memo[(gs, y)]; continue
        memo[(gs, y)] = 0.0
        b = g.loc[(gs, y - 1)] if (gs, y - 1) in g.index else None
        if b is None or b["count"] < min_games or b["mean"] < TE_BIG: continue
        t0, tp = first.get((gs, y - 1)), last.get((gs, y - 2))
        if t0 is None or tp is None or t0 == tp: continue
        n = sum(1 for k in range(2, 7) if (gs, y - k) in g.index and g.loc[(gs, y - k)]["count"] >= min_games and g.loc[(gs, y - k)]["mean"] < TE_MID)
        out[i] = memo[(gs, y)] = min(max((n - 1) / 2.0, 0.0), 1.0)
    return out


TOP_ADDS = 5      # the league's top N pre-Week-1 free-agent bids of a season are "top adds"


def league_undrafted(rows, adds):
    """for each row from the league's rookie draft to the end of that season (2021 on): 1 if the player was not taken in
    that draft, less credit for a pre-Week-1 free-agent bid (his largest bid from the draft to kickoff + 4 days, known by
    the row's date, over the season's TOP_ADDS-th largest such bid, $5 at least: a top add = 0); 0 if he was drafted;
    NaN before the draft or in 2020 (the startup). adds: sid, date, type, price (player_additions)."""
    rows = rows.reset_index(drop=True); out = np.full(len(rows), np.nan)
    dt = pd.to_datetime(rows.date).values; di = pd.DatetimeIndex(dt); s_row = np.where(di.month >= 3, di.year, di.year - 1)
    a = adds.assign(sid=adds.sid.astype(str), date=pd.to_datetime(adds.date)); a["s"] = np.where(a.date.dt.month >= 3, a.date.dt.year, a.date.dt.year - 1)
    sid = rows.sid.astype(str).values
    for y in sorted(set(s_row)):
        if y < 2021 or y not in KO: continue
        dr = a[(a.type == "Draft") & (a.s == y)]
        if not len(dr): continue
        d0 = dr.date.min(); got = set(dr.sid)
        fa = a[a.type.isin(["Waiver", "Free agency"]) & (a.date > d0) & (a.date <= KO[y] + pd.Timedelta(days=4))]
        px = fa.price.astype(float).fillna(0)
        cut = max(float(np.sort(px.values)[::-1][TOP_ADDS - 1]) if len(px) >= TOP_ADDS else 0.0, 5.0)
        m = np.where((s_row == y) & (dt >= np.datetime64(d0)))[0]
        fd = {k: np.sort(v.date.values) for k, v in fa.groupby("sid")}; memo = {}
        fp = {k: v.price.astype(float).fillna(0).values[np.argsort(v.date.values, kind="stable")] for k, v in fa.groupby("sid")}
        for i in m:
            if sid[i] in got: out[i] = 0.0; continue
            t = fd.get(sid[i])
            mk = (sid[i], 0 if t is None else int(np.searchsorted(t, dt[i], side="right")))   # his bids known by the date
            if mk not in memo:        # his bids on or before the date: the first mk[1] by date
                memo[mk] = 1.0 - min(float(fp[sid[i]][:mk[1]].max()) / cut, 1.0) if mk[1] else 1.0
            out[i] = memo[mk]
    return out


EXTENDED = "06-15"
EXTENSION_DATES = Path(__file__).resolve().parents[2] / "data" / "faab_value" / "extension_dates.csv"     # extensions signed during a season, with the day they were announced and a public source


def extension_dates(path=None):
    """{(gsis id, season): the day an extension signed during that season became public}"""
    p = Path(path or EXTENSION_DATES)
    if not p.exists(): return {}
    x = pd.read_csv(p, dtype=str); return {(g, int(t[:4])): np.datetime64(t).astype("datetime64[ns]") for g, t in zip(x.gsis_id, x.signed)}


def deal_known(gsis, season, dates, contracts):
    """1 where a contract signed in the season (from March 1) was public by the date. Over The Cap gives the year only, so: a player who joined a team or came back from free
    agency signed the day he joined; one whose old deal had run out and who never was a free agent signed or was tagged by the day free agency opened; an
    extension of a running deal counts from June 15, the middle of the months they are signed in (EXTENDED). A rookie's deal counts at once, and every deal from that roster day on,
    but for the extensions signed during the season, whose dates are listed (extension_dates.csv: Chuba Hubbard, November 7, 2024, read as extended all that fall)"""
    c = contracts[contracts.gsis_id.notna() & contracts.year_signed.notna() & contracts.years.notna()]
    by = {str(k): v[["year_signed", "years"]].to_numpy(dtype=float) for k, v in c.groupby(c.gsis_id.astype(str))}
    g, s, d = np.asarray(gsis).astype(str), np.asarray(season).astype(int), np.asarray(dates, dtype="datetime64[ns]")
    late = extension_dates(); wait = np.array([(a, int(b)) in late and t < late[(a, int(b))] for a, b, t in zip(g, s, d)], dtype=bool)
    if not TEAM_DATES or RT is None: return ~wait
    _, _, on = between(g, s, d); z = np.array([np.datetime64(KO.get(int(y), pd.Timestamp(f"{int(y)}-09-08"))) for y in s]).astype("datetime64[ns]") - np.timedelta64(3, "D")
    fa = {int(y): np.datetime64(fa_open(y)).astype("datetime64[ns]") for y in np.unique(s)}; known = (d >= z) & ~(d < on)
    for i in np.flatnonzero(~known):
        if not np.isnat(on[i]): known[i] = d[i] >= on[i]; continue
        v = by.get(g[i]); v = None if v is None else v[v[:, 0] < s[i]]
        if v is None or not len(v): known[i] = True; continue                     # his first deal
        a, n = v[np.argmax(v[:, 0])]; known[i] = d[i] >= (fa[int(s[i])] if a + n - 1 < s[i] else np.datetime64(f"{int(s[i])}-{EXTENDED}"))
    return known & ~wait


def vet_deal_cap(rows, contracts):
    """the share of the salary cap (APY) of a veteran contract the player signed this season (the season whose rosters
    count from March 1), NaN if none: what the NFL market paid him. Rookie deals don't count; two signings in one season
    keep the bigger. rows: gsis, date. contracts: Over The Cap's history (lotg_support.contracts.load_contracts)."""
    c = contracts[contracts.gsis_id.notna()].copy()
    c = c[~(c.draft_year.notna() & (c.year_signed <= c.draft_year))]
    c = c.sort_values("apy_cap_pct").drop_duplicates(["gsis_id", "year_signed"], keep="last")
    m = {(str(g), int(y)): float(x) for g, y, x in zip(c.gsis_id, c.year_signed, c.apy_cap_pct) if pd.notna(y)}
    di = pd.DatetimeIndex(pd.to_datetime(rows.date).values); s = np.where(di.month >= 3, di.year, di.year - 1)
    v = np.array([m.get((str(g), int(y)), np.nan) for g, y in zip(rows.gsis.values, s)]); has = np.flatnonzero(~np.isnan(v))
    if len(has): v[has] = np.where(deal_known(rows.gsis.values[has], s[has], di.values[has], contracts), v[has], np.nan)
    return v


def game_ceiling(rows, cache=None, gl=None):
    """per row, from ffopportunity's weekly file (every NFL player's PPR by game, cached by faab_data): over the last two
    complete seasons and this one, games known by the date (game day + 1): g20_2y / g30_2y = games at 20+ / 30+ PPR,
    ng_2y = games, sd_streak_2y = the longest run of games under 10, sd_share_2y = share of games under 10; team_run =
    his team's (that of his last game) share of expected fantasy points from runs (rush / (rush + rec)) this season (4+
    games), else last season: a pass-first offense reads low; last_opp_ratio = his touches + targets in his last game this
    season over his average in the (up to) 3 games this season before it (2+ such games averaging 4+; an early exit or a
    benching reads near 0); last_opp_days = days since that game was known (0 = the day after it); last_snap_ratio = the same as
    last_opp_ratio for his share of the snaps (gl, the games played with off_pct): it tells a man who left hurt from one
    who was quiet on a full day's work (T.J. Hockenson week 3 of 2021: 84% of the snaps, 2 targets); wk_opp_ratio = last_opp_ratio for the last game whose
    stats already count (stats_known, the Tuesday), so it moves on the day his targets and his team's do. rows: gsis, date.
    Returns {name: array}; NaN without data."""
    import glob
    cache = Path(cache or D.CACHE)
    N = len(rows); out = {k: np.full(N, np.nan) for k in ("g20_2y", "g30_2y", "ng_2y", "sd_streak_2y", "sd_share_2y", "team_run", "last_opp_ratio", "last_opp_days", "last_snap_ratio", "wk_opp_ratio")}
    fs = sorted(glob.glob(str(cache / "ep_weekly_*.parquet"))); gp = cache / "games.parquet"
    if not fs or not gp.exists(): return out
    cols = ["season", "week", "game_id", "player_id", "posteam", "total_fantasy_points", "rush_fantasy_points_exp_team", "rec_fantasy_points_exp_team", "rush_attempt", "rec_attempt"]
    G = pd.concat([pd.read_parquet(f, columns=cols) for f in fs])
    snap = {} if gl is None else dict(zip(zip(gl.gsis.astype(str), gl.season.astype(int), gl.week.astype(int)), gl.off_pct.astype(float)))
    G["snap"] = [snap.get((str(a), int(b), int(c)), np.nan) for a, b, c in zip(G.player_id, G.season, G.week)] if snap else np.nan
    G = G.merge(pd.read_parquet(gp, columns=["game_id", "gameday"]), on="game_id", how="left")
    G["known"] = pd.to_datetime(G.gameday) + pd.Timedelta(days=1)
    G = G.dropna(subset=["player_id", "known"]).sort_values(["player_id", "known"], kind="mergesort", ignore_index=True)
    G["opp"] = G.rush_attempt.fillna(0) + G.rec_attempt.fillna(0)
    G["counts"] = pd.concat([stats_known(x.gameday, int(y)).set_axis(x.index) for y, x in G.groupby("season")])
    by = {k: (v.known.values, v.season.values.astype(int), v.total_fantasy_points.to_numpy(dtype=float), v.posteam.values, v.opp.to_numpy(dtype=float), v.snap.to_numpy(dtype=float), v.counts.values) for k, v in G.groupby("player_id")}
    T = G.drop_duplicates(["game_id", "posteam"]).sort_values("known", kind="mergesort")
    tb = {k: (v.known.values, v.season.values.astype(int), v.rush_fantasy_points_exp_team.to_numpy(dtype=float), v.rec_fantasy_points_exp_team.to_numpy(dtype=float)) for k, v in T.groupby("posteam")}
    d = pd.to_datetime(rows.date).values.astype("datetime64[ns]"); di = pd.DatetimeIndex(d); s = np.where(di.month >= 3, di.year, di.year - 1)
    for i, g in enumerate(rows.gsis.astype(str).values):
        t = by.get(g)
        if t is None: continue
        k = int(np.searchsorted(t[0], d[i], side="right")); w = t[1][:k] >= s[i] - 1
        if not w.any(): continue
        p = t[2][:k][w]; sd = p < 10
        out["g20_2y"][i] = (p >= 20).sum(); out["g30_2y"][i] = (p >= 30).sum(); out["ng_2y"][i] = len(p); out["sd_share_2y"][i] = sd.mean()
        best = cur = 0
        for x in sd:
            cur = cur + 1 if x else 0; best = max(best, cur)
        out["sd_streak_2y"][i] = best
        cs = np.where(t[1][:k] == s[i])[0]
        if len(cs) >= 3:
            pr = t[4][cs[-4:-1]]
            if pr.mean() >= 4: out["last_opp_ratio"][i] = t[4][cs[-1]] / pr.mean()
            sp = t[5][cs[-4:-1]]; sp = sp[~np.isnan(sp)]
            if len(sp) and sp.mean() > 0: out["last_snap_ratio"][i] = t[5][cs[-1]] / sp.mean()
        cw = cs[t[6][cs] <= d[i]]
        if len(cw) >= 3 and t[4][cw[-4:-1]].mean() >= 4: out["wk_opp_ratio"][i] = t[4][cw[-1]] / t[4][cw[-4:-1]].mean()
        if len(cs): out["last_opp_days"][i] = (d[i] - t[0][cs[-1]]) / np.timedelta64(1, "D")
        u = tb.get(t[3][k - 1])
        if u is not None:
            kk = int(np.searchsorted(u[0], d[i], side="right")); ww = u[1][:kk] == s[i]
            if ww.sum() < 4: ww = u[1][:kk] == s[i] - 1
            if ww.any():
                ru, re_ = np.nansum(u[2][:kk][ww]), np.nansum(u[3][:kk][ww])
                out["team_run"][i] = ru / max(ru + re_, 1e-9)
    return {k: np.round(v, 5) for k, v in out.items()}


PREGAME_CURVE = {"QB": (42.0, 8.8), "RB": (37.0, 7.7), "WR": (33.0, 6.2), "TE": (23.7, 5.2)}   # a - b ln(rank + 4), fitted once on ESPN's 2020-26 projections


def pregame_points(games, dp, cache=None):
    """what a player was expected to score in a week, before it was played: FantasyPros' weekly consensus rank at his
    position turned into PPR points (PREGAME_CURVE; not ranked = 0). Only ranks scraped between two days before the week's
    first game and its last game day count (Fridays, as a rule). A Friday scrape comes after Thursday's game, so the caller
    must drop a player whose game was not after the scrape. Sleeper's own projections can't be used here, since it
    revises them after the games. games: season, week, gameday. dp: DynastyProcess' id table.
    Returns (Series by (gsis, season, week), {(season, week): the day its ranks were scraped})."""
    fs = [Path(cache or D.CACHE) / "db_fpecr.parquet", ROOT / ".cache" / "projections" / "fantasypros_weekly_ecr.csv"]   # the full archive, the build's slim copy
    P = []
    if fs[0].exists():
        a = pd.read_parquet(fs[0], columns=["id", "pos", "ecr", "ecr_type", "scrape_date"]); P.append(a[a.ecr_type == "wp"].rename(columns={"id": "fantasypros_id"}))
    if cache is None and fs[1].exists(): P.append(pd.read_csv(fs[1]))
    empty = pd.Series(dtype=float, index=pd.MultiIndex.from_arrays([[], [], []], names=["gsis", "season", "week"]))
    if not P: return empty, {}
    num = lambda v: pd.to_numeric(v, errors="coerce").astype("Int64").astype(str)
    ids = dp.dropna(subset=["gsis_id", "fantasypros_id"]); ids = pd.Series(ids.gsis_id.astype(str).values, index=num(ids.fantasypros_id)); ids = ids[~ids.index.duplicated()]
    f = pd.concat([p[["fantasypros_id", "pos", "ecr", "scrape_date"]].assign(scrape_date=pd.to_datetime(p.scrape_date.astype(str)).astype("datetime64[ns]")) for p in P])
    f = f[f.pos.isin(PREGAME_CURVE) & f.ecr.notna()].assign(gsis=num(f.fantasypros_id).map(ids)).dropna(subset=["gsis"])
    f = f.sort_values("ecr", kind="mergesort").drop_duplicates(["gsis", "scrape_date"])
    w = pd.to_datetime(games.gameday).astype("datetime64[ns]").groupby([games.season.astype(int), games.week.astype(int)]).agg(["min", "max"]).reset_index()
    s = np.sort(f.scrape_date.unique()); i = np.searchsorted(s, w["max"].values, side="right") - 1; w = w[i >= 0].assign(scrape_date=s[i[i >= 0]])
    w = w[w.scrape_date >= w["min"] - pd.Timedelta(days=2)]
    m = w[["season", "week", "scrape_date"]].merge(f, on="scrape_date")
    if not len(m): return empty, {}
    a, b = (m.pos.map({k: v[i] for k, v in PREGAME_CURVE.items()}).to_numpy(dtype=float) for i in (0, 1))
    m["pts"] = np.maximum(a - b * np.log(m.ecr.to_numpy(dtype=float) + 4), 0)
    return m.set_index(["gsis", "season", "week"]).pts, dict(zip(zip(w.season, w.week), w.scrape_date))


def last_game(rows, gl=None, cache=None, dp=None):
    """per row, his team's latest game this season against his season before it (known the day after, blank more than 60
    days later or in a season he has not played yet). Counts from his first game of the season; a team game he missed
    counts 0, so a two-game cameo and a benching both show. The team is that of his last game played. Points and expected
    points (PPR) come from ffopportunity's weekly file, games played without a touch from gl (the game log, any
    snaps). Returns {name: array}: lg_pts / lg_xfp = that game, lg_avg / lg_xavg = his average before it, lg_pts2 = the
    average of the last two, lg_n = team games before it since his first, lg_days = days since it was known, lg_left =
    weeks from it to January 6. With dp (DynastyProcess' id table) also lg_exp = what he was expected to score in that
    game, from ranks scraped before its day (pregame_points; blank without them, so for most Thursday games). rows: gsis, date."""
    own = cache; cache = Path(cache or D.CACHE); N = len(rows)
    names = ("lg_pts", "lg_xfp", "lg_avg", "lg_xavg", "lg_pts2", "lg_n", "lg_days", "lg_left") + (("lg_exp",) if dp is not None else ()); out = {k: np.full(N, np.nan) for k in names}
    fs = sorted(glob.glob(str(cache / "ep_weekly_*.parquet"))); gp = cache / "games.parquet"
    if not fs or not gp.exists() or not N: return out
    fix = {**TEAM_FIX, "JAC": "JAX"}
    g = pd.read_parquet(gp, columns=["game_id", "season", "week", "gameday", "home_team", "away_team"]); g = g[g.gameday.notna()]
    g["known"] = pd.to_datetime(g.gameday).astype("datetime64[ns]") + pd.Timedelta(days=1)
    T = pd.concat([g[["game_id", "season", "week", "known", c]].rename(columns={c: "team"}) for c in ("home_team", "away_team")])
    T["season"] = T.season.astype(int); T["week"] = T.week.astype(int); T["team"] = T.team.replace(fix)
    P = pd.concat([pd.read_parquet(f, columns=["game_id", "player_id", "posteam", "total_fantasy_points", "total_fantasy_points_exp"]) for f in fs])
    P = P.rename(columns={"player_id": "gsis", "posteam": "team", "total_fantasy_points": "pts", "total_fantasy_points_exp": "xfp"}).dropna(subset=["gsis"])
    P["team"] = P.team.replace(fix); P = P.drop_duplicates(["gsis", "game_id"]).merge(T, on=["game_id", "team"])
    if gl is not None and "team" in gl:
        s = gl.loc[gl.team.notna(), ["gsis", "season", "week", "team"]].copy()
        s["season"] = s.season.astype(int); s["week"] = s.week.astype(int); s["team"] = s.team.replace(fix)
        s = s[s.season.isin(P.season.unique())].merge(T, on=["season", "week", "team"])
        P = pd.concat([P, s]).drop_duplicates(["gsis", "game_id"])            # the touch row wins: it is first
    P["gsis"] = P.gsis.astype(str); P[["pts", "xfp"]] = P[["pts", "xfp"]].fillna(0.0)
    P = P[P.gsis.isin(set(rows.gsis.astype(str)))]
    if not len(P): return out
    # every game of each team he played for from his first game on, kept while that is the team of his last game played
    first = P.groupby(["gsis", "season"]).known.min().rename("k0").reset_index()
    A = first.merge(P[["gsis", "season", "team"]].drop_duplicates()).merge(T, on=["season", "team"]); A = A[A.known >= A.k0]
    A = pd.merge_asof(A.sort_values("known", kind="mergesort"), P[["gsis", "season", "known", "team"]].rename(columns={"team": "now"}).sort_values("known", kind="mergesort"),
                      on="known", by=["gsis", "season"])
    A = A[A.team == A.now].merge(P[["gsis", "game_id", "pts", "xfp"]], on=["gsis", "game_id"], how="left").sort_values(["gsis", "season", "known"], kind="mergesort").reset_index(drop=True)
    A[["pts", "xfp"]] = A[["pts", "xfp"]].fillna(0.0); G = A.groupby(["gsis", "season"]); n = G.cumcount()
    A["lg_n"] = n.astype(float); A["lg_pts"], A["lg_xfp"] = A.pts, A.xfp
    for a, b in (("pts", "lg_avg"), ("xfp", "lg_xavg")): A[b] = np.where(n > 0, (G[a].cumsum() - A[a]) / n.clip(lower=1), np.nan)
    A["lg_pts2"] = (A.pts + G.pts.shift(1).fillna(0)) / np.minimum(n + 1, 2)
    A["lg_left"] = (pd.to_datetime((A.season + 1).astype(str) + "-01-06") + pd.Timedelta(days=1) - A.known).dt.days / 7
    x = pd.DataFrame({"gsis": rows.gsis.astype(str).values, "known": pd.to_datetime(rows.date).values.astype("datetime64[ns]"), "o": np.arange(N)}).sort_values("known", kind="mergesort")
    A["k"] = A.known; keep = ["gsis", "known", "k", "season", "week"] + [c for c in names if c not in ("lg_days", "lg_exp")]
    x = pd.merge_asof(x, A.sort_values("known", kind="mergesort")[keep], on="known", by="gsis", tolerance=pd.Timedelta(days=60)).sort_values("o")
    x["lg_days"] = (x.known - x.k).dt.days
    if dp is not None:
        pre, day = pregame_points(g[g.week <= 18], dp, own); wk, se = x.week.fillna(-9).to_numpy(dtype=int), x.season.fillna(-9).to_numpy(dtype=int)
        scraped = pd.to_datetime(pd.Series([day.get(k) for k in zip(se.tolist(), wk.tolist())], dtype="datetime64[ns]")).values; played = (x.k - pd.Timedelta(days=1)).values
        x["lg_exp"] = np.where(scraped < played, pre.reindex(pd.MultiIndex.from_arrays([x.gsis, se, wk])).fillna(0).to_numpy(dtype=float), np.nan)
    return {c: np.round(x[c].to_numpy(dtype=float), 4) for c in names}


def qb_change_form(rows, cache=None):
    """per row: a receiver's PPR per game in games his team's usual QB did not start (the passer with the most attempts
    that game was not the one with the most attempts that season), and his PPR per game in the other games, over the
    last four complete seasons and this one, known by the date (game day + 1): (ppg_alt_qb, n_alt_qb, ppg_main_qb).
    Proven success through a QB change (Oliver 2026-11-22: Chase "when Burrow went down"). NaN without such games."""
    import glob
    cache = Path(cache or D.CACHE)
    N = len(rows); a_p, a_n, m_p = np.full(N, np.nan), np.full(N, np.nan), np.full(N, np.nan)
    fs = sorted(glob.glob(str(cache / "ep_weekly_*.parquet"))); gp = cache / "games.parquet"
    if not fs or not gp.exists(): return a_p, a_n, m_p
    G = pd.concat([pd.read_parquet(f, columns=["season", "game_id", "player_id", "posteam", "pass_attempt", "total_fantasy_points"]) for f in fs])
    G = G.merge(pd.read_parquet(gp, columns=["game_id", "gameday"]), on="game_id", how="left")
    G["known"] = pd.to_datetime(G.gameday) + pd.Timedelta(days=1); G = G.dropna(subset=["player_id", "known", "posteam"])
    pa = G.groupby(["posteam", "season", "player_id"]).pass_attempt.sum().reset_index().sort_values("pass_attempt", kind="mergesort")
    main = pa.drop_duplicates(["posteam", "season"], keep="last").set_index(["posteam", "season"]).player_id
    gs = G.sort_values("pass_attempt", kind="mergesort").drop_duplicates(["game_id", "posteam"], keep="last").set_index(["game_id", "posteam"]).player_id
    G["starter"] = [gs.get((g, t)) for g, t in zip(G.game_id, G.posteam)]
    G["alt"] = [st != main.get((t, y)) for st, t, y in zip(G.starter, G.posteam, G.season)]
    G = G.sort_values(["player_id", "known"], kind="mergesort")
    by = {k: (v.known.values, v.season.values.astype(int), v.total_fantasy_points.to_numpy(dtype=float), v.alt.values.astype(bool)) for k, v in G.groupby("player_id")}
    d = pd.to_datetime(rows.date).values.astype("datetime64[ns]"); di = pd.DatetimeIndex(d); s = np.where(di.month >= 3, di.year, di.year - 1)
    for i, g in enumerate(rows.gsis.astype(str).values):
        t = by.get(g)
        if t is None: continue
        k = int(np.searchsorted(t[0], d[i], side="right")); w = t[1][:k] >= s[i] - 4
        al = w & t[3][:k]; mn = w & ~t[3][:k]
        if al.any(): a_p[i] = t[2][:k][al].mean(); a_n[i] = al.sum()
        if mn.any(): m_p[i] = t[2][:k][mn].mean()
    return np.round(a_p, 5), a_n, np.round(m_p, 5)


def _deal_ends(v, extend, cap=0.015):
    """[(year signed, last season)] of one player's deals, each counted from the year it was signed or, with `extend`, extensions from the end of the old deal. Over The Cap gives an extension its NEW years only, and they start when the old deal ends: Cooper Kupp's three
    of 2022 run through 2026, George Kittle's five of 2020 through 2025. A deal counts as an extension when it is signed before the old one ends, with the same team (or one
    he was traded to), for `cap` of the salary cap or more a year. A first-round rookie extended early also has his fifth-year option first."""
    out, end, teams = [], None, set()
    for y, g in v.groupby("year_signed", sort=True):
        k = g.loc[g.years.idxmax()]; t = set(str(k.get("team", "")).split("/")); n = float(k.years); pct = k.get("apy_cap_pct", 0)
        first = len(out) == 1 and k.get("draft_round") == 1 and out[0][0] == k.get("draft_year")
        if extend and end is not None and y <= end and (pct if pct == pct and pct is not None else 0) >= cap and (t & teams or len(t) > 1): e = end + n + first
        else: e = y + n - 1
        out.append((float(y), float(e))); end, teams = e, t
    return np.array(out, dtype=float)


def contract_left(rows, contracts, extend=False):
    """seasons left on the player's latest NFL contract after this one (0 = its final season; the season whose rosters
    count from March 1), from the latest deal signed in or before that season; negative = his last deal has run out,
    NaN = no deal on record. rows: gsis, date. contracts: Over The Cap's history (lotg_support.contracts.load_contracts).
    extend: an extension runs on from the deal it extends (the true end); without it, from the day it was signed, which is about as long as its guarantees last."""
    c = contracts[contracts.gsis_id.notna() & contracts.year_signed.notna() & contracts.years.notna()]
    by = {str(k): _deal_ends(v, extend) for k, v in c.groupby(c.gsis_id.astype(str))}
    di = pd.DatetimeIndex(pd.to_datetime(rows.date).values); s = np.where(di.month >= 3, di.year, di.year - 1)
    out = np.full(len(rows), np.nan); gs = rows.gsis.astype(str).values; now = np.zeros(len(rows), dtype=bool)
    new = np.array([g in by and bool((by[g][:, 0] == y).any()) for g, y in zip(gs, s)], dtype=bool); now[new] = deal_known(gs[new], s[new], di.values[new], contracts)
    for i, (g, y) in enumerate(zip(gs, s)):
        v = by.get(g)
        if v is None: continue
        v = v[v[:, 0] <= (y if now[i] else y - 1)]
        if len(v): out[i] = v[np.argmax(v[:, 0]), 1] - y
    return out


def game_form(gl, gsis, date_v, l0_s, n=10):
    """Game-by-game form as known on each date. `gl`: one row per game played (gsis, season, known, ppr, off_pct).
    Returns a dict of arrays:
      duds_2y / full_2y: in the last two complete seasons (l0_s and l0_s - 1), games with a full role (50%+ of the
        offensive snaps, so not a game he left hurt or a backup's cameo) and, of those, games under 5 PPR (a dud);
      s15_4y / s16_4y / ppg_l0 / ppg_l1: complete seasons (8+ games) of the last four at 15+ / 16+ PPR per game, the
        last two seasons' PPG; ppg_cur / gp_cur: this season's PPR per game and games so far;
      ypc_2y: yards per carry over the last two complete seasons (100+ carries);
      max_2y: his best single game (PPR) known by the date in the last two complete seasons and this one;
      g15_3y: games at 15+ PPR in the last three complete seasons;
      form_last / form_prev: mean PPR of his last `n` games played by the date and of the `n` before (NaN when he has
        fewer than n / 2n games); they cross seasons, so a rookie who faded late carries that into year two."""
    gsis = np.asarray(gsis).astype(str); date_v = np.asarray(date_v, dtype="datetime64[ns]"); l0_s = np.asarray(l0_s, dtype=int)
    N = len(gsis); out = {k: np.full(N, np.nan) for k in ("duds_2y", "full_2y", "form_last", "form_prev", "s15_4y", "s16_4y", "ppg_l0", "ppg_l1", "ppg_cur", "gp_cur", "ypc_2y", "max_2y", "g15_3y")}
    if gl is None or not len(gl): return out
    g = gl.dropna(subset=["ppr"]).copy(); g["gsis"] = g.gsis.astype(str)
    full = g.off_pct.fillna(0).values >= FULL_SNAPS
    g["full"] = full.astype(float); g["dud"] = (full & (g.ppr.values < DUD_PTS)).astype(float)
    by_s = g.groupby(["gsis", "season"])[["full", "dud"]].sum()
    for k, c in (("full_2y", "full"), ("duds_2y", "dud")):
        a = by_s[c].reindex(pd.MultiIndex.from_arrays([gsis, l0_s])).fillna(0).values
        b = by_s[c].reindex(pd.MultiIndex.from_arrays([gsis, l0_s - 1])).fillna(0).values
        out[k] = a + b
    # big seasons: PPR per game in each complete season with 8+ games played; how many of the last four reached 15 / 16,
    # and last season's PPG (8+ games)
    ss = g.groupby(["gsis", "season"]).ppr.agg(["mean", "size"]); ppg = ss["mean"].where(ss["size"] >= 8)
    lk = [ppg.reindex(pd.MultiIndex.from_arrays([gsis, l0_s - k])).values for k in range(4)]
    out["s15_4y"] = sum(np.nan_to_num(x) >= 15 for x in lk).astype(float); out["s16_4y"] = sum(np.nan_to_num(x) >= 16 for x in lk).astype(float)
    out["ppg_l0"] = lk[0]; out["ppg_l1"] = lk[1]
    n15 = g.assign(g15=(g.ppr.values >= 15).astype(float)).groupby(["gsis", "season"]).g15.sum()
    out["g15_3y"] = sum(n15.reindex(pd.MultiIndex.from_arrays([gsis, l0_s - k])).fillna(0).values for k in range(3))
    # yards per carry over the last two complete seasons (100+ carries between them)
    if "rush_car" in g:
        rc = g.groupby(["gsis", "season"])[["rush_car", "rush_yds"]].sum()
        c2 = sum(rc.rush_car.reindex(pd.MultiIndex.from_arrays([gsis, l0_s - k])).fillna(0).values for k in range(2))
        y2 = sum(rc.rush_yds.reindex(pd.MultiIndex.from_arrays([gsis, l0_s - k])).fillna(0).values for k in range(2))
        out["ypc_2y"] = np.where(c2 >= 100, y2 / np.maximum(c2, 1), np.nan)
    g = g.sort_values(["gsis", "known"]); groups = {k: (v.known.values.astype("datetime64[ns]"), v.ppr.values.astype(float), v.season.values.astype(int)) for k, v in g.groupby("gsis")}
    memo = {}           # a row's values depend only on (player, games known by the date, last complete season)
    for i in range(N):
        t = groups.get(gsis[i])
        if t is None: continue
        k = int(np.searchsorted(t[0], date_v[i], side="right"))          # games known by the date
        key = (gsis[i], k, l0_s[i]); r = memo.get(key)
        if r is None:
            cs = np.r_[0.0, np.cumsum(t[1][:k])]
            fl = (cs[k] - cs[k - n]) / n if k >= n else None
            fp = (cs[k - n] - cs[k - 2 * n]) / n if k >= 2 * n else None
            cur = t[2][:k] == l0_s[i] + 1                                # this season's games so far (none in the offseason)
            gc = cur.sum(); pc = t[1][:k][cur].mean() if cur.any() else None
            rec = t[2][:k] >= l0_s[i] - 1                                # the last two complete seasons and this one
            mx = t[1][:k][rec].max() if rec.any() else None
            r = memo[key] = (fl, fp, gc, pc, mx)
        fl, fp, gc, pc, mx = r
        if fl is not None: out["form_last"][i] = fl
        if fp is not None: out["form_prev"][i] = fp
        out["gp_cur"][i] = gc
        if pc is not None: out["ppg_cur"][i] = pc
        if mx is not None: out["max_2y"][i] = mx
    return out


def since_injury(gl, iw, gsis, date_v):
    """(PPR per game, games) in the games he played after his last week out or on IR (an Out / Doubtful report, IR or
    PUP), both known by the date; NaN when no such week is known (a player with no injury on record). The week he was
    out is left out even if he played in it. `gl`: games played (gsis, season, week, known, ppr); `iw`: the weeks out
    (gsis, season, week, known)."""
    gsis = np.asarray(gsis).astype(str); date_v = np.asarray(date_v, dtype="datetime64[ns]"); N = len(gsis)
    ppg, gp = np.full(N, np.nan), np.full(N, np.nan)
    if gl is None or iw is None or not len(gl) or not len(iw): return ppg, gp
    g = gl.dropna(subset=["ppr"]).assign(gsis=lambda x: x.gsis.astype(str), k=lambda x: x.season.astype(int) * 100 + x.week.astype(int)).sort_values("known")
    w = iw.assign(gsis=lambda x: x.gsis.astype(str), k=lambda x: x.season.astype(int) * 100 + x.week.astype(int)).sort_values("known")
    G = {a: (v.known.values.astype("datetime64[ns]"), v.k.values, v.ppr.values.astype(float)) for a, v in g.groupby("gsis")}
    I_ = {a: (v.known.values.astype("datetime64[ns]"), np.maximum.accumulate(v.k.values)) for a, v in w.groupby("gsis")}
    memo = {}
    for i in range(N):
        t = I_.get(gsis[i])
        if t is None: continue
        j = int(np.searchsorted(t[0], date_v[i], side="right"))
        if j == 0: continue
        u = G.get(gsis[i])
        k = int(np.searchsorted(u[0], date_v[i], side="right")) if u is not None else -1
        key = (gsis[i], j, k); r = memo.get(key)       # depends only on the weeks out and games known by the date
        if r is None:
            last = t[1][j - 1]; ppg_, gp_ = np.nan, 0
            if u is not None:
                m = u[1][:k] > last
                gp_ = int(m.sum()); ppg_ = float(u[2][:k][m].mean()) if gp_ else np.nan
            r = memo[key] = (ppg_, gp_)
        ppg[i], gp[i] = r
    return ppg, gp


def _known_games(gl, gsis):
    """{gsis: that player's game-log rows sorted by when each game is known}"""
    g = gl.assign(gsis=gl.gsis.astype(str)).sort_values(["known", "season", "week"])
    return {a: v for a, v in g.groupby("gsis") if a in set(gsis)}


def _rows_of(keys, where=None):
    """{key: the row positions holding it, ascending} (over the rows where `where`, all by default)"""
    keys = np.asarray(keys, dtype=object); ix = np.arange(len(keys)) if where is None else np.where(where)[0]
    if not len(ix): return {}
    return {k: ix[v] for k, v in pd.Series(keys[ix]).groupby(keys[ix], sort=False).indices.items()}


def _n_known(known, dv):
    """for each date in dv, how many of `known` are on or before it: the set `known <= date` is the same for every date
    with the same count (NaT is never on or before a date), so a per-row result read off that set depends only on it"""
    return np.searchsorted(np.sort(np.asarray(known, dtype="datetime64[ns]")), dv, side="right")


def target_lead(rows, gl, min_games=4, share=0.18, horizon=17):
    """(weight, share) of the player's last week leading his team in season-to-date targets (at least `min_games` team
    games into a season, with `share`+ of the team's targets), known by the row's date: weight = 1 at that week, fading to
    0 over his next `horizon` games played (Oliver 2026-11-09: a target leader keeps a boost "extended over a large part of
    the following 17 games after the targets lead is lost"); NaN share / 0 weight when he never led. `gl`: games played
    with gsis, season, week, known, team, gl_tgt."""
    N = len(rows); w, sh = np.zeros(N), np.full(N, np.nan)
    if gl is None or "team" not in gl or not len(gl): return w, sh
    g = gl.dropna(subset=["team"]).assign(gsis=lambda x: x.gsis.astype(str), gl_tgt=lambda x: x.gl_tgt.fillna(0).astype(float))
    g = g.sort_values(["season", "week"])
    g["cum"] = g.groupby(["season", "team", "gsis"]).gl_tgt.cumsum()
    lead = []
    for (s, t), d in g.groupby(["season", "team"]):
        wk = np.sort(d.week.unique())
        piv = d.pivot_table(index="week", columns="gsis", values="gl_tgt", aggfunc="sum").reindex(wk).fillna(0).cumsum()
        tot = piv.sum(axis=1).values; ng = np.arange(1, len(wk) + 1)
        best = piv.values.max(axis=1); arg = piv.values.argmax(axis=1)
        second = np.sort(piv.values, axis=1)[:, -2] if piv.shape[1] > 1 else np.zeros(len(wk))
        for k in range(len(wk)):
            if ng[k] >= min_games and tot[k] > 0 and best[k] / tot[k] >= share and best[k] > second[k]:
                lead.append((piv.columns[arg[k]], s, wk[k], best[k] / tot[k]))
    if not lead: return w, sh
    L = pd.DataFrame(lead, columns=["gsis", "season", "week", "share"])
    kn = g.drop_duplicates(["gsis", "season", "week"]).set_index(["gsis", "season", "week"]).known
    L["known"] = kn.reindex(pd.MultiIndex.from_frame(L[["gsis", "season", "week"]])).values
    L = L.dropna(subset=["known"]).sort_values("known")
    LG = {a: v for a, v in L.groupby("gsis")}; GG = _known_games(g, set(L.gsis))
    # the same per-row arithmetic on arrays taken out of the frames once (the loop read them off pandas every row)
    LA = {a: (l.known.values.astype("datetime64[ns]"), l.season.values, l.week.values, l.share.values) for a, l in LG.items()}
    UA = {a: (u.known.values.astype("datetime64[ns]"), u.season.values, u.week.values) for a, u in GG.items()}
    gs = np.asarray(rows.gsis).astype(str); dv = np.asarray(rows.date, dtype="datetime64[ns]")
    for a, ix in _rows_of(gs, np.isin(gs, list(LA))).items():     # per player: a row's result is a function of (j, games known)
        l = LA[a]; uk, us, uw = UA[a]
        J = np.searchsorted(l[0], dv[ix], side="right"); K = _n_known(uk, dv[ix]); memo = {}
        for i, j, k in zip(ix, J, K):
            if j == 0: continue
            r = memo.get((j, k))
            if r is None:
                rs, rw = l[1][j - 1], l[2][j - 1]
                after = ((us > rs) | ((us == rs) & (uw > rw))) & (uk <= dv[i])
                r = memo[(j, k)] = max(0.0, 1.0 - after.sum() / horizon)
            w[i] = r; sh[i] = l[3][j - 1]
    return w, sh


def recent_max(rows, gl, n=3, min_off=0.5):
    """the best PPR game in the player's last `n` healthy games known by the date (a game on at least `min_off` of the
    offensive snaps; Oliver 2026-11-09: "within the last 3 healthy games ... had a game over 30")"""
    N = len(rows); out = np.full(N, np.nan)
    if gl is None or not len(gl): return out
    g = gl[gl.off_pct.fillna(0) >= min_off] if "off_pct" in gl else gl
    GG = _known_games(g.dropna(subset=["ppr"]), set(np.asarray(rows.gsis).astype(str)))
    GA = {a: (u.known.values.astype("datetime64[ns]"), u.ppr.values) for a, u in GG.items()}
    gs = np.asarray(rows.gsis).astype(str); dv = np.asarray(rows.date, dtype="datetime64[ns]")
    for a, ix in _rows_of(gs, np.isin(gs, list(GA))).items():
        u = GA[a]; K = np.searchsorted(u[0], dv[ix], side="right"); memo = {}
        for i, k in zip(ix, K):
            if k:
                r = memo.get(k)
                if r is None: r = memo[k] = float(u[1][max(0, k - n):k].max())
                out[i] = r
    return out


def recent_max_ago(rows, gl, n=3, min_off=0.5):
    """how many games he has played (on any share of the snaps) since the game recent_max reads: a part-time back's one big day stays among his last `n` full games for months"""
    N = len(rows); out = np.full(N, np.nan)
    if gl is None or not len(gl): return out
    GG = _known_games(gl.dropna(subset=["ppr"]), set(np.asarray(rows.gsis).astype(str)))
    gs = np.asarray(rows.gsis).astype(str); dv = np.asarray(rows.date, dtype="datetime64[ns]")
    for a, ix in _rows_of(gs, np.isin(gs, list(GG))).items():
        u = GG[a]; ppr = u.ppr.values; full = np.flatnonzero(u.off_pct.fillna(0).values >= min_off) if "off_pct" in u else np.arange(len(u)); memo = {}
        for i, k in zip(ix, np.searchsorted(u.known.values.astype("datetime64[ns]"), dv[ix], side="right")):
            r = memo.get(k)
            if r is None:
                j = full[full < k][-n:]
                r = memo[k] = float(k - 1 - j[len(j) - 1 - int(np.argmax(ppr[j][::-1]))]) if len(j) else np.nan
            out[i] = r
    return out


def snap_jump(rows, gl, n=2, prev=4):
    """in-season role change: the mean share of offensive snaps in his last `n` games known by the date minus the mean
    over the `prev` games before them, same season only; NaN without n + 2 games that season (2026-12-12 scoreboard
    draft: bidders pay for a new role before the points come)"""
    N = len(rows); out = np.full(N, np.nan)
    if gl is None or not len(gl) or "off_pct" not in gl: return out
    GG = _known_games(gl.dropna(subset=["off_pct"]), set(np.asarray(rows.gsis).astype(str)))
    GA = {a: (u.known.values.astype("datetime64[ns]"), u.off_pct.values.astype(float), u.season.values.astype(int)) for a, u in GG.items()}
    gs = np.asarray(rows.gsis).astype(str); dv = np.asarray(rows.date, dtype="datetime64[ns]")
    for a, ix in _rows_of(gs, np.isin(gs, list(GA))).items():
        u = GA[a]; K = np.searchsorted(u[0], dv[ix], side="right"); memo = {}
        for i, k in zip(ix, K):
            if k < n + 2: continue
            r = memo.get(k)
            if r is None:
                s_ = u[2][k - 1]; lo = max(0, k - n - prev)
                same = u[2][lo:k] == s_
                last, before = u[1][lo:k][same][-n:], u[1][lo:k][same][:-n]
                r = memo[k] = float(last.mean() - before.mean()) if len(last) == n and len(before) >= 2 else np.nan
            out[i] = r
    return out


def touch_games(rows, gl, thr=20):
    """career games with more than `thr` touches (carries + receptions) known by the date (Oliver 2026-11-09: an RB with
    few such games has not carried a workhorse load yet)"""
    N = len(rows); out = np.zeros(N)
    if gl is None or not len(gl) or "rec" not in gl: return out
    g = gl.assign(t=gl.rush_car.fillna(0) + gl.rec.fillna(0))
    g = g[g.t > thr]
    GG = _known_games(g, set(np.asarray(rows.gsis).astype(str)))
    GA = {a: u.known.values.astype("datetime64[ns]") for a, u in GG.items()}
    gs = np.asarray(rows.gsis).astype(str); dv = np.asarray(rows.date, dtype="datetime64[ns]")
    for a, ix in _rows_of(gs, np.isin(gs, list(GA))).items():
        out[ix] = np.searchsorted(GA[a], dv[ix], side="right")
    return out


def season_ranks(gl, pos_of, pos):
    """{(gsis, season): rank} by total PPR among `pos` players in each complete regular season"""
    g = gl.assign(gsis=gl.gsis.astype(str)); g = g[g.gsis.map(pos_of) == pos]
    t = g.groupby(["season", "gsis"]).ppr.sum().reset_index()
    t["rk"] = t.groupby("season").ppr.rank(ascending=False, method="min")
    return t.set_index(["gsis", "season"]).rk


def te_slide(rows, gl, pos_of, l0_s, top=7, deep=20, recent=4, top_wk=5, recover=3):
    """(slide, recovered, was_top) for TEs: slide = 1 when his last two complete seasons both finished outside the top `top` TEs
    by total PPR, 2 when the last one was also outside the top `deep` (Oliver 2026-11-09); recovered = 1 when at least
    `recover` of his last `recent` games known by the date were top-`top_wk` TE weeks (his top-5 form back over several
    weeks), which lifts the fade; was_top = 1 when a season before those two finished in the top `top`"""
    N = len(rows); slide, rec, was = np.zeros(N), np.zeros(N), np.zeros(N)
    if gl is None or not len(gl): return slide, rec, was
    rk = season_ranks(gl, pos_of, "TE")
    gs = np.asarray(rows.gsis).astype(str); l0 = np.asarray(l0_s).astype(int)
    r0 = rk.reindex(pd.MultiIndex.from_arrays([gs, l0])).values; r1 = rk.reindex(pd.MultiIndex.from_arrays([gs, l0 - 1])).values
    out0 = np.nan_to_num(r0, nan=99) > top; out1 = np.nan_to_num(r1, nan=99) > top
    played = ~np.isnan(r0) | ~np.isnan(r1)
    slide = (out0 & out1 & played).astype(float) * (1 + (np.nan_to_num(r0, nan=99) > deep))
    best = rk[rk <= top].reset_index()
    wm = {}
    for i in np.where(slide > 0)[0]:
        k_ = (gs[i], l0[i])
        if k_ not in wm: wm[k_] = float(((best.gsis == gs[i]) & (best.season < l0[i] - 1)).any())
        was[i] = wm[k_]
    g = gl.assign(gsis=gl.gsis.astype(str)); g = g[g.gsis.map(pos_of) == "TE"].dropna(subset=["ppr"])
    g["wk_rk"] = g.groupby(["season", "week"]).ppr.rank(ascending=False, method="min")
    GG = _known_games(g, set(gs[slide > 0])); dv = np.asarray(rows.date, dtype="datetime64[ns]")
    GA = {a: (u.known.values.astype("datetime64[ns]"), u.wk_rk.values) for a, u in GG.items()}
    for i in np.where(slide > 0)[0]:
        u = GA.get(gs[i])
        if u is None: continue
        k = int(np.searchsorted(u[0], dv[i], side="right"))
        if k >= recover: rec[i] = float((u[1][max(0, k - recent):k] <= top_wk).sum() >= recover)
    return slide, rec, was


def qb_hurt_or_top(rows, gl, pos_of, l0_s, top=5, min_g=6, hurt_g=12):
    """consecutive complete seasons, back from the last one, in which a QB either finished top `top` in PPR per game
    (at least `min_g` games) or was hurt (played fewer than `hurt_g` games but some), counted only while at least one
    of them is a top finish and at least one a hurt season (Oliver 2026-11-09: Burrow, top 5 when healthy; a QB top 5
    every year is priced by that already)"""
    N = len(rows); out = np.zeros(N)
    if gl is None or not len(gl): return out
    g = gl.assign(gsis=gl.gsis.astype(str)); g = g[g.gsis.map(pos_of) == "QB"].dropna(subset=["ppr"])
    t = g.groupby(["season", "gsis"]).ppr.agg(["sum", "size"]).reset_index()
    t["ppg"] = t["sum"] / t["size"]
    t["rk"] = t.where(t["size"] >= min_g).groupby("season").ppg.rank(ascending=False, method="min")
    t["top"] = t.rk <= top; t["hurt"] = (t["size"] < hurt_g) & ~t.top
    T = {(a, int(b)): (bool(tp), bool(h)) for a, b, tp, h in zip(t.gsis, t.season, t.top, t.hurt)}
    gs = np.asarray(rows.gsis).astype(str); l0 = np.asarray(l0_s).astype(int); memo = {}
    for i in np.where(np.isin(gs, list({a for a, _ in T})))[0]:
        k = (gs[i], l0[i])
        if k not in memo:
            n = tops = hurts = 0; s = l0[i]
            while (gs[i], s) in T:
                tp, h = T[(gs[i], s)]
                if not (tp or h): break
                n += 1; tops += tp; hurts += h; s -= 1
            memo[k] = n if tops and hurts else 0
        out[i] = memo[k]
    return out


def big_games(rows, gl, min_off=0.5):
    """career games known by the date with at least `min_off` of the offensive snaps ("significant snaps")"""
    N = len(rows); out = np.zeros(N)
    if gl is None or not len(gl) or "off_pct" not in gl: return out
    GG = _known_games(gl[gl.off_pct.fillna(0) >= min_off], set(np.asarray(rows.gsis).astype(str)))
    GA = {a: u.known.values.astype("datetime64[ns]") for a, u in GG.items()}
    gs = np.asarray(rows.gsis).astype(str); dv = np.asarray(rows.date, dtype="datetime64[ns]")
    for a, ix in _rows_of(gs, np.isin(gs, list(GA))).items():
        out[ix] = np.searchsorted(GA[a], dv[ix], side="right")
    return out


def pass_ypg(rows, gl, cur_s, l0_s, in_season, min_g=4):
    """passing yards per game: this season's games known by the date once he has `min_g`, else the last complete
    season's (at least `min_g` games); NaN otherwise. `gl` needs pass_yds."""
    N = len(rows); out = np.full(N, np.nan)
    if gl is None or not len(gl) or "pass_yds" not in gl: return out
    g = gl.dropna(subset=["pass_yds"]).assign(gsis=lambda x: x.gsis.astype(str))
    GG = {a: v for a, v in g.groupby("gsis")}
    gs = np.asarray(rows.gsis).astype(str); dv = np.asarray(rows.date, dtype="datetime64[ns]")
    cur_s = np.asarray(cur_s); l0_s = np.asarray(l0_s); ins = np.asarray(in_season, dtype=bool)
    GA = {a: (v.season.values, v.known.values.astype("datetime64[ns]"), v.pass_yds.values.astype(float)) for a, v in GG.items()}
    memo = {}            # a row reads this season's games known by the date or last season's: each combination once
    NK = np.zeros(N, dtype=np.int64)                 # (the set of games known by the date: by how many are)
    for a, ix in _rows_of(gs, (np.asarray(rows.pos) == "QB") & np.isin(gs, list(GA))).items():
        NK[ix] = _n_known(GA[a][1], dv[ix])
    for i in np.where(np.asarray(rows.pos) == "QB")[0]:
        v = GG.get(gs[i])
        if v is None: continue
        mk = (gs[i], bool(ins[i]), cur_s[i], l0_s[i], int(NK[i]) if ins[i] else -1)
        r = memo.get(mk, memo)
        if r is memo:     # (whole yards: the sum is exact in any order)
            se, kn, py = GA[gs[i]]
            c = ((se == cur_s[i]) & (kn <= dv[i])) if ins[i] else np.zeros(len(se), dtype=bool)
            u = c if c.sum() >= min_g else (se == l0_s[i]); nu = int(u.sum())
            r = memo[mk] = float(py[u].sum() / nu) if nu >= min_g else None
        if r is not None: out[i] = r
    return out


def season_keys(dates):
    """(this season, in season?, last complete season) for each date, as add_x defines them"""
    dv = pd.to_datetime(pd.Series(dates)).values.astype("datetime64[ns]")
    seasons = np.array(sorted(KO)); ko = np.array([KO[y] for y in seasons], dtype="datetime64[ns]")
    j = np.searchsorted(ko, dv, side="right") - 1; cur_s = seasons[np.clip(j, 0, None)]
    ins = (dv < (ko[np.clip(j, 0, None)] + np.timedelta64(20 * 7, "D"))) & (j >= 0)
    return cur_s, ins, np.where(ins, cur_s - 1, cur_s)


def round5_columns(rows, gl, pos_of, adds):
    """the round-5 rule inputs (Oliver 2026-11-09) for rows (sid, gsis, date, pos): target lead, last-3 healthy max, 20+
    touch games, TE slide, QB hurt-or-top streak, games on half the snaps, league draft price, passing yards a game"""
    cur_s, ins, l0 = season_keys(rows.date)
    out = {}
    out["e_x_tgt_lead_w"], out["e_x_tgt_lead_sh"] = target_lead(rows, gl)
    out["e_x_recent_max3"] = recent_max(rows, gl); out["e_x_recent_max_ago"] = recent_max_ago(rows, gl)
    out["e_x_snap_jump"] = snap_jump(rows, gl)
    out["e_x_touch20"] = touch_games(rows, gl)
    out["e_x_te_slide"], out["e_x_te_recovered"], out["e_x_te_was_top"] = te_slide(rows, gl, pos_of, l0)
    out["e_x_qb_hurt_top"] = qb_hurt_or_top(rows, gl, pos_of, l0)
    out["e_x_big_games"] = big_games(rows, gl)
    out["e_x_league_draft_price"] = league_draft_price(rows, adds)
    out["e_x_pass_ypg"] = pass_ypg(rows, gl, cur_s, l0, ins)
    out["e_x_catch3"] = catch_rate(rows, gl)
    return out


def rb_room(rows, gl, roster, dp, pos_of, top=15, proven_ppg=None, min_games=6):
    """(prev_rank, comp) for RBs (Oliver 2026-11-09, the Aug 2025 Conner trade): prev_rank = his RB rank by total PPR in
    his last complete season (NaN if unranked); comp = how many RBs his team (on the date) added for the season after it:
    rookies the NFL took in rounds 1-2 (counted from the draft) plus veterans who joined it that offseason with a proven
    season (DEPARTED_PPG+ PPR a game over 6+ games in either of the two seasons before). The joiners use the team's first
    roster week (the small hindsight the move flags use)."""
    N = len(rows); rank = np.full(N, np.nan); comp = np.zeros(N)
    if gl is None or roster is None or not len(gl): return rank, comp
    _, _, l0 = season_keys(rows.date); l0 = np.asarray(l0).astype(int)
    gs = np.asarray(rows.gsis).astype(str); is_rb = np.asarray(rows.pos) == "RB"
    rk = season_ranks(gl, pos_of, "RB"); rank = np.where(is_rb, rk.reindex(pd.MultiIndex.from_arrays([gs, l0])).values, np.nan)
    rook = nfl_draft_comp(rows.assign(pos=np.where(is_rb, "RB", "_")), dp, roster, max_round=2)   # no `gone`: a rookie competes either way
    thr = (proven_ppg or DEPARTED_PPG)["RB"]
    g = gl.assign(gsis=gl.gsis.astype(str)).groupby(["gsis", "season"]).ppr.agg(["mean", "count"])
    proven = set(i for i, q in g.iterrows() if q["count"] >= min_games and q["mean"] >= thr)
    r = roster.dropna(subset=["gsis", "team"]).assign(gsis=lambda x: x.gsis.astype(str)).sort_values(["season", "week"])
    first = r.groupby(["gsis", "season"]).team.first(); last = r.groupby(["gsis", "season"]).team.last()
    joins = {}                                                  # (team, season) -> RBs who joined it that offseason with a proven season
    for (p_, y), t in first.items():
        if pos_of.get(p_) != "RB" or last.get((p_, y - 1)) == t: continue
        if (p_, y - 1) in proven or (p_, y - 2) in proven: joins.setdefault((t, int(y)), set()).add(p_)
    dv = pd.to_datetime(rows.date).values.astype("datetime64[ns]"); team = team_on(gs, dv, roster)
    since = {}
    if TEAM_DATES and RT is not None:
        k = [(p_, y) for (_, y), v in joins.items() for p_ in v]
        if k: since = dict(zip(k, between([a for a, _ in k], [b for _, b in k], np.full(len(k), np.datetime64("2000-01-01", "ns")))[2]))
    for i in np.where(is_rb)[0]:
        j = {p_ for p_ in joins.get((team[i], int(l0[i]) + 1), set()) - {gs[i]} if not since.get((p_, int(l0[i]) + 1), dv[i]) > dv[i]}
        comp[i] = rook[i] + len(j)
    return rank, comp


def catch_rate(rows, gl, seasons=3, min_tgt=30):
    """receptions / targets over his last two complete seasons and this one (games known by the date); NaN under
    `min_tgt` targets. gl: games played with gsis, season, known, gl_tgt, rec (Oliver 2026-11-10: the target-lead boost
    is for a receiver who catches the ball)"""
    N = len(rows); out = np.full(N, np.nan)
    if gl is None or "rec" not in gl or not len(gl): return out
    g = gl.dropna(subset=["gl_tgt"]).assign(gsis=lambda x: x.gsis.astype(str), known=lambda x: pd.to_datetime(x.known))
    by = {k: (v.season.values.astype(int), v.known.values.astype("datetime64[ns]"), v.gl_tgt.values.astype(float), np.nan_to_num(v.rec.values.astype(float)))
          for k, v in g.groupby("gsis")}
    _, _, l0 = season_keys(rows.date)
    gs = np.asarray(rows.gsis).astype(str); dv = np.asarray(pd.to_datetime(pd.Series(np.asarray(rows.date))).values, dtype="datetime64[ns]")
    for a, ix in _rows_of(gs, np.isin(gs, list(by))).items():   # a row's mask is a function of (season, games known)
        t = by[a]; K = _n_known(t[1], dv[ix]); memo = {}
        for i, k in zip(ix, K):
            mk = (int(l0[i]), k); r = memo.get(mk, memo)
            if r is memo:
                m = (t[0] >= int(l0[i]) - (seasons - 2)) & (t[1] <= dv[i])
                tg = t[2][m].sum()
                r = memo[mk] = t[3][m].sum() / tg if tg >= min_tgt else None
            if r is not None: out[i] = r
    return out


# (Oliver 2026-12-27, "start working on these no news jumps") the half of the summer cut that ends with the league draft came off in one night: every year about 75 of the
# 126 players worth $100+ rose 10% or more the day after it (Amari Cooper June 2023, $174 to $317). It now comes off over DRAFT_EASE days, quickest at first: teams have
# their rookies and turn back to trading over the next week or so. Not in STARTUP_YEAR: that draft was the start of the league, with no price before it.
DRAFT_EASE, STARTUP_YEAR = 10, 2020


def league_draft_done(rows, adds):
    """0 to 1 over the DRAFT_EASE days after that calendar year's league rookie draft (its Draft additions' day), 0 before or on it, NaN in a
    year with no Draft rows (the summer rule then runs to kickoff - 3 days, as before): Oliver 2026-11-09, the summer
    level shift ends with the draft"""
    a = adds[adds.type == "Draft"].dropna(subset=["date"])
    day = pd.to_datetime(a.date).dt.normalize().groupby(pd.to_datetime(a.date).dt.year).max()
    dv = pd.to_datetime(pd.Series(np.asarray(rows.date))).dt.normalize()
    d = dv.dt.year.map(day); since = (dv - d).dt.days
    done = np.where(dv.dt.year == STARTUP_YEAR, since > 0, np.sqrt(np.clip(since / DRAFT_EASE, 0, 1)))
    return np.where(d.isna(), np.nan, done.astype(float))


def league_draft_price(rows, adds):
    """what the league paid for the player in its rookie draft (the latest Draft addition on or before the date, in
    league FAAB); NaN if he was never drafted in it"""
    a = adds[adds.type == "Draft"].dropna(subset=["price"]).sort_values("date")
    D = {s: (v.date.values.astype("datetime64[ns]"), v.price.values.astype(float)) for s, v in a.groupby(a.sid.astype(str))}
    sid = np.asarray(rows.sid).astype(str); dv = np.asarray(rows.date, dtype="datetime64[ns]"); out = np.full(len(rows), np.nan)
    for a, ix in _rows_of(sid, np.isin(sid, list(D))).items():
        t = D[a]; j = np.searchsorted(t[0], dv[ix], side="right")
        out[ix[j > 0]] = t[1][j[j > 0] - 1]
    return out


def jailed(gsis, date_v, off, kind="legal"):
    """1 from the day a player is arrested on a charge that ends his career for the foreseeable future and his team lets
    him go (offfield_events.csv, kind "legal"), until the event's end date if it has one; else 0.
    kind "retired": from the day he announced it, until he came back"""
    out = np.zeros(len(gsis)); g = np.asarray(gsis)
    for r in off[off.kind == kind].itertuples():
        b = np.datetime64(r.end) if pd.notna(r.end) else np.datetime64("2100-01-01")
        out = np.maximum(out, ((g == r.gsis_id) & (date_v >= np.datetime64(r.start)) & (date_v < b)).astype(float))
    return out


def offseason_flags(date_v, fw, ko_up, jun1, career_over):
    """(unsigned, offseason) for each row. `fw` = the player's first regular-season roster week of the upcoming season
    (NaN = never on one), `ko_up` its kickoff, `jun1` its June 1.
    unsigned: from June 1 until he first appears on a roster, for a player NOT on a Week-1 roster (signed in-season or
    never). The weekly rosters start at Week 1, so a player on the Week-1 roster is taken as signed all summer (the same
    small hindsight as before); before 2026-11-04 every Week-1 player was flagged from June 1 to kickoff - 3 days.
    offseason: the same June 1 -> kickoff - 3 days window for every player (the summer, when the league's players-vs-picks
    prices differ), so the fit can weigh it as its own rule instead of through the unsigned flag."""
    date_v = np.asarray(date_v, dtype="datetime64[ns]"); fw = np.asarray(fw, dtype=float)
    ko_up = np.asarray(ko_up, dtype="datetime64[ns]"); jun1 = np.asarray(jun1, dtype="datetime64[ns]")
    late = np.where(np.isnan(fw), np.datetime64("2100-01-01"), ko_up + ((np.nan_to_num(fw) - 1) * 7 - 3).astype("timedelta64[D]"))
    signed_at = np.where(np.nan_to_num(fw, nan=99) <= 1, jun1, late)
    unsigned = ((date_v >= jun1) & (date_v < signed_at) & (np.asarray(career_over) == 0)).astype(float)
    offseason = ((date_v >= jun1) & (date_v < ko_up - np.timedelta64(3, "D"))).astype(float)
    return unsigned, offseason


def stats_known(gameday, season):
    """the day the stats of a season's games played on `gameday` count: the Tuesday of that week, the same day as a player's own
    (build_week's `known`). A team game counted from the day after it made everyone who played on a Thursday, Friday or
    Saturday look, until that Tuesday, like a man who had missed a game (Bijan Robinson, 35.3 points on 2026-09-24,
    $4,310 -> $4,020 the next day; 2026-12-26)."""
    ko = pd.Timestamp(KO.get(season, f"{season}-09-08")); d = pd.to_datetime(pd.Series(np.asarray(gameday)))
    wk = np.maximum((d - ko).dt.days // 7, 0)
    return ko + pd.to_timedelta(7 * wk + 5, unit="D")


def add_x(df):
    """df: gsis, date (any index). Returns df with e_x_* columns."""
    d = df[["gsis", "date"]].copy(); d["gsis"] = d.gsis.astype(str); d["date"] = pd.to_datetime(d.date); d["_i"] = np.arange(len(d))
    seasons = np.array(sorted(KO)); ko = np.array([KO[y] for y in seasons], dtype="datetime64[ns]")
    j = np.searchsorted(ko, d.date.values.astype("datetime64[ns]"), side="right") - 1
    cur_s = seasons[np.clip(j, 0, None)]
    in_season = d.date.values < (ko[np.clip(j, 0, None)] + np.timedelta64(20 * 7, "D"))
    d["cur_s"] = cur_s; d["in_season"] = in_season & (j >= 0)
    d["l0_s"] = np.where(d.in_season, cur_s - 1, cur_s)            # last COMPLETE season
    # this season to date: last weekly state known by the date
    m = kp.merge_asof(d.sort_values("date"), C.sort_values("known").rename(columns={"known": "date_k"}), left_on="date", right_on="date_k", by="gsis", direction="backward")
    m = m.set_index("_i").sort_index()
    cur_ok = d.in_season.values & (m.season.values == d.cur_s.values)
    cur = _rates(m); cur.loc[~cur_ok, :] = np.nan
    # last complete season and the one before
    def fin(season_col):
        k = pd.MultiIndex.from_arrays([d.gsis.values, season_col])
        return FIN.reindex(k).reset_index(drop=True)
    f0 = fin(d.l0_s.values); f1 = fin(d.l0_s.values - 1)
    l0 = _rates(f0); l1 = _rates(f1)
    out = pd.DataFrame(index=np.arange(len(d)))
    for c in cur.columns: out[f"e_x_cur_{c}"] = cur[c].values; out[f"e_x_l0_{c}"] = l0[c].values
    for c in ["xfp_pg", "fpoe_pg", "tgt_share", "yprr", "def_share", "off_pct"]: out[f"e_x_l1_{c}"] = l1[c].values
    for c in ["big", "good", "big_rate", "epa_db", "games", "xfp_share", "fpoe_touch", "ppr_cv", "td_share", "top_game_share"]: out[f"e_x_l1_{c}"] = l1[c].values
    # competition: the top same-position teammate's snap share and age (this season, else end of last)
    out["e_x_comp_share"] = np.where(cur_ok, m.comp_share.values, f0.comp_share.values); out["e_x_comp_age"] = np.where(cur_ok, m.comp_age.values, f0.comp_age.values)
    # changed teams since last season
    t_now = np.where(cur_ok, m.team.values, None); t_l0 = f0.team.values
    out["e_x_new_team"] = np.where(pd.notna(t_now) & pd.notna(t_l0), (t_now != t_l0).astype(float), np.nan)
    # traded (or cut and signed) during this season: his team now differs from his team in his first game this season (Oliver
    # 2026-11-24, Josh Downs to Kansas City); known once his first game is, so no hindsight
    first_ = C.sort_values("known").dropna(subset=["team"]).groupby(["gsis", "season"]).team.first()
    t_first = first_.reindex(pd.MultiIndex.from_arrays([d.gsis.values, d.cur_s.values])).values
    out["e_x_moved_cur"] = np.where(cur_ok & pd.notna(t_now) & pd.notna(t_first), (t_now != t_first).astype(float), np.nan)
    # team strength: win % so far, implied points from the betting lines for games up to a week ahead, last season win % and playoff depth
    tq = pd.DataFrame({"team": np.where(pd.notna(t_now), t_now, t_l0), "date": d.date.values, "s": np.where(d.in_season, d.cur_s, d.cur_s + 0)}).reset_index(drop=True)
    wp, imp = np.full(len(d), np.nan), np.full(len(d), np.nan)
    for (tm, ss), ix in tq.groupby(["team", "s"]).groups.items():
        g = GT[(GT.team == tm) & (GT.season == ss)].sort_values("gameday")
        if not len(g): continue
        dd = tq.loc[ix, "date"].values.astype("datetime64[ns]"); gd = g.gameday.values.astype("datetime64[ns]")
        k_done = np.searchsorted(gd, dd, side="left"); k_seen = np.searchsorted(gd, dd + np.timedelta64(7, "D"), side="right")
        cw = np.r_[0, np.nancumsum(g.win.fillna(0).values)]; cn = np.r_[0, np.cumsum(g.win.notna().values)]; ci = np.r_[0, np.nancumsum(g.implied.fillna(0).values)]; cin = np.r_[0, np.cumsum(g.implied.notna().values)]
        wp[ix] = np.where(cn[k_done] > 0, cw[k_done] / np.maximum(cn[k_done], 1), np.nan); imp[ix] = np.where(cin[k_seen] > 0, ci[k_seen] / np.maximum(cin[k_seen], 1), np.nan)
    gp_team = np.full(len(d), np.nan)
    for (tm, ss), ix in tq.groupby(["team", "s"]).groups.items():
        g = GT[(GT.team == tm) & (GT.season == ss) & (GT.game_type == "REG")]
        gp_team[ix] = np.searchsorted(np.sort(stats_known(g.gameday, int(ss)).values.astype("datetime64[ns]")), tq.loc[ix, "date"].values.astype("datetime64[ns]"), side="right")
    out["e_x_team_games_cur"] = np.where(cur_ok, gp_team, np.nan)      # team games played so far (the availability denominator)
    out["e_x_team_win_cur"] = wp; out["e_x_team_implied_cur"] = imp
    ls = GT_SEAS.reindex(pd.MultiIndex.from_arrays([tq.team.values, d.l0_s.values]))
    out["e_x_team_win_l0"] = ls.win_pct.values; out["e_x_team_depth_l0"] = ls.depth.values; out["e_x_team_implied_l0"] = ls.implied.values
    # the player's current team's offense: expected fantasy points per game this season vs last ("ascendant offense")
    team = np.where(cur_ok, m.team.values, f0.team.values if "team" in f0 else None)
    tq = pd.DataFrame({"team": team, "date": d.date.values, "_i": d._i.values}).dropna(subset=["team"]).sort_values("date")
    tcur = kp.merge_asof(tq, TM.sort_values("known")[["team", "known", "season", "t_xfp_cum", "t_games"]], left_on="date", right_on="known", by="team", direction="backward").set_index("_i").reindex(d._i.values)
    ok_t = (tcur.season.values == d.cur_s.values) & d.in_season.values
    out["e_x_team_xfp_cur"] = np.where(ok_t, tcur.t_xfp_cum.values / tcur.t_games.values, np.nan)
    tl0 = TMF.reindex(pd.MultiIndex.from_arrays([team, d.l0_s.values])); out["e_x_team_xfp_l0"] = (tl0.t_xfp_cum / tl0.t_games).values
    out["e_x_team_trend"] = out.e_x_team_xfp_cur - out.e_x_team_xfp_l0
    # durability over this season to date + the last complete season
    cw = np.where(cur_ok, m.weeks.values, 0); co = np.where(cur_ok, m.inj_out.values, 0); ci = np.where(cur_ok, m.ir_onsets.values, 0)
    w0 = np.nan_to_num(f0.weeks.values.astype(float)); o0 = np.nan_to_num(f0.inj_out.values.astype(float))
    out["e_x_inj_rate_2y"] = (np.nan_to_num(co) + o0 + np.nan_to_num(f1.inj_out.values.astype(float))) / np.maximum(np.nan_to_num(cw) + w0 + np.nan_to_num(f1.weeks.values.astype(float)), 1)
    out["e_x_ir_2y"] = np.nan_to_num(ci) + np.nan_to_num(f0.ir_onsets.values.astype(float)) + np.nan_to_num(f1.ir_onsets.values.astype(float))
    bp = lambda s: BP.reindex(pd.MultiIndex.from_arrays([d.gsis.values, s])).fillna(0).values
    out["e_x_bodyparts_3y"] = bp(d.cur_s.values) * cur_ok + bp(d.l0_s.values) + bp(d.l0_s.values - 1)
    out["e_x_cur_exempt"] = np.where(cur_ok, np.nan_to_num(m.exempt.values.astype(float)), 0.0)    # weeks on the exempt list this season
    out["e_x_no_team_frac"] = np.where(cur_ok, np.nan_to_num(m.no_team.values.astype(float)) / np.maximum(np.nan_to_num(m.weeks.values.astype(float)), 1), np.nan)
    # (Oliver 2026-11-24, Eli Stowers) healthy scratches this season: game-day inactive (roster status INA) with no
    # Out / Doubtful report and no snaps
    out["e_x_scratch_cur"] = np.where(cur_ok, np.nan_to_num(m.scratch.values.astype(float)) if "scratch" in m else 0.0, np.nan)
    # track record through the last complete season: consecutive top-2 / top-5 / top-12 finishes, top-12 / top-5 seasons in the last 6
    fn = FN.reindex(pd.MultiIndex.from_arrays([d.gsis.values, d.l0_s.values]))
    for c in ["streak2", "streak5", "streak12", "top12_6y", "top5_6y", "starter_3y"]: out[f"e_x_{c}"] = fn[c].fillna(0).values
    # off the field (a little hindsight is allowed here): out of the league after his last roster season, unsigned from June 1
    # until he first appears on a roster, suspended, or a dated off-field event (retirement, legal, left the team)
    date_v = d.date.values.astype("datetime64[ns]"); g_ = d.gsis.values
    last = LS.reindex(g_).values
    feb1 = pd.to_datetime([f"{int(x) + 1}-02-01" if not np.isnan(x) else "2100-01-01" for x in last]).values
    out["e_x_career_over"] = (date_v >= feb1).astype(float)
    up_s = np.where(d.date.dt.month.values >= 3, d.date.dt.year.values, d.date.dt.year.values - 1)       # the season whose rosters count from June 1
    fw = RF.reindex(pd.MultiIndex.from_arrays([g_, up_s])).values
    ko_up = np.array([KO.get(int(y), pd.Timestamp(f"{int(y)}-09-08")) for y in up_s], dtype="datetime64[ns]")
    jun1 = pd.to_datetime([f"{int(y)}-06-01" for y in up_s]).values
    out["e_x_unsigned"], out["e_x_offseason"] = offseason_flags(date_v, fw, ko_up, jun1, out.e_x_career_over.values)
    ko_c = np.array([KO.get(int(y), pd.Timestamp(f"{int(y)}-09-08")) for y in d.cur_s.values], dtype="datetime64[ns]")
    out["e_x_rostered_recent"] = rostered_recent(date_v, RF.reindex(pd.MultiIndex.from_arrays([g_, d.l0_s.values])).values,
                                                 RF.reindex(pd.MultiIndex.from_arrays([g_, d.cur_s.values])).values, ko_c, d.in_season.values)
    gf = game_form(GL, g_, date_v, d.l0_s.values)
    if "first_team" in RT:
        out["e_x_moved_off"] = offseason_move(date_v, up_s, RT.first_team.reindex(pd.MultiIndex.from_arrays([g_, up_s])).values,
                                              RT.last_team.reindex(pd.MultiIndex.from_arrays([g_, up_s - 1])).values,
                                              np.isnan(out.e_x_new_team.values.astype(float)))
        if TEAM_DATES:        # the move counts from the day he joined; until then he is a free agent or still on his old team
            _, free_, on_ = between(g_, up_s, date_v); early = ~np.isnat(on_) & (date_v < on_)
            free_ = free_ & (out.e_x_career_over.values == 0)      # until he is on a roster again, also after kickoff
            out["e_x_moved_off"] = np.where(early, 0.0, out.e_x_moved_off.values); out["e_x_free_agent"] = free_.astype(float)
            out["e_x_free_days"] = np.where(free_, free_days(g_, up_s, date_v), np.nan)      # days without a team: the unsigned cut builds with them
            out["e_x_unsigned"] = np.where(date_v < ko_up - np.timedelta64(3, "D"), free_ & (date_v >= jun1), out.e_x_unsigned.values).astype(float)
        out["e_x_coach_follow"] = coach_follow(up_s, RT.first_team.reindex(pd.MultiIndex.from_arrays([g_, up_s])).values,
                                               RT.last_team.reindex(pd.MultiIndex.from_arrays([g_, up_s - 1])).values, GT)
        if TEAM_DATES: out["e_x_coach_follow"] = np.where(early, 0.0, out.e_x_coach_follow.values)
    for k_, v_ in gf.items(): out[f"e_x_{k_}"] = v_
    out["e_x_ppg_since_inj"], out["e_x_gp_since_inj"] = since_injury(GL, globals().get("IW"), g_, date_v)
    sus = np.zeros(len(d))
    for r in SUSP.itertuples():
        ko = KO.get(int(r.season)); a = np.datetime64(ko - pd.Timedelta(days=30)); b = np.datetime64(ko + pd.Timedelta(days=7 * int(r.week_end)))
        an = getattr(r, "announced", np.nan)   # known only from its announcement (an in-season ban: Puka Nacua 2026-11-19)
        if pd.notna(an): a = max(a, np.datetime64(pd.Timestamp(an)))
        sus = np.maximum(sus, ((g_ == r.gsis_id) & (date_v >= a) & (date_v < b)).astype(float) * min(1.0, (int(r.week_end) - int(r.week_start) + 1) / 17))
    out["e_x_suspended"] = sus
    off = np.zeros(len(d))
    for r in OFF.itertuples():
        b = np.datetime64(r.end) if pd.notna(r.end) else np.datetime64("2100-01-01")
        off = np.maximum(off, ((g_ == r.gsis_id) & (date_v >= np.datetime64(r.start)) & (date_v < b)).astype(float))
    out["e_x_offfield"] = off
    # full seasons as a starting QB (300+ dropbacks) in the last four complete seasons
    fs = np.zeros(len(d))
    for k in range(4):
        fk = FIN.reindex(pd.MultiIndex.from_arrays([g_, d.l0_s.values - k]))
        fs += (np.nan_to_num(fk.dropbacks.values.astype(float)) >= 300)
    out["e_x_qb_full_4y"] = fs
    # pre-NFL profile
    s = ST.reindex(d.gsis.values)
    for c in ["draft_pick", "ht_in", "wt", "forty", "vertical", "broad_jump", "cone", "shuttle", "speed", "draft_age", "p5",
              "c_last_tgt_share", "c_last_touch_share", "c_last_epa_opp", "c_max_share", "c_breakout_age", "c_seasons", "c_rz_share"]:
        out[f"e_x_{c}"] = s[c].values.astype(float)
    # awards known by the date (counts; NFL ones decayed by seasons since)
    a = AW.merge(d[["gsis", "date", "_i"]], on="gsis")
    a = a[a.known <= a.date]
    yrs = (a.date.dt.year - a.season).clip(lower=0)
    a = a.assign(w=np.where(a.award.isin(["allpro1", "allpro2", "mvp", "opoy", "cpoy"]), 0.5 ** (yrs / 3.0), 1.0))
    piv = a.pivot_table(index="_i", columns="award", values="w", aggfunc="sum")
    for c in ["allpro1", "allpro2", "mvp", "opoy", "oroy", "cpoy", "heisman", "heisman_finalist", "multi_position",
              "biletnikoff", "doak_walker", "mackey", "obrien", "maxwell", "walter_camp"]:
        out[f"e_x_aw_{c}"] = piv[c].reindex(out.index).fillna(0).values if c in piv else 0.0
    out.index = df.index
    return pd.concat([df, out], axis=1)

_ADDX_ROWS = None


def _add_x_part(m):
    return add_x(_ADDX_ROWS[m])


def add_x_parallel(df, workers=None, min_rows=20000):
    """add_x(df) with the rows split by player id over `workers` forked processes (default faab_base.WORKERS; 1 = in
    this process; serial under `min_rows` rows): every e_x_ column is a function of the row (id, date) and the loaded
    store, so the parts, put back in df's row order, are the same frame"""
    global _ADDX_ROWS
    if not workers:
        try:
            from . import faab_base as B
            workers = B.WORKERS
        except Exception:                 # noqa: BLE001 - no scikit-learn: one process
            workers = 1
    g = np.array([x if isinstance(x, str) else "" for x in df.gsis.to_numpy(dtype=object)], dtype=object)   # no id: one part
    ug = sorted(set(g)); n = min(max(1, int(workers)), len(ug))
    if n <= 1 or len(df) < min_rows:
        return add_x(df)
    part = {x: i % n for i, x in enumerate(ug)}
    pid = np.array([part[x] for x in g])
    masks = [pid == i for i in range(n)]
    import multiprocessing as mp
    _ADDX_ROWS = df
    try:
        with mp.get_context("fork").Pool(n) as pool:
            out = pool.map(_add_x_part, masks, chunksize=1)
    finally:
        _ADDX_ROWS = None
    pos = np.concatenate([np.flatnonzero(m) for m in masks])
    return pd.concat(out).iloc[np.argsort(pos, kind="stable")]


def xcols(df): return [c for c in df.columns if c.startswith("e_x_")]


def build_store(last=None, log=print):
    """the whole feature store from the cached downloads (run faab_data.fetch_all first)"""
    last = last or D.current_season()
    XF_DIR.mkdir(parents=True, exist_ok=True)
    build_week(str(D.CACHE), str(D.FRAME_CACHE), str(XF_DIR), range(2016, last + 1))
    A = build_awards(str(D.CACHE), str(XF_DIR))
    prior = len(pd.read_csv(DATA / "awards.csv")) if (DATA / "awards.csv").exists() else 0
    if len(A) >= prior:
        A.sort_values(["season", "award", "gsis"]).to_csv(DATA / "awards.csv", index=False)
    build_finish(str(D.FRAME_CACHE), str(XF_DIR), last - 1)
    T = build_team_log()
    if T is not None: T.to_csv(TEAM_LOG, index=False, date_format="%Y-%m-%d")
    log(f"feature store: {XF_DIR} ({len(A)} award rows)")


TEAM_FIX = {"LAR": "LA", "OAK": "LV", "SD": "LAC", "STL": "LA"}


def vacated_role(rows, cache=None, days_on=0):
    """per row, in the offseason (the day free agency opens to the upcoming season's kickoff): the share of his upcoming team's expected
    fantasy points (ffopportunity, last season) held by players at his position who were on that team at the end of
    last season and are not on it in week 1 (left, cut, retired), minus the share other newcomers at his position
    brought from their old teams. His upcoming team = his week-1 roster team (the same small hindsight as moved_off).
    days_on: how many days past kickoff the window runs. rows: gsis, date, pos. Returns an array; NaN outside the window or without data."""
    import glob
    cache = Path(cache or D.CACHE); N = len(rows); out = np.full(N, np.nan)
    fs = sorted(glob.glob(str(cache / "ep_weekly_*.parquet"))); rs = sorted(glob.glob(str(cache / "roster_weekly_*.parquet")))
    if not fs or not rs: return out
    G = pd.concat([pd.read_parquet(f, columns=["season", "game_id", "player_id", "posteam", "total_fantasy_points_exp", "total_fantasy_points_exp_team"]) for f in fs])
    G["season"] = G.season.astype(int); G["posteam"] = G.posteam.replace(TEAM_FIX)
    ts = G.drop_duplicates(["game_id", "posteam"]).groupby(["posteam", "season"]).total_fantasy_points_exp_team.sum()
    ps = G.groupby(["player_id", "posteam", "season"]).total_fantasy_points_exp.sum().reset_index()
    ps["share"] = ps.total_fantasy_points_exp.values / ts.reindex(pd.MultiIndex.from_arrays([ps.posteam, ps.season])).values
    sh = ps.set_index(["player_id", "posteam", "season"]).share
    W = pd.concat([pd.read_parquet(f, columns=["season", "week", "team", "position", "gsis_id", "game_type", "status", "draft_number", "rookie_year"]) for f in rs])
    W = W[(W.game_type == "REG") & W.gsis_id.notna()].sort_values(["season", "week"], kind="mergesort")
    W["season"] = W.season.astype(int); W["team"] = W.team.replace(TEAM_FIX)
    g = W.groupby(["gsis_id", "season"]); FT = g.team.first(); LT = g.team.last(); PO = g.position.last()
    here = W[~W.status.isin(["RET", "CUT"])]      # a retired or cut player can stay listed (Drew Brees, New Orleans 2021): he left
    wk1 = here[here.week == here.groupby("season").week.transform("min")]
    first = {(t, s): set(v) for (t, s), v in wk1.groupby(["team", "season"]).gsis_id}
    LTd = LT.reset_index(); LTd["pos"] = PO.values
    ends = {k: v for k, v in LTd.groupby(["team", "season", "pos"])}
    FTd = FT.reset_index(); FTd["pos"] = PO.values
    # a drafted rookie arriving takes a share by draft slot (round 1 0.15, round 2 0.08, picks 65-100 0.04)
    dn = pd.to_numeric(g.draft_number.last(), errors="coerce").values; ry = pd.to_numeric(g.rookie_year.last(), errors="coerce").values
    FTd["rk_share"] = np.where(ry == FTd.season.values, np.select([dn <= 32, dn <= 64, dn <= 100], [0.15, 0.08, 0.04], 0.0), 0.0)
    starts = {k: v for k, v in FTd.groupby(["team", "season", "pos"])}
    d = pd.to_datetime(rows.date); up = np.where(d.dt.month.values >= 3, d.dt.year.values, d.dt.year.values - 1)
    gs = rows.gsis.astype(str).values; pv = rows.pos.astype(str).values; dv = d.values.astype("datetime64[ns]")
    # the window (the day free agency opens to kickoff) per upcoming season, as arrays; inside it a row's value is a function of
    # (player, upcoming season, position) only: each computed once (2026-12-10: row by row it took ~8 min a rebuild)
    up = up.astype(int); uy = np.unique(up)
    lo_y = {y: np.datetime64(fa_open(y)).astype("datetime64[ns]") for y in uy}
    ko_y = {y: np.datetime64(KO.get(y, pd.Timestamp(f"{y}-09-08"))).astype("datetime64[ns]") + np.timedelta64(days_on, "D") for y in uy}
    lo_r = np.array([lo_y[y] for y in uy])[np.searchsorted(uy, up)]; ko_r = np.array([ko_y[y] for y in uy])[np.searchsorted(uy, up)]
    if TEAM_DATES and RT is not None:
        ix = np.where((lo_r <= dv) & (dv < ko_r))[0]; day = np.minimum(dv[ix], ko_r[ix] - np.timedelta64(days_on + 1, "D")); out[ix] = _vacated_asof(gs[ix], pv[ix], up[ix], day, sh, PO, FTd)
        return out
    memo = {}
    for i in np.where((lo_r <= dv) & (dv < ko_r))[0]:
        y = int(up[i]); mk = (gs[i], y, pv[i])
        if mk in memo:
            if memo[mk] is not None: out[i] = memo[mk]
            continue
        memo[mk] = None
        tm = FT.get((gs[i], y))
        if tm is None or pd.isna(tm): continue
        stay = first.get((tm, y), set()); e = ends.get((tm, y - 1, pv[i])); s_ = starts.get((tm, y, pv[i]))
        if e is None: continue
        left = e[(e.gsis_id != gs[i]) & ~e.gsis_id.isin(stay)]
        v = np.nansum(sh.reindex(pd.MultiIndex.from_arrays([left.gsis_id, [tm] * len(left), [y - 1] * len(left)])).values)
        if s_ is not None:
            new = s_[(s_.gsis_id != gs[i])]
            new = new[LT.reindex(pd.MultiIndex.from_arrays([new.gsis_id, [y - 1] * len(new)])).values != tm]
            if len(new):
                ot = LT.reindex(pd.MultiIndex.from_arrays([new.gsis_id, [y - 1] * len(new)])).values
                v -= np.nansum(sh.reindex(pd.MultiIndex.from_arrays([new.gsis_id.values, ot, [y - 1] * len(new)])).values) + new.rk_share.sum()
        out[i] = memo[mk] = round(float(v), 5)
    return out


def _room_on(y, day, pos_of):
    """everyone with a team at the end of last season on one offseason day: gsis, old team, team that day (None = free agent), position"""
    if _OT[0] is not RT: _OT[:] = [RT, offseason_teams(RT, *team_dates(), first_week=RF)]
    if y not in _OT[1].index.get_level_values(1): return pd.DataFrame(columns=["gsis", "old", "team", "pos"])
    m = _OT[1].xs(y, level="season"); g = m.index.values; t, _, _ = between(g, np.full(len(g), y), np.full(len(g), day, dtype="datetime64[ns]"))
    return pd.DataFrame(dict(gsis=g, old=m.old.values, team=t, pos=[pos_of.get((k, y - 1)) for k in g]))


def _vacated_asof(gs, pv, up, day, sh, PO, FTd):
    """vacated_role on what was public that day: left = players of his team last season who are on another team or none by then, newcomers = veterans who have joined
    by then and, from the NFL draft on, the drafted rookies"""
    out = np.full(len(gs), np.nan); pos_of = PO.to_dict(); share = sh.to_dict()
    for (y, d), ix in pd.Series(np.arange(len(gs))).groupby([up, day]).groups.items():
        ix = np.asarray(ix); y = int(y); m = _room_on(y, np.datetime64(d), pos_of); m["v"] = [share.get((g, t, y - 1), np.nan) for g, t in zip(m.gsis, m.old)]; m["v"] = m.v.fillna(0.0)
        gone = m[m.team.isna() | (m.team != m.old)]; lost = gone.groupby(["old", "pos"]).v.sum().to_dict(); new = gone[gone.team.notna()]; got = new.groupby(["team", "pos"]).v.sum().to_dict()
        own = dict(zip(new.gsis, new.v)); mine = dict(zip(m.gsis, m.team)); known = set(zip(m.old, m.pos))
        rk = {}
        if pd.Timestamp(d) >= pd.Timestamp(NFL_DRAFT.get(y, f"{y}-04-25")):
            k = FTd[(FTd.season == y) & (FTd.rk_share > 0)]; rk = k.groupby(["team", "pos"]).rk_share.sum().to_dict()
        rook = dict(zip(FTd.gsis_id[FTd.season == y], zip(FTd.team[FTd.season == y], FTd.rk_share[FTd.season == y])))
        for i in ix:
            t = mine[gs[i]] if gs[i] in mine else rook.get(gs[i], (None, 0))[0]
            if t is None or pd.isna(t) or (t, pv[i]) not in known: continue
            v = lost.get((t, pv[i]), 0.0) - got.get((t, pv[i]), 0.0) + own.get(gs[i], 0.0)
            if rk: v -= rk.get((t, pv[i]), 0.0) - (0.0 if gs[i] in mine else rook[gs[i]][1])
            out[i] = round(float(v), 5)
    return out


def qb_ahead(rows, roster, awards=None):
    """per QB row: how many league MVPs (known by the date, seasons since 2010) the most decorated OTHER quarterback on
    his NFL team that day has won. 0 = nobody ahead of him has one; NaN for other positions and with no known team.
    Jordan Love behind Aaron Rodgers: 3 in August 2021, 4 from February 2022. From March through August the veteran counts on
    the team he finished last season with, so a trade not yet made is never read. rows: gsis, date, pos (teams as team_on)."""
    N = len(rows); out = np.full(N, np.nan); q = np.where(rows["pos"].astype(str).values == "QB")[0]
    if not len(q): return out
    A = pd.read_csv(DATA / "awards.csv") if awards is None else awards
    A = A[A.award == "mvp"].assign(known=lambda x: pd.to_datetime(x.known), gsis=lambda x: x.gsis.astype(str))
    dt = pd.to_datetime(pd.Series(rows["date"]).values); g = pd.Series(rows["gsis"]).astype(str).values
    tm = team_on(g[q], dt[q], roster); known = pd.notna(tm); out[q[known]] = 0.0
    days = pd.DatetimeIndex(np.unique(dt[q]))
    seen = pd.DatetimeIndex([pd.Timestamp(d.year, 2, 28) if 3 <= d.month <= 8 else d for d in days])
    for who, a in A.groupby("gsis"):
        n = np.searchsorted(np.sort(a.known.values.astype("datetime64[ns]")), days.values.astype("datetime64[ns]"), side="right")
        t = dict(zip(days, zip(team_on(np.full(len(days), who), seen, roster), n)))
        for i, k, mine in zip(q, known, tm):
            if not k or g[i] == who: continue
            his, won = t[dt[i]]
            if his == mine and won > out[i]: out[i] = float(won)
    return out


def activated_cuff(rows, cache=None, exit_ratio=0.4, lead_ppg=False):
    """per row: how many team games in a row (ending with his team's latest game known by the date: game day + 1) his
    team's lead RB has missed or left early (touches + targets under exit_ratio of his average this season before
    the streak), when this player was the team's second RB going into the streak (lead / second = most / second-most
    expected fantasy points among the team's RBs this season before the streak, the lead with 2+ games). 1 = the
    starter just went down and the backup has not yet had a full game as the lead. 0 for anyone else in season with
    data, NaN before his team's first game or without data. rows: gsis, date, pos. ffopportunity weekly + games.
    lead_ppg=True also returns, per row in a streak, the lead's actual PPR points a game this season before the streak
    (Oliver 2026-11-23: a backup stepping in for a bad starter has a better chance to take the job), plus his yards a
    carry (NaN under 20 carries) and actual / expected PPR points; NaN elsewhere. Returns (streak, (ppg, ypc, fp/xfp))."""
    import glob
    cache = Path(cache or D.CACHE); N = len(rows); out = np.full(N, np.nan)
    fs = sorted(glob.glob(str(cache / "ep_weekly_*.parquet"))); gp = cache / "games.parquet"
    if not fs or not gp.exists(): return (out, tuple(np.full(N, np.nan) for _ in range(3))) if lead_ppg else out
    cols = ["season", "game_id", "player_id", "posteam", "position", "total_fantasy_points_exp", "total_fantasy_points", "rush_attempt", "rec_attempt", "rush_yards_gained"]
    G = pd.concat([pd.read_parquet(f, columns=[c for c in cols if c != "position"] + ["position"]) for f in fs])
    out2, out3, out4 = np.full(N, np.nan), np.full(N, np.nan), np.full(N, np.nan)
    G = G.merge(pd.read_parquet(gp, columns=["game_id", "gameday"]), on="game_id", how="left").dropna(subset=["gameday", "posteam"])
    G["season"] = G.season.astype(int); G["posteam"] = G.posteam.replace(TEAM_FIX)
    G["known"] = pd.to_datetime(G.gameday) + pd.Timedelta(days=1)
    G["opp"] = G.rush_attempt.fillna(0) + G.rec_attempt.fillna(0)
    R_ = G[G.position == "RB"]
    spans = {}                                       # cuff gsis -> list of (from, to, k)
    for (tm, s), g in G.groupby(["posteam", "season"]):
        games = g.drop_duplicates("game_id").sort_values("known", kind="mergesort")[["game_id", "known"]].values
        rb = R_[(R_.posteam == tm) & (R_.season == s)]
        by_g = {gid: v.set_index("player_id") for gid, v in rb.groupby("game_id")}
        cum, cnt, opp_sum, fp_sum, ra, ry = {}, {}, {}, {}, {}, {}
        start = None                                  # (lead, cuff, avg) when a streak is running
        for j, (gid, kn) in enumerate(games):
            v = by_g.get(gid)
            nxt = games[j + 1][1] if j + 1 < len(games) else kn + np.timedelta64(8, "D")
            # the lead and second going into this game
            order = sorted(cum, key=lambda p: -cum[p])
            if start is None and len(order) >= 2 and cnt[order[0]] >= 2:
                lead, cuff = order[0], order[1]; avg = opp_sum[lead] / cnt[lead]
                o = float(v.opp.get(lead, 0.0)) if v is not None and lead in v.index else 0.0
                if avg >= 4 and o < exit_ratio * avg:
                    n_ = ra.get(lead, 0.0)
                    start = (lead, cuff, avg, j, (fp_sum.get(lead, 0.0) / cnt[lead], ry.get(lead, 0.0) / n_ if n_ >= 20 else np.nan,
                                                  fp_sum.get(lead, 0.0) / cum[lead] if cum[lead] > 0 else np.nan))
            elif start is not None:
                lead, cuff, avg, j0, _ = start
                o = float(v.opp.get(lead, 0.0)) if v is not None and lead in v.index else 0.0
                if o >= exit_ratio * avg: start = None
            if start is not None:
                spans.setdefault(start[1], []).append((kn, nxt, j - start[3] + 1, start[4]))
            if v is not None:
                for p, r in v.iterrows():
                    cum[p] = cum.get(p, 0.0) + float(np.nan_to_num(r.total_fantasy_points_exp)); cnt[p] = cnt.get(p, 0) + 1
                    opp_sum[p] = opp_sum.get(p, 0.0) + float(r.opp)
                    fp_sum[p] = fp_sum.get(p, 0.0) + float(np.nan_to_num(r.total_fantasy_points))
                    ra[p] = ra.get(p, 0.0) + float(np.nan_to_num(r.rush_attempt)); ry[p] = ry.get(p, 0.0) + float(np.nan_to_num(r.rush_yards_gained))
    first = G.groupby("season").known.min()
    d = pd.to_datetime(rows.date).values.astype("datetime64[ns]"); di = pd.DatetimeIndex(d); s = np.where(di.month >= 3, di.year, di.year - 1)
    for i, g in enumerate(rows.gsis.astype(str).values):
        f0 = first.get(int(s[i]))
        if f0 is None or d[i] < np.datetime64(f0) or d[i] > np.datetime64(f"{int(s[i]) + 1}-02-15"): continue
        out[i] = 0.0
        for a, b, k, lp in spans.get(g, ()):
            if np.datetime64(a) <= d[i] < np.datetime64(b): out[i] = k; out2[i], out3[i], out4[i] = lp; break
    return (out, (out2, out3, out4)) if lead_ppg else out


DRAFT_TEAM_FIX = {"GNB": "GB", "SFO": "SF", "NWE": "NE", "LVR": "LV", "KAN": "KC", "NOR": "NO", "TAM": "TB", "LAR": "LA", "SDG": "LAC", "OAK": "LV", "STL": "LA", "SD": "LAC"}


def rookie_qb_pick(rows, roster, cache=None):
    """per row: the overall pick of the highest QB his NFL team (on the date: team_on) took in round 1 of this season's
    NFL draft, from that draft's day through the season (the season starts March 1); 0 if none, NaN without a team.
    rows: gsis, date. roster: team_on's roster frame. nflverse draft_picks."""
    cache = Path(cache or D.CACHE); N = len(rows); out = np.full(N, np.nan)
    f = cache / "draft_picks.parquet"
    if not f.exists() or roster is None: return out
    dk = pd.read_parquet(f, columns=["season", "round", "pick", "team", "position"])
    q = dk[(dk.position == "QB") & (dk["round"] == 1)]
    best = {}
    for r in q.itertuples():
        k = (DRAFT_TEAM_FIX.get(r.team, r.team), int(r.season)); best[k] = min(best.get(k, 999), int(r.pick))
    t = team_on(rows.gsis.astype(str).values, rows.date.values, roster)
    d = pd.to_datetime(rows.date); s = np.where(d.dt.month >= 3, d.dt.year, d.dt.year - 1)
    for i in range(N):
        if t[i] is None or pd.isna(t[i]): continue
        y = int(s[i]); nd = pd.Timestamp(NFL_DRAFT.get(y, f"{y}-04-25"))
        out[i] = best.get((TEAM_FIX.get(t[i], t[i]), y), 0) if d.iloc[i] >= nd else 0.0
    return out


def on_team(rows, roster, team="NYG"):
    """per row: 1 if his NFL team on the date (team_on) is `team`, 0 if another, NaN without one. rows: gsis, date"""
    t = team_on(rows.gsis.astype(str).values, rows.date.values, roster)
    return np.array([np.nan if (x is None or pd.isna(x)) else float(TEAM_FIX.get(x, x) == team) for x in t])


def covid_status(r):
    """the roster status with a week on the COVID-19 reserve list (RES, code R59) as COV: he was not hurt (Keenan Allen, week 14, and Austin Ekeler, week 16 of 2021; about 200 skill players in the two seasons).
    In the middle of a stay on injured reserve it is still that stay, and no second one (as faab_formula has it)"""
    if "status_description_abbr" not in r: return r.status
    o = r.sort_values(["gsis_id", "season", "week"], kind="stable"); c = o.status_description_abbr == "R59"
    before = o.status.where(~c).groupby([o.gsis_id, o.season]).ffill()
    return o.status.where(~c | before.isin(["RES", "PUP"]), "COV").reindex(r.index)


def no_covid(r):
    """a roster frame without the COVID-19 reserve list (status RES, code R59; 2020 and 2021): those men were not hurt. Alvin Kamara, Keenan Allen and Cooper Kupp were on it in the last week of
    2020, Joe Mixon in the last week of 2021 before he played in the Super Bowl, and all read as ending the year on injured reserve"""
    return r[r.status_description_abbr != "R59"] if "status_description_abbr" in r else r


def post_ir(rows, cache=None):
    """per row: 1 if his team put him on reserve during the playoffs, from the game he was hurt in until the next season's
    kickoff (not when he was already on reserve at the last regular-season game: ended_ir has him). Zach Charbonnet tore
    an ACL in January 2026 and read as healthy all spring; also George Kittle and Bo Nix 2026. rows: gsis, date.
    0 without data."""
    import glob
    cache = Path(cache or D.CACHE); a = np.zeros(len(rows)); S = {}
    for f in sorted(glob.glob(str(cache / "roster_weekly_*.parquet"))):
        r = pd.read_parquet(f)
        if not {"game_type", "gsis_id", "season", "week", "status", "team"} <= set(r): continue
        r = r.dropna(subset=["gsis_id"]); reg = r[r.game_type == "REG"]; post = r[r.game_type != "REG"]
        if reg.empty or post.empty: continue
        y = int(r.season.iloc[0]); last = reg[reg.week == reg.groupby("team").week.transform("max")]
        had = set(no_covid(last)[no_covid(last).status.isin(["RES", "PUP"])].gsis_id.astype(str))
        ko = pd.Timestamp(str(KO_ALL.get(y, f"{y}-09-08")))
        for g, w in no_covid(post)[no_covid(post).status.isin(["RES", "PUP"])].sort_values("week")[["gsis_id", "week"]].itertuples(index=False):
            # he is on reserve for the first game he misses, so he was hurt a round earlier: the Monday after that one (2026-12-31; it
            # used to be the Monday after the missed game: George Kittle, hurt in the wild card round of 2026, read as healthy a week longer)
            if str(g) not in had: S.setdefault((str(g), y), ko + pd.Timedelta(days=7 * (int(w) - 2) + 4))
    if not S: return a
    d = pd.to_datetime(rows.date); g = rows.gsis.astype(str).values
    for i, (x, t) in enumerate(zip(g, d)):
        when = S.get((x, t.year - 1))
        if when is not None and when <= t < pd.Timestamp(str(KO_ALL.get(t.year, f"{t.year}-09-08"))): a[i] = 1.0
    return a


def ended_ir(rows, cache=None):
    """per row: (ended_ir, pup_open). ended_ir = 1 if his team had him on reserve (IR / PUP / NFI, roster status RES or
    PUP) at its last regular-season game of the season before the row's season (the season starts March 1; known from
    that game on); pup_open = 1 if he is on reserve/PUP (R04) in his team's week-1 roster of the row's season, from two
    weeks before kickoff (cutdown, when PUP placements are made) to a week after it. Oliver 2026-12-10: T.J. Hockenson
    summer 2024, not back from the ACL that ended his 2023, valued like a healthy TE1. rows: gsis, date. Both 0
    without data."""
    import glob
    cache = Path(cache or D.CACHE); N = len(rows); a = np.zeros(N); b = np.zeros(N)
    fs = sorted(glob.glob(str(cache / "roster_weekly_*.parquet")))
    if not fs: return a, b
    R = []
    for f in fs:
        r = pd.read_parquet(f)
        if "game_type" in r: r = r[r.game_type == "REG"]
        c = [x for x in ("gsis_id", "season", "week", "status", "status_description_abbr", "team") if x in r]
        R.append(r[c])
    R = pd.concat(R, ignore_index=True).dropna(subset=["gsis_id"])
    R["gsis_id"] = R.gsis_id.astype(str); R["season"] = R.season.astype(int); R["week"] = R.week.astype(int)
    lw = R.groupby(["team", "season"]).week.transform("max")
    end = no_covid(R[(R.week == lw) & R.status.isin(["RES", "PUP"])])
    E_ = set(zip(end.gsis_id, end.season))
    pup = R[(R.week == 1) & (R.status_description_abbr == "R04")] if "status_description_abbr" in R else R.iloc[:0]
    P_ = set(zip(pup.gsis_id, pup.season))
    d = pd.to_datetime(rows.date); s = np.where(d.dt.month >= 3, d.dt.year, d.dt.year - 1)
    ko = pd.to_datetime([str(KO_ALL.get(int(y), f"{int(y)}-09-08")) for y in s])
    g = rows.gsis.astype(str).values
    a = np.array([(g[i], int(s[i]) - 1) in E_ for i in range(N)], dtype=float)
    win = (d.values >= (ko - pd.Timedelta(days=14)).values) & (d.values < (ko + pd.Timedelta(days=7)).values)
    b = np.array([(g[i], int(s[i])) in P_ for i in range(N)], dtype=float) * win
    return a, b


def camp_ir(rows, cache=None):
    """1 for a player on injured reserve, PUP or the non-football injury list on his team's week-1 roster, from nine days before kickoff (cutdown, when teams make
    those placements) to a week after it; the injury tag itself only starts with week 1's games. J.K. Dobbins tore his ACL on August 28, 2021 and read as healthy
    until September 14. Read from the week-1 roster, as pup_open is. rows: gsis, date. 0 without data."""
    import glob
    N = len(rows); on = set()
    for f in sorted(glob.glob(str(Path(cache or D.CACHE) / "roster_weekly_*.parquet"))):
        r = pd.read_parquet(f); r = no_covid(r[(r.week == 1) & r.status.isin(["RES", "PUP"]) & r.gsis_id.notna()])
        if "status_description_abbr" in r: r = r[(r.season.astype(int) <= 2020) | r.status_description_abbr.isin(["R01", "R04", "R05", "R40", "R48"])]
        on |= set(zip(r.gsis_id.astype(str), r.season.astype(int)))
    d = pd.to_datetime(rows.date); y = d.dt.year.values
    ko = pd.to_datetime([str(KO_ALL.get(int(v), f"{int(v)}-09-08")) for v in y])
    win = (d.values >= (ko - pd.Timedelta(days=9)).values) & (d.values < (ko + pd.Timedelta(days=7)).values); g = rows.gsis.astype(str).values
    return np.array([win[i] and (g[i], int(y[i])) in on for i in range(N)], dtype=float)


def signed_week(rows, cache=None):
    """the week of the row's season (August on) in which the player first appears on an NFL roster, practice squads
    included (1 = there from the start), from three days before that week's Sunday slate (the day `unsigned` ends) to
    the end of January; NaN before then, out of season and for a player on no roster. Leonard Fournette 2023: week 9,
    signed to Buffalo's practice squad. The new team in e_x_new_team is only known from a player's first game there,
    so it says nothing about a man who has not played. rows: gsis, date. All NaN without data."""
    import glob
    out = np.full(len(rows), np.nan); fs = sorted(glob.glob(str(Path(cache or D.CACHE) / "roster_weekly_*.parquet")))
    if not fs: return out
    R = []
    for f in fs:
        r = pd.read_parquet(f)
        if "game_type" in r: r = r[r.game_type == "REG"]
        if "status" in r: r = r[~r.status.isin(["RET", "CUT"])]      # listed, but on no team
        R.append(r[["gsis_id", "season", "week"]])
    R = pd.concat(R, ignore_index=True).dropna()
    first = R.assign(gsis_id=R.gsis_id.astype(str), season=R.season.astype(int)).groupby(["gsis_id", "season"]).week.min().astype(float)
    d = pd.to_datetime(rows.date); mo = d.dt.month.values; s = np.where(mo >= 8, d.dt.year, d.dt.year - 1)
    fw = first.reindex(pd.MultiIndex.from_arrays([rows.gsis.astype(str).values, s])).values
    ko = pd.to_datetime([str(KO_ALL.get(int(y), f"{int(y)}-09-08")) for y in s]).values
    known = d.values >= ko + ((np.nan_to_num(fw) - 1) * 7 - 3).astype("timedelta64[D]")
    return np.where(~np.isnan(fw) & known & ((mo >= 8) | (mo == 1)), fw, np.nan)


def new_team_days(rows, cache=None):
    """days since the player first appeared in the row's season (August on) on the roster of a team other than the one he
    opened it with (signed or traded in season; J.K. Dobbins, Denver to Jacksonville in week 14 of 2026), from three days
    before that week's Sunday slate, as signed_week. Known before his first game there, unlike e_x_moved_cur. NaN
    before the move, for a player who has not moved, out of season and without data. rows: gsis, date."""
    import glob
    out = np.full(len(rows), np.nan); fs = sorted(glob.glob(str(Path(cache or D.CACHE) / "roster_weekly_*.parquet")))
    if not fs: return out
    R = []
    for f in fs:
        r = pd.read_parquet(f)
        if "game_type" in r: r = r[r.game_type == "REG"]
        if "status" in r: r = r[~r.status.isin(["RET", "CUT"])]
        R.append(r[["gsis_id", "season", "week", "team"]])
    R = pd.concat(R, ignore_index=True).dropna().sort_values(["season", "week"])
    R["gsis_id"] = R.gsis_id.astype(str); R["season"] = R.season.astype(int)
    moved = R[R.team != R.groupby(["gsis_id", "season"]).team.transform("first")].groupby(["gsis_id", "season"]).week.min().astype(float)
    d = pd.to_datetime(rows.date); mo = d.dt.month.values; s = np.where(mo >= 8, d.dt.year, d.dt.year - 1)
    wk = moved.reindex(pd.MultiIndex.from_arrays([rows.gsis.astype(str).values, s])).values
    ko = pd.to_datetime([str(KO_ALL.get(int(y), f"{int(y)}-09-08")) for y in s]).values
    days = (d.values - ko) / np.timedelta64(1, "D") - ((wk - 1) * 7 - 3)
    return np.where((days >= 0) & ((mo >= 8) | (mo == 1)), days, np.nan)


def lead_down(rows, cache=None, days=12, last=28, min_games=6):
    """per row, from `days` before kickoff (the last preseason weekend) to `last` days after it: (down, rest). down = the
    share of a team's expected fantasy points a game (ffopportunity, last season, in the games he played) of the best
    OTHER player at his position on his week-1 roster who opens the season on reserve (IR / PUP). rest = the same share for
    the best of the remaining others, hurt or not. J.K. Dobbins (ACL, 2021-08-28) for Gus Edwards; Michael Thomas (ankle
    surgery, PUP) for Marquez Callaway. Only for a player whose last game last season was for the same team. Read from the week-1 roster, as pup_open and vacated_role are, so a lead hurt inside
    the window counts from its first day. The player's own week-1 status is not read. NaN outside the window or with nobody
    down. rows: gsis, date, pos (RB and WR)."""
    import glob
    cache = Path(cache or D.CACHE); N = len(rows); down = np.full(N, np.nan); rest = np.full(N, np.nan)
    fs = sorted(glob.glob(str(cache / "ep_weekly_*.parquet"))); rs = sorted(glob.glob(str(cache / "roster_weekly_*.parquet")))
    if not fs or not rs: return down, rest
    G = pd.concat([pd.read_parquet(f, columns=["season", "game_id", "player_id", "posteam", "total_fantasy_points_exp", "total_fantasy_points_exp_team"]) for f in fs]).dropna(subset=["player_id"]).reset_index(drop=True)
    g = G.groupby([G.player_id.astype(str), G.season.astype(int)]).agg(x=("total_fantasy_points_exp", "sum"), t=("total_fantasy_points_exp_team", "sum"), n=("game_id", "nunique"))
    share = (g.x / g.t)[(g.n >= min_games) & (g.t > 0)].to_dict()
    was = G.assign(player_id=G.player_id.astype(str), season=G.season.astype(int)).sort_values("game_id").groupby(["player_id", "season"]).posteam.last().replace(TEAM_FIX).to_dict()
    W = pd.concat([pd.read_parquet(f, columns=["season", "week", "team", "position", "gsis_id", "game_type", "status"]) for f in rs])
    W = W[(W.game_type == "REG") & (W.week == 1) & W.gsis_id.notna() & W.position.isin(["RB", "WR"]) & W.status.isin(["ACT", "INA", "RES", "PUP"])]
    W = W.assign(season=W.season.astype(int), gsis_id=W.gsis_id.astype(str), team=W.team.replace(TEAM_FIX)).drop_duplicates(["gsis_id", "season"])
    W["sh"] = [share.get((p, y - 1), 0.0) for p, y in zip(W.gsis_id, W.season)]
    room = {k: v for k, v in W.groupby(["season", "team", "position"])}; home = {(p, y): (y, t, q) for p, y, t, q in zip(W.gsis_id, W.season, W.team, W.position)}
    d = pd.to_datetime(pd.Series(rows["date"]).values); y = np.where(d.month >= 3, d.year, d.year - 1).astype(int)
    ko = pd.to_datetime([str(KO_ALL.get(int(v), f"{int(v)}-09-08")) for v in y])
    on = (d >= ko - pd.Timedelta(days=days)) & (d <= ko + pd.Timedelta(days=last)); gs = pd.Series(rows["gsis"]).astype(str).values
    memo = {}
    for i in np.where(on)[0]:
        k = (gs[i], int(y[i]))
        if k not in memo:
            r = room.get(home.get(k)); memo[k] = (np.nan, np.nan)
            if r is not None and was.get((k[0], k[1] - 1)) == home[k][1]:
                o = r[r.gsis_id != gs[i]]; h = o[o.status.isin(["RES", "PUP"]) & (o.sh > 0)]
                if len(h):
                    j = h.sh.idxmax(); memo[k] = (round(float(h.sh[j]), 4), round(float(o.sh.drop(j).max()) if len(o) > 1 else 0.0, 4))
        down[i], rest[i] = memo[k]
    return down, rest


def vacated_open(rows, cache=None):
    """vacated_role for rookies, kept through the early season: from September on, a row reads his value of August 31
    (vacated_role itself is empty after kickoff). NaN for everyone else. rows: gsis, date, pos, exp."""
    d = pd.to_datetime(pd.Series(rows["date"]).values); out = np.full(len(rows), np.nan)
    i = np.where((np.nan_to_num(np.asarray(rows["exp"], float), nan=9) == 0) & (d.month >= 5))[0]
    if not len(i): return out
    r = pd.DataFrame(dict(gsis=pd.Series(rows["gsis"]).values[i], pos=pd.Series(rows["pos"]).values[i], date=np.minimum(d[i], pd.to_datetime(d[i].year.astype(str) + "-08-31"))))
    out[i] = vacated_role(r, cache)
    return out


def rookie_room(rows, cache=None, min_games=6):
    """per rookie row (exp 0; RB, WR, QB), May through December: (room, age, no1). room = the best returning player at
    his position on his week-1 team: his share of a team's expected fantasy points a game last season (ffopportunity,
    min_games+ games), for a QB his expected points a game (any games); 0 = nobody returns. age = the room's age on September
    1, weighted by those shares. no1 = the average share of the team's top wide receiver or tight end over the last two
    seasons: does this offense feed one man? His upcoming team and room are the week-1 roster's (the same small hindsight as
    vacated_role). De'Von Achane 2023: a room led by 27 and 31 year olds at 15%; Rashee Rice 2023: nobody over 12% on a team
    whose top target had 20%. rows: gsis, date, pos, exp."""
    import glob
    cache = Path(cache or D.CACHE); N = len(rows); out = np.full((3, N), np.nan)
    fs = sorted(glob.glob(str(cache / "ep_weekly_*.parquet"))); rs = sorted(glob.glob(str(cache / "roster_weekly_*.parquet")))
    if not fs or not rs: return tuple(out)
    G = pd.concat([pd.read_parquet(f, columns=["season", "game_id", "player_id", "posteam", "position", "total_fantasy_points_exp", "total_fantasy_points_exp_team"]) for f in fs]).dropna(subset=["player_id"])
    G = G.assign(player_id=G.player_id.astype(str), season=G.season.astype(int), posteam=G.posteam.replace(TEAM_FIX))
    agg = dict(x=("total_fantasy_points_exp", "sum"), t=("total_fantasy_points_exp_team", "sum"), n=("game_id", "nunique"))
    g = G.groupby(["player_id", "season"]).agg(**agg); share = (g.x / g.t)[(g.n >= min_games) & (g.t > 0)].to_dict(); ppg = (g.x / g.n).to_dict()
    tt = G[G.position.isin(["WR", "TE"])].groupby(["posteam", "season", "player_id"]).agg(**agg); tt = tt[tt.n >= min_games]
    top = (tt.x / tt.t).groupby(level=[0, 1]).max().to_dict()
    W = pd.concat([pd.read_parquet(f, columns=["season", "week", "team", "position", "gsis_id", "game_type", "status", "birth_date"]) for f in rs])
    W0 = W[(W.game_type == "REG") & W.gsis_id.notna()].assign(season=lambda x: x.season.astype(int), gsis_id=lambda x: x.gsis_id.astype(str)).sort_values(["season", "week"])
    W = W[(W.game_type == "REG") & (W.week == 1) & W.gsis_id.notna() & W.position.isin(["RB", "WR", "QB"]) & ~W.status.isin(["CUT", "RET", "TRC"])]
    W = W.assign(season=W.season.astype(int), gsis_id=W.gsis_id.astype(str), team=W.team.replace(TEAM_FIX)).drop_duplicates(["gsis_id", "season"])
    W["v"] = [(ppg if q == "QB" else share).get((p, y - 1), 0.0) for p, y, q in zip(W.gsis_id, W.season, W.position)]
    W["age"] = (pd.to_datetime(W.season.astype(str) + "-09-01") - pd.to_datetime(W.birth_date)).dt.days / 365.25
    room = {k: v for k, v in W.groupby(["season", "team", "position"])}; home = {(p, y): (y, t, q) for p, y, t, q in zip(W.gsis_id, W.season, W.team, W.position)}
    d = pd.to_datetime(pd.Series(rows["date"]).values); y = np.where(d.month >= 3, d.year, d.year - 1).astype(int); gs = pd.Series(rows["gsis"]).astype(str).values
    on = (np.nan_to_num(np.asarray(rows["exp"], float), nan=9) == 0) & np.isin(pd.Series(rows["pos"]).astype(str).values, ["RB", "WR", "QB"]) & (d.month >= 5)
    memo = {}
    pos_of = W0.groupby(["gsis_id", "season"]).position.last().to_dict() if TEAM_DATES and RT is not None else {}
    w1 = np.array([np.datetime64(KO.get(int(v), pd.Timestamp(f"{int(v)}-09-08"))) for v in y]).astype("datetime64[ns]") - np.timedelta64(3, "D"); dv = d.values.astype("datetime64[ns]"); asof = {}
    born = pd.to_datetime(W0.birth_date).groupby(W0.gsis_id).last()
    for i in np.where(on)[0]:
        k = (gs[i], int(y[i]))
        if pos_of and dv[i] < w1[i]:        # before the week-1 rosters: the veterans who were on his team that day
            if (k[1], dv[i]) not in asof:
                r = _room_on(k[1], dv[i], pos_of); r = r[r.team.notna() & r.pos.isin(["RB", "WR", "QB"])]
                r["v"] = [(ppg if q == "QB" else share).get((p, k[1] - 1), 0.0) for p, q in zip(r.gsis, r.pos)]
                r["age"] = ((np.datetime64(f"{k[1]}-09-01") - born.reindex(r.gsis).values.astype("datetime64[D]")) / np.timedelta64(1, "D")) / 365.25
                asof[(k[1], dv[i])] = {a: b.rename(columns={"gsis": "gsis_id"}) for a, b in r.groupby(["team", "pos"])}
            h = home.get(k); r = None if h is None else asof[(k[1], dv[i])].get((h[1], h[2]))
            k = (*k, dv[i]); home[k] = h
            if r is None and h is not None: r = pd.DataFrame(columns=["gsis_id", "v", "age"])
        else: r = room.get(home.get(k))
        if k not in memo:
            memo[k] = (np.nan,) * 3
            if r is not None:
                o = r[(r.gsis_id != gs[i]) & (r.v > 0)]; t = home[k][1]; last2 = [top[(t, q)] for q in (k[1] - 1, k[1] - 2) if (t, q) in top]
                memo[k] = (round(float(o.v.max()), 4) if len(o) else 0.0, round(float((o.v * o.age).sum() / o.v[o.age.notna()].sum()), 2) if len(o) and o.age.notna().any() else np.nan,
                           round(float(np.mean(last2)), 4) if last2 else np.nan)
        out[:, i] = memo[k]
    return tuple(out)


OPTION_TE = .75            # other_options: a tight end counts for this much of a wide receiver as another option


def other_options(rows, cache=None, min_games=6):
    """per wide receiver row: the best other option in his team's passing game when the season opens. It is the largest share of
    a team's expected fantasy points last season (ffopportunity, min_games+ games) among the other wide receivers on the
    week-1 roster, or OPTION_TE of that for a tight end. A rookie has no last season, so he never counts. 0 = nobody. Terry
    McLaurin 2022: .077; Garrett Wilson 2026: .103; a normal room: .15-.20. The room is the week-1 roster's all season from
    March 1 (the same small hindsight as vacated_role). rows: gsis, date, pos."""
    import glob
    cache = Path(cache or D.CACHE); out = np.full(len(rows), np.nan)
    fs = sorted(glob.glob(str(cache / "ep_weekly_*.parquet"))); rs = sorted(glob.glob(str(cache / "roster_weekly_*.parquet")))
    if not fs or not rs: return out
    G = pd.concat([pd.read_parquet(f, columns=["season", "game_id", "player_id", "total_fantasy_points_exp", "total_fantasy_points_exp_team"]) for f in fs]).dropna(subset=["player_id"])
    G = G.assign(player_id=G.player_id.astype(str), season=G.season.astype(int))
    g = G.groupby(["player_id", "season"]).agg(x=("total_fantasy_points_exp", "sum"), t=("total_fantasy_points_exp_team", "sum"), n=("game_id", "nunique"))
    share = (g.x / g.t)[(g.n >= min_games) & (g.t > 0)].to_dict()
    W = pd.concat([pd.read_parquet(f, columns=["season", "week", "team", "position", "gsis_id", "game_type", "status"]) for f in rs])
    W0 = W[(W.game_type == "REG") & W.gsis_id.notna()].assign(season=lambda x: x.season.astype(int), gsis_id=lambda x: x.gsis_id.astype(str)).sort_values(["season", "week"])
    W = W[(W.game_type == "REG") & (W.week == 1) & W.gsis_id.notna() & W.position.isin(["WR", "TE"]) & ~W.status.isin(["CUT", "RET", "TRC"])]
    W = W.assign(season=W.season.astype(int), gsis_id=W.gsis_id.astype(str), team=W.team.replace(TEAM_FIX)).drop_duplicates(["gsis_id", "season"])
    W["v"] = [share.get((p, y - 1), 0.0) * (OPTION_TE if q == "TE" else 1.0) for p, y, q in zip(W.gsis_id, W.season, W.position)]
    nxt = {}
    for (y, t), k in W.groupby(["season", "team"]):
        v = np.sort(k.v.values)[::-1]; first, second = v[0], (v[1] if len(v) > 1 else 0.0)
        lead = k.gsis_id.values[int(k.v.values.argmax())]
        for q in k.gsis_id: nxt[(q, y)] = round(float(second if q == lead else first), 4)
    d = pd.to_datetime(pd.Series(rows["date"]).values); y = np.where(d.month >= 3, d.year, d.year - 1).astype(int)
    gs = pd.Series(rows["gsis"]).astype(str).values; wr = pd.Series(rows["pos"]).astype(str).values == "WR"
    out[wr] = [nxt.get((q, int(a)), np.nan) for q, a in zip(gs[wr], y[wr])]
    if TEAM_DATES and RT is not None:         # before the week-1 rosters: the receivers who were on his team that day
        pos_of = W0.groupby(["gsis_id", "season"]).position.last().to_dict(); dv = d.values.astype("datetime64[ns]")
        w1 = np.array([np.datetime64(KO.get(int(v), pd.Timestamp(f"{int(v)}-09-08"))) for v in y]).astype("datetime64[ns]") - np.timedelta64(3, "D"); ix = np.flatnonzero(wr & (dv < w1) & (d.month.values >= 3))
        first = {(p, q): t for p, q, t in zip(W.gsis_id, W.season, W.team)}
        for (a, b), k in pd.Series(ix).groupby([y[ix], dv[ix]]):
            r = _room_on(int(a), np.datetime64(b), pos_of); mine = dict(zip(r.gsis, r.team)); r = r[r.team.notna() & r.pos.isin(["WR", "TE"])]
            r["v"] = [share.get((p, int(a) - 1), 0.0) * (OPTION_TE if q == "TE" else 1.0) for p, q in zip(r.gsis, r.pos)]
            top = {t: list(zip(v.gsis, v.v)) for t, v in r.sort_values("v", ascending=False).groupby("team")}
            for i in k:
                t = mine[gs[i]] if gs[i] in mine else first.get((gs[i], int(a))); o = [] if t is None or pd.isna(t) else top.get(t, [])
                out[i] = np.nan if t is None or pd.isna(t) else round(float(next((v for g, v in o if g != gs[i]), 0.0)), 4)
    return out


def third_qb(rows, cache=None, charts=None, games=None, picks=None):
    """per row: how much of his team's passing in the last game he played this season was done by a third-string or lower quarterback (0-1), once that game is known (the day after it).

    Third string or lower = neither of the first two passers on his team's chart when the season kicked off, so before any injury (a man who is no passer, like Kendall Hinton on November 29, 2020, is not on it).
    It counts less once that is the team's real situation (in full for its first two games led by such passers that season, whichever they were, half for the third, none from the fourth), when he has been a starter in the
    league (none of it from eight such games in three years, all of it up to four), or when his team drafted him to start (none for a pick up to 64, all from 100; Kenny Pickett 2022). rows: gsis, date. charts: (season, team, gsis) of the first two; games: ep_weekly rows with `known`; picks: gsis -> draft pick."""
    import glob
    cache = Path(cache or D.CACHE); out = np.zeros(len(rows))
    if games is None:
        fs = sorted(glob.glob(str(cache / "ep_weekly_*.parquet"))); gp = cache / "games.parquet"
        if not fs or not gp.exists(): return out
        games = pd.concat([pd.read_parquet(f, columns=["season", "game_id", "player_id", "posteam", "pass_attempt"]) for f in fs]).merge(pd.read_parquet(gp, columns=["game_id", "gameday"]), on="game_id", how="left")
        games["known"] = pd.to_datetime(games.gameday) + pd.Timedelta(days=1)
    if charts is None: charts = first_passers(sorted(pd.to_numeric(games.season).astype(int).unique()))
    if picks is None:
        f = cache / "draft_picks.parquet"; q = pd.read_parquet(f, columns=["season", "pick", "gsis_id"]).dropna() if f.exists() else pd.DataFrame(columns=["season", "pick", "gsis_id"])
        q = q[q.season >= 2017]; picks = dict(zip(q.gsis_id.astype(str), q.pick.astype(float)))
    if not len(charts): return out
    G = games.dropna(subset=["player_id", "known", "posteam"]).copy(); G["season"] = G.season.astype(int); G["team"] = G.posteam.replace(TEAM_FIX); G["pass_attempt"] = G.pass_attempt.fillna(0.0)
    top2 = set(zip(charts.season.astype(int), charts.team, charts.gsis.astype(str))); have = {(s, t) for s, t, _ in top2}
    P = G[G.pass_attempt > 0].sort_values(["known", "game_id", "team", "pass_attempt"], kind="mergesort"); lead = P.drop_duplicates(["game_id", "team"], keep="last").copy()
    led = {}
    for q, k in zip(lead.player_id, lead.known.values): led.setdefault(q, []).append(k)
    who = lead.set_index(["game_id", "team"]).player_id.to_dict()
    lead["low"] = [((y, t) in have) and (y, t, str(q)) not in top2 for y, t, q in zip(lead.season, lead.team, lead.player_id)]
    nth = lead.assign(n=lead.groupby(["season", "team"]).low.cumsum()).set_index(["game_id", "team"]).n.to_dict(); own = lead.assign(n=lead.groupby(["season", "team", "player_id"]).cumcount() + 1).set_index(["game_id", "team"]).n.to_dict()
    share = {}
    for (gid, t, y, k), v in P.groupby(["game_id", "team", "season", "known"]):
        if (y, t) not in have: continue
        tot = v.pass_attempt.sum(); x = 0.0
        for q, a in zip(v.player_id, v.pass_attempt):
            if (y, t, str(q)) in top2: continue
            n = max(nth[(gid, t)], 1); mine = own[(gid, t)] if who[(gid, t)] == q else 1; old = sum(1 for d in led.get(q, ()) if np.datetime64(k) - np.timedelta64(1100, "D") <= d < np.datetime64(k)) - (mine - 1)
            x += a / tot * np.clip((4 - n) / 2, 0, 1) * np.clip((8 - old) / 4, 0, 1) * np.clip((picks.get(str(q), 260.0) - 64) / 36, 0, 1)
        if x > 0: share[(gid, t)] = x
    G = G[G.player_id.astype(str).isin(set(rows.gsis.astype(str)))].sort_values(["player_id", "known"], kind="mergesort")
    G["x"] = [share.get(k, 0.0) for k in zip(G.game_id, G.team)]
    by = {str(k): (v.known.values.astype("datetime64[ns]"), v.season.values, v.x.values) for k, v in G.groupby("player_id")}
    d = pd.to_datetime(rows.date).values.astype("datetime64[ns]"); di = pd.DatetimeIndex(d); s = np.where(di.month >= 3, di.year, di.year - 1)
    for g, ix in pd.Series(np.arange(len(rows))).groupby(rows.gsis.astype(str).values).groups.items():
        t = by.get(g)
        if t is None or not t[2].any(): continue
        ix = np.asarray(ix); k = np.searchsorted(t[0], d[ix], side="right") - 1; ok = (k >= 0) & (t[1][np.maximum(k, 0)] == s[ix]); out[ix[ok]] = t[2][k[ok]]
    return np.round(out, 5)


def first_passers(seasons):
    """(season, team, gsis) of the first two quarterbacks on each team's chart when the season kicked off"""
    L = []
    for y in seasons:
        d = kp._read(f"dc_{y}.csv")
        if d is None: continue
        if "depth_team" in d.columns:
            d = d[(d.formation == "Offense") & (d.position == "QB") & (d.game_type == "REG")]; d = d[d.week == d.groupby("club_code").week.transform("min")]
            d = pd.DataFrame(dict(team=d.club_code, gsis=d.gsis_id, rank=pd.to_numeric(d.depth_team, errors="coerce")))
        else:
            d = d[d.pos_abb == "QB"].assign(day=lambda x: pd.to_datetime(x.dt.str[:10])); d = d[d.day <= pd.Timestamp(KO.get(int(y), pd.Timestamp(f"{int(y)}-09-08")))]
            d = d[d.day == d.groupby("team").day.transform("max")]; d = pd.DataFrame(dict(team=d.team, gsis=d.gsis_id, rank=pd.to_numeric(d.pos_rank, errors="coerce")))
        L.append(d[d["rank"] <= 2].dropna().drop_duplicates(["team", "gsis"]).assign(season=int(y)))
    if not L: return pd.DataFrame(columns=["season", "team", "gsis"])
    C = pd.concat(L); C["team"] = C.team.replace(TEAM_FIX); return C[["season", "team", "gsis"]]


def concussions(rows, gl, cache=None, extra=None):
    """per row: (separate concussions known by the date, each counting in full for two years and gone after three; games he
    has played since the last one). A concussion is a run of weekly injury reports that name one, a new one after more than
    three weeks without; it counts from the Wednesday of its first report. A man who goes straight to injured reserve is on
    no report: data/faab_value/concussions.csv has those, with sources. rows: gsis, date. 0 and NaN without one."""
    import glob
    cache = Path(cache or D.CACHE); N = len(rows); n, since = np.zeros(N), np.full(N, np.nan); ev = {}
    for f in sorted(glob.glob(str(cache / "injuries_20*.parquet"))):
        i = pd.read_parquet(f)
        if not {"gsis_id", "season", "week"} <= set(i): continue
        cols = [c for c in ("report_primary_injury", "report_secondary_injury", "practice_primary_injury", "practice_secondary_injury") if c in i]
        i = i[np.logical_or.reduce([i[c].fillna("").astype(str).str.contains("oncuss").values for c in cols])].dropna(subset=["gsis_id", "week"]) if cols else i.iloc[:0]
        for g, y, w in i[["gsis_id", "season", "week"]].drop_duplicates().itertuples(index=False):
            if int(y) in kp.KO: ev.setdefault(str(g), []).append(kp._wkdate(int(y), int(w)) - pd.Timedelta(days=6))      # Wednesday
    if extra is not None:
        for g, t in extra[["gsis_id", "date"]].itertuples(index=False): ev.setdefault(str(g), []).append(pd.Timestamp(t))
    if not ev: return n, since
    first = {}
    for g, t in ev.items():
        last = None
        for x in sorted(t):
            if last is None or (x - last).days > 21: first.setdefault(g, []).append(x)
            last = x
    who, d = rows.gsis.astype(str).values, pd.to_datetime(rows.date).values.astype("datetime64[D]").astype(np.int64)
    for g, t in first.items():
        ix = np.flatnonzero(who == g)
        if not len(ix): continue
        t = np.array(t, dtype="datetime64[D]").astype(np.int64); ago = d[ix][:, None] - t[None, :]
        n[ix] = (np.clip((1095 - ago) / 365.0, 0, 1) * (ago >= 0)).sum(1)
        q = np.sort(gl[(gl.gsis == g) & (gl.off_pct.fillna(0) > 0)].known.values.astype("datetime64[D]").astype(np.int64)) if gl is not None else np.array([], dtype=np.int64)
        k = np.searchsorted(t, d[ix], side="right")
        for j in range(1, len(t) + 1): m = ix[k == j]; since[m] = np.searchsorted(q, d[m], side="right") - np.searchsorted(q, t[j - 1] + 2, side="right")      # the game he was hurt in is read up to two days later
    return n, since


def suspended_last(rows, susp):
    """per row: the share of last season's 17-18 weeks he was suspended (data/suspensions.csv; the season starts
    March 1), 0 if none. A suspension is not an injury: the availability dock reads those games as missed.
    rows: gsis, date. susp: player_name, gsis_id, season, week_start, week_end."""
    d = pd.to_datetime(rows.date); s = np.where(d.dt.month >= 3, d.dt.year, d.dt.year - 1)
    w = {}
    for r in susp.dropna(subset=["gsis_id"]).itertuples():
        k = (str(r.gsis_id), int(r.season)); w[k] = w.get(k, 0) + int(r.week_end) - int(r.week_start) + 1
    g = rows.gsis.astype(str).values
    return np.array([min(w.get((g[i], int(s[i]) - 1), 0) / 17.0, 1.0) for i in range(len(rows))])


def depth_chart(rows, seasons=None, stale=21, prev=(21, 56)):
    """per row: his depth-chart rank at his position on the latest chart out by the date (weekly nflverse charts to
    2024, counted from 4 days before each game; daily ESPN snapshots from August 2025), NaN when no chart is out within
    `stale` days of the date or he is on none; and his best rank on the charts `prev` days before (a benched or promoted
    player). rows: gsis, date. Returns (rank, prev_rank)."""
    N = len(rows); rk = np.full(N, np.nan); pv = np.full(N, np.nan)
    seasons = seasons or range(2020, pd.Timestamp.today().year + 1)
    Dl = []
    for y in seasons:
        d = kp._read(f"dc_{y}.csv")
        if d is None: continue
        if "depth_team" in d.columns:
            d = d[(d.formation == "Offense") & d.position.isin(kp.POS) & (d.game_type == "REG")].copy()
            d["avail"] = (kp._wkdate(y, d.week) - pd.Timedelta(days=4)).values
            d["rank"] = pd.to_numeric(d.depth_team, errors="coerce")
        else:
            d = d[d.pos_abb.isin(kp.POS)].copy()
            d["avail"] = pd.to_datetime(d.dt.str[:10])
            d["rank"] = d.pos_rank
        Dl.append(d[["gsis_id", "avail", "rank"]])
    if not Dl: return rk, pv
    Dd = pd.concat(Dl).dropna(subset=["gsis_id"]).groupby(["gsis_id", "avail"])["rank"].min().reset_index()
    by = {g: (v.avail.values.astype("datetime64[D]"), v["rank"].values) for g, v in Dd.sort_values("avail").groupby("gsis_id")}
    dts = pd.to_datetime(pd.Series(rows["date"]).values).values.astype("datetime64[D]")
    gs = pd.Series(rows["gsis"]).values
    for i in range(N):
        a = by.get(gs[i])
        if a is None: continue
        av, r = a; t = dts[i]
        j = np.searchsorted(av, t, side="right") - 1
        if j >= 0 and (t - av[j]).astype(int) <= stale: rk[i] = r[j]
        m = (av <= t - np.timedelta64(prev[0], "D")) & (av >= t - np.timedelta64(prev[1], "D"))
        if m.any(): pv[i] = r[m].min()
    return rk, pv


def team_now_l0(rows, roster, cache=None):
    """per row: last complete season's win % and mean implied points of the NFL team he is on at the date (team_on),
    not the team he played for: a player who moved in the offseason is judged by his new team. NaN when his team is
    unknown. rows: gsis, date. roster: gsis, season, week, team. Schedules + lines from games.parquet."""
    cache = Path(cache or D.CACHE); gp = cache / "games.parquet"
    N = len(rows); w = np.full(N, np.nan); im = np.full(N, np.nan)
    if not gp.exists() or roster is None: return w, im
    G = pd.read_parquet(gp)                 # every game, playoffs too (as GT_SEAS)
    T = pd.concat([pd.DataFrame({"team": G.home_team, "season": G.season, "win": (G.home_score > G.away_score).astype(float).where(G.home_score.notna()),
                                 "implied": G.total_line / 2 + G.spread_line / 2}),
                   pd.DataFrame({"team": G.away_team, "season": G.season, "win": (G.away_score > G.home_score).astype(float).where(G.home_score.notna()),
                                 "implied": G.total_line / 2 - G.spread_line / 2})])
    T["team"] = T.team.replace(TEAM_FIX)
    TS = T.groupby(["team", "season"]).agg(win=("win", "mean"), implied=("implied", "mean"))
    t = team_on(rows["gsis"].values, rows["date"].values, roster)
    dd = pd.to_datetime(pd.Series(rows["date"]).values)
    # a season is "last season" from late January, with every other last-season number (KO + 140 days), not from March 1: until then a price read the record of the season before (Darnell Mooney, February 2022: Chicago's 2020)
    over = pd.to_datetime([str(KO_ALL.get(int(y) - 1, f"{int(y) - 1}-09-08")) for y in dd.year]) + pd.Timedelta(days=140); s = np.where((dd.month >= 3) | (dd >= over), dd.year, dd.year - 1)
    k = TS.reindex(pd.MultiIndex.from_arrays([pd.Series(t).replace(TEAM_FIX).values, s - 1]))
    return k.win.values, k.implied.values


def new_coach(rows, roster, cache=None):
    """per row: 1 when the NFL team he is on at the date (team_on) has a different head coach for this season (its
    first game of the season on the schedule) than at the end of last season, 0 when the same, NaN when unknown. The
    season is the one whose rosters count from March 1 (a January-February hire is public before then)."""
    cache = Path(cache or D.CACHE); gp = cache / "games.parquet"; N = len(rows)
    if not gp.exists() or roster is None: return np.full(N, np.nan)
    G = pd.read_parquet(gp, columns=["season", "gameday", "home_team", "away_team", "home_coach", "away_coach"])
    T = pd.concat([G[["season", "gameday", "home_team", "home_coach"]].set_axis(["season", "gameday", "team", "coach"], axis=1),
                   G[["season", "gameday", "away_team", "away_coach"]].set_axis(["season", "gameday", "team", "coach"], axis=1)])
    T["team"] = T.team.replace(TEAM_FIX); T = T.dropna(subset=["coach"]).sort_values("gameday")
    first = T.groupby(["team", "season"]).coach.first(); last = T.groupby(["team", "season"]).coach.last()
    t = pd.Series(team_on(rows["gsis"].values, rows["date"].values, roster)).replace(TEAM_FIX).values
    dd = pd.to_datetime(pd.Series(rows["date"]).values); s = np.where(dd.month >= 3, dd.year, dd.year - 1)
    a = first.reindex(pd.MultiIndex.from_arrays([t, s])).values; b = last.reindex(pd.MultiIndex.from_arrays([t, s - 1])).values
    return np.where(pd.notna(a) & pd.notna(b), (a != b).astype(float), np.nan)


def finish_ranks(rows, seasons=None, back=4):
    """per row, from nflverse season stats (regular season PPR): his best position finish (1 = most PPR at his
    position league-wide) over the last `back` complete seasons, and his rank among his team's players at his
    position last season (by PPR). Last complete season = the one before the season whose rosters count from March 1.
    NaN without a season. rows: gsis, date. Returns (best_rank, team_rank_l0)."""
    N = len(rows); best = np.full(N, np.nan); trk = np.full(N, np.nan)
    seasons = seasons or range(2016, pd.Timestamp.today().year + 1)
    S = []
    for y in seasons:
        d = kp._read(f"sp_{y}.csv")
        if d is None: continue
        if "season_type" in d: d = d[d.season_type == "REG"]
        S.append(d[["player_id", "position", "season", "recent_team", "fantasy_points_ppr"]])
    if not S: return best, trk
    S = pd.concat(S).dropna(subset=["player_id", "fantasy_points_ppr"])
    S["rk"] = S.groupby(["season", "position"]).fantasy_points_ppr.rank(ascending=False, method="min")
    S["trk"] = S.groupby(["season", "recent_team", "position"]).fantasy_points_ppr.rank(ascending=False, method="min")
    by = {g: v for g, v in S.groupby("player_id")}
    dd = pd.to_datetime(pd.Series(rows["date"]).values); l0 = np.where(dd.month >= 3, dd.year, dd.year - 1) - 1
    gs = pd.Series(rows["gsis"]).astype(str).values
    memo = {}            # a function of (player, last season) only: each once (2026-12-10: row by row took minutes)
    for i in range(N):
        mk = (gs[i], int(l0[i])); r = memo.get(mk)
        if r is None:
            r = memo[mk] = (np.nan, np.nan); v = by.get(gs[i])
            if v is not None:
                w = v[(v.season <= l0[i]) & (v.season > l0[i] - back)]
                x = v[v.season == l0[i]]
                r = memo[mk] = (w.rk.min() if len(w) else np.nan, x.trk.min() if len(x) else np.nan)
        best[i], trk[i] = r
    return best, trk


def depth_mates(rows, seasons=None, stale=21):
    """per row: his NFL team on the latest depth chart out by the date (the chart's team code as a number,
    int.from_bytes(code), so every input stays numeric; NaN when no chart within `stale` days), and won2: 1 when he is second at his position on that chart and passed a teammate for it this season
    (a teammate ranked second on an earlier chart since March 1 who is now ranked below him on the same team's latest
    chart: he beat out the competition for the backup job), 0 otherwise, NaN with no chart. Charts as depth_chart
    (weekly nflverse to 2024, daily ESPN from August 2025). rows: gsis, date. Returns (team, won2)."""
    N = len(rows); tm = np.full(N, np.nan); w2 = np.full(N, np.nan)
    seasons = seasons or range(2020, pd.Timestamp.today().year + 1)
    Dl = []
    for y in seasons:
        d = kp._read(f"dc_{y}.csv")
        if d is None: continue
        if "depth_team" in d.columns:
            d = d[(d.formation == "Offense") & d.position.isin(kp.POS) & (d.game_type == "REG")].copy()
            d["avail"] = (kp._wkdate(y, d.week) - pd.Timedelta(days=4)).values
            d["rank"] = pd.to_numeric(d.depth_team, errors="coerce"); d["team"] = d.club_code; d["pos"] = d.position
        else:
            d = d[d.pos_abb.isin(kp.POS)].copy()
            d["avail"] = pd.to_datetime(d.dt.str[:10]); d["rank"] = d.pos_rank; d["team"] = d.team; d["pos"] = d.pos_abb
        d["season"] = np.where(pd.to_datetime(d.avail).dt.month >= 3, pd.to_datetime(d.avail).dt.year, pd.to_datetime(d.avail).dt.year - 1)
        Dl.append(d[["gsis_id", "avail", "rank", "team", "pos", "season"]])
    if not Dl: return tm, w2
    D_ = pd.concat(Dl).dropna(subset=["gsis_id", "rank"])
    D_ = D_.groupby(["team", "pos", "season", "avail", "gsis_id"])["rank"].min().reset_index()
    D_["avail"] = pd.to_datetime(D_.avail).values.astype("datetime64[D]")
    # each player's charts: (avail, team, pos, season, rank)
    byp = {g: v.sort_values("avail") for g, v in D_.groupby("gsis_id")}
    # each team-position-season's chart days and ranks: {(team, pos, season): {avail: {gsis: rank}}}
    byt = {k: v for k, v in D_.groupby(["team", "pos", "season"])}
    dts = pd.to_datetime(pd.Series(rows["date"]).values).values.astype("datetime64[D]")
    gs = pd.Series(rows["gsis"]).values
    memo = {}
    tarr = {}
    arr = {}             # each player's charts as plain arrays, built once (2026-12-10: a frame row read per grid row took minutes)
    for i in range(N):
        a = arr.get(gs[i])
        if a is None:
            v = byp.get(gs[i])
            a = arr[gs[i]] = False if v is None else (v.avail.values.astype("datetime64[D]"), v.team.values, v.pos.values, v.season.values, v["rank"].values)
        if a is False: continue
        av = a[0]; j = np.searchsorted(av, dts[i], side="right") - 1
        if j < 0 or (dts[i] - av[j]).astype(int) > stale: continue
        r_team, r_pos, r_season, r_rank = a[1][j], a[2][j], a[3][j], a[4][j]
        tm[i] = float(int.from_bytes(str(r_team).encode(), "big")); key = (r_team, r_pos, r_season, av[j], gs[i])
        if r_rank != 2: w2[i] = 0.0; continue
        if key in memo: w2[i] = memo[key]; continue
        tk = (r_team, r_pos, r_season)
        if tk not in tarr:   # the team-position-season's charts as arrays (avail, gsis, rank), in the frame's order
            T = byt[tk]; tarr[tk] = (T.avail.values.astype("datetime64[D]"), T.gsis_id.values, T["rank"].values)
        TA, TG, TR = tarr[tk]; up_ = TA <= av[j]; TA, TG, TR = TA[up_], TG[up_], TR[up_]
        nw = TA == av[j]; now = dict(zip(TG[nw], TR[nw]))       # (one row per player and chart day)
        mi = TG == gs[i]
        # the start of his current run at #2
        st = av[j]
        for a_, k_ in zip(TA[mi][::-1], TR[mi][::-1]):
            if k_ == 2: st = a_
            else: break
        prev2 = set(TG[(TA < st) & (TR == 2) & (TG != gs[i])])
        memo[key] = w2[i] = float(any(g in now and now[g] > 2 for g in prev2))
    return tm, w2

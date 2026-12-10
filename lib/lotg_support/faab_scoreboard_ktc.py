"""The two fixed KTC references the readiness scoreboard reads (faab_scoreboard), never a FAAB value:

  trade  key = "<export Date>|<team>|<team>" (sorted): a / b = the best single asset's KTC value received by the first /
         second team (#14, star bias: which side holds KTC's best asset)
  vote   key = "<board date>|<player a>|<player b>": a / b = each player's KTC value that day (#36, pairs where FAAB
         and KTC disagree)

Kept in data/faab_value/scoreboard_ktc.csv; refresh() adds the keys it lacks from the KTC cache (data/ktc_cache, which
the rebuild restores), so a week adds only that week's trades and votes. With no cache it changes nothing.
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import pandas as pd

from . import faab_scoreboard as S

COLS = ["kind", "key", "a", "b"]


def _pick(K, KI, label, drafted, d: date):
    v = K.asset_value_at(str(label), None, d, KI)
    if v is None and drafted and drafted[0] and drafted[1] and d >= drafted[1]:
        v = K.asset_value_at(None, str(drafted[0]), d, KI)
    if v is None:
        m = re.match(r"^(\d{4})(\s.*)$", str(label))
        if m:
            got = []
            for n in (1, 2, 3):
                try:
                    dd = d.replace(year=d.year + n)
                except ValueError:
                    dd = d.replace(year=d.year + n, day=28)
                if dd > date.today():
                    break
                x = K.asset_value_at(f"{int(m.group(1)) + n}{m.group(2)}", None, dd, KI)
                if x is not None:
                    got.append(x)
            if got:
                v = sum(got) / len(got)
    return v


def refresh(log=print) -> int:
    from . import ktc as K
    root = S.ROOT
    if not (root / "data" / "ktc_cache").exists():
        log("no KTC cache: refs unchanged"); return 0
    ctx = S.Context(root)
    old = pd.read_csv(S.KTC_REFS, dtype=str) if S.KTC_REFS.exists() else pd.DataFrame(columns=COLS)
    have = set(zip(old.kind, old.key))
    want_t = [r for r in ctx.trades if r["first"] and ("trade", r["key"]) not in have]
    v = ctx.votes
    want_v = sorted({(d, a, b) for d, a, b in zip(v.board_date, v.player_a, v.player_b) if ("vote", f"{d}|{a}|{b}") not in have})
    if not want_t and not want_v:
        log("KTC refs up to date"); return 0
    sids = {s for r in want_t for s in r["A"].players + r["B"].players} | {x for _, a, b in want_v for x in (a, b)}
    sids |= {dk[0] for r in want_t for _, dk in r["A"].picks + r["B"].picks if dk and dk[0]}
    players = json.load(open(root / "exports" / "snapshot" / "sleeper_players_nfl.json"))
    meta = {s: {"full_name": (players.get(s) or {}).get("full_name") or "", "pos": (players.get(s) or {}).get("position") or ""} for s in sids}
    labels = sorted({lab for r in want_t for lab, _ in r["A"].picks + r["B"].picks})
    y0, y1 = 2020, date.today().year + 4
    labels = sorted(set(labels) | {f"{y} {r}.??" for y in range(y0, y1) for r in range(1, 5)})
    KI = K.build_index(root, sids, labels, value_col="sf_trade_value", sid_to_meta=meta)
    rows = []
    for r in want_t:
        best = []
        for side in (r["A"], r["B"]):
            vals = [K.asset_value_at(None, str(s), r["date"], KI) for s in side.players]
            vals += [_pick(K, KI, lab, dk, r["date"]) for lab, dk in side.picks]
            vals = [x for x in vals if x is not None]
            best.append(max(vals) if vals else (0.0 if side.n == 0 or side.faab > 0 else None))
        first = r["key"].split("|")[1]
        a, b = (best[0], best[1]) if r["team"] == first else (best[1], best[0])
        rows.append(("trade", r["key"], a, b))
    for d, a, b in want_v:
        dd = S._day(d)
        rows.append(("vote", f"{d}|{a}|{b}", K.asset_value_at(None, str(a), dd, KI), K.asset_value_at(None, str(b), dd, KI)))
    new = pd.DataFrame(rows, columns=COLS)
    out = pd.concat([old, new], ignore_index=True).drop_duplicates(["kind", "key"], keep="last").sort_values(["kind", "key"])
    out.to_csv(S.KTC_REFS, index=False)
    log(f"KTC refs: +{len(new)} ({len(want_t)} trades, {len(want_v)} vote pairs)")
    return len(new)

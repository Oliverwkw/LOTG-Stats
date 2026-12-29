"""Phase 14 CLI — build the weekly digest from the latest build.

Reads the built `exports/` CSVs and the prior ranks snapshot, computes this
week's rankings, diffs them for all-time leaderboard crossings, projects the
in-progress season's on-pace ranks (from week 5), and writes:

  * `data/digest/ranks_snapshot.json`  — this week's rankings (committed so next
    week diffs against it) — only with `--write-snapshot`, which CI passes; a
    run without it reads the snapshot and leaves it alone.
  * `exports/raw/weekly_digest.html`   — the rendered digest body.

Runs YEAR-ROUND: the identical diff pipeline in-season and off. Offseason weeks
still move the all-time leaderboards (KTC / age drift) and add picks / trades /
transactions, so the snapshot rotates and diffs every week; the in-season-only
pieces (on-pace, records, single-week highlights) self-gate to empty when there
is no in-progress week. A digest with no movement is suppressed at SEND time
(`send_digest.py --skip-empty`), so a quiet week sends no email — the same rule
in-season and off. `--phrasing-csv PATH` writes the "how every stat is phrased"
catalog and exits.

The email opens with a short lede — up to five sentences, fewer on a quiet week —
saying what actually happened, because the list under it runs to dozens of
one-line facts. It is computed, not written: every move is scored on place,
prominence and surprise, and the winner leads. See `lotg_support/email_summary`
(and `plan/notes/ai-email-lede.md` for the shelved model-written version).

Delivery is separate — see `scripts/send_digest.py`. This CLI only renders.

Usage:
  PYTHONPATH=src:lib python scripts/build_digest.py [--exports DIR]
       [--snapshot PATH] [--write-snapshot] [--out PATH] [--force] [--phrasing-csv PATH]
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from lotg_support import digest as D
from lotg_support import email_summary as DS
from lotg_support.filtered_stats import add_filtered_stats

_ROOT = Path(__file__).resolve().parent.parent


def _inputs_fingerprint() -> "str | None":
    """The committed build inputs' fingerprint (see digest.edit_fingerprint), or
    None when git can't answer — which only means next week can't prove whether
    an edit landed, and attributes as if one might have."""
    import subprocess
    try:
        out = subprocess.run(["git", "ls-tree", "-r", "-z", "HEAD"], cwd=_ROOT,
                             capture_output=True, check=True, timeout=60).stdout
    except Exception:                      # noqa: BLE001 — never fail the digest
        return None
    return D.edit_fingerprint(out.decode("utf-8", "replace").split("\0"))


def _read(exports: Path, name: str) -> pd.DataFrame:
    p = exports / f"{name}.csv"
    return pd.read_csv(p, low_memory=False) if p.exists() else pd.DataFrame()


# How many missed weeks a single digest will make up before it gives up and just
# says so. Four is already an unusual email; beyond that the gap is an incident,
# not a hiccup, and silently pasting two months of records into one send helps
# nobody. Whatever is dropped is NAMED, never dropped quietly.
_MAX_GAP_WEEKS = 4


def _weeks_to_cover(prior, meta, team_week):
    """Which completed weeks this digest should report single-week records for.

    Normally exactly one — the latest — which is what the section has always
    done. More only when the PRIOR SNAPSHOT proves weeks went unreported: its
    `weeks_completed` is the count the last successful digest saw, so a jump of
    more than one means that many runs never happened.

    Anchored on latest_completed_week(), NOT on meta["weeks_completed"]: the
    former is the max week number, the latter is the COUNT of distinct weeks.
    They agree only while the weeks run 1..N unbroken, and driving the section
    off the count would quietly move the normal single-week digest onto the
    wrong week the first time a week is missing from team_week.
    """
    season = meta.get("season")
    if season is None:
        return [], None
    latest = D.latest_completed_week(team_week, season)
    if not latest:
        return [], None
    if prior is None:
        return [latest], None
    pmeta = prior.get("meta", {}) or {}
    if pmeta.get("season") != season:
        # A new season's week 1 is not "five weeks late" on last season's week 17.
        return [latest], None
    gap = int(meta.get("weeks_completed") or 0) - int(pmeta.get("weeks_completed") or 0)
    if gap <= 0:
        # The prior snapshot already counted this week, so the digest that wrote
        # it reported these single-week records. A rebuild with no new week — the
        # catch-up cron after the primary rotated, a mid-week build, a legacy
        # snapshot re-baselining — must not print them again: it renders the empty
        # digest --skip-empty drops. (Run 507's CI guard caught the reprint: a
        # no-movement rebuild of week 1 carried all 79 records.)
        return [], None
    if gap == 1:
        return [latest], None

    yrs = pd.to_numeric(team_week["Year"], errors="coerce")
    wks = pd.to_numeric(team_week.loc[yrs == season, "Week"], errors="coerce").dropna()
    have = sorted({int(w) for w in wks.tolist() if int(w) <= latest})
    wanted = have[-gap:] if gap <= len(have) else have
    dropped = wanted[:-_MAX_GAP_WEEKS] if len(wanted) > _MAX_GAP_WEEKS else []
    covered = wanted[-_MAX_GAP_WEEKS:]
    note = (f"::warning::[digest] the prior snapshot is {gap} weeks behind — "
            f"{gap - 1} weekly run(s) never happened. Single-week records do not "
            f"survive a missed week (every other section diffs state and does), so "
            f"this digest covers week(s) {', '.join(str(w) for w in covered)}.")
    if dropped:
        note += (f" NOT covered, beyond the {_MAX_GAP_WEEKS}-week limit: "
                 f"{', '.join(str(w) for w in dropped)}.")
    return covered, note


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build the LOTG weekly digest.")
    ap.add_argument("--exports", default=str(_ROOT / "exports"))
    ap.add_argument("--snapshot", default=str(_ROOT / "data" / "digest" / "ranks_snapshot.json"))
    ap.add_argument("--out", default=None,
                    help="digest HTML (default: <exports>/raw/weekly_digest.html)")
    ap.add_argument("--force", action="store_true",
                    help="(retained for compatibility; the digest now builds "
                         "year-round, so this is a no-op)")
    ap.add_argument("--phrasing-csv", default=None,
                    help="write the stat-phrasing catalog CSV and exit")
    ap.add_argument("--replica", default=None,
                    help="write the 'most recent digest' replica (latest completed "
                         "season's post-championship wrap) to this path and exit")
    ap.add_argument("--write-snapshot", action="store_true",
                    help="rotate the snapshot: write this week's rankings to --snapshot "
                         "(CI does). Without it the file is only read, so a by-hand run "
                         "or a comparison never moves the baseline.")
    args = ap.parse_args(argv)

    exports = Path(args.exports)
    frames = {n: _read(exports, n) for n in (
        "player_all_time", "team_all_time", "player_year", "team_year",
        "league_year", "league_all_time", "team_week", "player_week", "league_week",
        "non_rookie_picks", "rookie_picks", "trades", "add_drops",
        "player_additions",
    )}
    required = ("player_all_time", "team_all_time", "team_year")
    if any(frames[n].empty for n in required):
        print(f"[digest] no build found under {exports} — nothing to do.")
        return 0
    # Stats that are an exported column with a row filter ("PF in a loss") have
    # no column of their own; added here, they rank like every other column.
    added = add_filtered_stats(frames)
    print(f"[digest] {len(added)} filtered stat(s) added: {', '.join(added)}")
    # "% of points from WRs" is stored 0-1: print it as 10.4%, not a rounded 0.1.
    pct = D.note_percent_columns(frames)
    print(f"[digest] {len(pct)} percent column(s) stored as 0-1 fractions")

    # Phrasing catalog: standalone, no snapshot / gate needed.
    if args.phrasing_csv:
        rows = D.phrasing_catalog(
            frames["player_all_time"], frames["team_all_time"],
            frames["player_year"], frames["team_year"], frames["league_year"],
            frames["league_all_time"],
            frames["player_week"], frames["team_week"], frames["league_week"],
            frames["non_rookie_picks"], frames["rookie_picks"],
            frames["trades"], frames["add_drops"],
            frames["player_additions"],
        )
        D.write_phrasing_csv(Path(args.phrasing_csv), rows)
        print(f"[digest] phrasing catalog ({len(rows)} stats) -> {args.phrasing_csv}")
        return 0

    # Replica: the most-recent-digest stand-in (offseason = post-championship).
    if args.replica:
        html = D.build_replica_html(frames)
        if not html:
            print("[digest] no completed week on record — no replica written.")
            return 0
        Path(args.replica).parent.mkdir(parents=True, exist_ok=True)
        Path(args.replica).write_text(html)
        print(f"[digest] replica digest -> {args.replica}")
        return 0

    snap_path = Path(args.snapshot)
    out_path = Path(args.out) if args.out else exports / "raw" / "weekly_digest.html"

    fingerprint = _inputs_fingerprint()
    print(f"[digest] build-inputs fingerprint: {fingerprint}")
    # A row still being written — this season's, a trade/pickup/pick under five
    # NFL weeks old, the rookie class before week 8 — stands only on the high end
    # of a counting stat (BoardGate). The all-time player boards hold the class.
    gate = D.BoardGate(frames)
    current = D.build_snapshot(
        frames["player_all_time"], frames["team_all_time"],
        frames["team_year"], frames["team_week"],
        league_all_time=frames["league_all_time"],
        captured_at=datetime.now(timezone.utc),
        inputs_fingerprint=fingerprint,
        held_players=gate.held_rookies(),
    )
    meta = current["meta"]
    print(f"[digest] season={meta['season']} weeks_completed={meta['weeks_completed']}")

    # The digest runs YEAR-ROUND — the exact same diff pipeline in-season and off.
    # Offseason weeks legitimately still move the all-time leaderboards (KTC / age
    # drift) and add picks / trades / transactions, so the snapshot rotates and
    # diffs every week regardless of season. The in-season-only pieces (on-pace,
    # single-season records, single-week highlights) self-gate to empty when there
    # is no in-progress week, so the offseason digest is just the subset that has
    # movement. An empty digest (no movement) is suppressed at send time
    # (`send_digest.py --skip-empty`), so a quiet week sends no email.

    # ON PACE. Each column by its own rule (lotg_support.pace): byes, the
    # transaction calendar, what cannot be projected. Every PACE_RESEND_EVERY
    # weeks (9, 13, 17) the whole list goes out again, not just what moved; the
    # season's last week sends its final standings instead (user, 2026-10-13).
    prior = D.load_snapshot(snap_path)
    season = meta.get("season")
    played = int(meta.get("weeks_completed") or 0)
    horizon = D.season_horizon(frames["team_week"], season) if season is not None else None
    pmeta = (prior or {}).get("meta", {}) or {}
    reported = int(pmeta.get("weeks_completed") or 0) if pmeta.get("season") == season else 0
    span = range(reported + 1, played + 1)
    pace_final = bool(horizon) and played >= horizon and reported < horizon
    pace_resend = pace_final or any(D.pace_resend_week(w, horizon) for w in span)
    in_pace = bool(horizon) and D.MIN_YEARLY_WEEK <= played < horizon
    projections = D.project_on_pace(
        frames["player_year"], frames["team_year"],
        frames["league_year"], frames["team_week"],
        frames=frames, schedule=D.load_schedule(_ROOT), final=pace_final,
    )
    # A finished season keeps no on-pace standing to diff against.
    current["pace"] = D.pace_rank_map(projections) if in_pace else {}
    meta[D.PACE_RULES_KEY] = D.PACE_RULES_VERSION
    print(f"[digest] on pace: {len(projections)} standing(s)"
          f"{' — full list resent' if pace_resend and not pace_final else ''}"
          f"{' — final standings' if pace_final else ''}")
    records = D.yearly_records(
        frames["player_year"], frames["team_year"],
        frames["league_year"], frames["team_week"],
    )
    current["yearly_records"] = D.record_value_map(records)
    # SINGLE-WEEK HIGHLIGHTS ARE THE ONE PART OF THIS DIGEST THAT A MISSED RUN
    # LOSES FOR GOOD, so they are the one part that has to look backwards.
    #
    # Everything else here is a STATE diff against the prior snapshot —
    # diff_snapshots compares an entity's previous VALUE to its current one,
    # diff_records/diff_pace/diff_events likewise — so a week with no run just
    # means the next snapshot is two weeks old and the next digest reports the
    # two-week move whole. Nothing is dropped.
    #
    # A single-week performance is not a state. It belongs to its week, the
    # section only ever asked for latest_completed_week(), and once that week's
    # digest is skipped it is never mentioned again. GitHub drops scheduled runs
    # outright (2026-07-07), so this is reachable, and it is silent when it
    # happens. Cover every week the prior snapshot never reported instead.
    covered, gap_note = _weeks_to_cover(prior, meta, frames["team_week"])
    if gap_note:
        print(gap_note)
    highlights = []
    for wk in covered:
        highlights += D.weekly_highlights(
            frames["player_week"], frames["team_week"],
            frames["league_week"], frames["team_year"],
            season=meta["season"], week=wk,
        )
    if len(covered) > 1:
        # Say the week out loud on every row; otherwise two weeks of records sit
        # in one list with no way to tell them apart.
        for h in highlights:
            h.show_week = True
    # The boards cover EVERY numeric column of EVERY row-level sheet, over every
    # row ever — a season, a week, a pick, a trade, a transaction. A recompute
    # that re-values history reshuffles an all-time top/bottom 5, and that
    # reshuffle is the thing to report, whichever sheet it lands on.
    # With each board's overflowing tie too: snapshot-only, so next week can name
    # who a row coming onto the board passed (see digest._overflow_places).
    events = D.all_board_highlights(frames, gate=gate, overflow=True)
    D.store_event_board(current, D.event_board(events))
    # The full row set of the transaction/pick sheets, so next week's diff can
    # tell a brand-new row (a trade/add just made) from an old one that only just
    # climbed onto a board. Stored here; consumed as `prior_row_keys` next run.
    current["row_keys"] = D.all_row_keys(frames)
    # A player Sleeper re-spelled (a Jr./III added) is the same row as last week.
    prior = D.migrate_renamed_players(prior, current, frames)
    prior = D.migrate_combined_winner(prior, frames)

    # What arrived since the prior snapshot, and whether an edit landed: the
    # evidence that sends a move only an edit explains to its own section at the
    # bottom of the email (and that the lede's "re-valued history" counts). Also
    # who played: a row with no new games is idle on a relative column.
    new_data = D.new_data_since(prior, meta, frames, fingerprint)
    if prior is None:
        print("[digest] no prior snapshot — baselining this week (no diff yet).")
        crossings, proj_changes, milestones, record_changes, event_changes = [], [], [], [], []
        dropped_pace = []
    else:
        crossings = D.diff_snapshots(
            prior, current,
            active=({"players": new_data.players, "teams": new_data.teams}
                    if new_data is not None and new_data.new_weeks else None))
        milestones = D.milestone_crossings(
            prior.get("league_milestones", {}), current["league_milestones"])
        prior_pace = prior.get("pace")
        if pace_resend:
            proj_changes = list(projections)
        elif prior_pace is None:
            # First week the season carries on-pace data — baseline it silently
            # so we don't dump every standing; report only changes from here on.
            print("[digest] baselining on-pace standings this week (no diff yet).")
            proj_changes = []
        else:
            known = D.snapshot_columns(prior)
            proj_changes = D.diff_pace(prior_pace, projections, known)
            n_new = sum(1 for p in projections if p.column not in known)
            if n_new:
                print(f"[digest] baselining {n_new} on-pace standing(s) on column(s) new "
                      f"since the last snapshot (no diff yet).")
        # What fell off last week's list — only while there is a list to be on.
        dropped_pace = D.pace_dropouts(prior_pace, projections,
                                       {"league": D._league_window(frames["league_year"])}) \
            if in_pace else []
        if not pace_resend:
            n_pace = D.mark_pace_rule_change(prior, list(proj_changes) + list(dropped_pace))
            if n_pace:
                print(f"[digest] {n_pace} on-pace line(s) moved by an on-pace rule change "
                      f"(digest.PACE_RULES_VERSION) -> edits section")
        prior_records = prior.get("yearly_records")
        if prior_records is None:
            print("[digest] baselining yearly records this week (no diff yet).")
            record_changes = []
        else:
            record_changes = D.diff_records(prior_records, records)
        # A snapshot from before the all-seasons board (it carried `event_keys`,
        # current-season only) has no `event_board`, so the first run after the
        # change re-baselines silently rather than emailing the whole board.
        prior_events = D.snapshot_event_board(prior)
        if prior_events is None:
            print("[digest] baselining event boards this week (no diff yet).")
            event_changes = []
        else:
            event_changes = D.diff_events(prior_events, events,
                                          prior_row_keys=prior.get("row_keys"),
                                          current_value=D.board_value_lookup(frames, gate=gate))
            # A line only a change to the gate rules moved is an edit, not news.
            n_rule = D.mark_rule_releases(prior, frames, event_changes, crossings)
            if n_rule:
                print(f"[digest] {n_rule} board move(s) let go by a gate-rule change "
                      f"(digest.gate_rules) -> edits section")

    # This week's rows are told once, in the single-week section: a week-board
    # move rides on its record as who it tied or passed, and a running total's
    # move becomes a line of its own. Stats against an opponent name him.
    # A player season / week with no games since the last digest is not told
    # moving on a relative column: only the pool around it moved.
    _n_ev = len(event_changes)
    event_changes = D.drop_idle_relative(event_changes, new_data)
    if len(event_changes) < _n_ev:
        print(f"[digest] {_n_ev - len(event_changes)} relative-column move(s) of players "
              f"with no new games dropped")
    board_moves = event_changes
    highlights, event_changes = D.fold_week_boards(
        highlights, event_changes, frames, [(meta["season"], w) for w in covered])
    D.name_opponents(event_changes, frames)
    D.name_dropped_players(event_changes, frames)

    # The lede: up to five sentences above the list saying what actually
    # happened, because 65 one-line facts is a wall nobody reads. Computed, not
    # written — every move is scored on place, prominence and surprise, and the
    # winner leads. Cannot fail the build; build_intro never raises. See
    # lotg_support/email_summary.
    sections = D.digest_sections(crossings, proj_changes, milestones,
                                 record_changes, highlights, event_changes, dropped_pace)
    if new_data is not None:
        _top, _edits = D.split_sections(sections, new_data)
        print(f"[digest] new data: {len(new_data.new_weeks)} new week(s), "
              f"{len(new_data.players)} player(s) / {len(new_data.teams)} team(s) in them, "
              f"{len(new_data.tx_players)} player(s) / {len(new_data.tx_teams)} team(s) "
              f"in new transactions; "
              f"edit landed: {new_data.edit_landed} -> "
              f"{sum(len(i) for _t, _g, i in _top)} item(s) with the news, "
              f"{sum(len(i) for _t, _g, i in _edits)} under edits")
    # Week 5 (on-pace + this season's trades/pickups/picks join the boards) and
    # week 8 (the rookie class's first O-Scores) release a pile at once; the lede
    # opens by saying so, with how many of the lines below it accounts for.
    lead = D.release_lead(frames, meta, new_data, proj_changes, board_moves, sections,
                          crossings=crossings, prior=prior)
    if pace_resend and proj_changes:
        lead = " ".join(x for x in (D.pace_resend_sentence(season, played, pace_final), lead) if x)
    if lead:
        print(f"[digest] release lede: {lead}")
    intro = DS.build_intro(sections, D.digest_title(meta),
                           weeks_completed=meta.get("weeks_completed"),
                           new_data=new_data, lead=lead)
    if intro:
        print(f"[digest] lede: {intro}")

    html = D.render_digest_html(crossings, proj_changes, meta, milestones,
                                record_changes, highlights, intro=intro,
                                events=event_changes, new_data=new_data,
                                dropouts=dropped_pace)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html)
    print(f"[digest] {len(highlights)} single-week highlight(s), {len(crossings)} crossing(s), "
          f"{len(record_changes)} record(s), {len(event_changes)} board move(s), "
          f"{len(milestones)} milestone(s), {len(proj_changes)} on-pace change(s) -> {out_path}")

    if args.write_snapshot:
        D.save_snapshot(snap_path, current)
        print(f"[digest] snapshot saved -> {snap_path}")
    else:
        print(f"[digest] snapshot NOT written (read-only; pass --write-snapshot to rotate it)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

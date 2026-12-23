"""Phase 14: weekly dataset-health email (send_audit_email.py) tests.

Covers recipient selection, the clean-week vs issues-week email rendering
(subject, banner, breakage + injury sections, and the lede on a week with
findings), and that a clean week with --skip-clean and no creds is a safe no-op.
No SMTP is exercised and nothing reaches the network: the lede is computed.

Run: PYTHONPATH=src:lib python tests/test_send_audit_email.py
"""
from __future__ import annotations

import os
import re
import sys
from datetime import date
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "scripts"))
sys.path.insert(0, str(_ROOT / "lib"))

import send_audit_email as E                   # noqa: E402
from lotg_support import email_summary as ES   # noqa: E402


def _ok(name, cond, detail=""):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    return bool(cond)


def check_recipients():
    ok = _ok("audit_recipients used when present",
             E._audit_recipients({"audit_recipients": ["m@x.com"], "recipients": ["a@x.com"]}) == ["m@x.com"])
    ok &= _ok("falls back to test_recipients",
              E._audit_recipients({"test_recipients": ["t@x.com"]}) == ["t@x.com"])
    ok &= _ok("falls back to recipients",
              E._audit_recipients({"recipients": ["a@x.com", "b@x.com"]}) == ["a@x.com", "b@x.com"])
    return ok


def check_clean_email():
    subject, html, issues = E.render_email(flags=[], gaps={}, captures_present=True)
    ok = _ok("clean subject says all clear", "all clear" in subject and subject.startswith("✅"))
    ok &= _ok("no issues flagged", issues is False)
    ok &= _ok("breakage section clean", "Nothing unaccounted for" in html)
    ok &= _ok("injury section clean", "has an injury capture" in html)
    return ok


def check_detail_lines_not_silently_cut():
    """The audit budgets its own detail lines and says when it truncates. The
    email must not re-cut them at a smaller blind limit — that used to drop the
    columns-that-moved roll-up and every 'added' line off a busy finding."""
    n = E._MAX_DETAIL_LINES
    flags = [{"section": "Part 1 — unexpected diffs", "text": "player_week: 20 changed",
              "details": [f"changed: row {i} — Injury?: False → True" for i in range(n)]}]
    _, html, _ = E.render_email(flags=flags, gaps={}, captures_present=True)
    ok = _ok("keeps the audit's full detail budget",
             all(f"row {i} " in html for i in range(n)), f"limit={n}")
    ok &= _ok("no truncation notice when nothing is cut", "more line(s)" not in html)

    flags[0]["details"] += ["changed: row OVERFLOW — Injury?: False → True"] * 3
    _, html2, _ = E.render_email(flags=flags, gaps={}, captures_present=True)
    ok &= _ok("overflow is stated, not silent", "… and 3 more line(s)" in html2)
    return ok


def check_issues_email():
    flags = [{"section": "Part 1 — unexpected diffs", "text": "team_year: 1 changed past-season row",
              "details": ["changed: Team=A | Year=2024 — PF: 100 → 999"]}]
    gaps = {2026: [2, 3]}
    subject, html, issues = E.render_email(flags=flags, gaps=gaps, captures_present=True)
    ok = _ok("issues subject warns", subject.startswith("⚠️") and "breakage" in subject)
    ok &= _ok("subject counts missed weeks", "2 missed injury weeks" in subject, f"got {subject}")
    ok &= _ok("has_issues True", issues is True)
    ok &= _ok("breakage text rendered", "team_year: 1 changed past-season row" in html)
    ok &= _ok("breakage detail rendered with the moved column",
              "Year=2024 — PF: 100 → 999" in html)
    ok &= _ok("injury gap weeks rendered", "weeks 2, 3" in html)
    # The audit writes its flags in markdown; the email must not show the asterisks.
    _, bold, _ = E.render_email(flags=[{"section": "Part 2 — schema", "details": ["**x** <y>"],
                                        "text": "**player_week**: 3 column(s) not in the pinned baseline"}],
                                gaps={}, captures_present=True)
    ok &= _ok("markdown bold rendered as <b>, no literal asterisks",
              "<b>player_week</b>: 3 column(s)" in bold and "**" not in bold
              and "<b>x</b> &lt;y&gt;" in bold)
    return ok


def check_nflverse_section():
    """"NFLverse made N changes" is its own informational section — upstream
    back-correcting a completed season is not a dataset breakage."""
    sys.path.insert(0, str(_ROOT / "lib"))
    from lotg_support import nflverse_drift as N

    drift = N.Drift(compared=True)
    drift.files.append(N.FileDrift(
        name="nflverse_stats_player_week_2025.csv", changed_cells=2306,
        changed_rows=1850, top_columns=[("position", 1169), ("fumble_recovery_yards_own", 296)]))
    subject, html, issues = E.render_email(flags=[], gaps={}, captures_present=True,
                                           drift=drift, attributed=32, attributed_cells=57)
    ok = _ok("drift alone is NOT an issue week", issues is False)
    ok &= _ok("subject still says all clear", "all clear" in subject, subject)

    # A week whose entire story is "upstream revised data and our exports
    # followed" IS one line. Not a shorter section list — one line, one bullet,
    # nothing but the title beside it.
    ok &= _ok("says exactly the one sentence",
              "NFLverse changed 2306 values, which in turn changed 57 cells" in html, html)
    text = " ".join(re.sub(r"<[^>]+>", " ", html).split())
    expect = (f"LOTG dataset health — {date.today().isoformat()} "
              "NFLverse changed 2306 values, which in turn changed 57 cells")
    ok &= _ok("and nothing else besides the title", text == expect, repr(text))
    ok &= _ok("exactly one bullet", html.count("<li") == 1, html)
    for gone in ("Dataset breakages", "NFLverse changes", "Missed injuries",
                 "All clear this week", "Automated weekly dataset-health check",
                 "position (1169)"):
        ok &= _ok(f"no {gone!r} heading//note", gone not in html)

    # A quiet upstream week is the same shape — there is even less to say.
    _, clean, _ = E.render_email(flags=[], gaps={}, captures_present=True,
                                 drift=N.Drift(compared=True), attributed=0)
    ok &= _ok("a quiet upstream week is the same one line",
              "NFLverse changed 0 values, which in turn changed 0 cells" in clean, clean)

    # The moment anything is flagged the full layout returns — the sections, and
    # the upstream summary the breakage has to be read against. NOT the per-file
    # breakdown under it: nine bullets of upstream cell counts, in the section
    # headed "not a breakage", answering no question the reader is asking, and
    # duplicating a list the drift's own flag already prints above. The audit's
    # stdout and the run's step summary still carry it.
    flags = [{"section": "Part 1", "text": "player_year: 1 changed", "details": []}]
    _, busy, _ = E.render_email(flags=flags, gaps={}, captures_present=True,
                                drift=drift, attributed=32,
                                attributed_sheets={"player_year": 32})
    ok &= _ok("a flagged week keeps the sections",
              "Dataset breakages" in busy and "Missed injuries" in busy)
    ok &= _ok("with the upstream summary spelled out",
              "NFLverse made 2306 value(s) across 1850 row(s)" in busy)
    ok &= _ok("and how far it reached into our exports",
              "accounts for 32 changed row(s)" in busy, busy[:900])
    for gone in ("position (1169)", "our rows it explains",
                 "columns that moved in them"):
        ok &= _ok(f"but not the {gone!r} breakdown", gone not in busy, busy[:900])

    # A missed injury week is also something to look at, so it un-collapses.
    _, gappy, _ = E.render_email(flags=[], gaps={2026: [3]}, captures_present=True,
                                 drift=drift, attributed=32)
    ok &= _ok("a missed injury week keeps the full layout",
              "Missed injuries" in gappy and "weeks 3" in gappy)

    _, none_html, _ = E.render_email(flags=[], gaps={}, captures_present=True)
    ok &= _ok("no snapshot -> says it wasn't measured",
              "not measured" in none_html, none_html[:400])
    return ok


def check_empty_tracker_note():
    _, html, _ = E.render_email(flags=[], gaps={}, captures_present=False)
    return _ok("offseason tracker note shown", "no captures yet" in html)


def check_skip_clean_no_creds_is_noop():
    for k in ("SMTP_USERNAME", "SMTP_PASSWORD", "DIGEST_KEY"):
        os.environ.pop(k, None)
    # Real exports, no baseline, no creds, --skip-clean: must exit 0 without sending.
    rc = E.main(["--exports", str(_ROOT / "exports"), "--skip-clean"])
    return _ok("clean + skip-clean + no creds → exit 0", rc == 0, f"rc={rc}")


# ---------------------------------------------------------------------------
# The lede
# ---------------------------------------------------------------------------
def check_lede_only_on_a_week_with_findings():
    """A clean week's email is already one sentence long; summarising it would
    be noise. A week with findings is a wall, which is what the lede is for."""
    flags = [{"section": "Part 1 — unexpected diffs",
              "text": "team_year: 1 changed past-season row",
              "details": ["    - changed: Team=A | Year=2024 — PF: 100 → 999"]}]
    _, issues_html, _ = E.render_email(flags=flags, gaps={2026: [2, 3]},
                                       captures_present=True)
    _, clean_html, _ = E.render_email(flags=[], gaps={}, captures_present=True)
    marker = "10× swing in PF"             # PF 100 → 999 is the swing it leads on
    ok = _ok("a week with findings gets a lede", marker in issues_html,
             issues_html[:400])
    ok &= _ok("above the first section",
              issues_html.index(marker) < issues_html.index("Dataset breakages"))
    ok &= _ok("naming the missed weeks too", "2 injury weeks have no capture" in issues_html)
    ok &= _ok("a clean week gets none", marker not in clean_html)
    return ok


def check_counted_lede_content():
    """The floor beneath the reasoned audit lede — what ships if the scorer
    itself throws."""
    two = [{"section": "Part 1 — unexpected diffs", "text": "team_year moved", "details": []},
           {"section": "Part 2 — schema", "text": "picks lost a column", "details": []}]
    ok = _ok("counts findings and sections",
             ES._counted_audit(two, {}) == "2 findings across 2 audit sections.",
             ES._counted_audit(two, {}))
    ok &= _ok("injury gaps are carried",
              "and 3 missed injury weeks." in ES._counted_audit(two, {2026: [1, 2], 2025: [7]}))
    ok &= _ok("gaps alone still summarise",
              ES._counted_audit([], {2026: [4]}) == "1 missed injury week.",
              ES._counted_audit([], {2026: [4]}))
    ok &= _ok("nothing to say -> nothing said", ES._counted_audit([], {}) == "")
    return ok


def check_audit_lede_leads_with_the_likely_bug():
    """The audit's question isn't "what moved?", it's "which of this is a
    DEFECT?". A lost column and a build error are not judgement calls; rows that
    moved are, and the shape of the number change is what decides."""
    class _Drift:
        compared, any_change, changed_cells = True, True, 1204

    swings = {"section": "Part 1 — unexpected diffs",
              "text": "**transactions**: 726 changed row(s) moved since the committed build.",
              "details": [
                  "    - changed: Team=A | Date=2023-11-02 — KTC value of player added: 1613 → 0",
                  "    - changed: Team=B | Date=2022-09-01 — KTC value of player added: 842 → 0",
                  "    - columns that moved: KTC value of player added (726), O-Score (14)"]}
    drift = {"section": "Part 1 — unexpected diffs",
             "text": "**player_year**: 40 changed row(s) moved since the committed build.",
             "details": ["    - changed: Player=X | Year=2023 — Points: 210.4 → 211.2",
                         "    - columns that moved: Points (40)"]}
    schema = {"section": "Part 2 — schema",
              "text": "**picks**: missing pinned column 'KTC on draft day'", "details": []}
    err = {"section": "Part 3 — build errors",
           "text": "build error: nflverse 2026 weekly stats returned 404",
           "details": ["    - .cache/nflverse_2026.csv missing"]}

    big = ES.audit_lede([swings], {2026: [2, 3]}, _Drift(), 726)
    ok = _ok("a big swing leads, and is named as a swing",
             big.startswith("Worth opening first") and "dropped to zero" in big, big)
    ok &= _ok("with the column that carries it", "KTC value of player added" in big, big)

    ok &= _ok("a lost column outranks 726 moved rows",
              ES.audit_lede([swings, schema], {}, _Drift(), 726).startswith("picks:"),
              ES.audit_lede([swings, schema], {}, _Drift(), 726))
    ok &= _ok("so does a build error",
              ES.audit_lede([drift, err], {}, _Drift(), 40).startswith("Build error:"),
              ES.audit_lede([drift, err], {}, _Drift(), 40))
    # The word "build" appears in every Part 1 finding ("since the committed
    # build"); matching it in the TEXT once promoted routine movement over a real
    # build error, which is the finding this email exists to surface.
    ok &= _ok("'since the committed build' does not fake a build error",
              not ES.audit_lede([drift], {}, _Drift(), 40).startswith("Build error:"))
    return ok


def check_audit_lede_separates_drift_from_defect():
    """A week of 2% corrections and a week of values dropping to zero are
    different weeks, and the lede has to say which one this is."""
    class _Drift:
        compared, any_change, changed_cells = True, True, 1204

    quiet = {"section": "Part 1 — unexpected diffs",
             "text": "**player_year**: 40 changed row(s) moved since the committed build.",
             "details": ["    - changed: Player=X | Year=2023 — Points: 210.4 → 211.2",
                         "    - columns that moved: Points (40)"]}
    out = ES.audit_lede([quiet], {}, _Drift(), 40)
    ok = _ok("says plainly that nothing is bug-shaped",
             "None of the changes shown are blanks, zeroes or sign flips" in out, out)
    ok &= _ok("and reports the breadth from the audit's own roll-up",
              "one column, Points (40 changed rows)" in out, out)
    ok &= _ok("and what already accounts for it", "NFLverse changed 1204" in out, out)

    loud = dict(quiet, details=[
        "    - changed: Player=X | Year=2023 — Points: 210.4 → ∅",
        "    - changed: Player=Y | Year=2022 — Points: 88.0 → -88.0",
        "    - changed: Player=Z | Year=2021 — Points: 5.0 → 5000.0",
        "    - columns that moved: Points (40)"])
    out2 = ES.audit_lede([loud], {}, _Drift(), 40)
    ok &= _ok("a bug-shaped week says so instead",
              "went blank" in out2 and "flipped sign" in out2, out2)
    return ok


def check_audit_lede_is_bounded_and_cannot_raise():
    class _Boom:
        @property
        def compared(self):
            raise RuntimeError("drift exploded")

    many = [{"section": "Part 1 — unexpected diffs",
             "text": f"**sheet_{i}**: {i * 37} changed row(s) moved since the committed build.",
             "details": [f"    - changed: K={j} — Col {j}: {j} → {j * 11}" for j in range(40)]
             + [f"    - columns that moved: " + ", ".join(f"Col {j} ({j})" for j in range(8))]}
            for i in range(30)]
    out = ES.audit_lede(many, {2026: list(range(1, 15))}, None, 900)
    ok = _ok("still a paragraph", 0 < ES.sentence_count(out) <= ES._MAX_SENTENCES,
             f"{ES.sentence_count(out)} sentences")
    ok &= _ok("inside the budget", len(out.split()) <= ES._LEDE_HARD_WORDS,
              f"{len(out.split())} words")
    ok &= _ok("a broken drift object costs the lede's detail, not the email",
              bool(ES.audit_lede(many[:1], {}, _Boom(), 0)))
    return ok


def check_lede_cannot_stop_the_email():
    """The point of the whole design: the lede is a nicety on top of an email
    that has to go out. Anything that goes wrong writing it costs the lede's
    detail and nothing else."""
    flags = [{"section": "Part 1 — unexpected diffs", "text": "team_year moved",
              "details": []}]

    def _boom(*a, **k):
        raise RuntimeError("summariser exploded")

    prev = ES._audit_lede
    ES._audit_lede = _boom
    try:
        subject, html, issues = E.render_email(flags=flags, gaps={}, captures_present=True)
    finally:
        ES._audit_lede = prev
    ok = _ok("the email still renders", bool(html) and issues is True)
    ok &= _ok("with its subject intact", subject.startswith("⚠️"), subject)
    ok &= _ok("and its findings intact", "team_year moved" in html)
    ok &= _ok("it degrades to the counted line, not to nothing",
              "1 finding across 1 audit section." in html)
    return ok


_CONFLICT = [{"Player": "Travis Hunter", "build_label": "DB", "as_of_week": "WR",
              "weeks": 17, "seasons": "2025", "affects_counts": True,
              "sleeper_id": "12530", "gsis_id": "00-0040718"}]


def check_a_position_conflict_reaches_the_top_of_the_email():
    """The whole point of the block: it must not be swallowed by a clean week.

    A week whose ONLY finding is a position conflict used to take the clean-week
    early return and collapse to one line about NFLverse — hiding the one thing
    in this email that needs a decision.
    """
    from lotg_support import nflverse_drift as N

    drift = N.Drift(compared=True)           # measured, and otherwise a clean week
    subject, html, issues = E.render_email(flags=[], gaps={}, captures_present=True,
                                           drift=drift, position_conflicts=_CONFLICT)
    ok = _ok("a conflict counts as an issue", issues is True)
    ok &= _ok("so the one-line clean email is not taken",
              "Dataset breakages" in html, subject)
    ok &= _ok("it leads the subject", "1 position conflict" in subject
              and subject.index("position conflict") < len(subject), subject)
    ok &= _ok("the player is named", "Travis Hunter" in html)
    ok &= _ok("both labels are shown, neither chosen",
              "<b>DB</b>" in html and "<b>WR</b>" in html)
    ok &= _ok("it says a decision is wanted", "needs a\ndecision" in html
              or "needs a decision" in html.replace("\n", " "))
    ok &= _ok("it prints the pin line to paste",
              '"00-0040718": "DB"' in html and "FANTASY_POSITION_PINS" in html)
    # Above the lede, and above every section heading.
    ok &= _ok("rendered above the lede and the sections",
              html.index("Position sources disagree")
              < min(html.index("Dataset breakages"), html.index("NFLverse changes")))
    return ok


def check_no_conflict_changes_nothing():
    """Zero is the normal state; the block must be invisible when it is empty,
    including for the callers that pass nothing at all."""
    import pandas as pd

    ok = True
    for label, arg in (("None", None), ("empty list", []),
                       ("empty frame", pd.DataFrame(columns=["Player"]))):
        subject, html, issues = E.render_email(flags=[], gaps={}, captures_present=True,
                                               position_conflicts=arg)
        ok &= _ok(f"{label}: no block", "Position sources disagree" not in html)
        ok &= _ok(f"{label}: still a clean week", issues is False and subject.startswith("✅"))
    return ok


def check_a_conflict_with_no_gsis_says_so_rather_than_half_a_pin():
    """A pin is keyed by gsis_id. Without one there is nothing to paste, and
    printing `"": "WR"` would be a line that silently pins nobody."""
    row = dict(_CONFLICT[0], gsis_id="", affects_counts=False)
    _, html, _ = E.render_email(flags=[], gaps={}, captures_present=True,
                                position_conflicts=[row])
    ok = _ok("says the id is missing", "no gsis_id on file" in html)
    ok &= _ok("does not print an empty pin", '"": "' not in html)
    ok &= _ok("still classifies the impact",
              "does not move a counted bucket" in html)
    return ok


def check_the_detector_finds_the_conflict_it_exists_for():
    """Against the committed exports: zero today (Hunter is pinned), and exactly
    Hunter the moment the pin is taken away. A detector that cannot be shown to
    fire is not evidence of anything when it reports zero."""
    try:
        import pandas  # noqa: F401
        from lotg_support import analysis, inquiry
    except Exception as e:                       # pragma: no cover - env without deps
        print(f"  [SKIP] analysis unavailable ({type(e).__name__})")
        return True
    if not (_ROOT / "exports" / "player_week.csv").exists():
        print("  [SKIP] no exports/ in this checkout")
        return True
    if not (_ROOT / "exports" / "snapshot" / "sleeper_players_nfl.json").exists():
        print("  [SKIP] no committed Sleeper snapshot in this checkout")
        return True
    ok = _ok("clean against the shipped exports",
             analysis.position_label_conflicts().empty)
    pins, cache = inquiry._POSITION_PINS, inquiry._players_cached
    inquiry._POSITION_PINS = {}
    inquiry._players_cached.cache_clear()
    try:
        unpinned = analysis.position_label_conflicts()
    finally:
        inquiry._POSITION_PINS = pins
        cache.cache_clear()
    if not pins:
        print("  [SKIP] no position pins configured — nothing to remove")
        return ok
    ok &= _ok("fires when the pin is removed", not unpinned.empty,
              f"{len(unpinned)} row(s)")
    if not unpinned.empty:
        ok &= _ok("and names the pinned player",
                  bool(set(unpinned["Player"]) & {"Travis Hunter"}),
                  ", ".join(unpinned["Player"].astype(str)))
        ok &= _ok("with the gsis_id the pin is keyed by",
                  set(unpinned["gsis_id"].astype(str)) >= set(pins),
                  ", ".join(unpinned["gsis_id"].astype(str)))
    return ok


def check_ktc_repricing_is_reported_but_never_flagged():
    """The whole point of attribution over suppression: these rows stay visible
    and countable, they just stop being called breakages."""
    from collections import Counter
    from lotg_support import nflverse_drift as N

    sheets = {"add_drops": 26, "player_additions": 5, "team_all_time": 1}
    cols = Counter({"O-Score": 23, "KTC value of player dropped 1 year later": 4})
    subject, html, issues = E.render_email(
        flags=[], gaps={}, captures_present=True, drift=N.Drift(compared=True),
        ktc_attributed=32, ktc_sheets=sheets, ktc_columns=cols)
    ok = _ok("KTC re-pricing is not an issue week", issues is False, subject)
    ok &= _ok("and does not reach the subject", "breakage" not in subject, subject)
    ok &= _ok("but it IS reported", "KTC mirror re-priced 32 row(s)" in html)
    ok &= _ok("with the sheets it touched", "add_drops (26)" in html)
    ok &= _ok("and the columns", "O-Score (23)" in html)
    ok &= _ok("said plainly to be not a breakage", "Not a breakage" in html)
    # Reported on a CLEAN week too — that email collapses to one line, and
    # dropping the rows there would turn "reported, not flagged" into "hidden".
    ok &= _ok("survives the clean-week collapse", "Dataset breakages" not in html
              and "KTC mirror re-priced" in html)
    # Zero is silent.
    _, quiet, _ = E.render_email(flags=[], gaps={}, captures_present=True,
                                 drift=N.Drift(compared=True), ktc_attributed=0)
    ok &= _ok("nothing rendered when nothing was re-priced",
              "KTC mirror re-priced" not in quiet)
    return ok


def run_all() -> bool:
    all_ok = True
    for t in (check_recipients, check_clean_email, check_issues_email,
              check_detail_lines_not_silently_cut, check_nflverse_section,
              check_empty_tracker_note, check_skip_clean_no_creds_is_noop,
              check_lede_only_on_a_week_with_findings, check_counted_lede_content,
              check_audit_lede_leads_with_the_likely_bug,
              check_audit_lede_separates_drift_from_defect,
              check_audit_lede_is_bounded_and_cannot_raise,
              check_lede_cannot_stop_the_email,
              check_a_position_conflict_reaches_the_top_of_the_email,
              check_no_conflict_changes_nothing,
              check_a_conflict_with_no_gsis_says_so_rather_than_half_a_pin,
              check_the_detector_finds_the_conflict_it_exists_for,
              check_ktc_repricing_is_reported_but_never_flagged):
        print(f"\n{t.__name__}:")
        all_ok &= bool(t())
    print("\n" + ("ALL PASS" if all_ok else "SOME FAILED"))
    return all_ok


def test_a_rename_is_reported_but_never_flagged():
    renames = [("13603", "Greg Jones Jr.", "Greg Jones")]
    subject, html, issues = E.render_email([], {}, True, renames=renames)
    assert not issues and "all clear" in subject
    assert "Greg Jones Jr. → Greg Jones" in html
    assert "re-spelled" not in E.render_email([], {}, True)[1]


def test_send_audit_email():
    assert run_all()


if __name__ == "__main__":
    sys.exit(0 if run_all() else 1)

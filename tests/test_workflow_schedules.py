"""The cron schedules, and the gates that are coupled to them.

GitHub queues `schedule` events on a shared, best-effort pool and defers them
under load — load that peaks at the top of every hour. Measured on this repo's
own run history: every scheduled run has started LATE, never early and never on
time, median ~80 minutes, tail to 8h47m (Thu 2026-08-27 landed 00:47 UTC on the
Friday), and 2026-07-07's Tuesday fire was dropped outright.

Two things follow, and this file guards both.

1. WHERE A DELAY COSTS DATA, the cron has to sit inside a real-world window with
   headroom, and unrecoverable work needs a second fire behind it. The gameday
   sweep is the sharp case: its designations exist only while Sleeper is showing
   them, and its window (inactive report -> kickoff) is 90 minutes wide.

2. WHERE A GATE IS KEYED TO A CRON STRING, moving the cron must not silently
   change behaviour. build.yml used to carry the literal "0 14 * * 2" in three
   separate places — the digest email gate, the snapshot rotation gate and the
   commit-reason branch. Editing the schedule without editing all three would
   have left the Tuesday build running and building its digest, and silently
   never mailing or rotating it. Nothing in the suite caught that.

Run: python tests/test_workflow_schedules.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

_ROOT = Path(__file__).resolve().parent.parent
WF = _ROOT / ".github" / "workflows"

# Real-world instants, in UTC minutes-since-midnight, that the crons are placed
# against. Sources are named because a wrong one here silently relaxes a test.
MNF_LATEST_END = 3 * 60 + 30      # a Monday night game can run past 03:30 UTC (PR #415)
WEEK_FINAL_GATE = 8 * 60          # src/lotg.py::_week_complete_cutoff
EARLY_INACTIVES = 15 * 60 + 30    # 90 min before a 1pm ET kick
EARLY_KICK = 17 * 60
LATE_INACTIVES = 18 * 60 + 35     # 90 min before a 4:05pm ET kick
LATE_KICK = 20 * 60 + 5
NIGHT_INACTIVES = 22 * 60 + 45    # 90 min before an 8:15pm ET kick (Thu/Sun/Mon night)
NIGHT_KICK = 24 * 60 + 15         # 00:15 UTC the NEXT day, kept on one axis

# Every inactive-report -> kickoff window a sweep can be aimed at. The night one
# had no fire at all until 2026 wk1 showed what that costs: a night game's
# designation was only ever settled by the Tuesday capture, two days later.
SWEEP_WINDOWS = {
    "early": (EARLY_INACTIVES, EARLY_KICK),
    "late": (LATE_INACTIVES, LATE_KICK),
    "night": (NIGHT_INACTIVES, NIGHT_KICK),
}

# The delay band MEASURED on this repo's six 2026 week-1 sweeps: every one
# delivered, none inside its window, +1h59m at best and +3h12m at worst. A fire
# is only useful if it lands in a window under one of the two regimes — on time
# (the fast-queue case) or anywhere in this band (the case that actually
# happens). Widen these only against fresh run history, never to pass a test.
QUEUE_DELAY_MIN = 119
QUEUE_DELAY_MAX = 192


def _load(name: str) -> dict:
    doc = yaml.safe_load((WF / name).read_text())
    # YAML 1.1: a bare `on:` key parses as the boolean True.
    doc["on"] = doc.get("on", doc.get(True))
    return doc


def _crons(name: str) -> list:
    sched = (_load(name)["on"] or {}).get("schedule") or []
    return [str(e["cron"]).strip() for e in sched]


def _fields(cron: str):
    minute, hour, dom, month, dow = cron.split()
    return minute, hour, dom, month, dow


def _at(cron: str) -> int:
    """Minutes since midnight UTC. Only fixed minute/hour crons are used here."""
    minute, hour, *_ = _fields(cron)
    return int(hour) * 60 + int(minute)


SCHEDULED = ["build.yml", "capture_injuries.yml", "sweep_injuries.yml",
             "weekly_health_email.yml"]


def test_no_cron_fires_on_the_hour():
    """:00 is the most contended minute on GitHub's scheduler."""
    on_the_hour = [(f, c) for f in SCHEDULED for c in _crons(f)
                   if _fields(c)[0] == "0"]
    assert not on_the_hour, (
        f"crons sitting on the top of the hour: {on_the_hour}")


def test_tuesday_send_list_matches_the_tuesday_crons():
    """The digest gate's idea of "Tuesday" must be the schedule's.

    A Tuesday fire that is not in TUESDAY_SEND builds the digest and never mails
    it. A non-Tuesday cron that IS in the list mails one off-cadence.
    """
    doc = _load("build.yml")
    expr = doc["env"]["TUESDAY_SEND"]
    listed = json.loads(re.search(r"fromJSON\('(\[.*?\])'\)", expr).group(1))
    actual = [c for c in _crons("build.yml") if _fields(c)[4] == "2"]
    assert sorted(listed) == sorted(actual), (
        f"TUESDAY_SEND={sorted(listed)} but on.schedule Tuesdays are {sorted(actual)}")


def test_no_gate_hardcodes_a_cron_string():
    """Every schedule-keyed gate goes through TUESDAY_SEND, not its own copy."""
    body = (WF / "build.yml").read_text()
    stray = re.findall(r"github\.event\.schedule\s*(?:==|\}\}\"\s*=)", body)
    assert not stray, (
        f"{len(stray)} gate(s) still compare github.event.schedule directly; "
        "route them through the TUESDAY_SEND env instead")


def test_the_send_and_rotation_gates_use_the_shared_flag():
    body = (WF / "build.yml").read_text()
    gates = [ln for ln in body.splitlines()
             if ln.strip().startswith("if:") and "TUESDAY_SEND" in ln]
    assert len(gates) >= 2, (
        "expected the digest-email and snapshot-rotation gates to read "
        f"env.TUESDAY_SEND; found {len(gates)}")


def test_the_weekly_send_never_fires_before_the_week_is_final():
    """A Tuesday fire before src/lotg.py::_week_complete_cutoff (08:00 UTC) that
    GitHub delivered on time would build without the week that just ended, mail
    that stale digest to the league and rotate the baseline past it."""
    early = [c for c in _crons("build.yml")
             if _fields(c)[4] == "2" and _at(c) < WEEK_FINAL_GATE]
    assert not early, f"Tuesday send fires before the 08:00 UTC week-final cutoff: {early}"


def test_week_final_gate_matches_the_build():
    sys.path.insert(0, str(_ROOT / "src"))
    sys.path.insert(0, str(_ROOT / "lib"))
    try:
        import lotg
    except Exception:          # the build's own deps missing: nothing to compare
        return
    cut = lotg._week_complete_cutoff(2026, 1)
    assert cut.hour * 60 + cut.minute == WEEK_FINAL_GATE, cut


def test_injury_capture_lands_between_the_monday_game_and_the_build():
    """Not before the MNF it is snapshotting, not after the build that reads it."""
    build_tue = min(_at(c) for c in _crons("build.yml") if _fields(c)[4] == "2")
    for c in _crons("capture_injuries.yml"):
        assert _at(c) >= MNF_LATEST_END, (
            f"{c} can fire while a Monday night game is still running")
        assert _at(c) <= build_tue, (
            f"{c} fires after the {build_tue // 60:02d}:{build_tue % 60:02d} "
            "build that reads its snapshot")
    primary = min(_at(c) for c in _crons("capture_injuries.yml"))
    assert primary >= WEEK_FINAL_GATE - 3 * 60, (
        "the primary capture has drifted so early it loses PR #415's MNF margin")


def _windows_hit(t: int) -> dict:
    """{window: regime} for every window this fire time can land inside.

    "on_time" is the fire time itself sitting in the window; "delayed" is the
    whole measured delay band sitting in it. A fire that hits nothing under
    either regime reads a practice report and nothing else, whenever it runs."""
    hit = {}
    for name, (lo, hi) in SWEEP_WINDOWS.items():
        if lo <= t < hi:
            hit[name] = "on_time"
        elif lo <= t + QUEUE_DELAY_MIN and t + QUEUE_DELAY_MAX <= hi:
            hit[name] = "delayed"
    return hit


def test_every_sweep_can_reach_an_inactive_report_window():
    """A sweep that cannot land in a window is a run that reads nothing new.

    This used to demand the cron ITSELF sit in a window, which is the placement
    2026 wk1 disproved: all three 15:35 fires arrived 2h42m-3h12m late, i.e.
    after the 17:00 kickoff, every time. An ANTICIPATORY fire — placed so the
    measured delay band lands in the window — is the only shape that survives
    this scheduler, so both regimes count."""
    for c in _crons("sweep_injuries.yml"):
        t = _at(c)
        assert _windows_hit(t), (
            f"sweep {c} ({t // 60:02d}:{t % 60:02d} UTC) cannot reach any "
            "inactive-report -> kickoff window, on time or at the measured delay")


def test_every_window_has_a_fire_that_survives_the_delay():
    """The property the schedule exists for, per window.

    A window covered only by an on-time fire is a window this scheduler loses:
    that is precisely what happened to the early window in 2026 wk1. Each one
    needs a fire whose DELAYED landing is inside it."""
    hits = [(_at(c), _windows_hit(_at(c))) for c in _crons("sweep_injuries.yml")]
    for name in SWEEP_WINDOWS:
        delayed = [t for t, h in hits if h.get(name) == "delayed"]
        assert delayed, (
            f"the {name} inactive window has no anticipatory fire — every fire "
            "aimed at it only lands there if GitHub delivers on time, which it "
            "has never done in this repo")


def test_the_night_game_window_is_swept():
    """Thu/Sun/Mon night inactives land ~22:45 UTC, after every daytime fire.

    Named separately because it is not redundancy but coverage that did not
    exist: 2026's week 1 opened on a Wednesday night and closed on a Monday
    night, and neither game's game-time designation was ever swept."""
    covered = [c for c in _crons("sweep_injuries.yml")
               if "night" in _windows_hit(_at(c))]
    assert len(covered) >= 2, (
        f"night games have {len(covered)} sweep fire(s); they need an "
        "anticipatory one and an on-time one like every other window")


def test_the_sweep_is_redundant_and_has_delay_headroom():
    """One fire cannot survive this scheduler; the window is only 90 min wide."""
    crons = _crons("sweep_injuries.yml")
    assert len(crons) >= 2, (
        "a single daily sweep lands after kickoff more often than not — the "
        "merge cannot recover what Sleeper is no longer showing")
    headroom = max(EARLY_KICK - _at(c) for c in crons
                   if EARLY_INACTIVES <= _at(c) < EARLY_KICK)
    assert headroom >= 60, (
        f"only {headroom} min of delay headroom before the early kickoff")


def test_unrecoverable_work_has_a_catch_up_fire():
    """GitHub drops schedule events outright; these two cannot afford it."""
    tuesdays = [c for c in _crons("build.yml") if _fields(c)[4] == "2"]
    assert len(tuesdays) >= 2, "the weekly digest send has no catch-up fire"
    sep_dec = [c for c in _crons("capture_injuries.yml")
               if _fields(c)[3] == "9-12"]
    assert len(sep_dec) >= 2, "the weekly injury capture has no catch-up fire"


def test_recoverable_work_does_not_get_one():
    """A catch-up is not free — it is a second full build and a second commit.

    Thursday is the pregame refresh: a dropped one costs a fresher roster until
    Tuesday and nothing else, so it does not get a catch-up. Adding one here
    would double the Thursday build for no recovered data.
    """
    thursdays = [c for c in _crons("build.yml") if _fields(c)[4] == "4"]
    assert len(thursdays) == 1, thursdays


def test_the_catch_up_is_guarded_and_the_guard_can_only_gate_the_build():
    doc = _load("build.yml")
    assert "guard" in doc["jobs"], "the Tuesday catch-up runs unguarded"
    build = doc["jobs"]["build"]
    assert build.get("needs") == "guard" or "guard" in (build.get("needs") or [])
    assert "needs.guard.outputs.should_run" in str(build.get("if", "")), build.get("if")
    # The guard decides from the workflow's own crons, never a restated string.
    body = (WF / "build.yml").read_text()
    guard = body.split("guard:", 1)[1].split("\n  build:", 1)[0]
    assert "schedule_guard.py" in guard
    for c in _crons("build.yml"):
        assert c not in guard, f"the guard step restates the cron {c!r}"


def test_the_health_baseline_carries_what_the_audit_reads_from_it():
    """Part 1 diffs the fresh build against a SNAPSHOT of the committed exports,
    and two of the audit's explanations are read out of that snapshot's `raw/`
    rather than its CSVs. The snapshot step copies `exports/*.csv` and then names
    each raw file individually, so a new reader is inert unless someone remembers
    to add a line — inert SILENTLY, which is the whole problem:

      * `pick_ref_index.csv` — without it a merely renumbered PH# pointer reads
        as a diff (9 rows on the 2026-09-02 run).
      * `ktc_provenance.csv` — without it `audit_weekly.KtcAttribution` finds no
        `trailing-edge-carry` records, cannot tell the mirror advancing past a
        carried quote from a KTC value breaking, and every re-priced checkpoint
        is a breakage again (32 rows on the 2026-09-09 run).

      * `faab_history.json` — without it `audit_weekly.FaabAttribution` has no
        baseline stamp and every weekly FAAB rebuild is a breakage (464 rows on
        the 2026-11-18 run).
      * `_snapshot_meta.json` — the build re-stamps exports/snapshot/ with HEAD
        before the audit, so without the committed copy code-change attribution
        never lists a commit.

    This pins each by name against the step that copies them.
    """
    step = ""
    for job in (_load("weekly_health_email.yml").get("jobs") or {}).values():
        for s in job.get("steps") or []:
            if "Snapshot the committed exports" in str(s.get("name", "")):
                step = str(s.get("run", ""))
    assert step, "no 'Snapshot the committed exports' step in weekly_health_email.yml"
    for needed in ("pick_ref_index.csv", "ktc_provenance.csv", "faab_history.json",
                   "_snapshot_meta.json"):
        assert needed in step, (
            f"the baseline snapshot does not copy exports/raw/{needed}; the audit "
            f"reads it from the BASELINE and goes silently inert without it")
    assert "cp exports/*.csv" in step, "the baseline no longer copies the sheets"



TESTS = [test_no_cron_fires_on_the_hour,
         test_tuesday_send_list_matches_the_tuesday_crons,
         test_no_gate_hardcodes_a_cron_string,
         test_the_send_and_rotation_gates_use_the_shared_flag,
         test_the_weekly_send_never_fires_before_the_week_is_final,
         test_week_final_gate_matches_the_build,
         test_injury_capture_lands_between_the_monday_game_and_the_build,
         test_every_sweep_can_reach_an_inactive_report_window,
         test_every_window_has_a_fire_that_survives_the_delay,
         test_the_night_game_window_is_swept,
         test_the_sweep_is_redundant_and_has_delay_headroom,
         test_unrecoverable_work_has_a_catch_up_fire,
         test_recoverable_work_does_not_get_one,
         test_the_catch_up_is_guarded_and_the_guard_can_only_gate_the_build,
         test_the_health_baseline_carries_what_the_audit_reads_from_it]

if __name__ == "__main__":
    bad = 0
    for t in TESTS:
        try:
            t()
            print(f"PASS  {t.__name__}")
        except AssertionError as e:
            bad += 1
            print(f"FAIL  {t.__name__}: {e}")
    sys.exit(1 if bad else 0)

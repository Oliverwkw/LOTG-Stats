"""The league site's stat finder (site/app.js, the STAT_FINDER block): the Data page's
column picker and filters, the Data index, the record book's stat filter and the site
search all rank columns with it. A reader who does not remember a stat's name should
still find it: by another word for it ("blown lead" -> Choke size), with a typo
("efficency"), in the plural, or by its topic.

The block is pure JavaScript with no DOM, so this runs it in node on a fixed list of
real column names. Skips cleanly when node is not installed.

Run: python tests/test_stat_finder.py
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_APP = _ROOT / "site" / "app.js"

# real column names (team_week / player_week / trades), with topics as the workbook bands them
_ENTRIES = [
    ("Team", "Identity", "The fantasy team (manager) this row is about."),
    ("Win?", "Outcome", "True for a win, False for a loss."),
    ("Margin", "Outcome", "PF minus points against."),
    ("PF", "Scoring", "Points scored by the starters (semifinal +5 included)."),
    ("Points against", "Scoring", "The opponent's PF."),
    ("Bench points", "Scoring", "Points scored by non-starters."),
    ("Points left on bench", "Scoring", "Max PF − the starters' own points."),
    ("Max PF", "Scoring", "The best possible lineup's points."),
    ("Efficiency", "Scoring", "PF / Max PF."),
    ("Choke size (Claude Projection)", "Comebacks", ""),
    ("Comeback size entering Monday (Claude Projection)", "Comebacks", ""),
    ("Luck", "Hardship & Luck", "Actual wins minus all-play expected wins."),
    ("Hardship", "Hardship & Luck", "Projected points lost to injuries, byes and suspensions."),
    ("Number of Injuries", "Hardship & Luck", ""),
    ("Lineup Boldness", "Lineup", "How far the lineup strayed from the projections."),
    ("Targets", "Usage", "Targets that week (nflverse)."),
    ("Target share", "Usage", ""),
    ("Snap %", "Usage", "Share of the team's offensive snaps."),
    ("xFP", "Usage", "Expected fantasy points of his targets and carries."),
    ("Pick swaps and protections", "Activity", ""),
    ("Amount of FAAB spent", "Activity", ""),
    ("Number of waiver adds", "Activity", ""),
    ("Win streak", "Streaks", ""),
]

_CASES = {
    # query: the column that must come first
    "blown lead": "Choke size (Claude Projection)",
    "efficency": "Efficiency",
    "tagrets": "Targets",
    "points": "PF",
    "wasted": "Points left on bench",
    "lucky": "Luck",
    "injuries": "Number of Injuries",
    "snaps": "Snap %",
    "expected points": "xFP",
    "faab spent": "Amount of FAAB spent",
    "comeback monday": "Comeback size entering Monday (Claude Projection)",
    "risky": "Lineup Boldness",
    "pickups": "Number of waiver adds",
    "points against": "Points against",
}


def _run(script: str):
    node = shutil.which("node")
    if not node:
        return None
    src = _APP.read_text(encoding="utf-8")
    m = re.search(r"STAT_FINDER_BEGIN\n(.*?)// STAT_FINDER_END", src, re.S)
    assert m, "app.js lost its STAT_FINDER block"
    out = subprocess.run([node, "-e", m.group(1) + "\n" + script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _search(queries):
    entries = [{"col": c, "label": c.rstrip("?"), "topic": t, "def": d} for c, t, d in _ENTRIES]
    script = (f"const E = statIndex({json.dumps(entries)});"
              f"console.log(JSON.stringify(Object.fromEntries({json.dumps(list(queries))}"
              ".map((q) => [q, statSearch(E, q, 10).map((h) => [h.e.col, h.miss])]))));")
    return _run(script)


def test_finds_a_stat_without_its_exact_name():
    got = _search(_CASES)
    if got is None:
        print("SKIP: node not installed")
        return
    for q, want in _CASES.items():
        assert got[q] and got[q][0][0] == want, (q, got[q][:3])
        assert got[q][0][1] == 0, (q, "should match every word")


def test_typos_do_not_reach_unrelated_words():
    got = _search(["snaps", "", "   ", "zzqx"])
    if got is None:
        return
    # "snaps" is one letter from "swaps": too short a word to guess at
    assert "Pick swaps and protections" not in [c for c, _ in got["snaps"]], got["snaps"]
    assert got[""] == [] and got["   "] == [] and got["zzqx"] == []


def test_partial_matches_say_so():
    """A query no column matches in full returns the closest, flagged (miss > 0)."""
    got = _search(["luck snaps"])
    if got is None:
        return
    assert got["luck snaps"] and all(miss == 1 for _, miss in got["luck snaps"]), got


def test_data_page_has_no_column_checkboxes():
    """The Data page picks columns with the stat picker (search + chips), not a wall of
    checkboxes; filters pick their column with it too."""
    src = _APP.read_text(encoding="utf-8")
    body = src[src.index("async function data(sheet, query)"):src.index("// ---------- details: where a row lives")]
    assert 'type="checkbox"' not in body
    assert body.count("statPicker(") >= 2


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)

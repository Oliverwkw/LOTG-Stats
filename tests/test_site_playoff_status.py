"""The site's clinched / eliminated labels (site/app.js), run in node.

Once the regular season is over the seeds are final, points-for tiebreak included: a team
level on wins with 4th but behind on points is out (0%), not "<0.1%". While games are left a
tie in wins stays open. Skips cleanly when node is not installed."""
import json
import re
import shutil
import subprocess
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "site" / "app.js"
TEAMS = ["A", "B", "C", "D", "E", "F"]          # table order: D and E level on wins, D ahead on PF
WINS = [11, 10, 9, 8, 8, 6]


def _fn(src, name):
    m = re.search(r"^function " + name + r"\(.*?^}\n", src, re.S | re.M)
    assert m, f"{name} not found in site/app.js"
    return m.group(0)


def _run(script):
    src = APP.read_text(encoding="utf-8")
    code = "".join(_fn(src, n) for n in ("clinchStatus", "settledStatus", "oddsText"))
    out = subprocess.run([shutil.which("node"), "-e", code + script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _status(week, played, finals=(), champion=()):
    H = {"standings": [{"team": t, "w": w, "l": 14 - w} for t, w in zip(TEAMS, WINS)],
         "forecast": {"played": played, "odds": [
             {"team": t, "finals": 100.0 if t in finals else 0.0,
              "champion": 100.0 if t in champion else 0.0} for t in TEAMS]}}
    P = {"teams": 4, "regular_weeks": 14, "semifinal_week": 15, "final_weeks": [16, 17]}
    return _run(f"const s = settledStatus({json.dumps(H)}, {json.dumps(P)}, {week});"
                "console.log(JSON.stringify(s && Object.fromEntries(Object.entries(s).map(([k, v]) => [k, [...v]]))));")


def test_open_while_games_are_left():
    if not shutil.which("node"):
        return
    assert _status(13, list(range(1, 14))) is None


def test_tiebreak_loser_is_out_after_the_regular_season():
    if not shutil.which("node"):
        return
    s = _status(14, list(range(1, 15)))
    assert s["sure"] == ["A", "B", "C", "D"] and s["out"] == ["E", "F"]
    assert s["top"] == ["A"] and s["finalSure"] == [] and s["finalOut"] == ["E", "F"]
    assert _run('console.log(JSON.stringify([oddsText(0, false, true, true), oddsText(0, false, false, true)]))') == ["0%", "<0.1%"]


def test_semifinals_fix_the_finalists_and_the_final_the_champion():
    if not shutil.which("node"):
        return
    s = _status(15, list(range(1, 16)), finals=("B", "D"))
    assert s["finalSure"] == ["B", "D"] and s["titleOut"] == ["A", "C", "E", "F"] and s["titleSure"] == []
    # one week of the two-week final: still open
    assert _status(16, list(range(1, 17)), ("B", "D"), ("B",))["titleSure"] == []
    s = _status(17, list(range(1, 18)), ("B", "D"), ("B",))
    assert s["titleSure"] == ["B"] and "D" in s["titleOut"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)

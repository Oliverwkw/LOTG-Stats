"""Which pick a picks-sheet row IS, in the terms a trade names it: (draft year, round key).

A trade leg is keyed (year, round, original team). Three kinds of row share those numbers with a real rookie pick and
must not stand in for it (2026-12-24, twelve trades priced off the wrong row or the wrong player):

  - the 2021 supplemental VETERAN draft ("2021 (vet)"): a snake, so in rounds 2 and 4 the team with rookie pick 2.01
    held vet pick 2.08. Its picks were never traded: no key;
  - the 2.09 toilet-bowl pick: a separate asset from the same team's own 2nd, keyed by the sentinel round 209;
  - the 5.0X draft-day FAAB buys: sentinel rounds 501-508. The 2020 startup's rounds 5-19 are real rounds.
"""
from __future__ import annotations

import re
from typing import Optional, Tuple

R209 = 209
R5XX = 500
_SENTINEL = re.compile(r"^\s*(\d{4}) (209|50[1-8])(?:\.(?:\d+|\?\?))?(?=\s|\(|$)")


def round_key(year, number, startup: bool = False) -> Optional[Tuple[int, int]]:
    """(draft year, round key) of a picks row, or None when no trade can name it (vet draft, unreadable)"""
    y = re.match(r"\s*(\d{4})", str(year if year is not None else ""))
    n = re.match(r"\s*R?(\d+)(?:\.(\d+))?", str(number if number is not None else ""))
    if y is None or n is None or "vet" in str(year).lower():
        return None
    yr, rnd, slot = int(y.group(1)), int(n.group(1)), n.group(2)
    if not startup and slot:
        if rnd == 2 and int(slot) == 9:
            return yr, R209
        if rnd == 5:
            return yr, R5XX + int(slot)
    return yr, rnd


def display_label(label) -> str:
    """a valuation label with a sentinel round as the pick it stands for: '2024 209.??' -> '2024 2.09',
    '2026 501.??' -> '2026 5.01' (any other label unchanged)"""
    s = str(label)
    m = _SENTINEL.match(s)
    if m is None:
        return s
    r = int(m.group(2))
    return f"{m.group(1)} " + ("2.09" if r == R209 else f"5.{r - R5XX:02d}") + s[m.end():]

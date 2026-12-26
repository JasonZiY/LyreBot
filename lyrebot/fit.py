"""How much of its source an arranged score still plays.

The lyre has seven keys to the octave and three octaves.  A song that keeps to
one scale goes onto it whole; one full of accidentals does not: its notes off
the white keys are moved or left out, chords lose their notes, and it sounds
wrong all through however well it was arranged.  ``measure`` tells the two
apart without anybody listening.

Both the source's notes and the score's (moved back to the source's key)
become a picture of what sounds when: for every twentieth of a second, how
strong each of the twelve pitch classes is, every note ringing and dying
away with its overtones.  A moment's match is the correlation of the two
pictures; moments count by how loud the source is there, so the silence after
a held note is not judged.  It is the measure first made on recordings (see
docs/原理与开发记录.md), drawn from the notes instead of from sound.

It sees notes moved to another pitch class, and notes left out or added.  It
does not see octaves: a tune folded down an octave matches as before.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import re

HOP = 0.05  # seconds between two moments
WINDOW = 0.34  # seconds one moment hears
STEP = 0.01  # seconds between the entries of a note's table
RING = 2.0  # seconds a note is heard for, at most
LOW, HIGH = 45, 96  # A2 to C7: the notes and overtones that count
PARTIALS = ((0, 1.0), (12, 0.6), (19, 0.36), (24, 0.216), (28, 0.1296))  # semitones above the note, strength
QUIET = 0.03  # moments below this share of the loud level are not judged
ENOUGH = 1.5  # a bar needs this much of the source (about two loud moments) to be judged
REACH = 6  # moments a bar of the score may run ahead of or behind the source (0.3 s)
SEARCH = 20  # moments either way that the score's start is looked for around its first note (1 s)
WEAK = 0.6  # a bar matching less than this is a doubtful one

# Where the lines lie, in whole percent.  Heard on the lyre in 2026-12: every one of seven scores at 80% or
# less was bad, every one of six at 82% or more was acceptable.  A score's number is good to about three
# points, so the few points above the worst of the bad ones are left undecided.
POOR, FAIR = 80, 85  # unfit up to POOR, fine from FAIR on
FINE, DOUBTFUL, UNFIT = "fine", "doubtful", "unfit"

LINE = "# 和原曲的吻合度 "  # the header line of an arranged score that carries the percent
REMARKS = {DOUBTFUL: "有些地方弹不出原样，听起来可能走样",
           UNFIT: "不少地方弹不出原样，不太适合用诗琴弹"}
_LINE = re.compile(r"^# 和原曲的吻合度 (\d+)%", re.M)

_HANN = [0.5 - 0.5 * math.cos(2 * math.pi * (index + 0.5) / 16) for index in range(16)]
_TABLES: dict[int, list[float]] = {}


@dataclass(frozen=True)
class Fit:
    share: float  # the match over the whole score: 1 is the same notes, 0 unrelated ones
    bars: tuple[float | None, ...] = ()  # the match of every bar, None where the source is silent

    @property
    def percent(self) -> int:
        return percent(self.share)

    @property
    def grade(self) -> str:
        return grade(self.percent)

    @property
    def weak(self) -> list[int]:
        """The bars (numbered from 1) that match their source poorly."""
        return [number for number, bar in enumerate(self.bars, start=1) if bar is not None and bar < WEAK]


def percent(share: float) -> int:
    """The share in whole percent, rounded down, so that it is graded as its share would be."""
    return max(0, min(100, int(share * 100 + 1e-9)))


def grade(percent: int) -> str:
    """FINE, DOUBTFUL or UNFIT for the lyre."""
    return UNFIT if percent <= POOR else DOUBTFUL if percent < FAIR else FINE


def line(found: Fit) -> str:
    """The header line that states the match, with what it means when it is low."""
    remark = REMARKS.get(found.grade)
    return f"{LINE}{found.percent}%" + (f"：{remark}" if remark else "")


def read(text: str) -> int | None:
    """The percent a score's header states, if it states one."""
    head = []
    for row in text.splitlines():
        if row.strip() and not row.startswith("#"):
            break
        head.append(row)
    found = _LINE.search("\n".join(head))
    return min(100, int(found.group(1))) if found else None


def _table(pitch: int) -> list[float]:
    """What a moment starting ``tau`` seconds after a note of this pitch was struck holds of it, for
    every STEP from -WINDOW on: the note dying away (a high one sooner), seen through the moment's window."""
    found = _TABLES.get(pitch)
    if found is None:
        decay = 2.5 + pitch / 40
        found = []
        for index in range(int((WINDOW + RING) / STEP)):
            tau = index * STEP - WINDOW
            total = 0.0
            for place, weight in enumerate(_HANN):
                at = tau + (place + 0.5) * WINDOW / 16
                if 0 <= at <= RING:
                    total += weight * math.exp(-decay * at)
            found.append(total / 8.0)
        floor = 0.004 * max(found)
        while found and found[-1] < floor:
            found.pop()
        _TABLES[pitch] = found
    return found


def _moments(notes: list[tuple[float, int, float]], seconds: float) -> tuple[list[list[float]], list[float]]:
    """For every moment, the strength of the twelve pitch classes (centred, of length one) and how loud
    it is (0 to 1).  ``notes`` are (seconds, pitch, loudness)."""
    count = int((seconds + 4) / HOP)
    span = HIGH - LOW + 1
    heard = [[0.0] * span for _ in range(count)]
    for start, pitch, loud in notes:
        table = _table(pitch)
        partials = [(pitch + step - LOW, loud * strength) for step, strength in PARTIALS
                    if LOW <= pitch + step <= HIGH]
        if not partials:
            continue
        for moment in range(max(0, math.ceil((start - WINDOW) / HOP)), count):
            index = round((moment * HOP - start + WINDOW) / STEP)
            if index >= len(table):
                break
            if index >= 0:
                value, row = table[index], heard[moment]
                for place, strength in partials:
                    row[place] += strength * value
    scale = 1000.0 / (max((max(row) for row in heard), default=0.0) or 1.0)
    classes, loud = [], []
    for row in heard:
        loud.append(sum(row))
        vector = [0.0] * 12
        for place, value in enumerate(row):
            if value:
                vector[(place + LOW) % 12] += math.log1p(scale * value)  # so that a faint note still shows
        mean = sum(vector) / 12
        vector = [value - mean for value in vector]
        length = math.sqrt(sum(value * value for value in vector)) or 1.0
        classes.append([value / length for value in vector])
    ranked = sorted(loud)
    level = ranked[min(len(ranked) - 1, int(0.95 * len(ranked)))] if ranked else 0.0
    loud = [min(1.0, value / level) if level else 0.0 for value in loud]
    return classes, [value if value >= QUIET else 0.0 for value in loud]


def _dot(a: list[float], b: list[float]) -> float:
    return (a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3] + a[4] * b[4] + a[5] * b[5]
            + a[6] * b[6] + a[7] * b[7] + a[8] * b[8] + a[9] * b[9] + a[10] * b[10] + a[11] * b[11])


def measure(source: list[tuple[float, int, float]], played: list[tuple[float, int, float]],
            starts: list[float], length: float) -> Fit | None:
    """The match of a score with its source, or None when there is nothing to judge.

    ``source`` and ``played`` are notes as (seconds, pitch, loudness), the score's already moved back to
    the source's key; ``starts`` is where each bar of the score begins and ``length`` where it ends, in
    the score's seconds.  The score's time 0 is looked for in the source around the first note of each,
    and every bar may lie a little early or late (a score in one tempo against a playing that breathes).
    """
    if not source or not played or not starts:
        return None
    source, played = sorted(source), sorted(played)
    heard, loud = _moments(source, max(length, source[-1][0] + RING))
    made, _ = _moments(played, length)
    about = round((source[0][0] - played[0][0]) / HOP)
    best = (-2.0, about)
    for offset in range(about - SEARCH, about + SEARCH + 1):
        first, other = max(0, offset), max(0, -offset)
        above = below = 0.0
        for index in range(0, min(len(heard) - first, len(made) - other), 3):
            weight = loud[first + index]
            if weight:
                above += weight * _dot(heard[first + index], made[other + index])
                below += weight
        if below and above / below > best[0]:
            best = (above / below, offset)
    offset = best[1]
    edges = [round(start / HOP) for start in starts] + [round(length / HOP)]
    bars: list[float | None] = []
    above = below = 0.0
    for first, last in zip(edges, edges[1:]):
        found = None
        for lag in sorted(range(-REACH, REACH + 1), key=abs):
            at = first + offset + lag
            if last <= first or at < 0 or at + last - first > len(heard) or last > len(made):
                continue
            weight = sum(loud[at:at + last - first])
            if weight < ENOUGH:
                continue
            total = 0.0
            for index in range(last - first):
                share = loud[at + index]
                if share:
                    total += share * _dot(heard[at + index], made[first + index])
            # a bar is not moved for a hair's gain
            if found is None or total / weight - 0.01 * abs(lag) > found[0] - 0.01 * abs(found[1]):
                found = (total / weight, lag, total, weight)
        bars.append(found[0] if found else None)
        if found:
            above += found[2]
            below += found[3]
    return Fit(above / below, tuple(bars)) if below else None

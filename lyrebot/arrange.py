"""Arrange a MIDI file for the 21-key lyre and write it as a LyreBot score.

Run ``python -m lyrebot.arrange song.mid`` (see docs/原理与开发记录.md).  The steps follow
how people arrange for the lyre by hand:

1. Split the file into parts, one per track and channel.  Drums and sound
   effects are left out.
2. Pick the melody part and take its top line.  Bars where it is silent
   borrow the top line of the other parts.
3. Transpose the song so that as many notes as possible land on the white
   keys, which are the only notes the lyre has.  A song that changes key
   part way is transposed one key at a time.
4. Put the melody on the middle and high rows and move the few notes still
   on black keys to a neighbouring white key.
5. Find the chord on every beat and rewrite the accompaniment as broken
   chords on the low and middle rows (or keep the lowest line of the source
   accompaniment as a bass line).  A recording keeps the notes its
   accompaniment really played, so the result sounds like what was recorded.
6. Snap onsets to the beat and write one line per bar.  A recording's beat
   is a guess, so it is read in one tempo as well as followed beat by beat
   where the notes keep one, and at twice and half its length when its
   score plays the recording back short; the score that plays it back best
   is kept.  A recording's quick ornaments (mordents, grace notes), too
   fast for the beat's grid, become grace notes.
7. Where the score keeps the file's own notes, as a recording's does,
   measure how much of the file it still plays and say so in its header:
   a song full of accidentals cannot be played as it is on white keys alone,
   and it is better known before anybody listens (see ``lyrebot.fit``).
"""

from __future__ import annotations

import argparse
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from fractions import Fraction
import math
from pathlib import Path
import re
import sys
from typing import Callable, Iterable

from .beats import FASTEST, SLOWEST, Timing, find_beats, onset_times
from .fit import LINE as FIT_LINE, Fit, line as fit_line, measure
from .midi import DEFAULT_TEMPO, MidiError, MidiFile, load_midi
from .score import ScoreError, is_rest_bar, parse_score
from .timeline import compile_timeline

SCORES_DIR = Path(__file__).resolve().parent.parent / "txt"
ARRANGED = "# 由 MIDI 自动编配："  # a score's first line, followed by the MIDI file's name

LOW, HIGH = 48, 83  # C3 to B5: the lyre's three rows
MIDDLE = 60  # C4: the melody belongs on the middle and high rows
BASS_HIGH = 71  # B4: the bass line keeps to the low and middle rows
WHITE = (0, 2, 4, 5, 7, 9, 11)
ROWS = ("zxcvbnm", "asdfghj", "qwertyu")
KEY_OF = {LOW + 12 * row + step: ROWS[row][degree]
          for row in range(3) for degree, step in enumerate(WHITE)}
PITCH_OF = {key: pitch for pitch, key in KEY_OF.items()}

NOTE_NAMES = ("C", "C♯", "D", "E♭", "E", "F", "F♯", "G", "A♭", "A", "B♭", "B")
TONIC_NAMES = ("C", "D♭", "D", "E♭", "E", "F", "F♯", "G", "A♭", "A", "B♭", "B")  # major keys, as usually signed
MINOR_NAMES = ("C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "B♭", "B")  # their relative minors, alike
SHARPS = (0, -5, 2, -3, 4, -1, 6, 1, -4, 3, -2, 5)  # each major key's signature: sharps, or flats below zero
ACCIDENTALS = {1: "♯1", 3: "♭3", 6: "♯4", 8: "♯5", 10: "♭7"}  # in jianpu, after transposing to C
FAMILIES = ("钢琴", "色彩打击", "风琴", "吉他", "贝斯", "弦乐", "合奏", "铜管",
            "簧管", "笛", "合成主音", "合成音色", "合成效果", "民族", "打击", "音效")
DRUM_CHANNEL = 9
FIRST_UNPITCHED_PROGRAM = 115  # woodblock, taiko, toms, synth drum, then sound effects

MELODY_WORDS = re.compile(r"melod|lead|vocal|voice|sing|solo|\brh\b|\bright\b|旋律|主音|人声|右手|主唱", re.I)
OTHER_WORDS = re.compile(r"bass|\blh\b|\bleft\b|accomp|chord|pad|drum|perc|贝斯|低音|左手|伴奏|和弦|鼓", re.I)

MIXED_VALUE = re.compile(r"\{\d+/(?!3\})\d+\}")

QUARTER, HALF = Fraction(1, 4), Fraction(1, 2)
LEGATO = Fraction(1, 8)
SWITCH = 6.0  # what moving the melody to another octave costs, in beats of misplaced notes
# The share of the notes' weight on white keys that a key may give up to keep the whole tune on them.
WHOLE_TUNE = Fraction(1, 50)
KEY_CHANGE = 0.8  # what changing key part way costs, in average bars of notes left on black keys
# A key shorter than this is a borrowed cadence or an ending, not a modulation.  Eight bars less the one a
# recording's bar lines can cut in two: drawn from the notes, they may fall part way into the written bars.
MIN_KEY_BARS = 7
HELD = Fraction(1)  # beats a note from a recording is taken to sound, at most, when picking lines
FAR, FAR_HELD = 7, Fraction(4)  # ... except over notes a fifth or more away: then up to its length, at most 4 beats
DRIFT = 0.04  # seconds the written speeds may let the score run ahead of or behind the source
OTHER_LEVELS = (2, 0.5)  # other lengths of the beat found to read a recording at, as multiples of it ...
SHORT = 0.9  # ... when the score of the beat found plays less than this share of the notes in time
IN_TIME = 0.05  # seconds within which a recording's note played back by its score counts as in time
CLOSER = 0.005  # how much more of a recording another reading of its beat must play in time to be kept
MIXED_VALUES = 0.1  # note values per bar mixing thirds and quarters of a beat, from which a steady
#                     recording's beat is looked at again
TIDIER = 0.6  # the beat moved onto the notes is kept if it leaves at most this share of those values ...
GIVEN_UP = 0.03  # ... and plays at most this much less of the recording in time
SLIPPED = 0.04  # seconds by which a bar must have moved to get a speed of its own
# How loud the notes count when a score is matched with its source (``fit_of``): the source's, the score's
# melody, and the rest of the score.
SOURCE_LOUD, MELODY_LOUD, OTHER_LOUD = 0.8, 1.0, 0.6
BOTH_HANDS = 0.6  # a written melody part with fewer single-note onsets likely holds the left hand too
DIP, DIP_NOTES, DIP_SPAN = 8, 3, Fraction(2)  # a left-hand dip in a two-handed top line: see drop_strays
GRACE_GAP = (0.03, 0.1)  # seconds between neighbouring notes of an ornament: not struck together, yet quick ...
GRACE_BEATS = Fraction(7, 40)  # ... and under 0.7 of a sixteenth, quicker than the grid can write
GRACE_STEP = 2  # semitones at most between neighbouring notes of an ornament
WRITTEN = (1, 2, 3, 4, 5, 6, 8, 10, 12, 16, 24)  # subdivisions a written score may use
CLEARLY = Fraction(3, 5)  # a beat's notes clearly fit one grid when they miss it by this share of the other's miss
TERNARY = 3  # a performance with this many times more clear triplet beats than sixteenth beats moves in triplets
MAX_BARS = 20_000


class ArrangeError(ValueError):
    """The MIDI file cannot be arranged as asked."""


@dataclass(frozen=True)
class Tone:
    start: Fraction  # beats
    end: Fraction
    pitch: int
    part: int
    graces: tuple[int, ...] = ()  # grace notes struck just before it, in semitones from it
    heard: Fraction | None = field(default=None, compare=False)  # where the source has it, before snapping


@dataclass
class Part:
    number: int  # 1-based, as shown to the user
    track: int
    channel: int
    name: str
    program: int
    tones: list[Tone]
    role: str = ""
    mean_pitch: float = 0.0
    monophony: float = 0.0  # share of onsets with a single note
    coverage: float = 0.0  # share of bars in which it plays

    @property
    def instrument(self) -> str:
        if self.channel == DRUM_CHANNEL:
            return "鼓"
        return FAMILIES[self.program // 8]

    @property
    def unpitched(self) -> bool:
        return self.channel == DRUM_CHANNEL or self.program >= FIRST_UNPITCHED_PROGRAM

    @property
    def label(self) -> str:
        return f"第 {self.number} 部分（{self.name or self.instrument}）"

    @property
    def span(self) -> str:
        pitches = [tone.pitch for tone in self.tones]
        return f"{note_name(min(pitches))}–{note_name(max(pitches))}"


@dataclass(frozen=True)
class Change:
    """A note moved off a black key."""
    start: Fraction
    voice: int
    before: int
    after: int


@dataclass
class Arrangement:
    text: str
    parts: list[Part]
    shift: int  # semitones applied to the song, or to its first key when it changes key
    white_share: float  # share of the notes (by weight) on white keys after transposing
    exact: bool  # the file was already on a written grid
    bars: int
    changes: list[Change] = field(default_factory=list)
    folded: int = 0  # melody notes moved by an octave to fit the lyre
    strays: int = 0  # top-line notes handed back to the accompaniment
    chords: list[ChordSpan] = field(default_factory=list)
    timing: Timing | None = None  # set when the beat was found in the notes
    keys: list[KeyRegion] = field(default_factory=list)  # one per key, more than one when the song modulates
    fit: Fit | None = None  # how much of the file the score still plays (see ``fit_of``)


def note_name(pitch: int) -> str:
    return f"{NOTE_NAMES[pitch % 12]}{pitch // 12 - 1}"


# --- Rhythm -----------------------------------------------------------------

def _written(position: Fraction, tolerance: Fraction) -> Fraction | None:
    """The simplest written position within ``tolerance``, if any."""
    for steps in WRITTEN:
        near = Fraction(round(position * steps), steps)
        if abs(near - position) <= tolerance:
            return near
    return None


def _misfit(offsets: list[Fraction], steps: int) -> Fraction:
    return sum((abs(offset - Fraction(round(offset * steps), steps)) for offset in offsets), Fraction(0))


class Grid:
    """Snap beat positions.

    Files exported from notation software already sit on a written grid, so
    their notes are kept where they are, tuplets included.  Recorded
    performances are snapped beat by beat to sixteenths, or to triplets where
    those fit better; in a piece that moves in triplets (12/8, a swing) a beat
    takes triplets unless sixteenths clearly fit better.  Rests always start
    on the coarse grid.
    """

    def __init__(self, onsets: list[Fraction], tick: Fraction):
        self.tick = tick
        written = [_written(onset, tick) for onset in onsets]
        self.exact = bool(onsets) and sum(1 for place in written if place is not None) >= 0.9 * len(onsets)
        # A beat mixing unrelated subdivisions (a flourish placed by hand, a
        # glissando) is free time: all of it goes to the nearest 32nd.  Sixteenth
        # triplets beside 32nds (24 steps) are still written exactly.
        subdivisions: dict[int, int] = defaultdict(lambda: 1)
        for onset, place in zip(onsets, written):
            beat = math.floor(place if place is not None else onset)
            subdivisions[beat] = math.lcm(subdivisions[beat], place.denominator if place is not None else 8)
        self.free = {beat for beat, steps in subdivisions.items() if steps not in WRITTEN or steps > 24}
        by_beat: dict[int, list[Fraction]] = defaultdict(list)
        for onset in onsets:
            beat = math.floor(onset + Fraction(1, 8))
            by_beat[beat].append(onset - beat)
        misfits = {beat: (_misfit(offsets, 3), _misfit(offsets, 4)) for beat, offsets in by_beat.items()}
        threes = sum(1 for three, four in misfits.values() if three < CLEARLY * four)
        fours = sum(1 for three, four in misfits.values() if four < CLEARLY * three)
        if threes > TERNARY * fours:
            # Compound time or a swing: a long-short pair is two thirds and a
            # third of the beat throughout, even where timing slop puts the
            # short note nearer a sixteenth, unless sixteenths clearly fit.
            self.triplets = {beat for beat, (three, four) in misfits.items() if not four < CLEARLY * three}
        else:
            self.triplets = {beat for beat, (three, four) in misfits.items() if three < CLEARLY * four}

    def coarse(self, position: Fraction) -> Fraction:
        beat = math.floor(position + Fraction(1, 8))
        steps = 3 if beat in self.triplets else 4
        return beat + Fraction(round((position - beat) * steps), steps)

    def onset(self, position: Fraction) -> Fraction:
        if self.exact:
            # Fast runs and glissandi written in odd tuplets go to the nearest 32nd.
            written = _written(position, self.tick)
            if written is not None and math.floor(written) not in self.free:
                return written
            return Fraction(round(position * 8), 8)
        return self.coarse(position)

    def end(self, position: Fraction) -> Fraction:
        return self.onset(position)


def _bars(midi: MidiFile, end: Fraction) -> list[tuple[Fraction, Fraction]]:
    """(start, length) of every bar up to ``end``, from the time signatures."""
    lengths: dict[Fraction, Fraction] = {}
    for tick, numerator, denominator in midi.time_signatures:
        lengths[Fraction(tick, midi.ticks_per_beat)] = Fraction(4 * numerator, denominator)
    starts = sorted(lengths)
    bars: list[tuple[Fraction, Fraction]] = []
    position = Fraction(0)
    while position < end:
        if len(bars) >= MAX_BARS:
            raise ArrangeError(f"曲子超过 {MAX_BARS} 小节")
        index = bisect_right(starts, position) - 1
        length = lengths[starts[index]] if index >= 0 else Fraction(4)
        stop = position + length
        if index + 1 < len(starts) and starts[index + 1] < stop:
            stop = starts[index + 1]  # a new time signature cuts this bar short
        bars.append((position, stop - position))
        position = stop
    return bars


class _Clock:
    """Seconds at a beat position, following the MIDI tempo changes."""

    def __init__(self, midi: MidiFile):
        tempos = {Fraction(0): DEFAULT_TEMPO}
        for tick, tempo in midi.tempos:
            tempos[Fraction(tick, midi.ticks_per_beat)] = tempo
        self.beats = sorted(tempos)
        self.tempos = [tempos[beat] for beat in self.beats]
        self.elapsed = [0.0]
        for index in range(1, len(self.beats)):
            span = float(self.beats[index] - self.beats[index - 1])
            self.elapsed.append(self.elapsed[-1] + span * self.tempos[index - 1] / 1e6)

    def seconds(self, beat: Fraction) -> float:
        index = bisect_right(self.beats, beat) - 1
        return self.elapsed[index] + float(beat - self.beats[index]) * self.tempos[index] / 1e6

    def bpm(self, start: Fraction, length: Fraction) -> float:
        """The steady tempo that plays this stretch in the same time."""
        seconds = self.seconds(start + length) - self.seconds(start)
        return min(1000.0, max(1.0, 60.0 * float(length) / seconds)) if seconds > 0 else 120.0


# --- Parts and lines --------------------------------------------------------

def split_parts(midi: MidiFile, grid: Grid, seconds: Callable[[Fraction], float] | None = None) -> list[Part]:
    """The notes of each track and channel, snapped to ``grid``.  Given the
    file's ``seconds`` at a beat (for a recording), quick ornaments become
    grace notes (see ``ornaments``)."""
    played: dict[tuple[int, int], list[Tone]] = defaultdict(list)
    numbers: dict[tuple[int, int], int] = {}
    for key in sorted({(note.track, note.channel) for note in midi.notes}):
        numbers[key] = len(numbers) + 1
    for note in midi.notes:
        key = (note.track, note.channel)
        heard = Fraction(note.start, midi.ticks_per_beat)
        played[key].append(Tone(grid.onset(heard), grid.end(Fraction(note.end, midi.ticks_per_beat)),
                                note.pitch, numbers[key], heard=heard))
    groups: dict[tuple[int, int], dict[tuple[Fraction, int], Tone]] = defaultdict(dict)
    for key, tones in played.items():
        for tone in ornaments(tones, seconds) if seconds else tones:
            known = groups[key].get((tone.start, tone.pitch))
            if known is None or known.end < tone.end:  # the same note twice: keep the longer
                groups[key][(tone.start, tone.pitch)] = tone
    parts = []
    for (track, channel), number in numbers.items():
        name = midi.track_names[track] if track < len(midi.track_names) else ""
        tones = sorted(groups[(track, channel)].values(), key=lambda tone: (tone.start, tone.pitch))
        parts.append(Part(number, track, channel, name, midi.programs.get((track, channel), 0), tones))
    return parts


def ornaments(tones: list[Tone], seconds: Callable[[Fraction], float]) -> list[Tone]:
    """A recording's quick ornaments (a mordent, a trill, a grace note) as grace notes.

    A pianist plays a mordent's three notes some 60 ms apart, quicker than
    the sixteenths the beat is written in.  Snapped to them, two of the three
    land together and make a chord, and the ornament comes out as a slow
    pair of sixteenths, often without the note it decorates.  So a run of
    notes, each a step (one or two semitones) from the one before and
    ``GRACE_GAP`` seconds and under ``GRACE_BEATS`` after it, becomes one
    note: the run's last, struck where its first one is, with the others as
    its grace notes.  Graces sound milliseconds apart, as the hand plays
    them, at any tempo.

    A run is left as it was when moving its last note to where the run
    starts would put that note under a higher one struck there, while
    nothing higher is struck where it was: it would leave the melody.  (A
    quick run heard as a chord, G E D together, then E on the beat: the E is
    the tune's, not an ornament of the chord.)
    """
    ordered = sorted(tones, key=lambda tone: (tone.heard, tone.pitch))
    times = [seconds(tone.heard) for tone in ordered]
    struck: dict[Fraction, list[int]] = defaultdict(list)
    for index, tone in enumerate(ordered):
        struck[tone.start].append(index)

    def keeps_its_place(run: list[int]) -> bool:
        def highest(start: Fraction) -> int:
            return max((ordered[index].pitch for index in struck[start] if index not in run), default=-1)
        pitch = ordered[run[-1]].pitch
        return not highest(ordered[run[-1]].start) < pitch < highest(ordered[run[0]].start)

    taken = [False] * len(ordered)
    found: list[Tone] = []
    for first in range(len(ordered)):
        if taken[first]:
            continue
        run = [first]
        while True:
            last, following = run[-1], None
            for index in range(last + 1, len(ordered)):
                gap = times[index] - times[last]
                if gap > GRACE_GAP[1]:
                    break
                step = abs(ordered[index].pitch - ordered[last].pitch)
                if (not taken[index] and gap >= GRACE_GAP[0] and 1 <= step <= GRACE_STEP
                        and ordered[index].heard - ordered[last].heard < GRACE_BEATS
                        and (following is None or step < abs(ordered[following].pitch - ordered[last].pitch))):
                    following = index
            if following is None:
                break
            run.append(following)
        if len(run) > 1 and not keeps_its_place(run):
            run = [first]  # its other notes may still start runs of their own
        for index in run:
            taken[index] = True
        head, main = ordered[run[0]], ordered[run[-1]]
        if len(run) == 1:
            found.append(head)
        else:
            found.append(Tone(head.start, max(main.end, head.start), main.pitch, main.part,
                              tuple(ordered[index].pitch - main.pitch for index in run[:-1]), head.heard))
    return found


def grace_text(main: int, graces: tuple[int, ...], low: int = LOW, high: int = HIGH) -> str:
    """Score text for grace notes (``graces``, in semitones from the main
    note) before a main note on the white key ``main``: "w'e'" before "w".
    A grace on a black key moves to the white key further from the main
    note; one off the lyre, or on the key struck right after it, is left out."""
    pitches: list[int] = []
    following = main
    for offset in reversed(graces):
        pitch = main + offset
        if pitch % 12 not in WHITE:
            pitch += 1 if offset > 0 else -1
        if low <= pitch <= high and pitch != following:
            pitches.append(pitch)
            following = pitch
    return "".join(KEY_OF[pitch] + "'" for pitch in reversed(pitches))


def _describe(parts: list[Part], bars: list[tuple[Fraction, Fraction]]) -> None:
    starts = [start for start, _ in bars]
    for part in parts:
        part.mean_pitch = sum(tone.pitch for tone in part.tones) / len(part.tones)
        onsets = Counter(tone.start for tone in part.tones)
        part.monophony = sum(1 for count in onsets.values() if count == 1) / len(onsets)
        played = {bisect_right(starts, tone.start) - 1 for tone in part.tones}
        part.coverage = len(played) / len(bars)


def pick_melody(parts: list[Part]) -> Part:
    """The part most likely to carry the tune: high, one note at a time,
    playing through most of the song, or named like a melody."""
    total = sum(len(part.tones) for part in parts)
    sizeable = [part for part in parts if len(part.tones) >= max(8, 0.05 * total)] or parts
    low = min(part.mean_pitch for part in sizeable)
    high = max(part.mean_pitch for part in sizeable)

    def score(part: Part) -> float:
        height = (part.mean_pitch - low) / (high - low) if high > low else 0.5
        named = 2.0 if MELODY_WORDS.search(part.name) else -2.0 if OTHER_WORDS.search(part.name) else 0.0
        return height + part.monophony + part.coverage + named

    return max(sizeable, key=score)


def outer_line(tones: Iterable[Tone], top: bool, hold: Fraction | None = None) -> list[Tone]:
    """The highest (or lowest) line: at each onset, the outermost note, unless
    a note further out is still sounding from before.  A note that overlaps
    the next one by at most an eighth of a beat is legato, not still sounding.
    With ``hold``, a note counts as sounding for at most that many beats,
    since lengths heard in a recording include the ring of the instrument;
    but over notes at least ``FAR`` semitones further in it sounds for its
    whole length, up to ``FAR_HELD`` beats.  A long melody note thus keeps the
    accompaniment running under it out of the melody, while the tune itself
    can still step down from it."""
    sign = 1 if top else -1
    ordered = sorted(tones, key=lambda tone: (tone.start, -sign * tone.pitch))
    line: list[Tone] = []
    sounding: list[Tone] = []
    index = 0
    while index < len(ordered):
        start = ordered[index].start
        stop = index
        while stop < len(ordered) and ordered[stop].start == start:
            stop += 1
        sounding = [tone for tone in sounding if tone.end > start + LEGATO]
        best = ordered[index]

        def hides(tone: Tone) -> bool:
            beyond = sign * (tone.pitch - best.pitch)
            if hold is None or start - tone.start < hold:
                return beyond > 0
            return beyond >= FAR and start - tone.start < FAR_HELD

        if not any(hides(tone) for tone in sounding):
            line.append(best)
        sounding.extend(ordered[index:stop])
        index = stop
    return line


def drop_strays(line: list[Tone], window: Fraction = Fraction(2), reach: int = 12) -> tuple[list[Tone], list[Tone]]:
    """Split off top-line notes that belong to the left hand.

    In a piano part the top line falls into the left hand whenever the right
    hand pauses.  Such a note lies more than ``reach`` semitones under the
    median of the top line within ``window`` beats either side.  Or it sits
    in a short dip: up to ``DIP_NOTES`` notes, each at least ``DIP`` semitones
    under the notes on both sides of the dip, which are at most ``DIP_SPAN``
    beats apart, as when a staccato tune alternates with left-hand chords.
    Either way the note goes back to the accompaniment.  Dips whose sides are
    all one repeated note are kept: there the tune runs under an upper pedal.
    """
    starts = [tone.start for tone in line]
    runs: list[tuple[int, int]] = []  # first and last index of each dip
    for first in range(1, len(line) - 1):
        if runs and first <= runs[-1][1]:
            continue
        for last in range(first, min(first + DIP_NOTES, len(line) - 1)):
            before, after = line[first - 1], line[last + 1]
            if after.start - before.start > DIP_SPAN:
                break
            floor = min(before.pitch, after.pitch) - DIP
            if all(line[index].pitch <= floor for index in range(first, last + 1)):
                runs.append((first, last))
                break
    dips: set[int] = set()
    for first, last in runs:
        # Dips between one repeated note are a tune under an upper pedal, not a left hand.
        near = [run for run in runs if abs(line[run[0]].start - line[first].start) <= DIP_SPAN]
        sides = {line[run[0] - 1].pitch for run in near} | {line[run[1] + 1].pitch for run in near}
        if len(near) < 2 or len(sides) > 1:
            dips.update(range(first, last + 1))
    kept: list[Tone] = []
    strays: list[Tone] = []
    for index, tone in enumerate(line):
        nearby = sorted(other.pitch for other in
                        line[bisect_left(starts, tone.start - window):bisect_right(starts, tone.start + window)])
        median = nearby[(len(nearby) - 1) // 2]
        (strays if index in dips or tone.pitch < median - reach else kept).append(tone)
    return kept, strays


def fill_silences(melody: list[Tone], spare: list[Tone], bars: list[tuple[Fraction, Fraction]]) -> list[Tone]:
    """The top line of ``spare`` (notes neither melody nor bass) in bars where
    the melody is silent, so a countermelody or the upper accompaniment can
    carry them."""
    starts = [start for start, _ in bars]
    busy: set[int] = set()
    for tone in melody:
        first = bisect_right(starts, tone.start) - 1
        last = bisect_left(starts, tone.end) - 1 if tone.end > tone.start else first
        busy.update(range(first, max(first, last) + 1))
    return outer_line([tone for tone in spare if bisect_right(starts, tone.start) - 1 not in busy], top=True)


# --- Pitch ------------------------------------------------------------------

def _weight(tone: Tone) -> Fraction:
    return min(max(tone.end - tone.start, QUARTER), Fraction(2))


def choose_shift(melody: list[Tone], others: list[Tone]) -> tuple[int, float]:
    """The transposition putting the most weight on white keys.

    Melody notes count three times.  When several shifts fit equally well,
    leave the song where it is if that is one of them.  Otherwise prefer the
    shift that uses F and B least: pentatonic tunes then sit on C, D, E, G
    and A, the way they are written in jianpu.

    The tune as it is comes first, though.  The accompaniment's notes can be
    replaced or left out and the song is still the song; a note of the tune
    moved by a semitone is heard at once, as if the passage were in the wrong
    key.  So when the best transposition leaves notes of the tune on black
    keys, one that keeps every note of it on white keys is taken instead, if
    it puts at most ``WHOLE_TUNE`` less of the weight there.  (半入江风半入云,
    from a piano score: a tune on C D E G A with two B; five semitones down
    its bass B♭ of eight bars became playable and the two B did not.  Someone
    arranging it for the lyre by hand had left it where it was.)
    """
    classes = [Fraction(0)] * 12
    tune = [Fraction(0)] * 12
    for tone in melody:
        classes[tone.pitch % 12] += 3 * _weight(tone)
        tune[tone.pitch % 12] += _weight(tone)
    for tone in others:
        classes[tone.pitch % 12] += _weight(tone)
    total = sum(classes)

    def white(shift: int) -> Fraction:
        return sum((classes[(step - shift) % 12] for step in WHITE), Fraction(0))

    def whole(shift: int) -> bool:
        """Whether every note of the tune lands on a white key."""
        return not any(tune[(step - shift) % 12] for step in range(12) if step not in WHITE)

    def rank(shift: int) -> tuple:
        avoided = classes[(5 - shift) % 12] + classes[(11 - shift) % 12]
        return -white(shift), shift != 0, avoided, abs(shift), -shift

    shift = min(range(-5, 7), key=rank)
    if not whole(shift):
        kept = [other for other in range(-5, 7)
                if whole(other) and white(other) >= white(shift) - WHOLE_TUNE * total]
        if kept:
            shift = min(kept, key=rank)
    return shift, float(white(shift) / total) if total else 1.0


def white_share(melody: list[Tone], others: list[Tone], shift: int) -> float:
    weights = [(tone.pitch, 3 * _weight(tone)) for tone in melody] + [(tone.pitch, _weight(tone)) for tone in others]
    total = sum(weight for _, weight in weights)
    inside = sum(weight for pitch, weight in weights if (pitch + shift) % 12 in WHITE)
    return float(inside / total) if total else 1.0


@dataclass(frozen=True)
class KeyRegion:
    start: Fraction  # the beat where this key begins
    shift: int  # semitones applied from here on
    share: float  # share of its notes (by weight) on white keys after the shift


def key_regions(melody: list[Tone], others: list[Tone], bars: list[tuple[Fraction, Fraction]]) -> list[KeyRegion]:
    """One transposition for each key the song passes through.

    The lyre has only white keys, so a song that changes key part way (G
    major, then B♭ major) needs each part moved on its own.  For every bar
    and transposition, the notes left on black keys are weighed as in
    ``choose_shift`` and counted in average bars.  A Viterbi pass charges
    ``KEY_CHANGE`` for each change of key, so a borrowed chord or a few bars
    leaning towards the dominant stay in the key around them.  A key that
    lasts fewer than ``MIN_KEY_BARS`` bars joins its neighbour too: a ♭VI–
    ♭VII–I ending moved on its own would end the song on the wrong chord.
    Each region then takes its transposition from ``choose_shift``, with the
    same tie-breaks as a song in one key.
    """
    whole, share = choose_shift(melody, others)
    starts = [start for start, _ in bars]

    def bar_of(tone: Tone) -> int:
        return max(bisect_right(starts, tone.start) - 1, 0)

    classes: dict[int, list[Fraction]] = {}
    for tones, factor in ((melody, 3), (others, 1)):
        for tone in tones:
            classes.setdefault(bar_of(tone), [Fraction(0)] * 12)[tone.pitch % 12] += factor * _weight(tone)
    total = sum(sum(weights) for weights in classes.values())
    if len(classes) < 2 or not total:
        return [KeyRegion(starts[0], whole, share)]
    average = total / len(classes)
    shifts = range(-5, 7)

    def cost(bar: int, shift: int) -> float:
        weights = classes.get(bar)
        off = sum(weights[(step - shift) % 12] for step in range(12) if step not in WHITE) if weights else 0
        return float(off / average) + 1e-6 * (shift != whole)  # ties stay in the song's overall key

    best = {shift: cost(0, shift) for shift in shifts}
    steps: list[dict[int, int]] = []
    for bar in range(1, len(bars)):
        leader = min(shifts, key=lambda shift: best[shift])
        came_from = {shift: shift if best[shift] <= best[leader] + KEY_CHANGE else leader for shift in shifts}
        best = {shift: best[came_from[shift]] + KEY_CHANGE * (came_from[shift] != shift) + cost(bar, shift)
                for shift in shifts}
        steps.append(came_from)
    shift = min(shifts, key=lambda candidate: best[candidate])
    path = [shift]
    for came_from in reversed(steps):
        shift = came_from[shift]
        path.append(shift)
    path.reverse()

    runs = _joined([(bar, bar + 1, shift) for bar, shift in enumerate(path)])
    # A short run is a borrowed cadence or an ending, not a new key: it joins the neighbour that fits it better.
    while len(runs) > 1:
        short = min(range(len(runs)), key=lambda index: runs[index][1] - runs[index][0])
        first, end, _ = runs[short]
        if end - first >= MIN_KEY_BARS:
            break
        into = min((index for index in (short - 1, short + 1) if 0 <= index < len(runs)),
                   key=lambda index: sum(cost(bar, runs[index][2]) for bar in range(first, end)))
        runs[into] = (min(runs[into][0], first), max(runs[into][1], end), runs[into][2])
        del runs[short]
        runs = _joined(runs)

    def inside(first: int, end: int) -> tuple[list[Tone], list[Tone]]:
        return ([tone for tone in melody if first <= bar_of(tone) < end],
                [tone for tone in others if first <= bar_of(tone) < end])

    runs = _joined([(first, end, choose_shift(*inside(first, end))[0]) for first, end, _ in runs])
    if len(runs) == 1:
        return [KeyRegion(starts[0], whole, share)]
    return [KeyRegion(starts[first], shift, white_share(*inside(first, end), shift)) for first, end, shift in runs]


def _joined(runs: list[tuple[int, int, int]]) -> list[tuple[int, int, int]]:
    """Neighbouring (first bar, end bar, shift) runs with the same shift, made one."""
    joined: list[tuple[int, int, int]] = []
    for first, end, shift in runs:
        if joined and joined[-1][2] == shift:
            joined[-1] = (joined[-1][0], end, shift)
        else:
            joined.append((first, end, shift))
    return joined


def transposed(tones: list[Tone], keys: list[KeyRegion]) -> list[Tone]:
    """Each tone moved by the transposition of the key it starts in."""
    starts = [key.start for key in keys]
    return [replace(tone, pitch=tone.pitch + keys[max(bisect_right(starts, tone.start) - 1, 0)].shift)
            for tone in tones]


def place_octave(line: list[Tone], preferred: tuple[int, int], allowed: tuple[int, int], centre: int) -> int:
    """The octave shift for a whole line.

    The line moves as one piece so that its shape survives.  Notes in the
    preferred range count most; notes that would have to be folded back by an
    octave count against it.  Ties go to the shift closest to ``centre``.
    """
    if not line:
        return 0
    total = sum(_weight(tone) for tone in line)
    mean = float(sum(tone.pitch * _weight(tone) for tone in line) / total)

    def rank(octave: int) -> tuple:
        score = Fraction(0)
        for tone in line:
            pitch = tone.pitch + octave
            if preferred[0] <= pitch <= preferred[1]:
                score += 2 * _weight(tone)
            elif allowed[0] <= pitch <= allowed[1]:
                score += _weight(tone)
            else:
                score -= 3 * _weight(tone)
        return -score, abs(mean + octave - centre)

    return min((12 * step for step in range(-6, 7)), key=rank)


def melody_octaves(line: list[Tone], bars: list[tuple[Fraction, Fraction]]) -> list[int]:
    """An octave shift for each melody note, chosen bar by bar.

    A bar costs nothing for notes on the middle and high rows, 1 per beat of
    notes on the low row and 3 per beat of notes that would have to be folded
    back.  Changing octave between bars costs ``SWITCH``, so a whole passage
    moves together (an intro doubled an octave higher, say) while a single
    stray note stays where it is.  Ties go to the octave nearest the centre.
    """
    if not line:
        return []
    starts = [start for start, _ in bars]
    octaves = [12 * step for step in range(-6, 7)]
    by_bar: dict[int, list[Tone]] = defaultdict(list)
    for tone in line:
        by_bar[bisect_right(starts, tone.start) - 1].append(tone)
    order = sorted(by_bar)

    def cost(tones: list[Tone], octave: int) -> float:
        total = 0.0
        for tone in tones:
            pitch = tone.pitch + octave
            misplaced = 0 if MIDDLE <= pitch <= HIGH else 1 if LOW <= pitch < MIDDLE else 3
            total += float(_weight(tone)) * (misplaced + 0.001 * abs(pitch - 71.5))
        return total

    best = {octave: cost(by_bar[order[0]], octave) for octave in octaves}
    steps: list[dict[int, int]] = []
    for bar in order[1:]:
        came_from = {octave: min(octaves, key=lambda before: best[before] + SWITCH * (before != octave))
                     for octave in octaves}
        best = {octave: best[came_from[octave]] + SWITCH * (came_from[octave] != octave) + cost(by_bar[bar], octave)
                for octave in octaves}
        steps.append(came_from)
    octave = min(octaves, key=lambda candidate: best[candidate])
    chosen = [octave]
    for came_from in reversed(steps):
        octave = came_from[octave]
        chosen.append(octave)
    per_bar = dict(zip(order, reversed(chosen)))
    return [per_bar[bisect_right(starts, tone.start) - 1] for tone in line]


def _fold(pitch: int, low: int, high: int) -> int:
    while pitch < low:
        pitch += 12
    while pitch > high:
        pitch -= 12
    return pitch


def snap_line(pitches: list[int]) -> list[int]:
    """Move black-key notes to a neighbouring white key.

    Prefer the neighbour that does not repeat the next note, then the one that
    does not repeat the previous note, so the line keeps moving: G♯ before A
    becomes G, B♭ before A becomes B.  Otherwise take the lower neighbour.
    A note struck again at once stays on the key it went to, and the choice
    looks past such repeats: A♯ six times over is one key six times, not two
    keys taking turns.
    """
    snapped: list[int] = []
    for index, pitch in enumerate(pitches):
        if pitch % 12 in WHITE:
            snapped.append(pitch)
            continue
        if index and pitches[index - 1] == pitch:
            snapped.append(snapped[-1])
            continue
        following = next((other for other in pitches[index + 1:] if other != pitch), None)
        previous = snapped[-1] if snapped else None
        snapped.append(min((pitch - 1, pitch + 1),
                           key=lambda option: (option == following, option == previous, option > pitch)))
    return snapped


# --- Harmony ----------------------------------------------------------------

CHORDS = (("C", (0, 4, 7)), ("Dm", (2, 5, 9)), ("Em", (4, 7, 11)), ("F", (5, 9, 0)),
          ("G", (7, 11, 2)), ("Am", (9, 0, 4)), ("Bdim", (11, 2, 5)))  # the triads on the white keys
FAST = 150  # above this tempo the accompaniment moves in quarters instead of eighths
CHORD_NOTES = 3  # keys struck together at most when the source accompaniment is kept
ACCOMPANIMENTS = {"chords": "按和弦重写的分解和弦", "bass": "伴奏的低音线", "keep": "原曲伴奏弹的音"}


@dataclass(frozen=True)
class ChordSpan:
    start: Fraction
    end: Fraction
    chord: int  # index into CHORDS

    @property
    def name(self) -> str:
        return CHORDS[self.chord][0]


def _beats(bars: list[tuple[Fraction, Fraction]]) -> list[tuple[Fraction, Fraction, float]]:
    """(start, end, cost of changing chord there) for every beat."""
    beats = []
    for start, length in bars:
        position = Fraction(0)
        while position < length:
            step = min(Fraction(1), length - position)
            if position == 0:
                change = 0.15  # the downbeat
            elif length >= 4 and position == length / 2:
                change = 0.3  # the middle of a four-beat bar
            else:
                change = 0.6
            beats.append((start + position, start + position + step, change))
            position += step
    return beats


def chord_fit(profile: list[float], bass: list[float], chord: int) -> float:
    """How well a beat's notes (weight per pitch class) match a triad."""
    total = sum(profile)
    if not total:
        return 0.0
    tones = CHORDS[chord][1]
    inside = sum(profile[step] for step in tones) / total
    fit = inside - 0.6 * (1 - inside)
    lowest = sum(bass)
    if lowest:  # a bass on the root makes the chord much more likely; on the third or fifth, a little
        fit += (0.4 * bass[tones[0]] + 0.1 * (bass[tones[1]] + bass[tones[2]])) / lowest
    return fit - 0.15 * (CHORDS[chord][0] == "Bdim")  # rarely a chord of its own


def detect_chords(melody: list[Tone], others: list[Tone], bass: list[Tone],
                  bars: list[tuple[Fraction, Fraction]]) -> list[ChordSpan]:
    """One white-key triad per stretch of the song, found beat by beat.

    Each beat's notes, weighted by how long they sound in it, are compared
    with the seven triads.  Melody notes count half, since the melody carries
    passing notes; the bass favours the chord built on it.  A Viterbi pass
    then settles where the chord changes: cheaply on a downbeat, a little
    more in the middle of a four-beat bar, dearly anywhere else.
    """
    beats = _beats(bars)
    starts = [beat[0] for beat in beats]
    profiles = [[0.0] * 12 for _ in beats]
    lows = [[0.0] * 12 for _ in beats]

    def add(tones: list[Tone], weight: float, into: list[list[float]]) -> None:
        for tone in tones:
            end = tone.end if tone.end > tone.start else tone.start + QUARTER
            index = max(bisect_right(starts, tone.start) - 1, 0)
            while index < len(beats) and beats[index][0] < end:
                overlap = min(end, beats[index][1]) - max(tone.start, beats[index][0])
                if overlap > 0:
                    into[index][tone.pitch % 12] += weight * float(overlap)
                index += 1

    add(melody, 0.5, profiles)
    add(others, 1.0, profiles)
    add(bass, 1.0, lows)
    chords = range(len(CHORDS))
    cost = [-chord_fit(profiles[0], lows[0], chord) for chord in chords]
    steps: list[list[int]] = []
    for index in range(1, len(beats)):
        change = beats[index][2]
        cheapest = min(chords, key=lambda chord: cost[chord])
        came_from = [chord if cost[chord] <= cost[cheapest] + change else cheapest for chord in chords]
        cost = [cost[came_from[chord]] + change * (came_from[chord] != chord)
                - chord_fit(profiles[index], lows[index], chord) for chord in chords]
        steps.append(came_from)
    chord = min(chords, key=lambda candidate: cost[candidate])
    path = [chord]
    for came_from in reversed(steps):
        chord = came_from[chord]
        path.append(chord)
    path.reverse()
    spans: list[ChordSpan] = []
    for (start, end, _), chord in zip(beats, path):
        if spans and spans[-1].chord == chord:
            spans[-1] = ChordSpan(spans[-1].start, end, chord)
        else:
            spans.append(ChordSpan(start, end, chord))
    return spans


def voicing(chord: int) -> list[int]:
    """Root and fifth on the low row, then the next three chord tones above
    them: F is F3 C3 A3 C4 F4, C is C3 G3 C4 E4 G4."""
    tones = CHORDS[chord][1]
    root, fifth = LOW + tones[0], LOW + tones[2]
    upper = [pitch for pitch in range(max(root, fifth) + 1, HIGH + 1) if pitch % 12 in tones]
    return [root, fifth, *upper[:3]]


def mountain(count: int) -> list[int]:
    """Indices into a voicing for ``count`` notes: up from the root and back
    down, 0 1 2 3 4 3 2 1 for a bar of eighths in 4/4, 0 1 2 3 2 1 in 3/4."""
    if count > 8:
        cycle = (0, 1, 2, 3, 4, 3, 2, 1)
        return [cycle[index % 8] for index in range(count)]
    peak = count // 2 + 1
    return list(range(peak)) + list(range(peak - 2, peak - 2 - (count - peak), -1))


def _under(melody: list[tuple[Fraction, int]]):
    """A function placing an accompaniment note at least a minor third under
    the melody note sounding then: an octave lower if it must, or None."""
    starts = [start for start, _ in melody]

    def place(at: Fraction, pitch: int) -> int | None:
        index = bisect_right(starts, at) - 1
        if index < 0 or at - melody[index][0] >= 4:
            return pitch
        ceiling = melody[index][1] - 3
        while pitch > ceiling and pitch - 12 >= LOW:
            pitch -= 12
        return pitch if pitch <= ceiling else None
    return place


def keep_accompaniment(others: list[Tone], melody: list[tuple[Fraction, int]]) -> tuple[
        list[tuple[Fraction, Fraction, str]], list[Change]]:
    """The source accompaniment as it was played, on the low and middle rows.

    For a recording the notes under the tune are what the piano's left hand
    (or the band) really played, so they are kept instead of rewritten.  The
    whole line moves by one octave to sit low, and each note folds into the
    lower two rows and under the melody.  Notes starting together make one
    chord of at most ``CHORD_NOTES`` keys, the lowest and the highest.  Black
    keys are left out of a chord that has white keys, so the harmony thins
    rather than turns into another chord; a black key on its own moves to
    the white key below.
    """
    octave = place_octave(others, (LOW, MIDDLE - 1), (LOW, BASS_HIGH), 55)
    under_melody = _under(melody)
    onsets: dict[Fraction, list[Tone]] = defaultdict(list)
    for tone in others:
        onsets[tone.start].append(tone)
    line: list[tuple[Fraction, Fraction, str]] = []
    changes: list[Change] = []
    for start in sorted(onsets):
        tones = onsets[start]
        end = max(tone.end for tone in tones)
        placed = sorted({_fold(tone.pitch + octave, LOW, BASS_HIGH) for tone in tones})
        white = [pitch for pitch in placed if pitch % 12 in WHITE]
        lone = None if white else placed[0]
        keys = sorted({pitch for pitch in (under_melody(start, pitch) for pitch in white or [lone - 1])
                       if pitch is not None})
        if len(keys) > CHORD_NOTES:
            keys = keys[:1] + keys[1 - CHORD_NOTES:]
        if keys:
            graces = ""
            graced = [tone for tone in tones if tone.graces]
            if graced:  # a grace note before the chord, as the left hand played it
                tone = max(graced, key=lambda tone: tone.pitch)
                main = under_melody(start, _fold(tone.pitch + octave, LOW, BASS_HIGH))
                if main in keys:
                    graces = grace_text(main, tone.graces, LOW, BASS_HIGH)
            line.append((start, end, graces + "".join(KEY_OF[pitch] for pitch in keys)))
            if lone is not None:
                changes.append(Change(start, 1, lone, keys[0]))
    return line, changes


def accompany(spans: list[ChordSpan], bars: list[tuple[Fraction, Fraction]], others: list[Tone],
              melody: list[tuple[Fraction, int]], unit: Fraction) -> list[tuple[Fraction, Fraction, str]]:
    """Broken chords, one note per ``unit``, wherever the source accompaniment plays.

    The pattern restarts at every bar and every chord change.  A note that
    would reach within a minor third of the melody drops an octave, or is left
    out when it cannot.
    """
    covered: list[list[Fraction]] = []
    for start, end in sorted((tone.start, max(tone.end, tone.start + QUARTER)) for tone in others):
        if covered and start <= covered[-1][1]:
            covered[-1][1] = max(covered[-1][1], end)
        else:
            covered.append([start, end])
    covered_starts = [start for start, _ in covered]

    def busy(begin: Fraction, end: Fraction) -> bool:
        index = bisect_left(covered_starts, end) - 1
        return index >= 0 and covered[index][1] > begin

    under_melody = _under(melody)
    line: list[tuple[Fraction, Fraction, str]] = []
    first = 0
    for bar_start, length in bars:
        bar_end = bar_start + length
        while first < len(spans) and spans[first].end <= bar_start:
            first += 1
        index = first
        while index < len(spans) and spans[index].start < bar_end:
            begin, end = max(spans[index].start, bar_start), min(spans[index].end, bar_end)
            voiced = voicing(spans[index].chord)
            for step, which in enumerate(mountain(math.ceil((end - begin) / unit))):
                at = begin + step * unit
                stop = min(at + unit, end)
                pitch = under_melody(at, voiced[which]) if busy(at, stop) else None
                if pitch is not None:
                    line.append((at, stop, KEY_OF[pitch]))
            index += 1
    return line


# --- Writing ----------------------------------------------------------------

def duration_text(length: Fraction) -> str:
    whole, rest = divmod(length, 1)
    text = "-" * int(whole)
    if rest and (rest * 8).denominator == 1:
        for symbol, value in ((".", HALF), ("~", QUARTER), ("*", Fraction(1, 8))):
            if rest >= value:
                text += symbol
                rest -= value
    elif rest:
        text += f"{{{rest.numerator}/{rest.denominator}}}"
    return text


def closing_rest(lengths: list[Fraction], voices: int) -> str:
    """The bar of rest a score ends with: as long as most of its bars (``lengths``), silent in every voice.
    Every score in the library ends with exactly one, the ones written by hand as well."""
    beats = Counter(lengths).most_common(1)[0][0]
    return "|".join(["0" + duration_text(beats)] * voices)


@dataclass(frozen=True)
class _Segment:
    start: Fraction
    end: Fraction
    keys: str  # empty for a rest


def _segments(line: list[tuple[Fraction, Fraction, str]], total: Fraction, grid: Grid) -> list[_Segment]:
    """Cover [0, total) with notes and rests.

    A lyre note cannot be held, so a note simply lasts until the next one.  A
    rest is written where the source falls silent for a beat or more, or for
    at least half a beat and longer than the note before it sounded.
    """
    segments: list[_Segment] = []
    position = Fraction(0)
    for index, (start, end, keys) in enumerate(line):
        following = line[index + 1][0] if index + 1 < len(line) else total
        if start > position:
            segments.append(_Segment(position, start, ""))
        sounding = min(end, following) if end > start else following
        tidy = grid.coarse(sounding)
        if start < tidy < following:
            sounding = tidy
        gap = following - sounding
        if gap >= 1 or (gap >= HALF and gap > sounding - start):
            segments += [_Segment(start, sounding, keys), _Segment(sounding, following, "")]
        else:
            segments.append(_Segment(start, following, keys))
        position = following
    if position < total:
        segments.append(_Segment(position, total, ""))
    return segments


def _bar_text(segments: list[_Segment], cursor: int, begin: Fraction, end: Fraction) -> tuple[str, int]:
    pieces = []
    while cursor < len(segments) and segments[cursor].end <= begin:
        cursor += 1
    index = cursor
    while index < len(segments) and segments[index].start < end:
        segment = segments[index]
        length = duration_text(min(segment.end, end) - max(segment.start, begin))
        if segment.keys and segment.start < begin:
            pieces.append(length)  # a note carried over from the previous bar
        else:
            pieces.append((segment.keys or "0") + length)
        index += 1
    return "".join(pieces), cursor


def speed_lines(bars: list[tuple[Fraction, Fraction]], first: int, clock: _Clock,
                drift: float = DRIFT, alone: frozenset[int] = frozenset()) -> dict[int, float]:
    """Where the score sets its speed: bar index -> BPM, rounded to 0.1.

    The fewest pieces of constant tempo that keep every beat within
    ``drift`` seconds of the source, found greedily: a piece grows bar by
    bar while some tempo still fits all its beats.  A tempo followed beat by beat
    wobbles from bar to bar, so writing each bar's own tempo would jitter,
    and holding one tempo while it wobbles lets the score drift off the
    recording.  A piece keeps the tempo of its first bar when that fits, so
    a file with exact tempo changes gets exactly those.  The bars in
    ``alone`` are pieces by themselves, so that what happens in them is made
    up for there and not somewhere later in the steady music.
    """
    speeds: dict[int, float] = {}
    written_at = clock.seconds(bars[first][0])  # where the score, by its own speeds, starts the piece
    index = first
    while index < len(bars):
        low, high, end = 0.0, math.inf, index
        while end < len(bars):
            if end > index and (index in alone or end in alone):
                break
            fit_low, fit_high = low, high
            bar_start, length = bars[end]
            for step in range(1, math.ceil(length) + 1):  # every beat, and the bar line
                position = bar_start + min(Fraction(step), length)
                beats = float(position - bars[index][0])
                elapsed = clock.seconds(position) - written_at
                fit_low = max(fit_low, 60 * beats / (elapsed + drift))
                if elapsed > drift:
                    fit_high = min(fit_high, 60 * beats / (elapsed - drift))
            if fit_low > fit_high and end > index:
                break
            low, high, end = fit_low, fit_high, end + 1
        beats = sum(float(length) for _, length in bars[index:end])
        whole = 60 * beats / (clock.seconds(bars[end - 1][0] + bars[end - 1][1]) - written_at)
        tempo = round(min(max(whole, low), high), 1)  # the fitting tempo nearest the piece's average
        if low <= round(clock.bpm(*bars[index]), 1) <= high:  # or the first bar's own, when it fits
            tempo = round(clock.bpm(*bars[index]), 1)
        speeds[index] = tempo
        written_at += 60 * beats / tempo
        index = end
    return speeds


def _bpm_text(bpm: float) -> str:
    return f"{bpm:.1f}".rstrip("0").rstrip(".")


def _numbers(parts: list[Part]) -> str:
    return "、".join(str(part.number) for part in parts)


def describe_timing(timing: Timing) -> str:
    if timing.steady and timing.slides:
        pace = f"速度平稳，有 {timing.slides} 处节拍错开，已分段对齐"
    elif timing.steady:
        pace = "速度平稳"
    elif timing.stretches == 1:  # nine tenths or more of it in one tempo
        pace = "速度大体平稳，只在个别地方逐拍跟随"
    elif timing.stretches:
        pace = f"速度分 {timing.stretches} 段各自平稳，段与段之间逐拍跟随"
    else:
        pace = "速度有起伏，逐拍跟随"
    return f"节拍是从音符推断的：约每分钟 {timing.bpm:.0f} 拍（四分音符），{pace}，{timing.signature} 拍"


def key_name(shift: int) -> str:
    """The scale a transposition brings to C major / A minor."""
    tonic = (-shift) % 12
    return f"{TONIC_NAMES[tonic]} 大调 / {MINOR_NAMES[(tonic + 9) % 12]} 小调"


def key_signature(shift: int) -> str:
    """The key signature of the scale a transposition brings to C major, in words."""
    sharps = SHARPS[(-shift) % 12]
    return f"{abs(sharps)} 个{'升' if sharps > 0 else '降'}号" if sharps else "没有升降号"


def key_text(shift: int) -> str:
    """相当于 … : the key, its signature, and how it is moved onto the white keys."""
    moved = f"{moved_text(shift)}移成 C 大调 / A 小调" if shift else "不用移调"
    return f"{key_name(shift)}（{key_signature(shift)}），{moved}"


def moved_text(shift: int) -> str:
    return f"{'升' if shift > 0 else '降'} {abs(shift)} 个半音" if shift else "不移调"


def _header(title: str, parts: list[Part], keys: list[tuple[int, int, KeyRegion]], share: float, signature: str,
            voices: int, accompaniment: str, timing: Timing | None = None) -> list[str]:
    """``keys`` holds (first bar, last bar, key) with bars numbered as written."""
    lines = [f"{ARRANGED}{title}" if title else ARRANGED.rstrip("：")]
    if len(keys) == 1:
        lines.append(f"# 原曲的音阶相当于 {key_text(keys[0][2].shift)}，{share:.0%} 的音落在白键上")
    else:
        lines.append(f"# 原曲中途转调，各段分别移调，{share:.0%} 的音落在白键上")
        lines += [f"# 第 {first}–{last} 小节相当于 {key_text(key.shift)}" for first, last, key in keys]
    roles: dict[str, list[Part]] = defaultdict(list)
    for part in parts:
        roles[part.role].append(part)
    described = []
    for role in ("旋律", "伴奏"):
        if roles[role]:
            described.append(f"{role}：第 {_numbers(roles[role])} 部分")
    unused = [part for part in parts if part.role not in ("旋律", "伴奏")]
    if unused:
        described.append(f"未使用：第 {_numbers(unused)} 部分")
    lines.append("# " + "；".join(described))
    second = ACCOMPANIMENTS[accompaniment]
    layout = f"第 1 声部是旋律，第 2 声部是{second}" if voices > 1 else "只有旋律一个声部"
    lines.append(f"# 拍号 {signature}；{layout}")
    if timing:
        lines.append(f"# {describe_timing(timing)}")
    return lines


# --- How much of the source is left ------------------------------------------

_MOVED = re.compile(r"(升|降) (\d+) 个半音")
_KEY_BARS = re.compile(r"# 第 (\d+)[–-](\d+) 小节相当于")
_REWRITTEN = tuple(f"第 2 声部是{ACCOMPANIMENTS[way]}" for way in ("chords", "bass"))
_KEYS_STATED = ("# 原曲的音阶相当于", "# 原曲中途转调")
_ROLES = re.compile(r"(?:旋律|伴奏)：第 ([\d、]+) 部分")


def _head(text: str) -> list[str]:
    """The comment lines a score opens with."""
    head = []
    for line in text.splitlines():
        if line.strip() and not line.startswith("#"):
            break
        head.append(line)
    return head


def header_shifts(text: str, bars: int) -> list[int] | None:
    """The transposition of each of a score's ``bars``, read back from the header ``_header`` gave it,
    or None when the header does not say.  Bars it does not number (added by hand) take the key before
    them."""
    def shift(line: str) -> int | None:
        found = _MOVED.search(line)
        if found:
            return int(found.group(2)) * (1 if found.group(1) == "升" else -1)
        return 0 if "不用移调" in line else None

    whole: int | None = None
    shifts: list[int | None] = [None] * bars
    for line in _head(text):
        span = _KEY_BARS.match(line)
        if span:
            moved = shift(line)
            if moved is not None:
                for bar in range(int(span.group(1)) - 1, min(bars, int(span.group(2)))):
                    shifts[bar] = moved
        elif whole is None and line.startswith("# 原曲的音阶相当于"):
            whole = shift(line)
    known = [moved for moved in shifts if moved is not None]
    if not known:
        return None if whole is None else [whole] * bars
    last = known[0]
    filled = []
    for moved in shifts:
        last = last if moved is None else moved
        filled.append(last)
    return filled


def sounding(midi: MidiFile, parts: Iterable[int] | None = None) -> list[tuple[float, int, float]]:
    """The file's notes as (seconds, pitch, loudness): those of the parts numbered in ``parts`` (as
    ``split_parts`` numbers them), or of every part but the drums."""
    clock = _Clock(midi)
    numbers = {key: number for number, key
               in enumerate(sorted({(note.track, note.channel) for note in midi.notes}), start=1)}
    wanted = None if parts is None else set(parts)
    return [(clock.seconds(Fraction(note.start, midi.ticks_per_beat)), note.pitch, SOURCE_LOUD)
            for note in midi.notes
            if (note.channel != DRUM_CHANNEL if wanted is None else numbers[(note.track, note.channel)] in wanted)]


def played_back(text: str) -> tuple[list[tuple[float, int, float]], list[float], float] | None:
    """A score's notes as (seconds, pitch, loudness) with every pitch moved back to the key of its
    source, where its bars begin and where it ends, in seconds.  None when its header does not say how
    it was moved: only an arranged score's does."""
    score = parse_score(text)
    tempo = score.tempo_map()
    starts = [tempo.seconds(bar) for bar in score.bars]
    shifts = header_shifts(text, len(starts))
    if shifts is None:
        return None
    notes = []
    for event in score.events:
        at = tempo.seconds(event.start)
        shift = shifts[max(bisect_right(starts, at + 1e-6) - 1, 0)]
        loud = MELODY_LOUD if event.part == 0 else OTHER_LOUD
        for strike in event.strikes:
            notes += [(at + strike.delay_ms / 1000.0, PITCH_OF[key] - shift, loud) for key in strike.keys]
    return notes, starts, tempo.seconds(score.total_beats)


def fit_of(text: str, midi: MidiFile, parts: Iterable[int] | None = None) -> Fit | None:
    """How much of ``midi`` the score arranged from it still plays (see ``lyrebot.fit``), or None when
    the two cannot be compared.  They can when the score keeps the file's own notes, as a recording's
    does: an accompaniment written anew, as broken chords or a bass line, is not meant to match them.
    ``text`` may have been changed by hand since; ``parts`` are the parts of the file it was arranged
    from, every one but the drums if not given."""
    if any(way in line for line in _head(text) for way in _REWRITTEN):
        return None
    try:
        played = played_back(text)
    except ScoreError:
        return None
    return measure(sounding(midi, parts), *played) if played else None


def state_fit(text: str, found: Fit) -> str:
    """``text`` with its match stated in its header, in place of what the header said of it before:
    after the line of the key and those of the keys a song passes through, or where the header ends
    when it names no key."""
    head = len(_head(text))
    lines = [line for index, line in enumerate(text.split("\n")) if index >= head or not line.startswith(FIT_LINE)]
    head = min(head, len(lines))
    at = next((index + 1 for index in range(head) if lines[index].startswith(_KEYS_STATED)), head)
    while at < head and _KEY_BARS.match(lines[at]):
        at += 1
    lines.insert(at, fit_line(found))
    return "\n".join(lines)


def arranged_parts(text: str) -> list[int] | None:
    """The numbers of the parts a score's header says it plays (旋律 and 伴奏), None if it names none."""
    found = [int(number) for line in _head(text) for numbers in _ROLES.findall(line)
             for number in numbers.split("、")]
    return found or None


def judged_again(text: str, midi: MidiFile) -> tuple[str, Fit] | None:
    """An arranged score measured as it is now against the file it was arranged from: the score with
    the match stated in its header, and the match.  None when the two cannot be compared (``fit_of``).
    A score arranged before scores said so gets its line this way, without being arranged again."""
    found = fit_of(text, midi, arranged_parts(text))
    return (state_fit(text, found), found) if found else None


def _judged(midi: MidiFile, result: Arrangement) -> Arrangement:
    """``result`` with its match with the file measured, and stated in its header after the keys."""
    found = fit_of(result.text, midi, [part.number for part in result.parts if part.role in ("旋律", "伴奏")])
    return replace(result, text=state_fit(result.text, found), fit=found) if found else result


# --- The whole arrangement --------------------------------------------------

def needs_beats(midi: MidiFile, grid: Grid) -> bool:
    """Whether the file's own beat means nothing: notes off any written grid,
    no time signature, and at most one tempo, as transcribed MIDI comes."""
    return not grid.exact and not midi.time_signatures and len({tempo for _, tempo in midi.tempos}) <= 1


def _grid(midi: MidiFile) -> Grid:
    onsets = [Fraction(note.start, midi.ticks_per_beat) for note in midi.notes if note.channel != DRUM_CHANNEL]
    return Grid(onsets, Fraction(1, midi.ticks_per_beat))


def arrange(midi: MidiFile, *, title: str = "", melody: Iterable[int] = (), drop: Iterable[int] = (),
            transpose: int | None = None, fill: bool = True, accompaniment: str = "auto",
            beats: str = "auto", meter: int | None = None) -> Arrangement:
    """``accompaniment`` is "chords" (broken chords rewritten from the
    harmony), "bass" (the lowest line of the source accompaniment), "keep"
    (the source accompaniment as played) or "auto": "keep" for a recording,
    whose arrangement should sound like what was recorded, "chords" otherwise.
    ``beats`` is "auto" (find the beat in the notes when the file has none of
    its own), "midi" (always trust the file) or "notes" (always find it);
    ``meter`` fixes the beats per bar."""
    if accompaniment not in ACCOMPANIMENTS and accompaniment != "auto":
        raise ArrangeError(f"未知的伴奏方式 {accompaniment!r}")
    if beats not in ("auto", "midi", "notes"):
        raise ArrangeError(f"未知的节拍来源 {beats!r}")
    if meter is not None and not 1 <= meter <= 12:
        raise ArrangeError("每小节的拍数应在 1 到 12 之间")
    grid = _grid(midi)
    choices = dict(title=title, melody=melody, drop=drop, transpose=transpose, fill=fill,
                   accompaniment=accompaniment)
    if beats == "notes" or (beats == "auto" and needs_beats(midi, grid)):
        # Each reading of the beat is written out, and the score that plays the most notes back when they
        # were played is kept, the first on a tie.  The beat found may be half or twice the music's own.
        # Then its score plays the recording back short, and a beat twice or half as long is read as
        # well.  Only then: a shorter beat always fits a little closer, its grid being finer, without
        # being the beat.
        readings = beat_readings(midi, meter)
        if readings:
            onsets = onset_times(midi)
            bpm = readings[-1][1].bpm
            best: tuple[float, Arrangement] | None = None
            period = chosen = None
            for level in (None, *OTHER_LEVELS):
                if level is not None:
                    if best[0] >= SHORT or not SLOWEST <= bpm / level <= FASTEST:
                        continue
                    period = 60.0 * level / bpm
                    readings = beat_readings(midi, meter, period)
                for reading in readings:
                    scored = _scored(_arrange(*reading, **choices), onsets)
                    if best is None or scored[0] > best[0] + CLOSER:
                        best, chosen = scored, period
            return _judged(midi, _on_the_notes(midi, best, chosen, meter, onsets, choices))
    elif meter:
        midi = replace(midi, time_signatures=((0, meter, 4),))
    return _judged(midi, _arrange(midi, None, **choices))


def beat_readings(midi: MidiFile, meter: int | None = None,
                  period: float | None = None) -> list[tuple[MidiFile, Timing]]:
    """The file rewritten against the beat found in its notes (or the one
    ``period`` seconds long): when its pulse was not taken for one tempo as a
    whole, first in the one tempo its notes keep, if they keep one, and then as
    found.  A pulse followed beat by beat, or fitted in steady stretches and
    followed between them, may be the tracker's doing: a recording that keeps
    one tempo throughout was read at 85.5 in two stretches, with a bar each at
    89.4 and 82.2 between them that it never played.  A real ritardando or
    change of tempo leaves the one tempo, so its notes keep none, or the score
    in one tempo plays them clearly worse than as found."""
    found = find_beats(midi, meter, playback=True, period=period)
    if not found:
        return []
    if not found[1].steady:
        steady = find_beats(midi, meter, playback=True, period=period, one_tempo=True)
        if steady and steady[1].steady:
            return [steady, found]
    return [found]


def _scored(result: Arrangement, onsets: list[float]) -> tuple[float, Arrangement]:
    return played_in_time(result.text, onsets), result


def mixed_values(text: str) -> int:
    """How many note values in the score are neither plain nor thirds of a
    beat, such as {7/12}: a note from a beat of triplets to one of sixteenths."""
    return sum(len(MIXED_VALUE.findall(line.split("#", 1)[0])) for line in text.splitlines())


def _on_the_notes(midi: MidiFile, best: tuple[float, Arrangement], period: float | None, meter: int | None,
                  onsets: list[float], choices: dict) -> Arrangement:
    """The arrangement ``best``, or a tidier one if its beat has slipped off the notes.

    At a fast tempo every note lies within the time that counts as in time
    of any beat of about the right length, so a beat a part of a sixteenth off
    wins as easily as the right one, and shows only in mixed note values.
    """
    in_time, result = best
    mixed = mixed_values(result.text)
    if not result.timing.steady or mixed < MIXED_VALUES * result.bars:
        return result
    found = find_beats(midi, meter, playback=True, period=period, one_tempo=True, slide=True)
    if not found or not found[1].slides:
        return result
    moved_in_time, moved = _scored(_arrange(*found, **choices), onsets)
    if mixed_values(moved.text) <= TIDIER * mixed and moved_in_time >= in_time - GIVEN_UP:
        return moved
    return result


def played_in_time(text: str, onsets: list[float]) -> float:
    """The share of ``onsets`` (seconds) that the score plays within
    ``IN_TIME``, each matched to one onset of the score, with the score's
    start lined up on them as well as it goes.  Grace notes count where
    they sound, just before their note."""
    played = sorted({round(event.at, 4) for event in compile_timeline(parse_score(text)).events if event.down})
    if not onsets or not played:
        return 0.0

    def errors(offset: float, count: int | None = None) -> list[float]:
        found = []
        index = 0
        for onset in onsets[:count]:
            at = onset + offset
            while index < len(played) and played[index] < at - IN_TIME:
                index += 1
            if index < len(played) and played[index] <= at + IN_TIME:
                found.append(played[index] - at)
                index += 1
        return found

    # The offset that lines up the most of the first notes, then refined on all of them.
    offsets = {round(strike - onset, 3) for onset in onsets[:8] for strike in played[:16]}
    offset = max(sorted(offsets), key=lambda candidate: len(errors(candidate, 60)))
    found = errors(offset)
    if found:
        found = errors(offset + sorted(found)[len(found) // 2])
    return len(found) / len(onsets)


def _arrange(midi: MidiFile, timing: Timing | None, *, title: str, melody: Iterable[int],
             drop: Iterable[int], transpose: int | None, fill: bool, accompaniment: str) -> Arrangement:
    """The arrangement of a file whose beat is settled: ``timing`` tells how
    it was found, when it was."""
    grid = _grid(midi)
    clock = _Clock(midi)
    if accompaniment == "auto":
        accompaniment = "keep" if timing else "chords"
    parts = split_parts(midi, grid, clock.seconds if timing else None)
    if not parts:
        raise ArrangeError("MIDI 文件里没有音符")

    wanted, dropped = set(melody), set(drop)
    unknown = sorted((wanted | dropped) - {part.number for part in parts})
    if unknown:
        raise ArrangeError(f"没有第 {'、'.join(map(str, unknown))} 部分；共有 {len(parts)} 个部分")
    if wanted & dropped:
        raise ArrangeError("同一个部分不能既是旋律又不使用")
    for part in parts:
        if part.number in dropped:
            part.role = "未使用"
        elif part.unpitched and part.number not in wanted:
            part.role = "未使用（鼓）" if part.channel == DRUM_CHANNEL else "未使用（打击/音效）"
    usable = [part for part in parts if not part.role]
    if not usable:
        raise ArrangeError("除了鼓和音效以外没有可用的音符")

    end = max(max(tone.end, tone.start + QUARTER) for part in usable for tone in part.tones)
    bars = _bars(midi, end)
    _describe(usable, bars)
    chosen = [part for part in usable if part.number in wanted] or [pick_melody(usable)]
    if timing and not wanted:
        # A transcription's instruments are the model's guesses, and one tune is often heard partly as
        # one and partly as another (林中晨歌's flute, partly as guitar): there, the melody is the top
        # line of every part but the bass.
        chosen += [part for part in usable if part not in chosen and not OTHER_WORDS.search(part.name)]
    for part in usable:
        part.role = "旋律" if part in chosen else "伴奏"

    hold = HELD if timing else None  # a recording's note lengths include the ring
    top = outer_line([tone for part in chosen for tone in part.tones], top=True, hold=hold)
    strays: list[Tone] = []
    # A transcribed piano holds both hands in one part even when they seldom strike together.
    if timing or min(part.monophony for part in chosen) < BOTH_HANDS:
        top, strays = drop_strays(top)
    taken = set(top)
    others = [tone for part in usable for tone in part.tones if tone not in taken]
    bass = outer_line(others, top=False, hold=hold)
    lowest = set(bass)
    borrowed = fill_silences(top, [tone for tone in others if tone not in lowest], bars) if fill else []

    if transpose is None:
        keys = key_regions(top, others, bars)
    else:
        keys = [KeyRegion(bars[0][0], transpose, white_share(top, others, transpose))]
    # From here on every pitch is already moved into C major / A minor.
    top, others, bass, borrowed = (transposed(line, keys) for line in (top, others, bass, borrowed))
    share = keys[0].share if len(keys) == 1 else white_share(top, others, 0)
    octaves = melody_octaves(top, bars)
    borrowed_octave = place_octave(borrowed, (MIDDLE, HIGH), (MIDDLE, HIGH), 72)
    bass_octave = place_octave(bass, (LOW, MIDDLE - 1), (LOW, BASS_HIGH), 55)

    folded = 0
    melody_notes: list[tuple[Tone, int]] = []
    for tone, octave in zip(top, octaves):
        pitch = tone.pitch + octave
        placed = _fold(pitch, LOW, HIGH)
        folded += placed != pitch
        melody_notes.append((tone, placed))
    melody_notes += [(tone, _fold(tone.pitch + borrowed_octave, MIDDLE, HIGH)) for tone in borrowed]
    melody_notes.sort(key=lambda item: item[0].start)
    bass_notes = [(tone, _fold(tone.pitch + bass_octave, LOW, BASS_HIGH)) for tone in bass]

    total = bars[-1][0] + bars[-1][1]
    starts = [start for start, _ in bars]
    spans: list[ChordSpan] = []
    changes: list[Change] = []
    lines = []
    voices = (melody_notes, bass_notes) if accompaniment == "bass" else (melody_notes,)
    for voice, placed in enumerate(voices):
        tones = [tone for tone, _ in placed]
        pitches = [pitch for _, pitch in placed]
        snapped = snap_line(pitches)
        changes += [Change(tone.start, voice, before, after)
                    for tone, before, after in zip(tones, pitches, snapped) if before != after]
        lines.append([(tone.start, tone.end, grace_text(pitch, tone.graces) + KEY_OF[pitch])
                      for tone, pitch in zip(tones, snapped)])
        tune = [(tone.start, pitch) for tone, pitch in zip(tones, snapped)]
        if voice == 0 and accompaniment == "chords":
            spans = detect_chords(top, others, bass, bars)
            unit = Fraction(1) if clock.bpm(Fraction(0), total) > FAST else HALF
            lines.append(accompany(spans, bars, others, tune, unit))
        elif voice == 0 and accompaniment == "keep":
            lent = set(borrowed)  # already playing in the melody
            line, kept_changes = keep_accompaniment([tone for tone in others if tone not in lent], tune)
            lines.append(line)
            changes += kept_changes
    lines = [line for line in lines if line]

    segments = [_segments(line, total, grid) for line in lines]
    first_onset = min(line[0][0] for line in lines)
    first_bar = bisect_right(starts, first_onset) - 1
    remarks: dict[int, list[str]] = defaultdict(list)
    for change in changes:
        voice = "" if change.voice == 0 else "伴奏" if accompaniment == "keep" else "低音"
        remarks[bisect_right(starts, change.start) - 1].append(
            f"{voice}{ACCIDENTALS[change.before % 12]}→{KEY_OF[change.after]}")
    harmony: dict[int, list[str]] = defaultdict(list)
    if accompaniment == "chords" and len(lines) > 1:
        played = {bisect_right(starts, start) - 1 for start, _, _ in lines[-1]}
        for span in spans:
            for index in range(bisect_right(starts, span.start) - 1, bisect_left(starts, span.end)):
                if index in played and (not harmony[index] or harmony[index][-1] != span.name):
                    harmony[index].append(span.name)

    written = len(bars) - first_bar
    key_bars = [max(bisect_right(starts, key.start) - 1 - first_bar, 0) + 1 for key in keys]
    key_spans = [(first, last, key) for first, last, key
                 in zip(key_bars, [bar - 1 for bar in key_bars[1:]] + [written], keys)]
    modulations = {first_bar + first - 1: f"转调到 {key_name(key.shift)}，从这里起{moved_text(key.shift)}"
                   for first, _, key in key_spans[1:]}

    numerator, denominator = 4, 4
    for tick, top_number, bottom_number in midi.time_signatures:
        if tick == 0:
            numerator, denominator = top_number, bottom_number
    text_lines = _header(title, parts, key_spans, share, f"{numerator}/{denominator}",
                         len(lines), accompaniment, timing)
    cursors = [0] * len(segments)
    last_bpm: float | None = None
    alone: frozenset[int] = frozenset()
    if timing and timing.slides:  # the bars where the beat moves are the ones that differ from the tempo
        alone = frozenset(index for index, (begin, length) in enumerate(bars)
                          if abs(clock.seconds(begin + length) - clock.seconds(begin)
                                 - float(length) * 60.0 / timing.bpm) >= SLIPPED)
    speeds = speed_lines(bars, first_bar, clock, alone=alone)
    for index in range(first_bar, len(bars)):
        begin, length = bars[index]
        if index in speeds and speeds[index] != last_bpm:
            text_lines.append(f"speed={_bpm_text(speeds[index])}")
            last_bpm = speeds[index]
        pieces = []
        for voice, voice_segments in enumerate(segments):
            piece, cursors[voice] = _bar_text(voice_segments, cursors[voice], begin, begin + length)
            pieces.append(piece)
        line = "|".join(pieces)
        notes = [modulations[index]] if index in modulations else []
        if harmony.get(index):
            notes.append("和弦 " + " ".join(harmony[index]))
        if remarks.get(index):
            notes.append("改动 " + " ".join(remarks[index]))
        if notes:
            line += "  # " + "；".join(notes)
        text_lines.append(line)
    if not is_rest_bar(text_lines[-1]):
        text_lines.append(closing_rest([length for _, length in bars[first_bar:]], len(segments)))
    text = "\n".join(text_lines) + "\n"
    try:
        parse_score(text)
    except ScoreError as error:  # a bug here, not a problem with the MIDI file
        raise ArrangeError(f"生成的曲谱无法解析：{error}") from error
    return Arrangement(text, parts, keys[0].shift, share, grid.exact, written, changes, folded, len(strays),
                       spans, timing, keys)


# --- Command line -----------------------------------------------------------

def _part_table(parts: list[Part]) -> str:
    rows = ["编号  轨道  通道  音符数  音域       单音  覆盖  乐器      角色      名称"]
    for part in parts:
        stats = (f"{part.monophony:4.0%}  {part.coverage:4.0%}" if part.mean_pitch else "    -     -")
        rows.append(f"{part.number:>4}  {part.track + 1:>4}  {part.channel + 1:>4}  {len(part.tones):>6}  "
                    f"{part.span:<9}  {stats}  {part.instrument:<8}  {part.role or '-':<8}  {part.name}")
    return "\n".join(rows)


def _numbers_argument(text: str | None) -> list[int]:
    if not text:
        return []
    try:
        return [int(item) for item in re.split(r"[,，\s]+", text.strip()) if item]
    except ValueError:
        raise SystemExit(f"部分编号应写成 2 或 2,3，而不是 {text!r}") from None


def save_score(result: Arrangement, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(result.text, encoding="utf-8", newline="\n")


def arrange_file(source: Path, target: Path) -> Arrangement:
    """Arrange a MIDI file with the automatic choices and save the score."""
    result = arrange(load_midi(source), title=source.name)
    save_score(result, target)
    return result


def _free_path(path: Path) -> Path:
    if not path.exists():
        return path
    for number in range(2, 1000):
        candidate = path.with_name(f"{path.stem} ({number}){path.suffix}")
        if not candidate.exists():
            return candidate
    raise ArrangeError(f"{path.name} 的同名文件太多了")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            reconfigure(errors="replace")
    parser = argparse.ArgumentParser(prog="python -m lyrebot.arrange",
                                     description="把 MIDI 文件编配成 LyreBot 曲谱（旋律 + 伴奏两个声部）")
    parser.add_argument("midi", nargs="+", type=Path, help="MIDI 文件，可以一次给多个")
    parser.add_argument("-o", "--output", type=Path, help="曲谱保存位置（只给一个 MIDI 时可用）；默认存进 txt 文件夹")
    parser.add_argument("--list", action="store_true", help="只列出各个部分和自动判断的角色，不生成曲谱")
    parser.add_argument("--melody", help="指定旋律所在的部分编号，可写多个，如 2,3")
    parser.add_argument("--drop", help="不使用的部分编号，如 4,5")
    parser.add_argument("--transpose", type=int, help="手动指定整体移调的半音数，如 -3")
    parser.add_argument("--accompaniment", choices=("auto", *ACCOMPANIMENTS), default="auto",
                        help="第 2 声部怎么写：chords 按和弦重写成分解和弦，bass 用原曲伴奏的低音线，"
                             "keep 保留原曲伴奏弹的音；auto（默认）对从录音转出的 MIDI 用 keep，其余用 chords")
    parser.add_argument("--bass-line", action="store_true", help="同 --accompaniment bass")
    parser.add_argument("--beats", choices=("auto", "midi", "notes"), default="auto",
                        help="节拍从哪来：auto 只在 MIDI 没有拍号和速度信息时（如音频转录的）从音符推断，"
                             "midi 一律用 MIDI 自带的，notes 一律从音符推断")
    parser.add_argument("--meter", type=int, help="指定每小节几拍，如 3 或 4")
    parser.add_argument("--force", action="store_true", help="覆盖同名曲谱，而不是另存为「名字 (2).txt」")
    args = parser.parse_args(argv)
    if args.output and len(args.midi) > 1:
        parser.error("一次给多个 MIDI 文件时不能用 -o")

    failed = 0
    for path in args.midi:
        print(f"== {path.name}")
        try:
            midi = load_midi(path)
            result = arrange(midi, title=path.name, melody=_numbers_argument(args.melody),
                             drop=_numbers_argument(args.drop), transpose=args.transpose,
                             accompaniment="bass" if args.bass_line else args.accompaniment,
                             beats=args.beats, meter=args.meter)
        except (OSError, MidiError, ArrangeError) as error:
            print(f"   无法编配：{error}")
            failed += 1
            continue
        print(_part_table(result.parts))
        if len(result.keys) > 1:
            moved = f"中途转调，分 {len(result.keys)} 段移调（{'、'.join(moved_text(key.shift) for key in result.keys)}）"
        else:
            moved = f"整体{moved_text(result.shift)}"
        print(f"   {moved}，{result.white_share:.0%} 的音落在白键上；"
              f"{'按原谱的拍点' if result.exact else '已按拍子量化'}；共 {result.bars} 小节")
        if result.timing:
            print(f"   {describe_timing(result.timing)}")
        if result.fit:
            print(f"   {fit_line(result.fit)[2:]}")
        if result.changes:
            print(f"   {len(result.changes)} 个黑键音改到了相邻白键，曲谱里对应小节末尾有注释")
        if result.strays:
            print(f"   {result.strays} 个最高音比周围旋律低一个八度以上（多半是左手），交给了伴奏")
        if result.folded:
            print(f"   {result.folded} 个旋律音超出音域，移了八度")
        if args.list:
            continue
        target = args.output or SCORES_DIR / f"{path.stem}.txt"
        if not args.force:
            target = _free_path(target)
        save_score(result, target)
        print(f"   已保存到 {target}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

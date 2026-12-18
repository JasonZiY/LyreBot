from bisect import bisect_right
from pathlib import Path
import threading
import unittest

from lyrebot.keyboard import Keyboard, KeyboardError, SCAN_CODES
from lyrebot.player import play
from lyrebot.score import load_score, parse_score, score_files
from lyrebot.timeline import TAP_MS, KeyEvent, Timeline, compile_timeline

MUSIC = Path(__file__).resolve().parent.parent / "txt"


def presses(text, speed=1.0):
    return [(round(e.at, 6), e.keys) for e in compile_timeline(parse_score(text), speed).events if e.down]


def releases(text):
    return [(round(e.at, 6), e.keys) for e in compile_timeline(parse_score(text)).events if not e.down]


def spans(timeline):
    """Each key's presses as [down, up] in seconds, in order.  A key is never pressed while it is down nor
    let go while it is up, and none is left down."""
    down, found = {}, {}
    for event in timeline.events:
        for key in event.keys:
            if event.down:
                assert key not in down, f"{key} pressed at {event.at} s while it is down"
                down[key] = event.at
            else:
                assert key in down, f"{key} let go at {event.at} s while it is up"
                found.setdefault(key, []).append((down.pop(key), event.at))
    assert not down, f"left down: {sorted(down)}"
    return found


def held(text, speed=1.0):
    """(key, down, up) of every press, in the order the keys go down."""
    found = spans(compile_timeline(parse_score(text), speed))
    return sorted(((key, round(down, 6), round(up, 6)) for key, times in found.items() for down, up in times),
                  key=lambda press: (press[1], press[0]))


class Holds(unittest.TestCase):
    def test_a_key_goes_down_on_the_beat_and_stays_down_for_its_written_length(self):
        self.assertEqual(presses("speed=120\na-s.d."), [(0, ("a",)), (0.5, ("s",)), (0.75, ("d",))])
        self.assertEqual(releases("speed=120\na-s.d."), [(0.5, ("a",)), (0.75, ("s",)), (1.0, ("d",))])
        events = compile_timeline(parse_score("speed=120\na-s.d.")).events
        self.assertEqual([(e.keys, e.down) for e in events][1:3], [(("a",), False), (("s",), True)])  # up, then down
        self.assertEqual(held("speed=60\na-0-s--"), [("a", 0, 1.0), ("s", 2.0, 4.0)])  # a rest lets it go

    def test_a_tie_and_a_note_carried_over_the_bar_line_are_held_through(self):
        self.assertEqual(held("speed=60\na-+-s-"), [("a", 0, 2.0), ("s", 2.0, 3.0)])
        self.assertEqual(held("speed=60\na-|z-\n-|x-"), [("a", 0, 2.0), ("z", 0, 1.0), ("x", 1.0, 2.0)])
        self.assertEqual(held("speed=60\n(d.s.d.)-+-"), [("d", 0, 0.333333), ("s", 0.333333, 0.666667),
                                                         ("d", 0.666667, 2.0)])

    def test_a_key_struck_again_comes_up_a_tap_before(self):
        self.assertEqual(held("speed=60\na-a-"), [("a", 0, 0.965), ("a", 1.0, 2.0)])
        self.assertEqual(held("speed=60\na-a-", speed=2), [("a", 0, 0.465), ("a", 0.5, 1.0)])  # still 35 ms

    def test_fast_repeats_release_halfway(self):
        self.assertEqual(releases("speed=600\na*a*a*"), [(0.00625, ("a",)), (0.01875, ("a",)), (0.0375, ("a",))])
        self.assertEqual(held("speed=120\na*a*s-"), [("a", 0, 0.03125), ("a", 0.0625, 0.125), ("s", 0.125, 0.625)])

    def test_a_note_written_shorter_than_a_tap_is_held_no_longer(self):
        self.assertEqual(held("speed=600\na*s*"), [("a", 0, 0.0125), ("s", 0.0125, 0.025)])

    def test_a_roll_is_held_to_its_end_and_a_grace_note_until_the_next_strike(self):
        self.assertEqual(held("speed=60\n^adg-"), [("a", 0, 1.0), ("d", 0.03, 1.0), ("g", 0.06, 1.0)])
        self.assertEqual(held("speed=60\ne^bfj-"), [("b", 0, 1.0), ("e", 0, 1.0), ("f", 0.03, 1.0), ("j", 0.06, 1.0)])
        self.assertEqual(held("speed=60\ns'a-"), [("s", 0, 0.06), ("a", 0.06, 1.0)])
        self.assertEqual(held("speed=60\nd's'a-"), [("d", 0, 0.06), ("s", 0.06, 0.12), ("a", 0.12, 1.0)])

    def test_a_grace_note_is_never_shorter_than_a_tap_unless_its_key_is_struck_again(self):
        self.assertEqual(held("speed=60\ngrace=20\ns'a-"), [("s", 0, 0.035), ("a", 0.02, 1.0)])
        self.assertEqual(held("speed=60\na'a-"), [("a", 0, 0.03), ("a", 0.06, 1.0)])

    def test_same_key_in_two_parts_is_one_press(self):
        self.assertEqual(presses("speed=60\na-|ad-"), [(0, ("a", "d"))])
        self.assertEqual(held("speed=60\na-0-|a--"), [("a", 0, 2.0)])  # for as long as the longer note

    def test_a_key_struck_again_under_a_longer_note_stays_down_for_that_one(self):
        self.assertEqual(held("speed=60\na----|0-a-0--"), [("a", 0, 0.965), ("a", 1.0, 4.0)])
        self.assertEqual(held("speed=60\na--0--|0-a.0.s--"), [("a", 0, 0.965), ("a", 1.0, 2.0), ("s", 2.0, 4.0)])

    def test_continuation_does_not_press_again(self):
        self.assertEqual(presses("speed=60\na-|z-\n-|x-"), [(0, ("a", "z")), (1, ("x",))])

    def test_speed_factor(self):
        self.assertEqual(presses("speed=60\na-s-", speed=2), [(0, ("a",)), (0.5, ("s",))])

    def test_duration_includes_final_rest(self):
        self.assertAlmostEqual(compile_timeline(parse_score("speed=60\na-0--")).duration, 3)


class OrnamentTiming(unittest.TestCase):
    def test_roll_and_grace_use_milliseconds(self):
        self.assertEqual(presses("speed=60\n^adg-"), [(0, ("a",)), (0.03, ("d",)), (0.06, ("g",))])
        self.assertEqual(presses("speed=30\n^adg-"), [(0, ("a",)), (0.03, ("d",)), (0.06, ("g",))])
        self.assertEqual(presses("speed=60\ns'a-"), [(0, ("s",)), (0.06, ("a",))])

    def test_ornaments_are_squeezed_into_half_a_short_note(self):
        # A 1/8 beat at 120 BPM lasts 62.5 ms, so the 60 ms roll is squeezed to 31.25 ms.
        self.assertEqual(presses("speed=120\n^adg*0-.~*"), [(0, ("a",)), (0.015625, ("d",)), (0.03125, ("g",))])

    def test_triplet_timing(self):
        self.assertEqual(presses("speed=60\n(a.s.d.)-"), [(0, ("a",)), (0.333333, ("s",)), (0.666667, ("d",))])


class FakeKeyboard:
    def __init__(self, clock, stop_at=None, switch_at=None):
        self.clock, self.stop_at, self.switch_at = clock, stop_at, switch_at
        self.sent, self.released = [], 0

    def foreground(self):
        return 2 if self.switch_at is not None and self.clock.now >= self.switch_at else 1

    def stop_pressed(self):
        return self.stop_at is not None and self.clock.now >= self.stop_at

    def send(self, keys, down):
        self.sent.append((round(self.clock.now, 3), keys, down))

    def release_all(self):
        self.released += 1


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += max(seconds, 0.0005)


TIMELINE = Timeline((KeyEvent(0.0, ("a",), True), KeyEvent(0.035, ("a",), False),
                     KeyEvent(1.0, ("s",), True), KeyEvent(1.035, ("s",), False)), 2.0)


class Player(unittest.TestCase):
    def run_with(self, timeline=TIMELINE, start=0.0, **options):
        clock = Clock()
        keyboard = FakeKeyboard(clock, **options)
        reason = play(timeline, keyboard, 1, threading.Event(), clock=clock, sleep=clock.sleep, start=start)
        return reason, keyboard, clock

    def test_start_skips_ahead(self):
        reason, keyboard, clock = self.run_with(start=0.5)
        self.assertEqual(reason, "done")
        self.assertEqual([(at, keys) for at, keys, _ in keyboard.sent], [(0.5, ("s",)), (0.535, ("s",))])
        self.assertAlmostEqual(clock.now, 1.5, places=2)

    def test_start_mid_tap_drops_the_orphan_release(self):
        _, keyboard, _ = self.run_with(start=0.02)
        self.assertEqual([keys for _, keys, _ in keyboard.sent], [("s",), ("s",)])

    def test_starting_inside_held_notes_neither_presses_nor_releases_them(self):
        # a is held for two beats and z for one; from the second beat on only x is played
        timeline = compile_timeline(parse_score("speed=60\na--|z-x-"))
        reason, keyboard, _ = self.run_with(timeline, start=1.0)
        self.assertEqual(reason, "done")
        self.assertEqual(keyboard.sent, [(0.0, ("x",), True), (1.0, ("x",), False)])  # by the clock, begun there

    def test_plays_on_time_and_waits_for_the_end(self):
        reason, keyboard, clock = self.run_with()
        self.assertEqual(reason, "done")
        self.assertEqual([at for at, _, _ in keyboard.sent], [0.0, 0.035, 1.0, 1.035])
        self.assertGreaterEqual(clock.now, 2.0)
        self.assertEqual(keyboard.released, 1)

    def test_each_press_is_heard_once_it_is_sent(self):
        clock = Clock()
        keyboard = FakeKeyboard(clock)
        heard = []
        play(TIMELINE, keyboard, 1, threading.Event(), clock=clock, sleep=clock.sleep,
             on_strike=lambda keys: heard.append((round(clock.now, 3), keys, len(keyboard.sent))))
        self.assertEqual(heard, [(0.0, ("a",), 1), (1.0, ("s",), 3)])  # releases are not heard

    def test_f8_stops(self):
        reason, keyboard, _ = self.run_with(stop_at=0.5)
        self.assertEqual(reason, "stopped")
        self.assertEqual(len(keyboard.sent), 2)
        self.assertEqual(keyboard.released, 1)

    def test_window_switch_stops(self):
        reason, keyboard, _ = self.run_with(switch_at=0.5)
        self.assertEqual(reason, "focus")
        self.assertEqual(keyboard.released, 1)

    def test_a_stall_delays_the_rest_instead_of_rushing(self):
        clock = Clock()
        keyboard = FakeKeyboard(clock)
        original = keyboard.send

        def stalling_send(keys, down):
            original(keys, down)
            if keys == ("a",) and not down:
                clock.now += 1.5  # the computer freezes past the next note
        keyboard.send = stalling_send
        play(TIMELINE, keyboard, 1, threading.Event(), clock=clock, sleep=clock.sleep)
        times = [at for at, _, _ in keyboard.sent]
        self.assertAlmostEqual(times[3] - times[2], 0.035, places=2)  # the s tap keeps its shape

    def test_release_happens_even_after_an_error(self):
        clock = Clock()
        keyboard = FakeKeyboard(clock)
        keyboard.send = lambda keys, down: (_ for _ in ()).throw(KeyboardError("no"))
        with self.assertRaises(KeyboardError):
            play(TIMELINE, keyboard, 1, threading.Event(), clock=clock, sleep=clock.sleep)
        self.assertEqual(keyboard.released, 1)


class FakeUser32:
    def __init__(self, accept=True):
        self.accept, self.batches = accept, []

    def send_input(self, inputs):
        self.batches.append([(item.ki.wScan, item.ki.dwFlags) for item in inputs])
        return len(inputs) if self.accept else 0

    def foreground(self):
        return 7

    def key_held(self, key):
        return key == 0x77


class KeyboardOutput(unittest.TestCase):
    def test_scan_codes_and_release_tracking(self):
        api = FakeUser32()
        keyboard = Keyboard(api)
        keyboard.send(("a", "q"), True)
        keyboard.send(("a",), False)
        keyboard.send(("z",), False)  # never pressed, so not sent
        keyboard.release_all()
        self.assertEqual(api.batches, [[(0x1E, 0x8), (0x10, 0x8)], [(0x1E, 0xA)], [(0x10, 0xA)]])
        self.assertEqual(keyboard.held, set())
        self.assertTrue(keyboard.stop_pressed())

    def test_rejected_input_is_reported(self):
        keyboard = Keyboard(FakeUser32(accept=False))
        with self.assertRaises(KeyboardError):
            keyboard.send(("a",), True)
        keyboard.release_all()
        self.assertEqual(keyboard.held, set())

    def test_all_21_keys_have_distinct_scan_codes(self):
        self.assertEqual(len(set(SCAN_CODES.values())), 21)


class EveryScore(unittest.TestCase):
    def test_every_score_holds_each_key_for_its_note_and_lets_it_up_before_striking_it_again(self):
        tap = TAP_MS / 1000.0
        files = score_files(MUSIC)
        self.assertTrue(files)
        for path in files:
            with self.subTest(path.name):
                score = load_score(path)
                timeline = compile_timeline(score)
                pressed = spans(timeline)  # no key pressed while down, none left down
                tempo = score.tempo_map()
                written = {}  # key -> [(when its note starts, when it ends)], by start
                for event in score.events:
                    for key in event.keys:
                        written.setdefault(key, []).append((tempo.seconds(event.start),
                                                            tempo.seconds(event.start + event.duration)))
                downs = {key: [down for down, _ in times] for key, times in pressed.items()}
                for key, times in pressed.items():
                    starts = [start for start, _ in written[key]]
                    latest, ends = 0.0, []  # the latest end of the notes written on the key so far
                    for _, end in written[key]:
                        latest = max(latest, end)
                        ends.append(latest)
                    for index, (down, up) in enumerate(times):
                        if index + 1 < len(times):  # it comes up a tap before, or half way when struck sooner
                            again = downs[key][index + 1]
                            self.assertGreaterEqual(again - up, min(tap, (again - down) / 2) - 1e-9, (key, down))
                        sounding = ends[bisect_right(starts, down + 1e-9) - 1]
                        self.assertLessEqual(up, max(sounding, down + tap) + 1e-9, (key, down))  # no longer than written
                        self.assertLessEqual(up, timeline.duration + 1e-9, (key, down))
                # A plain note (no roll, no grace notes) is held to its written end, unless struck again first.
                for event in score.events:
                    if len(event.strikes) != 1:
                        continue
                    begin, end = tempo.seconds(event.start), tempo.seconds(event.start + event.duration)
                    for key in event.keys:
                        index = bisect_right(downs[key], begin + 1e-9) - 1
                        down, up = pressed[key][index]
                        self.assertAlmostEqual(down, begin, places=9, msg=(key, begin))
                        again = downs[key][index + 1] if index + 1 < len(downs[key]) else float("inf")
                        self.assertGreaterEqual(up, min(end, again - tap) - 1e-9, (key, begin))


if __name__ == "__main__":
    unittest.main()

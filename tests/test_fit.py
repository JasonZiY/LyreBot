import unittest

from lyrebot import fit
from lyrebot.arrange import arrange, arranged_parts, fit_of, header_shifts, judged_again, state_fit
from lyrebot.fit import DOUBTFUL, FINE, UNFIT, Fit, measure
from lyrebot.midi import parse_midi

try:  # run as part of the tests package, or by unittest discovery from the tests folder
    from .test_arrange import bars_of, song
except ImportError:
    from test_arrange import bars_of, song

TUNE = (60, 62, 64, 65, 67, 69, 71, 72, 72, 71, 69, 67, 65, 64, 62, 60)  # C major, up and down
CHORDS = ((48, 52, 55), (53, 57, 60), (55, 59, 62), (48, 52, 55))  # C F G C


def played(pitches, step=0.4, start=0.0, loud=0.8):
    return [(start + index * step, pitch, loud) for index, pitch in enumerate(pitches)]


def bars(count, length=1.6):
    return [index * length for index in range(count)], count * length


class Measuring(unittest.TestCase):
    def test_the_same_notes_match_wholly(self):
        source = played(TUNE * 2)
        found = measure(source, played(TUNE * 2, loud=1.0), *bars(8))
        self.assertGreater(found.share, 0.99)
        self.assertEqual(len(found.bars), 8)
        self.assertTrue(all(bar > 0.99 for bar in found.bars))
        self.assertEqual((found.percent, found.grade, found.weak), (100, FINE, []))

    def test_a_semitone_off_does_not_match(self):
        source = played(TUNE * 2)
        found = measure(source, played([pitch + 1 for pitch in TUNE * 2]), *bars(8))
        self.assertLess(found.share, 0.3)
        self.assertEqual(found.grade, UNFIT)
        self.assertEqual(found.weak, list(range(1, 9)))

    def test_the_more_notes_are_wrong_the_less_it_matches(self):
        source = played(TUNE * 4)
        shares = []
        for every in (0, 4, 2):  # none, a quarter, half of the notes moved a semitone
            notes = [pitch + (1 if every and index % every == 0 else 0) for index, pitch in enumerate(TUNE * 4)]
            shares.append(measure(source, played(notes), *bars(16)).share)
        self.assertGreater(shares[0], shares[1] + 0.1)
        self.assertGreater(shares[1], shares[2] + 0.1)

    def test_notes_left_out_cost_too(self):
        source = played(TUNE * 4)
        thinned = [note for index, note in enumerate(played(TUNE * 4)) if index % 2]
        self.assertLess(measure(source, thinned, *bars(16)).share, 0.9)

    def test_an_octave_is_not_heard(self):
        source = played(TUNE * 2)
        found = measure(source, played([pitch + 12 for pitch in TUNE * 2]), *bars(8))
        self.assertGreater(found.share, 0.9)

    def test_the_scores_start_is_found_in_the_source(self):
        """A score begins at the bar of its first note; its source, wherever the file does."""
        source = played(TUNE * 2, start=7.3)
        found = measure(source, played(TUNE * 2), *bars(8))
        self.assertGreater(found.share, 0.99)

    def test_a_bar_may_lie_a_little_early_or_late(self):
        """One tempo written for a playing that slows: each bar is still matched with its own notes."""
        source = [(index * 0.4 * (1 + index / 400), pitch, 0.8) for index, pitch in enumerate(TUNE * 2)]
        found = measure(source, played(TUNE * 2), *bars(8))
        self.assertGreater(found.share, 0.9)

    def test_bars_where_the_source_is_silent_are_not_judged(self):
        source = played(TUNE)  # four bars of notes, then nothing
        notes = played(TUNE) + played([61, 63, 66, 68], start=12.8)  # the score plays on, eight bars later
        found = measure(source, notes, *bars(12))
        self.assertTrue(all(bar is None for bar in found.bars[8:]))
        self.assertGreater(found.share, 0.95)  # and they do not count against it

    def test_with_nothing_to_compare_there_is_no_answer(self):
        self.assertIsNone(measure([], played(TUNE), *bars(4)))
        self.assertIsNone(measure(played(TUNE), [], *bars(4)))
        self.assertIsNone(measure(played(TUNE), played(TUNE), [], 6.4))


class Words(unittest.TestCase):
    def test_the_percent_is_rounded_down_and_graded_as_its_share(self):
        self.assertEqual([fit.percent(share) for share in (0.8499, 0.85, 0.809, 0.81, -0.2, 1.2)],
                         [84, 85, 80, 81, 0, 100])
        self.assertEqual([fit.grade(percent) for percent in (54, 80, 81, 84, 85, 99)],
                         [UNFIT, UNFIT, DOUBTFUL, DOUBTFUL, FINE, FINE])

    def test_the_line_says_what_a_low_match_means(self):
        self.assertEqual(fit.line(Fit(0.971)), "# 和原曲的吻合度 97%")
        self.assertEqual(fit.line(Fit(0.824)), "# 和原曲的吻合度 82%：有些地方弹不出原样，听起来可能走样")
        self.assertEqual(fit.line(Fit(0.772)), "# 和原曲的吻合度 77%：不少地方弹不出原样，不太适合用诗琴弹")

    def test_the_line_is_read_back_from_a_scores_header_only(self):
        for share in (0.971, 0.824, 0.772):
            text = f"# 由 MIDI 自动编配：曲子.mid\n# 原曲的音阶相当于 …\n{fit.line(Fit(share))}\nspeed=90\na-s-\n"
            self.assertEqual(fit.read(text), fit.percent(share))
        self.assertIsNone(fit.read("# 由 MIDI 自动编配：曲子.mid\nspeed=90\na-s-\n"))
        self.assertIsNone(fit.read("speed=90\na-s-\n# 和原曲的吻合度 12%\n"))  # (a remark under the bars is not it)
        self.assertIsNone(fit.read(""))


class Arranged(unittest.TestCase):
    def kept(self, tune, chords, **choices):
        """The arrangement of a tune over block chords, the chords kept as they are, as a recording's are."""
        melody = [(beat, beat + 1, pitch) for beat, pitch in enumerate(tune)]
        under = [(bar * 4, bar * 4 + 4, pitch) for bar, chord in enumerate(chords) for pitch in chord]
        return arrange(parse_midi(song((0, melody), (1, under))), accompaniment="keep", **choices)

    def test_a_song_on_the_white_keys_matches_its_file(self):
        result = self.kept(TUNE, CHORDS)
        self.assertGreaterEqual(result.fit.percent, 95)
        self.assertEqual(result.fit.grade, FINE)
        lines = result.text.splitlines()
        self.assertTrue(lines[1].startswith("# 原曲的音阶相当于 C 大调"))
        self.assertEqual(lines[2], fit.line(result.fit))  # right after the key
        self.assertEqual(fit.read(result.text), result.fit.percent)
        self.assertEqual(len(result.fit.bars), len(bars_of(result.text)))

    def test_a_song_moved_to_the_white_keys_is_compared_in_its_own_key(self):
        result = self.kept([pitch + 3 for pitch in TUNE], [[pitch + 3 for pitch in chord] for chord in CHORDS])
        self.assertEqual(result.shift, -3)  # E♭ major
        self.assertGreaterEqual(result.fit.percent, 95)

    def test_a_song_full_of_accidentals_does_not(self):
        chromatic = [60 + index % 12 for index in range(16)]
        clusters = [[48 + bar, 51 + bar, 54 + bar] for bar in range(4)]
        result = self.kept(chromatic, clusters)
        self.assertLess(result.fit.percent, 80)
        self.assertEqual(result.fit.grade, UNFIT)
        self.assertIn("：不少地方弹不出原样，不太适合用诗琴弹", result.text.splitlines()[2])
        self.assertTrue(result.fit.weak)

    def test_each_key_of_a_song_is_compared_in_its_own(self):
        tune = (0, 2, 4, 5, 7, 9, 11, 12, 12, 11, 9, 7, 5, 4, 2, 0)
        melody = [(beat, beat + 1, (67 if beat < 32 else 70) + tune[beat % 16]) for beat in range(64)]
        result = arrange(parse_midi(song((0, melody))))
        lines = result.text.splitlines()
        self.assertEqual([key.shift for key in result.keys], [5, 2])
        self.assertTrue(lines[2].startswith("# 第 1–8 小节相当于 G 大调") and lines[3].startswith("# 第 9–16 小节"))
        self.assertEqual(lines[4], fit.line(result.fit))  # after the keys
        self.assertGreaterEqual(result.fit.percent, 95)
        self.assertEqual(header_shifts(result.text, 17), [5] * 8 + [2] * 9)  # a bar past the last takes its key

    def test_an_accompaniment_written_anew_is_not_compared(self):
        melody = [(beat, beat + 1, pitch) for beat, pitch in enumerate(TUNE)]
        under = [(bar * 4, bar * 4 + 4, pitch) for bar, chord in enumerate(CHORDS) for pitch in chord]
        for way in ("chords", "bass"):
            result = arrange(parse_midi(song((0, melody), (1, under))), accompaniment=way)
            self.assertIsNone(result.fit)
            self.assertNotIn("吻合度", result.text)

    def test_a_score_changed_by_hand_is_measured_as_it_is_now(self):
        midi = parse_midi(song((0, [(beat, beat + 1, pitch) for beat, pitch in enumerate(TUNE)])))
        result = arrange(midi)
        self.assertGreaterEqual(result.fit.percent, 95)
        up = str.maketrans("asdfghj", "sdfghjq")  # every note of the middle row a step higher
        spoilt = "\n".join(line if line.startswith(("#", "speed=")) else line.translate(up)
                           for line in result.text.splitlines())
        self.assertLess(fit_of(spoilt, midi).share, result.fit.share - 0.3)

    def test_a_score_that_names_no_key_cannot_be_compared(self):
        midi = parse_midi(song((0, [(beat, beat + 1, pitch) for beat, pitch in enumerate(TUNE)])))
        self.assertIsNone(header_shifts("speed=90\na-s-d-f-\n", 1))
        self.assertIsNone(fit_of("speed=90\na-s-d-f-\n", midi))
        self.assertIsNone(fit_of("# 由 MIDI 自动编配：曲子.mid\n这一行读不懂\n", midi))

    def test_a_score_arranged_before_gets_its_line_without_being_arranged_again(self):
        melody = [(beat, beat + 1, pitch) for beat, pitch in enumerate(TUNE)]
        noise = [(beat, beat + 1, 61 + beat % 5 * 2) for beat in range(16)]
        midi = parse_midi(song((0, melody), (1, noise)))
        result = arrange(midi, melody=[1], drop=[2])
        self.assertEqual(arranged_parts(result.text), [1])  # (the part left out is not its source)
        old = "\n".join(line for line in result.text.split("\n") if "吻合度" not in line)
        self.assertNotEqual(old, result.text)
        text, found = judged_again(old, midi)
        self.assertEqual((text, found), (result.text, result.fit))  # as arranging it now would state it
        self.assertEqual(judged_again(text, midi)[0], text)  # and once is enough
        stale = text.replace(fit.line(found), "# 和原曲的吻合度 12%：不少地方弹不出原样，不太适合用诗琴弹")
        self.assertEqual(judged_again(stale, midi)[0], text)  # what it said before is replaced
        self.assertIsNone(judged_again("speed=90\na-s-d-f-\n", midi))  # written by hand: nothing to compare

    def test_the_line_goes_after_the_keys_or_where_the_header_ends(self):
        found = Fit(0.9)
        two = "# 由 MIDI 自动编配：曲子.mid\n# 原曲中途转调，各段分别移调，99% 的音落在白键上\n" \
              "# 第 1–8 小节相当于 G 大调\n# 第 9–16 小节相当于 B♭ 大调\n# 旋律：第 1 部分\nspeed=90\na-s-\n"
        self.assertEqual(state_fit(two, found).split("\n")[4], "# 和原曲的吻合度 90%")
        bare = "# 由 MIDI 自动编配：曲子.mid\n# 手写的说明\nspeed=90\na-s-  # 和原曲的吻合度 1%\n"
        self.assertEqual(state_fit(bare, found).split("\n")[2:4], ["# 和原曲的吻合度 90%", "speed=90"])
        self.assertIn("a-s-  # 和原曲的吻合度 1%", state_fit(bare, found))  # (a remark on a bar is left alone)
        self.assertEqual(state_fit("a-s-\n", found), "# 和原曲的吻合度 90%\na-s-\n")
        self.assertIsNone(arranged_parts(bare))
        self.assertEqual(arranged_parts("# 旋律：第 1、3 部分；伴奏：第 2 部分；未使用：第 4、5 部分\na-\n"), [1, 3, 2])

    def test_only_the_parts_arranged_are_its_source(self):
        """A part left out on purpose is not held against the score."""
        melody = [(beat, beat + 1, pitch) for beat, pitch in enumerate(TUNE)]
        noise = [(beat, beat + 1, 61 + beat % 5 * 2) for beat in range(16)]  # C♯ D♯ F G A, over and over
        midi = parse_midi(song((0, melody), (1, noise)))
        result = arrange(midi, melody=[1], drop=[2])
        self.assertGreaterEqual(result.fit.percent, 95)
        self.assertLess(fit_of(result.text, midi).share, result.fit.share - 0.1)  # against every part


if __name__ == "__main__":
    unittest.main()

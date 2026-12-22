import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

import rows  # noqa: E402

# Shared with the web UI's copy of wrap() (frontend/test/rows.test.js).
with open(os.path.join(HERE, "rows_cases.json"), encoding="utf-8") as f:
    CASES = json.load(f)


class GeometryTest(unittest.TestCase):
    def test_short_row_is_on_top(self):
        self.assertEqual(rows.geometry(24, 16), [8, 16])
        self.assertEqual(rows.geometry(40, 16), [8, 16, 16])
        self.assertEqual(rows.geometry(32, 16), [16, 16])

    def test_single_row_and_no_modules(self):
        self.assertEqual(rows.geometry(16, -1), [16])
        self.assertEqual(rows.geometry(4, 16), [4])
        self.assertEqual(rows.geometry(0, 16), [])
        self.assertEqual(rows.geometry(0, -1), [])

    def test_offsets(self):
        for align, offset in (("left", 0), ("center", 4), ("right", 8)):
            self.assertEqual(rows.describe([8, 16], align), [
                {"line": 1, "length": 8, "offset": offset},
                {"line": 2, "length": 16, "offset": 0}])
        self.assertEqual(rows.describe([5, 8], "center")[0]["offset"], 1)


class WrapTest(unittest.TestCase):
    def test_shared_cases(self):
        for case in CASES:
            with self.subTest(case["name"]):
                self.assertEqual(rows.wrap_text(case["text"], case["lengths"]),
                                 (case["rows"], case["fits"]))

    def test_uncuttable_word(self):
        self.assertFalse(rows.wrap("ABCDEFGHIJ", [4, 4, 4], cut_words=False)[1])


class FitTest(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(rows.clean("hi\r\nyou\rall\n\n"), "HI\nYOU\nALL")

    def test_fit_words(self):
        self.assertEqual(rows.fit_words("TAKE THE BINS OUT TONIGHT PLEASE", [8, 16]),
                         "TAKE THE BINS OUT TONIGHT")
        self.assertEqual(rows.fit_words("CONGRATULATIONS", [4]), "CONG")
        self.assertEqual(rows.fit_words("HI", []), "")

    def test_fit_error(self):
        self.assertEqual(rows.fit_error([8, 16]),
                         "Text doesn't fit: the display has rows of 8 and 16 characters, top to bottom.")
        self.assertEqual(rows.fit_error([16]), "Text doesn't fit: there is room for 16 characters.")
        self.assertEqual(rows.fit_error([]), "No modules detected.")

    def test_place(self):
        self.assertEqual(rows.place("HI", [4, 2]), [("HI  ", [False] * 4), ("  ", [False] * 2)])
        self.assertEqual(rows.place("TAKE THE BINS OUT TONIGHT PLEASE", [8, 16])[1][0], "BINS OUT TONIGHT")


L = [8, 16]
BASE = [("10:42 AM", [False] * 4 + [True] + [False] * 3), ("SAT, DEC 19 2026", [False] * 16)]


class LayerTest(unittest.TestCase):
    def show(self, lines=None, reminder=None, line=0, lengths=L, base=BASE):
        return rows.compose(lengths, base, lines or {}, reminder, line)

    def test_layers(self):
        self.assertEqual(self.show()[0], "10:42 AMSAT, DEC 19 2026")
        self.assertEqual(self.show({1: "LUNCH"}, "DR APPT 10AM", 2)[0], "LUNCH   DR APPT 10AM    ")
        self.assertEqual(self.show({2: "LUNCH"}, "DR APPT 10AM", 2)[0], "10:42 AMDR APPT 10AM    ")
        self.assertEqual(self.show({1: "LUNCH"}, "TAKE THE BINS OUT TONIGHT", 2)[0], "TAKE THEBINS OUT TONIGHT")

    def test_only_visible_minutes_stay_energized(self):
        self.assertTrue(self.show()[1][4])
        self.assertFalse(any(self.show({1: "LUNCH"})[1]))

    def test_rows_that_disappeared(self):
        base = [("10:42 AM", [False] * 8)]
        self.assertEqual(self.show({2: "LUNCH"}, None, 0, [8], base)[0], "10:42 AM")
        self.assertEqual(self.show({}, "PILLS", 2, [8], base)[0], "PILLS   ")

    def test_line_text_never_takes_over_a_single_row(self):
        # Left from when the display had more rows: line 1 would be all of it.
        base = [("10:42 AM", [False] * 8)]
        self.assertEqual(self.show({1: "LUNCH"}, None, 0, [8], base)[0], "10:42 AM")

    def test_reminder_target(self):
        for text, line, lengths, want in (
                ("PILLS", 1, L, 1), ("DR APPT 10AM", 1, L, 0), ("DR APPT 10AM", 2, L, 2),
                ("A\nB", 2, L, 0), ("PILLS", 3, L, 0), ("PILLS", 0, L, 0), ("PILLS", 1, [8], 0)):
            with self.subTest(text=text, line=line, lengths=lengths):
                self.assertEqual(rows.reminder_target(text, line, lengths), want)

    def test_parse_line(self):
        self.assertEqual(rows.parse_line(None, L), (0, None))
        self.assertEqual(rows.parse_line(2, L), (2, None))
        self.assertEqual(rows.parse_line(1, [8]), (0, None))
        for bad in (3, -1, True, "1", 1.5):
            self.assertEqual(rows.parse_line(bad, L), (None, "line must be 0 (full screen) to 2."))

    def test_replaces(self):
        for line, shown, want in ((0, 0, True), (0, 2, True), (2, 2, True), (1, 0, True), (1, 2, False)):
            self.assertEqual(rows.replaces(line, shown), want)


if __name__ == "__main__":
    unittest.main()

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import layout  # noqa: E402

LT = (2026, 9, 23, 14, 5, 0, 2, 266)  # Wed 2026-09-23 14:05


def shown(template, lengths, lt=LT, weather=None):
    parts, fits = layout.split_rows(layout.parse_template(template), lengths)
    return [layout.render(p, lt, weather)[0] for p in parts], fits


class SplitRowsTest(unittest.TestCase):
    def test_enter_and_date(self):
        self.assertEqual(shown("\n{weekday}, {month_name} {day:02} {year}", [8, 16]),
                         (["", "WED, SEP 23 2026"], True))
        self.assertEqual(shown("{hours}:{minutes:02}\n{weekday}", [8, 16]), (["14:05", "WED"], True))

    def test_break_does_not_move_with_the_value(self):
        # Worst case "12:00 PM" is 8 wide, so on 7 + 16 the break is always before AM/PM.
        for hour, text in ((9, "9:05"), (10, "10:05")):
            lt = (2026, 9, 23, hour, 5, 0, 2, 266)
            self.assertEqual(shown("{hours12}:{minutes:02} {ampm}", [7, 16], lt), ([text, "AM"], True))

    def test_missing_data_does_not_move_the_break(self):
        template = "{temperature_c}\xb0C {humidity}"
        self.assertEqual(shown(template, [8, 16]), (["---\xb0C", "---"], True))
        self.assertEqual(shown(template, [8, 16], weather={"temp_c": 5, "humidity": 40}),
                         (["5\xb0C", "40"], True))

    def test_never_splits_a_field_group(self):
        _, fits = layout.split_rows(layout.parse_template("{year}{month:02}{day:02}"), [4, 4])
        self.assertFalse(fits)

    def test_too_long_puts_lines_on_successive_rows(self):
        self.assertEqual(shown("ABCDEFGHIJ\nKL\nMN", [4, 4]), (["ABCDEFGHIJ", "KL"], False))

    def test_minutes_hold_follows_its_row(self):
        parts, _ = layout.split_rows(layout.parse_template("HI\n{minutes:02}"), [8, 16])
        self.assertEqual(layout.render(parts[1], LT, None)[1], [False, True])

    def test_required_width_ignores_enter(self):
        self.assertEqual(layout.required_width(layout.parse_template("AB\nCD")), 4)


class AlignRowTest(unittest.TestCase):
    def test_align_and_cut(self):
        self.assertEqual(layout.align_row("AB", [False, True], 5, "right"),
                         ("   AB", [False, False, False, False, True]))
        self.assertEqual(layout.align_row("AB", [False, True], 5, "center")[0], " AB  ")
        self.assertEqual(layout.align_row("ABCDEF", [True] * 6, 4, "left"), ("ABCD", [True] * 4))



class SpacesAndWidthsTest(unittest.TestCase):
    def test_one_row_keeps_leading_and_trailing_spaces(self):
        # What a one-row display showed before rows were wrapped.
        for align, want in (("left", "  AB CD    "), ("center", "   AB CD   "), ("right", "    AB CD  ")):
            with self.subTest(align=align):
                rows_, fits = layout.split_rows(layout.parse_template("  AB CD  "), [11])
                text = "".join(t[1] for t in rows_[0])
                self.assertTrue(fits)
                self.assertEqual(layout.align_row(text, [False] * len(text), 11, align)[0], want)

    def test_absurd_width_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "at most 120"):
            layout.parse_template("{hours:99999999}")


if __name__ == "__main__":
    unittest.main()

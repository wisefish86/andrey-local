"""Regression tests for duplicate USLT-LRC blocks and true mismatches."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from mutagen.id3 import ID3, SYLT, USLT

sys.path.insert(0, str(Path(__file__).parent / "modules"))
from lyrics_core import canonical_lrc, inspect_file, parse_lrc

LRC = "[00:00.470]intro\n[00:24.690]line one\n[00:30.150]line two"
DUPLICATE = LRC + "; " + LRC


class EmbeddedLyricsTests(unittest.TestCase):
    def make_tags(self, uslt):
        tags = ID3()
        tags.add(SYLT(encoding=3, lang="eng", format=2, type=1, text=[
            ("intro", 470), ("line one", 24690), ("line two", 30150)]))
        tags.add(USLT(encoding=3, lang="eng", text=uslt))
        return tags

    def inspect(self, value):
        with patch("lyrics_core.ID3", return_value=self.make_tags(value)):
            return inspect_file(Path("sample.mp3"))

    def test_exact_duplication_after_semicolon(self):
        self.assertEqual(canonical_lrc(DUPLICATE), parse_lrc(LRC))
        self.assertEqual(self.inspect(DUPLICATE).status, "Совпадает")

    def test_duplicates_with_different_timestamp_format(self):
        self.assertEqual(self.inspect(LRC + "; " + LRC.replace("[00:", "[0:")).status, "Совпадает")

    def test_true_word_difference_is_conflict(self):
        different = LRC.replace("line two", "other words")
        self.assertIsNone(canonical_lrc(LRC + "; " + different))
        self.assertEqual(self.inspect(LRC + "; " + different).status, "Конфликт")

    def test_true_timing_difference_is_conflict(self):
        different = LRC.replace("30.150", "31.150")
        self.assertIsNone(canonical_lrc(LRC + "; " + different))
        self.assertEqual(self.inspect(different).status, "Конфликт")

    def test_normal_lyrics_unchanged(self):
        self.assertEqual(canonical_lrc(LRC), parse_lrc(LRC))
        self.assertEqual(self.inspect(LRC).status, "Совпадает")

    def test_non_timed_uslt_still_conflicts_with_sylt(self):
        self.assertEqual(self.inspect("plain text").status, "Конфликт")


if __name__ == "__main__":
    unittest.main()

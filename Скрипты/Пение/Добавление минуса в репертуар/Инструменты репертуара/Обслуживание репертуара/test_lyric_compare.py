import unittest
from lyric_compare import compare

class LyricCompareTests(unittest.TestCase):
    def test_format_only(self):
        self.assertIsNone(compare("\ufeff[ar:Artist]\r\n[00:02.30] Hello  world\r\n\r\n", "[0:2.300]Hello world\n"))
    def test_offset(self):
        self.assertIsNone(compare("[offset:100]\n[00:01.20]a", "[00:01.300]a"))
    def test_timing(self):
        self.assertEqual(compare("[00:01.00]a","[00:01.01]a")["kind"],"timing")
    def test_text(self):
        self.assertEqual(compare("[00:01]a","[00:01]b")["kind"],"text")
    def test_missing_timing(self):
        self.assertEqual(compare("[00:01]a","a")["kind"],"timing")
    def test_blank_timed_cue(self):
        self.assertEqual(compare("[00:01]a\n[00:02]","[00:01]a")["kind"],"timing")
    def test_unicode(self):
        self.assertIsNone(compare("Cafe\u0301","Café"))

if __name__ == "__main__":
    unittest.main()

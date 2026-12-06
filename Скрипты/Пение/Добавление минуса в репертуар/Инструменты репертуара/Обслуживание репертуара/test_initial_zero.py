import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent/"modules"))
from lyrics_core import parse_lrc, strip_initial_empty_zero, zero_only
class ZeroTests(unittest.TestCase):
    def test_prefix(self):
        for count in (1,2,3):
            old=parse_lrc("[0:00.000]\n"*count+"[00:01.000]Text")
            self.assertTrue(zero_only(old,[(1000,"Text")]))
    def test_preserve(self):
        self.assertEqual(strip_initial_empty_zero([(0,""),(0,"Text"),(0,""),(1,"")]),[(0,"Text"),(0,""),(1,"")])
    def test_empty(self):
        self.assertFalse(zero_only([(0,"")],[]))
    def test_difference(self):
        self.assertFalse(zero_only([(0,""),(1,"Text")],[(2,"Text")]))
if __name__=="__main__": unittest.main()

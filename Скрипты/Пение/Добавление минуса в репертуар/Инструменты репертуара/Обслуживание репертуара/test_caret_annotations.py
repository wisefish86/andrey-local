import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parent/"modules"))
from lyrics_core import caret_only
class CaretTests(unittest.TestCase):
    def test_add(self): self.assertTrue(caret_only([(10,"all")],[(10,"^all")]))
    def test_remove(self): self.assertTrue(caret_only([(10,"^all")],[(10,"all")]))
    def test_word(self): self.assertFalse(caret_only([(10,"all")],[(10,"^ball")]))
    def test_time(self): self.assertFalse(caret_only([(10,"all")],[(11,"^all")]))
    def test_equal(self): self.assertFalse(caret_only([(10,"all")],[(10,"all")]))
if __name__=="__main__": unittest.main()

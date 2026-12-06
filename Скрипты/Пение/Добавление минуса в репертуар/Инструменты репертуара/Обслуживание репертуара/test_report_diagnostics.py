import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent/"modules"))
from report_diagnostics import deduplicate_diagnostics

class DiagnosticsTests(unittest.TestCase):
    def test_error_wins(self):
        report={"issues":[{"file":"a.mp3","reason":"SYLT","stage":"LRC"}],
                "warnings":[{"file":"a.mp3","reason":"SYLT","stage":"audit"},
                            {"file":"b.mp3","reason":"SYLT","stage":"audit"},
                            {"file":"a.mp3","reason":"other","stage":"audit"}]}
        deduplicate_diagnostics(report)
        self.assertEqual(len(report["issues"]),1)
        self.assertEqual(len(report["warnings"]),2)
        self.assertEqual(report["issues"][0]["stages"],["LRC","audit"])
    def test_global_retained(self):
        report={"issues":[],"warnings":[{"reason":"x"},{"reason":"x"}]}
        deduplicate_diagnostics(report)
        self.assertEqual(len(report["warnings"]),2)
    def test_same_level(self):
        report={"issues":[],"warnings":[{"file":"a/b","reason":"x"},{"file":"A\\B","reason":"x"}]}
        deduplicate_diagnostics(report)
        self.assertEqual(len(report["warnings"]),1)
if __name__=="__main__": unittest.main()

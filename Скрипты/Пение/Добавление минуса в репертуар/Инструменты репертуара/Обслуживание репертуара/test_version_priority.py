import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent/"modules"))
import sync_versions as sv
from mutagen.id3 import ID3, TCOM

class VersionPriorityTests(unittest.TestCase):
    def plan(self, values):
        folder=Path("All Of Me (cover) _____ John Legend")
        files=[folder/f"track{i}.mp3" for i in range(len(values))]
        tags={}
        for p, value in zip(files,values):
            t=ID3()
            if value: t.add(TCOM(encoding=3,text=[value]))
            tags[p]=t
        with patch.object(sv,"version_song_folders",return_value=[(folder,files)]), patch.object(sv,"duplicate_title_targets",return_value={str(folder):"в-Other"}), patch.object(sv,"cross_folder_suggestions",return_value=[{"version":{"folder":str(folder)},"possible_originals":[]}]), patch.object(sv,"ID3",side_effect=lambda p:tags[p]):
            return sv.planned_folders(Path("."))[0]
    def test_existing(self):
        self.assertEqual(self.plan(["в-All-Of-Me","в-All-Of-Me"])["status"],"ok")
    def test_missing(self):
        p=self.plan(["в-All-Of-Me",""])
        self.assertEqual(p["target"],"в-All-Of-Me")
        self.assertEqual(len(p["changes"]),1)
    def test_conflict(self):
        self.assertEqual(self.plan(["в-A","в-B"])["status"],"review")
    def test_no_tag(self):
        self.assertEqual(self.plan(["",""])["question"],"К какому оригиналу относится эта версия?")
if __name__=="__main__": unittest.main()

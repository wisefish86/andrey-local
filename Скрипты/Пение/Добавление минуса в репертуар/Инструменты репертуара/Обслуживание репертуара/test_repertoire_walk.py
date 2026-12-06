"""Regression tests for recursive repertoire scanning and exclusions."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

MODULES = Path(__file__).resolve().parent / "modules"
sys.path.insert(0, str(MODULES))
from repertoire_walk import excluded_names, marked_mp3s, walk_repertoire
from sync_versions import version_song_folders, cross_folder_suggestions


class RepertoireWalkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.marker = "֎"
        self.cfg = json.loads((MODULES.parent / "config.json").read_text(encoding="utf-8-sig"))

    def track(self, *parts, name="Song ֎.mp3"):
        folder = self.root.joinpath(*parts)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        path.write_bytes(b"test")
        return path

    def test_nested_song_and_excluded_subtrees(self):
        nested = ("- Тематические", "- Новый год",
                  "Holly Jolly Christmas _____ Michael Buble")
        song = self.track(*nested)
        self.track("- - Добавляю в репертуар", "Draft _____ Artist")
        self.track("- Тематические", "Files", "Private _____ Artist")
        self.track("Additi0ns", "Private _____ Artist")
        self.track("Video", "Video _____ Artist")
        self.track("- Тематические", "- Новый год", "Draft _____ Artist", "+")
        folders = list(version_song_folders(self.root, self.marker))
        self.assertEqual([folder for folder, tracks in folders], [song.parent])
        self.assertEqual(folders[0][1], [song])

    def test_config_exclusions_apply_recursively(self):
        self.track("A", "B", "Song _____ Singer")
        self.track("A", "- - Добавляю в репертуар", "Hidden _____ Singer")
        excluded = excluded_names(self.cfg)
        folders = [folder for folder, _ in walk_repertoire(self.root, excluded)]
        self.assertIn(self.root / "A" / "B" / "Song _____ Singer", folders)
        self.assertNotIn(self.root / "A" / "- - Добавляю в репертуар", folders)

    def test_nested_cross_folder_cover_suggestion(self):
        self.track("- Тематические", "- Новый год",
                   "Snowman _____ Sia")
        self.track("Other", "Snowman (acoustic) _____ Sia")
        self.track("- - Добавляю в репертуар",
                   "Snowman (live) _____ Sia")
        proposals = cross_folder_suggestions(self.root, self.marker)
        self.assertEqual(len(proposals), 1)
        self.assertEqual(proposals[0]["status"], "likely")
        self.assertEqual(Path(proposals[0]["version"]["folder"]).name,
                         "Snowman (acoustic) _____ Sia")

    def test_no_symlink_traversal(self):
        outside = self.root.parent / (self.root.name + "_outside")
        outside.mkdir(exist_ok=True)
        self.addCleanup(lambda: outside.rmdir() if outside.exists() else None)
        link = self.root / "linked"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Directory symlinks are unavailable")
        folders = [folder for folder, _ in walk_repertoire(self.root, excluded_names(self.cfg))]
        self.assertNotIn(link, folders)


if __name__ == "__main__":
    unittest.main()

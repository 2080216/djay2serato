import os
import tempfile
import unittest
from unittest import mock

from djay2serato import gui, serato, shell_menu, sync
from djay2serato.djay import Track


class SummaryTest(unittest.TestCase):
    def test_change_summary(self):
        r = sync.Result(Track("1", "a.mp3"), sync.CHANGE,
                        ["  cue 1: add 0:01.000 #CC0000 ''", "  cue 2: add 0:02.000 #CC8800 ''", "  BPM: (none) -> 128"],
                        {"entries": [], "bpm": 128.0, "key": "Am"},
                        new_cues=[serato.SeratoCue(0, 1000, "#CC0000", ""), serato.SeratoCue(1, 2000, "#CC8800", "")])
        self.assertEqual(gui.summary(r), "2 cues, BPM 128, key Am")

    def test_single_named_cue(self):
        r = sync.Result(Track("1", "a.mp3"), sync.CHANGE, ["  cue 8: add"], {"entries": [], "bpm": None, "key": None},
                        new_cues=[serato.SeratoCue(7, 132979, "#CC00CC", "Pre-Chorus")])
        self.assertEqual(gui.summary(r), 'cue 8 "Pre-Chorus"')

    def test_up_to_date_has_no_summary(self):
        self.assertEqual(gui.summary(sync.Result(Track("1", "a.mp3"), sync.SAME)), "")


class CollectMenuPathsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"TEMP": self.tmp.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_first_launch_gets_all_queued_paths(self):
        qdir = os.path.join(self.tmp.name, "djay2serato")
        os.makedirs(qdir)
        with open(os.path.join(qdir, "selected.txt"), "w", encoding="utf-8") as f:
            f.write("C:\Music\b.mp3\n")          # handed over by another launch
        got = gui.collect_menu_paths(["C:\Music\a.mp3", "C:\Music\b.mp3"], wait=0)
        self.assertEqual(sorted(got), ["C:\Music\a.mp3", "C:\Music\b.mp3"])
        self.assertFalse(os.path.exists(os.path.join(qdir, "selected.lock")))

    def test_later_launch_hands_over_and_exits(self):
        qdir = os.path.join(self.tmp.name, "djay2serato")
        os.makedirs(qdir)
        open(os.path.join(qdir, "selected.lock"), "w").close()   # first window is collecting
        self.assertIsNone(gui.collect_menu_paths(["C:\Music\c.mp3"], wait=0))
        with open(os.path.join(qdir, "selected.txt"), encoding="utf-8") as f:
            self.assertIn("C:\Music\c.mp3", f.read())


class ShellMenuTest(unittest.TestCase):
    def test_keys_cover_supported_types_and_folders(self):
        keys = [k for k, _ in shell_menu._menu_keys()]
        self.assertIn(r"Software\Classes\SystemFileAssociations\.mp3\shell\djay2serato", keys)
        self.assertIn(r"Software\Classes\Directory\shell\djay2serato", keys)

    def test_command_runs_gui_with_clicked_path(self):
        cmd = shell_menu.command()
        self.assertIn("gui.py", cmd)
        self.assertTrue(cmd.endswith('--from-menu "%1"'))


class ThemeTest(unittest.TestCase):
    def test_theme_files_are_bundled(self):
        for name in ("sv.tcl", "LICENSE", "theme/light.tcl", "theme/dark.tcl",
                     "theme/spritesheet_light.png", "theme/spritesheet_dark.png"):
            self.assertTrue(os.path.exists(os.path.join(gui.THEME_DIR, name)), name)

    def test_theme_mode(self):
        self.assertEqual(gui.theme_mode("dark"), "dark")
        self.assertEqual(gui.theme_mode("light"), "light")
        self.assertIn(gui.theme_mode("system"), ("light", "dark"))

    def test_saved_theme_ignores_unknown_values(self):
        with mock.patch.dict(os.environ, {"DJAY2SERATO_THEME": "neon"}):
            self.assertEqual(gui._saved_theme(), "system")
        with mock.patch.dict(os.environ, {"DJAY2SERATO_THEME": "dark"}):
            self.assertEqual(gui._saved_theme(), "dark")


if __name__ == "__main__":
    unittest.main()

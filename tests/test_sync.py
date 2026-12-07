import os
import tempfile
import unittest

from djay2serato import gui, serato, sync, tags
from djay2serato.djay import Cue, Track


def fake_mp3(path):
    with open(path, "wb") as f:          # MPEG frame header + silence, no Xing/Info frame
        f.write(b"\xff\xfb\x90\x00" + b"\x00" * 4000)


class CueNameTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "track.mp3")
        fake_mp3(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_cue_names_are_written_to_the_file(self):
        t = Track("1", self.path, cues=[Cue(0, 1.5, "Intro", "#CC0000"), Cue(7, 132.979, "Pre-Chorus", "#CC00CC")])
        r = sync.analyze(t, sync.Options())
        self.assertEqual(r.status, sync.CHANGE)
        self.assertEqual(gui.summary(r), '2 cues ("Intro", "Pre-Chorus")')
        sync.write_track(self.path, r.write, os.path.join(self.tmp.name, "backups"))
        written = serato.cues(tags.read(self.path).entries)
        self.assertEqual({s: c.name for s, c in written.items()}, {0: "Intro", 7: "Pre-Chorus"})
        self.assertEqual(sync.analyze(t, sync.Options()).status, sync.SAME)

    def test_renamed_cue_in_djay_updates_the_name(self):
        sync.write_track(self.path, sync.analyze(Track("1", self.path, cues=[Cue(0, 1.5, "Old", "#CC0000")]),
                                                 sync.Options()).write, os.path.join(self.tmp.name, "b1"))
        r = sync.analyze(Track("1", self.path, cues=[Cue(0, 1.5, "New name", "#CC0000")]), sync.Options())
        self.assertEqual(gui.summary(r), 'cue 1 "New name"')

    def test_blank_djay_name_keeps_serato_name(self):
        sync.write_track(self.path, sync.analyze(Track("1", self.path, cues=[Cue(0, 1.5, "Serato name", "#CC0000")]),
                                                 sync.Options()).write, os.path.join(self.tmp.name, "b1"))
        unnamed = Track("1", self.path, cues=[Cue(0, 1.5, "", "#CC0000")])
        self.assertEqual(sync.analyze(unnamed, sync.Options()).status, sync.SAME)
        replace = sync.analyze(unnamed, sync.Options(cues="replace"))
        self.assertEqual(replace.new_cues[0].name, "")


if __name__ == "__main__":
    unittest.main()

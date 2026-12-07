import unittest

from djay2serato import serato


class Markers2RoundTripTest(unittest.TestCase):
    def test_build_parse_round_trip(self):
        cue = serato.SeratoCue(slot=2, ms=123456, color="#CC8800", name="Drop")
        entries = [("COLOR", b"\x00\xff\xff\xff"), serato.cue_entry(cue), ("BPMLOCK", b"\x00")]

        content = serato.build_content(entries)
        self.assertTrue(content.startswith(b"\x01\x01"))
        parsed = serato.parse_entries(content)

        self.assertEqual(parsed, entries)
        self.assertEqual(serato.cues(parsed), {2: cue})

    def test_with_cues_keeps_other_entries(self):
        entries = [("COLOR", b"\x00\x11\x22\x33"), ("FLIP", b"\x00abc")]
        new = {0: serato.SeratoCue(0, 1000, "#CC0000", "Intro")}
        out = serato.with_cues(entries, new)
        self.assertIn(("FLIP", b"\x00abc"), out)
        self.assertEqual(serato.cues(out), new)
        round_tripped = serato.parse_entries(serato.build_content(out))
        self.assertEqual(round_tripped, out)


if __name__ == "__main__":
    unittest.main()

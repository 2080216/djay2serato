import os
import plistlib
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib

from djay2serato import beatgrid, djay, serato, sync, tags
from djay2serato.djay import DjayGrid, Track

from test_tags import fake_aiff, fake_flac, fake_wav

# Serato's own BeatGrid tag from a WAV it analysed: one marker at 0.5641 s, 126.01 BPM,
# with no footer byte.
SERATO_WAV_GRID = bytes.fromhex("0100000000013f10695342fc051c")


def drifting_beats(n=400, start=0.4, bpm0=120.0, bpm1=128.0):
    """Beat times whose tempo glides from bpm0 to bpm1."""
    out, t = [], start
    for i in range(n):
        out.append(t)
        t += 60.0 / (bpm0 + (bpm1 - bpm0) * i / n)
    return out


def write_analysis(path, beats, first_downbeat=0, straight=False, bpm=None):
    data = struct.pack(f">{len(beats)}f", *beats)
    info = {"compressedBeats": zlib.compress(data), "firstDownBeatIndex": first_downbeat,
            "timeSignatureIndex": 4, "straightGrid": int(straight),
            "straightBPM": bpm or 60.0 * (len(beats) - 1) / (beats[-1] - beats[0])}
    with open(path, "wb") as f:
        plistlib.dump({"deepBeatTrackerInfo": info, "info": {"Name": "x"}}, f, fmt=plistlib.FMT_BINARY)


def expand(g: serato.BeatGrid, until: float) -> list[float]:
    out = []
    for (p, n), q in zip(g.markers, [m[0] for m in g.markers[1:]] + [g.position]):
        out += [p + (q - p) * k / n for k in range(n)]
    t = g.position
    while t <= until + 1e-6:
        out.append(t)
        t += 60.0 / g.bpm
    return out


class SeratoBeatGridTagTest(unittest.TestCase):
    def test_reads_serato_tag_without_footer(self):
        g = serato.parse_beatgrid(SERATO_WAV_GRID)
        self.assertEqual(g.markers, [])
        self.assertAlmostEqual(g.position, 0.5641, places=4)
        self.assertAlmostEqual(g.bpm, 126.01, places=2)

    def test_round_trip(self):
        g = serato.BeatGrid([(0.5, 16), (8.25, 32)], 23.75, 124.5)
        data = serato.build_beatgrid(g)
        self.assertEqual(data[:6], b"\x01\x00\x00\x00\x00\x03")
        self.assertTrue(serato.same_beatgrid(serato.parse_beatgrid(data), g))
        self.assertEqual(serato.mp4_unwrap_beatgrid(serato.mp4_wrap_beatgrid(data)), data)


class ConvertTest(unittest.TestCase):
    def test_fluid_follows_djay_beats_on_downbeats(self):
        beats = drifting_beats()
        grid = DjayGrid(beats, 2, 4, 124.0)
        g = beatgrid.fluid(grid)
        self.assertGreater(len(g.markers), 1)
        self.assertAlmostEqual(g.first, beats[2], places=5)
        self.assertTrue(all(n % 4 == 0 for _, n in g.markers))       # every marker on a downbeat
        got = expand(g, beats[-1])
        self.assertEqual(len(got), len(beats) - 2)
        self.assertLess(max(abs(a - b) for a, b in zip(got, beats[2:])), beatgrid.TOLERANCE)

    def test_steady_tempo_needs_one_marker(self):
        beats = [0.25 + i * 0.5 for i in range(300)]
        g = beatgrid.fluid(DjayGrid(beats, 0, 4, 120.0))
        self.assertEqual(g.markers, [])
        self.assertAlmostEqual(g.bpm, 120.0, places=3)

    def test_straight_grid_starts_on_djay_downbeat(self):
        beats = [0.3 + i * 0.5 + (0.004 if i % 2 else -0.004) for i in range(200)]
        g = beatgrid.straight(DjayGrid(beats, 3, 4, 120.0), offset=0.05)
        self.assertEqual(g.markers, [])
        self.assertAlmostEqual(g.position, 0.3 + 1.5 + 0.05, places=2)
        self.assertEqual(g.bpm, 120.0)

    def test_load_grid_from_analysis_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            sub = os.path.join(tmp, "42")
            os.makedirs(sub)
            write_analysis(os.path.join(sub, "abc.djayMetadata"), [0.1, 0.6, 1.1, 1.6], 1, bpm=120.0)
            files = djay.analysis_files([tmp])
            self.assertEqual(list(files), ["abc"])
            grid = djay.load_grid(files["abc"])
        self.assertEqual(grid.first_downbeat, 1)
        self.assertEqual(grid.bpm, 120.0)
        self.assertAlmostEqual(grid.beats[3], 1.6, places=5)


def fake_m4a(path):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                    "-t", "1", "-c:a", "aac", path], check=True)


class WriteBeatGridTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.analysis = os.path.join(self.tmp.name, "a.djayMetadata")
        write_analysis(self.analysis, drifting_beats(), 0)

    def tearDown(self):
        self.tmp.cleanup()

    def _check(self, name, make):
        path = os.path.join(self.tmp.name, name)
        make(path)
        t = Track("1", path, bpm=124.0, straight_grid=False, analysis=self.analysis)
        r = sync.analyze(t, sync.Options())
        self.assertEqual(r.status, sync.CHANGE)
        self.assertTrue(any(c.startswith("  beatgrid: (none) -> fluid,") for c in r.changes))
        root = os.path.join(self.tmp.name, "bk-" + name)
        sync.write_track(path, r.write, root)
        got = serato.parse_beatgrid(tags.read(path).beatgrid)
        self.assertTrue(serato.same_beatgrid(got, serato.parse_beatgrid(r.write["beatgrid"])))
        self.assertEqual(sync.analyze(t, sync.Options()).status, sync.SAME)
        self.assertEqual(sync.analyze(t, sync.Options(no_beatgrid=True)).status, sync.SAME)
        sync.restore_tags(root)                                    # undo removes the grid again
        self.assertIsNone(tags.read(path).beatgrid)

    def test_mp3(self):
        self._check("a.mp3", lambda p: open(p, "wb").write(b"\xff\xfb\x90\x00" + b"\x00" * 4000))

    def test_wav(self):
        self._check("a.wav", fake_wav)

    def test_aiff(self):
        self._check("a.aiff", fake_aiff)

    def test_flac(self):
        self._check("a.flac", fake_flac)

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg to make an M4A")
    def test_m4a(self):
        self._check("a.m4a", fake_m4a)

    def test_replaces_serato_grid_and_keeps_cues(self):
        path = os.path.join(self.tmp.name, "s.wav")
        fake_wav(path)
        cue = serato.SeratoCue(0, 1000, "#CC0000", "Intro")
        tags.write(path, serato.with_cues([], {0: cue}), None, None, SERATO_WAV_GRID)
        t = Track("1", path, straight_grid=True, bpm=124.0, analysis=self.analysis)
        r = sync.analyze(t, sync.Options())
        self.assertTrue(any(c.startswith("  beatgrid: 126.01 BPM from 0.564s -> straight, 124.00 BPM from ")
                            for c in r.changes), r.changes)
        sync.write_track(path, r.write, os.path.join(self.tmp.name, "bk"))
        ft = tags.read(path)
        self.assertEqual(serato.cues(ft.entries), {0: cue})
        self.assertEqual(serato.parse_beatgrid(ft.beatgrid).bpm, 124.0)

    def test_hand_edited_grid_is_left_alone(self):
        path = os.path.join(self.tmp.name, "e.wav")
        fake_wav(path)
        t = Track("1", path, straight_grid=False, grid_edited=True, analysis=self.analysis)
        r = sync.analyze(t, sync.Options())
        self.assertEqual(r.status, sync.SAME)
        self.assertIn("edited by hand", r.changes[0])


if __name__ == "__main__":
    unittest.main()

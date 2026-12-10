import os
import struct
import tempfile
import unittest

from djay2serato import serato, sync, tags
from djay2serato.djay import Cue, Track

PCM = bytes(range(256)) * 40


def fake_wav(path, extra_chunks=b""):
    fmt = struct.pack("<HHIIHH", 1, 2, 44100, 44100 * 4, 4, 16)
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt + \
        b"data" + struct.pack("<I", len(PCM)) + PCM + extra_chunks
    with open(path, "wb") as f:
        f.write(b"RIFF" + struct.pack("<I", len(body)) + body)


def fake_aiff(path):
    frames = len(PCM) // 4
    # COMM: channels, frames, bits, 80-bit extended sample rate (44100)
    comm = struct.pack(">hLh", 2, frames, 16) + b"\x40\x0e\xac\x44" + b"\x00" * 6
    ssnd = struct.pack(">LL", 0, 0) + PCM
    body = b"AIFF" + b"COMM" + struct.pack(">L", len(comm)) + comm + \
        b"SSND" + struct.pack(">L", len(ssnd)) + ssnd
    with open(path, "wb") as f:
        f.write(b"FORM" + struct.pack(">L", len(body)) + body)


def fake_flac(path):
    # STREAMINFO (last metadata block): block sizes, frame sizes, 44100 Hz, 2 ch, 16 bit, 0 samples, md5
    info = struct.pack(">HH", 4096, 4096) + b"\x00" * 6 + \
        ((44100 << 44) | (1 << 41) | (15 << 36)).to_bytes(8, "big") + b"\x00" * 16
    with open(path, "wb") as f:
        f.write(b"fLaC" + bytes([0x80]) + len(info).to_bytes(3, "big") + info + PCM)


class ChunkId3Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def _round_trip(self, path):
        self.assertTrue(tags.supported(path))
        self.assertEqual(tags.read(path).entries, [])          # untagged file reads as empty
        cue = serato.SeratoCue(0, 1500, "#CC0000", "Intro")
        tags.write(path, serato.with_cues([], {0: cue}), 128.0, "8A")
        got = tags.read(path)
        self.assertEqual(serato.cues(got.entries), {0: cue})
        self.assertEqual((got.bpm, got.key), ("128", "8A"))
        with open(path, "rb") as f:
            self.assertIn(PCM, f.read())                         # audio untouched

    def test_wav_round_trip(self):
        path = os.path.join(self.tmp.name, "track.wav")
        fake_wav(path)
        self._round_trip(path)

    def test_aiff_round_trip(self):
        for ext in (".aif", ".aiff"):
            path = os.path.join(self.tmp.name, "track" + ext)
            fake_aiff(path)
            self._round_trip(path)

    def test_flac_round_trip(self):
        path = os.path.join(self.tmp.name, "track.flac")
        fake_flac(path)
        self._round_trip(path)
        from mutagen.flac import FLAC
        raw = FLAC(path).tags["SERATO_MARKERS_V2"][0]
        self.assertTrue(serato.mp4_unwrap(raw.encode()).startswith(b"\x01\x01"))   # Serato's encoding

    def test_wav_with_serato_uppercase_id3_chunk(self):
        # Tag already written by Serato in an "ID3 " chunk: read it and update it in place.
        first = os.path.join(self.tmp.name, "first.wav")
        fake_wav(first)
        tags.write(first, serato.with_cues([], {1: serato.SeratoCue(1, 9000, "#00CC00", "Old")}), None, None)
        with open(first, "rb") as f:
            data = f.read()
        i = data.index(b"id3 ")
        path = os.path.join(self.tmp.name, "track.wav")
        with open(path, "wb") as f:
            f.write(data[:i] + b"ID3 " + data[i + 4:])
        self.assertEqual(serato.cues(tags.read(path).entries)[1].name, "Old")

        t = Track("1", path, cues=[Cue(0, 2.0, "Drop", "#CC0000")])
        r = sync.analyze(t, sync.Options())
        self.assertEqual(r.status, sync.CHANGE)
        sync.write_track(path, r.write, os.path.join(self.tmp.name, "backups"))
        with open(path, "rb") as f:
            data = f.read()
        self.assertEqual(data.count(b"ID3 ") + data.count(b"id3 "), 1)   # no second tag chunk
        self.assertEqual({s: c.name for s, c in serato.cues(tags.read(path).entries).items()},
                         {0: "Drop", 1: "Old"})
        self.assertEqual(sync.analyze(t, sync.Options()).status, sync.SAME)

    def test_serato_older_markers_tag_follows_the_cues(self):
        # Serato reads cues 1-5 from "Serato Markers_" first. A file Serato analysed has one;
        # here it holds Serato's own cue 1 at 0:00.580 (bytes from a real Serato WAV).
        from mutagen.id3 import GEOB
        from mutagen.wave import WAVE
        m1 = bytes.fromhex("0205 0000000e") + \
            bytes.fromhex("00 00000444 7f 7f7f7f7f 00 7f7f7f7f7f 06300000 01 00") + \
            bytes.fromhex("7f7f7f7f7f7f7f7f7f7f 00 7f7f7f7f7f 00000000 00 00") * 4 + \
            bytes.fromhex("7f7f7f7f7f7f7f7f7f7f 00 7f7f7f7f7f 00000000 03 00") * 9 + bytes.fromhex("056f7f19")
        self.assertEqual(serato.markers1_cues(m1), {0: (580, "#CC0000")})
        path = os.path.join(self.tmp.name, "track.wav")
        fake_wav(path)
        audio = WAVE(path)
        audio.add_tags()
        audio.tags.add(GEOB(encoding=0, mime="application/octet-stream", desc="Serato Markers_", data=m1))
        audio.save()

        cues = [Cue(0, 1.334, "Intro", "#0000CC"), Cue(5, 130.857, "Post", "#CC00CC")]
        t = Track("1", path, cues=cues)
        r = sync.analyze(t, sync.Options())
        sync.write_track(path, r.write, os.path.join(self.tmp.name, "b1"))
        got = tags.read(path)
        self.assertEqual(serato.markers1_cues(got.markers1), {0: (1334, "#0000CC")})   # slot 6 is Markers2 only
        self.assertEqual(got.markers1[-9 * 22 - 4:], m1[-9 * 22 - 4:])                 # loops and colour kept
        self.assertEqual(sync.analyze(t, sync.Options()).status, sync.SAME)

        # A file written before this fix: Markers2 right, Markers_ stale -> still needs a write.
        audio = WAVE(path)
        audio.tags.getall("GEOB:Serato Markers_")[0].data = m1
        audio.save()
        r = sync.analyze(t, sync.Options())
        self.assertEqual(r.status, sync.CHANGE)
        self.assertEqual(r.changes, [sync.MARKERS1_FIX])
        sync.write_track(path, r.write, os.path.join(self.tmp.name, "b2"))
        self.assertEqual(serato.markers1_cues(tags.read(path).markers1), {0: (1334, "#0000CC")})


if __name__ == "__main__":
    unittest.main()

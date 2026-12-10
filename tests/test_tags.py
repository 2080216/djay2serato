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


class TrackColorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_djay_green_becomes_serato_green_in_both_tags(self):
        from mutagen.id3 import GEOB
        from mutagen.wave import WAVE
        m1 = bytes.fromhex("0205 0000000e") + \
            bytes.fromhex("7f7f7f7f7f7f7f7f7f7f 00 7f7f7f7f7f 00000000 00 00") * 5 + \
            bytes.fromhex("7f7f7f7f7f7f7f7f7f7f 00 7f7f7f7f7f 00000000 03 00") * 9 + bytes.fromhex("077f7f7f")
        path = os.path.join(self.tmp.name, "track.wav")
        fake_wav(path)
        audio = WAVE(path)
        audio.add_tags()
        audio.tags.add(GEOB(encoding=0, mime="application/octet-stream", desc="Serato Markers_", data=m1))
        audio.save()
        self.assertEqual(serato.markers1_track_color(m1), "#FFFFFF")

        t = Track("1", path, color="#99FF99")                      # djay colorIndex 4 (green), no cues
        r = sync.analyze(t, sync.Options())
        self.assertEqual(r.changes, ["  track colour: (none) -> green"])
        sync.write_track(path, r.write, os.path.join(self.tmp.name, "bk"))
        got = tags.read(path)
        self.assertEqual(serato.track_color(got.entries), "#99FF99")
        self.assertEqual(serato.markers1_track_color(got.markers1), "#99FF99")
        self.assertEqual(got.markers1[:-4], m1[:-4])
        self.assertEqual(sync.analyze(t, sync.Options()).status, sync.SAME)
        self.assertEqual(sync.analyze(Track("1", path, color="#FF9999"), sync.Options(no_color=True)).status,
                         sync.SAME)

    def test_colour_with_cues_and_flac(self):
        path = os.path.join(self.tmp.name, "track.flac")
        fake_flac(path)
        t = Track("1", path, cues=[Cue(0, 1.0, "Intro", "#CC0000")], color="#BB99FF")
        r = sync.analyze(t, sync.Options())
        sync.write_track(path, r.write, os.path.join(self.tmp.name, "bk"))
        got = tags.read(path)
        self.assertEqual(serato.track_color(got.entries), "#BB99FF")
        self.assertEqual(serato.cues(got.entries)[0].name, "Intro")

    def test_djay_colour_index(self):
        from djay2serato import djay
        self.assertEqual([n for n, _ in djay.TRACK_COLORS][4], "green")


class TagBackupTest(unittest.TestCase):
    """Default backups keep only the tags; restore_tags undoes a write exactly."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def _check(self, path, make):
        make(path)
        cue = serato.SeratoCue(0, 1000, "#CC0000", "Serato")
        tags.write(path, serato.with_cues([], {0: cue}), 120.0, "1A")          # the file's original tags
        with open(path, "rb") as f:
            before = f.read()
        root = os.path.join(self.tmp.name, "backup-" + os.path.basename(path))
        t = Track("1", path, cues=[Cue(1, 2.0, "Drop", "#00CC00")], bpm=128.0, key="8A")
        r = sync.analyze(t, sync.Options(overwrite_tags=True))
        sync.write_track(path, r.write, root)
        self.assertEqual(os.listdir(root), [sync.TAG_BACKUP])                    # no copy of the audio
        self.assertEqual(set(serato.cues(tags.read(path).entries)), {0, 1})
        self.assertEqual(sync.restore_tags(root), (1, []))
        got = tags.read(path)
        self.assertEqual(serato.cues(got.entries), {0: cue})
        self.assertEqual((got.bpm, got.key), ("120", "1A"))
        with open(path, "rb") as f:
            self.assertEqual(len(f.read()), len(before))

    def test_wav(self):
        self._check(os.path.join(self.tmp.name, "a.wav"), fake_wav)

    def test_aiff(self):
        self._check(os.path.join(self.tmp.name, "a.aiff"), fake_aiff)

    def test_flac(self):
        self._check(os.path.join(self.tmp.name, "a.flac"), fake_flac)

    def test_mp3(self):
        self._check(os.path.join(self.tmp.name, "a.mp3"),
                    lambda p: open(p, "wb").write(b"\xff\xfb\x90\x00" + b"\x00" * 4000))

    def test_restore_removes_tags_the_file_did_not_have(self):
        path = os.path.join(self.tmp.name, "b.wav")
        fake_wav(path)
        root = os.path.join(self.tmp.name, "bk")
        t = Track("1", path, cues=[Cue(0, 2.0, "Drop", "#00CC00")], bpm=128.0, key="8A")
        sync.write_track(path, sync.analyze(t, sync.Options()).write, root)
        sync.restore_tags(root)
        got = tags.read(path)
        self.assertEqual((got.entries, got.bpm, got.key), ([], None, None))

    def test_full_backup_still_copies_the_file(self):
        path = os.path.join(self.tmp.name, "c.wav")
        fake_wav(path)
        root = os.path.join(self.tmp.name, "full")
        t = Track("1", path, cues=[Cue(0, 2.0, "Drop", "#00CC00")])
        dest = sync.write_track(path, sync.analyze(t, sync.Options()).write, root, full_backup=True)
        with open(dest, "rb") as f:
            self.assertIn(PCM, f.read())
        self.assertIn(sync.TAG_BACKUP, os.listdir(root))

    def test_clean_backups_deletes_song_copies_keeps_tags(self):
        backups = os.path.join(self.tmp.name, "backups")
        old = os.path.join(backups, "2026-12-09 200000")
        os.makedirs(os.path.join(old, "C", "Music", "Crate"))
        with open(os.path.join(old, "C", "Music", "Crate", "song.wav"), "wb") as f:
            f.write(b"x" * 1000)
        os.makedirs(os.path.join(backups, "2026-12-09 210000", "C", "empty"))       # left by a failed copy
        path = os.path.join(self.tmp.name, "f.wav")
        fake_wav(path)
        new = os.path.join(backups, "2026-12-09 220000")
        sync.write_track(path, sync.analyze(Track("1", path, cues=[Cue(0, 2.0, "Drop", "#00CC00")]),
                                            sync.Options()).write, new)
        self.assertEqual(sync.backup_copies(backups)[:2], (1, 1000))
        self.assertEqual(sync.clean_backups(backups), (1, 1000))
        self.assertEqual(os.listdir(backups), ["2026-12-09 220000"])
        self.assertEqual(os.listdir(new), [sync.TAG_BACKUP])
        self.assertEqual(sync.backup_copies(backups)[0], 0)

    def test_locked_backup_file_is_retried(self):
        from unittest import mock
        path = os.path.join(self.tmp.name, "g.wav")
        fake_wav(path)
        root = os.path.join(self.tmp.name, "bk")
        real = os.replace
        calls = []

        def flaky(a, b):
            calls.append(a)
            if len(calls) < 3:
                raise PermissionError(5, "Access is denied")
            return real(a, b)
        t = Track("1", path, color="#99FF99")
        with mock.patch.object(sync.os, "replace", side_effect=flaky), mock.patch.object(sync.time, "sleep"):
            sync.write_track(path, sync.analyze(t, sync.Options()).write, root)
        self.assertEqual(len(calls), 3)
        self.assertEqual(os.listdir(root), [sync.TAG_BACKUP])
        with mock.patch.object(sync.os, "replace", side_effect=PermissionError(5, "denied")), \
                mock.patch.object(sync.time, "sleep"):
            sync._save_tag_backup(root, path + "2", {"kind": "id3"})      # falls back to writing in place
        self.assertEqual(len(sync.load_tag_backup(root)), 2)
        self.assertEqual(os.listdir(root), [sync.TAG_BACKUP])

    def test_failed_write_puts_the_file_back(self):
        from unittest import mock
        path = os.path.join(self.tmp.name, "d.wav")
        fake_wav(path)
        t = Track("1", path, cues=[Cue(0, 2.0, "Drop", "#00CC00")])
        w = sync.analyze(t, sync.Options()).write
        with mock.patch.object(sync, "verify", side_effect=RuntimeError("boom")):
            with self.assertRaisesRegex(RuntimeError, "put back"):
                sync.write_track(path, w, os.path.join(self.tmp.name, "bk"))
        self.assertEqual(tags.read(path).entries, [])
        with open(path, "rb") as f:
            self.assertIn(PCM, f.read())

    def test_disk_full_writes_nothing(self):
        from unittest import mock
        path = os.path.join(self.tmp.name, "e.wav")
        fake_wav(path)
        with open(path, "rb") as f:
            before = f.read()
        t = Track("1", path, cues=[Cue(0, 2.0, "Drop", "#00CC00")])
        w = sync.analyze(t, sync.Options())
        full = mock.Mock(free=1024)
        with mock.patch.object(sync.shutil, "disk_usage", return_value=full):
            with self.assertRaisesRegex(OSError, "Not enough disk space"):
                sync.write_track(path, w.write, os.path.join(self.tmp.name, "bk"))
        with open(path, "rb") as f:
            self.assertEqual(f.read(), before)


if __name__ == "__main__":
    unittest.main()

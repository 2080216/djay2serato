"""Read and write the tags Serato uses, in MP3, WAV and AIFF (ID3), MP4/M4A and FLAC files."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from mutagen.aiff import AIFF
from mutagen.flac import FLAC
from mutagen.id3 import GEOB, ID3, TBPM, TKEY, ID3NoHeaderError
from mutagen.mp4 import MP4, AtomDataType, MP4FreeForm
from mutagen.wave import WAVE

from . import serato

MP4_EXT = {".mp4", ".m4a", ".m4v", ".aac", ".alac"}
# WAV and AIFF keep the same ID3 tag as MP3, inside an "id3 " / "ID3 " chunk.
CHUNK_ID3 = {".wav": WAVE, ".wave": WAVE, ".aif": AIFF, ".aiff": AIFF}
SUPPORTED = {".mp3", ".flac"} | MP4_EXT | set(CHUNK_ID3)

_MP4_MARKERS = "----:com.serato.dj:markersv2"
_MP4_KEY = "----:com.apple.iTunes:initialkey"
# FLAC: Vorbis comments; the markers value is encoded like the MP4 atom.
_FLAC_MARKERS, _FLAC_BPM, _FLAC_KEY = "SERATO_MARKERS_V2", "BPM", "INITIALKEY"


@dataclass
class FileTags:
    entries: list = field(default_factory=list)   # Serato Markers2 entries
    bpm: str | None = None
    key: str | None = None
    markers1: bytes | None = None                  # Serato's older "Markers_" tag, if the file has one


def supported(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in SUPPORTED


def read(path: str) -> FileTags:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".mp3" or ext in CHUNK_ID3:
        if ext == ".mp3":
            try:
                t = ID3(path)
            except ID3NoHeaderError:
                return FileTags()
        else:
            t = CHUNK_ID3[ext](path).tags
            if t is None:
                return FileTags()
        geob = t.getall("GEOB:Serato Markers2")
        entries = serato.parse_entries(geob[0].data) if geob else []
        m1 = t.getall("GEOB:Serato Markers_")
        bpm = t.get("TBPM")
        key = t.get("TKEY")
        return FileTags(entries, bpm.text[0] if bpm and bpm.text else None,
                        key.text[0] if key and key.text else None, m1[0].data if m1 else None)
    if ext in MP4_EXT:
        t = MP4(path)
        tags = t.tags or {}
        entries = []
        if _MP4_MARKERS in tags:
            entries = serato.parse_entries(serato.mp4_unwrap(bytes(tags[_MP4_MARKERS][0])))
        bpm = tags.get("tmpo")
        key = tags.get(_MP4_KEY)
        return FileTags(entries, str(bpm[0]) if bpm else None,
                        bytes(key[0]).decode("utf-8", "replace") if key else None)
    if ext == ".flac":
        tags = FLAC(path).tags
        if tags is None:
            return FileTags()
        markers = tags.get(_FLAC_MARKERS)
        entries = serato.parse_entries(serato.mp4_unwrap(markers[0].encode("ascii", "ignore"))) if markers else []
        bpm, key = tags.get(_FLAC_BPM), tags.get(_FLAC_KEY)
        return FileTags(entries, bpm[0] if bpm else None, key[0] if key else None)
    raise ValueError(f"unsupported file type: {ext}")


def write(path: str, entries: list | None, bpm: float | None, key: str | None) -> None:
    """Write only what is given (None = leave that tag alone)."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".mp3" or ext in CHUNK_ID3:
        audio = None
        if ext == ".mp3":
            try:
                t = ID3(path)
            except ID3NoHeaderError:
                t = ID3()
        else:
            audio = CHUNK_ID3[ext](path)
            if audio.tags is None:
                audio.add_tags()
            t = audio.tags
        if entries is not None:
            t.delall("GEOB:Serato Markers2")
            t.add(GEOB(encoding=0, mime="application/octet-stream",
                       desc="Serato Markers2", data=serato.build_content(entries)))
            # Serato prefers cues from its older Markers_ tag: keep it in step.
            for m1 in t.getall("GEOB:Serato Markers_"):
                m1.data = serato.markers1_with_cues(m1.data, serato.cues(entries))
        if bpm is not None:
            t.setall("TBPM", [TBPM(encoding=3, text=[_bpm_text(bpm)])])
        if key is not None:
            t.setall("TKEY", [TKEY(encoding=3, text=[key])])
        # Keep the ID3 version the file already uses (Serato reads v2.3 and v2.4).
        version = t.version[1] if t.version[1] in (3, 4) else 4
        if audio is None:
            t.save(path, v2_version=version)
        else:
            audio.save(v2_version=version)
        return
    if ext in MP4_EXT:
        t = MP4(path)
        if t.tags is None:
            t.add_tags()
        if entries is not None:
            value = serato.mp4_wrap(serato.build_content(entries))
            t.tags[_MP4_MARKERS] = [MP4FreeForm(value, dataformat=AtomDataType.UTF8)]
        if bpm is not None:
            t.tags["tmpo"] = [int(round(bpm))]
        if key is not None:
            t.tags[_MP4_KEY] = [MP4FreeForm(key.encode("utf-8"), dataformat=AtomDataType.UTF8)]
        t.save()
        return
    if ext == ".flac":
        t = FLAC(path)
        if t.tags is None:
            t.add_tags()
        if entries is not None:
            t.tags[_FLAC_MARKERS] = serato.mp4_wrap(serato.build_content(entries)).decode("ascii")
        if bpm is not None:
            t.tags[_FLAC_BPM] = _bpm_text(bpm)
        if key is not None:
            t.tags[_FLAC_KEY] = key
        t.save()
        return
    raise ValueError(f"unsupported file type: {ext}")


def mp3_has_gapless_header(path: str) -> bool:
    """True if the first MP3 frame is a Xing/Info (LAME, Lavc) header frame.

    On these files djay places cues 50 ms earlier than Serato does: it skips the
    header frame and encoder delay, Serato does not.
    """
    if os.path.splitext(path)[1].lower() != ".mp3":
        return False
    with open(path, "rb") as f:
        head = f.read(10)
        start = 0
        if head[:3] == b"ID3" and len(head) == 10:
            sz = head[6:10]
            start = 10 + ((sz[0] << 21) | (sz[1] << 14) | (sz[2] << 7) | sz[3])
            if head[5] & 0x10:
                start += 10
        f.seek(start)
        d = f.read(65536)
    i = 0
    while i < len(d) - 4:
        if d[i] == 0xFF and d[i + 1] & 0xE0 == 0xE0 and d[i + 2] & 0xF0 not in (0x00, 0xF0):
            frame = d[i:i + 200]
            return b"Xing" in frame or b"Info" in frame
        i += 1
    return False


def _bpm_text(bpm: float) -> str:
    return str(int(round(bpm))) if abs(bpm - round(bpm)) < 0.005 else f"{bpm:.2f}"

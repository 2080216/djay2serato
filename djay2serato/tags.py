"""Read and write the tags Serato uses, in MP3, WAV and AIFF (ID3), MP4/M4A and FLAC files."""
from __future__ import annotations

import base64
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
_MP4_BEATGRID = "----:com.serato.dj:beatgrid"
# FLAC: Vorbis comments; the markers value is encoded like the MP4 atom.
_FLAC_MARKERS, _FLAC_BPM, _FLAC_KEY = "SERATO_MARKERS_V2", "BPM", "INITIALKEY"
_FLAC_BEATGRID = "SERATO_BEATGRID"


@dataclass
class FileTags:
    entries: list = field(default_factory=list)   # Serato Markers2 entries
    bpm: str | None = None
    key: str | None = None
    markers1: bytes | None = None                  # Serato's older "Markers_" tag, if the file has one
    beatgrid: bytes | None = None                  # "Serato BeatGrid" data (serato.parse_beatgrid)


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
        bg = t.getall("GEOB:Serato BeatGrid")
        bpm = t.get("TBPM")
        key = t.get("TKEY")
        return FileTags(entries, bpm.text[0] if bpm and bpm.text else None,
                        key.text[0] if key and key.text else None, m1[0].data if m1 else None,
                        bg[0].data if bg else None)
    if ext in MP4_EXT:
        t = MP4(path)
        tags = t.tags or {}
        entries = []
        if _MP4_MARKERS in tags:
            entries = serato.parse_entries(serato.mp4_unwrap(bytes(tags[_MP4_MARKERS][0])))
        bpm = tags.get("tmpo")
        key = tags.get(_MP4_KEY)
        bg = tags.get(_MP4_BEATGRID)
        return FileTags(entries, str(bpm[0]) if bpm else None,
                        bytes(key[0]).decode("utf-8", "replace") if key else None,
                        beatgrid=(serato.mp4_unwrap_beatgrid(bytes(bg[0])) or None) if bg else None)
    if ext == ".flac":
        tags = FLAC(path).tags
        if tags is None:
            return FileTags()
        markers = tags.get(_FLAC_MARKERS)
        entries = serato.parse_entries(serato.mp4_unwrap(markers[0].encode("ascii", "ignore"))) if markers else []
        bpm, key = tags.get(_FLAC_BPM), tags.get(_FLAC_KEY)
        bg = tags.get(_FLAC_BEATGRID)
        return FileTags(entries, bpm[0] if bpm else None, key[0] if key else None,
                        beatgrid=(serato.mp4_unwrap_beatgrid(bg[0].encode("ascii", "ignore")) or None) if bg else None)
    raise ValueError(f"unsupported file type: {ext}")


def write(path: str, entries: list | None, bpm: float | None, key: str | None,
          beatgrid: bytes | None = None) -> None:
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
            # Its track colour too, unless Markers2 only has the default (which may be a
            # placeholder we added, so keep the colour Markers_ already has).
            color = serato.track_color(entries)
            if color == serato.NO_TRACK_COLOR:
                color = None
            for m1 in t.getall("GEOB:Serato Markers_"):
                m1.data = serato.markers1_with_cues(m1.data, serato.cues(entries), color)
        if bpm is not None:
            t.setall("TBPM", [TBPM(encoding=3, text=[_bpm_text(bpm)])])
        if key is not None:
            t.setall("TKEY", [TKEY(encoding=3, text=[key])])
        if beatgrid is not None:
            t.delall("GEOB:Serato BeatGrid")
            t.add(GEOB(encoding=0, mime="application/octet-stream", desc="Serato BeatGrid", data=beatgrid))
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
        if beatgrid is not None:
            t.tags[_MP4_BEATGRID] = [MP4FreeForm(serato.mp4_wrap_beatgrid(beatgrid), dataformat=AtomDataType.UTF8)]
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
        if beatgrid is not None:
            t.tags[_FLAC_BEATGRID] = serato.mp4_wrap_beatgrid(beatgrid).decode("ascii")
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


# --- tag-only backups --------------------------------------------------------
# A snapshot holds just the tags djay2serato changes, in JSON-friendly form, so a write
# can be undone without keeping a copy of the whole audio file.

def _b64(data) -> str | None:
    return None if data is None else base64.b64encode(bytes(data)).decode("ascii")


def _unb64(text) -> bytes | None:
    return None if text is None else base64.b64decode(text)


def snapshot(path: str) -> dict:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".mp3" or ext in CHUNK_ID3:
        t = _open_id3(path)[0]
        if t is None:
            return {"kind": "id3", "markers2": None, "markers1": None, "beatgrid": None, "bpm": None, "key": None}
        m2, m1 = t.getall("GEOB:Serato Markers2"), t.getall("GEOB:Serato Markers_")
        bg = t.getall("GEOB:Serato BeatGrid")
        bpm, key = t.get("TBPM"), t.get("TKEY")
        return {"kind": "id3", "markers2": _b64(m2[0].data) if m2 else None,
                "markers1": _b64(m1[0].data) if m1 else None,
                "beatgrid": _b64(bg[0].data) if bg else None,
                "bpm": list(bpm.text) if bpm else None, "key": list(key.text) if key else None}
    if ext in MP4_EXT:
        tags = MP4(path).tags or {}
        return {"kind": "mp4",
                "markers2": _b64(tags[_MP4_MARKERS][0]) if _MP4_MARKERS in tags else None,
                "beatgrid": _b64(tags[_MP4_BEATGRID][0]) if _MP4_BEATGRID in tags else None,
                "bpm": list(tags["tmpo"]) if "tmpo" in tags else None,
                "key": _b64(tags[_MP4_KEY][0]) if _MP4_KEY in tags else None}
    if ext == ".flac":
        tags = FLAC(path).tags
        get = (lambda k: list(tags[k]) if tags is not None and k in tags else None)
        return {"kind": "flac", "markers2": get(_FLAC_MARKERS), "beatgrid": get(_FLAC_BEATGRID),
                "bpm": get(_FLAC_BPM), "key": get(_FLAC_KEY)}
    raise ValueError(f"unsupported file type: {ext}")


def restore(path: str, snap: dict) -> None:
    """Put the tags from snapshot() back exactly (a tag that was absent is removed)."""
    kind = snap["kind"]
    if kind == "id3":
        t, audio = _open_id3(path)
        if t is None:
            t = ID3()
            if audio is not None:
                audio.add_tags()
                t = audio.tags
        for desc, key in (("Serato Markers2", "markers2"), ("Serato Markers_", "markers1"),
                          ("Serato BeatGrid", "beatgrid")):
            if key not in snap:          # backup from before beatgrids were written
                continue
            t.delall("GEOB:" + desc)
            if snap[key] is not None:
                t.add(GEOB(encoding=0, mime="application/octet-stream", desc=desc, data=_unb64(snap[key])))
        for frame, key in ((TBPM, "bpm"), (TKEY, "key")):
            t.delall(frame.__name__)
            if snap[key] is not None:
                t.add(frame(encoding=3, text=snap[key]))
        version = t.version[1] if t.version[1] in (3, 4) else 4
        if audio is None:
            t.save(path, v2_version=version)
        else:
            audio.save(v2_version=version)
    elif kind == "mp4":
        m = MP4(path)
        if m.tags is None:
            m.add_tags()
        for k, val in ((_MP4_MARKERS, snap["markers2"]), (_MP4_KEY, snap["key"]),
                       (_MP4_BEATGRID, snap.get("beatgrid", ...))):
            if val is ...:
                continue
            if val is None:
                m.tags.pop(k, None)
            else:
                m.tags[k] = [MP4FreeForm(_unb64(val), dataformat=AtomDataType.UTF8)]
        if snap["bpm"] is None:
            m.tags.pop("tmpo", None)
        else:
            m.tags["tmpo"] = snap["bpm"]
        m.save()
    elif kind == "flac":
        f = FLAC(path)
        if f.tags is None:
            f.add_tags()
        for k, key in ((_FLAC_MARKERS, "markers2"), (_FLAC_BPM, "bpm"), (_FLAC_KEY, "key"),
                       (_FLAC_BEATGRID, "beatgrid")):
            if key not in snap:
                continue
            if snap[key] is None:
                if k in f.tags:
                    del f.tags[k]
            else:
                f.tags[k] = snap[key]
        f.save()
    else:
        raise ValueError(f"unknown snapshot kind: {kind}")


def _open_id3(path: str):
    """(ID3 tag or None, WAVE/AIFF object or None for MP3)."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".mp3":
        try:
            return ID3(path), None
        except ID3NoHeaderError:
            return None, None
    audio = CHUNK_ID3[ext](path)
    return audio.tags, audio

"""Read tracks, cue points, BPM and key from a djay Pro (Windows) media library.

The library database is never opened in place: it is copied (with its -wal/-shm
files) to a temporary folder first, so djay can stay open and is never touched.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import urllib.parse
from dataclasses import dataclass, field

from .tsaf import TsafError, decode

DEFAULT_DB = os.path.join(
    os.path.expanduser("~"), "Music", "djay", "djay Media Library", "MediaLibrary.db"
)

# djay's default hot cue colours (same values as Serato's default palette).
CUE_COLORS = ["#CC0000", "#CC8800", "#0000CC", "#CCCC00",
              "#00CC00", "#CC00CC", "#00CCCC", "#8800CC"]

# djay track colour (mediaItemUserData.colorIndex), in the order of djay's colour menu,
# as the Serato track colour stored in the file (Serato's colour-picker values).
TRACK_COLORS = [("red", "#FF9999"), ("orange", "#FFBB99"), ("blue", "#9999FF"), ("yellow", "#FFFF99"),
                ("green", "#99FF99"), ("magenta", "#FF99FF"), ("cyan", "#99FFFF"), ("purple", "#BB99FF")]

# djay keySignatureIndex: index // 2 is the major key's semitone above C,
# odd indices are that major key's relative minor (0 = C, 1 = Am, 2 = Db, 3 = Bbm ...).
_MAJOR = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
_MINOR = ["Am", "Bbm", "Bm", "Cm", "C#m", "Dm", "Ebm", "Em", "Fm", "F#m", "Gm", "Abm"]


def key_name(index: int | None) -> str | None:
    if index is None or not 0 <= index < 24:
        return None
    return (_MINOR if index % 2 else _MAJOR)[index // 2]


@dataclass
class Cue:
    slot: int            # 0-based hot cue slot
    time: float          # seconds
    name: str
    color: str           # "#RRGGBB"


@dataclass
class Track:
    uuid: str
    path: str | None
    title: str = ""
    artist: str = ""
    bpm: float | None = None
    key: str | None = None
    cues: list[Cue] = field(default_factory=list)
    skipped_cues: list[str] = field(default_factory=list)
    color: str | None = None     # Serato track colour "#RRGGBB" (None: no colour in djay)


def uri_to_path(uri: str) -> str | None:
    if not uri.lower().startswith("file:"):
        return None
    p = urllib.parse.unquote(uri[5:])
    p = p.lstrip("/") if len(p) > 3 and p.lstrip("/")[1:2] == ":" else p
    return os.path.normpath(p)


def _copy_db(db_path: str, dest: str) -> str:
    target = os.path.join(dest, os.path.basename(db_path))
    for suffix in ("", "-wal", "-shm"):
        if os.path.exists(db_path + suffix):
            shutil.copy2(db_path + suffix, target + suffix)
    return target


def _cue(o) -> tuple[Cue | None, str | None]:
    number = o.get("number")
    time = o.get("time")
    if not isinstance(number, int) or time is None or time < 0:
        return None, f"cue without a slot or time: {dict(o)}"
    if not 1 <= number <= 8:
        return None, f"cue {number} (Serato has 8 hot cues)"
    if isinstance(o.get("endTime"), float) and o["endTime"] > time:
        return None, f"cue {number} is a loop (loops are not copied yet)"
    color = o.get("color")
    if not (isinstance(color, str) and len(color) == 7 and color.startswith("#")):
        ci = o.get("colorIndex")
        color = CUE_COLORS[ci % 8] if isinstance(ci, int) else CUE_COLORS[(number - 1) % 8]
    name = o.get("comment") if isinstance(o.get("comment"), str) else ""
    return Cue(number - 1, float(time), name, color.upper()), None


def load_tracks(db_path: str = DEFAULT_DB) -> list[Track]:
    if not os.path.exists(db_path):
        raise FileNotFoundError(f"djay library not found: {db_path}")
    with tempfile.TemporaryDirectory(prefix="djay2serato-") as tmp:
        con = sqlite3.connect(_copy_db(db_path, tmp))
        try:
            rows: dict[str, dict[str, object]] = {}
            q = ("select collection, key, data from database2 where collection in "
                 "('localMediaItemLocations','mediaItemUserData','mediaItemAnalyzedData')")
            for col, key, data in con.execute(q):
                try:
                    rows.setdefault(key, {})[col] = decode(data)
                except TsafError:
                    rows.setdefault(key, {})[col] = None
        finally:
            con.close()

    tracks = []
    for uuid, recs in rows.items():
        loc = recs.get("localMediaItemLocations")
        if not loc:
            continue
        paths = [uri_to_path(u) for u in loc.get("sourceURIs", []) if isinstance(u, str)]
        paths = [p for p in paths if p]
        path = next((p for p in paths if os.path.exists(p)), paths[0] if paths else None)
        t = Track(uuid, path)
        tids = loc.get("titleIDs") or []
        if tids and isinstance(tids[0], dict):
            t.title = tids[0].get("title", "") or ""
            t.artist = tids[0].get("artist", "") or ""

        an = recs.get("mediaItemAnalyzedData")
        if an:
            bpm = an.get("manualBPM", an.get("bpm"))
            t.bpm = float(bpm) if isinstance(bpm, (int, float)) and bpm > 0 else None
            t.key = key_name(an.get("manualKeySignatureIndex", an.get("keySignatureIndex")))

        ud = recs.get("mediaItemUserData")
        if ud:
            ci = ud.get("colorIndex")
            if isinstance(ci, int) and 0 <= ci < len(TRACK_COLORS):
                t.color = TRACK_COLORS[ci][1]
            for o in ud.get("cuePoints", []) or []:
                c, why = _cue(o)
                if c:
                    t.cues.append(c)
                else:
                    t.skipped_cues.append(why)
            t.cues.sort(key=lambda c: c.slot)
        tracks.append(t)
    tracks.sort(key=lambda t: (t.path or "").lower())
    return tracks

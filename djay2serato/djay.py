"""Read tracks, cue points, BPM and key from a djay Pro (Windows) media library.

The library database is never opened in place: it is copied (with its -wal/-shm
files) to a temporary folder first, so djay can stay open and is never touched.
"""
from __future__ import annotations

import glob
import os
import plistlib
import shutil
import struct
import sqlite3
import tempfile
import urllib.parse
import zlib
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
    straight_grid: bool | None = None    # djay shows a straight grid (False: Fluid Beatgrid)
    grid_edited: bool = False            # the beatgrid was edited by hand in djay
    analysis: str | None = None          # djay's analysis file for the track (.djayMetadata)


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


def load_tracks(db_path: str = DEFAULT_DB, analysis_dirs: list[str] | None = None) -> list[Track]:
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

    analysis = analysis_files(analysis_dirs)
    tracks = []
    for uuid, recs in rows.items():
        loc = recs.get("localMediaItemLocations")
        if not loc:
            continue
        paths = [uri_to_path(u) for u in loc.get("sourceURIs", []) if isinstance(u, str)]
        paths = [p for p in paths if p]
        path = next((p for p in paths if os.path.exists(p)), paths[0] if paths else None)
        t = Track(uuid, path, analysis=analysis.get(uuid))
        tids = loc.get("titleIDs") or []
        if tids and isinstance(tids[0], dict):
            t.title = tids[0].get("title", "") or ""
            t.artist = tids[0].get("artist", "") or ""

        an = recs.get("mediaItemAnalyzedData")
        if an:
            bpm = an.get("manualBPM", an.get("bpm"))
            t.bpm = float(bpm) if isinstance(bpm, (int, float)) and bpm > 0 else None
            t.key = key_name(an.get("manualKeySignatureIndex", an.get("keySignatureIndex")))
            t.straight_grid = an.get("isStraightGrid") == 1

        ud = recs.get("mediaItemUserData")
        if ud:
            ci = ud.get("colorIndex")
            if isinstance(ci, int) and 0 <= ci < len(TRACK_COLORS):
                t.color = TRACK_COLORS[ci][1]
            edits = ud.get("beatGridEdits")
            t.grid_edited = isinstance(edits, dict) and bool(edits)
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


# --- beatgrids ---------------------------------------------------------------
# djay keeps each track's analysis (beats, waveform, key ...) in its own file,
# <analysis folder>\<2 digits>\<track uuid>.djayMetadata, a binary plist. In it,
# deepBeatTrackerInfo.compressedBeats is zlib-compressed big-endian float32 beat times in
# seconds: the beats djay's Fluid Beatgrid follows. firstDownBeatIndex is the first beat
# that starts a bar, timeSignatureIndex the beats per bar.

def default_analysis_dirs() -> list[str]:
    local = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    dirs = glob.glob(os.path.join(local, "Packages", "*djay*", "LocalCache", "Local",
                                  "Algoriddim", "djay", "Metadata"))
    dirs.append(os.path.join(local, "Algoriddim", "djay", "Metadata"))
    return [d for d in dirs if os.path.isdir(d)]


def analysis_files(dirs: list[str] | None = None) -> dict[str, str]:
    """{track uuid: path of its .djayMetadata file}."""
    out: dict[str, str] = {}
    for root in default_analysis_dirs() if dirs is None else dirs:
        for sub in [root] + [os.path.join(root, d) for d in _listdir(root)]:
            for name in _listdir(sub):
                if name.endswith(".djayMetadata"):
                    out.setdefault(name[:-len(".djayMetadata")], os.path.join(sub, name))
    return out


def _listdir(path: str) -> list[str]:
    try:
        return sorted(os.listdir(path))
    except OSError:
        return []


@dataclass
class DjayGrid:
    beats: list[float]        # beat times, seconds
    first_downbeat: int       # index into beats
    beats_per_bar: int
    bpm: float                # djay's (straight) BPM


def load_grid(path: str) -> DjayGrid | None:
    """The beats from a .djayMetadata file (None if it has none)."""
    with open(path, "rb") as f:
        info = plistlib.load(f).get("deepBeatTrackerInfo") or {}
    raw = info.get("compressedBeats")
    if not isinstance(raw, bytes):
        return None
    data = zlib.decompress(raw)
    beats = list(struct.unpack(f">{len(data) // 4}f", data[:len(data) // 4 * 4]))
    beats = [b for b in beats if b == b and b >= 0]           # drop NaN / negative
    if len(beats) < 2 or any(b2 <= b1 for b1, b2 in zip(beats, beats[1:])):
        return None
    bpb = info.get("timeSignatureIndex")
    bpb = bpb if isinstance(bpb, int) and 2 <= bpb <= 16 else 4
    fdb = info.get("firstDownBeatIndex")
    fdb = fdb if isinstance(fdb, int) and 0 <= fdb < len(beats) else 0
    bpm = info.get("straightBPM", info.get("bpm"))
    bpm = float(bpm) if isinstance(bpm, (int, float)) and bpm > 0 else 60.0 * (len(beats) - 1) / (beats[-1] - beats[0])
    return DjayGrid(beats, fdb, bpb, bpm)

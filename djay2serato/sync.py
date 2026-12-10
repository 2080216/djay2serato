"""Work out and write the changes for one track. Shared by the command line and the app."""
from __future__ import annotations

import datetime
import os
import shutil
from dataclasses import dataclass, field

from . import djay, serato, tags

# djay places cues this much earlier than Serato on MP3s with a Xing/Info header
# (measured: exactly 50.0 ms on every such cue it imported from Serato tags).
MP3_GAPLESS_MS = 50.0

DEFAULT_BACKUP_DIR = os.path.join(os.path.expanduser("~"), "Music", "djay2serato backups")

MARKERS1_FIX = "  cues 1-5: update Serato's older cue tag to match"

# Track status values
CHANGE, SAME, MISSING, UNSUPPORTED, ERROR = "change", "same", "missing", "unsupported", "error"


@dataclass
class Options:
    cues: str = "merge"            # merge | replace | skip
    offset_ms: float = 0.0
    no_mp3_fix: bool = False
    overwrite_tags: bool = False
    no_bpm: bool = False
    no_key: bool = False


@dataclass
class Result:
    track: djay.Track
    status: str
    changes: list[str] = field(default_factory=list)
    write: dict | None = None
    error: str = ""
    new_cues: list = field(default_factory=list)   # Serato cues that will be added or changed


def fmt_time(ms: int) -> str:
    return f"{ms // 60000}:{ms % 60000 / 1000:06.3f}"


def plan(track: djay.Track, ft: tags.FileTags, opts) -> tuple[list[str], dict]:
    """Return (human-readable changes, write arguments) for one track."""
    changes: list[str] = []
    write: dict = {"entries": None, "bpm": None, "key": None}

    if opts.cues != "skip" and track.cues:
        current = serato.cues(ft.entries)
        new = {} if opts.cues == "replace" else dict(current)
        offset = opts.offset_ms
        if not opts.no_mp3_fix and tags.mp3_has_gapless_header(track.path):
            offset += MP3_GAPLESS_MS
        for c in track.cues:
            ms = max(0, int(round(c.time * 1000 + offset)))
            old = current.get(c.slot)
            if c.time < 0.0005 and old and old.ms <= ms:
                ms = old.ms     # djay clamped a cue near the start to 0:00; keep Serato's
            name = c.name
            if not name.strip() and old and opts.cues == "merge":
                name = old.name     # djay cue has no name: keep the one Serato has
            new[c.slot] = serato.SeratoCue(c.slot, ms, c.color, name)
        for slot in sorted(set(current) | set(new)):
            old, nw = current.get(slot), new.get(slot)
            if old and nw and abs(old.ms - nw.ms) <= 1 and old.color == nw.color and old.name == nw.name:
                new[slot] = old
                continue
            label = f"  cue {slot + 1}: "
            if old is None:
                changes.append(label + f"add {fmt_time(nw.ms)} {nw.color} {nw.name!r}")
            elif nw is None:
                changes.append(label + f"remove {fmt_time(old.ms)} {old.name!r}")
            else:
                changes.append(label + f"{fmt_time(old.ms)} {old.name!r} -> "
                               f"{fmt_time(nw.ms)} {nw.color} {nw.name!r}")
        if changes:
            write["entries"] = serato.with_cues(ft.entries, new)
        elif ft.markers1 is not None and serato.markers1_with_cues(ft.markers1, new) != ft.markers1:
            # Markers2 is right but Serato's older Markers_ tag (which it reads first) is not.
            changes.append(MARKERS1_FIX)
            write["entries"] = serato.with_cues(ft.entries, new)

    if not opts.no_bpm and track.bpm:
        if ft.bpm is None or (opts.overwrite_tags and _bpm_differs(ft.bpm, track.bpm)):
            write["bpm"] = track.bpm
            changes.append(f"  BPM: {ft.bpm or '(none)'} -> {tags._bpm_text(track.bpm)}")
    if not opts.no_key and track.key:
        if not ft.key or (opts.overwrite_tags and ft.key.strip() != track.key):
            write["key"] = track.key
            changes.append(f"  key: {ft.key or '(none)'} -> {track.key}")
    for why in track.skipped_cues:
        changes.append(f"  (not copied: {why})")
    return changes, write


def _bpm_differs(text: str, bpm: float) -> bool:
    try:
        return abs(float(text) - bpm) > 0.05
    except ValueError:
        return True


def analyze(track: djay.Track, opts) -> Result:
    """Read the file's tags and work out what would change. Never writes."""
    if not track.path or not os.path.exists(track.path):
        return Result(track, MISSING)
    if not tags.supported(track.path):
        return Result(track, UNSUPPORTED)
    try:
        ft = tags.read(track.path)
        changes, write = plan(track, ft, opts)
    except Exception as e:  # unreadable tags
        return Result(track, ERROR, error=str(e))
    if all(v is None for v in write.values()):
        return Result(track, SAME, changes)
    new_cues = []
    if write["entries"] is not None:
        before, after = serato.cues(ft.entries), serato.cues(write["entries"])
        new_cues = [c for s, c in sorted(after.items()) if before.get(s) != c]
    return Result(track, CHANGE, changes, write, new_cues=new_cues)


def new_backup_root(backup_dir: str = DEFAULT_BACKUP_DIR) -> str:
    return os.path.join(backup_dir, datetime.datetime.now().strftime("%Y-%m-%d %H%M%S"))


def backup_path(backup_root: str, path: str) -> str:
    drive, rest = os.path.splitdrive(path)
    return os.path.join(backup_root, drive.rstrip(":").lstrip("\\/").replace("\\", "_"),
                        rest.lstrip("\\/"))


def write_track(path: str, write: dict, backup_root: str) -> str:
    """Back up the file, write the tags, re-read to check. Returns the backup path."""
    dest = backup_path(backup_root, path)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    shutil.copy2(path, dest)
    tags.write(path, write["entries"], write["bpm"], write["key"])
    verify(path, write)
    return dest


def verify(path: str, write: dict) -> None:
    ft = tags.read(path)
    if write["entries"] is not None:
        want = serato.cues(write["entries"])
        got = serato.cues(ft.entries)
        if {s: (c.ms, c.color) for s, c in want.items()} != {s: (c.ms, c.color) for s, c in got.items()}:
            raise RuntimeError("cue check after writing did not match")
        if ft.markers1 is not None and serato.markers1_with_cues(ft.markers1, want) != ft.markers1:
            raise RuntimeError("cue check of Serato Markers_ after writing did not match")
    if write["key"] is not None and ft.key != write["key"]:
        raise RuntimeError("key check after writing did not match")


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def select(tracks: list[djay.Track], only: str | None = None,
           paths: list[str] | None = None) -> tuple[list[djay.Track], list[str]]:
    """Keep tracks whose path contains `only` and that are, or are inside, one of `paths`.

    Returns (tracks, dropped files that are not in the djay library).
    """
    if only:
        tracks = [t for t in tracks if t.path and only.lower() in t.path.lower()]
    unknown: list[str] = []
    if paths:
        roots = [_norm(p) for p in paths]
        prefixes = [r.rstrip("\\/") + os.sep for r in roots]
        found, keep = set(), []
        for t in tracks:
            if not t.path:
                continue
            tp = _norm(t.path)
            if tp in roots or any(tp.startswith(px) for px in prefixes):
                keep.append(t)
                found.add(tp)
        unknown = [os.path.abspath(p) for p, r in zip(paths, roots)
                   if os.path.isfile(r) and r not in found]
        tracks = keep
    return tracks, unknown

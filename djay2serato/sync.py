"""Work out and write the changes for one track. Shared by the command line and the app."""
from __future__ import annotations

import datetime
import json
import os
import shutil
import time
from dataclasses import dataclass, field

from . import beatgrid, djay, serato, tags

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
    no_color: bool = False
    no_beatgrid: bool = False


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
    write: dict = {"entries": None, "bpm": None, "key": None, "beatgrid": None}
    offset = opts.offset_ms
    if not opts.no_mp3_fix and tags.mp3_has_gapless_header(track.path):
        offset += MP3_GAPLESS_MS

    if opts.cues != "skip" and track.cues:
        current = serato.cues(ft.entries)
        new = {} if opts.cues == "replace" else dict(current)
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

    if not opts.no_color and track.color:
        base = write["entries"] if write["entries"] is not None else ft.entries
        current = serato.track_color(base)
        stale_m1 = (ft.markers1 is not None and serato.markers1_track_color(ft.markers1) != track.color)
        if current != track.color or stale_m1:
            if current != track.color:
                changes.append(f"  track colour: {color_name(current)} -> {color_name(track.color)}")
            if write["entries"] is None:
                base = serato.with_cues(ft.entries, serato.cues(ft.entries))
            write["entries"] = serato.with_track_color(base, track.color)
            if current == track.color and MARKERS1_FIX not in changes:
                changes.append(MARKERS1_FIX)

    if not opts.no_bpm and track.bpm:
        if ft.bpm is None or (opts.overwrite_tags and _bpm_differs(ft.bpm, track.bpm)):
            write["bpm"] = track.bpm
            changes.append(f"  BPM: {ft.bpm or '(none)'} -> {tags._bpm_text(track.bpm)}")
    if not opts.no_key and track.key:
        if not ft.key or (opts.overwrite_tags and ft.key.strip() != track.key):
            write["key"] = track.key
            changes.append(f"  key: {ft.key or '(none)'} -> {track.key}")
    if not getattr(opts, "no_beatgrid", False) and track.analysis:
        _plan_beatgrid(track, ft, offset, changes, write)
    for why in track.skipped_cues:
        changes.append(f"  (not copied: {why})")
    return changes, write


def _plan_beatgrid(track: djay.Track, ft: tags.FileTags, offset_ms: float,
                   changes: list[str], write: dict) -> None:
    if track.grid_edited:
        changes.append("  (not copied: beatgrid edited by hand in djay, not supported yet)")
        return
    try:
        grid = djay.load_grid(track.analysis)
    except Exception as e:      # unreadable or half-written analysis file
        changes.append(f"  (not copied: beatgrid, djay's analysis file could not be read: {e})")
        return
    if grid is None:
        return
    off = offset_ms / 1000.0
    if track.straight_grid:
        new = beatgrid.straight(grid, track.bpm, off)
    else:
        new = beatgrid.fluid(grid, off)
    if new.first < 0:
        changes.append("  (not copied: beatgrid would start before 0:00 with this offset)")
        return
    current = serato.parse_beatgrid(ft.beatgrid)
    if serato.same_beatgrid(current, new):
        return
    kind = "straight" if track.straight_grid else "fluid"
    write["beatgrid"] = serato.build_beatgrid(new)
    changes.append(f"  beatgrid: {beatgrid.describe(current)} -> {kind}, {beatgrid.describe(new)}")


def color_name(color: str | None) -> str:
    if color is None or color.upper() == serato.NO_TRACK_COLOR:
        return "(none)"
    return next((n for n, c in djay.TRACK_COLORS if c == color.upper()), color)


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


TAG_BACKUP = "tags-backup.json"


def write_track(path: str, write: dict, backup_root: str, full_backup: bool = False) -> str:
    """Back up, write the tags, re-read to check. Returns where the backup is.

    The original tags always go into <backup_root>/tags-backup.json (a few KB per file;
    restore_tags() undoes the write from it). full_backup also copies the whole file.
    """
    check_space(backup_root, (os.path.getsize(path) if full_backup else 0) + SPACE_MARGIN,
                "the backup", backup_root)
    check_space(os.path.dirname(path) or ".", SPACE_MARGIN, "the new tags", backup_root)
    snap = tags.snapshot(path)
    _save_tag_backup(backup_root, path, snap)
    dest = os.path.join(backup_root, TAG_BACKUP)
    if full_backup:
        dest = backup_path(backup_root, path)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(path, dest)
    try:
        tags.write(path, write["entries"], write["bpm"], write["key"], write.get("beatgrid"))
        verify(path, write)
    except Exception as e:
        try:                                 # never leave a half-written file behind
            if full_backup:
                shutil.copy2(dest, path)
            else:
                tags.restore(path, snap)
        except Exception:
            raise RuntimeError(f"{e} (the original is in {dest})") from e
        raise RuntimeError(f"{e} (the file was put back as it was)") from e
    return dest


def _save_tag_backup(backup_root: str, path: str, snap: dict) -> None:
    os.makedirs(backup_root, exist_ok=True)
    file = os.path.join(backup_root, TAG_BACKUP)
    data = load_tag_backup(backup_root)
    data.setdefault(os.path.abspath(path), snap)          # keep the first (oldest) state
    text = json.dumps(data, indent=1)
    tmp = file + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    # On Windows a virus scanner, the search indexer or OneDrive can hold the file open
    # for a moment right after it is written; that makes the rename fail with "Access is denied".
    for attempt in range(10):
        try:
            os.replace(tmp, file)
            return
        except PermissionError:
            time.sleep(0.05 * (attempt + 1))
    with open(file, "w", encoding="utf-8") as f:      # last resort: write it in place
        f.write(text)
    try:
        os.remove(tmp)
    except OSError:
        pass


def load_tag_backup(backup_root: str) -> dict:
    try:
        with open(os.path.join(backup_root, TAG_BACKUP), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def restore_tags(backup_root: str, progress=None) -> tuple[int, list[str]]:
    """Undo a write: put back the tags saved in <backup_root>/tags-backup.json.
    Returns (files restored, ["path: error", ...])."""
    data = load_tag_backup(backup_root)
    if not data:
        raise FileNotFoundError(f"No {TAG_BACKUP} in {backup_root}")
    ok, failed = 0, []
    for n, (path, snap) in enumerate(data.items()):
        if progress:
            progress(n, len(data), path)
        try:
            tags.restore(path, snap)
            ok += 1
        except Exception as e:
            failed.append(f"{path}: {e}")
    return ok, failed


def backup_copies(backup_dir: str = DEFAULT_BACKUP_DIR, skip: str | None = None) -> tuple[int, int, list[str]]:
    """Whole-file copies in the backup folders: (number of files, bytes, dated folders that have them).
    tags-backup.json files are not counted. `skip` leaves one dated folder out (e.g. this run's)."""
    n = size = 0
    folders = []
    for root in _dated_folders(backup_dir):
        if skip and os.path.normcase(os.path.abspath(root)) == os.path.normcase(os.path.abspath(skip)):
            continue
        found = False
        for dirpath, _, files in os.walk(root):
            for f in files:
                if dirpath == root and f in (TAG_BACKUP, TAG_BACKUP + ".tmp"):
                    continue
                try:
                    size += os.path.getsize(os.path.join(dirpath, f))
                except OSError:
                    pass
                n += 1
                found = True
        if found:
            folders.append(root)
    return n, size, folders


def clean_backups(backup_dir: str = DEFAULT_BACKUP_DIR, skip: str | None = None) -> tuple[int, int]:
    """Delete whole-file copies and empty folders from the backups; keep every tags-backup.json
    (so Undo still works). Returns (files deleted, bytes freed)."""
    n = freed = 0
    _, _, folders = backup_copies(backup_dir, skip)
    for root in folders:
        for dirpath, _, files in os.walk(root, topdown=False):
            for f in files:
                if dirpath == root and f == TAG_BACKUP:
                    continue
                p = os.path.join(dirpath, f)
                try:
                    sz = os.path.getsize(p)
                    os.remove(p)
                    n += 1
                    freed += sz
                except OSError:
                    pass
    remove_empty_folders(backup_dir)
    return n, freed


def remove_empty_folders(backup_dir: str = DEFAULT_BACKUP_DIR) -> None:
    """Remove empty folders left inside the backups folder (never the backups folder itself)."""
    for root in _dated_folders(backup_dir):
        for dirpath, _, _ in os.walk(root, topdown=False):
            try:
                os.rmdir(dirpath)          # only succeeds when empty
            except OSError:
                pass


def _dated_folders(backup_dir: str) -> list[str]:
    try:
        names = os.listdir(backup_dir)
    except OSError:
        return []
    return [os.path.join(backup_dir, d) for d in sorted(names)
            if os.path.isdir(os.path.join(backup_dir, d))]


SPACE_MARGIN = 20 * 1024 * 1024


def check_space(folder: str, needed: int, what: str, backup_root: str = "") -> None:
    """Fail before touching the file when the disk is too full."""
    probe = folder
    while probe and not os.path.exists(probe):
        probe = os.path.dirname(probe)
    try:
        free = shutil.disk_usage(probe or ".").free
    except OSError:
        return
    if free < needed:
        where = os.path.dirname(backup_root) if backup_root else ""
        hint = f" Old backups you no longer need can be deleted from {where}." if where else ""
        raise OSError(f"Not enough disk space for {what}: needs {needed // 2**20} MB, "
                      f"{free // 2**20} MB free.{hint}")


def verify(path: str, write: dict) -> None:
    ft = tags.read(path)
    if write["entries"] is not None:
        want = serato.cues(write["entries"])
        got = serato.cues(ft.entries)
        if {s: (c.ms, c.color) for s, c in want.items()} != {s: (c.ms, c.color) for s, c in got.items()}:
            raise RuntimeError("cue check after writing did not match")
        if serato.track_color(write["entries"]) != serato.track_color(ft.entries):
            raise RuntimeError("track colour check after writing did not match")
        color = serato.track_color(write["entries"])
        if ft.markers1 is not None and serato.markers1_with_cues(
                ft.markers1, want, None if color == serato.NO_TRACK_COLOR else color) != ft.markers1:
            raise RuntimeError("cue check of Serato Markers_ after writing did not match")
    if write.get("beatgrid") is not None and not serato.same_beatgrid(
            serato.parse_beatgrid(ft.beatgrid), serato.parse_beatgrid(write["beatgrid"]), 1e-6):
        raise RuntimeError("beatgrid check after writing did not match")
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

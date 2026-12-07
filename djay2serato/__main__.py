"""djay2serato: copy hot cues, BPM and key from djay Pro into the tags Serato DJ reads.

Default is a dry run that only prints what would change. Add --apply to write;
every file is copied to a backup folder before it is changed.
"""
from __future__ import annotations

import argparse
import datetime
import os
import shutil
import sys

from . import djay, serato, tags

__version__ = "0.1.0"

# djay places cues this much earlier than Serato on MP3s with a Xing/Info header
# (measured: exactly 50.0 ms on every such cue it imported from Serato tags).
MP3_GAPLESS_MS = 50.0


def _fmt_time(ms: int) -> str:
    return f"{ms // 60000}:{ms % 60000 / 1000:06.3f}"


def plan(track: djay.Track, ft: tags.FileTags, args) -> tuple[list[str], dict]:
    """Return (human-readable changes, write arguments) for one track."""
    changes: list[str] = []
    write: dict = {"entries": None, "bpm": None, "key": None}

    if args.cues != "skip" and track.cues:
        current = serato.cues(ft.entries)
        new = {} if args.cues == "replace" else dict(current)
        offset = args.offset_ms
        if not args.no_mp3_fix and tags.mp3_has_gapless_header(track.path):
            offset += MP3_GAPLESS_MS
        for c in track.cues:
            ms = max(0, int(round(c.time * 1000 + offset)))
            old = current.get(c.slot)
            if c.time < 0.0005 and old and old.ms <= ms:
                ms = old.ms     # djay clamped a cue near the start to 0:00; keep Serato's
            new[c.slot] = serato.SeratoCue(c.slot, ms, c.color, c.name)
        for slot in sorted(set(current) | set(new)):
            old, nw = current.get(slot), new.get(slot)
            if old and nw and abs(old.ms - nw.ms) <= 1 and old.color == nw.color and old.name == nw.name:
                new[slot] = old
                continue
            label = f"  cue {slot + 1}: "
            if old is None:
                changes.append(label + f"add {_fmt_time(nw.ms)} {nw.color} {nw.name!r}")
            elif nw is None:
                changes.append(label + f"remove {_fmt_time(old.ms)} {old.name!r}")
            else:
                changes.append(label + f"{_fmt_time(old.ms)} {old.name!r} -> "
                               f"{_fmt_time(nw.ms)} {nw.color} {nw.name!r}")
        if changes:
            write["entries"] = serato.with_cues(ft.entries, new)

    if not args.no_bpm and track.bpm:
        if ft.bpm is None or (args.overwrite_tags and _bpm_differs(ft.bpm, track.bpm)):
            write["bpm"] = track.bpm
            changes.append(f"  BPM: {ft.bpm or '(none)'} -> {tags._bpm_text(track.bpm)}")
    if not args.no_key and track.key:
        if not ft.key or (args.overwrite_tags and ft.key.strip() != track.key):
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


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="djay2serato", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    p.add_argument("--db", default=djay.DEFAULT_DB, help="djay MediaLibrary.db (default: %(default)s)")
    p.add_argument("--backup-dir", default=os.path.join(os.path.expanduser("~"), "Music", "djay2serato backups"),
                   help="where originals are copied before writing (default: %(default)s)")
    p.add_argument("--cues", choices=["merge", "replace", "skip"], default="merge",
                   help="merge: djay cues replace Serato cues in the same slot, other Serato cues stay (default); "
                        "replace: only djay's cues are kept; skip: leave cues alone")
    p.add_argument("--offset-ms", type=float, default=0.0,
                   help="add this many ms to every cue (use if cues land early/late in Serato)")
    p.add_argument("--no-mp3-fix", action="store_true",
                   help="do not add djay's 50 ms gapless offset on MP3s with a LAME/Info header")
    p.add_argument("--overwrite-tags", action="store_true",
                   help="replace BPM/key already in the file (default: only fill in missing ones)")
    p.add_argument("--no-bpm", action="store_true", help="do not write BPM")
    p.add_argument("--no-key", action="store_true", help="do not write key")
    p.add_argument("--only", metavar="TEXT", help="only tracks whose path contains TEXT")
    p.add_argument("--quiet", action="store_true", help="hide tracks with nothing to do")
    p.add_argument("--ask", action="store_true",
                   help="after the dry run, ask whether to write the changes (djay2serato.cmd uses this)")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("paths", nargs="*", metavar="FILE_OR_FOLDER",
                   help="only these music files, or tracks inside these folders "
                        "(what you get by dropping them on djay2serato.cmd)")
    args = p.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    try:
        tracks = djay.load_tracks(args.db)
    except FileNotFoundError as e:
        print(f"{e}\nIs djay Pro installed? Use --db to point at MediaLibrary.db.")
        return 2
    tracks = select(tracks, args.only, args.paths)
    if args.paths and not tracks:
        print("None of the dropped files or folders are in the djay library.")
        return 0

    code, counts = run(tracks, args)
    if args.ask and not args.apply and counts["changed"]:
        if _confirm(f"\nWrite these changes to {counts['changed']} file(s) now? "
                    "Each file is backed up first. [y/N] "):
            print()
            args.apply = True
            code, counts = run(tracks, args)
        else:
            print("Nothing written.")
    return code


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def select(tracks: list[djay.Track], only: str | None = None,
           paths: list[str] | None = None) -> list[djay.Track]:
    """Keep tracks whose path contains `only` and that are, or are inside, one of `paths`."""
    if only:
        tracks = [t for t in tracks if t.path and only.lower() in t.path.lower()]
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
        for p, r in zip(paths, roots):
            if os.path.isfile(r) and r not in found:
                print(f"NOT IN DJAY  {os.path.abspath(p)}")
        tracks = keep
    return tracks


def _confirm(prompt: str) -> bool:
    if not sys.stdin or not sys.stdin.isatty():
        return False
    try:
        return input(prompt).strip().lower() in ("y", "yes")
    except EOFError:
        return False


def run(tracks: list[djay.Track], args) -> tuple[int, dict]:
    """Dry run, or write when args.apply. Returns (exit code, counts)."""
    print(f"djay library: {len(tracks)} tracks"
          f"{'' if args.apply else '   (DRY RUN - nothing is written; add --apply to write)'}\n")

    backup_root = None
    counts = {"changed": 0, "same": 0, "missing": 0, "unsupported": 0, "failed": 0}
    for t in tracks:
        name = t.path or f"{t.artist} - {t.title}"
        if not t.path or not os.path.exists(t.path):
            counts["missing"] += 1
            if not args.quiet:
                print(f"MISSING  {name}")
            continue
        if not tags.supported(t.path):
            counts["unsupported"] += 1
            if not args.quiet:
                print(f"SKIP     {name} (file type not supported)")
            continue
        try:
            ft = tags.read(t.path)
            changes, write = plan(t, ft, args)
        except Exception as e:  # unreadable tags: report and go on
            counts["failed"] += 1
            print(f"ERROR    {name}: {e}")
            continue
        if all(v is None for v in write.values()):
            counts["same"] += 1
            if not args.quiet:
                print(f"OK       {name}")
                for c in changes:
                    print(c)
            continue

        print(f"{'WRITE' if args.apply else 'CHANGE'}    {name}")
        for c in changes:
            print(c)
        if not args.apply:
            counts["changed"] += 1
            continue
        try:
            if backup_root is None:
                stamp = datetime.datetime.now().strftime("%Y-%m-%d %H%M%S")
                backup_root = os.path.join(args.backup_dir, stamp)
            dest = os.path.join(backup_root, os.path.splitdrive(t.path)[0].rstrip(":"),
                                os.path.splitdrive(t.path)[1].lstrip("\\/"))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(t.path, dest)
            tags.write(t.path, write["entries"], write["bpm"], write["key"])
            _verify(t.path, write)
            counts["changed"] += 1
        except Exception as e:
            counts["failed"] += 1
            print(f"  FAILED: {e}  (original is in the backup folder)")

    print()
    verb = "written" if args.apply else "to change"
    print(f"{counts['changed']} {verb}, {counts['same']} already up to date, "
          f"{counts['missing']} missing, {counts['unsupported']} unsupported, {counts['failed']} failed")
    if backup_root:
        print(f"Backups: {backup_root}")
    if args.apply and counts["changed"]:
        print("In Serato: select the tracks, then Files > Rescan ID3 Tags (or re-add them) to load the new data.")
    return (1 if counts["failed"] else 0), counts


def _verify(path: str, write: dict) -> None:
    ft = tags.read(path)
    if write["entries"] is not None:
        want = serato.cues(write["entries"])
        got = serato.cues(ft.entries)
        if {s: (c.ms, c.color) for s, c in want.items()} != {s: (c.ms, c.color) for s, c in got.items()}:
            raise RuntimeError("cue check after writing did not match")
    if write["key"] is not None and ft.key != write["key"]:
        raise RuntimeError("key check after writing did not match")


if __name__ == "__main__":
    sys.exit(main())

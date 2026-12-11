"""djay2serato: copy hot cues, BPM and key from djay Pro into the tags Serato DJ reads.

Default is a dry run that only prints what would change. Add --apply to write;
each file's original tags are saved to a backup folder first (--restore undoes a write).
Run without options from djay2serato.cmd, or use --gui, to get the window instead.
"""
from __future__ import annotations

import argparse
import sys

from . import __version__, djay, sync
from .sync import MP3_GAPLESS_MS, plan  # noqa: F401  (kept for scripts that import them here)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="djay2serato", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    p.add_argument("--gui", action="store_true", help="open the djay2serato window")
    p.add_argument("--db", default=djay.DEFAULT_DB, help="djay MediaLibrary.db (default: %(default)s)")
    p.add_argument("--backup-dir", default=sync.DEFAULT_BACKUP_DIR,
                   help="where original tags are saved before writing (default: %(default)s)")
    p.add_argument("--full-backup", action="store_true",
                   help="also copy each whole file to the backup folder (needs as much free space as the files)")
    p.add_argument("--clean-backups", action="store_true",
                   help="delete whole-file copies and empty folders from the backup folder "
                        "(saved tags are kept), then exit")
    p.add_argument("--restore", metavar="BACKUP_FOLDER",
                   help="undo a write: put back the tags saved in this backup folder, then exit")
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
    p.add_argument("--no-color", action="store_true", help="do not write the djay track colour")
    p.add_argument("--no-beatgrid", action="store_true",
                   help="do not write djay's beatgrid (straight or Fluid Beatgrid) as the Serato beatgrid")
    p.add_argument("--only", metavar="TEXT", help="only tracks whose path contains TEXT")
    p.add_argument("--quiet", action="store_true", help="hide tracks with nothing to do")
    p.add_argument("--ask", action="store_true",
                   help="after the dry run, ask whether to write the changes")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("paths", nargs="*", metavar="FILE_OR_FOLDER",
                   help="only these music files, or tracks inside these folders")
    args = p.parse_args(argv)

    if args.gui:
        from . import gui
        return gui.main(args.paths, db=args.db, backup_dir=args.backup_dir)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if args.clean_backups:
        n, freed = sync.clean_backups(args.backup_dir)
        print(f"Deleted {n} file(s) from {args.backup_dir}, freed {freed / 2**30:.1f} GB")
        return 0

    if args.restore:
        try:
            ok, failed = sync.restore_tags(args.restore)
        except FileNotFoundError as e:
            print(e)
            return 2
        for f in failed:
            print(f"FAILED  {f}")
        print(f"{ok} file(s) restored, {len(failed)} failed")
        return 1 if failed else 0

    try:
        tracks = djay.load_tracks(args.db)
    except FileNotFoundError as e:
        print(f"{e}\nIs djay Pro installed? Use --db to point at MediaLibrary.db.")
        return 2
    tracks = select(tracks, args.only, args.paths)
    if args.paths and not tracks:
        print("None of the given files or folders are in the djay library.")
        return 0

    code, counts = run(tracks, args)
    if args.ask and not args.apply and counts["changed"]:
        if _confirm(f"\nWrite these changes to {counts['changed']} file(s) now? "
                    "Original tags are backed up first. [y/N] "):
            print()
            args.apply = True
            code, counts = run(tracks, args)
        else:
            print("Nothing written.")
    return code


def select(tracks: list[djay.Track], only: str | None = None,
           paths: list[str] | None = None) -> list[djay.Track]:
    tracks, unknown = sync.select(tracks, only, paths)
    for p in unknown:
        print(f"NOT IN DJAY  {p}")
    return tracks


def _confirm(prompt: str) -> bool:
    if not sys.stdin or not sys.stdin.isatty():
        return False
    try:
        return input(prompt).strip().lower() in ("y", "yes")
    except EOFError:
        return False


_LABEL = {sync.MISSING: "MISSING ", sync.UNSUPPORTED: "SKIP    ", sync.SAME: "OK      "}


def run(tracks: list[djay.Track], args) -> tuple[int, dict]:
    """Dry run, or write when args.apply. Returns (exit code, counts)."""
    print(f"djay library: {len(tracks)} tracks"
          f"{'' if args.apply else '   (DRY RUN - nothing is written; add --apply to write)'}\n")

    backup_root = None
    counts = {"changed": 0, "same": 0, "missing": 0, "unsupported": 0, "failed": 0}
    for t in tracks:
        name = t.path or f"{t.artist} - {t.title}"
        r = sync.analyze(t, args)
        if r.status == sync.ERROR:
            counts["failed"] += 1
            print(f"ERROR    {name}: {r.error}")
            continue
        if r.status != sync.CHANGE:
            counts[{sync.MISSING: "missing", sync.UNSUPPORTED: "unsupported", sync.SAME: "same"}[r.status]] += 1
            if not args.quiet:
                extra = " (file type not supported)" if r.status == sync.UNSUPPORTED else ""
                print(f"{_LABEL[r.status]} {name}{extra}")
                for c in r.changes:
                    print(c)
            continue

        print(f"{'WRITE' if args.apply else 'CHANGE'}    {name}")
        for c in r.changes:
            print(c)
        if not args.apply:
            counts["changed"] += 1
            continue
        try:
            backup_root = backup_root or sync.new_backup_root(args.backup_dir)
            sync.write_track(t.path, r.write, backup_root, full_backup=args.full_backup)
            counts["changed"] += 1
        except Exception as e:
            counts["failed"] += 1
            print(f"  FAILED: {e}")

    print()
    verb = "written" if args.apply else "to change"
    print(f"{counts['changed']} {verb}, {counts['same']} already up to date, "
          f"{counts['missing']} missing, {counts['unsupported']} unsupported, {counts['failed']} failed")
    if backup_root:
        print(f"Backups: {backup_root}   (undo with --restore \"{backup_root}\")")
    if args.apply and counts["changed"]:
        print("In Serato: select the tracks, then Files > Rescan ID3 Tags (or re-add them) to load the new data.")
    return (1 if counts["failed"] else 0), counts


if __name__ == "__main__":
    sys.exit(main())

# djay2serato

Copy **hot cues, BPM and key** from **djay Pro (Windows)** into the tags inside your
music files, where **Serato DJ** reads them. Runs locally; nothing is uploaded.

djay keeps cues, BPM and key in its own database, not in the files, so Serato never
sees work you do in djay. This tool reads that database and writes the data into the
files in Serato's own format.

## What it does

| djay | Written to the file as |
|---|---|
| Hot cues 1–8 (time, colour, name) | Serato `Markers2` tag (MP3: ID3 GEOB, MP4/M4A: Serato atom) |
| BPM | `TBPM` (MP3) / `tmpo` (MP4), only if the file has none* |
| Key | `TKEY` (MP3) / `initialkey` (MP4), only if the file has none* |

\* add `--overwrite-tags` to replace existing values.

- **Safe by default.** Without `--apply`, it only prints what would change.
- **Backups.** With `--apply`, every file is copied to
  `Music\djay2serato backups\<date time>\` before it is changed.
- **djay is never touched.** The library is copied to a temp folder and read from there.
- **Merges with Serato.** djay cues replace Serato cues in the same slot. Other Serato
  cues, loops, flips, track colour and BPM lock stay as they are. Use `--cues replace`
  to keep only djay's cues, or `--cues skip` to leave cues alone.
- **Checks each write.** It re-reads every file after writing it and reports any mismatch.
- **Leaves audio alone.** It only changes tags; the audio data stays byte-for-byte the same.

> **Back up your music first.** The tool makes its own backups before writing, but
> it changes tags in your files: keep a separate copy of your library before you run
> it with `--apply`.

## Install

You need **Windows** and **Python 3.10 or newer** from
[python.org](https://www.python.org/downloads/) (tick *Add python.exe to PATH*).

**Option 1: pip**

```powershell
pip install git+https://github.com/2080216/djay2serato
```

Then run `djay2serato` from any terminal.

**Option 2: download the ZIP**

1. On GitHub, choose **Code → Download ZIP** and unzip it anywhere.
2. Double-click `djay2serato.cmd`. The first run installs the one dependency
   (`mutagen`), shows a dry run and asks before writing. Or drop files on it (below).

## Drag and drop

Select music files or folders in File Explorer and **drop them on `djay2serato.cmd`**.
A window opens that:

1. shows what would change for just those tracks (folders include their subfolders),
2. asks `Write these changes ... [y/N]`: type `y` and Enter to write, or anything
   else to leave the files alone,
3. backs up each file before writing, and waits for a key before closing.

Double-click `djay2serato.cmd` with nothing dropped on it to do the same for your
whole djay library. Dropped files that djay doesn't know are listed as `NOT IN DJAY`.

Tip: right-click `djay2serato.cmd` → **Show more options → Send to → Desktop (create
shortcut)**. You can drop files on the shortcut too.

## Use from a terminal

```powershell
djay2serato                       # dry run: show what would change
djay2serato --apply               # write it
djay2serato --only "Miles On It" --apply   # just one track
djay2serato "M:\Music\New crate"  # just the tracks in a folder (and its subfolders)
djay2serato --help
```

With the ZIP, use `.\djay2serato.cmd` in place of `djay2serato` (from the unzipped
folder), or `py -m djay2serato`.

Then, in Serato DJ, select the tracks and choose **Files → Rescan ID3 Tags** (or
remove and re-add them) so Serato loads the new data.

### Options

| Option | Meaning |
|---|---|
| `--apply` | Write the changes. Without it, the run is a dry run. |
| `--cues merge\|replace\|skip` | How to combine with existing Serato cues (default `merge`). |
| `--overwrite-tags` | Replace BPM and key already in the file. |
| `--no-bpm`, `--no-key` | Don't write that tag. |
| `--offset-ms N` | Shift every cue by N ms, if cues land early or late in Serato. |
| `--no-mp3-fix` | Turn off the 50 ms MP3 correction (see below). |
| `--db PATH` | Use a different djay `MediaLibrary.db`. |
| `--backup-dir DIR` | Put backups somewhere else. |
| `--only TEXT` | Only process tracks whose path contains TEXT. |
| `FILE_OR_FOLDER ...` | Only these files, or the tracks inside these folders. |
| `--ask` | After the dry run, ask whether to write (`djay2serato.cmd` uses this). |

## Notes

- **The MP3 timing fix.** On MP3s with a LAME/Lavc `Info` header (gapless data),
  djay puts cues exactly 50 ms earlier than Serato does. The tool adds those 50 ms back,
  so cues land on the same beat in both apps. This was measured on cues djay imported
  from Serato tags.
- **Key names** use Serato's style: `Am`, `C#m`, `Eb`, `F#` and so on. djay stores
  the key as an index: index ÷ 2 is the major key's semitone above C, and odd indices
  are that key's relative minor.
- **Not copied yet:** loops (djay cues with an end time), and cues above 8. The dry run
  lists any it skips.
- **Tested with djay Pro 6.0 for Windows.** djay's database format (`TSAF` records)
  is undocumented. `djay2serato/tsaf.py` is a read-only decoder for it.

## Undo

Copy files back from `Music\djay2serato backups\<date time>\`. The folders there
mirror the original drive and path.

## Disclaimer

Not affiliated with, endorsed by or supported by Algoriddim (djay) or Serato. "djay"
and "Serato" are trademarks of their owners. Tested with **djay Pro 6.0 for Windows**;
other versions may store data differently. Use at your own risk and keep backups.

## License

MIT, see [LICENSE](LICENSE).

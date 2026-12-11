# djay2serato

Copy **hot cues, beatgrids, BPM and key** from **djay Pro (Windows)** into the tags inside your
music files, where **Serato DJ** reads them. Runs locally; nothing is uploaded.

djay keeps cues, BPM and key in its own database, not in the files, so Serato never
sees work you do in djay. This tool reads that database and writes the data into the
files in Serato's own format.

## What it does

| djay | Written to the file as |
|---|---|
| Hot cues 1–8 (time, colour, name) | Serato `Markers2` tag (MP3/WAV/AIFF: ID3 GEOB, MP4/M4A: Serato atom, FLAC: `SERATO_MARKERS_V2` comment) |
| BPM | `TBPM` (MP3/WAV/AIFF) / `tmpo` (MP4) / `BPM` (FLAC), only if the file has none* |
| Key | `TKEY` (MP3/WAV/AIFF) / `initialkey` (MP4) / `INITIALKEY` (FLAC), only if the file has none* |
| Beatgrid, straight or **Fluid Beatgrid** | Serato `BeatGrid` tag (MP3/WAV/AIFF: ID3 GEOB, MP4/M4A: `beatgrid` atom, FLAC: `SERATO_BEATGRID` comment). A Fluid Beatgrid becomes several Serato beatgrid markers, one wherever the tempo moves (see Notes) |
| Track colour | Serato track colour (`Markers2` COLOR, and `Markers_` when the file has it); djay's 8 colours map to Serato's nearest |

\* or tick *Replace BPM/key the file already has* (`--overwrite-tags`).

File types: MP3, WAV, AIFF, FLAC, M4A/MP4 (AAC and ALAC). Not yet: Ogg Vorbis, whose Serato
tag format isn't documented, and raw `.aac` files, where Serato keeps cues in its own folder.

- **See before you write.** The app lists every track and shows exactly what it would
  write. Nothing changes until you press **Write** and confirm.
- **Backups.** Before a file is changed, its original tags (a few KB) are saved to
  `Music\djay2serato backups\<date time>\tags-backup.json`. **File → Undo a write**
  (or `--restore <that folder>`) puts them back. Tick *Also keep full copies of the files*
  (`--full-backup`) to copy each whole file as well; that needs as much free space as the
  files. If a write fails, the file is put back as it was, and nothing is written when the
  disk is too full. **File → Delete song copies from backups** (`--clean-backups`) removes
  whole-file copies and empty folders but keeps the saved tags; after a write the app offers
  this by itself when older copies are there.
- **djay is never touched.** The library is copied to a temp folder and read from there.
- **Merges with Serato.** djay cues replace Serato cues in the same slot. Other Serato
  cues, loops, flips, track colour and BPM lock stay as they are. You can also choose to
  replace all Serato cues, or not copy cues at all.
- **Cue names come along.** The name you give a cue in djay (for example "Pre-Chorus")
  becomes the cue's name in Serato. Renaming a cue in djay updates it on the next run. A
  djay cue with no name keeps the name Serato already has for that slot. The app shows
  every cue name before it writes anything.
- **Checks each write.** It re-reads every file after writing it and reports any mismatch.
- **Leaves audio alone.** It only changes tags; the audio data stays byte-for-byte the same.

> **Back up your music first.** The app makes its own backups before writing, but it
> changes tags in your files: keep a separate copy of your library too.

## Install

**Option 1: the app (easiest, no Python needed)**

1. Download **`djay2serato.exe`** from the
   [latest release](https://github.com/2080216/djay2serato/releases/latest).
2. Put it somewhere it can stay, for example `Documents\djay2serato\`, and double-click it.
3. The app isn't code-signed, so Windows may show *"Windows protected your PC"* the first
   time: choose **More info → Run anyway**.
4. The first time it opens, it offers to add a **djay2serato** shortcut to your Desktop
   and Start menu. Say yes, and from then on open it from there.

**Option 2: download the ZIP (needs Python)**

You need **Python 3.10 or newer** from [python.org](https://www.python.org/downloads/)
(tick *Add python.exe to PATH*).

1. On GitHub, choose **Code → Download ZIP** and unzip it somewhere it can stay,
   for example `Documents\djay2serato`.
2. Double-click **`djay2serato.cmd`**. The first time, it installs the one thing it
   needs (`mutagen`); then the window opens.

**Option 3: pip (needs Python)**

```powershell
pip install git+https://github.com/2080216/djay2serato
```

Then start the window with `djay2serato-gui`, or use `djay2serato` in a terminal.

## The app

1. Open it (double-click `djay2serato.exe`, or `djay2serato.cmd`). It reads your djay library and checks every
   file. The top line says how many tracks need updating.
2. **Needs update** tracks have cues, BPM or key in djay that the file doesn't have yet.
   The *Will write* column sums it up; click a track to see every cue it will write.
   Use **Show** to see all tracks or only problems (file not found, unsupported type),
   and **Search** to find a track.
3. Select tracks (Ctrl+click or Shift+click for several) and press **Write selected**,
   or press **Write all that need updating**. Confirm, and the rows turn green.
4. In **Serato DJ**, select those tracks and choose **Files → Rescan ID3 Tags** (or
   remove and re-add them) so Serato loads the new cues, BPM and key.

Options at the bottom: how to combine cues with Serato's, whether to write BPM, key, track colour and beatgrid,
and whether to replace BPM/key the file already has. **File → Open backups folder**
shows the backups. **File → Add shortcuts to Desktop and Start menu** (re)creates the
shortcuts, for example after you move the app. When you open a newer copy (a new
`djay2serato.exe` or ZIP), it moves your existing Desktop and Start menu shortcuts and
the right-click menu over to that copy by itself.

The window follows Windows' light or dark mode; **Theme** in the menu bar picks one instead.

### Right-click menu

In the app, choose **Right-click menu → Add "Write djay info to file"**. Then right-click
MP3/WAV/AIFF/FLAC/M4A/MP4 files or a folder in File Explorer and choose **Write djay info to file**:
the app opens with just those tracks. On Windows 11 it's under **Show more options**
(or Shift+right-click). It only adds entries for your Windows user (no admin rights);
remove it from the same menu. If you move `djay2serato.exe` or the djay2serato folder, add it again.

### Drag and drop

Drop music files or folders on `djay2serato.exe` or `djay2serato.cmd` (or a desktop shortcut) to open
the app with just those tracks.

## Use from a terminal

```powershell
djay2serato                       # dry run: show what would change
djay2serato --apply               # write it
djay2serato --only "Song Title" --apply    # just one track
djay2serato "D:\Music\New crate"  # just the tracks in a folder (and its subfolders)
djay2serato --gui                 # open the window
djay2serato --help
```

With the ZIP, use `py -m djay2serato` from the unzipped folder in place of `djay2serato`.

### Options

| Option | Meaning |
|---|---|
| `--apply` | Write the changes. Without it, the run is a dry run. |
| `--cues merge\|replace\|skip` | How to combine with existing Serato cues (default `merge`). |
| `--overwrite-tags` | Replace BPM and key already in the file. |
| `--no-bpm`, `--no-key` | Don't write that tag. |
| `--no-beatgrid` | Don't write djay's beatgrid. |
| `--offset-ms N` | Shift every cue by N ms, if cues land early or late in Serato. |
| `--no-mp3-fix` | Turn off the 50 ms MP3 correction (see below). |
| `--db PATH` | Use a different djay `MediaLibrary.db`. |
| `--backup-dir DIR` | Put backups somewhere else. |
| `--only TEXT` | Only process tracks whose path contains TEXT. |
| `FILE_OR_FOLDER ...` | Only these files, or the tracks inside these folders. |
| `--ask` | After the dry run, ask whether to write. |
| `--gui` | Open the window. |

## Notes

- **The MP3 timing fix.** On MP3s with a LAME/Lavc `Info` header (gapless data),
  djay puts cues exactly 50 ms earlier than Serato does. The tool adds those 50 ms back,
  so cues land on the same beat in both apps. This was measured on cues djay imported
  from Serato tags.
- **Beatgrids.** djay keeps each track's beats in an analysis file, not in its library
  database: `%LOCALAPPDATA%\Packages\<djay>\LocalCache\Local\Algoriddim\djay\Metadata\<nn>\<track id>.djayMetadata`.
  For a track with a straight grid in djay, Serato gets one beatgrid marker on djay's first
  downbeat at djay's BPM. For a Fluid Beatgrid, Serato gets a marker on a downbeat wherever
  evenly spaced beats would drift more than 10 ms from djay's beats, so a steady track gets
  one marker and a live-drummer track gets many. Each marker is a downbeat, so bars line up
  with djay. The Serato grid replaces the one the file had; uncheck *Write beatgrid*
  (`--no-beatgrid`) to keep Serato's. Grids edited by hand in djay's beatgrid editor are
  not copied yet (the dry run lists them). The same 50 ms MP3 fix as for cues applies.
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

## Building the exe

```powershell
py -m pip install pyinstaller "mutagen>=1.47"
powershell -ExecutionPolicy Bypass -File packaging\build_exe.ps1
```

This makes `dist\djay2serato.exe`: one file with Python and mutagen inside, which opens
the window. `packaging\make_icon.py` redraws the icon.

## Disclaimer

Not affiliated with, endorsed by or supported by Algoriddim (djay) or Serato. "djay"
and "Serato" are trademarks of their owners. Tested with **djay Pro 6.0 for Windows**;
other versions may store data differently. Use at your own risk and keep backups.

## License

MIT, see [LICENSE](LICENSE). The window uses the
[Sun Valley ttk theme](https://github.com/rdbende/Sun-Valley-ttk-theme) (MIT, in `djay2serato/_theme`).

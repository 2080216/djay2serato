# Rane SIXTY-EIGHT on Windows 11 with djay Pro

Tools from trying to use a Rane SIXTY-EIGHT (a discontinued Serato mixer) as the
USB audio interface for djay Pro on Windows 11.

## Where it stands

- Driver: Rane's **SIXTY-EIGHT Driver 1.1.4.302** (2014, ASIO + MIDI) installs and
  Windows shows the mixer as working. The installer leaves the ASIO registration for
  the next reboot; `regsvr32` on `RaneAsioSixtyEight.dll` (System32 and SysWOW64) does
  it immediately. The older 1.1.2 driver stalls after one buffer outside a sandboxed process.
- The driver only runs at **48 kHz** with a fixed ASIO buffer (96 or 144 samples,
  depending on the process); other sizes are rejected.
- On its own the driver streams cleanly: 2 minutes, all 12 inputs + 10 outputs,
  no gaps over 4 ms (`asio_probe.ps1 -StreamSeconds 60`).
- **Inside djay it jams within seconds** and djay switches on ASIO Safety Mode,
  even with every other ASIO driver hidden. Not resolved. Untested idea: the
  driver may break when the host asks for time-info callbacks (`-TimeInfo`).
- The driver can only serve one program at a time. Probing it while djay uses it
  makes djay fail with "Create ASIO Buffers failed".
- USB routing (from the manual): ASIO outputs 1/2, 3/4, 5/6, 7/8 are USB Playback 1-4;
  9/10 is the FlexFX USB insert. Inputs 1/2 and 3/4 are the Phono/CD 1 and 2 record channels.

## Files

| File | What it does |
|---|---|
| `asio_probe.ps1` | Loads an ASIO driver outside any DJ app: init, channel names, buffer sizes, sample rates, and a timed stream test. `-StreamSeconds N`, `-TimeInfo`, `-HighResTimer`. |
| `learn_midi.py` | Records what each mixer control sends over MIDI and lets you name it; writes `sixty_eight_midi.json`. |
| `sample_hang.ps1` | Samples where a process's busiest (or a given) thread is executing, by module, to diagnose hangs. |
| `reset_djay_prefs.ps1` | With djay closed, clears djay's ASIO Safety Mode and saved window geometry (backs the prefs file up first). |

## Notes

- Claude Desktop runs commands inside an MSIX package. Driver tests run from there can
  behave differently from djay. Run them unpackaged, e.g.
  `Invoke-CimMethod Win32_Process -MethodName Create -Arguments @{CommandLine='pwsh -File asio_probe.ps1 ...'}`.
- If djay freezes at launch with its main thread looping in Qt Quick layouts, the saved
  window geometry is the cause; `reset_djay_prefs.ps1` fixes it.

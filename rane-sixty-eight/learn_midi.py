"""Record what each control on the Rane SIXTY-EIGHT sends over MIDI.

Move one control at a time. Each time a control sends a message not seen
before, you are asked for a short name for it (Enter skips it). Everything is
saved to sixty_eight_midi.json next to this script after every answer, so you
can stop at any time with Ctrl+C or by typing "done".

Needs only Python and Windows (talks to winmm.dll directly).
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import queue
import sys
import time

DEVICE_HINT = "SIXTY-EIGHT"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sixty_eight_midi.json")

winmm = ctypes.WinDLL("winmm")
MIM_DATA = 0x3C3
CALLBACK_FUNCTION = 0x30000


class MIDIINCAPSW(ctypes.Structure):
    _fields_ = [("wMid", wt.WORD), ("wPid", wt.WORD), ("vDriverVersion", wt.UINT),
                ("szPname", wt.WCHAR * 32), ("dwSupport", wt.DWORD)]


MidiInProc = ctypes.WINFUNCTYPE(None, wt.HANDLE, wt.UINT, ctypes.c_size_t,
                                ctypes.c_size_t, ctypes.c_size_t)
events: "queue.Queue[tuple[float, int]]" = queue.Queue()


@MidiInProc
def _on_midi(handle, msg, instance, param1, param2):
    if msg == MIM_DATA:
        events.put((time.time(), param1 & 0xFFFFFF))


KIND = {0x8: "note", 0x9: "note", 0xA: "aftertouch", 0xB: "cc", 0xE: "pitchbend", 0xC: "program"}


def find_device() -> int:
    for i in range(winmm.midiInGetNumDevs()):
        caps = MIDIINCAPSW()
        winmm.midiInGetDevCapsW(ctypes.c_size_t(i), ctypes.byref(caps), ctypes.sizeof(caps))
        if DEVICE_HINT.lower() in caps.szPname.lower():
            print(f"Using MIDI input {i}: {caps.szPname}")
            return i
    sys.exit(f"No MIDI input with '{DEVICE_HINT}' in its name. Is the mixer plugged in and on?")


def key_of(raw: int):
    status, d1, d2 = raw & 0xFF, (raw >> 8) & 0xFF, (raw >> 16) & 0xFF
    kind = KIND.get(status >> 4)
    if kind is None:
        return None, None
    ch = status & 0x0F
    num = 0 if kind == "pitchbend" else d1
    value = (d2 << 7 | d1) if kind == "pitchbend" else d2
    if kind == "note" and status >> 4 == 0x8:
        value = 0
    return f"{kind}:{ch}:{num}", value


def load() -> dict:
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save(controls: dict) -> None:
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(controls, f, indent=2)
    os.replace(tmp, OUT)


def drain(controls: dict, pending: list) -> None:
    while True:
        try:
            _, raw = events.get_nowait()
        except queue.Empty:
            return
        key, value = key_of(raw)
        if key is None:
            continue
        c = controls.get(key)
        if c is None:
            kind, ch, num = key.split(":")
            c = controls[key] = {"kind": kind, "channel": int(ch), "number": int(num),
                                 "label": None, "values": []}
            pending.append(key)
        if value not in c["values"]:
            c["values"].append(value)
            c["values"].sort()


def main() -> None:
    controls = load()
    if controls:
        print(f"Continuing: {sum(1 for c in controls.values() if c['label'])} controls already named.")
    handle = wt.HANDLE()
    dev = find_device()
    if winmm.midiInOpen(ctypes.byref(handle), dev, _on_midi, 0, CALLBACK_FUNCTION):
        sys.exit("Could not open the MIDI input. Close djay or Serato if they are using it, then try again.")
    winmm.midiInStart(handle)
    print("\nMove one control at a time (faders end to end, knobs all the way round, press buttons).")
    print("Name each new control when asked, e.g. 'ch1 fader', 'fx1 knob 2', 'deck1 loop button'.")
    print("Enter = skip,  'done' = finish.\n")
    pending: list = [k for k, c in controls.items() if c["label"] is None]
    try:
        while True:
            drain(controls, pending)
            if not pending:
                time.sleep(0.05)
                continue
            key = pending.pop(0)
            time.sleep(0.6)  # let a moving fader finish so the value range is filled in
            drain(controls, pending)
            c = controls[key]
            print(f"New: {c['kind']} ch{c['channel'] + 1} #{c['number']}  values {c['values'][:6]}{'...' if len(c['values']) > 6 else ''}")
            name = input("  name> ").strip()
            if name.lower() == "done":
                break
            c["label"] = name or "(skipped)"
            drain(controls, pending)
            # Messages from the same physical control (e.g. note on/off) share a key,
            # so anything still pending here is a genuinely new control.
            save(controls)
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        drain(controls, pending)
        save(controls)
        winmm.midiInStop(handle)
        winmm.midiInClose(handle)
        named = sum(1 for c in controls.values() if c["label"] and c["label"] != "(skipped)")
        print(f"\nSaved {len(controls)} controls ({named} named) to {OUT}")


if __name__ == "__main__":
    main()

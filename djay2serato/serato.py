"""Serato "Markers2" tag: decode and encode, keeping entries we do not change.

Payload (after base64): b"\\x01\\x01", then entries of
    name (ASCII) 0x00, u32 big-endian length, data
ending with a single 0x00. A CUE entry's data is
    0x00, slot (u8), position ms (u32 BE), 0x00, RGB (3 bytes), 0x00 0x00, name (UTF-8) 0x00
"""
from __future__ import annotations

import base64
import struct
from dataclasses import dataclass

MP4_HEADER = b"application/octet-stream\x00\x00Serato Markers2\x00"


@dataclass
class SeratoCue:
    slot: int
    ms: int
    color: str   # "#RRGGBB"
    name: str


def _b64decode(raw: bytes) -> bytes:
    raw = raw.replace(b"\n", b"").replace(b"\r", b"").rstrip(b"\x00")
    if len(raw) % 4 == 1:          # Serato sometimes leaves one stray character
        raw = raw[:-1]
    return base64.b64decode(raw + b"=" * (-len(raw) % 4))


def _b64encode(data: bytes) -> bytes:
    enc = base64.b64encode(data).rstrip(b"=")
    if len(enc) % 4 == 1:
        enc += b"A"
    return b"\n".join(enc[i:i + 72] for i in range(0, len(enc), 72))


def parse_entries(content: bytes) -> list[tuple[str, bytes]]:
    """Content as stored in the ID3 GEOB frame (b"\\x01\\x01" + base64)."""
    if not content or content[:2] != b"\x01\x01":
        return []
    payload = _b64decode(content[2:])
    if payload[:2] != b"\x01\x01":
        return []
    out, i = [], 2
    while i < len(payload):
        end = payload.find(b"\x00", i)
        if end <= i:
            break
        name = payload[i:end].decode("ascii", "replace")
        if end + 5 > len(payload):
            break
        n = struct.unpack_from(">I", payload, end + 1)[0]
        out.append((name, payload[end + 5:end + 5 + n]))
        i = end + 5 + n
    return out


def build_content(entries: list[tuple[str, bytes]]) -> bytes:
    payload = b"\x01\x01" + b"".join(
        name.encode("ascii") + b"\x00" + struct.pack(">I", len(data)) + data
        for name, data in entries) + b"\x00"
    content = b"\x01\x01" + _b64encode(payload)
    return content.ljust(470, b"\x00")


def cue_from_entry(data: bytes) -> SeratoCue | None:
    if len(data) < 12:
        return None
    _, slot, ms, _, rgb, _ = struct.unpack_from(">cBIc3s2s", data)
    name = data[12:].split(b"\x00", 1)[0].decode("utf-8", "replace")
    return SeratoCue(slot, ms, "#" + rgb.hex().upper(), name)


def cue_entry(c: SeratoCue) -> tuple[str, bytes]:
    rgb = bytes.fromhex(c.color.lstrip("#"))
    data = struct.pack(">cBIc3s2s", b"\x00", c.slot, c.ms, b"\x00", rgb, b"\x00\x00")
    return "CUE", data + c.name.encode("utf-8") + b"\x00"


def cues(entries: list[tuple[str, bytes]]) -> dict[int, SeratoCue]:
    out = {}
    for name, data in entries:
        if name == "CUE":
            c = cue_from_entry(data)
            if c:
                out[c.slot] = c
    return out


def with_cues(entries: list[tuple[str, bytes]], new: dict[int, SeratoCue]) -> list[tuple[str, bytes]]:
    """Replace every CUE entry with `new`, keeping all other entries in place."""
    others = [(n, d) for n, d in entries if n != "CUE"]
    if not any(n == "COLOR" for n, _ in others):
        others.insert(0, ("COLOR", b"\x00\xff\xff\xff"))
    if not any(n == "BPMLOCK" for n, _ in others):
        others.append(("BPMLOCK", b"\x00"))
    pos = next((i for i, (n, _) in enumerate(others) if n == "COLOR"), -1) + 1
    cue_entries = [cue_entry(new[s]) for s in sorted(new)]
    return others[:pos] + cue_entries + others[pos:]


NO_TRACK_COLOR = "#FFFFFF"     # what Serato stores for "no colour"


def track_color(entries: list[tuple[str, bytes]]) -> str | None:
    """Serato track colour from the Markers2 COLOR entry, "#RRGGBB" (None if there is none)."""
    for name, data in entries:
        if name == "COLOR" and len(data) >= 4:
            return "#" + data[1:4].hex().upper()
    return None


def with_track_color(entries: list[tuple[str, bytes]], color: str) -> list[tuple[str, bytes]]:
    data = b"\x00" + bytes.fromhex(color.lstrip("#"))
    if any(n == "COLOR" for n, _ in entries):
        return [(n, data if n == "COLOR" else d) for n, d in entries]
    return [("COLOR", data)] + list(entries)


def mp4_unwrap(raw: bytes) -> bytes:
    data = _b64decode(raw)
    return data[len(MP4_HEADER):] if data.startswith(MP4_HEADER) else b""


def mp4_wrap(content: bytes) -> bytes:
    return _b64encode(MP4_HEADER + content)


# --- "Serato Markers_" (the older tag) --------------------------------------
# Header b"\x02\x05" + u32 count (14: 5 cues, then 9 loops), 22-byte entries, 4-byte track colour.
# Serato prefers the cues in this tag over Markers2 when the file has it, so it must match.
# Entry: start set (0x00 / 0x7f), start ms (serato32), end set, end ms, 00 7f 7f 7f 7f 7f,
# colour (serato32), type (1 cue, 3 loop, 0 unused cue slot), locked.
MARKERS1_CUES = 5
_M1_ENTRY = 22
_M1_EMPTY_CUE = b"\x7f" * 10 + b"\x00" + b"\x7f" * 5 + b"\x00" * 6


def _s32(v: int) -> bytes:
    """24-bit value as Serato's 4 x 7-bit bytes."""
    return bytes(((v >> 21) & 0x7F, (v >> 14) & 0x7F, (v >> 7) & 0x7F, v & 0x7F))


def _un_s32(b: bytes) -> int:
    return (b[0] << 21) | (b[1] << 14) | (b[2] << 7) | b[3]


def markers1_cues(data: bytes) -> dict[int, tuple[int, str]]:
    """{slot: (ms, "#RRGGBB")} for the cues in a Markers_ tag."""
    out = {}
    if len(data) < 6 or data[:2] != b"\x02\x05":
        return out
    count = struct.unpack_from(">I", data, 2)[0]
    for slot in range(min(count, MARKERS1_CUES)):
        e = data[6 + slot * _M1_ENTRY:6 + (slot + 1) * _M1_ENTRY]
        if len(e) == _M1_ENTRY and e[0] == 0x00 and e[20] == 1:
            out[slot] = (_un_s32(e[1:5]), "#%06X" % _un_s32(e[16:20]))
    return out


def markers1_track_color(data: bytes) -> str | None:
    if len(data) < 10 or data[:2] != b"\x02\x05":
        return None
    return "#%06X" % _un_s32(data[-4:])


def markers1_with_cues(data: bytes, new: dict, color: str | None = None) -> bytes:
    """Markers_ data with cue slots 1-5 set to `new` ({slot: SeratoCue}) and, if given,
    the track colour (the last 4 bytes); loops kept."""
    if len(data) < 6 or data[:2] != b"\x02\x05":
        return data
    count = struct.unpack_from(">I", data, 2)[0]
    out = bytearray(data)
    for slot in range(min(count, MARKERS1_CUES)):
        start = 6 + slot * _M1_ENTRY
        if start + _M1_ENTRY > len(data):
            break
        c = new.get(slot)
        if c is None:
            entry = _M1_EMPTY_CUE
        else:
            rgb = int(c.color.lstrip("#"), 16)
            entry = (b"\x00" + _s32(min(c.ms, 0xFFFFFF)) + b"\x7f" * 5 + b"\x00" + b"\x7f" * 5 +
                     _s32(rgb) + b"\x01" + data[start + 21:start + 22])   # keep "locked"
        out[start:start + _M1_ENTRY] = entry
    if color is not None and len(out) >= 6 + count * _M1_ENTRY + 4:
        out[-4:] = _s32(int(color.lstrip("#"), 16))
    return bytes(out)


# --- "Serato BeatGrid" -------------------------------------------------------
# b"\x01\x00", u32 BE marker count, then 8-byte markers: f32 BE position (seconds) and,
# for every marker but the last, u32 BE beats to the next marker; the last ("terminal")
# marker has f32 BE BPM instead. Serato ends the tag with one more byte (its value seems
# random); some files lack it. Each marker sits on a downbeat. In MP4 and FLAC the tag is
# base64 with the same envelope as Markers2.
MP4_BEATGRID_HEADER = b"application/octet-stream\x00\x00Serato BeatGrid\x00"


@dataclass
class BeatGrid:
    markers: list          # [(position s, beats to next marker)], non-terminal markers
    position: float        # terminal marker position (s)
    bpm: float             # tempo from the terminal marker on

    @property
    def first(self) -> float:
        return self.markers[0][0] if self.markers else self.position


def parse_beatgrid(data: bytes | None) -> BeatGrid | None:
    if not data or len(data) < 14 or data[:2] != b"\x01\x00":
        return None
    n = struct.unpack_from(">I", data, 2)[0]
    if n < 1 or len(data) < 6 + 8 * n:
        return None
    markers = [struct.unpack_from(">fI", data, 6 + 8 * i) for i in range(n - 1)]
    pos, bpm = struct.unpack_from(">ff", data, 6 + 8 * (n - 1))
    return BeatGrid([(float(p), int(b)) for p, b in markers], float(pos), float(bpm))


def build_beatgrid(grid: BeatGrid) -> bytes:
    out = b"\x01\x00" + struct.pack(">I", len(grid.markers) + 1)
    out += b"".join(struct.pack(">fI", p, b) for p, b in grid.markers)
    return out + struct.pack(">ff", grid.position, grid.bpm) + b"\x00"


def same_beatgrid(a: BeatGrid | None, b: BeatGrid | None, tol: float = 0.001) -> bool:
    if a is None or b is None:
        return a is b
    return (len(a.markers) == len(b.markers)
            and all(abs(p - q) <= tol and n == m for (p, n), (q, m) in zip(a.markers, b.markers))
            and abs(a.position - b.position) <= tol and abs(a.bpm - b.bpm) <= 0.005)


def mp4_unwrap_beatgrid(raw: bytes) -> bytes:
    data = _b64decode(raw)
    return data[len(MP4_BEATGRID_HEADER):] if data.startswith(MP4_BEATGRID_HEADER) else b""


def mp4_wrap_beatgrid(data: bytes) -> bytes:
    return _b64encode(MP4_BEATGRID_HEADER + data)

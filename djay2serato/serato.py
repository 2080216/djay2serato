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


def mp4_unwrap(raw: bytes) -> bytes:
    data = _b64decode(raw)
    return data[len(MP4_HEADER):] if data.startswith(MP4_HEADER) else b""


def mp4_wrap(content: bytes) -> bytes:
    return _b64encode(MP4_HEADER + content)

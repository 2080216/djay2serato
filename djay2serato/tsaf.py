"""Reader for djay's "TSAF" binary records (djay Pro for Windows media library).

Reverse-engineered from djay Pro 6.0 data; read-only. Layout:

    header: b"TSAF" + 16 bytes
    object: 0x2B, class-name string, then (value, key-string) pairs, ended by 0x00
    values:
        0x08 <utf-8 bytes> 0x00   inline string (also appended to the string table)
        0x05 <u8>                  reference to string-table entry
        0x06 <u16 LE>              reference to string-table entry (wide index, assumed)
        0x0F <u8>                  small unsigned integer
        0x10 <u16 LE>, 0x11 <u32 LE>, 0x12 <u64 LE>  wider integers (assumed)
        0x13 <f32>, 0x14 <f64>     floats; the number is aligned to its size from blob start
        0x15 <u32 len> <bytes>     data blob; length and end are 4-byte aligned
        0x0A / 0x0B / 0x1A / 0x1B <u32 count> <values>   arrays/sets; count 4-byte aligned
        0x02 <u8> / 0x03 <u16>     back-reference to an earlier object (left unresolved)
        0x2B ...                   nested object
        0x21 <string> 0x00         URL
        0x30 <f64>                 date, seconds since 2001-01-01 (returned as Unix time)
        0x2C..0x2F                 small integer constants (0x2D == 1 observed)
"""
from __future__ import annotations

import struct


class TsafError(ValueError):
    pass


class TsafObject(dict):
    """A decoded object: a dict of fields plus its djay class name."""

    def __init__(self, cls: str):
        super().__init__()
        self.cls = cls

    def __repr__(self) -> str:
        return f"{self.cls}({dict.__repr__(self)})"


class ObjRef(int):
    """Reference to an object that appeared earlier in the record (not resolved)."""

    def __repr__(self) -> str:
        return f"ObjRef({int(self)})"


class _Reader:
    def __init__(self, data: bytes):
        self.d = data
        self.i = 0
        self.strings: list[str] = []

    def byte(self) -> int:
        if self.i >= len(self.d):
            raise TsafError("unexpected end of record")
        b = self.d[self.i]
        self.i += 1
        return b

    def align(self, n: int) -> None:
        self.i = (self.i + n - 1) // n * n

    def unpack(self, fmt: str, size: int, align: int = 1):
        if align > 1:
            self.align(align)
        if self.i + size > len(self.d):
            raise TsafError("unexpected end of record")
        v = struct.unpack_from(fmt, self.d, self.i)[0]
        self.i += size
        return v

    def cstring(self) -> str:
        end = self.d.find(b"\x00", self.i)
        if end < 0:
            raise TsafError("unterminated string")
        s = self.d[self.i:end].decode("utf-8", "replace")
        self.i = end + 1
        self.strings.append(s)
        return s

    def ref(self, idx: int) -> str:
        if idx >= len(self.strings):
            raise TsafError(f"string reference {idx} out of range")
        return self.strings[idx]

    def string(self) -> str:
        t = self.byte()
        if t == 0x08:
            return self.cstring()
        if t == 0x05:
            return self.ref(self.byte())
        if t == 0x06:
            return self.ref(self.unpack("<H", 2))
        raise TsafError(f"expected string at {self.i - 1}, got type 0x{t:02x}")

    def value(self):
        start = self.i
        t = self.byte()
        if t == 0x08:
            return self.cstring()
        if t == 0x05:
            return self.ref(self.byte())
        if t == 0x06:
            return self.ref(self.unpack("<H", 2))
        if t == 0x0F:
            return self.byte()
        if t == 0x10:
            return self.unpack("<H", 2, 2)
        if t == 0x11:
            return self.unpack("<I", 4, 4)
        if t == 0x12:
            return self.unpack("<Q", 8, 8)
        if t == 0x13:
            return self.unpack("<f", 4, 4)
        if t == 0x14:
            return self.unpack("<d", 8, 8)
        if t == 0x15:
            n = self.unpack("<I", 4, 4)
            blob = self.d[self.i:self.i + n]
            self.i += n
            self.align(4)                 # blob data is padded to 4 bytes
            return bytes(blob)
        if t == 0x02:                     # back-reference to an earlier object
            return ObjRef(self.byte())
        if t == 0x03:
            return ObjRef(self.unpack("<H", 2))
        if t in (0x0A, 0x0B, 0x1A, 0x1B):
            n = self.unpack("<I", 4, 4)
            return [self.value() for _ in range(n)]
        if t == 0x2B:
            return self.obj()
        if t == 0x21:                     # URL: one string value, then 0x00
            v = self.value()
            if self.byte() != 0x00:
                raise TsafError(f"unterminated URL at {start}")
            return v
        if t == 0x30:                     # date: f64 seconds since 2001-01-01 UTC
            return self.unpack("<d", 8, 8) + 978307200.0
        if 0x2C <= t <= 0x2F:
            return t - 0x2C
        raise TsafError(f"unknown value type 0x{t:02x} at offset {start}")

    def obj(self) -> TsafObject:
        o = TsafObject(self.string())
        while True:
            if self.i >= len(self.d):
                raise TsafError("unterminated object")
            if self.d[self.i] == 0x00:
                self.i += 1
                return o
            v = self.value()
            k = self.string()
            o[k] = v


def decode(data: bytes) -> TsafObject:
    """Decode one TSAF record into nested TsafObject/list/str/number values."""
    if not data.startswith(b"TSAF"):
        raise TsafError("not a TSAF record")
    r = _Reader(data)
    r.i = 20
    if r.byte() != 0x2B:
        raise TsafError("record does not start with an object")
    return r.obj()

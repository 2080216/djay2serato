import struct
import unittest

from djay2serato.tsaf import TsafError, decode


def record(body: bytes) -> bytes:
    return b"TSAF" + b"\x00" * 16 + body


class DecodeTest(unittest.TestCase):
    def test_tiny_record(self):
        body = (
            b"\x2b" + b"\x08ADCCuePoint\x00"      # object of class ADCCuePoint (string 0)
            + b"\x0f\x03" + b"\x08number\x00"     # number = 3          (string 1)
            + b"\x08Drop\x00" + b"\x08comment\x00"  # comment = "Drop"  (strings 2, 3)
            + b"\x05\x02" + b"\x08label\x00"      # label = string ref 2 -> "Drop"
        )
        # f64 is aligned to 8 bytes from the start of the record
        body += b"\x14"
        pad = (-(20 + len(body))) % 8
        body += b"\x00" * pad + struct.pack("<d", 12.5) + b"\x08time\x00"
        body += b"\x00"                           # end of object

        obj = decode(record(body))
        self.assertEqual(obj.cls, "ADCCuePoint")
        self.assertEqual(obj, {"number": 3, "comment": "Drop", "label": "Drop", "time": 12.5})

    def test_rejects_non_tsaf(self):
        with self.assertRaises(TsafError):
            decode(b"NOPE" + b"\x00" * 20)


if __name__ == "__main__":
    unittest.main()

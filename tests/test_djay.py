import unittest

from djay2serato.djay import key_name


class KeyNameTest(unittest.TestCase):
    def test_known_indices(self):
        # odd index = relative minor of major index//2: 3 -> Db major -> Bbm, 23 -> B major -> Abm
        cases = {0: "C", 1: "Am", 3: "Bbm", 6: "Eb", 21: "Gm", 23: "Abm"}
        for index, name in cases.items():
            with self.subTest(index=index):
                self.assertEqual(key_name(index), name)

    def test_out_of_range(self):
        self.assertIsNone(key_name(None))
        self.assertIsNone(key_name(-1))
        self.assertIsNone(key_name(24))


if __name__ == "__main__":
    unittest.main()

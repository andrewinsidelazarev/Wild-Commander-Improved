"""WPLAYER из исходника KOSHI: сборка равна поставляемому WPLAYER.WMF 1.81.

    test_wplayer.py --out Build      (WPLAYER.WMF сборки)
"""
import argparse
import hashlib
import sys
import unittest
from pathlib import Path

# sha256 WPLAYER.WMF 1.81 KOSHI (zx-evo 2da5fc8, exe/WC; его поставляет Improved).
WPLAYER_181 = 'dbabc08bf4f501fd8a07df3cc19ded870fda717b9c5d6a2dd0bdac60ba3a4d34'
OUT = Path('Build')


class WPlayer(unittest.TestCase):
    def test_equal_to_181(self):
        wmf = (OUT / 'WPLAYER.WMF').read_bytes()
        self.assertEqual(hashlib.sha256(wmf).hexdigest(), WPLAYER_181)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='Build')
    args, rest = ap.parse_known_args()
    OUT = Path(args.out)
    unittest.main(argv=[sys.argv[0]] + rest)

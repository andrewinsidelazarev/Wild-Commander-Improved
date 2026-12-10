"""GSPLAYER из исходника KOSHI: сборка равна поставляемому GSPLAYER.WMF 0.993.

    test_gsplayer.py --out Build      (GSPLAYER.WMF сборки)
"""
import argparse
import hashlib
import sys
import unittest
from pathlib import Path

# sha256 GSPLAYER.WMF 0.993 KOSHI (zx-evo 2da5fc8, exe/WC; его поставляет Improved).
GSPLAYER_0993 = '69c40c10631e14663986c88c62f1216cb14227c442fd91fe023aff841b29aeeb'
OUT = Path('Build')


class GsPlayer(unittest.TestCase):
    def test_equal_to_0993(self):
        wmf = (OUT / 'GSPLAYER.WMF').read_bytes()
        self.assertEqual(hashlib.sha256(wmf).hexdigest(), GSPLAYER_0993)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='Build')
    args, rest = ap.parse_known_args()
    OUT = Path(args.out)
    unittest.main(argv=[sys.argv[0]] + rest)

"""WPLAYER 1.91 (исходник KOSHI 1.89 с правками 1.91 по его бинарнику) в WC Improved.

- Заголовок: формат #10, 4 страницы, блоки код / плееры 1 / плееры 2 / резидент.
- Блоки плееров (PLAYERZ7, PLAYERS9) побайтно те же, что в поставлявшемся
  WPLAYER.WMF 1.81: звук модулей не меняется.
- DECODEx: при таблице API в #6026 (WC 1.11 KOSHI, Improved с API 82) вызовы
  PRSRW / PRIAT / CURSOR / TMRKDFL / MNGCVPL идут прямо в процедуры WC, иначе — через
  обёртки #6006.

    test_wplayer.py --out Build      (WPLAYER.WMF и WPLAYER.sym сборки)
"""
import argparse
import hashlib
import re
import sys
import unittest
from pathlib import Path

import z80

# sha256 байтов #2200..#72DE WPLAYER.WMF 1.81 (exe/WC до 1.89): PLAYERZ7 и PLAYERS9.
PLAYERS_181 = 'a0d5ecf8e2de134157534bea716db80c75da6dcf9d5cd4f9c72632fb3d4dc727'
PLAYERS, PLAYERS_181_END, PLAYERS_END = 0x2200, 0x72DF, 0x7400
STACK, STOP = 0x5F00, 0xFF00
SYMBOL_RE = re.compile(r'^([^:]+):\s+EQU\s+0x([0-9A-Fa-f]+)$')
OUT = Path('Build')


def symbols(path):
    out = {}
    for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
        match = SYMBOL_RE.match(line.strip())
        if match:
            out[match.group(1)] = int(match.group(2), 16)
    return out


class WPlayer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wmf = (OUT / 'WPLAYER.WMF').read_bytes()
        cls.sym = symbols(OUT / 'WPLAYER.sym')

    def test_header(self):
        w = self.wmf
        self.assertEqual(w[16:32], b'WildCommanderMDL')
        self.assertEqual((w[32], w[34], w[35]), (0x10, 4, 0))
        self.assertEqual(list(w[36:48]), [0, 16, 1, 32, 2, 9, 3, 4, 0, 0, 0, 0])
        self.assertTrue(3 * 512 < len(w) - PLAYERS_END <= 4 * 512, 'резидент: 4 сектора')

    def test_players_as_181(self):
        w = self.wmf
        self.assertEqual(hashlib.sha256(w[PLAYERS:PLAYERS_181_END]).hexdigest(), PLAYERS_181)
        self.assertEqual(w[PLAYERS_181_END:PLAYERS_END], bytes(PLAYERS_END - PLAYERS_181_END))

    def decode(self, table):
        cpu = z80.Z80Machine()
        cpu.set_memory_block(0x8000, self.wmf[0x200:0x200 + 16 * 512])
        cpu.memory[0x6026:0x6028] = table.to_bytes(2, 'little')
        if table:
            for n in range(87):
                cpu.memory[table + 2 * n:table + 2 * n + 2] = (0x7000 + n).to_bytes(2, 'little')
        cpu.pc, cpu.sp = self.sym['DECODEx'], STACK
        cpu.memory[STACK:STACK + 2] = STOP.to_bytes(2, 'little')
        cpu.set_breakpoint(STOP)
        cpu.ticks_to_stop = 10000
        cpu.run()
        self.assertEqual(cpu.pc, STOP)
        s = self.sym
        w = lambda a: cpu.memory[a] | cpu.memory[a + 1] << 8
        return (w(s['PRSRWx'] + 1), w(s['PRIATx'] + 1), w(s['CURSORx']),
                w(s['TMRKDFLx']), w(s['MNGCVPLx']), w(s['MNGCVPLx2']))

    def test_decode_with_table(self):
        self.assertEqual(self.decode(0x6FEF), (0x7003, 0x7004, 0x7006, 0x7036, 0x7041, 0x7041))

    def test_decode_without_table(self):
        s = self.sym
        self.assertEqual(self.decode(0), (s['PRSRWw'], s['PRIATw'], s['CURSORw'],
                                          s['TMRKDFLw'], s['MNGCVPLw'], s['MNGCVPLw']))

    def test_wrappers(self):
        """Обёртки зовут #6006 с номером функции; параметр в A' (PRIAT, MNGCVPL)."""
        s, w = self.sym, self.wmf
        code = lambda a, n: w[0x200 + a - 0x8000:0x200 + a - 0x8000 + n]
        self.assertEqual(code(s['PRSRWw'], 5), bytes((0x3E, 3, 0xC3, 0x06, 0x60)))
        self.assertEqual(code(s['PRIATw'], 6), bytes((0x08, 0x3E, 4, 0xC3, 0x06, 0x60)))
        self.assertEqual(code(s['CURSORw'], 5), bytes((0x3E, 6, 0xC3, 0x06, 0x60)))
        self.assertEqual(code(s['MNGCVPLw'], 6), bytes((0x08, 0x3E, 65, 0xC3, 0x06, 0x60)))
        self.assertEqual(code(s['TMRKDFLw'], 5), bytes((0x3E, 54, 0xC3, 0x06, 0x60)))


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='Build')
    args, rest = ap.parse_known_args()
    OUT = Path(args.out)
    unittest.main(argv=[sys.argv[0]] + rest)

"""TAPM 0.69 (KOSHI; исходник 0.68 с правками 0.69 по его бинарнику) в WC Improved.

- Заголовок: наибольший размер файла 512 КБ (в 0.68 было 768 КБ), версия 0.69.
- LGO: файл грузится в страницы SPAGE.. столько раз, сколько страниц по 16 КБ
  он занимает, затем TAPM. В 0.68 загрузка шла до кода #0F от LOAD512 (конец
  файла) или до EPAGE. Исполняется собранный код: LOAD512 (API 48 через #6006)
  заменён заглушкой, которая никогда не сообщает конец файла.

    test_tapm.py --out Build      (TAPM.WMF и TAPM.sym сборки)
"""
import argparse
import re
import sys
import unittest
from pathlib import Path

import z80

BINAR, CODOFF = 0x200, 0x8000
SPAGE, EPAGE = 0xA1, 0xC0
STACK = 0x5F00
SYMBOL_RE = re.compile(r'^([^:]+):\s+EQU\s+0x([0-9A-Fa-f]+)$')
OUT = Path('Build')


def symbols(path):
    out = {}
    for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
        match = SYMBOL_RE.match(line.strip())
        if match:
            out[match.group(1)] = int(match.group(2), 16)
    return out


class Tapm(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wmf = (OUT / 'TAPM.WMF').read_bytes()
        cls.sym = symbols(OUT / 'TAPM.sym')

    def test_header(self):
        w = self.wmf
        self.assertEqual(w[16:32], b'WildCommanderMDL')
        self.assertEqual(w[32], 0x10)
        self.assertEqual(w[0xA1:0xA5], bytes((0, 0, 8, 0)), 'MAX SIZE 512 KB')
        self.assertEqual(w[0xA5:0xC5], b'TAP Mounter & SNA Launcher v0.69')

    def load_pages(self, size):
        """Run LGO for a file of size bytes; return the pages loaded and where it went."""
        s = self.sym
        cpu = z80.Z80Machine()
        code = self.wmf[BINAR:BINAR + s['YADU']]
        cpu.set_memory_block(CODOFF, code)
        cpu.set_memory_block(0x6006, bytes((0xAF, 0xC9)))  # WLD: XOR A : RET
        cpu.set_memory_block(s['DAHL'], (size & 0xFFFF).to_bytes(2, 'little'))
        cpu.set_memory_block(s['DADE'], (size >> 16).to_bytes(2, 'little'))
        stops = (s['TAPM'], s['EXIT'])
        for a in stops:
            cpu.set_breakpoint(a)
        cpu.pc, cpu.sp = s['LGO'], STACK
        for _ in range(100):
            cpu.ticks_to_stop = 100000
            cpu.run()
            if cpu.pc in stops:
                break
        else:
            self.fail(f'Z80 did not stop, PC=#{cpu.pc:04X}')
        return cpu.memory[s['PAGG']] - SPAGE, cpu.pc

    def test_pages_of_the_file(self):
        tapm = self.sym['TAPM']
        for size, pages in ((1, 1), (0x4000, 1), (0x4001, 2), (0x10000, 4),
                            (0x10001, 5), (0x7C000, 31)):
            with self.subTest(size=hex(size)):
                self.assertEqual(self.load_pages(size), (pages, tapm))

    def test_larger_than_the_pages(self):
        # #A1..#BF: 31 pages; a 512 KB file goes to EXIT at EPAGE as in 0.68
        # (PAGG is one past EPAGE then).
        self.assertEqual(self.load_pages(0x80000), (EPAGE + 1 - SPAGE, self.sym['EXIT']))


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='Build')
    args, rest = ap.parse_known_args()
    OUT = Path(args.out)
    unittest.main(argv=[sys.argv[0]] + rest)

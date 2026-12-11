"""TR-DOS Mounter KOSHI из исходника в WC Improved.

- Заголовок: формат #10 (у KOSHI #12), версия, расширения TRD / SCL.
- Блоки файла: QC 3.20 (QC320.CCB), vDOS с записью по RS-232
  (vdos_sjasmplus/emu.bin), MN3O.CCB.
- 1.65: QC в странице 7 при 128K и #1F иначе, #7FFD = #D7 перед переходом в QC,
  дисковод в ячейки NVRAM #10 и #15, #16 = 1.
- 1.64: номер расширения из A' (вместо API 51).
- Номера носителей WC Improved (+29 описателя файла в IX): CHECK пускает
  0 IDEnemoMaster, 1 SD(ZC), 5 IDEnemoSlave, 6 SD2(ZC) с номером драйвера vDOS
  1 / 3 / 2 / 8, на 2 SD(NGS), 3, 4 выводит окно ошибки. Исполняется собранный
  код CHECK.

    test_mounter.py --out Build      (MOUNTER.WMF и MOUNTER.sym сборки)
"""
import argparse
import re
import sys
import unittest
from pathlib import Path

import z80

VERSION = b'1.65'
BINAR, CODOFF = 0x200, 0x8000
CALLER, DESC, STACK = 0x7000, 0x7100, 0x5F00
SYMBOL_RE = re.compile(r'^([^:]+):\s+EQU\s+0x([0-9A-Fa-f]+)$')
HERE = Path(__file__).resolve().parent.parent
OUT = Path('Build')


def symbols(path):
    out = {}
    for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
        match = SYMBOL_RE.match(line.strip())
        if match:
            out[match.group(1)] = int(match.group(2), 16)
    return out


class Mounter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wmf = (OUT / 'MOUNTER.WMF').read_bytes()
        cls.sym = symbols(OUT / 'MOUNTER.sym')

    def code(self, label, n, at=0):
        a = self.sym[label] - CODOFF + BINAR + at
        return self.wmf[a:a + n]

    def test_header(self):
        w = self.wmf
        self.assertEqual(w[16:32], b'WildCommanderMDL')
        self.assertEqual(w[32], 0x10)
        self.assertEqual(w[0x40:0x46], b'TRDSCL')
        self.assertIn(b'TR-DOS Mounter v' + VERSION, w[0x80:0xD0])

    def test_blocks(self):
        emu = self.sym['EMU']
        for at, name in ((emu, 'QC320.CCB'), (emu + 0x4000, 'vdos_sjasmplus/emu.bin'),
                         (emu + 0x8000, 'MN3O.CCB')):
            with self.subTest(name=name):
                blob = (HERE / name).read_bytes()
                self.assertEqual(self.wmf[at:at + len(blob)], blob)
        self.assertEqual(len(self.wmf), emu + 0x8000 + len((HERE / 'MN3O.CCB').read_bytes()))

    def test_qc_page_and_nvram(self):
        s = self.sym
        # DI : LD A,(SMEM) : DEC A : LD A,7 : JR Z,$+4 : LD A,#1F : LD BC,PW0 : OUT (C),A
        self.assertEqual(self.code('BOOTINIT', 19, 5),
                         bytes((0xF3, 0x3A, s['SMEM'] & 255, s['SMEM'] >> 8, 0x3D, 0x3E, 7,
                                0x28, 2, 0x3E, 0x1F, 0x01, 0xAF, 0x10, 0xED, 0x79,
                                0x21, 0x00, 0xC0)))
        nv = bytes((0x06, 0xBF, 0xED, 0x79,                     # reg #10 = drive
                    0x06, 0xDF, 0x1E, 0x15, 0xED, 0x59, 0x06, 0xBF, 0xED, 0x79,  # #15 = drive
                    0x06, 0xDF, 0x3E, 0x16, 0xED, 0x79, 0x06, 0xBF, 0x3E, 0x01, 0xED, 0x79,
                    0xC9))
        boot = self.code('BOOTINIT', 0x50)
        self.assertIn(nv, boot)
        self.assertIn(bytes((0x01, 0xFD, 0x7F, 0x3E, 0xD7, 0xED, 0x79, 0xC3, 0x00, 0xC0)),
                      self.wmf[BINAR:BINAR + 0xC00])

    def test_ext_from_alt_a(self):
        ext = self.sym['EXT']
        self.assertEqual(self.code('PLUGIN', 5), bytes((0x08, 0x32, ext & 255, ext >> 8, 0x08)))

    def check(self, device):
        """CHECK for a file on device: (where it stops, Z, MCZ)."""
        s = self.sym
        cpu = z80.Z80Machine()
        cpu.set_memory_block(CODOFF, self.wmf[BINAR:BINAR + 0x4000])
        cpu.set_memory_block(0x6006, b'\xC9')                  # WLD: RET
        cpu.set_memory_block(DESC + 29, bytes((device,)))
        # LD IX,DESC : CALL CHECK
        cpu.set_memory_block(CALLER, bytes((0xDD, 0x21, DESC & 255, DESC >> 8,
                                            0xCD, s['CHECK'] & 255, s['CHECK'] >> 8)))
        stops = {CALLER + 7: 'return', s['PRWOW']: 'error'}
        for a in stops:
            cpu.set_breakpoint(a)
        cpu.pc, cpu.sp = CALLER, STACK
        for _ in range(50):
            cpu.ticks_to_stop = 100000
            cpu.run()
            if cpu.pc in stops:
                break
        self.assertIn(cpu.pc, stops, f'PC=#{cpu.pc:04X}')
        return stops[cpu.pc], bool(cpu.f & 0x40), cpu.memory[s['MCZ']]

    def test_devices(self):
        for device, drv in ((0, 1), (1, 3), (5, 2), (6, 8)):
            with self.subTest(device=device):
                self.assertEqual(self.check(device), ('return', True, drv))
        for device in (2, 3, 4):
            with self.subTest(device=device):
                self.assertEqual(self.check(device)[0], 'error')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='Build')
    args, rest = ap.parse_known_args()
    OUT = Path(args.out)
    unittest.main(argv=[sys.argv[0]] + rest)

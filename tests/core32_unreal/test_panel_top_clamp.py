"""Верх списка панели после перечитывания каталога (FOLD, MD20).

FOLD после NEWDIR поправляет верх списка (SOW +16), если он не меньше числа
записей (+18): каталог мог стать короче (удаление, плагин, другой компьютер
по сети). Сравнение было побайтным: верх #012C при #00C8 записях
проходил по младшему байту (#2C < #C8) и оставался за концом списка.

Исполняется собранная процедура (Build/boot.payload.bin, метка FOLD+3 —
L6011_29 в boot.sym) на окне SOW в памяти.
"""
import re
import unittest
from pathlib import Path

import z80

ROOT = Path(__file__).resolve().parents[2]
PAYLOAD = ROOT / 'Build/boot.payload.bin'
BASE = 0x6011
SYMBOL_RE = re.compile(r'^([^:]+):\s+EQU\s+0x([0-9A-Fa-f]+)$')
STACK, STOP, SOW = 0x5F00, 0xFF00, 0x5000


def symbols(path):
    out = {}
    for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
        match = SYMBOL_RE.match(line.strip())
        if match:
            out[match.group(1)] = int(match.group(2), 16)
    return out


CLAMP = symbols(ROOT / 'Build/boot.sym')['L6011_29']


class PanelTopClamp(unittest.TestCase):
    def clamp(self, top, count, height=24, separator=2):
        cpu = z80.Z80Machine()
        cpu.set_memory_block(BASE, PAYLOAD.read_bytes())
        cpu.memory[SOW + 5] = height
        cpu.memory[SOW + 10] = separator
        cpu.memory[SOW + 16:SOW + 18] = top.to_bytes(2, 'little')
        cpu.memory[SOW + 18:SOW + 20] = count.to_bytes(2, 'little')
        cpu.ix, cpu.pc, cpu.sp = SOW, CLAMP, STACK
        cpu.memory[STACK:STACK + 2] = STOP.to_bytes(2, 'little')
        cpu.set_breakpoint(STOP)
        cpu.ticks_to_stop = 10000
        cpu.run()
        self.assertEqual(cpu.pc, STOP)
        return int.from_bytes(bytes(cpu.memory[SOW + 16:SOW + 18]), 'little')

    def test_cases(self):
        rows = 24 - 2 - 2
        for top, count, want in (
                (0, 10, 0), (5, 10, 5), (9, 10, 9),            # внутри списка
                (10, 10, 0), (50, 10, 0),                       # за концом, мало записей
                (300, 100, 100 - rows), (250, 250, 250 - rows),
                (0x012C, 0x00C8, 0x00C8 - rows),                # младший байт меньше
                (0x0201, 0x0150, 0x0150 - rows),
                (0x00C8, 0x012C, 0x00C8),                       # старший байт меньше
                (0x0150, 0x0151, 0x0150)):
            with self.subTest(top=top, count=count):
                self.assertEqual(self.clamp(top, count), want)


if __name__ == '__main__':
    unittest.main()

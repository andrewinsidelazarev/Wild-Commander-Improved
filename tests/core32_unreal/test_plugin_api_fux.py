"""API 82 (PB_PL) и адрес таблицы API в #6026, как в WC 1.11 KOSHI.

Его плагины (WPLAYER 1.89, TXTEDIT) читают из слова #6026 адрес таблицы FUX и
вызывают индикатор прогресса функцией 82: B=0 — PBINIT (IX — окно, DE — всего
объектов), B=1 — PBPRINT (HL — globY). Исполняется собранный код WC из
Build/boot.payload.bin: PLresCP копирует шлюз в #6020 (как при старте), затем
вызывается диспетчер API с A=82 до входа в PBINIT / PBPRINT.
"""
import re
import unittest
from pathlib import Path

import z80

ROOT = Path(__file__).resolve().parents[2]
PAYLOAD = ROOT / 'Build/boot.payload.bin'
BASE = 0x6011
SYMBOL_RE = re.compile(r'^([^:]+):\s+EQU\s+0x([0-9A-Fa-f]+)$')
STACK, STOP = 0x5F00, 0xFF00


def symbols(path):
    out = {}
    for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
        match = SYMBOL_RE.match(line.strip())
        if match:
            out[match.group(1)] = int(match.group(2), 16)
    return out


SYM = symbols(ROOT / 'Build/boot.sym')


class PluginApiFux(unittest.TestCase):
    def setUp(self):
        self.cpu = cpu = z80.Z80Machine()
        cpu.set_memory_block(BASE, PAYLOAD.read_bytes())
        self.run_to(SYM['WCINI.PLresCP'], [STOP])

    def run_to(self, address, stops, budget=200):
        cpu = self.cpu
        cpu.pc, cpu.sp = address, STACK
        cpu.memory[STACK:STACK + 2] = STOP.to_bytes(2, 'little')
        for s in stops:
            cpu.set_breakpoint(s)
        for _ in range(budget):
            cpu.ticks_to_stop = 100000
            cpu.run()
            if cpu.pc in stops:
                for s in stops:
                    cpu.clear_breakpoint(s)
                return cpu.pc
        self.fail(f'Z80 did not stop, PC=#{cpu.pc:04X}')

    def word(self, address):
        return self.cpu.memory[address] | self.cpu.memory[address + 1] << 8

    def test_fux_at_6026(self):
        self.assertEqual(self.word(0x6026), SYM['FUX'])

    def test_api_82_is_pb_pl(self):
        self.assertEqual(self.word(SYM['FUX'] + 82 * 2), SYM['PB_PL'])

    def call_82(self, b):
        cpu = self.cpu
        cpu.a, cpu.b, cpu.de, cpu.hl, cpu.ix = 82, b, 100, 7, 0x5000
        return self.run_to(SYM['FUN'], [SYM['PBINIT'], SYM['PBPRINT'], STOP])

    def test_b0_init(self):
        self.assertEqual(self.call_82(0), SYM['PBINIT'])
        self.assertEqual((self.cpu.de, self.cpu.ix), (100, 0x5000))

    def test_b1_print(self):
        self.assertEqual(self.call_82(1), SYM['PBPRINT'])
        self.assertEqual((self.cpu.hl, self.cpu.ix), (7, 0x5000))


if __name__ == '__main__':
    unittest.main()

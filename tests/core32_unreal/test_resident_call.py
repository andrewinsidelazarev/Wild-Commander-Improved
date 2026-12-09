"""Резидентный вызов #6028: CALL в чужую страницу плагина с возвратом.

docs/02 §4: A — относительная страница плагина, HL — адрес в окне #8000;
#6028 подключает страницу, вызывает HL, возвращает прежнюю страницу и
сохраняет все регистры, кроме A и HL. Исполняется собранный код WC из
Build/boot.payload.bin: PLresCP копирует шлюз в #6020 (как при старте), затем
плагин вызывает #6028. Порт страницы окна #8000 (#12AF) пишется в журнал.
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
PG8, PLGBASE = 0x6002, 0x7F15   # текущая страница #8000; база страниц плагина
TARGET, MARK = 0x8100, 0x5000


def symbols(path):
    out = {}
    for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
        match = SYMBOL_RE.match(line.strip())
        if match:
            out[match.group(1)] = int(match.group(2), 16)
    return out


SYM = symbols(ROOT / 'Build/boot.sym')


class ResidentCall(unittest.TestCase):
    def setUp(self):
        self.cpu = cpu = z80.Z80Machine()
        cpu.set_memory_block(BASE, PAYLOAD.read_bytes())
        self.pages = []
        cpu.set_output_callback(self.out)
        self.call(SYM['WCINI.PLresCP'])

    def out(self, port, value):
        if port == 0x12AF:
            self.pages.append(value)

    def call(self, address, budget=200):
        cpu = self.cpu
        cpu.pc, cpu.sp = address, STACK
        cpu.memory[STACK:STACK + 2] = STOP.to_bytes(2, 'little')
        cpu.set_breakpoint(STOP)
        for _ in range(budget):
            cpu.ticks_to_stop = 100000
            cpu.run()
            if cpu.pc == STOP:
                return
        self.fail(f'Z80 did not return, PC=#{cpu.pc:04X}')

    def test_call_in_plugin_page_and_back(self):
        cpu = self.cpu
        cpu.memory[PLGBASE] = 0x20
        cpu.memory[PG8] = 0x37                  # страница, из которой зовут
        # Процедура в окне #8000: LD A,#42 : LD (MARK),A : LD BC,#0000 : RET
        # (BC портит сама процедура, шлюз его не восстанавливает — проверяем
        # только, что шлюз сам ничего не портит до неё и после неё).
        cpu.memory[TARGET:TARGET + 6] = bytes((0x3E, 0x42, 0x32)) + MARK.to_bytes(2, 'little') + b'\xC9'
        cpu.a, cpu.hl, cpu.bc, cpu.de = 2, TARGET, 0x1234, 0x5678
        self.call(0x6028)
        self.assertEqual(cpu.memory[MARK], 0x42, 'процедура не выполнена')
        self.assertEqual(self.pages, [2 + 0x61 + 0x20, 0x37], 'страницы #8000')
        self.assertEqual(cpu.memory[PG8], 0x37)
        self.assertEqual((cpu.bc, cpu.de), (0x1234, 0x5678))

    def test_template_not_patched(self):
        """Шлюз правит свою копию в #6020, а не шаблон в WCINI."""
        cpu = self.cpu
        template = bytes(cpu.memory[SYM['WCINI.PLresJP']:SYM['WCINI.PLresJP'] + 40])
        cpu.memory[TARGET] = 0xC9
        cpu.a, cpu.hl = 0, TARGET
        self.call(0x6028)
        self.assertEqual(bytes(cpu.memory[SYM['WCINI.PLresJP']:SYM['WCINI.PLresJP'] + 40]), template)


if __name__ == '__main__':
    unittest.main()

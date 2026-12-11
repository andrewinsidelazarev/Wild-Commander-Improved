"""WPLAYER 1.91 (исходник KOSHI 1.89 с правками 1.91 по его бинарнику) в WC Improved.

- Заголовок: формат #10, 4 страницы, блоки код / плееры 1 / плееры 2 / резидент.
- Блоки плееров (PLAYERZ7, PLAYERS9) побайтно те же, что в поставлявшемся
  WPLAYER.WMF 1.81: звук модулей не меняется.
- DECODEx: при таблице API в #6026 (WC 1.11 KOSHI, Improved с API 82) вызовы
  PRSRW / PRIAT / CURSOR / TMRKDFL / MNGCVPL идут прямо в процедуры WC, иначе — через
  обёртки #6006.
- Чистка буфера за концом файла (1.91): только у файла меньше #6000 байт
  (старшее слово размера тоже), от LOBU+размер до #FFFF включительно.
- Режим плей листа по умолчанию — forward (как Mstep и 1.81).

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
# Андрей Карпов (andykarpov) - 2026-12-11 - begin (PR #14)
WLD = 0x6006
LOBU = 0xA000
# Андрей Карпов (andykarpov) - 2026-12-11 - end
SYMBOL_RE = re.compile(r'^([^:]+):\s+EQU\s+0x([0-9A-Fa-f]+)$')
OUT = Path('Build')


# Андрей Карпов (andykarpov) - 2026-12-11 - begin (PR #14)
def run(cpu, targets, budget=200):
    """До одного из адресов targets (на них стоят точки останова): run()
    возвращается и в конце кадра. Точка останова сразу за LDIR срабатывала бы
    на каждом его шаге: такой выход тест заменяет на JP STOP."""
    for _ in range(budget):
        cpu.ticks_to_stop = 1000000
        if cpu.run() & 2 and cpu.pc in targets:
            return cpu.pc
    raise AssertionError(f'Z80 did not stop, PC #{cpu.pc:04X}')
# Андрей Карпов (andykarpov) - 2026-12-11 - end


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
        # Claude - 2026-12-11 - begin
        # Резидент (страница 3) вырос с MTC: секторов в заголовке - по его длине.
        n = w[43]
        self.assertEqual(list(w[36:48]), [0, 16, 1, 32, 2, 9, 3, n, 0, 0, 0, 0])
        self.assertTrue((n - 1) * 512 < len(w) - PLAYERS_END <= n * 512,
                        'резидент: %d секторов в заголовке' % n)
        # Claude - 2026-12-11 - end

    # Андрей Карпов (andykarpov) - 2026-12-11 - begin (PR #14)
    def test_playlist_mode_default_forward(self):
        w = self.wmf
        par2 = 260 + w[260]
        self.assertEqual(w[par2 + 2:par2 + 6], b'mode')
        self.assertEqual(w[par2 + 1], 1, 'forward')
    # Андрей Карпов (andykarpov) - 2026-12-11 - end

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

    # Андрей Карпов (andykarpov) - 2026-12-11 - begin (PR #14)
    def machine(self):
        cpu = z80.Z80Machine()
        cpu.memory[WLD] = 0xC9
        cpu.sp = STACK
        cpu.memory[STACK:STACK + 2] = STOP.to_bytes(2, 'little')
        cpu.set_breakpoint(STOP)
        return cpu

    def main_page(self):
        return self.wmf[0x200:0x200 + 16 * 512]

    def clear_tail(self, size):
        cpu = self.machine()
        cpu.set_memory_block(0x8000, self.main_page())
        cpu.set_memory_block(LOBU, b'\x55' * 0x6000)
        cpu.memory[0x0000:0x0002] = b'\x77\x77'
        dade = self.sym['DADE']
        cpu.set_memory_block(dade, size.to_bytes(4, 'little'))
        simron = self.sym['SIMRON']
        cpu.set_memory_block(simron, bytes((0xC3, STOP & 255, STOP >> 8)))
        cpu.pc = self.sym['CLRTAIL']
        self.assertEqual(run(cpu, {STOP}), STOP)
        self.assertEqual(bytes(cpu.memory[0:2]), b'\x77\x77')
        return bytes(cpu.memory[LOBU:0x10000])

    def test_clear_tail(self):
        for size in (0, 1, 0x1234, 0x5FFE, 0x5FFF):
            with self.subTest(size=size):
                self.assertEqual(self.clear_tail(size), b'\x55' * size + bytes(0x6000 - size))
        for size in (0x6000, 0x7000, 0x10000 + 0x100, 0x10000, 0x23456):
            with self.subTest(size=size):
                self.assertEqual(self.clear_tail(size), b'\x55' * 0x6000, 'не чистить')
    # Андрей Карпов (andykarpov) - 2026-12-11 - end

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

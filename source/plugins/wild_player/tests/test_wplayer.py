"""WPLAYER 1.91 (исходник KOSHI 1.89 с правками 1.91 по его бинарнику) в WC Improved.

- Заголовок: формат #10, 4 страницы, блоки код / плееры 1 / плееры 2 / резидент.
- Блоки плееров (PLAYERZ7, PLAYERS9) побайтно те же, что в поставлявшемся
  WPLAYER.WMF 1.81: звук модулей не меняется.
- DECODEx: при таблице API в #6026 (WC 1.11 KOSHI, Improved с API 82) вызовы
  PRSRW / PRIAT / CURSOR / TMRKDFL / MNGCVPL идут прямо в процедуры WC, иначе — через
  обёртки #6006.
- SECBU (512 байт: путь, имя отмеченного файла, буфер обмена TS) лежит в
  основной странице, а не в системной странице WC (#5D00 у KOSHI). Окно
  Loading (резидент) берёт начало пути из неё через окно #C000; распаковщик
  Hrust 2.1 лежит в резиденте и работает из SECBU.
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
WLD = 0x6006
LOBU, FNAME = 0xA000, 0xA000 - 42
SYMBOL_RE = re.compile(r'^([^:]+):\s+EQU\s+0x([0-9A-Fa-f]+)$')
OUT = Path('Build')


def run(cpu, targets, budget=200):
    """До одного из адресов targets (на них стоят точки останова): run()
    возвращается и в конце кадра. Точка останова сразу за LDIR срабатывала бы
    на каждом его шаге: такой выход тест заменяет на JP STOP."""
    for _ in range(budget):
        cpu.ticks_to_stop = 1000000
        if cpu.run() & 2 and cpu.pc in targets:
            return cpu.pc
    raise AssertionError(f'Z80 did not stop, PC #{cpu.pc:04X}')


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
        self.assertEqual(list(w[36:48]), [0, 16, 1, 32, 2, 9, 3, 5, 0, 0, 0, 0])
        self.assertTrue(4 * 512 < len(w) - PLAYERS_END <= 5 * 512, 'резидент: 5 секторов')

    def test_playlist_mode_default_forward(self):
        w = self.wmf
        par2 = 260 + w[260]
        self.assertEqual(w[par2 + 2:par2 + 6], b'mode')
        self.assertEqual(w[par2 + 1], 1, 'forward')

    def test_secbu_in_main_page(self):
        s = self.sym
        self.assertTrue(0x8000 <= s['SECBU'] and s['SECBU'] + 512 <= s['END'] <= FNAME)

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

    def machine(self):
        cpu = z80.Z80Machine()
        cpu.memory[WLD] = 0xC9
        cpu.sp = STACK
        cpu.memory[STACK:STACK + 2] = STOP.to_bytes(2, 'little')
        cpu.set_breakpoint(STOP)
        return cpu

    def main_page(self):
        return self.wmf[0x200:0x200 + 16 * 512]

    def resident(self):
        return self.wmf[PLAYERS_END:]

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

    def run_dehr(self, pc, image, data):
        cpu = self.machine()
        cpu.set_memory_block(0x8000, image)
        cpu.set_memory_block(LOBU, data)
        cpu.pc, cpu.hl, cpu.de = pc, LOBU, LOBU
        self.assertEqual(run(cpu, {STOP}), STOP)
        return cpu

    def test_dehr_from_secbu(self):
        """DEHRx копирует распаковщик из резидента (окно #C000) в SECBU и даёт там
        тот же результат, что DEHR21.COD на своём прежнем месте в основной странице."""
        s = self.sym
        dehr = (Path(__file__).resolve().parent.parent / 'DEHR21.COD').read_bytes()
        res = self.resident()
        off = s['DEHR21'] - 0x8000
        self.assertEqual(res[off:off + len(dehr)], dehr)
        payload = bytes((i * 7 + i // 251) & 255 for i in range(0x4000))  # до #E000
        # Hrust 2.1 без сжатия: "hr2", флаги "1" + бит 7, длина, длина блока за
        # 8 байтами заголовка (так его берёт TRY0).
        data = b'hr2' + bytes((0xB1,)) + len(payload).to_bytes(2, 'little') \
            + len(payload).to_bytes(2, 'little') + payload
        old = 0x9D16
        image = bytearray(self.main_page())
        image[old - 0x8000:old - 0x8000 + len(dehr)] = dehr
        ref = self.run_dehr(old, image, data)
        cpu = self.run_dehr_new(res, data)
        self.assertEqual(bytes(cpu.memory[LOBU:0x10000]), bytes(ref.memory[LOBU:0x10000]))
        self.assertEqual(bytes(cpu.memory[s['SECBU']:s['SECBU'] + len(dehr)]), dehr)
        self.assertEqual(bytes(ref.memory[LOBU:LOBU + len(payload)]), payload)

    def run_dehr_new(self, res, data):
        """DEHRx с моделью окна #C000: API 0 ставит туда страницу резидента,
        API 65 (NP6) возвращает BUFFER — вторую часть LOBU."""
        cpu = self.machine()
        cpu.set_memory_block(0x8000, self.main_page())
        cpu.set_memory_block(LOBU, data)
        cpu.set_breakpoint(WLD)
        cpu.pc, cpu.hl, cpu.de = self.sym['DEHRx'], LOBU, LOBU
        buffer, calls = None, []
        while run(cpu, {STOP, WLD}) != STOP:
            calls.append(cpu.a)
            if cpu.a == 0:
                buffer = bytes(cpu.memory[0xC000:0x10000])
                cpu.set_memory_block(0xC000, res[:0x4000])
            elif cpu.a == 65:
                cpu.set_memory_block(0xC000, buffer)
            cpu.pc = cpu.memory[cpu.sp] | cpu.memory[cpu.sp + 1] << 8
            cpu.sp += 2
        self.assertEqual(calls, [0, 65])
        return cpu

    def loading(self, path):
        """LOADINGprwow в резиденте: путь из SECBU основной страницы (окно #C000)."""
        s = self.sym
        cpu = self.machine()
        cpu.set_memory_block(0x8000, self.resident())
        main = bytearray(self.main_page())
        secbu = s['SECBU'] - 0x8000
        main[secbu:secbu + 1 + len(path) + 1] = b'\x00' + path + b'\x00'
        cpu.set_memory_block(0xC000, bytes(main))
        cpu.clear_breakpoint(STOP)
        cpu.set_breakpoint(WLD)
        cpu.set_breakpoint(STOP)
        cpu.pc, cpu.de = s['LOADINGprwow'], s['SECBU'] + 1 + len(path)
        calls = []
        while cpu.pc != STOP:
            run(cpu, {STOP, WLD})
            if cpu.pc == STOP:
                break
            calls.append((cpu.a, cpu.hl, cpu.de, cpu.bc))
            if cpu.a == 1:  # PRWOW включает TXT в #C000
                cpu.set_memory_block(0xC000, b'\xEE' * 0x4000)
            cpu.pc = cpu.memory[cpu.sp] | cpu.memory[cpu.sp + 1] << 8
            cpu.sp += 2
        return cpu, calls

    def test_loading_path(self):
        s = self.sym
        # короче окна — по центру строки 1, длиннее — первые LOADW-2 = 68 знаков
        for path, de, n in ((b'MUSIC\\A.PT3', 0x0100 + (68 - 11) // 2 + 1, 11),
                            (bytes(range(0x30, 0x30 + 80)), 0x0101, 68)):
            with self.subTest(n=len(path)):
                cpu, calls = self.loading(path)
                self.assertEqual([c[0] for c in calls], [0, 1, 3])
                a, hl, de_, bc = calls[-1]
                self.assertEqual((hl, de_, bc), (s['LDPATH'], de, n))
                self.assertEqual(bytes(cpu.memory[hl:hl + n]), path[:n])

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

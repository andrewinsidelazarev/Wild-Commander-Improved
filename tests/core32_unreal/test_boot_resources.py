"""Ресурсы запуска из HR-потоков boot.$C (2026-09-26).

Шрифт FONT32L3 и пара распаковщиков MLZ50F+DEHR1M лежат в образе упакованными,
а VDAC (блок VDAC_RESOURCES) распаковывает их DEHR ядра (#5AAA): шрифт — в
страницы #01 и #09 с #C000, пару — в #01 с #FE00. Здесь исполняются настоящие
установщик WildDOS (он ставит ядро с DEHR) и сам блок VDAC с переключением
окна #C000 через порт #13AF; байты страниц сверяются с исходными файлами.
"""
from pathlib import Path
import re
import unittest

import z80

ROOT = Path(__file__).resolve().parents[2]
STOP = 0xFF00
FILL = {0x01: 0x5A, 0x09: 0x3C, 0xE8: 0xCC}


def symbols():
    text = (ROOT / 'Build/boot.sym').read_text(encoding='utf-8')
    return {m[1]: int(m[2], 16) for line in text.splitlines()
            if (m := re.match(r'^([^:]+):\s+EQU\s+(0x[0-9A-Fa-f]+)$', line))}


def ext_symbols():
    text = (ROOT / 'Build/CORE32_EXT.sym').read_text(encoding='utf-8')
    return {m[1]: int(m[2], 16) for line in text.splitlines()
            if (m := re.match(r'^([^:]+):\s+EQU\s+(0x[0-9A-Fa-f]+)$', line))}


def run_until(cpu, address):
    cpu.set_breakpoint(address)
    for _ in range(2000):
        cpu.ticks_to_stop = 100000
        if not cpu.run() & 2:
            continue
        if cpu.pc == address:
            cpu.clear_breakpoint(address)
            return
        raise AssertionError(('неожиданная остановка', hex(cpu.pc)))
    raise AssertionError(('не дошли', hex(cpu.pc), hex(address)))


class Machine:
    """Z80 с окном #C000 по страницам; прочие порты страниц записываются."""

    def __init__(self):
        self.sym = symbols()
        self.boot = (ROOT / 'exe/boot.$C').read_bytes()
        self.cpu = z80.Z80Machine()
        self.cpu.set_memory_block(0x6011, self.boot[17:])
        self.banks = {3: bytes(self.cpu.memory[0xC000:])}
        for page, value in FILL.items():
            self.banks[page] = bytes([value]) * 0x4000
        self.mapped = 3
        self.ports = []
        self.cpu.set_input_callback(self.inp)
        self.cpu.set_output_callback(self.out)

    def inp(self, port):
        assert port == 0x13AF, hex(port)
        return self.mapped

    def out(self, port, value):
        self.ports.append((port, value))
        if port != 0x13AF:
            return
        self.banks[self.mapped] = bytes(self.cpu.memory[0xC000:])
        self.cpu.set_memory_block(0xC000, self.banks[value])
        self.mapped = value

    def call(self, address, sp=0x5FFC, ix=0x1234):
        cpu = self.cpu
        cpu.sp, cpu.pc, cpu.ix = sp, address, ix
        cpu.memory[sp:sp + 2] = STOP.to_bytes(2, 'little')
        run_until(cpu, STOP)
        self.banks[self.mapped] = bytes(cpu.memory[0xC000:])

    def page(self, number):
        return self.banks[number]


class BootResources(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.m = Machine()
        m = cls.m
        m.call(m.sym['WDOS.INSTALL_WILDDOS'])           # ядро с DEHR и расширение
        assert m.mapped == 3
        cls.page2_before = bytes(m.cpu.memory[0x8000:0xC000])
        m.ports.clear()
        m.call(m.sym['WCINI.VDAC_RESOURCES'], sp=0x5FF0, ix=0x4321)
        cls.font = (ROOT / 'source/FONT32L3.CDB').read_bytes()
        cls.mlz = (ROOT / 'source/MLZ50F.CCB').read_bytes()
        cls.dehr = (ROOT / 'source/DEHR1M.CCB').read_bytes()

    def test_font_in_both_pages(self):
        for page in (0x01, 0x09):
            with self.subTest(page=hex(page)):
                self.assertEqual(self.m.page(page)[:0x800], self.font)

    def test_decoders_at_fe00(self):
        page = self.m.page(0x01)
        self.assertEqual(page[0x3E00:0x3EE9], self.mlz, 'MLZ50F по #FE00')
        self.assertEqual(page[0x3EE9:0x4000], self.dehr, 'DEHR1M по #FEE9')

    def test_both_extension_parts_installed(self):
        # С 2026-09-27 расширение — две части: вторая лежит в хвосте файла
        # (загрузочная страница окна #C000), установщик переносит её поток на
        # место потока части 1 и распаковывает в #E8, затем драйверы ядра — в
        # #E8, резидентный блок — на их место. Страница #E8 и ядро — побайтно.
        import runtime_image
        runtime = (ROOT / 'Build/CORE32_EXT.bin').read_bytes()
        core, page = runtime_image.expected_pages(self.m.boot, runtime, self.m.sym, ext_symbols())
        # С 2026-10-10 в #E8 — загрузочная часть, на месте оверлея FILEX — HALT.
        self.assertEqual(self.m.page(0xE8)[:len(page)], page)
        self.assertEqual(self.m.page(0xE8)[len(page):], bytes([FILL[0xE8]]) * (0x4000 - len(page)))
        self.assertEqual(bytes(self.m.cpu.memory[0x4000:0x4000 + len(core)]), core)

    def test_nothing_else_touched(self):
        self.assertEqual(self.m.page(0x01)[0x800:0x3E00], bytes([FILL[0x01]]) * (0x3E00 - 0x800))
        self.assertEqual(self.m.page(0x09)[0x800:], bytes([FILL[0x09]]) * (0x4000 - 0x800))
        self.assertEqual(bytes(self.m.cpu.memory[0x8000:0xC000]), self.page2_before,
                         'источники в окне #8000 не меняются')

    def test_wmf_installer_copies_before_reusing_extension_bss(self):
        # Исполняем установщик, затем затираем одноразовый источник рабочими
        # данными. Резидент обязан быть независимой точной копией.
        m = Machine()
        m.call(m.sym['WDOS.INSTALL_WILDDOS'])
        expected = (ROOT / 'Build/WMF_RUNTIME.bin').read_bytes()
        self.assertEqual(bytes(m.cpu.memory[0x5300:0x5300 + len(expected)]), expected)
        ext = ext_symbols()
        page = bytearray(m.banks[0xE8])
        first = ext['WDOS_EXT.RUNTIME_END'] - 0xC000
        last = ext['WDOS_EXT.BSS_END'] - 0xC000
        page[first:last] = bytes([0xA5]) * (last - first)
        m.banks[0xE8] = bytes(page)
        self.assertEqual(bytes(m.cpu.memory[0x5300:0x5300 + len(expected)]), expected)
        self.assertLessEqual(0x5300 + len(expected), 0x5AAA)

    def test_registers_and_pages(self):
        cpu = self.m.cpu
        self.assertEqual(cpu.ix, 0x4321, 'IX сохранён')
        self.assertEqual(cpu.sp, 0x5FF2, 'стек сбалансирован')
        self.assertEqual(self.m.mapped, 0x09, 'в #C000 — последняя страница шрифта, как прежде')
        self.assertEqual([p for p in self.m.ports if p[0] == 0x13AF], [(0x13AF, 0x01), (0x13AF, 0x09)])
        self.assertIn((0x10AF, 0xF0), self.m.ports, 'MNG0: окно #0000 — PNLPG')

    def test_packed_streams_are_smaller(self):
        sym = self.m.sym
        font = sym['DECODERS_PACKED'] - sym['FONT32L3_PACKED']
        decoders = sym['LB59F'] - sym['DECODERS_PACKED']
        self.assertLess(font, 0x800)
        self.assertLess(decoders, 0x200)
        self.assertLessEqual(sym['WDOS_EXTENSION_PACKED_END'], 0xBF60)


class TruncatedLoad(unittest.TestCase):
    """Файл дочитан не до конца (2026-09-27): загрузчик с прежним пределом
    в 124 сектора оставил бы на месте части 2 расширения чужие байты, и DEHR
    развернул бы их в #E8. Установщик сверяет метку сборки за потоком части 2
    (WDOS_EXTENSION2_MARK): нет её — красный бордюр (порт #FE, 2) и DI:HALT;
    часть 2 не распаковывается, резидентный блок не ставится."""

    def install(self, sectors):
        m = Machine()
        m.cpu.memory[0x6011:0x10000] = bytes(0x10000 - 0x6011)
        m.cpu.set_memory_block(0x6011, m.boot[17:17 + sectors * 256])
        m.banks[3] = bytes(m.cpu.memory[0xC000:])
        cpu = m.cpu
        halt = m.sym['WDOS_TAIL_MISSING'] + 5                  # DI, LD A,2, OUT (#FE),A — HALT
        cpu.sp, cpu.pc, cpu.ix = 0x5FFC, m.sym['WDOS.INSTALL_WILDDOS'], 0x1234
        cpu.memory[0x5FFC:0x5FFE] = STOP.to_bytes(2, 'little')
        for point in (halt, STOP):
            cpu.set_breakpoint(point)
        for _ in range(2000):
            cpu.ticks_to_stop = 100000
            if cpu.run() & 2 and cpu.pc in (halt, STOP):
                break
        return m, cpu.pc == halt

    def test_whole_file_installs(self):
        # Последний сектор Hobeta не добит (boot.$C — до 32768 байт): весь файл —
        # это и неполный последний сектор.
        m, halted = self.install(-(-(len(Machine().boot) - 17) // 256))
        self.assertFalse(halted)
        self.assertNotIn((0x02FE, 2), m.ports)

    def test_short_file_stops(self):
        # С 2026-09-27 метка сверяется до любой распаковки: у недочитанного
        # файла чужие байты и на месте потока кода ядра — не ставится ничего.
        whole = -(-(len(Machine().boot) - 17) // 256)
        for sectors in (whole - 4, whole - 1):                   # без хвоста потока и без метки
            with self.subTest(sectors=sectors):
                m, halted = self.install(sectors)
                self.assertTrue(halted, 'установщик не остановился')
                self.assertIn((0x02FE, 2), m.ports, 'бордюр не красный')
                self.assertEqual(bytes(m.cpu._Z80State__iff1)[0], 0, 'остановка без DI')
                self.assertEqual(m.page(0xE8), bytes([FILL[0xE8]]) * 0x4000,
                                 'расширение распаковано из чужих байт')
                packed = m.sym['WDOS_EXTENSION_PACKED']
                self.assertEqual(bytes(m.cpu.memory[packed:packed + 256]),
                                 m.boot[packed - 0x6000:packed - 0x6000 + 256],
                                 'чужой хвост перенесён на место потока части 1')
                self.assertEqual(bytes(m.cpu.memory[0x4000:0x5BF2]), bytes(0x1BF2),
                                 'ядро поставлено из недочитанного файла')


class ClusterLoad(unittest.TestCase):
    """boot.$C не длиннее 32768 байт (2026-09-27). BIOS TS-Conf читает файл
    целыми кластерами с #6000: при кластере 32 КиБ второй кластер (64 КиБ с
    #6000) через #FFFF затирал #0000..#5FFF — экран, системные переменные и
    стек BIOS в странице 5, и машина падала до старта WC (стенд combo64:
    35345 байт, два кластера; опыт с меткой в остатке второго кластера нашёл
    её и за концом файла, и в #4000..#5FFF). Граница частей расширения — по
    месту: поток части 1 занимает всё до #BF60, остаток — в хвосте."""

    def test_file_fits_one_32k_cluster(self):
        boot = (ROOT / 'exe/boot.$C').read_bytes()
        self.assertLessEqual(len(boot), 0x8000)
        for size in (512 << k for k in range(7)):              # 512 байт .. 32 КиБ
            with self.subTest(кластер=size):
                loaded = -(-len(boot) // size) * size
                self.assertLessEqual(0x6000 + loaded, 0xE000, 'загрузка вышла за #DFFF')

    def test_header_counts_the_partial_sector(self):
        boot = (ROOT / 'exe/boot.$C').read_bytes()
        sym = symbols()
        length = sym['WDOS_BOOT_TAIL_END'] - 0x6011
        self.assertEqual(len(boot), 17 + length, 'последний сектор добит или файл обрезан')
        self.assertEqual(int.from_bytes(boot[11:13], 'little'), length)
        self.assertEqual(boot[14], -(-length // 256))
        self.assertEqual(int.from_bytes(boot[15:17], 'little'), (sum(boot[:15]) * 257 + 105) & 0xFFFF)

    def test_part1_stream_fills_its_room(self):
        # Граница — наибольшая, при которой поток части 1 ещё влезает до #BF60:
        # иначе хвост был бы длиннее, чем нужно.
        sym = symbols()
        room = 0xBF60 - sym['WDOS_EXTENSION_PACKED_END']
        self.assertGreaterEqual(room, 0)
        # Claude - 2026-10-10: с оверлеем FILEX расширение помещается в часть 1
        # почти целиком; тогда границу держит не место, а то, что поток части 2
        # не длиннее её данных (split_extension.py) — хвост короткий.
        part2 = len((ROOT / 'Build/CORE32_EXT_BOOT.bin').read_bytes()) - (sym['WDOS_EXT_PART2_START'] - 0xC000)
        self.assertTrue(room < 64 or part2 <= 256,
                        f'поток части 1 не занял своё место ({room}), а хвост длинный ({part2})')
        self.assertLessEqual(sym['WDOS_BOOT_TAIL_END'], 0xE000)


class PackedCore(unittest.TestCase):
    """Код ядра CORE32 в boot.$C — HR-потоком (2026-09-27): драйверы DR1..DR4 и
    DEHR лежат как есть, код #4000..DR1 разворачивает DEHR при установке. Так
    файл короче на ~1,1 КиБ — место под предел 32768 байт (ClusterLoad)."""

    def test_layout(self):
        import runtime_image
        m = Machine()
        sym, boot, core = m.sym, m.boot, runtime_image.core_image()
        raw = sym['WDOS.DR1'] - 0x4000
        at = sym['WDOS.CORE32'] - 0x6000
        self.assertEqual(boot[at:at + len(core) - raw], core[raw:], 'драйверы и DEHR — как есть')
        packed = sym['WDOS_CORE_PACKED'] - 0x6000
        self.assertEqual(boot[packed:packed + 2], b'HR')
        self.assertLess(sym['WDOS_EXTENSION2_PACKED'] - sym['WDOS_CORE_PACKED'], raw - 1000,
                        'поток кода ядра не короче кода')

    def test_installer_unpacks_the_code(self):
        import runtime_image
        m = Machine()
        m.call(m.sym['WDOS.INSTALL_WILDDOS'])
        code = sym_code = m.sym['WDOS.DR1'] - 0x4000
        self.assertEqual(bytes(m.cpu.memory[0x4000:0x4000 + code]), runtime_image.core_image()[:sym_code])


class DriverSwap(unittest.TestCase):
    """DOS_SWP (2026-09-27): упакованные драйверы DR1..DR4 установщик
    переносит в страницу #E8 (DRIVERS_E8), на их место в ядре — резидентный
    блок расширения. ID_UNPACK_DRIVER распаковывает из #E8 тот же поток, что
    прежде из ядра: драйвер по #3800 (DRVR) побайтно как DEHR прежних байт DRx
    из файла, SELDEV получает прежний A (0 — master, 1 — slave). Исполняются
    настоящие установщик, шлюз, DOS_SWP и DEHR; SELDEV (#3800 — вход только
    что распакованного драйвера) подменён."""

    FILL = 0xEE

    @classmethod
    def setUpClass(cls):
        cls.m = Machine()
        cls.m.call(cls.m.sym['WDOS.INSTALL_WILDDOS'])
        cls.e8 = cls.m.page(0xE8)

    def reference(self, name):
        """DEHR прежнего потока DRx ядра — без установщика и расширения."""
        import runtime_image
        sym = self.m.sym
        cpu = z80.Z80Machine()
        cpu.set_memory_block(0x4000, runtime_image.core_image())
        cpu.memory[0x3800:0x4000] = bytes([self.FILL]) * 0x800
        cpu.sp, cpu.pc, cpu.hl, cpu.de = 0x5FFC, sym['WDOS.DEHR'], sym['WDOS.' + name], 0x3800
        cpu.memory[0x5FFC:0x5FFE] = STOP.to_bytes(2, 'little')
        run_until(cpu, STOP)
        return bytes(cpu.memory[0x3800:0x4000])

    def swap(self, a):
        m, cpu = self.m, self.m.cpu
        cpu.memory[0x3800:0x4000] = bytes([self.FILL]) * 0x800
        cpu.sp, cpu.pc, cpu.a, cpu.ix = 0x5FFC, m.sym['WDOS.DOS_SWP'], a, 0x4321
        cpu.memory[0x5FFC:0x5FFE] = STOP.to_bytes(2, 'little')
        seldev = m.sym['WDOS.SELDEV']
        for point in (seldev, STOP):
            cpu.set_breakpoint(point)
        selected, driver = [], None
        try:
            for _ in range(2000):
                cpu.ticks_to_stop = 100000
                if not cpu.run() & 2:
                    continue
                if cpu.pc == STOP:
                    break
                assert cpu.pc == seldev, hex(cpu.pc)
                selected.append((cpu.a, m.mapped))
                driver = bytes(cpu.memory[0x3800:0x4000])
                sp = cpu.sp                               # RET из подменённого SELDEV
                cpu.pc, cpu.sp = cpu.memory[sp] | cpu.memory[sp + 1] << 8, sp + 2
            else:
                raise AssertionError('DOS_SWP не вернулся')
        finally:
            for point in (seldev, STOP):
                cpu.clear_breakpoint(point)
        return selected, driver

    def test_every_device_gets_the_same_driver(self):
        cases = ((0, 'DR1', 0), (1, 'DR2', 0), (2, 'DR3', 0), (3, 'DR4', 0),
                 (4, 'DR4', 1), (5, 'DR1', 1), (6, 'DR2', 1))
        references = {}
        for a, name, slave in cases:
            with self.subTest(a=a, driver=name):
                if name not in references:
                    references[name] = self.reference(name)
                    self.assertNotEqual(references[name], bytes([self.FILL]) * 0x800)
                selected, driver = self.swap(a)
                self.assertEqual(selected, [(slave, 3)], 'SELDEV: A и страница #C000')
                expected = bytearray(references[name])
                if name == 'DR2':
                    # Claude - 2026-10-11: входы чтения и записи SD-ZC (#380F,
                    # #3812, #3815) — через проверку вынутой карты (ZCG_*).
                    ext = ext_symbols()
                    for at, guard in ((0x3810, 'ZCG_RDDSE'), (0x3813, 'ZCG_SDDSE'), (0x3816, 'ZCG_RDD256')):
                        expected[at - 0x3800:at - 0x3800 + 2] = ext['WDOS_EXT.' + guard].to_bytes(2, 'little')
                self.assertEqual(driver, bytes(expected), 'драйвер по #3800')
                self.assertEqual((self.m.cpu.ix, self.m.cpu.sp), (0x4321, 0x5FFE), 'IX и стек')
                self.assertEqual(self.m.mapped, 3, 'страница вызывающего не возвращена')
                self.assertEqual(self.m.page(0xE8), self.e8, 'страница #E8 изменилась')

    def test_drivers_moved_whole(self):
        # Все четыре потока — в DRIVERS_E8 подряд, как были в ядре; в ядре на их
        # месте теперь только резидентный блок и его остаток прежних байт.
        ext = ext_symbols()
        sym = self.m.sym
        start, count = sym['WDOS.DR1'], sym['WDOS.DEHR'] - sym['WDOS.DR1']
        self.assertEqual(ext['WDOS_EXT.DRIVERS_LENGTH'], count)
        import runtime_image
        core = runtime_image.core_image()
        drivers = ext['WDOS_EXT.DRIVERS_E8'] - 0xC000
        self.assertEqual(self.e8[drivers:drivers + count], core[start - 0x4000:start - 0x4000 + count])


class Machine8(Machine):
    """Machine и окно #8000 по страницам (порт #12AF)."""

    def __init__(self):
        super().__init__()
        self.banks8 = {2: bytes(self.cpu.memory[0x8000:0xC000])}
        self.mapped8 = 2

    def inp(self, port):
        if port == 0x12AF:
            return self.mapped8
        return super().inp(port)

    def out(self, port, value):
        if port == 0x12AF:
            self.ports.append((port, value))
            self.banks8[self.mapped8] = bytes(self.cpu.memory[0x8000:0xC000])
            self.cpu.set_memory_block(0x8000, self.banks8[value])
            self.mapped8 = value
            return
        super().out(port, value)


class DriverSwapChs(DriverSwap):
    """Claude - 2026-11-17: после установки FILEX (OVERLAY_STATE=1) DOS_SWP
    распаковывает Nemo и SMUC в варианте с адресацией CHS (source/IDE_CHS.INC)
    из страницы FILEX — каталог FILEX_CHS_* сразу за его установщиком. На время
    DEHR страница FILEX стоит в окне #8000, потом окно получает прежнюю. NGS —
    прежний. Чужая метка каталога — штатные потоки.
    Claude - 2026-12-08: SD-ZC (оба слота, DR2) — оттуда же, в варианте со
    сверкой служебного сектора перед обратной записью (DSDZC_GUARD.bin), и его
    входы таблицы, как у штатного, — через проверку вынутой карты (ZCG_*)."""

    FILEX_PAGE = 0x70

    @classmethod
    def setUpClass(cls):
        cls.m = Machine8()
        m = cls.m
        m.call(m.sym['WDOS.INSTALL_WILDDOS'])
        cls.e8 = m.page(0xE8)
        ext = ext_symbols()
        cls.filex = (ROOT / 'Build/FILEX.WMF').read_bytes()[512:]
        m.banks8[cls.FILEX_PAGE] = cls.filex + bytes(0x4000 - len(cls.filex))
        m.banks8[0x33] = bytes([0x77]) * 0x4000
        m.cpu.memory[0x6A48] = cls.FILEX_PAGE                  # операнд шлюза API 77
        m.cpu.memory[ext['WDOS_EXT.RESIDENT_START']] = 1       # OVERLAY_STATE: FILEX поставлен
        cls.chs = {name: (ROOT / f'Build/driver-runtime/{name}_CHS.bin').read_bytes()
                   for name in ('DIDENEMO', 'DIDESMUC')}
        cls.guard = (ROOT / 'Build/driver-runtime/DSDZC_GUARD.bin').read_bytes()

    def swap_from(self, a, page8=0x33):
        m = self.m
        m.out(0x12AF, page8)
        m.ports.clear()
        selected, driver = self.swap(a)
        return selected, driver

    def test_every_device_gets_the_same_driver(self):
        cases = ((0, 'DIDENEMO', 0), (5, 'DIDENEMO', 1), (3, 'DIDESMUC', 0), (4, 'DIDESMUC', 1))
        for a, name, slave in cases:
            with self.subTest(a=a, driver=name):
                selected, driver = self.swap_from(a)
                self.assertEqual(selected, [(slave, 3)], 'SELDEV: A и страница #C000')
                image = self.chs[name]
                expected = image + bytes([self.FILL]) * (0x800 - len(image))
                self.assertEqual(driver, expected, 'драйвер с CHS по #3800')
                self.assertEqual((self.m.mapped8, self.m.mapped), (0x33, 3), 'окна #8000 и #C000 не возвращены')
                self.assertEqual([p for p in self.m.ports if p[0] == 0x12AF],
                                 [(0x12AF, self.FILEX_PAGE), (0x12AF, 0x33)])
                self.assertEqual(self.m.page(0xE8), self.e8, 'страница #E8 изменилась')
        ext = ext_symbols()
        for a, slave in ((1, 0), (6, 1)):
            with self.subTest(a=a, driver='DSDZC_GUARD'):
                selected, driver = self.swap_from(a)
                self.assertEqual(selected, [(slave, 3)], 'SELDEV: A и страница #C000')
                expected = bytearray(self.guard + bytes([self.FILL]) * (0x800 - len(self.guard)))
                for at, guard in ((0x3810, 'ZCG_RDDSE'), (0x3813, 'ZCG_SDDSE'), (0x3816, 'ZCG_RDD256')):
                    expected[at - 0x3800:at - 0x3800 + 2] = ext['WDOS_EXT.' + guard].to_bytes(2, 'little')
                self.assertEqual(driver, bytes(expected), 'SD-ZC со сверкой по #3800')
                self.assertEqual((self.m.mapped8, self.m.mapped), (0x33, 3), 'окна #8000 и #C000 не возвращены')
                self.assertEqual([p for p in self.m.ports if p[0] == 0x12AF],
                                 [(0x12AF, self.FILEX_PAGE), (0x12AF, 0x33)])
        with self.subTest(a=2, driver='DR3'):
            selected, driver = self.swap_from(2)
            reference = self.reference('DR3')
            self.assertEqual(driver[0x80:], reference[0x80:], 'NGS — штатный драйвер')
            self.assertEqual([p for p in self.m.ports if p[0] == 0x12AF], [], 'окно #8000 не трогается')

    def test_foreign_directory(self):
        m = self.m
        page = bytearray(m.banks8[self.FILEX_PAGE])
        page[0x0009] ^= 0xFF                                     # не та метка
        m.banks8[self.FILEX_PAGE] = bytes(page)
        try:
            selected, driver = self.swap_from(0)
            self.assertEqual(driver, self.reference('DR1'), 'Nemo — штатный поток')
            self.assertEqual(m.mapped8, 0x33)
            selected, driver = self.swap_from(1)
            self.assertEqual(driver[0x80:], self.reference('DR2')[0x80:], 'SD-ZC — штатный поток')
            self.assertEqual(m.mapped8, 0x33)
        finally:
            page[0x0009] ^= 0xFF
            m.banks8[self.FILEX_PAGE] = bytes(page)

    test_drivers_moved_whole = None                         # проверено в DriverSwap


# Claude - 2026-12-08
class ErrorText(unittest.TestCase):
    """Окно ошибки WC (WCFX.ERR0) печатает текст через ERR_TEXT (WCVLS): вариант
    SD-ZC отклонил запись по сверке CRC (признак SDZC_REFUSED в резидентном
    блоке) — признак снимается, «UNKNOWN ERROR!!» заменяется причиной; прочие
    тексты печатаются как есть. Исполняется настоящий код WC из boot.$C после
    установки ядра; остановка — на входе TXTPR."""

    TEXT = b'\x0eSD read CRC error: write cancelled\x00'

    @classmethod
    def setUpClass(cls):
        cls.m = Machine()
        cls.m.call(cls.m.sym['WDOS.INSTALL_WILDDOS'])
        cls.flag = cls.m.sym['WDOS_EXT.SDZC_REFUSED']
        cls.installed = cls.m.cpu.memory[cls.flag]

    def text(self, hl, flag):
        m, cpu = self.m, self.m.cpu
        cpu.memory[self.flag] = flag
        cpu.sp, cpu.pc, cpu.hl, cpu.de, cpu.ix = 0x5FF0, m.sym['ERR_TEXT'], hl, 0x0201, m.sym['ERWND']
        run_until(cpu, m.sym['TXTPR'])
        self.assertEqual((cpu.de, cpu.ix, cpu.sp), (0x0201, m.sym['ERWND'], 0x5FF0), 'вход TXTPR')
        return cpu.hl, cpu.memory[self.flag]

    def test_flag_is_clear_after_install(self):
        self.assertEqual(self.installed, 0)
        self.assertEqual(ext_symbols()['WDOS_EXT.RESIDENT_END'], self.flag + 1, 'последний байт блока')

    def test_err0_prints_through_the_choice(self):
        err0, target = self.m.sym['WCFX.ERR0'], self.m.sym['ERR_TEXT']
        code = bytes(self.m.cpu.memory[err0:err0 + 32])
        self.assertIn(bytes([0x11, 0x01, 0x02, 0xCD, target & 0xFF, target >> 8]), code)

    def test_refusal_names_the_cause(self):
        sym = self.m.sym
        self.assertEqual(self.text(sym['TER2X'], 1), (sym['TERCRC'], 0))
        at = sym['TERCRC']
        self.assertEqual(bytes(self.m.cpu.memory[at:at + len(self.TEXT)]), self.TEXT)

    def test_other_text_clears_the_flag(self):
        sym = self.m.sym
        self.assertEqual(self.text(sym['TER2'], 1), (sym['TER2'], 0))

    def test_without_refusal_nothing_changes(self):
        sym = self.m.sym
        self.assertEqual(self.text(sym['TER2X'], 0), (sym['TER2X'], 0))


if __name__ == '__main__':
    unittest.main(verbosity=2)

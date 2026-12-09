# Claude - 2026-12-08
"""Сверка сектора SD-ZC перед обратной записью (2026-12-08).

Вариант драйвера (source/DSDZC_GUARD.ASM) после 512 байт сектора забирает
CRC16 карты; сектор, прочитанный в #2000..#3FFF окна 0 (рабочие буферы
WildDOS), копируется DMA в служебную страницу вместе с этой суммой. При записи
из окна 0 сумма копии сверяется с CRC карты: не сошлась — записи нет, ABT=1
и признак SDZC_REFUSED=1 (окно ошибки WC пишет причину; его выбор текста —
test_boot_resources.ErrorText).

Здесь исполняются настоящие установщик FILEX.WMF (кладёт образ страницы и
зовёт ZG_INIT) и код варианта: ZCC_SECTOR — с HL за сектором и CRC в порту
#57, ZCC_SDDSE — с подменённым телом записи штатного драйвера (#3912).
DMA ОЗУ→ОЗУ — по портам TS-Conf #1AAF..#28AF. Сам обмен с картой проверен
на модели ПЛИС (Build/sdzc-guard-20261208).
"""
import random
import re
import unittest

import test_filex_overlay as fo

BUILD = fo.BUILD
GUARD_PAGE = 0xEB
CONTEXT_PAGE = 0x10                     # страница окна 0 (её тень — #6000)
STOP = fo.STOP


def symbols(name):
    return {m[1]: int(m[2], 16) for line in (BUILD / name).read_text(encoding='utf-8').splitlines()
            if (m := re.match(r'^([^:]+):\s+EQU\s+0x([0-9A-Fa-f]+)$', line))}


DRV = symbols('driver-runtime/DSDZC_GUARD.sym')
API = (fo.ROOT / 'source/CORE32_EXT_API.ASM').read_text(encoding='utf-8')
BLKNUM, ABT = 0x38D0, 0x384A
REFUSED = int(re.search(r'^SDZC_REFUSED\s+EQU\s+#([0-9A-Fa-f]+)', API, re.M)[1], 16)
WRITE_BODY = DRV['ZCC_WRITE_BODY']
TAGS = DRV['ZG_TAGS'] - 0xC000


def crc16(data):
    crc = 0
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = (crc << 1) ^ 0x1021 if crc & 0x8000 else crc << 1
            crc &= 0xFFFF
    return crc


class Stand(fo.Stand):
    """fo.Stand (FILEX по #8000, окно #C000 по #13AF) и: вариант SD-ZC по
    #3800, окно 0 — страница CONTEXT_PAGE, DMA ОЗУ→ОЗУ, порт карты #57."""

    def __init__(self, interrupts=True):
        super().__init__(interrupts)
        self.banks[GUARD_PAGE] = bytearray([0xA5]) * 0x4000   # мусор до установки
        self.cpu.set_input_callback(self.inp)
        self.cpu.memory[0x6000] = CONTEXT_PAGE
        guard = (BUILD / 'driver-runtime/DSDZC_GUARD.bin').read_bytes()
        self.cpu.memory[0x3800:0x3800 + len(guard)] = guard
        self.dma, self.copies, self.card, self.writes = {}, [], [], []
        self.rng = random.Random(1208)

    def inp(self, port):
        if port == 0x13AF:
            return self.mapped
        if port == 0x27AF:
            return 0x00                                     # DMA свободен
        if port == 0x0057:
            return self.card.pop(0) if self.card else 0xFF
        raise AssertionError(f'IN #{port:04X}')

    def out(self, port, value):
        if port & 0xFF == 0xAF and 0x1A <= port >> 8 <= 0x28:
            self.dma[port >> 8] = value
            if port >> 8 == 0x27:
                assert value == 1, 'DMA: только ОЗУ -> ОЗУ'
                self.run_dma()
            return
        super().out(port, value)

    def address(self, low, high):
        return (self.dma[high] & 0x3F) << 8 | self.dma[low] & 0xFE

    def byte(self, page, address, value=None):
        if page == CONTEXT_PAGE:
            at, memory = address, self.cpu.memory
        elif page == self.mapped:
            at, memory = 0xC000 + address, self.cpu.memory
        else:
            at, memory = address, self.banks[page]
        if value is None:
            return memory[at]
        memory[at] = value

    def run_dma(self):
        source, target = self.address(0x1A, 0x1B), self.address(0x1D, 0x1E)
        count = (self.dma[0x26] + 1) * 2 * (self.dma[0x28] + 1)
        self.copies.append((self.dma[0x1C], source, self.dma[0x1F], target, count))
        for i in range(count):
            self.byte(self.dma[0x1F], target + i, self.byte(self.dma[0x1C], source + i))

    def run(self, address, stubs=None, **regs):
        cpu = self.cpu
        stubs = stubs or {}
        for name, value in regs.items():
            setattr(cpu, name, value)
        cpu.pc, cpu.sp = address, fo.STACK
        cpu.memory[fo.STACK:fo.STACK + 2] = STOP.to_bytes(2, 'little')
        points = set(stubs) | {STOP}
        for point in points:
            cpu.set_breakpoint(point)
        try:
            for _ in range(200):
                cpu.ticks_to_stop = 1000000
                if not cpu.run() & 2:
                    continue
                if cpu.pc == STOP:
                    return
                assert cpu.pc in stubs, hex(cpu.pc)
                stubs[cpu.pc]()
                sp = cpu.sp                                 # RET подменённой процедуры
                cpu.pc, cpu.sp = cpu.memory[sp] | cpu.memory[sp + 1] << 8, sp + 2
                if cpu.pc == STOP:
                    return
            raise AssertionError(('не вернулся', hex(cpu.pc)))
        finally:
            for point in points:
                cpu.clear_breakpoint(point)

    def data(self):
        """Случайный сектор: у сектора из нулей CRC16 — #0000, «сумма» без
        отказа, пока настоящая ни разу не сходилась (ZG_SEEN)."""
        return bytes(self.rng.randrange(256) for _ in range(512))

    def position(self, lba):
        self.cpu.memory[BLKNUM:BLKNUM + 4] = lba.to_bytes(4, 'little')

    def read(self, lba, buffer, data=None, crc=None, index=0):
        """Конец приёма сектора: data — в буфере, crc — от карты (по умолчанию
        сумма самих данных). index — номер сектора внутри вызова чтения."""
        data = self.data() if data is None else data
        self.cpu.memory[buffer:buffer + 512] = data
        self.position(lba - index)
        self.cpu.memory[DRV['ZCC_INDEX']] = index
        crc = crc16(data) if crc is None else crc
        self.card = [crc >> 8, crc & 0xFF]
        self.run(DRV['ZCC_SECTOR'], hl=buffer + 512, bc=0x0057)
        self.assertion(self.cpu.hl == buffer + 512, 'HL после сектора')
        self.assertion(not self.card, 'CRC карты не забран')
        return data

    def write(self, lba, buffer, count=1):
        """ZCC_SDDSE: True — тело записи штатного драйвера вызвано."""
        self.position(lba)
        self.cpu.memory[ABT] = 0
        before = len(self.writes)
        self.run(DRV['ZCC_SDDSE'], {WRITE_BODY: lambda: self.writes.append(
            (self.cpu.a, self.cpu.hl, self.cpu.de))}, a=count, hl=buffer)
        wrote = len(self.writes) > before
        if wrote:
            self.assertion(self.writes[-1] == (count, buffer, lba & 0xFFFF), 'вход тела записи')
        else:
            self.assertion(self.cpu.a == 0xFF and not self.cpu.f & 0x40, 'отказ: A=#FF, NZ')
        return wrote

    @staticmethod
    def assertion(ok, text):
        if not ok:
            raise AssertionError(text)

    def tags(self):
        page = self.page(GUARD_PAGE)
        return [page[TAGS + 8 * i:TAGS + 8 * i + 8] for i in range(16)]


class Install(unittest.TestCase):

    def test_filex_carries_the_variant(self):
        wmf = (BUILD / 'FILEX.WMF').read_bytes()
        fx = fo.FX
        sdzc = int(re.search(r'^FILEX_CHS_SDZC\s+EQU\s+(\d+)', API, re.M)[1])
        at = 512 + fx['FILEX_CHS_DIR'] - 0xC000 + sdzc
        stream = int.from_bytes(wmf[at:at + 2], 'little')
        packed = (BUILD / 'driver-runtime/DSDZC_GUARD.CPD').read_bytes()
        self.assertEqual(stream, fx['FILEX_SDZC_GUARD_STREAM'] - 0xC000)
        self.assertEqual(wmf[512 + stream:512 + stream + len(packed)], packed)
        image = (BUILD / 'driver-runtime/SDZC_GUARD_PAGE.bin').read_bytes()
        page = 512 + fx['FILEX_SDZC_GUARD_PAGE'] - 0xC000
        self.assertEqual(wmf[page:page + len(image)], image)

    def test_installer_sets_up_the_page(self):
        s = Stand()
        self.assertEqual(s.install(), 0)
        page = s.page(GUARD_PAGE)
        image = (BUILD / 'driver-runtime/SDZC_GUARD_PAGE.bin').read_bytes()
        self.assertEqual(page[:len(image)], image, 'образ страницы с #C000')
        self.assertEqual(set(page[TAGS:TAGS + 0x100]), {0}, 'теги пусты')
        hi, lo = DRV['ZG_TABLE_HI'] - 0xC000, DRV['ZG_TABLE_LO'] - 0xC000
        for i in range(256):
            value = crc16([i])                              # таблица: CRC байта при сумме 0
            self.assertEqual((page[hi + i], page[lo + i]), (value >> 8, value & 0xFF), i)
        self.assertEqual(s.cpu.memory[fo.EXT['WDOS_EXT.OVERLAY_STATE']], 1)
        self.assertEqual(s.mapped, fo.OTHER_PAGE, 'окно #C000 возвращено')
        self.assertTrue(fo.iff(s.cpu))

    def test_interrupts_stay_disabled(self):
        s = Stand(interrupts=False)
        s.install()
        self.assertEqual(s.page(GUARD_PAGE)[0], DRV['ZG_MAGIC'])
        self.assertFalse(fo.iff(s.cpu))


class Guard(unittest.TestCase):

    def setUp(self):
        self.s = Stand()
        self.s.install()
        self.s.cpu.memory[REFUSED] = 0                      # как в резидентном блоке

    def test_good_read_is_written(self):
        s = self.s
        data = s.read(0x123456, 0x3200)
        page = s.page(GUARD_PAGE)
        self.assertEqual(len(s.copies), 1)
        source_page, source, target_page, target, count = s.copies[0]
        self.assertEqual((source_page, source, target_page, count), (CONTEXT_PAGE, 0x3200, GUARD_PAGE, 512))
        self.assertEqual(page[target:target + 512], data, 'копия сектора')
        s.cpu.memory[0x3210] ^= 0xFF                        # правка записи каталога
        self.assertTrue(s.write(0x123456, 0x3200))
        self.assertEqual(s.cpu.memory[ABT], 0)
        self.assertEqual(s.cpu.memory[REFUSED], 0, 'признака отказа нет')
        self.assertTrue(all(tag[0] == 0 for tag in s.tags()), 'тег погашен')

    def test_corrupt_read_is_refused(self):
        s = self.s
        good = s.data()
        bad = bytearray(good)
        bad[100] ^= 0x04
        s.read(0x91, 0x3200, bytes(bad), crc16(good))       # бит сбит по дороге
        self.assertFalse(s.write(0x91, 0x3200))
        self.assertEqual(s.cpu.memory[ABT], 1)
        self.assertEqual(s.cpu.memory[REFUSED], 1, 'признак для окна ошибки WC')
        s.read(0x91, 0x3200, good)                          # прочитали заново — верно
        self.assertTrue(s.write(0x91, 0x3200))
        self.assertEqual(s.cpu.memory[REFUSED], 1, 'снимает только окно ошибки')

    def test_corrupt_sum_is_refused(self):
        s = self.s
        data = s.data()
        s.read(0x99, 0x3200, data, crc16(data) ^ 0x1000)
        self.assertFalse(s.write(0x99, 0x3200))
        self.assertEqual(s.cpu.memory[REFUSED], 1)

    def test_buffers_outside_are_not_touched(self):
        s = self.s
        good = s.data()
        s.read(0x55, 0x1000, b'\x01' + good[1:], crc16(good))   # буфер списка/файла — без копии
        s.read(0x56, 0x3201, b'\x01' + good[1:], crc16(good))   # нечётный адрес — без копии
        self.assertEqual(s.copies, [])
        self.assertTrue(s.write(0x55, 0x1000))
        s.read(0x57, 0x3200, b'\x01' + good[1:], crc16(good))   # копия со сбоем
        self.assertTrue(s.write(0x57, 0x9000), 'запись не из окна 0 — без сверки')
        self.assertFalse(s.write(0x57, 0x3200))

    def test_other_slot_is_another_sector(self):
        s = self.s
        good = s.data()
        s.read(0x60, 0x3200, b'\x01' + good[1:], crc16(good))
        s.cpu.memory[DRV['ZCC_CS_OPERAND']] ^= 0x03          # второй слот SD-ZC
        try:
            self.assertTrue(s.write(0x60, 0x3200), 'тот же LBA другой карты')
        finally:
            s.cpu.memory[DRV['ZCC_CS_OPERAND']] ^= 0x03
        self.assertFalse(s.write(0x60, 0x3200))

    def test_fat_copy_survives_directory_search(self):
        s = self.s
        good = s.data()
        bad = bytes([good[0] ^ 0x80]) + good[1:]
        s.read(0x200, 0x3000, bad, crc16(good))             # сектор FAT в SECBU
        for i in range(9):
            s.read(0x300 + i, 0x3200)                       # поиск имени по каталогу
        self.assertFalse(s.write(0x200, 0x3000))

    def test_eight_other_reads_evict(self):
        s = self.s
        good = s.data()
        s.read(0x400, 0x3200, b'\x02' + good[1:], crc16(good))
        for i in range(8):
            s.read(0x500 + i, 0x3400)
        self.assertTrue(s.write(0x400, 0x3200), 'копии уже нет — запись без сверки')

    def test_two_sectors(self):
        s = self.s
        good = s.data()
        s.read(0x700, 0x3200)                               # один вызов чтения, сектор 0
        s.read(0x701, 0x3400, bytes([good[0] ^ 1]) + good[1:], crc16(good), index=1)
        self.assertFalse(s.write(0x700, 0x3200, 2), 'сбой во втором секторе записи')
        s.read(0x700, 0x3200)
        self.assertTrue(s.write(0x700, 0x3200, 1), 'первый — верный')

    def test_source_without_sum(self):
        # Эмулятор без CRC (#FFFF или #0000): пока настоящая сумма ни разу не
        # сходилась, расхождение с такой «суммой» — не отказ.
        s = self.s
        s.read(0x800, 0x3200, crc=0xFFFF)
        self.assertTrue(s.write(0x800, 0x3200))
        s.read(0x801, 0x3200, crc=0x0000)
        self.assertTrue(s.write(0x801, 0x3200))
        s.read(0x802, 0x3200)                               # настоящая сумма сошлась
        self.assertTrue(s.write(0x802, 0x3200))
        s.read(0x803, 0x3200, crc=0xFFFF)
        self.assertFalse(s.write(0x803, 0x3200), 'карта с суммой — #FFFF уже сбой')

    def test_page_without_mark_is_not_used(self):
        s = self.s
        good = s.data()
        s.read(0x900, 0x3200, b'\x03' + good[1:], crc16(good))
        s.banks[GUARD_PAGE][0] ^= 0xFF                      # страницу затёрли
        self.assertTrue(s.write(0x900, 0x3200))
        s.banks[GUARD_PAGE][0] ^= 0xFF                      # (стенд заменил объект страницы)
        self.assertFalse(s.write(0x900, 0x3200), 'тег без страницы не гасился')

    def test_caller_state_is_kept(self):
        for interrupts in (True, False):
            with self.subTest(interrupts=interrupts):
                s = Stand(interrupts)
                s.install()
                s.cpu.memory[0x3200:0x3400] = bytes(512)
                fo.iff(s.cpu, interrupts)
                s.read(0xA00, 0x3200)
                self.assertEqual((s.mapped, fo.iff(s.cpu)), (fo.OTHER_PAGE, interrupts))
                self.assertTrue(s.write(0xA00, 0x3200))
                self.assertEqual((s.mapped, fo.iff(s.cpu)), (fo.OTHER_PAGE, interrupts))


if __name__ == '__main__':
    unittest.main()

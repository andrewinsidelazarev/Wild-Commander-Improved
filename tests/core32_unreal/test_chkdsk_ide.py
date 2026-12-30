"""CHKDSK.WMF на дисках IDE: готовый плагин с настоящими драйверами WC.

Плагин узнаёт драйвер по адресам таблицы #3800 и читает диск через его копию,
поэтому плагин и драйверы проверяются только вместе: exe/WC/CHKDSK.WMF,
Build/driver-runtime и модель диска ATA из test_ide_chs. Модель WC — страницы,
семь функций API и DOS_SWP; прочие функции ничего не делают, остальное исполняет Z80.
"""
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import copy
import functools
import itertools
import os
import re
import struct
import sys
import time
import unittest
import unittest.mock

import z80

from test_ide_chs import Disk, Ports, image

ROOT = Path(__file__).resolve().parents[2]
if not __debug__:
    raise RuntimeError('проверки моделей — это assert: без -O и PYTHONOPTIMIZE')
PLUGIN = Path(os.environ.get('CHKDSK_WMF', ROOT / 'exe/WC/CHKDSK.WMF'))
WCAPI, DOS_SWP, PANEL, STACK = 0x6006, 0x401B, 0x7000, 0x5F00
EXIT = 0x7200                                       # сюда плагин возвращается в WC
API_BODY = 0x7100                                   # EX AF,AF' : RET — параметр функции из A'
PAGE0, PANEL_PAGE = 0x61, 0xF0                      # страница кода плагина, драйвер панели
WORK_PAGE = PAGE0 + 2                               # рабочая страница плагина: его копия драйвера
F_MNGC, F_PRWOW, F_TXTPR, F_ENKE, F_ESC, F_ANYK, F_MNG0 = 0x00, 0x01, 0x0B, 0x16, 0x17, 0x2D, 0x4E
RDDSE, SDDSE, ABT = 0x380F, 0x3812, 0x384A          # таблица драйвера: чтение, запись; признак отказа
NEMO, SMUC, SMUC_SLAVE, NEMO_SLAVE = 0, 3, 4, 5
FILES = 40


def volume(start, sectors):
    """Диск с одним разделом FAT32: каталог DIR и в нём FILES файлов по 3 сектора."""
    reserved, fats = 32, 2
    fat_size = -(-(sectors - reserved) // 129)
    data = reserved + fats * fat_size
    disk = bytearray((start + sectors) * 512)
    disk[446:462] = struct.pack('<B3sB3sII', 0, b'\1\1\0', 0x0B, b'\xFE\xFF\xFF', start, sectors)
    disk[510:512] = b'\x55\xAA'
    vol = bytearray(sectors * 512)
    vol[0:11] = b'\xEB\x58\x90MSDOS5.0'
    struct.pack_into('<HBHB', vol, 11, 512, 1, reserved, fats)
    vol[21] = 0xF8
    struct.pack_into('<II', vol, 32, sectors, fat_size)
    struct.pack_into('<IHH', vol, 44, 2, 1, 6)
    vol[82:90], vol[510:512] = b'FAT32   ', b'\x55\xAA'
    fat = {0: 0x0FFFFFF8, 1: 0x0FFFFFFF, 2: 0x0FFFFFFF}
    # Кластеры каталога — в дальнем конце тома, вразброс по головкам и цилиндрам.
    chain = [sectors - data - 5 - 97 * i for i in range(1 + FILES // 16)]
    for i, cluster in enumerate(chain):
        fat[cluster] = chain[i + 1] if i + 1 < len(chain) else 0x0FFFFFFF

    def entry(name, attribute, cluster, size):
        return struct.pack('<11sB8xH4xHI', name, attribute, cluster >> 16, cluster & 0xFFFF, size)

    def put(cluster, payload):
        at = (data + cluster - 2) * 512
        vol[at:at + len(payload)] = payload

    put(2, entry(b'DIR        ', 0x10, chain[0], 0))
    entries, free = [], 3
    for i in range(FILES):
        for n in range(3):
            fat[free + n] = free + n + 1 if n < 2 else 0x0FFFFFFF
        entries.append(entry(b'F%07dDAT' % i, 0x20, free, 1500))
        free += 3
    for i, cluster in enumerate(chain):
        put(cluster, b''.join(entries[16 * i:16 * i + 16]).ljust(512, b'\0'))
    for copy in range(fats):
        for cluster, value in fat.items():
            struct.pack_into('<I', vol, (reserved + copy * fat_size) * 512 + cluster * 4, value)
    disk[start * 512:] = vol
    return bytes(disk)


class Written(dict):
    """Записанные секторы; запись номер lose (0 — ни одна, -1 — каждая) теряется, кроме первых part байт."""

    def __init__(self, lose=0):
        super().__init__()
        self.lose, self.count, self.lost, self.part = lose, 0, False, 0
        self.marks = 0                              # из них — сектор с отметкой ремонта
        self.disk, self.idle = None, []             # записи, которые ничего не меняют

    def __setitem__(self, lba, sector):
        self.count += 1
        # Первый сектор копии FAT с отметкой ремонта пишется дважды: в начале (она может стоять с
        # прошлого раза) и в конце, уже со всеми ссылками (они могли и не измениться)
        mark = sector[4:8] == b'CKD\0' and lba in self.disk.fat_heads()
        self.marks += mark
        if self.disk.sector(lba) == sector and not (mark and self.marks <= 2):
            self.idle.append(lba)
        if self.lose in (self.count, -1):
            self.lost = True
            if self.part:
                super().__setitem__(lba, sector[:self.part] + bytes(self.disk.sector(lba)[self.part:]))
        else:
            super().__setitem__(lba, sector)


class VolumeDisk(Disk):
    """Диск с данными; busy — сколько опросов он занят после IDENTIFY и #91."""

    def __init__(self, payload, busy=0, reject91=False, lose_writes=False, quiet=False, fault=0, **geometry):
        super().__init__(sectors=len(payload) // 512 if geometry['lba'] else None, **geometry)
        self.payload, self.busy, self.wait, self.unit = payload, busy, 0, None
        self.reject91, self.written = reject91, Written(-1 if lose_writes else 0)
        self.written.disk = self
        self.quiet = quiet                          # о потерянной записи диск не сообщает
        self.fault, self.faulty = fault, False      # на каком обмене он сообщит об ошибке
        self.fault_status, self.failed_at = 0x51, 0     # ERR или DF и сколько было команд, считая эту
        self.stuck = False                          # после IDENTIFY занят до конца
        self.start = 0                              # начало тома: его задаёт Machine

    def fat_heads(self):
        """Первые секторы копий FAT; у тома из одних байтов — по его загрузочному сектору."""
        volume = self.payload
        if not isinstance(volume, Volume):
            reserved, fats = struct.unpack_from('<HB', volume, self.start * 512 + 14)
            size, = struct.unpack_from('<I', volume, self.start * 512 + 36)
            return [self.start + reserved + n * size for n in range(fats)]
        return [volume.start + volume.RESERVED + n * volume.fat_size for n in range(volume.fats)]

    def sector(self, lba):
        return self.written.get(lba) or self.payload[lba * 512:lba * 512 + 512].ljust(512, b'\0')

    def command(self, value):
        assert self.reg['drv'] >> 4 & 1 == self.unit, f'команда #{value:02X} — не тому диску'
        if value == 0x91 and self.reject91:
            self.commands.append(value)
            self.status, self.error = 0x51, 0x04    # ABRT: геометрия не принята
            return
        super().command(value)
        if value in (0xEC, 0x91):
            self.wait = self.busy
        if value in (0xEC, 0x20, 0x30) and self.fault:
            self.fault -= 1
            self.faulty = not self.fault

    def read_word(self):
        """Старый диск при ошибке чтения отдаёт сектор, каким он прочитался, и выставляет ERR."""
        faulty, word = self.faulty, super().read_word()
        if faulty and self.mode is None:
            self.faulty, self.status, self.error = False, self.fault_status, 0x40
            self.failed_at = len(self.commands)
        return word if not faulty or self.commands[-1] == 0xEC else 0

    def write_word(self, word):
        super().write_word(word)
        if self.written.lost:                       # данные приняты, но не записаны
            self.written.lost = False
            if not self.quiet:
                self.status, self.error = 0x51, 0x40
        if self.faulty and self.mode is None:
            self.faulty, self.status = False, 0x70    # записано, но с отказом устройства (DF)
            self.failed_at = len(self.commands)


class Machine:
    """WC вокруг плагина: окна W0 и W3 — страницами, API и DOS_SWP — перехватом."""

    def __init__(self, disk, device, driver, addtop, plugin=None):
        self.cpu, self.disk, self.device, self.driver = z80.Z80Machine(), disk, device, driver
        disk.unit = int(device in (NEMO_SLAVE, SMUC_SLAVE))
        disk.start = addtop
        self.ports = Ports(disk, device in (SMUC, SMUC_SLAVE))
        self.pages, self.window, self.texts, self.halts = {}, {0: 0, 3: 3}, [], 0
        self.enter = self.space = self.any = self.esc = False   # нажата клавиша (один опрос)
        self.refuse, self.gone = None, False        # на каком обмене откажет драйвер; и дальше тоже
        self.refused, self.after, self.last = '', 0, 0  # чем был отказ, обменов после него, прежний обмен
        self.fail = None                            # на каком подключении драйвера отказать
        self.keep = False                           # и остался ли в #6000 номер прежней страницы;
                                                    # None — страница подключилась, а номер 0
        self.broken = False                         # отказало, и не в начале, где есть вторая попытка
        self.exchanges = 0                          # вызовов RDDSE и SDDSE
        self.unpacked = False                       # DOS_SWP распаковал драйвер в рабочую страницу
        self.start = None                           # какие страницы были в окнах при входе
        cpu = self.cpu
        cpu.set_input_callback(self.read)
        cpu.set_output_callback(self.write)
        cpu.set_memory_block(0x8000, (plugin or PLUGIN).read_bytes()[512:])
        cpu.memory[WCAPI:WCAPI + 3] = b'\xC3' + API_BODY.to_bytes(2, 'little')
        cpu.memory[API_BODY:API_BODY + 2] = b'\x08\xC9'
        cpu.memory[DOS_SWP] = 0xC9
        cpu.memory[STACK:STACK + 2] = EXIT.to_bytes(2, 'little')
        cpu.memory[0x6002], cpu.memory[0x6003] = PAGE0, 3
        cpu.memory[0x38:0x3A] = b'\xFB\xC9'         # EI:RET
        cpu.memory[0x600E] = 25
        cpu.memory[PANEL + 27:PANEL + 30] = bytes((0, 1, device))
        page = bytearray(0x4000)
        page[0x3800:0x3800 + len(driver)] = driver
        page[0x38:0x3A] = b'\xFB\xC9'
        page[0x389E:0x38A2] = addtop.to_bytes(4, 'little')
        self.pages[PANEL_PAGE] = page
        cpu.pc, cpu.sp, cpu.ix = 0x8000, STACK, PANEL
        for address in (WCAPI, API_BODY + 1, DOS_SWP, EXIT, RDDSE, SDDSE):
            cpu.set_breakpoint(address)

    def map(self, window, page):
        memory, base = self.cpu.memory, window * 0x4000
        self.pages[self.window[window]] = bytearray(memory[base:base + 0x4000])
        memory[base:base + 0x4000] = bytes(self.pages.setdefault(page, bytearray(0x4000)))
        self.window[window] = page

    def read(self, port):
        if port == 0x27AF:
            return 0                                # DMA свободен
        if port == 0x7FFE and self.space:
            self.space = False
            return 0xFE                             # Space
        if self.ports.key(port) == 'cmd' and self.disk.stuck and self.disk.commands[-1:] == [0xEC] \
                and not self.disk.mode:
            return 0x80                             # ответ отдан, но BSY не снят
        if self.ports.key(port) == 'cmd' and self.disk.wait:
            self.disk.wait -= 1
            return 0x80                             # BSY
        return self.ports.read(port)

    def write(self, port, value):
        if port in (0x10AF, 0x13AF):
            self.map(0 if port == 0x10AF else 3, value)
        elif port & 0xFF != 0xAF:
            self.ports.write(port, value)

    def api(self):
        cpu, function = self.cpu, self.function
        if function in (F_MNGC, F_MNG0):            # A — номер страницы плагина
            page = cpu.a if cpu.a >= 0xFE else PAGE0 + cpu.a    # #FE — текстовый экран
            window = 0 if function else 3
            refused = window == 0 and self.fail == 1
            if not refused or self.keep is None:
                self.map(window, page)
            if not refused:
                cpu.memory[0x6000 + window] = page
            elif not self.keep:
                cpu.memory[0x6000] = 0
            if window == 0 and self.fail:
                self.fail -= 1
            if refused:                             # WC не подключил страницу
                self.broken = bool(self.last)
        elif function in (F_PRWOW, F_TXTPR):        # текст: у окна — по +16, иначе в HL
            at = cpu.hl
            if function == F_PRWOW:
                at = int.from_bytes(cpu.memory[cpu.ix + 16:cpu.ix + 18], 'little')
            if at:
                text = bytes(cpu.memory[at:at + 1200]).split(b'\0')[0]
                self.texts.append(text.decode('cp866'))
        cpu.f |= 0x40                               # Z: клавиша не нажата
        if function == F_ENKE and self.enter:
            self.enter = False
            cpu.f &= ~0x40
        if function == F_ANYK and self.any:
            self.any = False
            cpu.f &= ~0x40
        if function == F_ESC and self.esc:
            self.esc = False
            cpu.f &= ~0x40

    def press_enter(self):
        """Enter в отчёте: ремонт, затем снова ожидание клавиши. False — её никто не ждёт."""
        self.enter = True
        for _ in range(9):
            self.cpu.on_handle_active_int()
            if not self.run():
                return False
            if not self.enter:
                return True
        return False

    def press_space(self):
        """Space в отчёте: глубокая проверка, затем снова ожидание клавиши. False — её никто не ждёт."""
        self.space = True
        for _ in range(9):
            self.cpu.on_handle_active_int()
            if not self.run():
                return False
            if not self.space:
                return True
        return False

    def leave(self):
        """Любая клавиша в окне ошибки: выход в WC с его стеком, панелью и окнами."""
        self.any = True
        self.cpu.on_handle_active_int()
        return self.run() and (self.cpu.pc, self.cpu.sp, self.cpu.ix) == (EXIT, STACK + 2, PANEL) and \
            self.window in ({0: 0, 3: 0xFE}, self.start) and self.told()    # окно плагина открыто или ещё нет

    def told(self):
        """A при выходе: 3 — ремонт писал на диск, и WC перечитает панели; 0 — диск прежний."""
        return self.cpu.a == (3 if self.disk.written.count or self.refused == 'write' else 0)

    def close(self):
        """Выход в WC из отчёта или из окна ошибки."""
        self.esc = self.any = True
        for _ in range(9):
            self.cpu.on_handle_active_int()
            if not self.run():
                return False
            if self.cpu.pc == EXIT:
                return self.told()
        return False

    def reuse(self, closed):
        """Плагин уже в памяти: его код с данными и страницы — какими их оставил прошлый запуск."""
        self.cpu.set_memory_block(0x8000, bytes(closed.cpu.memory[0x8000:0xC000]))
        self.pages.update({page: bytearray(closed.pages[page]) for page in range(PAGE0 + 1, PAGE0 + 10)
                           if page in closed.pages})

    def exchange(self):
        """Отказ драйвера SD без обмена: ABT=1, A=#FF, буфер не тронут."""
        before, self.last = self.last, self.cpu.pc
        self.after += bool(self.refused or self.broken)
        if not self.refuse and not (self.gone and self.refuse == 0):
            return
        self.refuse = max(self.refuse - 1, 0)
        if not self.refuse:
            cpu = self.cpu
            # чтение сразу после записи — её проверка: не прочиталось — запись не подтверждена
            self.refused = self.refused or ('write' if SDDSE in (cpu.pc, before) else 'read')
            cpu.memory[ABT], cpu.a = 1, 0xFF
            cpu.pc = int.from_bytes(cpu.memory[cpu.sp:cpu.sp + 2], 'little')
            cpu.sp += 2

    def run(self, limit=4000000):
        """До ожидания клавиши (HALT в коде плагина) или выхода в WC; False — зависание."""
        cpu = self.cpu
        self.start = self.start or dict(self.window)
        for _ in range(limit):
            cpu.ticks_to_stop = 200000
            cpu.run()
            if cpu.halted:
                if cpu.pc >= 0x8000:
                    return True
                self.halts += 1                     # кадр, которого ждёт драйвер
                cpu.on_handle_active_int()          # IM 1: #0038 в копии драйвера
            elif cpu.pc == WCAPI:
                self.function = cpu.a
            elif cpu.pc == API_BODY + 1:
                self.api()
            elif cpu.pc == EXIT:
                return True
            elif cpu.pc in (RDDSE, SDDSE):
                assert self.unpacked and self.window[0] == WORK_PAGE, 'обмен не через свежий драйвер в рабочей странице'
                self.exchanges += 1
                self.exchange()
            elif cpu.pc == DOS_SWP:
                assert cpu.a == self.device and self.window[0] == WORK_PAGE
                self.unpacked = True
                cpu.memory[0x3800:0x3800 + len(self.driver)] = self.driver
                cpu.a = self.device in (NEMO_SLAVE, SMUC_SLAVE, 6)     # 6 — второй слот SD
                cpu.pc = 0x3800                     # SELDEV вернётся в плагин
        return False


ASK = '\r' + ' ' * 11 + '- backup-FAT: SPACE to check\r'     # копии FAT ещё не сверены: вместо числа прочерк


def number(text, caption):
    found = re.search(r'([\d ,]*\d|\?)[^\d\r\n?]*' + caption, text)     # число — из той же строки
    return found and (int(re.sub(r'\D', '', found[1])) if found[1] != '?' else '?')


class FastMachine(Machine):
    """Большие тома и карты Z-Controller: вместо обмена в драйвере Nemo или SD-ZC сектор передаётся
    целиком на входе RDDSE/SDDSE, и сверяется то, с чем драйвер начал бы обмен."""
    LTHL = 0x3864                                   # куда XPOZI кладёт адрес: LTHL и LTDE
    BLKNUM = 0x38D0                                 # и он же — для регистров IDE; за ним DRVRE
    ADDRESS = (*range(0x64, 0x68), *range(0xD0, 0xD5))      # эти байты драйвера — LTHL, LTDE, BLKNUM и DRVRE
    sectors = None                                  # адресует ли карта секторы: что было до запуска, если это проверяется

    @functools.cached_property
    def fixed(self):
        """Драйвер кусками, без байтов, которые он меняет сам: адреса сектора и, у SD, признака отказа и гнезда карты
        (LD A,гнездо и LD (#6015),A — признак адресации)."""
        own = {*self.ADDRESS, *(found.end() for found in re.finditer(rb'\x32(?=\x15\x60)', self.driver))}
        if self.device in (1, 6):                   # последняя из двух таких команд — CS_ON, а в CSH гнездо не выбирают
            own.add(self.driver.rindex(b'\x01\x77\x00\x3E') + 4)
        if self.device not in (NEMO, NEMO_SLAVE, SMUC, SMUC_SLAVE):
            own.add(ABT - 0x3800)
        cuts = [-1, *sorted(own), len(self.driver)]
        return [(0x3801 + a, bytes(self.driver[a + 1:b])) for a, b in zip(cuts, cuts[1:]) if b > a + 1]

    def exchange(self):
        cpu, disk = self.cpu, self.disk
        assert self.refuse is None and self.fail is None and not self.gone and not disk.fault \
            and not disk.written.lose, 'отказы — только в Machine'
        assert disk.lba, 'режим CHS — только в Machine: здесь драйвер до регистров не доходит'
        self.last = cpu.pc
        assert all(cpu.memory[at:at + len(code)] == code for at, code in self.fixed), 'драйвер испорчен'
        lba = int.from_bytes(cpu.memory[self.LTHL:self.LTHL + 4], 'little')
        assert cpu.a == 1 and lba < min(disk.total, len(disk.payload) // 512), 'обмен за концом диска'
        if self.device in (1, 6):                   # карта SD: адреса по секторам или по байтам
            assert cpu.memory[0x38D4] == cpu.memory[0x6015 if self.device == 1 else 0x6016], 'адресация карты не та'
            assert self.sectors in (None, cpu.memory[0x38D4]), 'карту перепутали с другой'
            sent = int.from_bytes(cpu.memory[self.BLKNUM:self.BLKNUM + 4], 'little')
            assert sent == lba and (cpu.memory[0x38D4] or lba < 1 << 23), 'карте уйдёт другой адрес'
            select = 0x3800 + self.driver.rindex(b'\x01\x77\x00\x3E') + 4    # CS_ON: LD BC,#0077:LD A,гнездо
            assert cpu.memory[select] == (0x01 if self.device == 1 else 0x0B), 'обмен пойдёт с другим гнездом'
        else:
            low, top, middle, high, drive = cpu.memory[self.BLKNUM:self.BLKNUM + 5]
            assert (self.device, drive) == (NEMO, 0xE0)
            assert low | middle << 8 | high << 16 | top << 24 == lba < 1 << 28, 'в регистры IDE пойдёт другой адрес'
        if cpu.pc == RDDSE:
            cpu.memory[cpu.hl:cpu.hl + 512] = disk.sector(lba)
        else:
            disk.written[lba] = bytes(cpu.memory[cpu.hl:cpu.hl + 512])
        cpu.a, cpu.hl, cpu.bc, cpu.de = 0, cpu.hl + 512 & 0xFFFF, 0xBCBC, 0xDEDE
        cpu._Z80State__alt_af[:] = b'\xAF\xAF'    # и в A' у настоящего драйвера остаётся своё; имени без __ у AF' в z80 нет
        cpu.pc = int.from_bytes(cpu.memory[cpu.sp:cpu.sp + 2], 'little')
        cpu.sp += 2


class NeoGS(Machine):
    """Карта в NeoGS: драйвер настоящий, служба SD на той стороне — по обмену через порты #BB и #B3."""
    LOAD, START, INIT, READ, WRITE = 0x14, 0x13, 0x20, 0x10, 0x12
    TOGS = 0x1F0                                                # служба в драйвере: #39F0 в source/DSDNGS.ASM
    ZEROS = {START: 1, READ: 2, WRITE: 2}                       # сколько команд 0 после каждой: перед следующей

    def __init__(self, volume, sdhc=True, alive=True, card=True):
        self.sdhc, self.alive, self.card = sdhc, alive, card    # карте нужен номер сектора, а не байта
        self.running, self.by_sector = alive, sdhc              # служба (сперва — от WC) запущена; какой адрес шлёт
        self.begin = []                                         # чем драйвер её останавливал: сброс, #F3, #1D
        self.op, self.got, self.out, self.log = 0, bytearray(), bytearray(), []
        self.service, self.driver = b'', bytes(image('DSDNGS'))
        self.busy = self.early = 0                              # опросов до приёма команды; ответ прочитан раньше
        self.gap = 0                                            # опросов до следующего байта сектора
        self.seen = False                                       # драйвер увидел в порту #BB, что байт уже там
        self.full = self.rushed = 0                             # байт данных ещё не принят; послан поверх него
        self.sent = self.zeros = self.wrong = 0                 # последняя команда, нулей после неё; не столько
                                                                # их или команда не вовремя
        self.ending = 0                                         # опросов, пока не принят завершающий 0
        self.command_open = self.data_open = False              # команда или байт посланы, а что их приняли,
                                                                # драйвер в порту #BB ещё не видел
        self.packets = []                                       # команды чтения и записи с их данными
        super().__init__(VolumeDisk(volume, **ChkdskOnIde.LBA), 2, image('DSDNGS'), volume.start)

    def sector_number(self, lba):
        address = lba if self.by_sector else lba * 512 & 0xFFFFFFFF
        return address if self.sdhc else address // 512

    def read(self, port):
        if port & 0xFF == 0xBB:
            state = self.state()
            self.seen = bool(state & 0x80 and self.out and self.op == self.READ)
            self.command_open = self.command_open and bool(state & 1)
            self.data_open = self.data_open and bool(state & 0x80)
            return state
        if port & 0xFF == 0xB3:
            self.early += bool(self.busy or self.gap or self.command_open and self.op != self.READ
                               or self.op == self.READ and not self.seen)
            self.seen = False                                   # следующего байта он ещё не видел
            if self.busy or self.gap:
                return 0xFF
            self.gap = int(self.op == self.READ)                # следующий байт служба положит не сразу
            return self.out.pop(0) if self.out else 0
        return super().read(port)

    def state(self):
        """Порт #BB: бит 0 — команда ещё не принята, бит 7 — в порту данных лежит байт, в ту сторону или в эту."""
        if self.ending:                                         # сектор ещё пишется на карту
            self.ending -= 1
            return 1
        if self.busy or self.full:
            state = bool(self.busy) | bool(self.full) << 7
            self.busy, self.full = max(self.busy - 1, 0), max(self.full - 1, 0)
            return state
        if self.gap:
            self.gap -= 1
            return 0
        return 0x80 if self.out and self.op == self.READ else 0

    def write(self, port, value):
        if port & 0xFF == 0x33:
            self.begin.append(('сброс', value))
            self.running = self.running and not value & 0x80
            return
        if port & 0xFF == 0xBB:
            if value in (0xF3, 0x1D):                           # #1D знает ПЗУ, а не служба
                self.begin.append(value)
                self.running = self.running and value != 0xF3
                self.out = bytearray([0x8B if value == 0x1D and self.alive and not self.running else 0])
            elif value == self.LOAD:
                self.got = self.got[-1:]                        # первый байт каждой пары — до команды
            elif value == self.START:                           # загружено то, что шло за командой #14
                self.service = bytes(self.got[:-1]) if self.sent == self.LOAD else b''
                self.got = self.got[-1:]
            elif value == self.INIT and self.running:
                self.log.append('INIT')
                self.by_sector, self.out = self.sdhc and self.card, bytearray([not self.card])
            elif value == self.INIT:                            # не та служба: в жизни драйвер ждал бы вечно
                self.log.append('INIT')
                self.out = bytearray([1])
            elif value:
                self.got = self.got[-1:]                        # счёт секторов идёт перед командой
            self.wrong += bool(self.ending)                     # а этого ждать обязан и драйвер
            self.wrong += bool(self.command_open and value)     # прежняя, может быть, ещё не принята
            # 0 после запуска новой службы можно и потерять: он ничего не значит
            self.command_open = bool(value) or self.sent != self.START
            if value:
                self.wrong += self.zeros != self.ZEROS.get(self.sent, 0)
                self.op, self.busy, self.sent, self.zeros, self.gap = value, 2, value, 0, 0
            else:
                self.zeros += 1
                self.ending = 2 * (self.sent in (self.READ, self.WRITE) and self.zeros == 2)
            return
        if port & 0xFF != 0xB3:
            return super().write(port, value)
        self.got.append(value)
        self.rushed += self.data_open
        self.data_open = True
        self.full = 2
        if self.op == self.START and len(self.got) == 2:
            # длина и адрес загрузки, сама служба и адрес запуска; о карте новая служба ничего не знает
            whole = (self.service[:4] == b'\0\x04\0\x40' and self.got == b'\0\x40'
                     and len(self.service) == 4 + 1024 and self.service[4:].startswith(self.driver[self.TOGS:]))
            self.running, self.by_sector = self.alive and whole, False
        if self.op not in (self.READ, self.WRITE) or not self.running:
            return
        if len(self.got) == 6:                                  # счёт, адрес и лишний байт
            self.lba = int.from_bytes(self.got[1:5], 'little')
            assert self.got[0] == 1 and self.card
            self.wrong += self.zeros != 1                       # лишний байт идёт сразу за командой 0
            if self.op == self.READ:                            # при записи порт занят, пока служба его не
                self.full = 0                                   # приняла, а здесь она сразу начинает отвечать
            self.log.append(('READ' if self.op == self.READ else 'WRITE', self.lba))
            if self.op == self.READ:
                self.packets.append((self.op, bytes(self.got)))
                self.out, self.gap = bytearray(self.disk.sector(self.sector_number(self.lba))), 3
        elif self.op == self.WRITE and len(self.got) == 6 + 512:
            self.packets.append((self.op, bytes(self.got)))
            self.disk.written[self.sector_number(self.lba)] = bytes(self.got[6:])
            self.op = self.full = 0


class NeoGSService:
    """Другая сторона обмена: сама служба SD (Z80 в NeoGS) и карта на её шине SPI."""

    def __init__(self, code, sdhc, disk, card=True):
        self.cpu, self.sdhc, self.disk, self.card = z80.Z80Machine(), sdhc, disk, card
        self.op, self.host, self.reply = 0, bytearray(), bytearray()    # от драйвера: команда, данные; ответ ему
        self.chosen, self.packet, self.line = False, bytearray(), bytearray()   # карта выбрана; ей; от неё
        self.block, self.tries, self.idle = None, 0, 0          # сектор, который ей пишут; сколько было ACMD41
        self.log = []                                           # что карта прочла и записала: команда, сектор
        self.app = False                                        # прошлой командой карте была CMD55
        self.full = self.lost = 0                               # опросов, пока драйвер не забрал байт; послан рано
        self.free = False                                       # служба увидела в порту #04, что байт забрали
        self.gap = self.early = 0                               # опросов до следующего байта драйвера; прочитан раньше
        self.seen = True                                        # служба увидела в порту #04, что байт уже там
        wait = 0x4000 + bytes(code).index(b'\xDB\x04\x0F\x30')   # CMD_CHK: IN A,(#04) : RRCA : JR NC,CMD_CHK
        self.wait = range(wait, wait + 5)                       # здесь служба ждёт новую команду
        self.cpu.set_memory_block(0x4000, code)
        self.cpu.set_input_callback(self.read)
        self.cpu.set_output_callback(self.write)
        self.cpu.pc = 0x4000
        self.command(0)                                         # запуск: до первой команды

    def command(self, op, data=b''):
        """Команда драйвера и байты за ней; ответ службы, когда она опять ждёт команду."""
        self.host, self.reply, self.idle, self.full = bytearray(data), bytearray(), 0, 0
        self.gap, self.seen = 0, True                           # первый байт драйвер шлёт до команды: он уже там
        self.size, self.zeros = len(data), NeoGS.ZEROS.get(op, 0)       # сколько команд 0 драйвер ещё пошлёт
        self.send(op)
        for _ in range(4000):
            self.cpu.ticks_to_stop = 20000
            self.cpu.run()
            if self.idle > 50 and self.cpu.pc in self.wait and not self.zeros:  # ждать она может и недосланный байт
                return bytes(self.reply)
        raise AssertionError('служба не закончила команду')

    def send(self, op):
        """Драйвер пишет команду в порт. Команда 0 занимает его так же, как любая другая, пока служба не отпустит."""
        self.op, self.held = op, True

    def zero(self):
        self.zeros -= 1
        self.send(0)

    def read(self, port):
        port &= 0xFF
        if port == 4:                                           # бит 0 — есть команда, бит 7 — в порту данных лежит
            mine = bool(self.host) and not self.gap             # байт: от драйвера или ему, если он ещё не забрал
            state = self.held | (mine or self.full > 0) << 7
            self.free = not state & 0x80
            self.idle += not state
            if self.full:
                self.full -= 1
                if not self.full and len(self.reply) == 512:    # сектор у драйвера: вторая команда 0
                    self.zero()
                return state
            self.seen, self.gap = mine, 0
            return state
        self.idle = 0
        if port == 5:                                           # этим чтением служба отпускает порт команд
            # увидев это, драйвер сразу забирает ответ на команду #20: байт уже должен лежать
            self.lost += self.held and self.op == NeoGS.INIT and not self.reply
            self.held = False
        elif port == 1:
            return self.op
        elif port == 2:
            self.early += not self.seen
            self.seen, self.gap = False, 1                      # следующий байт драйвер пошлёт не сразу
            byte = self.host.pop(0) if self.host else 0xFF
            if self.zeros and self.size - len(self.host) == 5 or self.zeros == 1 and self.size > 6 and not self.host:
                self.zero()                                     # первая команда 0 — за адресом, вторая — за сектором
            return byte
        elif port == 0x14 and self.card and self.chosen and self.line:
            return self.line.pop(0)
        return 0xFF

    def write(self, port, value):
        port, self.idle = port & 0xFF, 0
        if port == 3:
            self.reply.append(value)
            self.lost += not self.free                          # прежний байт драйвер, может быть, ещё не забрал
            self.free, self.full = False, 2
        elif port == 0x11:                                      # бит 7 = 0 — карта выбрана
            self.chosen = not value & 0x80
        elif port == 0x13 and self.chosen and self.card:
            if value != 0xFF or self.packet:                    # иначе — пустые такты до команды или данных
                self.packet.append(value)
            if self.block is not None:
                self.take()
            elif len(self.packet) == 6:
                self.line = bytearray(self.answer(self.packet[0] & 0x3F, int.from_bytes(self.packet[1:5], 'big')))
                self.packet.clear()

    def take(self):
        """Карта принимает сектор: #FE, 512 байт и два контрольных."""
        if len(self.packet) == 1 + 512 + 2:
            assert self.packet[0] == 0xFE, 'нет метки начала данных'
            self.disk[self.block], self.block = bytes(self.packet[1:513]), None
            self.packet.clear()
            self.line = bytearray(b'\xE5\0\0\xFF')             # принято; ещё занята; свободна

    def answer(self, command, argument):
        """Ответ карты: байт состояния (бит 0 — ещё не готова, бит 2 — такой команды нет) и то, что за ним."""
        app, self.app = self.app, command == 55
        if command == 0:
            return b'\xFF\x01'
        if command == 8:                                        # старая карта такой команды не знает
            return b'\x01\0\0' + (argument & 0xFFFF).to_bytes(2, 'big') if self.sdhc else b'\x05'
        if command == 55:
            return b'\x01'
        if command == 41 and not app:                           # ACMD41 — это CMD55 и сразу за ней CMD41
            return b'\x05'
        if command == 41:                                       # готова со второго раза, а большая — только если
            self.tries += 1                                     # служба сказала, что знает такие (бит 30)
            return b'\x01' if self.tries < 2 or self.sdhc and not argument >> 30 & 1 else b'\0'
        if command == 58:                                       # бит 30: карта большая, ей нужен номер сектора
            return b'\0\xC0\xFF\x80\0' if self.sdhc else b'\0\x80\xFF\x80\0'
        if command == 16:
            return b'\0' if argument == 512 else b'\x40'
        if command not in (17, 24) or not self.sdhc and argument % 512:
            return b'\x04'
        sector = argument if self.sdhc else argument // 512
        if sector not in self.disk:                             # адрес за концом карты
            return b'\x40'
        self.log.append((command, sector))
        if command == 24:
            self.block = sector
            return b'\0'
        return b'\0\xFF\xFE' + self.disk[sector] + b'\x12\x34'


class ChkdskOnIde(unittest.TestCase):
    """Отчёт обязан совпасть с содержимым диска, а не просто появиться."""

    CHS = dict(cylinders=160, heads=4, spt=17, lba=False)
    LBA = dict(cylinders=160, heads=4, spt=17, lba=True)

    def check(self, device, driver, geometry, busy=0):
        spt = geometry['spt']
        payload = volume(spt, 160 * 4 * 17 - spt)
        disk = VolumeDisk(payload, busy, **geometry)
        machine = Machine(disk, device, image(driver), spt)
        self.assertTrue(machine.run(), (device, driver, f'зависание, #{machine.cpu.pc:04X}'))
        report = machine.texts[-1]
        self.assertNotIn('Disk read error', report, (device, driver))
        sectors = 160 * 4 * 17 - spt
        clusters, used = sectors - 32 - 2 * -(-(sectors - 32) // 129), 1 + 3 + 3 * FILES
        for caption, value in (('KB total', clusters // 2), ('KB in +1 directories', 2), ('directories', 1),
                               ('KB in +%d user' % FILES, FILES * 1500 // 1024), ('user files', FILES),
                               ('KB available', (clusters - used) // 2), ('bytes in each', 512),
                               ('total allocation', clusters), ('available allocation', clusters - used),
                               ('lost', 0), ('orphaned', 0)):
            self.assertEqual(number(report, caption), value, (caption, report))
        self.assertIn(ASK, report)                              # копии ещё не сверены
        self.assertEqual(disk.written, {})
        self.assertNotIn(None, [start for _, start, _ in disk.addresses])
        return machine

    def test_lba_disk(self):
        for device, driver in ((NEMO, 'DIDENEMO'), (SMUC, 'DIDESMUC'),
                               (NEMO_SLAVE, 'DIDENEMO'), (SMUC_SLAVE, 'DIDESMUC')):
            for name in (driver, driver + '_CHS'):
                with self.subTest(name, device=device):
                    machine = self.check(device, name, self.LBA)
                    self.assertNotIn(0x91, machine.disk.commands)

    def test_chs_disk(self):
        for device, driver, drive in ((NEMO, 'DIDENEMO_CHS', 0xA0), (NEMO_SLAVE, 'DIDENEMO_CHS', 0xB0),
                                      (SMUC, 'DIDESMUC_CHS', 0xA0), (SMUC_SLAVE, 'DIDESMUC_CHS', 0xB0)):
            with self.subTest(device):
                machine = self.check(device, driver, self.CHS)
                self.assertEqual(machine.disk.init_params, [(4, 17)])
                self.assertEqual(machine.disk.reg['drv'] & 0xF0, drive)

    def test_repair(self):
        """Ремонт пишет туда же, откуда читал: после него диск равен исправному."""
        lost = (300, 301, 302, 4000, 9000)
        spt = 17
        good = volume(spt, 160 * 4 * 17 - spt)
        reserved, fat_size = struct.unpack_from('<H', good, spt * 512 + 14)[0], \
            struct.unpack_from('<I', good, spt * 512 + 36)[0]
        bad = bytearray(good)
        for i, cluster in enumerate(lost):
            for copy in range(2):
                struct.pack_into('<I', bad, (spt + reserved + copy * fat_size) * 512 + cluster * 4,
                                 (*lost, 0x0FFFFFFF)[i + 1])
        for device, driver, geometry in ((NEMO, 'DIDENEMO_CHS', self.LBA), (NEMO, 'DIDENEMO_CHS', self.CHS),
                                         (NEMO_SLAVE, 'DIDENEMO_CHS', self.CHS),
                                         (NEMO_SLAVE, 'DIDENEMO_CHS', self.LBA),
                                         (SMUC, 'DIDESMUC_CHS', self.LBA), (SMUC, 'DIDESMUC_CHS', self.CHS),
                                         (SMUC_SLAVE, 'DIDESMUC_CHS', self.LBA), (SMUC_SLAVE, 'DIDESMUC_CHS', self.CHS)):
            with self.subTest(device=device, lba=geometry['lba']):
                disk = VolumeDisk(bytes(bad), **geometry)
                machine = Machine(disk, device, image(driver), spt)
                self.assertTrue(machine.run())
                self.assertEqual(number(machine.texts[-1], 'lost'), len(lost))
                self.assertTrue(machine.press_enter())
                self.assertEqual(number(machine.texts[-1], 'lost'), 0, machine.texts[-1])
                self.assertTrue(disk.written)
                self.assertEqual(disk.span(0, disk.total), good)

    def test_busy_disk(self):
        """Диск занят несколько кадров: DEVINI ждёт через EI/HALT."""
        machine = self.check(NEMO, 'DIDENEMO_CHS', self.CHS, busy=5)
        self.assertGreater(machine.halts, 0)

    def test_bad_geometry_is_an_error(self):
        """Диск, с которым драйвер работать не может, — окно ошибки, а не зависание."""
        payload = volume(17, 160 * 4 * 17 - 17)
        for device, driver in ((NEMO, 'DIDENEMO_CHS'), (SMUC, 'DIDESMUC_CHS')):
            with self.subTest(driver):
                disk = VolumeDisk(payload, cylinders=10, heads=17, spt=17, lba=False)
                machine = Machine(disk, device, image(driver), 17)
                self.assertTrue(machine.run())
                self.assertIn('Disk read error', machine.texts[-1])
                self.assertEqual(disk.addresses, [])

    def test_zero_in_geometry(self):
        """Число цилиндров, головок или секторов — 0: в какое место диска попадёт сектор, неизвестно."""
        payload = volume(17, 160 * 4 * 17 - 17)
        for (device, driver), zero in itertools.product(((NEMO, 'DIDENEMO'), (NEMO, 'DIDENEMO_CHS'),
                                                         (SMUC, 'DIDESMUC'), (SMUC, 'DIDESMUC_CHS')),
                                                        ('cylinders', 'heads', 'spt')):
            with self.subTest(driver=driver, zero=zero):
                disk = VolumeDisk(payload, **{**self.CHS, zero: 0})
                machine = Machine(disk, device, image(driver), 17)
                self.assertTrue(machine.run(3000), 'зависание')
                self.assertIn('Disk read error', machine.texts[-1])
                self.assertFalse(set(disk.commands) & {0x20, 0x30}, 'чтение или запись')

    def test_refused_geometry(self):
        """Диск не принял геометрию (#91, ABRT): куда попадёт сектор, неизвестно."""
        disk = VolumeDisk(volume(17, 160 * 4 * 17 - 17), reject91=True, **self.CHS)
        machine = Machine(disk, NEMO, image('DIDENEMO_CHS'), 17)
        self.assertTrue(machine.run())
        self.assertIn('Disk read error', machine.texts[-1])
        self.assertEqual(disk.addresses, [])

    def test_error_of_identify(self):
        """IDENTIFY с ошибкой: его геометрии верить нельзя, а команда #91 стёрла бы ошибку."""
        for device, driver in ((NEMO, 'DIDENEMO_CHS'), (NEMO_SLAVE, 'DIDENEMO_CHS'),
                               (SMUC, 'DIDESMUC_CHS'), (SMUC_SLAVE, 'DIDESMUC_CHS')):
            for geometry, status in ((self.CHS, 0x51), (self.CHS, 0x70), (self.LBA, 0x51), (self.LBA, 0x70)):
                with self.subTest(device=device, lba=geometry['lba'], status=hex(status)):
                    disk = VolumeDisk(volume(17, 160 * 4 * 17 - 17), fault=1, **geometry)
                    disk.fault_status = status
                    machine = Machine(disk, device, image(driver), 17)
                    self.assertTrue(machine.run(), 'зависание')
                    self.assertIn('Disk read error', machine.texts[-1])
                    self.assertNotIn(0x91, disk.commands)
                    self.assertEqual(disk.addresses, [])

    def test_disk_stays_busy(self):
        """Диск отдал ответ на IDENTIFY и пропал: BSY не снимается никогда."""
        for device, driver in ((NEMO, 'DIDENEMO'), (SMUC, 'DIDESMUC')):
            with self.subTest(driver):
                disk = VolumeDisk(volume(17, 160 * 4 * 17 - 17), **self.LBA)
                disk.stuck = True
                machine = Machine(disk, device, image(driver), 17)
                self.assertTrue(machine.run(3000), 'зависание')
                self.assertIn('Disk read error', machine.texts[-1])
                self.assertEqual(disk.addresses, [])


def lfn(slot, last=False):
    """Запись длинного имени с чужой контрольной суммой."""
    return (bytes((slot | 0x40 * last,)) + b'A\0' * 5 + b'\x0F\0\x98' + b'A\0' * 6 + b'\0\0' + b'A\0' * 2)


def own_lfn(name, slot, last=False):
    """То же с суммой короткого имени name."""
    total = 0
    for char in name:
        total = ((total >> 1 | total << 7) + char) & 0xFF
    record = bytearray(lfn(slot, last))
    record[13] = total
    return bytes(record)


class Repair(unittest.TestCase):
    """Ремонт: после него диск обязан совпасть с ожидаемым побайтно."""

    START, SECTORS = 17, 7 * 4 * 17 - 17
    ROOT, SPARE = 2, 130                            # SPARE — свободный кластер

    def setUp(self):
        self.good = volume(self.START, self.SECTORS)
        self.reserved = 32
        self.fat_size = struct.unpack_from('<I', self.good, self.START * 512 + 36)[0]
        self.data = self.START + self.reserved + 2 * self.fat_size
        self.dir = struct.unpack_from('<H', self.good, self.at(self.ROOT) + 26)[0]
        self.assertEqual(self.fat(self.good, self.SPARE), 0)

    def at(self, cluster):
        return (self.data + cluster - 2) * 512

    def slot(self, cluster, copy=0):
        return (self.START + self.reserved + copy * self.fat_size) * 512 + cluster * 4

    def fat(self, disk, cluster, value=None, copies=(0, 1)):
        if value is None:
            return struct.unpack_from('<I', disk, self.slot(cluster))[0]
        for copy in copies:
            struct.pack_into('<I', disk, self.slot(cluster, copy), value)

    def check(self, disk, deep=False, enter=True, **faults):
        """Отчёт, при deep — Space, при enter — Enter; все отчёты и диск после."""
        media = VolumeDisk(bytes(disk), cylinders=7, heads=4, spt=17, lba=False, **faults)
        machine = Machine(media, NEMO, image('DIDENEMO_CHS'), self.START)
        self.assertTrue(machine.run(), 'зависание')
        reports = [machine.texts[-1]]
        if deep:
            exchanges, texts = machine.exchanges, len(machine.texts)
            self.assertTrue(machine.press_space(), 'зависание')
            self.assertGreater(machine.exchanges, exchanges, 'диск не читался')
            self.assertGreater(len(machine.texts), texts, 'нового отчёта нет')
            reports.append(machine.texts[-1])
        self.assertEqual(media.written, {})
        if enter:
            self.assertIn('ENTER', reports[-1])
            self.assertTrue(machine.press_enter(), 'зависание')
            reports.append(machine.texts[-1])
            if not faults:
                self.assertIn('Volume report', reports[-1])
        self.assertEqual(media.written.idle, [], 'записано то же, что и было')
        return reports, media.span(0, media.total)

    def equal(self, got, want):
        wrong = [i // 512 for i in range(0, len(want), 512) if got[i:i + 512] != want[i:i + 512]]
        self.assertEqual(wrong, [], 'секторы не те')

    def test_size_after_fat_sync(self):
        """Копии FAT различаются, и неверен размер: он чинится по выбранной копии, другая переписывается после."""
        bad, want = bytearray(self.good), bytearray(self.good)
        self.fat(bad, 0, 0, copies=(1,))
        struct.pack_into('<I', bad, self.at(self.dir) + 28, 7)
        struct.pack_into('<I', want, self.at(self.dir) + 28, 3 * 512)
        reports, disk = self.check(bad, deep=True)
        self.assertEqual(re.search(r'Bad-size:\s*(\d+)', reports[1])[1], '1')
        self.equal(disk, want)

    def test_backup_fat(self):
        """Вторая FAT отличается, заголовок цел: видно после Space, чинится Enter."""
        bad = bytearray(self.good)
        self.fat(bad, self.SPARE, 0x0FFFFFFF, copies=(1,))
        reports, disk = self.check(bad, deep=True)
        self.assertEqual([number(r, 'backup-FAT') for r in reports], [None, 1, 0])
        self.assertIn(ASK, reports[0])
        self.equal(disk, self.good)

    def test_directory_tail(self):
        """Кластеры каталога за маркером конца — его, а не потерянные."""
        for cluster in (self.ROOT, self.dir - 2 * 97):      # у DIR — последний
            with self.subTest(cluster):
                self.assertEqual(self.fat(self.good, cluster), 0x0FFFFFFF)
                bad = bytearray(self.good)
                self.fat(bad, cluster, self.SPARE)
                self.fat(bad, self.SPARE, 0x0FFFFFFF)
                for deep in (False, True):
                    reports, disk = self.check(bad, deep=deep, enter=False)
                    self.assertEqual(number(reports[-1], 'lost'), 0)
                    self.assertNotIn('ENTER', reports[-1])

    def test_directory_loop(self):
        """Петля в цепочке каталога: дерево обойдено не всё, освобождать нельзя."""
        bad = bytearray(self.good)
        self.fat(bad, self.dir, self.dir)
        bad[self.at(self.ROOT) + 32:self.at(self.ROOT) + 64] = \
            struct.pack('<11sB8xH4xHI', b'DIR2       ', 0x10, 0, self.SPARE, 0)
        self.fat(bad, self.SPARE, 0x0FFFFFFF)
        bad[self.at(self.SPARE):self.at(self.SPARE) + 32] = \
            struct.pack('<11sB8xH4xHI', b'LIVE    DAT', 0x20, 0, self.SPARE + 1, 512)
        self.fat(bad, self.SPARE + 1, 0x0FFFFFFF)
        reports, disk = self.check(bad, deep=True, enter=False)
        self.assertNotIn('ENTER', reports[-1])
        self.equal(disk, bad)
        self.assertIn('Directory tree is damaged', reports[-1])

    def entry(self, disk, slot, name, attr, cluster, size, directory=None):
        """Короткая запись в каталоге (по умолчанию — в корне)."""
        at = self.at(directory or self.ROOT) + slot * 32
        disk[at:at + 32] = struct.pack('<11sB8xH4xHI', name, attr, cluster >> 16, cluster & 0xFFFF, size)

    def test_two_paths(self):
        """К каталогу ведут два пути или он вложен в себя: не чинить, файлы целы."""
        for target in (self.dir, self.ROOT):
            with self.subTest(target):
                bad = bytearray(self.good)
                self.entry(bad, 1, b'DIR2       ', 0x10, target, 0)
                self.fat(bad, self.SPARE, 0x0FFFFFFF)       # и потерянный кластер
                reports, disk = self.check(bad, deep=True, enter=False)
                self.equal(disk, bad)
                self.assertIn('Directory tree is damaged', reports[-1])
                self.assertNotIn('ENTER', reports[-1])

    def test_file_on_directory(self):
        """Файл стоит на кластерах каталога: обрезается файл, а не каталог."""
        bad = bytearray(self.good)
        self.entry(bad, 1, b'FILE    DAT', 0x20, self.dir, 3 * 512)
        want = bytearray(self.good)
        self.entry(want, 1, b'FILE    DAT', 0x20, 0, 0)
        reports, disk = self.check(bad, deep=True)
        self.equal(disk, want)

    def test_file_loop(self):
        """Цепочка файла замкнута: она размыкается, верный размер остаётся."""
        bad = bytearray(self.good)
        self.entry(bad, 1, b'FILE    DAT', 0x20, self.SPARE, 700)
        self.fat(bad, self.SPARE, self.SPARE + 1)
        self.fat(bad, self.SPARE + 1, self.SPARE)
        want = bytearray(bad)
        self.fat(want, self.SPARE + 1, 0x0FFFFFFF)
        reports, disk = self.check(bad, deep=True)
        self.equal(disk, want)

    def test_file_without_chain(self):
        """Первого кластера нет на томе или размер около 4 ГБ без цепочки: файл пуст."""
        for cluster, size in ((0x000F0000, 512), (1, 512), (0, 0xFFFFFFFF), (0, 0xFFFFFE01)):
            with self.subTest(cluster=cluster, size=size):
                bad, want = bytearray(self.good), bytearray(self.good)
                self.entry(bad, 1, b'FILE    DAT', 0x20, cluster, size)
                self.entry(want, 1, b'FILE    DAT', 0x20, 0, 0)
                reports, disk = self.check(bad, deep=True)
                self.assertEqual(re.search(r'Bad-size:\s*(\d+)', reports[1])[1], '1')
                self.equal(disk, want)

    def test_orphan_borders(self):
        """Прогон без владельца в конце каталога без маркера и вплотную к чужому имени."""
        name = b'GOOD    TXT'
        total = 0
        for char in name:
            total = ((total >> 1 | total << 7) + char) & 0xFF
        own = bytearray(lfn(1, True))
        own[13] = total
        deleted = struct.pack('<11sB20x', b'\xE5OLD       ', 0x20)
        for body, orphans in ((deleted * 13 + lfn(3, True) + lfn(2) + lfn(1), (13, 14, 15)),
                              (lfn(2, True) + lfn(1) + own + struct.pack('<11sB20x', name, 0x20), (0, 1)),
                              (lfn(2) + lfn(1) + own + struct.pack('<11sB20x', name, 0x20), (0, 1))):
            with self.subTest(orphans=orphans):
                bad = bytearray(self.good)
                self.entry(bad, 1, b'NAMES      ', 0x10, self.SPARE, 0)
                self.fat(bad, self.SPARE, 0x0FFFFFFF)
                bad[self.at(self.SPARE):self.at(self.SPARE) + 512] = body.ljust(512, b'\0')
                want = bytearray(bad)
                for slot in orphans:
                    want[self.at(self.SPARE) + slot * 32] = 0xE5
                reports, disk = self.check(bad)
                self.assertEqual(number(reports[0], 'orphaned'), len(orphans))
                self.equal(disk, want)

    def test_root_cluster(self):
        """Корень вне тома: дерева не видно, весь диск показался бы потерянным."""
        clusters = self.SECTORS - self.reserved - 2 * self.fat_size
        for root in (0, 1, clusters + 2, 0x0FFFFFFF):
            with self.subTest(root):
                bad = bytearray(self.good)
                struct.pack_into('<I', bad, self.START * 512 + 44, root)
                reports, disk = self.check(bad, enter=False)
                self.assertIn('Not a FAT32 volume', reports[0])

    def test_orphan_names(self):
        """Длинные имена без владельца: до 20 записей на имя и много имён подряд."""
        for before, count in ((13, 20), (0, 3), (5, 300)):
            with self.subTest(before=before, count=count):
                bad = bytearray(self.good)
                clusters = [self.SPARE + i for i in range(-(-(before + count + 1) // 16))]
                body = struct.pack('<11sB20x', b'\xE5OLD       ', 0x20) * before
                body += b''.join(lfn(count - i, not i) if count < 60 else lfn(1, True) for i in range(count))
                bad[self.at(self.ROOT) + 32:self.at(self.ROOT) + 64] = \
                    struct.pack('<11sB8xH4xHI', b'NAMES      ', 0x10, 0, clusters[0], 0)
                for i, cluster in enumerate(clusters):
                    bad[self.at(cluster):self.at(cluster) + 512] = body[i * 512:i * 512 + 512].ljust(512, b'\0')
                    self.fat(bad, cluster, clusters[i + 1] if i + 1 < len(clusters) else 0x0FFFFFFF)
                want = bytearray(bad)
                for i in range(before, before + count):
                    want[self.at(clusters[i // 16]) + i % 16 * 32] = 0xE5
                reports, disk = self.check(bad)
                self.assertEqual(number(reports[-1], 'orphaned'), 0)
                self.equal(disk, want)

    def test_lost_write(self):
        """Диск не записал сектор: ошибка, а не отчёт об успешном ремонте."""
        bad = bytearray(self.good)
        self.fat(bad, self.SPARE, 0x0FFFFFFF)
        for quiet in (False, True):
            with self.subTest(quiet=quiet):
                reports, disk = self.check(bad, lose_writes=True, quiet=quiet)
                self.assertIn('Disk write error', reports[-1])
                self.equal(disk, bad)


class Volume:
    """Том FAT32, где лежат только записанные секторы: большой том без большого образа."""
    EOC, START, RESERVED = 0x0FFFFFFF, 17, 32

    def __init__(self, clusters=400, spc=1, fats=2, flags=0, root=2, start=START):
        self.clusters, self.spc, self.fats, self.start = clusters, spc, fats, start
        self.fat_size = (clusters + 129) // 128
        self.data = start + self.RESERVED + fats * self.fat_size
        self.end = self.data + clusters * spc
        self.spare = 0                              # секторов диска за томом
        self.fast = False                           # передавать секторы целиком (FastMachine)
        self.sectors = {}
        mbr, boot = self.sector(0), self.sector(start)
        mbr[446:462] = struct.pack('<B3sB3sII', 0, b'\1\1\0', 0x0B, b'\xFE\xFF\xFF', start, self.end - start)
        boot[0:11] = b'\xEB\x58\x90MSDOS5.0'
        struct.pack_into('<HBHB', boot, 11, 512, spc, self.RESERVED, fats)
        boot[21] = 0xF8
        struct.pack_into('<IIH', boot, 32, self.end - start, self.fat_size, flags)
        struct.pack_into('<IHH', boot, 44, root, 1, 6)
        boot[82:90] = b'FAT32   '
        mbr[510:512] = boot[510:512] = b'\x55\xAA'
        self.fat(0, 0x0FFFFFF8)
        self.chain(1)
        self.chain(root if 2 <= root < clusters + 2 else 2)

    def __len__(self):
        return (self.end + self.spare) * 512

    def __getitem__(self, span):                    # VolumeDisk читает по сектору
        return bytes(self.sectors.get(span.start // 512, bytes(512)))

    def sector(self, lba):
        return self.sectors.setdefault(lba, bytearray(512))

    def copy(self):
        return copy.deepcopy(self)

    def lba(self, cluster):
        return self.data + (cluster - 2) * self.spc

    def fat(self, cluster, value, copies=None):
        for n in range(self.fats) if copies is None else copies:
            sector = self.sector(self.start + self.RESERVED + n * self.fat_size + cluster // 128)
            struct.pack_into('<I', sector, cluster % 128 * 4, value)

    def chain(self, *clusters, end=EOC, copies=None):
        for cluster, value in zip(clusters, (*clusters[1:], end)):
            self.fat(cluster, value, copies)

    def put(self, directory, slot, record):
        """Запись slot каталога, лежащего от кластера directory подряд."""
        self.sector(self.lba(directory) + slot // 16)[slot % 16 * 32:slot % 16 * 32 + 32] = record

    def file(self, slot, cluster, size, directory=2, name=b'FILE    DAT', attribute=0x20):
        self.put(directory, slot, struct.pack('<11sB8xH4xHI', name, attribute, cluster >> 16,
                                              cluster & 0xFFFF, size))

    def folder(self, slot, cluster, directory=2, name=b'DIR        '):
        self.file(slot, cluster, 0, directory, name, 0x10)


DELETED = struct.pack('<11sB20x', b'\xE5OLD       ', 0x20)


class Damaged(unittest.TestCase):
    """Повреждённые тома: отчёт, глубокая проверка, ремонт — и сверка всего диска."""
    EOC = Volume.EOC

    def open(self, volume, fail=None):
        geometry = dict(cylinders=160, heads=4, spt=17, lba=True)
        kind = FastMachine if volume.fast else Machine
        machine = kind(VolumeDisk(volume, **geometry), NEMO, image('DIDENEMO'), volume.start)
        machine.fail = fail
        self.assertTrue(machine.run(), 'зависание')
        self.assertEqual(machine.disk.written.count, 0, 'запись до ремонта')
        return machine

    def press(self, machine, keys):
        """S — Space, E — Enter; отчёт после последней клавиши."""
        for key in keys:
            if key == 'E':
                self.assertIn('ENTER', machine.texts[-1])
            count, exchanges, texts = machine.disk.written.count, machine.exchanges, len(machine.texts)
            self.assertTrue({'S': machine.press_space, 'E': machine.press_enter}[key](), 'зависание')
            shown = ''.join(machine.texts[texts:])
            self.assertRegex(shown, 'Volume report|error', 'нового отчёта нет')
            if 'error' not in shown:
                self.assertGreater(machine.exchanges, exchanges, 'диск не читался')
            if key == 'S':
                self.assertEqual(machine.disk.written.count, count, 'проверка пишет на диск')
        return machine.texts[-1]

    def same(self, machine, want, last='Volume report'):
        """Диск после работы плагина равен want. Если запись была, последнее окно — last: обычно это отчёт."""
        if machine.disk.written.count:
            self.assertIn(last, machine.texts[-1])
        was = machine.disk.payload
        nothing = all(bytes(was.sectors.get(lba, bytes(512))) == bytes(want.sectors.get(lba, bytes(512)))
                      for lba in {*was.sectors, *want.sectors})
        # Иначе запись, которую потом вернули обратно, осталась бы незаметной. А диску, который терял
        # записи (lose), их и посылали не зря
        if nothing and not machine.disk.written.lose:
            self.assertEqual(machine.disk.written.count, 0, 'менять было нечего, а запись была')
        wrong = [lba for lba in sorted({*was.sectors, *want.sectors, *machine.disk.written})
                 if machine.disk.sector(lba) != bytes(want.sectors.get(lba, bytes(512)))]
        self.assertEqual(wrong, [], 'секторы не те')
        self.assertEqual(machine.disk.written.idle, [], 'записано то же, что и было')

    def repaired(self, bad, want, keys='SE'):
        """Ремонт даёт want, и повторная проверка ничего не находит."""
        machine = self.open(bad)
        self.press(machine, keys)
        self.same(machine, want)
        report = self.press(machine, 'S')
        self.assertIn('Volume report', report)
        self.assertNotRegex(report, 'ENTER|BAD|damaged|incomplete|no repair|aborted|smaller')
        for caption in ('lost', 'backup-FAT', 'orphaned'):
            self.assertEqual(number(report, caption), 0, caption)
        for caption in ('Cross-linked', 'Bad-size'):
            self.assertEqual(self.count(report, caption), 0, caption)
        self.same(machine, want)
        return machine

    @staticmethod
    def passes(machine, label):
        """Проценты с этой меткой, по проходам: каждый кончается на 100 или там, где число стало меньше."""
        passes, last = [], 101
        for text in machine.texts:
            for percent in map(int, re.findall(label + r' *: *(\d+)%', text)):
                if percent < last or last == 100:
                    passes.append([])
                passes[-1].append(percent)
                last = percent
        return passes

    @staticmethod
    def writes(machine):
        """Список, куда попадёт всё, что запишут с этой минуты: номер сектора и сам сектор, по порядку."""
        order, kind = [], type(machine.disk.written)

        class Order(kind):
            def __setitem__(self, lba, sector):
                order.append((lba, bytes(sector)))
                kind.__setitem__(self, lba, sector)
        machine.disk.written = Order()
        machine.disk.written.disk = machine.disk
        return order

    @staticmethod
    def count(report, caption):
        found = re.search(caption + r':\s*(\d+)', report)
        return int(found[1]) if found else None

    def test_reserved_bits(self):
        """Старшие 4 бита записи FAT — не номер: не занимают кластер и переживают ремонт."""
        good = Volume()
        good.file(0, 3, 1024)
        good.chain(3, 4)
        good.fat(4, 0xAFFFFFFF)
        good.fat(6, 0x50000000)                     # свободен
        report = self.press(self.open(good), 'S')
        self.assertEqual(number(report, 'lost'), 0)
        self.assertEqual(number(report, 'available allocation'), 400 - 3)
        self.assertNotIn('ENTER', report)
        bad, want = good.copy(), good.copy()
        bad.fat(7, 0x3FFFFFFF), want.fat(7, 0x30000000)             # потерянный
        self.repaired(bad, want)
        bad.fat(4, 0xA0000000)                      # файл кончается свободной записью
        self.repaired(bad, want)

    def test_directory_across_windows(self):
        """Файл стоит на каталоге, лежащем в двух окнах bitmap: каталог остаётся целым."""
        for head, tail in ((7, 8), (131072, 8), (8, 131072)):
            for slots in ((0, 1), (1, 0)):          # каталог раньше файла и позже
                with self.subTest(head=head, slots=slots):
                    bad = Volume(131080)
                    bad.folder(slots[0], head)
                    bad.chain(head, tail)
                    for n in range(16):
                        bad.put(head, n, DELETED)
                    bad.file(0, 9, 512, directory=tail)
                    bad.chain(9)
                    want = bad.copy()
                    bad.file(slots[1], head, 1024)
                    want.file(slots[1], 0, 0)
                    self.repaired(bad, want)

    def test_files_across_windows(self):
        """Общий хвост двух файлов в другом окне: первый владелец сохраняет всё."""
        for shared in ((131073, 131074), (12, 131074), (131073, 12)):
            for before in ((5, 6), (5, 131076), (131075, 6), (131075, 131076)):
                with self.subTest(shared=shared, before=before):
                    bad = Volume(131080, fats=1)
                    bad.file(0, before[0], 3 * 512, name=b'FIRST   DAT')
                    bad.chain(before[0], *shared)
                    bad.file(1, before[1], 3 * 512, name=b'SECOND  DAT')
                    bad.chain(before[1], *shared)
                    want = bad.copy()
                    want.chain(before[1])
                    want.file(1, before[1], 512, name=b'SECOND  DAT')
                    self.repaired(bad, want)

    def test_whole_file_across_windows(self):
        """Второй файл стоит на первом целиком, цепочка — в двух окнах."""
        for chain in ((5, 131073, 6), (131073, 5, 131074)):
            with self.subTest(chain=chain):
                bad = Volume(131080)
                bad.file(0, chain[0], 3 * 512, name=b'FIRST   DAT')
                bad.chain(*chain)
                want = bad.copy()
                bad.file(1, chain[0], 3 * 512, name=b'SECOND  DAT')
                want.file(1, 0, 0, name=b'SECOND  DAT')
                self.repaired(bad, want)

    def test_copies_differ(self):
        """Заголовки целы, цепочка испорчена в одной копии FAT: берётся целая."""
        good = Volume()
        good.file(0, 3, 1024)
        good.chain(3, 4)
        for broken in (0, 1):
            for value in (self.EOC, 0, 0x0FFFFFF7, 402, 1):
                with self.subTest(broken=broken, value=value):
                    bad = good.copy()
                    bad.fat(3, value, (broken,))
                    machine = self.repaired(bad, good)
                    self.assertEqual(number(machine.texts[-1], 'backup-FAT'), 0)

    def test_better_copy(self):
        """Берётся копия, где файлам достаётся больше нужных им кластеров, а не та, где меньше ошибок."""
        good = Volume()
        good.chain(2, 40, 41)
        for n in range(16):
            good.put(2, n, DELETED), good.put(40, n, DELETED)
        for n in range(3):
            good.file(n, 3 + 2 * n, 1024, directory=41, name=b'FILE%d   DAT' % n)
            good.chain(3 + 2 * n, 4 + 2 * n)
        good.folder(4, 50, directory=41)
        good.chain(50)
        good.folder(5, 60, directory=41, name=b'EMPTY      ')
        good.chain(60, 61)
        orphan = good.copy()
        orphan.put(41, 3, lfn(1, True))
        good.put(41, 3, b'\xE5' + lfn(1, True)[1:])
        for worse in (0, 1):
            for name, bad_ones, other in (
                    # файлов не видно, и их ошибок тоже: только потерянные кластеры
                    ('каталог обрезан', ((2, self.EOC),), (4, 0x0FFFFFF7)),
                    ('цел только заголовок', ((4, 0), (6, 0)), (0, 0)),
                    ('хвост пустого каталога', ((60, self.EOC),), (0, 0)),  # виден только потерянный кластер
                    ('петля', ((3, 3),), (8, 1)),
                    ('общий кластер', ((5, 4),), (8, 1)),
                    ('файл на каталоге', ((5, 41),), (8, 1)),
                    ('файл на подкаталоге', ((3, 50),), (8, 1)),    # размер сходится, а подкаталог обходится позже файла
                    ('два общих', ((5, 4), (7, 4)), (8, 1))):
                with self.subTest(name, worse=worse):
                    bad = orphan.copy()
                    for cluster, value in bad_ones:
                        bad.fat(cluster, value, (worse,))
                    bad.fat(*other, (1 - worse,))
                    self.assertEqual(number(self.press(self.open(bad), 'S'), 'user files'), 3)
                    self.repaired(bad, good)
                    if 'ENTER' in self.open(bad).texts[-1]:
                        self.repaired(bad, good, 'EE')

    def test_directory_continued_by_file_data(self):
        """В одной копии каталог продолжен данными файла: записи о пустых файлах в них — не перевес."""
        for worse in (0, 1):
            for empty in (0, 1, 2, 14):
                for tail in (2, 5):                         # продолжен корень или подкаталог
                    with self.subTest(worse=worse, empty=empty, tail=tail):
                        good = Volume()
                        good.file(0, 3, 512)
                        good.chain(3)
                        good.folder(1, 5), good.chain(5)
                        for slot in range(2, 16):
                            good.put(2, slot, DELETED)
                        for slot in range(16):
                            good.put(5, slot, DELETED)
                        for slot in range(empty):
                            good.file(slot, 0, 0, directory=3, name=b'ZERO%d   DAT' % (slot % 10))
                        bad = good.copy()
                        bad.fat(tail, 3, (worse,))
                        self.repaired(bad, good)

    def test_empty_files_in_one_copy(self):
        """Копии равны во всём, кроме числа пустых файлов: остаётся та, где их больше."""
        for worse in (0, 1):
            with self.subTest(worse=worse):
                good = Volume()
                good.chain(2, 9)
                for slot in range(16):
                    good.put(2, slot, DELETED)
                good.file(0, 0, 0, directory=9)
                bad = good.copy()
                bad.chain(2, copies=(worse,)), bad.fat(9, 0, (worse,))
                self.repaired(bad, good)

    def test_quick_repair_of_differing_copies(self):
        """Enter без глубокой проверки: копии FAT различаются — сперва отчёт, потом запись."""
        for lost in (7, 130):
            for whole in (0, 1):
                with self.subTest(lost=lost, whole=whole):
                    good = Volume()
                    good.file(0, 3, 512)
                    good.chain(3)
                    bad = good.copy()
                    bad.fat(3, 0, (1 - whole,))
                    bad.chain(lost, lost + 1)
                    machine = self.open(bad)
                    report = self.press(machine, 'E')
                    self.assertEqual(machine.disk.written.count, 0, 'запись до отчёта')
                    self.same(machine, bad)
                    self.assertEqual(number(report, 'backup-FAT'), 1)
                    self.press(machine, 'E')
                    self.same(machine, good)

    def test_bad_first_header(self):
        """Заголовок FAT0 испорчен: том читается по FAT1 с самого начала."""
        for lost_copy in (0, 1, None):
            with self.subTest(lost_copy):
                good = Volume()
                good.file(0, 3, 1024)
                good.chain(3, 4)
                bad = good.copy()
                bad.fat(0, 0, (0,))
                bad.fat(3, self.EOC, (0,))
                if lost_copy is not None:
                    bad.fat(7, self.EOC, (lost_copy,))
                machine = self.open(bad)
                self.assertEqual(number(machine.texts[-1], 'lost'), int(lost_copy == 1))
                self.assertIn('FAT0 header BAD', machine.texts[-1])
                self.press(machine, 'E')            # копии различаются: сперва глубокая проверка
                self.same(machine, bad)
                self.press(machine, 'E')
                self.same(machine, good)
                self.assertEqual(number(machine.texts[-1], 'available allocation'), 400 - 3)

    def test_header_flags(self):
        """Биты 27 и 26 FAT[1] — «не размонтирован» и «были ошибки», а не порча заголовка."""
        for value in (0x0FFFFFFF, 0x07FFFFFF, 0x0BFFFFFF, 0x03FFFFFF, 0x0FFFFFF8, 0xFFFFFFFF):
            with self.subTest(hex(value)):
                volume = Volume()
                volume.fat(1, value)
                machine = self.open(volume)
                self.assertNotIn('BAD', machine.texts[-1])
                self.assertNotIn('ENTER', self.press(machine, 'S'))
                volume.fat(0, 0x0FFFFFF0)           # испорчена только FAT[0]
                want = volume.copy()
                want.fat(0, 0x0FFFFFF8)
                self.repaired(volume, want, 'E')
        for value in (0, 0x0FFFFFF7, 0x01FFFFFF):
            with self.subTest(hex(value)):
                bad, want = Volume(), Volume()
                bad.fat(1, value)
                machine = self.open(bad)
                self.assertIn('BOTH FAT headers BAD', machine.texts[-1])
                self.press(machine, 'E')
                self.same(machine, want)

    def test_single_fat_header(self):
        """Заголовок единственной читаемой FAT испорчен: он восстанавливается по BPB."""
        for fats, flags in ((1, 0), (2, 0x81), (2, 0x80)):
            with self.subTest(fats=fats, flags=flags):
                good = Volume(fats=fats, flags=flags)
                bad = good.copy()
                bad.fat(0, 0, (flags & 1,))
                machine = self.open(bad)
                self.assertIn('FAT header BAD', machine.texts[-1])
                self.press(machine, 'E')
                self.same(machine, good)
                self.assertNotIn('BAD', machine.texts[-1])

    def test_root_out_of_volume(self):
        """Корень FFFFFFFF: за томом ничего не читается и не чинится."""
        for root in (0xFFFFFFFF, 0x80000002, 402):
            with self.subTest(hex(root)):
                volume = Volume(root=root)
                machine = self.open(volume)
                self.assertIn('Not a FAT32 volume', machine.texts[-1])
                self.assertLess(max(lba for _, lba, _ in machine.disk.addresses), volume.end)

    def test_file_out_of_volume(self):
        """Первый кластер файла вне тома."""
        for cluster in (0xFFFFFFFF, 0x80000192, 402):
            for size in (0, 512):
                with self.subTest(cluster=hex(cluster), size=size):
                    bad, want = Volume(), Volume()
                    bad.file(0, cluster, size)
                    want.file(0, 0, 0)
                    machine = self.repaired(bad, want)
                    self.assertLess(max(lba for _, lba, _ in machine.disk.addresses), bad.end)

    def test_chain_end(self):
        """Цепочка кончается не маркером конца: найдено после Space, конец дописан."""
        for value in (0, 1, 402, 0x0FFFFFF6, 0x0FFFFFF7):
            for folder in (False, True):
                with self.subTest(value=hex(value), folder=folder):
                    good = Volume()
                    if folder:
                        good.folder(0, 3)
                        good.file(0, 5, 512, directory=3)
                        good.chain(5)
                    else:
                        good.file(0, 3, 512)
                    good.chain(3)
                    bad = good.copy()
                    bad.fat(3, value)
                    machine = self.open(bad)
                    self.assertEqual(self.count(self.press(machine, 'S'), 'Bad-size'), 1)
                    report = self.press(machine, 'E')
                    self.same(machine, good)
                    self.assertEqual(number(report, 'available allocation'), 400 - 2 - folder)

    def test_long_name_run(self):
        """Записей длинных имён без владельца 300 и 65536: каждая — своё имя, сумма верна."""
        for count in (300, 65535, 65536, 65537):
            with self.subTest(count):
                bad = Volume(spc=128)
                bad.chain(*range(2, 2 + (count + 2047) // 2048))
                for n in range(count):
                    bad.put(2, n, lfn(1, not n))
                self.assertEqual(number(self.open(bad).texts[-1], 'orphaned'), count)
                if count == 300:
                    want = bad.copy()
                    for n in range(count):
                        want.sector(want.data + n // 16)[n % 16 * 32] = 0xE5
                    self.repaired(bad, want, 'E')

    def test_long_name_part_number(self):
        """Номер части длинного имени: с битом 7 он негоден, и WC такого имени не показывает."""
        name = b'LONGNA~1TXT'
        for part, valid in ((0x41, True), (0xC1, False), (0x81, False), (0x42, False), (0x01, True)):
            with self.subTest(hex(part)):
                bad = Volume(spc=2)
                bad.put(2, 0, own_lfn(name, part & 0xBF, bool(part & 0x40)))
                self.assertEqual(bad.sector(bad.data)[0], part)
                bad.file(1, 3, 111, name=name), bad.chain(3)
                bad.fat(37, self.EOC)
                want = bad.copy()
                want.fat(37, 0)
                if not valid:
                    want.sector(want.data)[0] = 0xE5
                machine = self.open(bad)
                self.assertEqual(number(machine.texts[-1], 'orphaned'), int(not valid))
                self.repaired(bad, want)

    def test_longest_chain(self):
        """Цепочка на 4 ГБ и длиннее: размер 4 ГБ - 1, чинить больше нечего."""
        for clusters, size, good in ((65536, 0xFFFFFFFF, True), (65537, 0xFFFFFFFF, True), (65537, 1, False),
                                     (65536, 0xFFFF0001, True), (65536, 0xFFFF0000, False),
                                     *((65537, 0xFFFFFFFF ^ bit, False) for bit in (1, 1 << 8, 1 << 15, 1 << 16, 1 << 31))):
            with self.subTest(clusters=clusters, size=hex(size)):
                volume = Volume(65550, spc=128, fats=1)
                volume.fast = True
                volume.chain(*range(3, clusters + 3))
                volume.file(0, 3, size)
                if good:
                    report = self.press(self.open(volume), 'S')
                    self.assertNotIn('ENTER', report)
                    self.assertEqual(self.count(report, 'Bad-size'), 0)
                else:
                    want = volume.copy()
                    want.file(0, 3, 0xFFFFFFFF)
                    self.repaired(volume, want)

    @staticmethod
    def logical(volume, size, tables=2):
        """Том — в цепочке из tables расширенных таблиц, в последней."""
        entries = {0: [(0x0F, 20, volume.end)]}
        for n in range(tables - 1):
            entries[20 + n] = [(0x0B, 5000, 1), (0x05, n + 1, volume.end)]
        entries[20 + tables - 1] = [(0x0C, volume.start - 20 - tables + 1, size)]
        Damaged.tables(volume, entries)

    @staticmethod
    def tables(volume, entries, flag=0):
        """Таблицы разделов: сектор — записи (тип, начало, длина)."""
        for lba, rows in entries.items():
            volume.sector(lba)[446:512] = b''.join(struct.pack('<B3sB3sII', flag, b'', kind, b'', start, size)
                                                   for kind, start, size in rows).ljust(64, b'\0') + b'\x55\xAA'

    def test_volume_over_partition(self):
        """Том больше раздела или раздел не найден: запись попала бы к соседу — ремонта нет."""
        for tables in (0, 2, 40):                           # 0 — основной раздел
            for extra in (0, 1, 40):
                with self.subTest(tables=tables, extra=extra):
                    volume = Volume(start=100 if tables else 17)
                    volume.fat(7, self.EOC)                 # потерянный кластер
                    volume.spare = 100
                    size = volume.end - volume.start
                    if tables:
                        self.logical(volume, size, tables)
                    struct.pack_into('<I', volume.sector(volume.start), 32, size + extra)
                    if not extra:
                        want = volume.copy()
                        want.fat(7, 0)
                        self.repaired(volume, want, 'E')
                    else:
                        self.refused(volume)
        for name in ('нулевая длина', 'раздела нет в таблице', 'петля таблиц'):
            with self.subTest(name):
                volume = Volume(start=100)
                volume.fat(7, self.EOC)
                if name == 'нулевая длина':
                    struct.pack_into('<I', volume.sector(0), 446 + 12, 0)
                elif name == 'раздела нет в таблице':
                    struct.pack_into('<I', volume.sector(0), 446 + 8, 99)
                else:
                    size = volume.end - volume.start
                    self.tables(volume, {0: [(0x0F, 20, volume.end)], 20: [(0x0B, 80, size), (5, 10, 1)],
                                         30: [(5, 10, 1)]})
                self.refused(volume)

    def test_overlapping_partitions(self):
        """Том налезает на соседний раздел: чьи это секторы, не понять — ремонта нет."""
        end = Volume(start=100).end
        for name, code, start, size, allowed in (
                ('сосед до тома', 0x0B, 40, 60, True), ('сосед после тома', 0x0B, end, 1000, True),
                ('хвост соседа в томе', 0x0B, 40, 61, False), ('начало соседа в томе', 0x07, end - 1, 1000, False),
                ('сосед внутри', 0x0B, 200, 10, False), ('сосед вокруг', 0x0B, 40, 5000, False),
                ('сосед до конца адресов', 0x0B, 50, 0xFFFFFFFF, False),
                ('контейнер поверх', 0x0F, 90, 300, False), ('пустая запись', 0x0B, 200, 0, True),
                ('метка GPT', 0xEE, 1, 0xFFFFFFFF, True), ('свободная запись', 0, 200, 10, True)):
            for slot in (0, 1):
                with self.subTest(name, slot=slot):
                    volume = Volume(start=100)
                    volume.fat(7, self.EOC)                 # потерянный кластер
                    table, own = volume.sector(0), bytes(volume.sector(0)[446:462])
                    table[446 + 16 * (1 - slot):462 + 16 * (1 - slot)] = own
                    table[446 + 16 * slot:462 + 16 * slot] = struct.pack('<B3sB3sII', 0, b'', code, b'', start, size)
                    self.allowed(volume, allowed)
        for start, allowed in ((end, True), (300, False)):  # логический раздел и основной сосед
            with self.subTest('логический', start=start):
                volume = Volume(start=100)
                volume.fat(7, self.EOC)
                self.logical(volume, end - 100)
                volume.sector(0)[462:478] = struct.pack('<B3sB3sII', 0, b'', 0x0B, b'', start, 1000)
                self.allowed(volume, allowed)

        with self.subTest('ссылка на следующую таблицу охватывает том'):
            volume = Volume(start=100)
            volume.fat(7, self.EOC)
            self.logical(volume, end - 100, 1)
            volume.sector(20)[462:478] = struct.pack('<B3sB3sII', 0, b'', 0x05, b'', 1, end)
            volume.sector(21)[510:512] = b'\x55\xAA'
            self.allowed(volume, True)

    def allowed(self, volume, yes):
        """Потерянный кластер 7: освобождён или, если ремонт запрещён, не тронут."""
        if not yes:
            return self.refused(volume)
        want = volume.copy()
        want.fat(7, 0)
        self.repaired(volume, want, 'E')

    def refused(self, volume, reason='Partition table mismatch - no repair'):
        """Ремонт не предлагается, и Enter ничего не пишет."""
        for keys in ('', 'S'):
            machine = self.open(volume)
            report = self.press(machine, keys)
            self.assertNotIn('ENTER', report)
            self.assertIn(reason, report)
            machine.enter = True                            # Enter ничего не делает
            for _ in range(3):
                machine.cpu.on_handle_active_int()
                self.assertTrue(machine.run())
            self.assertEqual(machine.disk.written.count, 0)
            self.same(machine, volume)

    def two_volumes(self):
        """Два раздела, смонтирован второй; он цел, а в первом потерянный кластер."""
        two, first = Volume(start=700), Volume()
        first.fat(7, self.EOC)
        for lba, sector in first.sectors.items():
            two.sectors[lba] = sector if lba else two.sector(0)
        two.sector(0)[462:478] = two.sector(0)[446:462]
        two.sector(0)[446:462] = first.sector(0)[446:462]
        return two

    def test_second_run(self):
        """Плагин остаётся в памяти: что бы ни было в прошлый раз, второй запуск — как первый."""
        def machine(volume, sectors=None, lose=0, refuse=None, fail=None):
            disk = VolumeDisk(volume, cylinders=160, heads=4, spt=17, lba=True)
            disk.written.lose = lose
            card = sectors is not None
            made = (FastMachine if volume.fast or card else Machine)(
                disk, int(card), image('DSDZC_GUARD' if card else 'DIDENEMO'), volume.start)
            made.cpu.memory[0x6015] = sectors or 0      # карта: адреса по секторам или в байтах
            made.refuse, made.fail = refuse, fail
            return made

        def damaged(start=700, fats=1, flags=0, spc=1):
            made = Volume(start=start, fats=fats, flags=flags, spc=spc)
            self.full(made, 2)
            made.chain(2, 9, 10)
            made.file(0, 3, 512 * spc, directory=9, name=b'KEEP    BIN'), made.chain(3)
            made.sector(made.lba(3))[:] = b'K' * 512
            made.file(1, 4, 100, directory=9), made.chain(4, 5)
            made.file(2, 6, 1024 * spc, directory=9), made.fat(6, 5)
            made.put(9, 3, lfn(1, True))
            made.chain(20, 21)
            if fats == 2 and not flags:
                made.fat(30, self.EOC, (1,))
            return made

        ends = {'потеряна запись': 'Disk write error', 'потеряна запись при ремонте имён': 'Disk write error',
                'FAT меньше тома': 'FAT is smaller than volume', 'каталогов слишком много': 'Dir tree too large',
                'каталог замкнут': 'Directory tree is damaged', 'отказ при чтении': 'Disk read error',
                'страница не подключена': 'Disk read error'}

        def first(name):
            made, keys, options = Volume(), 'SE', {}
            made.chain(7)
            if name == 'потеряна запись':
                made.fat(0, 0, (1,))
                options = dict(lose=1)
            elif name == 'потеряна запись при ремонте имён':
                self.full(made, 2)
                made.put(2, 1, lfn(1, True))
                options = dict(lose=3)
            elif name == 'FAT меньше тома':
                struct.pack_into('<I', made.sector(17), 32, 511 + 40)
                struct.pack_into('<I', made.sector(0), 458, 511 + 40)
                made.spare, keys = 200, 'S'
            elif name == 'каталогов слишком много':
                made, keys = Volume(8800, spc=128), 'S'
                made.fast = True
                made.chain(2, 3, 4, 5)
                for n in range(8192):
                    made.folder(n, 600 + n, name=b'D%07d   ' % n), made.chain(600 + n)
            elif name == 'проверка без ремонта':
                made.file(0, 9, 700), made.chain(9)
                keys = 'S'
            elif name == 'каталог замкнут':
                made.folder(0, 9), made.chain(9, 10, end=9)
                keys = 'S'
            elif name == 'всё сразу':
                made = damaged(17, 2)
            elif name == 'отказ при чтении':
                keys, options = '', dict(refuse=5)
            elif name == 'страница не подключена':
                keys, options = '', dict(fail=6)
            elif name == 'проверка и ремонт':
                made.fat(0, 0, (0,))
                made.file(0, 9, 100), made.chain(9)
            closed = machine(made, **options)
            self.assertTrue(closed.run(), 'зависание')
            self.press(closed, keys)
            self.assertIn(ends.get(name, 'Volume report'), closed.texts[-1])
            self.assertTrue(closed.close(), 'нет выхода в WC')
            return closed

        def run(volume, sectors, before=None):
            made = machine(volume, sectors)
            if before:
                made.reuse(before)
            self.assertTrue(made.run(), 'зависание')
            for key in 'SE':
                if key == 'S' or 'ENTER' in made.texts[-1]:
                    self.press(made, key)
            return made.texts, dict(made.disk.written)

        far = Volume(start=(1 << 23) - 440)
        far.chain(7)
        seconds = [(damaged(), None), (damaged(700, 2), None), (damaged(700, 2, 0x80), None),
                   (damaged(700, 2, 0x81), None), (damaged(700, 1, 0, 8), None), (damaged(), 1), (far, 0), (far, 1)]
        fresh = [run(volume.copy(), sectors) for volume, sectors in seconds]
        for texts, written in fresh:
            self.assertIn('Volume report', texts[-1])
            self.assertTrue(written)
        for name in ('потеряна запись', 'потеряна запись при ремонте имён', 'FAT меньше тома', 'каталогов слишком много',
                     'проверка без ремонта', 'каталог замкнут', 'всё сразу', 'отказ при чтении', 'страница не подключена', 'проверка и ремонт'):
            before = first(name)
            for n, ((volume, sectors), want) in enumerate(zip(seconds, fresh)):
                with self.subTest(name, second=n):
                    texts, written = run(volume.copy(), sectors, before)
                    self.assertEqual(written, want[1])
                    self.assertEqual(texts, want[0])

    def test_driver_kind_is_of_this_run(self):
        """Рабочая страница не подключилась: драйвер ещё не определён, и в поле диагностики не прежний."""
        class NoScratch(Machine):
            def api(self):
                if self.function == F_MNG0:
                    self.fail = 1
                super().api()
        fields = []
        for before in (None, (SMUC, 'DIDESMUC'), (NEMO, 'DIDENEMO')):
            volume = Volume()
            geometry = dict(cylinders=160, heads=4, spt=17, lba=True)
            machine = NoScratch(VolumeDisk(volume, **geometry), NEMO, image('DIDENEMO'), volume.start)
            if before:
                device, driver = before
                closed = Machine(VolumeDisk(volume, **geometry), device, image(driver), volume.start)
                self.assertTrue(closed.run() and closed.close())
                machine.reuse(closed)
            self.assertTrue(machine.run(), 'зависание')
            self.assertIn('Disk read error', machine.texts[-1])
            code = bytes(machine.cpu.memory[0x8000:0xC000])
            at = code.index(b' ChkDsk error ')
            fields.append(code[at:at + 40].split(b'\0')[1])
        self.assertIn(b'!', fields[0])
        self.assertEqual(fields, fields[:1] * 3)

    def test_partition_table_not_read(self):
        """Отказ любого обмена до отчёта: ошибка чтения, а не разрешение чинить и не другая причина."""
        long, chain = Volume(), Volume(start=100)
        long.fat(7, self.EOC), chain.fat(7, self.EOC)
        long.spare = 100                                    # на диске место есть, в разделе — нет
        struct.pack_into('<I', long.sector(long.start), 32, long.end - long.start + 1)
        self.logical(chain, chain.end - chain.start, 3)
        for name, volume, tables, offer in (('два раздела', self.two_volumes(), {0}, False), ('длинный том', long, {0}, False),
                                            ('логический', chain, {0, 20, 21, 22}, True)):
            for kind in ('fail', 'refuse'):                 # страница драйвера или сам обмен
                read = set()                                # что прочитано к отказу
                for n in range(1, 40):
                    with self.subTest(name, kind=kind, n=n):
                        machine = Machine(VolumeDisk(volume, cylinders=160, heads=4, spt=17, lba=True), NEMO,
                                          image('DIDENEMO'), volume.start)
                        setattr(machine, kind, n)
                        self.assertTrue(machine.run(), 'зависание')
                        report, addresses = machine.texts[-1], {lba for _, lba, _ in machine.disk.addresses}
                        self.assertEqual(machine.disk.written.count, 0)
                        self.assertLessEqual({lba for lba in addresses if lba < volume.start}, tables)
                        if getattr(machine, kind):          # отказа не дождались
                            self.assertIn('Volume report', report)
                            self.assertEqual('ENTER' in report, offer)
                            break
                        self.assertIn('Disk read error', report)
                        self.assertNotIn('ENTER', report)
                        self.assertEqual(machine.after, 0, 'обмен с диском после отказа')
                        read.add(frozenset(addresses))
                else:
                    self.fail('отчёта без отказа не было')
                for lba in tables | {volume.start}:         # отказ — и до каждой таблицы, и после
                    self.assertEqual({lba in was for was in read}, {False, True}, (name, kind, lba))

    def test_other_panel_in_window(self):
        """Страница панели не подключилась, а в окне 0 — страница другой панели: её раздел не чинить."""
        two = self.two_volumes()
        disk = dict(cylinders=160, heads=4, spt=17, lba=True)
        for page, addtop in ((0xF1, Volume.START), (PANEL_PAGE, two.start)):
            for fail, keep in ((None, False), *itertools.product((1, 2, 3, 4), (False, True, None))):
                with self.subTest(page=hex(page), fail=fail, keep=keep):
                    machine = Machine(VolumeDisk(two, **disk), NEMO, image('DIDENEMO'), two.start)
                    machine.map(0, page)
                    memory = machine.cpu.memory
                    memory[0x6000] = page
                    memory[0x38:0x3A] = b'\xFB\xC9'
                    memory[0x3800:0x3800 + len(machine.driver)] = machine.driver
                    memory[0x389E:0x38A2] = addtop.to_bytes(4, 'little')
                    machine.fail, machine.keep = fail, keep
                    self.assertTrue(machine.run(), 'зависание')
                    self.assertNotIn('ENTER', machine.texts[-1])
                    # страница та же, что в окне: до драйвера в scratch отказ ничему не мешает
                    good = not fail or page == PANEL_PAGE and fail < 3
                    self.assertIn('Volume report' if good else 'Disk read error', machine.texts[-1])
                    self.assertEqual(machine.disk.written.count, 0)
                    self.assertEqual({lba for _, lba, _ in machine.disk.addresses if 0 < lba < 700}, set())
                    if not good:
                        self.assertTrue(machine.leave(), 'нет возврата в WC')

    def test_two_paths_in_one_copy(self):
        """Два пути к каталогу в одной копии FAT: его файлы сочтены дважды, но цела другая копия."""
        for files in (0, 3):
            for worse in (0, 1):
                with self.subTest(files=files, worse=worse):
                    good = Volume()
                    for n, cluster in enumerate((3, 4)):
                        good.folder(n, cluster, name=b'DIR%d       ' % n)
                        good.chain(cluster, cluster + 2)
                        for slot in range(16):
                            good.put(cluster, slot, DELETED)
                    for slot in range(files):
                        good.file(slot, 0, 0, directory=5, name=b'FILE%d   DAT' % slot)
                    bad = good.copy()
                    bad.fat(4, 5, (worse,))                 # второй каталог ведёт в хвост первого
                    self.repaired(bad, good)

    def test_cluster_limit(self):
        """Номера от 0FFFFFF7 — служебные: кластеров с ними нет, сколько бы секторов ни было на томе."""
        for clusters, root in itertools.product((0x0FFFFFF6, 0x0FFFFFFE, 0x0FFFFFFF), (0x0FFFFFF7, 2)):
            with self.subTest(clusters=hex(clusters), root=hex(root)):
                machine = self.open(Volume(clusters, fats=1, root=root))
                self.assertIn('Not a FAT32 volume', machine.texts[-1])
        for clusters, text in ((0x0FFFFFF5, 'FAT is smaller than volume - no repair'), (0x0FFFFFF6, 'Not a FAT32 volume')):
            with self.subTest(clusters=hex(clusters), fat='на 126 кластеров'):
                volume = Volume(40, start=0)
                volume.end = volume.data + clusters
                for offset in (32, 458):                    # размер тома в BPB и в его записи о разделе
                    struct.pack_into('<I', volume.sector(0), offset, volume.end)
                self.assertIn(text, self.card(volume, 1).texts[-1])

    def test_far_disk(self):
        """Том за 2^28 секторов: адрес IDE длиннее не бывает, драйвер отбросил бы старшие биты."""
        for start, seen in (((1 << 28) - 600, True), ((1 << 28) - 39, False)):
            with self.subTest(start):
                volume = Volume(start=start)
                volume.sector(1)[:] = lfn(1, True).ljust(512, b'\0')
                machine = self.open(volume)
                self.assertIn('Volume report' if seen else 'Disk read error', machine.texts[-1])
                self.assertNotIn(1, {lba for _, lba, _ in machine.disk.addresses})
                self.same(machine, volume)

    def test_disk_smaller_than_volume(self):
        """Том с большего диска: за концом диска драйвер ждал бы вечно, а в CHS попал бы в другое место."""
        for device, driver in ((NEMO, 'DIDENEMO_CHS'), (SMUC, 'DIDESMUC_CHS')):
            for lba, cylinders, fits in ((True, 160, False), (False, 160, False), (True, 160, True),
                                         (False, 160, True), (False, 65535, False)):
                with self.subTest(driver, lba=lba, cylinders=cylinders, fits=fits):
                    total = cylinders * 4 * 17
                    volume = Volume(34822 if cylinders > 160 else 90, spc=128, fats=1, start=64)
                    last = 2 + (total - volume.data) // 128 + (-1 if fits else 1)
                    if cylinders > 160:
                        # ровно на 65536 цилиндров дальше файла: в 16 битах номер цилиндра у обоих один
                        last = 3 + 65536 * 4 * 17 // 128
                    volume.file(0, 3, 512)
                    volume.chain(3)
                    volume.put(3, 0, lfn(1, True))          # данные файла, похожие на запись каталога
                    volume.folder(1, last)
                    volume.chain(last)
                    disk = VolumeDisk(volume, cylinders=cylinders, heads=4, spt=17, lba=lba)
                    disk.total = total
                    machine = Machine(disk, device, image(driver), volume.start)
                    self.assertTrue(machine.run(), 'зависание')
                    self.assertIn('Disk is smaller than volume' if fits else 'Disk read error', machine.texts[-1])
                    self.assertNotIn('ENTER', machine.texts[-1])
                    seen = {lba for _, lba, _ in disk.addresses}
                    self.assertLess(max(seen), total)
                    self.assertNotIn(volume.lba(3), seen)
                    self.same(machine, volume)

    def test_boot_sector_overflow(self):
        """Размер FAT или тома, при котором номер сектора не помещается в 32 бита."""
        for field, size in ((36, 0xFFFFFFE4), (36, 0x80000010), (36, 0x02000001), (32, 0xFFFFFFF8)):
            for fats in (1, 2):
                with self.subTest(field, size=hex(size), fats=fats):
                    volume = Volume(fats=fats)
                    struct.pack_into('<I', volume.sector(volume.start), field, size)
                    machine = self.open(volume)
                    self.assertIn('Not a FAT32 volume', machine.texts[-1])

    def test_directory_out_of_volume(self):
        """Первый кластер каталога вне тома: его содержимое не освобождать."""
        for cluster in (0, 1, 402, 0xFFFFFFFF):
            with self.subTest(hex(cluster)):
                volume = Volume()
                volume.folder(0, cluster)
                volume.file(0, 6, 512, directory=5)         # каталог лежал в кластере 5
                volume.chain(5), volume.chain(6)
                machine = self.open(volume)
                self.assertIn('Directory tree is damaged', machine.texts[-1])
                report = self.press(machine, 'S')
                self.assertIn('Directory tree is damaged', report)
                self.assertNotIn('ENTER', report)
                self.same(machine, volume)
                machine = self.open(volume)                 # Enter без Space
                report = self.press(machine, 'E')
                self.assertIn('Directory tree is damaged', report)
                self.assertNotIn('ENTER', report)
                self.same(machine, volume)

    def test_bad_cluster_mark(self):
        """Метка плохого кластера — 28 бит: 0x00FFFFF7 ею не является."""
        for value, kept in ((0x0FFFFFF7, True), (0xAFFFFFF7, True), (0x00FFFFF7, False), (0x0FFFFFF6, False)):
            with self.subTest(hex(value)):
                bad = Volume()
                bad.fat(10, value)
                machine = self.open(bad)
                self.assertEqual(number(machine.texts[-1], 'lost'), int(not kept))
                want = bad.copy()
                if kept:
                    report = self.press(machine, 'S')
                    self.assertNotIn('ENTER', report)
                    self.assertEqual([number(report, 'lost'), self.count(report, 'Cross-linked'),
                                      self.count(report, 'Bad-size')], [0, 0, 0])
                else:
                    want.fat(10, 0)
                    self.repaired(bad, want)

    def test_lost_driver(self):
        """Страница драйвера не подключилась на любом обмене: ошибка, живое цело."""
        bad = Volume()
        bad.chain(2, 4)
        for n in range(16):
            bad.put(2, n, DELETED)
        bad.file(0, 3, 512, directory=4)
        bad.chain(3)
        bad.sector(bad.lba(3))[:] = bytes(range(256)) * 2
        want = bad.copy()
        bad.fat(7, self.EOC)
        self.assertGreater(self.interrupted(bad, want, 'fail'), 10)

    def interrupted(self, bad, want, kind, gone=False):
        """Отказ kind на каждом по счёту обмене ремонта: ошибка, а в секторах — прежнее или верное."""
        for n in range(1, 400):
            machine = self.open(bad)
            setattr(machine, kind, n)
            machine.gone = gone
            self.press(machine, 'E')
            if getattr(machine, kind):              # обменов меньше n: ремонт прошёл целиком
                self.same(machine, want)
                return n - 1
            with self.subTest(kind, n=n, gone=gone):
                self.assertRegex(machine.texts[-1], 'Disk (read|write) error')
                if machine.refused:
                    self.assertIn('Disk %s error' % machine.refused, machine.texts[-1])
                self.assertEqual(machine.after, 0, 'обмен с диском после отказа')
                for lba in {*want.sectors, *bad.sectors, *machine.disk.written}:
                    was, good = (bytes(v.sectors.get(lba, bytes(512))) for v in (bad, want))
                    self.assertIn(machine.disk.sector(lba), (was, good), lba)
                self.assertTrue(machine.leave(), 'нет возврата в WC')
        self.fail('ремонт не закончился')

    def test_report_after_repair(self):
        """Размер файлов, свободное место и число файлов — уже по исправленному тому."""
        bad = Volume()
        bad.file(0, 3, 1024)
        bad.chain(*range(3, 13))
        bad.fat(20, self.EOC)
        machine = self.open(bad)
        for keys, kb, free in (('', 1, 388), ('S', 1, 388), ('E', 5, 389), ('S', 5, 389)):
            report = self.press(machine, keys)
            self.assertEqual(number(report, r'KB in +1 user'), kb, report)
            self.assertEqual(number(report, 'available allocation'), free)
            self.assertEqual(number(report, 'KB available'), free // 2)

    def test_file_loops(self):
        """Петля в цепочке файла — одна перекрёстная ссылка, а не весь том."""
        for clusters, chain in ((400, (3,)), (400, (3, 4, 5, 6)), (400, (3, 4, 200, 201)), (131080, (3, 131073, 4)),
                                (131080, (131073, 4, 131074))):
            for back in range(len(chain)):
                with self.subTest(chain=chain, back=back):
                    want = Volume(clusters)
                    want.file(0, chain[0], len(chain) * 512)
                    want.chain(*chain)
                    bad = want.copy()
                    bad.fat(chain[-1], chain[back])
                    machine = self.open(bad)
                    report = self.press(machine, 'S')
                    self.assertEqual(self.count(report, 'Cross-linked'), 1)
                    self.press(machine, 'E')
                    self.same(machine, want)

    def test_size_of_looped_file(self):
        """Цепочка замкнута и короче или длиннее размера: в отчёте и ссылка, и размер, который изменится."""
        for clusters, chain in ((400, (3, 4, 5)), (262170, (3, 131072, 262144))):
            for size, right in ((2400, 1536), (1400, 1400), (1025, 1025), (1024, 1536), (1536, 1536), (1537, 1536)):
                for back in range(3):
                    with self.subTest(chain=chain, size=size, back=back):
                        want = Volume(clusters, fats=1)
                        want.fast = True
                        want.file(1, 3, size), want.chain(*chain)
                        want.file(0, 8, 300, name=b'NEXT    BIN'), want.chain(8)
                        bad = want.copy()
                        bad.fat(chain[-1], chain[back])
                        want.file(1, 3, right)
                        report = self.press(self.open(bad), 'S')
                        self.assertEqual((self.count(report, 'Cross-linked'), self.count(report, 'Bad-size')),
                                         (1, int(size != right)))
                        self.repaired(bad, want)

    def test_progress(self):
        """Проценты растут и кончаются на 100 в каждом проходе, и при обходе обеих копий FAT, и при общих цепочках."""
        for clusters, differ, shared in ((400, False, 0), (400, True, 0), (2046, False, 900), (131070, True, 0),
                                         (131080, False, 0)):
            bad = Volume(clusters)
            bad.file(0, 3, 1)
            bad.chain(3, 4)
            bad.file(1, 5, 1024, name=b'CROSS   DAT')
            bad.chain(5, 4)
            bad.chain(*range(20, 50))
            bad.put(2, 2, lfn(1, True))
            if differ:
                bad.fat(60, self.EOC, (1,))
            if shared:                                      # одна цепочка у четырёх файлов
                bad.chain(*range(100, 100 + shared))
                for slot in range(3, 7):
                    bad.file(slot, 100, shared * 512, name=b'SHARED%d DAT' % slot)
            machine = self.open(bad)
            self.press(machine, 'SE')
            steps = {}
            for text in machine.texts:
                for label, percent in re.findall('(Deep check|Check FATs|Check dirs|Repairing|Fix sizes|' +
                                                 r'X-links  \d|Fix LFN) *: *(\d+)%', text):
                    steps.setdefault(label, []).append(int(percent))
            # Check dirs: перед ремонтом и пересчёт после него; а копии FAT различаются — ещё имена в
            # каждой и счёт файлов во второй
            for label, passes in (('Deep check', 1 + differ), ('Check FATs', 1 + differ), ('Check dirs', 2 + 3 * differ),
                                  ('Repairing', 1), ('Fix sizes', 1), ('X-links  1', 1), ('X-links  2', 1),
                                  ('X-links  3', 1), ('Fix LFN', 1)):
                with self.subTest(clusters=clusters, differ=differ, label=label):
                    ends = [a for a, b in zip(steps[label], steps[label][1:]) if b < a] + steps[label][-1:]
                    self.assertEqual(ends, [100] * passes, steps[label])
                    self.assertEqual(steps[label].count(100), passes, steps[label])
                    self.assertLessEqual(max(steps[label]), 100)
            for text in machine.texts:                      # полоса полна только в конце
                for percent, bar in re.findall(r'(\d+)%(?: ([█▒▓░]*))?', text):
                    self.assertEqual(len(bar), 25, text)
                    self.assertEqual(len(set(bar)) == 1 and bar[0] == '█', percent == '100', (percent, bar))

    def test_size_after_fat_sync(self):
        """Копии FAT различаются, и неверен размер: он чинится по выбранной копии, другая переписывается после."""
        for copy_ in (0, 1):
            with self.subTest(copy_):
                bad = Volume()
                bad.file(0, 3, 7), bad.file(1, 6, 512), bad.file(2, 8, 7)
                bad.chain(3), bad.chain(6), bad.chain(8, 9)     # у третьего файла размер мал в обеих копиях
                want = bad.copy()
                want.file(2, 8, 1024)
                # в другой копии цепочки первых двух длиннее размеров
                bad.chain(3, 4, 5, copies=(1 - copy_,)), bad.chain(6, 7, copies=(1 - copy_,))
                machine = self.open(bad)
                order = self.writes(machine)
                self.assertEqual(self.count(self.press(machine, 'S'), 'Bad-size'), 1)
                self.press(machine, 'E')
                self.same(machine, want)
                # отметка в другую копию, размер, вся другая копия с отметкой, она же без отметки
                other = bad.start + bad.RESERVED + (1 - copy_) * bad.fat_size
                self.assertEqual([lba for lba, _ in order], [other, bad.lba(2), other, other])
                self.repaired(bad, want)

    def test_directory_tail(self):
        """Кластеры каталога за маркером конца — его: ремонт потерянных их не трогает."""
        for clusters, tail in ((400, 9), (131080, 131075)):
            with self.subTest(clusters):
                bad = Volume(clusters)
                bad.folder(0, 3)
                bad.chain(3, tail)
                bad.file(0, 5, 512, directory=3)
                bad.chain(5)
                want = bad.copy()
                bad.chain(6, 7)
                self.repaired(bad, want, 'E')

    def test_lost_write(self):
        """Не записался любой по счёту сектор: ошибка, запись дальше не идёт, выход в WC."""
        bad = Volume()
        bad.file(0, 3, 9 * 512), bad.chain(3, 4)
        bad.file(1, 5, 1024, name=b'CROSS   DAT'), bad.chain(5, 4)
        bad.put(2, 2, lfn(1, True))
        bad.chain(200, 201)
        bad.fat(300, self.EOC, (1,))
        whole = self.open(bad)
        self.press(whole, 'SE')
        self.assertGreaterEqual(whole.disk.written.count, 7)
        for n in range(1, whole.disk.written.count + 1):
            with self.subTest(n):
                machine = self.open(bad)
                machine.disk.written.lose = n
                self.press(machine, 'SE')
                self.assertIn('Disk write error', machine.texts[-1])
                self.assertEqual(machine.disk.written.count, n)
                self.assertTrue(machine.leave(), 'нет возврата в WC')

    def test_lost_write_of_any_byte(self):
        """Диск промолчал, что сектор не записан, а отличие — в одном байте: хоть первом, хоть последнем."""
        for at in (0, 1, 254, 255, 256, 257, 510, 511):
            with self.subTest(at):
                bad = Volume()
                bad.fat(128 + at // 4, 1 << at % 4 * 8)
                want = bad.copy()
                want.fat(128 + at // 4, 0)
                machine = self.open(bad)
                machine.disk.written.lose, machine.disk.quiet = 1, True
                self.press(machine, 'SE')
                self.assertEqual(machine.disk.written.count, 1)
                self.same(machine, bad, 'Disk write error')
                self.repaired(bad, want)

    def test_too_many_directories(self):
        """Каталогов больше, чем помнит плагин: об этом сказано в отчёте, ремонта нет."""
        volume = Volume(8230, spc=128)
        volume.chain(2, 3, 4, 5, 6)
        for n in range(8192):
            volume.folder(n, n + 10, name=b'D%07d   ' % n)
            volume.fat(n + 10, self.EOC)
        volume.file(0, 8202, 2 * 65536, directory=10 + 8191)    # в каталоге, до которого очередь не дошла
        volume.chain(8202, 8203)
        volume.chain(8202, copies=(1,))
        volume.put(10, 0, lfn(1, True))
        volume.fat(8207, self.EOC)
        volume.fast = True
        for keys, text in (('', 'Dir tree too large - check is incomplete'),
                           ('E', 'Dir tree too large - check is incomplete')):  # копии различаются
            machine = self.open(volume)
            report = self.press(machine, keys)
            self.assertIn(text, report)
            self.same(machine, volume)
            for line in (r'\? KB in +\? directories', r'\? KB in +\? user files', r'\? lost', r'\? orphaned'):
                self.assertRegex(report, r'(?:\r|^) +' + line)
            self.assertEqual(number(report, 'available allocation'), 8230 - 8192 - 5 - 3)
        self.assertNotIn('ENTER', report)
        self.assertEqual(number(report, 'backup-FAT'), 1)
        self.assertRegex(report, r'Cross-linked: +\?  Bad-size: +\?')

    def test_two_reasons_of_refusal(self):
        """Одна копия FAT обойдена не вся, в другой файлов больше, чем помнит плагин: важнее первое."""
        volume = Volume(8800, spc=128)
        volume.fast = True
        self.full(volume, 2)
        volume.chain(2, 3, 4, 5, 6, copies=(0,)), volume.chain(2, 7, copies=(1,))
        volume.chain(3, 4, 5, 6, copies=(1,)), volume.chain(7, copies=(0,))
        for n in range(8192):
            volume.folder(n, 600 + n, directory=3, name=b'D%07d   ' % n)
            volume.chain(600 + n)
        empty = b''.join(struct.pack('<11sB20x', b'EMPTY   DAT', 0x20) for _ in range(16))
        for n in range(4):
            first = 10 + 20 * n
            volume.folder(n, first, directory=7, name=b'F%07d   ' % n)
            volume.chain(*range(first, first + 17))
            for sector in range(2048):
                volume.sector(volume.lba(first + sector // 128) + sector % 128)[:] = empty
            volume.file(0, 100 + n // 2, 10, directory=first)       # у двух пар файлов — общие кластеры
        volume.chain(100), volume.chain(101)
        volume.file(0, 0, 0, directory=10 + 16)
        machine = self.open(volume)
        for keys in ('', 'S'):
            report = self.press(machine, keys)
            self.assertIn('Dir tree too large - check is incomplete', report)
        self.assertNotIn('ENTER', report)
        self.assertRegex(report, r'Cross-linked: +\?  Bad-size: +\?')
        self.same(machine, volume)

    def test_many_owners_across_windows(self):
        """Много файлов с общим хвостом в трёх окнах: все обрезаются за один ремонт."""
        for files, tail in ((33, (131073, 9, 262145)), (140, (131073, 9, 262145)), (140, (262145, 131073, 9)),
                            (300, (262145, 131073, 9))):
            with self.subTest(files=files, tail=tail):
                bad = Volume(262160, spc=8, fats=1)
                bad.chain(2, 3, 4)                      # в кластере каталога 128 записей
                bad.file(0, tail[0], 3 * 4096, name=b'FIRST   DAT')
                bad.chain(*tail)
                want = bad.copy()
                for n in range(files):
                    head = 20 + n if n % 3 else 131100 + n
                    name = b'F%07dDAT' % n
                    bad.file(1 + n, head, 4 * 4096, name=name)
                    want.file(1 + n, head, 4096, name=name)
                    bad.chain(head, end=tail[0]), want.chain(head)
                machine = self.open(bad)
                self.press(machine, 'SE')
                self.same(machine, want)

    def test_live_file_opens_common_ring(self):
        """Кольцо общее у настоящего файла и у записи, на вид старой: размыкает его настоящий."""
        for clusters, (a, b, c) in ((400, (5, 6, 7)), (262155, (5, 131072, 262144))):
            for order in ((3, 4), (4, 3)):
                with self.subTest(clusters=clusters, order=order):
                    bad = Volume(clusters)
                    bad.fast = True
                    for slot, cluster in enumerate(order):
                        bad.folder(slot, cluster, name=b'D%07d   ' % cluster)
                    bad.chain(3, 8, end=0), bad.chain(4)        # каталог 3 кончается удалёнными записями
                    self.full(bad, 3)
                    bad.file(0, b, 1300, directory=8, name=b'OLD     DAT')
                    bad.file(0, a, 1299, directory=4, name=b'LIVE    DAT')
                    bad.chain(a, b, c, end=a)
                    want = bad.copy()
                    want.chain(3, 8), want.chain(a, b, c)
                    want.file(0, 0, 0, directory=8, name=b'OLD     DAT')
                    self.repaired(bad, want)
                    bad.file(0, a, 2000, directory=4, name=b'LIVE    DAT')      # а повреждённый — после старой
                    want.file(0, b, 1300, directory=8, name=b'OLD     DAT')
                    want.file(0, 0, 0, directory=4, name=b'LIVE    DAT')
                    want.chain(b, c, a)
                    self.repaired(bad, want)

    # --- выбор копии FAT ---

    def test_own_ring_is_not_shared(self):
        """Файл замкнут сам на себя: свои кластеры второй раз — не спор с другим файлом."""
        for clusters, (a, b, c) in ((400, (3, 4, 6)), (262155, (262144, 262145, 6))):
            for loop in (a, b):
                for worse in (0, 1):
                    with self.subTest('свой хвост', clusters=clusters, loop=loop, worse=worse):
                        bad = Volume(clusters)
                        bad.fast = True
                        bad.file(0, a, 1111, name=b'PART    BIN')
                        bad.file(1, 7, 789, name=b'KEEP    BIN')
                        bad.chain(a, b, c), bad.chain(7, 5)
                        want = bad.copy()
                        want.file(0, a, 1024, name=b'PART    BIN')
                        want.chain(a, b), want.fat(c, 0)
                        bad.fat(b, 5, (worse,)), bad.fat(b, loop, (1 - worse,))
                        self.repaired(bad, want)
        for clusters, a in ((400, 3), (262155, 3), (262155, 262144)):
            for worse in (0, 1):
                with self.subTest('чужая ссылка в кольцо', clusters=clusters, a=a, worse=worse):
                    bad = Volume(clusters)
                    bad.fast = True
                    bad.file(0, a, 1700, name=b'F       DAT')
                    bad.chain(a, a + 1, a + 2, 20)
                    bad.file(1, 9, 800, name=b'G       DAT')
                    bad.chain(9, 10)
                    want = bad.copy()
                    want.chain(a, a + 1, a + 2), want.fat(20, 0)
                    want.file(0, a, 1536, name=b'F       DAT')
                    bad.fat(a + 2, a, (1 - worse,)), bad.fat(9, a, (worse,))
                    self.repaired(bad, want)
        for value, last in ((3, 3), (1, 3), (3, 4), (3, 5), (4, 5), (5, 5)):
            with self.subTest('новый файл', value=value, last=last):
                good = Volume()
                self.full(good, 2)
                good.chain(2, 9)
                good.file(0, 3, (last - 2) * 512 - 181, directory=9, name=b'NEW     TXT'), good.chain(*range(3, last + 1))
                early = [(2, self.EOC), *((n, 0) for n in range(3, last + 1))]
                for old in (0, 1):
                    bad = good.copy()
                    bad.fat(9, 0)
                    bad.fat(last, value, (1 - old,))
                    for cluster, was in early:
                        bad.fat(cluster, was, (old,))
                    self.repaired(bad, good)

    def test_old_ring_is_not_an_error(self):
        """Файл из старой на вид записи замкнут сам на себя: спора нет, копия от этого не хуже."""
        for loop in ((3,), (3, 4), (3, 4, 5)):
            for end in (3, 1):
                for side in (0, 1):
                    with self.subTest(loop=loop, end=end, side=side):
                        bad = Volume()
                        self.full(bad, 2)
                        bad.file(0, 3, len(loop) * 512 - 391, directory=9, name=b'OLD     DAT')
                        bad.chain(*loop, end=end)
                        want = bad.copy()
                        want.chain(2, 9), want.chain(*loop)
                        bad.fat(2, 9, (side,)), bad.fat(2, 10, (1 - side,))
                        self.repaired(bad, want)

    def test_old_record_beyond_its_size(self):
        """Чужой кластер — за концом файла из старой записи: ему он не нужен, и копия не хуже."""
        for tail in ((), (5,)):                     # сразу за размером или дальше
            for side in (0, 1):
                with self.subTest(tail=tail, side=side):
                    bad = Volume()
                    self.full(bad, 2, 8)
                    bad.file(0, 3, 111, name=b'LIVE    BIN'), bad.chain(3)
                    bad.file(0, 0, 0, directory=8, name=b'READY   OK ')
                    bad.file(0, 4, 311, directory=9, name=b'OLD     TMP')
                    want = bad.copy()
                    want.chain(2, 8, 9), want.chain(4, *tail)
                    if tail:                        # лишний, но ничей: файл растёт
                        want.file(0, 4, 1024, directory=9, name=b'OLD     TMP')
                    bad.chain(8, 9, end=0), bad.chain(4, *tail, 3)
                    bad.fat(2, 8, (side,)), bad.fat(2, self.EOC, (1 - side,)), bad.chain(3)
                    self.repaired(bad, want)

    def test_start_of_whole_file_in_any_order(self):
        """Начало целого файла свободно в обеих копиях, другой целый файл на нём кончается: выбор
        копии не зависит от порядка записей."""
        for clusters, (a, b, c, d) in ((400, (3, 4, 5, 6)), (262160, (131072, 262144, 5, 131073))):
            sizes = {'A': (a, 800), 'B': (b, 400), 'C': (c, 800), 'D': (d, 900), 'E': (b, 300)}
            for names in ('ABC', 'ABCD', 'ABCE') if clusters == 400 else ('ABCD',):
                orders = [''.join(p) for p in itertools.permutations(names)] if clusters == 400 else \
                    [names, names[::-1], names[1:] + names[:1]]
                for link in (0, 1):
                    kept = set()
                    for order in orders:
                        bad = Volume(clusters)
                        bad.fast = True
                        for slot, name in enumerate(order):
                            bad.file(slot, *sizes[name], name=name.encode() + b'       DAT')
                        bad.chain(c, a), bad.fat(a, b, (link,))
                        if 'D' in names:
                            bad.fat(d, b)
                        machine = self.open(bad)
                        self.press(machine, 'SE')
                        fats = [(cluster, struct.unpack_from('<I', machine.disk.sector(
                            bad.start + bad.RESERVED + cluster // 128), cluster % 128 * 4)[0]) for cluster in (a, b, c, d)]
                        kept.add(tuple(fats))
                        at = struct.unpack_from('<H4xHI', machine.disk.sector(bad.lba(2)), order.index('B') * 32 + 20)
                        if 'E' not in names:            # у B один соперник за начало — E
                            self.assertEqual((at[0] << 16 | at[1], at[2]), sizes['B'], order)
                    with self.subTest(clusters=clusters, names=names, link=link):
                        self.assertEqual(len(kept), 1, kept)
                        self.assertEqual(dict(*kept)[a], self.EOC)
                        if names == 'ABC':
                            self.assertEqual(dict(*kept)[c], a)     # C цел: взята копия, где A кончается раньше

    def test_name_of_new_directory(self):
        """Новый каталог в продолжении корня, свободном в обеих копиях: пустой он или нет, имя не теряется."""
        for inside in (False, True):
            for new in (0, 1):
                with self.subTest(inside=inside, new=new):
                    bad = Volume()
                    self.full(bad, 2)
                    bad.folder(0, 12, directory=9, name=b'NEW        ')
                    bad.folder(0, 12, directory=12, name=b'.          ')
                    bad.folder(1, 0, directory=12, name=b'..         ')
                    if inside:
                        bad.file(2, 0, 0, directory=12, name=b'FLAG    OK ')
                    want = bad.copy()
                    want.chain(2, 9), want.chain(12)
                    bad.fat(2, 9, (new,)), bad.chain(12, copies=(new,))
                    self.repaired(bad, want)
        for side in (0, 1):                         # занят в обеих копиях: запись старая, имя не в счёт
            with self.subTest('старый', side=side):
                bad = Volume()
                self.full(bad, 2)
                bad.folder(0, 12, directory=9, name=b'OLD        ')
                want = bad.copy()
                bad.chain(12), bad.fat(2, 9, (side,))
                self.repaired(bad, want)

    def test_errors_of_old_records_do_not_choose(self):
        """Ошибка есть только у записи, на вид старой: копия от этого не хуже."""
        for size in (1, 0):
            for worse in (0, 1):
                with self.subTest(size=size, worse=worse):
                    bad = Volume()
                    self.full(bad, 2, 8)
                    bad.chain(2, 8, 9, end=0, copies=(1 - worse,))
                    bad.file(0, 0, 0, directory=8, name=b'READY   OK ')
                    bad.file(0, 0, size, directory=9, name=b'OLD     TMP')
                    want = bad.copy()
                    want.chain(2, 8, 9)
                    want.file(0, 0, 0, directory=9, name=b'OLD     TMP')
                    self.repaired(bad, want)

    def test_live_file_and_old_record_share_cluster(self):
        """Кластер делят настоящий файл и запись, на вид старая: кто из них раньше, неважно."""
        for live, start in ((513, 3), (512, 3), (1300, 4), (1300, 3)):
            for worse in (0, 1):
                with self.subTest('настоящий раньше', live=live, start=start, worse=worse):
                    bad = Volume()
                    self.full(bad, 2)
                    bad.file(0, 3, live, name=b'LIVE    DAT'), bad.chain(3)
                    bad.file(0, start, 318, directory=9, name=b'OLD     TMP')
                    bad.file(1, 10, 701, directory=9, name=b'NEW     TXT')
                    want = bad.copy()
                    if live == 1300:                    # целый файл замкнут, и старая запись — в том же кольце
                        bad.chain(3, 4, 5, end=3), want.chain(3, 4, 5)
                    else:
                        want.file(0, 3, 512, name=b'LIVE    DAT')
                    bad.fat(2, 9, (worse,)), bad.fat(10, 11, (worse,))
                    self.repaired(bad, want)
        for clusters, (a, b) in ((400, (10, 11)), (262155, (131072, 262144))):
            for size in (700, 1200):
                for worse in (0, 1):
                    with self.subTest('старая раньше', clusters=clusters, size=size, worse=worse):
                        good = Volume(clusters)
                        good.fast = True
                        self.full(good, 2)
                        good.file(0, 5, 700, name=b'LIVE    DAT'), good.chain(5, 6)
                        good.file(0, a, size, directory=8, name=b'OLD     DAT')
                        bad = good.copy()           # в одной копии — прежняя таблица
                        bad.fat(2, 8, (worse,)), bad.chain(5, a, b, copies=(worse,))
                        self.repaired(bad, good)

    def test_old_claims_of_one_copy_stay_there(self):
        """Кластер занят старой записью в одной копии: в другой его делят настоящие файлы, и спор там обычный."""
        for worse in (0, 1):
            with self.subTest(worse=worse):
                volume = Volume()
                volume.file(0, 5, 2000, name=b'P       DAT'), volume.chain(5)
                volume.file(1, 5, 2000, name=b'Q       DAT')
                volume.file(2, 40, 1500, name=b'W       DAT'), volume.chain(40)
                volume.folder(3, 20), volume.chain(20, 21, end=0)
                self.full(volume, 2, 20)
                volume.file(0, 30, 1000, directory=21, name=b'NEW     DAT')     # его цепочка — только в копии 1 - worse
                volume.file(0, 5, 500, directory=9, name=b'OLD     DAT')        # продолжение корня — только в копии worse
                want = volume.copy()
                volume.chain(30, 31, copies=(1 - worse,))
                volume.chain(2, 9, end=0, copies=(worse,)), volume.chain(40, 41, 42, copies=(worse,))
                want.chain(30, 31), want.chain(20, 21)
                want.file(0, 5, 512, name=b'P       DAT'), want.file(1, 0, 0, name=b'Q       DAT')
                want.file(2, 40, 512, name=b'W       DAT')
                self.repaired(volume, want)

    def test_interrupted_repair_is_finished(self):
        """Ремонт прервался на любой записи: следующий берёт ту же копию FAT и приходит к тому же."""
        good = Volume()
        good.chain(2, 130)
        self.full(good, 2, 130)
        good.file(0, 3, 2261, name=b'GROW    BIN'), good.chain(3, 4, 5, 6, 7)
        good.file(1, 140, 789, name=b'LIVE    BIN'), good.chain(140, 141)
        good.file(2, 260, 700, name=b'SIZE    BIN'), good.chain(260, 261)
        good.file(0, 150, 680, directory=131, name=b'PAST    BIN')
        for src in (0, 1):
            for headers in ((), (src,), (1 - src,), (0, 1)):
                bad = good.copy()
                old = (1 - src,)
                bad.chain(3, copies=old), bad.chain(140, copies=old)
                for cluster in (4, 5, 6, 7, 141):
                    bad.fat(cluster, 0, old)
                bad.chain(2, 130, 131, copies=old), bad.chain(150, 151, copies=old)
                bad.file(2, 260, 5000, name=b'SIZE    BIN')         # и ошибки, общие для обеих
                want = good.copy()
                want.file(2, 260, 1024, name=b'SIZE    BIN')
                bad.chain(300, 301), bad.fat(301, 302)
                bad.put(130, 3, lfn(1, True))
                want.put(130, 3, b'\xE5' + lfn(1, True)[1:])
                bad.fat(0, 0, headers)
                whole = self.repaired(bad, want)
                writes = whole.disk.written.count
                self.assertGreaterEqual(writes, 7)
                for stop, part in itertools.product(range(1, writes + 1), (0, 256)):
                    with self.subTest(src=src, headers=headers, stop=stop, part=part):
                        machine = self.open(bad)
                        self.press(machine, 'S')
                        machine.disk.written.lose, machine.disk.written.part = stop, part
                        self.press(machine, 'E')
                        self.assertIn('Disk write error', machine.texts[-1])
                        self.finished(bad, machine, want)

    def finished(self, bad, machine, want):
        """Ремонт тома bad прервался; следующий запуск его заканчивает."""
        left = bad.copy()
        for lba, sector in machine.disk.written.items():
            left.sector(lba)[:] = sector
        last = machine.disk.written.lose == machine.disk.written.count and machine.disk.written.part
        done = last and all(left.sector(lba) == want.sector(lba) for lba in {*left.sectors, *want.sectors})
        if done:                                    # не записался только конец последнего сектора, а он прежний
            self.assertNotIn('ENTER', self.press(self.open(left), 'S'))
        else:
            self.repaired(left, want)

    def test_mark_of_interrupted_repair(self):
        """Копию, которую ремонт не дописал, не берут, даже если по ней данных больше."""
        mark = 0x00444B43
        for src in (0, 1):
            old = (1 - src,)
            good = Volume()
            self.full(good, 2)
            good.file(0, 140, 1700, name=b'LIVE    BIN'), good.chain(140, 141, 142, 143)
            good.file(0, 10, 900, directory=9, name=b'PAST    BIN')
            bad = good.copy()
            bad.chain(2, 9, copies=old), bad.chain(10, 11, copies=old)
            bad.chain(140, copies=old)
            for cluster in (141, 142, 143):
                bad.fat(cluster, 0, old)
            with self.subTest('с начала', src=src):
                self.repaired(bad, good)
            with self.subTest('дописан не весь', src=src):
                bad.chain(140, 141, 142, 143), bad.fat(1, mark, old)
                self.repaired(bad, good)
            with self.subTest('отметка в обеих', src=src):          # тогда решают данные
                want = bad.copy()
                want.chain(2, 9), want.chain(10, 11), want.fat(1, self.EOC)
                bad.fat(1, mark)
                self.repaired(bad, want)


    def full(self, volume, *directories):
        """Заполнить свободные записи каталогов удалёнными: маркера конца в них нет."""
        for directory in directories:
            for slot in range(16 * volume.spc):
                at = volume.sector(volume.lba(directory) + slot // 16)
                if not any(at[slot % 16 * 32:slot % 16 * 32 + 32]):
                    volume.put(directory, slot, DELETED)

    def both(self, good, damage, other=()):
        """Повреждение в любой из копий: после ремонта — good."""
        for worse in (0, 1):
            with self.subTest(worse=worse):
                bad = good.copy()
                for cluster, value in damage:
                    bad.fat(cluster, value, (worse,))
                for cluster, value in other:
                    bad.fat(cluster, value, (1 - worse,))
                self.repaired(bad, good)

    def test_lost_cluster_with_old_record(self):
        """Кластер потерян, в нём старая запись о живом файле, и одна копия ведёт корень в него."""
        for name in (b'OLD     DAT', b'KEEP    DAT'):
            for empty in (False, True):
                with self.subTest(name=name, empty=empty):
                    good = Volume()
                    good.folder(0, 12), good.chain(12)
                    self.full(good, 2)
                    good.file(0, 11, 101, directory=12, name=b'KEEP    DAT')
                    good.chain(11)
                    good.file(0, 11, 101, directory=9, name=name)
                    if empty:
                        good.file(1, 0, 0, directory=9, name=b'EMPTY   DAT')
                    self.both_lost(good, [(2, 9)], 9)

    def both_lost(self, good, damage, *lost):
        """Как both, но в обеих копиях ещё и потерянные кластеры lost."""
        for worse in (0, 1):
            with self.subTest(worse=worse):
                bad = good.copy()
                for cluster in lost:
                    bad.fat(cluster, self.EOC)
                for cluster, value in damage:
                    bad.fat(cluster, value, (worse,))
                self.repaired(bad, good)

    def test_equal_sums_of_clusters(self):
        """Файлу достались другие кластеры с той же суммой номеров: важнее верная цепочка."""
        good = Volume()
        good.file(0, 3, 1189, name=b'KEEP    DAT')
        good.chain(3, 4, 7)
        self.full(good, 2)
        good.file(0, 0, 0, directory=9, name=b'EMPTY   DAT')
        for tail in ((5, 6, 8), (5, 6), (5, 6, 8, 10)):
            with self.subTest(tail=tail):
                damage = [(2, 9), (9, self.EOC), (3, 5), *zip(tail, tail[1:]), (tail[-1], self.EOC if len(tail) > 2 else 1)]
                self.both(good, damage, [(20, self.EOC)])

    def test_root_led_through_file(self):
        """Копия без ошибок, где корень проходит через файл, хуже копии без маркера конца каталога."""
        for size in (101, 0x200):
            for end in (0, 1, 0x0FFFFFF7):
                with self.subTest(size=size, end=end):
                    good = Volume()
                    good.chain(2, 9)
                    self.full(good, 2)
                    good.file(0, 11, size, directory=9, name=b'KEEP    DAT')
                    good.chain(11)
                    self.both(good, [(2, 11), (11, 9)], [(9, end)])

    def test_directory_mark_lost_in_both(self):
        """Маркера конца каталога нет ни в одной копии, а одна обрывает его раньше: файлы за обрывом целы."""
        for clusters in ((11,), (11, 12, 13)):
            for folder in (False, True):
                with self.subTest(clusters=clusters, folder=folder):
                    good = Volume()
                    good.chain(2, 9)
                    self.full(good, 2)
                    good.file(0, 11, len(clusters) * 512 - 9, directory=9, name=b'KEEP    DAT')
                    good.chain(*clusters)
                    if folder:
                        good.folder(1, 20, directory=9), good.chain(20)
                        good.file(0, 21, 600, directory=20, name=b'INNER   DAT'), good.chain(21, 22)
                    self.both(good, [(2, self.EOC), (9, 0)], [(9, 0)])

    def test_old_record_on_tail_of_file(self):
        """Старая запись указывает внутрь живого файла: копия, где она видна, хуже копии без маркера конца."""
        good = Volume()
        good.file(0, 3, 700, name=b'KEEP    DAT')
        good.chain(3, 4)
        self.full(good, 2)
        good.file(0, 4, 1, directory=9, name=b'OLD     DAT')
        for end in (0, 1):
            with self.subTest(end=end):
                self.both(good, [(2, 9)], [(2, end)])

    def test_old_record_claims_before_live_file(self):
        """Старая запись стоит раньше живого файла и ведёт в его цепочку: данные копии считаются за файлом."""
        for size in (1, 512, 1200, 1536):
            for tail in ((3, 4), (4,)):
                with self.subTest(size=size, tail=tail):
                    good = Volume()
                    good.chain(2)
                    good.folder(0, 5), good.chain(5)
                    self.full(good, 2)
                    good.file(0, 3, 700, directory=5, name=b'KEEP    DAT')
                    good.chain(3, 4)
                    for cluster in (3, 4):
                        good.sector(good.lba(cluster))[:] = bytes([cluster]) * 512
                    good.file(0, 6, size, directory=9, name=b'OLD     DAT')
                    for worse in (0, 1):                    # в другой копии потерян хвост файла
                        bad = good.copy()
                        bad.fat(2, 9, (1 - worse,)), bad.fat(6, tail[0], (1 - worse,))
                        bad.fat(6, self.EOC, (worse,)), bad.fat(3, self.EOC, (worse,))
                        machine = self.open(bad)
                        self.press(machine, 'SE')
                        for copy_ in (0, 1):
                            fat = machine.disk.sector(bad.start + bad.RESERVED + copy_ * bad.fat_size)
                            self.assertEqual(struct.unpack_from('<2I', fat, 12), (4, self.EOC), 'хвост файла')
                        for cluster in (3, 4, 5):           # данные файла и каталог с его записью
                            self.assertEqual(machine.disk.sector(bad.lba(cluster)), bytes(good.sector(good.lba(cluster))))

    def test_old_records_split_live_file(self):
        """Старые записи в свободном продолжении каталога ведут в целый файл: он остаётся целым."""
        for more in ('нет', 'в одной копии', 'в обеих'):
            for sizes in ((888, 376), (888, 0), (1, 376), (0, 376), (1400, 1), (2000, 2000)):
                for where in (0, 1, None):                  # в какой копии неверна ссылка; None — в обеих
                    with self.subTest(more=more, sizes=sizes, where=where):
                        good = Volume()
                        good.file(0, 3, 1400, name=b'KEEP    BIN')
                        good.chain(3, 4, 5)
                        for cluster in (3, 4, 5):
                            good.sector(good.lba(cluster))[:] = bytes([cluster]) * 512
                        self.full(good, 2)
                        good.file(0, 4 if sizes[0] else 0, sizes[0], directory=10, name=b'OLD1    BIN')
                        good.file(1, 5 if sizes[1] else 0, sizes[1], directory=10, name=b'OLD2    BIN')
                        good.file(2, 20, 444, directory=10, name=b'MORE    BIN')
                        copies = (0, 1) if where is None else (where,)
                        bad = good.copy()
                        bad.fat(2, 10, copies)
                        if more != 'нет':
                            bad.fat(20, self.EOC, None if more == 'в обеих' else copies)
                        machine = self.open(bad)
                        self.press(machine, 'SE')
                        for n in (0, 1):
                            fat = machine.disk.sector(bad.start + bad.RESERVED + n * bad.fat_size)
                            self.assertEqual(struct.unpack_from('<3I', fat, 12), (4, 5, self.EOC), 'цепочка файла')
                            if where is not None and any(sizes):
                                self.assertEqual(struct.unpack_from('<I', fat, 8)[0], self.EOC, 'корень')
                        for cluster in (3, 4, 5, 2):        # данные файла и корень с его записью
                            self.assertEqual(machine.disk.sector(bad.lba(cluster)), bytes(good.sector(good.lba(cluster))))
                        self.assertNotIn('ENTER', self.press(machine, 'S'))

    def test_old_directory_inside_live_file(self):
        """Старая запись о каталоге ведёт внутрь целого файла: чинить нечем, файл не трогать."""
        for where in (0, 1, None):
            for cluster in (3, 4, 5):
                with self.subTest(where=where, cluster=cluster):
                    good = Volume()
                    good.file(0, 3, 1400, name=b'KEEP    BIN')
                    good.chain(3, 4, 5)
                    self.full(good, 2)
                    good.folder(0, cluster, directory=10, name=b'OLDDIR     ')
                    bad = good.copy()
                    bad.fat(2, 10, None if where is None else (where,))
                    if where is not None:
                        self.repaired(bad, good)
                        continue
                    machine = self.open(bad)
                    report = self.press(machine, 'S')
                    self.assertIn('Directory tree is damaged', report)
                    self.assertNotIn('ENTER', report)
                    self.same(machine, bad)

    def test_two_paths_in_second_window(self):
        """К каталогу во втором окне ведут два пути: числа файлов нет и при другой ошибке дерева."""
        for cluster in (4, 131072):
            for other in ('нет', 'кластер 1', 'кольцо'):
                with self.subTest(cluster=cluster, other=other):
                    volume = Volume(131074, spc=2, fats=1)
                    volume.fast = True
                    volume.folder(0, cluster), volume.folder(1, cluster, name=b'ALSO       ')
                    volume.chain(cluster)
                    volume.file(0, 6, 1024, directory=cluster), volume.chain(6)
                    if other == 'кластер 1':
                        volume.folder(2, 1, name=b'BAD        ')
                    elif other == 'кольцо':
                        volume.folder(2, 8, name=b'RING       '), volume.chain(8, 9, end=8)
                        self.full(volume, 8, 9)
                    machine = self.open(volume)
                    report = self.press(machine, 'S')
                    self.assertIn('Directory tree is damaged', report)
                    self.assertNotIn('ENTER', report)
                    self.assertRegex(report, r'KB in\s+\? directories')
                    self.assertRegex(report, r'KB in\s+\? user files')
                    self.assertRegex(report, r'\n? +\? lost')
                    self.same(machine, volume)

    def test_fields_of_other_fat(self):
        """Размер сектора, число записей корня и длина FAT не как у FAT32: такой том не откроет и сам WC."""
        plain = Volume().sector(17)
        fields = [(at, plain[at] ^ 1 << bit) for at in (11, 12, 17, 18, 22, 23) for bit in (0, 1, 7)]
        for at, value in fields + [(13, value) for value in (0, 3, 6, 12, 96, 127, 129, 255)]:    # не степень двойки
            with self.subTest(at=at, value=value):
                volume = Volume()
                volume.fat(7, self.EOC)
                volume.sector(volume.start)[at] = value
                machine = self.open(volume)
                self.assertIn('Not a FAT32 volume', machine.texts[-1])
                self.same(machine, volume)

    def test_two_sizes(self):
        """В BPB два разных размера тома: какой верен, не узнать, и файлы в конце тома не трогать."""
        size = Volume().end - Volume.START
        for small, big, good in ((size, size - 1, False), (size - 1, size, False), (size, size + (1 << 16), False),
                                 (0, size, True), (size, size, True)):
            with self.subTest(small=small, big=big):
                volume = Volume()
                volume.spare = 70000
                volume.file(0, 401, 512), volume.chain(401), volume.fat(7, self.EOC)
                struct.pack_into('<I', volume.sector(0), 446 + 12, size + (1 << 16))
                struct.pack_into('<H', volume.sector(volume.start), 19, small)
                struct.pack_into('<I', volume.sector(volume.start), 32, big)
                copy_ = volume.copy()               # то же — только в копии сектора
                struct.pack_into('<H', copy_.sector(volume.start), 50, 6)
                copy_.sectors[volume.start + 6] = bytearray(copy_.sector(volume.start))
                struct.pack_into('<H', copy_.sector(volume.start), 19, 0)
                if good:
                    self.allowed(volume, True), self.allowed(copy_, True)
                    struct.pack_into('<H', copy_.sector(volume.start + 6), 19, 0)
                    struct.pack_into('<H', copy_.sector(volume.start), 19, small)
                    self.allowed(copy_, True)       # а в копии — один
                else:
                    machine = self.open(volume)
                    self.assertIn('Not a FAT32 volume', machine.texts[-1])
                    self.same(machine, volume)
                    self.refused(copy_, 'Boot sector copies differ - no repair')

    def test_partition_of_unmounted_panel(self):
        """Панель без раздела: берётся первый FAT32 из MBR, записи без длины пропускаются."""
        for kind in (0x0B, 0x0C, 0x07, 0):
            for length in (0, 9):
                with self.subTest(kind=kind, length=length):
                    volume = Volume(start=700)
                    volume.fat(7, self.EOC)
                    self.tables(volume, {0: [(kind, 17, length), (0x0C, 700, volume.end - 700)]}, 0x80 * (kind % 2) + kind % 3)
                    machine = Machine(VolumeDisk(volume, cylinders=160, heads=4, spt=17, lba=True), NEMO,
                                      image('DIDENEMO'), 0)
                    machine.cpu.memory[PANEL + 28] = 0      # не смонтирована
                    self.assertTrue(machine.run())
                    first = 17 if kind in (0x0B, 0x0C) and length else 700
                    self.assertEqual([lba for _, lba, _ in machine.disk.addresses][:2], [0, first])
                    if kind in (0x0B, 0x0C) and length:
                        self.assertIn('Not a FAT32 volume', machine.texts[-1])
                        continue
                    want = volume.copy()
                    want.fat(7, 0)
                    self.press(machine, 'E')
                    self.same(machine, want)

    def test_fat_smaller_than_volume(self):
        """Кластеров больше, чем записей в FAT: данные начинаются не там, где сказано, — ремонта нет."""
        for clusters, spc, more, short in ((126, 1, 0, 0), (126, 1, 1, 0), (126, 2, 1, 0), (126, 2, 2, 0),
                                           (300, 1, 0, 1), (300, 4, 0, 1)):
            for fats in (1, 2):
                with self.subTest(clusters=clusters, spc=spc, more=more, short=short, fats=fats):
                    volume = Volume(clusters, spc=spc, fats=fats)
                    volume.fat(7, self.EOC)
                    volume.end += more
                    volume.sector(0)[458:462] = struct.pack('<I', volume.end - volume.start)
                    boot = volume.sector(volume.start)
                    struct.pack_into('<II', boot, 32, volume.end - volume.start, volume.fat_size - short)
                    if more < spc and not short:
                        self.allowed(volume, True)
                    else:
                        self.refused(volume, 'FAT is smaller than volume - no repair')

    def test_another_disk_before_repair(self):
        """Пока ждали клавишу, носитель сменили: перед первой записью загрузочный сектор уже не тот."""
        def volume(serial, **geometry):
            made = Volume(**geometry)
            made.sector(made.start)[67:71] = serial
            made.fat(7, self.EOC)
            return made
        first = volume(b'1111')
        for other in (volume(b'1112'), volume(b'1111', start=24), Volume(1000, start=24)):
            for keys in ('E', 'SE'):
                with self.subTest(keys=keys, start=other.start):
                    machine = self.open(first)
                    if keys == 'SE':
                        self.press(machine, 'S')
                    self.assertIn('ENTER', machine.texts[-1])
                    machine.disk.payload = other
                    self.assertTrue(machine.press_enter(), 'зависание')
                    if 'ENTER' in machine.texts[-1]:            # проверка нашла другие ошибки и показала их
                        self.assertTrue(machine.press_enter(), 'зависание')
                    self.assertIn('Disk read error', machine.texts[-1])
                    self.assertEqual(machine.disk.written.count, 0)
                    self.same(machine, other)
                    self.assertTrue(machine.leave(), 'нет возврата в WC')
        first = volume(b'2026')
        others = [volume(b'2034'), volume(b'6202')]             # простые суммы не отличают их от 2026
        for at in (0, 1, 254, 255, 256, 257, 509, 510, 511):
            others.append(volume(b'2026'))
            others[-1].sector(others[-1].start)[at] ^= 1
        for n, other in enumerate(others):
            with self.subTest('отличие', n=n):
                machine = self.open(first)
                self.press(machine, 'S')
                machine.disk.payload = other
                self.assertTrue(machine.press_enter(), 'зависание')
                self.assertIn('Disk read error', machine.texts[-1])
                self.assertEqual(machine.disk.written.count, 0)

    def test_error_in_status(self):
        """Диск IDE отдал сектор, но сообщил об ошибке: его содержимому верить нельзя."""
        want = Volume()
        want.folder(0, 4), want.chain(4)
        want.file(1, 3, 512), want.chain(3)
        want.file(0, 5, 700, directory=4), want.chain(5, 6)
        bad = want.copy()
        bad.fat(7, self.EOC)
        for device, name in ((NEMO, 'DIDENEMO'), (SMUC_SLAVE, 'DIDESMUC')):
            for n in range(1, 400):
                with self.subTest(device=device, n=n):
                    disk = VolumeDisk(bad, fault=n, cylinders=160, heads=4, spt=17, lba=True)
                    machine = Machine(disk, device, image(name), bad.start)
                    self.assertTrue(machine.run(), 'зависание')
                    for press in (machine.press_space, machine.press_enter):
                        if disk.fault:
                            self.assertTrue(press(), 'зависание')
                    if disk.fault:                          # обменов меньше n
                        self.assertGreater(n, 50)
                        self.same(machine, want)
                        break
                    writing = 0x30 in (disk.commands[-1], disk.commands[-2])    # или сверка записанного
                    self.assertIn('Disk %s error' % ('write' if writing else 'read'), machine.texts[-1])
                    self.assertNotIn('ENTER', machine.texts[-1])
                    self.assertEqual(len(disk.commands), disk.failed_at, 'команда диску после отказа')
                    for lba in {*want.sectors, *bad.sectors, *disk.written}:
                        was, good = (bytes(v.sectors.get(lba, bytes(512))) for v in (bad, want))
                        self.assertIn(disk.sector(lba), (was, good), lba)
                    self.assertTrue(machine.leave(), 'нет возврата в WC')
            else:
                self.fail('ремонт не закончился')

    def test_old_refusal_of_card(self):
        """Признак отказа остался в драйвере SD от прежнего обмена: к этому чтению он не относится."""
        volume = Volume()
        volume.file(0, 9, 512), volume.chain(9)
        driver = bytearray(image('DSDZC_GUARD'))
        driver[ABT - 0x3800] = 1
        machine = FastMachine(VolumeDisk(volume, cylinders=160, heads=4, spt=17, lba=True), 1, driver, volume.start)
        machine.cpu.memory[0x6015] = 1              # карта с адресами по секторам
        self.assertTrue(machine.run(), 'зависание')
        self.assertEqual(number(machine.texts[-1], 'user files'), 1)

    def test_early_error_leaves(self):
        """Первый же сектор не прочитан: окно ошибки и возврат в WC."""
        for n in (1, 2, 3):
            with self.subTest(n=n):
                machine = Machine(VolumeDisk(Volume(), cylinders=160, heads=4, spt=17, lba=True), NEMO,
                                  image('DIDENEMO'), Volume.START)
                machine.refuse = n
                self.assertTrue(machine.run())
                self.assertIn('Disk read error', machine.texts[-1])
                self.assertTrue(machine.leave(), 'нет возврата в WC')

    def test_file_records_are_not_directory(self):
        """Каталог в одной копии продолжен файлом, где лежат записи каталога: это не перевес."""
        for records in (1, 2, 5):
            with self.subTest(records=records):
                good = Volume()
                good.file(0, 3, 512, name=b'RECORDS BIN')
                good.chain(3)
                self.full(good, 2)
                for n in range(records):
                    good.file(n, 4 + n, 512, directory=3, name=b'SAVED%d  DAT' % n)
                self.both(good, [(2, 3)] + [(4 + n, self.EOC) for n in range(records)])

    def test_empty_file_beyond_broken_root(self):
        """Оба конца корня испорчены: берётся копия, где видно больше."""
        good = Volume()
        good.chain(2, 9)
        self.full(good, 2)
        good.file(0, 0, 0, directory=9, name=b'READY   OK ')
        good.file(1, 11, 45, directory=9, name=b'LOG     BIN')
        good.chain(11)
        self.both(good, [(2, 0), (9, 0), (11, 0)], [(9, 0), (11, 0)])
        self.both(good, [(2, 0), (9, 0), (11, 0)], [(9, 0)])

    def test_only_end_mark_is_missing(self):
        """Длина цепочки верна, нет только маркера конца: эта копия лучше укороченной."""
        good = Volume()
        good.file(0, 3, 700)
        good.chain(3, 4)
        for end in (0, 0x0FFFFFF7, 402):
            for lost in ((), ((10, self.EOC),)):
                with self.subTest(end=hex(end), lost=lost):
                    self.both(good, [(3, self.EOC), (4, 0), *lost], [(4, end), *lost])

    def test_names_choose_the_copy(self):
        """Копии равны во всём, но в одной длинное имя отрезано от своего файла."""
        good = Volume()
        good.chain(2, 9, 10)
        good.put(2, 15, own_lfn(b'LONGNA~1TXT', 1, True))
        good.file(0, 3, 512, directory=9, name=b'LONGNA~1TXT')
        good.chain(3)
        good.file(0, 4, 512, directory=10, name=b'OTHER   DAT')
        good.chain(4)
        self.full(good, 2, 9, 10)
        self.both(good, [(2, 10), (10, 9), (9, self.EOC)])

    def test_loop_keeps_cross_links(self):
        """Петля не прячет общих кластеров: выбирается копия, где их меньше."""
        good = Volume()
        good.file(0, 3, 6 * 512, name=b'FIRST   DAT')
        good.chain(3, 5, 6, 7, 8, 9)
        good.file(1, 4, 3 * 512, name=b'SECOND  DAT')
        good.chain(4, 10, 11)
        for worse in (0, 1):
            with self.subTest(worse=worse):
                bad = good.copy()
                bad.file(1, 4, 6 * 512, name=b'SECOND  DAT')
                bad.fat(4, 5, (worse,)), bad.fat(9, 8, (worse,))
                bad.fat(11, 7, (1 - worse,)), bad.fat(9, 0, (1 - worse,))
                self.repaired(bad, good)

    def test_order_of_entries_does_not_matter(self):
        """Файл продолжен каталогом: выбор копии не зависит от порядка подкаталогов."""
        for slots in ((0, 1), (1, 0)):
            with self.subTest(slots=slots):
                good = Volume()
                good.folder(slots[0], 4, name=b'DATA       ')
                good.chain(4, 5)
                good.folder(slots[1], 8, name=b'MORE       ')
                good.chain(8)
                good.file(0, 3, 512, directory=8, name=b'X       TXT')
                good.chain(3)
                good.file(0, 6, 476, directory=5, name=b'KEEP    DAT')
                good.chain(6)
                self.full(good, 4)
                self.both(good, [(3, 0), (4, self.EOC)], [(3, 4)])

    def incomplete(self, volume, cluster):
        """Копия обойдена не вся: укороченная после cluster её не заменит."""
        volume.fast = True
        for worse in (0, 1):
            with self.subTest(worse=worse):
                bad = volume.copy()
                bad.fat(cluster, self.EOC, (worse,))
                machine = self.open(bad)
                report = self.press(machine, 'S')
                self.assertIn('Dir tree too large - check is incomplete', report)
                self.assertNotIn('ENTER', report)
                self.same(machine, bad)

    def test_incomplete_copy_by_number(self):
        """Каталогов больше, чем помнит очередь."""
        volume = Volume(8230, spc=128)
        volume.chain(2, 3, 4, 5, 6)
        for n in range(8192):
            volume.folder(n, n + 10, name=b'D%07d   ' % n)
            volume.fat(n + 10, self.EOC)
        volume.file(0, 8202, 65536, directory=10 + 8191)
        volume.chain(8202)
        self.incomplete(volume, 4)

    def test_incomplete_copy_by_size(self):
        """Каталоги занимают больше 65535 кластеров."""
        volume = Volume(65560)
        volume.chain(2, 3)
        self.full(volume, 2)
        volume.file(0, 5, 700, directory=3, name=b'KEEP    TXT')
        volume.chain(5, 6)
        volume.folder(1, 7, directory=3)
        volume.chain(*range(7, 7 + 65534))
        self.incomplete(volume, 2)
        volume = Volume(65560)                      # и в укороченной копии видно больше файлов
        volume.folder(0, 20)
        volume.chain(*range(20, 20 + 65535))
        volume.folder(1, 3, name=b'SMALL      ')
        volume.chain(3)
        for slot in range(8):
            volume.file(slot, 4 + slot, 512, directory=3, name=b'FILE%d   DAT' % slot)
            volume.chain(4 + slot)
        self.incomplete(volume, 20)

    # --- чьи кластеры ---

    def test_exact_size_after_cut(self):
        """К файлу приросла чужая цепочка: его размер был верен и остаётся до байта."""
        for clusters, heads in ((400, (3, 4)), (131080, (3, 131073)), (262160, (262145, 5))):
            for slots in ((0, 1), (1, 0)):
                with self.subTest(clusters=clusters, slots=slots):
                    good = Volume(clusters, fats=1)
                    good.file(slots[0], heads[0], 73, name=b'NOTE    TXT')
                    good.chain(heads[0])
                    good.file(slots[1], heads[1], 509, name=b'PHOTO   BIN')
                    good.chain(heads[1])
                    bad = good.copy()
                    bad.fat(heads[0], heads[1])
                    self.repaired(bad, good)

    def test_exact_size_before_directory(self):
        """То же, если файлы приросли к каталогу."""
        good = Volume(262160, fats=1)
        good.folder(3, 262145)
        good.chain(262145)
        good.file(0, 9, 100, directory=262145)
        good.chain(9)
        for slot, cluster in enumerate((5, 131073, 262146)):
            good.file(slot, cluster, 123, name=b'PART%d   DAT' % slot)
            good.chain(cluster)
        bad = good.copy()
        for cluster in (5, 131073, 262146):
            bad.fat(cluster, 262145)
        self.repaired(bad, good)

    def test_whole_file_is_kept(self):
        """Целый файл не отдаёт кластеров повреждённым, как бы они ни шли в каталоге."""
        for order in ((0, 1, 2), (1, 2, 0), (2, 1, 0)):
            for clusters, heads in ((400, (3, 4, 5)), (262160, (262145, 5, 131073))):
                with self.subTest(order=order, heads=heads):
                    good = Volume(clusters, fats=1)
                    for name, cluster, slot in zip((b'A', b'B', b'C'), heads, order):
                        good.file(slot, cluster, 512, name=name.ljust(11))
                        good.chain(cluster)
                        good.sector(good.lba(cluster))[:] = name * 512
                    bad = good.copy()
                    bad.fat(heads[1], heads[0]), bad.fat(heads[2], heads[0])
                    self.repaired(bad, good)

    def test_middle_of_whole_file(self):
        """То же, если ссылка попала не на начало целого файла."""
        for clusters, whole, other in ((400, (5, 6, 7), 3), (262160, (262145, 5, 131073), 131075)):
            for slots in ((0, 1), (1, 0)):
                for size in (512, 200, 4 * 512):
                    with self.subTest(whole=whole, slots=slots, size=size):
                        good = Volume(clusters, fats=1)
                        good.file(slots[0], other, min(size, 512), name=b'DAMAGED DAT')
                        good.chain(other)
                        good.file(slots[1], whole[0], 1300, name=b'WHOLE   DAT')
                        good.chain(*whole)
                        bad = good.copy()
                        bad.file(slots[0], other, size, name=b'DAMAGED DAT')
                        bad.fat(other, whole[1])
                        self.repaired(bad, good)

    def test_start_of_file_is_kept(self):
        """Ссылка попала на начало целого файла, и длина совпала: начало — его."""
        for clusters, chain, other in ((400, (3, 4, 5), (6, 7)), (262160, (3, 131073, 262145), (262146, 4)),
                                       (262160, (262145, 3, 131073), (5, 262146)),
                                       (262160, (131073, 3, 4), (262145, 131074))):
            for slots in ((0, 1), (1, 0)):
                with self.subTest(chain=chain, other=other, slots=slots):
                    good = Volume(clusters, fats=1)
                    good.file(slots[0], other[0], 1000, name=b'WHOLE   DAT')
                    good.chain(*other)
                    good.file(slots[1], chain[0], 3 * 512, name=b'DAMAGED DAT')
                    good.chain(chain[0])                    # дальше ссылка неверна
                    bad = good.copy()
                    bad.fat(chain[0], other[0])
                    good.file(slots[1], chain[0], 512, name=b'DAMAGED DAT')
                    self.repaired(bad, good)

    def test_two_starts_on_the_way(self):
        """Цепочка проходит через начала двух целых файлов в разных окнах: обрывается у первого."""
        for chain, last in (((3, 131073, 262145, 4), 2), ((262145, 5, 131073, 6), 2), ((131073, 131074, 7, 262145), 2),
                            ((3, 131073, 262145, 262146), 3), ((262145, 3, 131073, 131074), 3)):
            for order in ((0, 1, 2), (2, 1, 0), (1, 0, 2)):
                with self.subTest(chain=chain, order=order):
                    bad = Volume(262160, fats=1)
                    bad.fast = True
                    bad.chain(*chain)
                    for name, first, slot in ((b'LONG    DAT', 0, order[0]), (b'MIDDLE  DAT', 1, order[1]),
                                              (b'LAST    DAT', last, order[2])):
                        bad.file(slot, chain[first], (len(chain) - first) * 512, name=name)
                    want = bad.copy()
                    want.chain(chain[0]), want.chain(*chain[1:last]), want.chain(*chain[last:])
                    want.file(order[0], chain[0], 512, name=b'LONG    DAT')
                    want.file(order[1], chain[1], (last - 1) * 512, name=b'MIDDLE  DAT')
                    self.repaired(bad, want)

    def test_file_meets_directory(self):
        """Файл сошёлся с каталогом. Неверна ссылка файла — обрезается он; неясно чья — ремонта нет."""
        for clusters, folder in ((400, (4, 5)), (131080, (4, 131073)), (131080, (131073, 4))):
            for name, cluster, size, end, cut in (
                    ('файл на начале', folder[0], 1024, None, True),
                    ('файл на продолжении', folder[1], 512, None, False),
                    ('повреждённый на продолжении', folder[1], 5000, None, False),
                    ('целый до продолжения', 9, 1024, folder[1], False),
                    ('целый до начала', 9, 1536, folder[0], True),
                    ('повреждённый до продолжения', 9, 512, folder[1], True),
                    ('повреждённый на начале', folder[0], 5000, None, True),
                    ('лишний хвост на начало', 9, 512, folder[0], True),
                    ('лишний хвост на продолжение, 1 байт', 9, 1, folder[1], True)):
                with self.subTest(name, folder=folder):
                    bad = Volume(clusters, fats=1)
                    bad.fast = clusters > 400
                    bad.folder(1, folder[0])
                    bad.chain(*folder)
                    self.full(bad, folder[0])
                    bad.file(0, 7, 512, directory=folder[1], name=b'KEEP    DAT')
                    bad.chain(7)
                    bad.fat(20, self.EOC)                   # потерянный кластер
                    want = bad.copy()
                    want.fat(20, 0)
                    bad.file(0, cluster, size)
                    if end:
                        bad.fat(9, end), want.fat(9, self.EOC)
                    if cut:
                        want.file(0, 9 if end else 0, min(size, 512) if end else 0)
                        self.repaired(bad, want)
                    else:
                        machine = self.open(bad)
                        report = self.press(machine, 'S')
                        self.assertIn('Directory tree is damaged', report)
                        self.assertNotIn('ENTER', report)
                        self.same(machine, bad)

    def test_lost_tail_of_directory(self):
        """Хвост каталога в одной копии отрезан: пустой и замкнутый сам на себя; с пустыми файлами."""
        good = Volume()
        good.folder(0, 4)
        good.chain(4, 5)
        self.full(good, 4)
        self.both(good, [(4, self.EOC), (5, 5)])
        for n in range(3):
            good.file(n, 0, 0, directory=5, name=b'E%d      TXT' % n)
        long = [(10, 11), (11, 12), (12, 13), (13, self.EOC)]   # посторонняя потерянная цепочка
        self.both(good, [(4, self.EOC)], long)
        self.both(good, [(4, self.EOC), (5, 5)], long[:-1] + [(13, 10)])

    def test_hidden_damaged_files(self):
        """Каталог в одной копии обрезан и прячет файлы с неверным размером: это не меньше ошибок."""
        good = Volume()
        good.folder(0, 4)
        good.chain(4, 5)
        self.full(good, 4)
        for n in range(3):
            good.chain(10 + n)
        bad = good.copy()
        for n in range(3):
            good.file(n, 10 + n, 512, directory=5, name=b'F%d      DAT' % n)
            bad.file(n, 10 + n, 5000, directory=5, name=b'F%d      DAT' % n)
        for worse in (0, 1):
            with self.subTest(worse=worse):
                cut = bad.copy()
                cut.fat(4, self.EOC, (worse,))
                self.repaired(cut, good)

    def test_file_starts_inside_directory(self):
        """Файл любого размера начинается на продолжении каталога: чья ссылка неверна, не понять."""
        for size in (0, 1, 512, 700):
            for slots in ((0, 1), (1, 0)):
                with self.subTest(size=size, slots=slots):
                    bad = Volume(fats=1)
                    bad.folder(slots[0], 4)
                    bad.chain(4, 5)
                    self.full(bad, 4)
                    bad.put(5, 0, lfn(1, True))
                    bad.file(slots[1], 5, size)
                    bad.fat(9, self.EOC)
                    machine = self.open(bad)
                    report = self.press(machine, 'S')
                    self.assertIn('Directory tree is damaged', report)
                    self.assertNotIn('ENTER', report)
                    self.same(machine, bad)

    def test_many_files_on_directory(self):
        """Сколько угодно файлов начинается с первого кластера каталога: он остаётся каталогом."""
        for files in (64, 65, 300):
            for before in (0, 64):                          # сперва — другие общие кластеры
                with self.subTest(files=files, before=before):
                    bad = Volume(1000, fats=1)
                    bad.chain(*range(2, 40))
                    bad.folder(0, 100)
                    bad.chain(100, 101)
                    self.full(bad, 100)
                    bad.file(0, 102, 512, directory=101, name=b'KEEP    DAT')
                    bad.chain(102)
                    want = bad.copy()
                    for n in range(before):                 # общий последний кластер с соседом
                        cluster = 200 + n * 2
                        for v, tail in ((bad, cluster + 1), (want, self.EOC)):
                            v.fat(cluster, tail), v.fat(cluster + 1, self.EOC)
                            v.file(1 + n * 2, cluster, 512, name=b'S%07dDAT' % n)
                            v.file(2 + n * 2, cluster + 1, 512, name=b'T%07dDAT' % n)
                    for n in range(files):
                        bad.file(200 + n, 100, 1024, name=b'F%07dDAT' % n)
                        want.file(200 + n, 0, 0, name=b'F%07dDAT' % n)
                    for v in (bad, want):
                        self.full(v, *range(2, 32))
                    self.repaired(bad, want)

    def test_ring_with_two_starts(self):
        """Кольцо размыкается там, где этого требует целый файл, а не тот, кто первый в каталоге."""
        for clusters, ring in ((400, (4, 5)), (131080, (131073, 5)), (131080, (4, 131073))):
            for a, b in ((0, 1), (1, 0)):
                with self.subTest(ring=ring, a=a):
                    good = Volume(clusters, fats=1)
                    good.fast = clusters > 400
                    good.file(a, 3, 73, name=b'A       DAT')
                    good.file(b, ring[0], 700, name=b'B       DAT')
                    good.chain(3), good.chain(*ring)
                    bad = good.copy()
                    bad.fat(3, ring[1]), bad.fat(ring[1], ring[0])      # 3 -> 5 -> 4 -> 5
                    self.repaired(bad, good)
        for a, b in ((0, 1), (1, 0)):                       # целы оба: первый забирает кольцо
            with self.subTest('оба целы', a=a):
                bad = Volume(fats=1)
                bad.file(a, 4, 1024, name=b'A       DAT')
                bad.file(b, 5, 1024, name=b'B       DAT')
                bad.chain(4, 5, end=4)
                want = bad.copy()
                first, second = ((4, 5), b) if a < b else ((5, 4), a)
                want.chain(*first)
                want.file(second, 0, 0, name=b'%c       DAT' % b'AB'[second == b])
                self.repaired(bad, want)

    def test_extra_link(self):
        """В цепочку вставлена чужая ссылка: копия без неё лучше, хотя потерянных кластеров в ней больше."""
        good = Volume()
        good.file(0, 3, 700)
        good.chain(3, 4)
        want = good.copy()
        for lost in (False, True):
            for worse in (0, 1):
                with self.subTest(lost=lost, worse=worse):
                    bad = good.copy()
                    bad.chain(5)                            # потерянный кластер в обеих копиях
                    bad.chain(3, 5, 4, copies=(worse,))
                    if lost:
                        bad.chain(6, copies=(worse,))
                    self.repaired(bad, want)

    def test_file_becomes_directory(self):
        """Корень продолжен файлом, где лежит копия каталога: её записи не перевешивают сам файл."""
        good = Volume()
        good.file(0, 3, 1024, name=b'BACKUP  BIN')
        good.chain(3, 4)
        self.full(good, 2)
        good.file(0, 8, 90, 4, name=b'INNER1  DAT')
        good.file(1, 9, 91, 4, name=b'INNER2  DAT')
        good.put(4, 2, lfn(1, True))
        for extra in (False, True):
            for worse in (0, 1):
                with self.subTest(extra=extra, worse=worse):
                    bad = good.copy()
                    bad.chain(2, 4, copies=(worse,))
                    for cluster in (8, 9):
                        bad.chain(cluster, copies=(worse,))
                    if extra:
                        bad.chain(4, 5, copies=(worse,))
                    self.repaired(bad, good)

    def test_ring_or_lost_chain(self):
        """В одной копии кольцо из двух файлов, в другой они целы, но лишняя цепочка: верна вторая."""
        good = Volume()
        good.file(0, 3, 500, name=b'FIRST   DAT')
        good.file(1, 4, 1000, name=b'KEEP    DAT')
        good.chain(3), good.chain(4, 5)
        for worse in (0, 1):
            with self.subTest(worse=worse):
                bad = good.copy()
                bad.chain(3, 4, end=3, copies=(worse,))
                bad.fat(5, 0, (worse,))
                bad.chain(6, copies=(1 - worse,))
                self.repaired(bad, good)
                bad.file(0, 3, 1500, name=b'FIRST   DAT')   # он повреждён в обеих
                want = good.copy()
                want.file(0, 3, 512, name=b'FIRST   DAT')
                self.repaired(bad, want)

    def test_ring_of_damaged_file(self):
        """Цепочка файла с неверным размером замкнута: она размыкается перед первым повтором."""
        for chain in ((3,), (3, 4), (3, 4, 5), (5, 3, 9, 4)):
            for back in range(len(chain)):
                for size in (1, 5000):
                    with self.subTest(chain=chain, back=back, size=size):
                        bad = Volume(fats=1)
                        bad.file(0, chain[0], size)
                        bad.chain(*chain, end=chain[back])
                        want = bad.copy()
                        want.chain(*chain)
                        if size > 1 or len(chain) > 1:
                            want.file(0, chain[0], len(chain) * 512)
                        self.repaired(bad, want)

    def test_quick_repair_keeps_file_data(self):
        """Каталог продолжен файлом с записью длинного имени внутри: Enter без Space её не стирает."""
        for start in (True, False):
            with self.subTest(start=start):
                bad = Volume(fats=1)
                bad.file(0, 3, 512, name=b'BACKUP  BIN')
                bad.chain(3)
                bad.put(3, 0, lfn(1, True))
                bad.folder(1, 4)
                self.full(bad, 4)
                bad.fat(4, 3)
                bad.fat(7, self.EOC)
                if not start:                               # пересечение — не с начала файла
                    bad.file(0, 8, 1024, name=b'BACKUP  BIN')
                    bad.fat(8, 3)
                machine = self.open(bad)
                self.assertEqual(number(machine.texts[-1], 'orphaned'), 1)
                report = self.press(machine, 'E')
                self.assertIn('Directory tree is damaged', report)
                self.assertNotIn('ENTER', report)
                self.same(machine, bad)

    def test_quick_repair_checks_owners(self):
        """Есть и имена без владельца, и общие кластеры: первый Enter показывает, второй чинит."""
        bad = Volume()
        bad.file(0, 3, 512)
        bad.chain(3)
        bad.file(1, 3, 512, name=b'SECOND  DAT')
        bad.put(2, 2, lfn(1, True))
        machine = self.open(bad)
        report = self.press(machine, 'E')
        self.assertEqual(self.count(report, 'Cross-linked'), 1)
        self.assertEqual(machine.disk.written.count, 0)
        self.same(machine, bad)
        want = bad.copy()
        want.file(1, 0, 0, name=b'SECOND  DAT')
        want.put(2, 2, b'\xE5' + lfn(1, True)[1:])
        self.press(machine, 'E')
        self.same(machine, want)

    # --- каталоги и имена ---

    def test_long_name_sum(self):
        """Сумма имени сверяется у части рядом с короткой записью, как в WC: остальные он берёт по номерам."""
        name = b'LONGNA~1TXT'
        for spc in (1, 2):
            for bad_part, whole in ((0x43, True), (2, True), (1, False), (None, True)):
                with self.subTest(bad_part=bad_part, spc=spc):
                    bad = Volume(spc=spc)
                    bad.chain(2, 9), self.full(bad, 2), bad.chain(20)
                    slot = 16 * spc - 2                         # имя переходит в следующий сектор
                    places = [(2, slot), (2, slot + 1), (9, 0)]
                    for at, part in zip(places, (0x43, 2, 1)):
                        record = bytearray(own_lfn(name, part & 63, part > 63))
                        record[13] ^= part == bad_part
                        bad.put(*at, record)
                    bad.file(1, 3, 512, directory=9, name=name), bad.chain(3)
                    want = bad.copy()
                    want.fat(20, 0)
                    for cluster, at in () if whole else places:
                        want.sector(want.lba(cluster) + at // 16)[at % 16 * 32] = 0xE5
                    self.assertEqual(number(self.open(bad).texts[-1], 'orphaned'), 0 if whole else 3)
                    self.repaired(bad, want)

    def test_long_name_order(self):
        """Имя цело, если номера частей идут подряд до 1 у владельца, — так его читает и WC."""
        name = b'LONGNA~1TXT'
        for spc in (1, 2):
            for parts, orphans in (((0x42,), 1), ((0x42, 1), 0), ((0x41,), 0), ((1,), 0), ((2, 1), 0), ((0x43, 1), 1),
                                   ((0x43, 2), 2), ((0x42, 2, 1), 1), ((0x42, 1, 1), 2), ((0x41, 0x41), 1),
                                   ((0x43, 2, 1), 0), ((0x42, 0x41), 1)):
                with self.subTest(parts=parts, spc=spc):
                    bad = Volume(spc=spc)
                    bad.chain(2, 9)
                    self.full(bad, 2)
                    slot = 16 * spc - 1                     # имя переходит в следующий сектор
                    for n, part in enumerate(parts):
                        at = (2, slot + n) if slot + n < 16 * spc else (9, slot + n - 16 * spc)
                        bad.put(*at, own_lfn(name, part & 63, part > 63))
                    bad.file(len(parts) - 1, 3, 512, directory=9, name=name)
                    bad.chain(3)
                    want = bad.copy()
                    for n in range(orphans):                # верные части — всегда последние
                        cluster, at = (2, slot + n) if slot + n < 16 * spc else (9, slot + n - 16 * spc)
                        want.sector(want.lba(cluster) + at // 16)[at % 16 * 32] = 0xE5
                    machine = self.open(bad)
                    self.assertEqual(number(machine.texts[-1], 'orphaned'), orphans)
                    if orphans:
                        self.press(machine, 'E')
                    self.same(machine, want)
                    report = self.press(machine, 'S')
                    self.assertEqual(number(report, 'orphaned'), 0)
                    self.assertNotIn('ENTER', report)
                    self.same(machine, want)

    def test_dot_in_directory_name(self):
        """Имя каталога начинается точкой: его содержимое не потеряно. А «.» и «..» — сам и выше."""
        for name in (b'.OCS       ', b'..OCS      ', b'.       DIR', b'. .        '):
            with self.subTest(name):
                bad = Volume()
                bad.folder(0, 8, name=name)
                bad.chain(8)
                bad.folder(0, 8, directory=8, name=b'.          ')
                bad.folder(1, 0, directory=8, name=b'..         ')
                bad.file(2, 10, 700, directory=8, name=b'KEEP    TXT')
                bad.chain(10, 11)
                want = bad.copy()
                bad.fat(7, self.EOC)
                self.assertEqual(number(self.press(self.open(bad), 'S'), 'lost'), 1)
                self.repaired(bad, want)

    def test_reason_of_refusal_stays(self):
        """К каталогу ведут два пути: Space видит это сам, и причина не меняется."""
        volume = Volume()
        for slot in (0, 1):
            volume.folder(slot, 4, name=b'DIR%d       ' % slot)
        volume.chain(4)
        volume.file(0, 5, 512, directory=4)
        volume.chain(5)
        volume.chain(*range(9, 20))
        machine = self.open(volume)
        for key in 'ESSS':
            report = self.press(machine, key)
            self.assertIn('Directory tree is damaged', report)
            self.assertNotIn('ENTER', report)
        self.same(machine, volume)

    # --- восьмой круг ---

    def test_quick_repair_sees_file_on_directory(self):
        """Файл начинается на продолжении каталога: Enter без Space ничего не пишет."""
        for clash in (True, False):
            with self.subTest(clash=clash):
                good = Volume(fats=1)
                good.folder(0, 4)
                good.chain(4, 5)
                self.full(good, 4)
                good.file(1, 5 if clash else 6, 121)
                if not clash:
                    good.chain(6)
                bad = good.copy()
                bad.chain(7, 8)
                machine = self.open(bad)
                report = self.press(machine, 'E')
                self.assertNotIn('ENTER', report)
                if clash:
                    self.assertIn('Directory tree is damaged', report)
                    self.assertEqual(machine.disk.written.count, 0)
                self.same(machine, bad if clash else good)

    def test_table_limit(self):
        """Том — в последней таблице цепочки: читаются все, и когда их больше 255. Предел — test_most_tables."""
        for tables in (1, 2, 255, 256, 257, 600):
            with self.subTest(tables=tables):
                volume = Volume(start=1000)
                volume.fat(7, self.EOC)
                self.tables(volume, {0: [(0x0F, 20, volume.end - 20)],
                                     **{20 + n: [(5, n + 1, volume.end - 21 - n)] for n in range(tables - 1)},
                                     19 + tables: [(0x0C, 981 - tables, volume.end - 1000)]})
                machine = self.open(volume)
                self.assertEqual({lba for _, lba, _ in machine.disk.addresses if lba < 1000},
                                 {0, *range(20, 20 + tables)})
                self.allowed(volume, True)

    def test_last_32bit_sector(self):
        """Том на SDXC кончается у границы 32-битных номеров: последний сектор 0xFFFFFFFF ещё его."""
        size = Volume().end - Volume.START
        for past in (-1, 0, 1):
            for rows, yes in (((), True), (((7, 2048, 5000),), True), (((7, -size + 100, 50),), False),
                              (((7, -size - 50, 50),), True), (((7, -size - 50, 51),), False)):
                with self.subTest(past=past, rows=rows):
                    start = (1 << 32) - size + past
                    volume = Volume(start=start)
                    volume.fast = True
                    volume.fat(7, self.EOC)
                    self.tables(volume, {0: [(0x0C, start, size)] + [
                        (kind, at if at > 0 else (1 << 32) + at + past, length) for kind, at, length in rows]})
                    machine = FastMachine(VolumeDisk(volume, cylinders=160, heads=4, spt=17, lba=True), 1,
                                          image('DSDZC_GUARD'), volume.start)
                    machine.cpu.memory[0x6015] = 1          # карта с адресами по секторам
                    self.assertTrue(machine.run(), 'зависание')
                    report = machine.texts[-1]
                    if past > 0:
                        self.assertIn('Not a FAT32 volume', report)
                    elif not yes:
                        self.assertIn('Partition table mismatch - no repair', report)
                        self.assertNotIn('ENTER', report)
                    else:
                        want = volume.copy()
                        want.fat(7, 0)
                        self.press(machine, 'E')
                        self.same(machine, want)
                        continue
                    self.same(machine, volume)
        volume = Volume(start=(1 << 32) - size, root=401)       # и обмен с ним: там корень
        volume.fast = True
        volume.put(401, 0, lfn(1, True))
        self.assertEqual(volume.lba(401), 0xFFFFFFFF)
        machine = self.card(volume, 1)
        self.press(machine, 'E')
        want = volume.copy()
        want.sector(0xFFFFFFFF)[0] = 0xE5
        self.assertEqual(list(machine.disk.written), [0xFFFFFFFF])
        self.same(machine, want)

    def test_card_in_neogs(self):
        """DOS_SWP загружает в NeoGS новую службу SD: режим карты она узнаёт только в DEVINI, как и у WC."""
        for sdhc, starts in ((True, (17, 1 << 15, 0x00010203, 0x01020304)), (False, (17, 1 << 15, 0x00010203))):
            for start in starts:
                with self.subTest(sdhc=sdhc, start=hex(start)):
                    volume = Volume(start=start)
                    volume.file(0, 3, 700), volume.chain(3, 4), volume.chain(7)
                    want = volume.copy()
                    want.fat(7, 0)
                    machine = NeoGS(volume, sdhc)
                    self.assertTrue(machine.run(), 'зависание')
                    self.assertEqual(number(machine.texts[-1], 'user files'), 1)
                    self.press(machine, 'SE')
                    self.same(machine, want)
                    self.assertTrue(machine.close())
                    self.assertEqual((machine.log.count('INIT'), machine.by_sector), (1, sdhc))
                    self.assertEqual(machine.log[:2], ['INIT', ('READ', start)])
                    self.assertEqual(machine.begin, [('сброс', 0x80), 0xF3, 0x1D])
                    self.assertEqual((machine.early, machine.rushed, machine.wrong, machine.ending), (0, 0, 0, 0))
        # служба, которая запустилась и замолчала, здесь не проверяется: её драйвер ждёт без предела
        for name, options in (('платы нет', dict(alive=False)), ('карта не отвечает', dict(card=False))):
            with self.subTest(name):
                machine = NeoGS(Volume(), **options)
                self.assertTrue(machine.run(3000), 'зависание')
                self.assertIn('Disk read error', machine.texts[-1])
                self.assertEqual(machine.log, ['INIT'] if options.get('alive', True) else [])
                self.assertEqual((machine.early, machine.rushed, machine.wrong), (0, 0, 0))
                self.assertTrue(machine.leave(), 'нет возврата в WC')

    def test_service_of_neogs_knows_commands(self):
        """Служба, которую загрузил драйвер, отзывается на те же номера команд, какие он шлёт, и так, как он ждёт."""
        machine = NeoGS(Volume())
        self.assertTrue(machine.run(), 'зависание')
        # первая команда карте: CMD0 (сброс), CMD17 (чтение сектора), CMD24 (запись)
        for command, card in ((NeoGS.INIT, 0x40), (NeoGS.READ, 0x51), (NeoGS.WRITE, 0x58), (0x21, None)):
            with self.subTest(command=hex(command)):
                asked, sent, cpu = [], [], z80.Z80Machine()

                def port(number):
                    asked.append(number & 0xFF)
                    return {1: command, 4: 0x81}.get(number & 0xFF, 0xFF)     # #04: команда и байт данных ждут
                cpu.set_memory_block(0x4000, machine.service[4:])
                cpu.set_input_callback(port)
                cpu.set_output_callback(lambda number, value: sent.append((number & 0xFF, value)))
                cpu.pc, cpu.ticks_to_stop = 0x4000, 200000
                cpu.run()
                self.assertEqual(asked.count(1) == 1, card is not None, 'незнакомую команду служба читает снова и снова')
                # #11 — выбор карты (бит 7 = 0: выбрана), #13 — байт ей. #FF — пустые такты, с остального
                # начинается команда; в ней 6 байт: номер, 4 байта адреса и контрольный
                chosen, packet = False, []
                for number, value in sent:
                    if number == 0x11:
                        chosen = not value & 0x80
                    elif number == 0x13 and (packet or value != 0xFF):
                        packet.append(value if chosen else None)
                self.assertEqual(packet[:1], [] if card is None else [card])
                self.assertNotIn(None, packet[:6], 'команда ушла мимо выбранной карты')
                self.assertGreaterEqual(len(packet), 0 if card is None else 6)

    def test_two_card_slots(self):
        """У каждого гнезда SD своя адресация карты: берётся признак того, где том."""
        for slot in (1, 6):
            for sectors in (0, 1):
                with self.subTest(slot=slot, sectors=sectors):
                    volume = Volume()
                    volume.file(0, 3, 700), volume.chain(3, 4), volume.chain(7)
                    want = volume.copy()
                    want.fat(7, 0)
                    machine = FastMachine(VolumeDisk(volume, **ChkdskOnIde.LBA), slot, image('DSDZC_GUARD'), volume.start)
                    machine.cpu.memory[0x6015] = sectors if slot == 1 else 1 - sectors
                    machine.cpu.memory[0x6016] = sectors if slot == 6 else 1 - sectors
                    machine.sectors = sectors
                    self.assertTrue(machine.run(), 'зависание')
                    self.assertEqual(number(machine.texts[-1], 'user files'), 1)
                    self.press(machine, 'SE')
                    self.same(machine, want)

    def test_device_number(self):
        """Драйвер не того семейства, что у устройства панели, или такого устройства нет: секторы не читаются и не пишутся."""
        drivers = {0: 'DIDENEMO', 1: 'DSDZC_GUARD', 2: 'DSDNGS', 3: 'DIDESMUC', 4: 'DIDESMUC', 5: 'DIDENEMO',
                   6: 'DSDZC_GUARD'}
        for device in range(256):
            for driver in sorted(set(drivers.values())):
                if drivers.get(device) == driver:
                    continue
                with self.subTest(device=device, driver=driver):
                    volume = Volume()
                    machine = Machine(VolumeDisk(volume, **ChkdskOnIde.LBA), device, image(driver), volume.start)
                    machine.cpu.set_input_callback(lambda port: 0 if port & 0xFF in (0xBB, 0xB3) else machine.read(port))
                    self.assertTrue(machine.run(3000), 'зависание')
                    self.assertIn('Disk read error', machine.texts[-1])
                    self.assertFalse(machine.last, 'обмен чужим драйвером')

    def card(self, volume, sectors):
        """Карта Z-Controller; sectors — адресует ли она секторы, а не байты."""
        machine = FastMachine(VolumeDisk(volume, cylinders=160, heads=4, spt=17, lba=True), 1,
                              image('DSDZC_GUARD'), volume.start)
        machine.cpu.memory[0x6015] = machine.sectors = int(sectors)
        self.assertTrue(machine.run(), 'зависание')
        return machine

    def test_card_addressed_by_bytes(self):
        """Карта с адресами в байтах: дальше 4 ГБ драйвер потерял бы старшие биты и попал бы в чужой сектор."""
        size = Volume().end - Volume.START
        for sectors, start, seen in ((0, 1 << 23, False), (1, 1 << 23, True), (0, (1 << 23) - size, True),
                                     (0, (1 << 23) - size + 1, False), (0, 1200, True)):
            with self.subTest(sectors=sectors, start=start):
                volume = Volume(start=start)
                volume.fast = True
                volume.fat(7, self.EOC)
                machine = self.card(volume, sectors)
                if not seen:
                    self.assertNotIn('ENTER', machine.texts[-1])
                    self.assertIn('Disk read error' if start == 1 << 23 else 'Disk is smaller than volume',
                                  machine.texts[-1])
                    self.same(machine, volume)
                    continue
                want = volume.copy()
                want.fat(7, 0)
                self.press(machine, 'E')
                self.same(machine, want)

    def test_boot_code_is_not_a_table(self):
        """Панель без раздела, том от сектора 0: байты его загрузчика похожи на таблицу разделов."""
        for flag, table in ((0x33, False), (0x80, True), (0, True)):
            with self.subTest(flag=hex(flag)):
                volume = Volume(1000, start=0)
                volume.fat(900, self.EOC)
                first = 2 + 200 - volume.data
                inner = Volume(start=200)                       # образ другого тома в файле
                inner.fat(7, self.EOC)
                volume.file(0, first, (inner.end - 200) * 512, name=b'BACKUP  IMG')
                volume.chain(*range(first, first + inner.end - 200))
                volume.sectors.update({lba: data for lba, data in inner.sectors.items() if lba})
                self.tables(volume, {0: [(0x0B, 200, inner.end - 200)]}, flag)
                machine = Machine(VolumeDisk(volume, cylinders=160, heads=4, spt=17, lba=True), NEMO,
                                  image('DIDENEMO'), 0)
                machine.cpu.memory[PANEL + 28] = 0              # не смонтирована
                self.assertTrue(machine.run(), 'зависание')
                self.assertEqual(number(machine.texts[-1], 'user files'), int(not table))
                if table:                                       # чей он, не узнать: это может быть образ в файле
                    for keys in ('', 'S'):
                        report = self.press(machine, keys)
                        self.assertIn('Partition table mismatch - no repair', report)
                        self.assertNotIn('ENTER', report)
                    self.same(machine, volume)
                else:
                    want = volume.copy()
                    want.fat(900, 0)
                    self.press(machine, 'E')
                    self.same(machine, want)

    def test_boot_sector_copies(self):
        """Разметка в копии загрузочного сектора другая: какая верна, неизвестно — ремонта нет."""
        def volume(change=None, at=6, copy_=True):
            made = Volume(start=100)
            made.fat(7, self.EOC)
            struct.pack_into('<H', made.sector(made.start), 50, at)
            if copy_:
                sector = made.sectors[made.start + at] = bytearray(made.sector(made.start))
                for n in (change,) if isinstance(change, int) else change or ():
                    sector[n] ^= 1
            return made
        for change in (13, 14, 15, 16, 21, 32, 33, 34, 35, 36, 37, 38, 39, 44, 45, 46, 47):
            with self.subTest(change=change):
                self.refused(volume(change), 'Boot sector copies differ - no repair')
        for change in (None, 3, 40, 41, 48, 50, 67, *((n, 13) for n in (11, 12, 22, 23, 510, 511))):  # не разметка или не копия
            with self.subTest(change=change):
                self.allowed(volume(change), True)
        for flags, other, same in ((0x81, 0x80, False), (0x80, 0x81, False), (0x81, 0x01, False), (0x00, 0x80, False),
                                   (0x01, 0x81, False), (0x81, 0xF1, True), (0x01, 0x72, True), (0x80, 0x80, True)):
            with self.subTest(flags=hex(flags), other=hex(other)):      # какая FAT активна
                made = Volume(start=100, flags=flags)
                active = [flags & 1] if flags & 0x80 else [0, 1]
                made.fat(7, self.EOC, active)
                made.sectors[made.start + 6] = bytearray(made.sector(made.start))
                made.sector(made.start + 6)[40] = other
                if not same:
                    self.refused(made, 'Boot sector copies differ - no repair')
                    continue
                want = made.copy()
                want.fat(7, 0, active)
                self.repaired(made, want, 'E')
        for at in (0, 32, 33, 0xFFFF):                          # копии нет: номер — вне служебной области
            with self.subTest(at=at):
                made = volume(at=at, copy_=False)
                want = made.copy()
                want.fat(7, 0)
                if at == 32:                                    # там FAT, похожая на копию с другой разметкой
                    for case in (made, want):
                        case.chain(2, 9), case.file(0, 3, 1024), case.chain(3, 258)
                    made.fat(127, 0xAA550000), want.fat(127, 0xA0000000)
                    like = made.sector(made.start + at)
                    self.assertEqual((like[11:13], like[22:24], like[510:]), (b'\0\2', b'\0\0', b'\x55\xAA'))
                    self.assertNotEqual(like[13:16], made.sector(made.start)[13:16])
                self.repaired(made, want, 'E')
        for reserved in (1, 5, 6, 7, 31, 33, 38):               # испорчено число служебных секторов
            with self.subTest(reserved=reserved):
                made = volume()
                made.sector(made.start)[14] = reserved
                self.refused(made, 'Boot sector copies differ - no repair')

        class Tight(Volume):                                    # FAT там, где обычно лежит копия
            RESERVED = 6
        for like in (False, True):                              # и на копию похожа — но не этого тома
            with self.subTest('FAT в секторе 6', like=like):
                made = Tight(start=100)
                made.fat(7, self.EOC)
                if like:
                    made.chain(2, 9), made.file(0, 3, 1024), made.chain(3, 258), made.fat(127, 0xAA550000)
                    made.fat(5, 0x00000000)
                want = made.copy()
                want.fat(7, 0)
                if like:
                    want.fat(127, 0xA0000000)
                    self.assertEqual((made.sector(106)[11:13], made.sector(106)[510:]), (b'\0\2', b'\x55\xAA'))
                self.repaired(made, want, 'E')
        with self.subTest('последний служебный сектор'):
            self.refused(volume(13, 31), 'Boot sector copies differ - no repair')
        with self.subTest('таблица разделов — раньше'):
            both = volume(13)
            struct.pack_into('<I', both.sector(0), 446 + 12, both.end - both.start - 1)
            self.refused(both)
        for kind in ('fail', 'refuse'):                         # отказ при чтении копии
            reads = set()
            for n in range(1, 9):
                machine = Machine(VolumeDisk(volume(), cylinders=160, heads=4, spt=17, lba=True), NEMO,
                                  image('DIDENEMO'), 100)
                setattr(machine, kind, n)
                self.assertTrue(machine.run(), 'зависание')
                reads.add(tuple(lba for _, lba, _ in machine.disk.addresses))
                self.assertIn('Disk read error', machine.texts[-1])
                self.assertEqual(machine.after, 0, 'обмен с диском после отказа')
            self.assertLessEqual({(100,), (100, 106)}, reads)

    # --- выбор записей и копии FAT ---

    def test_repair_decides_as_check(self):
        """Настоящие ли записи продолжения каталога, видно по второй FAT: ремонт её не трогает до конца."""
        for clusters, (a, b, c) in ((400, (5, 6, 7)), (262170, (262144, 131072, 131073))):
            for worse in (0, 1):
                with self.subTest('каталог', clusters=clusters, worse=worse):
                    good = Volume(clusters)
                    good.fast = True
                    good.chain(2, 9)
                    good.file(0, 0, 0, name=b'CLASH   DAT')
                    self.full(good, 2)
                    good.folder(0, a, directory=9)
                    good.chain(a, b)
                    good.folder(0, a, directory=a, name=b'.          ')
                    good.folder(1, 0, directory=a, name=b'..         ')
                    self.full(good, a)
                    good.file(0, c, 234, directory=b, name=b'KEEP    BIN')
                    good.chain(c)
                    bad = good.copy()
                    bad.file(0, a, 700, name=b'CLASH   DAT')
                    bad.fat(9, 2, (1 - worse,)), bad.fat(9, 0, (worse,))
                    self.repaired(bad, good)
        for clusters, a, b in ((400, 4, 5), (262170, 262144, 131072)):
            for worse in (0, 1):
                with self.subTest('файл', clusters=clusters, worse=worse):
                    good = Volume(clusters)
                    good.fast = True
                    good.chain(2, 9)
                    good.chain(3)
                    good.file(0, 3, 512, name=b'LONG    BIN')
                    self.full(good, 2)
                    good.file(0, a, 700, directory=9, name=b'KEEP    BIN')
                    good.chain(a, b)
                    bad = good.copy()
                    bad.file(0, 3, 1401, name=b'LONG    BIN')
                    bad.fat(3, a)
                    bad.fat(9, 2, (1 - worse,)), bad.fat(9, 0, (worse,))
                    self.repaired(bad, good)

    def test_mirror_is_written_last(self):
        """Копии различались: вторая переписывается целиком, когда первая уже исправлена."""
        for worse in (0, 1):
            with self.subTest(worse=worse):
                good = Volume()
                good.file(0, 3, 1024)
                good.chain(3, 4)
                bad = good.copy()
                bad.chain(3, copies=(worse,)), bad.fat(4, 0, (worse,))
                bad.chain(30, 31, 32)
                machine = self.open(bad)
                order = self.writes(machine)
                self.press(machine, 'SE')
                self.same(machine, good)
                first, second = (good.start + good.RESERVED + n * good.fat_size for n in (1 - worse, worse))
                self.assertEqual([lba for lba, _ in order], [second, first, second, second])
                marked = bytearray(bad.sector(second))          # отметка — только в FAT[1]
                marked[4:8] = b'CKD\0'
                self.assertEqual(order[0][1], bytes(marked))
                marked = bytearray(good.sector(second))         # потом все ссылки, но ещё с нею
                marked[4:8] = b'CKD\0'
                self.assertEqual(order[2][1], bytes(marked))
                self.assertEqual(order[3][1], bytes(good.sector(second)))
                self.assertEqual(number(machine.texts[-1], 'backup-FAT'), 0)

    def test_clean_copy_wins(self):
        """Одна копия без единой ошибки, в другой одна запись другая: берётся чистая."""
        for stale in (False, True):                             # остаток записей в свободном месте каталога
            with self.subTest('файл', stale=stale):
                good = Volume()
                self.full(good, 2)
                good.chain(2, 9, 11)
                good.file(0, 3, 997, directory=9, name=b'REAL    DAT')
                good.chain(3, 4)
                good.file(0, 3, 513, directory=11, name=b'OLD     DAT')
                if stale:
                    good.file(1, 0, 0, directory=11, name=b'TEMP    TMP')
                self.both(good, [(2, 11)])
        for clusters in (2, 3):
            with self.subTest('каталог', clusters=clusters):
                good = Volume()
                self.full(good, 2)
                good.chain(2, 9, 11)
                good.folder(0, 20, directory=9, name=b'PHOTOS     ')
                good.chain(*range(20, 20 + clusters))
                good.folder(0, 20, directory=20, name=b'.          ')
                good.folder(1, 0, directory=20, name=b'..         ')
                good.file(2, 3, 997, directory=20, name=b'REAL    DAT')
                good.chain(3, 4)
                good.file(0, 20, clusters * 512, directory=11, name=b'OLD     BIN')
                self.both(good, [(2, 11)])

    def test_link_to_free_cluster(self):
        """В одной копии файл ведёт в кластер, свободный в обеих, в другой — у соседа лишняя ссылка."""
        good = Volume()
        good.file(0, 3, 789)
        good.chain(3, 4)
        good.file(1, 6, 300, name=b'NEXT    BIN')
        good.chain(6)
        for value in (9, 1, self.EOC, 0):
            with self.subTest(value=value):
                self.both(good, [(3, value)], [(6, 3)])
        good = Volume()                                         # лишняя ссылка — из файла в начало другого
        good.file(0, 3, 512, name=b'FIRST   DAT')
        good.file(1, 4, 700, name=b'KEEP    DAT')
        good.chain(3)
        good.chain(4, 5)
        for value in (6, 1, self.EOC, 0):
            with self.subTest('в начало', value=value):
                self.both(good, [(4, value)], [(3, 4)])
        good = Volume()                                         # в другой копии ошибок больше, но не в данных
        for slot, cluster in enumerate((3, 6, 7)):
            good.file(slot, cluster, 1000 if cluster == 3 else 500, name=b'FILE%d   DAT' % slot)
            good.chain(cluster)
        good.chain(3, 4)
        with self.subTest('пустой файл, чей кластер свободен в обеих'):  # ни одна копия от него не хуже
            good = good.copy()
            good.file(3, 40, 512, name=b'ZERO    DAT')
            good.chain(40)
            for worse in (0, 1):
                bad = good.copy()
                bad.fat(40, 0), bad.file(3, 40, 0, name=b'ZERO    DAT')
                bad.fat(6, 20, (worse,)), bad.fat(7, 3, (1 - worse,))
                self.repaired(bad, good)
        good.put(2, 3, bytes(32)), good.fat(40, 0)
        for value in (0, 1):
            with self.subTest('ошибок больше', value=value):
                self.both(good, [(3, 20)], [(6, value), (7, value)])
        for clusters, (a, b, c) in ((400, (6, 7, 8)), (262170, (131072, 262144, 262145))):
            with self.subTest('в окнах', clusters=clusters):
                good = Volume(clusters)
                good.fast = True
                good.file(0, 3, 900, name=b'ALPHA   BIN')
                good.chain(3, 4)
                good.file(1, a, 1399, name=b'BETA    BIN')
                good.chain(a, 5, b)
                good.file(2, c, 512, name=b'GAMMA   BIN')
                good.chain(c)
                self.both(good, [(3, 9)], [(4, a)])

    def test_error_counts_once(self):
        """Лишняя ссылка на файл, рассеянный по окнам, — одна ошибка, а не по одной в каждом."""
        for clusters, chain in ((400, (5, 6, 7)), (262170, (5, 6, 7)), (262170, (5, 131072, 262144))):
            with self.subTest(clusters=clusters, chain=chain):
                good = Volume(clusters)
                good.fast = True
                good.chain(2, 9), good.chain(3), good.chain(*chain), good.chain(8)
                for slot, cluster, size in ((0, 3, 211), (1, 5, 1400), (2, 8, 411)):
                    good.file(slot, cluster, size, name=b'LIVE%d   BIN' % slot)
                self.full(good, 2)
                good.folder(0, 11, directory=9, name=b'PROJECT    ')
                good.chain(11)
                good.folder(0, 11, directory=11, name=b'.          ')
                good.folder(1, 0, directory=11, name=b'..         ')
                for slot, cluster in enumerate((3, 8)):         # старые записи в свободном кластере
                    good.file(slot, cluster, 177, directory=10, name=b'OLD%d    BIN' % slot)
                self.both(good, [(3, 5)], [(2, 10)])

    def test_extra_link_is_harmless(self):
        """Каталог с пустыми файлами отрезан в одной копии, в другой у файла лишняя ссылка: имена дороже."""
        good = Volume()
        good.file(0, 3, 789)
        good.chain(3, 4)
        good.file(1, 6, 300, name=b'NEXT    BIN')
        good.chain(6)
        self.full(good, 2)
        good.chain(2, 9)
        for n in range(3):
            good.file(n, 0, 0, directory=9, name=b'READY%d  OK ' % n)
        for extra in ((6, 3), (6, 4), (4, 6), (6, 0), (6, 9)):
            with self.subTest(extra=extra):
                self.both(good, [(2, self.EOC)], [extra])
        for clusters, (a, b, c) in ((400, (5, 6, 7)), (262170, (131072, 262144, 262145))):
            with self.subTest(clusters=clusters):
                good = Volume(clusters)
                good.fast = True
                good.chain(2, a)
                good.file(0, 3, 200, name=b'BASE    TXT')
                good.file(1, b, 601, name=b'KEEP    BIN')
                good.chain(3)
                good.chain(b, c)
                self.full(good, 2)
                for slot, name in enumerate((b'READY   FLG', b'STOP    FLG')):
                    good.file(slot, 0, 0, directory=a, name=name)
                self.both(good, [(2, self.EOC)], [(3, b)])

    def test_ring_closes_at_size(self):
        """Файл замкнут ровно на своём размере, в другой копии у файла лишний свободный кластер."""
        for clusters, size in ((1, 312), (3, 1336)):
            with self.subTest('один файл', clusters=clusters):
                good = Volume()
                good.file(0, 3, size)
                good.chain(*range(3, 3 + clusters))
                last = 2 + clusters
                self.both(good, [(last, 20)], [(last, 3)])
            with self.subTest('два файла', clusters=clusters):
                good = Volume()
                good.file(0, 3, size)
                good.chain(*range(3, 3 + clusters))
                good.file(1, 12, 1500, name=b'NEXT    BIN')
                good.chain(12, 13, 14)
                self.both(good, [(14, 20)], [(last, 3)])

    def test_ring_beyond_size(self):
        """Круг длиннее размера файла: файлу достались бы лишние кластеры."""
        good = Volume()
        good.file(0, 3, 1000)
        good.chain(3, 4)
        good.file(1, 6, 300, name=b'NEXT    BIN')
        good.chain(6)
        self.both(good, [(4, 9), (9, 3)], [(6, 3)])

    BAD = 0x0FFFFFF7                                            # такой меткой помечена копия, которую надо взять

    def test_one_file_is_one_error(self):
        """Лишняя ссылка на файл, рассеянный по окнам, — меньше ошибок, чем два потерянных маркера конца."""
        for clusters, chain in ((400, (5, 6, 7)), (262170, (5, 6, 7)), (262170, (5, 131072, 262144))):
            for worse in (0, 1):
                with self.subTest(clusters=clusters, chain=chain, worse=worse):
                    want = Volume(clusters)
                    want.fast = True
                    for slot, (size, links) in enumerate(((211, (3,)), (1400, chain), (411, (8,)), (99, (11,)))):
                        want.file(slot, links[0], size, name=b'LIVE%d   BIN' % slot)
                        want.chain(*links)
                    bad = want.copy()
                    want.fat(14, self.BAD)
                    bad.fat(3, 5, (worse,)), bad.fat(14, self.BAD, (worse,))
                    bad.fat(8, 1, (1 - worse,)), bad.fat(11, 1, (1 - worse,))
                    self.repaired(bad, want)

    def test_new_files_are_other_clusters(self):
        """В каждой копии свой новый файл из записи, на вид старой: данные разные, важнее число ошибок."""
        for worse in (0, 1):
            with self.subTest(worse=worse):
                bad = Volume()
                bad.chain(2, 9)
                bad.fat(9, 0)
                for slot, cluster in enumerate((3, 6, 7)):
                    bad.file(slot, cluster, 500, name=b'LIVE%d   BIN' % slot)
                    bad.chain(cluster)
                self.full(bad, 2)
                bad.file(0, 30, 100, directory=9, name=b'NEW     ONE')
                bad.file(1, 31, 100, directory=9, name=b'NEW     TWO')
                self.full(bad, 9)
                want = bad.copy()
                bad.fat(30, self.EOC, (worse,)), bad.fat(31, self.EOC, (1 - worse,))
                bad.fat(3, 20, (worse,))
                bad.fat(6, 1, (1 - worse,)), bad.fat(7, 1, (1 - worse,))
                want.chain(2, 9), want.chain(3, 20), want.chain(30), want.chain(31)
                want.file(0, 3, 1024, name=b'LIVE0   BIN')
                self.repaired(bad, want)

    def test_reachable_old_file_is_no_reason(self):
        """Целый файл из старой записи виден только в одной копии, но в другой его кластеры не потеряны."""
        for worse, gone in itertools.product((0, 1), (False, True)):
            with self.subTest(worse=worse, gone=gone):
                good = Volume()
                good.chain(2, 9)                                # в одной копии — без второго кластера корня
                good.folder(0, 12)
                good.chain(12, 13)                              # в другой — без второго кластера каталога
                self.full(good, 2)
                good.file(0, 5, 100, directory=9, name=b'ROOT    DAT')
                good.chain(5)
                good.put(2, 15, own_lfn(b'ROOT    DAT', 1, True))
                good.folder(0, 12, directory=12, name=b'.          ')
                good.folder(1, 0, directory=12, name=b'..         ')
                self.full(good, 9, 12)
                good.file(0, 6, 100, directory=13, name=b'INNER   DAT')
                good.chain(6)
                self.full(good, 13)
                good.file(0, 5, 100, directory=20, name=b'OLD     DAT')
                good.file(1, 30, 600, directory=20, name=b'OLD2    DAT')
                if gone:                                        # и удалённый: его кластер свободен в обеих
                    good.file(2, 31, 100, directory=20, name=b'GONE    DAT')
                bad, want = good.copy(), good.copy()
                bad.fat(2, 20, (worse,)), bad.fat(12, 0, (1 - worse,))
                want.chain(12), want.fat(13, 0), want.fat(6, 0)
                self.repaired(bad, want)

    def test_less_wrong_old_records(self):
        """Потерян маркер конца: в другой копии каталог продолжен свободным кластером со старыми записями."""
        for records in (1, 8):
            for value in (1, 0):
                with self.subTest(records=records, value=value):
                    good = Volume()
                    good.folder(0, 9)
                    good.chain(9)
                    good.folder(0, 9, directory=9, name=b'.          ')
                    good.folder(1, 0, directory=9, name=b'..         ')
                    good.file(2, 3, 221, directory=9, name=b'KEEP    DAT')
                    good.chain(3)
                    self.full(good, 2, 9)
                    for n in range(records):
                        good.file(n, 30 + n, 600, directory=20, name=b'OLD%d    TXT' % n)
                    self.both(good, [(9, 20)], [(2, value)])

    def test_empty_directory_is_a_name(self):
        """За обрывом каталога — только пустой подкаталог: он дороже, чем нет маркера конца в другой копии."""
        for ready in (False, True):
            with self.subTest(ready=ready):
                good = Volume()
                self.full(good, 2)
                good.chain(2, 9)
                good.folder(0, 12, directory=9, name=b'PHOTOS     ')
                good.chain(12)
                good.folder(0, 12, directory=12, name=b'.          ')
                good.folder(1, 0, directory=12, name=b'..         ')
                if ready:
                    good.file(2, 0, 0, directory=12, name=b'READY   OK ')
                self.both(good, [(2, self.EOC)], [(9, 0)])
        for name in (b'notes   txt', b'BAD NAM\1TXT'):           # в потерянном кластере — не каталог
            with self.subTest(name=name):
                good = Volume()
                self.full(good, 2)
                good.folder(0, 21, directory=20, name=name)
                for worse in (0, 1):
                    bad = good.copy()
                    bad.fat(20, 1), bad.fat(21, self.EOC)
                    bad.fat(2, 20, (worse,))
                    self.repaired(bad, good)

    def test_old_looking_files_behind_cut(self):
        """В обеих копиях есть файл короче размера, а каталог с целыми файлами виден только в одной."""
        for worse in (0, 1):
            with self.subTest('кластер свободен в обеих', worse=worse):
                bad = Volume()
                bad.chain(2, 129)
                bad.file(0, 5, 1111, name=b'EARLY   DAT')
                self.full(bad, 2)
                bad.chain(5, 130, 6)
                bad.file(0, 10, 999, directory=129, name=b'LATE    DAT')
                bad.chain(10, 11)
                want = bad.copy()
                want.chain(5, 130)
                want.fat(6, 0)
                want.file(0, 5, 1024, name=b'EARLY   DAT')
                bad.fat(2, self.EOC, (worse,))
                bad.fat(129, 0), bad.fat(130, 0)
                self.repaired(bad, want)
            with self.subTest('файл короче', worse=worse):
                bad = Volume()
                for slot in range(16):
                    bad.put(2, slot, DELETED)
                bad.file(0, 3, 1024, name=b'GROW    DAT')
                bad.chain(3)
                bad.file(0, 10, 700, directory=9, name=b'KEEP    DAT')
                bad.chain(10, 11)
                want = bad.copy()
                want.file(0, 3, 512, name=b'GROW    DAT')
                want.chain(2, 9)
                bad.fat(2, 9, (1 - worse,))
                self.repaired(bad, want)

    def test_files_only_one_copy_leads_to(self):
        """Целый файл с записью, на вид старой, — перевес, только если в другой копии до него не добраться."""
        good = Volume()
        good.chain(2, 9)
        good.file(0, 3, 111)
        good.chain(3)
        self.full(good, 2)
        good.file(0, 0, 0, directory=9, name=b'READY   OK ')
        good.file(0, 9, 512, directory=11, name=b'OLD     BIN')     # остаток в свободном кластере
        for value in (1, 0):
            with self.subTest('остаток', value=value):
                self.both(good, [(2, 11)], [(3, value)])
        good.folder(1, 12, directory=9, name=b'PHOTOS     ')
        good.chain(12)
        good.folder(0, 12, directory=12, name=b'.          ')
        good.folder(1, 0, directory=12, name=b'..         ')
        for mark in (None, 0x0FFFFFF7):
            for worse in (0, 1):
                with self.subTest('каталог', mark=mark, worse=worse):
                    bad, want = good.copy(), good.copy()
                    bad.fat(2, 11, (worse,)), bad.fat(3, 0, (1 - worse,))
                    if mark:
                        bad.fat(14, mark, (worse,))             # метка плохого кластера ничего не решает
                    self.repaired(bad, want)
        for size in (188, 700):
            for worse in (0, 1):
                with self.subTest('файл', size=size, worse=worse):
                    bad = Volume()
                    for slot in range(16):
                        bad.put(2, slot, DELETED)
                    bad.file(0, 10, size, directory=9, name=b'KEEP    DAT')
                    bad.chain(10, *([11] if size > 512 else []))
                    want = bad.copy()
                    want.chain(2, 9)
                    bad.chain(2, 8)
                    bad.fat(2, 9, (1 - worse,))
                    self.repaired(bad, want)
        for clusters in (400, 262170):                          # файл — в другом окне
            for far in (10, 262160)[:1 + (clusters > 400)]:
                for worse in (0, 1):
                    with self.subTest('окно', clusters=clusters, far=far, worse=worse):
                        bad = Volume(clusters)
                        bad.fast = True
                        for slot in range(16):
                            bad.put(2, slot, DELETED)
                        bad.file(0, far, 188, directory=9, name=b'KEEP    DAT')
                        bad.chain(far)
                        want = bad.copy()
                        want.chain(2, 9)
                        bad.chain(2, 8)
                        bad.fat(2, 9, (1 - worse,))
                        self.repaired(bad, want)

    def test_quick_repair_of_lost(self):
        """Только потерянные кластеры: Enter без Space чинит сразу."""
        good = Volume()
        good.file(0, 3, 700)
        good.chain(3, 4)
        bad = good.copy()
        bad.chain(7, 8, 200)
        self.repaired(bad, good, 'E')

    def test_quick_repair_of_sizes(self):
        """Кроме потерянных есть и неверный размер: первый Enter показывает, второй чинит."""
        good = Volume()
        good.file(0, 3, 1024)
        good.chain(3, 4)
        bad = good.copy()
        bad.file(0, 3, 100)
        bad.chain(7, 8)
        machine = self.open(bad)
        report = self.press(machine, 'E')
        self.assertEqual(self.count(report, 'Bad-size'), 1)
        self.assertEqual(machine.disk.written.count, 0)
        self.same(machine, bad)
        self.press(machine, 'E')
        self.same(machine, good)

    def test_text_in_lost_cluster(self):
        """Каталог в одной копии продолжен потерянным кластером с текстом: каталоги из него — не каталоги."""
        for start in (0, 1):                                # все записи — каталоги; половина
            good = Volume()
            good.file(0, 3, 700)
            good.chain(3, 4)
            self.full(good, 2)
            for slot in range(16):
                good.put(9, slot, b'SOME LARGE p' + b'TEXT' * 5 if slot % 2 >= start else DELETED)
            for worse in (0, 1):
                with self.subTest(start=start, worse=worse):
                    bad = good.copy()
                    bad.fat(9, self.EOC)
                    bad.fat(2, 9, (worse,))
                    self.repaired(bad, good)

    def test_second_header(self):
        """Испорчен заголовок только второй FAT: Enter предлагается сразу и чинит его."""
        good = Volume()
        good.file(0, 3, 700)
        good.chain(3, 4)
        bad = good.copy()
        bad.fat(0, 0x12345678, (1,))
        self.repaired(bad, good, 'SE')
        machine = self.open(bad)
        report = self.press(machine, 'E')
        self.assertEqual(machine.disk.written.count, 0, 'запись до отчёта')
        self.assertEqual(number(report, 'backup-FAT'), 1)
        self.press(machine, 'E')
        self.same(machine, good)

    def test_link_outweighs_lost_chains(self):
        """Чужой кластер в середине файла хуже любого числа потерянных цепочек."""
        good = Volume()
        good.file(0, 3, 700)
        good.chain(3, 4)
        for lost in range(4):
            self.both(good, [(3, 5), (5, 4)], [(5 + n, self.EOC) for n in range(lost)])
            tail = [(3, 5), (5, 6), (6, 7), (7, self.EOC)]      # подменён хвост, кластер 4 потерян
            self.both(good, tail, [(5 + n, self.EOC) for n in range(lost)])

    def test_old_records_in_free_cluster(self):
        """Каталог в одной копии продолжен свободным кластером со старыми записями: это не файлы."""
        for old in (1, 2, 3, 6):
            for start in (4, 3):                            # старый файл — хвост нынешнего или он весь
                good = Volume()
                good.file(0, 3, 700, name=b'REAL    DAT')
                good.chain(3, 4)
                good.file(0, start, 700 if start == 3 else 188, directory=9, name=b'OLD     DAT')
                for n in range(1, old):
                    good.file(n, 5 + n if n < 4 else 0, 111 if n < 4 else 0, directory=9, name=b'OLD%d    DAT' % n)
                good.folder(old, 30, directory=9)
                self.full(good, 2)
                with self.subTest(old=old, start=start):
                    self.both(good, [(2, 9)])
                    self.both(good, [(2, 9)], [(40, 41), (41, self.EOC)])
                    self.both(good, [(2, 9)], [(4, 0)])     # в другой копии — своя ошибка

    def test_old_records_or_broken_file(self):
        """Поровну ошибок: в одной копии каталог кончается свободным кластером, в другой — файл."""
        for size in (111, 0):
            with self.subTest(size=size):
                good = Volume()
                good.file(0, 3, 700)
                good.chain(3, 4)
                good.file(0, 5 if size else 0, size, directory=9, name=b'OLD     DAT')
                self.full(good, 2)
                self.both(good, [(2, 9)], [(4, 0)])

    def test_old_directory_on_file(self):
        """Старая запись каталога в свободном кластере указывает на данные живого файла."""
        for clusters in (400, 262160):
            good = Volume(clusters)
            good.fast = clusters > 400
            data, spare = (4, 3) if clusters == 400 else (262144, 131072)
            good.file(0, data, 500, name=b'KEEP    BIN')
            good.chain(data)
            good.put(data, 0, lfn(1, True))
            good.folder(0, data, directory=spare, name=b'OLD        ')
            good.file(1, 11, 1, directory=spare, name=b'GHOST   DAT')
            self.full(good, 2)
            self.both(good, [(2, spare)])

    def test_directory_end_counts_once(self):
        """Каталог без маркера конца — одна ошибка и тогда, когда копии различаются."""
        volume = Volume()
        volume.fat(2, 0)
        for other in (False, True):
            if other:
                volume.fat(12, 0x50000000, (1,))            # старшие 4 бита — не номер
            self.assertEqual(self.count(self.press(self.open(volume), 'S'), 'Bad-size'), 1)
        good = Volume()
        good.file(0, 3, 700)
        good.chain(3, 4)
        self.both(good, [(3, 5), (5, 4), (6, self.EOC)], [(2, 0)])
        good = Volume()
        good.folder(0, 6), good.chain(6, 7), self.full(good, 6)
        good.file(0, 3, 700, directory=7)
        good.chain(3, 4)
        self.both(good, [(3, 5), (5, 8), (8, self.EOC)], [(7, 0)])

    def test_file_in_ring_behind_cut_directory(self):
        """Файл замкнут в обеих копиях, а каталог с ним в одной обрезан: файл не исчезает."""
        good = Volume()
        good.chain(2, 9)
        self.full(good, 2)
        good.file(0, 3, 1500, directory=9)
        good.chain(3, 4)
        want = good.copy()
        want.file(0, 3, 1024, directory=9)
        for ring in (((4, 3),), ()):
            for worse in (0, 1):
                with self.subTest(ring=ring, worse=worse):
                    bad = good.copy()
                    for cluster, value in ring:
                        bad.fat(cluster, value)
                    bad.fat(2, self.EOC, (worse,))
                    self.repaired(bad, want)

    def test_tail_beyond_4gb(self):
        """Лишний кластер за 4 ГБ не делает файл целым: общий кластер остаётся тому, кому нужен."""
        for size in (0xFFFFFFFF, 0xFFFEFFFF):
            for slot in (0, 1):
                with self.subTest(size=hex(size), slot=slot):
                    good = Volume(65550, spc=128, fats=1)
                    good.fast = True
                    good.file(slot, 3, 0xFFFFFFFF, name=b'HUGE    BIN')
                    good.file(1 - slot, 65540, 70000, name=b'KEEP    BIN')
                    good.chain(65540, 65539)
                    bad = good.copy()
                    good.chain(*range(3, 65539))
                    bad.chain(*range(3, 65540))
                    bad.file(slot, 3, size, name=b'HUGE    BIN')
                    self.repaired(bad, good)

    def test_shared_free_cluster_and_another_file(self):
        """Файлы делят кластер, свободный в обеих копиях, а верную копию видно по другому файлу:
        ни этот спор, ни порядок записей не мешают её взять."""
        files = {'A': (3, 800), 'L': (3, 1300), 'B': (4, 400), 'E': (4, 300), 'K': (7, 1300)}
        for names in ('ABE', 'AK', 'LK'):
            for order in itertools.permutations(names):
                for proof in ('данные', 'имя', 'новый файл'):
                    for side in (0, 1):
                        with self.subTest(order=''.join(order), proof=proof, side=side):
                            bad, other = Volume(), (1 - side,)
                            for slot, name in enumerate(order):
                                bad.file(slot, *files[name], name=name.encode() + b'       DAT')
                            bad.file(3, 20, 700, name=b'PROOF   DAT'), bad.chain(20, 21)
                            bad.file(4, 30, 700, name=b'R       DAT'), bad.chain(30, 31)    # спор в обеих копиях
                            bad.file(5, 31, 100, name=b'S       DAT')
                            self.full(bad, 2)
                            if proof == 'новый файл':
                                bad.file(0, 10, 100, directory=9, name=b'NEW     DAT')
                            elif proof == 'имя':
                                bad.file(0, 0, 0, directory=9, name=b'READY   FLG'), bad.chain(9)
                            want = bad.copy()
                            bad.fat(3, 4, (side,)), bad.fat(3, self.EOC, other)
                            if 'K' in names:
                                bad.fat(7, 4)
                            if proof == 'данные':
                                bad.fat(20, self.EOC, other)
                            elif proof == 'имя':
                                bad.fat(2, 9, (side,)), want.chain(2, 9)
                            else:
                                bad.fat(2, 9, (side,)), bad.fat(10, self.EOC, (side,))
                                want.chain(2, 9), want.chain(10)
                            want.file(4, 30, 512, name=b'R       DAT'), want.chain(30), want.chain(31)
                            first = next(name for name in order if name != 'A') if 'B' in names else \
                                'A' if 'A' in names else order[0]
                            for slot, name in enumerate(order):
                                cluster, size = files[name]
                                if name == first:           # кластер 4 достался ему
                                    want.chain(4) if cluster == 4 else want.chain(cluster, 4)
                                    size = min(size, 1024)
                                elif cluster == 4:
                                    cluster = size = 0
                                else:
                                    want.chain(cluster)
                                    size = 512
                                want.file(slot, cluster, size, name=name.encode() + b'       DAT')
                            self.repaired(bad, want)

    def test_old_marks_stay_in_their_copy(self):
        """Кластер, занятый старой записью в одной копии FAT, на счёт данных в другой не влияет."""
        for side in (0, 1):
            with self.subTest(side=side):
                bad = Volume()
                bad.file(0, 3, 700, name=b'LIVE    DAT'), bad.chain(3, 4)
                self.full(bad, 2)
                bad.file(0, 30, 100, directory=9, name=b'ONE     DAT'), bad.chain(9)
                bad.file(1, 30, 200, directory=9, name=b'TWO     DAT')
                bad.file(0, 30, 300, directory=11, name=b'OLD     DAT')
                want = bad.copy()
                bad.fat(2, 9, (side,)), bad.fat(2, 11, (1 - side,))
                bad.fat(3, self.EOC, (1 - side,))
                want.chain(2, 9), want.chain(30)
                want.file(1, 0, 0, directory=9, name=b'TWO     DAT')
                self.repaired(bad, want)

    def test_empty_file_with_first_cluster(self):
        """Пустой файл, у которого записан первый кластер, свободный в обеих копиях, — не довод против
        копии: в ней обрыв цепочки, а в другой файл получил бы чужие кластеры."""
        for side in (0, 1):
            with self.subTest(side=side):
                bad = Volume()
                bad.file(0, 3, 500, name=b'LIVE    DAT'), bad.chain(3)
                bad.file(1, 30, 0, name=b'EMPTY   DAT')
                want = bad.copy()
                bad.fat(3, 1, (side,)), bad.chain(3, 20, copies=(1 - side,))
                want.file(1, 30, 512, name=b'EMPTY   DAT'), want.chain(30)
                self.repaired(bad, want)

    def test_free_tail_of_old_record(self):
        """Лишний свободный кластер у старой на вид записи ничего не решает: остаётся первая FAT."""
        for side in (0, 1):
            with self.subTest(side=side):
                bad = Volume()
                self.full(bad, 2)
                bad.file(0, 30, 100, directory=9, name=b'OLD     DAT')
                want = bad.copy()
                bad.fat(2, 9)
                bad.fat(30, 31, (side,)), bad.chain(30, 32, copies=(1 - side,))
                want.chain(2, 9), want.chain(30, 32 if side else 31)
                want.file(0, 30, 1024, directory=9, name=b'OLD     DAT')
                self.repaired(bad, want)

    def test_size_beyond_its_chain(self):
        """В записи до 4 ГБ, а цепочка короткая: размер — по цепочке."""
        for size in (0xFFFFFFFF, 0xFFFFFE00, 0xFFFFFDFF, 0x80000000, 1025):
            with self.subTest(size=hex(size)):
                bad = Volume()
                bad.file(0, 3, size), bad.chain(3, 4)
                want = bad.copy()
                want.file(0, 3, 1024)
                self.repaired(bad, want)

    def test_partition_of_panel(self):
        """Раздел назвала панель WC: сектор 0, похожий на загрузочный, ремонту не мешает."""
        want = Volume()
        struct.pack_into('<H', want.sector(0), 11, 512)
        bad = want.copy()
        bad.fat(7, self.EOC)
        self.repaired(bad, want)
        machine = Machine(VolumeDisk(bad, cylinders=160, heads=4, spt=17, lba=True), NEMO, image('DIDENEMO'), 0)
        machine.cpu.memory[PANEL + 28] = 0                      # не смонтирована: чей это раздел, не ясно
        self.assertTrue(machine.run(), 'зависание')
        for keys in ('', 'S'):
            self.assertIn('Partition table mismatch - no repair', self.press(machine, keys))
            self.assertNotIn('ENTER', machine.texts[-1])
        self.assertEqual(machine.disk.written.count, 0)
        self.same(machine, bad)

    def test_free_end_beyond_size(self):
        """Обе цепочки длиннее размера, но одна кончается кластером, свободным в обеих копиях: верна другая."""
        for size in (211, 700, 1000):
            for tail in ((4,), (4, 6), (4, 6, 7)):
                for side in (0, 1):
                    with self.subTest(size=size, tail=tail, side=side):
                        good = Volume()
                        good.file(0, 3, 1536), good.chain(3, 5, 8)
                        bad = good.copy()
                        bad.file(0, 3, size)
                        bad.fat(5, 0, (side,)), bad.fat(8, 0, (side,))
                        bad.chain(3, *tail, end=0, copies=(side,))
                        self.repaired(bad, good)

    def test_empty_record_on_free_end(self):
        """Пустой файл начинается с чужого кластера, свободного в обеих копиях: копию он не порочит."""
        records = ((3, 700, b'FIRST   BIN'), (4, 0, b'EMPTY   DAT'), (5, 211, b'KEEP    BIN'))
        for order in itertools.permutations(range(3)):
            for worse in (0, 1):
                with self.subTest('лишний кластер у другого', order=order, worse=worse):
                    bad = Volume()
                    for slot, n in enumerate(order):
                        cluster, size, name = records[n]
                        bad.file(slot, cluster, size, name=name)
                    bad.chain(3, 4, end=0), bad.chain(5)
                    want = bad.copy()
                    want.chain(3, 4), want.file(order.index(1), 0, 0, name=b'EMPTY   DAT')
                    bad.fat(5, 6, (worse,))
                    self.repaired(bad, want)
        for whole in (0, 1):
            with self.subTest('имя на продолжении корня', whole=whole):
                bad = Volume()
                self.full(bad, 2)
                bad.file(0, 3, 800), bad.fat(3, 9)
                bad.file(0, 9, 0, directory=8, name=b'EMPTY   DAT'), bad.file(1, 0, 0, directory=8, name=b'READY   FLG')
                want = bad.copy()
                want.chain(2, 8), want.chain(9), want.file(0, 0, 0, directory=8, name=b'EMPTY   DAT')
                bad.fat(2, 8, (whole,)), bad.fat(8, self.EOC, (whole,))
                self.repaired(bad, want)
            with self.subTest('пустой вырос бы', whole=whole):
                bad = Volume()
                bad.file(0, 3, 800), bad.file(1, 9, 0, name=b'EMPTY   DAT')
                want = bad.copy()
                want.chain(3, 9), want.file(1, 0, 0, name=b'EMPTY   DAT')
                bad.fat(3, 9, (whole,)), bad.fat(3, 10, (1 - whole,))
                self.repaired(bad, want)

    def test_free_end_of_dropped_file(self):
        """Файл не зачтён в данные: и его последний кластер, свободный в обеих копиях, не в счёт."""
        for whole in (0, 1):
            with self.subTest(whole=whole):
                bad = Volume()
                self.full(bad, 2, 8)
                bad.file(0, 3, 111, name=b'LIVE    BIN'), bad.chain(3)
                bad.file(0, 0, 0, directory=8, name=b'READY   FLG')
                bad.file(0, 4, 110, directory=9, name=b'OLD     DAT')
                bad.file(1, 10, 800, directory=9, name=b'NEW     TXT')
                want = bad.copy()
                want.chain(2, 8, 9), want.chain(4), want.chain(10, 11)
                bad.fat(4, 3), bad.fat(8, 9), bad.fat(2, 8, (whole,)), bad.fat(10, 11, (whole,))
                self.repaired(bad, want)

    def test_free_end_of_short_chain(self):
        """Цепочка кончилась раньше размера кластером, свободным в обеих копиях: ссылка на него сомнительна."""
        for worse in (0, 1):
            for size in (1000, 1300):
                with self.subTest(size=size, worse=worse):
                    bad = Volume()
                    bad.file(0, 3, size)
                    want = bad.copy()
                    want.file(0, 3, min(size, 1024)), want.chain(3, 5)
                    bad.fat(3, 4, (worse,)), bad.chain(3, 5, copies=(1 - worse,))
                    self.repaired(bad, want)
            with self.subTest('у другой копии — чужой кластер', worse=worse):
                bad = Volume()
                bad.file(0, 3, 1500), bad.chain(3, 4, 5)
                bad.file(1, 6, 200, name=b'NEXT    BIN'), bad.chain(6)
                want = bad.copy()
                want.file(0, 3, 1024), want.chain(3, 4), want.fat(5, 0)
                bad.fat(3, 9, (worse,)), bad.fat(4, 6, (1 - worse,))
                self.repaired(bad, want)

    def test_old_file_without_end_mark(self):
        """Файл из старой на вид записи без маркера конца — тоже файл, если занят хоть его первый кластер."""
        for whole in (0, 1):
            for end in (0, 1, self.EOC):
                with self.subTest(end=end, whole=whole):
                    bad = Volume()
                    self.full(bad, 2)
                    bad.file(0, 3, 789, directory=9)
                    want = bad.copy()
                    want.chain(2, 9), want.chain(3, 4)
                    bad.chain(3, 4, end=end), bad.fat(2, 9, (whole,))
                    self.repaired(bad, want)
            with self.subTest('удалённый', whole=whole):        # его кластер свободен везде
                bad = Volume()
                self.full(bad, 2)
                bad.file(0, 3, 200, directory=9)
                want = bad.copy()
                bad.fat(2, 9, (whole,))
                self.repaired(bad, want)
            with self.subTest('целый, но видный и в другой копии', whole=whole):
                bad = Volume()
                bad.folder(0, 12), bad.chain(12), self.full(bad, 2, 12)
                bad.file(0, 5, 600, directory=9, name=b'SAME    DAT'), bad.chain(5, 6)
                bad.file(1, 30, 100, directory=9, name=b'GONE    DAT')
                bad.file(0, 5, 600, directory=12, name=b'SAME    DAT')
                want = bad.copy()
                bad.fat(2, 9, (whole,))
                self.repaired(bad, want)

    def test_first_report_after_interrupted_repair(self):
        """Ремонт прервался: отчёт следующего запуска — о верной копии, даже если её заголовок негоден."""
        for whole, header, reuse in itertools.product((0, 1), (True, False), (False, True)):
            good = Volume()
            self.full(good, 2)
            good.chain(2, 9), good.chain(3)
            good.file(0, 3, 111, directory=9)
            good.put(9, 1, lfn(1, True))
            bad = good.copy()
            bad.chain(2, copies=(1 - whole,)), bad.fat(9, 0, (1 - whole,))
            if not header:
                bad.fat(0, 0x0FFFFF00, (whole,))
            want = good.copy()
            want.put(9, 1, bytes((0xE5,)) + lfn(1, True)[1:])
            for stop in (2,) if header else (2, 3):             # имя ещё не удалено
                with self.subTest(whole=whole, header=header, reuse=reuse, stop=stop):
                    before = self.open(bad)
                    self.press(before, 'S')
                    before.disk.written.lose = stop
                    self.assertIn('Disk write error', self.press(before, 'E'))
                    left = bad.copy()
                    for lba, sector in before.disk.written.items():
                        left.sector(lba)[:] = sector
                    self.assertTrue(before.close())
                    machine = self.open(left)
                    self.assertEqual((number(machine.texts[-1], 'user files'),
                                      number(machine.texts[-1], 'orphaned')), (1, 1))
                    if reuse:                                   # тот же плагин в памяти: Machine.reuse
                        again = Machine(VolumeDisk(left, **ChkdskOnIde.LBA), NEMO, image('DIDENEMO'), left.start)
                        again.reuse(before)
                        self.assertTrue(again.run(), 'зависание')
                        self.assertEqual(again.texts[-1], machine.texts[-1])
                    self.repaired(left, want)

    def test_interrupted_sync_is_not_walked(self):
        """Недописанная копия может вести куда угодно: каталоги по ней плагин не обходит, а дописывает её."""
        good = Volume(134, spc=8)
        self.full(good, 2, 130)
        good.file(0, 130, 7777, name=b'LISTING BIN'), good.chain(130, 9)
        for n in range(80):                                     # данные файла похожи на каталоги
            good.folder(n, 9, directory=9, name=b'DIR%05d   ' % n)
        for whole, header in itertools.product((0, 1), (True, False)):
            bad = good.copy()
            bad.fat(2, 130, (1 - whole,)), bad.chain(130, copies=(1 - whole,))
            if not header:                                      # и у верной копии негоден заголовок
                bad.fat(0, 0x0FFFFF00, (whole,))
            writes = self.repaired(bad, good).disk.written.count
            for stop in range(1, writes + 1):
                for keys in ('SE', 'E')[:stop]:                 # ничего не записано — и показывать нечего
                    with self.subTest(whole=whole, header=header, stop=stop, keys=keys):
                        machine = self.open(bad)
                        self.press(machine, 'S')
                        machine.disk.written.lose = stop
                        self.assertIn('Disk write error', self.press(machine, 'E'))
                        left = bad.copy()
                        for lba, sector in machine.disk.written.items():
                            left.sector(lba)[:] = sector
                        marked = any(left.sector(left.lba(2) - n * left.fat_size)[4:8] != b'\xff\xff\xff\x0f'
                                     for n in (1, 2))
                        again = self.open(left)
                        self.press(again, 'S')
                        walks = re.findall(r'Deep check *: *(\d+)%', ''.join(again.texts)).count('100')
                        self.assertEqual(walks, 1 if marked else 2)
                        file = {left.lba(130), left.lba(9)}     # данные файла: в них ведёт только недописанная копия
                        self.assertEqual(any(lba in file for _, lba, _ in again.disk.addresses), not marked)
                        if keys == 'E':                         # различие копий покажет первый Enter
                            keys = 'EE'
                        self.repaired(left, good, keys)

    def test_link_beyond_4gb(self):
        """Лишний кластер за 4 ГБ — ошибка копии FAT, хотя размер в записи верен."""
        good = Volume(65550, spc=128)
        good.fast = True
        good.file(0, 3, 0xFFFFFFFF, name=b'HUGE    BIN'), good.chain(*range(3, 65539))
        for side in (0, 1):
            with self.subTest('ничей кластер', side=side):
                bad = good.copy()
                bad.fast = True
                bad.chain(65538, 65539, copies=(side,))
                self.repaired(bad, good)
        good.file(1, 65540, 123, name=b'KEEP    BIN'), good.chain(65540)
        self.full(good, 2)
        good.chain(2, 65541)
        good.file(0, 0, 0, directory=65541, name=b'READY   FLG')
        with self.subTest('начало другого файла'):
            bad = good.copy()
            bad.fast = True
            bad.fat(65538, 65540, (0,)), bad.fat(2, self.EOC, (1,))
            self.repaired(bad, good)
        for extra in (0, 1):
            with self.subTest('старая запись', extra=extra):
                bad = Volume(65550, spc=128)
                bad.fast = True
                self.full(bad, 2)
                bad.fat(2, 65545, (0,))
                bad.file(0, 3, 0xFFFFFFFF, directory=65545), bad.chain(*range(3, 65539 + extra))
                report = self.press(self.open(bad), 'S')
                self.assertEqual(number(report, 'user files'), 1 - extra)
        with self.subTest('старая запись и целый файл, который не теряется'):
            bad = Volume(65550, spc=128)
            bad.fast = True
            bad.folder(0, 65547, name=b'PHOTOS     '), bad.chain(65547)
            self.full(bad, 2, 65547)
            bad.fat(2, 65545, (0,))
            bad.file(0, 3, 0xFFFFFFFF, directory=65545), bad.chain(*range(3, 65540))
            bad.file(1, 65546, 123, directory=65545), bad.chain(65546)
            bad.fat(65547, 65546, (1,))                         # в другой копии до его кластера дойти можно
            self.assertEqual(number(self.press(self.open(bad), 'S'), 'user files'), 0)

    def test_name_outweighs_lost_cluster(self):
        """Потерянный кластер, попавший в каталог, отрезает длинное имя от файла: имя дороже."""
        good = Volume()
        good.chain(2, 9)
        good.put(2, 15, own_lfn(b'LONGNA~1TXT', 1, True))
        good.file(0, 3, 121, directory=9, name=b'LONGNA~1TXT')
        good.chain(3)
        self.full(good, 2, 10)
        self.both(good, [(2, 10), (10, 9)], [(10, self.EOC)])

    def test_more_of_damaged_file(self):
        """Файл короче размера в обеих копиях: берётся та, где доступно больше его данных."""
        good = Volume()
        good.file(0, 3, 1300)
        good.chain(3, 4)
        want = good.copy()
        want.file(0, 3, 1024)
        for lost in ((), ((7, self.EOC),), ((7, self.EOC), (8, self.EOC))):
            for worse in (0, 1):
                with self.subTest(lost=len(lost), worse=worse):
                    bad = good.copy()
                    bad.fat(3, self.EOC, (worse,)), bad.fat(4, 0, (worse,))
                    for cluster, value in lost:
                        bad.fat(cluster, value, (1 - worse,))
                    self.repaired(bad, want)

    def test_empty_files_outweigh_lost_chain(self):
        """Каталог с пустыми файлами в одной копии обрезан, в другой есть потерянная цепочка."""
        good = Volume()
        good.chain(2, 9)
        self.full(good, 2)
        for n in range(3):
            good.file(n, 0, 0, directory=9, name=b'READY%d  OK ' % n)
        for lost in range(3):
            self.both(good, [(2, self.EOC), (9, 0)], [(20 + n, self.EOC) for n in range(lost)])

    def test_foreign_data_is_not_empty_files(self):
        """Потерянная цепочка с чужими данными в одной копии приросла к каталогу: записей там нет."""
        for case, record in (
                ('знаки', struct.pack('<11sB20x', b'A.B*C D E F', 0x20)),
                ('строчные', struct.pack('<11sB20x', b'readme  txt', 0x20)),
                ('управляющие', struct.pack('<11sB20x', b'AB\x01\x02CDEFGHI', 0x20)),
                ('пробел', struct.pack('<11sB20x', b' READY  OK ', 0x20)),
                ('атрибуты', struct.pack('<11sB20x', b'GOOD    DAT', 0xE0)),
                ('резерв', struct.pack('<11sBB19x', b'GOOD    DAT', 0x20, 0x41))):
            with self.subTest(case):
                good = Volume()
                good.file(0, 3, 700)
                good.chain(3, 4)
                self.full(good, 2)
                for slot in range(16):
                    good.put(9, slot, record)
                other = good.copy()
                other.fat(5, self.EOC)                      # ещё одна потерянная — в обеих
                for worse in (0, 1):
                    for chain in ((4, 6), (6, 7)):          # там же лишний хвост файла или потерянная цепочка
                        bad = other.copy()
                        bad.fat(9, self.EOC)
                        bad.fat(2, 9, (worse,))
                        bad.chain(*chain, copies=(worse,))
                        self.repaired(bad, good)

    def test_directory_ring_counts_once(self):
        """Каталог замкнут: его кластеры и записи в отчёте — по одному разу."""
        for back in (2, 3, 4, None):
            with self.subTest(back=back):
                volume = Volume(40, spc=2, fats=1)
                volume.chain(2, 3, 4, end=back or self.EOC)
                self.full(volume, 2, 3, 4)
                for n in range(3):
                    volume.file(32 * n, 7 + n, 1024, name=b'FILE%d   DAT' % n)
                    volume.chain(7 + n)
                machine = self.open(volume)
                for keys in ('', 'S'):
                    report = self.press(machine, keys)
                    self.assertEqual(number(report, 'KB in +0 directories'), 3)
                    self.assertEqual(number(report, 'KB in +3 user files'), 3)
                    self.assertEqual('Directory tree is damaged' in report, back is not None)
                    self.assertNotIn('ENTER', report)
                self.same(machine, volume)


    # --- девятый круг ---

    def test_new_directory_on_live_file(self):
        """Запись каталога в свободном продолжении корня ведёт на начало файла. Копии FAT разные, и она

        на вид новая, но чей кластер, всё равно не узнать: ремонта нет, файл не опустошается."""
        for size, clusters in (111, (3,)), (700, (3, 4)):
            for nested in (False, True):                    # каталог сразу или внутри каталога из такой записи
                for free in ((), (0,), (1,)):               # в какой копии FAT его кластер свободен
                    with self.subTest(size=size, nested=nested, free=free):
                        volume = Volume()
                        volume.chain(2, 9, end=0)
                        self.full(volume, 2)
                        volume.file(0, 3, size, name=b'KEEP    BIN'), volume.chain(*clusters)
                        volume.sector(volume.lba(3))[:] = bytes(512)
                        volume.sector(volume.lba(3))[1:111] = b'K' * 110
                        top = 5 if nested else 3
                        volume.folder(0, top, directory=9, name=b'PAST       ')
                        if nested:
                            volume.chain(5), volume.folder(0, 3, directory=5, name=b'SUB        ')
                        volume.fat(top, 0, free)
                        machine = self.open(volume)
                        report = self.press(machine, 'S')
                        self.assertIn('Directory tree is damaged', report)
                        self.assertNotIn('ENTER', report)
                        self.assertFalse(machine.press_enter(), 'ENTER не предлагали')
                        self.assertTrue(machine.close(), 'зависание')
                        self.assertEqual(machine.disk.written.count, 0)

    def test_new_directory_over_file_and_lost_root(self):
        """Корень одной копии ушёл в свободный кластер, где запись каталога ведёт на файл; в другой копии у

        файла стёрт конец. Каталогом файл становится только в первой, и берётся вторая."""
        for stale in (False, True):
            with self.subTest(stale=stale):
                good = Volume()
                good.file(0, 3, 511, name=b'REAL    BIN'), good.chain(3)
                good.file(0, 10, 1000, directory=3, name=b'TEMP    BIN')    # байты внутри REAL.BIN
                good.put(3, 1, lfn(1, True))
                self.full(good, 2, 10)
                good.chain(2, 10, 11)
                good.file(0, 0, 0, directory=11, name=b'TRUE    TXT')
                if stale:
                    good.folder(0, 3, directory=9, name=b'OLD        ')
                self.both(good, [(2, 9)], [(3, 0)])

    def test_free_cluster_claimed_twice(self):
        """Свободный кластер — единственный у файла, но раньше его занял файл из старой записи: он не данные."""
        for worse in (0, 1):
            with self.subTest(worse=worse):
                bad = Volume()
                bad.folder(0, 5), bad.chain(5)
                bad.file(0, 20, 1000, directory=5, name=b'BROKEN  DAT')
                self.full(bad, 2)
                bad.file(0, 0, 0, directory=8, name=b'TRUE    TXT')
                bad.file(0, 10, 5 * 512, directory=9, name=b'OLD     DAT')
                want = bad.copy()
                bad.chain(2, 8), bad.fat(2, 9, (worse,)), bad.fat(10, 20)
                want.chain(2, 8), want.chain(20)
                want.file(0, 20, 512, directory=5, name=b'BROKEN  DAT')
                self.repaired(bad, want)

    def test_doubt_of_new_file(self):
        """Новый файл кончается свободным кластером: при равных данных лучше копия без таких файлов."""
        for worse in (0, 1):
            with self.subTest(worse=worse):
                bad = Volume()
                bad.file(0, 3, 1500, name=b'MAIN    DAT'), bad.chain(3, 4, 5)
                for n in range(3):
                    bad.file(1 + n, 20 + n, 500, name=b'PART%d   DAT' % n), bad.chain(20 + n)
                self.full(bad, 2)
                bad.file(0, 10, 1000, directory=9, name=b'NEW     DAT')
                bad.chain(2, 9, end=0)
                want = bad.copy()
                bad.fat(3, self.EOC, (worse,)), bad.fat(10, 11, (worse,))
                for n in range(3):
                    bad.fat(20 + n, 0x0FFFFFF7, (1 - worse,))
                want.chain(9), want.chain(10)
                want.file(0, 10, 512, directory=9, name=b'NEW     DAT')
                self.repaired(bad, want)

    def test_old_ring_is_not_whole(self):
        """Файл из старой записи замкнут на себя: целым, как такой же в другой копии, он не считается."""
        for worse in (0, 1):
            with self.subTest(worse=worse):
                bad = Volume()
                self.full(bad, 2)
                bad.file(0, 11, 1024, directory=9, name=b'RING    DAT')
                bad.file(1, 13, 1024, directory=9, name=b'WHOLE   DAT')
                bad.chain(2, 9, end=0)
                want = bad.copy()
                bad.chain(11, 12, copies=(worse,)), bad.fat(12, 11, (worse,)), bad.chain(13, copies=(worse,))
                bad.chain(11, copies=(1 - worse,)), bad.chain(13, 14, copies=(1 - worse,))
                want.chain(9), want.chain(11), want.chain(13, 14)
                want.file(0, 11, 512, directory=9, name=b'RING    DAT')
                self.repaired(bad, want)

    def test_deleted_files_are_not_whole(self):
        """Записи удалённых файлов в один кластер не перевешивают целый файл из такой же старой записи."""
        for worse in (0, 1):
            with self.subTest(worse=worse):
                bad = Volume()
                self.full(bad, 2)
                bad.file(0, 20, 512, directory=9, name=b'LONG1   DAT'), bad.chain(20, 21)
                bad.file(1, 22, 512, directory=9, name=b'LONG2   DAT'), bad.chain(22, 23)
                for n in range(3):
                    bad.file(2 + n, 30 + n, 512, directory=9, name=b'GONE%d   DAT' % n)
                bad.file(0, 24, 1024, directory=8, name=b'WHOLE   DAT'), bad.chain(24, 25)
                bad.file(1, 26, 512, directory=8, name=b'LONG3   DAT'), bad.chain(26, 27)
                bad.file(2, 33, 1024, directory=8, name=b'GONE    DAT')
                want = bad.copy()
                bad.fat(2, 9, (worse,)), bad.fat(2, 8, (1 - worse,))
                want.chain(2, 8), want.chain(33)
                want.file(1, 26, 1024, directory=8, name=b'LONG3   DAT')
                want.file(2, 33, 512, directory=8, name=b'GONE    DAT')
                for cluster in range(20, 24):
                    want.fat(cluster, 0)
                self.repaired(bad, want)

    def test_copies_not_compared_yet(self):
        """Копии FAT сверяет SPACE: до него вместо числа — прочерк и подсказка, а если вторая копия не нужна — 0."""
        for fats, flags, keys, asks in ((2, 0, '', True), (2, 0, 'S', False), (2, 0x80, '', False), (1, 0, '', False)):
            with self.subTest(fats=fats, flags=flags, keys=keys):
                volume = Volume(fats=fats)
                volume.file(0, 3, 111), volume.chain(3)
                volume.sector(volume.start)[40] = flags
                machine = self.open(volume)
                self.press(machine, keys)
                row = ASK if asks else '\r' + ' ' * 11 + '0 backup-FAT mismatches     \r'
                self.assertEqual(machine.texts[-1].count(row), 1)
                self.assertEqual(machine.texts[-1].count('backup-FAT'), 1)
        # второй раз запись прошла только в одну копию: сверка это найдёт, и до неё «0» — неправда
        volume = Volume()
        volume.file(0, 3, 111), volume.chain(3)
        want = volume.copy()
        volume.fat(130, self.EOC, (1,))
        machine = self.open(volume)
        self.assertIn(ASK, machine.texts[-1])
        self.assertEqual(number(self.press(machine, 'S'), 'backup-FAT'), 1)
        self.repaired(volume, want)

    def test_directory_inside_free_first_cluster(self):
        """Каталог помечен свободным в обеих копиях, а каталог из его записи — на кластере файла: чей он, не узнать."""
        for nested, new, spc in itertools.product((False, True), (None, 0, 1), (1, 2)):
            for size in (111, 0, 5000):
                with self.subTest(nested=nested, new=new, spc=spc, size=size):
                    bad = Volume(spc=spc)
                    bad.file(0, 3, size, name=b'KEEP    BIN'), bad.chain(3)
                    bad.folder(1, 8, name=b'PARENT     ')           # FAT[8] = 0
                    inside = 8
                    if nested:
                        bad.folder(0, 12, directory=8, name=b'MIDDLE     '), bad.chain(12)
                        inside = 12
                    bad.folder(0, 3, directory=inside, name=b'SUB        ')
                    if new is not None:
                        bad.fat(3, 0, (1 - new,))
                    machine = self.open(bad)
                    report = self.press(machine, 'S')
                    self.assertIn('Directory tree is damaged', report)
                    self.assertNotIn('ENTER', report)
                    self.same(machine, bad)
        # спорить не с кем: каталог и всё, что в нём, остаются, и записи в нём — данные
        for nested in (False, True):
            with self.subTest('без спора', nested=nested):
                bad = Volume()
                bad.file(0, 3, 111, name=b'KEEP    BIN'), bad.chain(3)
                bad.folder(1, 8, name=b'PARENT     ')
                inside = 8
                if nested:
                    bad.folder(0, 12, directory=8, name=b'MIDDLE     '), bad.chain(12)
                    inside = 12
                bad.folder(0, 20, directory=inside, name=b'SUB        '), bad.chain(20)
                bad.file(1, 21, 700, directory=inside, name=b'INSIDE  DAT'), bad.chain(21, 22)
                bad.file(0, 24, 300, directory=20, name=b'DEEP    DAT'), bad.chain(24)
                want = bad.copy()
                want.chain(8)
                self.repaired(bad, want)

    def many_files(self):
        """131088 пустых файлов, затем FIRST в кластере 3 и LAST в кластерах 4 и 100."""
        good = Volume(spc=128)
        good.chain(2, *range(5, 70))
        sectors = [good.lba(c) + n for c in (2, *range(5, 70)) for n in range(128)]
        empty = b''.join(struct.pack('<11sB20x', b'EMPTY   DAT', 0x20) for _ in range(16))
        for n in range(131088 // 16):
            good.sector(sectors[n])[:] = empty
        for n, (cluster, size, name) in enumerate(((3, 200, b'FIRST   DAT'), (4, 70000, b'LAST    DAT'))):
            good.sector(sectors[131088 // 16])[n * 32:n * 32 + 32] = \
                struct.pack('<11sB8xH4xHI', name, 0x20, 0, cluster, size)
        good.chain(3), good.chain(4, 100)
        return good

    def test_many_files_and_two_bad_copies(self):
        """Файлов больше, чем помнит плагин, общие кластеры — в одной копии FAT, а другая тоже с ошибкой: отказ."""
        for linked, cluster, other in ((0, 3, 1), (1, 3, 110),
                                       (0, 4, self.EOC), (1, 4, self.EOC)):     # LAST в другой копии без кластера 100
            with self.subTest(linked=linked, cluster=cluster):
                bad = self.many_files()
                bad.fat(3, 4, (linked,)), bad.fat(cluster, other, (1 - linked,))
                machine = FastMachine(VolumeDisk(bad, **ChkdskOnIde.LBA), NEMO, image('DIDENEMO'), bad.start)
                self.assertTrue(machine.run(), 'зависание')
                report = self.press(machine, 'S')
                self.assertEqual(self.count(report, 'Cross-linked'), 2)
                self.assertIn('Too many files - no repair', report)
                self.assertNotIn('ENTER', report)
                self.same(machine, bad)

    def test_many_files_and_one_bad_copy(self):
        """Файлов больше, чем помнит плагин, а общие кластеры есть в одной копии FAT: берётся другая, и отказа нет."""
        good = self.many_files()
        for bad_copy in (0, 1):
            with self.subTest(bad_copy=bad_copy):
                bad = good.copy()
                bad.fat(3, 4, (bad_copy,))
                machine = FastMachine(VolumeDisk(bad, **ChkdskOnIde.LBA), NEMO, image('DIDENEMO'), bad.start)
                self.assertTrue(machine.run(), 'зависание')
                report = self.press(machine, 'S')
                self.assertEqual([self.count(report, x) for x in ('Cross-linked', 'Bad-size')], [0, 0])
                self.press(machine, 'E')
                self.same(machine, good)

    def test_percent_in_long_directory(self):
        """Работа почти вся — кластеры каталога: проценты идут и по ним, в каждом проходе."""
        bad = Volume(2046, fats=1)
        bad.chain(*range(2, 1026))
        for cluster in range(2, 1026):
            bad.sector(bad.lba(cluster))[:] = DELETED * 16
        bad.file(16383, 1026, 513), bad.chain(1026, 1027)
        bad.file(16382, 1028, 200), bad.chain(1028, 1027)
        bad.chain(1100)
        machine = self.open(bad)
        self.assertEqual(sum('Volume report' in text for text in machine.texts), 1)     # до SPACE отчёт выводится один раз
        self.press(machine, 'SE')
        self.assertEqual(self.count(machine.texts[-1], 'Bad-size'), 0)
        for label, count in (('Deep check', 1), ('Check dirs', 2), ('Repairing', 1), ('X-links  1', 1),
                             ('Fix sizes', 1)):     # Check dirs: перед ремонтом и пересчёт после него
            with self.subTest(label):
                passes = self.passes(machine, label)
                self.assertEqual(len(passes), count, passes)
                for steps in passes:
                    self.assertLess(steps[0], 20, steps)
                    self.assertEqual(steps[-1], 100)
                    self.assertLess(max(b - a for a, b in zip(steps, steps[1:])), 20, steps)

    def test_boot_copy_beyond_reserved_sectors(self):
        """Сектор 6 — за концом служебной области: это копия, только если всё остальное в ней то же."""
        class Small(Volume):
            RESERVED = 4
        other = [(at, 1) for at in (13, 16, 21, 32, 33, 34, 35, 36, 37, 38, 39, 44, 45, 46, 47)] + [(40, 0x80), (19, 10)]
        for reserved, change in itertools.product((4, 32, 260), [None] + other):
            with self.subTest(reserved=reserved, change=change):
                volume = Small(64, fats=1)
                volume.file(0, 3, 512), volume.chain(3), volume.chain(7)
                self.assertEqual(volume.lba(3), volume.start + 6)
                data = volume.sector(volume.lba(3))             # в файле — загрузочный сектор другого тома
                data[:] = volume.sector(volume.start)
                struct.pack_into('<H', data, 14, reserved)
                if change:
                    data[change[0]] ^= change[1]
                if change or reserved == 4:
                    want = volume.copy()
                    want.fat(7, 0)
                    self.repaired(volume, want, 'E')
                else:
                    self.refused(volume, 'Boot sector copies differ - no repair')

    def test_directory_leads_to_itself(self):
        """Каталог назван в себе самом: SPACE это видит сразу и не ходит по нему, пока не кончится том."""
        reads = []
        for clusters in (400, 1600):
            for target in (4, 3):
                volume = Volume(clusters, fats=1)
                volume.folder(0, 3, name=b'LOOP       '), volume.chain(3)
                volume.folder(0, target, directory=3, name=b'NEXT       '), volume.chain(4)
                volume.file(1, 5, 300, directory=3), volume.chain(5)
                machine = self.open(volume)
                count = len(machine.disk.addresses)
                report = self.press(machine, 'S')
                self.assertEqual('Directory tree is damaged' in report, target == 3)
                self.assertEqual(len(re.findall(r'\?', report)), 8 * (target == 3))
                self.same(machine, volume)
                reads.append([lba for _, lba, _ in machine.disk.addresses[count:]].count(volume.lba(3)))
        self.assertEqual(reads[1::2], [reads[1]] * 2)
        self.assertLessEqual(reads[1], reads[0])

    def test_boot_copy_is_not_fat32(self):
        """Копия, в которой не 512 байт в секторе или не нули в полях FAT12/16, неверна сама: разметку по ней не судят."""
        for at in (None, 11, 12, 17, 18, 22, 23):
            with self.subTest(at=at):
                volume = Volume()
                volume.file(0, 3, 512), volume.chain(3), volume.chain(7)
                copy = volume.sector(volume.start + 6)
                copy[:] = volume.sector(volume.start)
                copy[13] = 2
                if at is None:
                    self.refused(volume, 'Boot sector copies differ - no repair')
                    continue
                copy[at] ^= 1
                want = volume.copy()
                want.fat(7, 0)
                self.repaired(volume, want, 'E')

    def test_boot_copy_only_in_sector_6(self):
        """За концом служебной области копия ищется только в секторе 6, а не там, куда ведёт испорченный номер."""
        volume = Volume()
        volume.file(0, 3, 512), volume.chain(3), volume.chain(7)
        struct.pack_into('<H', volume.sector(volume.start), 50, volume.lba(3) - volume.start)
        volume.sector(volume.lba(3))[:] = volume.sector(volume.start)
        volume.sector(volume.lba(3))[14] ^= 1
        want = volume.copy()
        want.fat(7, 0)
        read = [lba for _, lba, _ in self.repaired(volume, want, 'E').disk.addresses]
        self.assertIn(volume.start + 6, read)
        self.assertNotIn(volume.lba(3), read)

    def test_incomplete_copy_and_clean_one(self):
        """Корень одной копии ушёл в большой файл, и каталогов слишком много: отказ, хотя другая копия цела."""
        volume = Volume(140000)
        volume.fast = True
        volume.file(0, 5, 65536 * 512), volume.chain(*range(5, 5 + 65536))
        self.full(volume, 2)
        volume.folder(15, 3), volume.chain(3)               # до файла отсюда обход той копии не дойдёт
        volume.file(0, 65541, 70000 * 512, directory=3, name=b'FAR     DAT')
        volume.chain(*range(65541, 65541 + 70000))
        for cluster in range(5, 5 + 65536):
            volume.sector(volume.lba(cluster))[:] = DELETED * 16
        for worse in (0, 1):
            with self.subTest(worse=worse):
                bad = volume.copy()
                bad.fat(2, 5, (worse,))
                machine = self.open(bad)
                report = self.press(machine, 'S')
                self.assertIn('Dir tree too large - check is incomplete', report)
                self.assertNotIn('ENTER', report)
                self.same(machine, bad)

    def test_no_sector_for_boot_copy(self):
        """На томе меньше семи секторов копии в секторе 6 быть не может: за концом тома её не ищут."""
        class Tiny(Volume):
            RESERVED = 1
        for clusters in (3, 4, 5):
            with self.subTest(clusters=clusters):
                volume = Tiny(clusters, fats=1)
                volume.sector(volume.start)[50] = 6
                volume.chain(4)
                self.assertEqual(volume.end - volume.start, clusters + 2)
                want = volume.copy()
                want.fat(4, 0)
                machine = self.repaired(volume, want, 'E')

    def test_other_disk_only_at_space(self):
        """Перед SPACE в гнезде чужой том: отказ и выход без записей. А запуск заново со своим томом его чинит."""
        good = Volume()
        good.file(0, 3, 900), good.chain(3, 4)
        good.sector(good.lba(4))[:] = b'X' * 512
        mine, other = good.copy(), good.copy()
        mine.chain(3, copies=(1,)), other.chain(3, copies=(0,))
        other.sector(other.start)[67] = 123
        machine = self.open(mine)
        machine.disk.payload = other
        self.assertTrue(machine.press_space(), 'зависание')
        self.assertIn('Disk read error', machine.texts[-1])
        self.assertTrue(machine.leave(), 'нет возврата в WC')
        self.assertEqual(machine.disk.written.count, 0)
        self.repaired(mine, good)

    def test_loader_bytes_of_mounted_panel(self):
        """Раздел назвала панель, но в секторе 0 — загрузчик тома, и в таблице его байты: это образ в файле."""
        for flag, allowed in ((0x33, False), (0x81, False), (0x00, True), (0x80, True)):
            with self.subTest(flag=hex(flag)):
                disk, inner = Volume(1000, start=0), Volume(start=200)
                inner.chain(7)
                size, first = inner.end - inner.start, 2 + inner.start - disk.data
                disk.file(0, first, size * 512, name=b'BACKUP  IMG'), disk.chain(*range(first, first + size))
                disk.sectors.update({lba: data for lba, data in inner.sectors.items() if lba})
                self.tables(disk, {0: [(0x0B, 200, size)]}, flag)
                machine = Machine(VolumeDisk(disk, **ChkdskOnIde.LBA), NEMO, image('DIDENEMO'), 200)
                self.assertTrue(machine.run(), 'зависание')
                report = self.press(machine, 'S')
                self.assertEqual((number(report, 'lost'), 'ENTER' in report), (1, allowed))
                self.assertEqual('Partition table mismatch - no repair' in report, not allowed)
                if not allowed:
                    self.assertFalse(machine.press_enter(), 'ENTER не предлагали')
                    self.assertTrue(machine.close(), 'зависание')
                    self.same(machine, disk)

    def test_boot_copy_with_wrong_number(self):
        """Номер копии загрузочного сектора — за служебной областью: сверяется сектор 6."""
        for at in (32, 33, 300, 0xFFFF):
            for change in (None, 13, 14, 16, 32, 36, 44):
                with self.subTest(at=at, change=change):
                    volume = Volume(start=100)
                    volume.fat(7, self.EOC)
                    struct.pack_into('<H', volume.sector(volume.start), 50, at)
                    volume.sectors[volume.start + 6] = bytearray(volume.sector(volume.start))
                    if change is None:
                        self.allowed(volume, True)
                    else:
                        volume.sector(volume.start + 6)[change] ^= 1
                        self.refused(volume, 'Boot sector copies differ - no repair')

    def test_looping_tree_is_not_walked_again(self):
        """Каталог ведёт сам на себя: до предела его обходят, только пока петлю не нашли."""
        for clusters, home in (64, 2), (64, 3), (400, 3), (1600, 3):
            for differ in (False, True):
                with self.subTest(clusters=clusters, home=home, differ=differ):
                    volume = Volume(clusters)
                    if home == 3:
                        volume.folder(0, 3), volume.chain(3)
                    volume.folder(0, home, directory=home, name=b'LOOP       ')
                    if differ:
                        volume.fat(0, 0xAFFFFFF8, (1,))
                    machine = self.open(volume)
                    before = len(machine.disk.addresses)
                    report = self.press(machine, 'S')
                    self.assertIn('Directory tree is damaged', report)
                    self.assertNotIn('ENTER', report)
                    self.assertEqual(report.count('?'), 8)
                    visits = [lba for _, lba, _ in machine.disk.addresses[before:]].count(volume.lba(home))
                    self.assertLessEqual(visits, clusters + 8 if differ else 2)
                    self.same(machine, volume)

    def test_repair_does_not_ask_other_copy_about_records(self):
        """Старая ли запись, решено проверкой: ремонт не читает для этого вторую FAT у каждого файла."""
        reads = []
        for where in (2, 9):                                # запись файла — в занятом кластере корня или в свободном
            bad = Volume()
            self.full(bad, 2)
            bad.sector(bad.lba(2))[:32] = DELETED
            bad.file(1, 3, 100, name=b'RING    DAT'), bad.chain(3)
            bad.file(0, 130, 401, directory=where), bad.chain(130)
            want = bad.copy()
            bad.chain(3, end=3), bad.fat(2, 9), bad.fat(380, self.EOC, (1,))
            want.chain(2, 9)
            machine = self.open(bad)
            self.press(machine, 'S')
            before = len(machine.disk.addresses)
            self.press(machine, 'E')
            self.same(machine, want)
            second = bad.start + 32 + bad.fat_size + 1      # здесь запись кластера 130
            reads.append([lba for _, lba, _ in machine.disk.addresses[before:]].count(second))
        self.assertEqual(*reads)

    def test_enter_on_incomplete_tree(self):
        """ENTER без SPACE, а каталогов слишком много: проверка показывает новый отчёт, и ремонт не начинается."""
        volume = Volume(8230, spc=128)
        volume.fast = True
        volume.chain(2, 3, 4, 5, 6)
        for n in range(8192):
            volume.folder(n, n + 10, name=b'D%07d   ' % n)
            volume.fat(n + 10, self.EOC)
        volume.put(2, 8192, lfn(1, True))
        machine = self.open(volume)
        report = self.press(machine, 'E')
        self.assertIn('Dir tree too large - check is incomplete', report)
        self.assertNotRegex(report, 'ENTER|aborted')
        phases = [b'Repairing:', b'X-links', b'Fix sizes:', b'Fix LFN:', b'Sync FAT:']     # метки ремонта
        self.assertEqual([phase for phase in phases if phase not in PLUGIN.read_bytes()], [])
        self.assertFalse([text for text in machine.texts for phase in (*phases, b'aborted') if phase.decode() in text])
        self.assertEqual(machine.disk.written.count, 0)
        self.same(machine, volume)

    def test_loop_only_in_one_copy(self):
        """Петля каталогов видна только по одной копии FAT: чинится по другой."""
        for clusters in (64, 400):
            for worse in (0, 1):
                with self.subTest(clusters=clusters, worse=worse):
                    good = Volume(clusters)
                    self.full(good, 2)
                    good.file(0, 5, 1024, name=b'KEEP    DAT'), good.chain(5, 6)
                    good.folder(0, 6, directory=5, name=b'LOOP       ')     # в файле — каталоги, и один из них
                    good.folder(0, 6, directory=6, name=b'LOOP       ')     # ведёт сам на себя
                    bad = good.copy()
                    bad.fat(2, 5, (worse,))
                    machine = self.open(bad)
                    report = self.press(machine, 'S')
                    self.assertNotIn('damaged', report)
                    self.assertEqual(number(report, 'user files'), number(self.open(good).texts[-1], 'user files'))
                    self.repaired(bad, good)

    def test_directories_in_progress_of_opened_rings(self):
        """Кольца размыкают два обхода подряд, и каталоги проходят оба: проценты идут ровно до конца."""
        bad = Volume()
        bad.chain(*range(2, 98)), bad.file(0, 100, 10), bad.chain(100)
        want = bad.copy()
        bad.fat(100, 100)
        machine = self.open(bad)
        self.press(machine, 'SE')
        self.same(machine, want)
        passes = {}
        for text in machine.texts:
            for label, percent in re.findall(r'(X-links *\d+): *(\d+)%', text):
                passes.setdefault(label, []).append(int(percent))
        second = list(passes.values())[1]
        self.assertEqual((second, second[-1]), (sorted(set(second)), 100))
        self.assertGreater(len(second), 5)

    def test_end_of_names_is_not_read_again(self):
        """Имя без владельца стоит прямо перед концом каталога: после записи сектор только сверяется."""
        reads = []
        for slot in (14, 15):                               # 15 — конца каталога в секторе нет
            volume = Volume()
            for n in range(slot):
                volume.put(2, n, DELETED)
            volume.put(2, slot, lfn(1, True))
            want = volume.copy()
            want.sector(volume.lba(2))[slot * 32] = 0xE5
            machine = self.open(volume)
            self.press(machine, 'SE')
            self.same(machine, want)
            reads.append([command for command, lba, _ in machine.disk.addresses if lba == volume.lba(2)])
            # запись, чтение для её сверки и обход дерева для нового отчёта
            self.assertEqual(reads[-1][reads[-1].index(0x30):], [0x30, 0x20, 0x20])
        self.assertEqual(*reads)

    def test_same_cut_of_two_files(self):
        """Два файла, сошедшиеся до начала третьего в другом окне, режутся в одном месте: и пишется оно раз."""
        far = 131072
        for heads, common, size in (((3, 4), 5, 1500), ((3, 7), 4, 1500), ((5, 6), far, 1333)):
            for fats in (1, 2):
                with self.subTest(heads=heads, common=common, fats=fats):
                    third = 2 * far if common == far else far
                    bad = Volume(third + 16, fats=fats)
                    bad.fast = True
                    for n, head in enumerate(heads):
                        bad.file(n, head, size, name=b'FILE%d   DAT' % n)
                        bad.chain(head, common, third)
                    bad.file(2, third, 317, name=b'THIRD   DAT')
                    want = bad.copy()
                    want.file(0, heads[0], 1024, name=b'FILE0   DAT'), want.chain(heads[0], common)
                    want.file(1, heads[1], 512, name=b'FILE1   DAT'), want.chain(heads[1])
                    self.repaired(bad, want)

    def test_disk_changed_during_repair(self):
        """Диск сменили после ENTER, на любом чтении до первой записи: на другой ничего не пишется."""
        class Swapped(Machine):
            swap = first = None

            def exchange(self):
                super().exchange()
                if self.disk.written.count and self.first is None:
                    self.first = self.exchanges
                if self.exchanges == self.swap:
                    self.disk.payload = other

        def lost(volume): volume.chain(7)
        def copies(volume): volume.fat(7, 7, (1,))
        def shared(volume): volume.file(3, 40, 1024, name=b'SHARED  DAT'), volume.chain(40, 21)
        def size(volume): volume.file(3, 40, 900, name=b'SHORT   DAT'), volume.chain(40)
        def orphan(volume): volume.put(2, 3, lfn(1, True))
        for damage in (lost, copies, shared, size, orphan):
            first = Volume()
            first.folder(0, 3), first.chain(3, 4)
            self.full(first, 3, 4)
            first.file(1, 20, 1024, name=b'GOOD    DAT'), first.chain(20, 21)
            first.put(2, 2, DELETED)
            damage(first)
            other = first.copy()
            other.sector(other.start)[67:71] = b'1112'

            def ready():
                machine = Swapped(VolumeDisk(first, **ChkdskOnIde.LBA), NEMO, image('DIDENEMO'), first.start)
                self.assertTrue(machine.run(), 'зависание')
                self.press(machine, 'S')
                return machine
            machine = ready()
            begin = machine.exchanges
            self.press(machine, 'E')
            last = machine.first - 1                        # первая запись; сектор для сверки читается прямо перед ней
            self.assertGreater(last, begin + 3)
            for swap in range(begin + 1, last):
                with self.subTest(damage=damage.__name__, swap=swap - begin):
                    machine = ready()
                    machine.swap = swap
                    self.assertTrue(machine.press_enter(), 'зависание')
                    self.assertIs(machine.disk.payload, other)
                    self.assertIn('Disk read error', machine.texts[-1])
                    self.assertEqual(machine.disk.written.count, 0)
                    self.assertTrue(machine.leave(), 'нет возврата в WC')

        # и перед вторым ремонтом того же запуска: его первую запись сверка тоже опережает
        first, other = Volume(), Volume()
        first.chain(7), other.chain(7), other.chain(9)
        other.sector(other.start)[67:71] = b'1112'
        machine = Swapped(VolumeDisk(first, **ChkdskOnIde.LBA), NEMO, image('DIDENEMO'), first.start)
        self.assertTrue(machine.run(), 'зависание')
        self.press(machine, 'SE')
        count = machine.disk.written.count
        first.chain(9)                                      # потерялся ещё один
        machine.disk.written.clear()
        self.press(machine, 'S')
        machine.first, machine.swap = None, machine.exchanges + 3
        self.assertTrue(machine.press_enter(), 'зависание')
        self.assertIn('Disk read error', machine.texts[-1])
        self.assertEqual(machine.disk.written.count, count)

    def test_tree_of_another_disk(self):
        """Диск сменили перед ENTER: это ошибка чтения, а не повреждённые каталоги чужого тома."""
        first = Volume()
        first.chain(7)
        for fill in b'0A':                                  # '0' в байте атрибутов — «каталог»
            with self.subTest(fill=fill):
                other = Volume(root=3)
                other.file(0, 2, 512, directory=3), other.chain(2)
                other.sector(other.lba(2))[:] = bytes([fill]) * 512
                machine = self.open(first)
                self.press(machine, 'S')
                machine.disk.payload, count = other, len(machine.disk.addresses)
                self.assertTrue(machine.press_enter(), 'зависание')
                self.assertIn('Disk read error', machine.texts[-1])
                self.assertEqual([lba for _, lba, _ in machine.disk.addresses[count:]], [other.start])
                self.same(machine, other)
                self.assertTrue(machine.leave(), 'нет возврата в WC')

    def test_progress_of_big_directory(self):
        """Большой каталог: метка прохода видна до его чтения, а проценты — каждые 128 секторов."""
        class Watched(FastMachine):
            read_sectors, shown = 0, ()

            def exchange(self):
                self.read_sectors += int.from_bytes(self.cpu.memory[self.LTHL:self.LTHL + 4], 'little') >= volume.data
                super().exchange()

            def api(self):
                count = len(self.texts)
                super().api()
                self.shown += tuple((self.read_sectors, *found) for text in self.texts[count:]
                                    for found in re.findall(r'(Deep check|Check dirs): *(\d+)%', text))
        for spc, files in ((1, 0), (8, 0), (128, 0), (1, 1), (8, 3), (64, 1), (64, 2), (128, 1)):
            with self.subTest(spc=spc, files=files):        # files — файлов по кластеру в каждом кластере каталога
                clusters = 1536 // spc
                volume = Volume(4 * 1536 + 100 if files else 1600, spc=spc)
                volume.chain(*range(2, 2 + clusters)), volume.chain(volume.clusters - 9)
                for sector in range(1536):
                    volume.sector(volume.lba(2) + sector)[:] = DELETED * 16
                for n in range(files * clusters):
                    volume.file(n // files * spc * 16 + n % files, 2 + clusters + n, 1, name=b'X%07dDAT' % n)
                    volume.chain(2 + clusters + n)
                machine = Watched(VolumeDisk(volume, **ChkdskOnIde.LBA), NEMO, image('DIDENEMO'), volume.start)
                self.assertTrue(machine.run(), 'зависание')
                for keys, label, walks in (('S', 'Deep check', 2), ('E', 'Check dirs', 1)):
                    machine.read_sectors, machine.shown = 0, ()
                    self.press(machine, keys)
                    shown = [(count, int(percent)) for count, name, percent in machine.shown if name == label]
                    self.assertEqual(shown[0], (0, 0), 'метка прохода появилась поздно')
                    during = [count for count, _ in shown if count <= walks * 1536]
                    self.assertLessEqual(max(b - a for a, b in zip(during, during[1:])), 128)
                    self.assertGreaterEqual(during[-1], walks * 1536 - 128)

    def test_loop_beyond_first_window(self):
        """Каталоги идут по кругу в дальнем окне карты: SPACE и это видит сразу, а не ходит до предела."""
        far = 131072
        for loop in ((far + 3,), (5, 2 * far + 5), (2 * far + 5, far + 3)):
            with self.subTest(loop=loop):
                volume = Volume(2 * far + 100, fats=1)
                volume.fast = True
                volume.folder(0, loop[0])
                for here, there in zip(loop, (*loop[1:], loop[0])):
                    volume.chain(here), volume.folder(0, there, directory=here, name=b'NEXT       ')
                machine = self.open(volume)
                for _ in range(2):
                    count = machine.exchanges
                    report = self.press(machine, 'S')
                    self.assertIn('Directory tree is damaged', report)
                    self.assertNotIn('incomplete', report)
                    self.assertLess(machine.exchanges - count, 30)
                self.same(machine, volume)

    def test_table_with_nothing_to_cut(self):
        """Место обрезки записано в таблицу, а нашлось ближе: лишнего прохода по таблице нет."""
        far = 131072
        for shared, passes in (((far, 10), 3), ((far, far + 3), 3), ((10, 11), 4)):
            with self.subTest(shared=shared):
                volume = Volume(far + 8, fats=1)
                volume.fast = True
                volume.file(0, far + 2, 1536, name=b'FIRST   DAT'), volume.chain(far + 2, *shared)
                want = volume.copy()
                volume.file(1, far + 1, 1536, name=b'SECOND  DAT'), volume.chain(far + 1, *shared)
                want.file(1, far + 1, 512, name=b'SECOND  DAT'), want.chain(far + 1)
                machine = self.repaired(volume, want)
                found = re.findall(r'X-links +(\d+):', ''.join(machine.texts))
                self.assertEqual(sorted(set(found)), [str(n + 1) for n in range(passes)])

    def test_card_is_pulled_out(self):
        """Карту вынули из гнезда SD: драйвер отказывает без обмена, в буфере прежний сектор. Ошибка сразу."""
        class Card(FastMachine):
            pulled = None                               # с какого по счёту обмена карты нет

            def exchange(self):
                if self.exchanges < self.pulled:
                    return super().exchange()
                self.refuse = 1
                Machine.exchange(self)
        bad = Volume()
        bad.file(0, 3, 700), bad.chain(3, 4), bad.chain(7)
        for slot in (1, 6):
            for pulled in itertools.count(1):
                machine = Card(VolumeDisk(bad, **ChkdskOnIde.LBA), slot, image('DSDZC_GUARD'), bad.start)
                machine.cpu.memory[0x6015] = machine.cpu.memory[0x6016] = 1
                machine.pulled = pulled
                self.assertTrue(machine.run(), 'зависание')
                for key in 'SE':
                    if machine.exchanges < pulled:
                        self.press(machine, key)
                if machine.exchanges < pulled:              # ремонт прошёл целиком
                    self.assertIn('Volume report', machine.texts[-1])
                    break
                with self.subTest(slot=slot, pulled=pulled):
                    self.assertIn('Disk %s error' % machine.refused, machine.texts[-1])
                    self.assertEqual(machine.exchanges, pulled, 'обмен с диском после отказа')
                    self.assertTrue(machine.leave(), 'нет возврата в WC')
            self.assertGreater(pulled, 40)

    def test_loop_in_first_copy_again(self):
        """Обе копии FAT с повреждённым деревом, каждая — своим: и второй SPACE сразу видит круг в первой."""
        far = 131072
        volume = Volume(far + 100)
        volume.fast = True
        volume.folder(0, 4), volume.fat(4, 5, (0,)), volume.fat(4, 6, (1,))
        for slot in range(16):
            volume.put(4, slot, DELETED)
        volume.chain(5), volume.folder(0, far + 3, directory=5, name=b'NEXT       ')
        volume.chain(far + 3), volume.folder(0, far + 3, directory=far + 3, name=b'NEXT       ')
        volume.chain(6), volume.chain(9)
        for slot in (0, 1):
            volume.folder(slot, 9, directory=6, name=b'TWICE%d     ' % slot)
        machine = self.open(volume)
        for again in (False, True):
            count = machine.exchanges
            self.assertIn('Directory tree is damaged', self.press(machine, 'S'))
            # сверка копий, счёт занятых кластеров второй — и ни одного круга по каталогам (65536 чтений)
            self.assertLess(machine.exchanges - count, 3 * volume.fat_size + 100)
        self.same(machine, volume)

    def test_table_overflows_by_one(self):
        """Обрезать надо ровно столько файлов, сколько помещается в таблицу, и на один больше: для него — второй круг."""
        far = 131072                                        # начала файлов — во втором окне, общие кластеры — в первом
        for files, passes in ((255, 4), (256, 6)):
            with self.subTest(files):
                bad = Volume(far + 400, spc=8, fats=1)
                bad.fast = True
                bad.chain(2, 20, 21, 22)
                bad.file(0, far + 2, 3 * 4096, name=b'FIRST   DAT'), bad.chain(far + 2, 10, 11)
                want = bad.copy()
                for n in range(files):
                    directory, slot = (2, 20, 21, 22)[(n + 1) // 128], (n + 1) % 128
                    name, head = b'F%07dDAT' % n, far + 100 + n
                    bad.file(slot, head, 3 * 4096, directory=directory, name=name)
                    want.file(slot, head, 4096, directory=directory, name=name)
                    bad.chain(head, end=10), want.chain(head)
                machine = self.repaired(bad, want)
                found = re.findall(r'X-links +(\d+):', ''.join(machine.texts))
                self.assertEqual(sorted(set(found)), [str(n + 1) for n in range(passes)])

    def test_progress_of_old_records(self):
        """Целым файлам из старых записей нужен ещё один обход: проценты идут и на нём, а без него — не отстают."""
        class Watched(FastMachine):
            read_sectors, shown = 0, ()

            def exchange(self):
                self.read_sectors += int.from_bytes(self.cpu.memory[self.LTHL:self.LTHL + 4], 'little') >= volume.data
                super().exchange()

            def api(self):
                count = len(self.texts)
                super().api()
                self.shown += tuple((self.read_sectors, *found) for text in self.texts[count:]
                                    for found in re.findall(r'(Deep check|X-links +\d+): *(\d+)%', text))
        for old, ring in itertools.product((False, True), repeat=2):
            with self.subTest(old=old, ring=ring):
                volume = Volume(400, spc=8)
                volume.chain(*range(2, 66), end=0 if old else self.EOC)     # старое — в последнем кластере корня
                for sector in range(512):
                    volume.sector(volume.lba(2) + sector)[:] = DELETED * 16
                volume.file(15, 100, 123, directory=65, name=b'OLD     DAT'), volume.chain(100)
                volume.file(16, 101, 8192, name=b'ONE     DAT'), volume.chain(101, 102)
                volume.file(17, 103, 8192, name=b'TWO     DAT'), volume.chain(103, 102)
                if ring:                                    # кольца размыкаются отдельными обходами
                    volume.file(18, 110, 8192, name=b'RING    DAT'), volume.chain(110, 111, end=110)
                volume.fat(0, 0xAFFFFFF8, (1,))                 # копии FAT различаются
                machine = Watched(VolumeDisk(volume, **ChkdskOnIde.LBA), NEMO, image('DIDENEMO'), volume.start)
                self.assertTrue(machine.run(), 'зависание')
                walks = []                                  # обходы: у каждого проценты от 0 до 100
                for key in 'SE':
                    machine.shown = ()
                    self.press(machine, key)
                    for count, label, percent in machine.shown:
                        if not walks or walks[-1][0] != label or walks[-1][1][-1][1] == 100:
                            walks.append((label, []))
                        walks[-1][1].append((count, int(percent)))
                labels = [label for label, _ in walks]
                self.assertEqual(labels[:3], ['Deep check', 'Deep check', 'X-links  1'])
                for label, shown in walks:
                    counts, percents = zip(*shown)
                    self.assertEqual(list(percents), sorted(percents), label)
                    self.assertEqual((percents[0], percents[-1], percents.count(100)), (0, 100, 1), label)
                    self.assertLessEqual(max(b - a for a, b in zip(counts, counts[1:])), 128, label)
                    self.assertEqual(percents[-2], 99, label)       # к 100 — без скачка: засчитано всё
                    # и на всём пути доля растёт: на одном числе — не дольше обхода половины каталогов
                    for percent in set(percents):
                        at = [count for count, shown in zip(counts, percents) if shown == percent]
                        self.assertLessEqual(at[-1] - at[0], 256, (label, percent))

    def test_most_tables(self):
        """Таблиц читается не больше 65535 вместе с MBR. Том — в последней из них — чинится, а в следующей — нет."""
        for tables, yes in ((65534, True), (65535, False)):     # это — без MBR
            with self.subTest(tables=tables):
                start = 66000
                volume = Volume(start=start)
                volume.fast = True
                volume.fat(7, self.EOC)
                self.tables(volume, {0: [(0x0F, 20, volume.end - 20)],
                                     **{20 + n: [(5, n + 1, volume.end - 21 - n)] for n in range(tables - 1)},
                                     19 + tables: [(0x0C, start - 19 - tables, volume.end - start)]})
                self.allowed(volume, yes)
                reads = []
                with unittest.mock.patch.object(VolumeDisk, 'sector', autospec=True,
                                                side_effect=lambda disk, lba, inner=VolumeDisk.sector:
                                                (reads.append(lba), inner(disk, lba))[1]):
                    self.open(volume)
                self.assertEqual([lba for lba in reads if lba < start], [0, *range(20, 20 + 65534)])

    def test_ring_with_foreign_tail(self):
        """Цепочка файла замкнута, а первый лишний её кластер — чужой: ремонт его отрежет, и лишнего файл не получит."""
        for side in (0, 1):
            for wide in (False, True):                      # чужой кластер — в том же окне карты или в другом
                with self.subTest(side=side, wide=wide):
                    foreign = 200000 if wide else 9
                    bad = Volume(262155 if wide else 60)
                    bad.fast = True
                    bad.file(0, 3, 500, name=b'F       DAT'), bad.chain(3)
                    bad.file(1, foreign, 500, name=b'G       DAT'), bad.chain(foreign)
                    bad.file(2, 12, 900, name=b'H       DAT'), bad.chain(12, 13)
                    want = bad.copy()
                    # здесь обе ссылки — за концом файлов: после ремонта данные и размеры прежние
                    bad.fat(3, foreign, (side,)), bad.fat(foreign, foreign, (side,))
                    # а здесь файл F вырос бы на ничей кластер
                    bad.fat(3, 20, (1 - side,)), bad.fat(20, self.EOC, (1 - side,))
                    self.repaired(bad, want)

    def test_repair_checks_disk_twice(self):
        """Тот ли диск, ремонт сверяет в начале и перед первой записью, а перед остальными — уже нет."""
        for fats in (1, 2):
            with self.subTest(fats=fats):
                volume = Volume(fats=fats)
                volume.fat(0, 0x0FFFFF00, (0,))                     # записей больше одной: заголовок,
                volume.file(0, 3, 900), volume.chain(3)             #   размер,
                volume.put(2, 1, DELETED)
                volume.put(2, 2, lfn(1, True))                      #   имя
                volume.chain(7)                                     #   и потерянный кластер
                machine = self.open(volume)
                self.assertEqual(number(self.press(machine, 'S'), 'orphaned'), 1)
                before = len(machine.disk.addresses)
                self.press(machine, 'E')
                done = machine.disk.addresses[before:]
                self.assertGreater(machine.disk.written.count, 2)
                first = [op for op, _, _ in done].index(0x30)
                boots = [n for n, (op, lba, _) in enumerate(done) if op == 0x20 and lba == volume.start]
                self.assertEqual(boots, [0, first - 1])

    def test_progress_of_big_clusters(self):
        """Кластер каталога, каким бы он ни был: полоса не рисуется дважды, пока с диска ничего не прочитано."""
        for spc in (1, 4, 16, 64, 128):
            with self.subTest(spc=spc):
                volume = Volume(126, spc)
                volume.fast = True
                volume.chain(*range(2, 100))
                self.full(volume, *range(2, 99))
                machine = FastMachine(VolumeDisk(volume, **ChkdskOnIde.LBA), NEMO, image('DIDENEMO'), volume.start)
                shown, api = [], machine.api

                def watch():
                    count = len(machine.texts)
                    api()
                    for percent in re.findall(r'Deep check: *(\d+)%', ''.join(machine.texts[count:])):
                        shown.append((machine.exchanges, int(percent)))
                machine.api = watch
                self.assertTrue(machine.run(), 'зависание')
                self.press(machine, 'S')
                self.assertEqual((shown[0][1], shown[-1][1]), (0, 100))
                reads = [count for count, percent in shown[1:] if percent < 100]
                self.assertGreater(len(reads), 5 if spc < 8 else 50 * spc // 64)
                self.assertEqual(len(reads), len({*reads}), shown)

    def test_entries_behind_last_cluster(self):
        """Записей в последнем секторе FAT больше, чем кластеров: лишние не считаются и не меняются."""
        for clusters in (300, 131072 + 40):                 # 131112: сектор — уже во втором окне карты
            for keys in ('SE', 'E'):
                with self.subTest(clusters=clusters, keys=keys):
                    last = clusters + 1                     # номер последнего кластера: первый — 2
                    bad = Volume(clusters)
                    bad.fast = True
                    bad.file(0, 3, 900), bad.chain(3, last)
                    bad.fat(last + 1, self.EOC), bad.fat(last + 2, 5), bad.fat(last | 127, 0x0FFFFFFE)
                    whole = self.open(bad)
                    self.assertEqual(number(self.press(whole, 'S'), 'lost'), 0)
                    self.assertNotIn('ENTER', whole.texts[-1])
                    want = bad.copy()
                    bad.chain(last - 1)                     # потерянный кластер рядом: сектор будет записан
                    self.repaired(bad, want, keys)

    def test_emptied_file_is_not_cut(self):
        """Место обрезки записано в таблицу, а потом чужим оказался и первый кластер: файл пуст, лишнего прохода нет."""
        far = 131072
        for chain, other in itertools.product(((far, 7), (7, far)), (None, 0, 5)):
            with self.subTest(chain=chain, other=other):
                bad = Volume(far + 8, fats=1)
                bad.fast = True
                bad.file(2, chain[0], 800, name=b'KEEP    DAT'), bad.chain(*chain)
                want = bad.copy()
                bad.file(3, chain[0], 1600, name=b'EMPTY   DAT')
                want.file(3, 0, 0, name=b'EMPTY   DAT')
                if other is not None:                       # а SECOND обрезать надо, и только по таблице
                    for volume in (bad, want):
                        volume.file(other, far + 2, 1536, name=b'FIRST   DAT'), volume.chain(far + 2, 10, 11)
                    bad.file(other + 1, far + 1, 1536, name=b'SECOND  DAT'), bad.chain(far + 1, end=10)
                    want.file(other + 1, far + 1, 512, name=b'SECOND  DAT'), want.chain(far + 1)
                self.full(bad, 2), self.full(want, 2)       # свободная запись кончила бы каталог
                machine = self.repaired(bad, want)
                found = re.findall(r'X-links +(\d+):', ''.join(machine.texts))
                self.assertEqual(sorted(set(found)), [str(n + 1) for n in range(3 + (other is not None))])

    def test_same_refusal_at_every_space(self):
        """В одной из копий FAT каталогов слишком много: отказ тот же, сколько раз ни нажать Space."""
        for side, last in itertools.product((0, 1), (131071, 131072)):
            with self.subTest(side=side, last=last):
                volume = Volume(131080, spc=8)
                volume.fast = True
                volume.folder(0, 3), volume.chain(3, last)      # конец каталога — в первом окне карты или во втором
                volume.file(1, 3, 8192, name=b'BOTH    DAT')    # начало у файла то же, что у каталога
                self.full(volume, 2)
                volume.fat(2, 10, (side,)), volume.chain(*range(10, 74))
                for n in range(8192):                           # очередь каталогов — на 8191
                    volume.folder(n, 100 + n, directory=10, name=b'D%07d   ' % n), volume.chain(100 + n)
                self.refused_every_time(volume)
        for side in (0, 1):                                     # а здесь к каталогу 3 ещё и ведут два пути
            with self.subTest(side=side):
                volume = Volume(131080)
                volume.fast = True
                volume.folder(0, 3), volume.chain(3)
                volume.file(1, 4, 512, name=b'A       DAT'), volume.chain(4)
                volume.file(2, 5, 512 * 512, name=b'B       DAT'), volume.chain(*range(5, 517))
                volume.folder(0, 3, directory=4, name=b'AGAIN      '), volume.folder(1, 5, directory=4, name=b'WIDE       ')
                for n in range(8192):                           # последним из поместившихся обойдён каталог во втором окне
                    volume.folder(n, 131072 if n == 8190 else 600 + n, directory=5, name=b'D%07d   ' % n)
                self.full(volume, 2)                            # иначе корень кончился бы раньше кластера 4
                volume.fat(2, 4, (side,))
                self.refused_every_time(volume)

    def refused_every_time(self, volume):
        machine = self.open(volume)
        reports = [self.press(machine, 'S') for _ in range(3)]
        self.assertIn('Dir tree too large - check is incomplete', reports[0])
        self.assertNotIn('ENTER', reports[0])
        self.assertEqual(reports[1:], reports[:1] * 2)
    def test_half_written_sector(self):
        """Первый сектор копии записан не целиком: отметка в ней ещё стоит, и следующий ремонт это видит."""
        good = Volume(126)                          # вся FAT — в одном секторе
        good.file(0, 3, 5 * 512, name=b'ORDER   DAT'), good.chain(3, 4, 100, 101, 102)
        for old in (0, 1):
            # В одной копии нет кластера 4, а остальные идут в другом порядке. Посреди записи может
            # выйти копия с теми же кластерами, что и в целой, но в чужом порядке: выдаёт её отметка
            bad = good.copy()
            bad.chain(3, 100, 102, 101, copies=(old,)), bad.fat(4, 0, (old,))
            writes = self.repaired(bad, good).disk.written.count
            for stop, part in itertools.product(range(1, writes + 1), (*range(9), 12, 20, 256, 404, 408, 508)):
                with self.subTest(old=old, stop=stop, part=part):
                    machine = self.open(bad)
                    self.press(machine, 'S')
                    machine.disk.written.lose, machine.disk.written.part = stop, part
                    self.assertIn('Disk write error', self.press(machine, 'E'))
                    self.finished(bad, machine, good)

    def test_first_bar_goes_to_screen(self):
        """Полосу первого скана плагин пишет в память экрана сам — и страницу экрана подключает сам."""
        for height, width in ((25, 80), (30, 80), (36, 90)):
            with self.subTest(height=height):
                volume = Volume()
                machine = Machine(VolumeDisk(volume, **ChkdskOnIde.LBA), 0, image('DIDENEMO'), volume.start)
                machine.cpu.memory[0x600E] = height
                there = machine.window[3]               # эту страницу WC оставил в #C000; экран — #FE
                self.assertNotEqual(there, 0xFE)
                before = bytes(machine.cpu.memory[0xC000:0x10000])
                self.assertTrue(machine.run(), 'зависание')
                machine.map(3, there)                   # страницы — по местам, чтобы прочитать обе
                self.assertEqual(bytes(machine.cpu.memory[0xC000:0x10000]), before, 'полоса попала в чужую страницу')
                # окно 46x23 по центру, полоса — в 7-й строке от его угла и во 2-м столбце
                at = ((height - 23) // 2 + 7) * 256 + (width - 46) // 2 + 2
                line = bytes(machine.pages[0xFE][at:at + 41])
                self.assertEqual(line, b' ' * 5 + b'100% ' + bytes([0xDB]) * 25 + b' ' * 6)     # #DB — █

    def test_high_bits_of_first_cluster(self):
        """Номер кластера — 28 бит: лишние старшие в записи ремонт стирает, а цепочка остаётся файлу, как в WC."""
        for bits in (0x10000000, 0x20000000, 0x40000000, 0x80000000, 0xF0000000):
            for lost in (False, True):
                with self.subTest(hex(bits), lost=lost):
                    want = Volume()
                    want.file(0, 3, 750, name=b'LIVE    BIN'), want.chain(3, 4)
                    want.folder(1, 10), want.chain(10)
                    want.file(0, 11, 512, directory=10), want.chain(11)
                    want.file(2, 0, 0, name=b'EMPTY   TXT')
                    for cluster in (3, 4, 11):
                        want.sector(want.lba(cluster))[:] = bytes([cluster]) * 512
                    bad = want.copy()
                    bad.file(0, 3 | bits, 750, name=b'LIVE    BIN')
                    bad.folder(1, 10 | bits), bad.file(0, 11 | bits, 512, directory=10)
                    bad.file(2, bits, 0, name=b'EMPTY   TXT')
                    if lost:
                        bad.chain(9)
                    machine = self.open(bad)
                    self.assertEqual(number(machine.texts[-1], 'lost'), int(lost))
                    report = self.press(machine, 'S')
                    self.assertEqual(number(report, 'lost'), int(lost))
                    self.assertEqual((self.count(report, 'Bad-size'), self.count(report, 'Cross-linked')), (4, 0))
                    order = self.writes(machine)
                    self.press(machine, 'E')
                    self.same(machine, want)
                    records = {bad.lba(2), bad.lba(10)}         # в FAT пишется только потерянный кластер
                    self.assertEqual({lba for lba, _ in order} - records,
                                     {bad.start + bad.RESERVED + n * bad.fat_size for n in range(2)} if lost else set())
                    self.repaired(bad, want)

    def test_high_bits_and_shared_cluster(self):
        """Файл или каталог с лишними битами в номере — такой же владелец кластеров, как прочие."""
        want = Volume()
        want.folder(0, 5), want.chain(5)
        want.file(0, 0, 0, directory=5)
        bad = want.copy()                           # первый кластер каталога в цепочке файла: файл обрезан
        bad.folder(0, 0x40000005)
        bad.file(1, 3, 1000, name=b'A       DAT'), bad.chain(3, 5, copies=(0, 1)), bad.fat(5, self.EOC)
        want.file(1, 3, 512, name=b'A       DAT'), want.chain(3)
        self.repaired(bad, want)
        for whole in (0, 1):                        # целый файл сохраняет общий кластер, другой обрезан
            with self.subTest(whole=whole):
                want = Volume()
                sizes = [1024, 1536] if whole == 0 else [1536, 1024]
                bad = want.copy()
                bad.file(0, 0x10000003, sizes[0], name=b'A       DAT'), bad.chain(3, 5)
                bad.file(1, 4, sizes[1], name=b'B       DAT'), bad.chain(4, 5)
                want.file(whole, 3 + whole, 1024, name=b'%c       DAT' % (65 + whole)), want.chain(3 + whole, 5)
                want.file(1 - whole, 4 - whole, 512, name=b'%c       DAT' % (66 - whole)), want.chain(4 - whole)
                self.repaired(bad, want)

    def test_nothing_is_read_at_100_percent(self):
        """Пока на экране 100%, каталоги не читаются: у каждого их обхода своя строка прогресса."""
        class Watch(FastMachine):
            shown, seen = '', None

            def api(self):
                texts = len(self.texts)
                super().api()
                if len(self.texts) != texts:
                    self.shown = next((line.strip() for line in self.texts[-1].split('\r') if '%' in line), '')

            def exchange(self):
                lba = int.from_bytes(self.cpu.memory[self.LTHL:self.LTHL + 4], 'little')
                if self.cpu.pc == RDDSE and lba >= self.disk.payload.data and self.seen is not None:
                    self.seen.append(self.shown)
                super().exchange()

        size = 1024                                 # кластеров в корне; его последняя запись — файл
        for copies in ((), (0,), (1,)):             # в какой копии FAT испорчена цепочка файла
            with self.subTest(copies):
                want = Volume(2046)
                want.fast = True
                want.chain(*range(2, 2 + size))
                for cluster in range(2, 2 + size):
                    want.sector(want.lba(cluster))[:] = DELETED * 16
                want.file(size * 16 - 1, 1500, 700), want.chain(1500, 1501)
                bad = want.copy()
                bad.chain(1600)                     # потерянный кластер: ремонт нужен всегда
                bad.fat(1500, self.EOC, copies)
                machine = Watch(VolumeDisk(bad, **ChkdskOnIde.LBA), 0, image('DIDENEMO'), bad.start)
                self.assertTrue(machine.run(), 'зависание')
                for key in 'SE':
                    machine.seen = []
                    self.press(machine, key)
                    self.assertGreaterEqual(len(machine.seen), 2 * size)
                    self.assertEqual([text for text in machine.seen if '100%' in text], [])
                    names = {text[:11] for text in machine.seen}
                    self.assertIn('Check dirs:', names if copies or key == 'E' else names | {'Check dirs:'})
                self.assertIn('Volume report', machine.texts[-1])
                self.same(machine, want)

    def test_high_bits_do_not_choose_the_copy(self):
        """Лишние биты стоят в каталоге, общем для обеих копий FAT: на выбор копии они не влияют."""
        for bits in (0, 0x10000000):
            for side in (0, 1):
                # В одной копии FAT ошибок нет, в другой корень ведёт мимо кластера 9 — в
                # остаток каталога за концом списка, к старым записям
                with self.subTest('верная копия', bits=hex(bits), side=side):
                    want = Volume()
                    self.full(want, 2), want.chain(2, 9, 11)
                    want.file(0, 3, 997, directory=9, name=b'REAL    DAT'), want.chain(3, 4)
                    want.file(1, 0, 0, directory=9, name=b'EMPTY   TXT')
                    want.file(0, 3, 513, directory=11, name=b'OLD     DAT')
                    bad = want.copy()
                    bad.file(0, 3 | bits, 997, directory=9, name=b'REAL    DAT')
                    bad.file(1, bits, 0, directory=9, name=b'EMPTY   TXT')
                    bad.fat(2, 11, (side,))
                    self.repaired(bad, want)
                # В другой копии корень оборван, и потеряно только имя пустого файла
                with self.subTest('пустой файл', bits=hex(bits), side=side):
                    want = Volume()
                    self.full(want, 2), want.chain(2, 9)
                    want.file(0, 0, 0, directory=9, name=b'KEEP    TXT')
                    bad = want.copy()
                    bad.file(0, bits, 0, directory=9, name=b'KEEP    TXT')
                    bad.fat(2, self.EOC, (side,))
                    self.repaired(bad, want)
                # Ошибка в каждой копии: в копии side файл A вошёл в начало целого B, в другой обрезан C
                for first in (0, 1):
                    with self.subTest('ошибка в каждой', bits=hex(bits), side=side, first=first):
                        want = Volume()
                        want.file(first, 3, 830, name=b'A       BIN'), want.chain(3, 4)
                        want.file(1 - first, 5, 99, name=b'B       BIN'), want.chain(5)
                        want.file(2, 6, 900, name=b'C       BIN'), want.chain(6, 7)
                        bad = want.copy()
                        bad.file(1 - first, 5 | bits, 99, name=b'B       BIN')
                        bad.fat(3, 5, (side,)), bad.fat(6, self.EOC, (1 - side,))
                        want.file(2, 6, 512, name=b'C       BIN'), want.chain(6), want.fat(7, 0)
                        self.repaired(bad, want)

    def test_counting_does_not_follow_files(self):
        """Счётному обходу довольно размеров из каталога: цепочек файлов он не проходит ни при скане, ни после ремонта."""
        size, reads = 600, []
        for clusters in (0, size):                      # пустой файл и файл, чья цепочка прыгает по всей FAT
            volume = Volume(2046, fats=1)
            chain = [100 + 128 * (n % 14) + n // 14 for n in range(clusters)]
            volume.file(0, chain[0] if chain else 0, clusters * 512), volume.chain(*chain)
            volume.chain(1990)                          # потерянный кластер: ремонт нужен
            fat = range(volume.start + volume.RESERVED, volume.start + volume.RESERVED + volume.fat_size)
            machine, count = self.open(volume), []
            for keys in ('', 'S', 'E'):
                done = sum(count)
                self.press(machine, keys)
                self.assertEqual(number(machine.texts[-1], 'user files'), 1)
                count.append(sum(lba in fat for _, lba, _ in machine.disk.addresses) - done)
            reads.append(count)
        scan, check, repair = (b - a for a, b in zip(*reads))
        self.assertEqual(scan, 0)                       # до первого отчёта FAT читается только подряд
        for once in (check, repair):                    # SPACE и ремонт проходят цепочку по одному разу
            self.assertAlmostEqual(once, size, delta=16)

    def test_directory_with_two_errors_is_one(self):
        """Лишние биты в номере каталога и конец цепочки не EOC: в Bad-size каталог один, как и файл с двумя ошибками."""
        for bits, value, files in itertools.product((0, 0x20000000, 0xF0000000), (None, 0, 1, 0x0FFFFFF7), (0, 1, 32)):
            with self.subTest(bits=hex(bits), value=value, files=files):
                chain = (5, 7) if files > 16 else (5,)  # в кластере 16 записей
                want = Volume()
                want.folder(0, 5), want.chain(*chain)
                for n in range(files):
                    want.file(n % 16, 0, 0, directory=chain[n // 16], name=b'F%-10d' % n)
                want.folder(1, 9), want.chain(9)        # исправный сосед
                bad = want.copy()
                bad.folder(0, 5 | bits)
                if value is not None:
                    bad.fat(chain[-1], value)
                machine = self.open(bad)
                report = self.press(machine, 'S')
                if not bits and value is None:
                    self.assertNotIn('ENTER', report)
                    continue
                self.assertEqual(self.count(report, 'Bad-size'), 1)
                self.assertNotIn('ENTER', self.press(machine, 'ES'))
                self.same(machine, want)

    def test_root_end_after_high_bits(self):
        """У корня записи нет, и лишние биты в чужой записи к нему не относятся: испорченный конец его цепочки сосчитан."""
        want = Volume()
        for n in range(16):                             # каталог полон: последней разобрана запись с лишними битами
            want.file(n, 0, 0, name=b'F%-10d' % n)
        want.file(15, 5, 500, name=b'LAST       '), want.chain(5), want.chain(2)
        bad = want.copy()
        bad.file(15, 0xF0000005, 500, name=b'LAST       '), bad.fat(2, 1)
        machine = self.open(bad)
        self.assertEqual(self.count(self.press(machine, 'S'), 'Bad-size'), 2)
        self.press(machine, 'E')
        self.same(machine, want)

    def test_directory_cluster_counts_after_it_is_read(self):
        """Кластер каталога засчитан, когда он уже обработан: проценты не больше доли прочитанных кластеров."""
        class Watch(FastMachine):
            shown, seen = '', None

            def api(self):
                texts = len(self.texts)
                super().api()
                if len(self.texts) != texts:
                    self.shown = next((line.strip() for line in self.texts[-1].split('\r') if '%' in line), '')

            def exchange(self):
                lba = int.from_bytes(self.cpu.memory[self.LTHL:self.LTHL + 4], 'little')
                volume = self.disk.payload
                if self.cpu.pc == RDDSE and lba >= volume.data and self.seen is not None:
                    self.seen.append((self.shown, (lba - volume.data) // volume.spc))
                super().exchange()

        for spc, size in ((128, 1), (128, 3), (64, 4), (4, 40)):
            with self.subTest(spc=spc, size=size):
                want = Volume(400, spc=spc)
                want.fast = True
                want.chain(*range(2, 2 + size))
                for sector in range(size * spc):
                    want.sector(want.lba(2) + sector)[:] = DELETED * 16
                bad = want.copy()
                for sector in range(size * spc):        # имя без файла: ремонт пометит его удалённым
                    bad.put(2, sector * 16 + 5, lfn(1, True))
                bad.fat(300, self.EOC, (1,))            # копии FAT разные: имена ищут по каждой
                machine = Watch(VolumeDisk(bad, **ChkdskOnIde.LBA), 0, image('DIDENEMO'), bad.start)
                self.assertTrue(machine.run(), 'зависание')
                labels = set()
                for key in 'SE':
                    machine.seen = []
                    self.press(machine, key)
                    for text, cluster in machine.seen:
                        if text.startswith(('Check dirs:', 'Fix LFN:')):
                            labels.add(text[:8])
                            percent = int(re.search(r'(\d+)%', text)[1])
                            self.assertLessEqual(percent * size, 100 * cluster, text)
                            if spc == 128:          # такой кластер обновляет экран каждый раз
                                self.assertEqual(percent, 100 * cluster // size, text)
                self.assertEqual(labels, {'Check di', 'Fix LFN:'})
                self.assertNotIn('ENTER', self.press(machine, 'S'))
                self.assertEqual(machine.disk.sector(bad.start + bad.RESERVED), want.sector(want.start + want.RESERVED))

    def test_old_directory_shares_cluster(self):
        """Старая запись каталога на чужом продолжении корня ведёт на кластер файла: спор, как и у старого файла."""
        for worse in (0, 1):
            for kind in ('file', 'folder', 'nested'):
                with self.subTest(worse=worse, kind=kind):
                    good = Volume()
                    good.file(0, 3, 111, name=b'LIVE    DAT'), good.chain(3, 5)     # лишний хвост — в обеих
                    good.chain(2, 8), self.full(good, 2)
                    good.folder(0, 5, directory=8, name=b'KEEP       ')
                    good.file(1, 0, 0, directory=8, name=b'FLAG    TXT')
                    good.file(0, 10, 200, directory=9, name=b'NEW     DAT')
                    if kind == 'file':
                        good.file(1, 5, 222, directory=9, name=b'PAST    BIN')
                    elif kind == 'folder':
                        good.folder(1, 5, directory=9, name=b'PAST       ')
                    else:
                        good.folder(1, 15, directory=9, name=b'OLD        '), good.chain(15)
                        good.folder(0, 5, directory=15, name=b'PAST       ')
                    bad = good.copy()
                    bad.fat(2, 9, (worse,)), bad.chain(10, copies=(worse,))
                    want = good.copy()
                    want.chain(3), want.fat(15, 0)
                    self.repaired(bad, want)

    def test_live_directory_shares_cluster(self):
        """С файлом спорит обычный каталог или сам корень, а не старая запись: новые файлы — по-прежнему данные."""
        for worse in (0, 1):
            for kind in ('folder', 'root'):
                with self.subTest(worse=worse, kind=kind):
                    good = Volume()
                    good.file(0, 3, 111, name=b'LIVE    DAT')
                    if kind == 'folder':
                        good.folder(1, 20), good.chain(20, 21), self.full(good, 20)
                        good.file(0, 6, 512, directory=21, name=b'DEEP    DAT'), good.chain(6)
                    else:
                        good.chain(2, 21), self.full(good, 21)
                    last = 2 if kind == 'folder' else 21
                    good.chain(last, 9), self.full(good, 2)
                    good.file(0, 10, 200, directory=9, name=b'NEW     DAT'), good.chain(10)
                    good.chain(3)
                    bad = good.copy()
                    bad.fat(3, 21)                          # лишняя ссылка на продолжение каталога
                    bad.fat(9, 0)                           # конец корня не отмечен занятым ни в одной копии
                    bad.fat(last, self.EOC, (worse,)), bad.fat(10, 0, (worse,))
                    self.repaired(bad, good)


    def test_service_of_neogs_works_with_card(self):
        """Обмен драйвера повторён настоящей службой: карта получает те же секторы и отдаёт те же данные."""
        for sdhc, start in ((True, 0x01020304), (True, 17), (False, 0x00010203), (False, 17)):
            with self.subTest(sdhc=sdhc, start=hex(start)):
                volume = Volume(start=start)                    # в большом номере все байты разные
                volume.file(0, 3, 700), volume.chain(3, 4), volume.chain(7)
                sectors = {lba: bytes(volume.sectors.get(lba, bytes(512))) for lba in range(start, start + 500)}
                sectors[0] = bytes(volume.sectors.get(0, bytes(512)))
                machine = NeoGS(volume, sdhc)
                self.assertTrue(machine.run(), 'зависание')
                self.press(machine, 'SE')
                # какой адрес нужен карте, служба узнаёт сама — командой #20, как и у драйвера
                service = NeoGSService(machine.service[4:], sdhc, sectors)
                self.assertEqual(service.command(NeoGS.INIT), b'\0')
                want = []
                for op, data in machine.packets:
                    number = int.from_bytes(data[1:5], 'little')
                    want.append((17 if op == NeoGS.READ else 24, number))
                    reply = service.command(op, data)
                    self.assertEqual(reply, sectors[number] if op == NeoGS.READ else b'')
                self.assertEqual(service.log, want)
                self.assertEqual((service.lost, service.early), (0, 0))
                self.assertEqual({command for command, _ in want}, {17, 24})
                for lba, sector in machine.disk.written.items():
                    self.assertEqual(sectors[lba], bytes(sector))
        for sdhc in (True, False):                              # карта не отвечает
            service = NeoGSService(machine.service[4:], sdhc, {}, card=False)
            self.assertEqual(service.command(NeoGS.INIT), b'\1')

    def test_dots_without_directory_bit(self):
        """У «.» или «..» пропал признак каталога: это не пустой файл, номер кластера в ней верен. А файл — файл."""
        for name, head in ((b'.          ', 6), (b'..         ', 5)):
            for attr in (0x00, 0x20, 0x10):
                with self.subTest(name=name, attr=attr):
                    good = Volume()
                    good.folder(0, 5), good.chain(5), good.folder(0, 6, directory=5), good.chain(6)
                    good.file(0, 6, 0, directory=6, name=b'.          ', attribute=0x10)
                    good.file(1, 5, 0, directory=6, name=b'..         ', attribute=0x10)
                    good.file(head == 5, head, 0, directory=6, name=name, attribute=attr)
                    good.file(2, 7, 100, directory=6), good.chain(7)
                    bad = good.copy()
                    bad.chain(10)                               # потерянный кластер
                    machine = self.open(bad)
                    report = self.press(machine, 'S')
                    self.assertEqual((number(report, 'user files'), number(report, 'directories')),
                                     (1 if attr & 0x10 else 2, 2))      # записано, что файл, — файлом и считается
                    self.assertEqual((self.count(report, 'Cross-linked'), self.count(report, 'Bad-size')), (0, 0))
                    self.press(machine, 'E')
                    self.same(machine, good)
            with self.subTest(name=name, size=700):             # размер не 0: файл с таким именем, и данные его
                good = Volume()
                good.file(0, 3, 700, name=name), good.chain(3, 4)
                bad = good.copy()
                bad.chain(10)
                machine = self.open(bad)
                self.assertEqual(number(self.press(machine, 'S'), 'user files'), 1)
                self.press(machine, 'E')
                self.same(machine, good)

    def test_dot_file_keeps_numbers_of_files(self):
        """Ремонт обнуляет файл с именем «.», занявший корень: номера файлов за ним в новых обходах прежние."""
        for clusters in (400, 262160):                          # всё в одном окне и в разных
            far = clusters > 400
            for name in (b'.          ', b'..         ', b'X          '):
                with self.subTest(clusters=clusters, name=name):
                    bad = Volume(clusters)
                    a, b, end = (5, 131080, 262150) if far else (5, 8, 10)
                    bad.file(0, 2, 100, name=name)
                    bad.file(1, a, 111, name=b'BAD     DAT')
                    bad.file(2, b, 733, name=b'KEEP    DAT')
                    bad.chain(b, end), bad.fat(a, end)
                    good = bad.copy()
                    good.file(0, 0, 0, name=name)
                    good.chain(a)
                    machine = self.open(bad)
                    self.press(machine, 'S')
                    self.press(machine, 'E')
                    self.same(machine, good)

    def test_dot_file_before_cut_of_tail(self):
        """То же, а за ним — слишком длинный размер, целый файл и файл с лишней ссылкой на него."""
        for name in (b'.          ', b'..         ', b'X          '):
            with self.subTest(name=name):
                bad = Volume(48)
                bad.file(0, 2, 1, name=name)
                bad.file(1, 5, 800, name=b'SHORT   DAT'), bad.chain(5)
                bad.file(2, 4, 91, name=b'GOOD    DAT')
                bad.file(3, 3, 512, name=b'LINK    DAT'), bad.chain(3, 4)
                good = bad.copy()
                good.file(0, 0, 0, name=name)
                good.file(1, 5, 512, name=b'SHORT   DAT')
                good.chain(3)
                machine = self.open(bad)
                self.press(machine, 'S')
                self.press(machine, 'E')
                self.same(machine, good)

    def test_exit_code_after_repair(self):
        """A при выходе: 3 — ремонт писал на диск, и WC перечитает панели; 0 — диск прежний."""
        bad = Volume()
        bad.file(0, 3, 900), bad.chain(3), bad.chain(7)

        def leave(machine):
            self.assertTrue(machine.close(), 'нет выхода в WC')
            self.assertEqual(machine.cpu.ix, PANEL)
            return machine.cpu.a

        self.assertEqual(leave(self.open(bad)), 0)              # только первый экран
        machine = self.open(bad)
        self.press(machine, 'S')
        self.assertEqual((leave(machine), machine.disk.written), (0, {}))
        machine = self.open(bad)
        self.press(machine, 'S'), self.press(machine, 'E')
        self.assertTrue(machine.disk.written)
        self.press(machine, 'S')                                # проверка после ремонта кода не меняет
        self.assertEqual(leave(machine), 3)
        again = Machine(VolumeDisk(Volume(), **ChkdskOnIde.LBA), NEMO, image('DIDENEMO'), 17)
        again.reuse(machine)                                    # плагин остался в памяти, а запуск новый
        self.assertTrue(again.run(), 'зависание')
        self.assertEqual(leave(again), 0)

    def test_root_after_doubtful_directory(self):
        """Последним обойдён каталог из старой записи; в следующем обходе корень и его каталоги — обычные."""
        for old in (False, True):
            with self.subTest(old=old):
                good = Volume()
                good.chain(2, 9)
                good.folder(0, 5), good.chain(5)
                good.file(1, 10, 512), good.chain(10)
                self.full(good, 2)
                good.folder(0, 12, directory=9, name=b'PAST       ')
                good.chain(12)
                bad = good.copy()
                if not old:
                    bad.fat(12, 0, (1,))
                bad.file(1, 10, 1024), bad.fat(10, 5)       # файл вошёл на начало каталога и уступит его
                bad.fat(9, 0)
                self.repaired(bad, good)

    def test_old_directory_on_live_file(self):
        """Старая запись каталога в свободном кластере ведёт на файл, где лежат записи: файл — не каталог."""
        for records in (1, 2, 5, 15):
            for size in (0, 123):
                with self.subTest(records=records, size=size):
                    good = Volume()
                    good.file(0, 3, 512, name=b'REAL    BIN')
                    good.chain(3)
                    self.full(good, 2)
                    good.folder(0, 3, directory=9, name=b'OLD        ')
                    for n in range(records):
                        good.file(n, 10 + n if size else 0, size, directory=3, name=b'TEMP%02d  DAT' % n)
                    if records < 15:
                        good.put(3, records, lfn(1, True))
                    self.both(good, [(2, 9)])

    def test_old_directory_of_old_directories(self):
        """То же через ступень: старый каталог в свободном кластере ведёт на другой, а тот — на файл."""
        good = Volume()
        good.file(0, 3, 512, name=b'REAL    BIN')
        good.chain(3)
        self.full(good, 2)
        good.folder(0, 12, directory=9, name=b'OLD        ')
        good.folder(0, 3, directory=12, name=b'OLDER      ')
        for n in range(8):
            good.file(n, 0, 0, directory=3, name=b'TEMP%02d  DAT' % n)
            good.file(1 + n, 0, 0, directory=12, name=b'GONE%02d  DAT' % n)
        self.both(good, [(2, 9)])
        self.both(good, [(2, 9), (12, self.EOC)])
        self.both(good, [(2, 9), (12, self.EOC)], [(3, 0)])
        good.put(12, 0, DELETED)
        self.both(good, [(2, 9)], [(3, 0)])

    def test_old_records_of_wrong_length(self):
        """Старые записи в свободном кластере: их цепочки кончаются маркером, но длина не та."""
        for end in (self.EOC, 1):
            with self.subTest(end=end):
                good = Volume()
                good.file(0, 3, 2100, name=b'KEEP    DAT')
                good.chain(3, 4, 5, 6, 7)
                self.full(good, 2)
                for n in range(2):
                    good.file(n, 4 + 2 * n, 123, directory=9, name=b'OLD%d    DAT' % n)
                self.both(good, [(2, 9), (3, self.EOC), (5, end)])

    def test_old_empty_records(self):
        """Пустые файлы из старого кластера не перевешивают данных настоящего файла."""
        for records in (1, 2, 14):
            for size in (700, 1024):
                with self.subTest(records=records, size=size):
                    good = Volume()
                    good.file(0, 3, size, name=b'KEEP    DAT')
                    good.chain(3, 4)
                    self.full(good, 2)
                    for n in range(records):
                        good.file(n, 0, 0, directory=9, name=b'OLD%02d   TXT' % n)
                    for end in (self.EOC, 0):               # 0 — кластер свободен в обеих копиях: записи старые
                        self.both(good, [(2, 9), (9, end), (3, self.EOC)])
                        self.both(good, [(2, 9), (9, end), (4, 0)])

    def test_replaced_tail_and_empty_records(self):
        """Хвост файла подменён, а пустых файлов видно больше: данные важнее."""
        good = Volume()
        good.file(0, 3, 700, name=b'KEEP    DAT')
        good.chain(3, 4)
        self.full(good, 2)
        for n in range(3):
            good.file(n, 0, 0, directory=9, name=b'OLD%d    TXT' % n)
        self.both(good, [(2, 9), (9, self.EOC), (3, 5), (5, 6), (6, self.EOC)], [(20, self.EOC)])

    def test_wrong_copy_with_more_empty_records(self):
        """Данных поровну, а в испорченной копии видно больше пустых файлов: она всё равно хуже."""
        good = Volume()
        good.file(0, 3, 700, name=b'KEEP    DAT')
        good.chain(3, 4)
        self.full(good, 2)
        for n in range(3):
            good.file(n, 0, 0, directory=9, name=b'OLD%d    TXT' % n)
        more = [(2, 9), (9, self.EOC)]
        self.both(good, more + [(4, 3)])                    # файл замкнут
        self.both(good, more + [(3, 5), (5, self.EOC)])     # хвост файла подменён, настоящий потерян

    def test_file_behind_two_cut_ends(self):
        """Каталог из трёх кластеров: в одной копии виден только первый, в другой нет маркеров конца."""
        good = Volume()
        self.full(good, 2)
        good.chain(2, 9, 10)
        for n in range(3):
            good.file(n, 0, 0, directory=9, name=b'READY%d  OK ' % n)
        self.full(good, 9)
        good.file(0, 11, 45, directory=10, name=b'LOG     BIN')
        good.chain(11)
        self.both(good, [(2, self.EOC)], [(10, 0), (11, 0)])

    def test_directory_beyond_broken_root(self):
        """Корень оборван в обеих копиях: подкаталог без маркера конца за обрывом — не лишняя ошибка."""
        good = Volume()
        good.chain(2, 9)
        self.full(good, 2)
        good.folder(0, 12, directory=9)
        good.file(1, 0, 0, directory=9, name=b'READY   OK ')
        good.chain(12)
        self.both(good, [(2, 0), (9, 0), (12, 0)], [(9, 0), (12, 0)])

    def test_old_record_of_dropped_cluster(self):
        """Ссылка корня увела в свободный кластер, и старая запись там указывает на выпавший кластер корня."""
        for size in (300, 512, 1168):
            for first in (99, 20):
                with self.subTest(size=size, first=first):
                    good = Volume()
                    good.chain(2, 99)
                    good.file(0, 3, 700, name=b'KEEP    DAT')
                    good.chain(3, 4)
                    self.full(good, 2, 99)
                    good.file(0, first, size, directory=60, name=b'OLD     DAT')
                    self.full(good, 60)
                    self.both(good, [(2, 60)])
                    self.both(good, [(2, 60)], [(20, self.EOC)])

    def test_listing_inside_live_file(self):
        """Внутри файла — образ каталога, и одна копия FAT ведёт корень в него: записи там — не файлы."""
        for lost, start in ((0, 30), (1, 30), (0, 40)):     # свободны в обеих копиях; выпавшие кластеры корня
                for chain in ((3,), (4, 3, 5)):
                    with self.subTest(lost=lost, start=start, chain=chain):
                        good = Volume()
                        good.chain(2, 40, 41, 42)
                        self.full(good, 2, 40, 41, 42)
                        good.file(0, chain[0], len(chain) * 512, directory=40, name=b'IMAGE   BIN')
                        good.chain(*chain)
                        if start == 30:
                            for n in range(9):
                                good.file(n, start + n, 400, directory=3, name=b'OLD%d    DAT' % n)
                        else:
                            good.file(0, 40, 2000, directory=3, name=b'OLD     DAT')
                        self.full(good, 3)
                        self.both(good, [(2, 3)], [(20 + n, self.EOC) for n in range(lost)])

    def test_directory_cut_or_end_mark_lost(self):
        """В одной копии каталог обрезан, в другой у него нет маркера конца: файлы за местом обрыва целы."""
        for files in range(1, 6):
            with self.subTest(files=files):
                good = Volume()
                good.chain(2, 9)
                self.full(good, 2, 9)
                for n in range(files):
                    good.file(n, 20 + 3 * n, 1100, directory=9, name=b'LATE%d   DAT' % n)
                    good.chain(20 + 3 * n, 21 + 3 * n, 22 + 3 * n)
                self.full(good, 2, 9)
                self.both(good, [(2, self.EOC)], [(9, 0)])
                self.both(good, [(2, self.EOC)], [(9, 0), (22, 0)])

    def test_file_in_directory_without_mark(self):
        """Подкаталог помечен свободным в обеих копиях, а в одной ещё и не виден: его файл цел."""
        good = Volume()
        good.chain(2, 9)
        self.full(good, 2)
        good.folder(0, 12, directory=9)
        good.chain(12)
        good.file(0, 11, 45, directory=12, name=b'LOG     BIN')
        good.chain(11)
        self.both(good, [(2, self.EOC), (12, 0)], [(12, 0)])

    def test_empty_files_or_broken_file(self):
        """То же, а за обрывом каталога есть ещё файл, чей кластер свободен в обеих копиях."""
        good = Volume()
        good.chain(2, 9)
        self.full(good, 2)
        for n in range(3):
            good.file(n, 0, 0, directory=9, name=b'READY%d  OK ' % n)
        good.file(3, 11, 45, directory=9, name=b'LOG     BIN')
        good.chain(11)
        self.both(good, [(2, self.EOC), (11, 0)], [(11, 0)])

    def test_directory_end_counts_once_in_windows(self):
        """Каталог без маркера конца на томе в три окна — одна ошибка."""
        for clusters in (400, 262160):
            for tail in (5, clusters):
                with self.subTest(clusters=clusters, tail=tail):
                    volume = Volume(clusters, spc=8, fats=1)
                    volume.fast = True
                    volume.chain(2, tail, end=0)
                    volume.folder(0, 7)
                    volume.chain(7, end=1)
                    machine = self.open(volume)
                    self.assertEqual(self.count(self.press(machine, 'S'), 'Bad-size'), 2)

    def test_empty_files_or_end_mark(self):
        """В одной копии каталог с пустыми файлами отрезан, в другой у файла нет маркера конца."""
        good = Volume()
        good.file(0, 3, 700, name=b'KEEP    DAT')
        good.chain(3, 4)
        self.full(good, 2)
        good.chain(2, 9)
        for n in range(3):
            good.file(n, 0, 0, directory=9, name=b'READY%d  OK ' % n)
        self.both(good, [(2, self.EOC)], [(4, 0)])

    def test_first_letter_05(self):
        """Первая буква имени #05 вместо #E5: это обычная запись файла."""
        for first in (b'\x05', b'X'):
            with self.subTest(first=first):
                good = Volume()
                self.full(good, 2)
                good.chain(2, 9)
                good.file(0, 0, 0, directory=9, name=first + b'\xAE\xAB\xAE\xA4   TXT')
                self.both(good, [(2, self.EOC), (9, 0)], [(12, self.EOC)])

    def test_lost_chain_without_end_mark(self):
        """Потерянная цепочка без маркера конца — не довод за копию, где она приросла к файлу."""
        for end in (1, 5, 0x0FFFFFF6, 0x0F00FFFF, 0x0FFF00FF, 0x00FFFFFF):
            with self.subTest(end=end):
                good = Volume()
                good.file(0, 3, 700)
                good.chain(3, 4)
                for worse in (0, 1):
                    bad = good.copy()
                    bad.fat(5, end, (1 - worse,))
                    bad.chain(3, 5, copies=(worse,))
                    bad.chain(4, 6, end=4, copies=(worse,))
                    self.repaired(bad, good)

    def test_old_record_is_not_a_file(self):
        """Старая запись о пустом файле в свободном кластере — не лишний файл в пользу копии."""
        for old in (1, 0):
            with self.subTest(old=old):
                good = Volume()
                good.file(0, 3, 700, name=b'KEEP    DAT')
                good.chain(3, 4)
                self.full(good, 2)
                for n in range(old):
                    good.file(n, 0, 0, directory=9, name=b'OLD%d    TXT' % n)
                for worse in (0, 1):
                    bad = good.copy()
                    bad.fat(2, 0, (1 - worse,))
                    bad.fat(0, 0, (worse,))
                    bad.fat(2, 9, (worse,)), bad.fat(3, 5, (worse,))
                    bad.fat(4, 0, (worse,)), bad.fat(5, self.EOC, (worse,))
                    self.repaired(bad, good)

    def test_outdated_mirror(self):
        """Вторая FAT не обновлялась: сама по себе она верна, но новых файлов в ней нет. Берётся новая."""
        good = Volume()
        good.file(0, 3, 700, name=b'EARLY   DAT')
        good.chain(3, 4)
        self.full(good, 2)
        good.chain(2, 9)
        for n in range(3):
            good.chain(20 + 3 * n, 21 + 3 * n, 22 + 3 * n)
            good.file(n, 20 + 3 * n, 1500, directory=9, name=b'LATE%d   DAT' % n)
        early = [(2, self.EOC), (9, 0)] + [(c, 0) for c in range(20, 29)]
        self.both(good, early)
        self.both(good, early, [(22, 0)])
        self.both(good, early, [(25, 1), (28, 0)])
        self.both(good, early, [(9, 0)])
        good.folder(3, 40, directory=9)                     # и новый подкаталог
        good.file(0, 41, 600, directory=40, name=b'INNER   DAT')
        good.chain(40), good.chain(41, 42)
        self.both(good, early + [(40, 0), (41, 0), (42, 0)], [(9, 0)])

    def test_numbers_of_damaged_tree(self):
        """К каталогу ведут два пути: сколько в дереве файлов и каталогов, не сосчитать — в отчёте «?»."""
        for second in (None, 2, 4):
            with self.subTest(second=second):
                volume = Volume(40, spc=2, fats=1)
                volume.folder(0, 4)
                volume.chain(4)
                volume.file(0, 6, 1024, directory=4)
                volume.chain(6)
                if second:
                    volume.folder(1, 4, directory=second, name=b'AGAIN      ')
                machine = self.open(volume)
                for keys in ('', 'S'):
                    report = self.press(machine, keys)
                    if second and (keys or second == 4):    # два пути видны только при глубокой проверке
                        self.assertRegex(report, r' \? KB in +\? directories')
                        self.assertRegex(report, r' \? KB in +\? user files')
                        self.assertRegex(report, r' \? lost')
                        self.assertRegex(report, r' \? orphaned')
                        self.assertIn('Directory tree is damaged', report)
                        self.assertNotIn('ENTER', report)
                    elif not second:
                        self.assertEqual(number(report, 'KB in +1 directories'), 2)
                        self.assertEqual(number(report, 'KB in +1 user files'), 1)
                    self.assertEqual(number(report, 'KB available'), (40 - 3) * 1)
                self.same(machine, volume)

    def test_directories_of_damaged_tree_count_once(self):
        """Дерево негодно, а копии FAT различаются: каталоги — не общие кластеры."""
        for broken in (False, True):
            for differ in (False, True):
                with self.subTest(broken=broken, differ=differ):
                    volume = Volume(400, spc=2)
                    volume.chain(2, 3, end=2 if broken else self.EOC)
                    volume.file(0, 5, 700)
                    volume.chain(5)
                    if differ:
                        volume.chain(30, copies=(1,))
                    machine = self.open(volume)
                    report = self.press(machine, 'S')
                    self.assertEqual(self.count(report, 'Cross-linked'), 0)
                    self.assertEqual('Directory tree is damaged' in report, broken)
                    self.same(machine, volume)
        for differ in (False, True):                # два пути: сколько там ошибок, не сосчитать
            with self.subTest('два пути', differ=differ):
                volume = Volume(400, spc=2)
                volume.folder(0, 20), volume.folder(1, 20, name=b'ALSO       '), volume.chain(20)
                if differ:
                    volume.chain(30, copies=(1,))
                report = self.press(self.open(volume), 'S')
                self.assertIn('Directory tree is damaged', report)
                self.assertRegex(report, r'Cross-linked: +\?  Bad-size: +\?')
                self.assertRegex(report, r' \? +orphaned')

    def test_new_files_outweigh_other_damage(self):
        """Вторую FAT не обновляли, а в первой повреждены новое продолжение каталога и файл: новые файлы остаются."""
        for case in ('хвост', 'общий кластер'):
            for new in (0, 1):
                with self.subTest(case, new=new):
                    good = Volume()
                    good.file(0, 3, 1024), good.chain(3, 4)
                    good.file(1, 6, 512, name=b'SECOND  DAT'), good.chain(6)
                    self.full(good, 2)
                    good.file(0, 10, 1024, directory=9, name=b'NEW     DAT')
                    good.chain(2, 9), good.chain(10, 11)
                    bad = good.copy()
                    for cluster in (9, 10, 11):
                        bad.fat(cluster, 0, (1 - new,))
                    bad.fat(2, self.EOC, (1 - new,))
                    bad.fat(9, 0, (new,))                       # маркер конца каталога
                    if case == 'хвост':                         # размер — по цепочке
                        bad.fat(4, 12, (new,))
                        good.chain(3, 4, 12), good.file(0, 3, 1536)
                    else:
                        bad.fat(6, 4, (new,))
                    self.repaired(bad, good)

    def test_long_chain_without_end_mark(self):
        """Метка конца стёрта в обеих копиях, цепочка — короче в одной: последний кластер — тоже данные."""
        for worse in (0, 1):
            with self.subTest(worse=worse):
                good = Volume()
                good.file(0, 3, 1536), good.chain(3, 4, 5)
                good.file(1, 6, 512, name=b'SECOND  DAT'), good.chain(6)
                bad = good.copy()
                bad.fat(5, 0), bad.fat(4, self.EOC, (worse,))
                bad.chain(6, 7, copies=(1 - worse,))            # лишний хвост: размер — по цепочке
                good.chain(6, 7), good.file(1, 6, 1024, name=b'SECOND  DAT')
                self.repaired(bad, good)

    def test_old_files_or_tail_of_directory(self):
        """Каталог ушёл на свободный кластер со старой записью целого файла: своё продолжение длиннее."""
        for worse in (0, 1):
            with self.subTest(worse=worse):
                good = Volume()
                good.file(0, 3, 512), good.chain(3)
                good.chain(2, 20, 21, 22, 23), self.full(good, 2, 20, 21, 22)
                good.file(0, 0, 0, directory=23, name=b'LAST    DAT')
                good.file(0, 10, 1024, directory=9, name=b'OLD     DAT')
                bad = good.copy()
                bad.chain(10, 11)                               # потерянная цепочка — в обеих
                bad.fat(2, 9, (worse,))
                self.repaired(bad, good)

    def test_directory_cluster_marked_free(self):
        """Единственный кластер каталога свободен в обеих копиях, но его назвала запись: файлы в нём настоящие."""
        for worse in (0, 1):
            with self.subTest(worse=worse):
                good = Volume()
                good.folder(0, 20), good.chain(20)
                good.file(0, 10, 1536, directory=20), good.chain(10, 11, 12)
                good.file(1, 6, 512, name=b'SECOND  DAT'), good.chain(6)
                bad = good.copy()
                bad.fat(20, 0), bad.fat(10, self.EOC, (worse,))
                bad.chain(6, 7, copies=(1 - worse,))            # лишний хвост: размер — по цепочке
                good.chain(6, 7), good.file(1, 6, 1024, name=b'SECOND  DAT')
                self.repaired(bad, good)

    def test_old_record_shares_cluster(self):
        """Старая запись на чужом продолжении каталога делит кластер с файлом: это ошибка, как и лишний хвост."""
        for worse in (0, 1):
            with self.subTest(worse=worse):
                good = Volume()
                good.file(0, 3, 1024), good.chain(3, 4)
                good.file(1, 6, 512, name=b'SECOND  DAT'), good.chain(6)
                self.full(good, 2)
                good.file(0, 3, 1024, directory=9, name=b'OLD     DAT')
                bad = good.copy()
                bad.fat(2, 9, (worse,))
                bad.chain(6, 7, copies=(1 - worse,))            # лишний хвост: размер — по цепочке
                good.chain(6, 7), good.file(1, 6, 1024, name=b'SECOND  DAT')
                self.repaired(bad, good)

    def test_two_end_marks_or_long_chain(self):
        """В одной копии стёрты метки конца двух файлов, в другой у файла лишний хвост: первая даёт все размеры."""
        for worse in (0, 1):
            with self.subTest(worse=worse):
                good = Volume()
                for slot, (cluster, size) in enumerate(((3, 1024), (6, 700), (10, 512))):
                    good.file(slot, cluster, size, name=b'FILE%d   DAT' % slot)
                    good.chain(*range(cluster, cluster + -(-size // 512)))
                bad = good.copy()
                bad.fat(4, 0, (1 - worse,)), bad.fat(7, 0, (1 - worse,))
                bad.chain(10, 11, copies=(worse,))
                self.repaired(bad, good)

    def test_dead_record_in_tail_of_directory(self):
        """Первый кластер файла свободен в обеих копиях: это не довод против копии, где каталог цел."""
        for worse in (0, 1):
            with self.subTest(worse=worse):
                good = Volume()
                good.file(0, 3, 700), good.chain(3, 4), good.chain(2, 9), self.full(good, 2)
                good.file(0, 0, 0, directory=9)
                bad = good.copy()                       # от файла остаётся первый кластер
                good.file(1, 10, 512, directory=9, name=b'DEAD    DAT'), good.chain(10)
                bad.file(1, 10, 700, directory=9, name=b'DEAD    DAT')
                bad.fat(2, self.EOC, (worse,))          # продолжение каталога потеряно
                self.repaired(bad, good)

    def test_shared_cluster_is_an_error(self):
        """Данных поровну: копия с одним повреждённым файлом лучше копии с двумя, у одного — общий кластер."""
        for worse in (0, 1):
            with self.subTest(worse=worse):
                volume = Volume()
                volume.file(0, 3, 1536), volume.chain(3, 4, 5)
                volume.file(1, 6, 1024, name=b'SECOND  DAT'), volume.chain(6, 7)
                volume.file(2, 10, 512, name=b'THIRD   DAT'), volume.chain(10)
                volume.fat(4, self.EOC, (1 - worse,))   # короче стал первый
                volume.fat(6, 5, (worse,)), volume.chain(10, 11, copies=(worse,))
                want = volume.copy()
                want.file(0, 3, 1024), want.chain(3, 4), want.fat(5, 0)
                want.chain(6, 7), want.chain(10), want.fat(11, 0)
                self.repaired(volume, want)
            with self.subTest('против потерянного каталога', worse=worse):
                volume = Volume()
                self.full(volume, 2)
                volume.chain(2, 9)
                volume.file(0, 3, 1536), volume.chain(3, 4, 5)
                volume.file(1, 6, 1024, name=b'SECOND  DAT'), volume.chain(6, 7)
                volume.file(2, 10, 512, name=b'THIRD   DAT'), volume.fat(10, 11)    # и так в обеих копиях
                volume.file(0, 12, 500, directory=9, name=b'LOG     DAT'), volume.chain(12)
                self.full(volume, 9)
                want = volume.copy()
                volume.fat(6, 5, (worse,)), volume.fat(2, self.EOC, (1 - worse,))
                want.file(2, 10, 1024, name=b'THIRD   DAT'), want.chain(10, 11)
                want.chain(2), want.fat(9, 0), want.fat(12, 0)
                self.repaired(volume, want)

    def test_long_ring_is_not_walked_many_times(self):
        """Кольцо длиннее 65536 кластеров на большом томе: найдено за два оборота, а не за весь том."""
        volume = Volume(524286, fats=1)
        volume.fast = True
        ring = range(3, 66003)
        volume.chain(*ring, end=3)
        volume.file(0, 3, len(ring) * 512)
        machine = self.open(volume)
        reads = []
        inner = machine.disk.sector
        machine.disk.sector = lambda lba: (reads.append(lba), inner(lba))[1]
        self.press(machine, 'S')
        self.assertEqual(self.count(machine.texts[-1], 'Cross-linked'), 1)
        self.assertLess(len(reads), 15000)          # оборот — 516 чтений: за четыре вышло бы больше 15400
        self.same(machine, volume)

    def test_many_passes(self):
        """Больше девяти проходов: номер в строке прогресса — двузначный."""
        files, tail = 1200, (131073, 9, 262145)
        bad = Volume(262300, spc=8, fats=1)
        bad.fast = True
        bad.chain(2, *range(20, 30))
        slots = [(d, n) for d in (2, *range(20, 30)) for n in range(128)]
        bad.file(0, tail[0], 3 * 4096, name=b'FIRST   DAT')
        bad.chain(*tail)
        want = bad.copy()
        for n in range(files):
            head = 1000 + n
            d, slot = slots[1 + n]
            name = b'F%07dDAT' % n
            bad.file(slot, head, 4 * 4096, directory=d, name=name)
            want.file(slot, head, 4096, directory=d, name=name)
            bad.chain(head, end=tail[0]), want.chain(head)
        machine = self.open(bad)
        self.press(machine, 'SE')
        self.same(machine, want)
        seen = []
        for text in machine.texts:
            for label in re.findall(r'X-links (.\S): *\d+%', text):
                if label not in seen:
                    seen.append(label)
        self.assertGreater(len(seen), 10, seen)
        self.assertEqual(seen, ['%2d' % (n + 1) for n in range(len(seen))])

    def test_sync_is_full_after_last_write(self):
        """100% при записи второй FAT — когда сделана и последняя запись."""
        for clusters, broken in ((126, (0,)), (400, (0,)), (4094, (0, 4095)), (4094, (4095,)), (40000, (0,))):
            with self.subTest(clusters=clusters, broken=broken):
                want = Volume(clusters)
                bad = want.copy()
                for cluster in broken:
                    bad.fat(cluster, self.EOC if cluster else 0, (1,))
                machine = Machine(VolumeDisk(bad, cylinders=160, heads=4, spt=17, lba=True), NEMO,
                                  image('DIDENEMO'), bad.start)
                shown, api = [], machine.api

                def watch():
                    count = len(machine.texts)
                    api()
                    for percent in re.findall(r'Sync FAT *: *(\d+)%', ''.join(machine.texts[count:])):
                        shown.append((int(percent), [lba for lba in {*bad.sectors, *machine.disk.written}
                                                     if machine.disk.sector(lba) != bytes(want.sector(lba))]))
                machine.api = watch
                self.assertTrue(machine.run(), 'зависание')
                self.press(machine, 'SE')
                self.assertEqual([left for percent, left in shown if percent == 100], [[]], shown)
                percents = [percent for percent, _ in shown]
                self.assertEqual(percents, sorted({*percents}))
                self.assertEqual(percents[0], 0)
                self.assertGreaterEqual(len(percents), 2 + (want.fat_size - 1) // 32)

    def test_progress_of_names(self):
        """Осиротевшие имена по всему длинному каталогу: проценты растут по ходу работы."""
        bad = Volume(2048, fats=1)
        bad.fast = True
        bad.chain(*range(2, 1026))
        bad.file(3, 1026, 512000, name=b'BIG     DAT'), bad.chain(*range(1026, 2026))     # в работу не входит
        self.full(bad, *range(2, 1026))
        want = bad.copy()
        for cluster in range(2, 1026):
            bad.put(cluster, 0, lfn(1, True)), want.put(cluster, 0, b'\xE5' + lfn(1, True)[1:])
        machine = self.repaired(bad, want)
        steps = [int(p) for text in machine.texts for p in re.findall(r'Fix LFN *: *(\d+)%', text)]
        self.assertEqual(steps, sorted(steps))
        self.assertGreater(len(set(steps)), 25)
        self.assertLessEqual(max(b - a for a, b in zip(steps, steps[1:])), 5)

    def test_progress_of_second_copy(self):
        """Длинный каталог виден в одной копии FAT: проценты по ней те же, первая она или вторая."""
        found = []
        for whole in (0, 1):
            volume = Volume(2000)
            volume.fast = True
            volume.chain(*range(2, 1026)), volume.chain(2, copies=(1 - whole,))
            self.full(volume, *range(2, 1026))
            machine = self.open(volume)
            self.press(machine, 'S')
            passes = [[]]
            for text in machine.texts:
                for percent in re.findall(r'Deep check *: *(\d+)%', text):
                    if passes[-1] and int(percent) < passes[-1][-1]:
                        passes.append([])
                    passes[-1].append(int(percent))
            self.assertEqual(len(passes), 2)
            found.append(passes[whole])
        self.assertEqual(*found)

    def test_progress_of_equal_copies(self):
        """Копии FAT разнятся только служебными битами: проверка обеих идёт с одними процентами."""
        for lost in (0, 1200):
            with self.subTest(lost=lost):
                volume = Volume(2046)
                volume.fast = True
                volume.file(0, 3, 512 * 512), volume.chain(*range(3, 515))
                volume.chain(*range(600, 600 + lost))
                volume.fat(0, 0xAFFFFFF8, (1,))
                machine = self.open(volume)
                self.assertEqual(number(self.press(machine, 'S'), 'lost'), lost)
                steps = [int(p) for text in machine.texts for p in re.findall(r'Deep check *: *(\d+)%', text)]
                self.assertEqual(steps.count(100), 2)
                half = len(steps) // 2
                self.assertEqual(steps[:half], steps[half:])

    def test_progress_of_chosen_copy(self):
        """Копии FAT расходятся в длине каталога: проценты ремонта считаются по выбранной."""
        good = Volume(2000, spc=2)
        good.chain(*range(2, 1026))
        self.full(good, *range(2, 1026))
        for damage in ([(2, self.EOC)], [(1500, self.EOC)]):
            for worse in (0, 1):
                with self.subTest(damage=damage, worse=worse):
                    bad = good.copy()
                    for cluster, value in damage:
                        bad.fat(cluster, value, (worse,))
                    machine = self.open(bad)
                    self.press(machine, 'SE')
                    self.same(machine, good)
                    # имена в первой копии, файлы и имена во второй, снова файлы, если взята вторая,
                    # дерево перед ремонтом и пересчёт после него
                    passes = self.passes(machine, 'Check dirs')
                    self.assertEqual(len(passes), 6 if worse == 0 else 5, passes)
                    for n, steps in enumerate(passes):
                        self.assertEqual(steps[-1], 100)
                        self.assertEqual(steps[0], 0)       # метка появляется до чтения
                        # О длине каталогов второй копии перед её первым обходом судят по первой, и
                        # после обрыва каталога (в первой копии от него остался один кластер) она неверна
                        guess = n == 1 or n == 3 and worse == 0
                        if len(steps) > 2 and not (guess and damage[0][0] == 2):
                            self.assertLessEqual(max(b - a for a, b in zip(steps, steps[1:])), 10, steps)

    def test_progress_of_old_files(self):
        """Поиск целых файлов среди старых записей — отдельный проход, со своими процентами."""
        for held in (False, True):
            with self.subTest(held=held):
                volume = Volume(2048)
                self.full(volume, 2)
                volume.file(0, 20, 600 * 512), volume.chain(*range(20, 620))
                volume.chain(2, 8), volume.fat(2, 9, (1,))
                if held:
                    volume.file(0, 10, 188, directory=9, name=b'KEEP    DAT'), volume.chain(10)
                machine = self.open(volume)
                self.press(machine, 'S')
                steps = []
                for text in machine.texts:
                    for label, percent in re.findall(r'(Deep check|Check FATs|Old files) *: *(\d+)%', text):
                        if not steps or steps[-1][0] != label:
                            steps.append((label, []))
                        steps[-1][1].append(int(percent))
                self.assertEqual('Old files' in dict(steps), held, steps)
                for label, percents in steps:
                    self.assertEqual(percents, sorted(percents), label)
                    self.assertEqual((percents[-1], percents.count(100)), (100, 1), label)

    def test_progress_of_opened_rings(self):
        """Кольца размыкает ещё один обход тех же файлов: у него свои проценты."""
        found = []
        for ring in (False, True):
            bad = Volume(1200)
            bad.fast = True
            bad.file(0, 10, 1024 * 512, name=b'BIG     BIN'), bad.chain(*range(10, 1034))
            bad.file(1, 3, 111, name=b'SMALL   BIN'), bad.chain(3)
            want = bad.copy()
            bad.fat(3, 3 if ring else 1033)
            machine = self.open(bad)
            self.press(machine, 'SE')
            self.same(machine, want)
            passes = {}
            for text in machine.texts:
                for label, percent in re.findall(r'(X-links *\d+): *(\d+)%', text):
                    passes.setdefault(label, []).append(int(percent))
            for label, percents in passes.items():
                self.assertEqual((percents, percents[-1], percents.count(100)), (sorted(percents), 100, 1), label)
            found.append(list(passes.values()))
        self.assertEqual(found[1][0], found[0][0])
        # Размыкание идёт так же, но в его шкале есть место для обхода 4: процент может быть на единицу меньше
        steps = list(zip(found[1][0], found[1][1], strict=True))
        self.assertTrue(all(first - opened in (0, 1) for first, opened in steps), steps)
        self.assertEqual(len(found[1]), len(found[0]) + 1)
        self.assertEqual(found[1][2:], found[0][1:])
        self.assertGreater(len(found[0][0]), 4)

    def test_progress_of_old_files_in_either_copy(self):
        """Проход идёт по обеим копиям: проценты те же, какая бы из них ни проверялась второй."""
        found = []
        for whole in (0, 1):
            volume = Volume(1024)
            volume.fast = True
            self.full(volume, 2)
            volume.file(0, 20, 600 * 512, directory=9)
            volume.chain(2, 8), volume.chain(20)
            volume.fat(2, 9, (whole,)), volume.chain(*range(20, 620), copies=(whole,))
            machine = self.open(volume)
            self.press(machine, 'S')
            found.append([int(p) for text in machine.texts for p in re.findall(r'Old files: *(\d+)%', text)])
            want = volume.copy()
            want.chain(2, 9), want.chain(*range(20, 620)), want.fat(8, 0)
            self.repaired(volume, want)
        self.assertEqual(*found)
        self.assertEqual((found[0], found[0][-1]), (sorted(found[0]), 100))
        self.assertEqual(found[0][0], 0)                    # метка появляется до чтения
        self.assertTrue(30 < found[0][1] < 60 and 60 < found[0][-2] < 99, found[0])

    # --- числа отчёта ---

    def test_loop_in_shared_tail(self):
        """Общий хвост трёх файлов замкнут: общие кластеры считаются, как и без петли."""
        for clusters, tail in ((400, (6, 7, 8, 9)), (262160, (6, 131072, 262144, 131073))):
            volume = Volume(clusters, fats=1)
            for slot, head in enumerate((clusters - 5, 3, 4)):
                volume.file(slot, head, 5 * 512, name=b'FILE%d   DAT' % slot)
                volume.fat(head, tail[0])
            for back, links in ((None, 8), (0, 8 + 3), (2, 8 + 3)):     # и по одной на замкнутую цепочку
                with self.subTest(clusters=clusters, back=back):
                    volume.chain(*tail, end=self.EOC if back is None else tail[back])
                    self.assertEqual(self.count(self.press(self.open(volume), 'S'), 'Cross-linked'), links)

    def test_sum_of_sizes(self):
        """Файлов с общими кластерами больше, чем на 4 ТБ: в отчёте «>», а не остаток."""
        for files, text in ((1024, ' 4294967295 KB in    1024 user'), (1025, '>4294967295 KB in    1025 user')):
            with self.subTest(files=files):
                volume = Volume(66000, spc=128, fats=1)
                volume.chain(*range(3, 65539))
                for n in range(files):
                    volume.file(n, 3, 0xFFFFFFFF, name=b'F%07dDAT' % n)
                self.assertIn(text, self.open(volume).texts[-1])

    def test_sum_of_remainders(self):
        """Остатки размеров складываются в целые килобайты."""
        for files, size, kb in ((1, 1023, 0), (2, 1023, 1), (2, 512, 1), (300, 1023, 299), (300, 1025, 300)):
            with self.subTest(files=files, size=size):
                volume = Volume(fats=1)
                volume.chain(*range(2, 22))
                volume.chain(30, 31, 32)
                for n in range(files):
                    volume.file(n, 30, size, name=b'F%07dDAT' % n)
                self.assertEqual(number(self.open(volume).texts[-1], 'KB in +%d user' % files), kb)

    def test_lost_estimate_does_not_wrap(self):
        """Файлов с общими кластерами по размерам на 2^32 кластеров: потерянных из-за этого не появляется."""
        for last in (511, 512, 513):
            with self.subTest(last=last):
                volume = Volume()
                volume.chain(*range(2, 35))
                for n in range(512):
                    volume.file(n, 35, 0xFFFFFE00, name=b'F%07dDAT' % n)
                volume.file(512, 35, last * 512)
                volume.chain(35)
                machine = self.open(volume)
                self.assertEqual(number(machine.texts[-1], 'lost'), 0)
                self.assertNotIn('ENTER', machine.texts[-1])

    def test_last_ranked_file(self):
        """Файл № 131072 ещё получает своё: чужая ссылка на его кластер обрезается. С 131073-го — отказ."""
        for skip in (131070, 131071):
            with self.subTest(number=skip + 2):
                volume = Volume(spc=128, fats=1)
                volume.chain(2, *range(5, 70))
                sectors = [volume.lba(c) + n for c in (2, *range(5, 70)) for n in range(128)]
                empty = b''.join(struct.pack('<11sB20x', b'EMPTY   DAT', 0x20) for _ in range(16))
                for n in range((skip + 15) // 16):
                    volume.sector(sectors[n])[:] = empty
                for n, (cluster, size, name) in enumerate(((3, 200, b'BROKEN  DAT'), (4, 511, b'WHOLE   DAT'))):
                    at = volume.sector(sectors[(skip + n) // 16])
                    at[(skip + n) % 16 * 32:(skip + n) % 16 * 32 + 32] = \
                        struct.pack('<11sB8xH4xHI', name, 0x20, 0, cluster, size)
                volume.chain(3, 4)
                machine = FastMachine(VolumeDisk(volume, cylinders=160, heads=4, spt=17, lba=True), NEMO,
                                      image('DIDENEMO'), volume.start)
                self.assertTrue(machine.run(), 'зависание')
                self.assertEqual(number(machine.texts[-1], 'user files'), skip + 2)
                want = volume.copy()
                if skip == 131070:
                    want.fat(3, self.EOC)
                    self.press(machine, 'SE')
                else:
                    report = self.press(machine, 'S')
                    self.assertEqual(self.count(report, 'Cross-linked'), 1)
                    self.assertIn('Too many files - no repair', report)
                    self.assertNotIn('ENTER', report)
                    self.same(machine, want)
                    volume.fat(3, self.EOC), volume.chain(300)  # общих нет: чинится
                    want.fat(3, self.EOC)
                    machine = FastMachine(VolumeDisk(volume, cylinders=160, heads=4, spt=17, lba=True), NEMO,
                                          image('DIDENEMO'), volume.start)
                    self.assertTrue(machine.run(), 'зависание')
                    self.press(machine, 'SE')
                self.same(machine, want)

    def test_total_space(self):
        """Размер тома — в целых кластерах, как занятое и свободное место."""
        for spc, extra in ((8, 7), (8, 0), (2, 1), (1, 0)):
            with self.subTest(spc=spc, extra=extra):
                volume = Volume(300, spc=spc)
                volume.end += extra
                size = volume.end - volume.start
                struct.pack_into('<I', volume.sector(0), 446 + 12, size)
                struct.pack_into('<I', volume.sector(volume.start), 32, size)
                report = self.open(volume).texts[-1]
                self.assertEqual(number(report, 'KB total'), 300 * spc // 2)
                self.assertEqual(number(report, 'KB available'), 299 * spc // 2)

    # --- диск и разделы ---

    def test_partition_chain(self):
        """Таблицы логических разделов: том разрешено чинить, только если ни одна ему не противоречит."""
        size = Volume(start=100).end - 100
        end = 100 + size
        own, box, main, small = (0x0B, 80, size), (0x0F, 20, 2000), (0x0B, 100, size), (0x0F, 20, 80)
        for name, tables, allowed in (
                ('сосед вплотную', {0: [box], 20: [own, (5, 10, 900)], 30: [(0x0B, end - 30, 440)]}, True),
                ('сосед дальше по цепочке', {0: [box], 20: [own, (5, 10, 900)], 30: [(0x0B, 60, 440)]}, False),
                ('сосед раньше по цепочке', {0: [box], 20: [(0x0B, 60, 440), (5, 10, 900)], 30: [(0x0B, 70, size)]},
                 False),
                ('одно начало, основные', {0: [(0x0B, 100, size), (7, 100, size + 10)]}, False),
                ('одно начало, логические', {0: [box], 20: [own, (5, 10, 900)], 30: [(0x0B, 70, size)]}, False),
                ('расширенный кончается раньше тома', {0: [(0x0F, 20, 112)], 20: [own]}, False),
                ('расширенный короче на сектор', {0: [(0x0F, 20, end - 21)], 20: [own]}, False),
                ('расширенный — впритык', {0: [(0x0F, 20, end - 20)], 20: [own]}, True),
                ('расширенный нулевой', {0: [(0x0F, 20, 0)], 20: [own]}, False),
                ('начало через 2^32', {0: [(0x0F, 600, 1000)], 600: [(0x0B, (1 << 32) - 500, size)]}, False),
                ('ссылка через 2^32', {0: [(0x0F, 50, 1000)], 50: [(5, (1 << 32) - 30, 1)], 20: [own]}, False),
                ('сосед через 2^32', {0: [box], 20: [own, (5, 10, 900)], 30: [(0x0B, (1 << 32) - 30, 10)]}, False),
                ('таблица внутри тома', {0: [box], 20: [own, (5, 100, 900)], 120: [(0x0B, 1000, 10)]}, False),
                ('таблица сразу за томом', {0: [box], 20: [own, (5, end - 20, 900)], end: [(0x0B, 100, 10)]}, True),
                ('таблица без подписи', {0: [box], 20: [own, (5, 10, 900)]}, False),
                ('таблица за диском', {0: [box], 20: [own, (5, 1 << 27, 900)]}, False),
                ('две ссылки', {0: [box], 20: [own, (5, 10, 900), (5, 11, 900)], 30: [], 31: []}, False),
                ('ссылка на MBR, потом своя', {0: [(5, 0, 25), box], 20: [own]}, False),
                ('своя, потом ссылка на MBR', {0: [box, (5, 0, 25)], 20: [own]}, False),
                ('только ссылка на MBR', {0: [(5, 0, 25)]}, False),
                ('256 таблиц', {0: [(0x0F, 600, 2000)], **{600 + n: [(5, n + 1, 2000 - n)] for n in range(254)},
                                854: [(0x0B, (1 << 32) - 754, size)]}, False),
                ('300 таблиц до своей',
                 {0: [(0x0F, 20, 2600)], 20: [(5, 600, 2000)],
                  **{620 + n: [(5, 601 + n, 2000 - n)] for n in range(299)}, 919: [(5, 5, 900)], 25: [(0x0B, 75, size)]},
                 True),
                ('основной, 300 таблиц без соседей',
                 {0: [main, (0x0F, 600, 2000)], **{600 + n: [(5, n + 1, 2000 - n)] for n in range(299)},
                  899: [(0x0B, 700, 10)]}, True),
                ('основной, петля из 300 таблиц без соседей',
                 {0: [main, (0x0F, 600, 2000)], **{600 + n: [(5, n + 1, 2000 - n)] for n in range(299)},
                  899: [(0x0B, 700, 10), (5, 40, 1)]}, True),
                ('два расширенных, том основной',
                 {0: [(0x0B, 100, size), (5, end, 10), (0x85, end + 10, 10)]}, True),
                ('основной, логический сосед в томе', {0: [small, main], 20: [(0x0B, 60, size)]}, False),
                ('основной, логический сосед дальше по цепочке',
                 {0: [small, main], 20: [(0x0B, 40, 10), (5, 10, 9)], 30: [(0x0B, 80, 10)]}, False),
                ('основной, логический сосед до тома', {0: [small, main], 20: [(0x0B, 40, 40)]}, True),
                ('основной, логический с тем же началом', {0: [small, main], 20: [own]}, False),
                ('основной, расширенный вокруг', {0: [box, main], 20: [(0x0B, 40, 40)]}, False),
                ('основной, расширенный с того же сектора', {0: [(0x0F, 100, size), main]}, False),
                ('основной, сосед во второй цепочке',
                 {0: [(5, end, 10), main, small], end: [(0x0B, 1, 9)], 20: [(0x0B, 60, size)]}, False),
                ('основной, сосед в третьей цепочке, первые не таблицы',
                 {0: [(5, 0, 10), (5, end, 10), main, small], 20: [(0x0B, 60, size)]}, False),
                ('основной, сосед в первой цепочке, вторая не таблица',
                 {0: [small, main, (5, end, 10)], 20: [(0x0B, 60, size)]}, False),
                ('основной, три цепочки без соседей в томе',
                 {0: [small, main, (5, end, 10), (5, end + 10, 10)], 20: [(0x0B, 40, 40)], end: [(0x0B, 1, 9)],
                  end + 10: [(0x0B, 1, 9)]}, True),
                ('основной, ссылка на MBR', {0: [(5, 0, 10), main]}, True),
                ('основной, таблица без подписи', {0: [small, main]}, True),
                ('основной, таблица за диском', {0: [main, (0x0F, 1 << 27, 80)]}, True),
                ('основной, таблица внутри тома', {0: [main, (5, 200, 0)], 200: [(0x0B, 1000, 10)]}, False),
                ('основной, таблица дальше по цепочке — в томе',
                 {0: [small, main], 20: [(0x0B, 40, 40), (5, 100, 9)], 120: []}, False),
                ('основной, и дальше по цепочке не таблица', {0: [small, main], 20: [(0x0B, 40, 40), (5, 100, 9)]}, True),
                ('сосед без длины через 2^32', {0: [box], 20: [own, (7, (1 << 32) - 20, 0)]}, True),
                ('сосед в один сектор через 2^32', {0: [box], 20: [own, (7, (1 << 32) - 20, 1)]}, False),
                ('основной, развилка, сосед во второй ветви',
                 {0: [small, main], 20: [(5, 10, 70), (5, 20, 60)], 30: [], 40: [(0x0B, 40, size)]}, False),
                ('основной, вторая ссылка через 2^32',
                 {0: [small, main], 20: [(5, 10, 70), (5, (1 << 32) - 1, 60)], 30: []}, False),
                ('основной, первая ссылка через 2^32',
                 {0: [small, main], 20: [(5, (1 << 32) - 1, 60), (5, 10, 70)], 30: []}, False),
                ('логический, вторая ссылка через 2^32',
                 {0: [box], 20: [own, (5, 10, 900), (0x85, (1 << 32) - 1, 9)], 30: []}, False),
                ('две ссылки в таблице тома, обе через 2^32',
                 {0: [box], 20: [own, (5, (1 << 32) - 9, 9), (0x0F, (1 << 32) - 1, 9)]}, False),
                ('основной, развилка, сосед в первой ветви',
                 {0: [small, main], 20: [(5, 20, 60), (5, 10, 70)], 30: [], 40: [(0x0B, 40, size)]}, False),
                ('основной, петля таблиц',
                 {0: [small, main], 20: [(0x0B, 40, 40), (5, 0, 9)]}, True)):
            with self.subTest(name):
                volume = Volume(start=100)
                volume.fat(7, self.EOC)                     # потерянный кластер
                volume.spare = 2000
                self.tables(volume, tables)
                self.allowed(volume, allowed)

    def test_neighbour_in_long_chain(self):
        """Основной том и длинная цепочка таблиц перед ним: сосед — в последней, цепочка кончается или замкнута."""
        size = Volume().end - Volume.START
        for tables in (2, 3, 64, 255, 256, 257, 400):
            for back in (None, 0, 1, tables - 1):           # ссылка из последней таблицы
                for overlap in (False, True):
                    with self.subTest(tables=tables, back=back, overlap=overlap):
                        volume = Volume(start=1000)
                        volume.fat(7, self.EOC)
                        rows = {0: [(0x0C, 1000, size), (5, 20, 980)],
                                **{20 + n: [(7, 1, 1), (5, n + 1, 980 - n)] for n in range(tables - 1)}}
                        last = 19 + tables
                        rows[last] = [(0x0B, 990 - last, 10 + overlap)]
                        if back is not None:
                            rows[last].append((5, back, 1))
                        self.tables(volume, rows)
                        self.allowed(volume, not overlap)

    def test_tables_of_volume_from_sector_0(self):
        """Том от сектора 0: соседи в цепочке расширенных таблиц ему такие же соседи, как основному."""
        end = Volume(start=0).end
        for name, tables, allowed in (
                ('ссылка без длины, таблица в томе', {0: [(0x0B, 0, end), (5, 8, 0)], 8: [(0x0B, 1, 400)]}, False),
                ('ссылка без длины, таблица за томом', {0: [(0x0B, 0, end), (5, end, 0)], end: [(0x0B, 9, 400)]}, True),
                ('таблица в томе', {0: [(5, 5, 0)], 5: []}, False),
                ('таблица без подписи в томе', {0: [(5, 5, 0)]}, True),
                ('все за томом', {0: [(5, end, 900)], end: [(0x0B, 9, 40), (5, 50, 100)], end + 50: [(0x0B, 9, 5)]}, True),
                ('две ссылки в таблице', {0: [(5, end, 900)], end: [(5, 40, 9), (5, 50, 9)], end + 40: [], end + 50: []},
                 False),
                ('не таблица', {0: [(5, end, 0)]}, True), ('таблица за диском', {0: [(5, 1 << 27, 0)]}, True),
                ('ссылка на себя', {0: [(5, 0, 0)]}, True)):
            with self.subTest(name):
                volume = Volume(start=0)
                volume.fat(7, self.EOC)
                volume.spare = 1000
                self.tables(volume, tables)
                self.allowed(volume, allowed)
        volume = Volume(start=0)                            # байты загрузчика, похожие на ссылку
        volume.fat(7, self.EOC)
        volume.sector(0)[446:462] = struct.pack('<B3sB3sII', 0x33, b'', 5, b'', 8, 0)
        self.tables(volume, {8: [(0x0B, 1, 400)]})
        self.allowed(volume, True)

    def test_volume_from_sector_0(self):
        """Том без таблицы разделов: если в его секторе есть и она, раздел не должен лежать в томе."""
        end = Volume(start=0).end
        for name, rows, flag, allowed in (
                ('пусто', (), 0, True), ('раздел в томе', ((7, 100, 50),), 0, False),
                ('раздел в томе, мусор в пустой записи', ((7, 100, 50), (0, 1, 1)), 0, False),
                ('раздел в томе, мусор в нулевой записи', ((7, 100, 50), (7, 1, 0)), 0, False),
                ('начало общее, короче', ((7, 0, 100),), 0x80, False), ('короче на сектор', ((7, 0, end - 1),), 0, False),
                ('своя запись', ((0x0C, 0, end),), 0x80, True), ('запись на весь диск', ((0x0C, 0, end + 100),), 0, True),
                ('начало общее, пустая', ((7, 0, 0),), 0x80, True),
                ('раздел за томом', ((7, end, 50),), 0x80, True), ('код загрузчика', ((7, 100, 50),), 0x33, True)):
            with self.subTest(name):
                volume = Volume(start=0)
                volume.fat(7, self.EOC)
                volume.spare = 100
                self.tables(volume, {0: rows}, flag)
                if name.endswith('записи'):
                    volume.sector(0)[446 + 16] = volume.sector(0)[446 + 48] = 0x33
                self.allowed(volume, allowed)

    def test_disk_ends_inside_volume(self):
        """Том кончается за концом диска: проверить можно, чинить — нет, и причина названа верно."""
        for short, tree in ((1, False), (300, False), (1, True), (0, False)):
            with self.subTest(short=short, tree=tree):
                volume = Volume()
                volume.fat(7, self.EOC)
                volume.spare = -short
                if tree:
                    volume.folder(0, 402)
                if short:
                    self.refused(volume, 'Disk is smaller than volume - no repair')
                else:
                    self.allowed(volume, True)
        volume = Volume()                                   # и таблица, и дерево: первой — таблица
        volume.folder(0, 402)
        struct.pack_into('<I', volume.sector(0), 446 + 12, volume.end - volume.start - 1)
        self.refused(volume)

    def test_disk_without_size(self):
        """Диск без LBA не назвал числа цилиндров: ошибка, а не обмен не с тем местом."""
        for device, driver in ((NEMO, 'DIDENEMO_CHS'), (SMUC, 'DIDESMUC_CHS')):
            for cylinders in (0, 160):
                with self.subTest(driver, cylinders=cylinders):
                    volume = Volume(start=17)
                    disk = VolumeDisk(volume, cylinders=cylinders, heads=4, spt=17, lba=False)
                    disk.total = 160 * 4 * 17
                    machine = Machine(disk, device, image(driver), volume.start)
                    self.assertTrue(machine.run(), 'зависание')
                    self.assertEqual('Disk read error' in machine.texts[-1], not cylinders)
                    self.assertEqual(disk.addresses == [], not cylinders)

    def test_driver_refuses(self):
        """Драйвер отказал без обмена (ABT, вынутая карта): в буфере прежний сектор, верить ему нельзя."""
        bad = Volume()
        bad.folder(0, 5), bad.chain(5)                      # пустой каталог, за ним — с файлом
        bad.folder(1, 6, name=b'FULL       '), bad.chain(6)
        bad.file(0, 9, 512, directory=6), bad.chain(9)
        want = bad.copy()
        bad.fat(7, self.EOC)
        machine = Machine(VolumeDisk(bad, cylinders=160, heads=4, spt=17, lba=True), NEMO,
                          bytearray(image('DIDENEMO')), bad.start)
        machine.driver[ABT - 0x3800] = 1                    # признак остался от прежнего обмена
        self.assertTrue(machine.run(), 'зависание')
        self.assertIn('Volume report', machine.texts[-1])
        for gone in (False, True):                          # один отказ или все дальнейшие
            failed = self.interrupted(bad, want, 'refuse', gone)
            self.assertGreater(failed, 20)
            for n in range(1, 12):                          # и до отчёта
                with self.subTest('до отчёта', gone=gone, n=n):
                    machine = Machine(VolumeDisk(bad, cylinders=160, heads=4, spt=17, lba=True), NEMO,
                                      image('DIDENEMO'), bad.start)
                    machine.refuse, machine.gone = n, gone
                    self.assertTrue(machine.run(), 'зависание')
                    self.assertIn('Disk read error', machine.texts[-1])
                    self.assertEqual(machine.disk.written.count, 0)


def run_one(name):
    """Один тест: имя, секунды, причины пропусков и текст ошибок."""
    result, begin = unittest.TestResult(), time.time()
    unittest.defaultTestLoader.loadTestsFromName(name, sys.modules[__name__]).run(result)
    errors = [f'{case}\n{text}' for case, text in result.failures + result.errors]
    errors += [f'{case}: ждали отказа, а его нет' for case in result.unexpectedSuccesses]
    if result.testsRun != 1 and not result.skipped:
        errors.append(f'{name}: выполнено тестов {result.testsRun}')
    return name, time.time() - begin, sorted({reason for _, reason in result.skipped}), '\n'.join(errors)


def run_all():
    """Все тесты файла, каждый один раз, в нескольких процессах; число упавших и пропущенных."""
    names = [case.id().split('.', 1)[1]
             for suite in unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__]) for case in suite]
    begin, done, skipped, failed = time.time(), 0, 0, []
    with ProcessPoolExecutor(min(max(1, (os.cpu_count() or 1) - 1), 61)) as pool:     # больше Windows не даёт
        for name, seconds, skips, errors in pool.map(run_one, names):
            done, skipped = done + 1, skipped + bool(skips)
            if skips:
                print(f'SKIP: {name}: ' + '; '.join(skips), file=sys.stderr, flush=True)
            if errors:
                failed.append(name)
                print(f'FAIL: {name} ({seconds:.0f} s)\n{errors}', file=sys.stderr, flush=True)
    print(f'Ran {done} of {len(names)} tests in {time.time() - begin:.0f} s: '
          f'{len(failed)} failed, {skipped} skipped', file=sys.stderr)
    return len(failed) + skipped + (done != len(names)) + (not names)


if __name__ == '__main__':
    if len(sys.argv) > 1:
        unittest.main()                             # названные тесты — по одному
    sys.exit(1 if run_all() else 0)

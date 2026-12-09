"""FIND.WMF на Z80 против модели WC и каталогов FAT.

Плагин (build/FIND.WMF) работает целиком: окна, клавиши, страницы и файловые
API WC подменены моделью. Модель каталогов повторяет поведение ядра:
API 58 (NXTETY2) отдаёт записи с длинными именами в порядке каталога,
пропуская удалённые (#E5) и записи с битом 3 атрибута (LFN, метка тома),
до первой нулевой записи; API 50 + API 48 отдают «сырые» секторы цепочки;
после API 48 перечисление API 58 недействительно (так у ядра: NXTETY2 теряет
позицию). Найденное сверяется с эталоном на Python: тот же обход в глубину,
та же маска.
"""
from pathlib import Path
import random
import re
import unittest

import z80

HERE = Path(__file__).resolve().parent
BUILD = HERE.parent / 'build'
WLD = 0x6006
STOP = 0x7F00
STACK = 0x7E00
PANEL = 0x7EA0
TIMER = 0x6009
HEI = 0x600E
LIST_GAP = 6                    # окно списка ниже экрана: по строке сверху и снизу
WC_PG3 = 0x6003
TXT = 0x00                      # «страница» текстового экрана в модели
PATH_PAGE = 0xF7
PLUGIN_BASE = 0x61              # физическая страница 0 плагина
BRRR = 0x7F28
FOUND_CL = 0x7F30
EI_STUB = 0x7F10
WC_LANG = 0x781A                # LANG строкового редактора WC: 0 — ENG, 1 — RUS
ROOT_CLUSTER = 2


def symbols():
    text = (BUILD / 'FIND.sym').read_text(encoding='utf-8')
    return {m[1]: int(m[2], 16) for line in text.splitlines()
            if (m := re.match(r'^([^:]+):\s+EQU\s+(0x[0-9A-Fa-f]+)$', line))}


def halts():
    found = []
    for line in (BUILD / 'FIND.lst').read_text(encoding='utf-8', errors='replace').splitlines():
        m = re.match(r'^\s*\d+\+?\s+([0-9A-F]{4})\s+76\s+HALT', line)
        if m:
            found.append(int(m[1], 16))
    return found


def ld_a_i():
    """Адреса команд LD A,I (ED 57) в листинге."""
    found = []
    for line in (BUILD / 'FIND.lst').read_text(encoding='utf-8', errors='replace').splitlines():
        m = re.match(r'^\s*\d+\+*\s*([0-9A-F]{4})\s+ED 57\s+LD A,I\b', line)
        if m:
            found.append(int(m[1], 16))
    return found


def iff1(cpu):
    return bytes(getattr(cpu, '_Z80State__iff1'))[0]


# --- маска: эталон ----------------------------------------------------------

def fold_table():
    table = list(range(256))
    for c in range(ord('a'), ord('z') + 1):
        table[c] = c - 32
    for c in range(0xA0, 0xB0):
        table[c] = c - 0x20
    for c in range(0xE0, 0xF0):
        table[c] = c - 0x50
    table[0xF1] = 0xF0
    return bytes(table)


FOLD = fold_table()


def ref_match(mask: bytes, name: bytes) -> bool:
    if b'*' not in mask and b' ' not in mask:
        mask = b'*' + mask + b'*'
    mask = mask.replace(b' ', b'*').translate(FOLD)
    rx = b''.join(b'.*' if c == ord('*') else b'.' if c == ord('?') else re.escape(bytes([c]))
                  for c in mask)
    return re.fullmatch(rx, name.translate(FOLD), re.DOTALL) is not None


# --- модель каталогов -------------------------------------------------------

class Ent:
    def __init__(self, name, attr=0x20, size=0, sub=None, deleted=False, garbage_hi=False,
                 date=0, time=0):
        self.name = name.encode('cp866') if isinstance(name, str) else name
        self.attr, self.size, self.sub = attr, size, sub
        self.date, self.time = date, time
        self.deleted, self.garbage_hi = deleted, garbage_hi


class Dir:
    def __init__(self, cluster, parent=None):
        self.cluster, self.parent = cluster, parent
        self.entries = []
        self.after_end = []                     # записи за нулевой (мусор)
        self.read_error_at = None               # номер сектора с отказом

    def visible(self):
        return [e for e in self.entries if not e.deleted and not e.attr & 8]

    def raw(self):
        out = bytearray()
        for i, e in enumerate(self.entries):
            short = bytearray(b'E%07d   ' % i)
            if e.name in (b'.', b'..'):
                short = bytearray(e.name.ljust(11))
            if e.name not in (b'.', b'..') and not e.attr & 8:
                lfn = bytearray(32)             # длинное имя: запись #0F перед короткой
                lfn[0] = 0xE5 if e.deleted else 0x41
                lfn[11] = 0x0F
                out += lfn
            entry = bytearray(32)
            entry[0:11] = short
            if e.deleted:
                entry[0] = 0xE5
            entry[11] = e.attr
            cl = e.sub.cluster if e.sub else 0
            if e.name == b'..':
                cl = 0 if self.parent is None or self.parent.cluster == ROOT_CLUSTER \
                    else self.parent.cluster
            if e.name == b'.':
                cl = self.cluster
            entry[20:22] = (cl >> 16).to_bytes(2, 'little')
            if e.garbage_hi:
                entry[21] |= 0xF0               # старшие 4 бита FAT32 — резерв
            entry[26:28] = (cl & 0xFFFF).to_bytes(2, 'little')
            entry[28:32] = e.size.to_bytes(4, 'little')
            out += entry
        out += bytes(32)                        # конец каталога
        for e in self.after_end:
            junk = bytearray(32)
            junk[0] = ord('J')
            junk[11] = 0x10
            out += junk
        if len(out) % 512:
            out += bytes(512 - len(out) % 512)
        return [bytes(out[i:i + 512]) for i in range(0, len(out), 512)]


class FS:
    def __init__(self):
        self.next_cluster = ROOT_CLUSTER + 1
        self.root = Dir(ROOT_CLUSTER)
        self.by_cluster = {ROOT_CLUSTER: self.root}

    def mkdir(self, parent, name, big=False):
        cl = self.next_cluster + (0x01230000 if big else 0)
        self.next_cluster += 1
        d = Dir(cl, parent)
        d.entries += [Ent('.', 0x10, sub=d), Ent('..', 0x10, sub=parent)]
        self.by_cluster[cl] = d
        parent.entries.append(Ent(name, 0x10, sub=d))
        return d

    def file(self, parent, name, size=0, **kw):
        parent.entries.append(Ent(name, 0x20, size, **kw))

    def dir_of(self, cluster):
        return self.root if cluster in (0, ROOT_CLUSTER) else self.by_cluster[cluster]


def ref_search(start: Dir, mask: bytes, full=False):
    out = []

    def walk(d, rel):
        vis = d.visible()
        for e in vis:
            if e.name in (b'.', b'..') and e.attr & 0x10:
                continue
            if ref_match(mask, e.name):
                item = (rel, e.name, e.attr, e.size)
                out.append(item + (e.date, e.time) if full else item)
        for e in vis:
            if e.attr & 0x10 and e.name not in (b'.', b'..'):
                walk(e.sub, rel + e.name + b'\\')
    walk(start, b'')
    return out


def signif(mask: bytes) -> int:
    return sum(1 for c in mask if c not in b'* ?')


def low(b: bytes) -> bytes:
    return bytes(c | 0x20 if 0x41 <= c <= 0x5A else c for c in b)


def ref_path_sort(items):
    """Порядок плагина с 2026-12-06 (sort.inc): каталог по пути от начала
    поиска — «\\» меньше любого знака (каталог раньше своих подкаталогов),
    латиница без регистра, при равном начале раньше короткое; в каталоге —
    имя (латиница без регистра), каталоги среди файлов; равные — в порядке
    обхода. Байт +35 панели не важен."""
    def path_key(rel):
        return bytes(0 if c == 0x5C else c for c in low(rel))
    return sorted(items, key=lambda it: (path_key(it[0]), low(it[1])))


# --- модель WC --------------------------------------------------------------

class Window:
    def __init__(self, desc):
        self.desc = bytes(desc)
        self.w, self.h = desc[4], desc[5]
        self.text = [bytearray(b' ' * self.w) for _ in range(self.h)]
        self.color = [bytearray(self.w) for _ in range(self.h)]


class WC:
    def __init__(self, fs, panel_dir, panel_path, keys, hei=25, eoc_early=False, sort=0, lang=0):
        self.fs, self.panel_dir, self.hei = fs, panel_dir, hei
        self.lang = lang                        # LANG WC при входе в плагин
        self.prints = []                        # (окно, строка, текст строки) после TXTPR
        self.sort = sort                        # байт +35 панели (Ctrl+F3..F6)
        self.panel_path = panel_path
        self.keys = list(keys)
        self.eoc_early = eoc_early
        self.windows = {}                       # IX -> Window (открытые)
        self.history = []                       # все открытые окна по порядку
        self.last = None
        self.active = None                      # активный каталог (Dir)
        self.enum = None                        # позиция NXTETY2 или None
        self.chain = None                       # (Dir, сектор) потока LOAD512
        self.cloned = False
        self.banks = {}
        self.mapped = TXT
        self.stats = {'nxtety2': 0, 'load512': 0, 'gdir': 0}
        self.armed = False

    # страницы окна #C000
    def map(self, cpu, page):
        if page == self.mapped:
            return
        self.banks[self.mapped] = bytes(cpu.memory[0xC000:0x10000])
        cpu.set_memory_block(0xC000, self.banks.get(page, bytes(0x4000)))
        self.mapped = page
        cpu.memory[WC_PG3] = page

    def bank(self, cpu, page):
        if page == self.mapped:
            return bytes(cpu.memory[0xC000:0x10000])
        return self.banks.get(page, bytes(0x4000))

    def out(self, cpu, port, value):
        assert port == 0x13AF, hex(port)
        assert cpu.memory[WC_PG3] == value, 'страница — без тени #6003'
        self.mapped_by_port = True
        self.banks[self.mapped] = bytes(cpu.memory[0xC000:0x10000])
        cpu.set_memory_block(0xC000, self.banks.get(value, bytes(0x4000)))
        self.mapped = value

    def key(self, name):
        """Клавиша приходит только в кадре ожидания (после HALT), одна на кадр;
        «SEARCH_ESC» — Esc, нажатый во время поиска (кадров там нет)."""
        if not self.keys:
            return False
        head = self.keys[0]
        if head == name and self.armed or name == 'ESC' and head == 'SEARCH_ESC':
            self.keys.pop(0)
            self.armed = False
            return True
        return False

    @staticmethod
    def flags(cpu, zero=False, carry=False):
        cpu.f = (0x40 if zero else 0) | (1 if carry else 0)

    def txtpr(self, m, win, hl, y, x):
        """TXTPR WC (L7828_80) для текстов плагина: #09 — смена цветов (знака
        не занимает), #0E — по центру строки окна: X=(ширина-длина)/2, длина —
        знаки от #10 до нуля. Строка D — внутри окна, рамки тоже (0 — верхняя,
        высота-1 — нижняя: так PRWOW выводит надпись +14)."""
        assert 0x8000 <= hl < 0xC000, hex(hl)
        assert 0 <= y < win.h, y
        while m[hl]:
            c = m[hl]
            if c == 0x0E:
                n, j = 0, hl + 1
                while m[j]:
                    assert m[j] >= 0x10 or m[j] == 0x09, hex(m[j])
                    n += m[j] >= 0x10
                    j += 1
                if 0 < n < win.w:
                    x = (win.w - n) // 2
            elif c >= 0x10:
                assert x < win.w, (y, x)
                win.text[y][x] = c
                x += 1
            else:
                assert c == 0x09, hex(c)
            hl += 1
        self.prints.append((win, y, bytes(win.text[y])))

    def handle(self, cpu):
        m = cpu.memory
        api = cpu.a
        alt_a = bytes(getattr(cpu, '_Z80State__alt_af'))[1]
        m[TIMER] = (m[TIMER] + 1) & 0xFF
        keymap = {16: 'SPACE', 17: 'UP', 18: 'DOWN', 19: 'LEFT', 20: 'RIGHT', 21: 'TAB',
                  22: 'ENTER', 23: 'ESC', 24: 'BS', 25: 'PGUP', 26: 'PGDN', 27: 'HOME',
                  28: 'END', 43: 'DEL'}
        if api == 0:
            assert alt_a < 7, alt_a
            self.map(cpu, PLUGIN_BASE + alt_a)
        elif api == 1:
            ix = cpu.ix
            desc = m[ix:ix + 22]
            assert ix not in self.windows, 'окно открыто дважды'
            assert desc[2] == 255 and desc[3] == 255, 'окно не по центру'
            win = Window(desc)
            self.windows[ix] = win
            self.history.append(win)
            foot = desc[14] | desc[15] << 8     # надпись нижней рамки
            if foot:
                self.txtpr(m, win, foot, win.h - 1, 0)
            self.map(cpu, TXT)
        elif api == 2:
            assert cpu.ix in self.windows, 'закрывается не открытое окно'
            del self.windows[cpu.ix]
            self.map(cpu, TXT)
        elif api == 3:
            win = self.windows[cpu.ix]
            text = bytes(m[cpu.hl:cpu.hl + cpu.bc])
            y, x = cpu.d, cpu.e
            assert 0 <= y < win.h and 0 <= x and x + len(text) <= win.w, (y, x, len(text))
            win.text[y][x:x + len(text)] = text
            self.last = (win, y, x, len(text))
            self.map(cpu, TXT)
        elif api == 4:
            win, y, x, n = self.last
            win.color[y][x:x + n] = bytes([alt_a]) * n
        elif api == 11:
            self.txtpr(m, self.windows[cpu.ix], cpu.hl, cpu.d, cpu.e)
            self.map(cpu, TXT)
        elif api == 15:
            pass
        elif api == 41:                         # Ctrl держится вместе с Shift
            hit = self.armed and bool(self.keys) and self.keys[0] == 'CTRL_SHIFT'
            self.flags(cpu, zero=not hit)
            return self.ret(cpu)
        elif api == 40:                         # Shift: Ctrl+Shift снимается здесь
            self.flags(cpu, zero=not self.key('CTRL_SHIFT'))
            return self.ret(cpu)
        elif api in keymap:
            self.flags(cpu, zero=not self.key(keymap[api]))
            return self.ret(cpu)
        elif api == 42:
            if self.armed and self.keys and isinstance(self.keys[0], int):
                cpu.a = self.keys.pop(0)
                self.armed = False
                self.flags(cpu)
            else:
                cpu.a = 0
                self.flags(cpu, zero=True)
            return self.ret(cpu)
        elif api == 45:
            hit = self.armed and bool(self.keys)
            self.flags(cpu, zero=not hit)
            if hit:
                self.keys.pop(0)
                self.armed = False
            return self.ret(cpu)
        elif api == 46:
            pass
        elif api == 57:
            if cpu.d == 0xFE:
                self.cloned = True
                self.active = self.panel_dir
                self.enum = 0
            elif cpu.d == 0xFF:
                assert self.cloned
                m[FOUND_CL:FOUND_CL + 4] = bytes(4)
                self.active, self.enum = self.fs.root, 0
            else:
                raise AssertionError('STREAM D=%02X' % cpu.d)
        elif api == 56:
            assert self.cloned and alt_a == 1
            cl = 0 if self.panel_dir is self.fs.root else self.panel_dir.cluster
            m[FOUND_CL:FOUND_CL + 4] = cl.to_bytes(4, 'little')
            self.active, self.enum = self.panel_dir, 0
        elif api == 63:
            assert self.cloned
            self.active = self.fs.dir_of(int.from_bytes(m[FOUND_CL:FOUND_CL + 4], 'little'))
            self.enum = 0
            self.stats['gdir'] += 1
        elif api == 58:
            assert self.enum is not None, 'NXTETY2 после LOAD512 без GLSTCAT'
            assert alt_a == 0x5C, alt_a             # размер, дата и время изменения
            self.stats['nxtety2'] += 1
            vis = self.active.visible()
            if self.enum >= len(vis):
                self.flags(cpu, zero=True)
                return self.ret(cpu)
            e = vis[self.enum]
            self.enum += 1
            out = (e.size.to_bytes(4, 'little') + e.date.to_bytes(2, 'little')
                   + e.time.to_bytes(2, 'little') + bytes([e.attr]) + e.name + b'\0')
            assert 0x8000 <= cpu.de and cpu.de + len(out) <= 0xC000
            m[cpu.de:cpu.de + len(out)] = out
            cpu.de += len(out)
            self.flags(cpu)
            return self.ret(cpu)
        elif api == 50:
            cl = int.from_bytes(m[BRRR:BRRR + 4], 'little')
            self.chain = [self.fs.dir_of(cl), 0]
            self.enum = None
            self.flags(cpu, zero=True)
            return self.ret(cpu)
        elif api == 48:
            assert cpu.b == 1 and 0x8000 <= cpu.hl <= 0xBE00
            self.enum = None
            self.stats['load512'] += 1
            d, pos = self.chain
            sectors = d.raw()
            if d.read_error_at is not None and pos == d.read_error_at:
                cpu.a = 0xFF
                self.flags(cpu, carry=True)
                return self.ret(cpu)
            if pos >= len(sectors):
                cpu.a = 0x0F
                self.flags(cpu)
                return self.ret(cpu)
            m[cpu.hl:cpu.hl + 512] = sectors[pos]
            cpu.hl += 512
            self.chain[1] = pos + 1
            last = pos + 1 == len(sectors)
            cpu.a = 0x0F if last and self.eoc_early else 0
            self.flags(cpu, zero=cpu.a == 0)
            return self.ret(cpu)
        else:
            raise AssertionError('API %d в PC=#%04X' % (api, cpu.pc))
        return self.ret(cpu)

    @staticmethod
    def ret(cpu):
        m = cpu.memory
        cpu.pc = m[cpu.sp] | m[cpu.sp + 1] << 8
        cpu.sp += 2


class Plugin:
    def __init__(self):
        path = BUILD / 'FIND.WMF'
        if not path.exists():
            raise unittest.SkipTest('нет build/FIND.WMF: сначала build.ps1 плагина')
        self.file = path.read_bytes()
        self.sym = symbols()
        self.halts = halts()
        assert self.halts, 'в листинге нет HALT'

    def run(self, wc, entry=0x17, limit=200000, ei=False, hooks=None):
        """ei — вход с разрешёнными прерываниями (иначе IFF1 = IFF2 = 0);
        hooks — {адрес: f(cpu)}: f вызывается раз, когда PC дошёл до адреса."""
        hooks = dict(hooks or {})
        cpu = z80.Z80Machine()
        m = cpu.memory
        cpu.set_memory_block(0x8000, self.file[512:])
        entry_pc = 0x8000
        if ei:
            entry_pc = EI_STUB
            m[EI_STUB:EI_STUB + 4] = b'\xfb\xc3\x00\x80'     # EI: JP #8000
        for a in hooks:
            cpu.set_breakpoint(a)
        for a in self.halts:                    # HALT — кадр: клавиша может прийти
            assert m[a] == 0x76
            cpu.set_breakpoint(a)
        m[HEI] = wc.hei
        m[WC_LANG] = wc.lang
        m[PANEL + 29] = 1
        m[PANEL + 35] = wc.sort
        start = 0x1010
        m[PANEL + 30:PANEL + 32] = start.to_bytes(2, 'little')
        m[PANEL + 32:PANEL + 34] = (start + len(wc.panel_path)).to_bytes(2, 'little')
        page = bytearray(0x4000)
        page[start:start + len(wc.panel_path) + 1] = wc.panel_path + b'\xFF'
        wc.banks[PATH_PAGE] = bytes(page)
        m[WC_PG3] = TXT
        cpu.set_output_callback(lambda port, value: wc.out(cpu, port, value))
        cpu.set_input_callback(lambda port: 0xFF)
        cpu.sp, cpu.pc, cpu.ix, cpu.a = STACK, entry_pc, PANEL, entry
        m[STACK:STACK + 2] = STOP.to_bytes(2, 'little')
        cpu.set_breakpoint(WLD)
        cpu.set_breakpoint(STOP)
        self.ticks = 0
        for _ in range(limit):
            cpu.ticks_to_stop = 1000000
            event = cpu.run()
            left = int.from_bytes(bytes(getattr(cpu, '_StateBase__ticks_to_stop')), 'little')
            self.ticks += 1000000 - left
            if not event & 2:
                continue
            if cpu.pc in hooks:
                at = cpu.pc
                hooks.pop(at)(cpu)
                cpu.clear_breakpoint(at)
                continue
            if cpu.pc == WLD:
                wc.handle(cpu)
                continue
            if cpu.pc in self.halts:
                wc.armed = True
                cpu.pc += 1
                continue
            if cpu.pc == STOP:
                break
            raise AssertionError('breakpoint #%04X' % cpu.pc)
        else:
            raise AssertionError('плагин не вернулся, PC=#%04X, ключи %r' % (cpu.pc, wc.keys))
        assert cpu.ix == PANEL and cpu.sp == STACK + 2
        self.cpu, self.wc = cpu, wc
        return cpu.a

    def results(self, full=False):
        cpu, wc, s = self.cpu, self.wc, self.sym
        m = cpu.memory
        res = b''.join(wc.bank(cpu, PLUGIN_BASE + 3 + i) for i in range(4))
        count = m[s['Count']] | m[s['Count'] + 1] << 8
        out = []
        for i in range(count):
            at = 0x10000 - 2 * (i + 1)
            rec = res[at] | res[at + 1] << 8
            pref = res[rec] | res[rec + 1] << 8
            attr = res[rec + 2]
            size = int.from_bytes(res[rec + 3:rec + 7], 'little')
            date = res[rec + 7] | res[rec + 8] << 8
            time = res[rec + 9] | res[rec + 10] << 8
            n = res[rec + 11]
            name = res[rec + 12:rec + 12 + n]
            assert (rec & 0x3FFF) + 12 + n <= 0x4000, 'запись через границу страницы'
            plen = res[pref] | res[pref + 1] << 8
            assert (pref & 0x3FFF) + 2 + plen <= 0x4000, 'путь через границу страницы'
            item = (res[pref + 2:pref + 2 + plen], name, attr, size)
            out.append(item + (date, time) if full else item)
        return out

    def var16(self, name):
        m = self.cpu.memory
        return m[self.sym[name]] | m[self.sym[name] + 1] << 8

    def goreq(self):
        m = self.cpu.memory
        g = self.sym['GOREQ'] if 'GOREQ' in self.sym else 0xBB00
        end = bytes(m[g:g + 0x400]).index(0xFF)
        name_end = bytes(m[g + end + 1:g + 0x400]).index(0)
        return bytes(m[g:g + end]), bytes(m[g + end + 1:g + end + 1 + name_end])


def fit(text: bytes, width: int) -> bytes:
    """Первые знаки, что помещаются; длиннее — первые width-3 и «...»."""
    return text if len(text) <= width else text[:width - 3] + b'...'


def fit_tail(text: bytes, width: int) -> bytes:
    """Длинный текст — «...» и последние width-3 знака."""
    return text if len(text) <= width else b'...' + text[len(text) - width + 3:]


def list_row(rel: bytes, name: bytes, attr: int, size: int) -> bytes:
    """Строка списка (74 знака): имя 30 (длинное — начало и «...»), путь 30
    (без «\\» в конце; длинный — «...» и конец), размер 10."""
    row = bytearray(b' ' * 74)
    row[1:1 + len(fit(name, 30))] = fit(name, 30)
    path = fit_tail(rel[:-1], 30) if rel else b''
    row[32:32 + len(path)] = path
    tail = b'<DIR>' if attr & 0x10 else str(size).encode()
    row[73 - len(tail):73] = tail
    return bytes(row)


def keys_for(mask: str):
    return list(mask.encode('cp866'))


# --- дерево для тестов -------------------------------------------------------

def sample_fs(rng=None):
    rng = rng or random.Random(5)
    fs = FS()
    root = fs.root
    root.entries.append(Ent('VOLUME', 0x08))
    games = fs.mkdir(root, 'GAMES')
    fs.file(root, 'readme.txt', 1234)
    fs.file(root, 'Doom.bak', 77, deleted=True)
    doom = fs.mkdir(games, 'Doom II', big=True)
    fs.file(doom, 'DOOM2.WAD', 14943400)
    fs.file(doom, 'doom.exe', 709905)
    saves = fs.mkdir(doom, 'Saves')
    for i in range(40):                       # каталог в несколько секторов
        fs.file(saves, 'doomsav%d.dsg' % i, 1000 + i)
    old = fs.mkdir(doom, 'old doom stuff')
    games.entries.append(Ent('deleted dir', 0x10, deleted=True))
    games.entries.append(Ent('weird', 0x18))
    fs.file(games, 'Игра Doom.txt', 5)
    fs.file(old, 'x', 1)
    tools = fs.mkdir(root, 'TOOLS')
    fs.file(tools, 'DOOMED.COM', 300)
    games.entries[2].garbage_hi = True          # «Doom II»: резервные биты кластера
    deep = tools
    for i in range(6):
        deep = fs.mkdir(deep, 'L%d' % i)
    fs.file(deep, 'deep doom', 9)
    games.after_end.append('junk')
    return fs, games


class FindTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plugin = Plugin()

    def test_header(self):
        f = self.plugin.file
        self.assertEqual(f[16:32], b'WildCommanderMDL')
        self.assertEqual(f[34], 7)
        self.assertEqual(f[197], 0x17)
        self.assertEqual(f[198:204], b'Find  ')
        self.assertEqual(int.from_bytes(f[228:230], 'little'), 0xBB00)
        self.assertEqual(f[165:197].rstrip(), b'File search')

    def test_other_entry_does_nothing(self):
        fs, games = sample_fs()
        wc = WC(fs, games, b'1:\\GAMES\\', [])
        self.assertEqual(self.plugin.run(wc, entry=3), 0)
        self.assertEqual(wc.history, [])

    def test_mask_against_reference(self):
        rng = random.Random(7)
        alphabet = b'abAB.?* 1\xa0\x80\xe0\x90\xf1\xf0'
        names = [b'DOOM.WAD', b'doom', b'a', b'.', b'x.y.z', b'\xa0\xe0\xf1', b'AbAb']
        for _ in range(300):
            names.append(bytes(rng.choice(b'abAB.1\xa0\x80\xe0\x90\xf1\xf0') for _ in
                               range(rng.randint(1, 12))))
        masks = [b'doom', b'*.wad', b'd??m', b'?', b'*', b'  ', b'a*b', b'*a*b*', b'\xa0',
                 b'**a', b'a b', b'?*?', b'.']
        for _ in range(200):
            masks.append(bytes(rng.choice(alphabet) for _ in range(rng.randint(1, 8))))
        short = 0
        for mask in masks:
            fs = FS()
            for n in names:
                fs.root.entries.append(Ent(n, 0x20))
            wc = WC(fs, fs.root, b'1:\\', list(mask) + ['ENTER', 'ESC', 'ESC'])
            self.assertEqual(self.plugin.run(wc), 0)
            got = [r[1] for r in self.plugin.results()]
            if signif(mask) < 2:                # поиск не начинается
                short += 1
                self.assertEqual(got, [], mask)
                self.assertEqual(wc.stats['nxtety2'], 0, mask)
                continue
            want = [it[1] for it in ref_path_sort(
                [(b'', n, 0x20, 0) for n in names if ref_match(mask, n)])]
            self.assertEqual(got, want, mask)
        self.assertGreater(short, 10)

    def search(self, mask, mode_drive=False, eoc_early=False, hei=25, extra=('ESC', 'ESC')):
        fs, games = sample_fs()
        keys = keys_for(mask)
        if mode_drive:
            keys += ['DOWN', 'RIGHT', 'UP']
        wc = WC(fs, games, b'1:\\GAMES\\', keys + ['ENTER'] + list(extra), hei=hei,
                eoc_early=eoc_early)
        code = self.plugin.run(wc)
        return fs, games, wc, code

    def test_current_folder_and_whole_drive(self):
        for eoc_early in (False, True):
            fs, games, wc, code = self.search('doom', eoc_early=eoc_early)
            self.assertEqual(code, 0)
            got = self.plugin.results()
            want = ref_path_sort(ref_search(games, b'doom'))
            self.assertEqual(got, want)
            self.assertGreater(len(want), 40)
            fs, games, wc, code = self.search('doom', mode_drive=True, eoc_early=eoc_early)
            got = self.plugin.results()
            self.assertEqual(got, ref_path_sort(ref_search(fs.root, b'doom')))
            self.assertIn((b'TOOLS\\L0\\L1\\L2\\L3\\L4\\L5\\', b'deep doom', 0x20, 9), got)
            self.assertEqual(self.plugin.var16('Skipped'), 0)

    def test_each_sector_read_at_most_twice(self):
        fs, games, wc, code = self.search('nothing-like-this')
        # проход B — только у каталогов с подкаталогами и только до последнего
        sectors = sum(len(d.raw()) for d in (games,) + tuple(
            e.sub for e in games.visible() if e.attr & 0x10 and e.name not in (b'.', b'..')))
        self.assertLessEqual(wc.stats['load512'], sectors * 2)
        self.assertEqual(self.plugin.var16('Count'), 0)

    def test_enter_goes_to_item(self):
        fs, games = sample_fs()
        want = ref_path_sort(ref_search(games, b'doom'))
        k = 5
        keys = keys_for('doom') + ['ENTER'] + ['DOWN'] * k + ['ENTER']
        wc = WC(fs, games, b'1:\\GAMES\\', keys)
        self.assertEqual(self.plugin.run(wc), 5)
        path, name = self.plugin.goreq()
        self.assertEqual((path, name), (b'1:\\GAMES\\' + want[k][0], want[k][1]))
        self.assertEqual(wc.windows, {}, 'окна не закрыты')
        # с корня
        keys = keys_for('deep') + ['DOWN', 'RIGHT', 'ENTER', 'END', 'ENTER']
        wc = WC(fs, games, b'1:\\GAMES\\', keys)
        self.assertEqual(self.plugin.run(wc), 5)
        self.assertEqual(self.plugin.goreq(),
                         (b'1:\\TOOLS\\L0\\L1\\L2\\L3\\L4\\L5\\', b'deep doom'))

    def test_root_item_and_navigation_keys(self):
        fs, games = sample_fs()
        keys = keys_for('oo') + ['DOWN', 'RIGHT', 'ENTER', 'PGDN', 'PGDN', 'PGUP', 'HOME',
                                 'DOWN', 'UP', 'UP', 'ENTER']
        wc = WC(fs, games, b'1:\\GAMES\\', keys)
        self.assertEqual(self.plugin.run(wc), 5)
        want = ref_path_sort(ref_search(fs.root, b'oo'))
        self.assertGreater(len(want), 40)        # две страницы списка
        self.assertEqual(self.plugin.goreq(), (b'1:\\' + want[0][0], want[0][1]))

    def test_windows_centered_and_list_height(self):
        for hei in (25, 30, 36):
            fs, games, wc, code = self.search('doom', hei=hei)
            kinds = [(w.w, w.h) for w in wc.history]
            self.assertIn((52, 8), kinds)
            self.assertIn((76, hei - LIST_GAP), kinds)
            for w in wc.history:
                self.assertEqual(w.desc[0] & 0x80, 0x80, 'без тени')
            lst = [w for w in wc.history if w.w == 76][0]
            self.assertEqual(lst.desc[10], 2)
            rows = hei - LIST_GAP - 4
            texts = [bytes(r) for r in lst.text]
            want = ref_path_sort(ref_search(games, b'doom'))
            for i in range(rows):
                self.assertEqual(texts[1 + i][1:75], list_row(*want[i][:4]), i)
            # курсор — первая строка, цветом курсора на всю ширину; папки —
            # жёлтым текстом на синем, файлы — белым
            self.assertEqual(set(lst.color[1][1:75]), {0xF0})
            for i in range(1, rows):
                want_col = 0x1E if want[i][2] & 0x10 else 0x1F
                self.assertEqual(set(lst.color[1 + i][1:75]), {want_col}, i)
            self.assertTrue(any(w[2] & 0x10 for w in want[1:rows]), 'нет папки в списке')
            # полоса прокрутки на правой рамке: найденного больше, чем строк
            self.assertEqual(lst.text[1][75], 0xDB)
            self.assertEqual(lst.text[2][75], 0xB0)
            # строка пути под разделителем
            info = texts[hei - LIST_GAP - 2]
            self.assertIn(b'1:\\GAMES\\' + want[0][0] + want[0][1], info)

    def test_empty_rows_after_folder(self):
        """Пустые строки за последним найденным — цветом окна, даже если
        последней была папка."""
        fs, games = sample_fs()
        keys = keys_for('stuff') + ['ENTER', 'ESC', 'ESC']
        wc = WC(fs, games, b'1:\\GAMES\\', keys)
        self.assertEqual(self.plugin.run(wc), 0)
        self.assertEqual([r[1] for r in self.plugin.results()], [b'old doom stuff'])
        lst = [w for w in wc.history if w.w == 76][0]
        self.assertEqual(set(lst.color[1][1:75]), {0xF0})
        for y in range(2, 25 - LIST_GAP - 3):
            self.assertEqual(set(lst.color[y][1:75]), {0x1F}, y)

    def test_mask_cursor_cell(self):
        """Маска — цветом окна (прежде у выбранного поля всё значение было
        белым и курсора не было); курсор — клетка за последним знаком цветом
        курсора, после правки горит сразу; маска полна — на «]». Выбрано
        «Search in» — курсора нет, значение «Search in» — цветом курсора."""
        fs, games = sample_fs()
        for mask, tail in (('zuma', b'_'), ('a' * 30, b']'), ('', b'_')):
            wc = WC(fs, games, b'1:\\GAMES\\', keys_for(mask) + ['ESC'])
            self.assertEqual(self.plugin.run(wc), 0)
            win = wc.history[0]
            row = bytes(win.text[2])
            at = row.index(b'[' + mask.encode()) + 1 + len(mask)
            self.assertEqual(row[at:at + 1], tail, mask)
            colors = bytes(win.color[2])
            self.assertEqual(colors[at], 0xF0, mask)
            self.assertEqual(set(colors[1:at] + colors[at + 1:win.w - 1]), {0x1F}, mask)
        wc = WC(fs, games, b'1:\\GAMES\\', keys_for('zuma') + ['TAB', 'ESC'])
        self.assertEqual(self.plugin.run(wc), 0)
        win = wc.history[0]
        self.assertEqual(set(bytes(win.color[2])[1:win.w - 1]), {0x1F})
        row = bytes(win.text[3])
        v = row.index(b'< Current folder >')
        self.assertEqual(set(bytes(win.color[3])[v:v + 18]), {0xF0})

    def test_static_texts_centered(self):
        fs, games, wc, code = self.search('doom')
        mask_win = wc.history[0]
        hint = bytes(mask_win.text[5][1:51])
        left = len(hint) - len(hint.lstrip())
        right = len(hint) - len(hint.rstrip())
        self.assertEqual(left, right, hint)
        self.assertIn(b'Name mask ... [doom', bytes(mask_win.text[2]))
        self.assertIn(b'< Current folder >', bytes(mask_win.text[3]))

    def test_lang_switch(self):
        """Ctrl+Shift в окне маски — как в F6 (L7143_20 PS2P): LANG WC
        (#781A) 0 <-> 1. Язык — в начале подсказки нижней рамки, ровно по
        центру (отступы по 2), меняется на месте; в маску знак не попадает;
        работает и при выбранном «Search in». Окно открывается с тем языком,
        с которым пришли. Русская маска находит русское имя."""
        foot = b'  %s  Up/Down - field  Enter - search  Esc - exit  '

        def footers(wc):
            win = wc.history[0]
            self.assertEqual((win.w, win.h), (52, 8))
            return [t for w, y, t in wc.prints if w is win and y == win.h - 1]

        fs, games = sample_fs()
        keys = ['CTRL_SHIFT'] + keys_for('игра') + ['ENTER', 'ESC', 'ESC']
        wc = WC(fs, games, b'1:\\GAMES\\', keys)
        self.assertEqual(self.plugin.run(wc), 0)
        self.assertEqual(self.plugin.cpu.memory[WC_LANG], 1)
        self.assertEqual(footers(wc), [foot % b'ENG', foot % b'RUS'])
        self.assertIn(b'[' + 'игра'.encode('cp866') + b'_', bytes(wc.history[0].text[2]))
        self.assertEqual([r[1] for r in self.plugin.results()], ['Игра Doom.txt'.encode('cp866')])

        keys = ['CTRL_SHIFT'] + keys_for('x') + ['TAB', 'CTRL_SHIFT', 'TAB', 'ESC']
        wc = WC(fs, games, b'1:\\GAMES\\', keys, lang=1)
        self.assertEqual(self.plugin.run(wc), 0)
        self.assertEqual(self.plugin.cpu.memory[WC_LANG], 1)
        self.assertEqual(footers(wc), [foot % b'RUS', foot % b'ENG', foot % b'RUS'])
        self.assertIn(b'Name mask ... [x___', bytes(wc.history[0].text[2]))
        self.assertEqual(wc.keys, [])

    def test_nothing_found_then_exit(self):
        fs, games = sample_fs()
        keys = keys_for('zzz') + ['ENTER', 'ANY', 'ESC']
        wc = WC(fs, games, b'1:\\GAMES\\', keys)
        self.assertEqual(self.plugin.run(wc), 0)
        texts = [bytes(r) for w in wc.history for r in w.text]
        self.assertTrue(any(b'Nothing found for' in t for t in texts))
        self.assertTrue(any(b'*ZZZ*' in t for t in texts))

    # 2026-12-06: прерывания на выходе — как на входе (окна ждут кадр с EI;
    # прежде вход с DI возвращался в WC с EI)
    def test_interrupts_restored(self):
        for ei in (False, True):
            with self.subTest(ei=ei):
                fs, games = sample_fs()
                wc = WC(fs, games, b'1:\\GAMES\\', keys_for('zzz') + ['ENTER', 'ANY', 'ESC'])
                self.assertEqual(self.plugin.run(wc, ei=ei), 0)
                self.assertEqual(iff1(self.plugin.cpu), int(ei))

    # Ложный P/V у LD A,I (NMOS Z80: IRQ в ту же минуту): вход с EI, P/V=0,
    # а обработчик IM2 WC успел увеличить TIMER — выход всё равно с EI
    def test_false_pv_on_ld_a_i(self):
        def irq(c):
            c.f &= ~0x04
            c.memory[TIMER] = (c.memory[TIMER] + 1) & 0xFF

        sites = ld_a_i()
        self.assertTrue(sites, 'в листинге нет LD A,I')
        fs, games = sample_fs()
        wc = WC(fs, games, b'1:\\GAMES\\', keys_for('zzz') + ['ENTER', 'ANY', 'ESC'])
        self.assertEqual(self.plugin.run(wc, ei=True, hooks={a + 2: irq for a in sites}), 0)
        self.assertEqual(iff1(self.plugin.cpu), 1)

    def test_read_error_reports_and_lists(self):
        fs, games = sample_fs()
        doom = [e.sub for e in games.visible() if e.name == b'Doom II'][0]
        doom.read_error_at = 0
        keys = keys_for('doom') + ['ENTER', 'ANY', 'ESC', 'ESC']
        wc = WC(fs, games, b'1:\\GAMES\\', keys)
        self.assertEqual(self.plugin.run(wc), 0)
        self.assertEqual(self.plugin.cpu.memory[self.plugin.sym['StopWhy']], 2)
        modal = [w for w in wc.history if w.desc[6] == 0x2F]
        self.assertTrue(modal)
        self.assertIn(b'Read error', bytes(modal[0].text[2]))

    def test_pending_overflow_and_page_crossing(self):
        fs = FS()
        big = fs.mkdir(fs.root, 'BIG')
        for i in range(160):                    # 160 * (7+250) > 32 КиБ
            d = fs.mkdir(big, ('D%03d' % i).ljust(250, 'x'))
            fs.file(d, 'hit%d' % i, i)
        wc = WC(fs, fs.root, b'1:\\', keys_for('hit') + ['ENTER', 'ANY', 'ESC', 'ESC'])
        self.assertEqual(self.plugin.run(wc), 0)
        got = self.plugin.results()
        skipped = self.plugin.var16('Skipped')
        self.assertGreater(skipped, 0)
        self.assertEqual(len(got) + skipped, 160)
        want = ref_search(fs.root, b'hit')
        self.assertEqual(got, ref_path_sort(want[:len(got)]))
        warn = [w for w in wc.history if w.desc[6] == 0x2F]
        self.assertIn(b'Folders not searched: %d' % skipped, bytes(warn[0].text[2]))

    def test_results_memory_full(self):
        fs = FS()
        for i in range(400):
            fs.file(fs.root, ('f%04d' % i).ljust(200, 'y'), i)
        wc = WC(fs, fs.root, b'1:\\', keys_for('f0') + ['ENTER', 'ANY', 'END', 'ESC', 'ESC'])
        self.assertEqual(self.plugin.run(wc), 0)
        got = self.plugin.results()
        self.assertEqual(self.plugin.cpu.memory[self.plugin.sym['StopWhy']], 3)
        self.assertGreater(len(got), 250)
        self.assertEqual(got, ref_path_sort(ref_search(fs.root, b'f0')[:len(got)]))

    def test_esc_stops_search(self):
        fs = FS()
        for i in range(300):
            fs.file(fs.root, 'nn%d' % i, i)
        wc = WC(fs, fs.root, b'1:\\', keys_for('nn') + ['ENTER', 'SEARCH_ESC', 'ESC', 'ESC'])
        self.assertEqual(self.plugin.run(wc), 0)
        self.assertEqual(self.plugin.cpu.memory[self.plugin.sym['StopWhy']], 1)
        got = self.plugin.results()
        self.assertLess(len(got), 300)
        self.assertEqual(got, ref_path_sort(ref_search(fs.root, b'nn')[:len(got)]))

    def test_short_mask_not_searched(self):
        """Меньше двух значащих знаков (не «*», пробел, «?») — Enter поиск не
        начинает: строка подсказки — красная, до следующей правки маски."""
        fs, games = sample_fs()
        for mask in ['', 'd', '*d', 'd?', '? *d ', '**', '?', 'd*?*', '??']:
            wc = WC(fs, games, b'1:\\GAMES\\', keys_for(mask) + ['ENTER', 'ESC'])
            self.assertEqual(self.plugin.run(wc), 0, mask)
            self.assertEqual(wc.stats['nxtety2'] + wc.stats['load512'], 0, mask)
            self.assertEqual(len(wc.history), 1, mask)
            win = wc.history[0]
            row = bytes(win.text[5][1:51])
            self.assertEqual(row.strip(), b'Enter at least 2 characters', mask)
            left, right = len(row) - len(row.lstrip()), len(row) - len(row.rstrip())
            self.assertIn(right - left, (0, 1), mask)
            self.assertEqual(set(win.color[5][1:51]), {0x2F}, mask)
        # правка маски возвращает подсказку; с двумя значащими — поиск
        keys = keys_for('d') + ['ENTER'] + keys_for('o') + ['ENTER', 'ESC', 'ESC']
        wc = WC(fs, games, b'1:\\GAMES\\', keys)
        self.assertEqual(self.plugin.run(wc), 0)
        self.assertEqual(self.plugin.results(), ref_path_sort(ref_search(games, b'do')))
        win = wc.history[0]
        self.assertIn(b'* or space - any characters', bytes(win.text[5]))
        self.assertEqual(set(win.color[5][1:51]), {0x1F})
        # Backspace и Delete — тоже правка
        keys = keys_for('d') + ['ENTER', 'BS', 'ESC']
        wc = WC(fs, games, b'1:\\GAMES\\', keys)
        self.assertEqual(self.plugin.run(wc), 0)
        self.assertIn(b'* or space - any characters', bytes(wc.history[0].text[5]))

    def sort_fs(self, rng):
        """Дерево для сортировки: совпадающие имена, размеры и даты, регистр,
        точки, кириллица, расширения разной длины, каталоги среди файлов."""
        fs = FS()
        stems = [b'doom', b'DOOM', b'Doom', b'a', b'A', b'_x', b'zz', b'\xa0\xe0',
                 b'\x80\x90', b'.hidden', b'readme', b'a.b.c', b'x.', b'Long name here',
                 b'file10', b'file9', b'FILE9']
        exts = [b'', b'.txt', b'.TXT', b'.Wad', b'.jpeg', b'.c', b'.tx_', b'.\xa0\xa1', b'.']
        dirs = [fs.root]
        for _ in range(6):
            parent = rng.choice(dirs)
            dirs.append(fs.mkdir(parent, rng.choice(stems) + b'~~' + bytes([0x30 + len(dirs)])))
            dirs[-1].parent_entry = parent.entries[-1]
        for d in dirs[1:]:
            d.parent_entry.date = rng.choice([0x5A21, 0x5B01, 0x5A21])
            d.parent_entry.time = rng.choice([0, 0x6000, 0x6001])
        for _ in range(140):
            d = rng.choice(dirs)
            name = rng.choice(stems) + b'~~' + rng.choice(exts)
            fs.file(d, name, rng.choice([0, 1, 255, 256, 70000, 0x01000000, 255]),
                    date=rng.choice([0x5A21, 0x5A22, 0x5B21, 0x0021, 0xFFFF]),
                    time=rng.choice([0, 0x0001, 0x6000, 0xFFFF]))
        return fs

    def sorted_run(self, fs, mask, keys_after=('ESC', 'ESC'), sort=0):
        """Поиск от корня; такты сортировки — от входа в SortResults до
        входа в Report (вызов сразу за ней)."""
        marks = {}
        p = self.plugin
        hooks = {p.sym['SortResults']: lambda c: marks.__setitem__('in', p.ticks),
                 p.sym['Report']: lambda c: marks.__setitem__('out', p.ticks)}
        wc = WC(fs, fs.root, b'1:\\', keys_for(mask) + ['ENTER'] + list(keys_after), sort=sort)
        code = p.run(wc, hooks=hooks)
        return wc, code, marks['out'] - marks['in']

    def test_sort_by_full_path(self):
        """Каталог по пути, в каталоге — имя; байт +35 панели (её сортировка)
        больше не влияет. Ранг каталога — на месте даты записи."""
        rng = random.Random(11)
        fs = self.sort_fs(rng)
        base = ref_search(fs.root, b'~~')
        self.assertGreater(len(base), 140)
        want = ref_path_sort(base)
        self.assertNotEqual(want, base, 'порядок не изменился: тест слабый')
        for mode in (0, 1, 2, 3, 4, 5, 0xFF):
            wc, code, cost = self.sorted_run(fs, '~~', sort=mode)
            self.assertEqual(code, 0)
            self.assertEqual(self.plugin.results(), want, mode)
        # Enter после сортировки — тот объект, что под курсором
        k = 37
        wc = WC(fs, fs.root, b'1:\\', keys_for('~~') + ['ENTER'] + ['DOWN'] * k + ['ENTER'])
        self.assertEqual(self.plugin.run(wc), 5)
        self.assertEqual(self.plugin.goreq(), (b'1:\\' + want[k][0], want[k][1]))

    def test_path_order_backslash_first(self):
        """«\\» меньше любого знака: «a~~\\b~~» раньше «a~~ b», каталог —
        раньше своих подкаталогов, найденное в начале поиска — первым; имена
        без учёта регистра латиницы, каталог среди файлов по имени."""
        fs = FS()
        fs.file(fs.root, 'zz~~.txt', 1)
        a = fs.mkdir(fs.root, 'a~~')
        ab = fs.mkdir(fs.root, 'a~~ b')
        fs.file(fs.root, 'A~~.txt', 2)
        b = fs.mkdir(a, 'b~~')
        fs.file(b, 'c~~.txt', 3)
        fs.file(ab, 'd~~.txt', 4)
        fs.file(a, 'Z~~', 5)
        wc, code, cost = self.sorted_run(fs, '~~')
        got = [(r[0], r[1]) for r in self.plugin.results()]
        self.assertEqual(got, [
            (b'', b'a~~'), (b'', b'a~~ b'), (b'', b'A~~.txt'), (b'', b'zz~~.txt'),
            (b'a~~\\', b'b~~'), (b'a~~\\', b'Z~~'),
            (b'a~~\\b~~\\', b'c~~.txt'),
            (b'a~~ b\\', b'd~~.txt')])
        self.assertEqual(got, [(r[0], r[1]) for r in
                               ref_path_sort(ref_search(fs.root, b'~~'))])

    def test_long_path_shows_its_end(self):
        """Путь — второй колонкой; длиннее 30 знаков — «...» и конец."""
        fs = FS()
        d = fs.root
        for part in ('flashpenteva_aaa', 'ay_music', 'authors_rus', 'm.p', '1995'):
            d = fs.mkdir(d, part)
        fs.file(d, 'MELODY BY M.P.COMP3.stc', 1829)
        wc, code, cost = self.sorted_run(fs, 'mp3')
        lst = [w for w in wc.history if w.w == 76][0]
        row = bytes(lst.text[1][1:75])
        self.assertEqual(row, list_row(b'flashpenteva_aaa\\ay_music\\authors_rus\\m.p\\1995\\',
                                       b'MELODY BY M.P.COMP3.stc', 0x20, 1829))
        self.assertTrue(row.startswith(b' MELODY BY M.P.COMP3.stc'), row)
        self.assertEqual(row[31:62], b' ..._music\\authors_rus\\m.p\\1995')

    def test_sort_small_counts(self):
        for n in (0, 1, 2, 3):
            fs = FS()
            for i in range(n):
                fs.file(fs.root, 'qq%d' % (n - i), i)
            keys = keys_for('qq') + ['ENTER'] + (['ANY'] if n == 0 else ['ESC']) + ['ESC']
            wc = WC(fs, fs.root, b'1:\\', keys)
            self.assertEqual(self.plugin.run(wc), 0)
            got = self.plugin.results()
            self.assertEqual(got, ref_path_sort(ref_search(fs.root, b'qq')), n)

    def test_sort_all_pages_and_time(self):
        """Найденное во всех четырёх страницах (записи и пути), больше 256 —
        строка «Sorting found items»; такты сортировки на 14 МГц: каталогов
        мало (12) и много (у каждого найденного свой, пути — в разных
        страницах)."""
        rng = random.Random(3)
        fs = FS()
        dirs = [fs.mkdir(fs.root, 'D%02d' % i) for i in range(12)]
        for i in range(1800):
            name = 'nm%05d' % rng.randrange(100000) + 'x' * rng.randrange(0, 18)
            fs.file(rng.choice(dirs), name + rng.choice(['.a', '.bb', '']), rng.randrange(5000),
                    date=rng.randrange(0x10000), time=rng.randrange(0x10000))
        base = ref_search(fs.root, b'nm')
        self.assertEqual(len(base), 1800)
        wc, code, cost = self.sorted_run(fs, 'nm')
        self.assertEqual(code, 0)
        self.assertEqual(self.plugin.cpu.memory[self.plugin.sym['StopWhy']], 0)
        self.assertEqual(self.plugin.results(), ref_path_sort(base))
        texts = [bytes(r) for w in wc.history for r in w.text]
        self.assertTrue(any(b'Sorting found items' in t for t in texts))
        top = self.plugin.var16('ResTop')
        self.assertGreater(top, 0xC000, 'найденное не дошло до четвёртой страницы')
        print('сортировка 1800 в 12 каталогах: %.2f с на 14 МГц' % (cost / 14e6))
        self.assertLess(cost / 14e6, 3.0)
        # у каждого найденного свой каталог: путей столько же, сколько записей
        fs = FS()
        rng = random.Random(4)
        tops = [fs.mkdir(fs.root, 'T%02d' % i) for i in range(30)]
        for i in range(900):
            d = fs.mkdir(rng.choice(tops), 'sub%05d' % rng.randrange(100000) + 'y' * rng.randrange(20))
            fs.file(d, 'nm%d' % i, i)
        base = ref_search(fs.root, b'nm')
        wc, code, cost = self.sorted_run(fs, 'nm')
        self.assertEqual(code, 0)
        self.assertEqual(self.plugin.results(), ref_path_sort(base))
        print('сортировка 900 в 900 каталогах: %.2f с на 14 МГц' % (cost / 14e6))
        self.assertLess(cost / 14e6, 3.0)


if __name__ == '__main__':
    unittest.main()

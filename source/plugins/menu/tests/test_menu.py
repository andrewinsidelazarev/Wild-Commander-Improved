"""MENU.WMF на Z80 против модели WC и каталогов WC и WC/MENU.

Плагин (build/MENU.WMF) работает целиком: окна, клавиши, страницы и файловые
API WC подменены моделью. После каждого вызова WC модель ставит в окно #C000
свою страницу — плагин обязан вернуть страницу данных сам (тень #6003 и порт).
Клавиши приходят только в кадре ожидания (после HALT), одна на кадр. Перед
каждой нажатой клавишей модель снимает копию открытых окон — так видно, что
было на экране в ту минуту.

Меню F2 (вход #12) — тот же код, что был в FILE_CR.WMF: он читает wc.mnu,
записанный редактором, и разбирает его своим PARSMNU — так проверяется, что
F2 понимает то, что пишет редактор.
"""
from pathlib import Path
import re
import unittest

import z80

HERE = Path(__file__).resolve().parent
BUILD = HERE.parent / 'build'
WLD = 0x6006
STOP = 0x7F00
STACK = 0x7E00
PANEL = 0x7EA0
HEI = 0x600E
WC_PG3 = 0x6003
FOUND_CL = 0x7F30
EI_STUB = 0x7F10
TXT = 0x00                     # «своя» страница WC в окне #C000
PLUGIN_BASE = 0x61              # физическая страница 0 плагина
WIN_W = 62
TEXT_W = 60
F2_INNER = 40                   # окно меню F2 изнутри (F2WIDTH)
CAPTION_MAX = F2_INNER - 3      # «K: » и подпись — не шире окна F2


def symbols():
    text = (BUILD / 'MENU.sym').read_text(encoding='utf-8')
    return {m[1]: int(m[2], 16) for line in text.splitlines()
            if (m := re.match(r'^([^:]+):\s+EQU\s+(0x[0-9A-Fa-f]+)$', line))}


def halts():
    found = []
    for line in (BUILD / 'MENU.lst').read_text(encoding='utf-8', errors='replace').splitlines():
        m = re.match(r'^\s*\d+\+?\s+([0-9A-F]{4})\s+76\s+HALT', line)
        if m:
            found.append(int(m[1], 16))
    return found


def ld_a_i():
    """Адреса команд LD A,I (ED 57) в листинге."""
    found = []
    for line in (BUILD / 'MENU.lst').read_text(encoding='utf-8', errors='replace').splitlines():
        m = re.match(r'^\s*\d+\+*\s*([0-9A-F]{4})\s+ED 57\s+LD A,I\b', line)
        if m:
            found.append(int(m[1], 16))
    return found


def low(b):
    return bytes(c | 0x20 if 0x41 <= c <= 0x5A else c for c in b)


def fold(b):
    """Имя без регистра — как сравнивает ядро (ACS, CORE32.ASM): латиница и
    кириллица CP866 — заглавной, «ё» — «Ё»."""
    out = []
    for c in b:
        if 0x61 <= c <= 0x7A or 0xA0 <= c <= 0xAF:
            c -= 0x20
        elif 0xE0 <= c <= 0xEF:
            c -= 0x50
        elif c == 0xF1:
            c = 0xF0
        out.append(c)
    return bytes(out)


# --- каталоги -----------------------------------------------------------------

class Node:
    def __init__(self, fs, name, is_dir=False, data=b''):
        self.name = name.encode('cp866') if isinstance(name, str) else name
        self.alias = None                       # короткое имя 8.3, если задано
        self.is_dir = is_dir
        self.data = bytearray(data)
        self.children = []
        self.parent = None                      # у корня «..» нет
        self.cluster = fs.new_cluster()

    def named(self, name):
        """Поиск ядра находит запись и по длинному имени, и по короткому."""
        return fold(self.name) == fold(name) or \
            (self.alias is not None and fold(self.alias) == fold(name))

    def find(self, name, want_dir):
        for n in self.children:
            if n.named(name) and n.is_dir == want_dir:
                return n
        return None

    def get(self, name):
        name = name.encode('cp866') if isinstance(name, str) else name
        for n in self.children:
            if n.named(name):
                return n
        return None


class FS:
    def __init__(self, mnu=None, files=(), menu_dir=True, wc_dir=True):
        self.next_cl = 3
        self.root = Node(self, b'', True)
        self.wc = None
        self.menu = None
        if wc_dir:
            self.wc = self.add(self.root, 'WC', True)
            if mnu is not None:
                self.add(self.wc, 'wc.mnu', data=mnu)
            self.add(self.wc, 'wc.ini', data=b'Wild Commander\r')
            if menu_dir:
                self.menu = self.add(self.wc, 'MENU', True)
                for f in files:
                    if f.endswith('\\'):
                        self.add(self.menu, f[:-1], True)
                    else:
                        self.add(self.menu, f, data=bytes(700))

    def new_cluster(self):
        self.next_cl += 1
        return self.next_cl

    def add(self, parent, name, is_dir=False, data=b''):
        n = Node(self, name, is_dir, data)
        n.parent = parent
        parent.children.append(n)
        return n

    def put(self, path, data=b''):
        """Файл (или каталог, путь кончается «\\») от корня, каталоги по пути —
        сами: put('GAMES\\\\VDAC4\\\\_Q2.spg')."""
        node = self.root
        parts = path.split('\\')
        for i, part in enumerate(parts):
            if not part:
                break
            last = i == len(parts) - 1
            child = node.get(part)
            if child is None:
                child = self.add(node, part, not last, data=data if last else b'')
            node = child
        return node

    def exists(self, path):
        """Файл по пути от каталога WC — как его ищет поиск ядра (FENTRY)."""
        node = self.wc
        parts = path.split(b'\\')
        for i, part in enumerate(parts):
            want_dir = i < len(parts) - 1
            if node is None:
                return False
            if part == b'..':
                node = node.parent if want_dir else None
            else:
                node = node.find(part, want_dir)
        return node is not None

    def mnu(self):
        n = self.wc.get('wc.mnu')
        return None if n is None else bytes(n.data)

    def names(self):
        return sorted(n.name for n in self.wc.children)


# --- модель WC ----------------------------------------------------------------

def markup(m, at):
    """Строка с разметкой WC (#0E — по центру, #09 — цвета местами) — текст."""
    if not at:
        return None
    raw = bytes(m[at:at + 300])
    raw = raw[:raw.index(0)]
    return raw.replace(b'\x0e', b'').replace(b'\x09', b'')


class Window:
    def __init__(self, ix, desc, title=None, foot=None):
        self.ix = ix
        self.desc = bytes(desc)
        self.w, self.h = desc[4], desc[5]
        self.text = [bytearray(b' ' * self.w) for _ in range(self.h)]
        self.color = [bytearray(self.w) for _ in range(self.h)]
        self.title, self.foot = title, foot      # заголовок и подсказка рамки
        for y, t in ((0, title), (self.h - 1, foot)):
            if t:
                x = (self.w - len(t)) // 2
                self.text[y][x:x + len(t)] = t

    def copy(self):
        w = Window(self.ix, self.desc)
        w.text = [bytearray(r) for r in self.text]
        w.color = [bytearray(r) for r in self.color]
        w.title, w.foot = self.title, self.foot
        return w

    def row(self, y):
        return bytes(self.text[y][1:self.w - 1])


class WC:
    KEYMAP = {16: 'SPACE', 17: 'UP', 18: 'DOWN', 22: 'ENTER', 23: 'ESC', 24: 'BACKSPACE',
              25: 'PGUP', 26: 'PGDN', 27: 'HOME', 28: 'END', 30: 'F2', 32: 'F4', 33: 'F5',
              34: 'F6', 85: 'INS'}

    def __init__(self, fs, keys, hei=25, no_device=False, fentry_error=(),
                 rename_ff=False, rename_fail=False, enum_stop=None, short_chain=None,
                 fail_calls=(), gfile_fail=(), seed=None):
        self.fs, self.hei = fs, hei
        self.keys = list(keys)
        self.no_device = no_device
        self.fentry_error = set(fentry_error)   # имена (строчными), чей поиск — ошибка
        self.rename_ff = rename_ff
        self.rename_fail = rename_fail
        # Отказы носителя, как их отдаёт API: enum_stop — API 58 на записи с
        # этим номером отвечает «конец» (отказ чтения каталога: ABT плагину
        # не виден); short_chain — {имя строчными: секторов в цепочке};
        # fail_calls — {(API, номер его вызова)}: отказ этого вызова;
        # gfile_fail — имена, чей GFILE отказывает (CF=1).
        self.enum_stop = enum_stop
        self.short_chain = dict(short_chain or {})
        self.fail_calls = set(fail_calls)
        self.gfile_fail = set(gfile_fail)
        # seed — {адрес: байты}: то, что осталось в памяти от прежнего запуска
        # (буферы плагин при входе не чистит); кладётся перед первым LOAD512.
        self.seed = dict(seed or {})
        self.api_count = {}
        self.windows = {}
        self.history = []
        self.snaps = []                         # (клавиша, {ix: копия окна})
        self.last = None
        self.armed = False
        self.active = None
        self.found = None
        self.stream = None
        self.enum = None
        self.banks = {}
        self.mapped = TXT
        self.yn = None
        self.yn_calls = []
        self.reads = []                         # (имя файла, секторов)
        self.calls = []
        self.typed = []                         # (A' API 42, знак) взятых знаков
        self.priat_refused = 0                  # PRIAT не при текстовой странице

    # окно #C000
    def map(self, cpu, page):
        if page == self.mapped:
            cpu.memory[WC_PG3] = page
            return
        self.banks[self.mapped] = bytes(cpu.memory[0xC000:0x10000])
        cpu.set_memory_block(0xC000, self.banks.get(page, bytes(0x4000)))
        self.mapped = page
        cpu.memory[WC_PG3] = page

    def out(self, cpu, port, value):
        assert port == 0x13AF, hex(port)
        assert cpu.memory[WC_PG3] == value, 'страница — без тени #6003'
        self.banks[self.mapped] = bytes(cpu.memory[0xC000:0x10000])
        cpu.set_memory_block(0xC000, self.banks.get(value, bytes(0x4000)))
        self.mapped = value

    def chain_sectors(self, node):
        return self.short_chain.get(low(node.name), (len(node.data) + 511) // 512)

    def snapshot(self, name):
        self.snaps.append((name, {ix: w.copy() for ix, w in self.windows.items()}))

    def key(self, name):
        if self.armed and self.keys and self.keys[0] == name:
            self.snapshot(name)
            self.keys.pop(0)
            self.armed = False
            return True
        return False

    @staticmethod
    def flags(cpu, zero=False, carry=False):
        cpu.f = (0x40 if zero else 0) | (1 if carry else 0)

    def query(self, cpu, at):
        """[тип][путь,0] -> (тип, путь)."""
        m = cpu.memory
        end = bytes(m[at + 1:at + 300]).index(0)
        return m[at], bytes(m[at + 1:at + 1 + end])

    def lookup(self, kind, path):
        """Путь от активного каталога, как L6011_217 ядра: промежуточные —
        каталоги; последний — kind, если часть одна, иначе признак 0 (только
        файлы: «a\\b» каталогом не найти); «..» — каталог выше (у корня его
        нет)."""
        node = self.active
        parts = path.split(b'\\')
        for i, part in enumerate(parts):
            last = i == len(parts) - 1
            if last:
                want_dir = kind == 0x10 and len(parts) == 1
            else:
                want_dir = True
            if node is None:
                return None
            if part == b'..':
                node = node.parent if want_dir else None
            else:
                node = node.find(part, want_dir)
        return node

    def listing(self, mask):
        """Записи API 58 активного каталога: (признак, имя). Маска 1 — только
        файлы; 0 — всё, в подкаталоге первыми «.» и «..»."""
        kids = self.active.children
        if mask == 1:
            return [(0x20, n.name) for n in kids if not n.is_dir]
        dots = [] if self.active is self.fs.root else [(0x10, b'.'), (0x10, b'..')]
        return dots + [(0x10 if n.is_dir else 0x20, n.name) for n in kids]

    def handle(self, cpu):
        m = cpu.memory
        api = cpu.a
        alt_a = bytes(getattr(cpu, '_Z80State__alt_af'))[1]
        self.calls.append(api)
        self.api_count[api] = n = self.api_count.get(api, 0) + 1
        if api == 48 and n == 1:
            for at, value in self.seed.items():
                m[at:at + len(value)] = value
        if (api, n) in self.fail_calls:
            assert api in (48, 49, 59, 72, 74, 75), api
            self.enum = None
            cpu.a = 1 if api == 72 else 0
            self.flags(cpu, zero=api in (59, 74, 75), carry=api in (48, 49, 59))
            self.map(cpu, TXT)
            return self.ret(cpu)
        if api == 0:
            if alt_a == 0xFE:
                self.map(cpu, TXT)
            else:
                assert alt_a < 2, alt_a
                self.map(cpu, PLUGIN_BASE + alt_a)
            return self.ret(cpu)
        if api in self.KEYMAP:
            self.flags(cpu, zero=not self.key(self.KEYMAP[api]))
            return self.ret(cpu)
        if api == 41:                           # Ctrl: «CTRLSHIFT» — оба нажаты
            self.flags(cpu, zero=not (self.armed and self.keys
                                      and self.keys[0] == 'CTRLSHIFT'))
            return self.ret(cpu)
        if api == 40:                           # Shift — после Ctrl, берёт клавишу
            self.flags(cpu, zero=not self.key('CTRLSHIFT'))
            return self.ret(cpu)
        if api == 42:
            assert alt_a in (0, 1), 'KBSCN: A\'=%02X' % alt_a
            if self.armed and self.keys and isinstance(self.keys[0], int):
                self.snapshot(self.keys[0])
                cpu.a = self.keys.pop(0)
                self.typed.append((alt_a, cpu.a))
                self.armed = False
                self.flags(cpu)
            else:
                cpu.a = 0
                self.flags(cpu, zero=True)
            return self.ret(cpu)
        if api in (46, 47, 6, 7):
            return self.ret(cpu)
        if api == 1:
            ix = cpu.ix
            desc = m[ix:ix + 22]
            assert ix not in self.windows, 'окно открыто дважды'
            win = Window(ix, desc, markup(m, desc[12] | desc[13] << 8),
                         markup(m, desc[14] | desc[15] << 8))
            self.windows[ix] = win
            self.history.append(win)
        elif api == 11:
            win = self.windows[cpu.ix]
            raw = bytes(m[cpu.hl:cpu.hl + 300])
            raw = raw[:raw.index(0)]
            text = markup(m, cpu.hl)
            y = cpu.d
            x = (win.w - len(text)) // 2 if raw.startswith(b'\x0e') else cpu.e
            assert y == win.h - 1, 'TXTPR — только подсказка нижней рамки'
            win.text[y][x:x + len(text)] = text
            win.foot = text
        elif api == 2:
            assert cpu.ix in self.windows, 'закрывается не открытое окно'
            del self.windows[cpu.ix]
        elif api == 3:
            win = self.windows[cpu.ix]
            text = bytes(m[cpu.hl:cpu.hl + cpu.bc])
            assert cpu.hl + cpu.bc <= 0xC000, 'PRSRW читает текст не из окна #C000'
            y, x = cpu.d, cpu.e
            assert 0 <= y < win.h and 0 <= x and x + len(text) <= win.w, (y, x, len(text))
            win.text[y][x:x + len(text)] = text
            self.last = (win, y, x, len(text))
            self.map(cpu, TXT)              # PRSRW подключает текстовую страницу (L7828_44)
        elif api == 4:
            # PRIAT (WCIF L7828_76) красит, только если в #C000 текстовая
            # страница WC (тень #6003 = 0); иначе молча отказывается.
            if m[WC_PG3] == TXT:
                win, y, x, n = self.last
                win.color[y][x:x + n] = bytes([alt_a]) * n
            else:
                self.priat_refused += 1
        elif api == 8:
            win = self.windows[cpu.ix]
            self.yn_calls.append(alt_a)
            if alt_a in (1, 2):
                self.yn = alt_a == 2
            elif alt_a == 0:
                assert self.yn is not None
                if self.armed and self.keys and self.keys[0] in ('LEFT', 'RIGHT'):
                    self.snapshot(self.keys[0])
                    self.yn = self.keys.pop(0) == 'LEFT'
                    self.armed = False
            elif alt_a == 0xFF:
                self.flags(cpu, zero=self.yn)
                return self.ret(cpu)
            y = win.h - 2
            win.text[y][win.w // 2 - 9:win.w // 2 - 1] = b'[ YES ] '
            win.text[y][win.w // 2 + 1:win.w // 2 + 9] = b'[ NO ]  '
        elif api == 57:
            assert cpu.d == 0xFD, 'STREAM D=%02X' % cpu.d
            self.enum = None
            if self.no_device:
                cpu.a = 1
                self.flags(cpu)
            elif self.fs.wc is None:
                cpu.a = 2
                self.flags(cpu)
            else:
                self.active = self.fs.wc
                self.flags(cpu, zero=True)
                return self.ret(cpu)
        elif api == 59:
            kind, path = self.query(cpu, cpu.hl)
            self.enum = None
            if low(path) in self.fentry_error:
                self.found = None
                self.flags(cpu, zero=True, carry=True)
                self.map(cpu, TXT)
                return self.ret(cpu)
            node = self.lookup(kind, path)
            self.found = node
            if node is None:
                self.flags(cpu, zero=True)
            else:
                size = len(node.data)
                cpu.hl, cpu.de = size & 0xFFFF, size >> 16
                m[FOUND_CL:FOUND_CL + 4] = node.cluster.to_bytes(4, 'little')
                self.flags(cpu)
        elif api == 51:
            assert self.found is not None
            ent = bytearray(32)
            cl = self.found.cluster
            ent[20:22] = (cl >> 16).to_bytes(2, 'little')
            ent[26:28] = (cl & 0xFFFF).to_bytes(2, 'little')
            ent[28:32] = len(self.found.data).to_bytes(4, 'little')
            m[cpu.de:cpu.de + 32] = ent
        elif api == 62:
            assert self.found is not None and not self.found.is_dir
            self.stream = [self.found, 0]
            self.flags(cpu, carry=low(self.found.name) in self.gfile_fail)
        elif api == 63:
            assert self.found is not None and self.found.is_dir
            self.active = self.found
            self.enum = 0
        elif api == 58:
            assert self.enum is not None, 'NXTETY2 без GDIR после файлового вызова'
            assert alt_a in (0, 1), 'NXTETY2: маска %02X' % alt_a
            entries = self.listing(alt_a)
            if self.enum >= len(entries) or self.enum == self.enum_stop:
                self.flags(cpu, zero=True)
                self.map(cpu, TXT)
                return self.ret(cpu)
            attr, name = entries[self.enum]
            self.enum += 1
            out = bytes([attr]) + name + b'\0'
            assert 0x8000 <= cpu.de and cpu.de + len(out) <= 0xB000
            m[cpu.de:cpu.de + len(out)] = out
            self.flags(cpu)
        elif api == 48:
            node, pos = self.stream
            b = cpu.b
            assert 1 <= b and 0x8000 <= cpu.hl and cpu.hl + 512 * b <= 0xC000
            self.enum = None
            self.reads.append((node.name, b))
            # Поток идёт по цепочке файла (её секторов — по размеру, как у
            # MKFILE); кончилась раньше запроса — A=#0F, CF=0, HL — за
            # переданным (docs/02, API 48; CORE32_API.md, раздел 7).
            chain = self.chain_sectors(node)
            n = max(0, min(b, chain - pos))
            data = bytes(node.data) + bytes(512 * (pos + b))
            m[cpu.hl:cpu.hl + 512 * n] = data[512 * pos:512 * (pos + n)]
            self.stream[1] = pos + n
            cpu.hl += 512 * n
            cpu.a = 0x0F if pos + n >= chain else 0
            self.flags(cpu, zero=cpu.a == 0)
        elif api == 49:
            node, pos = self.stream
            b = cpu.b
            assert pos == 0 and 0x8000 <= cpu.hl and cpu.hl + 512 * b <= 0xC000
            size = len(node.data)
            assert b == (size + 511) // 512, ('SAVE512', b, size)
            n = min(b, self.chain_sectors(node))
            node.data[:n * 512] = bytes(m[cpu.hl:cpu.hl + min(size, n * 512)])
            self.stream[1] = n
            self.enum = None
            cpu.hl += 512 * n
            cpu.a = 0x0F if n >= self.chain_sectors(node) else 0
            self.flags(cpu, zero=cpu.a == 0)
        elif api == 72:
            at = cpu.hl
            size = int.from_bytes(m[at + 1:at + 5], 'little')
            end = bytes(m[at + 5:at + 300]).index(0)
            name = bytes(m[at + 5:at + 5 + end])
            self.enum = None
            if self.active.get(name):
                cpu.a = 1
                self.flags(cpu)
            else:
                self.fs.add(self.active, name, data=bytes(size))
                self.flags(cpu, zero=True)
        elif api == 74:
            kind, old = self.query(cpu, cpu.hl)
            end = bytes(m[cpu.de:cpu.de + 300]).index(0)
            new = bytes(m[cpu.de:cpu.de + end])
            self.enum = None
            node = self.active.get(old)
            if self.rename_ff:
                cpu.a = 0xFF
                self.flags(cpu, zero=True)
            elif node is None or self.active.get(new) or self.rename_fail:
                cpu.a = 0
                self.flags(cpu, zero=True)
            else:
                node.name = new
                self.flags(cpu)
        elif api == 75:
            kind, name = self.query(cpu, cpu.hl)
            self.enum = None
            node = self.active.get(name)
            if node is None:
                self.flags(cpu, zero=True)
            else:
                self.active.children.remove(node)
                self.flags(cpu)
        else:
            raise AssertionError('API %d в PC=#%04X' % (api, cpu.pc))
        self.map(cpu, TXT)                      # WC оставляет в #C000 своё
        return self.ret(cpu)

    @staticmethod
    def ret(cpu):
        m = cpu.memory
        cpu.pc = m[cpu.sp] | m[cpu.sp + 1] << 8
        cpu.sp += 2


class Plugin:
    def __init__(self):
        path = BUILD / 'MENU.WMF'
        if not path.exists():
            raise unittest.SkipTest('нет build/MENU.WMF: сначала build.ps1 плагина')
        self.file = path.read_bytes()
        self.sym = symbols()
        self.halts = halts()
        assert self.halts, 'в листинге нет HALT'

    def run(self, wc, entry=0x03, limit=400000, ei=False, hooks=None):
        """hooks — {адрес: f(cpu)}: f вызывается раз, когда PC дошёл до адреса
        (до исполнения команды там)."""
        hooks = dict(hooks or {})
        cpu = z80.Z80Machine()                  # IFF1 = IFF2 = 0
        m = cpu.memory
        cpu.set_memory_block(0x8000, self.file[512:])
        start = 0x8000
        if ei:                                  # вход с разрешёнными прерываниями
            start = EI_STUB
            m[EI_STUB:EI_STUB + 4] = b'\xfb\xc3\x00\x80'     # EI: JP #8000
        for a in self.halts:
            assert m[a] == 0x76
            cpu.set_breakpoint(a)
        m[HEI] = wc.hei
        m[WC_PG3] = TXT
        cpu.set_output_callback(lambda port, value: wc.out(cpu, port, value))
        cpu.set_input_callback(lambda port: 0xFF)
        cpu.sp, cpu.pc, cpu.ix, cpu.a = STACK, start, PANEL, entry
        m[STACK:STACK + 2] = STOP.to_bytes(2, 'little')
        cpu.set_breakpoint(WLD)
        cpu.set_breakpoint(STOP)
        for a in hooks:
            cpu.set_breakpoint(a)
        for _ in range(limit):
            cpu.ticks_to_stop = 1000000
            event = cpu.run()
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
        assert not wc.windows, 'окна не закрыты'
        assert not wc.keys, 'остались клавиши %r' % wc.keys
        assert not wc.priat_refused, 'PRIAT без текстовой страницы в #C000: цвет не лёг'
        self.cpu, self.wc = cpu, wc
        return cpu.a

    def byte(self, name):
        return self.cpu.memory[self.sym[name]]

    def word(self, name):
        m = self.cpu.memory
        return m[self.sym[name]] | m[self.sym[name] + 1] << 8

    def text_at(self, addr):
        data = bytes(self.file[512 + addr - 0x8000:512 + addr - 0x8000 + 200])
        return data[:data.index(0)]


# --- эталон -------------------------------------------------------------------

KEYS = b'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'


def is_runnable(name):
    i = name.rfind(b'.')
    return i >= 0 and low(name[i + 1:]) in (b'spg', b'$c')


def caption(name):
    i = name.rfind(b'.')
    return name[:i] if i >= 0 else name


def last_comp(path):
    return path.rsplit(b'\\', 1)[-1]


def upper(b):
    return bytes(c - 0x20 if 0x61 <= c <= 0x7A else c for c in b)


def norm_key(c):
    if 0x61 <= c <= 0x7A:
        c -= 0x20
    return c if c in KEYS else 0


def ref_parse(text):
    """Пункты wc.mnu (клавиша, подпись, путь) — как разбирает редактор
    (MatchMnu): подпись — за «K:» без одного пробела; конец строки — CR, LF
    или CR LF; строка без «:» вторым знаком и управляющий знак в подписи
    кончают разбор; путь длиннее 255 — пропуск."""
    out, i, n = [], 0, len(text)
    eol = (10, 13)
    while True:
        while i < n and text[i] in eol:
            i += 1
        if i >= n or text[i] == 0:
            return out
        key = text[i]
        i += 1
        if i >= n or text[i] != ord(':'):
            return out
        i += 1
        if i < n and text[i] == 0x20:
            i += 1
        c0 = i
        while True:                             # подпись
            if i >= n or text[i] == 0:
                return out
            if text[i] in eol:
                break
            if text[i] < 0x20:
                return out
            i += 1
        cap = text[c0:i]
        i += 1
        if text[i - 1] == 13 and i < n and text[i] == 10:
            i += 1
        k = i
        while k < n and text[k] not in (0, 10, 13):
            k += 1
        if k - i <= 255:
            out.append((key, cap, text[i:k]))
        if k >= n or text[k] == 0:
            return out
        i = k + 1


def ref_open(mnu, files=None, fs=None, enum_stop=None, fentry_error=()):
    """Записи окна после открытия: [в меню, клавиша, путь, подпись, файла нет]
    в порядке окна. Файлы /WC/MENU — записи «menu\\имя» (подпись — имя без
    расширения); пункт wc.mnu берёт первую запись с тем же путём (без
    регистра), если она ещё не в меню, иначе — новая запись с путём как в
    wc.mnu; её файла нет (поиск от каталога WC) — красная. Подпись — из
    wc.mnu. Пунктов — не больше 20; дальше — файлы не из меню по пути."""
    if fs is None:
        fs = FS(mnu, files or ())
    kids = [n.name for n in fs.menu.children if not n.is_dir] if fs.menu else []
    if enum_stop is not None:
        kids = kids[:enum_stop]
    recs = [[False, 0, b'menu\\' + nm, caption(nm)[:CAPTION_MAX], False, 0xFF]
            for nm in kids if is_runnable(nm) and len(nm) <= 250]
    on = 0
    for key, cap, path in ref_parse((mnu or b'')[:2047]):
        if on >= 20:
            continue
        rec = next((r for r in recs if fold(r[2]) == fold(path)), None)
        if rec is None or rec[0]:
            rec = [False, 0, path, caption(last_comp(path))[:CAPTION_MAX], False, 0xFF]
            recs.append(rec)
            if low(path) not in fentry_error and not fs.exists(path):
                rec[4] = True
        k = norm_key(key)
        if k and any(r[0] and r[1] == k for r in recs):
            k = 0
        rec[0], rec[1], rec[3], rec[5] = True, k, cap[:CAPTION_MAX], on
        on += 1
    rows = [r[:5] for r in sorted(recs, key=lambda r: (r[5], upper(r[2])))]
    for r in rows:
        if r[0] and not r[1]:
            give_key(rows, r)
    return rows


def give_key(rows, r):
    """Клавиша пункта: первая свободная латинская буква подписи, иначе первая
    свободная из A..Z, 0..9."""
    used = {x[1] for x in rows if x[0] and x[1]}
    for c in r[3]:
        u = c - 0x20 if 0x61 <= c <= 0x7A else c
        if 0x41 <= u <= 0x5A and u not in used:
            r[1] = u
            return
    for k in KEYS:
        if k not in used:
            r[1] = k
            return


def ref_text(rows):
    items = [b'%c: %s\r%s\r' % (r[1], r[3], r[2]) for r in rows if r[0]]
    return b'\r'.join(items) if items else b'\r'


def ref_row(on, key, path, cap, miss=False):
    line = bytearray(b' ' * TEXT_W)
    line[2:5] = b'[x]' if on else b'[ ]'
    if on:
        line[7] = key
    cap = cap if len(cap) <= 43 else cap[:40] + b'...'
    line[11:11 + len(cap)] = cap
    name = last_comp(path)
    if b'.' in name:
        ext = name[name.rfind(b'.') + 1:]
        if 0 < len(ext) <= 3:
            line[58 - len(ext):58] = ext
    return bytes(line)


def ref_path_row(path, miss=False):
    """Строка пути: с колонки 2, длинный — «...» и конец; файла нет — уже и
    « - file not found»."""
    w = TEXT_W - 4 - (18 if miss else 0)
    p = path if len(path) <= w else b'...' + path[-(w - 3):]
    return (b'  ' + p + (b' - file not found' if miss else b'')).ljust(TEXT_W)


def ref_pick_row(name, rank):
    """Строка окна выбора: 0 — «..», 1 — каталог (справа «<DIR>»), 2 — файл
    (имя без расширения, расширение справа)."""
    line = bytearray(b' ' * TEXT_W)
    fit = (lambda b: b if len(b) <= 49 else b[:46] + b'...')   # до «<DIR>» — пробел
    if rank == 2:
        stem, ext = fit(caption(name)), name[name.rfind(b'.') + 1:]
        line[2:2 + len(stem)] = stem
        line[58 - len(ext):58] = ext
    else:
        line[2:2 + len(fit(name))] = fit(name)
        if rank == 1:
            line[53:58] = b'<DIR>'
    return bytes(line)


def centered(text):
    pad = (TEXT_W - len(text)) // 2
    return b' ' * pad + text + b' ' * (TEXT_W - pad - len(text))


STAND_MNU = (b'W: WDC v1.60\rmenu\\WDC v1.60.$C\r\r'
             b'H: Hrust 1.3 (TR-DOS Only!)\rmenu\\Hrust v1.3.spg\r\r'
             b'R: RUD 2.42 (TR-DOS Only!)\rmenu\\RUD v2.42.spg\r')
STAND_FILES = ['Test.$C', 'Hrust v1.3.spg', 'NewGame.spg', 'readme.txt', 'RUD v2.42.spg',
               'SUB\\', 'WDC v1.60.$C']


class MenuEditor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plugin = Plugin()

    def run_editor(self, fs, keys, **kw):
        hei = kw.pop('hei', 25)
        wc = WC(fs, keys, hei=hei, **kw)
        a = self.plugin.run(wc)
        return a, wc

    def editor_window(self, wc):
        ix = self.plugin.sym['Window']
        wins = [w for w in wc.history if w.ix == ix]
        self.assertEqual(len(wins), 1, 'окно редактора — одно на весь запуск')
        return wins[0]

    def screen(self, wc, i):
        """Окно редактора перед i-й клавишей (i=-1 — перед последней)."""
        return wc.snaps[i][1][self.plugin.sym['Window']]

    def assert_rows(self, win, rows, top=0, sel=0):
        """Строки списка с top; курсор на sel; строка пути — его записи."""
        n = win.h - 7
        for i in range(n):
            j = top + i
            exp = ref_row(*rows[j]) if j < len(rows) else b' ' * TEXT_W
            self.assertEqual(win.row(2 + i), exp, 'строка %d' % i)
            if j < len(rows):
                miss = rows[j][4]
                want = (0xF2 if miss else 0xF0) if j == sel else (0x1A if miss else 0x1F)
                self.assertEqual(win.color[2 + i][1], want, 'цвет строки %d' % i)
        if rows:
            self.assertEqual(win.row(win.h - 3), ref_path_row(rows[sel][2], rows[sel][4]))
            self.assertEqual(win.color[win.h - 3][1], 0x1A if rows[sel][4] else 0x1F)

    def status(self, win):
        return win.row(win.h - 2), win.color[win.h - 2][1]

    def assert_status(self, win, text, color=0x1F):
        row, col = self.status(win)
        self.assertEqual(row, centered(text))
        self.assertEqual(col, color)
        stripped = row.strip(b' ')
        left = len(row) - len(row.lstrip(b' '))
        right = len(row) - len(row.rstrip(b' '))
        self.assertEqual(left, right, 'поля строки статуса не поровну: %r' % stripped)

    # --- открытие -------------------------------------------------------------

    def test_open_stand_menu(self):
        fs = FS(STAND_MNU, STAND_FILES)
        a, wc = self.run_editor(fs, ['ESC'])
        self.assertEqual(a, 0)
        win = self.screen(wc, -1)
        rows = ref_open(STAND_MNU, STAND_FILES)
        self.assertEqual(rows,
                         [[True, ord('W'), b'menu\\WDC v1.60.$C', b'WDC v1.60', False],
                          [True, ord('H'), b'menu\\Hrust v1.3.spg', b'Hrust 1.3 (TR-DOS Only!)',
                           False],
                          [True, ord('R'), b'menu\\RUD v2.42.spg', b'RUD 2.42 (TR-DOS Only!)',
                           False],
                          [False, 0, b'menu\\NewGame.spg', b'NewGame', False],
                          [False, 0, b'menu\\Test.$C', b'Test', False]])
        self.assertEqual((win.w, win.h), (WIN_W, len(rows) + 7))
        self.assertEqual(win.desc[10], 3, 'разделитель — над строкой пути')
        self.assertEqual(win.desc[2:4], b'\xff\xff', 'окно по центру')
        self.assert_rows(win, rows)
        self.assertEqual(win.color[2][1], 0xF0, 'курсор на первой строке')
        self.assertEqual(win.color[3][1], 0x1F)
        self.assert_status(win, b'Menu items:  3 of 20')
        top = bytes(win.text[0])
        self.assertEqual(top[27:34], b'F2 MENU')
        self.assertEqual(top[34], 0xF7, 'за заголовком — рамка')
        self.assertEqual(bytes(win.color[0][27:34]), b'\xf1' * 7)
        self.assertEqual(fs.mnu(), STAND_MNU, 'без правок файл не трогается')
        self.assertEqual(fs.names(), [b'MENU', b'wc.ini', b'wc.mnu'])
        self.assertEqual(win.foot, b'Space on/off  Ins add  F4 name  F5/F6 move  F2 save  Esc')
        self.assertEqual(bytes(win.text[win.h - 1][3:59]), win.foot, 'подсказка по центру')

    # 2026-12-08: пункты wc.mnu не теряются — ни чужие пути, ни файлы,
    # которых нет (красные), ни повтор того же пути; клавиши чинятся
    def test_foreign_and_stale_lines_kept(self):
        mnu = (b'a: first\rmenu\\one.spg\r\r'
               b'Q: ghost\rmenu\\missing.spg\r\r'
               b'A: dup key\rmenu\\TWO.SPG\r\r'
               b'#: bad key\rMENU\\three.$c\r\r'
               b'O: twice\rmenu\\one.spg\r\r'
               b'S: sub\rmenu\\SUB\\four.spg\r\r'
               b'Z: other dir\rgames\\five.spg\r')
        files = ['one.spg', 'two.spg', 'three.$c', 'four.spg', 'five.spg', 'zz.SPG']
        fs = FS(mnu, files)
        a, wc = self.run_editor(fs, ['DOWN', 'F2', 'ESC'])
        self.assertEqual(a, 3)
        rows = ref_open(mnu, files)
        self.assertEqual(rows, [
            [True, ord('A'), b'menu\\one.spg', b'first', False],
            [True, ord('Q'), b'menu\\missing.spg', b'ghost', True],
            [True, ord('D'), b'menu\\two.spg', b'dup key', False],
            [True, ord('B'), b'menu\\three.$c', b'bad key', False],
            [True, ord('O'), b'menu\\one.spg', b'twice', False],
            [True, ord('S'), b'menu\\SUB\\four.spg', b'sub', True],
            [True, ord('Z'), b'games\\five.spg', b'other dir', True],
            [False, 0, b'menu\\five.spg', b'five', False],
            [False, 0, b'menu\\four.spg', b'four', False],
            [False, 0, b'menu\\zz.SPG', b'zz', False]])
        self.assert_rows(self.screen(wc, 0), rows)
        miss = self.screen(wc, 1)
        self.assert_rows(miss, rows, sel=1)
        self.assertEqual(miss.row(miss.h - 3).rstrip(), b'  menu\\missing.spg - file not found')
        self.assertEqual(bytes(miss.text[0][27:34]), b'F2 MENU', 'починка клавиш — не правка')
        self.assertEqual(fs.mnu(), ref_text(rows))
        self.assertEqual(fs.mnu(), b'A: first\rmenu\\one.spg\r\rQ: ghost\rmenu\\missing.spg\r\r'
                         b'D: dup key\rmenu\\two.spg\r\rB: bad key\rmenu\\three.$c\r\r'
                         b'O: twice\rmenu\\one.spg\r\rS: sub\rmenu\\SUB\\four.spg\r\r'
                         b'Z: other dir\rgames\\five.spg\r')
        self.assertEqual(fs.names(), [b'MENU', b'wc.ini', b'wc.mnu'])

    # --- правки ---------------------------------------------------------------

    def test_space_autokey_move_and_save(self):
        fs = FS(STAND_MNU, STAND_FILES)
        keys = ['DOWN', 'DOWN', 'DOWN', 'SPACE', 'F5', 'F5', 'F2', 'ESC']
        a, wc = self.run_editor(fs, keys)
        self.assertEqual(a, 3, 'записан — панели перечитать')
        rows = ref_open(STAND_MNU, STAND_FILES)
        rows[3][0] = True
        give_key(rows, rows[3])
        self.assertEqual(rows[3][1], ord('N'))
        rows.insert(1, rows.pop(3))
        before_save = self.screen(wc, 6)
        self.assert_rows(before_save, rows, sel=1)
        self.assertEqual(before_save.color[3][1], 0xF0, 'курсор — со строкой')
        self.assertEqual(bytes(before_save.text[0][27:35]), b'*F2 MENU')
        self.assertEqual(before_save.color[0][27], 0xF2)
        self.assertEqual(bytes(before_save.color[0][28:35]), b'\xf1' * 7)
        self.assert_status(before_save, b'Menu items:  4 of 20')
        after = self.screen(wc, 7)
        self.assertEqual(bytes(after.text[0][27:35]), b'F2 MENU\xf7')
        self.assertEqual(after.color[0][34], 0x1F)
        self.assert_status(after, b'wc.mnu saved')
        self.assertEqual(fs.mnu(), ref_text(rows))
        self.assertEqual(fs.names(), [b'MENU', b'wc.ini', b'wc.mnu'])

    def test_key_swap_and_unchecked_ignore(self):
        fs = FS(STAND_MNU, STAND_FILES)
        keys = ['DOWN', 'DOWN', 'DOWN', ord('q'), 'SPACE', ord('w'), ord('5'), ord('#'),
                'F2', 'ESC']
        a, wc = self.run_editor(fs, keys)
        self.assertEqual(a, 3)
        rows = ref_open(STAND_MNU, STAND_FILES)
        self.assert_rows(self.screen(wc, 4), rows, sel=3)  # «q» на неотмеченной — ничего
        rows[3][0], rows[3][1] = True, ord('W')
        rows[0][1] = ord('N')                            # у WDC — прежняя клавиша NewGame
        self.assert_rows(self.screen(wc, 6), rows, sel=3)
        rows[3][1] = ord('5')
        self.assert_rows(self.screen(wc, 7), rows, sel=3)
        self.assert_rows(self.screen(wc, 8), rows, sel=3)  # «#» — не клавиша
        self.assertEqual(fs.mnu(), ref_text(rows))

    def test_uncheck_drops_key_and_recheck(self):
        fs = FS(STAND_MNU, STAND_FILES)
        keys = ['SPACE', 'SPACE', 'F2', 'ESC']
        a, wc = self.run_editor(fs, keys)
        rows = ref_open(STAND_MNU, STAND_FILES)
        off = [list(r) for r in rows]
        off[0][0], off[0][1] = False, 0
        self.assert_rows(self.screen(wc, 1), off)
        self.assert_status(self.screen(wc, 1), b'Menu items:  2 of 20')
        self.assertEqual(bytes(self.screen(wc, 1).text[0][27:35]), b'*F2 MENU')
        again = self.screen(wc, 2)
        self.assert_rows(again, rows)
        self.assertEqual(bytes(again.text[0][27:35]), b'F2 MENU\xf7', 'снова как на диске')
        self.assertEqual(a, 3)
        self.assertEqual(fs.mnu(), ref_text(rows))

    def test_twenty_first_item_refused(self):
        files = ['%c%c game.spg' % (65 + i // 3, 97 + i) for i in range(22)]
        fs = FS(None, files)
        keys = []
        for _ in range(20):
            keys += ['SPACE', 'DOWN']
        keys += ['SPACE', 'DOWN', 'F2', 'ESC']
        a, wc = self.run_editor(fs, keys)
        self.assertEqual(a, 3)
        refused = self.screen(wc, 41)
        self.assert_status(refused, b'Menu can hold 20 items at most', 0x2F)
        self.assert_status(self.screen(wc, 42), b'Menu items: 20 of 20')
        rows = ref_open(None, files)
        for r in rows[:20]:
            r[0] = True
            give_key(rows, r)
        self.assertEqual(fs.mnu(), ref_text(rows))
        self.assertEqual(len(ref_parse(fs.mnu())), 20)

    # --- выход с вопросом -----------------------------------------------------

    def test_esc_ask_yes_saves(self):
        fs = FS(STAND_MNU, STAND_FILES)
        a, wc = self.run_editor(fs, ['F6', 'ESC', 'ENTER'])
        self.assertEqual(a, 3)
        ask = self.screen(wc, 2)
        self.assertEqual(ask.row(2 + (5 - 1) // 2), centered(b'Save changed menu?'))
        for y in (2, 3, 5, 6, ask.h - 3):
            self.assertEqual(ask.row(y), b' ' * TEXT_W, 'строка %d' % y)
        self.assertEqual(wc.yn_calls[0], 2, 'выбрана Yes')
        self.assertEqual(wc.yn_calls[-1], 0xFF)
        rows = ref_open(STAND_MNU, STAND_FILES)
        rows.insert(1, rows.pop(0))
        self.assertEqual(fs.mnu(), ref_text(rows))

    def test_esc_ask_no_keeps_file(self):
        fs = FS(STAND_MNU, STAND_FILES)
        a, wc = self.run_editor(fs, ['F6', 'ESC', 'RIGHT', 'ENTER'])
        self.assertEqual(a, 0)
        self.assertEqual(fs.mnu(), STAND_MNU)
        self.assertEqual(fs.names(), [b'MENU', b'wc.ini', b'wc.mnu'])

    def test_esc_in_question_returns_to_list(self):
        fs = FS(STAND_MNU, STAND_FILES)
        a, wc = self.run_editor(fs, ['F6', 'ESC', 'ESC', 'F5', 'ESC'])
        self.assertEqual(a, 0, 'правку вернули — вопроса нет')
        back = self.screen(wc, 3)
        rows = ref_open(STAND_MNU, STAND_FILES)
        rows.insert(1, rows.pop(0))
        self.assert_rows(back, rows, sel=1)
        self.assert_status(back, b'Menu items:  3 of 20')
        self.assertEqual(fs.mnu(), STAND_MNU)

    def test_unchanged_esc_no_question(self):
        fs = FS(STAND_MNU, STAND_FILES)
        a, wc = self.run_editor(fs, ['DOWN', 'END', 'HOME', 'ESC'])
        self.assertEqual(a, 0)
        self.assertEqual(wc.yn_calls, [])

    # --- нештатное ------------------------------------------------------------

    def test_no_wcmnu_created_by_f2(self):
        fs = FS(None, STAND_FILES)
        a, wc = self.run_editor(fs, ['SPACE', 'F2', 'ESC'])
        self.assertEqual(a, 3)
        self.assert_status(self.screen(wc, 0), b'No wc.mnu yet: F2 creates it')
        self.assert_status(self.screen(wc, 1), b'Menu items:  1 of 20')
        rows = ref_open(None, STAND_FILES)
        rows[0][0] = True
        give_key(rows, rows[0])
        self.assertEqual(fs.mnu(), ref_text(rows))

    def test_no_menu_folder_refuses_save(self):
        fs = FS(STAND_MNU, menu_dir=False)
        a, wc = self.run_editor(fs, ['F2', 'ESC'])
        self.assertEqual(a, 0)
        first = self.screen(wc, 0)
        rows = ref_open(STAND_MNU, fs=fs)
        self.assertEqual([r[4] for r in rows], [True] * 3, 'пункты есть, файлов нет')
        self.assertEqual(first.h, 3 + 7)
        self.assert_rows(first, rows)
        self.assert_status(first, b'No folder /WC/MENU', 0x2F)
        empty = self.screen(self.run_editor(FS(None, menu_dir=False), ['ESC'])[1], 0)
        self.assertEqual(empty.h, 1 + 7)
        self.assertEqual(empty.row(2), centered(b'No .spg or .$C files in /WC/MENU'))
        self.assertEqual(empty.row(empty.h - 3), b' ' * TEXT_W)
        self.assert_status(self.screen(wc, 1), b'wc.mnu was NOT saved', 0x2F)
        self.assertEqual(fs.mnu(), STAND_MNU)

    def test_menu_folder_unreadable(self):
        fs = FS(STAND_MNU, STAND_FILES)
        a, wc = self.run_editor(fs, ['F2', 'ESC'], fentry_error={b'menu'})
        self.assertEqual(a, 0)
        self.assert_status(self.screen(wc, 0), b'/WC/MENU could not be read', 0x2F)
        self.assertEqual(fs.mnu(), STAND_MNU)

    def test_wcmnu_unreadable(self):
        fs = FS(STAND_MNU, STAND_FILES)
        a, wc = self.run_editor(fs, ['SPACE', 'F2', 'ESC'], fentry_error={b'wc.mnu'})
        self.assertEqual(a, 0)
        self.assert_status(self.screen(wc, 0), b'wc.mnu could not be read', 0x2F)
        self.assertEqual(fs.mnu(), STAND_MNU)

    def test_no_wc_folder(self):
        fs = FS(wc_dir=False)
        a, wc = self.run_editor(fs, ['F2', 'ESC'])
        self.assertEqual(a, 0)
        self.assert_status(self.screen(wc, 0), b'No WC folder on the boot drive', 0x2F)

    def test_long_wcmnu_read_in_part(self):
        mnu = STAND_MNU + b'\r' + b'X: filler\rmenu\\nothing.spg\r\r' * 120
        self.assertGreater(len(mnu), 2048)
        fs = FS(mnu, STAND_FILES)
        a, wc = self.run_editor(fs, ['DOWN', 'F2', 'ESC'])
        self.assertEqual(a, 3)
        self.assert_status(self.screen(wc, 0), b'wc.mnu is too long: read in part', 0x2F)
        self.assert_status(self.screen(wc, 1), b'Menu items: 20 of 20')
        rows = ref_open(mnu, STAND_FILES)
        self.assertEqual(sum(r[0] for r in rows), 20)
        self.assertEqual(sum(r[4] for r in rows), 17, 'nothing.spg нет — красные')
        self.assertEqual(fs.mnu(), ref_text(rows))
        self.assertIn((b'wc.mnu', 4), wc.reads)

    def test_reads_only_file_sectors(self):
        fs = FS(STAND_MNU, STAND_FILES)
        self.run_editor(fs, ['ESC'])
        self.assertEqual(self.plugin.wc.reads, [(b'wc.mnu', 1)])

    def test_stale_new_tail_deleted(self):
        fs = FS(STAND_MNU, STAND_FILES)
        fs.add(fs.wc, 'wcmnu.new', data=b'junk')
        fs.add(fs.wc, 'wcmnu.old', data=b'old junk')
        a, wc = self.run_editor(fs, ['F6', 'F2', 'ESC'])
        self.assertEqual(a, 3)
        self.assert_status(self.screen(wc, 2), b'wc.mnu saved')
        self.assertEqual(fs.names(), [b'MENU', b'wc.ini', b'wc.mnu'])

    def test_tail_on_wcmnu_chain_kept(self):
        fs = FS(STAND_MNU, STAND_FILES)
        tail = fs.add(fs.wc, 'wcmnu.new', data=b'junk')
        tail.cluster = fs.wc.get('wc.mnu').cluster
        a, wc = self.run_editor(fs, ['F6', 'F2', 'ESC', 'RIGHT', 'ENTER'])
        self.assertEqual(a, 0)
        self.assert_status(self.screen(wc, 2), b'wc.mnu: check the disk', 0x2F)
        self.assertEqual(fs.mnu(), STAND_MNU)
        self.assertIsNotNone(fs.wc.get('wcmnu.new'))

    def test_rename_unknown_outcome(self):
        fs = FS(STAND_MNU, STAND_FILES)
        a, wc = self.run_editor(fs, ['F6', 'F2', 'ESC', 'RIGHT', 'ENTER'], rename_ff=True)
        self.assertEqual(a, 0)
        self.assert_status(self.screen(wc, 2), b'wc.mnu: check the disk', 0x2F)

    def test_rename_refused(self):
        fs = FS(STAND_MNU, STAND_FILES)
        a, wc = self.run_editor(fs, ['F6', 'F2', 'ESC', 'RIGHT', 'ENTER'], rename_fail=True)
        self.assertEqual(a, 0)
        self.assert_status(self.screen(wc, 2), b'wc.mnu was NOT saved', 0x2F)
        self.assertEqual(fs.mnu(), STAND_MNU)

    # --- длинные имена и прокрутка --------------------------------------------

    def test_long_names(self):
        long1 = 'A' * 20 + ' very long program name here.spg'
        long2 = 'Exactly forty three characters long name!!!.$C'
        files = [long1, long2, 'x.spg']
        self.assertEqual(len(caption(long2.encode())), 43)
        fs = FS(None, files)
        a, wc = self.run_editor(fs, ['SPACE', 'DOWN', 'SPACE', 'F2', 'ESC'])
        rows = ref_open(None, files)
        win = self.screen(wc, 0)
        self.assert_rows(win, rows)
        # подпись нового пункта — не длиннее, чем покажет F2 (CAPTION_MAX)
        self.assertEqual(win.row(2)[11:58], caption(long1.encode())[:CAPTION_MAX].ljust(44)
                         + b'spg')
        for r in rows[:2]:
            r[0] = True
            give_key(rows, r)
        self.assertEqual(fs.mnu(), ref_text(rows))
        for key, cap, path in ref_parse(fs.mnu()):
            self.assertTrue(path.startswith(b'menu\\'))

    def test_scroll_in_three_modes(self):
        files = ['prog%02d.spg' % i for i in range(40)]
        for hei, rows_n in ((25, 13), (30, 18), (36, 24)):
            with self.subTest(hei=hei):
                fs = FS(None, files)
                a, wc = self.run_editor(fs, ['END', 'HOME', 'PGDN', 'ESC'], hei=hei)
                rows = ref_open(None, files)
                end = self.screen(wc, 1)
                self.assertEqual(end.h, rows_n + 7)
                self.assertLessEqual(end.h, hei - 5)
                self.assert_rows(end, rows, top=40 - rows_n, sel=39)
                self.assertEqual(end.color[rows_n + 1][1], 0xF0)
                bar = [end.text[2 + i][WIN_W - 1] for i in range(rows_n)]
                self.assertEqual(bar, [0xB0] * (rows_n - 1) + [0xDB])
                home = self.screen(wc, 2)
                self.assert_rows(home, rows, top=0)
                self.assertEqual([home.text[2 + i][WIN_W - 1] for i in range(rows_n)],
                                 [0xDB] + [0xB0] * (rows_n - 1))
                pg = self.screen(wc, 3)
                self.assertEqual(pg.color[2 + rows_n - 1][1], 0xF0, 'PgDn — на страницу')

    def test_messages_even(self):
        for name in ('MsgAsk', 'MsgFull', 'MsgNoWc', 'MsgNoDir', 'MsgDirUnread', 'MsgNewMnu',
                     'MsgMnuLong', 'MsgMnuUnread', 'MsgTooMany', 'MsgSaved', 'MsgFailed',
                     'MsgCheck', 'MsgTooLong', 'TxtEmpty', 'MsgPathLong', 'MsgPickUnread',
                     'MsgPickMany', 'MsgNoRoom', 'TxtNoPick'):
            with self.subTest(name=name):
                self.assertEqual(len(self.plugin.text_at(self.plugin.sym[name])) % 2, 0)


class F2Menu(unittest.TestCase):
    """Меню F2 читает то, что записал редактор."""

    @classmethod
    def setUpClass(cls):
        cls.plugin = Plugin()

    def saved(self, files, keys, mnu=None):
        fs = FS(mnu, files)
        self.assertEqual(self.plugin.run(WC(fs, keys)), 3)
        return fs

    def test_f2_parses_saved_menu(self):
        files = ['Zebra.spg', 'alpha.$C', 'Long name of a game that goes past the F2 width.spg']
        fs = self.saved(files, ['SPACE', 'DOWN', 'SPACE', 'DOWN', 'SPACE', 'F2', 'ESC'])
        wc = WC(fs, ['ESC'])
        self.assertEqual(self.plugin.run(wc, entry=0x12), 0)
        p = self.plugin
        f2 = [w for w in wc.history if w.ix == p.sym['F2.F2WND']]
        self.assertEqual(len(f2), 1)
        self.assertEqual(p.byte('F2.F2H'), 3)
        m = p.cpu.memory
        caps = bytes(m[p.sym['F2.F2BU']:p.sym['F2.F2BU'] + 200]).split(b'\r')[:3]
        paths = bytes(m[p.sym['F2.F2BUEX']:p.sym['F2.F2BUEX'] + 300]).split(b'\0')[:3]
        rows = ref_open(None, files)
        for r in rows:
            r[0] = True
            give_key(rows, r)
        self.assertEqual(caps, [b'%c: %s' % (r[1], caption(last_comp(r[2]))[:CAPTION_MAX])
                                for r in rows])
        self.assertTrue(all(len(c) <= F2_INNER for c in caps), 'строки — не шире окна F2')
        self.assertEqual(paths, [r[2] for r in rows])

    def test_f2_cuts_long_hand_written_caption(self):
        long_cap = b'A hand written caption longer than the F2 window'
        mnu = b'L: ' + long_cap + b'\rmenu\\Test.$C\r\rH: Hrust\rmenu\\Hrust v1.3.spg\r'
        wc = WC(FS(mnu, STAND_FILES), ['ESC'])
        self.assertEqual(self.plugin.run(wc, entry=0x12), 0)
        p = self.plugin
        m = p.cpu.memory
        caps = bytes(m[p.sym['F2.F2BU']:p.sym['F2.F2BU'] + 200]).split(b'\r')[:2]
        self.assertEqual(caps, [(b'L: ' + long_cap)[:F2_INNER], b'H: Hrust'])
        self.assertEqual(p.byte('F2.F2H'), 2)

    def test_f2_hot_key_opens_file(self):
        fs = self.saved(STAND_FILES, ['DOWN', 'DOWN', 'DOWN', 'SPACE', 'F2', 'ESC'],
                        mnu=STAND_MNU)
        wc = WC(fs, [ord('n')])
        self.assertEqual(self.plugin.run(wc, entry=0x12), 0)
        p = self.plugin
        self.assertEqual(wc.reads[-1], (b'NewGame.spg', 2), 'загрузчик SPG читает выбранный')
        self.assertEqual(p.word('F2.F2ERRME'), p.sym['F2.F2ERX5T'], 'нули — не SPG')

    def test_f2_window_colors_like_setup(self):
        p = self.plugin
        at = p.sym['F2.F2WND'] - 0x8000 + 512
        self.assertEqual(p.file[at + 6], 0x5F, 'окно — как WC Setup')
        self.assertEqual(p.file[at + 14], 0xE1, 'полоса курсора — как WC Setup')

    def test_header(self):
        f = self.plugin.file
        self.assertEqual(f[16:32], b'WildCommanderMDL')
        self.assertEqual(f[197], 0x11)
        self.assertEqual(f[198:204], b'Menu  ')
        self.assertEqual(f[165:197].rstrip(b' '), b'F2 Menu Editor')
        self.assertEqual(f[228:230], b'\0\0')
        self.assertEqual(f[34], 2)
        self.assertEqual(len(f), 512 + f[37] * 512)

    def test_other_entries_ignored(self):
        fs = FS(STAND_MNU, STAND_FILES)
        wc = WC(fs, [])
        self.assertEqual(self.plugin.run(wc, entry=0x00), 0)
        self.assertEqual(wc.calls, [])

    def test_f2_count_does_not_wrap(self):
        # 257 коротких пунктов помещаются в 2047 байт: счёт в B прежде
        # оборачивался в 1, и F2 открывал меню из одного пункта.
        mnu = b'A:\rp\r\r' * 257
        self.assertLessEqual(len(mnu), 2047)
        wc = WC(FS(mnu), [])
        self.assertEqual(self.plugin.run(wc, entry=0x12, limit=20000), 0)
        p = self.plugin
        self.assertEqual(p.word('F2.F2ERRME'), p.sym['F2.F2ER4TX'], 'больше 20 пунктов')
        self.assertFalse(any(w.ix == p.sym['F2.F2WND'] for w in wc.history))

    def test_f2_twenty_items_still_open(self):
        mnu = b'\r'.join(b'%c: item\rmenu\\x.spg\r' % (65 + i) for i in range(20))
        wc = WC(FS(mnu), ['ESC'])
        self.assertEqual(self.plugin.run(wc, entry=0x12), 0)
        self.assertEqual(self.plugin.byte('F2.F2H'), 20)


# --- отказы носителя, граничные имена, прерывания --------------------------------

def direct(plugin, label, setup=lambda c: None):
    """Подпрограмма плагина сама по себе (без WC): вход — setup, выход — STOP."""
    c = z80.Z80Machine()
    c.set_memory_block(0x8000, plugin.file[512:])
    c.sp, c.pc = STACK, plugin.sym[label]
    c.memory[STACK:STACK + 2] = STOP.to_bytes(2, 'little')
    c.set_breakpoint(STOP)
    setup(c)
    for _ in range(200):
        c.ticks_to_stop = 100000
        c.run()
        if c.pc == STOP:
            return c
    raise AssertionError('%s не вернулась, PC=#%04X' % (label, c.pc))


def iff1(cpu):
    return bytes(getattr(cpu, '_Z80State__iff1'))[0]


class Faults(unittest.TestCase):
    """Находки код-ревью 2026-12-06: каждый тест падал на прежней сборке."""

    @classmethod
    def setUpClass(cls):
        cls.plugin = Plugin()

    def run_editor(self, fs, keys, **kw):
        hei = kw.pop('hei', 25)
        ei = kw.pop('ei', False)
        wc = WC(fs, keys, hei=hei, **kw)
        a = self.plugin.run(wc, ei=ei)
        return a, wc

    def screen(self, wc, i):
        return wc.snaps[i][1][self.plugin.sym['Window']]

    def status(self, win):
        return win.row(win.h - 2).strip(b' '), win.color[win.h - 2][1]

    def marked(self):
        """Отмеченные записи (путь без «menu\\», клавиша) в порядке окна — из
        страницы данных."""
        p = self.plugin
        data = p.wc.banks.get(PLUGIN_BASE + 1) if p.wc.mapped != PLUGIN_BASE + 1 \
            else bytes(p.cpu.memory[0xC000:0x10000])
        out = []
        for i in range(p.word('Count')):
            at = (data[0x3FFE - 2 * i] | data[0x3FFF - 2 * i] << 8) - 0xC000
            if data[at] & 1:
                path = bytes(data[at + 4:at + 4 + data[at + 3]])
                if path.startswith(b'menu\\'):
                    path = path[5:]
                out.append((path, data[at + 1]))
        return out

    # R5: чужое расширение не обрывает список
    def test_other_extensions_do_not_stop_listing(self):
        files = ['readme.a', 'readme.', 'x.$B', 'readme.spa', '.a', 'noext',
                 'good.spg', 'Hrust v1.3.spg']
        fs = FS(STAND_MNU, files)
        a, wc = self.run_editor(fs, ['F2', 'ESC'])
        rows = ref_open(STAND_MNU, files)
        self.assertEqual([r[2] for r in rows if not r[0]], [b'menu\\good.spg'])
        self.assertEqual(self.plugin.word('Count'), 4, 'good, Hrust и пункты WDC, RUD')
        self.assertEqual(self.plugin.byte('CanSave'), 1)
        self.assertEqual(self.status(self.screen(wc, 0)), (b'Menu items:  3 of 20', 0x1F))
        self.assertEqual(a, 3)
        self.assertEqual(fs.mnu(), STAND_MNU)

    # R1, R14: отказ чтения /WC/MENU (API 58 — «конец») не роняет пункты
    # wc.mnu: файл, которого нет в списке, ищется по имени — найден: в список
    # и в меню (прежде круг 1 запрещал запись, круг 0 — терял пункт).
    def test_dir_read_error_keeps_items(self):
        stand = [(b'WDC v1.60.$C', ord('W')), (b'Hrust v1.3.spg', ord('H')),
                 (b'RUD v2.42.spg', ord('R'))]
        for stop in (0, 1, 5):              # файлы: Test, Hrust, NewGame, readme, RUD, WDC
            with self.subTest(stop=stop):
                fs = FS(STAND_MNU, STAND_FILES)
                a, wc = self.run_editor(fs, ['F2', 'ESC'], enum_stop=stop)
                self.assertEqual(self.plugin.byte('CanSave'), 1)
                self.assertEqual(self.marked(), stand)
                self.assertEqual(self.status(self.screen(wc, 0)), (b'Menu items:  3 of 20', 0x1F))
                self.assertEqual(self.status(self.screen(wc, 1)), (b'wc.mnu saved', 0x1F))
                self.assertEqual(a, 3)
                self.assertEqual(fs.mnu(), ref_text(ref_open(STAND_MNU, STAND_FILES)))

    # R14: имя в wc.mnu — другое написание того же файла (регистр кириллицы
    # CP866, «ё»): совпадает, как у поиска ядра (прежде — «не прочитался»)
    def test_case_folds_like_core(self):
        mnu = 'A: game\rmenu\\ИГРА.SPG\r\rB: tree\rmenu\\Ёлка.spg\r'.encode('cp866')
        files = ['игра.spg', 'ёлка.spg']
        fs = FS(mnu, files)
        a, wc = self.run_editor(fs, ['F2', 'ESC'])
        self.assertEqual(self.plugin.byte('CanSave'), 1)
        self.assertEqual(self.plugin.word('Count'), 2, 'файл в списке один раз')
        self.assertEqual(self.marked(), [(files[0].encode('cp866'), ord('A')),
                                         (files[1].encode('cp866'), ord('B'))])
        self.assertEqual(a, 3)
        self.assertEqual(fs.mnu(), ref_text(ref_open(mnu, files)))

    # R14: в wc.mnu короткое имя 8.3 файла с длинным именем: поиск его
    # находит — пункт остаётся под этим именем (F2 его запустит)
    def test_short_alias_keeps_item(self):
        fs = FS(b'A: game\rmenu\\LONGGA~1.SPG\r', ['Long Game.spg'])
        fs.menu.get('Long Game.spg').alias = b'LONGGA~1.SPG'
        a, wc = self.run_editor(fs, ['F2', 'ESC'])
        self.assertEqual(self.plugin.byte('CanSave'), 1)
        self.assertEqual(self.marked(), [(b'LONGGA~1.SPG', ord('A'))])
        self.assertEqual(a, 3)
        self.assertEqual(fs.mnu(), b'A: game\rmenu\\LONGGA~1.SPG\r')

    def test_dir_read_error_after_menu_files_is_harmless(self):
        # Все файлы пунктов wc.mnu прочитаны раньше отказа: недочитан только
        # не пункт меню — запись не теряет ничего.
        files = ['WDC v1.60.$C', 'Hrust v1.3.spg', 'RUD v2.42.spg', 'NewGame.spg']
        fs = FS(STAND_MNU, files)
        a, wc = self.run_editor(fs, ['F2', 'ESC'], enum_stop=3)
        self.assertEqual(a, 3)
        self.assertEqual(fs.mnu(), ref_text(ref_open(STAND_MNU, files[:3])))

    # 2026-12-08: отказ поиска файла пункта — пункт как есть (не красный) и
    # при записи не теряется
    def test_verify_search_error_keeps_item(self):
        fs = FS(STAND_MNU, STAND_FILES)
        err = {b'menu\\wdc v1.60.$c'}
        a, wc = self.run_editor(fs, ['F2', 'ESC'], enum_stop=5, fentry_error=err)
        rows = ref_open(STAND_MNU, STAND_FILES, enum_stop=5, fentry_error=err)
        self.assertEqual(rows[0][2:], [b'menu\\WDC v1.60.$C', b'WDC v1.60', False])
        self.assertEqual(a, 3)
        self.assertEqual(fs.mnu(), STAND_MNU)

    # 2026-12-08: пункт без файла остаётся (красный), файл не .spg/.$C — тоже
    def test_missing_files_kept_red(self):
        mnu = STAND_MNU + b'\rG: ghost\rmenu\\ghost.spg\r\rT: text\rmenu\\readme.txt\r'
        fs = FS(mnu, STAND_FILES)
        a, wc = self.run_editor(fs, ['F2', 'ESC'])
        rows = ref_open(mnu, STAND_FILES)
        self.assertEqual([(r[2], r[4]) for r in rows if r[0]][3:],
                         [(b'menu\\ghost.spg', True), (b'menu\\readme.txt', False)])
        self.assertEqual(a, 3)
        self.assertEqual(fs.mnu(), mnu)

    # R4: цепочка короче файла — чтение и запись не «успешны»
    def test_short_chain_read_refused(self):
        long_mnu = STAND_MNU + b'\r' + b'X: filler\rmenu\\nothing.spg\r\r' * 30
        for mnu, chain in ((STAND_MNU, 0), (long_mnu, 1)):
            with self.subTest(chain=chain):
                fs = FS(mnu, STAND_FILES)
                a, wc = self.run_editor(fs, ['SPACE', 'F2', 'ESC'],
                                        short_chain={b'wc.mnu': chain})
                self.assertEqual(a, 0)
                self.assertEqual(self.status(self.screen(wc, 0)),
                                 (b'wc.mnu could not be read', 0x2F))
                self.assertEqual(fs.mnu(), mnu)

    def test_gfile_refused_on_read(self):
        fs = FS(STAND_MNU, STAND_FILES)
        a, wc = self.run_editor(fs, ['F2', 'ESC'], gfile_fail={b'wc.mnu'})
        self.assertEqual(a, 0)
        self.assertEqual(fs.mnu(), STAND_MNU)
        self.assertEqual(wc.reads, [], 'после отказа GFILE поток не читается')

    def test_short_chain_write_refused(self):
        for kw in ({'short_chain': {b'wcmnu.new': 0}}, {'gfile_fail': {b'wcmnu.new'}}):
            with self.subTest(**{k: repr(v) for k, v in kw.items()}):
                fs = FS(STAND_MNU, STAND_FILES)
                a, wc = self.run_editor(fs, ['F6', 'F2', 'ESC', 'RIGHT', 'ENTER'], **kw)
                self.assertEqual(a, 0)
                self.assertEqual(self.status(self.screen(wc, 2)), (b'wc.mnu was NOT saved', 0x2F))
                self.assertEqual(fs.mnu(), STAND_MNU)
                self.assertIsNone(fs.wc.get('wcmnu.old'))

    # R3: повторная F2 после двух отказов RENAME не удаляет прежний wc.mnu
    def test_retry_keeps_old_copy(self):
        fs = FS(STAND_MNU, STAND_FILES)
        # RENAME: 1 — wc.mnu в wcmnu.old; 2 и 3 — новый не встал и прежний не
        # вернулся. Повтор: 4 — wc.mnu нет; 5 — новый снова не встал; 6 —
        # прежний возвращается на имя. Третья F2 — без отказов.
        a, wc = self.run_editor(fs, ['F6', 'F2', 'F2', 'F2', 'ESC'],
                                fail_calls={(74, 2), (74, 3), (74, 5)})
        self.assertEqual(self.status(self.screen(wc, 2)), (b'wc.mnu was NOT saved', 0x2F))
        self.assertEqual(self.status(self.screen(wc, 3)), (b'wc.mnu was NOT saved', 0x2F))
        self.assertEqual(self.status(self.screen(wc, 4)), (b'wc.mnu saved', 0x1F))
        self.assertEqual(a, 3)
        rows = ref_open(STAND_MNU, STAND_FILES)
        rows.insert(1, rows.pop(0))
        self.assertEqual(fs.mnu(), ref_text(rows))
        self.assertEqual(fs.names(), [b'MENU', b'wc.ini', b'wc.mnu'])

    def test_retry_failure_restores_old_copy(self):
        fs = FS(STAND_MNU, STAND_FILES)
        a, wc = self.run_editor(fs, ['F6', 'F2', 'F2', 'ESC', 'RIGHT', 'ENTER'],
                                fail_calls={(74, 2), (74, 3), (74, 5)})
        self.assertEqual(a, 0)
        self.assertEqual(fs.mnu(), STAND_MNU, 'прежний wc.mnu вернулся на имя')

    # R2, R6: длинные имена
    def test_long_names_limit(self):
        n250 = 'y' * 246 + '.spg'
        n251 = 'x' * 247 + '.spg'
        fs = FS(None, [n251, n250])
        a, wc = self.run_editor(fs, ['SPACE', 'F2', 'ESC'])
        self.assertEqual(self.plugin.word('Count'), 1, 'путь menu\\имя длиннее 255 — не в списке')
        self.assertEqual(a, 3)
        text = fs.mnu()
        self.assertEqual(text, b'Y: ' + b'y' * CAPTION_MAX + b'\rmenu\\' + n250.encode() + b'\r')
        wc = WC(fs, [ord('y')])
        self.assertEqual(self.plugin.run(wc, entry=0x12), 0)
        self.assertEqual(wc.reads[-1][0], n250.encode(), 'F2 запускает пункт с путём в 255')

    def test_long_path_in_wcmnu_skipped(self):
        name = 'x' * 247 + '.spg'
        mnu = b'A: long\rmenu\\' + name.encode() + b'\r\rZ: z\rmenu\\z.spg\r'
        fs = FS(mnu, [name, 'z.spg'])
        a, wc = self.run_editor(fs, ['ESC'])
        self.assertEqual(self.marked(), [(b'z.spg', ord('Z'))])

    def test_record_never_wraps_memory(self):
        p = self.plugin
        for n in (250, 252, 255):
            with self.subTest(n=n):
                def setup(c):
                    s, m = p.sym, c.memory
                    m[s['FreePtr']:s['FreePtr'] + 2] = (0xFF80).to_bytes(2, 'little')
                    m[s['IdxLow']:s['IdxLow'] + 2] = (0xFF82).to_bytes(2, 'little')
                    m[s['Count']:s['Count'] + 2] = (63).to_bytes(2, 'little')
                    m[0xA805:0xA806 + n] = b'A' * (n - 4) + b'.spg\0'   # ENTBUF+5
                    m[0xFF80:0x10000] = b'\xDD' * 0x80
                    m[0x0000:0x0100] = b'\xEE' * 0x100
                c = direct(p, 'AddItem', setup)
                self.assertEqual(c.f & 1, 1 if n <= 250 else 0, 'места нет — CF=1; длинное — не наше')
                self.assertEqual(bytes(c.memory[0xFF80:0x10000]), b'\xDD' * 0x80)
                self.assertEqual(bytes(c.memory[0:0x100]), b'\xEE' * 0x100)
                self.assertEqual(c.memory[p.sym['FreePtr']] | c.memory[p.sym['FreePtr'] + 1] << 8,
                                 0xFF80)

    # R7: управляющий знак в подписи кончает разбор — как в F2 (LF — конец
    # строки, см. test_line_ends_lf_and_crlf)
    def test_control_char_in_caption_stops_like_f2(self):
        for control in (b'\t', b'\x1f'):
            with self.subTest(control=control):
                mnu = b'A: first\rmenu\\a.spg\r\rB: bad' + control + b'text\rmenu\\b.spg\r'
                fs = FS(mnu, ['a.spg', 'b.spg'])
                wc = WC(fs, ['ESC'])
                self.plugin.run(wc, entry=0x12)
                self.assertEqual(self.plugin.byte('F2.F2H'), 1)
                self.run_editor(fs, ['ESC'])
                self.assertEqual(self.marked(), [(b'a.spg', ord('A'))])

    # R10: «*» снимается, когда правку вернули, и при тексте длиннее 2047
    def test_overflow_menu_clean_after_undo(self):
        # «K:» без пробела: редактор пишет «K: » — на 20 байт длиннее 2047
        names = ['%02d' % i + 'x' * 68 + '.spg' for i in range(20)]
        mnu = b'\r'.join(bytes([65 + i]) + b':' + b'c' * 18 + b'\rmenu\\' + n.encode() + b'\r'
                         for i, n in enumerate(names))
        self.assertLessEqual(len(mnu), 2047)
        self.assertGreater(len(mnu) + 20, 2047)
        fs = FS(mnu, names)
        a, wc = self.run_editor(fs, ['F6', 'F5', 'ESC'])
        self.assertEqual(a, 0)
        self.assertEqual(wc.yn_calls, [], 'правку вернули — вопроса нет')
        self.assertEqual(bytes(self.screen(wc, 1).text[0][27:35]), b'*F2 MENU')
        self.assertEqual(bytes(self.screen(wc, 2).text[0][27:34]), b'F2 MENU')
        a, wc = self.run_editor(FS(mnu, names), ['F6', 'F2', 'ESC', 'RIGHT', 'ENTER'])
        self.assertEqual(self.status(self.screen(wc, 2)), (b'wc.mnu would be too long', 0x2F))

    # R9: прерывания на выходе — как на входе
    def test_interrupts_restored(self):
        for ei in (False, True):
            with self.subTest(ei=ei):
                self.run_editor(FS(STAND_MNU, STAND_FILES), ['ESC'], ei=ei)
                self.assertEqual(iff1(self.plugin.cpu), int(ei))
                wc = WC(FS(STAND_MNU, STAND_FILES), ['ESC'])
                self.plugin.run(wc, entry=0x12, ei=ei)
                self.assertEqual(iff1(self.plugin.cpu), int(ei))

    # Ложный P/V у LD A,I (NMOS Z80: IRQ в ту же минуту): вход с EI, P/V=0, а
    # обработчик IM2 WC успел увеличить счётчик #6009 — выход всё равно с EI
    def test_false_pv_on_ld_a_i(self):
        p = self.plugin

        def irq(c):
            c.f &= ~0x04
            c.memory[0x6009] = (c.memory[0x6009] + 1) & 0xFF

        sites = ld_a_i()
        self.assertTrue(sites, 'в листинге нет LD A,I')
        for entry in (0x03, 0x12):
            with self.subTest(entry=entry):
                wc = WC(FS(STAND_MNU, STAND_FILES), ['ESC'])
                p.run(wc, entry=entry, ei=True, hooks={a + 2: irq for a in sites})
                self.assertEqual(iff1(p.cpu), 1)

    # Конец строки wc.mnu — CR, LF или CR LF (набранный на PC): F2 и редактор
    # видят те же пункты; редактор пишет CR
    def test_line_ends_lf_and_crlf(self):
        p = self.plugin
        caps = [b'W: WDC v1.60', b'H: Hrust 1.3 (TR-DOS Only!)', b'R: RUD 2.42 (TR-DOS Only!)']
        paths = [b'menu\\WDC v1.60.$C', b'menu\\Hrust v1.3.spg', b'menu\\RUD v2.42.spg']
        for eol in (b'\n', b'\r\n'):
            with self.subTest(eol=eol):
                mnu = STAND_MNU.replace(b'\r', eol)
                wc = WC(FS(mnu, STAND_FILES), ['ESC'])
                self.assertEqual(p.run(wc, entry=0x12), 0)
                self.assertEqual(p.byte('F2.F2H'), 3)
                m = p.cpu.memory
                bu, ex = p.sym['F2.F2BU'], p.sym['F2.F2BUEX']
                self.assertEqual(bytes(m[bu:bu + 200]).split(b'\0')[0], b'\r'.join(caps) + b'\r')
                self.assertEqual(bytes(m[ex:ex + 200]).split(b'\0')[:3], paths)
                fs = FS(mnu, STAND_FILES)
                a, wc = self.run_editor(fs, ['F2', 'ESC'])
                self.assertEqual(self.marked(), [(b'WDC v1.60.$C', ord('W')),
                                                 (b'Hrust v1.3.spg', ord('H')),
                                                 (b'RUD v2.42.spg', ord('R'))])
                self.assertEqual(a, 3)
                self.assertEqual(fs.mnu(), ref_text(ref_open(mnu, STAND_FILES)))
                self.assertNotIn(10, fs.mnu())

    def f2_refused(self, wc, text):
        p = self.plugin
        self.assertEqual(p.run(wc, entry=0x12, limit=20000), 0)
        self.assertFalse(any(w.ix == p.sym['F2.F2WND'] for w in wc.history), 'меню не открыто')
        self.assertEqual(p.word('F2.F2ERRME'), p.sym[text])

    # R15: F2 читает wc.mnu с проверкой: отказ GFILE, отказ чтения и цепочка
    # короче файла — «WC.MNU read error!»; меню из части файла или из
    # прежнего текста буфера не открывается
    def test_f2_read_checked(self):
        long_mnu = b'A: first\rmenu\\a.spg\r' + b'\r' * 600 + b'B: second\rmenu\\b.spg\r'
        files = STAND_FILES + ['a.spg', 'b.spg']
        cases = (('short', long_mnu, {'short_chain': {b'wc.mnu': 1}}, [(b'wc.mnu', 2)]),
                 ('io', STAND_MNU, {'fail_calls': {(48, 1)},
                                    'seed': {0xA000: STAND_MNU + b'\0'}}, []),
                 ('gfile', STAND_MNU, {'gfile_fail': {b'wc.mnu'}}, []))
        for name, mnu, kw, reads in cases:
            with self.subTest(name):
                wc = WC(FS(mnu, files), [], **kw)
                self.f2_refused(wc, 'F2.F2ER8TX')
                self.assertEqual(wc.reads, reads)

    def test_f2_empty_wcmnu_not_read(self):
        wc = WC(FS(b'', STAND_FILES), [])
        self.f2_refused(wc, 'F2.F2ER3TX')
        self.assertEqual(wc.reads, [], 'читать нечего')

    def test_f2_gfile_refused_on_program(self):
        p = self.plugin
        wc = WC(FS(b'A: a\rmenu\\a.spg\r', ['a.spg']), [ord('a')], gfile_fail={b'a.spg'})
        self.assertEqual(p.run(wc, entry=0x12, limit=20000), 0)
        self.assertEqual([n for n, _ in wc.reads], [b'wc.mnu'], 'после отказа GFILE не читать')
        self.assertEqual(p.word('F2.F2ERRME'), p.sym['F2.F2ER8TX'])

    # R16: пустая строка пути — пункт со своим (пустым) путём: его клавиша не
    # запускает путь следующего пункта
    def test_f2_empty_path_has_own_slot(self):
        p = self.plugin
        text = b'A: empty\r\rB: real\rmenu\\b.spg\r'
        for key, err, reads in ((ord('a'), 'F2.F2ER5TX', [b'wc.mnu']),
                                (ord('b'), 'F2.F2ERX5T', [b'wc.mnu', b'b.spg'])):
            with self.subTest(key=chr(key)):
                wc = WC(FS(text, ['b.spg']), [key])
                self.assertEqual(p.run(wc, entry=0x12, limit=20000), 0)
                self.assertEqual(p.byte('F2.F2H'), 2)
                self.assertEqual(p.word('F2.F2ERRME'), p.sym[err])
                self.assertEqual([n for n, _ in wc.reads], reads)

    # R17: оборванный пункт откатывается целиком; клавиша ищется только среди
    # пунктов меню (прежде «b» находила начало подписи B и брала путь,
    # оставшийся в буфере от прежнего запуска)
    def test_f2_broken_caption_rolled_back(self):
        p = self.plugin
        text = b'A: valid\rmenu\\a.spg\r\rB: broken\tcaption\rmenu\\b.spg\r'
        second = p.sym['F2.F2BUEX'] + len(b'menu\\a.spg\0')
        wc = WC(FS(text, ['a.spg', 'old.spg']), [ord('b'), 'ESC'],
                seed={second: b'menu\\old.spg\0'})
        self.assertEqual(p.run(wc, entry=0x12, limit=20000), 0)
        self.assertEqual(p.byte('F2.F2H'), 1)
        bu = p.sym['F2.F2BU']
        self.assertEqual(bytes(p.cpu.memory[bu:bu + 10]), b'A: valid\r\0')
        self.assertEqual([n for n, _ in wc.reads], [b'wc.mnu'])


# --- пути не из /WC/MENU, подписи, окно выбора (2026-12-08) --------------------

USER_MENU = [(b'Z', b'zifi', b'menu\\zifi.spg'),
             (b'P', b'proteusT', b'menu\\proteusT.$C'),
             (b'F', b'fatall', b'menu\\fatall.$c'),
             (b'W', b'wildple', b'menu\\wildple.spg'),
             (b'R', b'rc_2_6fr', b'menu\\rc_2_6fr.spg'),
             (b'C', b'WDC v1.60', b'menu\\WDC v1.60.$C'),
             (b'U', b'Hrust v1.3', b'menu\\Hrust v1.3.spg'),
             (b'V', b'RUD v2.42', b'menu\\RUD v2.42.spg'),
             (b'M', b'DCU 2.31m', b'menu\\DCU 2.31m.$c'),
             (b'D', b'demeter', b'menu\\demeter.$c'),
             (b'Q', b'Quake2', b'..\\GAMES\\VDAC4\\QUAKE2\\_Q2.spg')]
USER_MNU = b'\r'.join(b'%s: %s\r%s\r' % it for it in USER_MENU)
QUAKE = b'..\\GAMES\\VDAC4\\QUAKE2\\_Q2.spg'


def add_world(fs):
    """Каталоги загрузочного тома вне WC: GAMES, DEMOS и файл в корне."""
    fs.put('GAMES\\VDAC4\\QUAKE2\\_Q2.spg', data=bytes(700))
    fs.put('GAMES\\arcade.spg', data=bytes(700))
    fs.put('GAMES\\readme.txt', data=bytes(10))
    fs.put('DEMOS\\megademo.spg', data=bytes(700))
    fs.put('DEMOS\\intro.$C', data=bytes(700))
    fs.put('boot.$C', data=bytes(700))
    return fs


def user_fs(mnu=USER_MNU):
    files = [p[5:].decode('cp866') for _, _, p in USER_MENU if p.startswith(b'menu\\')]
    return add_world(FS(mnu, files))


ROOT = [(b'DEMOS', 1), (b'GAMES', 1), (b'WC', 1), (b'boot.$C', 2)]
GAMES = [(b'..', 0), (b'VDAC4', 1), (b'arcade.spg', 2)]
PICK_ROWS = 25 - 12 + 1                         # окно выбора при 25 строках


class ForeignPaths(unittest.TestCase):
    """Пути не из /WC/MENU: держатся байт в байт, файла нет — красные;
    подпись — F4; Ins — файл из любого каталога."""

    @classmethod
    def setUpClass(cls):
        cls.plugin = Plugin()

    def run_editor(self, fs, keys, **kw):
        wc = WC(fs, keys, **kw)
        a = self.plugin.run(wc)
        return a, wc

    def screen(self, wc, i):
        return wc.snaps[i][1][self.plugin.sym['Window']]

    assert_rows = MenuEditor.assert_rows
    status = MenuEditor.status
    assert_status = MenuEditor.assert_status

    def assert_pick(self, win, entries, sel, folder, top=0):
        """Окно выбора: строки, курсор, строка пути «\\каталог\\имя»."""
        self.assertEqual((win.w, win.h), (WIN_W, PICK_ROWS + 6))
        self.assertEqual(win.desc[10], 2, 'разделитель — над строкой пути')
        self.assertEqual(win.title, b'ADD FILE')
        self.assertEqual(bytes(win.text[0][27:35]), b'ADD FILE', 'заголовок по центру')
        self.assertEqual(win.foot, b'Enter - open/add  Backspace - up  Esc - cancel')
        for i in range(PICK_ROWS):
            j = top + i
            exp = ref_pick_row(*entries[j]) if j < len(entries) else b' ' * TEXT_W
            self.assertEqual(win.row(2 + i), exp, 'строка %d' % i)
            if j < len(entries):
                self.assertEqual(win.color[2 + i][1], 0xF0 if j == sel else 0x1F)
        name, rank = entries[sel]
        if rank == 0:
            full = b'\\' + folder.rstrip(b'\\').rpartition(b'\\')[0]
            full = full.rstrip(b'\\') + b'\\'
        else:
            full = b'\\' + folder + name + (b'\\' if rank == 1 else b'')
        self.assertEqual(win.row(win.h - 2), ref_path_row(full))

    # --- чужие пути ----------------------------------------------------------

    def test_user_menu_byte_for_byte(self):
        fs = user_fs()
        a, wc = self.run_editor(fs, ['END', 'F2', 'ESC'])
        rows = ref_open(USER_MNU, fs=user_fs())
        self.assertEqual(rows[10], [True, ord('Q'), QUAKE, b'Quake2', False])
        self.assertEqual(len(rows), 11)
        end = self.screen(wc, 1)
        self.assertEqual(end.h, 11 + 7)
        self.assert_rows(end, rows, sel=10)
        self.assertEqual(end.row(end.h - 3).rstrip(), b'  ' + QUAKE)
        self.assert_status(end, b'Menu items: 11 of 20')
        self.assertEqual(a, 3)
        self.assertEqual(fs.mnu(), USER_MNU, 'записан байт в байт')
        wc = WC(fs, [ord('q')])
        self.assertEqual(self.plugin.run(wc, entry=0x12), 0)
        self.assertEqual(wc.reads[-1], (b'_Q2.spg', 2), 'F2 запускает «..\\» путь')

    def test_user_menu_crlf_paths_kept(self):
        mnu = USER_MNU.replace(b'\r', b'\r\n')
        fs = user_fs(mnu)
        a, wc = self.run_editor(fs, ['F2', 'ESC'])
        self.assertEqual(a, 3)
        self.assertEqual(fs.mnu(), USER_MNU, 'конец строки — CR, пути те же')

    def test_missing_foreign_file_red(self):
        fs = user_fs()
        fs.root.get('GAMES').get('VDAC4').get('QUAKE2').children.clear()
        a, wc = self.run_editor(fs, ['END', 'UP', 'ESC'])
        self.assertEqual(a, 0)
        rows = ref_open(USER_MNU, fs=fs)
        self.assertTrue(rows[10][4])
        cur = self.screen(wc, 1)
        self.assert_rows(cur, rows, sel=10)
        self.assertEqual(cur.color[2 + 10][1], 0xF2, 'под курсором — красный на белом')
        self.assertEqual(cur.row(cur.h - 3).rstrip(), b'  ' + QUAKE + b' - file not found')
        self.assertEqual(cur.color[cur.h - 3][1], 0x1A)
        other = self.screen(wc, 2)
        self.assertEqual(other.color[2 + 10][1], 0x1A, 'без курсора — красный на синем')
        self.assertEqual(other.row(other.h - 3), ref_path_row(b'menu\\demeter.$c'))

    def test_long_path_row_shows_end(self):
        deep = 'LONGFOLDERNAME\\' * 5 + 'last.spg'
        path = b'..\\' + deep.encode()
        mnu = b'L: long\r' + path + b'\r\rG: gone\r' + path.replace(b'last', b'gone') + b'\r'
        fs = FS(mnu, [])
        fs.put(deep, data=bytes(700))
        a, wc = self.run_editor(fs, ['DOWN', 'ESC'])
        first, second = self.screen(wc, 0), self.screen(wc, 1)
        self.assertEqual(first.row(first.h - 3), ref_path_row(path))
        self.assertTrue(first.row(first.h - 3).startswith(b'  ...') and
                        first.row(first.h - 3).rstrip().endswith(b'last.spg'))
        gone = path.replace(b'last', b'gone')
        self.assertEqual(second.row(second.h - 3), ref_path_row(gone, True))
        self.assertTrue(second.row(second.h - 3).rstrip().endswith(b'gone.spg - file not found'))

    def test_space_drops_foreign_item(self):
        fs = user_fs()
        a, wc = self.run_editor(fs, ['DOWN', 'DOWN', 'SPACE', 'END', 'SPACE', 'F2', 'ESC'])
        self.assertEqual(a, 3)
        off = self.screen(wc, 5)
        rows = ref_open(USER_MNU, fs=user_fs())
        for i in (2, 10):
            rows[i][0], rows[i][1] = False, 0
        self.assert_rows(off, rows, sel=10)
        self.assertEqual(bytes(off.text[0][27:35]), b'*F2 MENU')
        left = [it for i, it in enumerate(USER_MENU) if i not in (2, 10)]
        self.assertEqual(fs.mnu(), b'\r'.join(b'%s: %s\r%s\r' % it for it in left))
        again = ref_open(fs.mnu(), fs=fs)
        self.assertEqual(again[-1], [False, 0, b'menu\\fatall.$c', b'fatall', False])
        self.assertFalse(any(r[2] == QUAKE for r in again), 'чужой путь — больше не в окне')

    # --- подпись (F4) --------------------------------------------------------

    def field(self, win, y, text):
        """Поле правки в строке y: «[текст___]» с колонки 10 строки."""
        self.assertEqual(win.row(y)[10:49], b'[' + text + b'_' * (CAPTION_MAX - len(text)) + b']')
        self.assertEqual(win.color[y][1], 0x1F, 'строка правки — цветом окна')
        cur = 11 + 1 + len(text)
        self.assertEqual(win.color[y][cur], 0xF0, 'курсор поля — за последним знаком')

    def test_f4_caption_edit(self):
        fs = FS(STAND_MNU, STAND_FILES)
        keys = ['F4'] + ['BACKSPACE'] * 5 + [ord('X'), 'CTRLSHIFT', 0xA0, 'ENTER', 'F2', 'ESC']
        a, wc = self.run_editor(fs, keys)
        self.assertEqual(a, 3)
        start = self.screen(wc, 1)
        self.field(start, 2, b'WDC v1.60')
        self.assertEqual(start.foot, b'ENG  Ctrl+Shift - language  Enter - accept  Esc - cancel')
        self.field(self.screen(wc, 7), 2, b'WDC X')
        rus = self.screen(wc, 8)
        self.assertEqual(rus.foot, b'RUS  Ctrl+Shift - language  Enter - accept  Esc - cancel')
        self.assertEqual(bytes(rus.text[rus.h - 1][3:59]), rus.foot)
        self.field(self.screen(wc, 9), 2, b'WDC X\xa0')
        self.assertEqual(wc.typed, [(0, ord('X')), (0, 0xA0)], 'знаки — с раскладкой (A\'=0)')
        done = self.screen(wc, 10)
        rows = ref_open(STAND_MNU, STAND_FILES)
        rows[0][3] = b'WDC X\xa0'
        self.assert_rows(done, rows)
        self.assertEqual(bytes(done.text[0][27:35]), b'*F2 MENU')
        self.assertEqual(done.foot, b'Space on/off  Ins add  F4 name  F5/F6 move  F2 save  Esc')
        self.assertEqual(bytes(self.screen(wc, 11).text[0][27:34]), b'F2 MENU')
        self.assertEqual(fs.mnu(), STAND_MNU.replace(b'W: WDC v1.60', b'W: WDC X\xa0'))
        self.assertEqual(self.plugin.cpu.memory[0x781A], 1, 'язык — общий с WC')

    def test_f4_esc_and_same_text_are_not_edits(self):
        for keys in (['F4', 'BACKSPACE', 'ESC', 'ESC'],
                     ['F4', 'BACKSPACE', ord('0'), 'ENTER', 'ESC']):
            with self.subTest(keys=keys):
                fs = FS(STAND_MNU, STAND_FILES)
                a, wc = self.run_editor(fs, keys)
                self.assertEqual(a, 0)
                self.assertEqual(wc.yn_calls, [], 'правки нет — вопроса нет')
                last = self.screen(wc, -1)
                self.assertEqual(bytes(last.text[0][27:34]), b'F2 MENU')
                self.assert_rows(last, ref_open(STAND_MNU, STAND_FILES))
                self.assertEqual(fs.mnu(), STAND_MNU)

    def test_f4_limit_and_unchecked_item(self):
        fs = FS(STAND_MNU, STAND_FILES)
        keys = ['DOWN', 'DOWN', 'DOWN', 'F4'] + [ord('n')] * 31 + ['ENTER', 'SPACE', 'F2', 'ESC']
        a, wc = self.run_editor(fs, keys)
        full = self.screen(wc, 4 + 30)
        text = b'NewGame' + b'n' * 30
        self.assertEqual(full.row(5)[10:49], b'[' + text + b']')
        self.assertEqual(full.color[5][11 + 1 + 37], 0xF0, 'поле полно — курсор на «]»')
        unchecked = self.screen(wc, 4 + 31 + 1)
        self.assertEqual(bytes(unchecked.text[0][27:34]), b'F2 MENU', 'не пункт меню — не правка')
        self.assertEqual(a, 3)
        self.assertEqual(fs.mnu(), STAND_MNU + b'\rN: ' + text + b'\rmenu\\NewGame.spg\r')

    # --- окно выбора (Ins) ---------------------------------------------------

    def test_ins_adds_file_below_cursor(self):
        stand = add_world(FS(STAND_MNU, STAND_FILES))
        keys = ['DOWN', 'INS', 'DOWN', 'ENTER', 'DOWN', 'DOWN', 'ENTER', 'F2', 'ESC']
        a, wc = self.run_editor(stand, keys)
        self.assert_pick(self.screen(wc, 2), ROOT, 0, b'')
        self.assert_pick(self.screen(wc, 3), ROOT, 1, b'')
        self.assert_pick(self.screen(wc, 4), GAMES, 0, b'GAMES\\')
        self.assert_pick(self.screen(wc, 5), GAMES, 1, b'GAMES\\')
        self.assert_pick(self.screen(wc, 6), GAMES, 2, b'GAMES\\')
        added = self.screen(wc, 7)
        rows = ref_open(STAND_MNU, STAND_FILES)
        rows.insert(2, [True, ord('A'), b'..\\GAMES\\arcade.spg', b'arcade', False])
        self.assertEqual(added.h, len(rows) + 7)
        self.assert_rows(added, rows, sel=2)
        self.assertEqual(bytes(added.text[0][27:35]), b'*F2 MENU')
        self.assert_status(added, b'Menu items:  4 of 20')
        self.assertEqual(added.foot, b'Space on/off  Ins add  F4 name  F5/F6 move  F2 save  Esc')
        self.assertEqual(a, 3)
        self.assertEqual(stand.mnu(), ref_text(rows))
        wc = WC(stand, [ord('a')])
        self.assertEqual(self.plugin.run(wc, entry=0x12), 0)
        self.assertEqual(wc.reads[-1], (b'arcade.spg', 2), 'F2 запускает добавленный')

    def test_ins_into_empty_list(self):
        fs = add_world(FS(None, []))
        a, wc = self.run_editor(fs, ['INS', 'DOWN', 'ENTER', 'DOWN', 'DOWN', 'ENTER', 'F2', 'ESC'])
        self.assertEqual(a, 3)
        self.assertEqual(fs.mnu(), b'A: arcade\r..\\GAMES\\arcade.spg\r')

    def test_backspace_and_dotdot_return_to_folder(self):
        fs = user_fs()
        keys = ['INS', 'DOWN', 'ENTER', 'DOWN', 'ENTER', 'BACKSPACE', 'ENTER', 'ENTER',
                'ESC', 'ESC']
        a, wc = self.run_editor(fs, keys)
        vdac4 = [(b'..', 0), (b'QUAKE2', 1)]
        self.assert_pick(self.screen(wc, 5), vdac4, 0, b'GAMES\\VDAC4\\')
        self.assert_pick(self.screen(wc, 6), GAMES, 1, b'GAMES\\')       # Backspace
        self.assert_pick(self.screen(wc, 7), vdac4, 0, b'GAMES\\VDAC4\\')
        self.assert_pick(self.screen(wc, 8), GAMES, 1, b'GAMES\\')       # Enter на «..»
        back = self.screen(wc, 9)
        self.assertEqual(bytes(back.text[0][27:34]), b'F2 MENU', 'Esc — без правки')
        self.assertEqual(back.h, 11 + 7)
        self.assertEqual(a, 0)
        self.assertEqual(wc.yn_calls, [])

    def test_ins_wc_menu_file_is_the_list_record(self):
        fs = add_world(FS(STAND_MNU, STAND_FILES))
        keys = (['DOWN', 'INS', 'DOWN', 'DOWN', 'ENTER', 'DOWN', 'ENTER'] + ['DOWN'] * 5
                + ['ENTER', 'F2', 'ESC'])
        a, wc = self.run_editor(fs, keys)
        self.assert_pick(self.screen(wc, 5), [(b'..', 0), (b'MENU', 1)], 0, b'WC\\')
        menu = [(b'..', 0), (b'SUB', 1), (b'Hrust v1.3.spg', 2), (b'NewGame.spg', 2),
                (b'RUD v2.42.spg', 2), (b'Test.$C', 2), (b'WDC v1.60.$C', 2)]
        self.assert_pick(self.screen(wc, 12), menu, 5, b'WC\\MENU\\')
        done = self.screen(wc, 13)
        rows = ref_open(STAND_MNU, STAND_FILES)
        rows[4][0], rows[4][1] = True, ord('T')
        self.assertEqual(done.h, len(rows) + 7, 'запись та же — строк столько же')
        self.assert_rows(done, rows, sel=4)
        self.assertEqual(a, 3)
        self.assertEqual(fs.mnu(), STAND_MNU + b'\rT: Test\rmenu\\Test.$C\r')

    def test_ins_same_foreign_path_moves_cursor(self):
        fs = user_fs()
        keys = ['INS', 'DOWN', 'ENTER', 'DOWN', 'ENTER', 'DOWN', 'ENTER', 'DOWN', 'ENTER', 'ESC']
        a, wc = self.run_editor(fs, keys)
        last = self.screen(wc, -1)
        rows = ref_open(USER_MNU, fs=user_fs())
        self.assert_rows(last, rows, sel=10)
        self.assertEqual(bytes(last.text[0][27:34]), b'F2 MENU', 'повтора нет — правки нет')
        self.assertEqual(a, 0)

    def test_picker_long_path_refused(self):
        fs = FS(STAND_MNU, STAND_FILES)
        d = 'D' * 200
        fs.put(d + '\\' + 'E' * 60 + '\\x.spg', data=bytes(700))
        fs.put(d + '\\' + 'f' * 60 + '.spg', data=bytes(700))
        keys = ['INS', 'ENTER', 'DOWN', 'ENTER', 'DOWN', 'ENTER', 'UP', 'ESC', 'ESC']
        a, wc = self.run_editor(fs, keys)
        inside = [(b'..', 0), (b'E' * 60, 1), (b'f' * 60 + b'.spg', 2)]
        self.assert_pick(self.screen(wc, 2), inside, 0, d.encode() + b'\\')
        self.assert_pick(self.screen(wc, 3), inside, 1, d.encode() + b'\\')
        for i in (4, 6):
            win = self.screen(wc, i)
            self.assertEqual(win.row(win.h - 2), centered(b'Path is too long'))
            self.assertEqual(win.color[win.h - 2][1], 0x2F)
        self.assert_pick(self.screen(wc, 7), inside, 1, d.encode() + b'\\')
        self.assertEqual(a, 0)
        self.assertEqual(fs.mnu(), STAND_MNU)

    def test_picker_unreadable_folder(self):
        fs = user_fs()
        keys = ['INS', 'DOWN', 'ENTER', 'BACKSPACE', 'ESC', 'ESC']
        a, wc = self.run_editor(fs, keys, fentry_error={b'games'})     # каталоги — по одному
        bad = self.screen(wc, 3)
        self.assertEqual(bad.row(2), centered(b'No folders or .spg/.$C files'))
        self.assertEqual(bad.row(bad.h - 2), centered(b'Folder could not be read'))
        self.assertEqual(bad.color[bad.h - 2][1], 0x2F)
        self.assert_pick(self.screen(wc, 4), ROOT, 1, b'')
        self.assertEqual(a, 0)

    def test_ins_refused_when_menu_full(self):
        mnu = b'\r'.join(b'%c: x\rmenu\\f%02d.spg\r' % (65 + i, i) for i in range(20))
        fs = FS(mnu, ['f%02d.spg' % i for i in range(20)])
        a, wc = self.run_editor(fs, ['INS', 'ESC'])
        self.assert_status(self.screen(wc, 1), b'Menu can hold 20 items at most', 0x2F)
        self.assertEqual(len(wc.history), 1, 'окно выбора не открывалось')
        self.assertEqual(a, 0)


if __name__ == '__main__':
    unittest.main()

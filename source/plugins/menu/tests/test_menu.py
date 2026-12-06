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
        parent.children.append(n)
        return n

    def mnu(self):
        n = self.wc.get('wc.mnu')
        return None if n is None else bytes(n.data)

    def names(self):
        return sorted(n.name for n in self.wc.children)


# --- модель WC ----------------------------------------------------------------

class Window:
    def __init__(self, ix, desc):
        self.ix = ix
        self.desc = bytes(desc)
        self.w, self.h = desc[4], desc[5]
        self.text = [bytearray(b' ' * self.w) for _ in range(self.h)]
        self.color = [bytearray(self.w) for _ in range(self.h)]

    def copy(self):
        w = Window(self.ix, self.desc)
        w.text = [bytearray(r) for r in self.text]
        w.color = [bytearray(r) for r in self.color]
        return w

    def row(self, y):
        return bytes(self.text[y][1:self.w - 1])


class WC:
    KEYMAP = {16: 'SPACE', 17: 'UP', 18: 'DOWN', 22: 'ENTER', 23: 'ESC', 25: 'PGUP',
              26: 'PGDN', 27: 'HOME', 28: 'END', 30: 'F2', 33: 'F5', 34: 'F6'}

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
        node = self.active
        parts = path.split(b'\\')
        for i, part in enumerate(parts):
            last = i == len(parts) - 1
            want_dir = kind == 0x10 if last else True
            node = node.find(part, want_dir) if node else None
        return node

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
        if api == 42:
            assert alt_a == 1, 'KBSCN: нужен сырой стол'
            if self.armed and self.keys and isinstance(self.keys[0], int):
                self.snapshot(self.keys[0])
                cpu.a = self.keys.pop(0)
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
            win = Window(ix, desc)
            self.windows[ix] = win
            self.history.append(win)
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
            assert alt_a == 1, 'NXTETY2: маска %02X' % alt_a
            files = [n for n in self.active.children if not n.is_dir]
            if self.enum >= len(files) or self.enum == self.enum_stop:
                self.flags(cpu, zero=True)
                self.map(cpu, TXT)
                return self.ret(cpu)
            n = files[self.enum]
            self.enum += 1
            out = bytes([0x20]) + n.name + b'\0'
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


def norm_key(c):
    if 0x61 <= c <= 0x7A:
        c -= 0x20
    return c if c in KEYS else 0


def ref_parse(text):
    """Пункты wc.mnu (клавиша, путь) — как разбирает редактор (MatchMnu):
    конец строки — CR, LF или CR LF; строка без «:» вторым знаком и
    управляющий знак в подписи кончают разбор; путь длиннее 255 — пропуск."""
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
        while True:                             # подпись
            if i >= n or text[i] == 0:
                return out
            c = text[i]
            i += 1
            if c == 13:
                if i < n and text[i] == 10:
                    i += 1
                break
            if c == 10:
                break
            if c < 0x20:
                return out
        k = i
        while k < n and text[k] not in (0, 10, 13):
            k += 1
        if k - i <= 255:
            out.append((key, text[i:k]))
        if k >= n or text[k] == 0:
            return out
        i = k + 1


def ref_open(mnu, files):
    """Строки окна после открытия: [(в меню, клавиша, имя)]."""
    names = [f.encode('cp866') for f in files if not f.endswith('\\')]
    names = [nm for nm in names if is_runnable(nm)]
    rows, used = [], set()
    for key, path in ref_parse((mnu or b'')[:2047]):
        if len(rows) >= 20 or len(path) <= 5 or low(path[:5]) != b'menu\\':
            continue
        name = path[5:]
        if b'\\' in name:
            continue
        hit = next((nm for nm in names if fold(nm) == fold(name)), None)
        if hit is None or any(r[2] == hit for r in rows):
            continue
        k = norm_key(key)
        if k in used:
            k = 0
        if k:
            used.add(k)
        rows.append([True, k, hit])
    rest = [nm for nm in names if not any(r[2] == nm for r in rows)]
    rows += [[False, 0, nm] for nm in sorted(rest, key=lambda b: bytes(
        c - 0x20 if 0x61 <= c <= 0x7A else c for c in b))]
    for r in rows:
        if r[0] and not r[1]:
            give_key(rows, r)
    return rows


def give_key(rows, r):
    """Клавиша пункта: первая свободная латинская буква подписи (в пределах
    CAPTION_MAX знаков, что видит F2), иначе первая свободная из A..Z, 0..9."""
    used = {x[1] for x in rows if x[0] and x[1]}
    for c in caption(r[2])[:CAPTION_MAX]:
        u = c - 0x20 if 0x61 <= c <= 0x7A else c
        if 0x41 <= u <= 0x5A and u not in used:
            r[1] = u
            return
    for k in KEYS:
        if k not in used:
            r[1] = k
            return


def ref_text(rows):
    items = [b'%c: %s\rmenu\\%s\r' % (r[1], caption(r[2])[:CAPTION_MAX], r[2]) for r in rows if r[0]]
    return b'\r'.join(items) if items else b'\r'


def ref_row(on, key, name):
    line = bytearray(b' ' * TEXT_W)
    line[2:5] = b'[x]' if on else b'[ ]'
    if on:
        line[7] = key
    cap = caption(name)
    cap = cap if len(cap) <= 43 else cap[:40] + b'...'
    line[11:11 + len(cap)] = cap
    ext = name[name.rfind(b'.') + 1:]
    line[58 - len(ext):58] = ext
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

    def assert_rows(self, win, rows, top=0):
        n = win.h - 6
        for i in range(n):
            j = top + i
            exp = ref_row(*rows[j]) if j < len(rows) else b' ' * TEXT_W
            self.assertEqual(win.row(2 + i), exp, 'строка %d' % i)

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
        self.assertEqual([(r[0], r[1], r[2]) for r in rows],
                         [(True, ord('W'), b'WDC v1.60.$C'), (True, ord('H'), b'Hrust v1.3.spg'),
                          (True, ord('R'), b'RUD v2.42.spg'), (False, 0, b'NewGame.spg'),
                          (False, 0, b'Test.$C')])
        self.assertEqual((win.w, win.h), (WIN_W, len(rows) + 6))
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
        foot = self.plugin.text_at(win.desc[14] | win.desc[15] << 8)
        self.assertEqual(foot[2:], b'Space on/off  A-Z,0-9 key  F5/F6 move  F2 save  Esc exit')

    def test_stale_lines_dropped_keys_fixed(self):
        mnu = (b'a: first\rmenu\\one.spg\r\r'
               b'Q: ghost\rmenu\\missing.spg\r\r'
               b'A: dup key\rmenu\\TWO.SPG\r\r'
               b'#: bad key\rMENU\\three.$c\r\r'
               b'O: twice\rmenu\\one.spg\r\r'
               b'S: sub\rmenu\\SUB\\four.spg\r\r'
               b'Z: other dir\rgames\\five.spg\r')
        files = ['one.spg', 'two.spg', 'three.$c', 'four.spg', 'five.spg', 'zz.SPG']
        fs = FS(mnu, files)
        a, wc = self.run_editor(fs, ['F2', 'ESC'])
        self.assertEqual(a, 3)
        rows = ref_open(mnu, files)
        win = self.screen(wc, 0)
        self.assert_rows(win, rows)
        self.assertEqual(bytes(win.text[0][27:34]), b'F2 MENU', 'выпадение — не правка')
        self.assertEqual([(r[1], r[2]) for r in rows if r[0]],
                         [(ord('A'), b'one.spg'), (ord('T'), b'two.spg'),
                          (ord('H'), b'three.$c')])
        self.assertEqual(fs.mnu(), ref_text(rows))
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
        self.assert_rows(before_save, rows)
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
        self.assert_rows(self.screen(wc, 4), rows)     # «q» на неотмеченной — ничего
        rows[3][0], rows[3][1] = True, ord('W')
        rows[0][1] = ord('N')                            # у WDC — прежняя клавиша NewGame
        self.assert_rows(self.screen(wc, 6), rows)
        rows[3][1] = ord('5')
        self.assert_rows(self.screen(wc, 7), rows)
        self.assert_rows(self.screen(wc, 8), rows)       # «#» — не клавиша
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
        for y in (2, 3, 5, 6):
            self.assertEqual(ask.row(y), b' ' * TEXT_W)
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
        self.assert_rows(back, rows)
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
        self.assertEqual(first.h, 7)
        self.assertEqual(first.row(2), centered(b'No .spg or .$C files in /WC/MENU'))
        self.assert_status(first, b'No folder /WC/MENU', 0x2F)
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
        self.assert_status(self.screen(wc, 1), b'Menu items:  3 of 20')
        self.assertEqual(fs.mnu(), ref_text(ref_open(STAND_MNU, STAND_FILES)))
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
        self.assertTrue(win.row(2)[11:54].endswith(b'...'))
        for r in rows[:2]:
            r[0] = True
            give_key(rows, r)
        self.assertEqual(fs.mnu(), ref_text(rows))
        for key, path in ref_parse(fs.mnu()):
            self.assertTrue(path.startswith(b'menu\\'))

    def test_scroll_in_three_modes(self):
        files = ['prog%02d.spg' % i for i in range(40)]
        for hei, rows_n in ((25, 14), (30, 19), (36, 25)):
            with self.subTest(hei=hei):
                fs = FS(None, files)
                a, wc = self.run_editor(fs, ['END', 'HOME', 'PGDN', 'ESC'], hei=hei)
                rows = ref_open(None, files)
                end = self.screen(wc, 1)
                self.assertEqual(end.h, rows_n + 6)
                self.assertLessEqual(end.h, hei - 5)
                self.assert_rows(end, rows, top=40 - rows_n)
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
                     'MsgCheck', 'MsgTooLong', 'TxtEmpty'):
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
        self.assertEqual(caps, [b'%c: %s' % (r[1], caption(r[2])[:CAPTION_MAX]) for r in rows])
        self.assertTrue(all(len(c) <= F2_INNER for c in caps), 'строки — не шире окна F2')
        self.assertEqual(paths, [b'menu\\' + r[2] for r in rows])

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
        """Отмеченные записи (имя, клавиша) в порядке окна — из страницы данных."""
        p = self.plugin
        data = p.wc.banks.get(PLUGIN_BASE + 1) if p.wc.mapped != PLUGIN_BASE + 1 \
            else bytes(p.cpu.memory[0xC000:0x10000])
        out = []
        for i in range(p.word('Count')):
            at = (data[0x3FFE - 2 * i] | data[0x3FFF - 2 * i] << 8) - 0xC000
            if data[at]:
                out.append((bytes(data[at + 4:at + 4 + data[at + 3]]), data[at + 1]))
        return out

    # R5: чужое расширение не обрывает список
    def test_other_extensions_do_not_stop_listing(self):
        files = ['readme.a', 'readme.', 'x.$B', 'readme.spa', '.a', 'noext',
                 'good.spg', 'Hrust v1.3.spg']
        fs = FS(STAND_MNU, files)
        a, wc = self.run_editor(fs, ['F2', 'ESC'])
        self.assertEqual(self.plugin.word('Count'), 2)
        self.assertEqual(self.plugin.byte('CanSave'), 1)
        self.assertEqual(self.status(self.screen(wc, 0)), (b'Menu items:  1 of 20', 0x1F))
        self.assertEqual(a, 3)
        self.assertEqual(fs.mnu(), b'H: Hrust v1.3\rmenu\\Hrust v1.3.spg\r')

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
        self.assertEqual(fs.mnu(), b'A: LONGGA~1\rmenu\\LONGGA~1.SPG\r')

    def test_dir_read_error_after_menu_files_is_harmless(self):
        # Все файлы пунктов wc.mnu прочитаны раньше отказа: недочитан только
        # не пункт меню — запись не теряет ничего.
        files = ['WDC v1.60.$C', 'Hrust v1.3.spg', 'RUD v2.42.spg', 'NewGame.spg']
        fs = FS(STAND_MNU, files)
        a, wc = self.run_editor(fs, ['F2', 'ESC'], enum_stop=3)
        self.assertEqual(a, 3)
        self.assertEqual(fs.mnu(), ref_text(ref_open(STAND_MNU, files[:3])))

    def test_verify_search_error_refuses_save(self):
        fs = FS(STAND_MNU, STAND_FILES)
        a, wc = self.run_editor(fs, ['F2', 'ESC'], enum_stop=5,
                                fentry_error={b'wdc v1.60.$c'})
        self.assertEqual(a, 0)
        self.assertEqual(fs.mnu(), STAND_MNU)

    def test_missing_files_still_drop(self):
        mnu = STAND_MNU + b'\rG: ghost\rmenu\\ghost.spg\r\rT: text\rmenu\\readme.txt\r'
        fs = FS(mnu, STAND_FILES)
        a, wc = self.run_editor(fs, ['F2', 'ESC'])
        self.assertEqual(a, 3)
        self.assertEqual(fs.mnu(), ref_text(ref_open(STAND_MNU, STAND_FILES)))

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
                    m[0xA801:0xA802 + n] = b'A' * (n - 4) + b'.spg\0'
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
        names = ['%02d' % i + 'x' * 68 + '.spg' for i in range(20)]
        mnu = b'\r'.join(bytes([65 + i]) + b':\rmenu\\' + n.encode() + b'\r'
                         for i, n in enumerate(names))
        self.assertLessEqual(len(mnu), 2047)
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


if __name__ == '__main__':
    unittest.main()

"""MTC (Multitrack Container ZXTune) в WPLAYER: разбор контейнера и смешанный режим.

Модули здесь свои: минимальные PT3/VT (по ноте на канал в строке) и заглушка
TFC, чужой музыки в репозитории нет. Страницы WC подменяет эмулятор (#6006, #6028).

- Разбор: какие дорожки куда идут (MTCL), когда TFC и AY звучат вместе (MTCMX),
  когда только TFC (MTCFM) или только AY (MTCAY), когда отказ (NEmUZ).
- Смешанный режим: TFC и FM-плеер в MDL1, AY1 и VT-плеер в MDL2, AY2 — в
  видеостранице 63; вывод VT-плееров закрыт (VTROUT = RET). PT3 с TS внутри
  (PT 3.7) без второй AY занимает оба слота, во втором — его вторая половина.
- Вывод AY (MTCPLres): регистры каждого слота покадрово те же, что у тех же
  модулей в обычном TS-режиме WPLAYER (#FF — первый чип, #FE — второй), но чипы
  выбираются #F9/#F8 (FM не выключается), а #FE/#FF не пишутся.
- Индикатор: в смешанном MTC столбики AY те же, что в TS-режиме, заставки нет;
  у TFC - столбики каналов FM по перехвату вывода плеера (FMSETres): колонка -
  та же, что у AY той же высоты тона, высота - по TL выходных операторов.
- TFC: длина (TFCLEN) - та же, что у настоящего плеера до метки конца; полоса -
  по времени; Length у TFC/TFD - 0; в MTC Position и Length - по AY1.

    test_wplayer_mtc.py --out Build      (WPLAYER.WMF и WPLAYER.sym сборки)
"""
import argparse
import re
import sys
import unittest
from pathlib import Path

import z80

SYMBOL_RE = re.compile(r'^([^:]+):\s+EQU\s+0x([0-9A-Fa-f]+)$')
STOP, RET_RES, STACK = 0xFF00, 0x6030, 0x7000
W0, W8, WC = 0x0000, 0x8000, 0xC000
OUT = Path('Build')
FRAMES = 240
# Значимые биты регистров AY 0-12: старшие биты R6 UniPT3 пишет не нулями.
MASK = (255, 15, 255, 15, 255, 15, 31, 255, 31, 31, 31, 255, 255)


def symbols(path):
    out = {}
    for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
        match = SYMBOL_RE.match(line.strip())
        if match:
            out[match.group(1)] = int(match.group(2), 16)
    return out


class Machine:
    """WPLAYER и подмена WC: API 0/65/80/81 через #6006, резидент через #6028."""

    def __init__(self):
        w = (OUT / 'WPLAYER.WMF').read_bytes()
        self.sym = symbols(OUT / 'WPLAYER.sym')
        page = lambda a, n: bytearray(w[a:a + n].ljust(0x4000, b'\0'))
        self.pages = {('p', 0): page(0x200, 16 * 512), ('p', 1): page(0x2200, 32 * 512),
                      ('p', 2): page(0x6200, 9 * 512), ('p', 3): page(0x7400, 0x4000)}
        for n in range(64):
            self.pages[('v', n)] = bytearray(0x4000)
        self.cpu = z80.Z80Machine()
        self.map = {W0: ('v', 3), W8: ('p', 0), WC: ('v', 0)}
        for win, key in self.map.items():
            self.cpu.set_memory_block(win, bytes(self.pages[key]))
        self.ports = []
        self.calls = []  # вызовы WC: (функция, HL, DE)
        self.ay, self.chip, self.reg, self.status = ([0] * 16, [0] * 16), 1, 0, False
        self.cpu.set_output_callback(self.out)
        self.cpu.set_input_callback(self.inp)
        for a in (0x6006, 0x6028, RET_RES, STOP):
            self.cpu.set_breakpoint(a)
        self.cpu.memory[0x6026] = self.cpu.memory[0x6027] = 0  # API - через #6006

    def out(self, port, value):
        """Порты TS/TS-FM: #F8-#FF - чип (бит 0) и чтение статуса (бит 1 = 0)."""
        self.ports.append((port, value))
        if port & 0xC002 == 0xC000:
            if value >= 0xF8:
                self.chip, self.status = value & 1, not value & 2
            else:
                self.reg = value
        elif port & 0xC002 == 0x8000 and self.reg < 16:
            self.ay[self.chip][self.reg] = value

    def inp(self, port):
        if port & 0xC002 == 0xC000 and not self.status and self.reg < 16:
            return self.ay[self.chip][self.reg]
        return 0  # статус YM2203: не занят

    def flush(self):
        for win, key in self.map.items():
            if key:
                self.pages[key][:] = bytes(self.cpu.memory[win:win + 0x4000])

    def load(self, win, key):
        self.flush()
        for other in self.map:
            if other != win and self.map[other] == key:
                self.map[other] = None
        self.map[win] = key
        self.cpu.set_memory_block(win, bytes(self.pages[key]))

    def page(self, key):
        self.flush()
        return bytes(self.pages[key])

    def rd(self, a, n=1):
        return bytes(self.cpu.memory[a:a + n])

    def res(self, name, n=1):
        """Байты резидента (страница 3 плагина)."""
        a = self.sym[name] - W8
        return self.page(('p', 3))[a:a + n]

    def set_res(self, name, data):
        self.flush()
        a = self.sym[name] - W8
        self.pages[('p', 3)][a:a + len(data)] = data
        if self.map[W8] == ('p', 3):
            self.cpu.set_memory_block(self.sym[name], bytes(data))

    def analyze(self, de=None):
        """Кадр индикатора, как в MAIN после ATIT: ANALYZEanpr через COD2RES с TSMZ,
        FMMZ/SAAMZ и MTCMZ основной части (de - вместо MTCMZ); вернёт VZL1-VZL3."""
        s = self.sym
        self.cpu.bc = self.w16(s['FMMZ'])
        self.cpu.de = self.w16(s['MTCMZ']) if de is None else de
        self.run(s['COD2RES'], a=self.cpu.memory[s['TSMZ']], hl=s['ANALYZEanpr'])
        return self.res('VZL1', 120)

    def w16(self, a):
        return self.cpu.memory[a] | self.cpu.memory[a + 1] << 8

    def pop(self):
        v = self.w16(self.cpu.sp)
        self.cpu.sp = (self.cpu.sp + 2) & 0xFFFF
        return v

    def push(self, v):
        self.cpu.sp = (self.cpu.sp - 2) & 0xFFFF
        self.cpu.set_memory_block(self.cpu.sp, v.to_bytes(2, 'little'))

    def run(self, addr=None, stops=(), a=0, hl=0):
        """Вызов addr (None - продолжить с места остановки) до возврата или до
        первой из меток stops; вернёт PC."""
        cpu = self.cpu
        for s in getattr(self, 'stops', ()):
            cpu.clear_breakpoint(s)
        self.stops = stops
        for s in stops:
            cpu.set_breakpoint(s)
        if addr is not None:
            cpu.sp = STACK
            self.push(STOP)
            cpu.pc, cpu.a, cpu.hl = addr, a, hl
        chunks = 0
        while True:
            if cpu.pc == STOP:  # на точке, с которой начинает, run() не встаёт
                return STOP
            cpu.ticks_to_stop = 1_000_000
            cpu.run()
            pc = cpu.pc
            if pc == STOP or pc in stops:
                return pc
            if pc == 0x6006:
                fn, arg = cpu.a, bytes(cpu._Z80State__alt_af)[1]
                self.calls.append((fn, cpu.hl, cpu.de))
                win = {0: WC, 65: WC, 80: W0, 81: W8}.get(fn)
                if win is not None:
                    self.load(win, ('p' if fn == 0 else 'v', arg))
                cpu.pc = self.pop()
            elif pc == 0x6028:
                self.push(RET_RES)
                self.load(W8, ('p', cpu.a))
                cpu.pc = cpu.hl
            elif pc == RET_RES:
                self.load(W8, ('p', 0))
                cpu.pc = self.pop()
            else:
                chunks += 1
                if chunks > 200:
                    raise RuntimeError('нет возврата, PC=%04X' % pc)

    def zapumz(self, data, tsfm, stops=()):
        """Файл, как его грузит NORMIS (8 КБ в LOBU, дальше BUFFER на #C000), и ZAPUMZ."""
        s = self.sym
        self.cpu.set_memory_block(s['LOBU'], data[:0x2000].ljust(0x2000, b'\0'))
        self.cpu.set_memory_block(WC, data[0x2000:0x6000].ljust(0x4000, b'\0'))
        self.cpu.set_memory_block(s['DADE'], len(data).to_bytes(2, 'little'))
        self.cpu.memory[s['TSFM']] = tsfm
        return self.run(s['ZAPUMZ'], stops)

    def frames(self, entry, n, **regs):
        """Покадровые снимки регистров AY 0-12 (значимые биты) и запись R13 по чипам."""
        state, out, cur, reg = {}, {}, 0xFF, 0  # до выбора чипа - #FF, как оставляет ATIT
        selects, r13 = [], []
        for _ in range(n):
            self.ports.clear()
            self.run(entry, **regs)
            wr13 = {}
            for port, x in self.ports:
                if port & 0xC002 == 0xC000:
                    if x >= 0xF8:
                        cur = x
                        selects.append(x)
                    else:
                        reg = x
                elif port & 0xC002 == 0x8000 and reg < 14:
                    state.setdefault(cur, [0] * 14)[reg] = x
                    if reg == 13:
                        wr13[cur] = x
                        r13.append(x)
            for chip, r in state.items():
                out.setdefault(chip, []).append(
                    (tuple(v & k for v, k in zip(r, MASK)), wr13.get(chip)))
        return out, selects, r13


def chunk(cid, data):
    return cid + len(data).to_bytes(4, 'big') + data + b'\0' * (len(data) & 1)


def mtc(*tracks, body=None):
    if body is None:
        body = chunk(b'NAME', b'test') + b''.join(
            chunk(b'TRCK', chunk(b'PROP', b'Filename=t') + chunk(b'DATA', t)) for t in tracks)
    return b'MTC1' + len(body).to_bytes(4, 'big') + body


def pt3(patterns, positions, mode=0x20, sig=b'ProTracker 3.7 compilation of ', noise=False):
    """Минимальный PT3: строка паттерна - громкость канала (15, 12, 9), сэмпл 1 и
    нота в каждом канале (None - нота сэмплом 2 с громкостью 0: тишина, как у
    трека, вступающего позже; пустая первая строка песни (#D0) плеер не запускает
    вовсе). noise - в сэмпле 1 и шум."""
    h = bytearray(201)
    h[0:30] = sig
    h[30:62] = b'MTC test'.ljust(32)
    h[62:66] = b' by '
    h[66:98] = b'WC'.ljust(32)
    h[98:103] = bytes((mode, 1, 3, len(positions), 0))
    order = bytes(3 * p for p in positions) + b'\xff'
    pat_at = 201 + len(order)
    data_at = pat_at + 6 * len(patterns)
    table, data = bytearray(), bytearray()
    for notes in patterns:
        for ch, note in enumerate(notes):
            table += (data_at + len(data)).to_bytes(2, 'little')
            # #B1 1: строки идут по одной (без него счётчик пропуска - 0, и плеер
            # повторяет первую строку 256 раз).
            data += bytes((0xB1, 1, 0xCF - 3 * ch)) \
                + (bytes((0xD2, 0x50 + 24)) if note is None else bytes((0xD1, 0x50 + note))) \
                + (b'\0' if ch == 0 else b'')
    smp_at = data_at + len(data)
    # Петля 0, длина 1: тон (и шум), громкость 15.
    smp = bytes((0, 1, 0x01, 0x0F if noise else 0x8F, 0, 0))
    if any(None in notes for notes in patterns):
        smp += bytes((0, 1, 0x01, 0x80, 0, 0))  # сэмпл 2: громкость 0
    orn_at = smp_at + len(smp)
    h[103:105] = pat_at.to_bytes(2, 'little')
    h[105:169] = smp_at.to_bytes(2, 'little') * 32
    if len(smp) > 6:
        h[109:111] = (smp_at + 6).to_bytes(2, 'little')
    h[169:201] = orn_at.to_bytes(2, 'little') * 16
    return bytes(h) + order + table + data + smp + bytes((0, 1, 0))


TFC = b'TFMcom1.' + bytes(range(1, 200))  # заглушка: дальше разбора её не играют
A = pt3([(24, 28, 31), (26, 29, 33)], [0, 1, 0, 1])
B = pt3([(36, 40, 43), (38, 41, 45), (12, 16, 19)], [2, 0, 1])
# PT3 с TS внутри: байт 98 = 4, у второй половины паттерн 4-1-p (позиции K-e, K=9).
S = pt3([(12, 16, 19), (14, 17, 21), (24, 28, 31), (26, 29, 33)], [2, 3, 3, 2], mode=4)
V = pt3([(30, 34, 37), (31, 35, 38)], [1, 0], sig=b'Vortex Tracker II 1.0 module: ')
X = b'\x03' + bytes(300)  # не PT3/VT (как PT2): VT-плеер его не сыграет
K_S = 3 * 4 - 3
# Тихое начало: паттерн 2 - ноты с громкостью 0, звук - с седьмой позиции; одна
# тихая позиция и в середине (заставка не возвращается).
Q = pt3([(24, 28, 31), (26, 29, 33), (None, None, None)], [2, 2, 2, 2, 2, 2, 0, 1, 2, 0, 1])
N = pt3([(36, 40, 43), (38, 41, 45)], [0, 1], noise=True)
CLEAR = 17  # кадров, за которые гаснет любой столбик (8+7) и шум (5)


class MtcParse(unittest.TestCase):
    """Разбор контейнера: точка выхода и MTCL (TFC, AY1, AY2)."""

    def parse(self, data, tsfm):
        m = Machine()
        s = m.sym
        names = ('MTCMX', 'MTCFM', 'MTCAY', 'NEmUZ')
        pc = m.zapumz(data, tsfm, tuple(s[n] for n in names))
        where = names[[s[n] for n in names].index(pc)]
        slots = []
        for i in range(3):
            n, a = m.w16(s['MTCL'] + 4 * i), m.w16(s['MTCL'] + 4 * i + 2)
            slots.append(m.rd(a, n) if a else None)
        k, x = m.cpu.memory[s['MTCK']], m.cpu.memory[s['MTCX']]
        if where == 'MTCFM' and m.run(None, (s['TRY0'], s['NEmUZ'])) == s['NEmUZ']:
            where = 'NEmUZ'  # TFC тоже нет
        return where, slots, k, x

    def check(self, data, tsfm, where, slots, k=0, x=False):
        got = self.parse(data, tsfm)
        self.assertEqual(got[0], where)
        self.assertEqual(got[1], slots)
        if where == 'MTCMX':
            self.assertEqual(got[2], k)
        self.assertEqual(bool(got[3]), x)

    def test_mixed(self):
        self.check(mtc(TFC, A), 1, 'MTCMX', [TFC, A, None])
        self.check(mtc(TFC, A, B), 1, 'MTCMX', [TFC, A, B])
        self.check(mtc(A, TFC, B), 1, 'MTCMX', [TFC, A, B])
        self.check(mtc(TFC, V), 1, 'MTCMX', [TFC, V, None])

    def test_ts_inside_pt3(self):
        self.check(mtc(TFC, S), 1, 'MTCMX', [TFC, S, S], k=4 - 0x20 & 255)
        self.check(mtc(S, TFC, B), 1, 'MTCMX', [TFC, S, S], k=4 - 0x20 & 255)
        # PT3 с TS вторым - во втором слоте, как есть (своя первая половина).
        self.check(mtc(TFC, B, S), 1, 'MTCMX', [TFC, B, S], k=0)

    def test_fallbacks(self):
        self.check(mtc(TFC, A, B), 0, 'MTCAY', [TFC, A, B])  # нет TS-FM
        self.check(mtc(A, B), 1, 'MTCAY', [None, A, B])  # нет TFC
        self.check(mtc(TFC), 1, 'MTCFM', [TFC, None, None])  # нет AY
        self.check(mtc(TFC, X), 1, 'MTCFM', [TFC, X, None], x=True)
        self.check(mtc(TFC, A, X), 1, 'MTCFM', [TFC, A, X], x=True)
        big = A + bytes(0x3700 - len(A))  # не помещается в страницу за плеером
        self.check(mtc(TFC, big), 1, 'MTCFM', [TFC, big, None])

    def test_structure(self):
        self.assertEqual(self.parse(mtc(), 1)[0], 'NEmUZ')
        # DATA вне TRCK и второй DATA дорожки не берутся.
        body = chunk(b'DATA', TFC) + chunk(b'TRCK', chunk(b'DATA', A) + chunk(b'DATA', TFC))
        self.check(mtc(body=body), 1, 'MTCAY', [None, A, None])
        # Блок длиннее контейнера: разбор кончается на нём.
        body = chunk(b'TRCK', chunk(b'DATA', TFC)) + b'TRCK' + (0x4000).to_bytes(4, 'big')
        self.check(mtc(body=body + bytes(64)), 1, 'MTCFM', [TFC, None, None])
        # Размер контейнера за пределами LOBU.
        data = bytearray(mtc(TFC, A))
        data[4:8] = (0x5F00).to_bytes(4, 'big')
        self.assertEqual(self.parse(bytes(data), 1)[0], 'NEmUZ')

    def test_single_goes_to_lobu(self):
        """Без смешанного режима дорожки - в начало LOBU (AY2 - за AY1), дальше TRY0."""
        for data, tsfm, want in ((mtc(TFC, A, B), 0, A + B), (mtc(TFC, X), 1, TFC)):
            m = Machine()
            s = m.sym
            self.assertEqual(m.zapumz(data, tsfm, (s['TRY0'],)), s['TRY0'])
            self.assertEqual(m.rd(s['LOBU'], len(want)), want)
            self.assertEqual(m.w16(s['DADE']), len(want))


class MtcMixed(unittest.TestCase):
    """Смешанный режим: страницы слотов и вывод AY против TS-режима WPLAYER."""

    def mixed(self, data):
        m = Machine()
        s = m.sym
        self.assertEqual(m.zapumz(data, 1, (s['TRY2N'],)), s['TRY2N'])
        return m

    def check_pages(self, m, ay1, ay2, order2=None):
        s = m.sym
        vtpl, vtrout = s['VTPL'], s['VTROUT'] - WC
        p1, p2, p63 = m.page(('v', 1)), m.page(('v', 2)), m.page(('v', 63))
        self.assertEqual(p1[s['FMLN']:s['FMLN'] + len(TFC)], TFC)
        self.assertEqual(p1[:3], b'\x21\x3D\xC7')  # FM-плеер: LD HL,FMDL
        self.assertEqual(p2[vtpl:vtpl + len(ay1)], ay1)
        self.assertEqual((p2[:3], p2[vtrout]), (b'\x21\x6E\xC8', 0xC9))
        if ay2 is not None:
            want = ay2 if order2 is None else ay2[:201] + order2 + ay2[201 + len(order2):]
            self.assertEqual(p63[vtpl:vtpl + len(want)], want)
            self.assertEqual((p63[:3], p63[vtrout]), (b'\x21\x6E\xC8', 0xC9))
        self.assertEqual(m.w16(s['LAG'] + 1), s['NP1'])
        self.assertEqual(m.cpu.memory[s['MTCMZ']], 1 + (ay2 is not None))

    def check_output(self, m, reference):
        """MTCPLres покадрово против ATIT того же в TS-режиме (TSFM=0)."""
        s = m.sym
        got, selects, r13 = m.frames(s['COD2RES'], FRAMES, a=m.cpu.memory[s['MTCMZ']],
                                     hl=s['MTCPLres'])
        two = m.cpu.memory[s['MTCMZ']] == 2
        self.assertEqual(selects, [0xF9, 0xF8] * FRAMES if two else [0xF9] * FRAMES)
        self.assertFalse([x for x in r13 if x & 0x80], 'R13 с битом 7 не пишется')
        ref = Machine()
        ref.zapumz(reference, 0)
        want, _, _ = ref.frames(ref.sym['ATIT'], FRAMES)
        for mine, theirs in ((0xF9, 0xFF), (0xF8, 0xFE))[:1 + two]:
            self.assertEqual(len(got[mine]), FRAMES)
            self.assertEqual(got[mine], want[theirs][-FRAMES:], '%02X/%02X' % (mine, theirs))
            self.assertTrue(any(r[0][8] for r in got[mine]), 'есть звук')

    def test_two_ay(self):
        m = self.mixed(mtc(TFC, A, B))
        self.check_pages(m, A, B)
        self.check_output(m, A + B)

    def test_one_ay(self):
        m = self.mixed(mtc(B, TFC))
        self.check_pages(m, B, None)
        self.check_output(m, B)

    def test_ts_inside_pt3(self):
        m = self.mixed(mtc(TFC, S))
        order = bytes(K_S - 3 * p for p in (2, 3, 3, 2)) + b'\xff'
        self.check_pages(m, S, S, order)
        self.check_output(m, S)


class MtcIndicator(unittest.TestCase):
    """Индикатор смешанного MTC без перехвата FM-плеера (FMHK = 0): столбики
    AY-дорожек с первого кадра те же, что у тех же модулей в TS-режиме (там их
    читают с чипов), заставки нет; в паузе столбики гаснут. Простой FM без
    перехвата - заставка (FMman)."""

    def mixed(self, data, m=None):
        m = m or Machine()
        s = m.sym
        stop = s['LUZZ'] + 2  # TRY2 после TRY2N: FMMZ уже 5, дальше - запуск FM-плеера
        self.assertEqual(m.zapumz(data, 1, (stop,)), stop)
        self.assertEqual(m.cpu.memory[s['FMMZ']], 5)
        self.assertEqual(m.res('FMHK')[0], 0)
        return m

    def step(self, m, play=True, de=None):
        """Кадр MAIN: вывод AY поверх FM (как ATIT), затем индикатор."""
        s = m.sym
        if play:
            m.run(s['COD2RES'], a=m.cpu.memory[s['MTCMZ']], hl=s['MTCPLres'])
        return m.analyze(de)

    @staticmethod
    def reference(data, n):
        ref = Machine()
        ref.zapumz(data, 0)
        out = []
        for _ in range(n):
            ref.run(ref.sym['ATIT'])
            out.append(ref.analyze())
        return out

    def check_as_ts(self, data, reference):
        m = self.mixed(data)
        want = self.reference(reference, FRAMES)
        ked = m.res('KED', 3)
        got = [self.step(m) for _ in range(FRAMES)]
        self.assertTrue(any(any(v[:80]) for v in want), 'в TS-режиме столбики есть')
        for i, (mine, theirs) in enumerate(zip(got, want)):
            self.assertEqual(mine, theirs, 'кадр %d' % i)
        self.assertEqual(m.res('KED', 3), ked, 'заставки нет')

    def test_two_ay(self):
        self.check_as_ts(mtc(TFC, A, B), A + B)

    def test_one_ay(self):
        self.check_as_ts(mtc(B, TFC), B)

    def test_ts_inside_pt3(self):
        self.check_as_ts(mtc(TFC, S), S)

    def test_noise(self):
        nz = Machine().sym['NZHCHAR']
        self.assertTrue(any(nz in v[80:] for v in self.reference(N, 4)), 'в TS-режиме шум есть')
        self.check_as_ts(mtc(TFC, N), N)

    def test_silent_start_pause_and_plain_fm(self):
        m = self.mixed(mtc(TFC, Q))
        want = self.reference(Q, FRAMES)
        ked = m.res('KED', 3)
        for i in range(FRAMES):  # и тихое начало - без заставки
            self.assertEqual(self.step(m), want[i], 'кадр %d' % i)
        self.assertEqual(m.res('KED', 3), ked, 'заставки нет')
        # Пауза (ATIT не выводит AY) на звучащем кадре: столбики только гаснут.
        for _ in range(40):  # петля Q - снова с тихих позиций (18 кадров)
            if any(v & 0x1F for v in m.res('MTCR1', 14)[8:11]):
                break
            self.step(m)
        self.assertTrue(any(v & 0x1F for v in m.res('MTCR1', 14)[8:11]))
        for _ in range(CLEAR):
            last = self.step(m, play=False)
        self.assertEqual(last, bytes(80) + bytes([m.sym['NZ0CHAR']]) * 40)
        self.assertEqual(m.res('KED', 3), ked)
        # Простой FM без перехвата сразу после кадра MTC (трек сменился до
        # индикатора, MTCMZ уже 0): заставка, а не столбики копии регистров.
        m.run(m.sym['COD2RES'], a=m.cpu.memory[m.sym['MTCMZ']], hl=m.sym['MTCPLres'])
        m.analyze(de=0)
        self.assertNotEqual(m.res('KED', 3), ked)


class MtcMode(unittest.TestCase):
    """Строка Mode: FM с AY из MTC (одной или двумя) - AY+FM; без смешанного
    режима - как раньше; после MTC короткие названия не тащат его хвост."""

    def mode(self, m):
        s = m.sym
        m.run(s['PLRINF'])
        return m.rd(s['PL1'], 6).split(b'\0')[0].decode()

    def test_mode(self):
        for data, tsfm, want in ((mtc(TFC, A, B), 1, 'AY+FM'), (mtc(TFC, A), 1, 'AY+FM'),
                                 (mtc(TFC, S), 1, 'AY+FM'), (mtc(TFC, A, B), 0, 'TS'),
                                 (mtc(TFC, A), 0, 'AY'), (A, 1, 'AY')):
            m = Machine()
            m.zapumz(data, tsfm)
            self.assertEqual(self.mode(m), want, want)
        m = Machine()
        s = m.sym
        m.zapumz(mtc(TFC, A), 1)
        self.assertEqual(self.mode(m), 'AY+FM')
        m.cpu.memory[s['SAAMZ']], m.cpu.memory[s['MTCMZ']] = 1, 0
        self.assertEqual(self.mode(m), 'SAA')
        m.cpu.memory[s['SAAMZ']], m.cpu.memory[s['FMMZ']] = 0, 5
        self.assertEqual(self.mode(m), 'FM')

    def test_ayoff(self):
        """AYOFF перенесён в резидент: в порты - то же, что писал в основной части."""
        m = Machine()
        m.ports.clear()
        m.run(m.sym['AYOFF'])
        ay = [(0xFFFD, 8), (0xBFFD, 0), (0xFFFD, 9), (0xBFFD, 0),
              (0xFFFD, 10), (0xBFFD, 0), (0xFFFD, 7), (0xBFFD, 0x3F)]
        want = [p for a in range(32) for p in ((0x01FF, a), (0x00FF, 0))]
        want += [(0xFFFD, 0xFE)] + ay + [(0xFFFD, 0xFF)] + ay
        self.assertEqual(m.ports, want)


def tfc(chans, freq=50):
    """TFC (TFM Music Maker): заголовок, частота кадров, смещения 6 каналов;
    одинаковые потоки - один на несколько каналов."""
    head = bytearray(b'TFMcom1.1' + bytes([freq])).ljust(0x50, b'\0')
    body, at = bytearray(), {}
    for i, c in enumerate(chans):
        if c not in at:
            at[c] = len(head) + len(body)
            body += c
        head[10 + 2 * i:12 + 2 * i] = at[c].to_bytes(2, 'little')
    return bytes(head + body)


def fm_note(ch, fnum, block, tl, alg):
    """Кадр: нажатие с частотой, алгоритм и TL операторов (#40, #44, #48, #4C;
    None - без них: остаются от INSTM); ch - канал на чипе (0-2)."""
    pairs = bytes((0xB0 + ch, alg)) + b''.join(bytes((0x40 + 4 * i + ch, t))
                                               for i, t in enumerate(tl or ()))
    return bytes((0x81 | len(pairs), block << 3 | fnum >> 8, fnum & 255)) + pairs


def fm_regs(*pairs):
    """Кадр: только пары рег/знач (#28 - клавиши)."""
    return bytes((2 * len(pairs),)) + bytes(x for p in pairs for x in p)


def fm_wait(n):
    """n кадров без команд: #E0-#FE - пропуск, 0 - пустой кадр."""
    out = bytearray()
    while n:
        k = min(n, 32)
        out.append(0 if k == 1 else 0x100 - k)
        n -= k
    return bytes(out)


END = b'\x7f'
# Поток со всеми видами команд: петля, повтор #D0 (кадров, BE смещение; пропуск
# внутри - один кадр счёта), кадр по #BF (BE смещение) и по #FF (назад) - оба на
# пропуск, пропуски.
FEAT = (fm_wait(4) + fm_wait(16) + b'\x7e' + b'\xd0\x03\x00\x08' + b'\x00' + b'\xbf\x00\x08'
        + b'\xff\xf3' + fm_wait(24) + END + b'\x00\x00\xfe\x00' + fm_wait(8))
# Каналы для столбиков: алгоритм, TL #40/#44/#48/#4C, высота, индекс ANALYZR;
# у последнего TL не пишется (от INSTM - #7F: тишина).
VOICES = ((0, (0, 0, 0, 8), 13, 9), (4, (0, 0, 20, 12), 12, 14), (5, (0, 16, 24, 30), 11, 19),
          (7, (40, 28, 36, 44), 8, 24), (6, (0, 4, 8, 12), 14, 29), (2, None, 0, 34))
BARS_END = 41


def analyzr():
    t = Machine().res('ANALYZR', 80)
    return [int.from_bytes(t[2 * i:2 * i + 2], 'little') for i in range(40)]


def fm_voices(table):
    """Ноты в середине корзин ANALYZR: (fnum, block, период AY той же высоты)."""
    out = []
    for _, _, _, k in VOICES:
        p = (table[k - 1] * table[k]) ** 0.5
        block = next(b for b in range(8) if 9437184 / (p * 2 ** b) < 2048)
        fnum = round(9437184 / (p * 2 ** block))
        out.append((fnum, block, round(9437184 / (fnum << block))))
    return out


def bars_module(table):
    """6 нот разом, пятая - с 3-го кадра; первая отпускается на 11-м кадре, у
    второй S4 тише с 6-го, а с 12-го TL обоих выходных - за пределом столбика."""
    chans = []
    for j, ((alg, tl, _, _), (fnum, block, _)) in enumerate(zip(VOICES, fm_voices(table))):
        c = fm_note(j % 3, fnum, block, tl, alg)
        if j == 0:
            c += fm_wait(9) + fm_regs((0x28, 0)) + fm_wait(29)
        elif j == 1:
            c += (fm_wait(4) + fm_regs((0x4C + 1, 40)) + fm_wait(5)
                  + fm_regs((0x48 + 1, 80), (0x4C + 1, 72)) + fm_wait(28))
        elif j == 4:
            c = fm_wait(2) + c + fm_wait(37)
        else:
            c += fm_wait(39)
        chans.append(c + END)
    return tfc(chans)


def fm_level(j, f):
    """Высота столбика канала j в кадре f модуля bars_module (FRQSRL - минус 1 за
    кадр, пока не нарисован снова)."""
    level = VOICES[j][2]
    if j == 0 and f > 10:
        level = max(0, level - (f - 10))  # отпущена - гаснет
    if j == 1 and f >= 6:
        level = 10 if f < 12 else max(0, 10 - (f - 11))  # тише, потом гаснет
    if j == 4 and f < 3:
        level = 0
    return level


def heights(m):
    v = m.res('VZL1', 80)
    return [v[c] + v[40 + c] for c in range(40)]


class MtcFm(unittest.TestCase):
    """TFC: перехват вывода FM-плеера (FMSETres), столбики каналов, длина и
    полоса; Position/Length в смешанном MTC."""

    def load(self, data, hooks=True, tsfm=1):
        m = Machine()
        if not hooks:  # сверка плеера не сходится: ни перехвата, ни длины
            a = m.sym['FMCHK'] - W8 + 3
            self.assertEqual(m.pages[('p', 3)][a], 0xC3)
            m.pages[('p', 3)][a] = 0
        self.assertEqual(m.zapumz(data, tsfm), STOP)
        self.assertEqual(m.res('FMHK')[0], int(hooks))
        return m

    @staticmethod
    def end(m, limit):
        """Вызовов ATIT до метки конца (#C008 в MDL1)."""
        for n in range(1, limit + 1):
            m.run(m.sym['ATIT'])
            if m.page(('v', 1))[8]:
                return n
        return None

    @staticmethod
    def total(m):
        return int.from_bytes(m.res('PBTOT', 2), 'little')

    def test_length(self):
        # Конец трека - метка первого канала (#C008 ставит только его обработчик),
        # будь у других данные короче или конец раньше.
        for chans, freq in (([FEAT] * 6, 50), ([FEAT] * 6, 60),
                            ([fm_wait(70) + END] * 5 + [fm_wait(3) + FEAT], 50),
                            ([FEAT] + [fm_wait(10) + END] * 5, 50)):
            m = self.load(tfc(chans, freq))
            total = self.total(m)
            self.assertEqual(total, self.end(m, 400), (freq, total))
            self.assertGreater(total, 40)
        # Нет конца или каша: длины нет, перехват есть.
        for chans in ([b'\xe0' * 2100 + END] * 6, [b'\x7e' * 100 + END] * 6):
            m = self.load(tfc(chans))
            self.assertEqual(self.total(m), 0)

    def test_hooks_keep_output(self):
        """С перехватом в порты - то же, что без него, байт в байт."""
        for data in (bars_module(analyzr()), tfc([FEAT] * 6)):
            out = []
            for hooks in (True, False):
                m = self.load(data, hooks)
                frames = [list(m.ports)]
                for _ in range(BARS_END + 5):
                    m.ports.clear()
                    m.run(m.sym['ATIT'])
                    frames.append(list(m.ports))
                out.append(frames)
                if not hooks:
                    self.assertEqual(self.total(m), 0)
            self.assertTrue(any(out[0][1:]))
            self.assertEqual(out[0], out[1])

    def test_bars(self):
        m0 = Machine()
        s = m0.sym
        table = analyzr()
        for (_, _, _, k), (_, _, period) in zip(VOICES, fm_voices(table)):
            # Та же высота тона у AY (ANALYZR через CHANV) - та же колонка.
            m0.set_res('VZL1', bytes(80))
            m0.load(W8, ('p', 3))  # громкость - в A, не через шлюз
            m0.cpu.bc = period
            m0.run(s['CHANV'], a=15)
            m0.load(W8, ('p', 0))
            self.assertEqual(heights(m0).index(15), 39 - k, period)
        m = self.load(bars_module(table))
        self.assertEqual(self.total(m), BARS_END)
        m.set_res('VZL1', bytes(80))
        ked = m.res('KED', 3)
        for f in range(1, BARS_END):
            m.run(s['ATIT'])
            m.analyze()
            want = [0] * 40
            for j, (_, _, _, k) in enumerate(VOICES):
                want[39 - k] = fm_level(j, f)
            self.assertEqual(heights(m), want, 'кадр %d' % f)
        self.assertEqual(m.res('KED', 3), ked, 'заставки нет')
        # Пауза: плеер не играл - столбики только гаснут.
        for _ in range(16):
            m.analyze()
        self.assertEqual(heights(m), [0] * 40)

    def test_bars_with_ay(self):
        """Смешанный MTC: столбики FM и поверх - AY, как в TS-режиме."""
        m = self.load(mtc(bars_module(analyzr()), A))
        s = m.sym
        self.assertEqual(m.cpu.memory[s['MTCMZ']], 1)
        want = MtcIndicator.reference(A, BARS_END)
        ay = {c for c in range(40) if any(v[c] + v[40 + c] for v in want[CLEAR:])}
        fm = {39 - k: j for j, (_, _, _, k) in enumerate(VOICES)}
        checked = set()
        for f in range(1, BARS_END):
            m.run(s['ATIT'])
            got = m.analyze()
            if f <= CLEAR:
                continue
            for c in range(40):
                if c in fm and c not in ay:
                    self.assertEqual(got[c] + got[40 + c], fm_level(fm[c], f), 'кадр %d, FM %d' % (f, c))
                    checked.add('FM')
                elif c in ay and c not in fm:
                    self.assertEqual((got[c], got[40 + c]), (want[f - 1][c], want[f - 1][40 + c]),
                                     'кадр %d, AY %d' % (f, c))
                    checked.add('AY')
        self.assertEqual(checked, {'FM', 'AY'})

    def test_length_and_position(self):
        s = Machine().sym
        # TFC: Length 0, а не от прошлого трека; Position стоит; полоса - по времени.
        # MTC: Length и Position - AY1 (она короче TFC: Position - по её петле).
        for data, positions in ((tfc([fm_wait(150) + END] * 6), None),
                                (mtc(tfc([fm_wait(150) + END] * 6), A), 4)):
            m = self.load(data)
            for n in ('P_SH', 'TME', 'P_NU'):
                m.cpu.set_memory_block(s[n], bytes(2))
            m.cpu.memory[s['PBSTP'] + 1] = 0x5A
            for n in ('PLRINF', 'PBCLC', 'PBFCLR'):
                m.run(s[n])
            self.assertEqual(m.cpu.memory[s['PBSTP'] + 1], positions or 0)
            total = self.total(m)
            self.assertEqual(total, 151)
            seen, f = [], 0
            while f < 400:
                f += 1
                m.run(s['ATIT'])
                m.run(s['PMACH'])
                if m.cpu.a:
                    break
                px = m.w16(s['TMM']) * 304 // total
                cells = [19] * (px // 8) + ([m.rd(s['PBTBL'], 7)[px % 8 - 1]] if px % 8 else [])
                self.assertEqual(list(m.rd(s['PBLINE'], 38)), cells + [11] * (38 - len(cells)),
                                 'кадр %d' % f)
                pos = m.cpu.memory[s['P_NU']]
                if not seen or seen[-1] != pos:
                    seen.append(pos)
            self.assertEqual(f, total, 'конец - на метке #7F')
            if positions is None:
                self.assertEqual(seen, [0])
            else:
                self.assertGreater(len(seen), 2 * positions)
                self.assertEqual(seen, [1 + i % positions for i in range(len(seen))])

    def test_position_line(self):
        """Строка Position/Length (CLOCK): у TFC и TFD без AY из MTC позиций нет -
        на её месте пробелы той же длины."""
        s = Machine().sym
        text = Machine().rd(s['TXTSN1'], 40).split(b'\0')[0]
        self.assertEqual(Machine().rd(s['TXTNP'], len(text) + 1), b'\x0e' + b' ' * (len(text) - 1) + b'\0')
        song = tfc([fm_wait(150) + END] * 6)
        for data, fmt, want in ((song, None, 'TXTNP'), (mtc(song, A), None, 'TXTSN1'),
                                (A, None, 'TXTSN1'), (None, 16, 'TXTNP')):
            m = Machine()
            if data is None:
                m.cpu.memory[s['NOWT'] + 1] = fmt
            else:
                m.zapumz(data, 1)
                m.run(s['PLRINF'])
            m.calls.clear()
            m.run(s['CLOCK'])
            line = [hl for fn, hl, de in m.calls if fn == 11 and de == 0x0500]
            self.assertEqual(line, [s[want]], (fmt, want))

    def test_length_other(self):
        """PBCLC в резиденте: TFD - 0, PSM - как поставил PSMGO, PT3 - как раньше."""
        for fmt, want in ((16, 0), (17, 0x5A)):
            m = Machine()
            s = m.sym
            m.cpu.memory[s['NOWT'] + 1], m.cpu.memory[s['PBSTP'] + 1] = fmt, 0x5A
            m.run(s['PBCLC'])
            self.assertEqual(m.cpu.memory[s['PBSTP'] + 1], want, fmt)
        m = Machine()
        s = m.sym
        m.zapumz(A, 1)
        m.run(s['PLRINF'])
        m.run(s['PBCLC'])
        self.assertEqual((m.cpu.memory[s['NOWT'] + 1], m.cpu.memory[s['PBSTP'] + 1]), (13, 4))


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='Build')
    args, rest = ap.parse_known_args()
    OUT = Path(args.out)
    unittest.main(argv=[sys.argv[0]] + rest)

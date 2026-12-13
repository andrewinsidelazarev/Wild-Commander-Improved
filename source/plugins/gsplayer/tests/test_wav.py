"""WAV в GSPLAYER: разбор заголовка, шаг GS, прореживание, обработка блока.

Исполняет собранный код хоста на z80 и сверяет с моделью.

    test_wav.py --out Build      (GSPLAYER.WMF и GSPLAYER.sym сборки)
"""
import argparse
import random
import re
import struct
import sys
import unittest
from pathlib import Path

import z80

BINAR, CODOFF = 0x200, 0x8000
CALLER, STACK = 0x7000, 0x5F00
LOBU2 = 0x1000
INT = 37500


def symbols(path):
    out = {}
    for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
        m = re.match(r'^([^:]+):\s+EQU\s+0x([0-9A-Fa-f]+)$', line.strip())
        if m:
            out[m.group(1)] = int(m.group(2), 16)
    return out


WMF = SYM = None  # сборка из --out: GSPLAYER.WMF, GSPLAYER.sym


def machine():
    cpu = z80.Z80Machine()
    cpu.set_memory_block(CODOFF, WMF[BINAR:BINAR + 0x4000])
    cpu.set_memory_block(0x6006, b'\xC9')
    return cpu


def call(cpu, addr, **regs):
    cpu.set_memory_block(CALLER, bytes((0xCD, addr & 255, addr >> 8, 0x76)))
    cpu.set_breakpoint(CALLER + 3)
    cpu.pc, cpu.sp = CALLER, STACK
    for k, v in regs.items():
        setattr(cpu, k, v)
    for _ in range(200):
        cpu.ticks_to_stop = 10_000_000
        cpu.run()
        if cpu.pc == CALLER + 3:
            return
    raise AssertionError(f'не вернулся, PC=#{cpu.pc:04X}')


def rd(cpu, a, n=1):
    return bytes(cpu.memory[a:a + n])


# Claude - 2026-12-13 - begin
WLD = 0x6006


class Io:
    """Файл для LOAD512 (API 48: B секторов подряд в HL) и журнал вызовов API."""

    def __init__(self, data=b''):
        self.data, self.pos, self.log = bytes(data), 0, []


def call_io(cpu, addr, io, **regs):
    """Как call, но вызовы WC (#6006) исполняет Io: LOAD512 читает файл."""
    cpu.set_memory_block(CALLER, bytes((0xCD, addr & 255, addr >> 8, 0x76)))
    cpu.set_breakpoint(CALLER + 3)
    cpu.set_breakpoint(WLD)
    cpu.pc, cpu.sp = CALLER, STACK
    for k, v in regs.items():
        setattr(cpu, k, v)
    try:
        for _ in range(100000):
            cpu.ticks_to_stop = 10_000_000
            cpu.run()
            if cpu.pc == CALLER + 3:
                return
            if cpu.pc == WLD:
                fn = cpu.a
                io.log.append((fn, cpu.b, cpu.hl, cpu.de, cpu.bc, cpu.ix))
                if fn == 48:
                    n = 512 * cpu.b
                    chunk = io.data[io.pos:io.pos + n]
                    cpu.set_memory_block(cpu.hl, chunk + bytes(n - len(chunk)))
                    io.pos += n
                sp = cpu.sp
                cpu.pc = cpu.memory[sp] | cpu.memory[sp + 1] << 8
                cpu.sp = sp + 2
        raise AssertionError(f'не вернулся, PC=#{cpu.pc:04X}')
    finally:
        cpu.clear_breakpoint(WLD)


def chunk(cid, body):
    return cid + struct.pack('<I', len(body)) + body + (b'\0' if len(body) & 1 else b'')


def fmt_body(tag, ch, rate, bits, sub=None):
    align = ch * ((bits + 7) // 8)
    b = struct.pack('<HHIIHH', tag, ch, rate, rate * align, align, bits)
    if sub is not None:
        b += struct.pack('<HHI', 22, bits, 3) + struct.pack('<H', sub) + bytes.fromhex(
            '000000001000800000aa00389b71')
    return b


def riff(*chunks):
    body = b'WAVE' + b''.join(chunks)
    return b'RIFF' + struct.pack('<I', len(body)) + body
# Claude - 2026-12-13 - end


def header(rate, ch, bits, extra=b'', fmt_len=16):
    align = ch * bits // 8
    fmt = struct.pack('<HHIIHH', 1, ch, rate, rate * align, align, bits)
    fmt += b'\0' * (fmt_len - 16)
    body = b'WAVE' + b'fmt ' + struct.pack('<I', fmt_len) + fmt + extra + b'data' + struct.pack('<I', 100000)
    h = b'RIFF' + struct.pack('<I', 100000) + body
    return h, len(h)


def model(rate, ch, bits, dofs):
    """Что должен выбрать WAVSET."""
    r0 = rate or 37500
    # тяжёлые форматы — каждый второй кадр, дальше частота вдвое ниже
    half = r0 < 65536 and ((ch == 1 and bits == 16 and r0 > 37500) or
                           (ch == 2 and bits == 16 and r0 > 25000) or
                           (ch == 2 and bits == 8 and r0 > 37500))
    r = r0 // 2 if half else r0
    dec = r > INT
    k = 9600000 // r if dec else 0
    n = (r * k * 64) if dec else (r * 16384)
    step1 = (n >> 16) >= 9375
    s = 0 if step1 else n // 9375
    stout = ch == 2 and r <= 25000 and not half
    flg = (1 if step1 else 0) | (2 if stout else 0)
    if half:
        conv = {(1, 16): 'CV16MH', (2, 16): 'CV16DH', (2, 8): 'CV8SH'}[(ch, bits)] + ('2' if dofs & 2 else '')
    elif ch == 2:
        if stout:
            conv = 'WRAW' if bits != 16 else ('CV16X' if dofs % 4 == 2 else 'CV16S')
        else:
            conv = 'CV16D' if bits == 16 else 'CV8S'
    else:
        conv = 'CV16M' if bits == 16 else ('CV8M' if dec else 'WRAW')
    obps = (INT if dec else r) * (2 if stout else 1)
    h = obps >> 8
    wpre = min(max((h + (h >> 2)) >> 2, 4), 127)
    return dict(s=s, flg=flg, k=k, dec=dec, conv=conv, half=half, wpre=wpre)


def convert(conv, data, k, dec, acc):
    """Модель обработки блока: выход и счётчик."""
    out = bytearray()
    fs = {'WRAW': 1, 'CV8M': 1, 'CV8S': 2, 'CV16M': 2, 'CV16S': 4, 'CV16X': 4, 'CV16D': 4}.get(conv, 0)
    if conv == 'WRAW':
        return bytes(data), acc
    if conv.startswith(('CV16DH', 'CV16MH', 'CV8SH')):
        d = 2 if conv.endswith('2') else 0
        g = 8 if conv.startswith('CV16DH') else 4
        for i in range(0, len(data), g):
            if conv.startswith('CV16DH'):
                out.append(((data[i + d + 1] ^ 0x80) + (data[i + d + 3] ^ 0x80)) >> 1)
            elif conv.startswith('CV16MH'):
                out.append(data[i + d + 1] ^ 0x80)
            else:
                out.append((data[i + d] + data[i + d + 1]) >> 1)
        return bytes(out), acc
    for i in range(0, len(data), fs):
        f = data[i:i + fs]
        keep = True
        if conv in ('CV8M', 'CV8S', 'CV16M', 'CV16D'):
            acc += k
            carry = acc > 255
            acc &= 255
            keep = carry if (dec or conv == 'CV8M') else True
        if not keep:
            continue
        if conv == 'CV8M':
            out.append(f[0])
        elif conv == 'CV8S':
            out.append((f[0] + f[1]) >> 1)
        elif conv == 'CV16M':
            out.append(f[1] ^ 0x80)
        elif conv == 'CV16S':
            out += bytes((f[1] ^ 0x80, f[3] ^ 0x80))
        elif conv == 'CV16X':
            out += bytes((f[3] ^ 0x80, f[1] ^ 0x80))
        elif conv == 'CV16D':
            out.append(((f[1] ^ 0x80) + (f[3] ^ 0x80)) >> 1)
    return bytes(out), acc


class Wav(unittest.TestCase):
    def setup(self, rate, ch, bits, extra=b'', fmt_len=16):
        cpu = machine()
        h, dofs = header(rate, ch, bits, extra, fmt_len)
        cpu.set_memory_block(LOBU2, h + bytes(512 - len(h)))
        # Claude - 2026-12-13 - begin
        cpu.set_memory_block(SYM['DAHL'], struct.pack('<I', 100000 + dofs))  # длина файла: блоки за ней не ищутся
        # Claude - 2026-12-13 - end
        call(cpu, SYM['WAVHDR'])
        call(cpu, SYM['WAVSET'])
        return cpu, dofs

    def check(self, rate, ch, bits, extra=b'', fmt_len=16):
        cpu, dofs = self.setup(rate, ch, bits, extra, fmt_len)
        m = model(rate, ch, bits, dofs)
        togs = SYM['TOGS']
        s = struct.unpack('<H', rd(cpu, togs + 3, 2))[0]
        self.assertEqual(s, m['s'], 'шаг')
        self.assertEqual(rd(cpu, togs + 5)[0], m['flg'], 'флаги')
        self.assertEqual(rd(cpu, SYM['WK'])[0], m['k'], 'K')
        self.assertEqual(struct.unpack('<H', rd(cpu, SYM['WDOFS'], 2))[0], dofs, 'данные')
        conv = struct.unpack('<H', rd(cpu, SYM['WCONV'] + 1, 2))[0]
        self.assertEqual(conv, SYM[m['conv']], f'обработка {m["conv"]}')
        # строка частоты
        p = struct.unpack('<H', rd(cpu, SYM['WAV_FREQ'], 2))[0]
        txt = bytes(cpu.memory[p:p + 12]).split(b'\0')[0].decode()
        want = f'{rate or 37500} Hz'
        if len(want) < 8:
            want = want.rjust(8)
        self.assertEqual(txt, want)
        mode = rd(cpu, SYM['WAV_MODE'], 11).decode()
        self.assertEqual(mode, '16-bit WAV ' if bits == 16 else '8-bit WAV  ')
        # итоговая частота вывода
        if m['flg'] & 1:
            eff = INT
        else:
            eff = s / 65536 * INT
        src = eff / (m['k'] / 256) if m['dec'] else eff
        if m['half']:
            src *= 2
        self.assertEqual(rd(cpu, togs + 6)[0], m['wpre'], 'WPRE')
        self.assertAlmostEqual(src / (rate or 37500), 1, delta=2e-4, msg=f'частота {src:.2f}')
        return cpu, m, dofs

    def test_rates(self):
        for rate in (4000, 8000, 11025, 12000, 16000, 22050, 24000, 25000, 25001, 32000,
                     37499, 37500, 37501, 44100, 48000, 88200, 96000, 192000):
            for ch in (1, 2):
                for bits in (8, 16):
                    with self.subTest(rate=rate, ch=ch, bits=bits):
                        self.check(rate, ch, bits)

    def test_offsets(self):
        # fmt 18 байт (cbSize), LIST перед data: данные с 46 и с 2 по модулю 4
        self.check(22050, 2, 16, fmt_len=18)
        self.check(22050, 2, 16, extra=b'LIST' + struct.pack('<I', 4) + b'INFO')
        cpu, m, dofs = self.check(22050, 2, 16, extra=b'LIST' + struct.pack('<I', 6) + b'INFO\0\0')
        self.assertEqual(dofs % 4, 2)
        self.assertEqual(m['conv'], 'CV16X')
        # нечётная длина блока: выравнивание на слово
        self.check(44100, 1, 8, extra=b'junk' + struct.pack('<I', 3) + b'abc\0')

    def test_no_riff(self):
        cpu = machine()
        h = bytearray(512)
        struct.pack_into('<HI', h, 22, 1, 11025)
        h[34] = 8
        cpu.set_memory_block(LOBU2, bytes(h))
        call(cpu, SYM['WAVHDR'])
        call(cpu, SYM['WAVSET'])
        self.assertEqual(struct.unpack('<H', rd(cpu, SYM['TOGS'] + 3, 2))[0], 11025 * 16384 // 9375)

    def test_zero_rate(self):
        cpu, m, _ = self.check(0, 1, 8)
        self.assertEqual(rd(cpu, SYM['TOGS'] + 5)[0], 1)

    def test_blocks(self):
        rnd = random.Random(12)
        for rate, ch, bits in ((44100, 1, 8), (22050, 1, 8), (48000, 2, 8), (32000, 2, 8),
                               (22050, 2, 8), (44100, 1, 16), (22050, 1, 16), (44100, 2, 16),
                               (22050, 2, 16), (32000, 2, 16), (11025, 2, 16), (48000, 2, 16),
                               (48000, 1, 16), (44100, 2, 8), (37500, 1, 16), (25001, 2, 16),
                               (96000, 2, 16), (88200, 1, 16)):
            for extra in (b'', b'LIST' + struct.pack('<I', 6) + b'INFO\0\0'):
                with self.subTest(rate=rate, ch=ch, bits=bits, extra=len(extra)):
                    cpu, dofs = self.setup(rate, ch, bits, extra)
                    m = model(rate, ch, bits, dofs)
                    conv = SYM[m['conv']]
                    acc = 0
                    for _ in range(3):
                        data = bytes(rnd.randrange(256) for _ in range(2048))
                        cpu.set_memory_block(LOBU2, data)
                        call(cpu, conv, hl=LOBU2, de=LOBU2, bc=acc)
                        n = cpu.de - LOBU2
                        got = rd(cpu, LOBU2, n)
                        want, acc = convert(m['conv'], data, m['k'], m['dec'], acc)
                        self.assertEqual(got, want)
                        self.assertEqual(cpu.c, acc)
                        if m['flg'] & 2:
                            self.assertEqual(n % 2, 0)


class Exit(unittest.TestCase):
    """GAF: «следующий файл» (2) с последнего файла панели — выход в панель (0)."""

    def test_last_file(self):
        cpu = machine()
        for estat, num, cnt, want in ((2, 5, 5, 0), (2, 4, 5, 2), (2, 2, 2, 0), (2, 1, 2, 2),
                                      (0, 5, 5, 0), (0, 4, 5, 0), (1, 5, 5, 1), (1, 4, 5, 1),
                                      (2, 300, 300, 0), (2, 299, 300, 2), (2, 256, 300, 2)):
            with self.subTest(estat=estat, num=num, cnt=cnt):
                cpu.memory[SYM['ESTAT']] = estat
                cpu.set_memory_block(SYM['PLNUM'], struct.pack('<H', num))
                cpu.set_memory_block(SYM['PLCNT'], struct.pack('<H', cnt))
                call(cpu, SYM['GAF'], hl=0x1234, de=0x5678)
                self.assertEqual(cpu.a, want)
                self.assertEqual((cpu.hl, cpu.de), (0x1234, 0x5678))


# Claude - 2026-12-13 - begin
class Header(unittest.TestCase):
    """Заголовок по секторам (WAVHDR), формат (WFMT) и окно с сообщением (WBAD)."""

    def parse(self, data, size=None):
        cpu = machine()
        io = Io(data)
        cpu.set_memory_block(SYM['DAHL'], struct.pack('<I', len(data) if size is None else size))
        call_io(cpu, SYM['WAVHDR'], io)
        u16 = lambda n: struct.unpack('<H', rd(cpu, SYM[n], 2))[0]
        res = dict(tag=u16('WTAG'), sub=u16('WSUB'), ch=rd(cpu, SYM['WCH'])[0],
                   rate=u16('WRATE') | rd(cpu, SYM['WRATE'] + 2)[0] << 16,
                   bits=rd(cpu, SYM['WBITS'])[0], dofs=u16('WDOFS'),
                   dlen=struct.unpack('<I', rd(cpu, SYM['WDLEN'], 4))[0], strm=u16('WSTRM'))
        loads = [e for e in io.log if e[0] == 48]
        # по одному сектору, подряд в LOBU2; поток продолжит с прочитанного
        self.assertTrue(all(e[1] == 1 and e[2] == LOBU2 for e in loads), loads)
        self.assertEqual(io.pos, res['strm'])
        return cpu, res

    def logic(self, bits, ch=2, rate=48000, dlen=6000):
        """Как у Logic / Pro Tools: JUNK, fmt EXTENSIBLE, FLLR до 4088, data с 4096, ID3."""
        head = riff(chunk(b'JUNK', bytes(28)), chunk(b'fmt ', fmt_body(0xFFFE, ch, rate, bits, sub=1)))
        fill = 4088 - len(head) - 8
        data = bytes(random.Random(3).randrange(256) for _ in range(dlen))
        f = head + chunk(b'FLLR', bytes(fill)) + chunk(b'data', data) + chunk(b'ID3 ', b'ID3' + bytes(3000))
        assert f.index(b'data') == 4088
        return f

    def test_logic_24(self):
        cpu, r = self.parse(self.logic(24))
        self.assertEqual((r['tag'], r['sub'], r['ch'], r['rate'], r['bits']), (0xFFFE, 1, 2, 48000, 24))
        self.assertEqual((r['dofs'], r['dlen'], r['strm']), (4096, 6000, 4096))
        call(cpu, SYM['WFMT'])
        self.assertFalse(cpu.f & 0x40)
        self.assertEqual(rd(cpu, cpu.hl, cpu.c), b'24-BIT WAV NOT SUPPORTED')

    def test_logic_16(self):
        cpu, r = self.parse(self.logic(16, dlen=10000))
        self.assertEqual((r['dofs'], r['dlen'], r['strm'], r['bits']), (4096, 10000, 4096, 16))
        call(cpu, SYM['WFMT'])
        self.assertTrue(cpu.f & 0x40)
        call(cpu, SYM['WAVSET'])
        m = model(48000, 2, 16, 4096)
        conv = struct.unpack('<H', rd(cpu, SYM['WCONV'] + 1, 2))[0]
        self.assertEqual(conv, SYM[m['conv']])
        # звук — ровно длина «data» от 4096, без ID3 за ней
        call(cpu, SYM['WSPAN'])
        wrb, wrt = struct.unpack('<HH', rd(cpu, SYM['WRB'], 4))
        self.assertEqual(wrb * 2048 + wrt, 10000)

    def test_straddle(self):
        # заголовок «data» на границе секторов (508..515)
        fmt = chunk(b'fmt ', fmt_body(1, 1, 22050, 16))
        lst = 508 - 12 - len(fmt) - 8
        f = riff(fmt, chunk(b'LIST', bytes(lst)), chunk(b'data', bytes(5000)))
        cpu, r = self.parse(f)
        self.assertEqual((r['dofs'], r['dlen'], r['strm'], r['rate'], r['bits']), (516, 5000, 1024, 22050, 16))
        # «fmt » на границе: частота и разрядность во втором секторе
        junk = 500 - 12 - 8
        f = riff(chunk(b'JUNK', bytes(junk)), chunk(b'fmt ', fmt_body(1, 2, 44100, 16)),
                 chunk(b'data', bytes(5000)))
        cpu, r = self.parse(f)
        self.assertEqual((r['ch'], r['rate'], r['bits'], r['dofs'], r['strm']), (2, 44100, 16, 532, 1024))

    def test_far_and_limits(self):
        fmt = chunk(b'fmt ', fmt_body(1, 2, 22050, 8))
        # блок 50000 байт перед data: сектора читаются подряд до заголовка
        f = riff(fmt, chunk(b'LIST', bytes(50000)), chunk(b'data', bytes(3000)))
        cpu, r = self.parse(f)
        self.assertEqual((r['dofs'], r['dlen'], r['strm']), (50052, 3000, 50176))
        # блок от 64 КБ — дальше не искать: данные неизвестны, поток с 512
        f = riff(fmt, chunk(b'LIST', bytes(70000)), chunk(b'data', bytes(3000)))
        cpu, r = self.parse(f)
        self.assertEqual((r['dofs'], r['dlen'], r['strm'], r['rate']), (44, 0xFFFFFFFF, 512, 22050))
        # следующий блок дальше 60 КБ — тоже
        f = riff(fmt, chunk(b'LIST', bytes(61500)), chunk(b'data', bytes(3000)))
        cpu, r = self.parse(f)
        self.assertEqual((r['dofs'], r['dlen'], r['strm']), (44, 0xFFFFFFFF, 512))
        # файл обрезан: заголовок следующего блока за концом файла
        f = riff(fmt, chunk(b'LIST', bytes(1000)), chunk(b'data', bytes(3000)))
        cpu, r = self.parse(f[:600])
        self.assertEqual((r['dofs'], r['dlen'], r['strm']), (44, 0xFFFFFFFF, 512))

    def test_canonical(self):
        # без RIFF — поля канонического заголовка
        h = bytearray(512)
        struct.pack_into('<HHI', h, 20, 3, 2, 32000)
        h[34] = 32
        cpu, r = self.parse(bytes(h) + bytes(4096))
        self.assertEqual((r['tag'], r['ch'], r['rate'], r['bits'], r['dofs'], r['strm']), (3, 2, 32000, 32, 44, 512))

    def fmt(self, tag, ch, bits, sub=0):
        cpu = machine()
        cpu.set_memory_block(SYM['WTAG'], struct.pack('<HH', tag, sub))
        cpu.memory[SYM['WCH']] = ch
        cpu.memory[SYM['WBITS']] = bits
        call(cpu, SYM['WFMT'])
        if cpu.f & 0x40:
            return cpu, None
        return cpu, rd(cpu, cpu.hl, cpu.c).decode()

    def test_formats(self):
        for tag, ch, bits, sub, want in (
                (1, 1, 8, 0, None), (1, 2, 8, 0, None), (1, 1, 16, 0, None), (1, 2, 16, 0, None),
                (0xFFFE, 2, 16, 1, None), (0xFFFE, 1, 8, 1, None),
                (1, 2, 24, 0, '24-BIT WAV NOT SUPPORTED'), (0xFFFE, 2, 24, 1, '24-BIT WAV NOT SUPPORTED'),
                (1, 1, 32, 0, '32-BIT WAV NOT SUPPORTED'), (1, 1, 12, 0, '12-BIT WAV NOT SUPPORTED'),
                (3, 2, 32, 0, '32-BIT FLOAT WAV NOT SUPPORTED'), (0xFFFE, 2, 32, 3, '32-BIT FLOAT WAV NOT SUPPORTED'),
                (3, 1, 64, 0, '64-BIT FLOAT WAV NOT SUPPORTED'),
                (1, 6, 16, 0, 'MULTICHANNEL WAV NOT SUPPORTED'), (0xFFFE, 6, 24, 1, 'MULTICHANNEL WAV NOT SUPPORTED'),
                (1, 3, 8, 0, 'MULTICHANNEL WAV NOT SUPPORTED'),
                (1, 0, 16, 0, 'WAV FORMAT NOT SUPPORTED'), (2, 1, 4, 0, 'WAV FORMAT NOT SUPPORTED'),
                (7, 1, 8, 0, 'WAV FORMAT NOT SUPPORTED'), (1, 1, 4, 0, 'WAV FORMAT NOT SUPPORTED'),
                (1, 2, 100, 0, 'WAV FORMAT NOT SUPPORTED'), (3, 2, 8, 0, 'WAV FORMAT NOT SUPPORTED'),
                (0xFFFE, 2, 16, 2, 'WAV FORMAT NOT SUPPORTED'), (0x101, 1, 8, 0, 'WAV FORMAT NOT SUPPORTED'),
                (0xFFFF, 1, 8, 0, 'WAV FORMAT NOT SUPPORTED')):
            with self.subTest(tag=tag, ch=ch, bits=bits, sub=sub):
                cpu, txt = self.fmt(tag, ch, bits, sub)
                self.assertEqual(txt, want)
                if txt:
                    self.assertEqual(len(txt) % 2, 0)

    def test_window(self):
        # строка — по центру 32 колонок окна (колонка 0 — рамка), выход в панель
        for tag, ch, bits in ((1, 2, 24), (3, 2, 32), (1, 6, 16), (2, 1, 4)):
            with self.subTest(tag=tag, ch=ch, bits=bits):
                cpu, txt = self.fmt(tag, ch, bits)
                io = Io()
                cpu.memory[SYM['ESTAT']] = 2
                cpu.set_memory_block(SYM['ERWND'] + 2, bytes((23, 10)))  # прежнее открытие
                call_io(cpu, SYM['WBAD'], io, hl=cpu.hl, bc=cpu.bc)
                fns = [e[0] for e in io.log]
                self.assertEqual(fns[:2], [1, 3])  # PRWOW, PRSRW
                self.assertEqual(io.log[0][5], SYM['ERWND'])
                # X/Y 255 — PRWOW ставит окно по центру текущего текстового режима
                self.assertEqual(rd(cpu, SYM['ERWND'] + 2, 2), b'\xff\xff')
                self.assertEqual(rd(cpu, SYM['ERWND'] + 4, 2), bytes((34, 4)))  # W, H
                pr = io.log[1]
                d, e, n = pr[3] >> 8, pr[3] & 255, pr[4]
                self.assertEqual(rd(cpu, pr[2], n).decode(), txt)
                self.assertEqual(d, 2)  # над строкой — пустая, под ней — рамка
                self.assertEqual(e - 1, 32 - (e - 1 + n), (e, n))
                self.assertIn(46, fns)  # клавиша
                self.assertIn(2, fns)  # окно закрыто
                self.assertEqual(cpu.a, 0)  # в панель

    def test_devche(self):
        # SD на NeoGS (+29 панели = 2): окно ERWND, строка по центру во второй строке, Z
        cpu = machine()
        panel = 0x6800
        for dev, opened in ((2, True), (1, False)):
            with self.subTest(dev=dev):
                cpu.memory[panel + 29] = dev
                io = Io()
                call_io(cpu, SYM['DEVCHE'], io, ix=panel, a=0x55)
                fns = [e[0] for e in io.log]
                if not opened:
                    self.assertEqual(fns, [])
                    self.assertFalse(cpu.f & 0x40)  # NZ — играть
                    continue
                self.assertEqual(fns[:3], [15, 1, 3])  # GEDPL, PRWOW, PRSRW
                self.assertEqual(io.log[1][5], SYM['ERWND'])
                pr = io.log[2]
                d, e, n = pr[3] >> 8, pr[3] & 255, pr[4]
                self.assertEqual(rd(cpu, pr[2], n).decode(), "CAN'T PLAY FROM SD (NGS)")
                self.assertEqual(d, 2)
                self.assertEqual(e - 1, 32 - (e - 1 + n), (e, n))
                self.assertEqual(fns[3:], [46, 47, 2])  # клавиша, окно закрыто
                self.assertEqual(cpu.a, 0)
                self.assertTrue(cpu.f & 0x40)  # Z — в панель
# Claude - 2026-12-13 - end


class Tail(unittest.TestCase):
    """Хвост потока: в GS — только звук до конца данных, хвост блока — тишина."""

    # Claude - 2026-12-13 - begin
    def span(self, cpu, dlen, dofs, size, strm=512):
        cpu.set_memory_block(SYM['WSTRM'], struct.pack('<H', strm))
        # Claude - 2026-12-13 - end
        cpu.set_memory_block(SYM['WDLEN'], struct.pack('<I', dlen))
        cpu.set_memory_block(SYM['WDOFS'], struct.pack('<H', dofs))
        cpu.set_memory_block(SYM['DAHL'], struct.pack('<I', size))
        call(cpu, SYM['WSPAN'])
        return (struct.unpack('<H', rd(cpu, SYM['WRB'], 2))[0],
                struct.unpack('<H', rd(cpu, SYM['WRT'], 2))[0])

    # Claude - 2026-12-13 - begin
    def test_span_stream(self):
        # поток с WSTRM (сектор за заголовком): звук — от него до конца данных
        cpu = machine()
        rnd = random.Random(7)
        cases = [(44908800, 4096, 46085218, 4096), (10000, 4096, 20000, 4096), (100, 516, 2000, 1024),
                 (3000, 50052, 60000, 50176), (0, 4096, 100000, 4096), (10, 4096, 4106, 4608)]
        for _ in range(300):
            strm = 512 * rnd.randrange(1, 122)
            cases.append((rnd.choice((0, rnd.randrange(1 << 32), rnd.randrange(1 << 20))),
                          rnd.randrange(max(12, strm - 510), strm + 1, 2), rnd.randrange(1 << 26), strm))
        for dlen, dofs, size, strm in cases:
            with self.subTest(dlen=dlen, dofs=dofs, size=size, strm=strm):
                end = min(dofs + (dlen or (1 << 40)), size)
                n = max(0, end - strm)
                self.assertEqual(self.span(cpu, dlen, dofs, size, strm), ((n >> 11) & 0xFFFF, n & 2047))

    def test_wblk_after_end(self):
        # звук кончился — WBLK сектора не читает
        cpu = machine()
        cpu.set_input_callback(lambda port: 0)  # GS принимает сразу
        for wrb, wrt, loads in ((0, 0, 0), (0, 100, 1), (1, 0, 1)):
            with self.subTest(wrb=wrb, wrt=wrt):
                cpu.set_memory_block(SYM['WRB'], struct.pack('<HH', wrb, wrt))
                cpu.set_memory_block(SYM['WCONV'] + 1, struct.pack('<H', SYM['WRAW']))
                cpu.memory[SYM['WBITS']] = 8
                cpu.set_memory_block(SYM['DAHL'], struct.pack('<I', 1 << 20))
                call(cpu, SYM['PBSHW'])  # полоса хода — по длине файла
                io = Io(bytes(8192))
                call_io(cpu, SYM['WBLK'], io)
                self.assertEqual(len([e for e in io.log if e[0] == 48]), loads)
    # Claude - 2026-12-13 - end

    def test_span(self):
        cpu = machine()
        rnd = random.Random(5)
        cases = [(100000, 44, 100044), (100000, 44, 200000), (100000, 44, 50000), (0, 44, 70000),
                 (0xFFFFFFFF, 44, 70000), (0xFFFFFFF0, 46, 1 << 20), (400, 44, 444), (468, 44, 512),
                 (469, 44, 513), (2048, 512 - 2048 + 2048, 5000), (10, 44, 30), (2048 * 7 + 468, 44, 1 << 24),
                 (65536 * 3 + 5, 44, 65536 * 4), (100000, 300, 100300)]
        for _ in range(300):
            cases.append((rnd.choice((0, rnd.randrange(1 << 32), rnd.randrange(1 << 20))),
                          rnd.randrange(12, 512, 2), rnd.randrange(1 << 26)))
        for dlen, dofs, size in cases:
            with self.subTest(dlen=dlen, dofs=dofs, size=size):
                end = min(dofs + (dlen or (1 << 40)), size)
                n = max(0, end - 512)
                self.assertEqual(self.span(cpu, dlen, dofs, size), ((n >> 11) & 0xFFFF, n & 2047))

    def test_tail_and_scale(self):
        cpu = machine()
        rnd = random.Random(9)
        for wrb, wrt, bits in ((2, 100, 8), (0, 100, 8), (0, 0, 8), (0, 2047, 16), (0, 1, 16), (1, 0, 16)):
            with self.subTest(wrb=wrb, wrt=wrt, bits=bits):
                cpu.set_memory_block(SYM['WRB'], struct.pack('<HH', wrb, wrt))
                cpu.memory[SYM['WBITS']] = bits
                data = bytes(rnd.randrange(256) for _ in range(2048))
                cpu.set_memory_block(LOBU2, data)
                seen = []
                for _ in range(wrb + 2):
                    call(cpu, SYM['WTAIL'])
                    z = bool(cpu.f & 0x40)
                    seen.append(0 if z else cpu.hl)
                want = [2048] * wrb + ([wrt] if wrt else []) + [0] * (2 if wrt == 0 else 1)
                self.assertEqual(seen, want[:wrb + 2])
                got = rd(cpu, LOBU2, 2048)
                if wrt:
                    fill = 0x80 if bits == 8 else 0
                    self.assertEqual(got, data[:wrt] + bytes([fill]) * (2048 - wrt))
                else:
                    self.assertEqual(got, data)
        for _ in range(500):
            cnt = rnd.choice((2048, 1024, 512, 256, rnd.randrange(1, 2049)))
            t = rnd.randrange(1, 2048)
            st = rnd.randrange(2)
            if st:
                cnt &= ~1
            cpu.memory[SYM['WFLGH']] = 2 if st else rnd.choice((0, 1))
            call(cpu, SYM['WSCL'], hl=cnt, de=t)
            want = (cnt * t + 2047) >> 11
            if st:
                want = (want + 1) & ~1
            self.assertEqual(cpu.hl, want, (cnt, t, st))
            self.assertLessEqual(cpu.hl, cnt)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='Build')
    args, rest = ap.parse_known_args()
    OUT = Path(args.out)
    WMF = (OUT / 'GSPLAYER.WMF').read_bytes()
    SYM = symbols(OUT / 'GSPLAYER.sym')
    unittest.main(argv=[sys.argv[0]] + rest)

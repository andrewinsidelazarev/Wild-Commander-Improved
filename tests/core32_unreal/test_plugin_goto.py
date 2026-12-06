"""Код возврата 5 плагина: «перейти к объекту» (WCINI.PLUGIN_RESULT).

Настоящий boot.$C на Z80: обработчик берёт запрос «путь, #FF, имя, 0» из
страницы входа плагина по адресу из слова заголовка +228 (заголовок — в
LOBU; база страниц — #7F15, её ставят пролог WC и PLM: при первом запуске
через PLM копия LOBU+0 ещё «не загружен», #FF), путь «N:\\...» ставит вместо пути панели, относительный — дописывает к
нему, зовёт SIMUL, ищет имя в списке панели (GETen) и ставит курсор: в первой
странице списка — на строку записи, дальше — на нижнюю строку. SIMUL, GETen и
WLIT — заглушки, которые записывают вызов; страницы окна #C000 — модель порта
#13AF. Коды 0, 1, 2, 4 обработчик не трогает, код 3 уходит в обновление
обеих панелей (PLUGIN_REFRESH_BOTH).
"""
from pathlib import Path
import re
import z80

ROOT = Path(__file__).resolve().parents[2]
STOP = 0xFF00
STACK = 0x5E00
PANEL = 0x7EA0
LOBU = 0xB000
PPGP = 0x7F15
NAMES = 0x4800
PATH_PAGE = 0xF7


def symbols():
    return {m[1]: int(m[2], 16) for line in (ROOT / 'Build/boot.sym').read_text().splitlines()
            if (m := re.match(r'^([^:]+):\s+EQU\s+(0x[0-9A-Fa-f]+)$', line))}


class Machine:
    def __init__(self, sym, boot, panel_path, items, request, rows=16, base=5,
                 address=0xBB00, header_base=None):
        cpu = z80.Z80Machine()
        cpu.set_memory_block(0x6011, boot[17:])
        m = cpu.memory
        self.cpu, self.sym = cpu, sym
        self.banks = {}
        self.mapped = 0
        self.simul, self.wlit, self.geten = [], [], []
        self.items = items
        # заголовок запущенного плагина в LOBU: страница пула и адрес запроса;
        # база запущенного — в #7F15 (PPGP), копия в LOBU+0 бывает устаревшей
        m[LOBU] = base if header_base is None else header_base
        m[PPGP] = base
        m[LOBU + 35] = 0
        m[LOBU + 228:LOBU + 230] = address.to_bytes(2, 'little')
        page = bytearray(0x4000)
        at = (address | 0x4000) - 0xC000
        page[at:at + len(request)] = request
        self.plugin_page = base + sym['WCVW.PLGPG']
        self.banks[self.plugin_page] = bytes(page)
        # путь панели в странице #F7
        start = 0x1010
        paths = bytearray(0x4000)
        paths[start:start + len(panel_path) + 1] = panel_path + b'\xFF'
        self.banks[PATH_PAGE] = bytes(paths)
        m[PANEL + 30:PANEL + 32] = start.to_bytes(2, 'little')
        m[PANEL + 32:PANEL + 34] = (start + len(panel_path)).to_bytes(2, 'little')
        m[PANEL + 5] = rows + 2 + 2             # высота окна панели
        m[PANEL + 10] = 2                       # разделитель
        m[PANEL + 12] = 7                       # прежний курсор
        m[PANEL + 16:PANEL + 18] = (3).to_bytes(2, 'little')
        m[PANEL + 18:PANEL + 20] = len(items).to_bytes(2, 'little')
        cpu.set_output_callback(self.out)
        cpu.set_input_callback(lambda port: self.mapped)

    def out(self, port, value):
        assert port == 0x13AF, hex(port)
        cpu = self.cpu
        self.banks[self.mapped] = bytes(cpu.memory[0xC000:])
        cpu.set_memory_block(0xC000, self.banks.get(value, bytes(0x4000)))
        self.mapped = value

    def run(self, code):
        cpu, sym = self.cpu, self.sym
        m = cpu.memory
        refresh = sym['PLUGIN_REFRESH_BOTH']
        stubs = {sym['WCINI.SIMUL']: self.on_simul, sym['GETen']: self.on_geten,
                 sym['WLIT']: self.on_wlit}
        for address in list(stubs) + [STOP, refresh]:
            cpu.set_breakpoint(address)
        cpu.pc, cpu.sp, cpu.ix, cpu.a = sym['WCINI.PLUGIN_RESULT'], STACK, PANEL, code
        m[STACK:STACK + 2] = STOP.to_bytes(2, 'little')
        for _ in range(10000):
            cpu.ticks_to_stop = 100000
            event = cpu.run()
            if not event & 2:
                continue
            if cpu.pc == STOP:
                assert cpu.sp == STACK + 2 and cpu.ix == PANEL
                return 'ret'
            if cpu.pc == refresh:
                return 'refresh'
            stubs[cpu.pc]()
            cpu.pc = m[cpu.sp] | m[cpu.sp + 1] << 8
            cpu.sp += 2
        raise AssertionError('обработчик не вернулся, PC=#%04X' % cpu.pc)

    def on_simul(self):
        cpu = self.cpu
        assert self.mapped == PATH_PAGE and 0xC000 <= cpu.hl
        m = cpu.memory
        end = bytes(m[cpu.hl:0x10000]).index(0xFF)
        self.simul.append(bytes(m[cpu.hl:cpu.hl + end]))
        assert cpu.hl - 0xC000 == 0x1010, 'SIMUL — не с начала пути панели'
        # SIMUL портит всё, кроме IX; запрос в LOBU+#100 трогать не должен
        cpu.bc = cpu.de = cpu.hl = 0x5A5A
        cpu.a = 0x77
        self.mapped_after_simul = self.mapped

    def on_geten(self):
        cpu = self.cpu
        index = cpu.hl
        self.geten.append(index)
        assert index < len(self.items)
        entry = bytes([0x20]) + self.items[index] + b'\0'
        cpu.memory[NAMES:NAMES + len(entry)] = entry
        cpu.de = NAMES
        cpu.hl = 0x1234
        cpu.a = 0x20

    def on_wlit(self):
        m = self.cpu.memory
        self.wlit.append((m[PANEL + 12], m[PANEL + 16] | m[PANEL + 17] << 8))


def main():
    sym = symbols()
    boot = (ROOT / 'exe/boot.$C').read_bytes()
    items = [b'..'] + [b'item%02d' % i for i in range(40)] + [b'Doom II', b'doom.exe']
    rows = 16

    # относительный путь: дописывается к пути панели, курсор — на нижнюю строку
    mc = Machine(sym, boot, b'1:\\GAMES\\', items,
                 b'Doom II\\Saves\\\xFF' + items[30] + b'\0')
    assert mc.run(5) == 'ret'
    assert mc.simul == [b'1:\\GAMES\\Doom II\\Saves\\'], mc.simul
    assert mc.wlit == [(rows, 30 - rows + 1)], mc.wlit
    assert mc.geten == list(range(31)), mc.geten
    assert mc.cpu.a == 0

    # полный путь заменяет путь панели; запись в первой странице списка
    mc = Machine(sym, boot, b'1:\\GAMES\\DEEP\\ER\\', items,
                 b'1:\\TOOLS\\\xFF' + items[5] + b'\0')
    assert mc.run(5) == 'ret'
    assert mc.simul == [b'1:\\TOOLS\\'], mc.simul
    assert mc.wlit == [(6, 0)], mc.wlit

    # последняя строка первой страницы и первая запись за ней
    for index, want in ((rows - 1, (rows, 0)), (rows, (rows, 1)), (0, (1, 0))):
        mc = Machine(sym, boot, b'1:\\', items, b'\xFF' + items[index] + b'\0')
        assert mc.run(5) == 'ret'
        assert mc.simul == [], 'пустой путь — SIMUL не нужен'
        assert mc.wlit == [want], (index, mc.wlit)

    # первый запуск через PLM: плагин только что подгружен, база — в #7F15,
    # копия заголовка LOBU+0 ещё #FF («не загружен»)
    mc = Machine(sym, boot, b'1:\\', items, b'\xFF' + items[5] + b'\0', header_base=0xFF)
    assert mc.run(5) == 'ret'
    assert mc.wlit == [(6, 0)], ('первый запуск через PLM', mc.wlit)

    # имя с пробелом и длинное; страница пула — по #7F15 и LOBU+35
    mc = Machine(sym, boot, b'2:\\', items, b'\xFFDoom II\0', base=0x21, address=0x8123)
    assert mc.run(5) == 'ret'
    assert mc.wlit == [(rows, len(items) - 2 - rows + 1)], mc.wlit

    # имени нет — курсор и список не трогаются
    mc = Machine(sym, boot, b'1:\\', items, b'\xFFnothing\0')
    assert mc.run(5) == 'ret'
    assert mc.wlit == [] and mc.geten == list(range(len(items)))
    assert mc.cpu.memory[PANEL + 12] == 7

    # имя короче/длиннее записи списка не совпадает
    mc = Machine(sym, boot, b'1:\\', items, b'\xFFitem0\0')
    assert mc.run(5) == 'ret' and mc.wlit == []
    mc = Machine(sym, boot, b'1:\\', items, b'\xFFitem000\0')
    assert mc.run(5) == 'ret' and mc.wlit == []

    # нет адреса запроса (+228 = 0) — ничего
    mc = Machine(sym, boot, b'1:\\', items, b'\xFF' + items[3] + b'\0', address=0)
    assert mc.run(5) == 'ret' and mc.simul == [] and mc.wlit == [] and mc.geten == []

    # прочие коды: 3 — обе панели, остальные — как есть
    mc = Machine(sym, boot, b'1:\\', items, b'\xFF' + items[3] + b'\0')
    assert mc.run(3) == 'refresh'
    for code in (0, 1, 2, 4, 6):
        mc = Machine(sym, boot, b'1:\\', items, b'\xFF' + items[3] + b'\0')
        assert mc.run(code) == 'ret' and mc.cpu.a == code
        assert mc.simul == [] and mc.wlit == [] and mc.geten == []
    print('Plugin goto PASS: request from the plugin entry page (+228), relative path '
          'appended, N:\\ path replaces, empty path skips SIMUL, cursor row/top for '
          'first page and beyond, first launch through PLM (base #7F15), missing name '
          'and +228=0 leave the panel, codes 0-4 intact')


if __name__ == '__main__':
    main()

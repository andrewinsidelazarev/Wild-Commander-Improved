"""Сверка вариантов драйверов IDE с CHS против штатных образов.

check_driver_entries.py <штатный образ> <вариант> <символы варианта .sym>

Точки входа драйверов — фактический ABI: плагины (CHKDSK.WMF до v0.07)
узнают драйвер по целям JP таблицы #3800. Поэтому вариант обязан совпадать со
штатным образом байт в байт, кроме трёх мест, где команды заменены командами
той же длины: LD HL,(BLKNUM) в REREG, CALL SET_CHA в начале xxxINI и пара
RU/KRU в его конце (KRU там на байт раньше, поэтому на 1 меньше и шаг в JR
перед ней). Цели переходов — в коде CHS за образом. Любое другое
расхождение, в том числе сдвиг входа, — ошибка сборки.
"""
import sys
from pathlib import Path

BASE = 0x3800
LIMIT = 0x4000                                  # окно драйвера #3800..#3FFF
ENTRIES = 8                                     # JP таблицы: SELDEV..RDD256


def symbols(path):
    table = {}
    for line in Path(path).read_text(encoding='utf-8', errors='replace').splitlines():
        name, _, rest = line.partition(':')
        rest = rest.strip()
        if rest.upper().startswith('EQU'):
            table[name.strip()] = int(rest.split()[1], 16)
    return table


def word(value):
    return bytes((value & 255, value >> 8))


def check(stock, variant, sym):
    errors = []
    if len(variant) <= len(stock):
        errors.append('вариант не длиннее штатного образа')
    if BASE + len(variant) > LIMIT:
        errors.append(f'вариант кончается на #{BASE + len(variant):04X} — за окном драйвера')
    for i in range(ENTRIES):
        want, got = stock[3 * i:3 * i + 3], variant[3 * i:3 * i + 3]
        if want[:1] != b'\xC3' or want != got:
            errors.append(f'вход #{BASE + 3 * i:04X}: {got.hex()}, у штатного {want.hex()}')
    tail = range(BASE + len(stock), BASE + len(variant))
    for name in ('CHS_REREG', 'CHS_RESET', 'CHS_SETUP', 'CHS_BAD'):
        if sym.get(name) not in tail:
            errors.append(f'{name}: не в коде за образом')
    if errors:
        return errors
    init = stock[4] | stock[5] << 8             # цель JP xxxINI
    patches = (
        (sym['REREG_LBA'] - 3, b'\x2A' + word(sym['BLKNUM']), b'\xC3' + word(sym['CHS_REREG'])),
        (init, b'\xCD' + word(sym['SET_CHA']), b'\xCD' + word(sym['CHS_RESET'])),
        (sym['RU'] - 1, bytes.fromhex('043E01B7C9AFC9'),
         b'\x03\xC3' + word(sym['CHS_BAD']) + b'\xC3' + word(sym['CHS_SETUP'])),
    )
    expected = bytearray(stock)
    for address, old, new in patches:
        offset = address - BASE
        if stock[offset:offset + len(old)] != old:
            errors.append(f'#{address:04X}: в штатном образе не {old.hex()}')
        expected[offset:offset + len(new)] = new
    for offset, (want, got) in enumerate(zip(expected, variant)):
        if want != got:
            errors.append(f'#{BASE + offset:04X}: #{got:02X}, ожидалось #{want:02X}')
            if len(errors) > 12:
                break
    return errors


def main():
    stock = Path(sys.argv[1]).read_bytes()
    variant = Path(sys.argv[2]).read_bytes()
    errors = check(stock, variant, symbols(sys.argv[3]))
    if errors:
        print('IDE CHS variant check failed:')
        for line in errors:
            print('  ' + line)
        return 1
    print(f'IDE CHS variant: stock image + 3 patches + {len(variant) - len(stock)} bytes of code')
    return 0


if __name__ == '__main__':
    sys.exit(main())

"""Сверка варианта SD-ZC со сверкой сектора против штатного образа драйвера.

check_sdzc_guard.py <штатный образ> <вариант> <символы варианта .sym>

Вариант обязан совпадать со штатным образом байт в байт, кроме трёх входов по
четыре байта: начала RDDSE и SDDSE (LD DE,(BLKNUM) -> JP ... : NOP) и двух
чтений CRC в READS (IN A,(C) : IN A,(C) -> CALL ... : NOP). Адреса и прежние
байты заданы здесь; цели переходов берутся из символов сборки и должны лежать
в коде за образом. Любое другое расхождение — ошибка сборки.
"""
import sys
from pathlib import Path

BASE = 0x3800
PATCHES = (
    # адрес, прежние байты, код операции правки, метка цели
    (0x38E4, bytes.fromhex('ED5BD038'), 0xC3, 'ZCC_RDDSE'),
    (0x398D, bytes.fromhex('ED78ED78'), 0xCD, 'ZCC_SECTOR'),
    (0x390E, bytes.fromhex('ED5BD038'), 0xC3, 'ZCC_SDDSE'),
)
# Команды штатного драйвера, на которые опирается код сверки.
ANCHORS = (
    (0x38E8, bytes.fromhex('ED4BD238')),        # RDDSE: LD BC,(BLKNUM+2) — ZCC_READ_BODY
    (0x3912, bytes.fromhex('ED4BD238')),        # SDDSE: LD BC,(BLKNUM+2) — ZCC_WRITE_BODY
    (0x398A, bytes.fromhex('015700')),          # READS: LD BC,#0057 перед чтением CRC
    (0x3991, bytes.fromhex('D1C1C9')),          # READS: POP DE : POP BC : RET после него
    (0x3B38, bytes.fromhex('3E01')),            # CSL: LD A,n — ZCC_CS_OPERAND в +1
)
ZONE_LIMIT = 0x3D62                             # конец образа SD NeoGS


def symbols(path):
    table = {}
    for line in Path(path).read_text(encoding='utf-8', errors='replace').splitlines():
        name, _, rest = line.partition(':')
        rest = rest.strip()
        if rest.upper().startswith('EQU'):
            table[name.strip()] = int(rest.split()[1], 16)
    return table


def main():
    stock = Path(sys.argv[1]).read_bytes()
    variant = Path(sys.argv[2]).read_bytes()
    sym = symbols(sys.argv[3])
    errors = []
    if len(variant) <= len(stock):
        errors.append('вариант не длиннее штатного образа')
    if BASE + len(variant) > ZONE_LIMIT:
        errors.append(f'вариант кончается на #{BASE + len(variant):04X} — за зоной драйвера')
    expected = bytearray(stock)
    tail = range(BASE + len(stock), BASE + len(variant))
    for address, old, opcode, label in PATCHES:
        offset = address - BASE
        if stock[offset:offset + 4] != old:
            errors.append(f'#{address:04X}: в штатном образе не {old.hex()}')
        target = sym.get(label)
        if target is None or target not in tail:
            errors.append(f'{label}: цель не в коде за образом')
            continue
        expected[offset:offset + 4] = bytes((opcode, target & 255, target >> 8, 0))
    for address, data in ANCHORS:
        offset = address - BASE
        if stock[offset:offset + len(data)] != data:
            errors.append(f'#{address:04X}: в штатном образе не {data.hex()}')
    for offset, (want, got) in enumerate(zip(expected, variant)):
        if want != got:
            errors.append(f'#{BASE + offset:04X}: #{got:02X}, ожидалось #{want:02X}')
            if len(errors) > 12:
                break
    if errors:
        print('SD-ZC guard variant check failed:')
        for line in errors:
            print('  ' + line)
        return 1
    print(f'SD-ZC guard variant: stock image + 3 entry patches + {len(variant) - len(stock)} bytes of code')
    return 0


if __name__ == '__main__':
    sys.exit(main())

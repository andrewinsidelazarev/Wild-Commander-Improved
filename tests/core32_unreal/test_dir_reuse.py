# Claude - 2026-12-05 - begin
"""Новая запись каталога — в серию удалённых записей (#E5) нужной длины.

Прежде MKFILE, MKDIR, RENAME и MOVE всегда дописывали запись в конец каталога,
и каталог рос от каждого создания: удалённые записи так и лежали. Теперь
NXDCL (SVHDFL) зовёт DIR_SLOT: в каждом читаемом секторе сначала ищется серия
из N подряд удалённых записей до конца каталога (N — записей у новой: LFN и
короткая), и записи ложатся в неё; нет — конец каталога, как прежде. Серия
ищется только внутри сектора, как в драйвере FAT32 (2026-12-01): запись через
границу сектора по-прежнему уходит в конец.

Исполняются собранные CORE32 и CORE32_EXT, том — в памяти Python (стенд
test_overwrite_path). Имена со строчной и заглавной — LFN и короткая запись
(два слота), строчные 8.3 — одна короткая.
"""
from __future__ import annotations

import unittest

from test_fat_stream_cache import EOC
from test_overwrite_path import Volume, payload, same_name


def slots(volume: Volume) -> list[bytes]:
    data = volume.directory()
    return [data[i:i + 32] for i in range(0, len(data), 32)]


def end(volume: Volume) -> int:
    return next(i for i, record in enumerate(slots(volume)) if record[0] == 0)


def where(volume: Volume, name: str) -> list[int]:
    """Слоты живой записи name: её LFN-записи и короткая."""
    records = slots(volume)
    for index, (entry_name, _, _) in enumerate(volume.entries()):
        if same_name(entry_name, name):
            break
    else:
        raise AssertionError(f'{name} нет в каталоге')
    live = -1
    for position, record in enumerate(records):
        if record[0] == 0:
            break
        if record[0] == 0xE5 or record[11] == 0x0F:
            continue
        live += 1
        if live == index:
            first = position
            while first and records[first - 1][11] == 0x0F and records[first - 1][0] != 0xE5:
                first -= 1
            return list(range(first, position + 1))
    raise AssertionError(f'{name}: короткая запись не найдена')


class DirReuse(unittest.TestCase):

    def make(self, volume: Volume, name: str, data: bytes = b'') -> None:
        """MKFILE(0) и APPEND, как OverwriteTests.create."""
        self.assertEqual(volume.mkfile(name, 0), (0, True), name)
        self.assertIsNotNone(volume.find(name), f'{name} не найден после MKFILE')
        if data:
            self.assertEqual(volume.append(data), 0, name)

    def delete(self, volume: Volume, name: str) -> None:
        self.assertEqual(volume.delete(name)[0], 1, name)

    def contents(self, volume: Volume, name: str) -> bytes:
        (entry,) = [e for e in volume.entries() if same_name(e[0], name)]
        return volume.read_file(entry[1], entry[2])

    def test_create_takes_deleted_run(self):
        volume = Volume(spc=4, fat_sectors=4)
        for tag, name in enumerate(('File_A.dat', 'File_B.dat', 'File_C.dat')):
            self.make(volume, name, payload(tag, 700))
        self.assertEqual(where(volume, 'File_B.dat'), [2, 3])
        self.delete(volume, 'File_B.dat')
        self.make(volume, 'File_X.dat', payload(9, 300))
        self.assertEqual(where(volume, 'File_X.dat'), [2, 3], 'запись не легла в удалённые слоты')
        self.assertEqual(end(volume), 6, 'каталог вырос')
        self.assertEqual(self.contents(volume, 'File_A.dat'), payload(0, 700))
        self.assertEqual(self.contents(volume, 'File_C.dat'), payload(2, 700))
        self.assertEqual(self.contents(volume, 'File_X.dat'), payload(9, 300))
        self.assertIsNotNone(volume.find('File_C.dat'), 'запись за серией не находится')
        self.assertIsNotNone(volume.find('File_X.dat'))
        self.assertEqual(sorted(e[0].lower() for e in volume.entries()),
                         ['file_a.dat', 'file_c.dat', 'file_x.dat'])

    def test_short_run_goes_to_end(self):
        volume = Volume(spc=4, fat_sectors=4)
        self.make(volume, 'abc.txt')                    # одна короткая запись
        self.make(volume, 'File_A.dat')
        self.delete(volume, 'abc.txt')                  # серия из одного слота
        self.make(volume, 'File_B.dat')                 # нужно два
        self.assertEqual(where(volume, 'File_B.dat'), [3, 4])
        self.assertEqual(slots(volume)[0][0], 0xE5)

    def test_short_name_fills_single_slot(self):
        volume = Volume(spc=4, fat_sectors=4)
        self.make(volume, 'File_A.dat')
        self.make(volume, 'File_B.dat')
        self.delete(volume, 'File_A.dat')
        self.make(volume, 'one.txt')                    # в первый удалённый слот
        self.assertEqual(where(volume, 'one.txt'), [0])
        self.assertEqual(slots(volume)[1][0], 0xE5)
        self.assertEqual(end(volume), 4)

    def test_run_across_sector_is_not_used(self):
        volume = Volume(spc=1, fat_sectors=4)          # сектор — кластер, 16 записей
        for n in range(7):
            self.make(volume, f'File_{n}.dat')          # слоты 0..13
        self.make(volume, 'x1.txt')                     # слот 14
        self.make(volume, 'File_Z.dat')                 # 15 и 16 — через границу сектора
        self.assertEqual(where(volume, 'File_Z.dat'), [15, 16])
        self.delete(volume, 'File_Z.dat')
        self.make(volume, 'File_Q.dat')
        self.assertEqual(where(volume, 'File_Q.dat'), [17, 18])
        self.assertEqual(slots(volume)[15][0], 0xE5)
        self.assertEqual(slots(volume)[16][0], 0xE5)

    def test_run_in_later_sector(self):
        volume = Volume(spc=2, fat_sectors=4)          # два сектора каталога
        for n in range(8):
            self.make(volume, f'File_{n}.dat')          # слоты 0..15 — весь первый сектор
        self.make(volume, 'File_8.dat')                 # 16, 17
        self.make(volume, 'File_9.dat')                 # 18, 19
        self.delete(volume, 'File_8.dat')
        self.make(volume, 'File_Y.dat')
        self.assertEqual(where(volume, 'File_Y.dat'), [16, 17])
        self.assertEqual(end(volume), 20)

    def test_long_name_takes_long_enough_run(self):
        volume = Volume(spc=4, fat_sectors=4)
        self.make(volume, 'A_rather_long_name_1.txt')   # 2 LFN + короткая
        self.make(volume, 'File_B.dat')
        self.assertEqual(where(volume, 'A_rather_long_name_1.txt'), [0, 1, 2])
        self.delete(volume, 'A_rather_long_name_1.txt')
        self.make(volume, 'A_much_much_longer_name_than_before.txt')  # 4 слота — в три не влезает
        self.assertEqual(where(volume, 'A_much_much_longer_name_than_before.txt'), [5, 6, 7, 8])
        self.make(volume, 'Another_long_name.txt')      # 3 слота — в серию 0..2
        self.assertEqual(where(volume, 'Another_long_name.txt'), [0, 1, 2])
        self.assertEqual(len(volume.entries()), 3)

    def test_overwrite_cycle_keeps_directory_size(self):
        """Сохранение поверх (найти, удалить, создать, дописать) — как FTP и
        редактор: каталог перестаёт расти."""
        volume = Volume(spc=4, fat_sectors=4)
        self.make(volume, 'Keep.dat', payload(1, 100))
        sizes = []
        for k in range(6):
            if k:
                self.delete(volume, 'Save_File.dat')
            self.make(volume, 'Save_File.dat', payload(k, 900))
            sizes.append(end(volume))
            self.assertEqual(self.contents(volume, 'Save_File.dat'), payload(k, 900))
        self.assertEqual(set(sizes), {4}, sizes)
        self.assertEqual(self.contents(volume, 'Keep.dat'), payload(1, 100))


# Claude - 2026-12-05 - begin
DELETED = b'\xe5' + bytes(31)
ZERO = bytes(32)


def sfn(number: int) -> bytes:
    """Живая короткая запись K0000nnn.BIN без кластера."""
    record = bytearray(32)
    record[0:11] = b'K%07dBIN' % number
    record[11] = 0x20
    return bytes(record)


def install(volume: Volume, records: list[bytes]) -> None:
    """Записи — в первый кластер каталога, остаток кластера — нули."""
    data = b''.join(records).ljust(volume.spc * 512, b'\0')
    first = volume.cluster_lba(2)
    for sector in range(volume.spc):
        volume.sectors[first + sector] = data[sector * 512:(sector + 1) * 512]


class DirEnd(unittest.TestCase):
    """Запись с конца каталога: продолжение в следующем секторе и маркер конца.

    За первой записью с нулём FAT считает свободным всё, даже если там остались
    старые байты. Прежде остаток записи, не уместившийся в сектор, искал себе
    место в следующем секторе заново — уходил в серию удалённых после старых
    записей (полное имя не находилось) или вставал перед ними без нового нуля
    (старые записи оживали); последняя запись в последнем слоте сектора
    оставляла следующий сектор без маркера (Codex, 2026-12-05).
    """

    def test_continuation_keeps_long_name_whole(self):
        volume = Volume(spc=4, fat_sectors=4)
        install(volume, [sfn(i) for i in range(15)] + [ZERO]
                + [sfn(90), DELETED, DELETED, sfn(91)])
        self.assertIsNone(volume.find('K0000091.BIN'))
        self.assertEqual(volume.mkfile('LongTargetName'), (0, True))
        self.assertIsNotNone(volume.find('LongTargetName'), 'длинное имя не находится')
        self.assertEqual(where(volume, 'LongTargetName'), [15, 16, 17])
        self.assertEqual(slots(volume)[18][0], 0, 'нет маркера конца')
        self.assertIsNone(volume.find('K0000091.BIN'), 'ожила запись за прежним концом')
        self.assertEqual(len(volume.entries()), 16)

    def test_continuation_writes_end_marker(self):
        volume = Volume(spc=4, fat_sectors=4)
        install(volume, [sfn(i) for i in range(15)] + [ZERO] + [DELETED, sfn(91)])
        self.assertEqual(volume.mkfile('New'), (0, True))      # LFN — слот 15, короткая — 16
        self.assertEqual(where(volume, 'New'), [15, 16])
        self.assertEqual(slots(volume)[17][0], 0)
        self.assertIsNone(volume.find('K0000091.BIN'), 'ожила запись за прежним концом')
        self.assertEqual(len(volume.entries()), 16)

    def test_last_slot_marks_next_sector(self):
        volume = Volume(spc=4, fat_sectors=4)
        install(volume, [sfn(i) for i in range(15)] + [ZERO] + [sfn(91), sfn(92)])
        self.assertIsNone(volume.find('K0000091.BIN'))
        first = volume.cluster_lba(2)
        volume.log.clear()
        self.assertEqual(volume.mkfile('one.txt'), (0, True))  # одна запись — слот 15
        self.assertEqual(where(volume, 'one.txt'), [15])
        self.assertEqual(slots(volume)[16][0], 0, 'нет маркера в следующем секторе')
        self.assertEqual(slots(volume)[17], sfn(92), 'кроме маркера в секторе ничего не меняется')
        self.assertIsNone(volume.find('K0000091.BIN'))
        self.assertIsNone(volume.find('K0000092.BIN'))
        self.assertEqual(len(volume.entries()), 16)
        self.assertEqual([lba for lba in volume.data_io('W') if first <= lba < first + 4],
                         [first + 1, first], 'сектор с записью — не последним')

    def marker_failure(self, **fault) -> None:
        """Отказ на следующем секторе: MKFILE — A=#FF, а каталог прежний."""
        volume = Volume(spc=4, fat_sectors=4)
        install(volume, [sfn(i) for i in range(15)] + [ZERO] + [sfn(91), sfn(92)])
        first = volume.cluster_lba(2)
        before = volume.entries()
        for name in fault:
            setattr(volume, name, {first + 1})
        volume.log.clear()
        result = volume.mkfile('one.txt')
        for name in fault:
            setattr(volume, name, set())
        self.assertEqual(result, (0xFF, False))
        self.assertNotIn(first, volume.data_io('W'), 'сектор с записью писался')
        self.assertEqual(slots(volume)[15], ZERO)
        self.assertEqual(volume.entries(), before)
        self.assertIsNone(volume.find('one.txt'))

    def test_next_sector_read_failure_writes_nothing(self):
        """Прежде сектор с записью уже лежал, а MKFILE получал отказ чтения."""
        self.marker_failure(fail_lbas=True)

    def test_marker_write_failure_keeps_directory(self):
        self.marker_failure(fail_writes=True)

    def test_marker_landed_with_error_keeps_directory(self):
        """Ноль лёг, драйвер сообщил отказ: за прежним маркером — без разницы."""
        self.marker_failure(ambiguous_writes=True)

    def test_last_slot_before_zero_sector_writes_once(self):
        volume = Volume(spc=4, fat_sectors=4)
        install(volume, [sfn(i) for i in range(15)])
        first = volume.cluster_lba(2)
        volume.log.clear()
        self.assertEqual(volume.mkfile('one.txt'), (0, True))
        self.assertEqual(where(volume, 'one.txt'), [15])
        self.assertEqual([lba for lba in volume.data_io('W') if first <= lba < first + 4], [first],
                         'следующий сектор уже начинается нулём — писать его незачем')

    def test_last_slot_of_chain_needs_no_marker(self):
        volume = Volume(spc=1, fat_sectors=4)                  # каталог — один сектор
        install(volume, [sfn(i) for i in range(15)])
        volume.log.clear()
        self.assertEqual(volume.mkfile('one.txt'), (0, True))
        self.assertEqual(where(volume, 'one.txt'), [15])
        self.assertEqual(volume.fat(2), EOC, 'каталог вырос')
        self.assertEqual(volume.data_io('W'), [volume.cluster_lba(2)])
        self.assertEqual(len(volume.entries()), 16)

    def test_run_at_sector_end_writes_no_marker(self):
        volume = Volume(spc=4, fat_sectors=4)
        install(volume, [sfn(i) for i in range(13)] + [DELETED] * 3 + [sfn(91)])
        second = volume.read_sector(volume.cluster_lba(2) + 1)
        self.assertEqual(volume.mkfile('LongTargetName'), (0, True))
        self.assertEqual(where(volume, 'LongTargetName'), [13, 14, 15])
        self.assertEqual(volume.read_sector(volume.cluster_lba(2) + 1), second,
                         'за серией живая запись — следующий сектор не трогается')
        self.assertIsNotNone(volume.find('K0000091.BIN'))
        self.assertEqual(len(volume.entries()), 15)

    def test_continuation_into_new_cluster(self):
        volume = Volume(spc=1, fat_sectors=4)
        install(volume, [sfn(i) for i in range(15)])
        self.assertEqual(volume.mkfile('LongTargetName'), (0, True))
        self.assertIsNotNone(volume.find('LongTargetName'))
        self.assertEqual(where(volume, 'LongTargetName'), [15, 16, 17])
        self.assertEqual(slots(volume)[18][0], 0)
        self.assertNotEqual(volume.fat(2), EOC, 'каталог не вырос')

    def test_next_create_searches_again(self):
        """Режим продолжения не переходит в следующий SVHDFL."""
        volume = Volume(spc=4, fat_sectors=4)
        install(volume, [sfn(i) for i in range(15)] + [ZERO] + [DELETED, sfn(91)])
        self.assertEqual(volume.mkfile('New'), (0, True))      # продолжение 15 → 16
        self.assertEqual(volume.delete('K0000003.BIN')[0], 1)
        self.assertEqual(volume.mkfile('two.txt'), (0, True))
        self.assertEqual(where(volume, 'two.txt'), [3], 'новый SVHDFL не искал место заново')
        self.assertIsNotNone(volume.find('K0000000.BIN'))


def mkdir(volume: Volume, name: str):
    """MKDIR (#403C): A и Z."""
    data = name.encode('cp866') + b'\0'
    volume.mem[0x8000:0x8000 + len(data)] = data
    a, f, _, _ = volume.call(0x403C, hl=0x8000, budget=2000000)
    return a, bool(f & 0x40)


class MkdirName(unittest.TestCase):
    """F7: имя проверяется до выделения кластера и записи тела каталога.

    Прежде MKDIR писал тело в свободный кластер и лишь потом узнавал от
    SVHDFL, что имя занято или недопустимо; цепочка освобождалась, а записанный
    сектор оставался (стенд файловых операций, mkdir_exists и mkdir_invalid).
    """

    def refused_without_writes(self, volume: Volume, name: str, code: int) -> None:
        free = volume.mem[volume.core('FSTFRC'):volume.core('FSTFRC') + 4]
        volume.log.clear()
        self.assertEqual(mkdir(volume, name), (code, False), name)
        self.assertEqual([lba for kind, lba in volume.log if kind == 'W'], [], 'запись на носитель')
        self.assertEqual(volume.mem[volume.core('FSTFRC'):volume.core('FSTFRC') + 4], free)

    def test_existing_directory(self):
        volume = Volume(spc=4, fat_sectors=4)
        self.assertEqual(mkdir(volume, 'newdir'), (0, True))
        self.refused_without_writes(volume, 'newdir', 4)       # короткое имя
        self.refused_without_writes(volume, 'NewDir', 3)       # путь длинного имени

    def test_existing_file(self):
        volume = Volume(spc=4, fat_sectors=4)
        self.assertEqual(volume.mkfile('taken.txt'), (0, True))
        self.refused_without_writes(volume, 'taken.txt', 4)
        self.assertEqual(volume.mkfile('Long taken name.txt'), (0, True))
        self.refused_without_writes(volume, 'long TAKEN name.txt', 3)

    def test_invalid_names(self):
        volume = Volume(spc=4, fat_sectors=4)
        for name in ('a?b', '..', 'x*y'):
            with self.subTest(name=name):
                self.refused_without_writes(volume, name, 1)

    def test_created_directory_and_flag(self):
        volume = Volume(spc=4, fat_sectors=4)
        self.assertEqual(mkdir(volume, 'New folder'), (0, True))
        self.assertEqual(volume.mem[volume.core('NAME_TAKEN') + 1], 0)
        (record,) = [e for e in volume.entries() if same_name(e[0], 'New folder')]
        body = volume.read_sector(volume.cluster_lba(record[1]))
        self.assertEqual(body[0:11], b'.          ')
        self.assertEqual(body[32:43], b'..         ')
        self.assertEqual(body[64], 0)
        self.assertEqual(mkdir(volume, 'second'), (0, True))
        self.assertEqual(len(volume.entries()), 2)

    def test_flag_cleared_when_directory_is_full(self):
        volume = Volume(spc=1, fat_sectors=4)
        install(volume, [sfn(i) for i in range(16)])          # каталог полон
        for cluster in range(3, volume.clusters):
            volume.set_fat(cluster, EOC)                     # и места нет
        volume.set_fat(3, 0)                                 # один кластер — под тело
        self.assertEqual(mkdir(volume, 'full'), (16, False))
        self.assertEqual(volume.mem[volume.core('NAME_TAKEN') + 1], 0)
        self.assertEqual(volume.fat(3), 0, 'цепочка тела не освобождена')
# Claude - 2026-12-05 - end


if __name__ == '__main__':
    unittest.main(verbosity=2)
# Claude - 2026-12-05 - end

"""Сравнить распакованное на плате (и скопированное обратно на ПК) с эталоном байт в байт.

  python tools/check_tree.py ЭТАЛОН КОПИЯ

ЭТАЛОН — папка из make_board_test.py (build/board/orig/BOARD4 или …/STREAM4), КОПИЯ — папка, куда
файлы, распакованные UNZIP4.WMF, скопированы с карты Evo, карты Tang или флешки ESP. Сравниваются
содержимое (целиком, не по CRC) и состав: каждый файл эталона должен быть в копии с теми же байтами;
лишние файлы копии перечисляются. Имена сравниваются без учёта регистра (FAT). Итог — 0, если всё
совпало.
"""
from __future__ import annotations

import sys
from pathlib import Path


def files(root: Path) -> dict[str, Path]:
    return {str(p.relative_to(root)).replace("\\", "/").upper(): p for p in root.rglob("*") if p.is_file()}


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    reference, copy = Path(sys.argv[1]), Path(sys.argv[2])
    want, have = files(reference), files(copy)
    bad = 0
    for name, path in sorted(want.items()):
        other = have.get(name)
        if other is None:
            print(f"MISSING  {name}")
            bad += 1
            continue
        a, b = path.read_bytes(), other.read_bytes()
        if a == b:
            print(f"OK       {name}  {len(a)} bytes")
            continue
        bad += 1
        first = next((i for i in range(min(len(a), len(b))) if a[i] != b[i]), min(len(a), len(b)))
        print(f"DIFFERS  {name}  size {len(b)} (want {len(a)}), first difference at byte {first}")
    for name in sorted(set(have) - set(want)):
        print(f"EXTRA    {name}  {have[name].stat().st_size} bytes")
    print("RESULT:", "all files match" if not bad else f"{bad} problem(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

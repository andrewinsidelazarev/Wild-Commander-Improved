"""Архивы для проверки UNZIP4.WMF на плате и эталоны к ним.

  python tools/make_board_test.py [ПАПКА]      (по умолчанию build/board)

Создаёт:
  ПАПКА/BOARD4.ZIP  — обычный ZIP (размеры в заголовках): текст, случайные байты, нули, запись без
                      сжатия (Stored), вложенные каталоги, русское имя, файл около 1 МБ (замер скорости);
  ПАПКА/STREAM4.ZIP — ZIP, записанный «потоком»: у каждой записи data descriptor (размеры после данных);
  ПАПКА/BOARD4R4.RAR, ПАПКА/BOARD4R5.RAR — те же файлы, что в BOARD4.ZIP, в RAR 4.x (сжатие 2.9,
                      непрерывный, PPMd для текста) и RAR 5.0 (непрерывный); нужен Rar.exe (WinRAR,
                      переменная RAR_EXE), без него RAR-архивы не создаются;
  ПАПКА/orig/BOARD4/…, ПАПКА/orig/STREAM4/… — те же файлы как есть: с ними сравнивает check_tree.py
  то, что распаковал плагин на плате и что потом скопировано обратно на ПК (для RAR — orig/BOARD4).
Содержимое детерминировано (генератор случайных чисел с постоянным зерном): повторный запуск даёт те
же байты.
"""
from __future__ import annotations

import io
import os
import random
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path


class Unseekable(io.RawIOBase):
    """Поток без перемотки: zipfile тогда пишет data descriptor после каждой записи."""

    def __init__(self) -> None:
        self.data = bytearray()

    def writable(self) -> bool:
        return True

    def write(self, b) -> int:
        self.data += b
        return len(b)


def entries() -> tuple[list[tuple[str, bytes, int]], list[tuple[str, bytes]]]:
    rnd = random.Random(0x5A4)
    words = [b"Wild", b"Commander", b"VDAC4", b"ESP32", b"Tang", b"ZX", b"Evolution", b"Spectrum"]
    text = b" ".join(rnd.choice(words) for _ in range(20000)) + b"\r\n"
    code = bytes(rnd.choice([0x3E, 0x21, 0xCD, 0xC9, 0x00, 0x18, 0xED, 0xB0]) for _ in range(40000))
    big = b"".join(b"%07d " % i + rnd.choice(words) + b"\r\n" for i in range(60000))
    deflated, stored = zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED
    board = [
        ("TEXT.TXT", text, deflated),
        ("RANDOM.BIN", rnd.randbytes(65536 + 333), deflated),
        ("ZEROS.BIN", bytes(300000), deflated),
        ("STORED.BIN", rnd.randbytes(20000), stored),
        ("CODE.BIN", code, deflated),
        ("EMPTY.TXT", b"", deflated),
        ("DIR1/DIR2/NESTED.TXT", text[:5000], deflated),
        ("DIR1/ONE.BIN", b"A", deflated),
        ("РУС/ТЕСТ.TXT", "Проверка русских имён.\r\n".encode("cp866") * 50, deflated),
        ("BIG.TXT", big, deflated),
    ]
    stream = [
        ("S_TEXT.TXT", text[:30000]),
        ("S_RAND.BIN", rnd.randbytes(12345)),
        ("SDIR/S_ZERO.BIN", bytes(100000)),
    ]
    return board, stream


def archives() -> dict[str, tuple[bytes, dict[str, bytes]]]:
    """{имя архива: (байты ZIP, {путь в архиве: содержимое})} — их же берёт сквозной тест."""
    board, stream = entries()
    sink = io.BytesIO()
    with zipfile.ZipFile(sink, "w", allowZip64=False) as z:
        for name, data, method in board:
            z.writestr(zipfile.ZipInfo(name, (2026, 11, 28, 12, 0, 0)), data, compress_type=method,
                       compresslevel=9)
    result = {"BOARD4.ZIP": (sink.getvalue(), {name: data for name, data, _ in board})}
    sink = Unseekable()
    with zipfile.ZipFile(sink, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=False) as z:
        for name, data in stream:
            info = zipfile.ZipInfo(name, (2026, 11, 28, 12, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED   # у ZipInfo по умолчанию Stored, а Stored потоком
            with z.open(info, "w") as f:                # (с data descriptor) плагин не берёт — как UNZIP.WMF
                f.write(data)
    result["STREAM4.ZIP"] = (bytes(sink.data), dict(stream))
    return result


RAR_EXE = os.environ.get("RAR_EXE", r"C:\Program Files\WinRAR\Rar.exe")


def rar_archives(src: Path, out: Path) -> list[Path]:
    """BOARD4R4.RAR и BOARD4R5.RAR из папки src (файлы BOARD4); Rar.exe нет — пусто."""
    if not Path(RAR_EXE).exists():
        return []
    tmp = Path(r"E:\zx\cache\tmp\unzip4\rar_tmp")
    tmp.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, TEMP=str(tmp), TMP=str(tmp))
    made = []
    for name, options in (("BOARD4R4.RAR", ["-ma4", "-m5", "-s", "-mct+"]), ("BOARD4R5.RAR", ["-ma5", "-m5", "-s"])):
        path = out / name
        if path.exists():
            path.unlink()
        result = subprocess.run([RAR_EXE, "a", "-y", "-idq", "-r", "-ep1", *options, str(path), str(src) + "\\*"],
                                capture_output=True, env=env)
        if result.returncode != 0:
            raise SystemExit(f"Rar.exe {name}: {result.returncode} {result.stdout!r} {result.stderr!r}")
        made.append(path)
    return made


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "build" / "board"
    orig = out / "orig"
    if orig.exists():
        shutil.rmtree(orig)
    out.mkdir(parents=True, exist_ok=True)
    for archive, (data, files) in archives().items():
        (out / archive).write_bytes(data)
        for name, content in files.items():
            path = orig / archive[:-4] / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)

    for archive in ("BOARD4.ZIP", "STREAM4.ZIP"):
        path = out / archive
        with zipfile.ZipFile(path) as z:
            assert z.testzip() is None
            flags = {info.flag_bits & 8 for info in z.infolist()}
        print(f"{path}  {path.stat().st_size} bytes  data descriptor: {'yes' if 8 in flags else 'no'}")
    for path in rar_archives(orig / "BOARD4", out):
        print(f"{path}  {path.stat().st_size} bytes")
    print(f"originals: {orig}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

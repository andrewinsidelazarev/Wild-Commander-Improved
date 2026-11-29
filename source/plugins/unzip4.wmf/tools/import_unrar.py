"""Перенести ядро распаковки UnRAR (RARLAB) в esp_rar/third_party/unrar с правками для модуля ESP.

  python tools/import_unrar.py ПАПКА_UNRAR [АРХИВ]   (папка unrar/ из unrarsrc-x.y.z.tar.gz)

Что берётся: только распаковка (Unpack 1.5/2.0/2.9/5.0/7.0, PPMd, фильтры RarVM, чтение битов), хэш
BLAKE2sp (проверка файлов RAR 5.0 с ключом -htb) и license.txt. Разбор архивов, файлы, консоль,
шифрование и прочее UnRAR здесь не нужно: заголовки RAR разбирает свой код (esp_rar/main/unrar4.cpp),
а всё, что ядру нужно снаружи, даёт esp_rar/main/unrar_shim/rar.hpp.

Правки (лицензия UnRAR их разрешает при сохранении её абзаца, см. esp_rar/third_party/unrar/README.md):
  * `throw std::bad_alloc();` → `RarThrow();` — исключений C++ в модуле ESP нет (загрузчик ELF
    прошивки их не поддерживает); RarThrow делает longjmp к началу разбора архива;
  * в Unpack::Init убран try/catch вокруг выделения окна и «раздробленное» окно (FragmentedWindow):
    окно выделяется одним куском, не вышло — RarThrow (размер окна выбирает unrar4.cpp по памяти ESP).
Остальной текст файлов не меняется. README.md в папке назначения — свой (версия, SHA-256 архива,
абзац лицензии): сценарий его не трогает, а SHA-256 архива печатает, если передать его вторым параметром.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

FILES = [
    "unpack.cpp", "unpack15.cpp", "unpack20.cpp", "unpack30.cpp", "unpack50.cpp", "unpack50frag.cpp",
    "unpackinline.cpp", "unpack.hpp", "coder.cpp", "coder.hpp", "suballoc.cpp", "suballoc.hpp",
    "model.cpp", "model.hpp", "rarvm.cpp", "rarvm.hpp", "getbits.cpp", "getbits.hpp", "compress.hpp",
    "rartypes.hpp", "rardefs.hpp", "rawint.hpp", "blake2s.cpp", "blake2sp.cpp", "blake2s.hpp", "license.txt",
]

INIT_OLD = """  try
  {
    if (!Fragmented)
      Window=Alloc.new_l<byte>((size_t)WinSize,false); // Window=new byte[(size_t)WinSize];
  }
  catch (std::bad_alloc) // Use the fragmented window in this case.
  {
  }

  if (Window==nullptr)
    if (WinSize<0x1000000 || sizeof(size_t)>4)
      throw std::bad_alloc(); // Exclude RAR4, small dictionaries and 64-bit.
    else
    {
      if (WinSize>FragWindow.GetWinSize())
        FragWindow.Init((size_t)WinSize);
      Fragmented=true;
    }
"""
# Вставка — латиницей: файлы UnRAR в кодировке latin-1.
INIT_NEW = """  // UNZIP4: one block, no exceptions, no FragmentedWindow (see tools/import_unrar.py).
  Window=Alloc.new_l<byte>((size_t)WinSize,false); // Window=new byte[(size_t)WinSize];
  if (Window==nullptr)
    RarThrow();
"""


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    src = Path(sys.argv[1])
    dst = Path(__file__).resolve().parents[1] / "esp_rar" / "third_party" / "unrar"
    dst.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        data = (src / name).read_bytes()
        if name.endswith((".cpp", ".hpp")):
            text = data.decode("latin-1")
            if name == "unpack.cpp":
                assert text.count(INIT_OLD.replace("\n", "\r\n")) + text.count(INIT_OLD) == 1, "Unpack::Init"
                text = text.replace(INIT_OLD.replace("\n", "\r\n"), INIT_NEW.replace("\n", "\r\n"))
                text = text.replace(INIT_OLD, INIT_NEW)
            text = text.replace("throw std::bad_alloc();", "RarThrow();")
            assert "throw" not in text.replace("throw std::bad_alloc", "") or name == "unpack.hpp", name
            assert "catch" not in text.replace("catches", ""), name
            data = text.encode("latin-1")
        (dst / name).write_bytes(data)
    if len(sys.argv) > 2:
        archive = Path(sys.argv[2])
        sha = hashlib.sha256(archive.read_bytes()).hexdigest()
        print(f"source archive {archive.name} sha256 {sha}")
    print(f"copied {len(FILES)} files to {dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

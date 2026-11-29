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
    окно выделяется одним куском, не вышло — RarThrow (размер окна выбирает unrar4.cpp по памяти ESP);
  * SubAllocator::StartSubAllocator (модель PPMd RAR 3.x/4.x): архив просит 24–40 МБ, у ESP всего
    8 МБ PSRAM. Модель берёт, сколько есть (с запасом — rar_malloc_reserved), шагами по 3/4 до 1 МБ, и
    ставит RarPpmReduced. Меньшая модель распаковывает точно так же, пока в неё помещается; не
    поместилась — данные испорчены, это покажет CRC32;
  * «дальние ссылки» (окно меньше словаря архива, unrar4.cpp — «два прохода»): в Unpack::CopyString
    ссылку дальше окна отдаёт RarFarCopy, а в конце каждого сброса окна в выход (UnpWriteBuf,
    UnpWriteBuf30, UnpWriteBuf20) RarFarFlush считает пройденное и запоминает нужные байты.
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

# Прочие правки: файл → [(было, стало)]. Каждое «было» встречается в файле ровно один раз.
PATCHES = {
    "suballoc.cpp": [("""  uint AllocSize=t/FIXED_UNIT_SIZE*UNIT_SIZE+2*UNIT_SIZE;
  if ((HeapStart=(byte *)malloc(AllocSize)) == NULL)
  {
    ErrHandler.MemoryError();
    return false;
  }
""", """  // UNZIP4: model memory as large as ESP PSRAM allows, keeping a reserve (see tools/import_unrar.py).
  // A smaller model decodes exactly while it fits; otherwise CRC32 shows the damage.
  RarPpmReduced=false;
  uint AllocSize;
  for (;;)
  {
    AllocSize=t/FIXED_UNIT_SIZE*UNIT_SIZE+2*UNIT_SIZE;
    if ((HeapStart=(byte *)rar_malloc_reserved(AllocSize)) != NULL)
      break;
    if (t<=0x100000)
    {
      ErrHandler.MemoryError();
      return false;
    }
    t=(t-t/4)&~0xFFFFu;
    if (t<0x100000)
      t=0x100000;
    RarPpmReduced=true;
  }
""")],
    "unpackinline.cpp": [("""    if (Distance>MaxWinSize || !FirstWinDone)
    {
""", """    if (Distance>MaxWinSize || !FirstWinDone)
    {
      // UNZIP4: a reference beyond a reduced window comes from the far cache (unrar4.cpp).
      if (Distance>MaxWinSize && RarFarCopy(Window,UnpPtr,WrPtr,MaxWinSize,Length,Distance))
        return;
""")],
    "unpack50.cpp": [("""      WrPtr!=UnpPtr && WrapDown(WrPtr-UnpPtr)<WrapDown(WriteBorder-UnpPtr))
    WriteBorder=WrPtr;
}
""", """      WrPtr!=UnpPtr && WrapDown(WrPtr-UnpPtr)<WrapDown(WriteBorder-UnpPtr))
    WriteBorder=WrPtr;
  RarFarFlush(Window,UnpPtr,WrPtr,MaxWinSize); // UNZIP4: far cache (unrar4.cpp)
}
""")],
    "unpack30.cpp": [("""        WrPtr=WrittenBorder;
        return;
""", """        WrPtr=WrittenBorder;
        RarFarFlush(Window,UnpPtr,WrPtr,MaxWinSize); // UNZIP4: far cache (unrar4.cpp)
        return;
"""), ("""  UnpWriteArea(WrittenBorder,UnpPtr);
  WrPtr=UnpPtr;
}
""", """  UnpWriteArea(WrittenBorder,UnpPtr);
  WrPtr=UnpPtr;
  RarFarFlush(Window,UnpPtr,WrPtr,MaxWinSize); // UNZIP4: far cache (unrar4.cpp)
}
""")],
    "unpack20.cpp": [("""    UnpIO->UnpWrite(&Window[WrPtr],UnpPtr-WrPtr);
  WrPtr=UnpPtr;
}
""", """    UnpIO->UnpWrite(&Window[WrPtr],UnpPtr-WrPtr);
  WrPtr=UnpPtr;
  RarFarFlush(Window,UnpPtr,WrPtr,MaxWinSize); // UNZIP4: far cache (unrar4.cpp)
}
""")],
}


def patch(text: str, name: str, old: str, new: str) -> str:
    """Заменить old на new (в файле концы строк LF или CRLF); old должен встретиться ровно раз."""
    crlf = "\r\n" in text
    if crlf:
        old, new = old.replace("\n", "\r\n"), new.replace("\n", "\r\n")
    assert text.count(old) == 1, (name, old[:60])
    return text.replace(old, new)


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
            for old, new in PATCHES.get(name, []):
                text = patch(text, name, old, new)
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

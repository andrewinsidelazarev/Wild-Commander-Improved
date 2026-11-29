# UnRAR — ядро распаковки (третья сторона)

Исходник: UnRAR 7.3.2 от RARLAB, `unrarsrc-7.3.2.tar.gz` с www.rarlab.com
(SHA-256 `f61a1160d6e2ebbda2ad353c8e82f62ab4312f97fde23c6c2c982d25e0014f99`). Лицензия — `license.txt`.

UnRAR source code may be used in any software to handle RAR archives without limitations free of
charge, but cannot be used to develop RAR (WinRAR) compatible archiver and to re-create RAR
compression algorithm, which is proprietary. Distribution of modified UnRAR source code in separate
form or as a part of other software is permitted, provided that full text of this paragraph, starting
from "UnRAR source code" words, is included in license, or in documentation if license is not
available, and in source code comments of resulting package.

## Что взято и что изменено

Только распаковка: `unpack*.cpp` (RAR 1.5, 2.0, 2.9, 5.0, 7.0), `model`/`suballoc`/`coder` (PPMd),
`rarvm` (стандартные фильтры RAR 3.x), `getbits`, `blake2s`/`blake2sp` (хэш BLAKE2sp файлов RAR 5.0
с ключом `-htb`), заголовки типов. Перенос и правки делает
`tools/import_unrar.py`:

* `throw std::bad_alloc();` → `RarThrow();` — исключений C++ в модуле ESP нет (загрузчик ELF прошивки
  VDAC4 их не поддерживает); `RarThrow` (esp_rar/main/unrar4.cpp) делает `longjmp` к началу разбора;
* в `Unpack::Init` окно выделяется одним куском без `try/catch` и без `FragmentedWindow`; не вышло —
  `RarThrow()`.

Всё, что ядру нужно снаружи (типы, память, ввод-вывод `ComprDataIO`), — в `esp_rar/main/unrar_shim/rar.hpp`.
Разбор архива (заголовки RAR 4.x и 5.0) — свой, в `esp_rar/main/unrar4.cpp`; оттуда же перенесено
декодирование юникодных имён RAR 4.x (`EncodeFileName::Decode`, с тем же абзацем лицензии).

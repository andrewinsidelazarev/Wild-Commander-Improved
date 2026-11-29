/* rar.hpp — то немногое, что ядру распаковки UnRAR (esp/third_party/unrar) нужно снаружи.
 *
 * В самом UnRAR файл rar.hpp подключает всё: архивы, файлы, консоль, шифрование, потоки. Ядру
 * распаковки (Unpack, PPMd, RarVM, чтение битов) из этого нужны только типы, несколько макросов,
 * выделение памяти, обработчик её нехватки и класс ввода-вывода ComprDataIO с двумя функциями:
 * UnpRead (дай сжатые байты) и UnpWrite (вот распакованные). Их даёт этот файл, а делает
 * esp/main/rar.cpp. Сам rar.hpp UnRAR в плагин не перенесён, поэтому `#include "rar.hpp"` в файлах
 * ядра находит этот (каталог unrar_shim стоит в путях поиска).
 *
 * Память: malloc/free в ядре (кучи PPMd) и operator new/delete (окно, таблицы, фильтры) идут в
 * PSRAM ESP через rar_malloc/rar_free (rar.cpp). Нехватка памяти — RarThrow(): longjmp к началу
 * разбора архива (исключений C++ в модуле ESP нет). */
#ifndef _RAR_RARCOMMON_
#define _RAR_RARCOMMON_

#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <new>
#include <vector>

#include "rartypes.hpp"
#include "rardefs.hpp"

#define _forceinline inline
#define TRUE 1
#define FALSE 0
#define VER_PACK5 50U   /* RAR 5.0 (как в headers.hpp UnRAR) */
#define VER_PACK7 70U   /* RAR 7.0 */
/* ALLOW_MISALIGNED не задаётся: Xtensa ESP32-S3 не читает 32 бита с невыровненного адреса. */

#include "rawint.hpp"

extern "C" void *rar_malloc(size_t size);
extern "C" void rar_free(void *pointer);
#define malloc(n) rar_malloc(n)
#define free(p) rar_free(p)

/* Кусок памяти size, только если после него в PSRAM останется запас (unrar4.cpp, RAR_RESERVE): иначе
 * nullptr. Им берёт память модель PPMd (правка suballoc.cpp, tools/import_unrar.py). */
extern "C" void *rar_malloc_reserved(size_t size);

/* Модель PPMd получила меньше памяти, чем просит архив (правка suballoc.cpp). */
extern bool RarPpmReduced;

/* «Дальние ссылки» (unrar4.cpp, раздел «два прохода»), правки ядра — tools/import_unrar.py.
 * RarFarCopy: Unpack::CopyString встретил ссылку дальше окна. Первый проход запоминает, какие байты
 * она берёт (итог false — ядро запишет нули, как обычно); второй отдаёт их из кэша: пишет Length байт
 * в окно, двигает UnpPtr и возвращает true.
 * RarFarFlush: конец сброса окна в выход (UnpWriteBuf*): учесть, сколько прошёл WrPtr, и на втором
 * проходе переписать в кэш нужные байты, пока они ещё в окне. */
bool RarFarCopy(byte *Window,size_t &UnpPtr,size_t WrPtr,size_t WinSize,uint Length,size_t Distance);
void RarFarFlush(const byte *Window,size_t UnpPtr,size_t WrPtr,size_t WinSize);

/* Нехватка памяти или испорченные данные, с которыми ядро дальше не может: longjmp (rar.cpp). */
[[noreturn]] void RarThrow();

/* Обработчик ошибок UnRAR: ядру нужен только MemoryError. Без конструктора — загрузчик ELF
 * прошивки глобальных конструкторов C++ не вызывает. */
struct ErrorHandler
{
  void MemoryError() { RarThrow(); }
};
extern ErrorHandler ErrHandler;

/* Выделение окна: в UnRAR — с «большими страницами» Windows, здесь — просто PSRAM. */
class LargePageAlloc
{
  public:
    void AllowLargePages(bool) {}
    template <class T> T* new_l(size_t Size,bool Clear=false)
    {
      T *Allocated=(T*)rar_malloc(Size*sizeof(T));
      if (Allocated!=nullptr && Clear)
        memset(Allocated,0,Size*sizeof(T));
      return Allocated;
    }
    template <class T> void delete_l(T *Addr) { rar_free(Addr); }
};

/* Ввод-вывод ядра: сжатые данные текущего файла архива и распакованный выход (rar.cpp). */
class ComprDataIO
{
  public:
    int UnpRead(byte *Addr,size_t Count);    /* >0 — прочитано, 0 — данные файла кончились, −1 — обрыв */
    void UnpWrite(byte *Addr,size_t Count);
};

/* CRC32 (полином ZIP) без итоговой инверсии: RarVM узнаёт по ней стандартные фильтры RAR 3.x. */
uint CRC32(uint StartCRC,const void *Addr,size_t Size);

class Unpack;
#include "blake2s.hpp"      /* хэш BLAKE2sp: им RAR 5.0 с ключом -htb проверяет файлы вместо CRC32 */
#include "compress.hpp"
#include "getbits.hpp"
#include "rarvm.hpp"
#include "model.hpp"
#include "unpack.hpp"

#endif

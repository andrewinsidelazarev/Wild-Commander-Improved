/* UNRAR4.ELF — распаковщик RAR на ESP32-S3 платы VDAC4 для плагина Wild Commander UNZIP4.WMF.
 *
 * ЗАЧЕМ. Плагин UNZIP4.WMF умеет ZIP (Deflate считает приложение UNZIP4.ELF) и RAR — его считает это
 * приложение. Модули лежат на карте Evo в /WC/ESP/, как модули музыкального плеера: плагин отвозит на
 * ESP тот, что нужен архиву, и запускает его. Прошивка ESP для этого не меняется.
 *
 * РАЗДЕЛЕНИЕ РАБОТЫ. В ZIP заголовки записей разбирает сам Z80 (UNZIP.WMF так умел и раньше). RAR
 * устроен сложнее (две версии формата, «непрерывные» архивы, служебные блоки), поэтому здесь Z80 —
 * только «подающий»: читает архив с диска подряд и отдаёт его сюда кусками, а ESP разбирает всё сама и
 * сообщает Z80 о каждой записи (имя, размер, CRC32), отдаёт распакованные данные и итог. Решения —
 * писать файл, пропустить, заменить — принимает Z80 (вопросы пользователю, файлы — через WC).
 *
 * ГДЕ ЭТО В СИСТЕМЕ. Z80 ↔ ESP — шина SPI платы VDAC4, кадры [#5A][команда][длина][данные][сумма]
 * (Network/shared/z80/proto.asm проекта VDAC4). Команды #E2…#E4 прошивка отдаёт функции command()
 * этого приложения, ответ — core->reply(). Кадр от Z80 — до 1024 байт; ответ плагину WC с DMA — до
 * ~1 КиБ, но выгоднее ровно 512 байт: один блок DMA (8 байт заголовка кадра и ответа + 504 данных).
 *
 * ПРОТОКОЛ (числа — младший байт первым):
 *   #E2 RBEGIN [порция: 2][возможности: 1] — новый архив: всё прежнее забыть, ждать вход с его начала.
 *                              Порция — сколько распакованных байт класть в один ответ (1…1000, 0 —
 *                              248). Возможности (байта может не быть — плагин до SEEK): бит 0 — плагин
 *                              умеет перематывать вход (событие SEEK). Ответ #F6 [0] — готово, [1] —
 *                              нет памяти, [2] — прежний разбор не успел прерваться (повторить позже).
 *   #E3 RPUMP [вход 0…1024]  — шаг. Вход — следующий кусок архива (как PUMP у UNZIP4.ELF: кусок —
 *                              ровно окно чтения Z80, кадр — целыми блоками DMA); слать его, только если
 *                              прошлый ответ попросил (NEED_INPUT), иначе RPUMP пустой.
 *   #E4 RCTL [упр.]          — то же без входа, но с байтом управления: биты 0–1 — решение о записи,
 *                              о которой ESP только что сообщила (1 — распаковать и отдать, 2 —
 *                              пропустить), бит 2 — «вход кончился» (архив прочитан до конца), бит 3
 *                              — «перемотал»: ответ на SEEK, дальше вход идёт с указанного смещения.
 *                              Отдельной командой, а не байтом в каждом RPUMP: тогда вход был бы
 *                              ≤ 1023 байт и окно Z80 (1024) уходило бы двумя обменами.
 *   Ответ на RPUMP и RCTL — #F7 [флаги][n: 2][n байт]: флаги бит 0 — NEED_INPUT (пришлите ещё вход:
 *                              место есть), биты 4–6 — что в ответе:
 *       0 NONE  — пока ничего (ESP распаковывает или ждёт вход);
 *       1 DATA  — n байт распакованного текущего файла;
 *       2 ENTRY — новая запись: [флаги][размер: 4][CRC32: 4][длина имени: 2][имя]; флаги: 1 каталог,
 *                 2 имя в UTF-8 (иначе как в архиве — DOS CP866), 4 зашифрована, 8 разбита по томам,
 *                 16 не поддерживается (метод, версия, размер ≥ 4 ГБ), 32 ссылка, 64 CRC32 в архиве нет;
 *       3 DONE  — запись кончилась: [CRC32 распакованного: 4][размер: 4][итог]: 0 — данные целы
 *                 (длина совпала), 1 — данных меньше, чем объявлено (обрыв или порча), 2 — окна не
 *                 хватило памяти ESP (данные могут быть неверны: CRC32 скажет), 3 — пропущена без
 *                 распаковки; 4 — не сошёлся хэш BLAKE2sp (RAR 5.0 с ключом -htb, CRC32 там нет);
 *       4 END   — архив кончился;
 *       5 ERROR — [код]: 1 испорченный заголовок, 2 не RAR, 3 архив оборван, 4 нет памяти, 5 версия
 *                 формата не поддерживается (RAR 1.4), 6 заголовки зашифрованы, 7 сбой протокола;
 *       6 SEEK  — [смещение: 4]: подать архив снова с этого байта (раздел «Два прохода»). Z80
 *                 перематывает вход и отвечает RCTL с битом 3; вход, присланный до этого, ESP
 *                 выбрасывает. Только если плагин заявил эту возможность в RBEGIN.
 *   За каждой ENTRY Z80 присылает решение, и за ним всегда идут DATA (если «распаковать») и DONE
 *   (между решением и DATA может прийти SEEK).
 *
 * ДВА ПРОХОДА. Сжатые данные RAR — ссылки «повтори N байт, что были D байт назад»; D бывает до размера
 * словаря архива (у RAR 5.0 по умолчанию 32 МБ), а держать в памяти надо всё окно в D байт. PSRAM у
 * ESP — 8 МБ на всех, окно больше ~6 МБ не помещается. Но ссылок дальше окна в настоящих архивах
 * немного (MP3 7,6 МБ со словарём 8 МБ: 616 ссылок дальше 4 МБ, 3,4 КБ данных). Поэтому файл, которому
 * окна не хватает, распаковывается дважды: первый проход (обзор) ничего не отдаёт, а только запоминает,
 * какие байты берут ссылки дальше окна (разбор потока от самих данных не зависит, так что обзор
 * проходит весь файл и с неверными байтами); затем Z80 перематывает вход к началу данных файла (SEEK),
 * и второй проход по пути переписывает эти байты в маленький «дальний кэш», пока они ещё в окне, а
 * ссылки дальше окна берёт из него. Итог — тот же, что с полным окном; вход файла читается дважды.
 * Непрерывный (solid) архив — один поток на все файлы: обзор идёт от первого файла потока до конца
 * архива, без событий ENTRY, затем SEEK к первому файлу и обычный проход с кэшем.
 *
 * КАК УСТРОЕНО. Распаковывает ядро UnRAR (RARLAB, третья сторона — third_party/unrar, лицензия там же):
 * RAR 1.5, 2.0, 2.9 (RAR 3.x/4.x: LZ, PPMd, фильтры), 5.0 и 7.0. Оно «тянет» вход само (UnpRead) и
 * отдаёт выход (UnpWrite), как программа, читающая файл. А вход приходит от Z80 кусками, когда Z80
 * захочет. Поэтому разбор и распаковка идут в своей задаче (task_fn) на ядре 0: когда входа нет, она
 * засыпает и ждёт его; когда очередь выхода полна — ждёт, пока Z80 заберёт. command() на ядре обмена
 * только кладёт вход в кольцо, забирает готовое и будит задачу. Пока Z80 пишет файл на диск, задача
 * успевает распаковать следующие 64 КиБ.
 */
#include "rar.hpp"
#include <setjmp.h>

extern "C" {
#include "zm_app.h"
}

#define CMD_BEGIN  0xE2u
#define CMD_PUMP   0xE3u
#define CMD_CTRL   0xE4u
#define RESP_BEGIN 0xF6u
#define RESP_PUMP  0xF7u

#define FLAG_NEED_INPUT 1u
enum { KIND_NONE = 0, KIND_DATA = 1, KIND_ENTRY = 2, KIND_DONE = 3, KIND_END = 4, KIND_ERROR = 5, KIND_SEEK = 6 };

#define CAP_SEEK    1u      /* RBEGIN, байт возможностей: плагин умеет SEEK */
#define CTRL_SEEKED 8u      /* RCTL: вход перемотан по SEEK */

/* Флаги записи (ENTRY) */
#define EF_DIR         0x01u
#define EF_UTF8        0x02u
#define EF_ENCRYPTED   0x04u
#define EF_SPLIT       0x08u
#define EF_UNSUPPORTED 0x10u
#define EF_LINK        0x20u
#define EF_NO_CRC      0x40u

/* Итог записи (DONE) */
enum { DONE_OK = 0, DONE_SHORT = 1, DONE_WINDOW = 2, DONE_SKIPPED = 3, DONE_HASH = 4 };

/* Коды ошибок (ERROR); RE_ABORT наружу не уходит: разбор прерван новой командой RBEGIN или stop() */
enum { RE_CORRUPT = 1, RE_NOT_RAR = 2, RE_TRUNCATED = 3, RE_MEMORY = 4, RE_VERSION = 5,
       RE_ENCRYPTED = 6, RE_PROTOCOL = 7, RE_ABORT = 100 };

#define IN_RING    16384u   /* кольцо входа: Z80 подаёт архив на 16 КиБ вперёд */
#define IN_CHUNK   1024u    /* вход в одном RPUMP: кадр от Z80 — до 1024 байт */
#define OUT_RING   65536u   /* очередь распакованного: задача работает впереди Z80 */
#define PIECE_DEF  248u
#define PIECE_MAX  1000u
#define HDR_MAX    8192u    /* заголовок блока RAR длиннее — считаем испорченным */
#define NAME_MAX_OUT 480u   /* имя в ответе ENTRY: кадр ответа ≤ 512 байт */
#define WIN_MAX    (8u << 20)  /* окно больше 8 МиБ (вся PSRAM ESP) и пробовать незачем */
#define WIN_MIN    0x40000u    /* меньше окна ядро UnRAR не берёт (Unpack::Init) */
/* Запас PSRAM: окно и модель PPMd берутся, только если после них останется 1 МиБ — прошивке (сеть,
 * журнал, буферы), фильтрам и таблицам ядра UnRAR, дальнему кэшу. Сколько всего свободно, прошивка
 * приложению не сообщает, поэтому память пробуется: взять кусок с запасом и сразу отдать. */
#define RAR_RESERVE (1u << 20)
#define FAR_RANGES_MAX 8192u        /* обзор: сколько отрезков дальних ссылок помним (по 16 байт) */
#define FAR_CACHE_MAX  (384u << 10) /* дальний кэш больше — двух проходов не будет */
#define CMD_WAIT_MS 8u      /* command() ждёт успехов задачи не дольше: она на ядре обмена с Z80 */
#define TASK_STACK 16384u

static const zm_core_t *core;
static zm_app_t app;

/* ---------- память: PSRAM ESP ---------------------------------------------------------------- */

extern "C" void *rar_malloc(size_t size)
{
    return core->alloc(size ? size : 1, ZM_MEM_PSRAM);
}

extern "C" void rar_free(void *pointer)
{
    if (pointer)
        (core->free)(pointer);   /* в скобках: free — макрос rar.hpp (ядро UnRAR зовёт rar_free) */
}

/* Кусок size, только если после него останется RAR_RESERVE: проба size + запас, отдать, взять size.
 * Прошивка, не найдя PSRAM, пробует внутреннюю память, но куска больше мегабайта там не бывает. */
extern "C" void *rar_malloc_reserved(size_t size)
{
    void *probe = rar_malloc(size + RAR_RESERVE);
    if (!probe)
        return nullptr;
    rar_free(probe);
    return rar_malloc(size);
}

bool RarPpmReduced;   /* модель PPMd меньше, чем просит архив (правка suballoc.cpp) */

[[noreturn]] void RarThrow();

/* operator new/delete — в PSRAM. Нет памяти — RarThrow(): ядро UnRAR (и std::vector в нём) ждёт от
 * new исключения, а не нуля, и записало бы по нулевому указателю. new зовёт только задача разбора. */
static void *new_or_fail(size_t size)
{
    void *p = rar_malloc(size);
    if (!p)
        RarThrow();
    return p;
}
void *operator new(size_t size) { return new_or_fail(size); }
void *operator new[](size_t size) { return new_or_fail(size); }
void operator delete(void *pointer) noexcept { rar_free(pointer); }
void operator delete[](void *pointer) noexcept { rar_free(pointer); }
void operator delete(void *pointer, size_t) noexcept { rar_free(pointer); }
void operator delete[](void *pointer, size_t) noexcept { rar_free(pointer); }

ErrorHandler ErrHandler;

/* ---------- прерывание разбора: longjmp к началу (исключений C++ в модуле нет) ----------------- */

static jmp_buf fail_jump;
static int fail_code;

[[noreturn]] static void rar_fail(int code)
{
    fail_code = code;
    longjmp(fail_jump, 1);
}

[[noreturn]] void RarThrow() { rar_fail(RE_MEMORY); }

#if defined(__GNUC__) && !defined(_MSC_VER)
/* std::vector без исключений зовёт эти функции libstdc++ при переполнении — у нас это нехватка памяти. */
namespace std {
[[noreturn]] void __throw_length_error(const char *) { RarThrow(); }
[[noreturn]] void __throw_bad_alloc() { RarThrow(); }
[[noreturn]] void __throw_bad_array_new_length() { RarThrow(); }
}
#endif

#if defined(__XTENSA__)
/* Перестановка байтов (__builtin_bswap32/64 в rawint.hpp UnRAR): у Xtensa нет такой команды, gcc зовёт
 * эти функции libgcc, а модуль ESP собирается без библиотек (-nostdlib) и прошивка их не даёт. */
extern "C" uint32_t __bswapsi2(uint32_t v)
{
    return v >> 24 | (v >> 8 & 0xFF00u) | (v << 8 & 0xFF0000u) | v << 24;
}
extern "C" uint64_t __bswapdi2(uint64_t v)
{
    return (uint64_t)__bswapsi2((uint32_t)v) << 32 | __bswapsi2((uint32_t)(v >> 32));
}
#endif

/* ---------- CRC32 (полином ZIP) ---------------------------------------------------------------- */

static uint32_t crc_table[256];

static void crc_init()
{
    for (uint32_t i = 0; i < 256; i++) {
        uint32_t c = i;
        for (int k = 0; k < 8; k++)
            c = (c & 1u) ? (c >> 1) ^ 0xEDB88320u : c >> 1;
        crc_table[i] = c;
    }
}

uint CRC32(uint StartCRC, const void *Addr, size_t Size)
{
    const uint8_t *p = (const uint8_t *)Addr;
    uint32_t c = StartCRC;
    while (Size--)
        c = crc_table[(c ^ *p++) & 255u] ^ (c >> 8);
    return c;
}

/* ---------- общее состояние command() и задачи -------------------------------------------------
 * Под замком (mutex): кольцо входа, очередь выхода, событие, решение, флаги. Сигналы (двоичные
 * семафоры): sig_task будит задачу (пришёл вход, забран выход, решение, прерывание), sig_cmd —
 * command() (задача что-то сделала). Ждущий всегда перепроверяет условие: сигнал лишь будит. */

static void *mutex, *sig_task, *sig_cmd;
static uint8_t *in_ring, *out_ring;
static uint32_t in_head, in_count;     /* откуда задача возьмёт вход и сколько его */
static uint32_t out_head, out_count;   /* откуда Z80 возьмёт выход и сколько его */
static volatile int in_eof;            /* Z80: архив прочитан до конца */
static volatile int abort_req;         /* прервать разбор (RBEGIN, stop) */
static volatile int session_go;        /* RBEGIN: начать разбор */
static volatile int task_busy;         /* задача разбирает архив */
static volatile int task_alive;
static int ev_kind;                    /* событие для Z80 (ENTRY/DONE/END/ERROR) или 0 */
static uint8_t ev_data[512];
static uint16_t ev_len;
static int decision;                   /* решение Z80 о последней ENTRY: 1 — распаковать, 2 — пропустить */
static volatile int seek_done;         /* Z80 перемотал вход по SEEK (RCTL, бит 3) */
static bool can_seek;                  /* плагин умеет SEEK (RBEGIN, бит 0 возможностей) */
static uint64_t in_pos;                /* смещение в архиве байта, который задача возьмёт следующим */
static uint32_t piece = PIECE_DEF;
static uint8_t reply_buf[3 + PIECE_MAX];

static inline void lock() { core->mutex_lock(mutex); }
static inline void unlock() { core->mutex_unlock(mutex); }

/* Сторожевой таймер ESP-IDF (5 с, прошивка VDAC4) следит, чтобы на ядре 0 успевала поработать
 * задача простоя (IDLE0); не успела — паника и перезапуск ESP. Задача разбора ждёт (и этим уступает
 * ядро), когда нет входа или полна очередь выхода. Но пропуск файла в непрерывном архиве (данные не
 * отдаются — очередь не наполняется) или очень сжимаемые данные могут считаться секундами без
 * ожидания. Поэтому раз в YIELD_MS работы — пауза 1 мс (тик FreeRTOS прошивки — 1 мс): ~2 % скорости. */
#define YIELD_MS 50u
static uint32_t last_yield;

static void yield_if_long()
{
    const uint32_t now = core->millis();
    if (now - last_yield >= YIELD_MS) {
        core->delay(1);
        last_yield = core->millis();
    }
}

/* Задача ждёт, пока её разбудят. Прерывание — сразу к началу (longjmp). */
static void task_wait()
{
    core->signal_give(sig_cmd);        /* command(), может быть, ждёт перемен — пусть посмотрит */
    core->signal_wait(sig_task, 100);
    last_yield = core->millis();       /* ждала — ядро уступала */
    if (abort_req)
        rar_fail(RE_ABORT);
}

/* Вход: n байт архива. exact — ровно n (иначе обрыв архива — ошибка); иначе — сколько есть, но хотя
 * бы 1, если вход не кончился. Итог — сколько прочитано. */
static size_t in_read(uint8_t *dst, size_t n, bool exact)
{
    size_t got = 0;
    while (got < n) {
        lock();
        size_t k = n - got < in_count ? n - got : in_count;
        size_t first = IN_RING - in_head < k ? IN_RING - in_head : k;
        if (dst) {
            memcpy(dst + got, in_ring + in_head, first);
            memcpy(dst + got + first, in_ring, k - first);
        }
        in_head = (uint32_t)((in_head + k) % IN_RING);
        in_count -= (uint32_t)k;
        const int eof = in_eof;
        unlock();
        got += k;
        in_pos += k;
        if (got == n || (!exact && got))
            break;
        if (eof && !k) {
            if (exact)
                rar_fail(RE_TRUNCATED);
            break;
        }
        task_wait();
    }
    return got;
}

/* Пропустить n байт входа (данные записи, которые не нужны). */
static void in_skip(uint64_t n)
{
    while (n) {
        size_t k = n > 0x10000u ? 0x10000u : (size_t)n;
        size_t got = in_read(nullptr, k, false);
        if (!got)
            rar_fail(RE_TRUNCATED);
        n -= got;
    }
}

/* Выход: в очередь для Z80, ждать места. */
static void out_write(const uint8_t *src, size_t n)
{
    while (n) {
        lock();
        size_t space = OUT_RING - out_count;
        size_t k = n < space ? n : space;
        size_t tail = (out_head + out_count) % OUT_RING;
        size_t first = OUT_RING - tail < k ? OUT_RING - tail : k;
        memcpy(out_ring + tail, src, first);
        memcpy(out_ring, src + first, k - first);
        out_count += (uint32_t)k;
        unlock();
        src += k;
        n -= k;
        if (n)
            task_wait();
        else
            core->signal_give(sig_cmd);
    }
}

/* Событие для Z80 — когда весь выход прежнего файла забран и прежнее событие прочитано. */
static void post_event(int kind, const void *data, size_t length)
{
    for (;;) {
        lock();
        const bool free_slot = out_count == 0 && ev_kind == 0;
        if (free_slot) {
            ev_kind = kind;
            ev_len = (uint16_t)length;
            if (length)
                memcpy(ev_data, data, length);
        }
        unlock();
        if (free_slot)
            break;
        task_wait();
    }
    core->signal_give(sig_cmd);
}

static int wait_decision()
{
    for (;;) {
        lock();
        const int d = decision;
        decision = 0;
        unlock();
        if (d)
            return d;
        task_wait();
    }
}

static void le32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16);
    p[3] = (uint8_t)(v >> 24);
}

/* Попросить Z80 подать архив снова с байта pos (SEEK) и дождаться ответа. Вход в кольце — прежний,
 * его выбрасывает command(), получив «перемотал». Архив FAT32 — меньше 4 ГБ: смещение 32-битное. */
static void seek_input(uint64_t pos)
{
    uint8_t d[4];
    le32(d, (uint32_t)pos);
    lock();
    seek_done = 0;
    unlock();
    post_event(KIND_SEEK, d, sizeof d);
    for (;;) {
        lock();
        const int s = seek_done;
        unlock();
        if (s)
            break;
        task_wait();
    }
    in_pos = pos;
}

/* ---------- ввод-вывод ядра UnRAR ---------------------------------------------------------------- */

static uint64_t pack_left;     /* сколько сжатых байт текущего файла ещё не отдано ядру */
static uint32_t file_crc;      /* CRC32 распакованного (до итоговой инверсии) */
static uint64_t file_total;    /* сколько распаковано */
static uint64_t file_limit;    /* объявленный размер: больше не отдаём */
static bool file_send;         /* отдавать ли распакованное Z80 */
static blake2sp_state *file_blake;   /* хэш BLAKE2sp распакованного (RAR 5.0 -htb) или nullptr */

/* Ядро UnRAR зовёт UnpRead и UnpWrite и в долгих расчётах: PPMd берёт вход ровно (порциями до 32 КиБ),
 * а выход отдаётся не реже, чем окно (≤ 4 МиБ) обойдёт круг, — здесь же и уступка ядра. */
int ComprDataIO::UnpRead(byte *Addr, size_t Count)
{
    yield_if_long();
    if (!pack_left)
        return 0;                          /* сжатые данные файла кончились */
    const size_t want = Count < pack_left ? Count : (size_t)pack_left;
    const size_t got = in_read(Addr, want, false);
    if (!got)
        return -1;                         /* архив оборвался */
    pack_left -= got;
    return (int)got;
}

void ComprDataIO::UnpWrite(byte *Addr, size_t Count)
{
    yield_if_long();
    if (file_total + Count > file_limit)
        Count = (size_t)(file_limit - file_total);
    file_crc = CRC32(file_crc, Addr, Count);
    if (file_blake)
        blake2sp_update(file_blake, Addr, Count);
    file_total += Count;
    if (file_send && Count)
        out_write(Addr, Count);
}

static ComprDataIO io;
static Unpack *unpacker;       /* создаётся при первой сжатой записи; в обычном архиве — заново, когда окну надо вырасти */
static size_t unpacker_window; /* окно, уже выделенное у unpacker: Unpack::Init берёт новое, только если нужно больше */
static size_t solid_window;    /* окно непрерывного (solid) потока: одно на все его файлы */
static bool solid_reduced;     /* окно потока меньше его словаря */
static bool window_reduced;    /* окно меньше, чем нужно файлу: памяти не хватило */
static uint64_t entry_pos;     /* смещение в архиве блока текущей записи (для SEEK обзора solid) */

/* ---------- дальние ссылки: два прохода (см. «ДВА ПРОХОДА» в начале файла) ----------------------
 * Позиции здесь «абсолютные» — сколько байт выдал поток от начала обзора. Ядро UnRAR знает только места
 * в окне (UnpPtr — куда пишет, WrPtr — до куда отдал в выход). Поэтому RarFarFlush в конце каждого
 * сброса окна прибавляет, сколько прошёл WrPtr (far_abs — абсолютная позиция WrPtr), а позиция UnpPtr
 * = far_abs + ещё не отданное (от WrPtr до UnpPtr по кругу). Оба прохода разбирают одни и те же сжатые
 * данные, поэтому позиции у них совпадают байт в байт. */
enum { FAR_OFF = 0, FAR_SURVEY = 1, FAR_SERVE = 2 };

struct FarRange {              /* отрезок, который берут ссылки дальше окна */
    uint64_t start;            /* абсолютная позиция первого байта */
    uint32_t len;
    uint32_t at;               /* где он лежит в дальнем кэше */
};

static int far_mode;
static bool far_solid;         /* обзор непрерывного архива: до конца архива, потом SEEK к far_origin */
static bool far_solid_done;    /* обзор непрерывного архива уже был: второй проход нового не начинает */
static uint64_t far_origin;    /* куда перемотать вход для второго прохода */
static uint64_t far_abs;       /* абсолютная позиция WrPtr */
static size_t far_last_wr;     /* WrPtr при прошлом сбросе */
static uint64_t far_stream_start;   /* начало текущего потока: ссылка раньше — порча архива (нули, как у UnRAR) */
static FarRange *far_ranges;
static uint32_t far_count;
static bool far_overflow;      /* обзор: отрезков больше, чем помещается */
static uint8_t *far_cache;
static uint32_t far_cap_idx;   /* второй проход: какой отрезок сейчас переписывается в кэш */
static uint64_t far_cap_pos;   /* и до какой позиции он переписан (0 — ещё не начат) */
static bool far_miss;          /* второй проход: нужного байта в кэше не нашлось */
static uint32_t far_refs;      /* обзор: сколько было дальних ссылок (для журнала) */

static inline size_t win_dist(size_t from, size_t to, size_t w) { return to >= from ? to - from : to + w - from; }

static void far_reset()
{
    rar_free(far_ranges);
    far_ranges = nullptr;
    rar_free(far_cache);
    far_cache = nullptr;
    far_count = far_refs = 0;
    far_mode = FAR_OFF;
    far_solid = far_overflow = far_miss = false;
}

/* Начать обзор с начала потока (WrPtr ядра станет 0). false — нет памяти даже на список отрезков. */
static bool far_begin_survey(bool solid, uint64_t origin)
{
    far_reset();
    far_ranges = (FarRange *)rar_malloc(FAR_RANGES_MAX * sizeof(FarRange));
    if (!far_ranges)
        return false;
    far_mode = FAR_SURVEY;
    far_solid = solid;
    far_origin = origin;
    far_abs = far_stream_start = 0;
    far_last_wr = 0;
    return true;
}

/* Новый поток внутри обзора или второго прохода (файл без флага solid): ядро сбросит WrPtr в 0. */
static void far_stream_reset()
{
    far_last_wr = 0;
    far_stream_start = far_abs;
}

/* Отрезки — по началу, пересекающиеся и соседние — слить в один. Сортировка Шелла: qsort модулю ESP не
 * дан (сборка без библиотек), а отрезков немного. */
static void far_compact()
{
    for (uint32_t gap = far_count / 2; gap; gap /= 2)
        for (uint32_t i = gap; i < far_count; i++) {
            const FarRange r = far_ranges[i];
            uint32_t j = i;
            for (; j >= gap && far_ranges[j - gap].start > r.start; j -= gap)
                far_ranges[j] = far_ranges[j - gap];
            far_ranges[j] = r;
        }
    uint32_t o = 0;
    for (uint32_t i = 0; i < far_count; i++) {
        const FarRange r = far_ranges[i];
        if (o && r.start <= far_ranges[o - 1].start + far_ranges[o - 1].len) {
            FarRange &p = far_ranges[o - 1];
            const uint64_t end = r.start + r.len > p.start + p.len ? r.start + r.len : p.start + p.len;
            p.len = (uint32_t)(end - p.start);
        } else {
            far_ranges[o++] = r;
        }
    }
    far_count = o;
}

/* Обзор кончился: кэш под все отрезки, второй проход с начала потока. false — кэш не помещается. */
static bool far_begin_serve()
{
    if (far_mode != FAR_SURVEY || far_overflow)
        return false;
    far_compact();
    uint64_t total = 0;
    for (uint32_t i = 0; i < far_count; i++) {
        far_ranges[i].at = (uint32_t)total;
        total += far_ranges[i].len;
    }
    core->log("unrar4: far refs %u, %u ranges, %u bytes", (unsigned)far_refs, (unsigned)far_count, (unsigned)total);
    if (total > FAR_CACHE_MAX)
        return false;
    far_cache = (uint8_t *)rar_malloc(total ? (size_t)total : 1u);
    if (!far_cache)
        return false;
    far_mode = FAR_SERVE;
    far_abs = far_stream_start = 0;
    far_last_wr = 0;
    far_cap_idx = 0;
    far_cap_pos = 0;
    far_miss = false;
    return true;
}

/* Байт позиции p из кэша (если уже переписан), иначе 0 и far_miss. */
static uint8_t far_byte(uint64_t p)
{
    uint32_t lo = 0, hi = far_count;       /* lo — число отрезков с началом ≤ p */
    while (lo < hi) {
        const uint32_t mid = (lo + hi) / 2;
        if (far_ranges[mid].start <= p)
            lo = mid + 1;
        else
            hi = mid;
    }
    if (lo) {
        const uint32_t i = lo - 1;
        const FarRange &r = far_ranges[i];
        const bool captured = i < far_cap_idx || (i == far_cap_idx && p < far_cap_pos);
        if (p < r.start + r.len && captured)
            return far_cache[r.at + (uint32_t)(p - r.start)];
    }
    far_miss = true;
    return 0;
}

bool RarFarCopy(byte *Window, size_t &UnpPtr, size_t WrPtr, size_t WinSize, uint Length, size_t Distance)
{
    if (far_mode == FAR_OFF)
        return false;
    const uint64_t pos = far_abs + win_dist(WrPtr, UnpPtr, WinSize);
    if (Distance > pos || pos - Distance < far_stream_start)
        return false;                      /* до начала потока: порча архива — нули, как у UnRAR */
    const uint64_t src = pos - Distance;
    if (far_mode == FAR_SURVEY) {
        far_refs++;
        if (!far_overflow) {
            if (far_count == FAR_RANGES_MAX) {
                far_compact();             /* почти не сжалось — отрезков слишком много */
                far_overflow = far_count > FAR_RANGES_MAX / 4 * 3;
            }
            if (!far_overflow)
                far_ranges[far_count++] = FarRange{src, Length, 0};
        }
        return false;                      /* обзор: ядро запишет нули — данные первого прохода не нужны */
    }
    for (uint i = 0; i < Length; i++) {
        Window[UnpPtr] = far_byte(src + i);
        if (++UnpPtr >= WinSize)
            UnpPtr = 0;
    }
    return true;
}

void RarFarFlush(const byte *Window, size_t UnpPtr, size_t WrPtr, size_t WinSize)
{
    if (far_mode == FAR_OFF)
        return;
    far_abs += win_dist(far_last_wr, WrPtr, WinSize);
    far_last_wr = WrPtr;
    if (far_mode != FAR_SERVE)
        return;
    /* Окно держит позиции [pos − WinSize, pos): нужные из них переписать в кэш, пока не затёрты. Ядро
     * сбрасывает окно в выход раньше, чем пишет поверх, поэтому каждый нужный байт застаёт в окне хотя
     * бы один сброс. */
    const uint64_t pos = far_abs + win_dist(WrPtr, UnpPtr, WinSize);
    const uint64_t low = pos > WinSize ? pos - WinSize : 0;
    while (far_cap_idx < far_count) {
        const FarRange &r = far_ranges[far_cap_idx];
        if (r.start >= pos)
            break;
        const uint64_t end = r.start + r.len;
        const uint64_t to = end < pos ? end : pos;
        uint64_t from = far_cap_pos > r.start ? far_cap_pos : r.start;
        if (from < low) {                  /* уже затёрт (так быть не должно): данные будут неверны */
            far_miss = true;
            from = low < to ? low : to;
        }
        for (uint64_t p = from; p < to; p++) {
            const size_t d = (size_t)(pos - p);
            far_cache[r.at + (uint32_t)(p - r.start)] = Window[UnpPtr >= d ? UnpPtr - d : UnpPtr + WinSize - d];
        }
        if (to < end) {
            far_cap_pos = to;
            break;
        }
        far_cap_idx++;
        far_cap_pos = 0;
    }
}

/* Распаковщик целиком — прочь (с окном и моделью PPMd). */
static void drop_unpacker()
{
    delete unpacker;
    unpacker = nullptr;
    unpacker_window = 0;
    RarPpmReduced = false;
}

static void free_unpacker()
{
    drop_unpacker();
    solid_window = 0;
    solid_reduced = false;
    delete file_blake;
    file_blake = nullptr;
    far_reset();
    far_solid_done = false;
}

/* Окно для файла со словарём dict. Непрерывный архив — словарь целиком (одно окно на весь поток);
 * обычный — не больше, чем нужно самому файлу (ссылки назад не уходят дальше его начала). Сколько
 * взять, решает проба с запасом RAR_RESERVE. Окно меньше нужного — window_reduced: тогда два прохода
 * (плагин умеет SEEK) или итог «окна не хватило», а верность данных скажет CRC32. */
static size_t choose_window(uint64_t dict, uint64_t size, bool solid_archive, bool pow2)
{
    if (solid_archive && solid_window) {
        window_reduced = solid_reduced;
        return solid_window;
    }
    uint64_t w = dict;
    if (!solid_archive && size < w) {
        uint64_t need = WIN_MIN;
        while (need < size)
            need <<= 1;
        w = need < dict ? need : dict;
    }
    if (w > WIN_MAX)
        w = WIN_MAX;
    if (w < WIN_MIN)
        w = WIN_MIN;
    if (!unpacker || w > unpacker_window) {
        /* Окно надо брать заново: Unpack::Init выбросит прежнее и возьмёт новое. В обычном архиве
         * выбросить его раньше пробы (вместе с распаковщиком: файлы друг от друга не зависят), иначе
         * проба сочла бы его память занятой. Уже выделенное окно не меньше нужного — проба не нужна:
         * Init возьмёт его же (до 1.1 проба шла всегда и требовала вдвое больше памяти). */
        if (unpacker && !solid_archive)
            drop_unpacker();
        for (;;) {
            void *probe = rar_malloc((size_t)w + RAR_RESERVE);
            if (probe) {
                rar_free(probe);
                break;
            }
            if (w <= WIN_MIN)
                rar_fail(RE_MEMORY);
            w = pow2 ? w / 2 : w - w / 4;  /* RAR 1.5–4.x — степень двойки, RAR 5.0 — любое */
            if (w < WIN_MIN)
                w = WIN_MIN;
        }
    }
    /* Меньше нужного: обычному файлу — меньше и его самого, и словаря; потоку — меньше словаря. */
    const uint64_t need = solid_archive ? dict : (size < dict ? size : dict);
    window_reduced = w < need;
    if (solid_archive) {
        solid_window = (size_t)w;
        solid_reduced = window_reduced;
    }
    return (size_t)w;
}

/* ---------- одна запись архива: сообщить Z80, по его решению распаковать -------------------------- */

struct Entry {
    uint8_t flags;           /* EF_* */
    uint64_t pack_size;
    uint64_t unp_size;
    uint32_t crc;
    uint32_t method;         /* 0 — без сжатия */
    uint32_t unp_ver;        /* алгоритм: 15, 20, 26, 29, 50, 70 */
    uint64_t dict;
    bool solid;              /* файл продолжает непрерывный поток */
    bool has_blake;          /* в заголовке — хэш BLAKE2sp (RAR 5.0, ключ -htb) */
    uint8_t blake[32];
    uint8_t name[NAME_MAX_OUT];
    uint16_t name_len;
};

static void post_done(uint8_t status)
{
    uint8_t d[9];
    le32(d, ~file_crc);
    le32(d + 4, (uint32_t)file_total);
    d[8] = status;
    post_event(KIND_DONE, d, sizeof d);
}

/* Сжатые данные файла (pack_left байт) — ядру UnRAR, окно w. */
static void unpack_file(const Entry &e, size_t w, bool first_file, bool solid_archive, bool rar5)
{
    if (!unpacker)
        unpacker = new Unpack(&io);           /* нет памяти — RarThrow внутри new */
    if (!e.solid && far_mode != FAR_OFF)
        far_stream_reset();                   /* файл начинает новый поток: ядро сбросит WrPtr */
    unpacker->Init(w, e.solid);
    if (w > unpacker_window)
        unpacker_window = w;
    unpacker->SetDestSize((int64)e.unp_size);
    if (!rar5 && e.unp_ver <= 15)
        unpacker->DoUnpack(15, !first_file && solid_archive);   /* RAR 1.5: флага solid у файла нет */
    else
        unpacker->DoUnpack(e.unp_ver, e.solid);
    if (pack_left) {                          /* ядро остановилось раньше конца данных */
        in_skip(pack_left);
        pack_left = 0;
    }
}

/* BLAKE2sp — только для отдаваемого файла (пропущенный проверять незачем). Состояние — через new:
 * у него конструктор, а глобальных конструкторов загрузчик ELF не вызывает. */
static void start_blake(const Entry &e)
{
    if (e.has_blake && file_send) {
        file_blake = new blake2sp_state;
        blake2sp_init(file_blake);
    }
}

static void process_entry(Entry &e, bool solid_archive, bool first_file, bool rar5)
{
    const bool bad = (e.flags & (EF_ENCRYPTED | EF_SPLIT | EF_UNSUPPORTED | EF_LINK)) != 0;
    const bool packed = !(e.flags & EF_DIR) && !bad && e.method != 0;
    /* Два прохода — только алгоритмам, чьи ссылки идут через Unpack::CopyString (2.9, 5.0, 7.0; у
     * RAR 1.5 и 2.0 словарь не больше 1 МБ — окно всегда помещается) и только с плагином, умеющим SEEK. */
    const bool far_ok = can_seek && packed &&
                        (e.unp_ver == 29 || e.unp_ver == VER_PACK5 || e.unp_ver == VER_PACK7);
    size_t w = 0;
    if (solid_archive && packed) {
        /* Непрерывный архив: окно — одно на поток, известно до ENTRY. Меньше словаря — обзор потока с
         * этого (первого) файла до конца архива, без ENTRY; потом SEEK сюда и обычный проход с кэшем. */
        w = choose_window(e.dict, e.unp_size, true, !rar5);
        if (far_ok && window_reduced && !e.solid && far_mode == FAR_OFF && !far_solid_done &&
            far_begin_survey(true, entry_pos))
            core->log("unrar4: solid window %u < dict %u: survey", (unsigned)w, (unsigned)e.dict);
    }
    const bool survey = far_mode == FAR_SURVEY && far_solid;

    int d = 2;
    if (!survey) {
        uint8_t rec[11 + NAME_MAX_OUT];
        rec[0] = e.flags;
        le32(rec + 1, (uint32_t)e.unp_size);
        le32(rec + 5, e.crc);
        rec[9] = (uint8_t)e.name_len;
        rec[10] = (uint8_t)(e.name_len >> 8);
        memcpy(rec + 11, e.name, e.name_len);
        post_event(KIND_ENTRY, rec, 11u + e.name_len);
        d = wait_decision();
    }

    file_crc = 0xFFFFFFFFu;
    file_total = 0;
    file_limit = e.unp_size;
    pack_left = e.pack_size;
    if ((e.flags & EF_DIR) || bad || (d != 1 && !solid_archive) || (survey && !packed)) {
        in_skip(pack_left);                  /* данные не нужны: перешагнуть */
        pack_left = 0;
        if (!survey)
            post_done((e.flags & EF_DIR) && !bad ? DONE_OK : DONE_SKIPPED);
        return;
    }
    /* Распаковать: «пропустить» в непрерывном архиве — тоже распаковать, но не отдавать (окну
     * следующих файлов нужны эти данные). */
    file_send = d == 1;
    bool two_pass = false;
    if (e.method == 0) {
        window_reduced = false;
        start_blake(e);
        uint8_t buf[1024];
        while (pack_left) {
            const int n = io.UnpRead(buf, sizeof buf);
            if (n <= 0)
                break;
            io.UnpWrite(buf, (size_t)n);
        }
    } else {
        if (!solid_archive)
            w = choose_window(e.dict, e.unp_size, false, !rar5);
        if (!solid_archive && far_ok && window_reduced && file_send) {
            /* Обычный архив, файлу не хватило окна: обзор его данных, SEEK к их началу, второй проход. */
            const uint64_t data_pos = in_pos;
            if (far_begin_survey(false, data_pos)) {
                two_pass = true;
                core->log("unrar4: window %u < %u: two passes", (unsigned)w, (unsigned)e.unp_size);
                file_send = false;
                unpack_file(e, w, first_file, solid_archive, rar5);
                if (!far_begin_serve())
                    far_reset();             /* кэш не поместился: проход без него, CRC32 скажет */
                seek_input(data_pos);
                file_crc = 0xFFFFFFFFu;
                file_total = 0;
                pack_left = e.pack_size;
                file_send = true;
            }
        }
        start_blake(e);
        unpack_file(e, w, first_file, solid_archive, rar5);
    }
    if (survey)
        return;                              /* обзор непрерывного архива: Z80 ничего не сообщаем */
    uint8_t status = DONE_OK;
    bool hash_bad = false;
    if (file_blake) {
        uint8_t digest[32];
        blake2sp_final(file_blake, digest);
        delete file_blake;
        file_blake = nullptr;
        hash_bad = memcmp(digest, e.blake, sizeof digest) != 0;
    }
    /* Памяти не хватило так, что данные могут быть неверны: окно меньше нужного без кэша дальних
     * ссылок, байта в кэше не нашлось или модель PPMd меньше, чем просит архив. */
    const bool served = far_mode == FAR_SERVE;
    const bool reduced = (e.method != 0) && ((window_reduced && !served) || (served && far_miss) || RarPpmReduced);
    /* Испорчен нехваткой памяти (модель PPMd разошлась и данные кончились раньше, не сошёлся BLAKE2sp):
     * так и сказать — ошибкой «нет памяти», а не «данные архива испорчены». */
    if (reduced && d == 1 && (file_total != e.unp_size || hash_bad))
        rar_fail(RE_MEMORY);
    if (file_total != e.unp_size)
        status = DONE_SHORT;
    else if (hash_bad)
        status = DONE_HASH;
    else if (reduced)
        status = DONE_WINDOW;           /* верность данных скажет CRC32 (Z80 сверяет) */
    if (d != 1)
        status = DONE_SKIPPED;
    if (two_pass)
        far_reset();
    post_done(status);
}

/* ---------- имена ----------------------------------------------------------------------------- */

/* UTF-16 → UTF-8 (символы вне BMP в RAR 4.x не встречаются). */
static uint16_t utf16_to_utf8(const uint16_t *w, size_t n, uint8_t *out, size_t cap)
{
    size_t o = 0;
    for (size_t i = 0; i < n; i++) {
        const uint16_t c = w[i];
        if (c < 0x80) {
            if (o + 1 > cap) break;
            out[o++] = (uint8_t)c;
        } else if (c < 0x800) {
            if (o + 2 > cap) break;
            out[o++] = (uint8_t)(0xC0 | c >> 6);
            out[o++] = (uint8_t)(0x80 | (c & 0x3F));
        } else {
            if (o + 3 > cap) break;
            out[o++] = (uint8_t)(0xE0 | c >> 12);
            out[o++] = (uint8_t)(0x80 | ((c >> 6) & 0x3F));
            out[o++] = (uint8_t)(0x80 | (c & 0x3F));
        }
    }
    return (uint16_t)o;
}

/* Юникодное имя RAR 4.x (флаг LHD_UNICODE): за DOS-именем и нулём — его «разница» с юникодным.
 * Перенос EncodeFileName::Decode из UnRAR (encname.cpp) — на массив вместо std::wstring.
 * UnRAR source code may be used in any software to handle RAR archives without limitations free of
 * charge, but cannot be used to develop RAR (WinRAR) compatible archiver and to re-create RAR
 * compression algorithm, which is proprietary. Distribution of modified UnRAR source code in separate
 * form or as a part of other software is permitted, provided that full text of this paragraph, starting
 * from "UnRAR source code" words, is included in license, or in documentation if license is not
 * available, and in source code comments of resulting package. */
static size_t decode_rar4_unicode(const uint8_t *name, size_t name_size, const uint8_t *enc, size_t enc_size,
                                  uint16_t *w, size_t cap)
{
    size_t enc_pos = 0, dec_pos = 0;
    uint8_t flags = 0;
    uint32_t flag_bits = 0;
    if (enc_size == 0)
        return 0;
    const uint8_t high_byte = enc[enc_pos++];
    while (enc_pos < enc_size && dec_pos < cap) {
        if (flag_bits == 0) {
            flags = enc[enc_pos++];
            flag_bits = 8;
        }
        switch (flags >> 6) {
        case 0:
            if (enc_pos >= enc_size) return dec_pos;
            w[dec_pos++] = enc[enc_pos++];
            break;
        case 1:
            if (enc_pos >= enc_size) return dec_pos;
            w[dec_pos++] = (uint16_t)(enc[enc_pos++] + (high_byte << 8));
            break;
        case 2:
            if (enc_pos + 1 >= enc_size) return dec_pos;
            w[dec_pos++] = (uint16_t)(enc[enc_pos] + (enc[enc_pos + 1] << 8));
            enc_pos += 2;
            break;
        case 3: {
            if (enc_pos >= enc_size) return dec_pos;
            int length = enc[enc_pos++];
            if (length & 0x80) {
                if (enc_pos >= enc_size) return dec_pos;
                const uint8_t correction = enc[enc_pos++];
                for (length = (length & 0x7f) + 2; length > 0 && dec_pos < name_size && dec_pos < cap; length--, dec_pos++)
                    w[dec_pos] = (uint16_t)(((name[dec_pos] + correction) & 0xff) + (high_byte << 8));
            } else {
                for (length += 2; length > 0 && dec_pos < name_size && dec_pos < cap; length--, dec_pos++)
                    w[dec_pos] = name[dec_pos];
            }
            break;
        }
        }
        flags = (uint8_t)(flags << 2);
        flag_bits -= 2;
    }
    return dec_pos;
}

static void set_name(Entry &e, const uint8_t *s, size_t n)
{
    if (n > NAME_MAX_OUT) {
        e.flags |= EF_UNSUPPORTED;           /* такое длинное имя Z80 всё равно не примет */
        n = NAME_MAX_OUT;
    }
    for (size_t i = 0; i < n; i++)
        e.name[i] = s[i] == '\\' ? '/' : s[i];   /* разделитель каталогов — «/», как в ZIP */
    e.name_len = (uint16_t)n;
}

/* ---------- RAR 4.x (и 1.5–3.x): блоки [CRC16][тип][флаги][размер][доп. размер] ------------------- */

static uint16_t rd16(const uint8_t *p) { return (uint16_t)(p[0] | p[1] << 8); }
static uint32_t rd32(const uint8_t *p) { return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }

static uint8_t hdr[HDR_MAX];

/* Конец архива. Шёл обзор непрерывного архива — перемотать вход к первому файлу потока и разбирать
 * архив снова, уже с кэшем дальних ссылок (итог true — продолжать разбор). Иначе — END для Z80. */
static bool archive_end()
{
    if (far_mode == FAR_SURVEY && far_solid) {
        far_solid_done = true;
        const uint64_t origin = far_origin;
        if (!far_begin_serve())
            far_reset();                     /* кэш не поместился: проход без него, CRC32 скажет */
        seek_input(origin);
        return true;
    }
    post_event(KIND_END, nullptr, 0);
    return false;
}

static void run_rar4()
{
    bool solid_archive = false;
    int files = 0;
    for (;;) {
        uint8_t base[7];
        entry_pos = in_pos;
        /* Конец архива без блока ENDARC (так писали RAR до 3.0): вход кончился ровно на границе блока */
        if (in_read(base, 1, false) == 0) {
            if (archive_end())
                continue;
            return;
        }
        in_read(base + 1, 6, true);
        const uint16_t head_crc = rd16(base);
        const uint8_t type = base[2];
        const uint16_t flags = rd16(base + 3);
        const uint16_t size = rd16(base + 5);
        if (size < 7 || size - 7u > HDR_MAX)
            rar_fail(RE_CORRUPT);
        const size_t rest = size - 7u;
        in_read(hdr, rest, true);
        /* CRC16 заголовка = младшие 16 бит CRC32 его байтов от типа до конца. Как в UnRAR: у главного
         * заголовка со старым комментарием (MHD_COMMENT) — только первых 13 байт; файл со старым
         * комментарием (LHD_COMMENT) и прочие старые блоки (AV, SIGN, владельцы Unix) честного CRC не
         * имеют — их не проверяем (данные файлов всё равно проверит CRC32). */
        bool check = type == 0x74 ? !(flags & 0x0008) : type == 0x73 || type == 0x7A || type == 0x7B;
        size_t covered = rest;
        if (type == 0x73 && (flags & 0x0002))
            covered = rest < 6 ? rest : 6;
        uint32_t c = CRC32(0xFFFFFFFFu, base + 2, 5);
        c = CRC32(c, hdr, covered);
        if (check && (uint16_t)~c != head_crc)
            rar_fail(RE_CORRUPT);
        switch (type) {
        case 0x73:                                   /* главный заголовок */
            solid_archive = (flags & 0x0008) != 0;
            if (flags & 0x0080)
                rar_fail(RE_ENCRYPTED);              /* заголовки зашифрованы — имён не прочесть */
            break;
        case 0x74: {                                 /* файл */
            if (rest < 25)
                rar_fail(RE_CORRUPT);
            Entry e{};
            uint64_t pack = rd32(hdr), unp = rd32(hdr + 4);
            const uint8_t host = hdr[8];
            e.crc = rd32(hdr + 9);
            e.unp_ver = hdr[17];
            e.method = hdr[18] >= 0x30 ? hdr[18] - 0x30u : 99u;
            const uint16_t name_size = rd16(hdr + 19);
            const uint32_t attr = rd32(hdr + 21);
            size_t p = 25;
            bool unknown_size = unp == 0xFFFFFFFFu;
            if (flags & 0x0100) {                    /* LHD_LARGE: старшие 32 бита размеров */
                if (rest < p + 8)
                    rar_fail(RE_CORRUPT);
                const uint32_t hp = rd32(hdr + p), hu = rd32(hdr + p + 4);
                unknown_size = unknown_size && hu == 0xFFFFFFFFu;
                pack |= (uint64_t)hp << 32;
                unp |= (uint64_t)hu << 32;
                p += 8;
            }
            if (rest < p + name_size)
                rar_fail(RE_CORRUPT);
            e.pack_size = pack;
            e.unp_size = unp;
            const bool dir = (flags & 0x00E0) == 0x00E0 || (e.unp_ver < 20 && (attr & 0x10));
            if (dir)
                e.flags |= EF_DIR;
            e.dict = dir ? 0 : (uint64_t)0x10000u << ((flags & 0x00E0) >> 5);
            e.solid = (flags & 0x0010) != 0;
            if (flags & 0x0004)
                e.flags |= EF_ENCRYPTED;
            if (flags & 0x0003)
                e.flags |= EF_SPLIT;
            if (host == 3 && (attr & 0xF000) == 0xA000)
                e.flags |= EF_LINK;                  /* символьная ссылка Unix */
            if (e.method > 5 || e.unp_ver < 13 || e.unp_ver > 29 || unknown_size || unp >= 0x100000000ull)
                e.flags |= EF_UNSUPPORTED;
            const uint8_t *nm = hdr + p;
            if (flags & 0x0200) {                    /* LHD_UNICODE: DOS-имя, ноль, разница */
                size_t oem = 0;
                while (oem < name_size && nm[oem])
                    oem++;
                static uint16_t wide[1024];
                size_t wn = 0;
                if (oem + 1 < name_size)
                    wn = decode_rar4_unicode(nm, oem, nm + oem + 1, name_size - oem - 1, wide, 1024);
                if (wn) {
                    uint8_t utf[NAME_MAX_OUT + 4];
                    const uint16_t un = utf16_to_utf8(wide, wn, utf, sizeof utf);
                    set_name(e, utf, un);
                    if (un >= sizeof utf - 3)
                        e.flags |= EF_UNSUPPORTED;
                    e.flags |= EF_UTF8;
                } else {
                    set_name(e, nm, oem);
                }
            } else {
                set_name(e, nm, name_size);
            }
            process_entry(e, solid_archive, files == 0, false);
            files++;
            break;
        }
        case 0x7A: {                                 /* служебный (комментарий, NTFS-поток и т. п.) */
            if (rest < 8)
                rar_fail(RE_CORRUPT);
            uint64_t pack = rd32(hdr);
            if ((flags & 0x0100) && rest >= 33)
                pack |= (uint64_t)rd32(hdr + 25) << 32;
            in_skip(pack);
            break;
        }
        case 0x7B:                                   /* конец архива */
            if (archive_end())
                continue;
            return;
        default:                                     /* прочие блоки: данные — по флагу LONG_BLOCK */
            if (flags & 0x8000) {
                if (rest < 4)
                    rar_fail(RE_CORRUPT);
                in_skip(rd32(hdr));
            }
            break;
        }
    }
}

/* ---------- RAR 5.0: блоки [CRC32][размер заголовка: vint][тип: vint][флаги: vint]… -------------- */

static uint64_t vint(const uint8_t *h, size_t n, size_t &p)
{
    uint64_t v = 0;
    for (int shift = 0; shift < 64; shift += 7) {
        if (p >= n)
            rar_fail(RE_CORRUPT);
        const uint8_t b = h[p++];
        v |= (uint64_t)(b & 0x7F) << shift;
        if (!(b & 0x80))
            return v;
    }
    rar_fail(RE_CORRUPT);
}

static void run_rar5()
{
    bool solid_archive = false;
    int files = 0;
    for (;;) {
        uint8_t crc_bytes[4];
        entry_pos = in_pos;
        if (in_read(crc_bytes, 1, false) == 0) {   /* конец без блока ENDARC */
            if (archive_end())
                continue;
            return;
        }
        in_read(crc_bytes + 1, 3, true);
        uint8_t vb[4];
        int vn = 0;
        uint64_t head_size = 0;
        for (;;) {
            in_read(vb + vn, 1, true);
            head_size |= (uint64_t)(vb[vn] & 0x7F) << (7 * vn);
            if (!(vb[vn++] & 0x80))
                break;
            if (vn == 3)
                rar_fail(RE_CORRUPT);
        }
        if (head_size == 0 || head_size > HDR_MAX)
            rar_fail(RE_CORRUPT);
        const size_t n = (size_t)head_size;
        in_read(hdr, n, true);
        uint32_t c = CRC32(0xFFFFFFFFu, vb, (size_t)vn);
        c = CRC32(c, hdr, n);
        if (~c != rd32(crc_bytes))
            rar_fail(RE_CORRUPT);
        size_t p = 0;
        const uint64_t type = vint(hdr, n, p);
        const uint64_t hflags = vint(hdr, n, p);
        const uint64_t extra_size = (hflags & 0x0001) ? vint(hdr, n, p) : 0;
        const uint64_t data_size = (hflags & 0x0002) ? vint(hdr, n, p) : 0;
        if (extra_size > n)
            rar_fail(RE_CORRUPT);
        switch (type) {
        case 1: {                                    /* главный */
            const uint64_t aflags = vint(hdr, n, p);
            solid_archive = (aflags & 0x0004) != 0;
            in_skip(data_size);
            break;
        }
        case 4:                                      /* заголовки зашифрованы */
            rar_fail(RE_ENCRYPTED);
        case 2: {                                    /* файл */
            Entry e{};
            const uint64_t fflags = vint(hdr, n, p);
            e.unp_size = vint(hdr, n, p);
            vint(hdr, n, p);                         /* атрибуты */
            if (fflags & 0x0002) {                   /* время Unix */
                if (p + 4 > n) rar_fail(RE_CORRUPT);
                p += 4;
            }
            if (fflags & 0x0004) {                   /* CRC32 */
                if (p + 4 > n) rar_fail(RE_CORRUPT);
                e.crc = rd32(hdr + p);
                p += 4;
            } else {
                e.flags |= EF_NO_CRC;
            }
            const uint64_t ci = vint(hdr, n, p);     /* сведения о сжатии */
            vint(hdr, n, p);                         /* ОС */
            const uint64_t name_size = vint(hdr, n, p);
            if (p + name_size > n - extra_size)
                rar_fail(RE_CORRUPT);
            const uint8_t *nm = hdr + p;
            /* Дополнительные записи: шифрование (1), ссылки (5) */
            size_t q = n - (size_t)extra_size;
            while (q < n) {
                const uint64_t rsize = vint(hdr, n, q);
                const size_t rend = q + (size_t)rsize;
                if (rsize == 0 || rend > n)
                    rar_fail(RE_CORRUPT);
                const uint64_t rtype = vint(hdr, n, q);
                if (rtype == 1)
                    e.flags |= EF_ENCRYPTED;
                if (rtype == 2) {                    /* хэш: [тип: 0 — BLAKE2sp][32 байта] */
                    const uint64_t htype = vint(hdr, n, q);
                    if (htype == 0 && q + 32 <= rend) {
                        memcpy(e.blake, hdr + q, 32);
                        e.has_blake = true;
                    }
                }
                if (rtype == 5)
                    e.flags |= EF_LINK;
                q = rend;
            }
            e.pack_size = data_size;
            e.method = (uint32_t)((ci >> 7) & 7);
            const uint32_t ver = (uint32_t)(ci & 0x3F);
            e.solid = (ci & 0x0040) != 0;
            if (fflags & 0x0001)
                e.flags |= EF_DIR;
            if (hflags & (0x0008 | 0x0010))
                e.flags |= EF_SPLIT;
            if ((fflags & 0x0008) || e.unp_size >= 0x100000000ull || ver > 1)
                e.flags |= EF_UNSUPPORTED;
            e.unp_ver = ver == 0 ? VER_PACK5 : VER_PACK7;
            if (!(e.flags & EF_DIR) && ver <= 1) {
                e.dict = (uint64_t)0x20000u << ((ci >> 10) & (ver == 0 ? 0x0F : 0x1F));
                if (ver == 1) {
                    e.dict += e.dict / 32 * ((ci >> 15) & 0x1F);
                    if (ci & 0x00100000)
                        e.unp_ver = VER_PACK5;       /* заголовок RAR7, алгоритм RAR5 */
                }
            }
            set_name(e, nm, (size_t)name_size);
            e.flags |= EF_UTF8;
            process_entry(e, solid_archive, files == 0, true);
            files++;
            break;
        }
        case 5:                                      /* конец архива */
            if (archive_end())
                continue;
            return;
        default:                                     /* служебные и прочие: перешагнуть данные */
            in_skip(data_size);
            break;
        }
    }
}

static void run_archive()
{
    uint8_t sig[8];
    in_read(sig, 4, true);
    if (memcmp(sig, "RE~^", 4) == 0)
        rar_fail(RE_VERSION);                        /* RAR 1.4 */
    in_read(sig + 4, 3, true);
    if (memcmp(sig, "Rar!\x1A\x07", 6) != 0)
        rar_fail(RE_NOT_RAR);
    if (sig[6] == 0) {
        run_rar4();
    } else if (sig[6] == 1) {
        in_read(sig + 7, 1, true);
        if (sig[7] != 0)
            rar_fail(RE_VERSION);
        run_rar5();
    } else {
        rar_fail(RE_VERSION);
    }
}

/* ---------- задача: архив за архивом ------------------------------------------------------------- */

static void task_fn(void *)
{
    for (;;) {
        while (!session_go) {
            if (!task_alive)
                return;
            core->signal_wait(sig_task, 200);
        }
        lock();
        session_go = 0;
        abort_req = 0;
        task_busy = 1;
        unlock();
        in_pos = 0;
        if (setjmp(fail_jump) == 0) {
            run_archive();
        } else if (fail_code != RE_ABORT) {
            /* Ошибка: сообщить Z80 (если не прервали и пока ждём — тоже можно прервать) */
            const uint8_t code = (uint8_t)fail_code;
            if (setjmp(fail_jump) == 0)
                post_event(KIND_ERROR, &code, 1);
        }
        free_unpacker();
        lock();
        task_busy = 0;
        unlock();
        core->signal_give(sig_cmd);
    }
}

/* ---------- команды Z80 ------------------------------------------------------------------------- */

static int cmd_begin(const uint8_t *p, uint16_t n)
{
    uint8_t status = 0;
    /* Прервать прежний разбор и дождаться, пока задача освободится (она проверяет abort_req). */
    lock();
    const int busy = task_busy;
    if (busy)
        abort_req = 1;
    unlock();
    if (busy) {
        const uint32_t t0 = core->millis();
        while (task_busy && core->millis() - t0 < 300) {
            core->signal_give(sig_task);
            core->signal_wait(sig_cmd, 10);
        }
    }
    if (task_busy) {
        status = 2;
    } else {
        lock();
        in_head = in_count = 0;
        out_head = out_count = 0;
        in_eof = 0;
        ev_kind = 0;
        decision = 0;
        abort_req = 0;
        seek_done = 0;
        can_seek = n >= 3 && (p[2] & CAP_SEEK) != 0;   /* плагин до 1.1 байта возможностей не шлёт */
        piece = n >= 2 ? (uint32_t)(p[0] | p[1] << 8) : 0u;
        if (piece == 0 || piece > PIECE_MAX)
            piece = piece ? PIECE_MAX : PIECE_DEF;
        session_go = 1;
        unlock();
        core->signal_give(sig_task);
    }
    return core->reply(RESP_BEGIN, &status, 1);
}

/* RPUMP (вход p/n) и RCTL (управление ctrl, входа нет): общий ответ — см. «ПРОТОКОЛ». */
static int cmd_pump(const uint8_t *p, uint16_t n, uint8_t ctrl)
{
    lock();
    if (ctrl & CTRL_SEEKED) {                /* вход перемотан: присланное до SEEK — прочь */
        in_head = in_count = 0;
        in_eof = 0;
        seek_done = 1;
    }
    if (ctrl & 3)
        decision = ctrl & 3;
    if (ctrl & 4)
        in_eof = 1;
    if (n) {
        if (n > IN_RING - in_count) {        /* вход без просьбы: места нет — сбой протокола */
            unlock();
            const uint8_t r[4] = {(uint8_t)(KIND_ERROR << 4), 1, 0, RE_PROTOCOL};
            return core->reply(RESP_PUMP, r, 4);
        }
        const uint32_t tail = (in_head + in_count) % IN_RING;
        const uint32_t first = IN_RING - tail < n ? IN_RING - tail : n;
        memcpy(in_ring + tail, p, first);
        memcpy(in_ring, p + first, n - first);
        in_count += n;
    }
    unlock();
    core->signal_give(sig_task);

    /* Подождать немного, пока задача даст порцию данных или событие (иначе Z80 зря гоняет обмены). */
    const uint32_t t0 = core->millis();
    for (;;) {
        lock();
        const bool ready = out_count >= piece || ev_kind != 0 || (out_count && !task_busy) ||
                           (!task_busy && !session_go);
        const bool starving = in_count == 0 && !in_eof;   /* задача ждёт вход — ждать нечего */
        unlock();
        if (ready || starving || core->millis() - t0 >= CMD_WAIT_MS)
            break;
        core->signal_wait(sig_cmd, 2);
    }

    uint8_t *const r = reply_buf;
    uint16_t len = 3;
    uint8_t kind = KIND_NONE;
    lock();
    if (out_count) {
        const uint32_t k = out_count < piece ? out_count : piece;
        const uint32_t first = OUT_RING - out_head < k ? OUT_RING - out_head : k;
        memcpy(r + 3, out_ring + out_head, first);
        memcpy(r + 3 + first, out_ring, k - first);
        out_head = (out_head + k) % OUT_RING;
        out_count -= k;
        kind = KIND_DATA;
        len = (uint16_t)(3 + k);
        r[1] = (uint8_t)k;
        r[2] = (uint8_t)(k >> 8);
    } else if (ev_kind) {
        kind = (uint8_t)ev_kind;
        memcpy(r + 3, ev_data, ev_len);
        r[1] = (uint8_t)ev_len;
        r[2] = (uint8_t)(ev_len >> 8);
        len = (uint16_t)(3 + ev_len);
        ev_kind = 0;
    } else {
        r[1] = r[2] = 0;
    }
    const bool need = !in_eof && IN_RING - in_count >= IN_CHUNK;
    unlock();
    r[0] = (uint8_t)((need ? FLAG_NEED_INPUT : 0u) | kind << 4);
    core->signal_give(sig_task);           /* место в очереди выхода, событие прочитано */
    return core->reply(RESP_PUMP, r, len);
}

static int command(uint8_t cmd, const uint8_t *p, uint16_t n)
{
    if (cmd == CMD_BEGIN)
        return cmd_begin(p, n);
    if (cmd == CMD_PUMP)
        return cmd_pump(p, n, 0);
    if (cmd == CMD_CTRL)
        return cmd_pump(nullptr, 0, n ? p[0] : 0);
    return ZM_ERROR;
}

static int start(const zm_core_t *c)
{
    core = c;
    crc_init();
    in_ring = (uint8_t *)core->alloc(IN_RING, ZM_MEM_PSRAM);
    out_ring = (uint8_t *)core->alloc(OUT_RING, ZM_MEM_PSRAM);
    mutex = core->mutex_create();
    sig_task = core->signal_create();
    sig_cmd = core->signal_create();
    if (!in_ring || !out_ring || !mutex || !sig_task || !sig_cmd) {
        core->log("unrar4: no memory");
        return ZM_NO_MEMORY;
    }
    task_alive = 1;
    /* Стек — в PSRAM (задача flash не трогает): внутренней памяти ESP мало, она нужна прошивке. */
    const uint32_t stack = TASK_STACK | (core->abi_minor >= 18 ? ZM_TASK_STACK_PSRAM_FIRST : ZM_TASK_STACK_PSRAM);
    if (core->task_start(task_fn, nullptr, stack, 2, 0) != ZM_OK) {
        core->log("unrar4: no task");
        return ZM_NO_MEMORY;
    }
    return ZM_OK;
}

static void stop(void)
{
    /* Прервать разбор и отпустить задачу; память приложения освободит ядро при выгрузке. */
    abort_req = 1;
    task_alive = 0;
    if (sig_task)
        core->signal_give(sig_task);
    const uint32_t t0 = core->millis();
    while (task_busy && core->millis() - t0 < 300)
        core->signal_wait(sig_cmd, 10);
}

/* Точка входа ELF: загрузчик прошивки зовёт её и получает описание приложения. Сборка модуля
 * переименовывает main в app_main (-Dmain=app_main): extern "C" — чтобы имя не исказилось по правилам C++. */
extern "C" int main(int argc, char **argv);
int main(int argc, char **argv)
{
    if (argc < 3)
        return 0;
    memset(&app, 0, sizeof app);
    app.size = sizeof app;
    app.abi_major = ZM_APP_ABI_MAJOR;
    app.abi_minor = 3;
    app.name = "unrar4";
    app.version = "1.1";
    app.command_first = CMD_BEGIN;
    app.command_last = CMD_CTRL;
    app.start = start;
    app.stop = stop;
    app.command = command;
    *(const zm_app_t **)argv[2] = &app;
    return ZM_APP_ABI_MAJOR;
}

/* UNZIP4.ELF — распаковщик Deflate на ESP32-S3 платы VDAC4 для плагина Wild Commander UNZIP4.WMF.
 *
 * ЗАЧЕМ. Плагин UNZIP.WMF распаковывает ZIP целиком на Z80: на 14 МГц это ~490 тактов процессора на
 * байт текста. UNZIP4.WMF оставляет на Z80 только то, что без него не сделать, — разбор архива,
 * каталоги, вопросы о замене и запись файлов через Wild Commander, — а сам Deflate и CRC32 считает
 * здесь, на ESP32-S3 (240 МГц). Прошивка ESP для этого не меняется: это обычное приложение ESP (ELF,
 * zm_app.h), его привозит и запускает сам плагин.
 *
 * ГДЕ ЭТО В СИСТЕМЕ. Z80 ↔ ESP — шина SPI платы VDAC4, пакеты [#5A][команда][длина][данные][сумма]
 * (Network/shared/z80/proto.asm в проекте VDAC4). Команды с кодом из нашего диапазона (#E0, #E1)
 * прошивка отдаёт функции command() этого приложения, ответ — core->reply(). Длина кадра от Z80 к
 * ESP — до 1024 байт. Обратно: программе без DMA (ключ ZIFI_SPI без ZIFI_SPI_DMA) — не длиннее 256
 * байт, иначе на плате кадр теряется целиком; плагин WC с DMA принимает и ~1 КиБ (так плеер MP3
 * получает куски обложки по 512 байт), и тогда данные идут блоками DMA по 512 байт мимо процессора
 * Z80, а не обменами по 54 байта. Поэтому сжатые данные идут сюда кусками до 1 КиБ, а длину порции
 * распакованного назад Z80 называет сам в BEGIN (по умолчанию 248, не больше 1000).
 *
 * ПРОТОКОЛ (все числа — младший байт первым):
 *   #E0 BEGIN [флаги][порция: 2] — новый поток Deflate (одна запись ZIP). Флаг 1 — «вхолостую»:
 *                             данные не отдавать, только найти конец потока и посчитать размер и
 *                             CRC32 (запись, которую пользователь пропускает, а её длина заранее не
 *                             известна). Порция — сколько байт данных класть в один ответ PUMP (1…1000;
 *                             нет поля или 0 — 248). Ответ #F4 [0] — готов, [1] — нет памяти.
 *   #E1 PUMP [вход 0…1024]  — шаг распаковки. Вход можно присылать, только когда прошлый ответ
 *                             попросил его (флаг NEED_INPUT); иначе — пустой PUMP, просто забрать
 *                             готовое. Ответ #F5:
 *                               [флаги][n: 2][n байт распакованных данных], n ≤ порции;
 *                             когда поток кончился и всё отдано — флаг DONE и
 *                               [флаги][0: 2][CRC32: 4][размер: 4][неиспользованный хвост входа: 2]
 *                             — хвост: столько последних байт последнего куска входа уже не Deflate
 *                             (за потоком в ZIP идёт data descriptor или следующая запись). При
 *                             ошибке — флаг ERROR и [флаги][код].
 *   Флаги ответа: 1 NEED_INPUT — пришлите следующий кусок входа; 2 DONE; 4 ERROR.
 *
 * КАК УСТРОЕНА РАСПАКОВКА. tinfl из miniz (третья сторона, лицензия MIT, third_party/miniz): ему
 * дают кольцо истории ровно 32 КиБ — Deflate ссылается назад не дальше 32 КиБ, — и он пишет в
 * кольцо до его конца. Готовые байты переносятся из кольца в очередь отдачи (fifo, 64 КиБ): из неё
 * Z80 и забирает порции. tinfl зовётся, только когда в очереди меньше FIFO_LOW байт, — так
 * распаковка не убегает вперёд, а один вызов даёт не больше 32 КиБ: ответ прошивке готовится за
 * миллисекунды (command() должна отвечать сразу, она работает на ядре обмена с Z80).
 */
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include "zm_app.h"

/* miniz: только tinfl — распаковка; остальное выключено (как в прошивке BL616, ft_inflate.c).
 * Файл подключается целиком в этот: так его функции не видны снаружи модуля как отдельный объект. */
#define MINIZ_NO_STDIO
#define MINIZ_NO_TIME
#define MINIZ_NO_ARCHIVE_APIS
#define MINIZ_NO_ARCHIVE_WRITING_APIS
#define MINIZ_NO_ZLIB_APIS
#define MINIZ_NO_ZLIB_COMPATIBLE_NAMES
#define MINIZ_NO_DEFLATE_APIS
#define MINIZ_NO_MALLOC
/* Две готовые обёртки miniz (tinfl_decompress_mem_to_mem/_callback) держат состояние tinfl на стеке
 * (8 КиБ) — проверка -Wframe-larger-than на них ругается. Приложение их не зовёт, компоновщик их
 * выбрасывает (--gc-sections); проверка отключена только на время подключения miniz. */
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wframe-larger-than="
#include "../third_party/miniz/miniz_tinfl.c"
#pragma GCC diagnostic pop

#define CMD_BEGIN   0xE0u
#define CMD_PUMP    0xE1u
/* Ответы: #F0 занят прошивкой (kReady), свободны #F1…#FD — берём #F4 и #F5 */
#define RESP_BEGIN  0xF4u
#define RESP_PUMP   0xF5u

#define FLAG_NEED_INPUT 1u
#define FLAG_DONE       2u
#define FLAG_ERROR      4u

#define ERR_DEFLATE  1u   /* поток испорчен (tinfl сообщил ошибку) */
#define ERR_PROTOCOL 2u   /* вход прислан, когда его не просили, или PUMP без BEGIN */
#define ERR_MEMORY   3u   /* не хватило памяти при старте */

#define IN_MAX      1024u                  /* кусок входа: больше кадр от Z80 не бывает */
#define RING_SIZE   TINFL_LZ_DICT_SIZE     /* кольцо истории tinfl: 32 КиБ, степень двойки */
/* Очередь распакованного для Z80. tinfl с кольцом требует, чтобы место под запись шло ровно до конца
 * кольца (начало + размер — степень двойки, иначе TINFL_STATUS_BAD_PARAM): урезать его по свободному
 * в очереди нельзя. Поэтому очередь — 64 КиБ, а tinfl зовётся, только когда в ней меньше FIFO_LOW
 * байт: тогда до конца кольца (≤ 32 КиБ) в ней всегда есть место. */
#define FIFO_SIZE   65536u
#define FIFO_LOW    2048u                  /* меньше этого в очереди — распаковать ещё */
_Static_assert(FIFO_SIZE - FIFO_LOW >= RING_SIZE, "очередь должна вмещать запись tinfl до конца кольца");
#define PIECE_DEF   248u                   /* данных в одном ответе: кадр не длиннее 256 байт */
#define PIECE_MAX   1000u                  /* ответ ≤ 1006 байт: в кадр до 1024 с запасом */
#define DISCARD_BUDGET (256u * 1024u)      /* «вхолостую» за один PUMP — не больше (время ответа) */

static const zm_core_t *core;
static zm_app_t app;

/* Память — в PSRAM (её 8 МБ; внутренней мало и она нужна прошивке). */
static tinfl_decompressor *dec;   /* состояние tinfl: таблицы Хаффмана, биты, ~11 КиБ */
static uint8_t *ring;             /* кольцо истории, RING_SIZE */
static uint8_t *fifo;             /* очередь отдачи, FIFO_SIZE */
static uint8_t *in_buf;           /* последний кусок входа, IN_MAX */
static uint32_t crc_table[256];   /* таблица CRC32 (полином ZIP), строится в start() */

enum { ST_IDLE, ST_RUN, ST_DONE, ST_ERROR };
static int state = ST_IDLE;
static int discard;               /* 1 — «вхолостую»: данные не отдавать */
static uint32_t ring_pos;         /* куда tinfl пишет дальше в кольце */
static uint32_t fifo_head;        /* откуда Z80 берёт следующую порцию */
static uint32_t fifo_count;       /* сколько байт ждёт в очереди */
static uint32_t in_len, in_pos;   /* кусок входа и сколько из него уже взял tinfl */
/* 1 — tinfl сказал «нужен ещё вход» (NEEDS_MORE_INPUT): только тогда просим у Z80 следующий кусок.
 * Не «кусок взят целиком»: tinfl мог забрать последние байты потока в свой запас битов и ещё не
 * отдать всё распакованное — а в ZIP с известным размером записи Z80 за её конец не читает, и
 * лишняя просьба обернулась бы ложной ошибкой «поток оборвался». */
static int want_input;
static uint32_t crc;              /* CRC32 до финальной инверсии */
static uint32_t total;            /* сколько байт распаковано */
static uint8_t error_code;
static uint32_t piece = PIECE_DEF;  /* порция данных в ответе (BEGIN) */
static uint8_t reply_buf[4 + PIECE_MAX];   /* ответ PUMP: не на стеке задачи обмена (её стек мал) */

/* CRC32 ZIP (тот же, что в заголовке записи): отражённый полином #EDB88320, начальное и финальное
 * значения — инверсия. Таблица — 256 готовых ответов для каждого байта. */
static void crc_init(void)
{
    for (uint32_t i = 0; i < 256; i++) {
        uint32_t c = i;
        for (int k = 0; k < 8; k++)
            c = (c & 1u) ? (c >> 1) ^ 0xEDB88320u : c >> 1;
        crc_table[i] = c;
    }
}

static void crc_update(const uint8_t *p, uint32_t n)
{
    uint32_t c = crc;
    while (n--)
        c = crc_table[(c ^ *p++) & 255u] ^ (c >> 8);
    crc = c;
}

/* Только что распакованные байты кольца [from, from + n) — в CRC, в счётчик и (если данные
 * отдаются) в очередь. n не переходит конец кольца: tinfl пишет только до него. */
static void take_output(uint32_t from, uint32_t n)
{
    crc_update(ring + from, n);
    total += n;
    if (discard)
        return;
    uint32_t tail = (fifo_head + fifo_count) % FIFO_SIZE;
    uint32_t first = FIFO_SIZE - tail < n ? FIFO_SIZE - tail : n;
    memcpy(fifo + tail, ring + from, first);
    memcpy(fifo, ring + from + first, n - first);
    fifo_count += n;
}

/* Распаковать сколько можно сейчас. Останавливается, когда: поток кончился (ST_DONE), испорчен
 * (ST_ERROR), кончился кусок входа (tinfl просит ещё), очередь набрана (не «вхолостую») или
 * исчерпан бюджет «вхолостую» за этот PUMP. */
static void run_inflate(void)
{
    uint32_t budget = DISCARD_BUDGET;
    while (state == ST_RUN) {
        if (!discard && fifo_count >= FIFO_LOW)
            return;
        /* Сколько tinfl может записать: ровно до конца кольца (см. FIFO_SIZE) */
        size_t out_size = RING_SIZE - ring_pos;
        size_t in_size = in_len - in_pos;
        const uint32_t from = ring_pos;
        /* HAS_MORE_INPUT: конца входа ESP не знает — его знает Z80; кончился кусок — tinfl
           отвечает NEEDS_MORE_INPUT, и мы просим следующий. */
        const tinfl_status st = tinfl_decompress(dec, in_buf + in_pos, &in_size, ring, ring + ring_pos, &out_size,
                                                 TINFL_FLAG_HAS_MORE_INPUT);
        in_pos += (uint32_t)in_size;
        if (out_size) {
            take_output(from, (uint32_t)out_size);
            ring_pos = (ring_pos + (uint32_t)out_size) & (RING_SIZE - 1u);
        }
        if (st == TINFL_STATUS_DONE) {
            state = ST_DONE;
            return;
        }
        if (st < 0) {
            state = ST_ERROR;
            error_code = ERR_DEFLATE;
            return;
        }
        if (st == TINFL_STATUS_NEEDS_MORE_INPUT) {
            want_input = 1;                 /* ждём следующий кусок от Z80 */
            return;
        }
        if (discard) {
            if (budget <= out_size)
                return;                     /* ответить сейчас; Z80 пришлёт пустой PUMP */
            budget -= (uint32_t)out_size;
        }
    }
}

static int reply_error(void)
{
    const uint8_t r[2] = {FLAG_ERROR, error_code};
    return core->reply(RESP_PUMP, r, sizeof r);
}

static int begin(const uint8_t *p, uint16_t n)
{
    uint8_t ok = 0;
    if (!dec || !ring || !fifo || !in_buf) {
        ok = 1;
    } else {
        tinfl_init(dec);
        discard = n >= 1 && (p[0] & 1u);
        piece = n >= 3 ? (uint32_t)(p[1] | p[2] << 8) : 0u;
        if (piece == 0 || piece > PIECE_MAX)
            piece = piece ? PIECE_MAX : PIECE_DEF;
        ring_pos = fifo_head = fifo_count = in_len = in_pos = 0;
        want_input = 1;                     /* первый PUMP приходит сразу с входом */
        crc = 0xFFFFFFFFu;
        total = 0;
        error_code = 0;
        state = ST_RUN;
    }
    return core->reply(RESP_BEGIN, &ok, 1);
}

static int pump(const uint8_t *p, uint16_t n)
{
    if (state == ST_IDLE) {
        state = ST_ERROR;
        error_code = ERR_PROTOCOL;
    }
    if (n) {
        /* вход — только когда просили (флаг NEED_INPUT) и пока поток не кончился */
        if (state != ST_RUN || !want_input || n > IN_MAX) {
            state = ST_ERROR;
            error_code = ERR_PROTOCOL;
        } else {
            memcpy(in_buf, p, n);
            in_len = n;
            in_pos = 0;
            want_input = 0;
        }
    }
    if (state == ST_ERROR)
        return reply_error();
    run_inflate();
    if (state == ST_ERROR)
        return reply_error();

    uint8_t *const r = reply_buf;
    if (fifo_count) {
        const uint32_t k = fifo_count < piece ? fifo_count : piece;
        const uint32_t first = FIFO_SIZE - fifo_head < k ? FIFO_SIZE - fifo_head : k;
        memcpy(r + 3, fifo + fifo_head, first);
        memcpy(r + 3 + first, fifo, k - first);
        fifo_head = (fifo_head + k) % FIFO_SIZE;
        fifo_count -= k;
        /* NEED_INPUT — уже сейчас, если tinfl просит вход: Z80 пришлёт кусок со следующим PUMP */
        r[0] = state == ST_RUN && want_input ? FLAG_NEED_INPUT : 0u;
        r[1] = (uint8_t)k;
        r[2] = (uint8_t)(k >> 8);
        return core->reply(RESP_PUMP, r, (uint16_t)(3 + k));
    }
    if (state == ST_DONE) {
        /* всё отдано: итог потока */
        const uint32_t c = ~crc, left = in_len - in_pos;
        r[0] = FLAG_DONE;
        r[1] = r[2] = 0;
        r[3] = (uint8_t)c; r[4] = (uint8_t)(c >> 8); r[5] = (uint8_t)(c >> 16); r[6] = (uint8_t)(c >> 24);
        r[7] = (uint8_t)total; r[8] = (uint8_t)(total >> 8); r[9] = (uint8_t)(total >> 16); r[10] = (uint8_t)(total >> 24);
        r[11] = (uint8_t)left; r[12] = (uint8_t)(left >> 8);
        state = ST_IDLE;
        return core->reply(RESP_PUMP, r, 13);
    }
    r[0] = want_input ? FLAG_NEED_INPUT : 0u;   /* 0 — «вхолостую» не успели: спросите ещё */
    r[1] = r[2] = 0;
    return core->reply(RESP_PUMP, r, 3);
}

static int command(uint8_t cmd, const uint8_t *p, uint16_t n)
{
    if (cmd == CMD_BEGIN)
        return begin(p, n);
    if (cmd == CMD_PUMP)
        return pump(p, n);
    return ZM_ERROR;
}

static int start(const zm_core_t *c)
{
    core = c;
    crc_init();
    dec = core->alloc(sizeof *dec, ZM_MEM_PSRAM);
    ring = core->alloc(RING_SIZE, ZM_MEM_PSRAM);
    fifo = core->alloc(FIFO_SIZE, ZM_MEM_PSRAM);
    in_buf = core->alloc(IN_MAX, ZM_MEM_PSRAM);
    state = ST_IDLE;
    if (!dec || !ring || !fifo || !in_buf) {
        core->log("unzip4: no memory");
        return ZM_NO_MEMORY;
    }
    return ZM_OK;
}

static void stop(void)
{
    /* память приложения освободит ядро при выгрузке */
    state = ST_IDLE;
}

/* Точка входа ELF: загрузчик прошивки зовёт её и получает описание приложения. */
int main(int argc, char **argv)
{
    if (argc < 3)
        return 0;
    memset(&app, 0, sizeof app);
    app.size = sizeof app;
    app.abi_major = ZM_APP_ABI_MAJOR;
    app.abi_minor = 3;
    app.name = "unzip4";
    app.version = "1.0";
    app.command_first = CMD_BEGIN;
    app.command_last = CMD_PUMP;
    app.start = start;
    app.stop = stop;
    app.command = command;
    *(const zm_app_t **)argv[2] = &app;
    return ZM_APP_ABI_MAJOR;
}

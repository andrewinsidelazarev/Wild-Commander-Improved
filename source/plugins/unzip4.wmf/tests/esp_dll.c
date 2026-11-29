/* Приложение ESP (esp/main/app.c) как библиотека DLL для сквозного теста плагина
 * (tests/test_plugin_z80.py): Z80 исполняет настоящий код UNZIP4.WMF в эмуляторе, его кадры через
 * модель шины SPI доходят до «прошивки» на Python, а она отдаёт команды #E0/#E1 сюда — тому же
 * исходнику app.c, что работает на плате. Так проверяется весь путь: разбор ZIP на Z80, обмен по
 * SPI, распаковка на ESP, запись файлов через WC.
 *
 * Что изображает этот файл вместо прошивки ESP:
 *   u4_load    — загрузчик ELF: зовёт main() приложения и получает его описание (zm_app_t);
 *   u4_start   — APP_START: start() с ядром-заглушкой (память — calloc, ответ — в буфер);
 *   u4_command — кадр от Z80 с кодом из диапазона приложения: command(), ответ — наружу;
 *   u4_stop    — APP_STOP: stop() и освобождение памяти приложения (как при выгрузке ELF). */
#define main unzip4_main
#include "../esp/main/app.c"
#undef main

#include <stdlib.h>

#define EXPORT __declspec(dllexport)

static const zm_app_t *app_desc;    /* описание, которое main() отдала «загрузчику» */
static zm_core_t core_stub;         /* ядро-заглушка: только то, что зовёт app.c */
static uint8_t last_code;           /* последний ответ приложения */
static uint8_t last_data[1100];
static uint16_t last_len;
static int replies;                 /* сколько раз command() позвала reply() */
static void *allocs[16];            /* память приложения: освобождается в u4_stop */
static int alloc_count;

static int stub_reply(uint8_t response, const void *data, uint16_t length)
{
    last_code = response;
    last_len = length < sizeof last_data ? length : (uint16_t)sizeof last_data;
    memcpy(last_data, data, last_len);
    replies++;
    return ZM_OK;
}

static void *stub_alloc(size_t size, uint32_t caps)
{
    (void)caps;
    if (alloc_count == (int)(sizeof allocs / sizeof allocs[0]))
        return NULL;
    void *p = calloc(1, size);
    if (p)
        allocs[alloc_count++] = p;
    return p;
}

static void stub_log(const char *format, ...)
{
    (void)format;
}

/* Загрузчик ELF: main(argc, argv), argv[2] — куда положить указатель на описание. Итог — номер ABI. */
EXPORT int u4_load(void)
{
    const zm_app_t *desc = NULL;
    char empty[1] = {0};
    char *argv[3] = {empty, empty, (char *)&desc};
    const int abi = unzip4_main(3, argv);
    app_desc = desc;
    return desc ? abi : -1;
}

EXPORT int u4_command_first(void) { return app_desc ? app_desc->command_first : -1; }
EXPORT int u4_command_last(void) { return app_desc ? app_desc->command_last : -1; }

EXPORT int u4_start(void)
{
    memset(&core_stub, 0, sizeof core_stub);
    core_stub.size = sizeof core_stub;
    core_stub.alloc = stub_alloc;
    core_stub.reply = stub_reply;
    core_stub.log = stub_log;
    return app_desc->start(&core_stub);
}

/* Один кадр приложению. Итог — то, что вернула command(); ответ — в *code, out[0..*len). Если
 * command() ответила не ровно один раз — итог −100 − число ответов (прошивка ждёт ровно один). */
EXPORT int u4_command(uint8_t cmd, const uint8_t *data, uint16_t length, uint8_t *code, uint8_t *out,
                      uint16_t *out_len)
{
    replies = 0;
    const int rc = app_desc->command(cmd, data, length);
    *code = last_code;
    *out_len = last_len;
    memcpy(out, last_data, last_len);
    return replies == 1 ? rc : -100 - replies;
}

EXPORT void u4_stop(void)
{
    if (app_desc && app_desc->stop)
        app_desc->stop();
    while (alloc_count)
        free(allocs[--alloc_count]);
}

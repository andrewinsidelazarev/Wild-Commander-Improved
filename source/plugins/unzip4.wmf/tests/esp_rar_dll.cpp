/* Приложение ESP UNRAR4.ELF (esp_rar/main/unrar4.cpp) как библиотека DLL для тестов на ПК:
 * tests/test_unrar_app.py (архивы Rar.exe напрямую) и tests/test_plugin_z80.py (сквозной тест: Z80 +
 * шина SPI + это приложение). Тот же исходник, что работает на плате; вместо ядра прошивки —
 * заглушки, а задача FreeRTOS, мьютекс и двоичные семафоры — потоки и объекты Windows.
 *
 *   u_load    — загрузчик ELF: main() приложения отдаёт описание (zm_app_t);
 *   u_start   — APP_START: start() (поднимает задачу разбора);
 *   u_command — кадр от Z80: command(), ответ — наружу;
 *   u_stop    — APP_STOP: stop(), ожидание конца задачи. */
#define main unrar4_main
#include "../esp_rar/main/unrar4.cpp"
#undef main
#undef malloc   /* rar.hpp направил malloc/free ядра UnRAR в PSRAM; заглушкам нужны настоящие */
#undef free

#include <windows.h>
#include <stdarg.h>
#include <stdio.h>

#define EXPORT extern "C" __declspec(dllexport)

static const zm_app_t *app_desc;
static zm_core_t core_stub;
static uint8_t last_code;
static uint8_t last_data[1100];
static uint16_t last_len;
static int replies;
static volatile LONG tasks_running;
static size_t mem_now, mem_peak;   /* выделено приложением: для проверки пределов PSRAM */
static size_t mem_limit = (size_t)-1;
static CRITICAL_SECTION mem_lock;
static bool mem_lock_ready;

static int stub_reply(uint8_t response, const void *data, uint16_t length)
{
    last_code = response;
    last_len = length < sizeof last_data ? length : (uint16_t)sizeof last_data;
    memcpy(last_data, data, last_len);
    replies++;
    return ZM_OK;
}

/* Память: перед блоком — заголовок (размер и связи списка); предел mem_limit изображает PSRAM. Все
 * блоки приложения в одном списке: при остановке (u_stop) стенд освобождает их, как ядро прошивки
 * освобождает память приложения при выгрузке. */
struct Block { Block *prev, *next; size_t size; size_t pad; };
static Block blocks = {&blocks, &blocks, 0, 0};

static void *stub_alloc(size_t size, uint32_t)
{
    EnterCriticalSection(&mem_lock);
    void *p = nullptr;
    if (mem_now + size <= mem_limit) {
        Block *b = (Block *)calloc(1, size + sizeof(Block));
        if (b) {
            b->size = size;
            b->next = blocks.next;
            b->prev = &blocks;
            blocks.next->prev = b;
            blocks.next = b;
            mem_now += size;
            if (mem_now > mem_peak)
                mem_peak = mem_now;
            p = b + 1;
        }
    }
    LeaveCriticalSection(&mem_lock);
    return p;
}

static void stub_free(void *p)
{
    if (!p)
        return;
    Block *b = (Block *)p - 1;
    EnterCriticalSection(&mem_lock);
    b->prev->next = b->next;
    b->next->prev = b->prev;
    mem_now -= b->size;
    LeaveCriticalSection(&mem_lock);
    ::free(b);
}

static void free_all_blocks()
{
    EnterCriticalSection(&mem_lock);
    while (blocks.next != &blocks) {
        Block *b = blocks.next;
        blocks.next = b->next;
        ::free(b);
    }
    blocks.prev = &blocks;
    mem_now = 0;
    LeaveCriticalSection(&mem_lock);
}

static void stub_log(const char *format, ...)
{
    (void)format;
}

static uint32_t stub_millis(void) { return GetTickCount(); }
static void stub_delay(uint32_t ms) { Sleep(ms); }

static void *stub_mutex_create(void)
{
    CRITICAL_SECTION *cs = (CRITICAL_SECTION *)::calloc(1, sizeof(CRITICAL_SECTION));
    InitializeCriticalSection(cs);
    return cs;
}
static void stub_mutex_lock(void *m) { EnterCriticalSection((CRITICAL_SECTION *)m); }
static void stub_mutex_unlock(void *m) { LeaveCriticalSection((CRITICAL_SECTION *)m); }

/* Двоичный семафор FreeRTOS: «дать» дважды — то же, что один раз. */
static void *stub_signal_create(void) { return CreateSemaphoreA(nullptr, 0, 1, nullptr); }
static void stub_signal_give(void *s) { ReleaseSemaphore((HANDLE)s, 1, nullptr); }
static int stub_signal_wait(void *s, uint32_t ms)
{
    return WaitForSingleObject((HANDLE)s, ms) == WAIT_OBJECT_0 ? ZM_OK : ZM_TIMEOUT;
}

struct TaskStart { zm_task_fn fn; void *arg; };
static DWORD WINAPI task_thread(LPVOID p)
{
    TaskStart t = *(TaskStart *)p;
    ::free(p);
    t.fn(t.arg);
    InterlockedDecrement(&tasks_running);
    return 0;
}
static int stub_task_start(zm_task_fn fn, void *arg, uint32_t stack_bytes, uint8_t, int8_t)
{
    TaskStart *t = (TaskStart *)::malloc(sizeof *t);
    t->fn = fn;
    t->arg = arg;
    InterlockedIncrement(&tasks_running);
    HANDLE h = CreateThread(nullptr, (stack_bytes & 0x3FFFFFFFu) * 4, task_thread, t, 0, nullptr);
    if (!h) {
        InterlockedDecrement(&tasks_running);
        return ZM_ERROR;
    }
    CloseHandle(h);
    return ZM_OK;
}

EXPORT int u_load(void)
{
    if (!mem_lock_ready) {
        InitializeCriticalSection(&mem_lock);
        mem_lock_ready = true;
    }
    const zm_app_t *desc = nullptr;
    char empty[1] = {0};
    char *argv[3] = {empty, empty, (char *)&desc};
    const int abi = unrar4_main(3, argv);
    app_desc = desc;
    return desc ? abi : -1;
}

EXPORT int u_command_first(void) { return app_desc ? app_desc->command_first : -1; }
EXPORT int u_command_last(void) { return app_desc ? app_desc->command_last : -1; }
EXPORT void u_set_mem_limit(uint32_t limit) { mem_limit = limit ? limit : (size_t)-1; }
EXPORT uint32_t u_mem_peak(void) { return (uint32_t)mem_peak; }
EXPORT uint32_t u_mem_now(void) { return (uint32_t)mem_now; }

EXPORT int u_start(void)
{
    memset(&core_stub, 0, sizeof core_stub);
    core_stub.size = sizeof core_stub;
    core_stub.abi_major = ZM_APP_ABI_MAJOR;
    core_stub.abi_minor = ZM_APP_ABI_MINOR;
    core_stub.alloc = stub_alloc;
    core_stub.free = stub_free;
    core_stub.log = stub_log;
    core_stub.millis = stub_millis;
    core_stub.delay = stub_delay;
    core_stub.task_start = stub_task_start;
    core_stub.mutex_create = stub_mutex_create;
    core_stub.mutex_lock = stub_mutex_lock;
    core_stub.mutex_unlock = stub_mutex_unlock;
    core_stub.signal_create = stub_signal_create;
    core_stub.signal_give = stub_signal_give;
    core_stub.signal_wait = stub_signal_wait;
    core_stub.reply = stub_reply;
    mem_peak = mem_now;
    return app_desc->start(&core_stub);
}

EXPORT int u_command(uint8_t cmd, const uint8_t *data, uint16_t length, uint8_t *code, uint8_t *out,
                     uint16_t *out_len)
{
    replies = 0;
    const int rc = app_desc->command(cmd, data, length);
    *code = last_code;
    *out_len = last_len;
    memcpy(out, last_data, last_len);
    return replies == 1 ? rc : -100 - replies;
}

/* APP_STOP: stop(), потом дождаться, пока поток задачи кончится (ядро прошивки снимает задачи само). */
EXPORT int u_stop(void)
{
    if (app_desc && app_desc->stop)
        app_desc->stop();
    for (int i = 0; i < 300 && tasks_running; i++)
        Sleep(10);
    if (!tasks_running)
        free_all_blocks();    /* выгрузка приложения: вся его память — обратно */
    return (int)tasks_running;
}

/* Стенд приложения ESP (esp/main/app.c) на ПК: тот же исходник, прошивка — заглушки. Роль Z80 играет
 * main(): BEGIN, потом PUMP — с куском входа, когда приложение его просит, иначе пустой, — и сбор
 * ответов, как это делает esp_inflate.asm плагина.
 *
 *   esp_host ПОТОК ОЖИДАЕМОЕ ДЛИНА_DEFLATE КУСОК ВХОЛОСТУЮ ПОРЦИЯ [ОЖИДАТЬ_ОШИБКУ]
 *
 * ПОТОК — сырой Deflate и за ним «чужие» байты (как в ZIP: data descriptor, следующая запись);
 * ДЛИНА_DEFLATE — сколько байт в нём занимает сам Deflate; КУСОК — длина кусков входа (1…1024).
 * ПОРЦИЯ — сколько байт распакованного просить в ответе (BEGIN). Проверяется: каждый ответ — код
 * #F4/#F5, данных не больше порции, а при порции 248 кадр не длиннее 256 байт (так ждёт Z80 без DMA),
 * распакованное совпадает с ОЖИДАЕМЫМ (в режиме «вхолостую» данных быть не должно), CRC32 и размер
 * в итоге верны, хвост входа = отправлено − ДЛИНА_DEFLATE. Печатает OK или причину. */
#define main unzip4_main
#include "../esp/main/app.c"
#undef main

#include <stdio.h>
#include <stdlib.h>

static uint8_t resp_code;
static uint8_t resp_data[1100];
static uint16_t resp_len;
static int frames_too_long;
static uint16_t frame_limit = 256;

static int fake_reply(uint8_t response, const void *data, uint16_t length)
{
    if (length > frame_limit)
        frames_too_long++;
    resp_code = response;
    resp_len = length;
    memcpy(resp_data, data, length < sizeof resp_data ? length : sizeof resp_data);
    return ZM_OK;
}

static void *fake_alloc(size_t size, uint32_t caps)
{
    (void)caps;
    return calloc(1, size);
}

static void fake_log(const char *format, ...)
{
    (void)format;
}

static uint8_t *load(const char *path, long *size)
{
    FILE *f = fopen(path, "rb");
    if (!f)
        return NULL;
    fseek(f, 0, SEEK_END);
    *size = ftell(f);
    fseek(f, 0, SEEK_SET);
    uint8_t *data = malloc((size_t)*size + 1);
    if (fread(data, 1, (size_t)*size, f) != (size_t)*size) {
        fclose(f);
        free(data);
        return NULL;
    }
    fclose(f);
    return data;
}

static uint32_t ref_crc(const uint8_t *p, long n)
{
    uint32_t c = 0xFFFFFFFFu;
    for (long i = 0; i < n; i++) {
        c ^= p[i];
        for (int k = 0; k < 8; k++)
            c = (c & 1u) ? (c >> 1) ^ 0xEDB88320u : c >> 1;
    }
    return ~c;
}

static int fail(const char *why)
{
    printf("FAIL: %s\n", why);
    return 1;
}

int main(int argc, char **argv)
{
    if (argc < 7)
        return fail("arguments");
    long in_size = 0, exp_size = 0;
    uint8_t *in = load(argv[1], &in_size), *exp = load(argv[2], &exp_size);
    const long deflate_len = atol(argv[3]);
    const int chunk = atoi(argv[4]), discard_mode = atoi(argv[5]);
    const int piece_arg = atoi(argv[6]);
    const int expect_error = argc > 7 && atoi(argv[7]);
    frame_limit = (uint16_t)(3 + piece_arg > 256 ? 3 + piece_arg : 256);
    if (!in || !exp || chunk < 1 || chunk > 1024)
        return fail("input files");

    zm_core_t core_ = {0};
    core_.size = sizeof core_;
    core_.alloc = fake_alloc;
    core_.reply = fake_reply;
    core_.log = fake_log;
    if (start(&core_) != ZM_OK)
        return fail("start");

    const uint8_t begin_args[3] = {(uint8_t)discard_mode, (uint8_t)piece_arg, (uint8_t)(piece_arg >> 8)};
    command(CMD_BEGIN, begin_args, 3);
    if (resp_code != RESP_BEGIN || resp_len != 1 || resp_data[0] != 0)
        return fail("BEGIN");

    uint8_t *out = malloc((size_t)exp_size + 65536);
    long out_len = 0, sent = 0;
    int need = 1;                   /* первый PUMP — сразу с входом */
    for (long guard = 0;; guard++) {
        if (guard > 10000000)
            return fail("no progress");
        uint16_t n = 0;
        if (need) {
            if (sent >= in_size)
                return fail(expect_error ? "OK" : "input exhausted before the stream end");
            n = (uint16_t)(in_size - sent < chunk ? in_size - sent : chunk);
        }
        command(CMD_PUMP, in + sent, n);
        sent += n;
        if (resp_code != RESP_PUMP || resp_len < 2)
            return fail("PUMP reply");
        const uint8_t f = resp_data[0];
        if (f & FLAG_ERROR) {
            if (expect_error) {
                printf("OK error %u\n", resp_data[1]);
                return 0;
            }
            return fail("ERROR reply");
        }
        if (f & FLAG_DONE) {
            if (resp_len != 13)
                return fail("DONE length");
            const uint32_t c = resp_data[3] | resp_data[4] << 8 | resp_data[5] << 16 | (uint32_t)resp_data[6] << 24;
            const uint32_t size = resp_data[7] | resp_data[8] << 8 | resp_data[9] << 16 | (uint32_t)resp_data[10] << 24;
            const long left = resp_data[11] | resp_data[12] << 8;
            if (expect_error)
                return fail("stream accepted");
            if (size != (uint32_t)exp_size)
                return fail("size");
            if (c != ref_crc(exp, exp_size))
                return fail("CRC");
            if (sent - left != deflate_len)
                return fail("leftover");
            if (discard_mode ? out_len != 0 : (out_len != exp_size || memcmp(out, exp, (size_t)exp_size)))
                return fail("data");
            if (frames_too_long)
                return fail("frame longer than 256 bytes");
            printf("OK %ld bytes, %ld input, leftover %ld\n", out_len, sent, left);
            return 0;
        }
        if (resp_len < 3)
            return fail("short reply");
        const uint16_t k = (uint16_t)(resp_data[1] | resp_data[2] << 8);
        if (resp_len != 3 + k || k > (piece_arg ? piece_arg : 248))
            return fail("data length");
        if (out_len + k > exp_size + 65536)
            return fail("too much data");
        memcpy(out + out_len, resp_data + 3, k);
        out_len += k;
        need = (f & FLAG_NEED_INPUT) != 0;
    }
}

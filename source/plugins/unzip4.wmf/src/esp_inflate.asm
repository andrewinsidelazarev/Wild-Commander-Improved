;========================================================================
; esp_inflate.asm — «ядро распаковки» UNZIP4.WMF: Deflate считает ESP32-S3
;========================================================================
;
; ЗАЧЕМ ЭТОТ ФАЙЛ
; ---------------
; В UNZIP.WMF распаковку Deflate делает ядро на Z80 (inflate.asm). UNZIP4
; подключает вместо него этот файл с тем же интерфейсом — остальной плагин
; (разбор ZIP, каталоги, вопросы о замене, запись через WC) не меняется:
;   in_ptr, in_end   — окно входа: непрочитанные сжатые байты архива;
;   inflate_raw      — распаковать поток Deflate записи; C=1 — ошибка;
;   store_bytes      — запись без сжатия: inf_store_count байт как есть;
;   out_reset        — новый выходной файл;
;   out_finish       — отдать последний неполный кусок;
;   out_flushed      — сколько байт уже отдано (4 байта);
;   макросы INFLATE_VARS и INFLATE_PAGES — переменные и таблицы ядра.
; Сам Deflate считает приложение ESP UNZIP4.ELF (esp/main/app.c): сюда
; приходят уже распакованные байты и CRC32 всего потока.
;
; КАК ИДЁТ ОДНА ЗАПИСЬ (обмен с ESP — esp/main/app.c, раздел «ПРОТОКОЛ»)
; -----------------------------------------------------------------
;   1. BEGIN [флаги][порция] — новый поток. Флаг 1 («вхолостую») — если
;      пользователь пропускает запись, а её длина не известна: ESP только
;      ищет конец потока и считает размер и CRC, данных не шлёт.
;   2. PUMP — по кругу. Если ESP в прошлом ответе попросила вход (флаг
;      NEED_INPUT), с PUMP уходит следующий кусок окна входа, до 1 КиБ;
;      иначе PUMP пустой. В ответе — порция распакованного (до ESP_PIECE
;      байт): она дописывается в буфер записи staging_buffer, и каждые
;      2 КиБ (четыре сектора) буфер уходит на карту через out_flush_hook.
;   3. В ответе с флагом DONE — CRC32, размер и «хвост»: сколько последних
;      байт присланного входа уже не Deflate (за потоком в ZIP идёт data
;      descriptor или следующая запись). in_ptr отступает на хвост — плагин
;      читает дальше ровно с конца потока.
; CRC32 распакованного Z80 не считает: её прислала ESP (флаг esp_crc_mode —
; out_flush_hook тогда CRC пропускает). У записей без сжатия CRC, как и
; раньше, считает Z80: гнать их через ESP — вдвое больше обмена.
;
; ПОЧЕМУ ПОСЛЕ ФАЙЛОВЫХ ФУНКЦИЙ WC — НОВЫЙ СЕАНС КАНАЛА
; -------------------------------------------------
; Когда на SD2 подключены карта Tang или флешка ESP (плагин VDAC4 VFS,
; режимы «SD Tang» и «USB Flash»), каждый сектор, который WC читает или
; пишет, драйвер-резидент VFS гоняет к той же ESP по той же шине SPI — со
; своим счётчиком номеров обмена. ESP узнаёт повтор запроса по номеру: если
; наш следующий номер случайно совпадёт с последним номером резидента, ESP
; решит, что это повтор, и вернёт нам ЕГО ответ (раз в 256 вызовов WC —
; на большом архиве почти наверняка). Поэтому после вызова WC, который мог
; дойти до диска, первый обмен с ESP — начало сеанса (ZiFi_Init, флаг
; «новый сеанс»: повтором он не считается). Резидент поступает так же — с
; сеанса начинается каждый его вызов. Приложения ESP сеанс не касается.
; Флаг esp_fresh — «был такой вызов», esp_resync — начать сеанс, если был.
;
; ПОЧЕМУ ВЫХОД — ПРЯМО В staging_buffer
; -------------------------------------
; Запись SAVE512 идёт целыми секторами: отдавать на карту можно только куски,
; кратные 512 байтам (кроме последнего в файле). Порции ESP короче, поэтому
; они копятся в буфере записи до 2 КиБ. out_flush_hook видит, что кусок уже
; лежит в staging_buffer, и не копирует его ещё раз.

ESP_CMD_BEGIN   EQU #E0
ESP_CMD_PUMP    EQU #E1
ESP_RESP_BEGIN  EQU #F4
ESP_RESP_PUMP   EQU #F5
; Данных в одном ответе PUMP. Весь кадр ответа — [#5A][код][длина: 2]
; [флаги][n: 2][данные][сумма] = 8 + 504 = 512 байт: ровно один блок DMA.
; При 512 последние 8 байт шли отдельным обменом по 54 байта, при 1000 —
; 488 байт: замер в эмуляторе (BOARD4.ZIP, 1,5 МБ) — 91 и 122 такта Z80 на
; байт против 87 при 504.
ESP_PIECE       EQU 504
ESP_IN_MAX      EQU 1024                ; кусок входа за один PUMP
EF_NEED_INPUT   EQU 1                   ; флаги ответа PUMP
EF_DONE         EQU 2
EF_ERROR        EQU 4
ESP_ERR_DEFLATE EQU 1                   ; код ошибки ESP: испорченный поток

;------------------------------------------------------------------------
; Новый выходной файл: буфер записи пуст, отдано 0 байт, CRC — на Z80.
;------------------------------------------------------------------------
out_reset:
                ld hl,0
                ld (acc_len),hl
                ld (out_flushed),hl
                ld (out_flushed+2),hl
                xor a
                ld (esp_crc_mode),a
                ret

;------------------------------------------------------------------------
; Отдать накопленное в staging_buffer (acc_len байт). C=1 — ошибка записи
; или Esc (код уже записан out_flush_hook).
;------------------------------------------------------------------------
out_finish:
                ld bc,(acc_len)
                ld a,b
                or c
                ret z                   ; нечего (C=0)
flush_acc:
                ld bc,(acc_len)
                push bc
                ld hl,staging_buffer
                call out_flush_hook
                pop bc
                ret c
                ld hl,out_flushed       ; отдано += кусок
                call add32_bc
                ld hl,0
                ld (acc_len),hl
                or a
                ret

;------------------------------------------------------------------------
; Дописать BC байт из (HL) в staging_buffer; полный буфер (2 КиБ) — на карту.
; C=1 — ошибка записи. После записи страница ESP снова ставится в #C000:
; функции WC могли сменить её там, а HL может указывать в неё (ProtoBuf).
;------------------------------------------------------------------------
acc_put:
                ld a,b
                or c
                ret z                   ; C=0
                push hl                 ; m = min(BC, STAGING_SIZE − acc_len)
                ld hl,STAGING_SIZE
                ld de,(acc_len)
                or a
                sbc hl,de
                or a
                sbc hl,bc
                jr nc,1F                ; места хватает на всё
                add hl,bc               ; HL = свободно
                push hl
                pop de                  ; DE = m
                jr 2F
1               ld d,b
                ld e,c                  ; DE = m = BC
2               ld h,b
                ld l,c
                or a
                sbc hl,de
                ld (acc_rest),hl        ; останется после этого куска
                ld hl,staging_buffer    ; куда: staging_buffer + acc_len
                ld bc,(acc_len)
                add hl,bc
                ex de,hl                ; DE = куда, HL = m
                ld b,h
                ld c,l                  ; BC = m
                ld hl,(acc_len)
                add hl,bc
                ld (acc_len),hl
                pop hl                  ; HL = откуда
                ldir                    ; HL — за скопированным
                ld bc,(acc_len)         ; буфер полон — на карту
                ld a,b
                cp high STAGING_SIZE
                jr nz,3F
                push hl
                call flush_acc
                pop hl
                ret c
                ld a,1                  ; была запись через WC: перед обменом
                ld (esp_fresh),a        ; с ESP — новый сеанс (esp_resync)
                call esp_map
3               ld bc,(acc_rest)
                jr acc_put

;------------------------------------------------------------------------
; Запись без сжатия: inf_store_count байт входа — в выход как есть.
; C=1 — ошибка (вход кончился раньше, ошибка записи).
;------------------------------------------------------------------------
store_bytes:
                ld hl,inf_store_count
                call is_zero32
                ret z                   ; всё (C=0)
                call esp_input_avail    ; HL = сколько есть в окне входа
                ret c
                ld a,(inf_store_count+2) ; n = min(в окне, осталось)
                ld b,a
                ld a,(inf_store_count+3)
                or b
                jr nz,1F                ; осталось ≥ 64 КиБ — всё окно
                ld bc,(inf_store_count)
                push hl
                or a
                sbc hl,bc
                pop hl
                jr c,1F
                ld h,b
                ld l,c
1               ld b,h                  ; BC = n
                ld c,l
                ld hl,inf_store_count   ; осталось −= n
                ld a,(hl)
                sub c
                ld (hl),a
                inc hl
                ld a,(hl)
                sbc a,b
                ld (hl),a
                inc hl
                ld a,(hl)
                sbc a,0
                ld (hl),a
                inc hl
                ld a,(hl)
                sbc a,0
                ld (hl),a
                ld hl,(in_ptr)          ; вход: in_ptr += n
                push hl
                add hl,bc
                ld (in_ptr),hl
                pop hl
                call acc_put
                ret c
                jr store_bytes

; HL = сколько непрочитанных байт в окне входа; окно пусто — загрузить
; следующее (in_more). C=1 — входа больше нет: поток оборвался.
esp_input_avail:
                ld hl,(in_end)
                ld de,(in_ptr)
                or a
                sbc hl,de
                ret nz                  ; есть (C=0)
                ld a,1                  ; чтение карты через WC: перед обменом
                ld (esp_fresh),a        ; с ESP — новый сеанс (esp_resync)
                ld ix,(in_ptr)          ; in_more ждёт IX = позиция ядра
                call in_more
                jr c,1F
                ld hl,(in_end)
                ld de,(in_ptr)
                or a
                sbc hl,de
                ret nz
1               call core_fail          ; ошибка чтения карты или обрыв
                scf
                ret

;------------------------------------------------------------------------
; Распаковать поток Deflate записи на ESP. C=1 — ошибка (код записан).
;------------------------------------------------------------------------
inflate_raw:
                call esp_map
                ld a,1                  ; перед записью — каталоги, имена, файлы
                ld (esp_fresh),a        ; через WC: сеанс канала заново
                call esp_resync
                jp c,.lost
                ld a,(discard_output)   ; BEGIN [вхолостую][порция LE16]
                and 1
                ld (esp_args),a
                ld hl,ESP_PIECE
                ld (esp_args+1),hl
                ld hl,esp_args
                ld bc,3
                ld a,ESP_CMD_BEGIN
                call Proto_Send
                ld a,ESP_RESP_BEGIN
                ld b,8
                call esp_wait_long
                jp c,.lost
                ld a,(ProtoBuf)
                or a
                ld a,ERR_ESP_START      ; 1 — у ESP нет памяти
                jp nz,fail_with
                ld a,1
                ld (esp_crc_mode),a     ; CRC даст ESP
                ld (esp_need),a         ; первый PUMP — сразу с входом
.loop:          ld hl,0                 ; кусок входа: HL — откуда, BC — сколько
                ld b,h
                ld c,l
                ld a,(esp_need)
                or a
                jr z,.send
                call esp_input_avail    ; HL = сколько в окне
                ret c
                ld bc,ESP_IN_MAX        ; BC = min(в окне, ESP_IN_MAX)
                or a
                sbc hl,bc
                jr nc,1F
                add hl,bc
                ld b,h
                ld c,l
1               ld hl,(in_ptr)          ; отдаём кусок: in_ptr += BC
                push hl
                add hl,bc
                ld (in_ptr),hl
                pop hl
.send:          push hl
                push bc
                call esp_map            ; WC мог сменить страницу в #C000
                call esp_resync         ; и номер обмена (резидент VFS)
                pop bc
                pop hl
                jr c,.lost              ; ESP не ответила на начало сеанса
                ld a,ESP_CMD_PUMP
                call Proto_Send
                ld a,ESP_RESP_PUMP
                ld b,8
                call esp_wait_long
                jr c,.lost
                ld a,(ProtoBuf)         ; флаги ответа
                bit 2,a                 ; EF_ERROR
                jr nz,.bad
                bit 1,a                 ; EF_DONE
                jr nz,.done
                and EF_NEED_INPUT
                ld (esp_need),a
                ld bc,(ProtoBuf+1)      ; порция распакованного
                ld hl,ProtoBuf+3
                call acc_put
                ret c
                ld a,(discard_output)   ; вхолостую индикатор стоит: проверить Esc
                or a
                jr z,.loop
                call wc_escape
                jr z,.loop
                ld a,ERR_CANCELLED
                jp fail_with
.done:          ld bc,(ProtoBuf+11)     ; хвост: столько байт входа — уже не Deflate
                ld hl,(in_ptr)
                or a
                sbc hl,bc
                ld (in_ptr),hl
                ld hl,ProtoBuf+3        ; CRC32 от ESP: running_crc = ~CRC
                ld de,running_crc       ; (validate_entry сама инвертирует)
                ld b,4
2               ld a,(hl)
                cpl
                ld (de),a
                inc hl
                inc de
                djnz 2B
                ld a,(discard_output)   ; вхолостую данных не было: размер — от ESP
                or a
                jr z,3F
                ld hl,ProtoBuf+7
                ld de,out_flushed
                ld bc,4
                ldir
3               or a                    ; C=0
                ret
.bad:           ld a,(ProtoBuf+1)
                cp ESP_ERR_DEFLATE
                jp z,core_fail_c        ; испорченный поток
                ld a,ERR_ESP_LINK       ; иное — сбой обмена с приложением
                jp fail_with
.lost:          ld a,ERR_ESP_LINK
                jp fail_with

core_fail_c:    call core_fail
                scf
                ret

; Был вызов WC, который мог дойти до диска (esp_fresh=1)? Тогда начать сеанс
; канала заново (см. «ПОЧЕМУ ПОСЛЕ ФАЙЛОВЫХ ФУНКЦИЙ WC…» в начале файла).
; Страница 1 уже в #C000 (esp_map). C=1 — ESP не ответила. Сохраняет HL.
esp_resync:
                ld a,(esp_fresh)
                or a
                ret z                   ; не было (C=0)
                xor a
                ld (esp_fresh),a
                jp ZiFi_Init            ; C=1 — ESP не ответила

                MACRO INFLATE_VARS
in_ptr          DW 0                    ; вход: текущий адрес в input_buffer
in_end          DW 0                    ; вход: адрес сразу за последним байтом
out_flushed     DD 0                    ; сколько байт уже отдано хозяину
inf_store_count DD 0                    ; сколько байт копировать без сжатия
acc_len         DW 0                    ; сколько байт ждёт в staging_buffer
acc_rest        DW 0                    ; acc_put: сколько ещё дописать
esp_crc_mode    DB 0                    ; 1 — CRC32 записи прислала ESP
esp_need        DB 0                    ; ESP просит следующий кусок входа
esp_fresh       DB 0                    ; 1 — был вызов WC: перед обменом новый сеанс
esp_args        DS 3                    ; BEGIN: [флаги][порция LE16]
                ENDM

                MACRO INFLATE_PAGES     ; таблиц на Z80 больше нет
                ENDM

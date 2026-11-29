;========================================================================
; rar.asm — распаковка RAR: архив разбирает UNRAR4.ELF на ESP
;========================================================================
;
; КАК ДЕЛЯТ РАБОТУ Z80 И ESP
; -------------------------
; В ZIP заголовки записей Z80 читает сам (extract_archive в unzip4.asm). RAR
; сложнее (RAR 1.5–4.x и 5.0, «непрерывные» архивы, служебные блоки), его
; целиком разбирает приложение ESP UNRAR4.ELF (esp_rar/main/unrar4.cpp,
; раздел «ПРОТОКОЛ»). Z80 здесь — «подающий»: читает архив с диска подряд
; (тем же окном входа, что ZIP: in_ptr/in_end, in_more) и отдаёт его ESP
; кусками до 1 КиБ, когда она просит (флаг NEED_INPUT). В ответ ESP
; сообщает о каждой записи (ENTRY: имя, размер, CRC32), отдаёт распакованные
; данные (DATA) и итог записи (DONE), в конце — END.
; Всё, что про диск и пользователя, — как в ZIP и теми же процедурами:
; каталоги пути (navigate_entry), вопрос о замене (choose_file_action),
; временный файл (begin_temp_file), запись (acc_put, out_finish), проверка
; размера и CRC32, настоящее имя (commit_temp_file). Решение о записи
; (распаковать или пропустить) и «архив кончился» уходят ESP командой RCTL
; вместо очередного RPUMP: так RPUMP несёт только вход — целое окно чтения
; 1 КиБ, как PUMP у ZIP (с байтом управления в каждом кадре вход был бы
; ≤ 1023 байт, и окно уходило бы двумя обменами: 1023 + 1). Замер в
; эмуляторе (1,5 МБ распакованного): RAR 4.x — 86, RAR 5.0 — 88 тактов Z80
; на байт, как у ZIP (87), без времени передачи DMA/SPI и работы ESP.

RAR_CMD_BEGIN   EQU #E2
RAR_CMD_PUMP    EQU #E3                 ; [вход до 1024]
RAR_CMD_CTRL    EQU #E4                 ; [управление]: решение о записи, «вход кончился»
RAR_RESP_BEGIN  EQU #F6
RAR_RESP_PUMP   EQU #F7
RAR_IN_MAX      EQU 1024                ; вход в RPUMP — целое окно чтения (как PUMP у ZIP)
RK_DATA         EQU 1                   ; что в ответе RPUMP (биты 4–6 флагов)
RK_ENTRY        EQU 2
RK_DONE         EQU 3
RK_END          EQU 4
RK_ERROR        EQU 5
RK_SEEK         EQU 6                   ; [смещение: 4] — подать архив снова с этого байта
RAR_CAP_SEEK    EQU 1                   ; RBEGIN, байт возможностей: плагин умеет SEEK
REF_DIR         EQU #01                 ; флаги записи ENTRY
REF_UTF8        EQU #02
REF_ENCRYPTED   EQU #04
REF_SPLIT       EQU #08
REF_UNSUPPORTED EQU #10
REF_LINK        EQU #20
REF_NO_CRC      EQU #40
RCTL_EXTRACT    EQU 1                   ; байт управления: распаковать запись,
RCTL_SKIP       EQU 2                   ; пропустить её,
RCTL_EOF        EQU 4                   ; архив прочитан до конца,
RCTL_SEEKED     EQU 8                   ; вход перемотан по SEEK

; Имя расширения (для detect_format)
ext_rar:        DB ".RAR",0

;------------------------------------------------------------------------
; Архив RAR или ZIP — по расширению имени: «.RAR» — RAR (rar_mode=1).
;------------------------------------------------------------------------
detect_format:
                xor a
                ld (rar_mode),a
                ld (name_from_memory),a
                ld hl,archive_name
                call string_length      ; BC = длина имени
                ld a,b
                or a
                jr nz,1F
                ld a,c
                cp 4
                ret c                   ; короче «.RAR»
1               add hl,bc
                ld bc,-4
                add hl,bc               ; HL — последние 4 знака
                ld de,ext_rar
                call strings_equal_ci
                ret nz
                ld a,1
                ld (rar_mode),a
                ret

;------------------------------------------------------------------------
; Главный цикл RAR. C=0 — архив разобран до конца; C=1 — ошибка (записана).
;------------------------------------------------------------------------
extract_rar:
                xor a
                ld (data_limit_active),a ; предела нет: архив читается весь
                ld (refill_soft),a
                ld (rar_ctrl),a
                ld (rar_eof),a
                ld (rar_extracting),a
                call refill_input       ; первое окно архива
                ret c
                call set_input_window
                call esp_link           ; RBEGIN [порция][возможности]
                jp c,.lost
                ld hl,ESP_PIECE
                ld (esp_args),hl
                ld a,RAR_CAP_SEEK       ; плагин умеет SEEK (UNRAR4 1.1; 1.0 байт
                ld (esp_args+2),a       ; не читает)
                ld hl,esp_args
                ld bc,3
                ld a,RAR_CMD_BEGIN
                call Proto_Send
                jp c,.lost
                ld a,RAR_RESP_BEGIN
                ld b,8
                call esp_wait_long
                jp c,.lost
                ld a,(ProtoBuf)
                or a
                ld a,ERR_ESP_START      ; 1 — нет памяти, 2 — занято
                jp nz,fail_with
                ld a,1
                ld (esp_need),a         ; первый RPUMP — сразу с входом
.loop:          ld hl,0                 ; кусок входа: (rar_chunk_ptr), (rar_chunk)
                ld (rar_chunk),hl
                ld a,(rar_ctrl)
                or a
                jr nz,.send             ; есть решение — RCTL, вход — следующим RPUMP
                ld a,(esp_need)
                or a
                jr z,.send
                ld a,(rar_eof)
                or a
                jr nz,.send             ; «вход кончился» уже сказано
                call rar_input          ; HL — сколько есть в окне
                ret c
                ld a,h
                or l
                jr nz,1F
                ld a,RCTL_EOF           ; архив прочитан весь: так и сказать (RCTL)
                ld (rar_ctrl),a
                ld a,1
                ld (rar_eof),a
                jr .send
1               ld bc,RAR_IN_MAX        ; BC = min(в окне, RAR_IN_MAX)
                or a
                sbc hl,bc
                jr nc,2F
                add hl,bc
                ld b,h
                ld c,l
2               ld (rar_chunk),bc
                ld hl,(in_ptr)          ; отдаём кусок: in_ptr += BC
                ld (rar_chunk_ptr),hl
                add hl,bc
                ld (in_ptr),hl
.send:          call esp_map            ; WC мог сменить страницу в #C000
                call esp_resync         ; и номер обмена (резидент VFS)
                jp c,.lost
                ld a,(rar_ctrl)
                or a
                jr z,2F
                ld hl,rar_ctrl          ; RCTL [управление]
                ld bc,1
                ld a,RAR_CMD_CTRL
                call Proto_Send
                jp c,.lost
                xor a
                ld (rar_ctrl),a         ; решение и «конец» — один раз
                jr 3F
2               ld hl,(rar_chunk_ptr)   ; RPUMP [вход]: прямо из окна чтения
                ld bc,(rar_chunk)
                ld a,RAR_CMD_PUMP
                call Proto_Send
                jp c,.lost
3
                ld a,RAR_RESP_PUMP
                ld b,8
                call esp_wait_long
                jp c,.lost
                ld a,(ProtoBuf)         ; флаги ответа
                and 1
                ld (esp_need),a
                ld a,(ProtoBuf)
                rrca
                rrca
                rrca
                rrca
                and 7                   ; что в ответе
                cp RK_DATA
                jr z,.data
                cp RK_ENTRY
                jr z,.entry
                cp RK_DONE
                jr z,.done
                cp RK_END
                jr z,.end
                cp RK_ERROR
                jr z,.error
                cp RK_SEEK
                jr z,.seek
                call wc_escape          ; пока ничего: ESP распаковывает (или
                jp z,.loop              ; «вхолостую» пропускает файл непрерывного
                ld a,ERR_CANCELLED      ; архива — это бывает долго): Esc — отмена
                jp fail_with
.data:          ld a,(rar_extracting)
                or a
                jp z,.loop
                ld bc,(ProtoBuf+1)      ; порция распакованного — в буфер записи
                ld hl,ProtoBuf+3
                call acc_put
                ret c
                jp .loop
.seek:          call rar_seek           ; вход — снова с байта, что просит ESP
                ret c
                ld a,RCTL_SEEKED        ; ответить «перемотал» (RCTL)
                ld (rar_ctrl),a
                xor a
                ld (rar_eof),a          ; «вход кончился» — снова, когда дойдём
                jr .after_wc
.entry:         call rar_entry
                ret c
                jr .after_wc
.done:          call rar_done
                ret c
.after_wc:      ld a,1                  ; были вызовы WC (каталоги, вопрос, файлы):
                ld (esp_fresh),a        ; перед обменом — новый сеанс (esp_resync)
                jp .loop
.end:           or a                    ; C=0
                ret
.error:         ld a,(ProtoBuf+3)       ; код ESP → код ошибки плагина
                ld hl,rar_error_map
                cp 8
                jr c,3F
                xor a
3               ld e,a
                ld d,0
                add hl,de
                ld a,(hl)
                jp fail_with
.lost:          ld a,ERR_ESP_LINK
                jp fail_with

; Коды ошибок UNRAR4.ELF (0…7) → коды плагина
rar_error_map:  DB ERR_ESP_LINK         ; 0 — не бывает
                DB ERR_NOT_RAR          ; 1 — испорченный заголовок
                DB ERR_NOT_RAR          ; 2 — не RAR
                DB ERR_TRUNCATED        ; 3 — архив оборван
                DB ERR_ESP_MEMORY       ; 4 — нет памяти ESP
                DB ERR_RAR_VERSION      ; 5 — версия формата (RAR 1.4)
                DB ERR_ENCRYPTED        ; 6 — заголовки зашифрованы
                DB ERR_ESP_LINK         ; 7 — сбой протокола

; HL = сколько непрочитанных байт в окне входа; окно пусто — загрузить
; следующее (in_more). HL=0 — архив прочитан до конца. C=1 — ошибка чтения.
rar_input:
                ld hl,(in_end)
                ld de,(in_ptr)
                or a
                sbc hl,de
                ret nz                  ; есть (C=0)
                ld a,1                  ; чтение карты через WC: перед обменом
                ld (esp_fresh),a        ; с ESP — новый сеанс (esp_resync)
                ld ix,(in_ptr)          ; in_more ждёт IX = позиция ядра
                call in_more
                jr nc,1F
                ld a,(pending_error)    ; «данных больше нет» — это конец архива
                cp ERR_TRUNCATED
                jr nz,2F
                xor a
                ld (pending_error),a
                ld hl,0                 ; C=0
                ret
2               jp fail_with            ; ошибка чтения карты
1               ld hl,(in_end)
                ld de,(in_ptr)
                or a
                sbc hl,de
                ret

;------------------------------------------------------------------------
; SEEK [смещение: 4]: ESP просит подать архив снова с этого байта. Так
; бывает, когда словарь файла больше памяти ESP: первый проход только
; запоминает дальние ссылки, второй распаковывает (unrar4.cpp, «Два
; прохода»). Поток 0 заново встаёт на начало архива (FENTRY, GFILE), целые
; секторы до смещения пропускает LOADNONE (данные не читаются, ядро только
; проходит FAT), затем окно входа загружается с сектора смещения и
; начинается с нужного байта. Запись идёт в потоке 1 (SAVE512) и этим не
; задевается. C=1 — ошибка (записана).
;------------------------------------------------------------------------
rar_seek:
                ld hl,ProtoBuf+3        ; смещение — из ProtoBuf (окно #C000)
                ld de,seek_target
                ld bc,4
                ldir
                xor a                   ; архив читается в потоке 0
                call wc_select_stream
                ld hl,archive_name
                xor a
                call make_query
                call wc_fentry          ; найти архив заново
                jr nz,1F
                ld a,ERR_IO
                jp fail_with
1               call wc_gfile           ; поток — в начало архива
                ld hl,(seek_target+1)   ; секторов до смещения: смещение >> 9
                ld a,(seek_target+3)    ; (A:HL = смещение >> 8, ещё сдвиг)
                srl a
                rr h
                rr l
                ld (seek_sectors),hl
                ld (seek_sectors+2),a
.skip:          ld hl,(seek_sectors)    ; пропускать по 128 секторов
                ld a,(seek_sectors+2)
                or h
                ld b,128
                jr nz,2F                ; осталось ≥ 256 — целая порция
                ld a,l
                or a
                jr z,.window            ; пропущено всё
                cp 128
                jr nc,2F
                ld b,a                  ; меньше 128 — сколько осталось
2               push bc
                ld hl,0                 ; LOADNONE данные не копирует
                call wc_load_none
                pop bc
                jr nc,3F
                ld a,ERR_IO
                jp fail_with
3               ld hl,(seek_sectors)    ; осталось −= B
                ld e,b
                ld d,0
                or a
                sbc hl,de
                ld (seek_sectors),hl
                jr nc,.skip
                ld hl,seek_sectors+2
                dec (hl)
                jr .skip
.window:        ld hl,seek_target       ; позиция — начало сектора смещения
                ld de,archive_position
                call copy32
                ld a,(seek_target)      ; остаток в секторе — 9 младших бит
                ld (seek_rem),a
                ld a,(seek_target+1)
                and 1
                ld (seek_rem+1),a
                xor a
                ld (archive_position),a
                ld a,(archive_position+1)
                and #FE
                ld (archive_position+1),a
                xor a
                ld (refill_soft),a      ; ошибка чтения — сразу
                call refill_input       ; окно: до двух секторов с этого места
                ret c
                ld hl,(seek_rem)        ; окно — с нужного байта
                ld (input_index),hl
                ld b,h
                ld c,l
                ld hl,archive_position
                call add32_bc
                call set_input_window
                or a                    ; C=0
                ret

;------------------------------------------------------------------------
; ENTRY: новая запись [флаги][размер: 4][CRC32: 4][длина имени: 2][имя].
; Создать каталоги пути, спросить о замене, начать временный файл; решение
; — в rar_ctrl (уйдёт ESP со следующим RPUMP). C=1 — ошибка или отмена.
;------------------------------------------------------------------------
rar_entry:
                ld bc,(ProtoBuf+1)      ; запись — из ProtoBuf (окно #C000) в
                ld a,b                  ; страницу 0: дальше вызовы WC
                cp 2
                jp nc,.bad              ; длиннее 511 — так не бывает
                ld a,c
                or b
                jp z,.bad
                ld hl,ProtoBuf+3
                ld de,staging_buffer    ; буфер записи сейчас пуст
                ldir
                ld a,(staging_buffer)
                ld (rar_flags),a
                and REF_ENCRYPTED
                ld a,ERR_ENCRYPTED
                jp nz,fail_with
                ld a,(rar_flags)
                and REF_SPLIT
                ld a,ERR_RAR_VOLUME
                jp nz,fail_with
                ld a,(rar_flags)
                and REF_UNSUPPORTED
                ld a,ERR_METHOD
                jp nz,fail_with
                ld hl,staging_buffer+1  ; размер и CRC32 — как в заголовке ZIP
                ld de,hdr_uncompressed
                ld bc,4
                ldir
                ld de,hdr_crc
                ld bc,4
                ldir
                xor a
                ld (has_descriptor),a   ; размер известен заранее
                ld hl,(archive_entry_index)
                inc hl
                ld (archive_entry_index),hl
                ld hl,staging_buffer+11 ; имя — из памяти, тем же разбором, что ZIP
                ld (name_mem_ptr),hl
                ld a,1
                ld (name_from_memory),a
                ld bc,(staging_buffer+9)
                ld a,(rar_flags)
                and REF_UTF8
                call read_entry_name
                push af
                xor a
                ld (name_from_memory),a
                pop af
                ret c
                ld a,(rar_flags)        ; каталог — по флагу (в RAR имя без «/»)
                and REF_DIR
                jr z,1F
                ld a,1
                ld (is_directory),a
1               ld a,(rar_flags)        ; ссылка (Unix): не файл — пропустить
                and REF_LINK
                jr nz,.pass
                ld a,1
                call ui_update          ; показать новое имя
                ret c
                ld a,(is_directory)
                call navigate_entry     ; создать и пройти каталоги пути
                ret c
                xor a
                ld (skip_entry),a
                ld a,(is_directory)
                or a
                jr nz,.pass             ; у каталога данных нет
                call choose_file_action ; писать, пропустить или отменить?
                ret c
                ld (skip_entry),a
                or a
                jr nz,.skip
                call begin_temp_file
                ret c
                ld a,1                  ; размер известен
                call reset_output
                ld a,1
                ld (esp_crc_mode),a     ; CRC32 распакованного считает ESP
                ld (rar_extracting),a
                ld a,RCTL_EXTRACT
                ld (rar_ctrl),a
                or a                    ; C=0
                ret
.skip:          ld a,1                  ; «пропускаю: имя»
                ld (skip_display),a
                call ui_update
                ret c
.pass:          xor a
                ld (rar_extracting),a
                ld a,RCTL_SKIP
                ld (rar_ctrl),a
                or a
                ret
.bad:           ld a,ERR_ESP_LINK
                jp fail_with

;------------------------------------------------------------------------
; DONE: итог записи [CRC32: 4][размер: 4][итог]. Записать остаток, сверить
; размер и CRC32, дать файлу настоящее имя. C=1 — ошибка.
;------------------------------------------------------------------------
rar_done:
                ld hl,ProtoBuf+3
                ld de,rar_done_crc
                ld bc,9
                ldir
                xor a
                ld (skip_display),a
                ld a,(rar_extracting)
                or a
                ret z                   ; каталог или пропущенный файл (C=0)
                xor a
                ld (rar_extracting),a
                call out_finish         ; последний неполный кусок — на диск
                ret c
                ld a,(rar_done_status)
                cp 1
                ld a,ERR_RAR_DATA       ; данных меньше, чем объявлено
                jp z,fail_with
                ld a,(rar_done_status)
                cp 4
                ld a,ERR_CRC            ; не сошёлся хэш BLAKE2sp (RAR 5.0 -htb)
                jp z,fail_with
                ld hl,hdr_uncompressed  ; размер
                ld de,out_flushed
                call cmp32
                ld a,ERR_SIZE
                jp nz,fail_with
                ld a,(rar_flags)        ; CRC32 — если она есть в архиве
                and REF_NO_CRC
                jr nz,1F
                ld hl,hdr_crc
                ld de,rar_done_crc
                call cmp32
                jr z,1F
                ld a,(rar_done_status)  ; окна не хватило памяти ESP — причина
                cp 2
                ld a,ERR_ESP_MEMORY
                jp z,fail_with
                ld a,ERR_CRC
                jp fail_with
1               jp commit_temp_file

rar_ctrl:       DB 0                    ; байт управления следующего RPUMP
rar_eof:        DB 0                    ; «вход кончился» уже отдан
rar_extracting: DB 0                    ; данные текущей записи пишутся в файл
rar_flags:      DB 0                    ; флаги текущей записи (REF_*)
rar_chunk:      DW 0                    ; кусок входа этого RPUMP
rar_chunk_ptr:  DW 0
rar_done_crc:   DD 0                    ; итог DONE: CRC32, размер, итог
rar_done_size:  DD 0
rar_done_status: DB 0
seek_target:    DD 0                    ; SEEK: смещение в архиве
seek_sectors:   DS 3                    ; сколько секторов ещё пропустить
seek_rem:       DW 0                    ; смещение внутри сектора
rar_mode:       DB 0                    ; 1 — архив RAR
name_from_memory: DB 0                  ; read_entry_name: имя из памяти (RAR)
name_mem_ptr:   DW 0

; Очередной байт имени для read_entry_name: из архива (ZIP) или из памяти
; (RAR: запись ENTRY). A — байт, C=0; HL, DE, BC сохраняются.
name_byte:
                ld a,(name_from_memory)
                or a
                jp z,read_archive_byte
                push hl
                ld hl,(name_mem_ptr)
                ld a,(hl)
                inc hl
                ld (name_mem_ptr),hl
                pop hl
                scf
                ccf                     ; C=0, A — байт
                ret

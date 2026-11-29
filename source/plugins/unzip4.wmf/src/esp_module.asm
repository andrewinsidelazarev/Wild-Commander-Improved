;========================================================================
; esp_module.asm — модуль ESP из /WC/ESP/: на ESP и запустить
;========================================================================
;
; ЗАЧЕМ
; -----
; Распаковку считают приложения ESP — модули: UNZIP4.ELF (ZIP, Deflate) и
; UNRAR4.ELF (RAR). Они лежат на карте Evo в папке /WC/ESP/ рядом с модулями
; музыкального плеера и устроены так же: плагин сообщает ESP имя, длину и
; время записи файла модуля (MOD_QUERY); если такой копии в кэше ESP нет
; или она старее — передаёт файл (MOD_PUT кусками по сектору, MOD_COMMIT),
; потом запускает приложение (APP_START). Так новый формат архива — это
; новый файл модуля, а не новая сборка прошивки или плагина.
;
; ГДЕ /WC/ESP
; -----------
; На томе, откуда загружен WC: служебный поток WC (STREAM #FD) уже стоит в
; его каталоге WC. Старый WC без него — тогда на томе активной панели (клон
; потока панели, корень, «wc»). После этого prepare_streams снова клонирует
; поток панели — архив и каталог распаковки от этого не сбиваются.
;
; ОБМЕН — в странице 1 (esp_begin, esp_request: esp_page1.asm), файлы — здесь:
; функции WC ставят в #C000 своё, поэтому перед каждым обменом — esp_map.

ESP_QUERY_WAIT  EQU 8                   ; ответ MOD_QUERY: ESP может освобождать место
ESP_PUT_WAIT    EQU 8
ESP_STORE_WAIT  EQU 64                  ; MOD_COMMIT: запись во flash ESP — секунды
ESP_START_WAIT  EQU 16

;------------------------------------------------------------------------
; Привезти модуль HL (имя 8.3 с нулём) на ESP и запустить. A — код ошибки
; «нет такого модуля» (у каждого модуля свой текст). C=1 — не вышло, код
; ошибки записан (set_error).
;------------------------------------------------------------------------
esp_load_module:
                ld (mod_name),hl
                ld (mod_missing),a
                call esp_map
                call esp_begin          ; сеанс, снять прежнее приложение
                jp c,.fail
                call mod_find           ; /WC/ESP/имя: HL:DE — длина
                jr nc,1F
                ld a,(mod_missing)
                jp .fail
1               ld (mod_size),hl
                ld (mod_size+2),de
                ld de,mod_entry         ; запись каталога: время и дата файла
                ld a,51                 ; TENTRY
                call WCAPI
                ; MOD_QUERY [флаги 0][длина LE32][время FAT LE32: время, дата][имя, 0]
                ld hl,mod_query
                ld (hl),0
                inc hl
                ex de,hl
                ld hl,mod_size
                ld bc,4
                ldir
                ld hl,mod_entry+22      ; время, потом дата — как у плеера
                ld bc,4
                ldir
                ld hl,(mod_name)
                call copy_string        ; имя с нулём
                ex de,hl
                ld de,mod_query
                or a
                sbc hl,de
                ld b,h
                ld c,l                  ; BC = длина запроса
                push bc
                call esp_link
                pop bc
                jp c,.fail
                ld hl,mod_query
                ld a,CMD_MOD_QUERY
                ld e,ESP_QUERY_WAIT
                call esp_request0
                jp c,.fail
                ld a,(ProtoBuf)
                or a
                jp z,.start             ; 0 — копия в кэше ESP годится
                cp 1
                ld a,ERR_ESP_START
                jp nz,.fail             ; 2 — нет места, 3 — плохое имя
                ; Передать файл: GFILE — с начала, по сектору в staging_buffer
                call wc_gfile
                ld hl,0
                ld (mod_offset),hl
                ld (mod_offset+2),hl
.put:           ld hl,mod_size          ; осталось = длина − смещение
                ld de,mod_left
                call copy32
                ld hl,mod_left
                ld de,mod_offset
                call sub32
                ld hl,mod_left
                call is_zero32
                jr z,.commit
                ld bc,512               ; кусок = min(осталось, 512)
                ld a,(mod_left+2)
                ld hl,mod_left+3
                or (hl)
                jr nz,2F
                ld hl,(mod_left)
                ld de,512
                or a
                sbc hl,de
                jr nc,2F
                ld bc,(mod_left)
2               ld (mod_chunk),bc
                ld hl,staging_buffer
                ld b,1
                call wc_load_sectors
                ld a,ERR_IO
                jr c,.fail
                call esp_link
                jr c,.fail
                ld hl,staging_buffer    ; MOD_PUT [смещение LE32][данные]:
                ld (ProtoTail),hl       ; данные — прямо из staging_buffer
                ld hl,(mod_chunk)
                ld (ProtoTailLen),hl
                ld hl,mod_offset
                ld bc,4
                ld a,CMD_MOD_PUT
                ld e,ESP_PUT_WAIT
                call esp_request
                jr c,.fail
                ld a,(ProtoBuf)
                or a
                ld a,ERR_ESP_START
                jr z,.fail              ; 0 — ESP ждала другое смещение
                ld hl,mod_offset
                ld bc,(mod_chunk)
                call add32_bc
                jr .put
.commit:        call esp_link
                jr c,.fail
                ld hl,0
                ld bc,0
                ld a,CMD_MOD_COMMIT
                ld e,ESP_STORE_WAIT
                call esp_request0
                jr c,.fail
                ld a,(ProtoBuf)
                cp 1
                ld a,ERR_ESP_START
                jr nz,.fail
.start:         call esp_link           ; APP_START [имя, 0] — итог int8: 0 — работает
                jr c,.fail
                ld hl,(mod_name)
                call string_length
                inc bc                  ; с нулём
                ld a,CMD_APP_START
                ld e,ESP_START_WAIT
                call esp_request0
                jr c,.fail
                ld a,(ProtoBuf)
                or a
                ld a,ERR_ESP_START
                jr nz,.fail
                ret                     ; C=0
.fail:          call set_error
                scf
                ret

; Страница обмена — в #C000, и новый сеанс канала: перед этим были вызовы
; WC, а с ними и обмены резидента VDAC4 VFS (см. esp_inflate.asm, «ПОЧЕМУ
; ПОСЛЕ ФАЙЛОВЫХ ФУНКЦИЙ»). C=1 — ESP не ответила, A=ERR_ESP_LINK.
esp_link:
                call esp_map
                call esp_session
                ld a,ERR_ESP_LINK
                ret

; Найти файл модуля (mod_name) в /WC/ESP. Выход: C=0 — найден, HL:DE —
; длина; C=1 — нет папки или файла. Активный поток — тот, где он найден.
mod_find:
                ld d,#FD                ; STREAM #FD: служебный поток в каталоге WC
                ld bc,#FFFF
                ld a,57
                call WCAPI
                jr z,.wc
                call wc_clone_streams   ; старый WC: том активной панели
                ld d,#FF                ; корень тома
                ld bc,#FFFF
                ld a,57
                call WCAPI
                ld hl,mod_dir_wc
                ld a,#10
                call make_query
                call wc_fentry
                jr z,.missing
                call wc_gdir
.wc:            ld hl,mod_dir_esp
                ld a,#10
                call make_query
                call wc_fentry
                jr z,.missing
                call wc_gdir
                ld hl,(mod_name)
                xor a
                call make_query
                call wc_fentry
                jr z,.missing
                or a                    ; HL:DE — длина файла
                ret
.missing:       scf
                ret

mod_dir_wc:     DB "wc",0
mod_dir_esp:    DB "esp",0
name_unzip4:    DB "UNZIP4.ELF",0
name_unrar4:    DB "UNRAR4.ELF",0

mod_name:       DW 0                    ; имя модуля (8.3 с нулём)
mod_missing:    DB 0                    ; код ошибки «нет модуля»
mod_size:       DD 0                    ; длина файла модуля
mod_offset:     DD 0                    ; сколько уже передано
mod_left:       DD 0                    ; сколько осталось
mod_chunk:      DW 0                    ; кусок этого MOD_PUT
mod_entry:      DS 32                   ; запись каталога (TENTRY): время, дата
mod_query:      DS 9+13                 ; запрос MOD_QUERY

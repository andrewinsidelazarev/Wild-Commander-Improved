; Служебная страница сверки SD-ZC (после SDZC_GUARD.INC: его константы).
; Физическая страница ZG_PAGE, на время вызова — в окне #C000, прерывания
; закрыты (ZCC_SERVICE). Окно 0 при этом — страница контекста: буфер, драйвер
; и его переменные читаются прямо.
;
; Раскладка: код — с ZG_BASE; теги — ZG_TAGS (16 по 8 байт); копии секторов —
; ZG_SLOTS (16 по 512 байт); таблицы CRC16 — ZG_TABLE_HI и ZG_TABLE_LO.
; Тег: +0 — 0 (пусто) или CS слота карты с битом 7; +1..+4 — номер сектора;
; +5, +6 — CRC карты (старший, младший); +7 — запас.
; Копий 8 для секторов FAT (буфер SECBU) и 8 для остальных: сектор FAT живёт
; в SECBU долго, и поиск по каталогу не должен вытеснять его копию. Внутри
; класса — тот же сектор на своё место, иначе по кругу.

ZG_TAGS                 EQU ZG_BASE+#0300
ZG_TAG_SIZE             EQU 8
ZG_CLASS                EQU 8                   ; копий в классе
ZG_SLOTS                EQU ZG_BASE+#0400
ZG_TABLE_HI             EQU ZG_BASE+#2400
ZG_TABLE_LO             EQU ZG_TABLE_HI+#0100
ZG_FAT_BUFFER           EQU #30                 ; старший байт SECBU

        ASSERT low ZG_TAGS == 0 && low ZG_SLOTS == 0 && low ZG_TABLE_HI == 0
        ASSERT ZG_SLOTS+2*ZG_CLASS*512 <= ZG_TABLE_HI

        ORG ZG_BASE
        DB ZG_MAGIC
        ASSERT $ == ZG_ENTRY
        JR ZG_DISPATCH
        ASSERT $ == ZG_INIT_ENTRY

; Установка (страница в окне #C000): теги и переменные — пусто, таблицы CRC.
; Зовёт установщик FILEX сразу после копирования образа.
ZG_INIT:
        LD HL,ZG_TAGS
        XOR A
.clear:
        LD (HL),A
        INC L
        JR NZ,.clear
        LD (ZG_SEEN),A
        LD (ZG_NEXT),A
        LD (ZG_NEXT+1),A
        LD BC,ZG_TABLE_HI
.entry:
        LD D,C
        LD E,0
        LD L,8
.bit:
        SLA E
        RL D
        JR NC,.clean
        LD A,D
        XOR #10
        LD D,A
        LD A,E
        XOR #21
        LD E,A
.clean:
        DEC L
        JR NZ,.bit
        LD A,D
        LD (BC),A
        INC B
        LD A,E
        LD (BC),A
        DEC B
        INC C
        JR NZ,.entry
        RET

; HL, DE — как у ZCC_SERVICE на входе; что делать — ZCC_FUNC.
ZG_DISPATCH:
        LD A,(ZCC_FUNC)
        OR A
        JR NZ,ZG_CHECK

; Запомнить сектор: HL — за сектором в буфере окна 0, DE — CRC карты.
ZG_REMEMBER:
        PUSH DE
        DEC H
        DEC H                                   ; начало сектора
        PUSH HL
        LD A,(ZCC_INDEX)
        CALL ZG_SET_KEY
        POP DE
        PUSH DE                                 ; буфер
        LD HL,ZG_TAGS
        LD C,0
        LD A,D
        CP ZG_FAT_BUFFER
        JR Z,.class
        LD L,ZG_CLASS*ZG_TAG_SIZE
        INC C
.class:
        PUSH BC
        PUSH HL
        LD B,ZG_CLASS
        CALL ZG_FIND
        POP DE                                  ; первый тег класса
        POP BC
        JR Z,.tag                               ; сектор уже есть: на его место
        LD HL,ZG_NEXT
        LD B,0
        ADD HL,BC
        LD A,(HL)
        INC A
        AND ZG_CLASS-1
        LD (HL),A
        ADD A,A
        ADD A,A
        ADD A,A
        ADD A,E
        LD L,A
        LD H,D
.tag:
        LD (HL),0                               ; пока идёт копия, тег пуст
        CALL ZG_SLOT_HIGH
        SUB high ZG_BASE
        LD C,A                                  ; смещение копии в странице
        POP DE                                  ; буфер
        PUSH HL
        CALL ZG_COPY
        POP DE                                  ; тег
        LD HL,ZG_KEY
        LD BC,5
        LDIR
        POP BC                                  ; CRC карты
        LD A,B
        LD (DE),A
        INC DE
        LD A,C
        LD (DE),A
        RET

; Сверить перед записью: секторы BLKNUM .. BLKNUM+ZCC_COUNT-1.
ZG_CHECK:
        XOR A
.sector:
        PUSH AF
        CALL ZG_SET_KEY
        LD HL,ZG_TAGS
        LD B,2*ZG_CLASS
        CALL ZG_FIND
        CALL Z,ZG_VERIFY
        POP AF
        INC A
        LD HL,ZCC_COUNT
        CP (HL)
        JR NZ,.sector
        RET

; Копия найдена (HL — тег): её сумма против CRC карты. Тег гасится: сектор
; на карте сейчас сменится, а следующая его запись пойдёт уже из памяти.
; Источник без суммы (эмулятор шлёт #FF #FF или 00 00) — пока ни одна
; настоящая сумма не сошлась (ZG_SEEN), расхождение с такой «суммой» — не
; отказ; у настоящей карты 0000 — честная сумма сектора из нулей.
ZG_VERIFY:
        LD (HL),0
        PUSH HL
        CALL ZG_SLOT_HIGH
        LD H,A
        LD L,0
        CALL ZG_CRC                             ; DE — сумма копии
        POP HL
        LD A,L
        ADD A,5
        LD L,A
        LD B,(HL)
        INC HL
        LD C,(HL)                               ; BC — CRC карты
        LD A,B
        XOR D
        JR NZ,.differ
        LD A,C
        XOR E
        JR NZ,.differ
        CALL ZG_TRIVIAL
        RET Z
        LD A,1
        LD (ZG_SEEN),A
        RET
.differ:
        CALL ZG_TRIVIAL
        JR NZ,.bad
        LD A,(ZG_SEEN)
        OR A
        RET Z
.bad:
        LD A,1
        LD (ZCC_RESULT),A
        RET

; Z — BC равно #0000 или #FFFF.
ZG_TRIVIAL:
        LD A,B
        CP C
        RET NZ
        INC A
        AND #FE
        RET

; Старший байт адреса копии по тегу HL (теги — с начала страницы адресов).
ZG_SLOT_HIGH:
        LD A,L
        RRCA
        RRCA                                    ; номер тега * 2
        ADD A,high ZG_SLOTS
        RET

; Ключ ZG_KEY: CS слота и номер сектора BLKNUM+A.
ZG_SET_KEY:
        LD HL,(ZCC_BLKNUM)
        LD E,A
        LD D,0
        ADD HL,DE
        LD (ZG_KEY+1),HL
        LD HL,(ZCC_BLKNUM+2)
        JR NC,.high
        INC HL
.high:
        LD (ZG_KEY+3),HL
        LD A,(ZCC_CS_OPERAND)
        OR #80
        LD (ZG_KEY),A
        RET

; Тег с ключом ZG_KEY среди B тегов от HL. Z — найден, HL — он; NZ — нет.
ZG_FIND:
        PUSH HL
        PUSH BC
        LD DE,ZG_KEY
        LD B,5
.byte:
        LD A,(DE)
        CP (HL)
        JR NZ,.other
        INC DE
        INC HL
        DJNZ .byte
.other:
        POP BC
        POP HL
        RET Z
        LD A,L
        ADD A,ZG_TAG_SIZE
        LD L,A
        DJNZ ZG_FIND
        INC B                                   ; NZ
        RET

; DMA: 512 байт из буфера окна 0 (DE, страница — тень #6000, как у драйвера)
; в копию со смещением C*256 в служебной странице. Ждёт конца.
ZG_COPY:
        LD H,C
        LD BC,#27AF
.idle:
        IN A,(C)
        RLA
        JR C,.idle
        LD A,(#6000)
        LD B,#1C
        OUT (C),A                               ; источник: страница
        DEC B
        OUT (C),D                               ; смещение, старший
        DEC B
        OUT (C),E                               ; младший
        LD A,ZG_PAGE
        LD B,#1F
        OUT (C),A                               ; приёмник: страница
        DEC B
        OUT (C),H
        XOR A
        DEC B
        OUT (C),A
        LD B,#28
        OUT (C),A                               ; одна пачка
        DEC A
        LD B,#26
        OUT (C),A                               ; 256 слов
        LD A,1
        INC B
        OUT (C),A                               ; ОЗУ -> ОЗУ, запуск
.busy:
        IN A,(C)
        RLA
        JR C,.busy
        RET

; DE = CRC16 512 байт от HL (L=0) по таблицам.
ZG_CRC:
        LD DE,0
        LD B,high ZG_TABLE_HI
        CALL .page
.page:
        LD A,(HL)
        XOR D
        LD C,A
        LD A,(BC)
        XOR E
        LD D,A
        INC B
        LD A,(BC)
        LD E,A
        DEC B
        INC L
        JR NZ,.page
        INC H
        RET

ZG_KEY:         DS 5,0                          ; CS с битом 7, номер сектора
ZG_NEXT:        DB 0,0                          ; очередь класса: FAT, остальные
ZG_SEEN:        DB 0                            ; ≠0 — настоящая сумма уже сходилась
ZG_IMAGE_END:
        ASSERT ZG_IMAGE_END <= ZG_TAGS, код служебной страницы налез на теги

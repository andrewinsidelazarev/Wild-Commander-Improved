; Сверка служебного сектора перед обратной записью — штатный драйвер SD-ZC
; (DOSpSDZC35) с тремя правками входов и кодом за его образом.
;
; Карта после 512 байт сектора шлёт CRC16 (x^16+x^12+x^5+1, начало 0, старший
; байт первым). Штатный драйвер эти два байта читает и выбрасывает: сбитый по
; дороге бит не виден. WC читает сектор каталога или FAT, правит в нём запись
; и пишет сектор обратно — так сбой чтения становится порчей на карте.
;
; Считать сумму при каждом чтении дорого (на 14 МГц сектор читается за
; 0,67 мс, сумма считается 8 мс), а поиск имени читает каталог по сектору.
; Поэтому: сектор, прочитанный в рабочий буфер WildDOS (#2000..#3FFF страницы
; контекста — SECBU, LOBU, LOBU2 и буфер старшего сектора каталога),
; копируется DMA в служебную страницу вместе с CRC карты; сумма копии
; считается, только когда этот сектор пишут обратно (запись из буфера окна 0).
; Не сошлась — прочитано было с ошибкой: запись не выполняется, ABT=1 (отказ
; носителя). Сектор, который не пишут, не проверяется: чтение файлов, списки
; каталога и поиск идут как прежде.
;
; Здесь — часть в странице контекста, сразу за образом штатного драйвера
; (#3800..#3C8B); зона до #3D61 принадлежит драйверу (её занимает более
; длинный образ SD NeoGS). Правки образа по 4 байта (остальное байт в байт):
;   ZCC_PATCH_READ   #38E4  RDDSE: LD DE,(BLKNUM)        -> JP ZCC_RDDSE  : NOP
;   ZCC_PATCH_SECTOR #398D  READS: IN A,(C) : IN A,(C)   -> CALL ZCC_SECTOR : NOP
;   ZCC_PATCH_WRITE  #390E  SDDSE: LD DE,(BLKNUM)        -> JP ZCC_SDDSE  : NOP
; Служебная страница (SDZC_GUARD_PAGE.INC) — в окне #C000 на время вызова,
; при закрытых прерываниях; страница окна и IFF вызывающего возвращаются.

ZCC_BASE                EQU #3C8C
ZCC_LIMIT               EQU #3D62               ; конец образа SD NeoGS
ZCC_PATCH_READ          EQU #38E4
ZCC_READ_BODY           EQU #38E8
ZCC_PATCH_SECTOR        EQU #398D
ZCC_PATCH_WRITE         EQU #390E
ZCC_WRITE_BODY          EQU #3912
ZCC_BLKNUM              EQU #38D0               ; позиция обмена — номер сектора (PROZ)
ZCC_CS_OPERAND          EQU #3B39               ; CS слота карты (SELDEV)
ZCC_ABT                 EQU #384A
ZCC_PAGE_PORT           EQU #13AF               ; страница окна #C000, читается
ZCC_TICKS               EQU #6009               ; счётчик кадров обработчика WC

ZG_BASE                 EQU #C000
ZG_MAGIC                EQU #5D
ZG_ENTRY                EQU ZG_BASE+1           ; вызов сверки (ZCC_FUNC)
ZG_INIT_ENTRY           EQU ZG_BASE+3           ; установка: теги, таблицы CRC

        ORG ZCC_BASE

; RDDSE: A — число секторов, HL — буфер. Счёт секторов вызова — с нуля.
ZCC_RDDSE:
        PUSH AF
        XOR A
        LD (ZCC_INDEX),A
        POP AF
        LD DE,(ZCC_BLKNUM)                      ; команда, на месте которой JP
        JP ZCC_READ_BODY

; После 512 байт сектора (READS, оба пути — DMA и INIR): BC=#0057, HL — за
; сектором. Забирает два байта CRC. Сохраняет HL; AF, BC, DE свободны (READS
; дальше делает POP DE : POP BC : RET, его AF не читают).
ZCC_SECTOR:
        IN D,(C)                                ; CRC карты: старший
        IN E,(C)                                ; младший
        LD A,H
        SUB #22
        CP #1E
        JR NC,.next                             ; сектор не в #2000..#3FFF
        BIT 0,L
        JR NZ,.next                             ; DMA копирует словами
        XOR A                                   ; запомнить сектор
        CALL ZCC_SERVICE
.next:
        PUSH HL
        LD HL,ZCC_INDEX
        INC (HL)
        POP HL
        RET

; SDDSE: A — число секторов, HL — буфер. Запись из окна 0 — сперва сверка
; копий этих секторов; расхождение — записи нет: ABT=1, A=#FF, NZ, и
; SDZC_REFUSED=1 (окно ошибки WC пишет причину вместо «UNKNOWN ERROR!!»).
ZCC_SDDSE:
        LD (ZCC_COUNT),A
        PUSH AF
        LD A,H
        CP #40
        JR NC,.write
        LD A,1                                  ; сверить перед записью
        CALL ZCC_SERVICE
        JR NZ,.refuse
.write:
        POP AF
        LD DE,(ZCC_BLKNUM)                      ; команда, на месте которой JP
        JP ZCC_WRITE_BODY
.refuse:
        POP AF
        LD A,1
        LD (ZCC_ABT),A
        LD (SDZC_REFUSED),A                     ; окно ошибки WC назовёт причину
        LD A,#FF
        OR A
        RET

; Вызов служебной страницы. A — что делать (ZCC_FUNC); HL, DE доходят до
; неё как есть. Выход: Z — можно дальше, NZ — сверка не сошлась. HL, DE, BC
; сохраняются. Ложный ноль LD A,I у NMOS (прерывание принято на самой
; команде) ловит счётчик кадров, как в установщике FILEX.
ZCC_SERVICE:
        LD (ZCC_FUNC),A
        PUSH HL
        PUSH DE
        PUSH BC
        LD A,(ZCC_TICKS)
        LD B,A
        LD A,I
        DI
        LD A,1
        JP PE,.state
        LD A,(ZCC_TICKS)
        SUB B
.state:
        PUSH AF                                 ; A≠0 — прерывания были разрешены
        LD BC,ZCC_PAGE_PORT
        IN A,(C)
        PUSH AF                                 ; страница окна #C000
        LD A,ZG_PAGE
        OUT (C),A
        XOR A
        LD (ZCC_RESULT),A
        LD A,(ZG_BASE)
        CP ZG_MAGIC
        CALL Z,ZG_ENTRY                         ; страницы нет — без сверки
        POP AF
        LD BC,ZCC_PAGE_PORT
        OUT (C),A
        POP AF
        OR A
        JR Z,.closed
        EI
.closed:
        POP BC
        POP DE
        POP HL
        LD A,(ZCC_RESULT)
        OR A
        RET

ZCC_INDEX:      DB 0                            ; номер сектора внутри вызова чтения
ZCC_COUNT:      DB 0                            ; число секторов вызова записи
ZCC_FUNC:       DB 0                            ; 0 — запомнить, 1 — сверить
ZCC_RESULT:     DB 0                            ; ≠0 — сверка не сошлась
ZCC_END:
        ASSERT ZCC_END <= ZCC_LIMIT, сверка SD-ZC вышла за зону драйвера

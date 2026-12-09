; WCFX — исходная подсистема функциональных клавиш и файловых операций,
; точно восстановленная для SJASMPlus. Exact-диапазон: #8531..#9148.
; Основные процедуры:
;   F36 #8531 — обработка Ctrl-команд и выбор сортировки;
;   MarkALL/MarkMUL/Mark #8567/#8575/#85B4 — групповая и одиночная отметка;
;   STATUS #8723 — строка состояния и счётчики панели;
;   F12 #87E5 — выбор устройства для левой или правой панели;
;   HELP #8887 — окно справки; COPY #895F — копирование объектов;
;   COPYF/DIRCOPY #8AA6/#8BB8 — копирование файла и дерева каталогов;
;   MkDir/Move/DelFl #8D07/#8D89/#8E7C — создание, перенос и удаление;
;   DLME/ERR0 #906A/#90DE — диалог подтверждения и сообщение об ошибке;
;   F2MENU/EDIT #90FB/#9100 — выбор и запуск редактора.
; Карта ниже закрепляет аппаратные константы и адреса ABI соседних модулей.
; Файл включается в MODULE WCFX, поэтому короткие исторические имена изолированы.

; Общая RAM, буферы и страницы памяти.
FLG     EQU 16
ABT     EQU #6004
CNFv    EQU #600D
PG0     EQU #6000
PGC     EQU #6003
FEP2    EQU #6018
BUX     EQU #5E00
WINDC   EQU #5E80
TXTBU   EQU #5EA0
LOBU    EQU #B000
BUFPG   EQU #08
TVBPG   EQU #20
PLHPG   EQU #60

; Точки входа MD20, PS2P, WCIF и WCVLS.
F1      EQU #749E
F2      EQU #74A2
F3      EQU #74A6
F4      EQU #74AA
F5      EQU #74AE
F6      EQU #74B2
ESC     EQU #749A
CURSER  EQU #7CF2
PRWOW   EQU #792C
RRESB   EQU #7ACE
YN      EQU #6673
CrDN    EQU #6285
CrUP    EQU #628E
Gwe     EQU #634F
ORIGA   EQU #63ED
SWPPAN  EQU #6853
MNGC    EQU #68C1
NOPING  EQU #6999
PDITN   EQU #6CE7
CLONE   EQU #6E83
CLPG    EQU #6E98
SAVECD  EQU #6F20
LOADCD  EQU #6F26
FENTRY  EQU #6F2C
GFILE   EQU #6F52
GDIR    EQU #6F58
MKfile  EQU #6F5E
MKdir   EQU #6F7B
FNDELFL EQU #6F81
NYAA    EQU #70A3

; Стабильный runtime-API WildDOS.
GIPAG   EQU #4012
LOAD512 EQU #4015
SAVE512 EQU #4018
GLSTCAT EQU #401E
TLSTCAT EQU #4021
DELFL   EQU #403F
RENAM   EQU #4042
NXTETY  EQU #4057
NXTETY2 EQU #405A

;---------------------------------------
F36     CALL F3:LD A,1:JR NZ,SBN
        CALL F4:LD A,2:JR NZ,SBN
; Claude - 2026-09-24 - begin
        JP F36_MORE                     ; Ctrl+F6 и новый Ctrl+F5 — за STATUS
        DS 4,0                          ; адреса дальше в WCFX зафиксированы
F36_KEYS
; Claude - 2026-09-24 - end
        CALL CLAVA:JR Z,F36E
        CP "r":CALL Z,SEXY
        CP "a":CALL Z,MarkALL

F36E    LD A,1:OR A
        RET

SBN     CP (IX+35):JR NZ,$+3:XOR A
        LD (IX+35),A
        CALL SEXY
        JR F36E

;---------------------------------------
MarkALL LD A,#F6,(NOTXOR),A:CALL MarkMUL
        LD A,#EE,(NOTXOR),A
        RET
;---------------------------------------
MarkMUL LD HL,0-1,(MMU+1),HL
MMU     LD HL,0:INC HL
        LD (MMU+1),HL
        CALL GETen,MK:JR C,MEND,Z,MMU
        EX DE,HL
        LD DE,0-FLG:ADD HL,DE
        LD A,(HL)
NOTXOR  XOR 1:LD (HL),A
        JR MMU

MEND    CALL WLIT
        JP CURSOR
;---------------------------------------
MK      EXA:LD A,H:OR L:SCF:RET Z
        EXA:RET NZ
        PUSH DE
        POP HL
        INC HL:LD A,(HL):XOR ".":RET NZ
        INC HL:LD A,(HL):XOR ".":RET NZ
        INC HL:LD A,(HL):OR A
        RET
;-------
Mark    CALL GETEN,MK:RET Z
        EX DE,HL
        LD DE,0-FLG:ADD HL,DE
        LD A,(HL):XOR 1:LD (HL),A

        LD L,(IX+16)
        LD H,(IX+17)
        PUSH HL
        CALL CRDN
        POP HL
        LD E,(IX+16)
        LD D,(IX+17):OR A:SBC HL,DE
        RET NZ
        CALL CURSER,WLIT
        JP CURSOR

IMrk    ; Снять отметку с единственного объекта.
        CALL GETEN,MK:RET Z
        EX DE,HL
        LD DE,0-FLG:ADD HL,DE
        LD A,(HL):XOR 1:LD (HL),A
        CALL WLIT
        XOR A:LD (MRCT+1),A
        INC A:LD (MRCT),A; Число отмеченных объектов.
        RET

MARKSRH LD HL,0:XOR A:LD (ABT),A
        EXX:LD BC,0
RKSRH   EXX
RKSR1   LD (MRRN),HL:CALL Gwe:JR Z,ERK
        LD A,(HL):BIT 0,A
        LD HL,(MRRN):INC HL:JR Z,RKSR1
        EXX
        INC BC
        JP RKSRH

ERK     EXX
        LD HL,0
        LD (MRRN),HL
        LD (MRCT),BC
        LD A,B:OR C
        RET
;---------------------------------------
DEL64
        LD B,6
DEL64_LOOP
        SRL D:RR E,H,L
        DJNZ DEL64_LOOP
        RET

DLT4PCH LD BC,(PBSTH+1),A,B:OR C
        LD BC,(PBSTL+1):OR B,C:RET Z

DELIT4P LD IX,0-1
NAZE    OR A
PBSTH   LD BC,0:INC IX
        EX DE,HL:SBC HL,BC:JR C,ND
PBSTL   LD BC,0
        EX DE,HL:SBC HL,BC:JR NC,PBSTH
        DEC DE
        LD A,D:INC A:JR NZ,NAZE
        LD A,E:INC A:JR NZ,NAZE
        INC DE

        ADD HL,BC
        EX DE,HL
        LD BC,(PBSTH+1)
ND      ADD HL,BC
        EX DE,HL
        PUSH IX
        POP BC
        LD A,C:ADD A,#30
        RET

DECZON4 ; Вход: [DE,HL] — 32-битное целое; DE' — адрес строки.
;         Выход: десятичная строка длиной 10 символов.

        LD BC,#CA00,(PBSTL+1),BC
        LD BC,#3B9A,(PBSTH+1),BC
        CALL DELIT4P
        EXX:LD (DE),A:INC DE:EXX

        LD BC,#E100,(PBSTL+1),BC
        LD BC,#05F5,(PBSTH+1),BC
        CALL DELIT4P
        EXX:LD (DE),A:INC DE:EXX

        LD BC,#9680,(PBSTL+1),BC
        LD BC,#0098,(PBSTH+1),BC
        CALL DELIT4P
        EXX:LD (DE),A:INC DE:EXX

        LD BC,#4240,(PBSTL+1),BC
        LD BC,#000F,(PBSTH+1),BC
        CALL DELIT4P
        EXX:LD (DE),A:INC DE:EXX

        LD BC,#86A0,(PBSTL+1),BC
        LD BC,#0001,(PBSTH+1),BC
        CALL DELIT4P
        EXX:LD (DE),A:INC DE:EXX
;-------
DECZON2 LD BC,10000,(PBSTL+1),BC
        LD BC,0,(PBSTH+1),BC
        CALL DELIT4P
        PUSH HL
        EXX:LD (DE),A:INC DE
        POP HL
DECZ2   LD BC,1000
        CALL DELIT
        LD (DE),A:INC DE
DECZ1   LD BC,100
        CALL DELIT
        LD (DE),A:INC DE
DECZ    LD C,10
        CALL DELIT
        LD (DE),A:INC DE
        LD C,1
        CALL DELIT
        LD (DE),A:INC DE
        RET
;-------
DELIT   LD A,#FF
        OR A
DLIT    INC A
        SBC HL,BC:JP NC,DLIT
        ADD HL,BC,A,#30
        RET
;---------------------------------------
STATUS  XOR A:LD HL,STUS:CP (HL):RET Z
        LD (HL),A

        LD E,(IX+18)
        LD D,(IX+19)
        CALL PBINIT
        LD L,(IX+16)
        LD H,(IX+17)
        CALL PBPRINT

        CALL WCINI.ARAP
        LD A,(IX+10):CP 2:RET NZ

        CALL GETEN

        EXA
        LD A,(DE):OR A
        LD A," ":JR Z,$+4:LD A,"."
        INC HL
        PUSH HL
        LD HL,ENTRY,DE,LOBU,BC,8:LDIR
        LD (DE),A:INC DE
        POP HL
        LD C,3:LDIR
        LD A," ",(DE),A:INC DE
; Claude - 2026-09-24 - begin
; Дальше строки — размер или <DIR>, дата и время изменения — собирает функция
; расширения WildDOS (STATUS_TAIL). HL стоит на элементе+4: время и дата
; элемента лежат на +8..+11, и их надо положить за строку, пока страница
; списка ещё видна в окне #C000 — шлюз расширения её на время подменит.
STATUS_TAIL_START
        LD BC,8:ADD HL,BC
        LD DE,LOBU+44,C,4:LDIR
        EXA                                     ; Z — каталог
        CALL @WDOS.EXTENSION_GATE
        DB @WDOS_EXT.ID_STATUS_TAIL

        LD A,(IX+4):SUB 2:LD C,A                ; во всю панель: 38 или 43 знака
        LD A,(IX+5):SUB 2
        LD HL,LOBU,D,A,E,1,B,0:JP PRSRW

; Сортировка панели: Ctrl+F6 — по размеру, Ctrl+F5 — по дате изменения,
; новые сверху, как в Norton Commander (Ctrl+F3/F4 — в самой F36).
F36_MORE
        CALL F6:LD A,3:JP NZ,SBN
        CALL F5:LD A,4:JP NZ,SBN
        JP F36_KEYS

; Claude - 2026-09-25 - begin
; Начало DIRCOPY: как прежде, запомнить каталог панели назначения в ERRR, затем
; проверить, не лежит ли он внутри копируемого каталога (WCINI.DIRCOPY_INSIDE).
; Панели на разных устройствах — разные тома, копия в себя там невозможна.
; Выход: CF=1 — отказ, сообщение уже показано; CF=0 — копировать. Активна
; снова панель-источник, каталоги обеих панелей прежние.
DIRCOPY_GUARD
        CALL SWPPAND
        LD DE,ERRR:CALL TLSTCAT
        LD A,(WINDOW+#1D):LD HL,WINDO2+#1D
        XOR (HL)                                ; Z — тот же том; CF=0
        LD C,A                                  ; при Z — 0: предел шагов
        CALL Z,WCINI.DIRCOPY_INSIDE
        PUSH AF:CALL SWPPAND:POP AF
        RET NC
        LD HL,TERIN:CALL ERR0
        SCF
        RET
; Claude - 2026-09-25 - end

; Claude - 2026-09-27 - begin
; FC_LOOP (из WCINI.CP_SOURCE, F5 файла): цепочка источника проверяется
; порциями (ID_FILE_CHAIN). CF=1 — проверена очередная порция (до 1024): шлюз
; вернул прерывания, EI:HALT отдаёт кадр обработчику IM2 (клавиши, таймер,
; часы), A=1 — продолжить (Codex R28-02: обход файла в гигабайт шёл десятки
; секунд одним вызовом при DI). Z — цепочка цела, GFILE; иначе — порча
; (WCINI.CP_BAD: «UNKNOWN ERROR!!»).
FC_WAIT EI:HALT
FC_LOOP CALL @WDOS.EXTENSION_GATE
        DB @WDOS_EXT.ID_FILE_CHAIN
        JR C,FC_WAIT
        JP Z,GFILE
        JP WCINI.CP_BAD
; Claude - 2026-09-27 - end

        ; Прежний перевод размера и разделители тысяч занимали здесь больше:
        ; адреса дальше в WCFX зафиксированы, поэтому место остаётся свободным.
        DS STATUS_TAIL_START+108-$,0
        ASSERT $ == STATUS_TAIL_START+108, хвост STATUS сдвинул WCFX
; Claude - 2026-09-24 - end
;-------
R2B2    CALL ENKE:JP NZ,WCVW.EXTZEL
        CALL F3:JP NZ,WCVW.EXTZEL
        LD A,1:OR A
        RET
;-------
F12     CALL F1:JR NZ,SLM
        CALL F2:JR NZ,SRM
        JR BER
;-------
SLM     LD HL,WINDOW:JR $+5
SRM     LD HL,WINDO2

        CALL SXM:INC B:JR Z,BER
        PUSH IX
        LD IX,(IXHL),(IX+29),A,(IX+28),0
        CALL DRACT,ORIGA
        POP IX
        CALL DRACT

BER     LD A,1:OR A
        RET
;-------
SXM     ; Вход: HL — описание окна, IX — текущее окно.
;         Выход: A — позиция курсора минус один.

        PUSH IX
        PUSH HL:CALL CURSER:POP HL
        LD (IXHL),HL
        PUSH HL
        POP IY
        LD IX,DSWND

        LD A,(IY+2):ADD A,2:LD (IX+2),A
        LD A,(IY+3):ADD A,2:LD (IX+3),A

        LD A,(IY+29)
        CP 6:JR NZ,AMC4
        LD A,2:JR AMC5
AMC4    CP 2:JR C,$+3:INC A
AMC5    INC A:LD (IX+12),A
        CALL PRWOW

SMC     EI:HALT:CALL CURSOR
        CALL UPPP,NZ,CrUP
        CALL DWWW,NZ,CrDN

        CALL ESC:LD B,#FF:JR NZ,AMC
        CALL ENKE:JR Z,SMC
        LD B,0
AMC     PUSH BC
        CALL RRESB
        POP BC
        LD A,(IX+12):DEC A
        CP 2:JR NZ,AMC3
        LD A,6+1
AMC3    JR C,AMC2:DEC A
AMC2    POP IX
        RET
;---------------------------------------
HELP    PUSH IX
        LD IX,HPWND:CALL PRWOW

        CALL Confa

        CALL USPO
        CALL NUSP

        CALL RRESB
        POP IX
        RET
;-------
Confa   CALL FROZEN
        LD HL,LOBU+16,B,32:CALL NOPING
        LD HL,LOBU,DE,LOBU+16,C,12:LDIR
        CALL ROZEN

        LD HL,LOBU+16,DE,#0307,BC,28:CALL PRSRW
        LD A,%01110001:CALL PRIAT
        LD HL,WCINI.IVD,DE,LOBU,BC,14:LDIR
        LD A,(CNFv)
        LD HL,WCINI.IVDy
        OR A:JR NZ,$+5:LD HL,WCINI.IVDn
        LD C,8:LDIR
        LD HL,LOBU,DE,#040B,BC,22:CALL PRSRW
        LD A,%01110000:JP PRIAT
;-------
ROZEN   LD A,(HL):AND %00011111
        PUSH HL
        LD L,A,H,0
        CALL DECZ:LD A,".",(DE),A:INC DE
        POP HL

        LD A,(HL):INC HL
        SRL (HL):RRA
 .4      SRL A
        PUSH HL:LD L,A,H,0:CALL DECZ
        POP HL
        EX DE,HL
        LD (HL),".":INC HL
        LD (HL),"2":INC HL
        LD (HL),"0":INC HL
        EX DE,HL

        LD A,(HL):AND %00111111
        PUSH HL:LD L,A,H,0:CALL DECZ
        POP HL
        BIT 6,(HL):RET NZ
        INC DE
        LD HL,BETA,BC,4:LDIR
        RET
;-------
FROZEN  LD BC,#DFF7,A,#F0,E,A:OUT (C),A
        LD B,#BF:XOR A:OUT (C),A

        LD HL,LOBU
FRZ     LD B,#BF:INI:INC E:JR Z,FrZ
        LD B,#DF:OUT (C),E
        JR FRZ
FrZ     LD B,#BF,A,2:OUT (C),A
        RET
;---------------------------------------
COPY    CALL CURSER
        CALL MARKSRH,Z,IMrk:RET Z

        CALL CPDI

TERM    CALL SWPPAND
        LD DE,BRRR:CALL TLSTCAT
        CALL PANELI,FOLD
        JP SWPPAND
;*******
CPDI    PUSH IX
        LD IX,F5WND:CALL PRWOW
        LD HL,TXT8,DE,#0000:CALL TXTPR

        LD HL,(MRCT)
        LD DE,TXTD7:CALL DECZ2
        LD HL,TXT9,DE,#020A:CALL TXTPR

        LD A,1:CALL YN
CPM     EI:HALT
        XOR A:CALL YN

        CALL ENKE:JR NZ,CPGO
        CALL ESC:JR Z,CPM

CPet    CALL RRESB
        POP IX
        RET
;-------
; Claude - 2026-09-26 - begin
; Выбрана [OK]: диалог F5 закрывается, открывается одно окно хода на всю
; операцию — «Copying started...» (WCINI.CP_GO). Длина та же.
CPGO    CALL WCINI.CP_GO:JR NZ,CPet
; Claude - 2026-09-26 - end
        POP IX
; Claude - 2026-09-27 - begin
        ; Файлы операции — заранее (WCINI.CP_COUNT, выход HL=0): окно хода
        ; ведёт «<n of M>» по файлам, а не по объектам панели. Длина та же.
        CALL WCINI.CP_COUNT
        DS 2,0
; Claude - 2026-09-27 - end
LENIN   PUSH HL
        CALL GETen
        EXA:LD A,H:OR L:JR Z,CPgo
        EXA:BIT 0,(HL):LD (HL),0
        CALL NZ,COPYF:JR NZ,CPgo
        POP HL
        INC HL
        JR LENIN

CPgo    POP HL
        PUSH IX
; Claude - 2026-09-26 - begin
        CALL WCINI.CP_CLOSE                     ; окно хода (диалог закрыл CP_GO)
        DS 4,0
; Claude - 2026-09-26 - end
        POP IX

        JP WLIT
;*******
FLOF    CALL NAMEBG

        XOR A
        LD DE,LOBU+512
; Claude - 2026-09-26 - begin
        ; Имя — до 56 знаков: в окне хода оно идёт за «Copying » (WCINI.CP_NAME).
        LD BC,#38FF
; Claude - 2026-09-26 - end
FLOf    LDI:CP (HL):JR Z,$+4:DJNZ FLOf
        LD A,B:OR A
        EX DE,HL:CALL NZ,NOPING

        PUSH IX
        LD IX,F5WND

        LD HL,(MRRN):INC HL:LD (MRRN),HL
        LD DE,TXT10+2:CALL DECZ2
        LD HL,(MRCT)
        LD DE,TXT10+8+2:CALL DECZ2
; Claude - 2026-09-26 - begin
        ; F5 и F8 — имя и «<i of N>» в окно хода (WCINI.CP_FLOF, выход NZ).
        ; Окна хода нет — как прежде в диалог F5WND: CP_FLOF вернула Z и
        ; HL=TXTBU, B=32 для очистки строки 2. Длина прежняя.
        CALL WCINI.CP_FLOF:JR NZ,FLOF_SHOWN
; Claude - 2026-09-26 - end
        PUSH HL:CALL NOPING
        POP HL:LD DE,#0201,BC,32:CALL PRSRW
        LD HL,TXT10,DE,#0200:CALL TXTPR

        LD HL,LOBU+512
        LD DE,#0101,BC,#26:CALL PRSRW
        LD A,%01110000:CALL PRIAT
FLOF_SHOWN
        POP IX

        LD A,(ABT):OR A
        RET

NAMEBG  EX DE,HL
        LD DE,LOBU+4
        LD A,(HL):CPL:AND #10:LD (DE),A
        INC HL,DE
        PUSH HL:LD BC,256:LDIR
        POP HL
        RET
;---------------------------------------
FEEM    DEC A:LD HL,TER2B:RET Z
        DEC A:LD HL,TER2C:RET Z
        DEC A:LD HL,TER2D:RET Z
        DEC A:LD HL,TER2D:RET Z
        CP 8-4:LD HL,TER2A:RET Z
        CP 16-4:LD HL,TER2:RET Z
        LD HL,TER2X
        RET
;-------
RER0    CALL FEEM:JP ERR0
;-------
CE1     LD HL,TER2A
        JR CE0
CER0    CALL FEEM
        PUSH HL:CALL SWPPAND
        POP HL
CE0     CALL ERR0
CEX     XOR A:INC A
        RET
;-------
COPYF   OR A:JP Z,DIRCOPY
        CALL FLOF,NZ,ABME:JR NZ,CEX
        LD HL,0,A,3
; Claude - 2026-09-26 - begin
; Окно хода открыто на всю операцию (WCINI.CP_GO), описатель PBWND больше не
; меняется: A=4 — файл копируемого каталога, его имя (HL) — в окно (CP_FILE).
COPYFD  CALL WCINI.CP_FILE
        DS 3,0
; Claude - 2026-09-26 - end
        LD HL,LOBU+4
        CALL FENTRY:JR Z,CE1
        LD A,(LOBU+4),(LOBU),A
        LD (LOBU+1),HL
        LD (LOBU+3),DE
; Claude - 2026-09-27 - begin
        ; Прежде «CALL GFILE»: цепочка источника до создания копии проверяется
        ; целиком (WCINI.CP_SOURCE, ID_FILE_CHAIN). Длина та же.
        CALL WCINI.CP_SOURCE
; Claude - 2026-09-27 - end

        CALL SWPPAND

        LD HL,LOBU
        CALL MKfile:JR NZ,CER0

        LD A,BUFPG:CALL MNGC
        PUSH IX
        LD A,(PGC)
        PUSH AF
; Claude - 2026-09-26 - begin
        DS 7,0                                  ; прежде PRWOW(PBWND) на каждый файл
; Claude - 2026-09-26 - end
        LD HL,(ENTRY+28)
        LD DE,(ENTRY+30)
        CALL DEL64
        LD (PBSTL+1),HL
        LD (PBSTH+1),DE
        LD HL,0,(PBNOW),HL,(PBNOW+2),HL
        POP AF:CALL MNGC
        POP IX
SVNG    CALL COPY_CHUNK
        LD A,B:OR A:JR Z,COPYF_DATA_DONE
        PUSH BC
        CALL PBPR

        CALL SWPPAND
        LD HL,#C000
        POP BC:PUSH BC
; Claude - 2026-09-25 - begin
        ; Обёртки проверяют CF: отказ чтения или записи прерывает COPYF и
        ; пытается удалить недописанную копию (WDOS.COPY_LOAD, COPY_SAVE,
        ; отказ — COPY_FAIL).
        CALL @WDOS.COPY_LOAD

        CALL SWPPAND
        LD HL,#C000
        POP BC:PUSH BC
        CALL COPY_SAVE
; Claude - 2026-09-25 - end
        POP BC
        LD A,C:OR A:JR Z,SVNG

COPYF_DATA_DONE
; Claude - 2026-09-26 - begin
        CALL WCINI.CP_DONE                      ; доля файла полная, окно не закрывать
; Claude - 2026-09-26 - end
        CALL SWPPAND
        XOR A
        RET
; Claude - 2026-09-27 - begin
; COPY_SAVE — обёртка SAVE512 цикла F5 (прежде WDOS.COPY_SAVE в ядре: то место
; ушло под хвост MKFILE, MKSG вне шлюза). Отказ (CF=1) — @COPY_FAIL в MD20.
; Стоит на месте прежних восьми пустых байт после CP_DONE: длина COPYF та же.
COPY_SAVE
        CALL @WDOS.SAVE512                      ; контекст назначения
        RET NC
        JP @COPY_FAIL
        DS 1,0
; Claude - 2026-09-27 - end

; Выбрать следующий логический фрагмент COPYF. LOBU+1 хранит оставшиеся
; байты исходного файла: B=1..32 — число секторов текущего прохода,
; C=0 — после него есть ещё данные, C=1 — это последний проход.
; Для пустого файла возвращаются B=0/C=1, поэтому LOAD512 с B=0 невозможен.
COPY_CHUNK
        LD HL,(LOBU+1),DE,(LOBU+3)
        LD A,D:OR E:JR NZ,COPY_CHUNK_FULL
        LD A,H:CP #40:JR C,COPY_CHUNK_LAST,NZ,COPY_CHUNK_FULL
        LD A,L:OR A:JR Z,COPY_CHUNK_LAST

COPY_CHUNK_FULL
        LD A,H:SUB #40:LD H,A:JR NC,$+3:DEC DE
        LD (LOBU+1),HL,(LOBU+3),DE
        LD BC,#2000
        RET

COPY_CHUNK_LAST
        LD C,1
        LD A,H:SRL A:LD B,A
        JR C,COPY_CHUNK_ROUND
        LD A,L:OR A:RET Z
COPY_CHUNK_ROUND
        INC B
        RET

; Коды ошибок в B:
;     1 — исходный каталог не найден;
;     2 — не удалось создать каталог назначения;
;     3 — каталог назначения не найден после создания;
;     4 — в исходном каталоге не найдена запись «..»;
;     5 — в каталоге назначения не найдена запись «..»;
;     6 — индекс вышел за границу исходного каталога;
;     7 — имя каталога слишком длинное либо закончился буфер;
;     8 — удаляемый файл не найден;
;   254 — операция отменена пользователем;
;   255 — COPYF уже показал сообщение об ошибке.

FEEM2   LD A,B:DEC A:CP 8:JR C,FEEM2_INDEX
        LD A,8
FEEM2_INDEX
        LD E,A,D,0
        LD HL,FEEM2_LOW:ADD HL,DE:LD L,(HL)
        LD H,high TERC1
        LD A,E:CP 4:RET C
        INC H
        RET
FEEM2_LOW
        DB low TERC1,low TERC2,low TERC3,low TERC4
        DB low TERC5,low TERC6,low TERD7,low TERD8,low TERCU
        ASSERT high TERC1 == #82 && high TERC4 == #82
        ASSERT high TERC5 == #83 && high TERCU == #83

ERALT   PUSH AF,BC
        CALL LOADCD2
        CALL SWPPAND
        CALL LOADCD
        POP BC,AF

ERDCOPY INC B:JR Z,ERSKIPO
        DEC B
        CALL FEEM2,ERR0
ERSKIPO XOR A:INC A
        RET

DIRCOPY CALL FLOF

        CALL SAVECD
; Claude - 2026-09-25 - begin
        ; Каталог назначения — в ERRR, как прежде; копия каталога в собственный
        ; подкаталог отклоняется, сообщение DIRCOPY_GUARD уже показал (B=255).
        CALL DIRCOPY_GUARD
        LD B,255:JP C,ERMAIN
        DS 4,0                                  ; NOP: адреса дальше прежние
; Claude - 2026-09-25 - end

        LD HL,#C000,(DDIRS+1),HL
;!!!
ZANOVOC CALL RECBUF
        LD DE,2
        LD (HL),E:INC L
        LD (HL),D

        LD HL,LOBU+4
; Claude - 2026-09-27 - begin
        ; Прежде «CALL FENTRY»: каталог с первым кластером 0 GDIR открывал как
        ; корень (WCINI.CP_ENTER — отказ). Длина та же.
        CALL WCINI.CP_ENTER:LD B,1:JP Z,ERMAIN
; Claude - 2026-09-27 - end
        CALL GDIR

        CALL SWPPAND
        LD HL,LOBU+4
        PUSH HL
        INC HL:CALL MKdir
        POP HL:LD B,2:JR NZ,ERALT
        CALL FENTRY:LD B,3:JR Z,ERALT
        CALL GDIR
        CALL SWPPAND

        CALL CLONEZ
        LD DE,LOBU+1024
        PUSH DE:XOR A:CALL NXTETY2
        POP DE:XOR A:CALL NXTETY2

IDXLOOP CALL RECBUF
        LD HL,(DDIRS+1)
        LD E,(HL):INC L
        LD D,(HL)
        INC DE
        LD (HL),D:DEC L
        LD (HL),E

        CALL CLPG
        LD DE,LOBU+4
; Claude - 2026-09-26 - begin
        ; Прежде «CALL NXTETY2,CLONOFF»: Z бывал и при отказе чтения — дерево
        ; копировалось не целиком молча (Codex R23-01); WCINI.CP_NEXT отличает
        ; отказ: сообщение и ERMAIN. Длина та же.
        XOR A:CALL WCINI.CP_NEXT
        DS 3,0
; Claude - 2026-09-26 - end
        JR Z,DCUPP

        LD HL,LOBU+4
        LD A,(HL):AND #10:LD (HL),A
        JR NZ,DCIN
        LD HL,LOBU+4+1
        LD DE,TXTBU
        PUSH DE:LD BC,64:LDIR
        XOR A:LD (DE),A
        POP HL
        LD A,4:CALL COPYFD
        LD B,255:JP NZ,ERMAIN
        LD A,(ABT)
        OR A:CALL NZ,ABME
        LD B,254:JR NZ,ERMAIN
        JR IDXLOOP

DCIN    LD HL,(DDIRS+1):INC HL,HL
; Claude - 2026-09-25 - begin
        ; Глубина проверяется до записи в стек индексов (WDOS.DCIN_TAIL):
        ; за #FFFF он ушёл бы в страницу потока. Адреса дальше прежние.
        JP @WDOS.DCIN_TAIL
        DS 3,0
; Claude - 2026-09-25 - end

DCUPP   LD HL,(DDIRS+1)
        LD A,L:OR A:JR NZ,TEKK
        LD A,H:CP #C0:JR Z,CDIREX

TEKK    DEC HL,HL
        LD (DDIRS+1),HL

        LD HL,UPDIR
        CALL FENTRY:LD B,4:JR Z,ERMAIN
        CALL GDIR

        CALL SWPPAND
        LD HL,UPDIR
        CALL FENTRY:LD B,5:JP Z,ERALT
        CALL GDIR
        CALL SWPPAND

        CALL CLONEZ
        CALL RECBUF
        LD HL,(DDIRS+1)
        LD C,(HL):INC L
        LD B,(HL)
LOOPUP  LD DE,LOBU+1024
        PUSH BC
        CALL CLPG
        XOR A:CALL NXTETY2,CLONOFF
        POP BC:JR Z,ERMAINB
        DEC BC:LD A,B:OR C:JP Z,IDXLOOP
        JP LOOPUP
;!!!
CDIREX  CALL LOADCD
        CALL SWPPAND,LOADCD2
        CALL SWPPAND

        XOR A
        RET

ERMAINB LD B,6
ERMAIN  PUSH AF,BC:CALL CDIREX
        POP BC,AF
        JP ERDCOPY

RECBUF  LD A,TVBPG:JP MNGC
SWPPAND CALL SWPPAN:JP DRACT
LOADCD2 LD HL,ERRR:JP GLSTCAT
CLONEZ  LD A,(PG0),(FEP2),A
        LD HL,#3000,DE,HL
        LD BC,#07FF:CALL PDITN
        JP CLONE
CLONOFF LD A,(FEP2):JP MNG0
;*******
MkDir   CALL CURSER
        PUSH IX
        LD IX,MDWND:CALL PRWOW

        LD HL,TXT6,DE,#0000:CALL TXTPR
        LD HL,TCT0,DE,#0101:CALL TXTPR

        LD DE,#0106:CALL GADRW
        LD (BMKD+1),HL
        LD DE,#2100,A,#FF:CALL ISTR
        LD HL,#0100,A,#FE:CALL ISTR
MKD     EI:HALT
        CALL ESC:JR NZ,EMKD
        CALL ENKE:JR NZ,BMKD

        XOR A:CALL ISTR
        LD A,3:CALL ISTR
        JR MKD
;-------
BMKD    LD HL,0
        LD DE,LOBU,BC,38-5:LDIR
        XOR A:LD (DE),A

        LD HL,LOBU:CALL MKdir:JR Z,DMKD

; Claude - 2026-09-25 - begin
        ; Причина отказа — по коду MKDIR, как у F5 (нет места, имя занято, имя
        ; недопустимо). Прежде любая неудача называлась «DIR with same name
        ; already exists!», в том числе нехватка места.
        CALL FEEM:CALL ERR0
; Claude - 2026-09-25 - end

DMKD    CALL RRESB
        POP IX

SEXY    LD DE,BRRR:CALL TLSTCAT
        CALL PANELI,FOLD
        XOR A
        RET
;-------
EMKD    CALL RRESB
        POP IX
        RET
;*******
Move    CALL GETEN:LD A,H:OR L:RET Z
        INC DE:LD A,(DE):CP ".":JR NZ,RN
        INC DE:LD A,(DE):CP ".":JR NZ,Rn
        INC DE:LD A,(DE):OR A:RET Z
        DEC DE
Rn      DEC DE
RN      DEC DE

        CALL NAMEBG

        CALL CURSER
        CALL RENAME:RET Z

        LD HL,LOBU+4
        LD DE,LOBU+512
        CALL RENAM,Z,RER0
        JP SEXY
;-------
RENAME  PUSH IX
        PUSH DE
        LD HL,MDWND,DE,WINDC,BC,12:LDIR

        LD E,(IX+2)
        LD D,(IX+3)
        LD A,(IX+12):DEC A

        LD IX,WINDC
        LD (IX+1),0
        LD (IX+2),E
        ADD A,D:LD (IX+3),A

        CALL PRWOW
        LD HL,TXT7,DE,#0000:CALL TXTPR

        CALL MMM
        LD A,255:SUB C
        CP 39:JR C,$+3:XOR A

        LD HL,255:EXX
        LD HL,LOBU+512
        LD DE,#0101
        LD B,#26,C,A
        LD A,#FD:CALL ISTR
        LD HL,#0100,A,#FE:CALL ISTR
REN     EI:HALT
        CALL ESC:JR NZ,REM
        CALL ENKE:JR NZ,TRIGUN

        XOR A:CALL ISTR
        LD A,2:CALL ISTR
        LD A,3:CALL ISTR
        JR REN

MMM     LD HL,LOBU+4+1
        LD DE,LOBU+512
        XOR A
        LD BC,#FFFF
MmM     LDI:CP (HL):JR Z,Mmm:DJNZ MmM
MnM     EX DE,HL:LD A," ":JP NOPING+1
Mmm     DEC DE
        LD A,(DE):CP " ":JR NZ,$+3:INC C
        INC DE
        JR MnM

TRIGUN  LD A,1:CALL ISTR

        LD DE,LOBU+512+255
        LD B,255
TGN     DEC DE:LD A,(DE)
        CP " ":JR NZ,$+4:DJNZ TGN
        INC DE:XOR A:LD (DE),A

        CALL RRESB
        POP DE
        POP IX
        LD A,1:OR A
        RET

REM     LD A,1:CALL ISTR
        CALL RRESB
        POP DE
        POP IX
        XOR A
        RET
;---------------------------------------
DelFl   CALL CURSER
        CALL MARKSRH,Z,IMrk:RET Z

        CALL DLDI:RET Z

; Claude - 2026-09-25 - begin
        ; Перечитать свою панель и соседнюю: та могла стоять в удалённом
        ; каталоге (WCINI.DEL_REFRESH). Адреса дальше в WCFX прежние.
        JP WCINI.DEL_REFRESH
        DS 9,0
; Claude - 2026-09-25 - end

DELDIR  CALL SAVECD

        LD HL,LOBU+4
; Claude - 2026-09-26 - begin
        ; Каталог не нашёлся (отказ чтения) — «UNKNOWN ERROR!!» и NZ, а не
        ; молчаливая остановка F8 (DER0; Codex R22-02).
        CALL FENTRY:JP Z,WCINI.DL_FAIL
; Claude - 2026-09-26 - end
        CALL GDIR

        LD DE,LOBU+1024
        CALL NXTETY:JR Z,NED
        CALL NXTETY:JR Z,NED
        CALL NXTETY:JR NZ,NED

; Claude - 2026-09-26 - begin
        ; Каталог пуст — LOADCD и удаление (WCINI.DL_EMPTY, DL_DELETE). Прежде
        ; «CALL FNDELFL:XOR A:RET» — отказ удаления не проверялся (R21-02). Z
        ; перечисления бывает и при отказе чтения — тогда сообщение и NZ, а
        ; не удаление; NED — так же, вместо «DIR is not empty!» (WCINI.DL_NED,
        ; Codex R23-01). Длина и адрес NED прежние.
        JP WCINI.DL_EMPTY
        DS 8,0

NED     JP WCINI.DL_NED
        DS 8,0
; Claude - 2026-09-26 - end

DLDI    PUSH IX
        CALL USPO
        LD IX,F5WND:CALL PRWOW
        LD HL,TXTB,DE,#0000:CALL TXTPR

        LD HL,(MRCT)
        LD DE,TXTD7:CALL DECZ2
        LD HL,TXTD,DE,#0200:CALL TXTPR

        LD A,1:CALL YN
DLM     EI:HALT
        XOR A:CALL YN

        CALL ENKE:JR NZ,DLGO
        CALL ESC:JR Z,DLM

DLet    CALL RRESB
        POP IX

        XOR A
        RET
;-------
; Claude - 2026-09-26 - begin
; Выбрана [OK]: диалог закрывается, открывается одно окно хода на всю
; операцию — «Deleting started...» (WCINI.DL_GO); прежняя строка «Deleting is
; in Progress!» в диалоге больше не нужна. Длина та же.
DLGO    CALL WCINI.DL_GO:JR NZ,DLet
; Claude - 2026-09-26 - end
; Claude - 2026-09-27 - begin
        ; До первого удаления: отмеченные не делят кластеров с неотмеченными
        ; записями того же каталога (WCINI.DL_ALIAS, Codex R27-04). Нарушение
        ; — сообщение показано, F8 ничего не удаляет: окно хода закрывается,
        ; как в конце (DLgo). Длина прежняя.
        POP IX
        CALL WCINI.DL_ALIAS
        JR Z,DLALOK
        PUSH HL                          ; для POP HL в DLgo
        JR DLgo
        DS 3,0
DLALOK
; Claude - 2026-09-27 - end
        LD HL,0
LENIN2  PUSH HL
        CALL GETen
        EXA:LD A,H:OR L:JR Z,DLgo
        EXA:BIT 0,(HL):LD (HL),0
        CALL NZ,DELF:JR NZ,DLgo
        POP HL
        INC HL
        JR LENIN2

DLgo    POP HL
        PUSH IX
; Claude - 2026-09-26 - begin
        CALL WCINI.DL_CLOSE                     ; окно хода (диалог закрыл DL_GO)
        DS 4,0
; Claude - 2026-09-26 - end
        POP IX

DER0    XOR A:INC A
        RET
;-------
DELF    OR A:JR Z,DIRTREM
        CALL FLOF,NZ,ABME:JR NZ,DER0

        LD HL,LOBU+4
; Claude - 2026-09-26 - begin
        CALL WCINI.DL_DELFILE:JR NZ,DER0        ; n+1; отказ — «UNKNOWN ERROR!!»
; Claude - 2026-09-26 - end

        XOR A
        RET
;-------
DIRTREM ; Полностью удалить дерево каталогов.

        CALL FLOF

        CALL SAVECD
        LD HL,#C000,(DDIRS+1),HL
;!!!
        LD HL,LOBU+4
; Claude - 2026-09-27 - begin
        ; Прежде «CALL FENTRY»: каталог с первым кластером 0 GDIR открывал как
        ; корень, и F8 удалял файлы корня (WCINI.DL_ENTER — отказ). Длина та же.
ZANOVO  CALL WCINI.DL_ENTER:LD B,1:JP Z,DTRER0
; Claude - 2026-09-27 - end
        CALL GDIR
        CALL CLONEZ

DFILES  CALL CLPG
        LD DE,LOBU+1024
; Claude - 2026-09-26 - begin
        ; Прежде «CALL NXTETY2,CLONOFF»: Z бывал и при отказе чтения — F8 брал
        ; его за конец файлов и удалял подкаталог с непройденными (Codex
        ; R23-01); WCINI.DL_NEXT отличает отказ: сообщение и DTRER0. Длина та же.
        LD A,1:CALL WCINI.DL_NEXT
        DS 3,0
; Claude - 2026-09-26 - end
        JR Z,DDIRZ
        LD HL,LOBU+1024
        LD A,(HL):AND #10:LD (HL),A
; Claude - 2026-09-26 - begin
        CALL WCINI.DL_INNER:LD B,8:JR Z,DTRER0  ; DELFL, имя и ступень полосы
; Claude - 2026-09-26 - end
        LD A,(ABT)
        OR A:CALL NZ,ABME
        LD B,254:JR NZ,DTRER0
        JR DFILES

DDIRZ
; Claude - 2026-09-25 - begin
        ; RECBUF и проверка места в стеке имён до NXTETY2 (WDOS.RECBUF_DEPTH).
        CALL @WDOS.RECBUF_DEPTH
; Claude - 2026-09-25 - end
DDIRS   LD DE,0

        LD A,2
        PUSH DE:CALL NXTETY2:POP DE
        LD A,2
        PUSH DE:CALL NXTETY2:POP DE

        ; Рекурсивному F8 имя нужно только для повторного FENTRY/DELFL, а не
        ; для создания нового объекта. Берём гарантированный FAT short alias:
        ; LFN из страницы стека #C000 нельзя сравнивать, пока шлюз расширения
        ; WildDOS временно использует то же окно #C000.
        LD A,#82
        PUSH DE:CALL NXTETY2
        POP HL:JR Z,NODIRS
        EX DE,HL
        PUSH HL:OR A:SBC HL,DE
        POP BC:JR C,DTRER0B
        LD A,H:OR A:JR NZ,DTRER0B
        LD A,L,(BC),A:INC BC
        LD (DDIRS+1),BC

        EX DE,HL
; Имя подкаталога лежит в стеке имён — странице в окне #C000, а поиск ядра
; заходит в расширение, и шлюз на это время ставит в #C000 свою страницу.
; Переходник в MD20 копирует запись в LOBU+768 и ищет оттуда; байты здесь
; те же по счёту: граница WCFX проверяется точно.
        JP @DIRTREM_SUBDIR
        DS 3,0

NODIRS
; Claude - 2026-09-26 - begin
        ; Z перечисления подкаталогов — не отказ ли чтения (R23-01); нет —
        ; HL=UPDIR, как прежнее «LD HL,UPDIR». Длина та же.
        CALL WCINI.DL_UP
; Claude - 2026-09-26 - end
        CALL FENTRY:LD B,4:JR Z,DTRER0
        CALL GDIR

        LD HL,(DDIRS+1)
        LD A,L:OR A:JR NZ,NDR
        LD A,H:CP #C0:JR Z,DDIREX
NDR     DEC HL
        LD C,(HL),B,0
        OR A:SBC HL,BC
        LD (DDIRS+1),HL

DDIRS_DELETE
        CALL WCINI.DL_DIRDEL:LD B,3:JR Z,DTRER0 ; имя — из стека в #C000 (DIRTREM_DELETE)
        JR DDIRS
;!!!
DDIREX  CALL LOADCD
        JP DELDIR

DTRER0B LD B,7
DTRER0  PUSH BC:CALL LOADCD
        POP BC
        JP ERDCOPY
;---------------------------------------
ABME    PUSH IX
        LD IX,ABWND:CALL PRWOW

        LD HL,TXTF,DE,#0000:CALL TXTPR
        LD HL,TXTG,DE,#0200:CALL TXTPR

        CALL USPO
MMEN    LD A,1:CALL YN
ABM     EI:HALT:XOR A:CALL YN
        CALL ESC:JR NZ,ESCABM
        CALL ENKE:JR Z,ABM

        CALL RRESB

        LD A,#FF:CALL YN
        LD A,#01:JR Z,$+3
ABMM    XOR A
        POP IX
        LD (ABT),A:OR A
        RET

ESCABM  CALL USPO
        CALL RRESB:JR ABMM
;*******
DLME    PUSH IX
        PUSH HL,DE,BC
        LD IX,ABWND:CALL PRWOW
        POP BC,DE,HL:CALL TXTPR
        JR MMEN
;---------------------------------------
; Claude - 2026-09-26 - begin
; Перед каждой порцией (до 16 КиБ) цикла SVNG: доля файла в 64-х — сколько
; раз размер/64 (PBSTL/PBSTH) укладывается в PBNOW до этой порции, то есть в
; уже переданное (Codex R22-01: прежде считалась и начатая порция — полоса
; бывала полной до отказа передачи), не больше 64 (вычитанием: прежний
; DELIT4P у файла в сотню байт делал 16384 шагов); затем PBNOW += 16384;
; затем «Copying имя» вместо «Copying started...» (WCINI.CP_ACTIVE) и общая
; полоса (CP_PART: до конца файла доля не больше 63, файл короче 64 байт — 0;
; Codex R23-02). Страница в #C000 (буфер порции) возвращается. Место прежнего
; тела (96 байт) — ещё под деление для полосы; ERR0 не сдвигается.
PBPR    LD A,(PGC):PUSH AF
        LD HL,(PBNOW),DE,(PBNOW+2)
        PUSH DE:PUSH HL                         ; доля — по уже переданному
        LD BC,16384
        ADD HL,BC:JR NC,PBPR_KEEP
        INC DE
        LD A,D:OR E:JR NZ,PBPR_KEEP
        DEC DE:LD H,D:LD L,E                    ; не за #FFFFFFFF: у файла ~4 ГиБ
PBPR_KEEP                                       ; счёт не обнуляется, полоса не идёт назад
        LD (PBNOW),HL:LD (PBNOW+2),DE
        POP HL:POP DE
        XOR A                                   ; A=0, CF=0
PBPR_PART
        LD BC,(PBSTL+1):SBC HL,BC               ; CF здесь всегда 0
        EX DE,HL
        LD BC,(PBSTH+1):SBC HL,BC
        EX DE,HL
        JR C,PBPR_BAR                           ; остаток меньше размера/64
        INC A:BIT 6,A:JR Z,PBPR_PART            ; до 64; BIT не трогает CF
PBPR_BAR
        PUSH AF                                 ; сначала имя, потом полоса:
        CALL WCINI.CP_ACTIVE                    ; строка 1 не отстаёт от полосы
        POP AF
        CALL WCINI.CP_PART
        POP AF:JP MNGC

; A = 64·HL/DE (HL ≤ DE; при DE=0 — A=0): 24-битное вычитание. Не больше
; 64 шагов и A не больше 64 при любых входах (Codex R20-01: при HL > DE
; прежде считала секундами и отдавала до 255). Для полосы окна хода
; (WCINI.CP_TOTAL, CP_ZENO).
CP_MUL64DIV
        LD A,D:OR E:RET Z
        LD C,0:LD B,6
CP_MD_SHIFT
        ADD HL,HL:RL C:DJNZ CP_MD_SHIFT
        XOR A
CP_MD_SUB
        OR A:SBC HL,DE:JR NC,CP_MD_FIT
        DEC C:RET M                             ; остаток меньше DE — A готово
CP_MD_FIT
        INC A:CP 64:RET Z
        JR CP_MD_SUB
        ASSERT $ <= PBPR+96, PBPR и деление полосы длиннее прежнего PBPR
        DS PBPR+96-$,0
; Claude - 2026-09-26 - end
;-------
ERR0    ; Вход: HL — адрес текста сообщения.

        PUSH IX
        PUSH HL:LD IX,ERWND:CALL PRWOW
        POP HL

; Claude - 2026-12-08: TXTPR через ERR_TEXT (WCVLS) — отказ сверки SD-ZC
; назван своим текстом, а не «UNKNOWN ERROR!!»; длина та же.
        LD DE,#0201:CALL ERR_TEXT

        CALL USPO
        CALL NUSP

        CALL RRESB
        POP IX
        RET
;---------------------------------------
F2MENU  LD BC,#1112+1:JR EDT
;---------------------------------------
EDIT    CALL GETEN:RET Z
        LD A,H:OR L:RET Z

        CALL TOBUX

        LD HL,BRRR:CALL GIPAG
        LD BC,#1315+1
;-------
EDT     LD A,PLHPG:CALL MNGC

        LD DE,#C000+197-512
MTK     CALL WCVW.HNEXT:RET C           ; и полная таблица (PHED=#0000)
        LD A,(DE)
        CP B:JR C,MTK
        CP C:JR NC,MTK

        LD A,B:INC A
        LD BC,0-197
        LD (NYAA),A:CALL WCVW.PLGE
        XOR A:LD (NYAA),A
        RET
; F9 (Claude, 2026-12-06): типы #16..#17, запуск с A=#17. Тип #16 — резерв
; под «F10 и F9», меню F10 его пока не знает.
F9MENU  LD BC,#1617+1:JR EDT
        DS 3,0                          ; прежняя длина перебора: TOBUX на месте
;-------
TOBUX   EX DE,HL:INC HL
        LD DE,BUX
        LD BC,256:LDIR
        RET
;---------------------------------------

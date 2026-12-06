; f2menu.inc — меню F2 из wc.mnu: перенесено из FILE_CR.WMF v0.52
; (KOSHI/MGN, PLUG06.ASM) без изменений поведения: разбор wc.mnu, окно
; «User menu:», запуск .spg/.$C своим загрузчиком (RUNNERS.ASM). Отдельный
; модуль: метки FILE_CR не пересекаются с метками редактора. Цвета окна и
; полосы курсора — как у WC Setup (2026-12-06, по просьбе пользователя);
; строка пункта обрезается по ширине окна изнутри, счёт пунктов не
; оборачивается, концы строк — CR, LF, CR LF, путь у каждого пункта свой,
; оборванный пункт не остаётся (PARSMNU); чтение wc.mnu и выбранного файла
; проверяется (F2MENU), клавиша ищется только среди пунктов (F2_HOT_KEY).
;
; Буферы — те же адреса, что в FILE_CR: wc.mnu в LOBU (#A000, до 2047 байт),
; подписи в F2BU (#A800), пути в F2BUEX (#B000); загрузчик SPG читает
; заголовок в LOB2 (#B000). Код плагина обязан кончаться до LOBU.

        MODULE F2

; WC.MNU:
F2X     EQU 2; Window X
F2Y     EQU 3; Window Y
F2HMAX  EQU 20;MAX BODY height (max count of ENTRYS)
F2WIDTH EQU 40;BODY width

WLD     EQU #6006; WC API access point
FEP     EQU #600B; FAT Engine Page (PG0)

WCMNUSZ EQU 4; WC.MNU max size in 512b blocks
LOBU    EQU #A000
F2BU    EQU LOBU+WCMNUSZ*512
F2BUEX  EQU F2BU+WCMNUSZ*512
;---------------------------------------
PLEXIT    XOR A
          RET
;---------------------------------------
F2ERR     LD (F2ERRME),HL
          LD IX,F2ERWND
          CALL PRWOW
          CALL USPO
          CALL NUSP
          CALL RRESB
          JR PLEXIT
;---------
F2ERR1    CP 2:JR Z,F2ERR11
; can't find device/FAT32 volume
          LD HL,F2ER1TX:JR F2ERR
F2ERR11   ; can't find wc folder
          LD HL,F2ER11T:JR F2ERR
F2ERR2    ; can't find wc.mnu
          LD HL,F2ER2TX:JR F2ERR
F2ERR3    ; no valid entries
          LD HL,F2ER3TX:JR F2ERR
F2ERR4    ; exceeded max count of entries
          LD HL,F2ER4TX:JR F2ERR
F2ERR5    ; no root/name found
          LD HL,F2ER5TX:JR F2ERR
F2ERR6    ; can't find file to execute
          LD HL,F2ER6TX:JR F2ERR
F2ERR7    ; wc.mnu too big
          LD HL,F2ER7TX:JR F2ERR
F2ERR8    ; read error
          LD HL,F2ER8TX:JR F2ERR

F2ERRX1   ; unknown extension
          LD HL,F2ERX1T:JR F2ERR
F2ERRX2   ; hobeta file size >= #A000 bytes
          LD HL,F2ERX2T:JR F2ERR
F2ERRX3   ; hobeta start address under #6000
          LD HL,F2ERX3T:JR F2ERR
F2ERRX4   ; SPG v1.0 not #10
          LD HL,F2ERX4T:JR F2ERR
F2ERRX5   ; SPG header corrupted
          LD HL,F2ERX5T:JR F2ERR
;---------------------------------------
F2MENU    ;blah-blah
          LD D,#FD:CALL STREAM:JR NZ,F2ERR1

          LD HL,F2FILE:CALL FENTRY:JR NZ,F2FOUND
          JR C,F2ERR8; Z, CF=1 — каталог WC не прочитался
          JR F2ERR2
F2FOUND   LD (DAHL),HL,(DADE),DE
          LD A,D:OR E:JR NZ,F2ERR7
          LD A,H:CP WCMNUSZ*2:JR NC,F2ERR7
; Чтение с проверкой (2026-12-06): прежде отказ GFILE и LOAD512 и конец
; цепочки раньше размера не замечались, и меню открывалось из части файла
; или из прежнего текста буфера. Секторов — по размеру; LOAD512 возвращает
; HL за переданным — прочитано всё, только если HL = LOBU + 512 * секторов.
          CALL GFILE:JR C,F2ERR8
          LD HL,(DAHL):LD A,H:OR L:JR Z,F2READ; пустой — читать нечего
          DEC HL:LD A,H:SRL A:INC A
          LD B,A:ADD A,A:ADD A,high LOBU
          LD D,A:LD E,low LOBU
          PUSH DE
          LD HL,LOBU:CALL LOAD512
          POP DE
          JR C,F2ERR8
          OR A:SBC HL,DE:JR NZ,F2ERR8
F2READ    LD HL,(DAHL),DE,LOBU:ADD HL,DE
          LD (HL),0

          CALL PARSMNU:XOR A:LD (DE),A
          LD A,B
          OR A:JP Z,F2ERR3
          CP F2HMAX+1:JP NC,F2ERR4
          LD (F2H),A:INC A,A
          LD (F2WH),A

          LD IX,F2WND:CALL MENU2:JP NZ,PLEXIT
          LD A,(IX+12)

          LD HL,F2BUEX-1
          LD (HL),0
          DEC A:JR Z,EXZERO

          INC HL
          LD B,A:CALL SER13D:INC HL:DJNZ $-4
          DEC HL
EXZERO    INC HL:LD A,(HL):OR A:JP Z,F2ERR5
          LD (EXTCHK),HL
          DEC HL

          CALL FENTRY:JP Z,F2ERR6
          LD (DAHL),HL,(DADE),DE
          CALL GFILE:JP C,F2ERR8

          CALL RUNFOR
          DEC A:JP Z,F2ERRX1
          DEC A:JP Z,F2ERRX2
          DEC A:JP Z,F2ERRX3
          DEC A:JP Z,F2ERRX4
          DEC A:JP Z,F2ERRX5
          JP PLEXIT

;---------------------------------------
;i:   LOBU - loaded WC.MNU
;o:   F2BU - hot key + comment ("D: Mega Uber DEMO")
;   F2BUEX - root + file name ("..\demos\megademo.spg")
;        B - count of ENTRYS
;
; 2026-12-06: конец строки — CR, LF или CR LF (wc.mnu, набранный на PC); в
; F2BU строки по-прежнему через CR. Каждому пункту — ровно один путь в
; F2BUEX, пустой тоже (прежде пустой путь не занимал места, и клавиша
; пункта запускала путь следующего). Оборванный пункт (нет «:» вторым
; знаком, управляющий знак в подписи) откатывается целиком: прежде начало
; его подписи оставалось в F2BU, и клавиша находила его за пределами меню.

PARSMNU   LD DE,F2BUEX
          EXX
          LD HL,LOBU
          LD DE,F2BU

          LD B,0
LINE      LD A,(HL):INC HL
          OR A:RET Z
          CP 13:JR Z,LINE
          CP 10:JR Z,LINE

          LD (F2CAP),DE
          LD (DE),A:INC DE
          LD A,(HL):CP ":":JR NZ,CUT:INC HL
          LD (DE),A:INC DE

          LD C,F2WIDTH-2; «K:» и знаки за ним — не шире окна изнутри
                        ; (F2WIDTH): прежде 42, длинная подпись ложилась на
                        ; правую рамку и тень (2026-12-06)
STRING    LD A,(HL)
          OR A:JR Z,NEXT_LINE:INC HL
          CP 13:JR Z,NEXT_LINE
          CP 10:JR Z,NEXT_LF
          CP #20:JR C,CUT
          DEC C
          INC C:JR Z,STRING
          LD (DE),A:INC DE
          DEC C
          JR STRING
CUT       LD DE,(F2CAP); пункт оборван — его подписи в F2BU нет
          RET
NEXT_LF   LD A,13
NEXT_LINE LD (DE),A:INC DE,B
          LD C,A; B — не дальше F2HMAX+1: прежде после 255 пунктов он
          LD A,B; оборачивался в 1..20, и F2 открывал меню из части
          CP F2HMAX+1:RET NC; пунктов (2026-12-06)
          LD A,C
          OR A:JR NZ,PATH
          EXX:JR LEL; строки пути нет — путь пустой
PATH      DEC HL:LD A,(HL):INC HL; подпись кончил CR, за ним LF — пропустить
          CP 13:JR NZ,PATH1
          LD A,(HL):CP 10:JR NZ,PATH1
          INC HL
PATH1     PUSH HL:CALL SEREOL
          OR A:JR Z,$+3:DEC HL; HL — на конце пути (CR, LF или 0)
          PUSH HL
          EXX
          POP HL
          POP BC
          XOR A:SBC HL,BC:JR Z,LEL
          LD A,B,B,H,H,A
          LD A,C,C,L,L,A
          LDIR
LEL       XOR A:LD (DE),A:INC DE
          EXX
          JR LINE
;---------
SEREOL    LD A,(HL)
          OR A:RET Z:INC HL
          CP 13:RET Z
          CP 10:RET Z
          JR SEREOL
;---------
SER13D    LD C,13
SER       LD A,(HL)
          OR A:RET Z:INC HL
          CP C:RET Z
          JP SER
;---------------------------------------
F2_HOT_KEY CP "0":JR C,F2_HOT_NOK
           CP "9"+1:JR C,F2_HOT_OK
           CP "a":JR C,F2_HOT_NOK
           CP "z"+1:JR NC,F2_HOT_NOK
F2_HOT_OK  LD B,A
           LD HL,F2BU,E,1

F2_HOT_CQ  LD A,(F2H):CP E:JR C,F2_HOT_NOK; только пункты меню (2026-12-06)
           LD A,(HL):OR A:RET Z
           CP "A":JR C,F2_NO_CAPS
           CP "Z"+1:JR NC,F2_NO_CAPS
           SET 5,A
F2_NO_CAPS CP B:JR Z,F2_BINGO
           CALL SER13D:INC E
           JR F2_HOT_CQ

F2_BINGO   LD (IX+12),E,A,1:OR A:RET
F2_HOT_NOK XOR A:RET
;---------------------------------------
;       i: IX - SOW

MENU2   CALL PRWOW
MAIN2   EI:HALT:CALL CURSOR

        CALL UPPP,NZ,UPC
        CALL DWWW,NZ,DNC

        CALL ESC:JR NZ,AIN
        CALL ENKE:JR NZ,MAJ

        LD A,1:CALL KBSCN,NZ,F2_HOT_KEY:JR NZ,MAJ
        JR MAIN2

MAJ     CALL RRESB:XOR A:RET
;-------
AIN     CALL MAJ:INC A:RET
;-------
UPC     LD A,(IX+12):CP 1:RET Z
        CALL CURSER
        DEC (IX+12)
        JP CURSOR
DNC     LD A,(IX+12):CP (IX+13):RET NC
        CALL CURSER
        INC (IX+12)
        JP CURSOR
;---------------------------------------
        INCLUDE "RUNNERS.ASM"
DEHR1M  INCBIN "DEHR1M.CDB"
MLZ40   INCBIN "MLZ50F.CDB"
;---------------------------------------
PRWOW   LD A,1:JP WLD
RRESB   LD A,2:JP WLD
CURSOR  LD A,6:JP WLD
CURSER  LD A,7:JP WLD
;-------
UPPP    LD A,17:JP WLD
DWWW    LD A,18:JP WLD

ENKE    LD A,22:JP WLD
ESC     LD A,23:JP WLD
KBSCN   EXA:LD A,42:JP WLD
USPO    LD A,46:JP WLD
NUSP    LD A,47:JP WLD
;-------
LOAD512 LD A,48:JP WLD
STREAM  LD A,57:JP WLD
FENTRY  LD A,59:JP WLD
GFILE   LD A,62:JP WLD
;---------------------------------------
;F2 Menu
F2WND   DB 5+16+64+128,0
        DB F2X,F2Y;  X,Y
        DB F2WIDTH+2;W
F2WH    DB 2+2;      H
        DB %01011111;PAPER+INK — как окно WC Setup (было %01001111)
        DB 0
        DW #0000;    BUFFER
        DB 0,0;      LINES

        DB 1;curNOW
F2H     DB 2;curMAX
        DB %11100001,0;curCOL — как в WC Setup (было %11100000)

        DW F2TOP; TOP
        DW 0;     BOTTOM
        DW F2BU;  BODY

F2TOP   DB #E,9,"User menu:",0

F2ERWND DB 4+64+128,0
        DB 255,255;  X,Y
        DB 40+2,1+2; W,H
        DB %00101111;PAPER+INK
        DB 0
        DW #0000;    BUFFER
        DB 0,0;      LINES

        DW 0;        TOP
        DW 0;        BOTTOM
F2ERRME DW F2ER1TX;  BODY

F2ER1TX DB #E,"can't find device or FAT32 partition!",0
F2ER11T DB #E,"can't find WC folder on boot-device!",0
F2ER2TX DB #E,"can't find WC.MNU on boot-device!",0
F2ER3TX DB #E,"no valid entries!",0
F2ER4TX DB #E,"exceeded maximum count of entries!",0
F2ER5TX DB #E,"no root or file name found!",0
F2ER6TX DB #E,"can't find file to execute!",0
F2ER7TX DB #E,"WC.MNU too big!",0
F2ER8TX DB #E,"WC.MNU read error!",0

F2ERX1T DB #E,"unknown extension! (not SPG/$C)",0
F2ERX2T DB #E,"hobeta file too big!",0
F2ERX3T DB #E,"hobeta file start address unsupported!",0
F2ERX4T DB #E,"unsupported SPG version!",0
F2ERX5T DB #E,"SPG header corrupted!",0

F2FILE  DB 0,"WC.MNU",0
;---------------------------------------
DAHL    DS 2
DADE    DS 2
F2CAP   DS 2; PARSMNU: начало подписи разбираемого пункта

        ENDMODULE

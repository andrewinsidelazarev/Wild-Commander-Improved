;Sound Player v0.997
;(C) KOSHI/MGN/2026
;---------------------------------------
; Андрей Карпов (andykarpov) - 2026-12-10 - begin (PR #16)
; GSPLAYER (Sound Player) 0.998 KOSHI. Исходник 0.997 (zx-evo 4cd2b81,
; plugins/gsplayer), переведённый в синтаксис sjasmplus (karabas-wc
; tools/koshi2sjasm.py), с правками 0.998, восстановленными по его бинарнику
; (zx-evo f0eebed, исходник не опубликован): мягкий сброс GS при старте и пауза
; после аппаратного сброса NGS. Без правок ниже собирается побайтно в его
; GSPLAYER.WMF 0.998 (karabas-wc recovered/gsplayer-0.998).
; Правки для WC Improved:
; - заголовок #10 (у KOSHI #12 / #13: #10 + байт флагов +63, здесь 0; в #13
;   ещё +61/+62 — не играть MOD / WAV / MP3 с SD на NGS);
; - проверка SD на NGS (DEVCHE, была до 0.997) оставлена для MOD / WAV / MP3:
;   WC Improved не читает флаги +61/+62, а играть с SD на NGS через тот же GS
;   нельзя.
; Блоки кода лежат в файле по адресам ORG, поэтому образ собирается в 64K
; устройства и записывается SAVEBIN (сборка из каталога Build).
        DEVICE NOSLOT64K
; Андрей Карпов (andykarpov) - 2026-12-10 - end

;---------------------------------------
vSNDa EQU "0."
vSNDb EQU "99"
vSNDc EQU "8 "

PLUGHEAD EQU #6000
PLUGSTAR EQU PLUGHEAD+512

PLUGLEN EQU END-PLUGIN
WAVLEN EQU END_WAV-STRWAV
MP3LEN EQU END_MP3-STRMP3

DMMLEN EQU END_DMM-STRDMM

LENGHT EQU (PLUGLEN+WAVLEN+MP3LEN)/512+1
LENGHTP EQU (DMMLEN)/512+1
;---------------------------------------
INTpSEC EQU 49

MODPLAY EQU #31
MODSTOP EQU #32
MODCONT EQU #33
VOLUME EQU #35
MODPOZ EQU #60
PATPOZ EQU #61

GS_SOFTRESET EQU #F3
GS_GETRAMINFO EQU #23

GS_LOAD_MODULE EQU #30 ;__
GS_OPEN_STREAM EQU #D1 ; /
GS_CLOSE_STREAM EQU #D2 ;/

VSINTL EQU #23AF ;VintPOSlow
CYC EQU #2BAF ;Cache
CACHE EQU %00000100 ;#8000-#BFFF Only

PW4 EQU #13AF ;#C000
;---------------------------------------
        ORG PLUGHEAD
;-------
        INCLUDE "PRTGS.ASM"
;-------
VPL EQU 32 ;Plugin system Video buffer start page

PAGEC EQU #6003 ;Page in #C000
ABT EQU #6004 ;ESC
ENT EQU #6005 ;ENTER
WLD EQU #6006 ;Access Point
;---------------------------------------
;HEADER:
        DS 16
        DB "WildCommanderMDL" ;    Header
        DB #10 ;                  Version (Improved; KOSHI #13)
        DB 0 ;                       Type
        DB 2 ; Pages
        DB 0 ; Page to #8000
;-------
        DB 0,LENGHT ; CODE
        DB 1,LENGHTP ;PLAYERS (DMM)

        DB 0,0 : DB 0,0 : DB 0,0 : DB 0,0
;-------
        DS 16 ;Improved: +61/+62 of KOSHI's #13 not read (DEVCHE below)
;-------
        DB "MOD" ;0
        DB "WAV" ;1
        DB "MP3" ;2
        DB "MID" ;3
        DB "DMM" ;4
        DB "MWM" ;5
        DB "MWK" ;6
        DB "MFM" ;7
        DS 24*3
EXTMIDI EQU 3
EXTDMM EQU EXTMIDI+1
EXTMWM EQU EXTMIDI+2
EXTMWK EQU EXTMIDI+3
EXTMFM EQU EXTMIDI+4
;-------
        DB 0
;-------
        DW #FFFF,#FFFF ; MAX SIZE
;-------
        DB "Sound Player v",0+((vSNDa)>>8&255),0+((vSNDa)&255),0+((vSNDb)>>8&255),0+((vSNDb)&255),0+((vSNDc)>>8&255),0+((vSNDc)&255),"            "
;-------
        DB 0 ;+197
;-------
        DS 6 ;+198
        DS 24 ;+204
        DS 32 ;+228
;-------
PAR1 DB PAR1END-PAR1 ;Structure size
        DB 3 ;Default option
        DB "midi_chip"
        DB 2 ;Options count
        DB "1",0
        DB "2",0
PAR1END NOP ;END TOKEN
;---------------------------------------
        ORG PLUGSTAR : DISP #8000
;-------
PG0 EQU 0 ;start page
PGS EQU 5 ;pages total
TIMEOUT EQU INTpSEC*4

LOBU3 EQU #B000
LOBU2 EQU #1000
LOBU EQU #C000
;---------------------------------------
PLUGIN LD (DAHL),HL : LD (DADE),DE
        LD (FILENAME),BC
; Claude - 2026-12-12 - begin
; HL' — номер файла в панели (от 1), DE' — число объектов панели: на выходе
; из последнего «следующий файл» не просится (см. GAF).
        EXX : LD (PLNUM),HL : LD (PLCNT),DE : EXX
; Claude - 2026-12-12 - end
        EX AF,AF' : LD (EXTnow+1),A
; Claude - 2026-12-12 - begin
; GS, ждущий следующий WAV (WRES), годится только для WAV: прочие форматы
; сбрасывают его своими командами в ПЗУ.
        CP 1 : JR Z,PLWAV
        XOR A : LD (WRES),A
PLWAV
; Claude - 2026-12-12 - end

        LD L,H : LD H,E
        SRL D : RR H : RR L : SRL D : RR H : RR L : SRL D : RR H : RR L
        INC L : JR NZ,$+3 : INC H
        LD (BLKZ),HL

        XOR A
        LD (ESTAT),A
        LD (TMMI+1),A
        LD (ANFNT+1),A
        INC A
        LD (MODSTATE),A

        LD A,(EXTnow+1) : CP EXTMIDI : JP Z,MIDIMUZ
        CP EXTDMM : JP Z,DMMMUZ
; Андрей Карпов (andykarpov) - 2026-12-10 - begin (PR #16)
        LD A,(EXTnow+1) : CP EXTMIDI : CALL C,DEVCHE : RET Z ;MOD, WAV, MP3
; Андрей Карпов (andykarpov) - 2026-12-10 - end

        LD A,(GSENA) : CP #FF : CALL Z,GSFET
        LD A,(GSENA) : OR A : JP NZ,NOGS

; Claude - 2026-12-12 - begin
        LD A,(WRES) : OR A : JR Z,PLGI
        CALL GLIN1 : JR EXTnow ;GS ждёт WAV — сброс увёл бы его в ПЗУ
PLGI
; Claude - 2026-12-12 - end
        CALL GLOBAL_INITS
EXTnow LD A,0
        OR A : JR Z,MODMUZ
        DEC A : JP Z,WAVMUZ
        DEC A : JP Z,MP3MUZ
        JP MIDIMUZ

GLOBAL_INITS
        LD A,GS_SOFTRESET : CALL SNDCOM ;0.998
; Claude - 2026-12-12 - begin
GLIN1 ;вход без сброса GS (GS ждёт WAV)
; Claude - 2026-12-12 - end
        LD HL,#FFFF : LD (TMM),HL
        LD HL,TMMI : LD A,#FF : CALL INT_PL

        LD A,#DF
        LD (SPR+MAINWW+8),A
        LD (SPR+MAINWW+18),A
        LD (SPR+MAINWW*2+8),A
        LD (SPR+MAINWW*2+18),A

        CALL GEDPL
        JP ANFNT
;-------
MODMUZ LD BC,CYC : LD A,CACHE : OUT (C),A ;Change cache page

        LD IX,MNWND : CALL PRWOW
        LD A,(IX+3) : ADD A,(IX+5) : SUB MAINAH+1 : LD (MODWND+3),A

        CALL GOGS
        CALL PBCLC

        XOR A
        LD (POZA),A
        LD (POZP),A
        LD (POZoPAT),A
        LD (CMDWAIT),A
        LD HL,#FFFF : LD (TMM),HL : INC HL : LD (TMMOUT),HL

        PUSH IX
        LD IX,MODWND : CALL PRWOW
        LD DE,(MODH-1)*256 : CALL GADRW : LD (HL),#FE
        LD DE,(MODH-1)*256+MODW-1 : CALL GADRW : LD (HL),#FF
        LD DE,MODH*256 : CALL GADRW : LD (HL),#F7 : SET 7,L : LD (HL),%00011111
        LD B,MODW-1 : RES 7,L : INC L : LD (HL),#F7 : SET 7,L : LD (HL),%00001111 : DJNZ $-9

        LD DE,#0101 : LD B,7
PAT_COL PUSH BC : LD HL,PATTERNLINEPATTERN : CALL TXTPR
        POP BC : DJNZ PAT_COL
        CALL CURSOR
        POP IX

MAIN EI : HALT : CALL GWC : CALL NC,PTCC : JR NC,NEXTnMUTE

        CALL SPKE : JR NZ,GAFF
        CALL ESC : JR NZ,MGAFF
        CALL ENKE : JR NZ,NEXTnMUTE

        LD A,(CMDWAIT) : OR A : JR NZ,NYA
        LD A,1 : CALL KBSCN : CP "m" : CALL Z,PLAYMUTE

NYA CALL GWC : CALL NC,PTC : JR NC,NEXTnMUTE
        CALL PRINT_PATTERN_WIND
        JR MAIN

NEXTnMUTE CALL MUTEGS
NEXT LD A,2 : LD (ESTAT),A
GAFF PUSH IX : LD A,(EXTnow+1) : LD IX,MODWND : OR A : CALL Z,RRESB
        POP IX : CALL RRESB
GAF2 CALL DEFNT
GAF LD A,(ESTAT)
; Claude - 2026-12-12 - begin
; «Следующий файл» (A=2) на последнем файле каталога WC открывает тот же файл
; заново: курсору некуда идти. Клавиши плеер читает только после первых 64 КБ
; файла, и короткий последний файл крутился без конца, Esc не действовал.
; Теперь с последнего файла — выход в панель.
        CP 2 : RET NZ
        PUSH HL : PUSH DE
        LD HL,(PLNUM) : LD DE,(PLCNT) : OR A : SBC HL,DE
        POP DE : POP HL
        RET C
        XOR A
; Claude - 2026-12-12 - end
        RET
;-------
MGAFF CALL MUTEGS : JR GAFF
;-------
NOGS LD A,1 : LD (ESTAT),A : JR GAF
;---------------------------------------
TMMI LD A,0 : OR A : JR Z,MMNN
        DEC A : JR Z,MMmidi
;--------
        LD HL,POZA : LD A,(PLPOS) : CP (HL) : JR C,ENKEsimu
DMMint LD A,0 : OR A : JR Z,DMMinT
        XOR 4 : LD (DMMint+1),A : BIT 2,A : JR NZ,MMNN
        XOR 2 : LD (DMMint+1),A
        LD IX,MN2WND
        DEC A : JR NZ,PBDMMGO
        CALL CLOCK : JR DMMinT
PBDMMGO LD A,(PLPOS) : LD (POZA),A : CALL PBLNE : CALL PBPRINT

DMMinT CALL ENKE : JR Z,NOenke
ENKEsimu LD A,2 : LD (PLAY_LP+1),A
        RET
NOenke CALL ESC : JR Z,MMNN
        LD A,1 : LD (PLAY_LP+1),A
        RET
;--------
MMmidi LD HL,(MIDItimer) : LD A,(TMM)
        LD DE,(MIDIintREM) : LD IX,REMTABLE : ADD IX,DE
        AND 7 : INC A : LD E,(IX)
REMbit SRL E : DEC A : JR NZ,REMbit
        ADC A,D : LD E,A : LD A,D : ADD HL,DE : ADC A,D
        LD DE,(TICKPI) : ADD HL,DE : ADC A,D : LD (MIDItimer),HL
        LD HL,(MIDItimer+2) : LD E,A : ADD HL,DE : LD (MIDItimer+2),HL
;--------
MMNN LD HL,(TMM) : INC HL : LD A,L : OR H : RET Z
        LD A,(MODSTATE) : OR A : RET Z
        LD (TMM),HL

        LD HL,(TMMOUT) : INC HL
        LD (TMMOUT),HL
        RET
REMTABLE DB %00000000 ;0
        DB %10000000 ;1
        DB %10001000 ;2
        DB %10010010 ;3
        DB %10101010 ;4
        DB %11101010 ;5
        DB %11101110 ;6
        DB %11111110 ;7
;---------------------------------------
PTCC LD A,(MODSTATE) : OR A : JR Z,POF
        CALL CLOCK : CALL PBPRINT
PTC LD A,(MODSTATE) : OR A : JR Z,POF
        CALL PBLNE : CALL PATTERN
        LD HL,TIMEOUT : LD DE,(TMMOUT) : SBC HL,DE : JR C,NNC

        LD A,(CMDWAIT) : XOR 1 : LD (CMDWAIT),A : JR Z,POZREAD
        LD A,PATPOZ : CALL SNDCOM
        JR POF
POZREAD CALL GTDAT
        LD HL,POZP : LD DE,0
        CP (HL) : JR Z,POZR : LD (TMMOUT),DE
POZR LD (HL),A : OR A : JR NZ,PROF
        LD A,(POZoPAT) : OR A : JR Z,POF
        LD HL,POZA : INC (HL)
        LD A,(POZS) : CP (HL) : JR C,NNC : JR Z,NNC
        XOR A
        JR PROF+2
PROF LD A,1 : LD (POZoPAT),A
POF SCF
        RET
NNC XOR A
        RET
;---------------------------------------
PLAYMUTE LD A,(MODSTATE) : XOR 1 : LD (MODSTATE),A : JR Z,MODPAUSE
        LD A,MODCONT : CALL SNDCOM
        XOR A
        RET
MODPAUSE LD A,MODSTOP : CALL SNDCOM
        XOR A
        RET
;---------------------------------------
PATTERN PUSH HL : PUSH DE : PUSH BC
        LD HL,PATTERNN : LD A,(PAT1) : CALL NORK8BIT
        LD HL,POSITIONN : LD A,(POZA) : INC A : CALL NORK8BIT
        LD HL,SONGLENGTHN : LD A,(POZS) : CALL NORK8BIT
        LD HL,PATTERN_NUMBER : LD DE,#0501 : CALL TXTPR
        POP BC : POP DE : POP HL
        RET

MOD_SONG_LENGTH EQU LOBU+950
MOD_SONG_POSITIONS EQU LOBU+952 ;0-127 positions: 0-63 patterns (128 bytes)
MOD_PATTERNS EQU LOBU+1084 ;(1024 bytes/pattern)
;------------------
PATTERN_TO_START ;i:  A - Song Position
;                   o: HL - Pattern Address (#C000-#FFFF)
;                       A - Pattern Page (at #C000)

        LD HL,MOD_PATTERNS : OR A : RET Z
        ADD A,A : ADD A,A
        LD B,#40
        SUB B : LD C,0 : JR C,PTS
        SUB B : LD C,1 : JR C,PTS
        SUB B : LD C,2 : JR C,PTS
        SUB B
        LD C,3
PTS ADD A,B : LD B,A : LD A,C
        LD C,0 : ADD HL,BC
        RET
;------------------
PRINT_PATTERN_WIND PUSH IX
        LD A,PG0 : CALL MNGCVPL
        LD IX,MODWND
        LD A,(MOD_SONG_POSITIONS) : LD (MOD_SONG_POSITIONS-1),A
        LD DE,0 : LD A,(POZP) : SUB 3 : CP #40 : JR C,CCURSOR
        DEC DE : AND %00111111
CCURSOR LD (POZP2),A
        LD A,(POZA) : LD BC,MOD_SONG_POSITIONS : LD H,0 : LD L,A : ADD HL,BC
        LD A,(HL) : LD (PAT1),A : ADD HL,DE
        LD A,(HL) : INC HL
        EX AF,AF' : LD A,(HL) : CALL PATTERN_TO_START : LD (PATTERN_NOW2),HL : LD (PATTERN_NOW2_PG),A
        EX AF,AF' : CALL PATTERN_TO_START : LD (PATTERN_NOW),HL : LD (PATTERN_NOW_PG),A : LD (PGC),A
        LD A,(POZP2) : OR A : JR Z,PPW
        LD BC,HL
        LD H,0 : LD L,A
        ADD HL,HL : ADD HL,HL : ADD HL,HL : ADD HL,HL
        ADD HL,BC
PPW LD DE,#0101
        LD B,7
PWIND PUSH BC
        CALL PATTERN_POSITION_UPDATE
        CALL PRINT_PATTERN_LINE
        POP BC : DJNZ PWIND
        POP IX
        RET

PRINT_PATTERN_LINE ;i:HL - data
;                     DE - YX
;                   o:HL - next
;                     DE - next

        PUSH DE
        CALL READ_CHANNEL ;CHA
        PUSH HL : LD HL,CHA_SAMPLE : CALL DECODE_SAMPLEFFECT
        POP HL
        CALL READ_CHANNEL ;CHB
        PUSH HL : LD HL,CHB_SAMPLE : CALL DECODE_SAMPLEFFECT
        POP HL
        CALL READ_CHANNEL ;CHC
        PUSH HL : LD HL,CHC_SAMPLE : CALL DECODE_SAMPLEFFECT
        POP HL
        CALL READ_CHANNEL ;CHD
        PUSH HL : LD HL,CHD_SAMPLE : CALL DECODE_SAMPLEFFECT
        POP HL
        POP DE
        PUSH HL : LD HL,PATTERN_POZ : LD BC,46 : CALL PRSRW : INC D
        POP HL
        RET
;------------------
READ_CHANNEL ;i:HL - data in pattern
;                   o:HL - next poz
;                     DE - Effect command 12 bits
;                     BC - Note 12 bits period
;                      A - Sample number

        LD A,(HL) : AND #F0 : LD (PATTERN_SAMPLE),A
        LD A,(HL) : INC HL : AND #0F : LD B,A ;Note upper 4 bits
        LD C,(HL) : INC HL ;Note lower 8 bits
        LD A,(HL) : SRL A : SRL A : SRL A : SRL A : OR 0 ;Sample number
PATTERN_SAMPLE EQU $-1
        PUSH AF
        LD A,(HL) : INC HL : AND #0F : LD D,A ;Effect command upper 4 bits
        LD E,(HL) : INC HL ;Effect command lower 8 bits
        POP AF
        RET
;------------------
NOTE_FND DEC HL
        EX DE,HL : LD BC,0-PERIOD_TABLE_FT_LN : ADD HL,BC
        EX DE,HL : OR A : SBC HL,DE : ADD HL,HL
        LD BC,NOTES : ADD HL,BC
        LD DE,(NOTESTO+1)
        JP NOTE_NOTE

DECODE_SAMPLEFFECT ;i: HL - Offset in TXT Buffer
;                      DE - Effect command 12 bits
;                      BC - Note 12 bits
;                       A - Sample number
;                   o: HL - New value

        PUSH AF : PUSH DE
        EX DE,HL : LD A,B : OR C : JR Z,NONOTE
        LD (NOTESTO+1),DE
        LD HL,PERIOD_TABLE
NEXT_FINETUNE EX DE,HL : LD HL,PERIOD_TABLE_FT_LN : ADD HL,DE
        EX DE,HL
NEXT_NOT2 LD A,C : CP (HL) : INC HL : JR NZ,NEXT_NOTE
        LD A,B : CP (HL) : JR Z,NOTE_FND
NEXT_NOTE INC HL
        LD A,H : CP D : JR C,NEXT_NOT2
        LD A,L : CP E : JR C,NEXT_NOT2
;LD A,H:CP PERIOD_TABLE_END[:JR C,NEXT_FINETUNE
;LD A,L:CP PERIOD_TABLE_END]:JR C,NEXT_FINETUNE
        LD HL,NOTE_MISS
        LD A,B : CALL NORK4BIT
        LD A,C : CALL NORK8BIT
        LD HL,NOTE_MISS : LD DE,(NOTESTO+1) : JR NOTE_NOTE
NOTESTO LD DE,0
NONOTE LD HL,NOTE_ZERO
NOTE_NOTE LD BC,3 : LDIR
        EX DE,HL
SAMPLEFFECT POP DE : POP AF
        INC HL
        CALL NORK8BIT
        INC HL
        LD A,D : CALL NORK4BIT
        LD A,E : CALL NORK8BIT
        RET

NORK8BIT ;i:HL - Address
;                      A - value

        INC HL : LD C,A : AND %00001111 : CP 10 : JR C,$+4 : ADD A,7 : ADD A,#30
        LD (HL),A : DEC HL : LD (HL),C
        XOR A : RLD : CP 10 : JR C,$+4 : ADD A,7 : ADD A,#30 : LD (HL),A : INC HL : INC HL
        RET

NORK4BIT ;i:HL - Address
;                      A - value

        AND %00001111 : CP 10 : JR C,$+4 : ADD A,7 : ADD A,#30
        LD (HL),A : INC HL
        RET
;------------------
PATTERN_POSITION_UPDATE PUSH HL
        LD HL,POZP2 : LD A,(HL) : CP #40 : JR C,PPU
        POP BC : LD BC,(PATTERN_NOW2)
        PUSH BC
        LD A,(PATTERN_NOW2_PG) : LD (PGC),A
        XOR A : LD (HL),A
PPU INC (HL)
        LD HL,PATTERN_POZ : CALL NORK8BIT
        LD A,(PGC) : CALL PATTERN_PAGES
        POP HL
        RET
;------------------
PATTERN_PAGES ;i: A - Page
        PUSH DE
        PUSH AF : CALL MNGCVPL
        POP AF : INC A
        CALL MNG0VPL
        POP DE
        RET
;------------------
MOD_SIZE_DEC DB 7,7,"Size:",6,6
MOD_SIZE_DECIMAL DS 5+2+2+1
;------------------
PATTERNLINEPATTERN DB 7,7,"00",7,7,#DD
        DB 1,"--- ",6,6,"00 ",4,4,"000",7,7,#DD
        DB 1,"--- ",6,6,"00 ",4,4,"000",7,7,#DD
        DB 1,"--- ",6,6,"00 ",4,4,"000",7,7,#DD
        DB 1,"--- ",6,6,"00 ",4,4,"000",0
;------------------
PATTERN_POZ DB "00",#DD
CHA_SAMPLE DB "--- 00 000",#DD
CHB_SAMPLE DB "--- 00 000",#DD
CHC_SAMPLE DB "--- 00 000",#DD
CHD_SAMPLE DB "--- 00 000"
;------------------
PATTERN_NUMBER DB #E,"Pattern:",6,6,"#"
PATTERNN DB "00  "
        DB 7,7,"Position:",6,6,"#"
POSITIONN DB "00  ",7,7,"Length:",6,6,"#"
SONGLENGTHN DB "00",#D
        DB 0
;------------------
NOTES
        DB "C-0 ","C#0 ","D-0 ","D#0 ","E-0 ","F-0 ","F#0 ","G-0 ","G#0 ","A-0 ","A#0 ","B-0 "
        DB "C-1 ","C#1 ","D-1 ","D#1 ","E-1 ","F-1 ","F#1 ","G-1 ","G#1 ","A-1 ","A#1 ","B-1 "
        DB "C-2 ","C#2 ","D-2 ","D#2 ","E-2 ","F-2 ","F#2 ","G-2 ","G#2 ","A-2 ","A#2 ","B-2 "
        DB "C-3 ","C#3 ","D-3 ","D#3 ","E-3 ","F-3 ","F#3 ","G-3 ","G#3 ","A-3 ","A#3 ","B-3 "
        DB "C-4 ","C#4 ","D-4 ","D#4 ","E-4 ","F-4 ","F#4 ","G-4 ","G#4 ","A-4 ","A#4 ","B-4 "
NOTE_ZERO DB "---"
NOTE_MISS DB "***"
PERIOD_TABLE DW 1712,1616,1524,1440,1356,1280,1208,1140,1076,1016,960,906
        DW 856,808,762,720,678,640,604,570,538,508,480,453
        DW 428,404,381,360,339,320,302,285,269,254,240,226
        DW 214,202,190,180,170,160,151,143,135,127,120,113
        DW 107,101,95,90,85,80,75,71,67,63,60,56
PERIOD_TABLE_FT0E
;FTp01 DW 1700,1604,1514,1430,1348,1274,1202,1134,1070,1010,954,900
;      DW 850,802,757,715,674,637,601,567,535,505,477,450
;      DW 425,401,379,357,337,318,300,284,268,253,239,225
;      DW 213,201,189,179,169,159,150,142,134,126,119,113
;      DW 106,100,94,89,84,79,75,71,67,63,59,56
;FTp02 DW 1688,1592,1504,1418,1340,1264,1194,1126,1064,1004,948,894
;      DW 844,796,752,709,670,632,597,563,532,502,474,447
;      DW 422,398,376,355,335,316,298,282,266,251,237,224
;      DW 211,199,188,177,167,158,149,141,133,125,118,112
;      DW 105,99,94,88,83,79,74,70,66,62,59,56
;FTp03 DW 1676,1582,1492,1408,1330,1256,1184,1118,1056,996,940,888
;      DW 838,791,746,704,665,628,592,559,528,498,470,444
;      DW 419,395,373,352,332,314,296,280,264,249,235,222
;      DW 209,198,187,176,166,157,148,140,132,125,118,111
;      DW 104,99,93,88,83,78,74,70,66,62,59,55
;FTp04 DW 1664,1570,1482,1398,1320,1246,1176,1110,1048,990,934,882
;      DW 832,785,741,699,660,623,588,555,524,495,467,441
;      DW 416,392,370,350,330,312,294,278,262,247,233,220
;      DW 208,196,185,175,165,156,147,139,131,124,117,110
;      DW 104,98,92,87,82,78,73,69,65,62,58,55
;FTp05 DW 1652,1558,1472,1388,1310,1238,1168,1102,1040,982,926,874
;      DW 826,779,736,694,655,619,584,551,520,491,463,437
;      DW 413,390,368,347,328,309,292,276,260,245,232,219
;      DW 206,195,184,174,164,155,146,138,130,123,116,109
;      DW 103,97,92,87,82,77,73,69,65,61,58,54
;FTp06 DW 1640,1548,1460,1378,1302,1228,1160,1094,1032,974,920,868
;      DW 820,774,730,689,651,614,580,547,516,487,460,434
;      DW 410,387,365,345,325,307,290,274,258,244,230,217
;      DW 205,193,183,172,163,154,145,137,129,122,115,109
;      DW 102,96,91,86,81,77,72,68,64,61,57,54
;FTp07 DW 1628,1536,1450,1368,1292,1220,1150,1086,1026,968,914,862
;      DW 814,768,725,684,646,610,575,543,513,484,457,431
;      DW 407,384,363,342,323,305,288,272,256,242,228,216
;      DW 204,192,181,171,161,152,144,136,128,121,114,108
;      DW 102,96,90,85,80,76,72,68,64,60,57,54
;FTm08 DW 1814,1712,1616,1524,1440,1356,1280,1208,1140,1076,1016,960
;      DW 907,856,808,762,720,678,640,604 ,570,538,508,480
;      DW 453,428,404,381,360,339,320,302,285,269,254,240
;      DW 226,214,202,190,180,170,160,151,143,135,127,120
;      DW 113,107,101,95,90,85,80,75,71,67,63,60
;FTm07 DW 1800,1700,1604,1514,1430,1350,1272,1202,1134,1070,1010,954
;      DW 900,850,802,757,715,675,636,601,567,535,505,477
;      DW 450,425,401,379,357,337,318,300,284,268,253,238
;      DW 225,212,200,189,179,169,159,150,142,134,126,119
;      DW 112,106,100,94,89,84,79,75,71,67,63,59
;FTm06 DW 1788,1688,1592,1504,1418,1340,1264,1194,1126,1064,1004,948
;      DW 894,844,796,752,709,670,632,597,563,532,502,474
;      DW 447,422,398,376,355,335,316,298,282,266,251,237
;      DW 223,211,199,188,177,167,158,149,141,133,125,118
;      DW 111,105,99,94,88,83,79,74,70,66,62,59
;FTm05 DW 1774,1676,1582,1492,1408,1330,1256,1184,1118,1056,996,940
;      DW 887,838,791,746,704,665,628,592,559,528,498,470
;      DW 444,419,395,373,352,332,314,296,280,264,249,235
;      DW 222,209,198,187,176,166,157,148,140,132,125,118
;      DW 111,104,99,93,88,83,78,74,70,66,62,59
;FTm04 DW 1762,1664,1570,1482,1398,1320,1246,1176,1110,1048,988,934
;      DW 881,832,785,741,699,660,623,588,555,524,494,467
;      DW 441,416,392,370,350,330,312,294,278,262,247,233
;      DW 220,208,196,185,175,165,156,147,139,131,123,117
;      DW 110,104,98,92,87,82,78,73,69,65,61,58
;FTm03 DW 1750,1652,1558,1472,1388,1310,1238,1168,1102,1040,982,926
;      DW 875,826,779,736,694,655,619,584,551,520,491,463
;      DW 437,413,390,368,347,328,309,292,276,260,245,232
;      DW 219,206,195,184,174,164,155,146,138,130,123,116
;      DW 109,103,97,92,87,82,77,73,69,65,61,58
;FTm02 DW 1736,1640,1548,1460,1378,1302,1228,1160,1094,1032,974,920
;      DW 868,820,774,730,689,651,614,580,547,516,487,460
;      DW 434,410,387,365,345,325,307,290,274,258,244,230
;      DW 217,205,193,183,172,163,154,145,137,129,122,115
;      DW 108,102,96,91,86,81,77,72,68,64,61,57
;FTm01 DW 1724,1628,1536,1450,1368,1292,1220,1150,1086,1026,968,914
;      DW 862,814,768,725,684,646,610,575,543,513,484,457
;      DW 431,407,384,363,342,323,305,288,272,256,242,228
;      DW 216,203,192,181,171,161,152,144,136,128,121,114
;      DW 108,101,96,90,85,80,76,72,68,64,60,57
PERIOD_TABLE_END
PERIOD_TABLE_FT_LN EQU PERIOD_TABLE_FT0E-PERIOD_TABLE
;------------------
PGC NOP
PATTERN_NOW_PG NOP
PATTERN_NOW2_PG NOP

PATTERN_NOW DW 0
PATTERN_NOW2 DW 0
;---------------------------------------
GOGS CALL PBSHW
LSL EQU 28
        LD HL,LOADING_SPRITE : LD DE,#0101+(MAINWW-LSL)/2 : LD BC,LSL : CALL PRSRW ;Loading...TOP
        LD A,%01111110 : CALL PRIAT
        LD HL,LOADING_SPRITE+LSL : LD DE,#0201+(MAINWW-LSL)/2 : LD BC,LSL : CALL PRSRW
        LD A,%01111110 : CALL PRIAT
        LD HL,LOADING_SPRITE+LSL*2 : LD DE,#0301+(MAINWW-LSL)/2 : LD BC,LSL : CALL PRSRW
        LD A,%01111110 : CALL PRIAT

        LD HL,LOADING_SPRITE : LD DE,#0F01+(MAINWW-LSL)/2 : LD BC,LSL : CALL PRSRW ;Loading...BOTTOM
        LD A,%01111110 : CALL PRIAT
        LD HL,LOADING_SPRITE+LSL : LD DE,#1001+(MAINWW-LSL)/2 : LD BC,LSL : CALL PRSRW
        LD A,%01111110 : CALL PRIAT
        LD HL,LOADING_SPRITE+LSL*2 : LD DE,#1101+(MAINWW-LSL)/2 : LD BC,LSL : CALL PRSRW
        LD A,%01111110 : CALL PRIAT

        XOR A : CALL SENDCOM ;RESET FLAGS (DATAandCOMMAND)
        LD A,GS_SOFTRESET : CALL SENDCOM ;REini
        LD A,GS_GETRAMINFO : CALL SENDCOM : CALL GETDAT

        EX AF,AF'
        LD A,GS_LOAD_MODULE : CALL SENDCOM ;sndMOD
        LD A,GS_OPEN_STREAM : CALL SENDCOM ;opnSTRM
        EX AF,AF'

        LD DE,6 : LD H,D : LD L,A
        ADD HL,HL : ADD HL,HL : ADD HL,HL : ADD HL,HL
        ADD HL,DE

        LD A,(BLKZ+1) : CP H
        JR NZ,ZEM
        LD B,A : LD A,(BLKZ) : CP L : LD A,B
        JR Z,NOI
ZEM JP NC,BRKA
NOI OR A : JR Z,NA

NOIR PUSH AF
        LD B,0 : CALL GSLOAD
        POP AF
        DEC A : JR NZ,NOIR

NA LD A,(BLKZ) : LD B,A
        CALL GSLOAD

        LD A,GS_CLOSE_STREAM : CALL SENDCOM
        IN A,(#B3) : OUT (#B3),A ;MODULE NUMBER
        LD A,MODPLAY : CALL SNDCOM
;-------
        CALL GIPAGPL ;poz file at start

        LD C,PG0
LOAD_PATTERNS PUSH BC : LD A,C : CALL MNGCVPL : LD HL,LOBU : LD B,32 : CALL LOAD512
        POP BC : CP #0F : JR Z,LPE : INC C : LD A,C : CP PG0+PGS : JR C,LOAD_PATTERNS
LPE LD A,PG0 : CALL MNGCVPL

        LD A,(MOD_SONG_LENGTH) : LD (POZS),A

        LD HL,LOBU : LD DE,TXT2 : LD B,CONTLNG
        CALL FLLNAME

        LD HL,TXT2 : LD DE,#0C01+TITLELNG : LD BC,20 : CALL PRSRW
;LD A,%01111110:CALL PRIAT

        LD HL,MODE1 : LD DE,EDITOR0
FILE_INFO PUSH DE : PUSH HL
        LD HL,(FILENAME) : LD DE,TXT2 : LD B,CONTLNG : CALL FLLNAME

        LD HL,TXT2 : LD DE,#0B01+TITLELNG : LD BC,CONTLNG : CALL PRSRW
;LD A,%01111110:CALL PRIAT
        POP HL : LD DE,#0901+TITLElng : CALL TXTPR
        POP HL : LD DE,#0801+TITLElng : CALL TXTPR

        LD HL,TXT2 : LD (HL)," " : LD DE,HL : LD BC,CONTLNG-1 : INC DE : LDIR

        LD HL,WAIT_SPRITE : LD DE,#0101+(MAINWW-LSL)/2 : LD BC,LSL : CALL PRSRW : LD A,%01111110 : CALL PRIAT
        LD HL,WAIT_SPRITE+LSL : LD DE,#0201+(MAINWW-LSL)/2 : LD BC,LSL : CALL PRSRW : LD A,%01111110 : CALL PRIAT
        LD HL,WAIT_SPRITE+LSL*2 : LD DE,#0301+(MAINWW-LSL)/2 : LD BC,LSL : CALL PRSRW
        LD A,%01111110 : CALL PRIAT
        RET

FLLNAME LD A,(HL) : OR A : JR NZ,$+5 : LD A," " : DEC HL
        INC HL : LD (DE),A : INC DE
        DJNZ FLLNAME
        RET

BRKA LD A,#D2 : CALL SENDCOM
        RET
;---------------------------------------
GSLOAD PUSH BC

        CALL PBPR
        LD HL,LOBU2 : LD B,4 : CALL LOAD512

        LD HL,LOBU2
        LD BC,#00B3 : LD E,B
TE0 IN A,(#BB) : RLCA : JR C,TE0 : OUTI
TE1 IN A,(#BB) : RLCA : JR C,TE1 : OUTI
TE2 IN A,(#BB) : RLCA : JR C,TE2 : OUTI
TE3 IN A,(#BB) : RLCA : JR C,TE3 : OUTI
TE4 IN A,(#BB) : RLCA : JR C,TE4 : OUTI
TE5 IN A,(#BB) : RLCA : JR C,TE5 : OUTI
TE6 IN A,(#BB) : RLCA : JR C,TE6 : OUTI
TE7 IN A,(#BB) : RLCA : JR C,TE7 : OUTI
        DEC E : JP NZ,TE0

        POP BC : DJNZ GSLOAD
        RET
;-------
SNDCOM OUT (#BB),A : RET
SENDCOM OUT (#BB),A
GSWC IN A,(#BB)
        RRCA
        JR C,GSWC
        RET
GWC IN A,(#BB) : RRCA : RET
;-------
SENDDAT OUT (#B3),A
GSWD IN A,(#BB) : RLCA : JR C,GSWD : RET
;-------
GETDAT IN A,(#BB) : RLCA : JR NC,GETDAT
GTDAT IN A,(#B3)
        RET
GWD IN A,(#BB) : RLCA : RET
;---------------------------------------
GSFET LD A,#80 : OUT (#33),A ;NGS Hard Reset
        HALT : HALT ;0.998

        IN A,(#B3)
        LD B,0 : LD C,A
STAB IN A,(#B3) : CP C : JR NZ,WSE : DJNZ STAB

STA LD A,#23 : CALL SNDCOM : CALL COMWAIT : JR Z,WSE
        IN A,(#B3) : CP 3 : JR C,WSE

WNE LD A,1 : OUT (#B3),A : LD A,#6A : CALL SENDCOM
        XOR A : OUT (#B3),A : LD A,#6B : CALL SENDCOM
        XOR A
;-------
WZE LD (GSENA),A
        PUSH AF : LD A,#F3 : CALL SNDCOM
        POP AF
        RET
WSE LD A,1 : OR A : JR WZE

COMWAIT PUSH IX
        LD IX,WAITWND : CALL PRWOW
        LD BC,49*10
DIK EI : HALT : DEC BC : LD A,B : OR C : JR Z,TIME_OUT
        LD HL,BC : LD DE,49
        XOR A
        LD A,"0"
SUB SBC HL,DE : INC A : JR NC,SUB
        DEC A : LD (WAITSEC),A
        PUSH HL : PUSH DE : PUSH BC : LD HL,WAITING_GS : LD DE,#0101 : CALL TXTPR
        POP BC : POP DE : POP HL
        IN A,(#BB) : RRCA : JR C,DIK
        INC B
TIME_OUT PUSH AF : CALL RRESB
        POP AF
        POP IX
        RET
;-------
MUTEGS LD A,#F3 : JP SNDCOM
;---------------------------------------
;---------------------------------------
MIDIminPG EQU 0 ; - 1 MB Buffer
MIDImaxPG EQU 63 ;/
MIDImaxTRAX EQU 64

DEFAULT_TEMPo EQU #0007
DEFAULT_TEMPO EQU #A120
;---------
MIDIMUZ CALL GLOBAL_INITS

        LD IX,MN2WND : CALL PRWOW
        LD A,1 : CALL PRM_PL : JR Z,PRM_ERR : CP 3 : JR NC,PRM_ERR
        DEC A : LD (AYTXTB),A
PRM_ERR LD HL,MODE4 : LD DE,EDITOR0 : CALL FILE_INFO : CALL AYchipPR

        CALL MIDI_LOAD : CP #FF : JP Z,GAFF
        LD HL,0 : LD (MIDIfileLN),HL : LD (MIDIfileLN+2),HL
        PUSH IX : CALL HEADSKIP
        POP IX : OR A : JP NZ,GAFF

        LD HL,MIDIfileLN : LD DE,MIDIfileLN2 : LD BC,4 : LDIR
        LD HL,MIDIfileLN2+2 : LD B,0-1
PBPREP INC B : LD A,(HL) : OR A : JR Z,PBprep : SRL (HL) : DEC HL : RR (HL) : INC HL : JR PBPREP
PBprep DEC HL : LD A,B : LD (PBcn+1),A
        LD A,(HL) : LD (POZS),A : CALL PBCLC : CALL PBPRINT

        CALL MIDI_INIT

        XOR A : LD (MIDIfnFLG),A : LD (POZA),A
        INC A : LD (MIDItsNOW),A
        LD HL,0 : LD (MIDItimer),HL : LD (MIDItimer+2),HL : LD (PBNOW),HL : LD (PBNOW+2),HL
        LD (TMM),HL : LD (TMM2),HL
        LD (TMMI+1),A ;A=1
;---------
MIDIMAIN LD HL,(TMM2) : LD DE,(TMM) : OR A : SBC HL,DE : JR Z,MM
;EI:HALT
        LD IX,MN2WND : CALL CLOCK : CALL MIDIinfo
        CALL ENKE : JR NZ,MIDInEXIT
        CALL SPKE : JR NZ,MIDInEXIT
        CALL ESC : JR NZ,MIDI_EXIT
        CALL F1 : CALL NZ,MIDI_CHIP
        LD A,(MIDItsNOW) : OR A : JR Z,MIDInEXIT
        LD HL,(MIDIfileLN+2) : LD DE,(PBNOW+2) : OR A : SBC HL,DE : JR C,MIDInEXIT : JR NZ,PBcn
        LD HL,(MIDIfileLN+0) : LD DE,(PBNOW+0) : SBC HL,DE : JR C,MIDInEXIT : JR Z,MIDInEXIT
PBcn LD A,0 : LD B,A : LD DE,(PBNOW+1) : OR A : JR Z,PBca
PBcalculon OR A : RR D : RR E : DJNZ PBcalculon
PBca LD BC,(POZA) : LD A,E : CP C : JR Z,MM : LD (POZA),A : CALL PBLNE : CALL PBPRINT

MM LD HL,(TMM) : LD (TMM2),HL
        XOR A : LD (MIDItsNOW),A
        LD IY,TRACKS
DOINtrax CALL INCTIME : CALL Z,TRACKGO
        LD DE,TSTRUCTSIZE : ADD IY,DE
        LD A,(IY+TPOS+2) : INC A : JR NZ,DOINtrax
        JP MIDIMAIN

MIDI_EXIT CALL MIDI_INIT : LD IX,MN2WND : JP GAFF
MIDInEXIT CALL MIDI_INIT : LD IX,MN2WND : JP NEXT

MIDIinfo LD HL,MTTEMPO
        LD A,(MIDITEMPO+2) : CALL NORK8BIT
        LD A,(MIDITEMPO+1) : CALL NORK8BIT
        LD A,(MIDITEMPO+0) : CALL NORK8BIT
        LD HL,MTPPQN
        LD A,(PPQN+1) : CALL NORK8BIT
        LD A,(PPQN+0) : CALL NORK8BIT
        LD HL,MTTICKPI
        LD A,(TICKPI+1) : CALL NORK8BIT
        LD A,(TICKPI+0) : CALL NORK8BIT
        LD HL,MTTRACKS
        LD A,(MIDItsNOW) : CALL NORK8BIT
        LD HL,MIDITEXT : LD DE,#0501 : JP TXTPR
;---------
HEADSKIP XOR A : CALL MNGCVPL
        LD HL,LOBU : LD DE,MIDIHEAD : LD B,8 : CALL SRHSTR : RET NZ
        LD A,(HL) : INC HL : OR A : RET NZ ; format v0/1 big endian
        LD A,(HL) : INC HL : CP 2 : RET NC ;

        LD A,(HL) : INC HL : OR A : RET NZ ; tracks big endian
        LD A,(HL) : INC HL : CP MIDImaxTRAX+1 : RET NC
        LD (MIDITRACKS),A

        LD DE,DEFAULT_TEMPO : LD (MIDITEMPO),DE
        LD A,DEFAULT_TEMPo : LD (MIDITEMPO+2),A
        LD A,(HL) : INC HL : LD (PPQN+1),A ;PPQN big endian
        LD A,(HL) : INC HL : LD (PPQN),A ;

        CALL MIDI_TRACKS : LD A,(TRACKS+2) : CP #FF : RET Z
        CALL TICKS
        RET
;---------
INCTIME LD A,(IY+TEOT) : OR A : RET NZ
        LD HL,MIDItsNOW : INC (HL)
        LD A,(IY+TWAITflg) : OR A : RET Z

        LD A,(MIDItimer+3) : CP (IY+TDELTAtime+3) : JR C,Texit : JR NZ,Tyo
        LD A,(MIDItimer+2) : CP (IY+TDELTAtime+2) : JR C,Texit : JR NZ,Tyo
        LD A,(MIDItimer+1) : CP (IY+TDELTAtime+1) : JR C,Texit : JR NZ,Tyo
        LD A,(MIDItimer+0) : CP (IY+TDELTAtime+0) : JR C,Texit : JR NZ,Tyo
Tyo XOR A
        RET
Texit OR 1
        RET
;---------
TRACKGO LD A,(IY+TEOT) : OR A : RET NZ
        LD L,(IY+TPOS+0)
        LD H,(IY+TPOS+1)
        LD A,(IY+TPOS+2) : CALL MIDIpgUP
        PUSH HL : CALL MIDI
        POP DE
        PUSH HL : OR A : SBC HL,DE : JR Z,PBinc
        LD DE,(PBNOW) : ADD HL,DE : LD (PBNOW),HL : JR NC,PBinc
        LD HL,(PBNOW+2) : INC HL : LD (PBNOW+2),HL
PBinc POP HL
        LD A,H : CP #C0 : JR NC,POSok
        OR %11000000 : LD H,A : INC (IY+TPOS+2)
POSok LD (IY+TPOS+0),L
        LD (IY+TPOS+1),H
        LD A,(IY+TWAITflg) : OR A : JR Z,TRACKGO
        RET
;---------
MIDI CALL DELTAH : RET NZ

        LD A,(HL) : INC HL : BIT 7,A : JR NZ,PREV
        LD A,(IY+TRUN) : DEC HL
PREV CP #FF : JR Z,SKIP
        CP #F0 : JR Z,MUGEN

        CP #F7 : JR Z,MUGENno
        LD (IY+TRUN),A
        CP #F2 : JR Z,THREEByTE
        CP #F3 : JR Z,TWOByTE
        LD B,A : AND #F0
        CP %11010000 : JR Z,TWOBYTE ;#D0
        CP %11000000 : JR Z,TWOBYTE ;#C0
        CP %10000000 : JR Z,THREEBYTE ;#80
        CP %10010000 : JR Z,THREEBYTE ;#90
        CP %10100000 : JR Z,THREEBYTE ;#A0
        CP %10110000 : JR Z,THREEBYTE ;#B0
        CP %11100000 : JR Z,THREEBYTE ;#E0
        JP THREEbyte
THREEBYTE LD A,B
THREEByTE CALL MIDI_OUT
        LD A,(HL) : INC HL : CALL MIDI_OUT
        LD A,(HL) : INC HL : JP MIDI_OUT
TWOBYTE LD A,B
TWOByTE CALL MIDI_OUT
        LD A,(HL) : INC HL : JP MIDI_OUT
THREEbyte LD A,(HL) : INC HL
TWObyte LD A,(HL) : INC HL : RET
MUGEN CALL MIDI_OUT
        LD A,(HL) : INC HL : CP #40 : JR C,MUGENnO
        CALL MIDI_OUT
MUGENL LD A,(HL) : INC HL
        PUSH AF : CALL MIDI_OUT
        POP AF : CP #F7 : RET Z
        JR MUGENL
SKIP LD A,(HL) : INC HL
        LD C,(HL) : INC HL
        CP #03 : JR Z,TNAME
        CP #51 : JR Z,TEMPO
        CP #2F : JR Z,ENDofTRACK
        JR MUGENoo
MUGENnO LD C,A : JR MUGENoo
MUGENno LD C,(HL) : INC HL
MUGENoo LD B,0 : ADD HL,BC
        RET
TEMPO LD A,(HL) : INC HL : LD (MIDITEMPO+2),A ;say no to big endian
        LD A,(HL) : INC HL : LD (MIDITEMPO+1),A
        LD A,(HL) : INC HL : LD (MIDITEMPO+0),A
        JP TICKS
ENDofTRACK LD (IY+TEOT),#FF : RET
TNAME LD A,(MIDIfnFLG) : OR A : JR NZ,MUGENoo : INC A : LD (MIDIfnFLG),A
        LD A,C
        OR A : JR Z,MUGENoo
        SUB CONTLNG : JR C,$+2+2 : LD C,CONTLNG
        PUSH AF
        LD DE,TXT2 : LD B,0 : LDIR
        PUSH HL : LD IX,MN2WND : LD HL,TXT2 : LD DE,#0C01+TITLELNG : LD BC,MAINWW-TITLELNG : CALL PRSRW
        POP HL
        LD A,(IY+TPOS+2) : CALL MIDIpgUP
        POP AF : LD C,A : RET Z : JR NC,MUGENoo
        RET
;---------
FLAGOFF XOR A : LD (IY+TWAITflg),A : RET
DELTAH LD A,(IY+TWAITflg) : OR A : JR NZ,FLAGOFF

        LD C,(HL) : INC HL
        LD DE,0 : LD B,D : LD A,C : RLCA : JR NC,DHL
        RES 7,C
CCC SRL D : LD D,E
        RR D : LD E,B
        RR E : LD B,C
        RR B : LD C,0
        RR C
        LD A,(HL) : INC HL
        BIT 7,A : JR Z,SLAST
        RES 7,A : OR C : LD C,A
        JP CCC
SLAST OR C : LD C,A
DHL LD A,D : OR E : OR B : OR C
        LD (IY+TWAITflg),A : RET Z
        LD A,(HL) : CP #FF : JR NZ,NOeot
        INC HL : LD A,(HL) : DEC HL : CP #2F : RET Z
NOeot LD A,(IY+TDELTAtime+0) : ADD A,C : LD (IY+TDELTAtime+0),A
        LD A,(IY+TDELTAtime+1) : ADC A,B : LD (IY+TDELTAtime+1),A
        LD A,(IY+TDELTAtime+2) : ADC A,E : LD (IY+TDELTAtime+2),A
        LD A,(IY+TDELTAtime+3) : ADC A,D : LD (IY+TDELTAtime+3),A
        OR 1
        RET
;------------
;71680=Pent t/int
;------------
TICKS PUSH HL
        LD BC,(MIDITEMPO+2) : LD IX,(MIDITEMPO)
        LD A,B : LD DE,(PPQN) : CALL DIVacixDE
        OR C : LD HL,#5000 ;+#400
        PUSH IX
        POP DE : JR Z,NOTC
        LD E,D : LD D,C : LD C,H : XOR A
        JR TICKNEXT
NOTC LD A,H : LD C,L
TICKNEXT CALL DIVacDE
        LD (TICKPI+1),A : LD A,C
        LD (TICKPI+0),A
        XOR A
        ADD HL,HL : ADC A,0 : ADD HL,HL : ADC A,0 : ADD HL,HL : ADC A,0 ;*8
        LD C,A : XOR A
        PUSH HL
        POP IX : CALL DIVacixDE
        PUSH IX
        POP HL : LD (MIDIintREM+0),HL
        POP HL
        XOR A
        RET
;-----------
MIDI_CHIP_NOW LD A,(AYTXTB) : OR A : LD A,#FF : JR Z,$+4 : LD A,#FE : OUT (C),A : RET

AYchipPR LD A,(AYTXTB) : LD HL,AYTXT1 : OR A : JR Z,AYPR
        LD BC,(AYTXTB+1) : LD B,0 : ADD HL,BC
AYPR LD (CHIPNOW),HL : LD HL,F1CHIP : LD DE,#060A : JP TXTPR
MIDI_CHIP LD A,(AYTXTB) : XOR 1 : LD (AYTXTB),A : CALL AYchipPR
        LD BC,#FFFD : CALL MIDI_CHIP_NOW
        LD A,#07 : OUT (C),A
        LD BC,#BFFD : LD A,#FC : OUT (C),A
        EI : HALT
        RET
MIDI_INIT LD BC,#FFFD : CALL MIDI_CHIP_NOW
        LD A,#07 : OUT (C),A ;AY-RS232/MIDI
        LD BC,#BFFD : LD A,#FC : OUT (C),A
MIDI_RES EI : HALT
        LD A,#FF
MIDI_OUT PUSH AF
        LD BC,0+%01 : CALL TURBOPL ;7 MHz no waits
        LD DE,#FAFE ;D=0, E=1
        LD BC,#FFFD : LD A,#E : OUT (C),A
        LD BC,#BFFD
        POP AF
        DI
        OUT (C),D : DS 19+(28+1) ;START
        JP $+3
        RRA : JP C,$+3+2+3 : OUT (C),D : JP $+3+2+3 : OUT (C),E : JP $+3 : DS 19+(28+1) : RRA : JP C,$+3+2+3 : OUT (C),D : JP $+3+2+3 : OUT (C),E : JP $+3 : DS 19+(28+1) : RRA : JP C,$+3+2+3 : OUT (C),D : JP $+3+2+3 : OUT (C),E : JP $+3 : DS 19+(28+1) : RRA : JP C,$+3+2+3 : OUT (C),D : JP $+3+2+3 : OUT (C),E : JP $+3 : DS 19+(28+1) : RRA : JP C,$+3+2+3 : OUT (C),D : JP $+3+2+3 : OUT (C),E : JP $+3 : DS 19+(28+1) : RRA : JP C,$+3+2+3 : OUT (C),D : JP $+3+2+3 : OUT (C),E : JP $+3 : DS 19+(28+1) : RRA : JP C,$+3+2+3 : OUT (C),D : JP $+3+2+3 : OUT (C),E : JP $+3 : DS 19+(28+1) : RRA : JP C,$+3+2+3 : OUT (C),D : JP $+3+2+3 : OUT (C),E : JP $+3 : DS 19+(28+1)
        OUT (C),E ;END
        EI
        LD BC,0+%10 : CALL TURBOPL ;14 MHz'n'waits
        XOR A
        RET

MIDI_LOAD LD A,(DADE) : CP 16 : LD A,#FF : RET NC ; 1MB MAX

        LD A,MIDIminPG : LD (MIDIL+1),A
MIDIL LD A,0 : CALL MNGCVPL : LD HL,LOBU : LD B,32 : CALL LOAD512 : CP #0F : RET Z
        LD A,(MIDIL+1) : INC A : CP MIDImaxPG+1 : RET NC
        LD (MIDIL+1),A : JR MIDIL

MIDI_TRACKS LD IY,TRACKS
        LD A,MIDIminPG : LD (MIDIpgNOW),A : CALL MIDIpgUP

        LD A,(MIDITRACKS) : LD C,A
TRACKSparse LD DE,MIDITRACK : LD B,4 : CALL SRHSTR : JP NZ,MTEND
        LD A,(HL) : LD (IY+TLEN+3),A : INC HL
        LD A,(HL) : LD (IY+TLEN+2),A : LD B,A : INC HL
        LD A,(HL) : LD (IY+TLEN+1),A : LD D,A : INC HL
        LD A,(HL) : LD (IY+TLEN+0),A : LD E,A : INC HL
        PUSH HL : PUSH DE
        LD HL,(MIDIfileLN) : ADD HL,DE : LD (MIDIfileLN),HL
        LD HL,(MIDIfileLN+2) : LD D,0 : LD E,B : ADC HL,DE : LD (MIDIfileLN+2),HL
        POP DE : POP HL
        LD (IY+TPOS+0),L
        LD (IY+TPOS+1),H : LD A,(MIDIpgNOW)
        LD (IY+TPOS+2),A
        XOR A
        LD (IY+TWAITflg),A
        LD (IY+TRUN),A
        LD (IY+TEOT),A
        LD (IY+TDELTAtime+0),A
        LD (IY+TDELTAtime+1),A
        LD (IY+TDELTAtime+2),A
        LD (IY+TDELTAtime+3),A

        ADD HL,DE : JR C,PAGEADD
        LD A,B : OR A : JR Z,PAGEnoCHANGE
        LD A,(MIDIpgNOW)
        ADD A,B : JR C,MTEND : ADD A,B : JR C,MTEND : ADD A,B : JR C,MTEND : ADD A,B : JR C,MTEND
        JR PAGEadd
PAGEADD LD A,(MIDIpgNOW)
        ADD A,B : JR C,MTEND : ADD A,B : JR C,MTEND : ADD A,B : JR C,MTEND : ADD A,B : JR C,MTEND
        LD B,A : LD A,H
        RLCA : RL B : RLCA : RL B
        LD A,H : OR %11000000 : LD H,A : LD A,B
PAGEadd CP MIDImaxPG+1 : JR NC,MTEND
        LD (MIDIpgNOW),A : CALL MIDIpgUP
PAGEnoCHANGE
        LD DE,TSTRUCTSIZE : ADD IY,DE
        DEC C : JP NZ,TRACKSparse
MTEND LD A,#FF
        LD (IY+0),A
        LD (IY+1),A
        LD (IY+2),A
        RET

MIDIpgUP PUSH HL : PUSH AF : CALL MNGCVPL
        POP AF : INC A : CALL MNG0VPL
        POP HL
        RET

MIDITEXT DB "Tempo:#",6,6
MTTEMPO DB "000000",7,7," PPQN:#",6,6
MTPPQN DB "0000",7,7," INT:#",6,6
MTTICKPI DB "0000",7,7," Tracks:#",6,6
MTTRACKS DB "00",0
;---------------------------------------
SRHSTR LD A,(DE) : CP (HL) : RET NZ : INC HL : INC DE : DJNZ SRHSTR : RET
;---------------------------------------
MIDIpgNOW NOP
MIDItsNOW NOP
MIDItimer DS 4
;-----------
MIDITEMPO DS 4 ;Quarter-note duration in us
PPQN DS 2 ;Pulses per quarter-note
TICKPI DS 2 ;ticks/int
MIDIintREM DS 2 ;ticks/int remaider
;-----------
MIDIfnFLG NOP
MIDITRACKS NOP
MIDIfileLN DS 4
MIDIfileLN2 DS 4
;-----------
;Track STRUCT:
TSTRUCTSIZE EQU 16 ;(14)

TPOS EQU 0
TLEN EQU TPOS+3
TDELTAtime EQU TLEN+4
TWAITflg EQU TDELTAtime+4
TRUN EQU TWAITflg+1
TEOT EQU TRUN+1
;-----------
TRACKS EQU LOBU3 ; 4Kb
TRACKSEND EQU TRACKS+MIDImaxTRAX*TSTRUCTSIZE
;-----------
MIDIHEAD DB "MThd",0,0,0,6
MIDITRACK DB "MTrk"
;---------------------------------------
TUNST EQU #0000
MDATA EQU TUNST+350
TEMPOdmm EQU TUNST+64
DDAT EQU TUNST+69
LOOPT EQU TUNST+65
ENDT EQU TUNST+67
INDAT EQU TUNST+90
PATSIZE EQU TUNST+12
PATS EQU TUNST+14

BUFF256 EQU #C000-256
;-------
AYregSEL EQU #FFFD
AYregDAT EQU #BFFD
;-------
DMMMUZ CALL GLOBAL_INITS
        CALL LOAD_DMM_PLAYER
        CALL DMM_INITS

        CALL LOAD_DMM : JP C,GAF2
;---------
        CALL DMM_INTERFACE
;---------
        LD BC,0+%01 : CALL TURBOPL ;7 MHz no waits
        CALL PLAY
        DI : DEC A : JR Z,$+3 : INC A : LD (ESTAT),A
        LD HL,(IM2HAND+1) : LD (#5BFF),HL
        EI : HALT
;---------
        CALL DMM_DEFACE
;---------
        JP GAF2
;---------------------------------------
DMM_INTERFACE LD IX,MN2WND : CALL PRWOW
        LD HL,MODE5 : LD DE,EDITOR1 : CALL FILE_INFO
        LD A,(ENDT) : LD (POZS),A
        CALL PBCLC : CALL PBPRINT
        LD A,1 : LD (DMMint+1),A
        RET
DMM_DEFACE LD IX,MN2WND : CALL RRESB
        RET
;---------------------------------------
LOAD_DMM_PLAYER LD A,1 : CALL MNGC_PL
        LD HL,#C000 : LD DE,LOBU3 : LD BC,#1000 : LDIR
        RET
;---------------------------------------
DMM_INITS XOR A
        LD (ENT),A
        LD (ABT),A
        LD (POZA),A
        LD (DMMint+1),A
;---------
        LD (PLAY_LP+1),A
        LD (LOAD256+1),A
        LD A,1 : LD (ESTAT),A
        LD A,2 : LD (TMMI+1),A
;---------
        LD IX,BKTAB : LD B,6
DMMclear PUSH BC : LD A,(IX) : CALL MNGCVPL : INC IX
        LD HL,#C000 : LD DE,#C001 : LD BC,#4000-1 : LD (HL),L : LDIR
        POP BC : DJNZ DMMclear
        RET

;---------------------------------------
LOAD256 LD A,0 : OR A : JR Z,NOBUFFER
        XOR A : LD (LOAD256+1),A
        PUSH BC : EX DE,HL : LD HL,BUFF256 : LD BC,256 : LDIR : EX DE,HL
        POP BC : DEC B : RET Z
NOBUFFER SRL B : JP NC,LOAD512
        LD A,1 : LD (LOAD256+1),A
        INC B : CALL LOAD512
        LD BC,256 : OR A : SBC HL,BC
        PUSH HL : LD DE,BUFF256 : LDIR
        POP HL
        RET

DMM_ERR SCF : RET
;--------
LOAD_DMM LD A,10 : CALL MNG0VPL

        LD HL,TUNST : LD B,1 : CALL LOAD256
        LD A,(TUNST+68) : OR A : JR Z,DMM_ERR
        DEC A : LD B,A : JR Z,DMM_ERR
        CP 64 : JR NC,DMM_ERR
        CALL LOAD256

        LD IX,TUNST
        XOR A : LD (pBKCOU+2),A
LD1 LD A,(IX+1)
        AND 63
        LD B,A
        LD A,(IX) : OR A : JR Z,$+3 : INC B
        OR A : RR B : INC B : LD A,B : CP 1 : JR Z,ENDLOAD
        CP 34 : JR NC,DMM_ERR
        CP 33 : JR NZ,NORMAL
        LD B,32
NORMAL PUSH IX
        LD IX,BKTAB
pBKCOU LD A,(IX+0) : CALL MNGCVPL
        LD HL,#E000 : CALL LOAD256
        POP IX

        LD HL,#E000 : LD DE,#C000 : LD BC,#2000
D1 LD A,(HL) : INC HL
        PUSH AF : AND #0F : OR #A0 : INC A : LD (DE),A : INC DE
        POP AF
        AND #F0
        RRCA : RRCA : RRCA : RRCA
        OR #A0 : INC A
        LD (DE),A : INC DE
        DEC BC : LD A,B : OR C : JR NZ,D1

        LD A,(pBKCOU+2) : INC A : CP 6 : JR Z,ENDLOAD
        LD (pBKCOU+2),A
        INC IX : INC IX
        JP LD1

ENDLOAD LD IX,INDAT
        LD C,16
        LD DE,16
EL1 LD L,(IX+12)
        LD H,(IX+13) : DEC HL
        LD A,(IX+11) : AND %111 : CALL MNGCVPL

        LD A,(IX) : CP "." : JR Z,EL3
        LD B,12
EL2 LD (HL),0 : DEC HL : DJNZ EL2
EL3 ADD IX,DE : DEC C : JR NZ,EL1
        XOR A
        RET

;---------------------------------------
; Claude - 2026-12-13 - begin
; Заголовок разбирается до окна плеера (прежде здесь открывалось окно и
; читался первый сектор — теперь он читается в WAVHDR). Формат, который плеер
; не играет (24 и 32 бита, не PCM, больше двух каналов), — окно с сообщением
; вместо окна плеера и выход по клавише: прежде такой файл шёл как 8-битный,
; шумом, и окно писало «8-bit WAV».
WAVMUZ CALL WAVHDR
        CALL WFMT : JP NZ,WBAD
        LD IX,MN2WND : CALL PRWOW
; Claude - 2026-12-13 - end

; Claude - 2026-12-12 - begin
; Частота WAV. Прежде частота бралась по таблице (8000 / 11025 / 16000 /
; 22050 / 44100) числом прерываний GS на отсчёт: 44100 и любая неизвестная
; играли на 37500 (на 15% медленнее), 22050 и 11025 — на 2% быстрее, 8000 —
; на 8%. Теперь заголовок разбирается по блокам «fmt » и «data» (частота,
; каналы, разрядность), шаг по файлу на прерывание GS (37500 в секунду)
; считается из частоты, а файл чаще 37500 Гц хост прореживает до неё.
; 16 бит — старший байт отсчёта. Стерео чаще 25000 Гц сводится в моно:
; классический GS на 12 МГц больше двух байтов на кадр не успевает принять.
        CALL WAVSET
        CALL WSPAN
; Claude - 2026-12-12 - end
        LD HL,MODE2 : LD DE,EDITOR0 : CALL FILE_INFO
        LD HL,WAV_MODE : LD DE,#050A : CALL TXTPR

        CALL PBSHW

; Claude - 2026-12-12 - begin
; GS после прошлого WAV ждёт следующий (WRES): условный байт, ответ — и код
; грузится сразу, без сброса GS. Ответа нет — обычный путь через ПЗУ.
        LD A,(WRES) : OR A : JR Z,WFULL
        XOR A : LD (WRES),A
        CALL WHAND : JR Z,WLOAD
WFULL
; Claude - 2026-12-12 - end
        XOR A
        OUT (#B3),A
        OUT (#BB),A
        IN A,(#BB)

        LD A,#F3 : CALL SENDCOM

; Claude - 2026-12-12 - begin
WLOAD ;сюда — после ответа загрузчика GS (WHAND)
; Claude - 2026-12-12 - end
        LD A,#00 : OUT (#B3),A
        LD A,#14 : CALL SENDCOM : CALL GSWD
        LD A,#02 : CALL SENDDAT

        LD A,#00 : CALL SENDDAT
        LD A,#40 : CALL SENDDAT

        LD HL,TOGS : LD BC,#0200
WAV2 PUSH BC
        LD A,(HL) : CALL SENDDAT : INC HL
        POP BC
        DEC BC : LD A,B : OR C : JR NZ,WAV2

        XOR A : OUT (#B3),A
        LD A,#13 : CALL SENDCOM : CALL GSWD
        LD A,#40 : CALL SENDDAT

        XOR A : OUT (#BB),A
        IN A,(#B3)

        XOR A
        LD (WVMD),A
        LD A,32
        LD (MINB),A

        LD A,(BLKZ+1) : OR A : JR Z,MNI
        LD B,A
BIG LD C,0 : CALL BG : JR NZ,NX
        DJNZ BIG

MNI LD A,(BLKZ) : OR A : JR Z,EDWV
        LD C,A : CALL BG : JR NZ,NX

        LD A,1 : LD (WVMD),A

EDWV LD A,#FF : CALL SENDCOM
; Claude - 2026-12-12 - begin
        CALL WMARK
; Claude - 2026-12-12 - end

        CALL ENKE
        LD A,(WVMD) : OR A : JP Z,GAFF
        JP NEXT
;-------
NX DEC A : JR NZ,EXWV
NXWV LD A,1 : LD (WVMD),A
EXWV LD A,#FE
        JR EDWV+2
;-------
; Claude - 2026-12-12 - begin
BG PUSH BC : CALL WBLK ;блок 2048 байт файла: разбор и передача в GS
; Claude - 2026-12-12 - end
        CALL CLOCK
        POP BC

        LD HL,MINB
        LD A,(HL) : OR A : JR Z,FFF
        DEC (HL)

        XOR A
        LD (ABT),A
        LD (ENT),A
        JR HHH
FFF LD A,(ENT) : OR A : JR NZ,NXF
        LD A,(ABT) : OR A : JR NZ,EXF
HHH DEC C : JR NZ,BG
        XOR A
        RET
;-------
NXF LD A,1 : OR A : RET
EXF LD A,2 : OR A : RET
; Claude - 2026-12-12 - begin
;---------------------------------------
; Claude - 2026-12-13 - begin
; WAVHDR — заголовок: WTAG (формат), WCH, WRATE (24 бита), WBITS, WSUB (подтип
; WAVE_FORMAT_EXTENSIBLE), WDOFS и WDLEN (блок «data»); WSTRM — смещение в
; файле, с которого пойдёт поток: сектор за последним прочитанным.
; Блоки ищутся до 60 КБ от начала файла, сектора читаются подряд (WGB).
; Прежде «data» искался только в первом секторе: у файлов с заполнителем
; перед звуком (блок FLLR у Logic и Pro Tools, звук с 4096-го байта) начало
; и длина звука были неизвестны, и после звука играли ID3 и прочие блоки.
; Без «RIFF» / «WAVE» и блоков остаются поля канонического заголовка:
; +20, +22, +24, +34, данные с 44.
WAVHDR LD HL,#FFFF : LD (WDLEN),HL : LD (WDLEN+2),HL ;длина «data» неизвестна
        LD HL,LOBU2 : LD B,1 : CALL LOAD512 ;первый сектор
        XOR A : LD (WSEC),A
        LD H,A : LD L,A : LD (WSUB),HL
        LD HL,(LOBU2+20) : LD (WTAG),HL
        LD HL,(LOBU2+24) : LD (WRATE),HL
        LD A,(LOBU2+26) : LD (WRATE+2),A
        LD A,(LOBU2+22) : LD (WCH),A
        LD A,(LOBU2+34) : LD (WBITS),A
        LD HL,44 : LD (WDOFS),HL
        LD HL,LOBU2 : LD DE,T_RIFF : CALL CMP4 : JP NZ,WHEND
        LD HL,LOBU2+8 : LD DE,T_WAVE : CALL CMP4 : JP NZ,WHEND
        LD HL,12
WH1 LD (WP),HL ;блок со смещения WP: имя и длина — в WCK
        LD DE,#F000 : OR A : SBC HL,DE : JR NC,WHEND ;дальше 60 КБ не искать
        LD HL,(DADE) : LD A,H : OR L : JR NZ,WH2
        LD HL,(WP) : LD DE,8 : ADD HL,DE : EX DE,HL
        LD HL,(DAHL) : OR A : SBC HL,DE : JR C,WHEND ;за концом файла
WH2 LD HL,(WP) : LD DE,WCK : LD B,8
WH3 CALL WGB : LD (DE),A : INC HL : INC DE : DJNZ WH3
        LD HL,WCK : LD DE,T_DATA : CALL CMP4 : JR NZ,WH4
        LD HL,(WP) : LD DE,8 : ADD HL,DE : LD (WDOFS),HL
        LD HL,WCK+4 : LD DE,WDLEN : LD BC,4 : LDIR ;длина данных
        JR WHEND
WH4 LD HL,WCK : LD DE,T_FMT : CALL CMP4 : CALL Z,WHFMT
        LD HL,(WCK+6) : LD A,H : OR L : JR NZ,WHEND ;блок от 64 КБ — дальше не искать
        LD HL,(WP) : LD DE,(WCK+4) : ADD HL,DE : JR C,WHEND
        LD DE,8 : ADD HL,DE : JR C,WHEND
        BIT 0,L : JR Z,WH1 ;блоки — с чётного байта
        INC HL : LD A,H : OR L : JR NZ,WH1
WHEND LD A,(WSEC) : INC A : ADD A,A : LD H,A : LD L,0 : LD (WSTRM),HL
        RET
; WHFMT — поля «fmt » от начала его данных: формат +0, каналы +2,
; частота +4, разрядность +14, подтип EXTENSIBLE +24 (если блок от 26 байт).
WHFMT LD HL,(WP) : LD DE,8 : ADD HL,DE
        CALL WGB : LD (WTAG),A : INC HL
        CALL WGB : LD (WTAG+1),A : INC HL
        CALL WGB : LD (WCH),A : INC HL : INC HL
        CALL WGB : LD (WRATE),A : INC HL
        CALL WGB : LD (WRATE+1),A : INC HL
        CALL WGB : LD (WRATE+2),A
        LD DE,14-6 : ADD HL,DE
        CALL WGB : LD (WBITS),A
        LD DE,(WCK+4) : LD A,E : SUB 26 : LD A,D : SBC A,0 : RET C
        LD DE,24-14 : ADD HL,DE
        CALL WGB : LD (WSUB),A : INC HL
        CALL WGB : LD (WSUB+1),A
        RET
; WGB — байт файла со смещения HL (меньше 61 КБ): A. Сектора читаются в
; LOBU2 только вперёд, WSEC — сектор в буфере. BC, DE, HL целы.
WGB PUSH BC : PUSH DE : PUSH HL
        LD A,H : SRL A : LD E,A ;сектор
WGB1 LD A,(WSEC) : CP E : JR NC,WGB2
        INC A : LD (WSEC),A
        PUSH DE : LD HL,LOBU2 : LD B,1 : CALL LOAD512 : POP DE
        JR WGB1
WGB2 POP HL : PUSH HL
        LD A,H : AND 1 : OR high LOBU2 : LD H,A
        LD A,(HL)
        POP HL : POP DE : POP BC
        RET
;-------
; WFMT — формат, который плеер играет: PCM (формат 1 или EXTENSIBLE с
; подтипом 1), 1–2 канала, 8 или 16 бит — Z. Иначе NZ, HL — строка для окна,
; C — её длина (чётная: по центру 32 колонок окна).
WFMT LD HL,(WTAG)
        LD A,H : INC A : JR NZ,WF1
        LD A,L : CP #FE : JR NZ,WF1
        LD HL,(WSUB) ;EXTENSIBLE — формат в подтипе
WF1 LD A,H : OR A : JR NZ,WFX
        LD A,(WCH) : CP 3 : JR NC,WFM
        OR A : JR Z,WFX
        LD A,L : CP 1 : JR Z,WF2
        CP 3 : JR NZ,WFX
        LD HL,TFLT : LD C,30 : JR WF3 ;с плавающей точкой
WF2 LD A,(WBITS) : CP 8 : RET Z
        CP 16 : RET Z
        LD HL,TBIT : LD C,24
WF3 LD A,(WBITS) : CP 10 : JR C,WFX
        CP 100 : JR NC,WFX
        LD B,"0"-1 ;разрядность — две цифры в начале строки
WF4 INC B : SUB 10 : JR NC,WF4
        ADD A,"0"+10
        LD (HL),B : INC HL : LD (HL),A : DEC HL
        OR 1 ;NZ
        RET
WFM LD HL,TMCH : LD C,30 : OR 1 : RET
WFX LD HL,TFMX : LD C,24 : OR 1 : RET
; WBAD — сообщение HL (C знаков) и по клавише выход в панель (и для MP3 без
; NeoGS).
WBAD CALL MSGBOX
        XOR A : LD (ESTAT),A
        JP GAF2
; MSGBOX — окно ERWND с сообщением HL (C знаков, число чётное): текст во
; второй строке по центру 32 колонок, ждать клавишу, закрыть (и для DEVCHE).
MSGBOX PUSH HL : PUSH BC
        LD HL,#FFFF : LD (ERWND+2),HL ;X/Y 255 — по центру экрана
        LD IX,ERWND : CALL PRWOW
        POP BC : POP HL
        LD A,32 : SUB C : SRL A : INC A : LD E,A : LD D,2
        LD B,0 : CALL PRSRW
        CALL USPO
        CALL NUSP
        JP RRESB
; Claude - 2026-12-13 - end

CMP4 PUSH HL : LD B,4
CM1 LD A,(DE) : CP (HL) : JR NZ,CM2
        INC HL : INC DE : DJNZ CM1
CM2 POP HL : RET
;---------------------------------------
; WAVSET — режим по заголовку. GS: шаг WSTEP (TOGS+3, доля кадра на
; прерывание 37500 Гц, 16 бит дроби) и флаги WFLG (TOGS+5: бит 0 — кадр на
; каждом прерывании, бит 1 — стерео), WPRE (TOGS+6: блоков до начала
; вывода). Хост: обработка блока (WCONV) и доля оставляемых кадров K/256
; для частот выше 37500. Строки окна.
; Тяжёлые форматы хост не успевает читать, обрабатывать и отдавать GS с
; частотой 37500 (16 бит стерео 44100: 36 КБ/с вместо 37,5): 16 бит моно
; и 8 бит стерео чаще 37500 Гц, 16 бит стерео чаще 25000 Гц — каждый второй
; кадр (WHALF), стерео — в моно.
WAVSET PUSH IX
        XOR A : LD (WACC),A : LD (WFLGH),A : LD (WDEC),A : LD (WK),A : LD (WHALF),A
        LD HL,(WRATE) : LD A,(WRATE+2) : OR H : OR L : JR NZ,WST1
        LD HL,37500 : LD (WRATE),HL ;частоты нет — 37500
WST1 CALL WRDEC
        CALL WHSEL ;каждый второй кадр — дальше частота вдвое ниже
        LD A,(WRATE+2) : OR A : JR NZ,WST2
        LD HL,(WRATE) : LD DE,37501 : OR A : SBC HL,DE : JR C,WST3
WST2 LD A,1 : LD (WDEC),A
        LD HL,#0092 : LD IX,#7C00 ;K = 9600000 / R
        LD BC,(WRATE) : LD A,(WRATE+2) : LD E,A
        CALL DIV24
        PUSH IX : POP HL : LD A,L : LD (WK),A
        CALL MULRK ;шаг = R * K / 256 / 37500 * 65536 = R * K * 64 / 9375
        LD B,6 : CALL SHL32
        JR WST4
WST3 LD DE,(WRATE) : LD HL,0 ;шаг = R * 65536 / 37500 = R * 16384 / 9375
        LD B,14 : CALL SHL32
WST4 PUSH HL : LD BC,9375 : OR A : SBC HL,BC : POP HL
        JR C,WST5
        LD A,1 : LD (WFLGH),A ;37500: кадр на каждом прерывании
        LD HL,0 : LD (TOGS+3),HL
        JR WST6
WST5 PUSH DE : POP IX
        LD BC,9375 : LD E,0
        CALL DIV24
        LD (TOGS+3),IX
WST6 LD HL,T_8BIT
        LD A,(WBITS) : CP 16 : JR NZ,$+5 : LD HL,T_16BIT
        LD DE,WAV_MODE : LD BC,11 : LDIR
        LD A,(WHALF) : OR A : JR Z,WSN
        LD A,(WDOFS) : AND 2 : LD B,A ;данные со смещения 2 в паре кадров
        LD A,(WCH) : CP 2 : JR Z,WSH2
        LD HL,WAV_MONO : LD (WAV_CHAN),HL
        LD HL,CV16MH : LD DE,CV16MH2 : JR WSH3
WSH2 LD HL,WAV_STEREO : LD (WAV_CHAN),HL
        LD HL,CV8SH : LD DE,CV8SH2
        LD A,(WBITS) : CP 16 : JR NZ,WSH3
        LD HL,CV16DH : LD DE,CV16DH2
WSH3 LD A,B : OR A : JR Z,WSC
        EX DE,HL : JR WSC
WSN
        LD A,(WCH) : CP 2 : JR NZ,WSM
        LD HL,WAV_STEREO : LD (WAV_CHAN),HL
        LD A,(WRATE+2) : OR A : JR NZ,WSD
        LD HL,(WRATE) : LD DE,25001 : OR A : SBC HL,DE : JR NC,WSD
        LD A,(WFLGH) : OR 2 : LD (WFLGH),A ;до 25000 Гц — стерео
        LD HL,WRAW
        LD A,(WBITS) : CP 16 : JR NZ,WSC
        LD HL,CV16S
        LD A,(WDOFS) : AND 3 : CP 2 : JR NZ,WSC
        LD HL,CV16X
        JR WSC
WSD LD HL,CV8S ;стерео чаще 25000 Гц — в моно
        LD A,(WBITS) : CP 16 : JR NZ,WSC
        LD HL,CV16D
        JR WSC
WSM LD HL,WAV_MONO : LD (WAV_CHAN),HL
        LD HL,CV16M
        LD A,(WBITS) : CP 16 : JR Z,WSC
        LD HL,WRAW
        LD A,(WDEC) : OR A : JR Z,WSC
        LD HL,CV8M
WSC LD (WCONV+1),HL
        LD A,(WK)
        LD (KM1+1),A : LD (KS1+1),A : LD (KW1+1),A : LD (KD1+1),A
        LD A,(WDEC) : OR A
        LD HL,0 : LD DE,0 : LD BC,0
        JR Z,WSJ
        LD HL,#30+((CV8SS-DJ1-2)&#FF)*256
        LD DE,#30+((CV16MS-DJ2-2)&#FF)*256
        LD BC,#30+((CV16DS-DJ3-2)&#FF)*256
WSJ LD (DJ1),HL : LD (DJ2),DE : LD (DJ3),BC
        LD A,(WFLGH) : LD (TOGS+5),A
        LD HL,(WRATE) ;байт в секунду на выходе: частота (37500 при прореживании)
        LD A,(WDEC) : OR A : JR Z,$+5 : LD HL,37500
        LD A,(WFLGH) : AND 2 : JR Z,$+3 : ADD HL,HL ;стерео — два байта
        LD A,H : LD E,A : SRL A : SRL A ;блоков на 0,3 с: (байт/256) * 5/16
        ADD A,E : SRL A : SRL A
        CP 4 : JR NC,$+4 : LD A,4
        CP 128 : JR C,$+4 : LD A,127
        LD (TOGS+6),A
        POP IX
        RET
;-------
; WHSEL — каждый второй кадр (WHALF=1, WRATE вдвое ниже): 16 бит моно и
; 8 бит стерео чаще 37500 Гц, 16 бит стерео чаще 25000 Гц (до 65535 Гц).
WHSEL LD A,(WRATE+2) : OR A : RET NZ
        LD HL,(WRATE)
        LD A,(WCH) : CP 2 : LD A,(WBITS) : JR Z,WHS
        CP 16 : RET NZ ;8 бит моно — все кадры
        LD DE,37501 : JR WHC
WHS LD DE,25001 : CP 16 : JR Z,WHC
        LD DE,37501
WHC PUSH HL : OR A : SBC HL,DE : POP HL : RET C
        LD A,1 : LD (WHALF),A
        SRL H : RR L : LD (WRATE),HL
        RET
;-------
; DIV24: IX = (HL:IX) / (E:BC), если частное меньше 65536 (HL < E:BC)
DIV24 XOR A : LD D,16
DV1 ADD IX,IX : ADC HL,HL : ADC A,A
        OR A : SBC HL,BC : SBC A,E
        JR NC,DV2
        ADD HL,BC : ADC A,E
        JR DV3
DV2 INC IX
DV3 DEC D : JR NZ,DV1
        RET
; SHL32: HL:DE сдвиг влево на B
SHL32 SLA E : RL D : RL L : RL H : DJNZ SHL32
        RET
; MULRK: HL:DE = WRATE * WK
MULRK LD HL,0 : LD DE,0
        LD A,(WK) : OR A : RET Z
        LD B,A
MR1 PUSH BC
        LD BC,(WRATE) : EX DE,HL : ADD HL,BC : EX DE,HL
        LD A,(WRATE+2) : ADC A,L : LD L,A : LD A,0 : ADC A,H : LD H,A
        POP BC
        DJNZ MR1
        RET
;-------
; WRDEC — WRATE десятичным числом в WFTXT, WAV_FREQ на начало строки
WRDEC LD HL,WFTXT : LD (WDPTR),HL
        LD HL,PW10 : LD (WPPTR),HL
        LD A,5 : LD (WDCNT),A
        LD HL,(WRATE) : LD A,(WRATE+2) : LD E,A
WD1 PUSH HL
        LD HL,(WPPTR) : LD C,(HL) : INC HL : LD B,(HL) : INC HL : LD D,(HL) : INC HL
        LD (WPPTR),HL
        POP HL
        LD A,"0"-1 : LD (WDIG),A
WD2 LD A,(WDIG) : INC A : LD (WDIG),A
        OR A : SBC HL,BC : LD A,E : SBC A,D : LD E,A : JR NC,WD2
        ADD HL,BC : LD A,E : ADC A,D : LD E,A
        PUSH HL
        LD HL,(WDPTR) : LD A,(WDIG) : LD (HL),A : INC HL : LD (WDPTR),HL
        POP HL
        LD A,(WDCNT) : DEC A : LD (WDCNT),A : JR NZ,WD1
        LD A,L : ADD A,"0"
        LD HL,(WDPTR) : LD (HL),A : INC HL
        LD (HL)," " : INC HL : LD (HL),"H" : INC HL : LD (HL),"z" : INC HL : LD (HL),0
        LD HL,WFTXT : LD B,5
WD3 LD A,(HL) : CP "0" : JR NZ,WD4
        LD (HL)," " : INC HL : DJNZ WD3
WD4 LD HL,WFTXT
        LD A,(HL) : CP " " : JR NZ,$+3 : INC HL
        LD (WAV_FREQ),HL
        RET
PW10 DB #A0,#86,#01 ;100000
        DB #10,#27,0 ;10000
        DB #E8,#03,0 ;1000
        DB 100,0,0
        DB 10,0,0
;---------------------------------------
; WBLK — блок 2048 байт файла в LOBU2, обработка на месте (WCONV, конец —
; DE) и передача в GS: группами по 8 байт и остаток.
; WMARK — после команды конца потока: GS оставил метку #5A — он ждёт
; следующий WAV (WRES=1). У NeoGS и после MP3 метки нет.
WMARK LD A,(EXTnow+1) : CP 1 : RET NZ
        IN A,(#BB) : RLCA : RET NC
        IN A,(#B3) : CP #5A : RET NZ
        LD A,1 : LD (WRES),A
        RET
;-------
; WHAND — условный байт #A7 ждущему GS; ответ #A5 (Z) — он принимает код.
; GS отвечает за десяток микросекунд; пауза — 52 тысячи тактов хоста.
; Ответа нет (GS уже в ПЗУ) — NZ, бит данных снят чтением.
WHAND LD A,#A7 : OUT (#B3),A
        LD BC,2000
WHD1 DEC BC : LD A,B : OR C : JR NZ,WHD1
        IN A,(#BB) : RLCA : JR NC,WHD2
        IN A,(#B3) : CP #A5 : RET
WHD2 OR 1
        RET
;-------
WBLK CALL PBPR
; Claude - 2026-12-13 - begin
; Звук кончился — сектора дальше не читать: поток может начинаться дальше
; 512-го байта (WSTRM), и блоков по длине файла (BLKZ) больше, чем звука.
        LD HL,(WRB) : LD A,H : OR L : LD HL,(WRT) : OR H : OR L : RET Z
; Claude - 2026-12-13 - end
        LD HL,LOBU2 : LD B,4 : CALL LOAD512
        CALL WTAIL : RET Z ;звук кончился — блок не передавать
        LD (WCUT),HL
        LD HL,LOBU2 : LD DE,LOBU2
        LD A,(WACC) : LD C,A
WCONV CALL WRAW
        LD A,C : LD (WACC),A
        EX DE,HL : LD DE,LOBU2 : OR A : SBC HL,DE
        LD DE,(WCUT) : LD A,D : CP high 2048 : CALL NZ,WSCL ;последний блок — его доля
        LD A,L : AND 7 : LD (WSR+1),A
        SRL H : RR L : SRL H : RR L : SRL H : RR L
        LD A,H : OR L : LD E,L
        LD HL,LOBU2 : LD BC,#00B3
        JR Z,WSR
WS8 IN A,(#BB) : RLCA : JR C,$-3 : OUTI
        IN A,(#BB) : RLCA : JR C,$-3 : OUTI
        IN A,(#BB) : RLCA : JR C,$-3 : OUTI
        IN A,(#BB) : RLCA : JR C,$-3 : OUTI
        IN A,(#BB) : RLCA : JR C,$-3 : OUTI
        IN A,(#BB) : RLCA : JR C,$-3 : OUTI
        IN A,(#BB) : RLCA : JR C,$-3 : OUTI
        IN A,(#BB) : RLCA : JR C,$-3 : OUTI
        DEC E : JP NZ,WS8
WSR LD A,0 : OR A : RET Z
        LD E,A
WS1 IN A,(#BB) : RLCA : JR C,WS1 : OUTI
        DEC E : JR NZ,WS1
        RET
;-------
; Хвост потока. Хост читает файл блоками по 2048 байт с 512-го байта (первый
; сектор — заголовок), и прежде последний блок уходил в GS целиком: за концом
; данных — что угодно (нули у 8 бит — минимум, щелчок; блок LIST за «data»).
; WSPAN — сколько звука в потоке: конец данных — min(WDOFS + длина «data»,
; длина файла); WRB — целых блоков, WRT — байтов в последнем.
; Claude - 2026-12-13 - begin
; Поток начинается с WSTRM — с сектора за прочитанным заголовком (WAVHDR);
; звук до него, меньше сектора, не играется — как прежде у первого сектора.
; Claude - 2026-12-13 - end
WSPAN LD HL,(WDLEN) : LD DE,(WDLEN+2)
        LD A,H : OR L : OR D : OR E : JR NZ,WSP1
        DEC HL : LD D,H : LD E,L ;длина 0 — неизвестна
WSP1 LD BC,(WDOFS) : ADD HL,BC : JR NC,WSP2
        INC DE : LD A,D : OR E : JR NZ,WSP2
        DEC DE : LD HL,#FFFF ;за 4 ГБ — до конца файла
WSP2 LD BC,(DADE) : EX DE,HL : OR A : SBC HL,BC : ADD HL,BC : EX DE,HL
        JR C,WSP3 : JR NZ,WSP4 ;старшие слова: меньше / больше длины файла
        LD BC,(DAHL) : OR A : SBC HL,BC : ADD HL,BC : JR C,WSP3
WSP4 LD HL,(DAHL) : LD DE,(DADE) ;дальше конца файла — до конца файла
; Claude - 2026-12-13 - begin
WSP3 LD BC,(WSTRM) : OR A : SBC HL,BC : JR NC,WSP5 ;было LD BC,512
; Claude - 2026-12-13 - end
        LD A,D : OR E : JR Z,WSP6
        DEC DE
WSP5 LD A,H : AND 7 : LD B,A : LD C,L : LD (WRT),BC
        LD L,H : LD H,E : LD A,D
        SRL A : RR H : RR L : SRL A : RR H : RR L : SRL A : RR H : RR L
        LD (WRB),HL
        RET
WSP6 LD HL,0 : LD (WRB),HL : LD (WRT),HL ;данные в заголовочном секторе
        RET
; WTAIL — сколько звука в блоке: HL = 2048, последний — 1..2047 (хвост блока
; заполнен тишиной), Z — звука больше нет.
WTAIL LD HL,(WRB) : LD A,H : OR L : JR Z,WTL1
        DEC HL : LD (WRB),HL
        LD HL,2048 : RET ;NZ
WTL1 LD HL,(WRT) : LD A,H : OR L : RET Z
        LD DE,0 : LD (WRT),DE
        PUSH HL
        LD DE,LOBU2 : ADD HL,DE
        LD A,(WBITS) : CP 16 : LD A,#80 : JR NZ,WTL2 ;8 бит: тишина #80,
        XOR A ;16 бит: 0
WTL2 LD (HL),A : INC HL : LD C,A
        LD A,H : CP high (LOBU2+2048) : LD A,C : JR C,WTL2
        POP HL
        OR H : OR 1 ;NZ
        RET
; WSCL — выход последнего блока по доле звука: HL = (HL * DE + 2047) / 2048,
; DE < 2048; стерео — целыми парами L, R.
WSCL LD B,H : LD C,L
        LD HL,0 : LD A,16
WSL1 ADD HL,HL : RL E : RL D : JR NC,WSL2
        ADD HL,BC : JR NC,WSL2
        INC DE
WSL2 DEC A : JR NZ,WSL1
        LD BC,2047 : ADD HL,BC : JR NC,$+3 : INC DE
        LD L,H : LD H,E
        SRL H : RR L : SRL H : RR L : SRL H : RR L
        LD A,(WFLGH) : AND 2 : RET Z
        INC HL : RES 0,L
        RET
;-------
; Обработка блока: HL — исходные данные, DE — куда (на месте, DE <= HL),
; C — счётчик прореживания (перенос — кадр оставить). На выходе 8 бит без
; знака, моно — байт на кадр, стерео — L, R.
WRAW LD DE,LOBU2+2048 : RET

CV8M LD A,C ;8 бит моно чаще 37500 Гц
KM1 ADD A,0
        LD C,A
        JR NC,CV8MS
        LD A,(HL) : LD (DE),A : INC DE
CV8MS INC HL
        LD A,H : CP high (LOBU2+2048) : JR C,CV8M
        RET

CV8S LD A,C ;8 бит стерео в моно: (L + R) / 2
KS1 ADD A,0
        LD C,A
DJ1 JR NC,CV8SS
        LD A,(HL) : INC HL : ADD A,(HL) : RRA : LD (DE),A : INC DE
        INC HL : JR CV8SE
CV8SS INC HL : INC HL
CV8SE LD A,H : CP high (LOBU2+2048) : JR C,CV8S
        RET

CV16M LD A,C ;16 бит моно: старший байт
KW1 ADD A,0
        LD C,A
DJ2 JR NC,CV16MS
        INC HL : LD A,(HL) : XOR #80 : LD (DE),A : INC DE
        INC HL : JR CV16ME
CV16MS INC HL : INC HL
CV16ME LD A,H : CP high (LOBU2+2048) : JR C,CV16M
        RET

CV16S INC HL : LD A,(HL) : XOR #80 : LD (DE),A : INC DE ;16 бит стерео
        INC HL : INC HL : LD A,(HL) : XOR #80 : LD (DE),A : INC DE
        INC HL
        LD A,H : CP high (LOBU2+2048) : JR C,CV16S
        RET

CV16X INC HL : LD A,(HL) : XOR #80 : LD B,A ;то же, данные со смещения 2 из 4:
        INC HL : INC HL : LD A,(HL) : XOR #80 : LD (DE),A : INC DE ;в четвёрке
        LD A,B : LD (DE),A : INC DE ;байтов файла сначала R, потом L
        INC HL
        LD A,H : CP high (LOBU2+2048) : JR C,CV16X
        RET

; Каждый второй кадр: пары кадров (8 байт у 16 бит стерео, 4 — у 16 бит
; моно и 8 бит стерео) от начала блока; ...2 — данные со смещения 2 в паре.
; Внутри пары страница не меняется, переход к следующей — переносом ADD.
CV16DH2 INC L : INC L
CV16DH INC L : LD A,(HL) : XOR #80 : LD B,A ;16 бит стерео в моно: (L + R) / 2
        INC L : INC L : LD A,(HL) : XOR #80
        ADD A,B : RRA : LD (DE),A : INC DE
        LD A,L : ADD A,5 : LD L,A : JR NC,CV16DH
        INC H : LD A,H : CP high (LOBU2+2048) : JR C,CV16DH
        RET
CV16MH2 INC L : INC L
CV16MH INC L : LD A,(HL) : XOR #80 : LD (DE),A : INC DE ;16 бит моно
        LD A,L : ADD A,3 : LD L,A : JR NC,CV16MH
        INC H : LD A,H : CP high (LOBU2+2048) : JR C,CV16MH
        RET
CV8SH2 INC L : INC L
CV8SH LD A,(HL) : INC L : ADD A,(HL) : RRA : LD (DE),A : INC DE ;8 бит стерео в моно
        LD A,L : ADD A,3 : LD L,A : JR NC,CV8SH
        INC H : LD A,H : CP high (LOBU2+2048) : JR C,CV8SH
        RET

CV16D LD A,C ;16 бит стерео в моно
KD1 ADD A,0
        LD C,A
DJ3 JR NC,CV16DS
        INC HL : LD A,(HL) : XOR #80 : LD B,A
        INC HL : INC HL : LD A,(HL) : XOR #80
        ADD A,B : RRA : LD (DE),A : INC DE
        INC HL : JR CV16DE
CV16DS INC HL : INC HL : INC HL : INC HL
CV16DE LD A,H : CP high (LOBU2+2048) : JR C,CV16D
        RET
; Claude - 2026-12-12 - end
;---------------------------------------
; Claude - 2026-12-12 - begin
; MP3 декодирует микросхема NeoGS. На обычном GS её нет: GS-часть плеера не
; забирает поток, а хост ждёт её в цикле передачи без опроса клавиш — WC
; зависал. Перед запуском проверяется, NeoGS ли это (NGSDET); нет — окно с
; сообщением и выход по клавише. Поток MP3 идёт тем же циклом, что WAV:
; обработка блока (WCONV) для него — «как есть».
MP3MUZ CALL NGSDET : JR NZ,MP3GO
; Claude - 2026-12-12 - end
; Claude - 2026-12-13 - begin
; Окно — то же, что у неподдерживаемого WAV (WBAD): симметричное, по центру.
        LD HL,TXTNG : LD C,26 : JP WBAD
; Claude - 2026-12-13 - end
; Claude - 2026-12-12 - begin
MP3GO LD HL,WRAW : LD (WCONV+1),HL
        LD HL,#FFFF : LD (WRB),HL ;MP3 — блоки целиком, сколько их есть (WTAIL)
        LD IX,MN2WND : CALL PRWOW
; Claude - 2026-12-12 - end

        CALL PBSHW
        LD HL,MODE3 : LD DE,EDITOR0 : CALL FILE_INFO
;-------
        LD HL,MP3HR : LD A,(HL) : OR A : JR Z,DAK
        XOR A : LD (MP3TOGS),A
DAK LD (HL),1
;-------
        XOR A
        OUT (#B3),A
        OUT (#BB),A
        IN A,(#BB)

        LD A,#F3 : CALL SENDCOM

        LD A,#00 : OUT (#B3),A
        LD A,#14 : CALL SENDCOM : CALL GSWD
        LD A,#04 : CALL SENDDAT

        LD A,#00 : CALL SENDDAT
        LD A,#40 : CALL SENDDAT

        LD HL,MP3TOGS : LD BC,#0400
        JP WAV2
; Claude - 2026-12-12 - begin
;---------------------------------------
; NGSDET — NeoGS ли это: NZ — да, Z — нет (обычный GS). В GS загружается и
; запускается проба NGSP (256 байт по адресу #4000, команды #14 и #13, как
; для плееров WAV и MP3). Ответ — байт данных: #A5 — NeoGS. Нет ответа за
; секунду — не NeoGS. Итог запоминается в NGSF.
NGSDET LD A,(NGSF) : CP #FF : JR NZ,ND9
        XOR A
        OUT (#B3),A
        OUT (#BB),A
        IN A,(#BB)
        LD A,#F3 : CALL SENDCOM
        LD A,#00 : OUT (#B3),A
        LD A,#14 : CALL SENDCOM : CALL GSWD
        LD A,#01 : CALL SENDDAT
        LD A,#00 : CALL SENDDAT
        LD A,#40 : CALL SENDDAT
        LD HL,NGSP : LD B,0
ND1 LD A,(HL) : CALL SENDDAT : INC HL : DJNZ ND1
        XOR A : OUT (#B3),A
        LD A,#13 : CALL SENDCOM : CALL GSWD
        LD A,#40 : CALL SENDDAT
        LD BC,0 : LD E,4
ND2 IN A,(#BB) : RLCA : JR C,ND3
        DEC BC : LD A,B : OR C : JR NZ,ND2
        DEC E : JR NZ,ND2
        XOR A : JR ND8 ;ответа нет
ND3 IN A,(#B3)
        SUB #A5 : LD A,1 : JR Z,ND8
        XOR A
ND8 LD (NGSF),A
ND9 OR A
        RET
;-------
; Проба на стороне GS (исполняется с #4000, переходы относительные). Биты
; частоты процессора в GSCFG0 (порт #0F) есть только у NeoGS: записать два
; разных значения и прочитать их обратно. У обычного GS порта нет — чтение
; даёт одно и то же, обе сверки не сойдутся. Ответ ждёт, пока хост его
; прочтёт, затем GS уходит в ПЗУ.
NGSP DI
        IN A,(GSCFG0) : LD E,A
        AND #CF : OR C_12MHZ : OUT (GSCFG0),A
        IN A,(GSCFG0) : AND #30 : CP C_12MHZ : JR NZ,NGSP0
        LD A,E : AND #CF : OR C_20MHZ : OUT (GSCFG0),A
        IN A,(GSCFG0) : AND #30 : CP C_20MHZ : JR NZ,NGSP0
        LD D,#A5 : JR NGSP1
NGSP0 LD D,#5A
NGSP1 LD A,E : OUT (GSCFG0),A
        LD A,D : OUT (#03),A
        LD BC,0
NGSP2 IN A,(#04) : RLCA : JR NC,NGSP3
        DEC BC : LD A,B : OR C : JR NZ,NGSP2
NGSP3 JP #0000
NGSF DB #FF ;#FF — не проверялось, 0 — обычный GS, 1 — NeoGS
TXTNG DB "CAN'T PLAY MP3 WITHOUT NGS"
; Claude - 2026-12-12 - end

;---------------------------------------
PBSHW LD HL,(DAHL)
        LD DE,(DADE)
        SRL D : RR E : RR H : RR L : SRL D : RR E : RR H : RR L : SRL D : RR E : RR H : RR L : SRL D : RR E : RR H : RR L : SRL D : RR E : RR H : RR L
        LD (PBSTL+1),HL
        LD (PBSTH+1),DE
        LD HL,0 : LD (PBNOW),HL : LD (PBNOW+2),HL
        RET
;-------
PBPR LD HL,(PBNOW)
        LD DE,(PBNOW+2) : LD BC,2048 : ADD HL,BC : JR NC,$+3 : INC DE
        LD (PBNOW),HL
        LD (PBNOW+2),DE

        PUSH IX
        PUSH HL : PUSH DE
        SRL D : RR E : RR H : SRL D : RR E : RR H
        LD L,H : LD H,E
        LD BC,MOD_SIZE_DECIMAL : LD A,#C8 : LD (DdV),A
        LD DE,10000 : CALL DEC_DIV
        LD DE,1000 : CALL DEC_DIV
        LD DE,100 : CALL DEC_DIV
        LD DE,10 : CALL DEC_DIV
        LD A,L : ADD A,"0" : LD (BC),A : INC BC
        LD A,7 : LD (BC),A : INC BC : LD (BC),A : INC BC
        LD A,"K" : LD (BC),A : INC BC
        LD A,"B" : LD (BC),A : INC BC
        XOR A : LD (BC),A
        POP DE : POP HL

        LD IX,0-1
NAZE OR A
PBSTH LD BC,0 : INC IX
        EX DE,HL : SBC HL,BC : JR C,ND
PBSTL LD BC,0
        EX DE,HL : SBC HL,BC : JR NC,PBSTH
        DEC DE
        LD A,D : INC A : JR NZ,NAZE
        LD A,E : INC A : JR NZ,NAZE
        INC DE

        ADD HL,BC
        EX DE,HL
        LD BC,(PBSTH+1)
ND ADD HL,BC
        EX DE,HL
        PUSH IX
        POP BC
        LD A,C
        POP IX

        LD HL,TXTBU
        LD C,31 : OR A : JR NZ,$+5 : LD A,C : JR DoL
        CP C : JR C,$+3 : LD A,C
        LD B,A
        LD A,32 : SUB B

        LD C,11 : LD (HL),C : INC HL : DJNZ $-2

        OR A : RET Z
DoL LD B,A : LD C,19 : LD (HL),C : INC HL : DJNZ $-2

        LD A,(TXTBU+32) : LD (TXTBU+31),A
        LD HL,LOADPB : LD DE,#0401+(MAINWW-34)/2 : LD BC,33 : CALL PRSRW
        LD HL,MOD_SIZE_DEC : LD DE,#0601+(MAINWW-5-5-2)/2 : CALL TXTPR
        RET

DEC_DIV LD A,#FF
DDV INC A : OR A : SBC HL,DE : JR NC,DDV : ADD HL,DE
        OR A
DdV RET Z : ADD A,"0" : LD (BC),A : INC BC
        LD A,#D8 : LD (DdV),A
        RET

;---------------------------------------
PBLNE LD A,(POZA) : OR A : CALL Z,PBCLR
        INC A
        LD H,0 : LD L,A : LD A,H
        ADD HL,HL : ADD HL,HL : ADD HL,HL ;*8
;-------
        ADD HL,HL : ADD HL,HL ;*4
        LD DE,HL
        ADD HL,HL ;*8
        LD BC,HL
        ADD HL,HL : ADD HL,HL ;*32
        ADD HL,DE : JR NC,$+2+1 : INC A
        ADD HL,BC : JR NC,$+2+1 : INC A ;*44
;LD B,PBWIDTH=44 MNOGA ADD HL,DE:DJNZ MNOGA
PBSTP LD DE,0 : LD C,A : LD A,D : OR E : JR Z,PBCLR
        XOR A
        PUSH IX
        PUSH HL
        POP IX : CALL DIVacixDE
        PUSH IX
        POP BC
        POP IX

PBstp LD HL,PBWIDTH*8 : OR A : SBC HL,BC : JR NC,$+5 : LD BC,PBWIDTH*8

        LD HL,PBLINE
        LD A,C
        SRL B : RR C : SRL B : RR C : SRL B : RR C
        JR Z,PBL
        LD B,C
FLPB LD (HL),19 : INC HL : DJNZ FLPB

PBL AND 7 : RET Z
        LD DE,PBTBL-1
        LD B,A : INC DE : DJNZ $-1
        LD A,(DE) : LD (HL),A
        RET

PBCLR LD HL,PBLINE
        PUSH AF
        LD B,PBWIDTH : LD A,11
CFPB LD (HL),A : INC HL : DJNZ CFPB
        POP AF
        RET

PBTBL DB 12,13,14,15,16,17,18
;-------
PBCLC CALL PBCLR
        LD A,(POZS) : LD (PBSTP+1),A
        RET

;---------------------------------------
;---------------------------------------
DIVacixDE LD HL,0 : LD B,32
DIV ADD IX,IX : RL C : RLA : ADC HL,HL : JR C,DIVOVER
        SBC HL,DE : JR NC,DIVSET
        ADD HL,DE : DJNZ DIV
        RET
DIVOVER OR A : SBC HL,DE
DIVSET INC IX : DJNZ DIV
        RET

DIVacDE LD HL,0 : LD B,16
DIVa SLL C : RLA : ADC HL,HL : SBC HL,DE : JR NC,$+4 : ADD HL,DE
        DEC C : DJNZ DIVa
        RET

;---------------------------------------
; Андрей Карпов (andykarpov) - 2026-12-10 - begin (PR #16)
; Из GSPLAYER 0.993: с SD на NGS не играть (окно с ошибкой, ждать клавишу).
DEVCHE LD A,(IX+29) : CP 2 : RET NZ

        CALL GEDPL

; Claude - 2026-12-13 - begin
; Окно — то же, что у WAV и MP3 (MSGBOX): симметричное, по центру экрана,
; текст по центру; было окно в одну строку и текст на колонку левее центра.
        LD HL,TXTER : LD C,TXTERL : CALL MSGBOX
; Claude - 2026-12-13 - end

        XOR A
        RET
; Андрей Карпов (andykarpov) - 2026-12-10 - end
;---------------------------------------
CLOCK LD HL,(TMM) : INC HL
        LD A,L : OR H : DEC HL : JR NZ,Clock
        INC HL : LD (TMM),HL
Clock LD DE,CLOK
        LD BC,49*60 : LD A,255
        OR A : INC A : SBC HL,BC : JP NC,$-3
        LD (DE),A : INC DE
        ADD HL,BC
        LD BC,49 : LD A,255
        OR A : INC A : SBC HL,BC : JP NC,$-3
        LD (DE),A : INC DE
        ADD HL,BC
        LD A,L : ADD A,A
        LD (DE),A

        LD DE,SPR : LD A,(CLOK+0) : CALL DEC0 : CALL PRDIS
        LD DE,SPR+10 : LD A,(CLOK+1) : CALL DEC0 : CALL PRDIS
        LD DE,SPR+20 : LD A,(CLOK+2) : CALL DEC0 : CALL PRDIS

        LD HL,SPR+#00 : LD DE,#0101+(MAINWW-28)/2 : LD BC,28 : CALL PRSRW : LD A,%01111111 : CALL PRIAT
        LD HL,SPR+MAINWW : LD DE,#0201+(MAINWW-28)/2 : LD BC,28 : CALL PRSRW : LD A,%01111111 : CALL PRIAT
        LD HL,SPR+MAINWW*2 : LD DE,#0301+(MAINWW-28)/2 : LD BC,28 : CALL PRSRW : LD A,%01111111 : CALL PRIAT
        RET

PBPRINT LD HL,SLINE : LD DE,#0401 : LD BC,MAINWW : CALL PRSRW
;LD HL,MODES,DE,#021F:CALL TXTPR
        RET

DEC0 LD C,#FF
        INC C : SUB 10 : JR NC,$-3
        ADD A,10
        RET
;-------
;Print Digits
PRDIS ;i: DE - Dest Address
;            C - Digit1
;            A - Digit2

        PUSH AF : PUSH DE
        CALL GDF
        POP DE : POP BC
        LD C,B
        INC DE : INC DE : INC DE : INC DE

GDF LD H,0 : LD L,C
        PUSH HL
        ADD HL,HL : ADD HL,HL : ADD HL,HL
        POP BC
        ADD HL,BC ;*9

        LD BC,DIGITS : ADD HL,BC
        LD A,3
DDF
        LDI : LDI : LDI
        EX DE,HL : LD BC,MAINWW-3 : ADD HL,BC
        EX DE,HL
        DEC A : JR NZ,DDF
        RET

;---------------------------------------
ANFNT LD A,0 : OR A : RET NZ
        INC A : LD (ANFNT+1),A

        LD A,#FF : EX AF,AF' : XOR A : CALL WLD
        LD HL,#C000 : LD DE,#C800 : LD BC,8*20
        LDIR

        LD HL,#C000 : LD DE,#C001 : LD BC,8*9-1
        LD (HL),L
        LDIR

        LD HL,#C000+8+7 : LD DE,8
        LD C,%01111110
        LD A,1
AFN PUSH HL
        LD B,A : LD (HL),C : DEC HL : DJNZ $-2
        POP HL
        ADD HL,DE
        INC A : CP 9 : JR C,AFN
;-------
        LD HL,PBRMK : LD DE,#C000+8*9 : LD BC,8*3 : LDIR
        LD HL,DE : LD BC,0-8 : ADD HL,BC
        LD BC,8*8 : LDIR

        LD A,%10000000
        LD B,8 : LD HL,#C000+8*12+3 : LD DE,8-1
BUR LD C,A
        OR (HL) : LD (HL),A : INC L
        LD A,C
        OR (HL) : LD (HL),A
        LD A,C
        ADD HL,DE
        SCF : RRA
        DJNZ BUR
        RET

DEFNT LD A,#FF : CALL MNGC_PL
        LD HL,#C800 : LD DE,#C000 : LD BC,8*20
        LDIR
        RET

;---------------------------------------
MNGC_PL EX AF,AF' : XOR A : JP WLD
PRWOW LD A,1 : JP WLD
RRESB LD A,2 : JP WLD
PRSRW LD A,3 : JP WLD
PRIAT EX AF,AF' : LD A,4 : JP WLD
GADRW LD A,5 : JP WLD
CURSOR LD A,6 : JP WLD
TXTPR LD A,11 : JP WLD
;-------
TURBOPL LD A,14 : JP WLD
GEDPL LD A,15 : JP WLD
;-------
SPKE LD A,16 : JP WLD
ENKE LD A,22 : JP WLD
ESC LD A,23 : JP WLD
F1 LD A,29 : JP WLD

KBSCN EX AF,AF' : LD A,42 : JP WLD
USPO LD A,46 : JP WLD
NUSP LD A,47 : JP WLD
;-------
LOAD512 LD A,48 : JP WLD
GIPAGPL LD A,50 : JP WLD
;-------
MNGCVPL EX AF,AF' : LD A,65 : JP WLD
MNG0VPL EX AF,AF' : LD A,80 : JP WLD
;-------
GYoff LD A,67 : JP WLD
;-------
INT_PL EX AF,AF' : LD A,86 : JP WLD
PRM_PL EX AF,AF' : LD A,83 : JP WLD
;---------------------------------------
MAINWW EQU 46
MAINY EQU 255
MAINW EQU MAINWW+2
MAINAH EQU MODH-1
MAINHH EQU 12+2
MAINH EQU MAINAH+MAINHH
MODW EQU 46+2
MODH EQU 6+2

MNWND DB 4+16+128,0
        DB 255,MAINY ;   X,Y
        DB MAINW,MAINH ; W,H
        DB %01111111 ;   PAPER+INK
        DB 0
        DW #0000 ;            BUFFER
        DB MAINAH+3,MAINAH+6 ;LINES

        DW MNTXTHEAD
        DW 0
        DW MNTXTBODY

MN2WND DB 4+16+128,0
        DB 255,MAINY ;    X,Y
        DB MAINW,MAINHH ; W,H
        DB %01111111 ;    PAPER+INK
        DB 0
        DW #0000 ;        BUFFER
        DB 3,6 ;          LINES

        DW MNTXTHEAD
        DW 0
        DW MNTXTBODY

MNTXTHEAD DB #E,9,"Sound Player",0
MNTXTBODY DS 7,#D
        DB 2,"Editor:",#D
        DB 2
INFOTITLe DB "  Mode:"
ETITLe DB #D,#D
        DB 1,"File:",#D
        DB 1
INFOTITLE DB "Name:"
ETITLE NOP
TITLELNG EQU ETITLE-INFOTITLE
TITLElng EQU ETITLe-INFOTITLe
CONTLNG EQU MAINWW-TITLELNG

F1CHIP DB "F1 - Select output: ",#FE
CHIPNOW DW AYTXT2
        DB 0
AYTXTB DB 1,10 ; Now,Len
AYTXT1 DB "First AY ",0
AYTXT2 DB "Second AY",0

MODWND DB 5+16+64+128,%111
        DB 255,0 ;    X,Y
        DB MODW,MODH ;W,H
        DB %01111111 ;PAPER+INK
        DB 0
        DW #0000 ;    BUFFER
        DB 0,0 ;      LINES

        DB 4,5
        DB %01011000,0

        DW TXTPAT
        DW 0
        DW 0

TXTPAT DB 9," M - Pause  ENTER - Next File SPACE - Keep Play",0
;-------
WAITWND DB 4+16+128,0
        DB 255,255 ;  X,Y
        DB 32+2,2+2 ; W,H
        DB %01001111 ;PAPER+INK
        DB 0
        DW #0000 ;    BUFFER
        DB 0,0 ;      LINES

        DW WAIT
        DW 0
        DW WAITING_GS

WAIT DB 9,#E,"WAIT",0
WAITING_GS
        DB #E,"Waiting to GS response...",13
        DB #E,"("
WAITSEC DB "7",")",0
;-------
; Claude - 2026-12-13 - begin
; Окно сообщения (MSGBOX): две строки, текст во второй — над ним пустая
; строка под полосой заголовка, под ним нижняя рамка, по вертикали
; симметрично (как окно «Insert boot drive» ядра); было в одну строку (1+2).
; X/Y 255 — PRWOW ставит окно по центру экрана текущего текстового режима
; (80x25, 80x30, 90x36) и записывает сюда вычисленные, поэтому MSGBOX перед
; открытием взводит 255.
ERWND DB 3+16+128,0
        DB 255,255 ;  X,Y
        DB 32+2,2+2 ; W,H
; Claude - 2026-12-13 - end
        DB %00101111 ;PAPER+INK
        DB 0
        DW #0000 ;    BUFFER
        DB 0,0 ;      LINES
;-------
TXT2 DS CONTLNG
; Андрей Карпов (andykarpov) - 2026-12-10 - begin (PR #16)
; Claude - 2026-12-13 - begin
; Было "CAN'T PLAY FROM SD(NGS)!!!" — 27 знаков, по центру 32 колонок не встать.
TXTER DB "CAN'T PLAY FROM SD (NGS)"
TXTERL EQU $-TXTER
        ASSERT (32-TXTERL)%2 == 0
; Claude - 2026-12-13 - end
; Андрей Карпов (andykarpov) - 2026-12-10 - end

MODE1 DB "MOD Player",0
MODE2 DB "WAV Player",0
MODE3 DB "MP3 Player",0
MODE4 DB "MIDI Player",0
MODE5 DB "DMM Player",0

WAV_MODE DB "8-bit WAV  "
        DB #FE
; Claude - 2026-12-12 - begin
WAV_FREQ DW WFTXT ;частота из заголовка (WRDEC), было WAV_44100
; Claude - 2026-12-12 - end
        DB "  "
        DB #FE
WAV_CHAN DW WAV_MONO
        DB 0

WAV_STEREO DB "Stereo",0
WAV_MONO DB "Mono",0

; Claude - 2026-12-12 - begin
WFTXT DS 10 ;частота строкой (WRDEC)
T_8BIT DB "8-bit WAV  "
T_16BIT DB "16-bit WAV "
T_RIFF DB "RIFF"
T_WAVE DB "WAVE"
T_FMT DB "fmt "
T_DATA DB "data"
WRATE DS 3 ;частота
WCH NOP ;каналов
WBITS NOP ;бит на отсчёт
WDOFS DW 44 ;смещение данных в файле
WDLEN DS 4 ;длина блока «data»
WRB DW 0 ;целых блоков звука осталось
WRT DW 0 ;байтов звука в последнем блоке
WCUT DW 0 ;байтов звука в текущем блоке
WDEC NOP ;1 — прореживать (частота выше 37500)
WK NOP ;доля оставляемых кадров, из 256
WACC NOP ;счётчик прореживания между блоками
WFLGH NOP ;флаги для GS (TOGS+5)
WDPTR DW 0
WPPTR DW 0
WDCNT NOP
WDIG NOP
WHALF NOP ;1 — каждый второй кадр (тяжёлые форматы)
WRES NOP ;1 — GS после прошлого WAV ждёт следующий (метка #5A)
; Claude - 2026-12-12 - end
; Claude - 2026-12-13 - begin
WTAG DW 1 ;формат: 1 — PCM, 3 — с плавающей точкой, #FFFE — EXTENSIBLE
WSUB DW 0 ;подтип EXTENSIBLE (первое слово GUID)
WSEC NOP ;сектор файла в LOBU2 при разборе заголовка
WSTRM DW 512 ;смещение в файле, с которого идёт поток
WP DW 0 ;смещение заголовка блока
WCK DS 8 ;имя и длина блока
TBIT DB "nn-BIT WAV NOT SUPPORTED"
TFLT DB "nn-BIT FLOAT WAV NOT SUPPORTED"
TMCH DB "MULTICHANNEL WAV NOT SUPPORTED"
TFMX DB "WAV FORMAT NOT SUPPORTED"
; Claude - 2026-12-13 - end

EDITOR0 DB "UNKNOWN",0
EDITOR1 DB "Digital Music Maker",0

;---------------------------------------
DAHL DS 2
DADE DS 2

BLKZ DS 2

PBNOW DS 4

GSENA DB #FF

MP3HR NOP

MINB NOP

CMDWAIT NOP
POZoPAT NOP

PAT1 NOP ;PATTERN NOW
POZP2 NOP
POZP NOP ;POS in PATTERN
POZA NOP ;POS NOW
POZS NOP ;POSITIONS
WVMD NOP
;-------
TMMOUT DS 2 ;Pattern Position Time Out
TMM DS 2 ;Timer
TMM2 DS 2 ;Prev Timer
CLOK DS 3
TIME DB "00:00.00"
;-------
ESTAT NOP
; Claude - 2026-12-12 - begin
PLNUM DW 0 ;номер файла в панели (HL' на входе)
PLCNT DW 0 ;число объектов панели (DE' на входе)
; Claude - 2026-12-12 - end
MODSTATE NOP
FILENAME DW 0
;---------------------------------------
TXT32 DS 32,32
LOADPB DB 9
TXTBU DS 32
        DB 10
PBWIDTH EQU MAINWW-2
SLINE DB 9 ;       [
PBLINE DS PBWIDTH ; PB body
        DB 10 ;      ]

LOADING_SPRITE
        DB #DC,#20,#20,32,#DC,#DC,#DC,32,#DC,#DC,#DC,32,#DC,#DC,#20 : DB 32,#DC,#DC,#DC,32
        DB #DC,#DC,#20,32,#DC,#DC,#DC,32
        DB #DB,#20,#20,32,#DB,#20,#DB,32,#DB,#DC,#DB,32,#DB,#20,#DB : DB 32,#20,#DB,#20,32
        DB #DB,#20,#DB,32,#DB,#20,#DC,32
        DB #DB,#DC,#DC,32,#DB,#DC,#DB,32,#DB,#20,#DB,32,#DB,#DC,#DF : DB 32,#DC,#DB,#DC,32
        DB #DB,#20,#DB,32,#DB,#DC,#DB,32

WAIT_SPRITE
        DS 5,32 : DB #DC,#20,#20,#20,#DC,32,#DC,#DC,#DC,32,#DC,#DC,#DC,32 : DB #DC,#DC,#DC,32 : DS 5,32
        DS 5,32 : DB #DB,#20,#DC,#20,#DB,32,#DB,#DC,#DB,32,#20,#DB,#20,32 : DB #20,#DB,#20,32 : DS 5,32
        DS 5,32 : DB #DF,#DC,#DF,#DC,#DF,32,#DB,#20,#DB,32,#DC,#DB,#DC,32 : DB #20,#DB,#20,32 : DS 5,32

DIGITS DB #DC,#DC,#DC ;0
        DB #DB,#20,#DB
        DB #DB,#DC,#DB
        DB #20,#DC,#20 ;1
        DB #DF,#DB,#20
        DB #DC,#DB,#DC
        DB #DC,#DC,#DC ;2
        DB #DC,#DC,#DB
        DB #DB,#DC,#DC
        DB #DC,#DC,#DC ;3
        DB #20,#DC,#DB
        DB #DC,#DC,#DB
        DB #DC,#20,#DC ;4
        DB #DB,#DC,#DB
        DB #20,#20,#DB
        DB #DC,#DC,#DC ;5
        DB #DB,#DC,#DC
        DB #DC,#DC,#DB
        DB #DC,#DC,#DC ;6
        DB #DB,#DC,#DC
        DB #DB,#DC,#DB
        DB #DC,#DC,#DC ;7
        DB #20,#20,#DB
        DB #20,#20,#DB
        DB #DC,#DC,#DC ;8
        DB #DB,#DC,#DB
        DB #DB,#DC,#DB
        DB #DC,#DC,#DC ;9
        DB #DB,#DC,#DB
        DB #DC,#DC,#DB

PBRMK DB %00000000
        DB %00000111
        DB %00000110
        DB %00000110
        DB %00000110
        DB %00000110
        DB %00000111
        DB %00000000

        DB %00000000
        DB %11100000
        DB %01100000
        DB %01100000
        DB %01100000
        DB %01100000
        DB %11100000
        DB %00000000

        DB %00000000
        DB %11111111
        DB %00000000
        DB %10101010
        DB %01010101
        DB %00000000
        DB %11111111
        DB %00000000


SPR DS MAINWW*3
END
;---------------------------------------


TOGS ENT : ORG PLUGSTAR+END-PLUGIN : DISP #4000
; Claude - 2026-12-12 - begin
; Проигрыватель WAV на стороне GS. Хост присылает кадры (байт моно или L, R
; стерео; 8 бит без знака), GS выводит их по своему прерыванию 37500 раз в
; секунду: к дробному счётчику BC' прибавляется шаг WSTEP (доля кадра,
; 16 бит дроби), перенос — следующий кадр. Бит 0 WFLG — кадр на каждом
; прерывании (37500 Гц), бит 1 — стерео.
; Кольцо — одна страница 32 КБ (#8000..#FFFF): основной цикл принимает поток
; с порта #02 по HL, прерывание читает по HL'; страницу никто не переключает,
; поэтому прерывание короткое и классическому GS (12 МГц, 320 тактов между
; прерываниями) хватает времени на приём. Приём не входит в блок 256 байт,
; где сейчас вывод (RDH). Вывод начинается, когда принято WPRE блоков (хост
; задаёт около 0,3 с звука), кольцо заполнено или поток кончился.
; Конец потока (команда #FF) — дослушать принятое, #FE — сразу;
; затем ожидание следующего WAV (RESID).
WRPG EQU 2 ;страница кольца

STRWAV DI : JR GON
WSTEP DW 0 ;+3 шаг
WFLG DB 0 ;+5 флаги
WPRE DB 0 ;+6 блоков по 256 байт до начала вывода (1..127)
GON LD HL,I_n_T : LD (#5EFF),HL
        LD A,#5E : LD I,A
        IM 2
;---------------------------------------
        LD D,C_24MHZ
        IN A,(GSCFG0)
        AND #CF
        OR D
        OUT (GSCFG0),A
;-------
        LD A,63
        OUT (#07),A
        OUT (#08),A ;     6,7,8,9=A,B,C,D

        LD HL,(WSTEP) : LD A,L : LD (STPL+1),A : LD A,H : LD (STPH+1),A
        LD A,(WPRE) : LD (WPRC+1),A
        LD A,(WFLG) : RRCA : JR NC,GON1
        LD HL,#18+(ADV-ADVS-2)*256 : LD (ADVS),HL ;шаг 1: JR ADV мимо счётчика
GON1 RRCA : JR NC,GON2
        LD HL,#2C7E : LD (WSTR),HL ;стерео: LD A,(HL) : INC L
GON2 EXX : LD BC,0 : LD DE,#6100 : LD HL,#8000 : EXX
        LD A,WRPG : OUT (#00),A
        XOR A : LD (WPLAY),A
        LD A,#80 : LD (RDH),A
GON3 IN A,(#01) : OR A : JR NZ,GON3 ;хост обнуляет команду перед потоком
        LD HL,#8000 : LD BC,#0002 ;B — 256 байт, C — порт данных
;---------------------------------------
; Три опроса данных подряд: байт хоста приходит через 20..45 тактов GS после
; предыдущего, и опрос с проверкой команды в каждом круге его пропускал бы.
RX IN A,(#04) : RLCA : JR C,RXD
        IN A,(#04) : RLCA : JR C,RXD
        IN A,(#04) : RLCA : JR C,RXD
        IN A,(#01) : OR A : JR Z,RX
        JR EXIT
RXD INI : JR NZ,RX
        LD A,H : OR A : JR NZ,RXP ;блок 256 байт принят
        LD H,#80 ;кольцо замкнулось
        LD A,(WPLAY) : OR A : JR NZ,RXB
        JR RXGO ;заполнено — выводить
RXP LD A,(WPLAY) : OR A : JR NZ,RXB
        LD A,H : SUB #80
WPRC CP 0 : JR NZ,RXB ;принято WPRE блоков — выводить
RXGO LD A,1 : LD (WPLAY),A : EI
RXB LD A,(RDH) : CP H : JR Z,RXB ;в блок, где вывод, не входить
        JR RX
;-------
EXIT INC A : JR NZ,ABRT
        IN A,(C)
        LD D,L ;D не ноль — последний блок неполон
        LD A,L : OR A : JR Z,EX1
EXS LD (HL),#80 : INC L : JR NZ,EXS ;тишина до конца блока
        INC H : JR NZ,EX1
        LD H,#80
EX1 LD A,(WPLAY) : OR A : JR NZ,EX2 ;H — блок за последними данными
        INC A : LD (WPLAY),A : EI ;короткий файл: кольцо не заполнилось
EX2 LD A,D : OR A : JR Z,EX4
EX3 LD A,(RDH) : CP H : JR Z,EX3 ;кольцо полно: вывод ещё в блоке H
EX4 LD A,(RDH) : CP H : JR NZ,EX4 ;вывод дошёл до блока H — всё сыграно
        JR RESID
ABRT IN A,(C)
;---------------------------------------
; После потока GS не уходит в ПЗУ сразу: холодный старт ПЗУ (#0000) проверяет
; всю память — на 1 МБ это 2,5 с тишины перед следующим файлом. Обычный GS
; ждёт следующий WAV сам: загрузчик LDR (копия в LDRA) отвечает хосту на
; условный байт и принимает код командами #14 и #13 так же, как ПЗУ. Чужая
; команда, чужой байт или 1,4 с без хоста — холодный старт, как прежде.
; У NeoGS холодный старт быстрый, и её SD тоже ходит через ПЗУ — ей сразу
; в ПЗУ. NeoGS узнаётся по битам частоты в GSCFG0 (как проба NGSP хоста).
RESID DI
        IN A,(GSCFG0) : LD E,A
        AND #CF : OR C_12MHZ : OUT (GSCFG0),A
        IN A,(GSCFG0) : AND #30 : CP C_12MHZ : JR NZ,RES1
        LD A,E : AND #CF : OR C_20MHZ : OUT (GSCFG0),A
        IN A,(GSCFG0) : AND #30 : CP C_20MHZ : JR NZ,RES1
        LD A,E : OUT (GSCFG0),A
        JP #0000
RES1 LD A,E : OUT (GSCFG0),A
        LD HL,LDR : LD DE,LDRA : LD BC,LDRE-LDR : LDIR
        LD A,#5A : OUT (#03),A ;хосту: GS ждёт следующий WAV
        OUT (#05),A ;команда #FF / #FE принята
        JP LDRA
;-------
; Загрузчик: только относительные переходы — исполняется с LDRA. Место — в
; кольце (оно уже сыграно), а не в #6000..#7FFF: чтение там защёлкивается в
; ЦАП, и выборка команд загрузчика давала бы щелчки и сдвиг нуля.
LDRA EQU #8000
LDR LD E,4 : LD BC,0 ;4 × 65536 кругов по 63 такта — 1,4 с
; Бит данных у GS один на оба направления: пока хост не прочёл метку, он
; выставлен меткой, а не байтом хоста.
LW0 IN A,(#04) : RRCA : JR C,LCOLD
        RLCA : RLCA : JR NC,LW1 ;метку прочли
        DEC BC : LD A,B : OR C : JR NZ,LW0
        DEC E : JR NZ,LW0
        JR LCOLD
LW1 IN A,(#04) : RRCA : JR C,LCOLD ;команда, а не условный байт
        RLCA : RLCA : JR C,LMAG
        DEC BC : LD A,B : OR C : JR NZ,LW1
        DEC E : JR NZ,LW1
LCOLD JP #0000
LMAG IN A,(#02) : CP #A7 : JR NZ,LCOLD
        LD A,#A5 : OUT (#03),A ;ответ: жду #14
        LD E,6 : LD BC,0
LW2 IN A,(#04) : RRCA : JR C,LCMD
        DEC BC : LD A,B : OR C : JR NZ,LW2
        DEC E : JR NZ,LW2
        JR LCOLD
LCMD IN A,(#01) : CP #14 : JR NZ,LCOLD
        IN A,(#02) : OUT (#05),A : LD C,A ;длина (младший байт пришёл до команды)
LDL1 IN A,(#04) : RLCA : JR NC,LDL1
        IN A,(#02) : LD B,A
LDL2 IN A,(#04) : RLCA : JR NC,LDL2
        IN A,(#02) : LD E,A ;адрес
LDL3 IN A,(#04) : RLCA : JR NC,LDL3
        IN A,(#02) : LD D,A
LDL4 IN A,(#04) : RLCA : JR NC,LDL4
        IN A,(#02) : LD (DE),A : INC DE
        DEC BC : LD A,B : OR C : JR NZ,LDL4
LDL5 IN A,(#04) : RRCA : JR NC,LDL5
        IN A,(#01) : CP #13 : JR NZ,LCOLD
        IN A,(#02) : OUT (#05),A : LD L,A ;адрес перехода
LDL6 IN A,(#04) : RLCA : JR NC,LDL6
        IN A,(#02) : LD H,A
        JP (HL)
LDRE
;---------------------------------------
I_n_T EX AF,AF'
        EXX
ADVS LD A,C
STPL ADD A,0
        LD C,A
        LD A,B
STPH ADC A,0
        LD B,A
        JR NC,NOADV
ADV LD A,(HL) : INC L
        LD (DE),A : LD A,(DE) ;#61xx — канал B (левый)
WSTR NOP : NOP
        LD (#6200),A : LD A,(#6200) ;канал C (правый)
        JR Z,POZ
NOADV EXX
        EX AF,AF'
        EI
        RET
;-------
POZ INC H : JR NZ,$+4 : LD H,#80
        LD A,H : LD (RDH),A
        JR NOADV
;---------------------------------------
WPLAY DB 0 ;1 — вывод идёт
RDH DB #80 ;блок кольца (старший байт), где сейчас вывод
        ASSERT $-STRWAV <= #0200 ;хост грузит в GS #0200 байт
        ASSERT LDRE-LDR <= #0100
; Claude - 2026-12-12 - end
END_WAV
;---------------------------------------

;---------------------------------------
;--------------MP3 Driver---------------
;---------------------------------------
ORGSWAV EQU PLUGSTAR+(END-PLUGIN)
;-------
        ENT : ORG ORGSWAV+(END_WAV-STRWAV) : DISP #4000
STRMP3 DI
        DI
        LD SP,#5000
        LD HL,I_U_T : LD (#5EFF),HL
        LD A,#5E : LD I,A
        IM 2
;-------
        CALL MP3INIT
;-------
        LD A,BPGB : OUT (#00),A
        LD HL,#8000 : CALL PGLD2
;-------
        EI
        LD HL,#8000
        LD DE,HL
WAITNGS IN A,(#01) : OR A : JR NZ,EXIT2
        IN A,(#04)
        RLCA : JR NC,WAITNGS

        LD A,H : CP D : JR Z,$-2

        IN A,(#02)
        LD (HL),A
        INC L : JP NZ,WAITNGS
        INC H : JR NZ,WAITNGS
        LD H,#80 ;L=0
        JP WAITNGS
;-------
EXIT2 INC A : JR NZ,FUCK2
        IN A,(#02)

        LD A,H : DEC A
        CP #80 : JR NC,$+4 : LD A,#F0
        CP D : JR NZ,$-1

        JR EAH
;-------
FUCK2 IN A,(#02)
EAH DI
        LD HL,#C9FB : LD (I_U_T),HL
        LD A,3 : CALL FREQNC
        JP #0000
;---------------------------------------
PGLD2 IN A,(#04) : RLCA : JR NC,PGLD2
        IN A,(#02)
        LD (HL),A
        INC L : JP NZ,PGLD2
        INC H : JR NZ,PGLD2
        RET

;---------------------------------------
I_U_T EX AF,AF'
;-------
        IN A,(SSTAT) : RRA : JR NC,IUTE
        LD A,D : INC A : JR Z,HUITE
        CP H : JR Z,IUTE
JATT LD B,#20
DATT LD A,(DE) : OUT (MD_SEND),A : INC DE
        DJNZ DATT
        LD A,D : OR E : JR Z,PZ2
;-------
IUTE EX AF,AF'
        EI
        RET
;-------
HUITE ADD A,#80 : CP H : JP NZ,JATT : JP IUTE
;-------
PZ2 LD DE,#8000 : JP IUTE
;---------------------------------------
MP3INIT XOR A : CALL FREQNC ;         10MHz

        CALL HARDMP3

;LD HL,#020B
;LD DE,#0000
;CALL COM_MP3

        CALL SOFTMP3
        RET

;=======================================
NOPER
        NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP : NOP
        RET

;---------------------------------------
FREQNC LD D,C_10MHZ ;#30
        AND 3 : JR Z,FREQNCS

        LD D,C_12MHZ ;#10
        DEC A : JR Z,FREQNCS

        LD D,C_20MHZ ;#20
        DEC A : JR Z,FREQNCS

        LD D,C_24MHZ ;0

FREQNCS IN A,(GSCFG0)
        AND #CF
        OR D
        OUT (GSCFG0),A
        RET
;---------------------------------------
;HARD RESET:
HARDMP3 LD A,(#4000) : OR A : RET Z

        XOR A : CALL VOL_MOD

        LD BC,MC_SEND
        LD A,%10011100 : OUT (SCTRL),A

        LD HL,#0301 : CALL COM_MP3
        LD A,E : AND %01110000

        PUSH AF
        LD A,M_MPXRS
        OUT (SCTRL),A : CALL NOPER

        LD A,M_MPXRS+M_SNCLR
        OUT (SCTRL),A
        IN A,(SSTAT) : RRA : JR NC,$-3

        LD HL,#0203 ;#8000+#9B58=7000
        LD DE,#9B58 : CALL COM_MP3
        POP AF

        LD HL,#0202
        LD DE,#8008 : CALL Z,COM_MP3

        LD A,1 : CALL FREQNC ;        12MHz
        RET
;---------------------------------------
;SOFT RESET:
SOFTMP3 LD BC,MC_SEND
        LD HL,#030B : CALL COM_MP3

        PUSH DE
        LD DE,#FEFE

        LD HL,#020B : CALL COM_MP3

        LD HL,#0301 : CALL COM_MP3
        LD A,E
        AND %01110000
        PUSH AF
        LD HL,#0300 : CALL COM_MP3

        LD A,E : XOR 4 : LD E,A
        LD HL,#0200 : CALL COM_MP3
        LD A,E : XOR 4 : LD E,A
        LD HL,#0200 : CALL COM_MP3

        IN A,(SSTAT) : RRA : JR NC,$-3

        LD HL,#0203
        LD DE,#9B58
        CALL COM_MP3
        POP AF

        LD HL,#0202
        LD DE,#8008 : CALL Z,COM_MP3

        POP DE
        LD HL,#020B
        JR COM_MP3

;---------------------------------------
VOL_MOD OUT (VOL1),A
        OUT (VOL2),A
        OUT (VOL3),A
        OUT (VOL4),A
        OUT (VOL5),A
        OUT (VOL6),A
        OUT (VOL7),A
        OUT (VOL8),A
        RET
;---------------------------------------
;i: H - Command (3-READ, 2-WRITE)
;   L - Register Address
;  DE - Value

COM_MP3 CALL NOPER

        IN A,(SSTAT) : RRA : JR NC,$-3

        CALL NOPER

        LD A,M_MCNCS : OUT (SCTRL),A

        CALL NOPER

        LD BC,MC_SEND
        LD A,H
        OUT (C),H : CALL NOPER
        OUT (C),L : CALL NOPER
        CP 3 : JR Z,MP3READ

        OUT (C),D : CALL NOPER
        OUT (C),E

MP3END CALL NOPER

        LD A,M_MCNCS+M_SNCLR ;#82
        OUT (SCTRL),A

        JP NOPER
;-------
MP3READ LD BC,MC_READ : LD A,#FF
        OUT (MC_SEND),A : CALL NOPER
        IN D,(C) : CALL NOPER
        OUT (MC_SEND),A : CALL NOPER
        IN E,(C)
        JR MP3END
END_MP3
;=======================================
MP3TOGS EQU ORGSWAV+(END_WAV-STRWAV)+(#8000-PLUGSTAR)
;---------------------------------------
BPGB EQU 2
BPGE EQU 2
;---------------------------------------
;--------------DMM Player---------------
;---------------------------------------
LENGHTO EQU (END-PLUGIN+END_WAV-STRWAV+END_MP3-STRMP3)/512+1

        ENT : ORG PLUGSTAR+LENGHTO*512 : DISP LOBU3
STRDMM INCLUDE "DMM.ASM"
END_DMM
;---------------------------------------
        ENT
; Андрей Карпов (andykarpov) - 2026-12-10 - begin (PR #16)
GSPLAYER_END
        SAVEBIN "GSPLAYER.WMF",PLUGHEAD,GSPLAYER_END-PLUGHEAD
; Андрей Карпов (andykarpov) - 2026-12-10 - end

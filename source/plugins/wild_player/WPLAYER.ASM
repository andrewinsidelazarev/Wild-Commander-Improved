;Wild Player plugin
;(C) KOSHI/MGN 2026
;-------------------------------------------;
;source for wild commander ASM compiler v1.1;
;-------------------------------------------;
; Андрей Карпов (andykarpov) - 2026-12-10 - begin
; WPLAYER 1.91 KOSHI. Исходник 1.89 (zx-evo 9ce7544, plugins/wild_player),
; переведённый в синтаксис sjasmplus (karabas-wc tools/koshi2sjasm.py), с
; правками 1.91, восстановленными по его бинарнику (исходник 1.91 не
; опубликован; метки и комментарии нового кода наши): буфер модуля чистится за
; концом файла, вызов API 54 напрямую, «N/всего» в заголовке плей листа, поиск
; PT3/VTX до #1000 (файлы больше 20 КБ), вторая сигнатура SAA, детект PT2, STP
; без сигнатуры, STC, PT1 и ASC по указателям заголовка, 16-битный RND
; (перемешивание длинных списков). Без правок ниже он собирается побайтно в
; WPLAYER.WMF 1.91 KOSHI (karabas-wc recovered/wplayer-1.91). Правки для WC
; Improved:
; - заголовок #10 вместо #12 (#11 и #12 KOSHI = #10 + байт флагов +63, здесь 0;
;   #11 Improved — другой формат, WMF_FORMAT.ASM);
; - адреса процедур из таблицы API (#6026) берутся, только если она там есть;
;   иначе вызовы идут через #6006, как в 1.81;
; - выравнивание "DS 256-0+(($)&255)" его компилятора = DS 256-(($)&255);
; - (2026-12-11) чистка буфера за файлом: файл от 64 КБ не трогается (старшее
;   слово размера), чистится вперёд от LOBU+размер до #FFFF включительно;
; - (2026-12-11) режим плей листа по умолчанию forward (у KOSHI в схеме
;   wc.ini shuffle, встроенное значение forward).
; Нужен WC Improved от v1.11i-2026-12-10: резидент вызова #6028 (PR #6). API 82
; (индикатор в плей листе) есть в WC с таблицей в #6026, в прежнем он пуст.
; Блоки кода лежат в файле по адресам ORG, поэтому образ собирается в 64K
; устройства и записывается SAVEBIN (сборка из каталога Build).
        DEVICE NOSLOT64K
; Андрей Карпов (andykarpov) - 2026-12-10 - end
vWPa EQU "1."
; Claude - 2026-12-11 - begin
vWPb EQU "92" ;1.92: MTC, индикатор FM
; Claude - 2026-12-11 - end
;-------
HEADER EQU #0000
MAINCOD EQU #0200
COD1PG EQU 0 ; Main code page
COD2PG EQU 3 ; Resident code page
PL1PG EQU 1 ; Players1 page
PL2PG EQU 2 ; Players2 page

COD1LN EQU 16 ; Main cod length
PL1LN EQU 32 ; Players1 length
PL2LN EQU 9 ;  Players2 length
COD2LN EQU ENDCOD2-STARTCOD2 ; Resident code length

PLAYER1 EQU MAINCOD+COD1LN*512
PLAYER2 EQU PLAYER1+PL1LN*512
COD2 EQU PLAYER2+PL2LN*512

NZ0CHAR EQU 9+11 ;     Noize Low
NZHCHAR EQU NZ0CHAR+5 ;Noize Hi
;-------
RESIDENT_JP EQU #6020 ; Plugin System
RESIDENT_CALL EQU #6028 ; Plugin System
;-------
Frames EQU 49 ;        Frames per sec
TimeOut EQU Frames*10 ; 10 Secs wait MAX
F10flg EQU 3

        ORG HEADER
;-------
WLD EQU #6006 ; Plugin System Call Point
TMN EQU #6009 ; Timer
HEI EQU #600E ; Height (25,30,36)
FUX EQU #6026

PLHDRS EQU 5 ; Play List Headers
;-------
        DS 16
        DB "WildCommanderMDL" ;    Header
        DB #10 ;                  Version (Improved; KOSHI #12)
        DB 0
        DB 4 ; Pages to store
        DB 0 ; Page to #8000 at Start

        DB COD1PG,COD1LN ;      MAIN code
        DB PL1PG,PL1LN ;       PLAYERS1
        DB PL2PG,PL2LN ;       PLAYERS2
        DB COD2PG,COD2LN/512+1 ;RESIDENT
        DB 0,0 : DB 0,0

        DS 16

        DB "C  " ;0
        DB "M  "
        DB "MUZ"
        DB "$M "
        DB "$P "

        DB "ASC" ;5
        DB "SQT"
        DB "STC"
        DB "FLS"
        DB "STP"
        DB "FTC"
        DB "PSC"

        DB "PT1" ;12
        DB "PT2"
        DB "PT3"
        DB "GTR"
        DB "TFC"
        DB "VTX"
        DB "VT "
        DB "FXM"
        DB "SAA"
        DB "PSM" ;21
        DB "ETC" ;22
        DB "COP" ;23
        DB "TS " ;24
        DB "MTC" ;25

        DB "P_M" ;26
        DB "P_C"
        DB "P_S"
        DB "TFD" ;29

        DB "AYL" ;30
        DB "M3U" ;31
        DB 0 ;    end token

        DW #0000,#000F ;                Max File Size
        DB "Wild Player Plug-in v",0+((vWPa)>>8&255),0+((vWPa)&255),0+((vWPb)>>8&255),0+((vWPb)&255),"       " ;Plugin Name
        DB 5 ;                          Type (SHIFT+F3;F10 menu;by EXT)
        DS 6
        DB "Play by Wild Player     " ; Green menu
        DS 32
;WC.INI options:
PAR1 DB PAR2-PAR1 ;Structure size
        DB 1 ;Default option
        DB "repeat"
        DB 2 ;Options count
        DB "all",0
        DB "one",0
PAR2 DB PAR3-PAR2
        DB 1 ;Default option (Andrey Karpov 2026-12-11: forward, as Mstep and 1.81; KOSHI 3 = shuffle)
        DB "mode"
        DB 3 ;Options count
        DB "forward",0
        DB "backward",0
        DB "shuffle",0
PAR3 DB PAR3END-PAR3
        DB 1 ;Default option
        DB "stop"
        DB 2 ;Options count
        DB "no",0
        DB "yes",0
PAR3END NOP ;END TOKEN
;---------------------------------------
        ORG MAINCOD : DISP #8000
;-------
;Text screen modes:
HEIMIN EQU 25
HEIMID EQU 30
HEIMAX EQU 36

;Main Window
MDXzero EQU 19 ;       X without PlayList (txt mode 80)
MDXZ36 EQU 24 ;       X without PL (txt mode 90)
MDX EQU 4 - 1 ;    X mode 80
MDX36 EQU 9 - 1 ;    X mode 90
MDY EQU 5 ;        Y mode 30
MDY25 EQU 3 ;        Y mode 25
MDY36 EQU 8 ;        Y mode 36
MDW EQU 42 ;       width
MDH EQU 15 ;       height

;Analyzer Window
ANX EQU MDX
ANX36 EQU MDX36
ANY EQU MDY+MDH-1
ANY25 EQU MDY25+MDH-1
ANY36 EQU MDY36+MDH-1
ANW EQU MDW
ANH EQU 4

;PlayList Window
PLX EQU MDX+MDW + 2
PLX36 EQU MDX36+MDW + 2
PLY EQU MDY
PLY25 EQU MDY25
PLY36 EQU MDY36
PLW EQU 30
PLH EQU MDH+ANH-1

;Help Window
HLPX EQU 255
HLPX25 EQU 255
HLPX36 EQU 255
HLPY EQU ANY+ANH+1
HLPY25 EQU ANY25+ANH
HLPY36 EQU ANY36+ANH+1
HLPW EQU 62
HLPH EQU 6
HLPC EQU %01001111

;Warning Window
ERRW EQU 40
ERRH EQU 2+2
ERRC EQU %10101111

;Loading Window
LOADW EQU 70
LOADH EQU 1+2
LOADC EQU %01101111

CURclrP EQU MDC-1
CURclr EQU %01011000
CURmsk EQU %00000111
MDC EQU %01111111
;-------
INSTM EQU #C000
PLAYM EQU #C005
STOPM EQU #C008

TFDPLAY EQU #C003 ;TFD PLAY point
TFDCUR EQU #C009 ;TFD PLAY offset (PLAYER)
EOM EQU #C00D ;TFD EndOfMusic flag (PLAYER)
TFDFLG EQU 3
TFDPATCH EQU INSTM+#32 ;OUT (#FE) -> NOP:NOP
TFDPATCH2 EQU INSTM+#39 ;OUT (#FE) -> NOP:NOP
;-------
PT3PL EQU #0BE1
PT2PL EQU #0A0C
FMPL EQU #0743
VTPL EQU #086E
;-------
SECBU EQU #5D00 ;512b
LOBU EQU #A000
FNAME EQU LOBU-MDW
;---------------------------------------
WP333 LD (DAIX),IX : LD (DADE+2),DE : LD E,1 ;Andrey Karpov 2026-12-11: the high word of the size kept
        LD (SSTAT),A : CP F10flg : CALL Z,LOADtest
        EX AF,AF' : LD (EXTNUM),A ;    file EXT number (0-31)
        LD (DADE),HL ;         file size [DE,HL]

        XOR A : LD (WINDZ+1),A ; window printed flag
        LD A,E : LD (ESTAT),A ;     exit state flag (1 - unknown file)

        LD HL,BC : LD DE,FNAME : LD BC,MDW-2 : LDIR ;file name string

        CALL INITZ ;        inits (RNDseed, loadINIoptions)
        LD A,(EXTNUM) : CP 30 : JR C,NOPL ; 30=AYL, 31=M3U

;AYL/M3U:
        XOR A
        LD (ESTAT),A
        CALL EXGENPL
        CALL GEDPL
        CALL ONLY1TRACK : JP Z,ENTRnPL ;If 1 track in PL -> play it in standard mode

;play list mode:
PLSTART CALL NEED
        LD HL,(PLGE) : LD BC,0-#C000 : ADD HL,BC
        SRL H : RR L : SRL H : RR L
        LD (PLcount),HL
        JP ENTR ;load firs music in PL, then going to main cycle
;-------
YEMR ;Marked Files -> Play List
        CALL MGENPL
        XOR A : LD (FNAME),A
        JR PLSTART

;not AYL/m3u:
NOPL LD HL,0 : CALL TMRKDFL : JR NZ,YEMR
;no marked files:
NOMR ;CALL UGENPL
        LD A,1 : LD (PLMD),A ; Play List mode off
;-------
NEW CALL NP6 : CALL NP06
        CALL GEDPL
        LD A,(SSTAT) : CP F10flg : JR NZ,NORMIS : CALL LOADtst : JR SIMRON
NORMIS LD B,16+32 : LD HL,LOBU : CALL LOAD512
        LD B,32 : CALL LOAD512

; Андрей Карпов (andykarpov) - 2026-12-11 - begin (PR #14)
; 1.91: буфер чистится за концом файла. У KOSHI проверялось только младшее
; слово размера (файл от 64 КБ затирался), а LDDR шёл от #0001 вниз через
; #0000 и #FFFF и не трогал первый байт за файлом. Здесь: файл от 64 КБ или
; от #6000 байт — не чистить; иначе от LOBU+размер до #FFFF включительно.
CLRTAIL LD HL,(DADE+2) : LD A,H : OR L : JR NZ,SIMRON
        LD HL,#6000 : LD DE,(DADE) : OR A : SBC HL,DE : JR C,SIMRON : JR Z,SIMRON
        LD B,H : LD C,L : LD HL,LOBU : ADD HL,DE
        LD (HL),0 : DEC BC : LD A,B : OR C : JR Z,SIMRON
        LD D,H : LD E,L : INC DE : LDIR
; Андрей Карпов (andykarpov) - 2026-12-11 - end
SIMRON LD A,(DETKA) : OR A : CALL NZ,TFMDET

        CALL ZAPUMZ
        CALL NEED

        LD A,(MUZPL) : OR A : JR NZ,MAIN
        CALL LMD : CALL Z,WARNING : JR NZ,EXI4
        LD A,(Mloop) : OR A : JP Z,NXTMZ ;if music not started go to next (ALL)
        LD A,(Mstop) : OR A : JP Z,NXTMZ ;ONE+PLAY
;ONE+STOP

MAIN EI : HALT : CALL ATIT

        CALL PMACH : JP NZ,NXTMZ
; Claude - 2026-12-11 - begin
        CALL CLOCK : LD HL,ANALYZEanpr : LD A,(TSMZ) : LD BC,(FMMZ) : LD DE,(MTCMZ) : CALL COD2RES ;E - MTC (шлюз DE не трогает)
; Claude - 2026-12-11 - end

        LD IX,PLWND
        CALL LMD : JR NZ,WOPL
        CALL PLSHOW : CALL PBNOW
        CALL UPPP : CALL NZ,CRUP
        CALL DWWW : CALL NZ,CRDN

WOPL CALL F1KE : CALL NZ,HLPSHOW
        CALL F2KE : CALL NZ,MODLOOP
        CALL F3KE : CALL NZ,MODSTEP
        CALL F4KE : CALL NZ,MODSTOP

        CALL ENKE : JP NZ,ENTR
        CALL SPKE : JR NZ,NXTMZ

        LD A,1 : CALL KBSCN
        CP "m" : CALL Z,PAUSE_MUSIC

        CALL ESC : JR Z,MAIN

EXI4 XOR A : LD (ESTAT),A
EXI3 EI : HALT
        CALL DEFNT
        LD HL,HLPWNDrresb : CALL HMD : CALL NZ,COD2RES
        LD IX,PLWND : CALL LMD : CALL Z,RRESB
        LD HL,ANWNDrresb : CALL COD2RES

        CALL AYOFF
        LD IX,MNWND : CALL RRESB

        LD A,(ESTAT) : CP 2 : RET C
        CALL LMD : LD A,2 : RET NZ
        XOR A
        RET
;-------
PAUSE_MUSIC LD A,1 : LD HL,PAUS : XOR (HL) : LD (HL),A : JP AYOFF
;-------
LMD LD A,(PLMD) : OR A : RET
HMD LD A,(HPMD) : OR A : RET
;-------
NXTMZ LD A,(Mstop) : LD C,A
        LD A,(Mloop) : DEC A : JR NZ,ALLmd : DEC C : JP Z,STOP : JP ENTR ;ONE

ALLmd CALL LMD : JR NZ,ENTR
        LD IX,PLWND
        LD A,(Mstep)
        DEC A : JR Z,BCKWARD ;BCKWARD
        DEC A : JR Z,SHUFFLE ;SHUFFLE
        JR FORWARD
SHUFFLE LD BC,(PLcount) : DEC BC : LD A,B : OR C : INC BC : JR Z,ONEpi
        LD HL,RND_GENres : CALL COD2RES
        LD HL,BC : LD DE,(PLAYcur) : OR A : SBC HL,DE : JR Z,SHUFFLE
ONEpi LD HL,BC : CALL PLGO
        JR ENTR
BCKWARD CALL PlayCRUP : JR WARD
FORWARD CALL PlayCRDN
WARD JR NC,ENTR
        LD A,(Mstop) : DEC A : JR Z,STOP
;Forward repeat ALL
        CALL PLINT
        LD A,(Mstep) : OR A : JR Z,ORDER1 ;FORWARD
        LD HL,(PLcount) : DEC HL : CALL PLGO
ORDER1 LD A,(MUZPL) : OR A : JP Z,MAIN
        JR ENTR

ENTRnPL LD A,1 : LD (PLMD),A : CALL NEED : JR ENTRnpl ;PL with 1 track -> no PL
ENTR CALL AYOFF
        CALL LMD : JP NZ,EXI3 ;Next File if not in PL mode
ENTRnpl CALL GWZ : JP C,EXI3
        LD (PLAYcur),DE : LD (IX+24),1 ;Playing cursor

        LD DE,SECBU
        PUSH DE : XOR A : LD (DE),A : INC DE
        LD BC,#FF0E : CALL Ldr : XOR A : LD (DE),A
        LD HL,LOADINGprwow : CALL COD2RES
        POP HL
        CALL FENTRY : LD (DADE),HL : LD (DADE+2),DE ;Andrey Karpov 2026-12-11: + high word
        PUSH AF : LD HL,LOADINGrresb : CALL COD2RES
        POP AF : JP Z,EXI3
;LD A,D:OR E:JR NZ,EXI3
;LD (DADE),HL
        CALL GFILE
        JP NEW

STOP LD HL,#0100 : LD (MUZPL),HL : CALL AYOFF : JP MAIN
;-------
CRUP LD IX,PLWND
        LD A,(IX+12) : CP 1 : JR Z,SRLUP : DEC (IX+12)
        JR RFRH
SRLUP LD L,(IX+22) : LD H,(IX+23)
        LD A,L : OR H : JR Z,EDGE
        DEC HL
GLOB LD (IX+22),L : LD (IX+23),H
        JR RFRH

CRDN LD IX,PLWND
        LD A,(IX+12) : CP (IX+13) : JR NC,SRLDN : INC (IX+12)
RFRH LD (IX+24),1
        XOR A
        RET
SRLDN INC (IX+12) : CALL GWZ
        DEC (IX+12) : RET C

        LD L,(IX+22) : LD H,(IX+23) : INC HL
        JR GLOB
EDGE SCF
        RET
;-------
PlayCRUP CALL PlayEcur : JR Z,CRUP

        EX DE,HL : DEC HL
        CALL PLGO : JR NC,EDGE
        XOR A
        RET
PlayCRDN CALL PlayEcur : JR Z,CRDN

        EX DE,HL : INC HL
        CALL PLGO : JR NC,EDGE
        XOR A
        RET

PlayEcur LD (IX+24),1
        LD DE,(PLAYcur)
        LD L,(IX+22)
        LD H,(IX+23)
        LD B,0
        LD C,(IX+12) : DEC C
        ADD HL,BC
        OR A : SBC HL,DE
        RET
;---------------------------------------
MODLOOP LD HL,Mloop : LD DE,MLOOP : JP TTT
MODSTEP LD HL,Mstep : LD DE,MSTEP : JP TTT
MODSTOP LD HL,Mstop : LD DE,MSTOP : JP TTT
;-------
PBNOW LD DE,(PLcount) : LD B,0 : CALL PB_PL
        LD L,(IX+22)
        LD H,(IX+23) : LD B,1 : JP PB_PL
;---------------------------------------
;Reset play modes, init , one time inits
INITZ LD A,0 : OR A : CALL Z,FIRST_S

        XOR A
        LD (PLMD),A
        LD (HPMD),A
        LD (ANFNT+1),A

        LD C,0 ;just init (update field)
        LD HL,Mloop : LD DE,MLOOP : CALL T_T
        LD HL,Mstep : LD DE,MSTEP : CALL T_T
        LD HL,Mstop : LD DE,MSTOP : JP T_T
;-------
FIRST_S INC A : LD (INITZ+1),A : CALL DECODEx ;Fast access to WC API (direct call's)

        LD A,1 : CALL PRM_PL : CALL NZ,oREPEAT ;load options from wc.ini
        LD A,2 : CALL PRM_PL : CALL NZ,oMODE
        LD A,3 : CALL PRM_PL : CALL NZ,oSTOP

        LD HL,RND_INIres : CALL COD2RES ;RND seed init
        RET
oREPEAT DEC A : LD (Mloop),A : RET
oMODE DEC A : LD (Mstep),A : RET
oSTOP DEC A : LD (Mstop),A : RET
;-------
DECODEx LD HL,(FUX)
; Андрей Карпов (andykarpov) - 2026-12-10 - begin
        LD A,H : OR L : RET Z ;WC without the table at #6026: calls via WLD
; Андрей Карпов (andykarpov) - 2026-12-10 - end
        LD DE,3*2 : ADD HL,DE
        LD E,(HL) : INC HL
        LD D,(HL) : INC HL : LD (PRSRWx+1),DE ;3
        LD E,(HL) : INC HL
        LD D,(HL) : INC HL : LD (PRIATx+1),DE ;4
        INC HL : INC HL ;5
        LD E,(HL) : INC HL
        LD D,(HL) : INC HL : LD (CURSORx),DE ;6
        LD DE,(54-7)*2 : ADD HL,DE
        LD E,(HL) : INC HL
        LD D,(HL) : INC HL : LD (TMRKDFLx),DE ;54
        LD DE,(65-55)*2 : ADD HL,DE
        LD E,(HL) : INC HL
        LD D,(HL) : INC HL : LD (MNGCVPLx),DE : LD (MNGCVPLx2),DE ;65
        RET
;---------------------------------------
LOADtest LD HL,TESTend-TESTcod ;size
        LD BC,TESTnm ;name
        XOR A : LD E,A : EX AF,AF'
        RET
LOADtst LD HL,LOAD_TSTres : CALL COD2RES : LDIR
        RET
;---------------------------------------
WARNING CALL PLSHOW
        LD HL,WARNINGres : LD BC,(STA) : CALL COD2RES
        DEC B
        RET
;---------------------------------------
HLPSHOW CALL HMD : JR Z,HLPshow
        XOR A : LD (HPMD),A : LD HL,HLPWNDrresb : JP COD2RES
HLPshow LD A,1 : LD (HPMD),A : LD HL,HLPWNDprwow : LD DE,(HLPWNDxy) : JP COD2RES
;---------------------------------------
PLGO ;Play List position INIT
;        i:IX - PLWND
;          HL - position
;        o:NC - error
;           C - curpoz(IX+12),globY(IX+22/23),PLprintFLG(IX+24) init

        LD BC,HL
        LD DE,(PLcount) : OR A : SBC HL,DE : RET NC ;out of PL

;stay in same window position, if it possible (globY+curMAX>=HL>=globY):
        LD L,(IX+22)
        LD H,(IX+23)
        LD DE,BC
        EX DE,HL : OR A : SBC HL,DE
        EX DE,HL
        LD A,D : OR A : JR NZ,STAYnot
        LD A,E : CP (IX+13) : INC A : JR C,STAYpoz

STAYnot LD HL,(PLcount) : LD D,0 : LD E,(IX+5) : DEC E : OR A : SBC HL,DE : JR C,SHORTpz
        SRL E : LD HL,BC : OR A : SBC HL,DE : JR C,MIDpoz
        LD BC,HL : LD A,E : JR LONGpoz
MIDpoz XOR A : SUB L : LD C,A
SHORTpz LD A,C : LD BC,0
LONGpoz INC A
        LD (IX+22),C
        LD (IX+23),B
STAYpoz LD (IX+12),A : LD (IX+24),1
        SCF
        RET
;-------
PLSHOW ;Print/refresh PL window

        LD IX,PLWND : LD A,(IX+24) : OR A : RET Z ;PL refresh needed?
        DEC (IX+24)

        LD HL,#0101 : LD (PLHL),HL ;XY INIT
        XOR A : LD (LDR+1),A ;PLend flag INIT

        LD L,(IX+22) : LD H,(IX+23) ;globY
        LD B,(IX+5) : DEC B : LD (IX+13),B ;windowH-1=curMAX=rowCount
        PUSH HL
LSH PUSH HL : PUSH BC : CALL PRLIN : POP BC : POP HL : INC HL : DJNZ LSH
        POP HL
        LD C,(IX+12) : ADD HL,BC ;globY+cursor = current entry
        LD BC,PLNUM : PUSH BC
        CALL DECOUT
        LD A,"/" : LD (BC),A : INC BC
        LD HL,(PLcount) : CALL DECOUT
        LD HL,PLNUM+11 : XOR A : SBC HL,BC : JR Z,PLNUMp
PLNUMf LD (BC),A : INC BC : DEC L : JR NZ,PLNUMf
PLNUMp POP HL
        LD DE,#000C : LD BC,10 : CALL PRSRWx ;"N/count" in the title
        RET
DECOUT ;HL - number to (BC), no leading zeros
        LD A,#C8 : LD (DECz),A ;RET Z
        LD DE,10000 : CALL DECdig
        LD DE,1000 : CALL DECdig
        LD DE,100 : CALL DECdig
        LD DE,10 : CALL DECdig
        LD A,L : CALL DECput
        RET
DECdig LD A,#FF
DECdl INC A : OR A : SBC HL,DE : JR NC,DECdl
        ADD HL,DE
        OR A
DECz RET Z
DECput ADD A,"0" : LD (BC),A : INC BC
        XOR A : LD (DECz),A ;NOP
        RET
;-------
PRLIN ;Print Line
;        i:    HL - globY
;          (PLHL) - XY
;        o:(PLHL) - Next row (Y=Y+1)

        PUSH HL : LD DE,(PLAYcur) : OR A : SBC HL,DE
        POP HL

        PUSH AF
        CALL GWE
        CALL LDR : JR NC,LuR
        LD A," " : LD (DE),A : INC E : DJNZ $-2 ;Clear rest of line if needed

LuR LD BC,PLW-2
        LD HL,(PLHL) : LD DE,HL : INC H : LD (PLHL),HL
        LD HL,SECBU : CALL PRSRWx ;HL - Text; DE - YX; BC - Length
        POP AF : JR Z,$+6 : LD A,MDC : JR $+4 : LD A,CURclrP
        CALL PRIATx : LD A,(IX+12) : CP D : CALL Z,CURSORw ;Andrey Karpov 2026-12-10: was RETX
CURSORx EQU $-2
        RET
;-------
;Copy File Name to SECBU
LDR LD A,0 ;PLend flag
        LD C,B
        LD B,PLW-2 : LD DE,SECBU : OR A : SCF : RET NZ ;is PL ended?

        LD B,A : ADD HL,BC
        LD BC,#5C+(128)*256 : LD E,#D+1 ;"/"+128b(max length)
        CALL MJ20X : INC HL ;goto name start (without path)

        LD DE,SECBU : LD BC,14+(PLW-2)*256
MYJ LD A,(HL) : CP C : RET C : LD (DE),A : INC HL : INC E : DJNZ MYJ
        XOR A
        RET
;-------
Ldr ;Copy Path to SECBU (512b MAX)
        LD A,(HL) : CP C : RET C : LD (DE),A : INC HL : INC DE : LD A,(HL) : CP C : RET C : LD (DE),A : INC HL : INC DE
        DJNZ Ldr
        XOR A
        RET
;-------
MJ20X LD A,H : CP #C0 : JR Z,MJ20x
MJ20 DEC HL : LD A,(HL) : CP C : RET Z : CP E : RET C : DJNZ MJ20
        RET
MJ20x LD A,L : DEC HL : OR A : RET Z : LD A,(HL) : CP C : RET Z : CP E : RET C : DJNZ MJ20x
        RET
;-------
GWE ;i:HL - globY
;        o:notEoPL: CHL - page+address
;                     B - length
;             EoPL: set (LDR+1) - ENDofPlayList and (IX+13) - curMAX

        LD A,(LDR+1) : OR A : RET NZ ;is PL ended?

        CALL NPG

        LD DE,#C000
        ADD HL,HL : ADD HL,HL
        ADD HL,DE

        LD C,(HL) : INC L
        LD E,(HL) : INC L
        LD D,(HL) : INC L
        LD B,(HL) : EX DE,HL
        LD A,H : CP #C0 : JR NC,GWe

        LD A,1 : LD (LDR+1),A
        LD A,(PLHL+1) : DEC A
        LD (IX+13),A ;curMAX
        RET

GWe LD A,C : LD (PLPG),A : JP NPX
;-------
GWZ ;i:none
;        o: C - error (out of PL)
;           Z - HL - address in page #C000-#FFFF (PLPG)
;               DE - track number

        LD IX,PLWND
        CALL NPG
        LD L,(IX+22) : LD H,(IX+23)
        LD D,0 : LD E,(IX+12) : DEC E
        ADD HL,DE : LD (GLOBy+1),HL

        LD DE,#C000
        ADD HL,HL : ADD HL,HL
        ADD HL,DE

        LD C,(HL) : INC L
        LD E,(HL) : INC L
        LD D,(HL) : EX DE,HL
        LD A,H : CP #C0 : RET C

        LD A,C : LD (PLPG),A
        CALL NPX
GLOBy LD DE,0
        XOR A
        RET
;-------
PLINT XOR A
        LD (IX+22),A
        LD (IX+23),A
        LD (PLAYcur+0),A
        LD (PLAYcur+1),A
        INC A
        LD (IX+12),A
        LD (IX+24),A
        RET
;---------------------------------------
MGENPL CALL PLINI
        LD HL,0 : LD (X+1),HL : CALL X
        JR PLEND

X LD HL,0
        INC HL : LD A,H : CP 16 : RET NC
        LD (X+1),HL : SET 7,H
        LD DE,SECBU : CALL TMRKDFL : RET NZ
        LD HL,SECBU : CALL GENLN
        JR X
;-------
PLINI XOR A
        LD (PLPG),A
        LD HL,#C000
        LD (PLGE),HL
        LD (PLHL),HL
        RET

PLEND CALL NPG
        XOR A
        LD HL,(PLGE)
        LD (HL),A : INC HL : LD (HL),A : INC HL : LD (HL),A : INC HL
        RET
;-------
GENLN LD A,(PLPG) : CALL NPX
        LD DE,(PLHL)
        LD BC,#FF0E
DLN
        LD A,(HL) : CP C : JR C,SNDL : LD (DE),A : INC HL : INC DE : LD A,(HL) : CP C : JR C,SNDL : LD (DE),A : INC HL : INC DE
        DJNZ DLN
;error!
SNDL LD A,#D : LD (DE),A

        PUSH HL : PUSH DE
        LD HL,(PLHL) : EX DE,HL : OR A : SBC HL,DE : LD A,L : LD (PLED),A
        CALL NPG : LD DE,(PLGE) : LD HL,PLPG : LD BC,4 : LDIR : LD (PLGE),DE
        POP DE : POP HL : INC DE

        LD A,D : CP #FE
        LD A,(PLPG) : JR C,NDL
        LD DE,#C000 : INC A
NDL LD (PLPG),A
        LD (PLHL),DE
        RET
;-------
PLPG NOP ;- ! page and offset
PLHL DS 2 ;/
PLED NOP ;/

PLGE DS 2 ;offset in PL headers
;---------------------------------------
ONLY1TRACK LD HL,(PLGE) : LD DE,#C000 : OR A : SBC HL,DE : LD A,H : OR A : RET NZ : LD A,L : CP 4 : RET
;-------
EXGENPL CALL PLINI
        LD HL,LOBU : LD B,8 : CALL LOAD512
        LD HL,LOBU : LD DE,AYLH ;check for AYL header
        CALL SRHMZ : LD DE,LOBU : JR NZ,M3 ;nope

        LD B,0 : CALL MJ35 ;Skip Full Header (AYL)
        LD A,(HL) : CP 10 : JR NZ,$+3 : INC HL
        EX DE,HL

M3 EX DE,HL : CALL CABOOM
        JP PLEND

CABOOM XOR A : LD (LOBU-1),A

        LD DE,(PLGE)
OEE LD A,H : CP 0+((LOBU)>>8&255)+#08 : JR NC,TL
Oee LD A,(HL)
        CP "<" : JR Z,TWKL ;AYL metadata skips
        CP "#" : JR Z,TWKLM
OEe CALL MJ30 : JR NC,NEE

        LD A,(HL)
        CP #0A : JR NZ,$+3 : INC HL
        LD A,(HL) : OR A : JR NZ,OEE
NEE RET
;-------
MJ30 CALL GENLN : LD A,(HL) : OR A : RET Z : INC HL : SCF : RET
MJ35 LD A,(HL) : INC HL : CP 14 : RET C
        DJNZ MJ35
        RET

TL LD BC,#0800 : OR A : SBC HL,BC
        PUSH HL
        LD HL,LOBU+#0800
        LD DE,LOBU : LDIR

        EX DE,HL : LD B,4 : CALL LOAD512
        POP HL
        JR Oee

TWKLM INC HL
        LD A,(HL) : INC HL
        LD B,(HL) : DEC HL : DEC HL
        CP "E" : JR NZ,OEe
        LD A,B : CP "X" : JR NZ,OEe
        JR TWK
TWKL LD B,0 : CALL MJ35
        LD A,(HL)
        OR A : JP Z,NEE
        CP #0A : JR NZ,$+3 : INC HL
        LD A,(HL)
        CP ">" : JR NZ,TWKL

TWK LD B,0 : CALL MJ35
        LD A,(HL)
        CP #0A : JR NZ,$+3 : INC HL
        LD A,(HL) : OR A : JR Z,NEE
        JP Oee
;---------------------------------------
TTT LD C,1 ;Change to next and update
T_T LD A,(HL) : ADD A,C
        PUSH HL : INC HL
        LD C,(HL) : INC HL
        LD B,(HL) : INC HL : CP B : JR C,$+3 : XOR A
        LD B,0
        PUSH AF
        OR A : JR Z,UUU : ADD HL,BC : DEC A : JR NZ,$-2
UUU LDIR
        POP AF
        POP HL
        LD (HL),A
        RET
;---------------------------------------
NEED LD HL,0
        LD (P_SH),HL : LD (TME),HL : LD (P_NU),HL

        CALL WINDZ : CALL MNINF : CALL ANFNT
        CALL PLRINF : CALL PRINFO
        CALL PBCLC
        JP PBFCLR
;---------------------------------------
WINDZ LD A,0 : OR A : RET NZ
        INC A : LD (WINDZ+1),A

        LD A,(HEI)
        LD HL,MODE25 : LD DE,6
        CP HEIMIN : JR Z,STLOAD
        LD HL,MODE30
        CP HEIMID : JR Z,STLOAD
        LD HL,MODE36 ; HEIMAX
STLOAD LD A,(PLMD) : OR A : JR NZ,KOTPLNO
        ADD HL,DE
        LD A,(HL) : LD (PLWND+2),A : INC HL
        LD A,(HL) : LD (PLWND+3),A : INC HL
KOTPLNO LD A,(HL) : LD (MNWND+2),A : INC HL
        LD A,(HL) : LD (MNWND+3),A : INC HL
        LD A,(HL) : LD (ANWNDxy+0),A : INC HL
        LD A,(HL) : LD (ANWNDxy+1),A : INC HL
        LD A,(HL) : LD (HLPWNDxy+0),A : INC HL
        LD A,(HL) : LD (HLPWNDxy+1),A

COMWIN LD IX,MNWND : CALL PRWOW
        LD HL,FNAME : XOR A : LD (FNAME+MDW-2),A
        LD DE,#0701 : CALL TXTPR

        LD HL,LINENIN : LD DE,#0600 : CALL TXTPR

        LD HL,ANWNDprwow : LD DE,(ANWNDxy) : CALL COD2RES
        LD IX,PLWND : CALL LMD : CALL Z,PLPRWOW
        JP PLINT

PLPRWOW CALL PRWOW
;PLWINDOW Extension patch
        LD DE,(PLH-1)*256 : CALL GADRW : LD (HL),#FE : LD A," "
        LD B,PLW-2 : INC L : LD (HL),A : DJNZ $-2 : INC L : LD (HL),#FF
        LD DE,PLH*256 : CALL GADRW : LD A,%11111
        LD B,PLW : LD (HL),#F7 : SET 7,L : LD (HL),A : RES 7,L : INC L : AND %1111 : DJNZ $-10
        RET

MNINF LD IX,MNWND
        LD HL,TXT1 : LD DE,#0C01 : CALL TXTPR
        LD HL,TXT2 : LD DE,#0D01 : CALL TXTPR

        LD HL,MZNM : LD DE,#0C09 : LD BC,32 : CALL PRSRWx
        LD HL,MZN2 : LD DE,#0D09 : LD BC,32 : JP PRSRWx

PRINFO LD IX,MNWND
        LD HL,PLT0 : LD DE,#0901 : CALL TXTPR
        LD HL,PLT1 : LD DE,#0A01 : CALL TXTPR

        LD A,#DF
        LD (SPR+#20+8),A
        LD (SPR+#20+18),A
        LD A,#DF
        LD (SPR+#40+8),A
        LD (SPR+#40+18),A
        RET

PLRINF CALL NP1

        LD HL,PL0 : LD B,26
        XOR A : LD (HL),A : INC HL : DJNZ $-2

        LD DE,(#C000)
        LD HL,PTI : LD B,17
AJ LD A,(HL) : INC HL : CP E : JR NZ,AL
        LD A,(HL) : CP D : JR Z,A1J
AL INC HL : INC HL : INC HL
        DJNZ AJ
        LD HL,PTIX-1
A1J INC HL
        LD (NOWT),BC
        LD E,(HL) : INC HL
        LD D,(HL)
        EX DE,HL
        LD DE,PL0 : LD C,255
        LDI : LD A,(HL) : OR A : JR NZ,$-4

        LD A,(SAAMZ) : OR A : JR NZ,SAA
        LD HL,"MF"
        LD A,(FMMZ) : OR A : JR NZ,A2J
        LD HL,"YA"
A2J LD A,(TSMZ)
        OR A : JR Z,$+3 : LD HL,"ST"
        LD (PL1),HL
        XOR A
A3J LD (PL1+2),A
; Claude - 2026-12-11 - begin
        XOR A : LD (PL1+3),A ;SAA - 3 буквы, MTC - до 5
        LD A,(MTCMZ) : OR A : RET Z ;не AY+FM из MTC
        LD HL,MTCMAY : LD DE,PL1 : LD BC,6 : LDIR
; Claude - 2026-12-11 - end
        RET
SAA LD HL,"AS" : LD (PL1),HL : LD A,H
        JR A3J
; Claude - 2026-12-11 - begin
MTCMAY DB "AY+FM",0
; Claude - 2026-12-11 - end
;---------------------------------------
ZAPUMZ LD HL,#0100 : LD (MUZPL),HL
        CALL AYOFF

        LD HL,PLAYM : LD (CTOL+1),HL
        LD HL,GTPR : LD B,64 : LD A,32 : LD (HL),A : INC HL : DJNZ $-2
        XOR A : LD (FMMZ),A : LD (SAAMZ),A
; Claude - 2026-12-11 - begin
        LD (MTCMZ),A
        LD HL,LOBU : LD DE,MTCFO : CALL SRHMZ : JP Z,MTCGO ; MTC
; Claude - 2026-12-11 - end
;-------
        LD HL,LOBU : LD DE,TFDFO ;         TFD
        CALL SRHMZ : JP NZ,TRY0

        LD HL,LOBU+4 : LD DE,GTPR
        LD B,32 : CALL TFDFLL
        LD B,32 : CALL TFDFLL

        LD A,3 : LD (STA),A
        LD A,(TSFM) : OR A : JP Z,NEmUZ
        LD (TRIG),A

        LD DE,TFDDL : CALL GETMZ
        LD HL,#C000+22 : LD BC,TFDLN : CALL GETPL
        LD HL,0 : LD (TFDPATCH),HL : LD (TFDPATCH2),HL

        LD HL,GTPR : LD (ONEB),HL
        LD HL,GTPR+32 : LD (TWOB),HL

        LD A,TFDFLG : LD (FMMZ),A
        LD HL,PLAYTFD : LD (CTOL+1),HL

        CALL INSTM
        LD (L_HL),HL : LD (L_DE),DE
        XOR A : LD (L_A),A
        JP MUzz

PLAYTFD LD A,(EOM) : OR A : RET Z
        LD A,(FMMZ) : CP TFDFLG : CALL NZ,NP06
        LD HL,0
L_HL EQU $-2
        LD DE,0
L_DE EQU $-2
L_A EQU $+1
        LD A,0 : EX AF,AF' : CALL TFDPLAY
        EX AF,AF' : LD (L_A),A : LD (L_HL),HL : LD (L_DE),DE

        LD A,(FMMZ) : CP TFDFLG : JR NZ,TFDLOAD
        LD HL,(TFDCUR) : INC HL : INC HL
        LD A,(HL)
        CP #C0 : RET NC
        CP #20 : RET C
        SUB #22 : LD (HL),A
        LD HL,FMMZ : INC (HL)
        LD HL,#2000 : LD DE,#2000-#2200 : LD BC,#200 : LDIR
        RET
TFDLOAD LD HL,(TFDCUR) : INC HL : INC HL
        LD A,(HL)
        CP #C2 : RET NC
        CP #3C : RET C
        SUB #04 : LD (HL),A
        LD HL,#3C00 : LD DE,#3800 : LD BC,#400 : PUSH HL : LDIR : POP HL : LD B,2 : JP LOAD512
;-------
; Claude - 2026-12-11 - begin
; MTC (Multitrack Container ZXTune): «MTC1», BE32 размер, затем блоки [ID 4]
; [BE32 длина][данные до чётного адреса]. TRCK — дорожка, в ней свои блоки; из
; неё берётся первый DATA: TFC («TFMcom1.») — FM, прочее — AY (PT3, VTX, TS...).
; MTCL: TFC, AY1, AY2 по 4 байта: длина, адрес в LOBU.
; С TS-FM TFC и AY звучат вместе (MTCMX): FM-плеер с TFC — в MDL1, VT-плеер с
; AY1 — в MDL2 (SSG первого YM2203), с AY2 — в видеостранице 63 (SSG второго).
; PT3 с TS внутри (PT 3.7) без второй AY занимает оба слота: во втором
; играется его вторая половина (MTCTSres). Без TS-FM или без TFC — только AY
; (две — подряд, как TS). AY не PT3/VT VT-плеер не сыграет: тогда, как и с
; модулем от #3700 байт или без AY, — только TFC. Модули переносятся в начало
; LOBU, и дальше их узнаёт обычная цепочка.
; Индикатор вместе с FM: столбики каналов FM (FMBARS) и поверх - AY-дорожек,
; как в TS-режиме (MTCAN). Полоса - по времени TFC (TFCPBres), Position и
; Length - по AY1 (TFCAX, PBCLCres).
MTCGO LD HL,MTCF : LD B,MTCX+1-MTCF : LD (HL),A : INC HL : DJNZ $-2 ;A=0 (SRHMZ)
        LD HL,(LOBU+6) : LD A,L : LD L,H : LD H,A ;размер (BE; старшие байты
        LD A,H : CP #5F : JP NC,NEmUZ ;не нужны: каждый блок - в пределах LOBU)
        LD DE,LOBU+8 : ADD HL,DE : LD (MTCE),HL
        EX DE,HL
MTCNX PUSH HL : POP IX ;IX - блок
        LD A,(IX+4) : OR (IX+5) : JR NZ,MTCEN
        LD C,(IX+7) : LD B,(IX+6) ;BC - длина
        LD DE,8 : ADD HL,DE : PUSH HL
        ADD HL,BC : JR C,MTCE0
        EX DE,HL : LD HL,(MTCE) : SBC HL,DE : EX DE,HL
MTCE0 POP DE : JR C,MTCEN ;DE - данные, HL - их конец
        INC HL : RES 0,L : PUSH HL ;следующий блок
        LD A,(IX+0)
        CP "T" : JR NZ,MTCDA
        LD (MTCF),A ;TRCK: ждём его DATA,
        POP HL : EX DE,HL : JR MTCNX ;блоки - внутри
MTCDA CP "D" : JR NZ,MTCSK
        LD HL,MTCF : XOR A : CP (HL) : LD (HL),A : JR Z,MTCSK
        PUSH DE : PUSH BC
        EX DE,HL : LD DE,TFMF : CALL SRHMZ
        POP BC : POP DE
        LD HL,MTCL : JR Z,MTCD2 ;TFC
        LD A,(IX+8) : CP "V" : JR Z,MTCD0 ;VT
        CP "P" : JR Z,MTCD0 ;PT3
        LD (MTCK),HL ;MTCX=H<>0: VT-плеер это не сыграет
MTCD0 LD HL,MTCL+4 : CALL MTCPUT : JR NZ,MTCD3 ;AY1 занята - в AY2
        LD A,(IX+8) : CP "P" : JR NZ,MTCSK
        LD A,(IX+8+98) : SUB " " : JR Z,MTCSK ;PT3 с TS внутри (байт 98 - не
        LD (MTCK),A ;пробел, как в NVT) - он же и в AY2
MTCD3 LD HL,MTCL+8
MTCD2 CALL MTCPUT
MTCSK POP HL : JP MTCNX

MTCEN LD A,(MTCL+7) : OR A : JP Z,MTCFM ;AY нет - TFC
        LD A,(MTCL+3) : OR A : JR Z,MTCAY ;TFC нет - AY
        LD A,(TSFM) : OR A : JR Z,MTCAY ;FM нет - AY
        LD A,(MTCX) : OR A : JR NZ,MTCFM ;AY не PT3/VT - TFC
        LD HL,MTCL+1 : LD B,3
MTCSZ LD A,(HL) : CP #37 : JR NC,MTCFM ;модуль больше страницы - TFC
        INC HL : INC HL : INC HL : INC HL : DJNZ MTCSZ

MTCMX LD HL,MTCL+8 : LD A,63 : LD DE,VTPL : CALL MTCCP
        LD HL,MTCL+4 : LD A,2 : LD DE,VTPL : CALL MTCCP
        LD HL,MTCL : LD A,1 : LD DE,FMLN : CALL MTCCP
        LD A,(MTCL+11) : CP 1 : SBC A,A : ADD A,2 : LD (MTCMZ),A ;AY2 нет - 1, есть - 2
        DEC A : LD HL,NP63 : CALL NZ,MTCVT
        LD A,(MTCK) : LD C,A : LD HL,MTCTSres : CALL COD2RES
        LD HL,NP8 : CALL MTCVT
        LD HL,NP1 : LD (LAG+1),HL
        LD HL,#C000+20 : LD BC,FMLN : CALL GETPL
        JP TRY2N

MTCAY LD HL,MTCL+4 : CALL MTCLO
        LD HL,MTCL+8 : CALL MTCMV
        JR MTCGL
MTCFM LD A,(MTCL+3) : OR A : JP Z,NEmUZ
        LD HL,MTCL : CALL MTCLO
MTCGL EX DE,HL : LD DE,LOBU : SBC HL,DE : LD (DADE),HL ;CF=0 (MTCMV)
        JP TRY0

MTCVT LD (LAG+1),HL ;VT-плеер в страницу слота
        LD HL,#C000+24 : LD BC,VTLN : CALL GETPL
        CALL INSTM
        LD A,#C9 : LD (VTROUT),A ;регистры выводит MTCPLres
        RET
;модуль (запись HL) - в видеостраницу A на #0000 со смещением DE
MTCCP PUSH HL : PUSH DE : EX AF,AF' : LD A,80 : CALL WLD : POP DE : POP HL
        JR MTCMV
MTCLO LD DE,LOBU
MTCMV LD C,(HL) : INC HL : LD B,(HL) : INC HL : LD A,(HL) : INC HL : LD H,(HL) : LD L,A
        LD A,B : OR C : RET Z
        LDIR
        RET
NP63 LD A,63 : EX AF,AF' : LD A,65 : JP WLD

MTCPUT INC HL : INC HL : INC HL : LD A,(HL) : OR A : RET NZ ;занята
        LD (HL),D : DEC HL : LD (HL),E : DEC HL : LD (HL),B : DEC HL : LD (HL),C
        RET
; Claude - 2026-12-11 - end
;-------
TRY0 LD HL,LOBU : LD DE,HRFO ;          HRUST
        CALL SRHMZ : JR NZ,TRY1
        LD A,(HL) : AND %01111111
        CP "1" : JR NZ,TRY1
        LD HL,(LOBU+4) : LD A,H
        CP #50 : JP NC,NEmUZ
        LD (DADE),HL

        LD HL,LOBU : LD DE,HL : CALL DEHR21
;-------
TRY1 LD HL,LOBU : LD DE,PTFO ;          PT3
        LD A,1 : LD (STA),A
        CALL ZATA : JP NZ,TRY1A
        XOR A : LD (VTMD),A

        LD DE,PTFO
        JP TSPT3

OTN LD HL,0 : DEC HL
        LD DE,LOBU : LD BC,#6000 : LDIR

        LD A,(VTMD) : OR A : JR Z,NVT
        LD DE,VTDL
        CALL GETMZ
        LD HL,#C000+24 : LD BC,VTLN
        CALL GETPL

        LD HL,VTDL+30 : LD (ONEB),HL
        LD HL,VTDL+66 : LD (TWOB),HL
        JR JAZZ

NVT LD A,(LOBU+98) : CP #20 : JR Z,NOTS
        LD A,2 : LD (ZZMZ),A : LD (TSMZ),A

NOTS LD DE,MMODUL
        CALL GETMZ

        LD HL,#C000+6 : LD BC,PT3LN
        CALL GETPL

        LD HL,MMODUL+30 : LD (ONEB),HL
        LD HL,MMODUL+66 : LD (TWOB),HL

JAZZ LD A,32 : LD (#C00A),A

        LD A,5 : LD (CTOL+1),A
MUZZ CALL INSTM
; Claude - 2026-12-11 - begin
        LD A,(FMMZ) : LD HL,FMSETres : CALL COD2RES ;TFC: длина, перехват для индикатора
; Claude - 2026-12-11 - end
;LD A,1,(P_ST),A
MUzz LD HL,0 : LD (TMM),HL

TRECH LD A,(ZZMZ) : OR A : JR NZ,GG
        LD HL,(TSFG) : LD H,0
        LD (TSMZ),HL

GG XOR A : LD (ZZMZ),A
        LD HL,1 : LD (MUZPL),HL ;PAUSEoff+PLAYactive

        CALL KOSHI
        CALL KPAH

        LD A,255 : LD (ESTAT),A
        OR A
        RET

KPAH LD HL,(ONEB) : LD DE,MZNM : LD BC,32 : LDIR
        LD HL,(TWOB) : LD DE,MZNM+32 : LD C,32 : LDIR
        RET

NEmUZ XOR A : LD (PAUS),A
        RET
;-------
KOSHI ;LD A,1:LD (FILI),A
;XOR A:LD (ANCI),A
        RET

ZATA LD (ZA+1),DE
        PUSH HL : LD BC,(DADE) : LD HL,LOBU : ADD HL,BC : LD BC,HL
        POP HL
ZA LD DE,0
ZAT LD A,H : CP B : JR Z,DOPC
DOpc LD A,(DE) : CP (HL) : INC HL : JP NZ,ZAT
        LD (OTN+1),HL
MZMD INC DE : LD A,(DE) : OR A : RET Z : CP (HL) : JR NZ,ZA : INC HL : JP MZMD
DOPC LD A,L : CP C : JR C,DOpc
NTY LD A,1 : OR A
        RET
;-------
TRY1A LD HL,LOBU : LD DE,VORT ;          VTX
        CALL ZATA : JP NZ,TRY2
        LD A,1 : LD (VTMD),A
        LD DE,VORT
TSPT3 LD HL,(OTN+1)
        PUSH HL
        LD BC,52 : ADD HL,BC
        CALL ZATA : LD DE,(OTN+1)
        POP HL : LD (OTN+1),HL
AYPT3 JP NZ,OTN
        EX DE,HL
        DEC HL

        PUSH HL
        CALL NP8 : CALL NP06
        LD HL,LOBU : LD DE,#F000 : LD BC,#1000
        LDIR

        LD HL,NP8 : LD (LAG+1),HL
        LD HL,#C000+24 : LD BC,VTLN
        CALL GETPL
        LD HL,NP1 : LD (LAG+1),HL

        LD HL,#F000 : LD DE,LOBU : LD BC,#1000
        LDIR
        POP HL

        EXX : LD DE,VTDL : EXX
        CALL ASS

        CALL INSTM
        LD A,1 : LD (TSMZ),A : LD (TSFG),A
        LD HL,#C005 : LD (CTOL2+1),HL

        CALL NP6
        JP OTN
ASS LD B,48
CSS PUSH BC
        CALL NP6
        LD DE,SECBU : LD BC,#0200 : LDIR
        CALL NP8
        EXX : LD HL,SECBU : LD BC,#0200 : LDIR
        EXX
        POP BC
        DJNZ CSS
        RET
;-------
TRY2 LD HL,LOBU : LD DE,TFMF ;          TFC
        CALL ZATA : JP NZ,TRY2B

        LD A,2 : LD (STA),A

        PUSH HL
        LD HL,(DADE) : LD DE,LOBU
        ADD HL,DE
        POP DE
        OR A : SBC HL,DE
        EX DE,HL
        LD A,D : CP #60 : JP NC,NEmUZ

        LD B,6
        LD A,(HL) : INC HL
        CP "0" : JP C,NEmUZ
        LD A,(HL)
        CP 50 : JR Z,FFM
        CP 60 : JP NZ,NEmUZ

FFM INC HL : INC HL : LD A,(HL) : CP #60 : JP NC,NEmUZ : DJNZ FFM

        LD A,3 : LD (STA),A
        LD A,(TSFM) : OR A : JP Z,NEmUZ
        LD (TRIG),A

        LD HL,(OTN+1) : DEC HL
        LD A,H
        CP #E0 : JP NC,NEmUZ
        CP #40 : JP C,NEmUZ
        LD DE,LOBU : LD BC,#6000 ;-FMPL
        LDIR

        LD DE,FMDL
        CALL GETMZ
        LD HL,#C000+20 : LD BC,FMLN
        CALL GETPL

; Claude - 2026-12-11 - begin
TRY2N ;MTC: TFC и FM-плеер уже в MDL1 (MTCMX)
; Claude - 2026-12-11 - end
        LD HL,FMDL+#22
        LD A,(FMDL+8)
        CP "1" : JR Z,$+5 : LD HL,FMDL+#32

        LD DE,GTPR
        LD B,32 : CALL TFDFLL
        LD B,32 : CALL TFDFLL
        LD A,5 : LD (FMMZ),A
        JP LUZZ+2

TFDFLL LD A,(HL) : OR A : JR Z,$+3 : INC HL
        LD (DE),A : INC DE
        DJNZ TFDFLL
        INC HL
        RET
;-------
TRY2B LD HL,LOBU : LD DE,ETFO ;          SAA
        CALL ZATA : JR NZ,TRY2C

ETFOk LD HL,(OTN+1)
        LD DE,0-11 : ADD HL,DE
        LD DE,LOBU : LD BC,#4000
        LDIR

        LD A,1 : LD (SAAMZ),A

        LD DE,ETDL
        CALL GETMZ

        LD HL,#C000+6 : LD BC,ETLN
        CALL GETPL2

        CALL SAAON
        JP LUZZ

TRY2C LD HL,LOBU : LD DE,ETFO2 : CALL ZATA : JR Z,ETFOk ;SAA, 2nd signature
        LD HL,LOBU+8 : LD DE,PSMFO ;       PSM
        CALL SRHMZ : JR NZ,TRY2A

        LD HL,(LOBU) : LD BC,LOBU : ADD HL,BC
        LD A,#FF : CP (HL) : JR Z,TRY2A
        LD B,63
PSMSLS INC HL : INC HL : CP (HL) : JR Z,PSMGO : DJNZ PSMSLS : JR TRY2A
PSMGO LD A,64 : SUB B : LD (PBSTP+1),A

        LD DE,PSMDL
        CALL GETMZ
        LD HL,#C000+8 : LD BC,PSMLN
        CALL GETPL2
        JP LUZZ
;-------
TRY2A LD IX,LOBU ;                  PT2 (1.91)
        LD A,(IX+#00) : CP 3 : JR C,TRY4 : CP 16 : JR NC,TRY4 ;Delay
        LD A,(IX+#01) : LD B,A : OR A : JR Z,TRY4 ;Positions
        LD HL,LOBU+131
PT2pos LD A,(HL) : INC HL : CP 32 : JR NC,TRY4 : DJNZ PT2pos
        LD A,(HL) : INC A : JR NZ,TRY4 ;#FF after the positions
        LD B,48 : LD DE,(DADE)
PT2ptr LD H,(IX+4) : LD L,(IX+3) : OR A : SBC HL,DE : JR NC,TRY4 ;pointers in the file
        INC IX : INC IX : DJNZ PT2ptr

        LD DE,PT2DL
        CALL GETMZ

        LD HL,#C000+4 : LD BC,PT2LN
        CALL GETPL

        LD HL,PT2DL+101 : LD DE,GTPR : LD C,30 ;B=0
        LDIR
LUZZ LD A,6
        LD HL,GTPR : LD (ONEB),HL
        LD HL,GTPR+32 : LD (TWOB),HL

        LD (CTOL+1),A
        JP MUZZ

TRY4 LD HL,LOBU : LD DE,PSCFO ;         PSC
        CALL SRHMZ : JR NZ,TRY5

        LD DE,PSCDL
        CALL GETMZ

        LD A,(PSCDL+8) : CP "4" : JR NC,PSC4

        LD HL,#4C : LD IX,(PSCDL+74)
        CALL AHHA
        LD HL,(PSCDL+74) : LD IX,(PSCDL+69)
        CALL AHHA

PSC4 LD HL,#C000+8 : LD BC,PSCLN
        CALL GETPL

        LD HL,PSCDL+25 : LD DE,GTPR : LD C,20 ;B=0
        LDIR
        LD C,4
        ADD HL,BC
        LD DE,GTPR+32 : LD C,20 ;B=0
        LDIR
        JP LUZZ
;-------
AHHA LD BC,HL
        LD DE,PSCDL
        ADD HL,DE
        ADD IX,DE
        EX DE,HL
        DEC IX : DEC IX
AHH LD A,(DE) : LD L,A : INC DE
        LD A,(DE) : LD H,A : DEC DE
        OR A : SBC HL,BC
        LD A,L : LD (DE),A : INC DE
        LD A,H : LD (DE),A : INC DE
        PUSH IX
        POP HL
        OR A : SBC HL,DE : JR NC,AHH
        RET
;-------
TRY5 LD HL,LOBU : LD DE,FTFO ;           FT
        CALL SRHMZ : JP NZ,TRY6
        LD HL,LOBU+51
        INC DE
        CALL SRHMZ : JP NZ,TRY6

        LD DE,FTDL
        CALL GETMZ

        LD HL,#C000+10 : LD BC,FTLN
        CALL GETPL

        LD HL,FTDL+8 : LD DE,GTPR : LD C,42 ;B=0
        LDIR
        JP LUZZ
;-------
TRY6 LD HL,LOBU+10 : LD DE,STPFO ;      STP
        CALL SRHMZ : JP NZ,TRY7a

;LD HL,(OTN+1)
;LD BC,0-11:ADD HL,BC
;LD DE,LOBU
;LD BC,#4000-STPPL:LDIR

        LD A,1 : LD (FLAG),A
SUPA LD A,(LOBU+9) : OR A : JR NZ,TBBS
        LD A,96 : LD (LOBU+9),A

TBBS LD DE,STPDL
        CALL GETMZ

        LD HL,#C000+12 : LD BC,STPLN
        CALL GETPL

        LD A,(FLAG) : DEC A : JP NZ,LUZZ
        LD HL,STPDL+38 : LD DE,GTPR : LD C,25 ;B=0
        LDIR

        JP LUZZ
;-------
TRY7a LD IX,LOBU ;                  STP without signature (1.91)
        LD A,(IX+#00) : CP 3 : JR C,TRY2S : CP 16 : JR NC,TRY2S
        LD BC,(DADE)
        LD H,(IX+8) : LD L,(IX+7) : OR A : SBC HL,BC : JR NC,TRY2S
        ADD HL,BC
        LD D,(IX+6) : LD E,(IX+5) : OR A : SBC HL,DE : JR C,TRY2S : JR Z,TRY2S
        EX DE,HL : SBC HL,BC : JR NC,TRY2S
        ADD HL,BC
        LD D,(IX+4) : LD E,(IX+3) : OR A : SBC HL,DE : JR C,TRY2S : JR Z,TRY2S
        EX DE,HL : SBC HL,BC : JR NC,TRY2S
        ADD HL,BC
        LD D,(IX+2) : LD E,(IX+1) : OR A : SBC HL,DE : JR C,TRY2S : JR Z,TRY2S
        EX DE,HL : SBC HL,BC : JR NC,TRY2S
        ADD HL,BC
        PUSH IX : POP DE : ADD HL,DE
        LD B,0 : LD C,(HL) : INC HL : ADD HL,BC : ADD HL,BC
        LD A,(HL) : INC HL
        SBC HL,DE : JR C,TRY2S
        LD D,(IX+4) : LD E,(IX+3) : SBC HL,DE : JR NZ,TRY2S
        LD A,2 : LD (FLAG),A
        JP SUPA
;-------
TRY2S LD IX,LOBU ;                  STC (1.91)
        LD A,(IX+#00) : CP #CD : JR NZ,AST
        LD A,(IX+#01) : CP #52 : JR NZ,AST
        LD A,(IX+#02) : CP #00 : JR NZ,AST
        LD DE,#06E9
        JR STwPL
STCno JP TRY7b
AST LD A,(IX+#00) : CP #21 : JR NZ,BST
        LD A,(IX+#03) : CP #C3 : JR NZ,BST
        LD A,(IX+#06) : CP #C3 : JR NZ,BST
        LD A,(IX+#0A) : CP #7E : JR NZ,BST
        LD DE,#043C
STwPL ADD IX,DE

BST LD A,(IX) : OR A : JR Z,STCno : CP 16 : JR NC,STCno ;Delay
        LD BC,(DADE)
        LD D,(IX+6) : LD E,(IX+5) : OR A : SBC HL,DE : JR C,STCno : JR Z,STCno
        EX DE,HL : SBC HL,BC : JR NC,STCno
        ADD HL,BC
        LD D,(IX+4) : LD E,(IX+3) : OR A : SBC HL,DE : JR C,STCno : JR Z,STCno
        EX DE,HL : SBC HL,BC : JR NC,STCno
        ADD HL,BC
        LD D,(IX+2) : LD E,(IX+1) : OR A : SBC HL,DE : JR C,TRY7b : JR Z,TRY7b
        EX DE,HL : SBC HL,BC : JR NC,TRY7b
        ADD HL,BC
        PUSH IX : POP DE : ADD HL,DE
        LD B,(HL) : INC B
STCpos INC HL : LD A,(HL) : CP 32 : JR NC,TRY7b : INC HL : DJNZ STCpos
        INC HL : OR A : SBC HL,DE
        LD B,(IX+4) : LD C,(IX+3) : SBC HL,BC : JR NZ,TRY7b
        EX DE,HL
        LD DE,LOBU : LD BC,#4000-STLN
        LDIR

        LD DE,STDL
        CALL GETMZ

        LD HL,#C000+2 : LD BC,STLN
        CALL GETPL

        LD HL,STDL+7 : LD DE,GTPR : LD C,18 : LDIR ;B=0
        DEC HL : LD A,(HL) : INC HL : CP "9" : JR Z,XAGON
        CP "-" : JR Z,XAGON
        JP LUZZ
XAGON LDI : LDI
        JP LUZZ
;-------
TRY7b LD IX,LOBU ;                  PT1 (1.91)
        LD A,(IX+#00) : CP 3 : JR C,TRY8 : CP 16 : JR NC,TRY8
        LD A,(IX+#01) : LD B,A : OR A : JR Z,TRY8
        LD A,(IX+3) : OR (IX+4) : JR NZ,TRY8
        LD HL,LOBU+99
PT1pos LD A,(HL) : INC HL : CP 32 : JR NC,TRY8 : DJNZ PT1pos
        LD A,(HL) : INC A : JR NZ,TRY8
        LD B,31 : LD DE,(DADE)
PT1ptr LD H,(IX+6) : LD L,(IX+5) : OR A : SBC HL,DE : JR NC,TRY8
        INC IX : INC IX : DJNZ PT1ptr

AYPT1 LD DE,PT1DL
        CALL GETMZ

        LD HL,#C000+4 : LD BC,PT1LN
        CALL GETPL2

        LD HL,PT1DL+69 : LD DE,GTPR : LD C,30 : LDIR
        JP LUZZ
;-------
TRY8 LD HL,LOBU+1 : LD DE,GTFO ;         GT
        CALL SRHMZ : JP NZ,TRY9

        LD DE,GTDL
        CALL GETMZ

        LD HL,#C000+14 : LD BC,GTLN
        CALL GETPL

        LD HL,GTDL+7 : LD DE,GTPR : LD C,32 ;B=0
        LDIR
        JP LUZZ
;-------
TRY9 LD IX,LOBU ;                  ASC (1.91)
        LD A,(IX+#00) : CP 3 : JR C,TRYA : CP #32+1 : JR NC,TRYA
        LD A,(IX+#01) : CP #64+1 : JR NC,TRYA
        LD DE,(DADE)
        LD HL,(LOBU+2) : OR A : SBC HL,DE : JR NC,TRYA
        LD HL,(LOBU+4) : OR A : SBC HL,DE : JR NC,TRYA
        LD HL,(LOBU+6) : OR A : SBC HL,DE : JR NC,TRYA
        LD A,(IX+#08) : LD B,A : OR A : JR Z,TRYA : CP #64+1 : JR NC,TRYA
        LD HL,LOBU+9
ASCpos LD A,(HL) : INC HL : CP 32 : JR NC,TRYA : DJNZ ASCpos

        LD DE,ASCDL
        CALL GETMZ

        LD HL,#C000+16 : LD BC,ASCLN
        CALL GETPL

        LD HL,ASCDL : LD BC,128
TRB LD A,B : OR C : JR Z,TRABL
        LD DE,ASCFO
        LD A,(DE)
        CPIR : JR NZ,TRABL
SRCT INC DE
        LD A,(DE) : OR A : JR Z,TRABL2
        CP (HL) : JR NZ,TRB
        INC HL
        JR SRCT
TRABL2 LD DE,GTPR : LD BC,20 : LDIR
        LD C,4 : ADD HL,BC
        LD DE,GTPR+32 : LD C,20 : LDIR
TRABL JP LUZZ
;-------
TRYA LD HL,LOBU+1 ;                FLS
        LD B,64
PY LD A,(HL) : INC HL : INC HL
        CP #60 : JR C,PYC
        DJNZ PY
PYC LD A,B : CP 64-4 : JR NC,TRYB
        LD A,(HL) : CP #60 : JR C,TRYB

        LD HL,(LOBU)
        LD DE,(LOBU+2)
        SBC HL,DE : JR C,TRYB

        LD DE,FLSDL
        CALL GETMZ

        LD HL,#C000+26 : LD BC,FLSLN
        CALL GETPL
        JP LUZZ
;-------
TRYB LD HL,LOBU : LD DE,FXFO ;          FXM
        CALL SRHMZ : JR NZ,TRYD

        INC HL
        LD A,(HL) : CP #60 : JR C,TRYD

AYFXM LD DE,FXDL
        CALL GETMZ

        LD HL,#C000+2 : LD BC,FXLN
        CALL GETPL2
        JP LUZZ
;-------
TRYD CALL NP6 ;                    SQT
        CALL SQTIDEN : JP NZ,NEmUZ

        LD HL,(DADE)
        LD DE,(LOBU) : LD (DAR+1),DE
        SBC HL,DE : JR C,NTS
        LD A,H : CP 3
AYSQT JR C,NTS

        CALL NP8
        LD HL,LOBU : LD DE,#E000 : LD BC,#2000
        PUSH HL : PUSH DE : PUSH BC
        LDIR
        CALL GSQT : CALL NP8
        POP BC : POP HL : POP DE
        LDIR
        CALL NP6

DAR LD HL,0 : LD DE,LOBU
        ADD HL,DE
        LD BC,#4000-SQLN
        LDIR

        CALL SQTIDEN : JR NZ,NTS+3
        LD HL,LOBU
        EXX : LD DE,SQDL : EXX
        CALL ASS

        LD HL,NP8 : LD (LAG+1),HL
        LD HL,#C000+18 : LD BC,SQLN
        CALL GETPL
        LD HL,NP1 : LD (LAG+1),HL

        CALL INSTM
        LD A,1 : LD (TSMZ),A : LD (TSFG),A
        LD HL,#C064 : LD (CTOL2+1),HL
        JR NTS+3

NTS CALL GSQT : CALL NP1

        LD A,#64
        JP LUZZ+2

GSQT LD DE,SQDL
        CALL GETMZ

        LD HL,#C000+18 : LD BC,SQLN
        JP GETPL

SRHMZ LD A,(DE) : OR A : RET Z
        CP (HL) : RET NZ
        INC HL : INC DE
        JR SRHMZ


GETPL2 CALL NPe : JR $+2+3
GETPL CALL STN
        LD A,(HL) : INC HL
        LD H,(HL) : LD L,A
        LD DE,LOBU
        PUSH DE : PUSH BC
        DI
        CALL #C000 ;!
        EI
LAG CALL NP1
        POP BC : POP HL
        LD DE,#C000
        LDIR
        RET

GETMZ PUSH DE : CALL NP1
        POP DE
        LD HL,LOBU : LD BC,#2000 : LDIR
        LD (DAHL),DE
        CALL NP6
        LD HL,#C000 : LD DE,LOBU : LD BC,#2000 : LDIR
        CALL NP1 : CALL NP062
        LD DE,(DAHL) : LD HL,LOBU : LD BC,#2000 : LDIR

        PUSH DE : CALL NP6
        POP DE : LD HL,#E000 : LD BC,#2000 : LDIR
        CALL NP1 : CALL NP062
        RET
;---------------------------------------
NOSQT LD A,1 : OR A
        RET
;IDENTIF
SQTIDEN LD IX,LOBU
        LD A,(IX+#00) : CP #3E : JR NZ,NOPLR
        LD A,(IX+#02) : CP #32 : JR NZ,NOPLR
        LD A,(IX+#05) : CP #32 : JR NZ,NOPLR
        LD A,(IX+#08) : CP #32 : JR NZ,NOPLR
        LD A,(IX+#0B) : CP #01 : JR NZ,NOPLR
        LD HL,LOBU+SQLN
        LD DE,LOBU
        LD BC,#4000-SQLN
        LDIR

NOPLR LD DE,(LOBU)
        LD A,D : CP #40 : JR NC,NOSQT
        OR E : JR Z,NOSQT

        LD HL,LOBU-1 : ADD HL,DE

        LD A,(HL) : CP 9 : JR NC,NOSQT
        DEC HL
        LD B,6
SQ1 LD A,(HL) : OR A : JR NZ,NOSQT
        DEC HL
        DJNZ SQ1
        LD A,(HL)
        OR A : JR Z,NOSQT
        CP #21 : JR NC,NOSQT

        XOR A
        RET
;---------------------------------------
ANFNT LD A,0 : OR A : RET NZ
        INC A : LD (ANFNT+1),A

        LD HL,FNTDECH
COD2RES EX AF,AF' : LD A,COD2PG : JP RESIDENT_CALL

DEFNT LD A,#FF : CALL MNGC_PL
        LD HL,#C800 : LD DE,#C000 : LD BC,8*20
        LDIR
        RET
;-------
ATIT LD A,(TSFG) : OR A : JR NZ,NEPL
        LD BC,(MUZPL)
        LD A,(GXMO) : OR C : JR Z,NEPL
        LD A,C : OR A : JR Z,NEPL
        LD A,B : OR A : JR NZ,NEPL

        LD HL,(TME) : INC HL : LD (TME),HL
        LD HL,(TMM) : INC HL : LD (TMM),HL

        LD C,0 : CALL TURBO
        CALL NP1 : CALL NP062
CTOL CALL PLAYM
; Claude - 2026-12-11 - begin
        LD A,(MTCMZ) : OR A : LD HL,MTCPLres : CALL NZ,COD2RES ;MTC: AY поверх FM
; Claude - 2026-12-11 - end
        LD A,(TSMZ) : OR A : JR Z,NEPL
        CP 1 : JR NZ,NEPL
        CALL NP8 : CALL NP06
        LD BC,#FFFD : LD A,#FE : OUT (C),A
CTOL2 CALL PLAYM
        LD BC,#FFFD : LD A,#FF : OUT (C),A
NEPL LD C,2 : JP TURBO
;-------
CLOCK LD HL,(TMM) : LD DE,CLOK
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

        LD IX,MNWND
        LD HL,SPR+#00 : LD DE,#0103 : LD BC,27 : CALL PRSRWx
        LD HL,SPR+#20 : LD DE,#0203 : LD BC,27 : CALL PRSRWx
        LD HL,SPR+#40 : LD DE,#0303 : LD BC,27 : CALL PRSRWx

        LD HL,SLINE : LD DE,#0401 : LD BC,40 : CALL PRSRWx
        LD HL,MODES : LD DE,#011F : LD A,(PLMD) : DEC A : CALL NZ,TXTPR

        LD HL,SN1 : LD A,(PBSTP+1) : CALL NORK
        LD HL,SN2 : LD A,(P_NU) : CALL NORK

; Claude - 2026-12-11 - begin
        LD HL,TXTNP : LD DE,#0500 ;TFC и TFD без AY из MTC: позиций нет - и строки нет
        LD A,(NOWT+1) : CP 16 : JP Z,TXTPR
        CP 3 : JR NZ,CLKP : LD A,(MTCMZ) : OR A : JP Z,TXTPR
CLKP
; Claude - 2026-12-11 - end
        LD HL,TXTSN1 : LD DE,#0500 : JP TXTPR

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
        EX DE,HL : LD BC,32-3 : ADD HL,BC
        EX DE,HL
        DEC A : JR NZ,DDF
        RET
;---------------------------------------
PBLNE LD A,(NOWT+1)
        CP 2 : JR Z,PBVT
        CP 4 : JR C,PBFCLR

PBVT LD A,(P_NU) : DEC A : CALL Z,PBCLR
        INC A
        LD H,0 : LD L,A
        ADD HL,HL : ADD HL,HL : ADD HL,HL : ADD HL,HL
        PUSH HL ;*16
        ADD HL,HL
        PUSH HL ;*32
        ADD HL,HL : ADD HL,HL : ADD HL,HL
;               *256
        POP BC : ADD HL,BC : POP BC : ADD HL,BC

PBSTP LD DE,0
        LD A,D : OR E : JR Z,PBCLR
        LD BC,0-1
        OR A : INC BC : SBC HL,DE : JP NC,$-3

; Claude - 2026-12-11 - begin
PBFIL ;BC - точек
; Claude - 2026-12-11 - end
        LD HL,304
        OR A : SBC HL,BC
        JR NC,$+5 : LD BC,304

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

PBFCLR LD HL,PBLINE
        PUSH AF
        LD B,38 : LD A,11
CFPB LD (HL),A : INC HL : DJNZ CFPB
        POP AF
        RET

PBCLR LD HL,PBLINE
        LD B,38
CLPB LD (HL),11 : INC HL : DJNZ CLPB
        RET

PBTBL DB 12,13,14,15,16,17,18

; Claude - 2026-12-11 - begin
PBCLC LD DE,(PBSTP+1) : LD BC,(NOWT) : LD A,(MTCMZ) ;сам - в резиденте (PBCLCres)
        LD HL,PBCLCres : CALL COD2RES
        LD A,E : LD (PBSTP+1),A
        RET
; Claude - 2026-12-11 - end
;---------------------------------------
PMACH
SKSTC LD HL,(MUZPL)
        LD A,L : OR A : RET Z
        LD A,H : OR A : JR NZ,NNX
        LD A,(PL0) : OR A : RET Z
        CALL NP1
        LD A,(NOWT+1)
        CP 17 : JP Z,PSM_A
        CP 16 : JP Z,TFD_A
        CP 15 : JP Z,ET_A
        CP 14 : JP Z,PT1_A
        CP 13 : JR Z,PT3_A
        CP 12 : JR Z,PT2_A
        CP 11 : JR Z,ASC_A
        CP 10 : JR Z,STC_A
        CP 9 : JR Z,STP_A
        CP 8 : JR Z,SQT_A
        CP 7 : JR Z,PSC_A
        CP 6 : JR Z,FTC_A
        CP 5 : JR Z,VTX_A
        CP 4 : JR Z,GTR_A
        CP 3 : JR Z,TFC_A
        CP 2 : JR Z,FLS_A
;CP 1:JP Z,FXM_A
NNX XOR A
        RET
BACKZ LD HL,(P_SH)
        OR A : SBC HL,DE : JR Z,BCZ
        LD HL,0 : LD (TME),HL
        LD HL,P_NU : INC (HL)

        LD A,(HL) : CALL PBLNE

BCZ LD A,(TME+1) : CP 5 : JR C,NNX
NXM LD A,1 : OR A
        RET

PT3_A LD HL,(#C98B) : JR LAA
PT2_A LD HL,(#C2AB) : JR LAA
SQT_A LD HL,(#C08B+#34) : JR LAA
PSC_A LD HL,(#C0B6) : JR LAA
FTC_A LD HL,(#C0DA) : JR LAA
VTX_A LD HL,(#C00B)
LAA CALL PKZ : JR C,NXM
LAZ JR BACKZ

ASC_A LD HL,(#C17C)
Laa CALL PKz : JR C,NXM : JR LAZ

STC_A LD HL,(#C0A0) : JR Laa
STP_A LD HL,(#C675) : INC L : JR Laa
TFC_A LD A,(#C008) : OR A : JR NZ,NXM
; Claude - 2026-12-11 - begin
        JR TFCAX
; Claude - 2026-12-11 - end
TFD_A LD A,(EOM) : OR A : JR Z,NXM : JR NNX
FLS_A LD HL,(#C299) : JR Laa
GTR_A LD HL,(#C23C+1) : INC L : JR Laa
PSM_A LD HL,(#C19E+1) : JR Laa
;FXM_A HL,(#C109),DE,(P_SH)
;(P_SH),HL
;A,(#C009):OR A:JP NZ,NXM
;JP BACKZ
PT1_A LD HL,(#C318+6) : JR Laa
ET_A LD HL,(#C462) : JR LAA
;-------
PKz LD H,0
PKZ LD DE,(P_SH) : LD (P_SH),HL
        OR A : SBC HL,DE
        RET
; Claude - 2026-12-11 - begin
TFCAX LD DE,(TMM) : LD HL,TFCPBres : CALL COD2RES : CALL PBFIL ;полоса - по времени
        LD A,(MTCMZ) : OR A : JP Z,NNX
        CALL NP8 : LD HL,(#C00B) : CALL PKZ : JP Z,NNX ;MTC: позиция - по AY1,
        LD HL,(P_SH) : LD DE,VTDL+200 : OR A : SBC HL,DE ;и по её петле, если
        LD A,L : LD (P_NU),A ;AY1 короче TFC (#C00B - текущая в списке позиций)
        LD HL,0 : LD (TME),HL : JP NNX
; Claude - 2026-12-11 - end
P_SH DW 0
P_NU DW 0
P_CH NOP

ADiH DW 0

BLIH NOP ;0-STOP,1-ALL,2-ONE
;---------------------------------------
PRM_PL EX AF,AF' : LD A,83 : JP WLD

MNGC_PL EX AF,AF' : XOR A : JP WLD
PRWOW LD A,1 : JP WLD
RRESB LD A,2 : JP WLD
; Андрей Карпов (andykarpov) - 2026-12-10 - begin
PRSRWx JP PRSRWw ;patched by DECODEx
PRIATx JP PRIATw
PRSRWw LD A,3 : JP WLD
PRIATw EX AF,AF' : LD A,4 : JP WLD
CURSORw LD A,6 : JP WLD
MNGCVPLw EX AF,AF' : LD A,65 : JP WLD
TMRKDFLw LD A,54 : JP WLD
; Андрей Карпов (andykarpov) - 2026-12-10 - end
GADRW LD A,5 : JP WLD
;CURSOR  LD A,6:JP WLD
;CURSER  LD A,7:JP WLD
TXTPR LD A,11 : JP WLD
MEZZ EX AF,AF' : LD A,12 : JP WLD
PB_PL LD A,82 : JP WLD

GEDPL LD A,15 : JP WLD
TURBO LD B,#00 : LD A,14 : JP WLD
NORK EX AF,AF' : LD A,10 : JP WLD
KBSCN EX AF,AF' : LD A,42 : JP WLD
LOAD512 LD A,48 : JP WLD
TMRKDFL LD IX,(DAIX) : JP TMRKDFLw ;Andrey Karpov 2026-12-10: was JP 0
TMRKDFLx EQU $-2
FENTRY LD A,59 : JP WLD
GFILE LD A,62 : JP WLD
;-------
SPKE LD A,16 : JP WLD
UPPP LD A,17 : JP WLD
DWWW LD A,18 : JP WLD
ENKE LD A,22 : JP WLD
ESC LD A,23 : JP WLD
F1KE LD A,29 : JP WLD
F2KE LD A,30 : JP WLD
F3KE LD A,31 : JP WLD
F4KE LD A,32 : JP WLD
;-------
NPe LD A,2 : EX AF,AF' : XOR A : JP WLD
STN LD A,1 : EX AF,AF' : XOR A : JP WLD

NP6 LD A,0 : EX AF,AF' : LD A,65 : JP WLD ;BUFFER (#C000)
NP06 LD A,3 : EX AF,AF' : LD A,80 : JP WLD ;BUFFER2 (#0000)
NP62 LD A,4 : EX AF,AF' : LD A,65 : JP WLD ;BUFFER3 (#C000)
NP062 LD A,4 : EX AF,AF' : LD A,80 : JP WLD ;BUFFER3 (#0000)
NP1 LD A,1 : EX AF,AF' : LD A,65 : JP WLD ;MDL1 (#C000)
NP8 LD A,2 : EX AF,AF' : LD A,65 : JP WLD ;MDL2 (#C000)

NPG LD A,PLHDRS : JP MNGCVPLw ;PLHDRS (Andrey Karpov 2026-12-10: was RETX)
MNGCVPLx2 EQU $-2
NPX ADD A,PLHDRS+1 : CALL MNGCVPLw
MNGCVPLx EQU $-2
RETX RET
;-------
WAIT PUSH BC : LD B,0 : DJNZ $
        POP BC
        RET

TFMDET XOR A : LD (DETKA),A
        LD BC,#FFFD : LD A,%11111000 : OUT (C),A : CALL WAIT
        XOR A : OUT (C),A : CALL WAIT
        LD B,#BF : OUT (C),B : CALL WAIT
        LD B,#FF : IN F,(C) : LD A,1 : JP P,FM_EN
        XOR A
FM_EN LD (TSFM),A
;-------
SAAON CALL SAAOFF
        LD BC,#FFFD : LD A,#F6 : OUT (C),A
        RET
SAAOFF LD BC,#00FF
        XOR A : LD E,A
BAROQUE INC B : OUT (C),A
        DEC B : OUT (C),E
        INC A : CP 32 : JR C,BAROQUE
        RET

; Claude - 2026-12-11 - begin
AYOFF LD HL,AYOFFres : JP COD2RES ;сам - в резиденте (здесь место - под Mode у MTC)
; Claude - 2026-12-11 - end
;---------------------------------------
;Wild Player plugin
;---------------------------------------
MODE25 DB MDXzero,MDY25,MDXzero,ANY25,HLPX25,HLPY25
        DB PLX,PLY25,MDX,MDY25,ANX,ANY25,HLPX25,HLPY25
MODE30 DB MDXzero,MDY,MDXzero,ANY,HLPX,HLPY
        DB PLX,PLY,MDX,MDY,ANX,ANY,HLPX,HLPY
MODE36 DB MDXZ36,MDY36,MDXZ36,ANY36,HLPX36,HLPY36
        DB PLX36,PLY36,MDX36,MDY36,ANX36,ANY36,HLPX36,HLPY36
;-------
MNWND DB 4+16+128,0
        DB MDX,MDY ;    X,Y
        DB MDW,MDH ;    W,H
        DB MDC ;        PAPER+INK
        DB 0
        DW #0000 ;      BUFFER
        DB 3,6 ;        LINES

        DW MNTXT
        DW 0
        DW 0

MNTXT DB #E,#9,"Wild Player Plugin v1.",0+((vWPb)>>8&255),0+((vWPb)&255),0
;---------------------------------------
PLWND DB 5+16+128,CURmsk
        DB PLX,PLY ;    X,Y
        DB PLW,PLH ;    W,H
        DB MDC ;        PAPER+INK
        DB 0
        DW #0000 ;      BUFFER
        DB 0,0 ;        LINES

        DB 1 ;     +11  curNOW
        DB PLH-2 ; +12  curMAX
        DB CURclr ;     curCOLOR
        DB MDC ;        UNDcur

        DW PLTXT
        DW 0
        DW 0

        DW 0 ;+22       GLOBAL Y
        DB 0 ;+24       PRINTflg

PLNUM DB "           "
PLTXT DB #9," Play List:"
        DB 0
;---------------------------------------
PTI DB #21,#94 : DW PLIH ;PSM
        DB #C3,#0E : DW PLIG ;TFD
        DB #21,#B3 : DW PLIF ;SAA
        DB #21,#C6 : DW PLIE ;PT1
        DB #21,#E1 : DW PLI1 ;PT3
        DB #21,#0C : DW PLI2 ;PT2
        DB #18,#0A : DW PLI4 ;ASC
        DB #21,#3C : DW PLI5 ;STC
        DB #21,#68 : DW PLI6 ;STP
        DB #3E,#08 : DW PLI7 ;SQT
        DB #21,#AB : DW PLI8 ;PSC
        DB #21,#05 : DW PLI9 ;FTC
        DB #21,#6E : DW PLI3 ;VTX
        DB #21,#9A : DW PLIA ;GTR
        DB #21,#3D : DW PLIB ;TFC
        DB #21,#E6 : DW PLIC ;FLS
        DB #C3,#09 : DW PLID ;FXM
PTIX DW PLIX
NOWT DW 0
;-------
PLI1 DB "Pro Tracker v3.x       ",0
PLI2 DB "Pro Tracker 2          ",0
PLI3 DB "Vortex Tracker II      ",0
PLI4 DB "ASC Sound Master       ",0
PLI5 DB "Sound Tracker          ",0
PLI6 DB "Sound Tracker Pro      ",0
PLI7 DB "SQ Tracker             ",0
PLI8 DB "Pro Sound Creator v1.0x",0
PLI9 DB "Fast Tracker v1.0x     ",0
PLIA DB "Global Tracker         ",0
PLIB DB "TFM Compiler v1.x      ",0
PLIC DB "FLASH Tracker          ",0
PLID DB "Fuxoft AY Language     ",0
PLIE DB "Pro Tracker 1          ",0
PLIF DB "E-Tracker              ",0
PLIG DB "TFM unpacked           ",0
PLIH DB "Pro Sound Maker        ",0
PLIX DB 32,0
;-------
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
;-------
PTFO DB "ProTracker 3.",0
VORT DB "Vortex Tracker II 1.",0
TFMF DB "TFMcom1.",0
ETFO DB "ETracker (C) BY ESI",0
ETFO2 DB "ETracker(C) BY ESI",0
PSMFO DB "psm1",0
STPFO DB "KSA SOFTWARE COMPILATION OF"
        DB 0
PSCFO DB "PSC V1.0",0
FTFO DB "Module: ",0
        DB "Fast Tracker v1.",0
ASCFO DB "ASM COMPILATION OF ",0
GTFO DB "GTR",0
FXFO DB "FXSM",0

AYLH DB "ZX Spectrum Sound Chip "
        DB "Emulator Play List File "
        DB "v1.",0
;---------------------------------------
MODES DB " F2",5,5,#FE : DW MLOOP : DB 13
        DB " F3",5,5,#FE : DW MSTEP : DB 13
        DB " F4",5,5,#FE : DW MSTOP
        NOP

MLOOP DB "   ",0
Mloop DB #0,3,2
        DB "ALL"
        DB "ONE"

MSTEP DB "       ",0
Mstep DB #0,7,3
        DB "FORWARD"
        DB "BCKWARD"
        DB "SHUFFLE"

MSTOP DB "    ",0
Mstop DB #0,4,2
        DB "PLAY"
        DB "STOP"
;-------
PLT0 DB 2," Editor:"
        DB 7,7
PL0 DB "                          "
        DB 0
PLT1 DB 2,"   Mode:"
        DB 7,7,#FE : DW PL1
        DB " track",0
; Claude - 2026-12-11 - begin
PL1 DB "   ",0,0,0 ;до 5 букв (AY+FM)
; Claude - 2026-12-11 - end

CLOK DB 0,0,0

SLINE DB 9
PBLINE DS 38,32
        DB 10
CLK DB "00:00.00"

MZNM DS 32
MZN2 DS 32
GTPR DS 64

TXT1 DB 1,"   Name:",0
TXT2 DB 1," Author:",0

TXTSN1 DB #E,"Position: ","#"
SN2 DB "00  Length: ","#"
SN1 DB "00",0
; Claude - 2026-12-11 - begin
TXTNP DB #E : DS SN1+2-TXTSN1-1," " : DB 0 ;пробелы на месте строки TXTSN1
; Claude - 2026-12-11 - end

TME DS 2
TMM DS 2

SSTAT NOP
ESTAT NOP
DETKA DB 1

P_ST NOP

TSFM NOP
TRIG NOP

GXMO NOP
STA NOP
FMMZ NOP ;FM Modes
SAAMZ NOP
TSMZ NOP ;TS Mode
TSFG NOP
ZZMZ NOP
VTMD NOP

FLAG NOP

PLMD NOP ;Play List Flag
HPMD NOP ;Help Window Flag

MUZPL NOP
PAUS NOP
ONEB DS 2
TWOB DS 2

DAHL DS 2
DADE DS 4 ;Andrey Karpov 2026-12-11: was DS 2 (DE:HL)
DAIX DS 2

EXTNUM NOP

ANWNDxy DS 2 ;-Coordinates buffer 4 resident
HLPWNDxy DS 2 ;/

PLcount DS 2 ;Entrys in PL
PLAYcur DS 2 ;Play cursor
; Claude - 2026-12-11 - begin
MTCMZ NOP ;MTC: AY-дорожек поверх FM (1-2), 0 - нет
MTCE DS 2 ;MTC: конец блоков
MTCF NOP ;MTC: в дорожке ещё не было DATA (MTCF..MTCX чистит MTCGO)
MTCL DS 12 ;MTC: TFC, AY1, AY2 - длина, адрес
MTCK NOP ;MTC: AY1 - PT3 с TS внутри: его байт 98 - 32
MTCX NOP ;MTC: есть AY не PT3/VT
MTCFO DB "MTC1",0
; Claude - 2026-12-11 - end

TFDFO DB "TFMD",0
HRFO DB "hr2",0
;-------
DEHR21 INCBIN "DEHR21.COD"
TESTnm DB "test.pt3",0
;-------
LINENIN DB #E : DS 16,#C4 : DB 0
;-------
SPR DS 32*3
END
        DISPLAY "#",END,"<=#",FNAME
; Claude - 2026-12-11 - begin
        ASSERT END <= FNAME
; Claude - 2026-12-11 - end
;---------------------------------------
        ENT : ORG PLAYER1
        INCBIN "PLAYERZ7.COD"
        ORG PLAYER2
        INCBIN "PLAYERS9.COD"
;---------------------------------------
        ORG COD2 : DISP #8000 ;Residential area
STARTCOD2
;TEMP variables:
TSMZres NOP
FMMZres NOP
SAAMZres NOP

;WC calls used from resident:
MNGC_PLres EX AF,AF' : XOR A : JP WLD
PRWOWres LD A,1 : JP WLD
RRESBres LD A,2 : JP WLD
PRSRWres LD A,3 : JP WLD
TXTPRres LD A,11 : JP WLD
MEZZres EX AF,AF' : LD A,12 : JP WLD
SPKEres LD A,16 : JP WLD
ENKEres LD A,22 : JP WLD
ESCres LD A,23 : JP WLD

;Functions used from main:
HLPWNDprwow LD (HLPWND+2),DE
        LD IX,HLPWND : JP PRWOWres
HLPWNDrresb LD IX,HLPWND : JP RRESBres
;-----------
ANWNDprwow LD (ANWND+2),DE
        LD IX,ANWND : JP PRWOWres
ANWNDrresb LD IX,ANWND : JP RRESBres
ANALYZEanpr EX AF,AF' : LD (TSMZres),A : LD (FMMZres),BC
; Claude - 2026-12-11 - begin
        LD A,E : LD (MTCMZres),A ;MTC: AY-дорожек поверх FM (0 - нет)
; Claude - 2026-12-11 - end
        CALL ANALYZE : CALL ANPR
        RET
;-----------
; Claude - 2026-12-11 - begin
; AYOFF KOSHI, перенесён из основной части как есть (SAAOFF - своя копия).
AYOFFres CALL SAAOFFres

        LD BC,#FFFD : LD A,#FE : OUT (C),A
        PUSH BC : CALL AYFFres
        POP BC
        LD A,#FF : OUT (C),A

AYFFres XOR A
        LD BC,#FFFD : LD D,8 : OUT (C),D
        LD E,B
        LD B,#BF : OUT (C),A
        LD B,E : INC D : OUT (C),D
        LD B,#BF : OUT (C),A
        LD B,E : INC D : OUT (C),D
        LD B,#BF : OUT (C),A
;Noize:
        LD A,%00111111
        LD B,E : LD D,7 : OUT (C),D
        LD B,#BF : OUT (C),A
        RET
SAAOFFres LD BC,#00FF
        XOR A : LD E,A
SAAOFF1 INC B : OUT (C),A
        DEC B : OUT (C),E
        INC A : CP 32 : JR C,SAAOFF1
        RET
; Claude - 2026-12-11 - end
;-----------
RND_INIres LD A,R : OR 128 : LD (SEEDrnd),A : RET
RND_GENres ;i:BC - MAX value
;            o:BC - RND(0-MAX)

        CALL RND
        OR A
RNDmod SBC HL,BC : JR NC,RNDmod : ADD HL,BC ;1.91: 16 bit
        LD BC,HL
        RET
;-----------
LOAD_TSTres LD HL,TESTcod : LD DE,#C000 : LD BC,TESTend-TESTcod
        PUSH DE : PUSH BC : LDIR
        POP BC : POP HL
        LD DE,LOBU
        RET
;-----------
WARNINGres ;i:C - error message
;            o:B - 0 - exit to commander
;                  1 - go to next track anyway (time out/ENTER)

        PUSH BC : LD IX,ERRWND : CALL PRWOWres
        POP BC
        LD A,C : LD HL,ERRORS : LD DE,#0101 : CALL MEZZres
        CALL WARNINGwTO
        PUSH BC : CALL RRESBres
        POP BC
        RET
;-----------
LOADINGprwow PUSH DE : LD IX,LOADWND : CALL PRWOWres
        POP HL
        LD DE,#0101
        LD BC,SECBU+1 : OR A : SBC HL,BC : RET C
        LD BC,LOADW-2 : SBC HL,BC : JR NC,LOADINGmaxPR
        LD A,L : NEG : SRL A : INC A : LD E,A : ADD HL,BC : LD BC,HL
LOADINGmaxPR LD HL,SECBU+1 : JP PRSRWres
LOADINGrresb LD IX,LOADWND : JP RRESBres

;---------------------------------------
;FONT DECRUNCH
;---------------------------------------
FNTDECH
;Pitch:
        LD A,#FF : CALL MNGC_PLres
        LD HL,#C000 : LD DE,#C800 : LD BC,8*20
        LDIR
        LD HL,#C000 : LD DE,#C001 : LD BC,8*20-1
        LD (HL),L
        LDIR

        LD HL,#C000+8+7 : LD DE,8
        LD C,%01111110
        LD A,1
AFN PUSH HL : LD B,A : LD (HL),C : DEC HL : DJNZ $-2
        POP HL : ADD HL,DE
        INC A : CP 9 : JR C,AFN
;Noize:
        LD HL,#C000+8*NZ0CHAR : LD DE,%0000000011111111
        LD B,6
NOIZEE LD (HL),%11111111 : INC L
        LD A,B : SUB 6 : JR Z,NZ1
        LD C,A : XOR A : SUB C
        LD C,B : LD B,A
        LD (HL),E : INC L : DJNZ $-2
        LD B,C
NZ1 LD C,B
        LD (HL),D : INC L : DJNZ $-2
        LD B,C
        LD (HL),%11111111 : INC HL
        DEC B : JR NZ,NOIZEE
;Progressbar:
        LD HL,PBRMK : LD DE,#C000+8*9 : LD BC,8*3 : LDIR
        LD HL,DE : LD BC,0-8 : ADD HL,BC
        LD BC,8*8 : LDIR

        LD A,%10000000
        LD B,8 : LD HL,#C000+8*12+3 : LD DE,8-1
BUR LD C,A : OR (HL) : LD (HL),A : INC L
        LD A,C : OR (HL) : LD (HL),A
        LD A,C
        ADD HL,DE
        SCF : RRA
        DJNZ BUR
        RET

;---------------------------------------
;AY/YM Analizer
;---------------------------------------
ANPR LD IX,ANWND
        LD HL,VZL1 : LD DE,#0101 : LD BC,40 : CALL PRSRWres
        LD HL,VZL2 : LD DE,#0201 : LD BC,40 : CALL PRSRWres
        LD HL,VZL3 : LD DE,#0301 : LD BC,40 : JP PRSRWres
;-------
FRQSRL
;Noize
        LD HL,VZL3+4
        LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L : LD A,(HL) : CP NZ0CHAR : JR Z,$+3 : DEC (HL) : INC L
;Pitch
        LD HL,VZL1 : LD DE,VZL2 : LD B,40
JAJA LD A,(HL) : OR A : JR Z,AJA : DEC (HL)
A_A INC L : INC E : DJNZ JAJA
        RET
AJA LD A,(DE) : SUB 1 : JR C,A_A : LD (DE),A
        JP A_A
;-------
NOIZE LD BC,#FFFD
        LD A,7 : OUT (C),A : IN A,(C) : AND %00111000 : XOR %00111000 : RET Z ;no noise
        LD A,6 : OUT (C),A : IN A,(C) : AND %00011111
; Claude - 2026-12-11 - begin
NOIZV ;MTC (MTCLY): A - период шума из копии регистров
; Claude - 2026-12-11 - end
        LD HL,VZL3+4 : LD D,0 : LD E,A : ADD HL,DE
        LD (HL),NZHCHAR
        RET
;-------
ANALYZE CALL FRQSRL

        LD BC,(FMMZres)
        LD A,B : OR A : RET NZ
; Claude - 2026-12-11 - begin
        LD A,C : OR A : JP NZ,MTCAN ;FM (в MTC - и AY поверх него)
; Claude - 2026-12-11 - end
        LD A,(TSMZres) : OR A : JR Z,LYZA
        LD BC,#FFFD : LD A,#FE : OUT (C),A : CALL LYZA
        LD BC,#FFFD : LD A,#FF : OUT (C),A

LYZA CALL NOIZE

        LD DE,#108 : CALL CHANL
        LD DE,#309 : CALL CHANL
        LD DE,#50A : JP CHANL
;-------
KED DS 3
;-------
FMman LD A,15 : LD BC,(KED) : CALL KEDY
        LD A,15 : LD BC,(KED) : LD HL,40-1 : OR A : SBC HL,BC : LD BC,HL : CALL KEDY

        LD A,(KED+2) : OR A : JR NZ,KEDdec
        LD HL,KED : INC (HL) : LD A,(HL) : CP 40 : RET C
        LD (HL),40-1 : LD (KED+2),A
        RET
KEDdec LD HL,KED : LD A,(HL) : OR A : JR Z,$+4 : DEC (HL) : RET : LD (KED+2),A : RET
;-------
CHANL LD BC,#FFFD
        OUT (C),D ;REG Sel (Pitch Hi)
        IN A,(C) : AND %00001111 : LD H,A
        DEC D : OUT (C),D ;REG Sel (Pitch Lo)
        IN A,(C) : LD L,A
        OUT (C),E ;REG Sel (Volume)
        IN A,(C) : AND %00001111
        LD BC,HL

; Claude - 2026-12-11 - begin
CHANV ;MTC (MTCCH): A - громкость, BC - период из копии регистров
; Claude - 2026-12-11 - end
        EX AF,AF'
        LD HL,ANALYZR : LD A,40
PYZDEK LD E,(HL) : INC L
        LD D,(HL) : INC L
        EX DE,HL : SBC HL,BC
        EX DE,HL : DEC A : JP C,PYZDEK
        LD B,0 : LD C,A
        EX AF,AF'

KEDY LD HL,VZL1 : ADD HL,BC : LD C,40
        CP 9 : JR C,TYN
        SUB 8 : LD (HL),A : LD A,8
TyN ADD HL,BC : LD (HL),A : RET
TYN LD (HL),0 : JR TyN

;---------------------------------------
;RND generator
;---------------------------------------
SEEDrnd EQU RND+1
RND LD HL,#FFFF : ADD HL,HL : SBC A,A : AND #EB
        XOR L : LD L,A : LD A,C : XOR H : LD H,A

        AND %10101010 : ADD A,L : LD L,A : LD (SEEDrnd),HL
        RET

;---------------------------------------
;Module Error Time-OUT
;---------------------------------------
WARNINGwTO LD BC,TimeOut : LD (TIME_OUT+1),BC
Wait EI : HALT
        CALL TIME_OUT : LD B,1 : RET NC
        CALL ESCres : LD B,0 : RET NZ
        CALL ENKEres : LD B,1 : RET NZ
        CALL SPKEres : LD B,1 : RET NZ
        JR Wait

TIME_OUT LD BC,0 : DEC BC : LD (TIME_OUT+1),BC
        LD A,B : OR C : RET Z
        LD HL,BC : LD DE,Frames
        XOR A
        LD A,"0"
SUB SBC HL,DE : INC A : JR NC,SUB
        DEC A : LD (WAITSEC),A
        LD HL,WAITING : LD DE,#0201 : CALL TXTPRres
        SCF
        RET

;---------------------------------------
;Progress BAR chars:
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
;---------------------------------------
ANWND DB 4+16+128,0
        DB ANX,ANY ;    X,Y
        DB ANW,ANH ;    W,H
        DB MDC ;        PAPER+INK
        DB 0
        DW #0000 ;      BUFFER
        DB 0,0 ;        LINES

        DW ANTXT
        DW 0
        DW 0

ANTXT DB #0B,1,#9,"F1 - Help  M - Pause  SPACE - Next track",0
;---------------------------------------
HLPWND DB 4+16,0
        DB HLPX,HLPY ;  X,Y
        DB HLPW,HLPH ;  W,H
        DB HLPC ;       PAPER+INK
        DB 0
        DW #0000 ;      BUFFER
        DB 0,0 ;        LINES

        DW HLPTOP
        DW HLPBOT
        DW HLPTXT

HLPTOP DB #E,#9,"Help",0
HLPBOT DB #B,1,#9,"F1 - Hide this Window",0
HLPTXT DB #E,"SPACE - play next file",13
        DB #E,"ENTER - play file under cursor (play list mode)",13
        DB #E,"UP/DOWN - select file (play list mode)",13
        DB #E,"F2/F3/F4 - REPEAT type/ORDER mode/PLAYstop (play list mode)"
        DB 0
;---------------------------------------
ERRWND DB 4+16,0
        DB 255,255 ;    X,Y
        DB ERRW,ERRH ;  W,H
        DB ERRC ;       PAPER+INK
        DB 0
        DW #0000 ;      BUFFER
        DB 0,0 ;        LINES

        DW ERRTOP
        DW ERRBOT
        DW 0

ERRTOP DB #E,#9,"Warning!",0
ERRTXT ;Error message
;WAITING
ERRBOT DB #9,"Press ENTER to continue or ESC - to exit",0

ERRORS DB #E,"0",0,0 ;0
        DB #E,"Unknown module!!!",0,0 ;1
        DB #E,"TFC invalid!!!",0,0 ;2
        DB #E,"TSFM detect failed!!!",0,0 ;3

WAITING DB #E,"Starting next file in "
WAITSEC DB "9"," seconds",0
;---------------------------------------
LOADWND DB 4+16,0
        DB 255,255 ;    X,Y
        DB LOADW,LOADH ;W,H
        DB LOADC ;      PAPER+INK
        DB 0
        DW #0000 ;      BUFFER
        DB 0,0 ;        LINES

        DW LOADTOP
        DW 0
        DW 0

LOADTOP DB #E,#9,"Loading:",0
;---------------------------------------
        DS 256-(($)&255) ;ANALYZR+VZL1+VZL2+VZL3 alignment
ANALYZR DW 12,15,18,21,25,30,35,42,50,59
        DW 71,84,100,119,141,168,200,238,283,336
        DW 400,476,565,672,800,951,1131,1345,1599,1902
        DW 2262,2539,2690,2850,3019,3199,3389,3590,3803
        DW 65535 ;40
;-------
VZL1 DS 40,8 ;- AY/YM Analisator
VZL2 DS 40,8 ;/
VZL3 DS 40,NZ0CHAR ;Noize
;---------------------------------------
; Claude - 2026-12-11 - begin
; MTC: AY-дорожки на SSG обоих YM2203 поверх FM. Чип выбирается с включённым
; FM (#F9 - первый, #F8 - второй, как у FM-плеера): #FF/#FE его бы выключили.
; VT-плеер слота только считает регистры (его вывод закрыт RET в MTCVT); они
; выводятся здесь с ожиданием готовности YM2203, как у FM-плеера, а их копия
; остаётся индикатору (MTCAN).
;i: A' - AY-дорожек (1-2)
MTCPLres EX AF,AF' : LD (MTCN),A : PUSH AF
        LD A,2 : LD E,#F9 : LD HL,MTCR1 : CALL MTCSG ;AY1: MDL2
        POP AF : DEC A : RET Z
        LD A,63 : LD E,#F8 : LD HL,MTCR2 ;AY2: видеостраница 63
MTCSG PUSH HL : PUSH DE : EX AF,AF' : LD A,65 : CALL WLD : POP DE
        LD BC,#FFFD : OUT (C),E
        CALL PLAYM
        POP DE : LD HL,VTREGS : LD BC,14 : LDIR ;копия - индикатору
        LD HL,VTREGS : LD DE,#FFBF : LD BC,#FFFD : XOR A
MTCOUT CP 13 : JR NZ,$+5 : BIT 7,(HL) : RET NZ ;R13 - только новая форма
        LD B,D : IN F,(C) : JP M,$-2 : OUT (C),A
        IN F,(C) : JP M,$-2 : LD B,E : OUTI
        INC A : CP 14 : JR C,MTCOUT
        RET

; MTC: PT3 с TS внутри (PT 3.7) - вторую его половину играет VT-плеер AY2
; (видеостраница 63 на #C000, модуль в ней - копия): позиции e там заменяются
; на K-e, K = 3*b-3, b - байт 98 модуля: так вторую половину берёт UniPT3.
;i: C = b-32 (0 - не нужно)
MTCTSres INC C : DEC C : RET Z
        LD A,C : ADD A,A : ADD A,C : ADD A,93 : LD C,A
        LD HL,VTDL+201
MTCT1 LD A,(HL) : INC A : RET Z
        LD A,C : SUB (HL) : LD (HL),A : INC HL : JR MTCT1

; Индикатор FM (C - FMMZ). TFC с перехватом вывода (FMSETres) - столбики его
; каналов (FMBARS); TFD и TFC без перехвата - заставка (FMman), но в смешанном
; MTC вместо неё ничего. В смешанном MTC поверх - AY-дорожки, как в TS-режиме
; (второй чип, затем первый), по копиям их регистров из MTCSG: у YM2203 регистры
; читаются только в режиме чтения регистров, а FM-плеер держит режим статуса.
; Кадр без вывода (пауза) - столбики гаснут.
MTCAN LD A,(FMHK) : OR A : JR Z,MTCA0
        LD A,C : CP 5 : JR NZ,MTCA0
        CALL FMBARS : JR MTCA1
MTCA0 LD A,(MTCMZres) : OR A : JP Z,FMman
MTCA1 LD A,(MTCMZres) : OR A : RET Z ;не MTC
        LD B,A ;B - AY-дорожек
        LD HL,MTCN : LD C,(HL) : LD (HL),0
        INC C : DEC C : RET Z ;пауза: AY в этом кадре не выводился
        DEC B : LD IX,MTCR2 : CALL NZ,MTCLY
        LD IX,MTCR1
;i: IX - копия R0-R13 дорожки (как LYZA по чипу)
MTCLY LD A,(IX+7) : AND %00111000 : XOR %00111000 : JR Z,MTCL0 ;шума нет
        LD A,(IX+6) : AND %00011111 : CALL NOIZV
MTCL0 LD C,(IX+0) : LD A,(IX+1) : LD E,(IX+8) : CALL MTCCH
        LD C,(IX+2) : LD A,(IX+3) : LD E,(IX+9) : CALL MTCCH
        LD C,(IX+4) : LD A,(IX+5) : LD E,(IX+10)
MTCCH AND %00001111 : LD B,A : LD A,E : AND %00001111 : JP CHANV

MTCMZres NOP ;AY-дорожек поверх FM (MTCMZ основной части), 0 - не MTC
MTCN NOP ;AY-дорожек, выведенных в этом кадре (MTCPLres), 0 - не выводились
MTCR2 DS 14 ;регистры AY2 кадра
MTCR1 DS 14 ;регистры AY1 кадра

; Столбики FM: каналы TFC по состоянию из перехвата (FMST в MDL1). Нажата
; клавиша - столбик высотой 15-TL/4 (TL - самого громкого из выходных
; операторов алгоритма; шаг TL 0,75 дБ, громкости AY - около 3 дБ) на месте
; частоты: высота тона fnum*2^block/4 по FMTHR - той же шкале, что ANALYZR у
; AY (FM 3,5 МГц, AY 1,75 МГц). Кадр, в котором плеер не играл, - не рисуются.
FMBARS LD A,1 : EX AF,AF' : LD A,65 : CALL WLD ;MDL1
        LD HL,FMFR : LD A,(HL) : LD (HL),0 : OR A : RET Z
        LD IX,FMST : LD HL,FMFQ : LD B,6
FMB1 PUSH BC : PUSH HL
        LD A,(IX+0) : OR A : JR Z,FMB9 ;клавиша отпущена
        LD A,(IX+1) : AND 7 : LD E,A : LD D,0 : LD HL,FMCAR : ADD HL,DE : LD C,(HL)
        LD E,127 : PUSH IX : POP HL : INC HL : INC HL : LD B,4
FMB2 RR C : JR NC,FMB3 : LD A,(HL) : AND 127 : CP E : JR NC,FMB3 : LD E,A
FMB3 INC HL : DJNZ FMB2
        LD A,E : RRCA : RRCA : AND #1F : LD E,A : LD A,15 : SUB E : JR C,FMB9 : JR Z,FMB9
        EX AF,AF' ;A' - высота столбика
        POP HL : PUSH HL
        LD E,(HL) : INC HL : LD D,(HL) : INC HL : LD A,(DE) : LD C,A ;fnum, младшие
        LD E,(HL) : INC HL : LD D,(HL) : LD A,(DE) : LD B,A ;block*8+fnum, старшие
        AND 7 : LD H,A : LD L,C
        LD A,B : RRCA : RRCA : RRCA : AND 7 : SUB 2 : JR Z,FMB6 : JR C,FMB5
        LD B,A
FMB4 ADD HL,HL : DJNZ FMB4 : JR FMB6
FMB5 SRL H : RR L : INC A : JR NZ,FMB5
FMB6 EX DE,HL ;DE - высота тона
        LD HL,FMTHR : LD B,40
FMB7 LD A,E : SUB (HL) : INC HL : LD A,D : SBC A,(HL) : INC HL : JR NC,FMB8
        DJNZ FMB7
FMB8 DEC B : LD C,B : LD B,0 ;BC - место
        EX AF,AF' : CALL KEDY
FMB9 POP HL : LD DE,4 : ADD HL,DE : POP BC
        LD DE,8 : ADD IX,DE
        DEC B : JP NZ,FMB1
        RET
FMCAR DB 8,8,8,8,#C,#E,#E,#F ;выходные операторы алгоритма: бит 0-3 - S1,S3,S2,S4
FMFQ DW #C16C,#C176,#C271,#C27B,#C372,#C37C ;частота каналов в плеере (младший,
        DW #C473,#C47D,#C573,#C57D,#C674,#C67E ;старший байт)
FMTHR DW 65535,65535,65535,65535,65535,65535,65535,56173,47185,39988 ;2359296/ANALYZR
        DW 33229,28086,23592,19826,16732,14043,11796,9913,8336,7021
        DW 5898,4956,4175,3510,2949,2480,2086,1754,1475,1240
        DW 1043,929,877,827,781,737,696,657,620,0

; Зовётся из MUZZ после INSTM с каждым треком. TFC: длина для полосы (TFCLEN)
; и перехват вывода FM-плеера (код - на место его запуска #C009-#C0F0, после
; INSTM он не нужен; плеер с каждым треком грузится заново). Плеер сверяется
; по месту правок; не тот - ни того, ни другого.
;i: A' - FMMZ, MDL1 на #C000 (и для TFC за #FFFF - BUFFER3 на #0000)
FMSETres PUSH IX : PUSH BC : PUSH DE : CALL FMSET0 : POP DE : POP BC : POP IX
        RET
FMSET0 LD HL,0 : LD (PBTOT),HL : LD (PBLAST),HL : LD (PBACC),HL : LD (PBPIX),HL
        XOR A : LD (FMHK),A
        EX AF,AF' : CP 5 : RET NZ ;не TFC
        LD HL,FMCHK
FMS1 LD E,(HL) : INC HL : LD D,(HL) : INC HL : LD A,D : OR E : JR Z,FMS3
        LD B,(HL) : INC HL
FMS2 LD A,(DE) : CP (HL) : RET NZ : INC DE : INC HL : DJNZ FMS2
        JR FMS1
FMS3 CALL TFCLEN : LD (PBTOT),HL
        LD HL,FMHKS : LD DE,#C009 : LD BC,FMHKE-#C009 : LDIR
        LD HL,FMPLAY : LD (PLAYM+1),HL
        LD A,#C3 : LD (#C11F),A : LD HL,FMP : LD (#C120),HL
        LD HL,FMSITE : LD B,6
FMS4 LD E,(HL) : INC HL : LD D,(HL) : INC HL
        LD A,#CD : LD (DE),A : INC DE : LD A,FMK&255 : LD (DE),A : INC DE : LD A,FMK/256 : LD (DE),A
        DJNZ FMS4
        LD A,1 : LD (FMHK),A
        RET
FMCHK DW PLAYM : DB 3,#C3,#F1,#C0 ;JP #C0F1
        DW #C11F : DB 3,#42,#ED,#70 ;пары рег/знач: LD B,D:IN F,(C)
        DW #C223 : DB 3,#42,#3E,#28 ;нажатие нотой: LD B,D:LD A,#28
        DW #C324 : DB 3,#42,#3E,#28
        DW #C425 : DB 3,#42,#3E,#28
        DW #C525 : DB 3,#42,#3E,#28
        DW #C626 : DB 3,#42,#3E,#28
        DW #C727 : DB 3,#42,#3E,#28
        DW #C0D9 : DB 12,#B0,#C1,#B0,#C2,#B1,#C3,#B2,#C4,#B2,#C5,#B3,#C6 ;указатели каналов (#C1B0 - TFCLEN)
        DW 0
FMSITE DW #C223,#C324,#C425,#C525,#C626,#C727
FMHK NOP ;не 0 - перехват стоит

; Длина TFC в кадрах 50 Гц: первый канал проходится без вывода, как его
; читает FM-плеер, до метки конца #7F (#C008 ставит только обработчик первого
; канала, и по ней WPLAYER берёт следующий трек). 0 - не ясно (нет конца,
; дольше 65000 кадров или каша в данных).
;o: HL
TFCLEN LD DE,(#C1B0) : CALL TLCH : LD A,H : OR L : RET Z ;начало первого канала
        LD A,(#C746) : CP 60 : RET NZ ;частота модуля
        PUSH HL : LD DE,6 : LD BC,0 ;60 Гц: на 6 кадров плеера - 5 вызовов
TL5 OR A : SBC HL,DE : JR C,TL6 : INC BC : JR TL5
TL6 POP HL : OR A : SBC HL,BC
        RET
;i: DE - начало канала; o: HL - кадров до конца, 0 - не ясно
TLCH LD HL,0 : LD (TLF),HL : XOR A : LD (TLREP),A
        LD H,#80 : LD (TLCMD),HL ;не больше 32768 команд (каша в данных)
TLFR LD HL,(TLF) : INC HL : LD (TLF),HL
        LD A,H : CP #FE : JR NC,TLBAD
        LD A,16 : LD (TLBUD),A
        LD HL,TLREP : LD A,(HL) : OR A : JR Z,TLF1 ;повтор: счёт - кадрами
        DEC (HL) : JR NZ,TLF1 : LD DE,(TLRET)
TLF1 EX DE,HL : CALL TLRUN : EX DE,HL
        JR C,TLEND
        CPL : LD C,A : LD B,0 : LD HL,(TLF) : ADD HL,BC : LD (TLF),HL ;пропуск #FF-A
        JR TLFR
TLEND LD HL,(TLF) : LD A,H : CP #FE : RET C
TLBAD LD HL,0
        RET
;Команды одного кадра (как #C1BF плеера). i: HL; o: HL - дальше, A - счётчик
;пропуска (#FF - нет), CF - метка конца (или каша)
TLRUN LD A,#FF : LD (TLSKP),A
TLR0 LD A,(TLBUD) : DEC A : LD (TLBUD),A : JR Z,TLABT
        PUSH HL : LD HL,(TLCMD) : DEC HL : LD (TLCMD),HL : LD A,H : OR L : POP HL : JR Z,TLABT
        LD A,(HL) : INC HL
        CP #7E : JR Z,TLR0 ;начало петли
        CP #7F : SCF : RET Z ;конец
        CP #BF : JR C,TLNRM
        JR Z,TLSUB
        CP #E0 : JR C,TLC0
        INC A : JR Z,TLSUBS ;#FF
        DEC A : LD (TLSKP),A : JR TLRT ;пропуск кадров
TLC0 CP #D0 : JR NZ,TLRT ;сдвиг частоты
        LD A,(HL) : INC HL : LD (TLREP),A ;повтор: кадров, BE смещение
        LD B,(HL) : INC HL : LD C,(HL) : INC HL : LD (TLRET),HL : ADD HL,BC : JR TLR0
TLNRM RRA : JR NC,$+4 : INC HL : INC HL ;частота
        AND #1F : ADD A,A : LD C,A : LD B,0 : ADD HL,BC ;пары рег/знач
TLRT LD A,(TLSKP) : OR A
        RET
TLSUB LD B,(HL) : INC HL : LD C,(HL) : INC HL : JR TLSB1 ;кадр по BE смещению
TLSUBS LD B,#FF : LD C,(HL) : INC HL ;кадр по короткому смещению назад
TLSB1 PUSH HL : ADD HL,BC : CALL TLRUN : POP HL
        RET
TLABT LD HL,#FFFF : LD (TLF),HL : SCF
        RET
TLCMD DW 0
TLF DW 0
TLRET DW 0
TLREP NOP
TLBUD NOP
TLSKP NOP

; Полоса TFC по времени: TMM*304/длина, без деления - накоплением по кадрам.
;i: DE - TMM; o: BC - точек (0 - длина не ясна)
TFCPBres LD HL,(PBTOT) : LD A,H : OR L : JR Z,TFPB9
TFPB1 LD HL,(PBLAST) : OR A : SBC HL,DE : JR NC,TFPB8
        ADD HL,DE : INC HL : LD (PBLAST),HL
        LD HL,(PBACC) : LD BC,304 : ADD HL,BC : LD BC,(PBTOT)
TFPB2 OR A : SBC HL,BC : JR C,TFPB3
        PUSH HL : LD HL,(PBPIX) : INC HL : LD (PBPIX),HL : POP HL : JR TFPB2
TFPB3 ADD HL,BC : LD (PBACC),HL
        JR TFPB1
TFPB8 LD BC,(PBPIX)
        RET
TFPB9 LD B,H : LD C,L
        RET
PBTOT DW 0 ;длина TFC в вызовах плеера (кадрах 50 Гц)
PBLAST DW 0
PBACC DW 0
PBPIX DW 0

; PBCLC KOSHI (длина в позициях для полосы), перенесён из основной части.
; Длина - в E. У TFC и TFD длины в позициях нет - 0 (раньше оставалась от
; прошлого трека); в смешанном MTC - длина AY1 (VT-плеер и модуль - в MDL2).
;i: A' - MTCMZ, B - NOWT+1, E - длина сейчас; o: E
PBCLCres EX AF,AF' : OR A : JR Z,PBCL0
        LD A,2 : CALL PBCLpg : LD A,(VTDL+101) : PUSH AF
        LD A,1 : CALL PBCLpg : POP AF : LD E,A
        RET
PBCLpg EX AF,AF' : LD A,65 : JP WLD
PBCL0 PUSH BC : PUSH DE : LD A,1 : CALL PBCLpg : POP DE : POP BC
        LD A,B
; Claude - 2026-12-11 - end
;CP 17:JR Z,PSMPB
        CP 15 : JP Z,ET
        CP 14 : JP Z,PT1
        CP 13 : JP Z,PB11
        CP 12 : JP Z,PB10
        CP 11 : JP Z,PB9
        CP 10 : JR Z,PB8
        CP 9 : JR Z,PB7
        CP 8 : JR Z,PB6
        CP 7 : JR Z,PB5
        CP 6 : JR Z,PB4
        CP 5 : JR Z,PB3
        CP 4 : JR Z,GTR
        CP 2 : JR Z,FLS
; Claude - 2026-12-11 - begin
        CP 3 : JR Z,PB0 : CP 16 : RET NZ ;TFC, TFD
PB0 XOR A : JR PB
; Claude - 2026-12-11 - end
;-------
FLS LD HL,(FLSDL) : LD DE,1 : INC HL
        XOR A
        JR H0H-2

PB3 LD A,(VTDL+101)
        JR PB

PB4 LD HL,FTDL+212
        LD DE,2
        JR H00

PB5 LD HL,(PSCDL+71)
        LD DE,PSCDL+1 : ADD HL,DE

        LD DE,8
H00 LD A,#FF
        LD B,0
H0H CP (HL) : JR Z,OH0
        ADD HL,DE
        DJNZ H0H
OH0 XOR A
        SUB B
        JR PB

PB6 LD HL,(SQDL+8) : LD DE,6
        LD B,0
HoH LD A,(HL) : INC HL
        OR (HL)
        JR Z,$+5 : ADD HL,DE : DJNZ HoH
        XOR A
        SUB B
        DEC A
        ADD A,A : ADD A,A
        JR PB

PB7 LD IX,STPDL : LD E,0
        JR PB78
PB8 LD IX,STDL : LD E,1
PB78 LD C,(IX+1)
        LD B,(IX+2)
        ADD IX,BC
        LD A,(IX) : ADD A,E
        JR PB

PB9 LD A,(ASCDL+8) : DEC A
        JR PB

GTR LD A,(GTDL+293)
        JR PB

PB10 LD A,(PT2DL+1)
        JR PB

PB11 LD A,(MMODUL+101)
; Claude - 2026-12-11 - begin
PB LD E,A
; Claude - 2026-12-11 - end
        RET

PT1 LD A,(PT1DL+1) : JR PB

ET LD HL,(ETDL+0) : LD DE,ETDL : ADD HL,DE
        LD BC,#00FF
HEH LD A,(HL) : CP C : JR Z,OHE
        INC HL : CP #60 : JR NC,HEH
        DJNZ HEH
OHE XOR A
        SUB B
        JR PB

; Claude - 2026-12-11 - begin
; Перехват вывода FM-плеера TFC для индикатора (ставит FMSETres в MDL1 на
; место кода запуска плеера). В порты - то же, что у плеера; по пути
; запоминаются клавиши каналов (#28 и нажатие нотой), TL (#40-#4F) и
; алгоритм (#B0-#B2), и что в этом кадре плеер играл (FMFR).
        ENT
FMHKS EQU $-COD2+#8000
        DISP #C009
FMFR NOP ;не 0 - плеер в этом кадре играл
FMCNT NOP
FMCB NOP
FMST ;каналы по 8 байт: клавиша (не 0 - нажата), алгоритм, TL S1,S3,S2,S4;
        DUP 6 ;сначала - как их оставляет INSTM (все TL - #7F)
        DB 0,0,127,127,127,127,0,0
        EDUP
FMPLAY LD A,#FF : LD (FMFR),A : JP #C0F1 ;PLAYM
;нажатие нотой (CALL вместо LD B,D:LD A,#28): канал - по старшему байту
;возврата, #C2-#C7 - каналы 1-6
FMK POP HL : PUSH HL
        LD A,H : SUB #C2 : ADD A,A : ADD A,A : ADD A,A : ADD A,FMST&255
        LD L,A : LD H,FMST/256 : LD (HL),#F0
        LD B,D : LD A,#28
        RET
;пары рег/знач (JP вместо #C11F): A - пар, HL - они; чип - по возврату
FMP LD (FMCNT),A
        POP BC : PUSH BC : LD A,B : CP #C5 : LD A,FMST&255 : JR C,$+4 : LD A,FMST+24&255
        LD (FMCB),A
FMPQ LD A,(HL) : CP #28 : JR Z,FMP28
        CP #40 : JR C,FMPO : CP #50 : JR C,FMPTL
        CP #B0 : JR C,FMPO : CP #B3 : JR NC,FMPO
        AND 3 : CALL FMPC : INC C : JR FMPV ;алгоритм
FMPTL LD B,A : AND 3 : CP 3 : JR Z,FMPO
        CALL FMPC : LD A,B : RRCA : RRCA : AND 3 : INC A : INC A : ADD A,C : LD C,A
FMPV INC HL : LD A,(HL) : DEC HL
FMPS LD B,FMST/256 : LD (BC),A
FMPO LD C,#FD : LD B,D
        IN F,(C) : JP M,$-2 : OUTI
        IN F,(C) : JP M,$-2 : LD B,E : OUTI
        LD A,(FMCNT) : DEC A : LD (FMCNT),A : JR NZ,FMPQ
        RET
FMP28 INC HL : LD A,(HL) : DEC HL : LD B,A : AND 3 : CP 3 : JR Z,FMPO
        CALL FMPC : LD A,B : AND #F0 : JR FMPS
FMPC ADD A,A : ADD A,A : ADD A,A : PUSH HL : LD HL,FMCB : ADD A,(HL) : POP HL : LD C,A
        RET
FMHKE
        ASSERT FMHKE <= #C0F1
        ENT
        DISP #8000+$-COD2
; Claude - 2026-12-11 - end
;---------------------------------------
TESTcod INCBIN "test.pt3.cdb"
TESTend
;---------------------------------------
ENDCOD2
;---------------------------------------
STLN EQU 1084
PT2LN EQU 2459
PT3LN EQU #BE1
PSCLN EQU 2987
FTLN EQU 3077
STPLN EQU 1896
GTLN EQU 1690
ASCLN EQU 1458
SQLN EQU 1348 ;1296
FMLN EQU #73D ;43
VTLN EQU #651
FLSLN EQU #5E6
FXLN EQU #511
PT1LN EQU #6C6
ETLN EQU 1203
TFDLN EQU #200
PSMLN EQU #494
;-------
MMODUL EQU #C000+PT3PL
PT2DL EQU #C000+PT2PL
STPDL EQU #C000+STPLN
STDL EQU #C000+STLN
PSCDL EQU #C000+PSCLN
FTDL EQU #C000+FTLN
GTDL EQU #C000+GTLN
ASCDL EQU #C000+ASCLN
SQDL EQU #C000+SQLN
FMDL EQU #C000+FMLN
VTDL EQU #C000+VTPL
; Claude - 2026-12-11 - begin
VTROUT EQU #C5AB ;VT-плеер: вывод регистров (LD DE,#FFBF:LD BC,#FFFD:LD HL,VTREGS),
;                в него идут и с XOR A в #C5AA, и по JP #C5AB
VTREGS EQU #C6AE ;его регистры AY 0-13
; Claude - 2026-12-11 - end
FLSDL EQU #C000+FLSLN
FXDL EQU #C000+FXLN
PT1DL EQU #C000+PT1LN
ETDL EQU #C000+ETLN
TFDDL EQU #C000+TFDLN
PSMDL EQU #C000+PSMLN
;---------------------------------------
        ENT
; Андрей Карпов (andykarpov) - 2026-12-10 - begin
        SAVEBIN "WPLAYER.WMF",HEADER,COD2+COD2LN
; Андрей Карпов (andykarpov) - 2026-12-10 - end

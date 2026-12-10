;Wild Player plugin
;(C) KOSHI/MGN 2024
;---------------------------------------
; Андрей Карпов (andykarpov) - 2026-12-10 - begin
; Исходник WPLAYER 1.81 KOSHI (zx-evo 2da5fc8, plugins/wild_player), переведённый
; в синтаксис sjasmplus (karabas-wc tools/koshi2sjasm.py); собирается побайтно
; в поставляемый WPLAYER.WMF 1.81. Блоки кода лежат в файле по адресам ORG,
; поэтому образ собирается в 64K устройства и записывается SAVEBIN (сборка из
; каталога Build).
        DEVICE NOSLOT64K
; Андрей Карпов (andykarpov) - 2026-12-10 - end
        ORG #6000
;-------
WLD EQU #6006 ; Plugin System Call Point
TMN EQU #6009 ; Timer
HEI EQU #600E ; Height (25,30,36)

PLHDRS EQU 5 ; Play List Headers
;-------
        DS 16
        DB "WildCommanderMDL" ;    Header
        DB #0F ;                  Version
        DB 0 ;                       Type
        DB 3 ; Pages
        DB 0 ; Page to #8000

        DB 0,16 ; CODE
        DB 1,32 ; PLAYERS1
        DB 2,9 ;  PLAYERS2
        DB 0,0 : DB 0,0 : DB 0,0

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

        DB "P_M" ;23
        DB "P_C"
        DB "P_S"
        DB "P_A"
        DB "P_P"
        DB "P_F"
        DB "TFD" ;29

        DB "AYL" ;30
        DB "M3U" ;31
        DB 0 ;    end token

        DW #0000,#000F ;                        Max File Size
        DB "Wild Player Plug-in v1.81       " ; Plugin Name
        DB #04 ;                                Type
        DS 6
        DB "Play by Wild Player     "
;---------------------------------------
        ORG #6200 : DISP #8000
;-------
;Text screen modes:
HEIMIN EQU 25
HEIMID EQU 30
HEIMAX EQU 36

;Main Window
MDXzero EQU 19 ;       X without PlayList (txt mode 80)
MDXZ36 EQU 24 ;       X without PL (txt mode 90)
MDX EQU 4 ;        X mode 80
MDX36 EQU 9 ;        X mode 90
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
PLX EQU MDX+MDW
PLX36 EQU MDX36+MDW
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
SECBU EQU #9E00
LOBU EQU #A000
;---------------------------------------
WP333 EX AF,AF' : LD (EXTNUM),A
        LD (DAIX),IX
        LD (DADE),HL ;      file size [DE,HL]
        LD (FILEINF+1),BC ; file name string
        XOR A
        LD (WINDZ+1),A ;    window printed flag
        INC A
        LD (ESTAT),A ;      exit state flag (1 - unknown file)

        CALL INITZ ;     reset loop and step modes
        LD A,(EXTNUM) : CP 30 : JR C,NOPL

;AYL/M3U:
        XOR A
        LD (ESTAT),A
        CALL EXGENPL
        CALL GEDPL
;play list mode:
PLSTART CALL NEED
        JP ENTR ;load firs music in PL, then going to main cycle
;-------
YEMR ;Marked Files -> Play List
        CALL MGENPL
        LD HL,(FILEINF+1) : LD (HL),0
        JR PLSTART

;not AYL/m3u:
NOPL LD HL,0 : CALL TMRKDFL : JR NZ,YEMR
;no marked files:
NOMR ;CALL UGENPL
        LD A,1 : LD (PLMD),A ; PLMD off

NEW CALL NP6 : CALL NP06
        CALL GEDPL
        LD B,16+32 : LD HL,LOBU : CALL LOAD512
        LD B,32 : CALL LOAD512

        LD A,(DETKA) : OR A : CALL NZ,TFMDET

        CALL ZAPUMZ
        CALL NEED

        LD A,(MUZPL) : OR A : JR NZ,MAIN
        LD A,(Mloop) : OR A : JP Z,NXTMZ

;main loop:
MAIN EI : HALT : CALL ATIT

        CALL PMACH : JP NZ,NXTMZ
        CALL CLOCK : CALL ANALYZE : CALL ANPR
        CALL LMD : CALL Z,PLSHOW

        LD IX,PLWND
        CALL LMD : JR NZ,WOPL
        CALL CURSOR
        CALL UPPP : CALL NZ,CRUP
        CALL DWWW : CALL NZ,CRDN

WOPL CALL F1KE : CALL NZ,HLPSHOW
        CALL F2KE : CALL NZ,MODLOOP
        CALL F3KE : CALL NZ,MODSTEP

        CALL ENKE : JP NZ,ENTR
        CALL SPKE : JR NZ,NXTMZ

        LD A,1 : CALL KBSCN
        CP "m" : CALL Z,PAUSE_MUSIC

        CALL ESC : JR Z,MAIN

        XOR A : LD (ESTAT),A

EXI3 EI : HALT
        CALL DEFNT
        LD IX,HLPWND : CALL HMD : CALL NZ,RRESB
        LD IX,PLWND : CALL LMD : CALL Z,RRESB
        LD IX,ANWND : CALL RRESB

        CALL AYOFF
        LD IX,MNWND : CALL RRESB

        LD A,(ESTAT) : CP 2 : RET C
        CALL LMD : LD A,2 : RET NZ
        XOR A
        RET
;-------
PAUSE_MUSIC LD A,1
        LD HL,PAUS : XOR (HL) : LD (HL),A
        JP AYOFF
;-------
LMD LD A,(PLMD) : OR A : RET
HMD LD A,(HPMD) : OR A : RET
;-------
NXTMZ LD A,(Mloop)
        CP 2 : JR Z,ENTR ; ONE
        CP 1 : JR Z,STOP ; STOP

        CALL LMD : JR NZ,ENTR

        LD IX,PLWND
        LD L,(IX+22) : LD H,(IX+23)
        LD C,(IX+12)
        PUSH HL : PUSH BC : CALL CRDN
        POP BC : POP HL
        LD A,(IX+22) : CP L : JR NZ,ENTR
        LD A,(IX+23) : CP H : JR NZ,ENTR
        LD A,(IX+12) : CP C : JR NZ,ENTR
        CALL CURSER
        CALL PLINT
        LD A,(MUZPL) : OR A : JP Z,MAIN

ENTR CALL AYOFF
        CALL LMD : JP NZ,EXI3
        CALL GWZ : JP C,EXI3
        LD DE,SECBU
        PUSH DE : XOR A : LD (DE),A : INC DE
        LD BC,#FF0E : CALL Ldr
        XOR A : LD (DE),A
        POP HL
        CALL FENTRY : JP Z,EXI3
;LD A,D:OR E:JR NZ,EXI3
        LD (DADE),HL
        CALL GFILE
        JP NEW

STOP LD HL,#0100 : LD (MUZPL),HL
        CALL AYOFF
        JP MAIN
;-------
CRUP LD IX,PLWND
        LD A,(IX+12) : CP 1 : JR Z,SRLUP
        CALL CURSER : DEC (IX+12)
        JP CURSOR
SRLUP LD L,(IX+22) : LD H,(IX+23)
        LD A,L : OR H : RET Z
        DEC HL
GLOB LD (IX+22),L : LD (IX+23),H
        LD (IX+24),1
        RET

CRDN LD IX,PLWND
        LD A,(IX+12)
        CP (IX+13) : JR NC,SRLDN
        CALL CURSER : INC (IX+12)
        JP CURSOR
SRLDN INC (IX+12) : CALL GWZ
        DEC (IX+12) : RET C

        LD L,(IX+22) : LD H,(IX+23) : INC HL
        JR GLOB

MODLOOP LD HL,Mloop : LD DE,MLOOP : JP TTT
MODSTEP LD HL,Mstep : LD DE,MSTEP : JP TTT
;---------------------------------------
INITZ XOR A
        LD (PLMD),A
        LD (HPMD),A
        LD (ANFNT+1),A

        LD A,(Mloop) : INC A : RET NZ
        CALL MODLOOP
        JP MODSTEP
;---------------------------------------
HLPSHOW LD IX,HLPWND
        CALL HMD : JR Z,HLPshow
        XOR A : LD (HPMD),A : JP RRESB
HLPshow LD A,1 : LD (HPMD),A : JP PRWOW
;---------------------------------------
PLSHOW LD IX,PLWND : LD A,(IX+24) : OR A : RET Z
        DEC (IX+24)

        LD HL,#0101 : LD (PLHL),HL
        XOR A : LD (LDR+1),A

        LD L,(IX+22) : LD H,(IX+23)
        LD B,(IX+5) : DEC B : LD (IX+13),B
LSH PUSH HL : PUSH BC : CALL PRLIN
        POP BC : POP HL : INC HL : DJNZ LSH
        RET

PRLIN CALL GWE
        CALL LDR : JR NC,LuR
        LD A,32 : LD (DE),A : INC E : DJNZ $-2

LuR LD BC,PLW-2
        LD HL,(PLHL) : LD DE,HL
        INC H : LD (PLHL),HL
        LD HL,SECBU : JP PRSRW

LDR LD A,0
        LD B,PLW-2 : LD DE,SECBU
        OR A : SCF : RET NZ

        LD DE,LOBU
        LD BC,#FF0E : CALL Ldr : EX DE,HL

        XOR A : LD (HL),A : LD (LOBU-1),A

        LD BC,#5C+(128)*256
        CALL MJ20 : INC HL

        LD DE,SECBU : LD BC,14+(PLW-2)*256
MYJ LD A,(HL) : CP C : RET C
        LD (DE),A : INC HL : INC E : DJNZ MYJ
        XOR A
        RET

Ldr LD A,(HL) : CP C : RET C
        LD (DE),A : INC HL : INC DE : LD A,H : OR A : JR Z,LdR

        LD A,(HL) : CP C : RET C
        LD (DE),A : INC HL : INC DE : LD A,H : OR A : JR Z,LdR
LD8 DJNZ Ldr

        XOR A
        RET

LdR LD A,(PLPG) : INC A
        LD (PLPG),A : CALL NPX
        LD HL,#C000
        JR LD8

GWE LD A,(LDR+1) : OR A : RET NZ

        PUSH HL : CALL NPG
        POP HL

        LD DE,#C000
        ADD HL,HL : ADD HL,HL
        ADD HL,DE

        LD C,(HL) : INC L
        LD E,(HL) : INC L
        LD D,(HL)
        EX DE,HL
        LD A,H : CP #C0 : JR NC,GWe

        LD A,1 : LD (LDR+1),A
        LD A,(PLHL+1) : DEC A
        LD (IX+13),A
        RET

GWe LD A,C : LD (PLPG),A
        JP NPX

GWZ LD IX,PLWND
        CALL NPG
        LD L,(IX+22) : LD H,(IX+23)
        LD D,0 : LD E,(IX+12) : DEC E
        ADD HL,DE

        LD DE,#C000
        ADD HL,HL : ADD HL,HL
        ADD HL,DE

        LD C,(HL) : INC L
        LD E,(HL) : INC L
        LD D,(HL) : EX DE,HL
        LD A,H : CP #C0 : RET C

        LD A,C : LD (PLPG),A
        CALL NPX
        XOR A
        RET

PLINT XOR A
        LD (IX+22),A
        LD (IX+23),A
        INC A
        LD (IX+12),A
        LD (IX+24),A
        RET
;---------------------------------------
MGENPL CALL PLINI
        LD HL,0 : LD (X+1),HL : CALL X
        JR PLEND

X LD HL,0
        INC HL : LD A,H : CP 8 : RET NC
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
        LD (HL),A : INC HL
        LD (HL),A : INC HL
        LD (HL),A : INC HL
        RET
;-------
GENLN PUSH HL
        CALL NPG
        LD DE,(PLGE)
        LD HL,PLPG : LD BC,4 : LDIR
        LD (PLGE),DE
        POP HL : JR SNDLN

SNDL LD A,13 : LD (DE),A : INC DE

        LD A,D
        OR A : LD A,(PLPG) : JR NZ,NDL
        LD DE,#C000 : INC A
NDL LD (PLPG),A
        LD (PLHL),DE
        RET

SNDLN LD A,(PLPG) : CALL NPX
        LD DE,(PLHL)
DLN LD A,(HL) : CP 14 : JR C,SNDL
        LD (DE),A : INC HL : INC DE
        LD A,D : OR A : JR NZ,DLN

        LD A,(PLPG) : INC A
        LD (PLPG),A : CALL NPX
        LD DE,#C000
        JR DLN
;-------
PLPG NOP ;- !
PLHL DS 3 ;/

PLGE DS 2
;---------------------------------------
EXGENPL CALL PLINI
        LD HL,LOBU : LD B,8 : CALL LOAD512
        LD HL,LOBU : LD DE,AYLH
        CALL SRHMZ : LD DE,LOBU : JR NZ,M3

        LD B,0 : CALL MJ35
        LD A,(HL) : CP 10 : JR NZ,$+3 : INC HL
        EX DE,HL

M3 EX DE,HL : CALL CABOOM
        JP PLEND

CABOOM XOR A : LD (LOBU-1),A

        LD DE,(PLGE)
OEE LD A,H : CP 0+((LOBU)>>8&255)+#08 : JR NC,TL
Oee LD A,(HL)
        CP "<" : JR Z,TWKL
        CP "#" : JR Z,TWKLM
OEe CALL MJ30 : JR NZ,NEE

        LD A,(HL)
        CP #0A : JR NZ,$+3 : INC HL
        LD A,(HL) : OR A : JR NZ,OEE

NEE RET
;-------
MJ20 DEC HL : LD A,(HL)
        OR A : RET Z
        CP C : RET Z
        CP #0A : RET Z
        CP #0D : RET Z
        DJNZ MJ20
        OR A
        RET

MJ30 CALL GENLN : INC HL : XOR A : RET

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
TTT LD A,(HL)
        PUSH HL : INC HL
        LD C,(HL) : INC HL
        LD B,(HL) : INC HL
        INC A : CP B : JR C,$+3 : XOR A
        LD B,0
        PUSH AF
        OR A : JR Z,UUU
        ADD HL,BC : DEC A : JR NZ,$-2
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
        LD A,(HL) : LD (ANWND+2),A : INC HL
        LD A,(HL) : LD (ANWND+3),A : INC HL
        LD A,(HL) : LD (HLPWND+2),A : INC HL
        LD A,(HL) : LD (HLPWND+3),A

COMWIN LD IX,MNWND : CALL PRWOW
FILEINF LD HL,0
        LD DE,MDW-2 : ADD HL,DE : LD (HL),0 : OR A : SBC HL,DE
        LD DE,#0701 : CALL TXTPR

        LD HL,LINENIN : LD DE,#0600 : CALL TXTPR

        LD IX,ANWND : CALL PRWOW
        LD IX,PLWND : CALL LMD : CALL Z,PLPRWOW
        JP PLINT

PLPRWOW CALL PRWOW
        LD HL,PLUNDIE : LD D,(IX+5) : LD E,1 : LD BC,PLW-2 : CALL PRSRW
        LD A,%00001111 : JP PRIAT

MNINF LD IX,MNWND
        LD HL,TXT1 : LD DE,#0C01 : CALL TXTPR
        LD HL,TXT2 : LD DE,#0D01 : CALL TXTPR

        LD HL,MZNM : LD DE,#0C09 : LD BC,32 : CALL PRSRW
        LD HL,MZN2 : LD DE,#0D09 : LD BC,32 : JP PRSRW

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
        RET
SAA LD HL,"AS" : LD (PL1),HL : LD A,H
        JR A3J
;---------------------------------------
ZAPUMZ LD HL,#0100 : LD (MUZPL),HL
        CALL AYOFF

        LD HL,PLAYM : LD (CTOL+1),HL
        LD HL,GTPR : LD B,64 : LD A,32 : LD (HL),A : INC HL : DJNZ $-2
        XOR A : LD (FMMZ),A : LD (SAAMZ),A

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
TRY0 LD HL,LOBU : LD DE,HRFO ;          HRUST
        CALL SRHMZ : JR NZ,TRY1
        LD A,(HL) : AND %01111111
        CP "1" : JR NZ,TRY1
        LD HL,(LOBU+4) : LD A,H
        CP #50 : JP NC,NEmUZ
        LD (DADE),HL

        LD HL,LOBU : LD DE,HL : CALL DEHR21

TRY1 LD HL,LOBU : LD DE,PTFO ;          PT3
        LD A,1 : LD (STA),A
        CALL ZATA : JP NZ,TRY1A
        XOR A : LD (VTMD),A

        LD DE,PTFO
        JP TSPT3

OTN LD HL,0
        DEC HL
        LD DE,LOBU : LD BC,#6000
        LDIR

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
;LD A,1,(P_ST),A
MUzz LD HL,0 : LD (TMM),HL

TRECH LD A,(ZZMZ) : OR A : JR NZ,GG
        LD HL,(TSFG) : LD H,0
        LD (TSMZ),HL

GG XOR A : LD (ZZMZ),A
        LD HL,1 : LD (MUZPL),HL

        CALL KOSHI
        CALL KPAH

        LD A,255 : LD (ESTAT),A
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
        PUSH HL
        LD BC,(DADE)
        LD HL,LOBU : ADD HL,BC
        LD BC,HL
        POP HL
ZA LD DE,PTFO
ZAT LD A,H : CP B : JR Z,DOPC : JR NC,NTY
DOpc LD A,(DE)
        CP (HL) : INC HL : JP NZ,ZAT
        LD (OTN+1),HL
MZMD INC DE
        LD A,(DE) : OR A : RET Z
        CP (HL) : JR NZ,ZA
        INC HL
        JP MZMD
DOPC LD A,L : CP C : JR C,DOpc
NTY LD A,1 : OR A
        RET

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

TRY2B LD HL,LOBU : LD DE,ETFO ;          SAA
        CALL ZATA : JR NZ,TRY2C

        LD HL,(OTN+1) : DEC HL
        LD DE,0-10 : ADD HL,DE
        LD DE,LOBU : LD BC,#4000
        LDIR

        LD A,1 : LD (SAAMZ),A

        LD DE,ETDL
        CALL GETMZ

        LD HL,#C000+6 : LD BC,ETLN
        CALL GETPL2

        CALL SAAON
        JP LUZZ

TRY2C LD HL,LOBU+8 : LD DE,PSMFO ;       PSM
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

TRY2A LD IX,LOBU ;                  STC
        LD A,(IX+#00) : CP #CD : JR NZ,AST
        LD A,(IX+#01) : CP #52 : JR NZ,AST
        LD A,(IX+#02) : CP #00 : JR NZ,AST
        LD DE,#06E9
        JR STwPL
AST LD A,(IX+#00) : CP #21 : JR NZ,BST
        LD A,(IX+#03) : CP #C3 : JR NZ,BST
        LD A,(IX+#06) : CP #C3 : JR NZ,BST
        LD A,(IX+#0A) : CP #7E : JR NZ,BST
        LD DE,#043C
STwPL ADD IX,DE

BST LD A,(IX)
        OR A : JP Z,TRY3
        CP 24 : JP NC,TRY3

        LD A,(IX+6) : CP #28 : JP NC,TRY3
        LD A,(IX+4) : CP #20 : JP NC,TRY3
        LD A,(IX+2) : CP #10 : JP NC,TRY3

        PUSH IX
        POP HL
        LD DE,7 : ADD HL,DE
        LD B,18
SFT LD A,(HL)
        CP #18 : INC HL : JR C,MRK
        CP #20 : JP C,TRY3
        CP #7B : JP NC,TRY3
MRK DJNZ SFT

        PUSH IX
        POP HL
        LD E,27 : ADD HL,DE
        LD A,(HL)
        OR A : JP Z,TRY3
        CP #12 : JP NC,TRY3

KSA CALL DETPT2 : JR Z,TRY3

        PUSH IX
        POP HL
        LD DE,LOBU : LD BC,#4000-STLN
        LDIR

        LD DE,STDL
        CALL GETMZ

        LD HL,#C000+2 : LD BC,STLN
        CALL GETPL

        LD HL,STDL+7 : LD DE,GTPR : LD C,18 ;B=0
        LDIR
        JP LUZZ

DETPT2 LD A,(LOBU+131) : INC A : JR Z,NET2
        LD HL,(LOBU+3) : LD A,H : OR L : JR NZ,NET2

        LD HL,LOBU+3 : LD B,32
ESAMP LD A,(HL)
        INC HL : OR (HL) : JR NZ,DAA2
        INC HL
        DJNZ ESAMP
        JR NET2

DAA2 LD D,(HL) : DEC HL
        LD E,(HL)

        LD HL,(LOBU+67)
        LD BC,(LOBU+99)
        OR A : SBC HL,DE : JR C,NET2
        EX DE,HL
        XOR A : SBC HL,BC : JR C,NET2

        LD HL,LOBU+100 : LD B,30-1
        INC HL : CP (HL) : JR NZ,Daa2
        DJNZ $-4
        XOR A
        RET

Daa2 LD HL,LOBU+100
        LD A,30 : LD B,A
DZDY INC HL : CP (HL) : JR NC,NET2
        DJNZ DZDY
        XOR A
        RET
NET2 LD A,1 : OR A
        RET
TRY3 CALL DETPT2 : JP NZ,TRY4 ;      PT2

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

TRY7a LD HL,LOBU
        LD A,(HL) : INC HL
        OR A : JR Z,TRY8
        CP 24 : JR NC,TRY8

        LD C,(HL) : INC HL
        LD B,(HL) : INC HL

        LD A,B : OR A : JR Z,TRY8
        CP #38 : JR NC,TRY8

        LD A,3
TBS LD E,(HL) : INC HL
        LD D,(HL) : INC HL
        EX DE,HL
        PUSH HL : OR A : SBC HL,BC
        POP BC : JR C,TRY8
        EX DE,HL
        EX AF,AF' : LD A,B : CP #38 : JR NC,TRY8
        EX AF,AF' : DEC A : JR NZ,TBS
        LD A,2 : LD (FLAG),A
        JP SUPA

TRY8 LD HL,LOBU+1 : LD DE,GTFO ;         GT
        CALL SRHMZ : JP NZ,TRY9

        LD DE,GTDL
        CALL GETMZ

        LD HL,#C000+14 : LD BC,GTLN
        CALL GETPL

        LD HL,GTDL+7 : LD DE,GTPR : LD C,32 ;B=0
        LDIR
        JP LUZZ

TRY9 LD HL,LOBU ;                  ASC
        LD A,(HL) : INC HL
        CP 3 : JP C,TRYA
        CP #32+1 : JP NC,TRYA
        LD A,(HL) : INC HL
        CP #64+1 : JP NC,TRYA

        LD BC,#0320
ASQ LD A,(HL) : INC HL
        OR (HL) : JP Z,TRYA
        LD A,(HL) : CP C : JP NC,TRYA
        LD A,C : ADD A,#10 : LD C,A
        INC HL
        DJNZ ASQ

        LD A,(HL)
        OR A : JP Z,TRYA
        CP #64+1 : JP NC,TRYA

        LD HL,(LOBU+2)
        LD DE,LOBU : ADD HL,DE

        LD C,(HL) : INC HL
        LD B,(HL) : INC HL
        LD E,(HL) : INC HL
        LD D,(HL)
        EX DE,HL
        OR A : SBC HL,BC : JP C,TRYA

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

TRYB LD HL,LOBU : LD DE,FXFO ;          FXM
        CALL SRHMZ : JR NZ,TRYC

        INC HL
        LD A,(HL) : CP #60 : JR C,TRYC

AYFXM LD DE,FXDL
        CALL GETMZ

        LD HL,#C000+2 : LD BC,FXLN
        CALL GETPL2
        JP LUZZ

TRYC LD HL,LOBU ;                  PT1
        LD A,(HL) : CP 24 : JR NC,TRYD
        INC HL : INC HL : INC HL
        LD A,(HL) : INC HL
        OR (HL) : JR NZ,TRYD

        LD HL,LOBU+69 : LD B,30-1
BHG LD A,(HL) : INC HL
        CP #20 : JR C,TRYD
        DJNZ BHG

AYPT1 LD DE,PT1DL
        CALL GETMZ

        LD HL,#C000+4 : LD BC,PT1LN
        CALL GETPL2

        LD HL,PT1DL+69 : LD DE,GTPR : LD C,30 : LDIR
        JP LUZZ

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
ANPR LD IX,ANWND
        LD HL,VZL1 : LD DE,#0101 : LD BC,40 : CALL PRSRW
        LD HL,VZL2 : LD DE,#0201 : LD BC,40 : JP PRSRW
;-------
FRQSRL LD HL,VZL1 : LD DE,40 : LD B,40
JAJA LD A,(HL)
        OR A : JR Z,AJA
        DEC (HL)
A_A INC HL
        DJNZ JAJA
        RET
AJA ADD HL,DE
        LD A,(HL)
        OR A : JR Z,$+3 : DEC (HL)
        SBC HL,DE
        JR A_A
;-------
ANALYZE CALL FRQSRL

        LD A,(TSMZ) : OR A : JR Z,LYZA
        LD BC,#FFFD : LD A,#FE : OUT (C),A
        CALL LYZA
        LD BC,#FFFD : LD A,#FF : OUT (C),A

LYZA LD A,1 : CALL REDR : LD (ROR+1),HL
        LD A,8 : LD (ROR),A
        LD A,3 : CALL REDR : LD (ROR+4),HL
        LD A,9 : LD (ROR+3),A
        LD A,5 : CALL REDR : LD (ROR+7),HL
        LD A,10 : LD (ROR+6),A

PAw LD DE,ROR+1 : LD A,3
PAW DEC A : JR Z,ESO
        EX DE,HL
        LD (VLHL),HL
        LD E,(HL) : INC HL
        LD D,(HL) : INC HL : INC HL
        LD (VLDE),HL
        LD C,(HL) : INC HL
        LD B,(HL) : DEC HL

        EX DE,HL
        OR A : SBC HL,BC : JR C,PAW : JR Z,PAW
        CALL SWAP
        JR PAw

ESO LD HL,ANALYZR : LD (VLHL),HL
        LD A,1 : LD (VLA),A

        LD BC,(ROR+1)
        LD A,(ROR) : LD (CHNL),A : CALL CHANL

        LD BC,(ROR+4)
        LD A,(ROR+3) : LD (CHNL),A : CALL CHANL

        LD BC,(ROR+7)
        LD A,(ROR+6) : LD (CHNL),A
        JP CHANL

SWAP LD HL,(VLHL) : LD DE,(VLDE)
        DEC HL : DEC DE
        LD B,3
SWP LD C,(HL) : LD A,(DE) : LD (HL),A
        LD A,C : LD (DE),A
        INC HL : INC DE
        DJNZ SWP
        RET
CHNL NOP
VLA NOP
VLHL DS 2
VLDE DS 2
ROR DS 9

CHANL LD A,B : OR C : JR Z,$+3 : DEC BC
        LD HL,(VLHL) : LD A,(VLA)
        DEC A
PYZDEK INC A
        LD E,(HL) : INC HL
        LD D,(HL) : INC HL
        EX DE,HL
        SBC HL,BC
        EX DE,HL
        JP C,PYZDEK

DETAN LD (VLHL),HL : LD (VLA),A
        EX AF,AF' : LD A,(CHNL)
;-------
ANI LD BC,#FFFD
        OUT (C),A
        IN A,(C)
ANNI AND %00001111 : RET Z
        EX AF,AF' : LD B,0 : LD C,A
        EX AF,AF'

        LD HL,VZL1 : ADD HL,BC : LD C,40
        CP 9 : JR C,TYN
        SUB 8
        LD (HL),A
        LD A,8
TyN ADD HL,BC
        LD (HL),A
        RET
TYN LD (HL),0
        JR TyN
;-------
REDR LD BC,#FFFD
        OUT (C),A
        EX AF,AF' : IN A,(C) : AND 15 : LD H,A : EX AF,AF'
        DEC A
        OUT (C),A
        EX AF,AF' : IN A,(C) : LD L,A : EX AF,AF'
        RET
;-------
ANFNT LD A,0 : OR A : RET NZ
        INC A : LD (ANFNT+1),A

        LD A,#FF : CALL MNGC_PL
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
;-------
ANALYZR DW 20,25
        DW 28,33,40,45,50
        DW 56,67,79,89,100
        DW 112,126,141,159,178,200
        DW 224,252,283,317,356,400
        DW 449,504,566,673,800
        DW 951,1131,1345,1600
        DW 1795,2135,2539,2850
        DW 65535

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
        LD HL,SPR+#00 : LD DE,#0103 : LD BC,27 : CALL PRSRW
        LD HL,SPR+#20 : LD DE,#0203 : LD BC,27 : CALL PRSRW
        LD HL,SPR+#40 : LD DE,#0303 : LD BC,27 : CALL PRSRW

        LD HL,SLINE : LD DE,#0401 : LD BC,40 : CALL PRSRW
        LD HL,MODES : LD DE,#021F : CALL TXTPR

        LD HL,SN1 : LD A,(PBSTP+1) : CALL NORK
        LD HL,SN2 : LD A,(P_NU) : CALL NORK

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

PBCLC CALL NP1
        LD A,(NOWT+1)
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
        RET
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
PB LD (PBSTP+1),A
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
TFC_A LD A,(#C008) : OR A : JR NZ,NXM : JR NNX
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
P_SH DW 0
P_NU DW 0
P_CH NOP

ADiH DW 0

BLIH NOP ;0-STOP,1-ALL,2-ONE
;---------------------------------------
MNGC_PL EX AF,AF' : XOR A : JP WLD
PRWOW LD A,1 : JP WLD
RRESB LD A,2 : JP WLD
PRSRW LD A,3 : JP WLD
PRIAT EX AF,AF' : LD A,4 : JP WLD
CURSOR LD A,6 : JP WLD
CURSER LD A,7 : JP WLD
TXTPR LD A,11 : JP WLD
MEZZ EX AF,AF' : LD A,12 : JP WLD

GEDPL LD A,15 : JP WLD
TURBO LD B,#00 : LD A,14 : JP WLD
NORK EX AF,AF' : LD A,10 : JP WLD
KBSCN EX AF,AF' : LD A,42 : JP WLD
LOAD512 LD A,48 : JP WLD
TENTRY LD DE,SECBU : LD A,51 : JP WLD
TMRKDFL LD IX,(DAIX) : LD A,54 : JP WLD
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
;-------
NPe LD A,2 : EX AF,AF' : XOR A : JP WLD
STN LD A,1 : EX AF,AF' : XOR A : JP WLD

NP6 LD A,0 : EX AF,AF' : LD A,65 : JP WLD ;BUFFER (#C000)
NP06 LD A,3 : EX AF,AF' : LD A,80 : JP WLD ;BUFFER2 (#0000)
NP62 LD A,4 : EX AF,AF' : LD A,65 : JP WLD ;BUFFER3 (#C000)
NP062 LD A,4 : EX AF,AF' : LD A,80 : JP WLD ;BUFFER3 (#0000)
NP1 LD A,1 : EX AF,AF' : LD A,65 : JP WLD ;MDL1 (#C000)
NP8 LD A,2 : EX AF,AF' : LD A,65 : JP WLD ;MDL2 (#C000)

NPG LD A,PLHDRS : EX AF,AF' : LD A,65 : JP WLD ;PLHDRS
NPX PUSH HL : PUSH DE : PUSH BC
        ADD A,PLHDRS+1 : EX AF,AF' : LD A,65 : CALL WLD
        POP BC : POP DE : POP HL
        RET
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

AYOFF CALL SAAOFF

        LD BC,#FFFD : LD A,#FE : OUT (C),A
        PUSH BC : CALL AYFF
        POP BC
        LD A,#FF : OUT (C),A

AYFF LD BC,#FFFD
        LD E,B : LD D,8
        XOR A
        OUT (C),D
        LD B,#BF : OUT (C),A
        LD B,E
        INC D : OUT (C),D
        LD B,#BF : OUT (C),A
        LD B,E
        INC D : OUT (C),D
        LD B,#BF : OUT (C),A
        RET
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

MNTXT DB #E,#9,"Wild Player Plugin v1.81",0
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
HLPBOT DB #B,1,#9,"F1 - Hide Window",0
HLPTXT DB #E,"SPACE - play next file",13
        DB #E,"ENTER - play file under cursor (play list)",13
        DB #E,"UP/DOWN - select file (play list)",13
        DB #E,"F2 - play mode select"
        DB 0
;---------------------------------------
PLWND DB 5+16+128+64,CURmsk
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

PLTXT DB #E
        DB #9,"Play List"
        DB 0
PLUNDIE DS PLW-2,#F7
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
MODES DB 5,5
        DB #0B,3,#FE : DW MLOOP
        DB 13
        DB 5,5
        DB #FE : DW MSTEP
        DB 0

MLOOP DB "      ",0
Mloop DB #FF,6,3
        DB " [ALL]"
        DB "[STOP]"
        DB " [ONE]"

MSTEP DB "         ",0
Mstep DB #FF,9,3
        DB "[FORWARD]"
        DB "[BCKWARD]"
        DB "[SHUFFLE]"
;-------
PLT0 DB 2," Editor:"
        DB 7,7
PL0 DB "                          "
        DB 0
PLT1 DB 2,"   Mode:"
        DB 7,7,#FE : DW PL1
        DB " track",0
PL1 DB "   ",0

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

TME DS 2
TMM DS 2

ESTAT NOP
DETKA DB 1

P_ST NOP

TSFM NOP
TRIG NOP

GXMO NOP
STA NOP
FMMZ NOP
SAAMZ NOP
TSMZ NOP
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
DADE DS 2
DAIX DS 2

EXTNUM NOP

TFDFO DB "TFMD",0
HRFO DB "hr2",0
;-------
DEHR21 INCBIN "DEHR21.COD"
;-------
LINENIN DB #E : DS 16,#C4 : DB 0

VZL1 DS 40,8 ;AY/YM Analisator
VZL2 DS 40,8 ;
;-------
SPR DS 32*3
END
;---------------------------------------
        ENT : ORG #8200
        INCBIN "PLAYERZ7.COD"
        ORG #8200+#4000
        INCBIN "PLAYERS9.COD"
; Андрей Карпов (andykarpov) - 2026-12-10 - begin
WPLAYER_END
; Андрей Карпов (andykarpov) - 2026-12-10 - end
;-------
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
FLSDL EQU #C000+FLSLN
FXDL EQU #C000+FXLN
PT1DL EQU #C000+PT1LN
ETDL EQU #C000+ETLN
TFDDL EQU #C000+TFDLN
PSMDL EQU #C000+PSMLN
;---------------------------------------
; Андрей Карпов (andykarpov) - 2026-12-10 - begin
        SAVEBIN "WPLAYER.WMF",#6000,WPLAYER_END-#6000
; Андрей Карпов (andykarpov) - 2026-12-10 - end

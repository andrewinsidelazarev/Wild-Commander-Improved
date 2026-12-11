;TR-DOS MOUNTER v1.65
;(C) KOSHI/MGN 2026
; Андрей Карпов (andykarpov) - 2026-12-10 - begin (PR #17)
; TR-DOS Mounter 1.65 KOSHI. Исходник 1.64 (zx-evo 4cd2b81, plugins/mounter),
; переведённый в синтаксис sjasmplus (karabas-wc tools/koshi2sjasm.py), с
; правками 1.65, восстановленными по его бинарнику (zx-evo 19c128b, исходник не
; опубликован; отмечены "1.65"): QC 3.20 (QC320.CCB взят из бинарника), QC в
; странице 7 при 128K и #1F иначе, смонтированный дисковод ещё и в ячейке NVRAM
; #15 (+ #16 = 1): QC выбирает его при первом запуске после включения. Без правок
; ниже собирается побайтно в его MOUNTER.WMF 1.65 (karabas-wc recovered/mounter-1.65).
; emu_rw.ccb его исходника — vdos_sjasmplus/emu.bin (vDOS Alex Rider с записью
; в образы по RS-232).
; Правки для WC Improved:
; - заголовок #10 (у KOSHI #12: вызов из меню F2 его WC 1.11);
; - номера носителей (+29 описателя файла) прежние, как в 1.61 и в WC Improved:
;   0 IDEnemoMaster, 1 SD(ZC), 2 SD(NGS), 5 IDEnemoSlave, 6 SD2(ZC). В 1.64 KOSHI
;   перенумеровал их под свой WC 1.11 (0 SD(ZC), 1 Nemo Master, 2 Nemo Slave, 5 SD2);
; - страницы RAM-диска из PHYSICAL_MEMORY_MAP.ASM.
; Образ файла (42482 байта от #6000) больше 64K, поэтому в 64K устройства он
; лежит с 0: заголовок ORG 0 / DISP #6000, код ORG #200 / DISP #8000, блоки
; QC / vDOS / MN3 по смещениям в файле. SAVEBIN пишет MOUNTER.WMF в текущий
; каталог (сборка из Build).
        DEVICE NOSLOT64K
; Андрей Карпов (andykarpov) - 2026-12-10 - end
;---------------------------------------
        ORG #0000 : DISP #6000 ; файл с 0 (было ORG #6000)
;-------
WLD EQU #6000+6
HEI EQU #6000+14 ;Height (25,30,36)
BLKT1 EQU #6000+21
BLKT2 EQU BLKT1+1

RESDNT EQU #5B00

Vmod EQU #00AF ;VideoConfig/Status
Vpag EQU #01AF ;VideoPage
SYS EQU #20AF ;SysConfig
PE0 EQU #21AF ;MemConfig
PW0 EQU #10AF ;Page0
PW2 EQU #12AF ;Page2
PW3 EQU #13AF ;Page3
VFDD EQU #29AF ;FDDVirt

NVRAMON EQU #EFF7 ;#00/#80 - off/on
NVRAMRS EQU #DFF7 ;reg select
NVRAMRW EQU #BFF7 ;reg read/write

NVh10 EQU #10
NV29AF EQU #B0
;-------
; Андрей Карпов (andykarpov) - 2026-12-10 - begin (PR #17)
        INCLUDE "../../PHYSICAL_MEMORY_MAP.ASM"
RAMD EQU WC_PHYS_MOUNTER_FIRST
RAMDE EQU WC_PHYS_MOUNTER_END
        ASSERT RAMDE-RAMD == #28, RAM-диск Mounter должен занимать 40 страниц
; Андрей Карпов (andykarpov) - 2026-12-10 - end
;-------
MDLn2 EQU #C000
DRV_OFF EQU 8
IDNTOFF EQU 16
NAMEOFF EQU 32

DRV_A EQU MDLn2+DRV_OFF+0
DRV_B EQU MDLn2+DRV_OFF+1
DRV_C EQU MDLn2+DRV_OFF+2
DRV_D EQU MDLn2+DRV_OFF+3

IDNTPOZ EQU MDLn2+IDNTOFF

DRV_A_FNAME EQU MDLn2+NAMEOFF+0
DRV_B_FNAME EQU MDLn2+NAMEOFF+16
DRV_C_FNAME EQU MDLn2+NAMEOFF+32
DRV_D_FNAME EQU MDLn2+NAMEOFF+48
;---------------------------------------
;HEADER:
        DS 16
        DB "WildCommanderMDL" ;    Header
        DB #10 ;                  Version (KOSHI #12)
        DB 0 ;                       Type
        DB 4 ; Pages
        DB 0 ; Page to #8000
;-------
        DB 0,BLKZ ; CODE
        DB 3,32 ;   Boot
        DB 1,32 ;   page to #FF
        DB 2,16 ;   page to #FE

        DB 0,0 : DB 0,0
;-------
        DS 15
;-------
        DB %01 ;Only by ENTER
;-------
        DB "TRD" ;0
        DB "SCL" ;1
        DS 30*3
;-------
        DB 0
;-------
        DW #0000,#0010 ; MAX SIZE
;-------
        DB "TR-DOS Mounter v1.65            "
;-------
        DB 3 ;    3 - by EXT or From menu
;-------
        DS 6 ; +198
        DS 24 ;+204
        DS 32 ;+228
;-------
PAR1 DB PAR2-PAR1
        DB 2 ;Default option
        DB "memory"
        DB 4 ;Options count
        DB "512",0
        DB "128",0
        DB "auto",0
        DB "1024",0
PAR2 DB PAR3-PAR2
        DB 1 ;Default option
        DB "cpu"
        DB 3 ;Options count
        DB "3,5",0
        DB "7",0
        DB "14",0
PAR3 DB PAR4-PAR3
        DB 1 ;Default option
        DB "cache"
        DB 2 ;Options count
        DB "off",0
        DB "on",0
PAR4 DB PAR4END-PAR4
        DB 1 ;Default option
        DB "rs232"
        DB 2 ;Options count
        DB "115200",0
        DB "230400",0
PAR4END NOP ;END TOKEN
;---------------------------------------
        ENT : ORG #0200 : DISP #8000 ; было ORG #6200
;-------
LOBU EQU #A000
LOBE EQU LOBU+#1000
LOB2 EQU #B000
;Text screen modes:
HEIMIN EQU 25
HEIMID EQU 30
HEIMAX EQU 36
;-------
PLX EQU 24
PLX25 EQU PLX
PLX36 EQU PLX+5
PLY EQU 10
PLY25 EQU PLY-2
PLY36 EQU PLY+3
PLW EQU 30+2
PLH EQU 6+2

TRX EQU 24
TRX25 EQU TRX
TRX36 EQU TRX+5
TRY EQU 11
TRY25 EQU TRY-2
TRY36 EQU TRY+3
TRW EQU 32+2
TRH EQU 4+2

SOPX EQU TRX-2
SOPX25 EQU SOPX
SOPX36 EQU SOPX+5
SOPY EQU TRY+TRH+1
SOPY25 EQU SOPY-2
SOPY36 EQU SOPY+3
SOPW EQU 36+2
SOPH EQU 2+2

MEX EQU 30
MEX25 EQU MEX
MEX36 EQU MEX+5
MEY EQU 11
MEY25 EQU MEY-2
MEY36 EQU MEY+3
MEW EQU 18+2
MEH EQU 2+2

ERX EQU 23
ERX25 EQU ERX
ERX36 EQU ERX+5
ERY EQU 12
ERY25 EQU ERY-2
ERY36 EQU ERY+3
ERW EQU 32+2
ERH EQU 1+2

STX EQU 24
STX25 EQU STX
STX36 EQU STX+5
STY EQU 12
STY25 EQU STY-2
STY36 EQU STY+3
STW EQU 32+2
STH EQU 1+2
;---------------------------------------
PLUGIN EX AF,AF' : LD (EXT),A : EX AF,AF'
        PUSH AF : PUSH HL : PUSH DE : PUSH BC : CALL GEDPL
        LD A,(HEI)
        LD HL,MODE25 : CP HEIMIN : JR Z,HEIGO
        LD HL,MODE30 : CP HEIMID : JR Z,HEIGO
        LD HL,MODE36
HEIGO LD A,(HL) : LD (PLWND+2),A : INC HL
        LD A,(HL) : LD (PLWND+3),A : INC HL
        LD A,(HL) : LD (TRWND+2),A : INC HL
        LD A,(HL) : LD (TRWND+3),A : INC HL
        LD A,(HL) : LD (SOPWND+2),A : INC HL
        LD A,(HL) : LD (SOPWND+3),A : INC HL
        LD A,(HL) : LD (MEWND+2),A : INC HL
        LD A,(HL) : LD (MEWND+3),A : INC HL
        LD A,(HL) : LD (ERWND+2),A : INC HL
        LD A,(HL) : LD (ERWND+3),A : INC HL
        LD A,(HL) : LD (STWND+2),A : INC HL
        LD A,(HL) : LD (STWND+3),A
        POP BC : POP DE : POP HL : POP AF

        OR A : JP Z,EXTENS
        CP 3 : RET NZ
;-------
MENUS CALL RSoDIZ : JR NZ,MOX

        LD A,(CUZ2)
        DEC A : JR Z,MORS
        DEC A : JR Z,DIZMA
MOX LD A,(ESTAT)
        RET
;-------
DIZMA LD HL,TXT2 : CALL DRIVEZ : CALL Z,DIZMAUN : JR MOX
;-------
MORS LD HL,TXT1 : CALL DRIVEZ : CALL Z,MOUNTRS : JR MOX
;-------
RSoDIZ LD IX,MEWND : CALL PRWOW
        LD HL,ME05 : LD DE,#0102 : CALL TXTPR

MADI EI : HALT : CALL CURSOR

        CALL UPPP : CALL NZ,UPC
        CALL DWWW : CALL NZ,DNC

        CALL ESC : JR NZ,ADI
        CALL ENKE : JR Z,MADI

MAD LD IX,MEWND : CALL RRESB
        XOR A
        RET
;-------
ADI CALL MAD : INC A : RET
;---------------------------------------
START_CHANGE LD A,1 : CALL KBSCN : RET Z
        CP "f" : JR Z,FREQ_CHANGE
        CP "m" : JR Z,MEM_CHANGE
        CP "c" : JR Z,CACHE_CHANGE
        RET

FREQ_CHANGE LD A,(SFRQ)
        INC A : CP 4 : JR C,FREQOK
        XOR A
        LD HL,FRQ35
FREQCHANGE LD (SFRQ),A : LD (START_FRQ),HL
        JR CHANGE
FREQOK LD HL,FRQ70 : CP 1 : JR Z,FREQCHANGE
        LD HL,FRQ14 : CP 2 : JR Z,FREQCHANGE
        LD HL,FRQ28
        JR FREQCHANGE

MEM_CHANGE LD A,(SMEM)
        INC A : CP 4 : JR C,MEMOK
        XOR A
        LD HL,MEM512
MEMCHANGE LD (SMEM),A : LD (START_MEM),HL
        JR CHANGE
MEMOK LD HL,MEM128 : CP 1 : JR Z,MEMCHANGE
        LD HL,MEMAUTO : CP 2 : JR Z,MEMCHANGE
        LD HL,MEM1024
        JR MEMCHANGE

CACHE_CHANGE LD A,(SCAC) : LD HL,AON
        INC A : CP 2 : JR C,CACHECHANGE
        XOR A
        LD HL,AOFF
CACHECHANGE LD (SCAC),A : LD (START_CAC),HL
        JR CHANGE

CHANGE PUSH IX
        LD IX,SOPWND
        LD HL,START_INFO : LD DE,#0102 : CALL TXTPR
        POP IX
        RET
;---------------------------------------
GOTRDOS CALL LAUNCH_OPTIONS
        CALL ACTUALIZE

        LD IX,SOPWND : CALL PRWOW
        LD HL,START_INFO : LD DE,#0102 : CALL TXTPR
        LD IX,TRWND : CALL PRWOW

TRMAIN EI : HALT : CALL CURSOR

        CALL ENKE : JR NZ,TRGO
        CALL START_CHANGE

        CALL UPPP : CALL NZ,UPC
        CALL DWWW : CALL NZ,DNC

        CALL ESC : JR Z,TRMAIN

HAXHAX LD IX,TRWND : CALL RRESB
        LD IX,SOPWND : JP RRESB
;-------
TRGO LD A,(IX+12)
        DEC A : JR Z,RBOOT
        DEC A : JR Z,RDOS
        DEC A : JR Z,RBAS128
        JR HAXHAX

RBOOT CALL USPO
        CALL BOOTINIT
        XOR A : CALL RINIT
        JP RESDNT+RESID3-RESIDE
RDOS LD A,7 : CALL RINIT : JP RESDNT
RBAS128 CALL USPO
        LD A,7 : CALL RINIT
        JP RESDNT+RESID2-RESIDE

BOOTINIT LD A,3 : CALL MNGC_PL
        DI
        ; 1.65: QC goes to RAM page 7 with 128K, page #1F otherwise
        LD A,(SMEM) : DEC A : LD A,7 : JR Z,$+4 : LD A,#1F
        LD BC,PW0 : OUT (C),A
        LD HL,#C000 : LD DE,#0000 : LD BC,#4000 : LDIR

        LD BC,NVRAMRS : LD A,NVh10 : OUT (C),A
        LD A,(CUZ) : DEC A : AND %11
        LD B,0+((NVRAMRW)>>8&255) : OUT (C),A
        ; 1.65: the drive to registers #15 too, #16 = 1 (QC 3.20 selects the
        ; mounted drive at its first start after power on)
        LD B,0+((NVRAMRS)>>8&255) : LD E,#15 : OUT (C),E
        LD B,0+((NVRAMRW)>>8&255) : OUT (C),A
        LD B,0+((NVRAMRS)>>8&255) : LD A,#16 : OUT (C),A
        LD B,0+((NVRAMRW)>>8&255) : LD A,1 : OUT (C),A
        RET

RINIT EI : HALT : DI
        EX AF,AF'
        LD A,63 : LD I,A : IM 1
        LD IY,#5C3A
        EX AF,AF'

        LD B,A
        ADD A,A : ADD A,A : ADD A,A
        OR B
        LD HL,#5800 : LD DE,HL : INC DE
        LD (HL),A : LD A,B
        LD BC,#0300-1 : LDIR

        EX AF,AF'
        XOR A
        LD BC,NVRAMON : OUT (C),A
        LD BC,PE0 : LD A,(SMEM) : AND %00000011 : RRCA : RRCA : OUT (C),A
        LD BC,PW0 : LD A,%00000000 : OUT (C),A

        LD A,(SCAC) : AND 1 : SLA A : SLA A : LD E,A
        LD BC,SYS : LD A,(SFRQ) : AND %00000011 : OR E : OUT (C),A

        XOR A
        LD BC,Vmod : OUT (C),A
        LD BC,Vpag : LD A,5 : OUT (C),A
        EX AF,AF' : OUT (254),A

        LD HL,RESIDE
        LD DE,RESDNT
        LD BC,ERESIDE-RESIDE : LDIR

        LD HL,#2758 : EXX
        RET

RESIDE LD BC,PW2 : LD A,2 : OUT (C),A
        LD BC,PW3 : XOR A : OUT (C),A
        LD BC,#7FFD : LD A,16 : OUT (C),A
        LD HL,0 : PUSH HL
        JP #3D2F
RESID2 LD BC,PW2 : LD A,2 : OUT (C),A
        LD BC,PW3 : XOR A : OUT (C),A
        JP 0
RESID3 LD BC,PW2 : LD A,2 : OUT (C),A
        LD BC,PW3 : XOR A : OUT (C),A
        LD BC,#7FFD : LD A,#D7 : OUT (C),A ; 1.65: was 7 (page #1F in 512K, 7 in 128K)
        JP #C000
ERESIDE
;---------------------------------------
LAUNCH_OPTIONS_RS LD A,4 : CALL PRM_PL : RET Z : DEC A : CP 2 : RET NC : LD (SRS232),A
        RET

LAUNCH_OPTIONS LD A,1 : CALL PRM_PL : RET Z : DEC A : CP 4 : RET NC : LD (SMEM),A
        LD A,2 : CALL PRM_PL : RET Z : DEC A : CP 3 : RET NC : LD (SFRQ),A
        LD A,3 : CALL PRM_PL : RET Z : DEC A : CP 2 : RET NC : LD (SCAC),A
        RET

ACTUALIZE LD A,(SMEM)
        LD HL,MEM512 : OR A : JR Z,AMEM
        LD HL,MEM128 : DEC A : JR Z,AMEM
        LD HL,MEMAUTO : DEC A : JR Z,AMEM
        LD HL,MEM1024
AMEM LD (START_MEM),HL

        LD A,(SFRQ)
        LD HL,FRQ35 : OR A : JR Z,AFRQ
        LD HL,FRQ70 : DEC A : JR Z,AFRQ
        LD HL,FRQ14 : DEC A : JR Z,AFRQ
        LD HL,FRQ28
AFRQ LD (START_FRQ),HL

        LD A,(SCAC)
        LD HL,AOFF : OR A : JR Z,ACAC
        LD HL,AON
ACAC LD (START_CAC),HL
        RET
;---------------------------------------
EXTENS LD (FNAME),BC
EXT EQU $+1 : LD A,0 : OR A : JR NZ,NOT_TRD

        LD (DAHL),HL : LD (DADE),DE
        LD A,L : OR A : JR NZ,YA
        OR H : OR E : JR Z,YA
        LD A,D : OR A : JR NZ,YA

        LD L,H : LD A,E : AND %00001111 : LD H,A
        SRL H : RR L : JR NC,$+3 : INC HL
        ADD HL,HL : ADD HL,HL
        LD (DABB),HL

        CALL CHECK : JR NZ,YA

        LD HL,TXT0 : CALL DRIVEZ : CALL Z,MOUNTRD

YA LD A,(ESTAT)
        RET
;-------
NOT_TRD LD HL,TXT3 : CALL DRIVEZ : CALL Z,MOUNRAM
        JR YA
;---------------------------------------
DRIVEZ PUSH HL
        CALL INDICA
        LD IX,PLWND : CALL PRWOW
        POP HL : LD DE,#0000 : CALL TXTPR

        LD HL,ME01 : LD DE,#0102 : CALL TXTPR

        LD A,1 : CALL YN
MAIN EI : HALT : XOR A : CALL YN : CALL CURSOR

        CALL UPPP : CALL NZ,UPC
        CALL DWWW : CALL NZ,DNC

        CALL ESC : JR NZ,AIN
        CALL ENKE : JR Z,MAIN

        LD A,#FF : CALL YN : JR NZ,AIN

MAJ LD IX,PLWND : CALL RRESB
        XOR A
        RET
;-------
AIN CALL MAJ : INC A : RET
;-------
UPC LD A,(IX+12) : CP 1 : RET Z
        CALL CURSER
        DEC (IX+12)
        JP CURSOR
DNC LD A,(IX+12) : CP (IX+13) : RET NC
        CALL CURSER
        INC (IX+12)
        JP CURSOR
;---------------------------------------
INDICA DI
        LD BC,NVRAMRS : LD A,NV29AF : OUT (C),A
        LD B,0+((NVRAMRW)>>8&255) : IN E,(C)

        LD BC,#202A
        LD A,B : BIT 0,E : JR Z,$+3 : LD A,C : LD (ME01+MEMES),A
        LD A,B : BIT 1,E : JR Z,$+3 : LD A,C : LD (ME02+MEMES),A
        LD A,B : BIT 2,E : JR Z,$+3 : LD A,C : LD (ME03+MEMES),A
        LD A,B : BIT 3,E : JR Z,$+3 : LD A,C : LD (ME04+MEMES),A
;-------
        LD A,#FE : CALL MNGC
        CALL IDNT_CHECK : JR NZ,IDNT_NOT_FOUND
        LD A,(DRV_A) : LD HL,DRV_A_FNAME : LD DE,ME01+MEME2 : CALL ITM
        LD A,(DRV_B) : LD HL,DRV_B_FNAME : LD DE,ME02+MEME2 : CALL ITM
        LD A,(DRV_C) : LD HL,DRV_C_FNAME : LD DE,ME03+MEME2 : CALL ITM
        LD A,(DRV_D) : LD HL,DRV_D_FNAME : LD DE,ME04+MEME2 : CALL ITM
        RET
;-------
IDNT_NOT_FOUND LD A,#FF : LD DE,ME01+MEME2 : CALL ITM
        LD A,#FF : LD DE,ME02+MEME2 : CALL ITM
        LD A,#FF : LD DE,ME03+MEME2 : CALL ITM
        LD A,#FF : LD DE,ME04+MEME2 : CALL ITM
        RET
;---------------------------------------
IDNT_CHECK LD HL,IDNTPOZ : LD DE,IDNT
        LD B,IDNTL
IDNTCHE LD A,(DE) : CP (HL) : RET NZ : INC L : INC DE : DJNZ IDNTCHE
        XOR A
        RET
;---------------------------------------
ITM PUSH HL : PUSH AF
        OR A : JR Z,RS_IT
        DEC A : JR Z,HDM_IT ;NEMO Master
        DEC A : JR Z,HDS_IT ;NEMO Slave
        DEC A : JR Z,SD_IT ; SD1zc
        DEC A ;            SDngs
        DEC A : JR Z,RD_IT ; RAMdisk
        DEC A
        DEC A
        DEC A : JR Z,SD_IT ; SD2zc
;-------
        LD HL,SPC
SPI LD BC,3 : LDIR
        POP AF : POP HL : INC DE

        CP 1 : JR Z,NAMEENA ;HDM
        CP 2 : JR Z,NAMEENA ;HDS
        CP 3 : JR Z,NAMEENA ;SD1
        CP 5 : JR Z,NAMEENA ;RAM
        CP 8 : JR Z,NAMEENA ;SD2
        LD HL,TNAME
NAMEENA LD BC,TNAMEL : LDIR
        RET
;-------
RS_IT LD HL,RS2 : JR SPI
HDM_IT LD HL,TRD : JR SPI
HDS_IT LD HL,TRD : JR SPI
SD_IT LD HL,TRD : JR SPI
RD_IT LD HL,RAM : JR SPI
;---------------------------------------
MOUNT CALL MOO1
        CALL MOO2
        RET
;-------
MOUNTRD LD IX,STWND : CALL PRWOW
        LD HL,TXT5 : LD DE,#0101 : CALL TXTPR

        CALL MOO1
        CALL MOOT

        LD IX,STWND : CALL RRESB

        JP GOTRDOS
;---------------------------------------
MOO1 LD A,#FF : CALL MNG0
        LD A,1 : CALL MNGC_PL
        LD A,(MCZ) : OR A : JR NZ,S115200
        LD A,(SRS232) : OR A : JR Z,S115200
        XOR A : LD (#C000+#094F),A ;230400
S115200 LD HL,#C000 : LD DE,#0000 : LD BC,#4000
        LDIR : RST 0
;-------
        LD A,(CUZ)
        LD HL,BITZ-1 : LD B,0 : LD C,A : ADD HL,BC
        DI
        LD BC,NVRAMRS : LD A,NV29AF : OUT (C),A
        LD B,0+((NVRAMRW)>>8&255) : IN A,(C)
        OR A : JR Z,TMA

        PUSH HL : PUSH BC : PUSH AF
        LD A,#FE : CALL MNG0
        LD HL,#0000+DRV_OFF : LD DE,DRT : LD BC,4 : LDIR
        LD HL,#0000+NAMEOFF : LD DE,TNAMES : LD BC,TNAMEL*4 : LDIR
        POP AF : POP BC : POP HL

TMA OR (HL) : OUT (C),A
        LD BC,VFDD : OUT (C),A

        LD A,#FE : CALL MNG0
        LD HL,#0000+DRV_OFF
        LD A,#FF
        LD (HL),A : INC HL : LD (HL),A : INC HL : LD (HL),A : INC HL
        LD (HL),A

        CALL MNG0D
        RET
;-------
MOOT LD A,(CUZ)
        DEC A : JR Z,DRVA
        DEC A : JR Z,DRVB
        DEC A : JR Z,DRVC

DRVD LD A,#FD : CALL MNGC : JR DRVn
;-------
DRVC LD A,#FD : CALL MNGC : JR DRVN
;-------
DRVB LD A,#FC : CALL MNGC
DRVn LD DE,#E000 : LD BC,#0000-4
        JR DRVX
;-------
DRVA LD A,#FC : CALL MNGC
DRVN LD DE,#C000 : LD BC,#E000
DRVX PUSH DE : PUSH BC : CALL CHTOSEP
        POP DE : POP BC
        LD HL,(DABB) : ADD HL,BC : CALL FFll

MOO2 LD HL,(CUZ) : LD H,0
        LD BC,DRT-1 : ADD HL,BC
        LD A,(MCZ) : LD (HL),A

        PUSH AF
        LD A,#FE : CALL MNG0
        LD A,2 : CALL MNGC_PL
        POP AF

        LD HL,TNAMES : LD DE,#C000+NAMEOFF : LD BC,TNAMEL*4 : LDIR

        CP 8 : JR Z,OBHOD ;SD2
        CP 6 : JR NC,NOTANAM
        OR A : JR Z,NOTANAM ;RS232
        CP 4 : JR Z,NOTANAM ;SDngs

OBHOD LD A,(CUZ) : DEC A
        LD HL,DRV_A_FNAME : JR Z,TORI
        LD B,A
FEINT LD DE,TNAMEL : ADD HL,DE : DJNZ FEINT
TORI EX DE,HL
        LD B,TNAMEL : LD HL,(FNAME)
AMOS LD A,(HL) : CP 32 : JR C,NANONANO
        LD (DE),A : INC HL : INC DE
        DJNZ AMOS

NOTANAM LD HL,DRT : LD DE,#C000+DRV_OFF : LD BC,4 : LDIR
        LD A,(BLKT1) : LD (DE),A : INC DE
        LD A,(BLKT2) : LD (DE),A

        LD HL,#C000 : LD DE,#0000 : LD BC,#2000 : LDIR

        CALL MNG0D
        RET

NANONANO LD A,32 : LD (DE),A : INC DE : DJNZ NANONANO
        JR NOTANAM
;-------
FFll EX DE,HL
        OR A : SBC HL,DE : RET C : RET Z
        LD BC,HL : DEC BC
        LD HL,DE : INC DE
        LD (HL),#FF
        LDIR
        RET
;---------------------------------------
MOUNTRS CALL LAUNCH_OPTIONS_RS

        XOR A : LD (MCZ),A ;      0 - RS232
        JP MOUNT
;---------------------------------------
MOUNRAM LD IX,STWND : CALL PRWOW
        LD HL,TXT4 : LD DE,#0101 : CALL TXTPR

        CALL SCL_RAM

        LD IX,STWND : CALL RRESB
;-------
        LD A,5 : LD (MCZ),A ;     5 - RAM DISK
        CALL MOUNT
        JP GOTRDOS
;---------------------------------------
DIZMAUN LD A,(CUZ)
        LD HL,ZITZ-1 : LD B,0 : LD C,A : ADD HL,BC

        PUSH BC
        DI
        LD BC,NVRAMRS : LD A,NV29AF : OUT (C),A
        LD B,0+((NVRAMRW)>>8&255)
        IN A,(C) : AND (HL) : OUT (C),A

        LD A,#FE : CALL MNGC
        POP BC
;-------
        LD HL,#C008-1 : ADD HL,BC
        LD (HL),#FF
        RET
;---------------------------------------
SCL_RAM XOR A : LD (EOC),A

        LD HL,LOBU : LD B,8
        PUSH HL : CALL LOAD512
        POP HL
        LD B,8 : LD DE,SINC : CALL CHEE : RET NZ

        LD A,(HL) : DEC A : CP 128 : RET NC
;-------
        LD A,RAMD : LD (PGRAMD),A : CALL MNGC

        EXX
        LD HL,#C000 : LD DE,HL : INC DE
        LD BC,(256*9)-1 : LD (HL),0 : LDIR
        EXX

        LD DE,#0100 : LD (#C000+14),DE
        LD DE,#C000
        LD B,(HL) : INC HL
SCLF PUSH BC
        LD BC,14 : LDIR
        EX DE,HL
        PUSH DE
        DEC HL : LD B,(HL)
        INC HL : LD A,(HL)
        INC HL : LD D,(HL) : CALL NFS
        LD C,15 : ADD HL,BC
        LD (HL),A : INC HL
        LD (HL),D
        LD BC,0-15 : ADD HL,BC
        POP DE
        EX DE,HL
        POP BC
        DJNZ SCLF
        XOR A : LD (DE),A
;-------
        PUSH HL
;              _
        CALL HAUDEH : CALL CAT9C
        POP HL
;-------
        EX DE,HL
        LD HL,LOBE : OR A : SBC HL,DE
        LD BC,HL
        EX DE,HL
        LD DE,#C000+#1000 : LDIR
;-------
DSCL EX DE,HL
LDSCL LD A,(EOC) : CP #0F : RET Z
        LD B,1 : CALL LOAD512
        LD (EOC),A
        LD A,H : CP #C0 : JR NC,LDSCL

        LD A,(PGRAMD)
        INC A : CP RAMDE : RET NC
        LD (PGRAMD),A : CALL MNGC

        LD BC,HL : LD HL,0 : LD DE,#C000 : LDIR
        JR DSCL
;---------------------------------------
NFS INC B : DEC B : RET Z
NFS2 INC A : CP 16 : JR C,JEKTOR : INC D
        XOR A
JEKTOR DJNZ NFS2
        RET

ADDSUM LD HL,0 : LD DE,0
        EXX
        LD HL,#C000 : LD DE,13 : LD B,128
DSU LD A,(HL) : OR A : RET Z
        ADD HL,DE
        LD A,(HL)
        EXX
        LD E,A
        ADD HL,DE
        EXX
        INC HL : INC HL : INC HL
        DJNZ DSU
        RET

CAT9C EXX
        LD HL,#C8EA : LD DE,HL : INC DE
        LD BC,9-1 : LD (HL),32 : LDIR
        LD A,#10 : LD (#C000+#08E7),A
        EXX

        LD A,129 : SUB B
        LD (#C000+#08E4),A
        LD A,C : LD (#C000+#08F4),A
        DEC HL : LD D,(HL)
        DEC HL : LD A,(HL)
        DEC HL : LD B,(HL) : CALL NFS
        LD E,A : LD (#C000+#08E1),DE
        CALL ADDSUM : EXX
        EX DE,HL : LD HL,2544
        OR A : SBC HL,DE : RET C
        LD (#C000+#08E5),HL
        XOR A
        RET
; _
HAUDEH LD HL,#C000 : LD DE,16 : LD BC,#8100
HEHA LD A,(HL) : OR A : RET Z
        CP 1 : JR NZ,$+3 : INC C
        ADD HL,DE
        DJNZ HEHA
        OR A
        RET
;-------
CHEE LD A,(DE) : CP (HL) : RET NZ
        INC HL : INC DE
        DJNZ CHEE
        RET
;---------------------------------------
CHECK LD C,(IX+29)
        LD HL,CHE : LD B,0 : ADD HL,BC
        LD A,(HL) : LD (MCZ),A
        LD A,C

; Андрей Карпов (andykarpov) - 2026-12-10 - begin (PR #17)
; номера носителей WC Improved (у KOSHI 1.64: 0 SD(ZC), 1 / 2 Nemo, 5 SD2(ZC))
;0 - IDEnemoMaster
;1 - SD(ZC)
;2 - SD(NGS)
;3 - IDEsmucMaster
;4 - IDEsmucSlave
;5 - IDEnemoSlave
;6 - SD2(ZC)

        CP 0 : RET Z
        CP 1 : RET Z
        CP 5 : RET Z
        CP 6 : RET Z
; Андрей Карпов (andykarpov) - 2026-12-10 - end

        LD IX,ERWND : CALL PRWOW
        LD HL,TE01 : LD DE,#0101 : CALL TXTPR

        CALL USPO
        CALL NUSP

        LD IX,ERWND : CALL RRESB

        LD A,1 : OR A
        RET
;---------------------------------------
TN
        LD A,(DE) : CP (HL) : RET NZ : INC HL : INC DE
        LD A,(DE) : CP (HL) : RET NZ : INC HL : INC DE
        LD A,(DE) : CP (HL)
        RET
;---------------------------------------
MNG0 LD BC,PW0 : OUT (C),A : RET
MNG0D LD BC,PW0 : LD A,(#6000) : OUT (C),A : RET
MNGC LD (#6003),A : LD BC,PW3 : OUT (C),A : RET
;---------------------------------------
PRM_PL EX AF,AF' : LD A,83 : JP WLD

MNGC_PL EX AF,AF' : XOR A : JP WLD

PRWOW LD A,1 : JP WLD
RRESB LD A,2 : JP WLD
PRSRW LD A,3 : JP WLD
PRIAT EX AF,AF' : LD A,4 : JP WLD

CURSOR LD A,6 : JP WLD
CURSER LD A,7 : JP WLD

YN EX AF,AF' : LD A,8 : JP WLD
TXTPR LD A,11 : JP WLD
MEZZ EX AF,AF' : LD A,12 : JP WLD
;-------
GEDPL LD A,15 : JP WLD
;-------
UPPP LD A,17 : JP WLD
DWWW LD A,18 : JP WLD

ENKE LD A,22 : JP WLD
ESC LD A,23 : JP WLD
KBSCN EX AF,AF' : LD A,42 : JP WLD
USPO LD A,46 : JP WLD
NUSP LD A,47 : JP WLD
;-------
LOAD512 LD A,48 : JP WLD

TENTRY LD DE,ENTRY : LD A,51 : JP WLD
CHTOSEP LD A,52 : JP WLD
;---------------------------------------
MODE25 DB PLX25,PLY25,TRX25,TRY25,SOPX25,SOPY25,MEX25,MEY25,ERX25,ERY25,STX25,STY25
MODE30 DB PLX,PLY,TRX,TRY,SOPX,SOPY,MEX,MEY,ERX,ERY,STX,STY
MODE36 DB PLX36,PLY36,TRX36,TRY36,SOPX36,SOPY36,MEX36,MEY36,ERX36,ERY36,STX36,STY36
;-------
PLWND DB 3+16+128,0
        DB PLX,PLY ; X,Y
        DB PLW,PLH ; W,H
        DB %01111111 ;PAPER+INK
        DB 0
        DW #0000 ;    BUFFER
        DB 2,0 ;      LINES

CUZ DB 1,4
        DB %11110001,0
;-------
MEWND DB 3+128,0
        DB 30,11 ;    X,Y
        DB MEW,MEH ; W,H
        DB %01111111 ;PAPER+INK
        DB 0
        DW #0000 ;    BUFFER
        DB 0,0 ;      LINES

CUZ2 DB 1,2
        DB %11110001,0
;-------
ERWND DB 3+128,0
        DB 23,12 ;    X,Y
        DB ERW,ERH ; W,H
        DB %00101111 ;PAPER+INK
        DB 0
        DW #0000 ;    BUFFER
        DB 0,0 ;      LINES
;-------
STWND DB 3+128,0
        DB 24,12 ;    X,Y
        DB STW,STH ; W,H
        DB %01111111 ;PAPER+INK
        DB 0
        DW #0000 ;    BUFFER
        DB 0,0 ;      LINES
;-------
TRWND DB 5+64+128,0
        DB TRX,TRY ;  X,Y
        DB TRW,TRH ;  W,H
        DB %01111111 ;PAPER+INK
        DB 0
        DW #0000 ;    BUFFER
        DB 0,0 ;      LINES

        DB 1,4
        DB %11110000,0

        DW 0
        DW 0
        DW TRWC

TRWC DB #E,"RESET with BOOT",13
        DB #E,"RESET to TR-DOS",13
        DB #E,"RESET to Basic128",13
        DB #E,"BACK TO COMMANDER",0
;-------
SOPWND DB 3+128,0
        DB SOPX,SOPY ;X,Y
        DB SOPW,SOPH ;W,H
        DB %01001111 ;PAPER+INK
        DB 0
        DW #0000 ;    BUFFER
        DB 0,0 ;      LINES

START_INFO DB "CPU ",#2,"F",#7,#7,"requency: "
        DB #FE
START_FRQ DW FRQ35
        DB " MHz  "

        DB #2,"C",#7,#7,"ache: "
        DB #FE
START_CAC DW AOFF
        DB " ",13

        DB "  ",#2,"M",#7,#7,"emory Lock: "
        DB #FE
START_MEM DW MEM128
        DB "   "
        DB 0

SFRQ DB 0
FRQ35 DB "3.5",0
FRQ70 DB "7.0",0
FRQ14 DB "14",0
FRQ28 DB "14+",0

SMEM DB 1 ;MEM128
MEM512 DB "512 KB",0
MEM128 DB "128 KB",0
MEMAUTO DB "Auto",0
MEM1024 DB "1024 KB",0

SCAC DB 0
AOFF DB "OFF",0
AON DB "ON",0

SRS232 NOP
;-------
BITZ DB %00000001
        DB %00000010
        DB %00000100
        DB %00001000

ZITZ DB %11111110
        DB %11111101
        DB %11111011
        DB %11110111
;-------
; Андрей Карпов (andykarpov) - 2026-12-10 - begin (PR #17)
CHE DB 1 ;0-NemoMaster
        DB 3 ;1-SD1zc
        NOP ;2-SDngs
        NOP ;3-SmucMaster
        NOP ;4-SmucSlave
        DB 2 ;5-NemoSlave
        DB 8 ;6-SD2zc
        DS 5
; Андрей Карпов (andykarpov) - 2026-12-10 - end
;-------
TXT0 DB #E,9,"Mount TRD to:",0
TXT1 DB #E,9,"Mount RS232 to:",0
TXT2 DB #E,9,"Dismounting:",0
TXT3 DB #E,9,"Mount SCL as RAM disk to:",0

TXT4 DB #0B,2,8,"Copying SCL to RAM disk!!!",0
TXT5 DB #0B,3,8,"Mounting TRD to vDOS!!!",0

TNAMEL EQU 16
TNAME DB "No file name... "
TNAMES DS TNAMEL*4,#FF

TE01 DB "This Device is NOT supported!!!",0

MEMES EQU 8
MEME2 EQU MEMES+1
ME01 DB "Drive[A]                     ",13
ME02 DB "Drive[B]                     ",13
ME03 DB "Drive[C]                     ",13
ME04 DB "Drive[D]                     ",0

ME05 DB " <Mount RS-232> ",13
        DB "<Dismount Drive>",0

IDNTL EQU 16
IDNT DB 0,"vTR-DOS MDLn2!",0
;---------------------------------------
SPC DB "   "
RS2 DB "COM"
RAM DB "RAM"
TRD DB "TRD"
SCL DB "SCL"
SINC DB "SINCLAIR"

DRT DB #FF ;0-RS232,1/2-HDD,3-SD(ZC)
        DB #FF ;4-*SD(NGS)
        DB #FF ;5-RAM DISK
        DB #FF ;8-SD2(ZC)

DAHL DS 2
DADE DS 2

DABB DS 2

MCZ NOP
MCC NOP

PGRAMD NOP
EOC NOP

FNAME DS 2 ; File name address
ESTAT NOP ;  Exit State
ENTRY DS 32
PLUGEND
;---------------------------------------
BLKZ EQU ((PLUGEND-PLUGIN)/512)+1
EMU EQU #0200+(BLKZ*512) ; смещение в файле (было #6200)
EMU2 EQU EMU+#4000
;---------------------------------------
        ENT : ORG EMU
        INCBIN "QC320.CCB" ; 1.65: QC 3.20, taken from his binary
;---------------------------------------
        ORG EMU2
        INCBIN "vdos_sjasmplus/emu.bin" ; emu_rw.ccb KOSHI
        ORG EMU2+#4000
        INCBIN "MN3O.CCB"
;---------------------------------------
; Андрей Карпов (andykarpov) - 2026-12-10 - begin (PR #17)
MOUNTER_END
        SAVEBIN "MOUNTER.WMF",0,MOUNTER_END
; Андрей Карпов (andykarpov) - 2026-12-10 - end

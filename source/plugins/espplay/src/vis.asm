;; Spectrum analyzer and L / R peak meters: the levels of AUDIO_GET_VIS (0x9B,
;; the Korochinskiy firmware: 16 bands 40 Hz .. 16 kHz and the peaks of the
;; whole sound of the ESP before its volumes, 0.5 dB steps, 120 = 0 dB), once
;; a frame. The bars rise at once and fall by their height (fast when high),
;; a cap stays 0.5 s over a bar and sinks; the meters fall 1 dB a frame, their
;; peak stays 1 s. A firmware without the command: no analyzer.
;;
;; The bars are 16 x 2 cells in 4 rows, two steps a cell (8 levels, 6 dB
;; each, -48 .. 0 dB), drawn with five glyphs put into chars 1..5 of the font
;; of WC while the window is open (the idea of VGMPLAY.WMF: striped bars).

E_CMD_VIS       equ #9B
E_REG_VIS       equ #10
VIS_LEN         equ 20              ; 16 bands, peak L, peak R, flags, seq
VIS_BANDS       equ 16

Y_METER         equ 13              ; L and R
X_METER         equ 10
W_METER         equ 23              ; cells, two steps each: 46 dB
X_METER_DB      equ X_METER + W_METER + 1
Y_SPEC          equ 16              ; the top row of the bars, 4 rows
X_SPEC          equ 8
W_SPEC          equ VIS_BANDS * 3 - 1

CAP_HOLD        equ 25              ; frames a cap stays
PEAK_HOLD       equ 50              ; frames the peak of a meter stays

PAGE3_PORT      equ #13AF           ; TS-Conf: the page at #C000
FONT_PAGE       equ 1               ; the font of the text mode of WC (as VGMPLAY)
FONT_GLYPHS     equ #C000 + 8       ; chars 1..5
G_HALF          equ 1
G_FULL          equ 2
G_CAPH          equ 3               ; a cap in the upper half
G_CAPL          equ 4               ; in the lower half
G_HCAP          equ 5               ; a half bar with a cap over it

CH_LHALF        equ #DD             ; CP866 left half block
CH_RHALF        equ #DE

CLR_M_GREEN     equ %01110100
CLR_M_YELLOW    equ %01111110
CLR_M_RED       equ %01110010

;; At the start of a track, the window drawn: fresh levels, the glyphs, the labels
vis_start:
    ld hl,vis_state
    ld b,VIS_STATE_LEN
    xor a
.z:
    ld (hl),a
    inc hl
    djnz .z
    ld a,(vis_on)
    or a
    ret z
    ld a,(vis_none)
    or a
    ret nz
    call font_patch
    ld hl,s_vis_l
    ld de,Y_METER*256 + 2
    ld a,CLR_LABEL
    call prn_z
    ld hl,s_vis_r
    ld de,(Y_METER+1)*256 + 2
    ld a,CLR_LABEL
    jp prn_z

;; The window closes: the font of WC back
vis_stop:
    jp font_restore

;; Key A: the analyzer on / off (kept while WC keeps the plugin)
vis_toggle:
    ld a,(vis_on)
    xor 1
    ld (vis_on),a
    jr nz,vis_start
    ; off: the area blank (the glyphs stay till the window closes)
vis_clear:
    ld b,6
    ld d,Y_METER
.row:
    push bc
    push de
    ld hl,s_empty
    ld e,2
    ld c,X_METER_DB + 6 - 2
    ld a,d
    cp Y_SPEC
    jr c,.m
    ld e,X_SPEC
    ld c,W_SPEC
.m:
    ld a,CLR_WIN
    call prn_fld
    pop de
    pop bc
    inc d
    ld a,d
    cp Y_METER + 2
    jr nz,.n
    ld d,Y_SPEC
.n:
    djnz .row
    ret

;; Once a frame
vis_frame:
    ld a,(vis_on)
    or a
    ret z
    ld a,(vis_none)
    or a
    ret nz
    ld a,E_CMD_VIS
    call esp_run
    ret c                           ; no answer this time
    cp E_ST_READY
    jr z,.rd
    cp E_ERR_INV_CMD
    ret nz
    ld a,1                          ; an older firmware: no analyzer
    ld (vis_none),a
    jr vis_clear
.rd:
    ld d,E_REG_VIS
    ld hl,vis_raw
    ld b,VIS_LEN
    call esp_rd
    ld hl,vis_frm
    inc (hl)
    call vis_bars
    call vis_meters
    call vis_draw_bars
    jp vis_draw_meters

;; Levels of the bars: rise at once, fall a step every 1 / 2 / 4 frames
;; (high / middle / low), caps held then sinking a step every 4 frames.
;; IY: (+0) bar, (+16) cap, (+32) hold of a band
vis_bars:
    push iy
    ld iy,vis_lv
    ld hl,vis_raw
    ld b,VIS_BANDS
.band:
    ld a,(hl)
    call band_level                 ; A = 0..8
    ld c,a
    ld a,(iy+0)
    cp c
    jr c,.set                       ; up at once (A = C below)
    jr z,.cap
    ld d,0                          ; down: the frames it waits, as a mask
    cp 6
    jr nc,.fall
    ld d,1
    cp 3
    jr nc,.fall
    ld d,3
.fall:
    ld e,a
    ld a,(vis_frm)
    and d
    jr nz,.cap
    ld a,e
    dec a
    cp c
    jr nc,.keep
.set:
    ld a,c
.keep:
    ld (iy+0),a
.cap:
    ld a,(iy+0)
    cp (iy+VIS_BANDS)
    jr c,.hold
    ld (iy+VIS_BANDS),a             ; the bar reaches the cap: it goes up, held
    ld (iy+VIS_BANDS*2),CAP_HOLD
    jr .next
.hold:
    ld a,(iy+VIS_BANDS*2)
    or a
    jr z,.sink
    dec (iy+VIS_BANDS*2)
    jr .next
.sink:
    ld a,(vis_frm)
    and 3
    jr nz,.next
    dec (iy+VIS_BANDS)
.next:
    inc hl
    inc iy
    djnz .band
    pop iy
    ret

;; A = level of a band (0.5 dB, 120 = 0 dB) -> 0..8 (6 dB a step from -48 dB)
band_level:
    sub 30
    jr c,.zero
    ld c,1
.div:
    sub 12
    jr c,.done
    inc c
    jr .div
.done:
    ld a,c
    cp 9
    ret c
    ld a,8
    ret
.zero:
    xor a
    ret

;; The meters: fall 2 steps (1 dB) a frame. The peak (shown in dB): up at once,
;; down only once a second (to where the bar is then), so the number stays still.
;; IY: (+0) the bar, (+2) its peak, (+4) the hold of the peak
vis_meters:
    push iy
    ld iy,vis_m
    ld hl,vis_raw + VIS_BANDS
    call .one
    inc iy
    inc hl
    call .one
    pop iy
    ret
.one:
    ld a,(hl)
    srl a                           ; dB + 60
    sub 14                          ; dB + 46
    jr nc,.pos
    xor a
.pos:
    cp W_METER*2 + 1
    jr c,.ok
    ld a,W_METER*2
.ok:
    ld c,a
    ld a,(iy+0)
    sub 2
    jr nc,.f
    xor a
.f:
    cp c
    jr nc,.m
    ld a,c
.m:
    ld (iy+0),a
    cp (iy+2)
    jr c,.ph
    ld (iy+2),a
    ld (iy+4),PEAK_HOLD
    ret
.ph:
    dec (iy+4)
    ret nz
    ld (iy+2),a                     ; the hold is over: the peak = the bar now, held again
    ld (iy+4),PEAK_HOLD
    ret

;; 4 rows of 16 bars
vis_draw_bars:
    ld c,3                          ; the row from the bottom: 3 = the top
    ld d,Y_SPEC
.row:
    push bc
    push de
    ld a,c
    add a,a
    ld (vis_lo),a                   ; the level at the foot of this row
    ld hl,vis_lv
    ld de,vbuf
    ld b,VIS_BANDS
.band:
    push bc
    push hl
    ld a,(hl)                       ; L
    ld bc,VIS_BANDS
    add hl,bc
    ld c,(hl)                       ; C (cap)
    ld b,a
    call cell_glyph
    ld (de),a
    inc de
    ld (de),a
    inc de
    ld a,' '
    ld (de),a
    inc de
    pop hl
    inc hl
    pop bc
    djnz .band
    pop de
    pop bc
    push bc
    push de
    ld hl,row_colours
    ld a,3
    sub c
    add a,l
    ld l,a
    jr nc,$+3
    inc h
    ld a,(hl)
    ld hl,vbuf
    ld e,X_SPEC
    ld bc,W_SPEC
    call prn
    pop de
    pop bc
    inc d
    dec c
    jp p,.row
    ret

;; B = bar, C = cap, (vis_lo) = the foot of the row -> A = char (HL lost)
cell_glyph:
    ld a,(vis_lo)
    ld h,a
    ; fill: full if B >= lo + 2, half if B == lo + 1
    ld a,b
    sub h
    jr c,.f0
    jr z,.f0
    cp 1
    ld l,G_HALF
    jr z,.cap
    ld l,G_FULL
    jr .cap
.f0:
    ld l,' '
.cap:
    ; a cap: C > B and lo < C <= lo + 2
    ld a,b
    cp c
    jr nc,.out
    ld a,c
    sub h
    jr c,.out
    jr z,.out
    cp 3
    jr nc,.out
    cp 1
    ld a,G_CAPL
    ret z
    ld a,l
    cp G_HALF
    ld a,G_HCAP
    ret z
    ld a,G_CAPH
    ret
.out:
    ld a,l
    ret

row_colours: db %01111010, %01111110, %01111100, %01110100    ; top .. bottom

;; L and R: 23 cells of half blocks, green / yellow / red; the dB of the peak
vis_draw_meters:
    ld hl,vis_m
    ld d,Y_METER
    call .one
    ld hl,vis_m + 1
    ld d,Y_METER + 1
.one:
    push de
    ld b,(hl)                       ; m
    inc hl : inc hl
    ld c,(hl)                       ; peak
    push bc
    ; the cells
    ld hl,vbuf
    ld e,2                          ; the level that fills cell 0
.cell:
    ld a,b
    cp e
    ld a,CH_FULL
    jr nc,.put
    ld a,b
    inc a
    cp e
    ld a,CH_LHALF
    jr z,.put
    ld a,' '
.put:
    ld (hl),a
    inc hl
    inc e
    inc e
    ld a,e
    cp W_METER*2 + 2
    jr c,.cell
    pop bc
    pop de
    push bc
    push de
    ld hl,vbuf
    ld e,X_METER
    ld bc,16
    ld a,CLR_M_GREEN
    call prn
    pop de
    push de
    ld hl,vbuf + 16
    ld e,X_METER + 16
    ld bc,5
    ld a,CLR_M_YELLOW
    call prn
    pop de
    push de
    ld hl,vbuf + 21
    ld e,X_METER + 21
    ld bc,2
    ld a,CLR_M_RED
    call prn
    pop de
    pop bc
    ; "-25dB" of the peak, "-inf" at 0
    ld b,c
    ld hl,s_vis_inf
    ld a,b
    or a
    jr z,.db
    push de
    ld de,tbuf
    ld a,W_METER*2
    sub b
    jr z,.p0                        ; 0 dB: no sign
    push af
    ld a,'-'
    ld (de),a
    inc de
    pop af
.p0:
    ld l,a
    ld h,0
    call utoa16
    ld a,'d' : ld (de),a : inc de
    ld a,'B' : ld (de),a : inc de
    xor a
    ld (de),a
    pop de
    ld hl,tbuf
.db:
    ld e,X_METER_DB
    ld c,6
    ld a,CLR_TIME
    jp prn_fld

;; The glyphs into the font of WC; its own chars kept
font_patch:
    ld a,(vis_patched)
    or a
    ret nz
    ld hl,glyphs
    ld de,vis_fsave
    call font_swap
    ld a,1
    ld (vis_patched),a
    ret

font_restore:
    ld a,(vis_patched)
    or a
    ret z
    xor a
    ld (vis_patched),a
    ld hl,vis_fsave
    ld de,vis_fsave             ; back only
;; HL = the new chars 1..5 (40 bytes); DE = where the old ones go (DE = HL:
;; only back). The font page at #C000 with the interrupts off (WC draws there).
font_swap:
    di
    ld bc,PAGE3_PORT
    in a,(c)
    push af
    ld a,FONT_PAGE
    out (c),a
    push hl
    or a
    sbc hl,de
    pop hl
    jr z,.back
    push hl
    ld hl,FONT_GLYPHS
    ld bc,40
    ldir                            ; the font -> DE
    pop hl
.back:
    ld de,FONT_GLYPHS
    ld bc,40
    ldir                            ; HL -> the font
    pop af
    ld bc,PAGE3_PORT
    out (c),a
    ei
    ret

glyphs:
    db 0, 0, 0, 0, #FF, 0, #FF, 0               ; G_HALF
    db #FF, 0, #FF, 0, #FF, 0, #FF, 0           ; G_FULL
    db #FF, #FF, 0, 0, 0, 0, 0, 0               ; G_CAPH
    db 0, 0, 0, 0, #FF, #FF, 0, 0               ; G_CAPL
    db #FF, #FF, 0, 0, #FF, 0, #FF, 0           ; G_HCAP

s_vis_l:    db "L",0
s_vis_r:    db "R",0
s_vis_inf:  db " -inf",0

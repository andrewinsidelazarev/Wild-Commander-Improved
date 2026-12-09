;; ESPPLAY.WMF - Wild Commander plugin that plays MP3, WAV, Ogg Vorbis, FLAC,
;; AAC and M4A, and play lists of them (.m3u, .m3u8, .pls), on the ESP32 of TS-Conf (ZiFi32 with the audio stream player,
;; ESP_CMD_AUDIO_*): the plugin reads the file and pushes it over the SPI, the
;; ESP decodes it and mixes it into its sound output.
;;
;; Build: sjasmplus --inc=src src/main.asm  ->  build/ESPPLAY.WMF (build.ps1)

    DEFINE ESPPLAY_VERSION "1.3.0i"

CPU_CLOCK       equ 2           ; TURBOPL: 0 = 3.5, 1 = 7, 2 = 14 MHz
SEEK_SEC        equ 10          ; seconds per <- / ->
SEEK_WAIT       equ 15          ; a URL: frames without a key before the seek goes out
VOL_STEP        equ 4           ; 2 dB
VOL_START       equ 8           ; -4 dB
ERR_FRAMES      equ 100         ; an error of the ESP stays on the screen 2 s

    include "wcdefs.asm"
    include "../../../CORE32_FILEX_API.ASM"

    OUTPUT "build/ESPPLAY.WMF"

;; ---------------------------------------------------------------------------
;; Plugin header, 512 bytes (plugin system #10)
;; ---------------------------------------------------------------------------
    ORG 0
header:
    ds 16                                   ; +0
    db "WildCommanderMDL"                   ; +16
    db #10                                  ; +32 format version
    db 0                                    ; +33
    db 1                                    ; +34 pages
    db 0                                    ; +35 page at #8000
    db 0, (code_end - #8000 + 511) / 512    ; +36 block: page 0, 512-byte sectors
    ds 5*2                                  ;     no more blocks
    ds 15                                   ; +48
    db 0                                    ; +63 run by ENTER and F3
    db "MP3", "WAV", "OGG", "FLA", "AAC", "M4A", "M3U", "PLS" ; +64 extensions (FLA: .flac, M3U: .m3u8 too)
    ds 24*3
    db 0                                    ; +160
    dd #FFFFFFFF                            ; +161 any file size
name_start:
    db "ZiFi32 Audio Player v", ESPPLAY_VERSION     ; +165 name, 32 chars
    ds 32 - ($ - name_start), ' '
    db #05                                  ; +197 also from F10 and Shift+F3
    ds 6                                    ; +198 F2 / F4 text (unused)
viewer_start:
    db "Play on ESP32"                      ; +204 Shift+F3 menu, 24 chars
    ds 24 - ($ - viewer_start), ' '
    ds 512 - ($ - header)
    ASSERT $ == 512

;; ---------------------------------------------------------------------------
;; Code, page 0 at #8000
;; ---------------------------------------------------------------------------
    ORG #8000

;; IN: A = call type, DEHL = file size, BC = file name, IX = panel,
;;     DE' = files in the panel, HL' = this file's number (from 1)
entry:
    ld (entry_sp),sp
    ld (panel_ix),ix
    ld (file_size),hl
    ld (file_size+2),de
    ld (name_ptr),bc
    exx
    ld (wc_count),de
    ld (wc_index),hl
    exx
    ld (call_type),a
    or a
    jr z,.byext
    cp 4
    jr z,.byext                 ; chosen in the Shift+F3 menu
    ; from the F10 menu: show what the ESP answers
    call probe
    call diag
    xor a                       ; WCX_ESC
    ret
.byext:
    xor a
    ld (no_urlfile),a           ; AUDIO_URL_FILE tried again at every start
    ld (vis_none),a             ; AUDIO_GET_VIS too
    ld (vis_patched),a
    ; copy the name before any WC call can move it
    ld hl,(name_ptr)
    ld de,fname
    ld bc,255
.name:
    ld a,(hl)
    ld (de),a
    or a
    jr z,.named
    inc hl
    inc de
    dec bc
    ld a,b
    or c
    jr nz,.name
    xor a
    ld (de),a
.named:
    ld hl,fname                 ; the FENTRY of READ_AT (rd_rewind)
    ld de,main_ent + 1
    ld bc,256
    ldir
    xor a
    ld (main_ent),a             ; a file
    call probe
    jr nc,.found
    call diag                   ; say why
    ld a,(call_type)
    or a
    ld a,WCX_NOTMINE            ; Enter: WC opens its Shift+F3 menu
    ret z
    xor a                       ; WCX_ESC
    ret
.found:
    call pl_check               ; a play list: its entries one after the other
    jr z,play_file
    jr nc,play_file
    ld a,EXIT_ESC               ; no entries: say so, back to WC
    ld (exit_req),a
    ld hl,s_pl_empty
    jp pl_fail

;; One file: the one WC passed, or entry pl_idx of the play list
play_file:
    ld a,(pl_mode)
    or a
    jr z,.one
    call pl_open
    jp c,pl_over
.one:
    ; code and data stay loaded between runs: set everything up again
    xor a
    ld (paused),a
    ld (eof),a
    ld (err_wait),a
    ld (exit_req),a
    ld (fcnt),a
    ld (urlfile),a
    ld (urlprobe),a
    ld (seek_wait),a
    ld (ur_state),a
    ld (ur_seeked),a
    ld (ur_fix),a
    ld (ur_br),a
    ld (ur_br+1),a
    ld hl,wnd_tpl
    ld de,wnd
    ld bc,WND_SIZE
    ldir
    ld a,(WC_HEI)
    ld b,a
    sub WIN_H
    srl a
    ld (wnd+3),a
    ld a,(90 - WIN_W) / 2       ; the 36-line mode is 90 columns wide
    ld c,a
    ld a,b
    cp 36
    jr z,.wx
    ld c,(80 - WIN_W) / 2
.wx:
    ld a,c
    ld (wnd+2),a

    xor a
    ld (esp_fmt_shown),a
    ; the window at once, before the network and the ESP (a URL may take seconds)
    xor a
    ld (id3_found),a
    ld (fmt_ok),a
    ld (esp_fmt),a
    ld hl,0
    ld (bps),hl
    ld (total_sec),hl
    ld (audio_start),hl
    ld (audio_start+2),hl
    ld (f_title),a              ; no tags unless an MP3 has them
    ld (f_artist),a
    ld (f_aartist),a
    ld (f_album),a
    ld (f_year),a
    ld (f_track),a
    ld (f_genre),a
    ld (esp_base),hl            ; and nothing of the stream before (time, format, Buf)
    ld hl,esp_st
    ld b,ESP_ST_LEN
.clst:
    ld (hl),a
    inc hl
    djnz .clst
    call entry_title            ; the title of the play list meanwhile
    ld a,1
    ld (starting),a
    WCALL WCF_GEDPL
    call ui_draw_all
    ld a,(radio)
    or a
    jr z,.file
    call esp_url                ; a URL of the play list: the ESP reads it
    jr .go
.file:
    call esp_start
.go:
    push af
    xor a
    ld (starting),a
    pop af
    jr nc,.started
    push af
    ld ix,wnd                   ; the window off before the message
    WCALL WCF_RRESB
    pop af
    call diag                   ; the ESP refused the stream: say what it answered
    xor a                       ; WCX_ESC
    ret
.started:
    call rd_init
    ; tags and frames: MP3 only; the others go to the ESP from byte 0
    ld a,(esp_fmt)
    cp A_FMT_MP3
    jr z,.mp3
    ld hl,(file_size) : ld (alen),hl
    ld hl,(file_size+2) : ld (alen+2),hl
    jr .seekst
.mp3:
    call id3_parse
    ; alen = file_size - audio_start, kept if no frame is found
    ld hl,(file_size) : ld bc,(audio_start) : or a : sbc hl,bc : ld (alen),hl
    ld hl,(file_size+2) : ld bc,(audio_start+2) : sbc hl,bc : ld (alen+2),hl
    jr nc,.alen
    ld hl,0
    ld (alen),hl
    ld (alen+2),hl
    ld hl,(file_size) : ld (audio_start),hl
    ld hl,(file_size+2) : ld (audio_start+2),hl
.alen:
    call mpeg_scan
.seekst:
    call entry_title
    ld hl,(audio_start)
    ld de,(audio_start+2)
    call rd_seek

    call ui_fill                ; the tags and the stream now known
    call vis_start
    call keys_up                ; the ENTER that started us must be released
    ld hl,(WC_TMN)
    ld (last_tmn),hl

;; ---------------------------------------------------------------------------
main_loop:
    ei
    ld a,(exit_req)
    or a
    jp nz,do_exit
    ld a,(paused)
    ld b,a
    ld a,(radio)                ; radio: nothing to send
    or b
    ld b,a
    ld a,(eof)
    or b
    jr nz,.idle
    call feed
    jr nc,.idle
    ld a,1
    ld (eof),a
    call ui_status
.idle:
    ld hl,(WC_TMN)
    ld de,(last_tmn)
    or a
    sbc hl,de
    jr z,main_loop
    add hl,de
    ld (last_tmn),hl
    call keys
    call frame_tick
    jr main_loop

;; No title in the tags: the one of the play list entry
entry_title:
    ld a,(pl_mode)
    or a
    ret z
    ld a,(f_title)
    or a
    ret nz
    ld a,(pe_title)
    or a
    ret z
    ld hl,pe_title
    ld de,f_title
    ld bc,FLD_LEN + 1
    ldir
    ld a,1
    ld (id3_found),a
    ret

;; Once per frame: redraw a part of the window, watch the end of the track
frame_tick:
    call esp_tick
    call vis_frame
    ld a,(urlprobe)
    or a
    call nz,url_probe
    ld a,(urlfile)
    or a
    jr z,.radio
    call url_tick               ; a file from a URL: no titles of a station
    jr .meta
.radio:
    ld a,(radio)
    or a
    call nz,esp_meta
.meta:
    ld hl,fcnt
    inc (hl)
    ld a,(hl)
    cp 5
    call z,ui_buf
    ld a,(fcnt)
    cp 10
    jr c,.end
    xor a
    ld (fcnt),a
    call ui_prog
.end:
    call esp_fmt_update         ; the stream line once the ESP knows the format
    ld a,(eof)
    or a
    ret z
    call esp_end                ; once: the ESP plays out what it holds
    ld a,(esp_ended)
    or a
    ret z
    ld a,EXIT_END
    ld (exit_req),a
    ret

;; Push as much of the buffer to the ESP as it has room for.
;; OUT: CF = 1 when the whole file has been sent
feed:
    IFDEF STRESS
    ; the test build: up to 64 PUSHes of STRESS bytes a frame (the SPI
    ; handshake of the ESP a hundred times as often as in playback)
    ld a,64
    ld (stress_n),a
.st:
    call feed1
    ret c
    ld hl,stress_n
    dec (hl)
    jr nz,.st
    or a
    ret
feed1:
    ENDIF
    call esp_free               ; HL = bytes the ESP takes, 0..BUFSZ
    ld a,h : or l
    ret z
    IFDEF STRESS
    ld de,STRESS
    or a
    sbc hl,de
    add hl,de
    jr c,.cap
    ex de,hl
.cap:
    ENDIF
    ld (feed_max),hl
.again:
    ld hl,(buf_len)
    ld de,(rd_off)
    or a
    sbc hl,de
    jr nz,.have
    call rd_refill
    jr nz,.again
    scf
    ret
.have:
    ex de,hl                    ; DE = bytes left in the buffer
    ld hl,(feed_max)
    or a
    sbc hl,de
    add hl,de
    jr c,.n                     ; HL = min(free, left)
    ex de,hl
.n:
    ld b,h
    ld c,l
    ld hl,(rd_off)
    push hl
    add hl,bc
    ld (rd_off),hl
    pop hl
    ld de,BUF
    add hl,de
    ld d,b
    ld e,c
    push bc
    call esp_push
    pop bc
    jr nc,.sent
    ld hl,(rd_off)              ; refused: send it again later
    or a
    sbc hl,bc
    ld (rd_off),hl
.sent:
    or a
    ret

;; Find the ESP and its player, at 14 MHz (the SPI of TS-Conf runs at any clock)
;; OUT: CF = 1 if there is none
probe:
    ld bc,CPU_CLOCK             ; B = 0: set the clock
    WCALL WCF_TURBOPL
    jp esp_detect

;; Wait until Enter, Space and Esc are up, at most KEYS_UP_FRAMES: the key that
;; started the player (or closed a window) must not act again. Not WCF_USPO: it
;; waits for ALL keys and for ever, and a key WC took as held (its release lost)
;; froze the player there before its first PUSH (window drawn, --:--, Buf 0%,
;; no key answered), seen at an automatic switch to the next file.
KEYS_UP_FRAMES  equ 25

keys_up:
    ld b,KEYS_UP_FRAMES
.loop:
    push bc
    call key_enter : jr nz,.held
    call key_space : jr nz,.held
    call key_esc   : jr nz,.held
    pop bc
    ret
.held:
    pop bc
    ld de,(WC_TMN)
.frame:
    ei
    ld hl,(WC_TMN)
    or a
    sbc hl,de
    jr z,.frame
    djnz .loop
    ret

;; Wait for Esc, Enter, Space or a letter
wait_key:
    call keys_up
.loop:
    ei
    call key_esc   : ret nz
    call key_enter : ret nz
    call key_space : ret nz
    call key_char  : ret nz
    jr .loop

;; ---------------------------------------------------------------------------
;; Keys, polled once per frame
;; ---------------------------------------------------------------------------
keys:
    call key_esc   : jp nz,.esc
    call key_space : jp nz,.next
    call key_enter : jp nz,.next
    call key_bspc  : jp nz,.prev
    call key_left  : jp nz,seek_back
    call key_right : jp nz,seek_fwd
    call key_up    : jp nz,vol_up
    call key_down  : jp nz,vol_down
    call key_char
    ret z
    cp 'p' : jr z,.prev
    cp 's' : jr z,pause
    cp '+' : jp z,vol_up
    cp '=' : jp z,vol_up
    cp '-' : jp z,vol_down
    cp 'a' : jp z,vis_toggle
    ret
.esc:
    ld a,EXIT_ESC
    jr .set
.next:
    ld a,EXIT_NEXT
    jr .set
.prev:
    ld a,EXIT_PREV
.set:
    ld (exit_req),a
    ret

pause:
    ld a,(paused)
    xor 1
    ld (paused),a
    call esp_pause
    call ui_status
    jp ui_prog

vol_up:
    ld a,(vol)
    sub VOL_STEP
    jr nc,vol_set
    xor a
    jr vol_set
vol_down:
    ld a,(vol)
    add a,VOL_STEP
    jr c,.max
    cp #FE
    jr c,vol_set
.max:
    ld a,#FE
vol_set:
    ld (vol),a
    call esp_volume
    jp ui_dec

;; ---------------------------------------------------------------------------
;; Seeking: SEEK_SEC seconds from the time the ESP has played; the byte offset
;; in proportion: audio_start + t * alen / total_sec. Not for Ogg (the ESP
;; says what it can seek) or without a length.
;; ---------------------------------------------------------------------------
;; OUT: CF = 1 no seek
esp_can_seek:
    ld a,(esp_st + ST_FLAGS)
    and A_FLAG_SEEKABLE
    scf
    ret z
    ld hl,(total_sec)
    ld a,h : or l
    scf
    ret z
    or a
    ret

;; OUT: HL = seconds played (0 if not known)
esp_now:
    call esp_elapsed
    ld a,h : and l
    inc a
    ret nz
    ld hl,0
    ret

seek_fwd:
    call esp_can_seek
    ret c
    call seek_from
    ld bc,SEEK_SEC
    add hl,bc
    ld bc,(total_sec)
    or a
    sbc hl,bc
    add hl,bc
    jr c,seek_go
    ld a,EXIT_NEXT              ; past the end: the next file
    ld (exit_req),a
    ret

seek_back:
    call esp_can_seek
    ret c
    call seek_from
    ld bc,SEEK_SEC
    or a
    sbc hl,bc
    jr nc,seek_go
    ld hl,0
;; HL = seconds: at once in a file of WC; a URL gathers the keys first (every
;; seek there is a new HTTP request of the ESP, seconds to the sound)
seek_go:
    ld a,(urlfile)
    or a
    jr z,esp_seek_to
    ld (seek_t),hl
    ld a,SEEK_WAIT
    ld (seek_wait),a
    jp ui_prog

;; OUT: HL = the time a seek starts from: the one gathered, or the time played
seek_from:
    ld a,(seek_wait)
    or a
    jr z,esp_now
    ld hl,(seek_t)
    ret

;; HL = seconds
esp_seek_to:
    ld (seek_dst),hl
    ld (step),hl                ; t
    ; q = alen / total, r = alen % total
    ld hl,(alen) : ld (dvd),hl
    ld hl,(alen+2) : ld (dvd+2),hl
    ld bc,(total_sec)
    call div32_16
    ld (tmpw),hl                ; r
    ld hl,(dvd) : ld (m32),hl
    ld hl,(dvd+2) : ld (m32+2),hl
    ld bc,(step)
    call mul32_16               ; DEHL = q * t
    ld (ppos),hl
    ld (ppos+2),de
    ld hl,(tmpw) : ld (m32),hl
    ld hl,0 : ld (m32+2),hl
    ld bc,(step)
    call mul32_16               ; DEHL = r * t
    call st_dvd
    ld bc,(total_sec)
    call div32_16               ; (dvd) = r * t / total
    ld hl,(ppos) : ld bc,(dvd) : add hl,bc
    ex de,hl
    ld hl,(ppos+2) : ld bc,(dvd+2) : adc hl,bc
    ex de,hl
    ld bc,(audio_start) : add hl,bc
    ex de,hl
    ld bc,(audio_start+2) : adc hl,bc
    ex de,hl
    push hl
    push de
    call esp_flush              ; DEHL = the file offset of the next data
    pop de
    pop hl
    ret c                       ; no answer
    cp E_ST_READY
    ret nz                      ; refused: the time stays
    ld bc,(seek_dst)
    ld (esp_base),bc
    ld a,(urlfile)
    or a
    jr nz,.url                  ; the ESP reads from the offset itself
    call rd_seek
    xor a
    ld (eof),a
    jr .shown
.url:
    xor a
    ld (ur_state),a             ; the rate from a new point
    inc a
    ld (ur_seeked),a
.shown:
    call ui_status
    jp ui_prog

;; OUT: DEHL = bytes played, from audio_start: sent minus what the ESP holds
;; (a URL: POS of the ESP, the byte its decoder takes next)
play_pos:
    ld a,(urlfile)
    or a
    jr z,.wc
    ld hl,(esp_st + ST_POS)
    ld de,(esp_st + ST_POS + 2)
    jr .as
.wc:
    call rd_tell
    ld bc,(esp_st + ST_BUFFERED) : or a : sbc hl,bc
    ex de,hl
    ld bc,(esp_st + ST_BUFFERED + 2) : sbc hl,bc
    ex de,hl
    jr c,.zero
.as:
    ld bc,(audio_start) : or a : sbc hl,bc
    ex de,hl
    ld bc,(audio_start+2) : sbc hl,bc
    ex de,hl
    ret nc
.zero:
    ld hl,0
    ld d,h
    ld e,l
    ret


;; ---------------------------------------------------------------------------
;; Leave the plugin
;; ---------------------------------------------------------------------------
EXIT_ESC        equ 1
EXIT_NEXT       equ 2
EXIT_END        equ 3
EXIT_PREV       equ 4

do_exit:
    ld a,(exit_req)
    cp EXIT_END
    call nz,esp_stop            ; stop the sound unless the track played out
    call vis_stop               ; the font of WC back
    ld ix,wnd
    WCALL WCF_RRESB
    ; a play list: the next / previous entry, Esc or its end back to WC
    ld a,(pl_mode)
    or a
    jr z,exit_panel
    ld a,(exit_req)
    cp EXIT_ESC
    jr z,exit_panel
    cp EXIT_PREV
    jr z,.prev
    ld hl,(pl_idx)
    inc hl
    ld (pl_idx),hl
    jr .again
.prev:
    ld hl,(pl_idx)
    ld a,h : or l
    jr z,.again                 ; the first one again
    dec hl
    ld (pl_idx),hl
.again:
    ld sp,(entry_sp)
    jp play_file
;; The list is over: as the end of a file
pl_over:
    ld a,EXIT_END
    ld (exit_req),a
exit_panel:
    ld a,(exit_req)
    cp EXIT_PREV
    ld b,WCX_PREV
    jr z,.ret
    cp EXIT_ESC
    ld b,WCX_ESC
    jr z,.ret
    ; next track, unless this is the last file of the panel
    ld hl,(wc_index)
    ld de,(wc_count)
    or a
    sbc hl,de
    ld b,WCX_ESC
    jr nc,.ret
    ld b,WCX_NEXT
.ret:
    ld a,b
    ld sp,(entry_sp)
    ret

    include "wc.asm"
    include "esp.asm"
    include "math.asm"
    include "reader.asm"
    include "id3.asm"
    include "mpeg.asm"
    include "ui.asm"
    include "playlist.asm"
    include "wifi.asm"
    include "vis.asm"

;; Kept while WC keeps the plugin loaded: the volume of the last track, the analyzer on
vol         db VOL_START
vis_on      db 1

code_end:
    ds (512 - ($ & 511)) & 511
    OUTEND

;; ---------------------------------------------------------------------------
;; Variables and buffers: not in the file, set up at run time
;; ---------------------------------------------------------------------------
    ORG code_end                ; right after the code (the padding of the file is loaded here too)
vars:
entry_sp    ds 2
starting    ds 1                ; the window is up, the ESP has not taken the stream yet
; vis.asm
vis_none    ds 1                ; the firmware has no AUDIO_GET_VIS
vis_patched ds 1                ; chars 1..5 of the WC font are the bar glyphs
vis_lo      ds 1
vis_raw     ds VIS_LEN
vis_state:
vis_lv      ds VIS_BANDS        ; bars 0..8
vis_cap     ds VIS_BANDS
vis_hold    ds VIS_BANDS
vis_m       ds 2                ; meters 0..46
vis_mp      ds 2                ; their peaks
vis_mh      ds 2
vis_frm     ds 1
VIS_STATE_LEN equ $ - vis_state
vis_fsave   ds 40
vbuf        ds W_SPEC
call_type   ds 1
panel_ix    ds 2
name_ptr    ds 2
wc_count    ds 2
wc_index    ds 2
file_size   ds 4
file_pos    ds 4
buf_base    ds 4
buf_len     ds 2
rd_off      ds 2
seek_tgt    ds 4
fx_blk      ds FILEX_BLOCK_SIZE     ; FILEX READ_AT (reader.asm)
esp_ans     ds 1
paused      ds 1
eof         ds 1
err_wait    ds 1
exit_req    ds 1
fcnt        ds 1
feed_max    ds 2
last_tmn    ds 2
step        ds 4
ppos        ds 4
tmpw        ds 2
tmpb        ds 1
dvd         ds 4
m32         ds 4
utoa_st     ds 1
; ESP: the state block of AUDIO_GET_STATE (registers #10..#38)
esp_st      ds 41
ST_STATE    equ 0
ST_FMT      equ 1
ST_CHANNELS equ 2
ST_FLAGS    equ 3
ST_FREE     equ 4
ST_RATE     equ 8
ST_PLAYED   equ 12
ST_TOTAL    equ 16
ST_BUFFERED equ 20
ST_UNDER    equ 24
ST_ERROR    equ 26
ST_BITS     equ 27
ST_BITRATE  equ 28
ST_META     equ 32
ST_LENGTH   equ 33                  ; AUDIO_URL_FILE: the file size (other firmware: other data)
ST_POS      equ 37
ESP_ST_LEN  equ 41
esp_fmt     ds 1
esp_wtry    ds 1
stress_n    ds 1
fault_n     ds 1
fault_on    ds 1
esp_xcmd    ds 1
radio       ds 1                ; the entry is a URL: the ESP reads it
urlfile     ds 1                ; ... by AUDIO_URL_FILE (a file: seek, its end)
urlprobe    ds 1                ; ... file or stream not known yet
no_urlfile  ds 1                ; the ESP has no AUDIO_URL_FILE: radio only
seek_wait   ds 1                ; frames until the gathered seek of a URL goes out
seek_t      ds 2                ; its time
seek_dst    ds 2
ur_state    ds 1                ; url_rate: 1 = its point (ur_p0, ur_t0) taken
ur_seeked   ds 1                ; a seek came: no tag size any more
ur_fix      ds 1                ; the rate is a bitrate of the MP3 table: kept
ur_p0       ds 4                ; bytes taken * 50 at ur_t0
ur_t0       ds 2
ur_br       ds 2                ; bytes per second measured, 0 not yet
meta_seen   ds 1
meta_len    ds 1
wf_in       ds 1
wf_len      ds 1
wf_size     ds 2
wf_ssid     ds 33
wf_pass     ds 64
; play list
pl_mode     ds 1                ; 0, PL_M3U, PL_PLS
rd_entry    ds 1                ; the stream is on a list entry
pl_size     ds 4
pl_idx      ds 2
pl_count    ds 2
pl_found    ds 2
pl_want     ds 2
pl_hit      ds 1
pl_bom      ds 1
lptr        ds 2
rt_src      ds 2
esp_ended   ds 1
esp_sent_end ds 1
esp_fmt_shown ds 1
esp_base    ds 2
esp_tmp4    ds 6
; ID3
id3_found   ds 1
id3_ver     ds 1
id3_flg     ds 1
tag_unsync  ds 1
v4_all_unsync ds 1
frame_unsync ds 1
prev_raw    ds 1
prev_f      ds 1
fflag2      ds 1
fid         ds 4
tag_end     ds 4
frame_left  ds 4
rt_dst      ds 2
rt_max      ds 1
rt_len      ds 1
; MPEG
audio_start ds 4
alen        ds 4
fmt_ok      ds 1
is_vbr      ds 1
scan_cnt    ds 2
cand        ds 4
h1          ds 1
h2          ds 1
h3          ds 1
m_ver       ds 1
m_lay       ds 1
m_bri       ds 1
m_sri       ds 1
m_pad       ds 1
m_mode      ds 1
m_br        ds 2
m_sr        ds 2
m_spf       ds 2
m_flen      ds 2
m_frames    ds 4
bps         ds 2
total_sec   ds 2
tmp4        ds 4
; text
wnd         ds 16
tbuf        ds 16
linebuf     ds 80
fmtbuf      ds 80
fname       ds 256
f_title     ds FLD_LEN+1
f_artist    ds FLD_LEN+1
f_aartist   ds FLD_LEN+1
f_album     ds FLD_LEN+1
f_year      ds 5
f_track     ds 9
f_genre     ds 21
pe_title    ds FLD_LEN+1
lstbuf      ds 24
pe_buf      ds 257              ; FENTRY: flag, path, 0
main_ent    ds 257              ; FENTRY of the file WC passed: flag 0, its name, 0
    ALIGN 256
lbuf        ds 256              ; a line of the list (pl_line: at xx00)
vars_end:
    ASSERT vars_end <= BUF

BUF         equ #B800
    ASSERT BUF + BUFSZ <= #C000

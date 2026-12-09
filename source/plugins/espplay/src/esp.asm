;; The audio stream player of ZiFi32 (ESP_CMD_AUDIO_*, pentevo/esp32/doc/
;; esp32-audio.md of tslabs/zx-evo), over the SPI of TS-Conf (#77 chip
;; select, #57 data), the register protocol as in the esp32 lib of ft812sdk.
;; The ESP decodes MP3, WAV, FLAC and Ogg Vorbis and buffers 512 KB of the
;; stream.

SPI_DATA        equ #57
SPI_CTRL        equ #77
SPI_ESP_ON      equ #13
SPI_ESP_OFF     equ #03

SPI_WR_REGS     equ #01
SPI_RD_REGS     equ #02
SPI_WR_DATA     equ #03
SPI_W_END       equ #07

E_REG_COMMAND   equ #00
E_REG_STATUS    equ #01
E_REG_PARAM     equ #02         ; AUDIO_FORMAT / AUDIO_PARAM
E_REG_SIZE      equ #03         ; DATA_SIZE, 4 bytes
E_REG_OFFSET    equ #07         ; DATA_OFFSET, 4 bytes
E_REG_STATE     equ #10         ; state block #10..#30

E_CMD_GET_VER   equ #02
E_CMD_SET_URL   equ #18
E_CMD_URL       equ #98
E_CMD_META      equ #99
E_CMD_URLFILE   equ #9A         ; a file from the URL: HTTP ranges, seek, its end
E_REG_STR_SIZE  equ #02
E_REG_STR_DATA  equ #03
E_CMD_START     equ #90
E_CMD_PUSH      equ #91
E_CMD_END       equ #92
E_CMD_FLUSH     equ #93
E_CMD_PAUSE     equ #94
E_CMD_VOLUME    equ #95
E_CMD_STOP      equ #96
E_CMD_STATE     equ #97

E_ST_IDLE       equ #00
E_ST_READY      equ #01
E_ST_BUSY       equ #02
E_ST_M2S        equ #03
E_ERR_INV_CMD   equ #80

; AUDIO_ST_*
A_ST_IDLE       equ 0
A_ST_WAIT       equ 1
A_ST_PLAY       equ 2
A_ST_DRAIN      equ 3
A_ST_ENDED      equ 4
A_ST_ERROR      equ 5

; AUDIO_FMT_*
A_FMT_AUTO      equ 0
A_FMT_WAV       equ 1
A_FMT_MP3       equ 2
A_FMT_OGG       equ 3
A_FMT_FLAC      equ 4
A_FMT_AAC       equ 5
A_FMT_M4A       equ 6

A_FLAG_SEEKABLE equ #01
M2S_WAITS       equ 4           ; esp_wait rounds for the M2S of a PUSH
WEND_TRIES      equ 3           ; W_END sent again while the ESP stays in M2S
A_FLAG_RADIO    equ #08
A_FLAG_CONNECT  equ #10
A_FLAG_FILE     equ #20

;; ---------------------------------------------------------------------------
;; SPI primitives

esp_cs_on:
    ld a,SPI_ESP_ON
    out (SPI_CTRL),a
    ret

esp_cs_off:
    ld a,SPI_ESP_OFF
    out (SPI_CTRL),a
    ret

;; D = register, E = value
esp_wr8:
    call esp_cs_on
    ld a,SPI_WR_REGS : out (SPI_DATA),a
    ld a,d : out (SPI_DATA),a
    in a,(SPI_DATA)             ; dummy
    ld a,e : out (SPI_DATA),a
    jr esp_cs_off

;; D = register, HL = 4 bytes
esp_wr32:
    call esp_cs_on
    ld a,SPI_WR_REGS : out (SPI_DATA),a
    ld a,d : out (SPI_DATA),a
    in a,(SPI_DATA)
    ld bc,4*256 + SPI_DATA
    otir
    jr esp_cs_off

;; D = register -> A
esp_rd8:
    call esp_cs_on
    ld a,SPI_RD_REGS : out (SPI_DATA),a
    ld a,d : out (SPI_DATA),a
    in a,(SPI_DATA)             ; dummy
    in a,(SPI_DATA)             ; dummy
    in a,(SPI_DATA)
    push af
    call esp_cs_off
    pop af
    ret

;; D = register, HL = buffer, B = bytes
esp_rd:
    call esp_cs_on
    ld a,SPI_RD_REGS : out (SPI_DATA),a
    ld a,d : out (SPI_DATA),a
    in a,(SPI_DATA)
    in a,(SPI_DATA)
    ld c,SPI_DATA
    inir
    jr esp_cs_off

;; A = command: COMMAND = A, STATUS = IDLE
esp_cmd:
    ld e,a
    call esp_cs_on
    ld a,SPI_WR_REGS : out (SPI_DATA),a
    xor a : out (SPI_DATA),a    ; E_REG_COMMAND
    in a,(SPI_DATA)
    ld a,e : out (SPI_DATA),a
    xor a : out (SPI_DATA),a    ; STATUS = E_ST_IDLE
    jr esp_cs_off

;; Wait while the status is IDLE or BUSY (or M2S with C = 1: after W_END).
;; OUT: A = status; CF = 1 on a timeout (about 1 s at 14 MHz)
esp_wait:
    ld hl,0
.loop:
    push hl
    push bc
    ld d,E_REG_STATUS
    call esp_rd8
    pop bc
    pop hl
    cp E_ST_IDLE
    jr z,.more
    cp E_ST_BUSY
    jr z,.more
    cp E_ST_M2S
    jr nz,.done
    bit 0,c
    jr z,.done
.more:
    dec hl
    ld a,h : or l
    jr nz,.loop
    ld a,E_ST_BUSY
    scf
    ret
.done:
    or a
    ret

;; A = command, run to its status. OUT: A = status, CF = 1 timeout
esp_run:
    call esp_cmd
    ld c,0
    jr esp_wait

;; A = command with E = its parameter (AUDIO_FORMAT / AUDIO_PARAM)
esp_run_p:
    push af
    ld d,E_REG_PARAM
    call esp_wr8
    pop af
    jr esp_run

;; The state block (#10..#2B) into esp_st
esp_rd_state:
    ld d,E_REG_STATE
    ld hl,esp_st
    ld b,ESP_ST_LEN
    jr esp_rd

;; ---------------------------------------------------------------------------
;; The player's calls

;; Find the ESP and its audio player.
;; OUT: CF = 1 if there is none; esp_ans = the status GET_STATE answered
esp_detect:
    xor a
    ld (esp_ended),a
    ld a,E_CMD_STATE
    call esp_run
    ld (esp_ans),a
    ret c
    cp E_ST_READY
    ret z
    scf
    ret

;; A = attenuation, 0.5 dB steps (0 full, #FE silence; as a VS1053)
esp_volume:
    ld e,a
    ld a,E_CMD_VOLUME
    jp esp_run_p

;; A new stream, the format from the file name (fname)
;; OUT: CF = 1 refused
esp_start:
    call ext_fmt
    ld (esp_fmt),a
    xor a
    ld (esp_ended),a
    ld (esp_sent_end),a
    ld (esp_base),a
    ld (esp_base+1),a
    ld a,(esp_fmt)
    ld e,a
    ld a,E_CMD_START
    call esp_run_p
    ld (esp_ans),a              ; for the window if refused
    ret c
    cp E_ST_READY
    scf
    ret nz
    ld a,(vol)
    call esp_volume
    call esp_rd_state
    or a
    ret

;; Radio: the URL in pe_buf + 1 to the ESP (SET_URL), then AUDIO_URL
;; OUT: CF = 1 refused
esp_radio:
    call url_prep
    ret c
esp_radio_cmd:
    ld e,A_FMT_AUTO             ; the format from Content-Type
    ld a,E_CMD_URL
    call esp_run_p
    ld (esp_ans),a
    ret c
    cp E_ST_READY
    scf
    ret nz
    ld a,(vol)
    call esp_volume
    call esp_rd_state
    or a
    ret

;; A URL of the play list: AUDIO_URL_FILE first (a file: HTTP ranges, seek, the
;; end of the file is the end of the track); a firmware without it: radio
;; (AUDIO_URL). Whether the URL is a file or a stream is known once the ESP has
;; the headers (url_probe). OUT: CF = 1 refused
esp_url:
    ld a,(no_urlfile)
    or a
    jr nz,esp_radio
    call url_prep
    ret c
    ld hl,0                     ; from byte 0: a FLUSH of the entry before
    ld (esp_tmp4),hl            ; left its offset in the register
    ld (esp_tmp4+2),hl
    ld d,E_REG_OFFSET
    ld hl,esp_tmp4
    call esp_wr32
    ld e,A_FMT_AUTO
    ld a,E_CMD_URLFILE
    call esp_run_p
    ld (esp_ans),a
    ret c
    cp E_ERR_INV_CMD
    jr nz,.ans
    ld a,1
    ld (no_urlfile),a           ; an older firmware: radio from now on
    jr esp_radio_cmd
.ans:
    cp E_ST_READY
    scf
    ret nz
    ld a,1
    ld (urlfile),a
    ld (urlprobe),a
    ld a,(vol)
    call esp_volume
    call esp_rd_state
    or a
    ret

;; The URL in pe_buf + 1 to the ESP (SET_URL); the stream variables set up
;; OUT: CF = 1 not taken
url_prep:
    xor a
    ld (esp_fmt),a              ; told by the ESP
    ld (esp_ended),a
    ld (esp_sent_end),a
    ld (esp_base),a
    ld (esp_base+1),a
    ld (meta_seen),a
    call net_up                 ; no network: the one of /zifi/gopher.ini
    ld hl,pe_buf + 1
    call strlen                 ; BC = length
    ld d,b
    ld e,c
    ld hl,pe_buf + 1
    ld a,E_CMD_SET_URL
    call esp_send
    ld a,E_ST_BUSY              ; not taken: as a refused START
    ld (esp_ans),a
    ret                         ; CF of esp_send

;; A URL started by AUDIO_URL_FILE, once a frame until it is known: a length =
;; a file; data or sound without one = a stream (radio): AUDIO_URL instead, for
;; its titles and its reconnects
url_probe:
    ld a,(esp_st + ST_STATE)
    cp A_ST_ERROR
    jr z,.over                  ; esp_fmt_update says why
    ld hl,(esp_st + ST_LENGTH)
    ld a,h : or l
    ld hl,(esp_st + ST_LENGTH + 2)
    or h : or l
    jr nz,.file
    ld a,(esp_st + ST_STATE)
    cp A_ST_PLAY
    jr nc,.stream               ; PLAY, DRAIN, ENDED without a length
    ld hl,(esp_st + ST_BUFFERED)
    ld a,h : or l
    ld hl,(esp_st + ST_BUFFERED + 2)
    or h : or l
    ret z                       ; no headers yet
.stream:
    xor a
    ld (urlfile),a
    ld (urlprobe),a
    ld (esp_fmt_shown),a
    call esp_radio
    ret nc
    ld a,EXIT_END               ; refused: the next entry
    ld (exit_req),a
    ret
.file:
    ld hl,(esp_st + ST_LENGTH) : ld (alen),hl
    ld hl,(esp_st + ST_LENGTH + 2) : ld (alen+2),hl
    call url_name
.over:
    xor a
    ld (urlprobe),a
    ret

;; fname = the last part of the path of the URL (no query, %XX decoded, UTF-8
;; or CP1251 to CP866): the File: line
url_name:
    ld hl,pe_buf + 1
    ld de,0                     ; after the last '/'
.scan:
    ld a,(hl)
    or a
    jr z,.got
    cp '?'
    jr z,.got
    inc hl
    cp '/'
    jr nz,.scan
    ld d,h
    ld e,l
    jr .scan
.got:
    ld a,d : or e
    ret z
    ld a,(de)
    or a
    ret z                       ; ends with '/': the URL stays
    cp '?'
    ret z
    ld hl,lbuf
.copy:
    ld a,(de)
    or a
    jr z,.end
    cp '?'
    jr z,.end
    cp '%'
    jr nz,.put
    push de
    inc de
    ld a,(de)
    call hexnib
    jr c,.bad
    add a,a : add a,a : add a,a : add a,a
    ld c,a
    inc de
    ld a,(de)
    call hexnib
    jr c,.bad
    or c
    pop bc                      ; the saved place, not needed
    jr .put
.bad:
    pop de
    ld a,'%'
.put:
    ld (hl),a
    inc hl
    inc de
    jr .copy
.end:
    ld (hl),0
    ld hl,lbuf
    ld de,fname
    ld b,255
    call pl_conv
    ld hl,fname
    ld de,Y_FILE*256 + X_VAL
    ld c,W_VAL
    ld a,CLR_VALUE
    jp prn_fld

;; A = a hex digit -> A = 0..15; CF = 1 not one
hexnib:
    sub '0'
    jr c,.no
    cp 10
    ccf
    ret nc                      ; 0..9
    add a,'0'
    or #20
    sub 'a'
    jr c,.no
    cp 6
    jr nc,.no
    add a,10                    ; CF = 0
    ret
.no:
    scf
    ret

;; A file from a URL, once a frame: a gathered seek goes out after SEEK_WAIT
;; frames without a key; the byte rate (url_rate); the end of the track
url_tick:
    ld a,(seek_wait)
    or a
    jr z,.nowait
    dec a
    ld (seek_wait),a
    jr nz,.nowait
    ld hl,(seek_t)
    call esp_seek_to
.nowait:
    ld a,(fcnt)
    cp 3
    call z,url_rate
    ld a,(esp_st + ST_STATE)
    cp A_ST_ENDED
    ret nz
    ld a,EXIT_END               ; not AUDIO_END: it would cut the file
    ld (exit_req),a
    ret

;; A file from a URL, every 10 frames: the byte rate. The average bitrate of the
;; ESP (bytes the decoder took per second of sound since the start or the
;; seek, without the read-ahead of dr_mp3) counts the tags before the audio too
;; (509 kbit/s for an MP3 of 320 with a cover of 300 KB); POS of the ESP jumps
;; by that read-ahead (up to 64 KB: 186..214 kbit/s for 192 in 1.2.0). So two
;; points of the bytes taken = average * time, 4 s and 12 s+ into the sound (in
;; units of 4 bytes): the rate = their difference / the time between (the tags
;; cancel out). MP3 near a
;; bitrate of its table (3 %): that one, kept for the track (CBR; seeks too).
;; Before any seek the tags = the bytes at the first point minus the sound to
;; it; then alen = LENGTH - audio_start: the length and the seek count frames.
url_rate:
    ld a,(ur_fix)
    or a
    ret nz
    ld a,(esp_st + ST_STATE)
    cp A_ST_PLAY
    ret nz
    ld a,(seek_wait)
    or a
    ret nz
    ; ticks of 1/50 s played since the start or the seek
    ld hl,(esp_st + ST_RATE + 2)
    ld a,h : or l
    ret nz
    ld hl,(esp_st + ST_RATE) : ld (dvd),hl
    ld hl,0 : ld (dvd+2),hl
    ld bc,50
    call div32_16
    ld bc,(dvd)
    ld a,b : or c
    ret z
    ld hl,(esp_st + ST_PLAYED) : ld (dvd),hl
    ld hl,(esp_st + ST_PLAYED + 2) : ld (dvd+2),hl
    call div32_16
    ld hl,(dvd+2)
    ld a,h : or l
    ret nz
    ld hl,(dvd)
    ld (step),hl                ; T
    ld a,(ur_state)
    or a
    jr nz,.rate
    ld de,200
    or a
    sbc hl,de
    ret c                       ; the first point 4 s in
    call .bytes
    ret z
    ld (ur_p0),hl : ld (ur_p0+2),de
    ld hl,(step) : ld (ur_t0),hl
    ld a,1
    ld (ur_state),a
    ret
.rate:
    ld de,(ur_t0)
    or a
    sbc hl,de
    ret c
    ld de,400
    or a
    sbc hl,de
    add hl,de
    ret c                       ; 8 s at least
    ld (tmpw),hl                ; dT
    call .bytes
    ret z
    ld bc,(ur_p0) : or a : sbc hl,bc : ld (dvd),hl
    ex de,hl
    ld bc,(ur_p0+2) : sbc hl,bc : ld (dvd+2),hl
    ret c
    ld bc,(tmpw)
    call div32_16               ; bytes per second / 4
    ld hl,(dvd+2)
    ld a,h : or l
    ret nz
    ld hl,(dvd)
    ld a,h : or l
    ret z
    ld a,h
    cp #40
    ret nc                      ; over 65535 bytes per second
    add hl,hl : add hl,hl
    ld (ur_br),hl
    ld a,(esp_st + ST_FMT)
    cp A_FMT_MP3
    ret nz
    call ur_snap
    ; no seek yet: the tags before the audio = bytes at T0 - rate * T0
    ld a,(ur_seeked)
    or a
    ret nz
    ld hl,(ur_br)
    srl h : rr l : srl h : rr l
    ld (m32),hl
    ld hl,0 : ld (m32+2),hl
    ld bc,(ur_t0)
    call mul32_16
    ld b,h : ld c,l
    ld hl,(ur_p0) : or a : sbc hl,bc : ld (dvd),hl
    ld hl,(ur_p0+2) : sbc hl,de : ld (dvd+2),hl
    jr c,.none
    ld bc,50
    call div32_16               ; tags / 4
    ld hl,dvd
    sla (hl) : inc hl : rl (hl) : inc hl : rl (hl) : inc hl : rl (hl)
    ld hl,dvd
    sla (hl) : inc hl : rl (hl) : inc hl : rl (hl) : inc hl : rl (hl)
    ld hl,(dvd) : ld (tmp4),hl
    ld hl,(dvd+2) : ld (tmp4+2),hl
    ld a,h : or l
    jr nz,.tag
    ld a,(tmp4+1)
    cp #80
    jr nc,.tag                  ; under 32 KB: none (the error of the points)
.none:
    ld hl,0
    ld (tmp4),hl
    ld (tmp4+2),hl
.tag:
    ld hl,(esp_st + ST_LENGTH) : ld bc,(tmp4) : or a : sbc hl,bc : ld (alen),hl
    ld hl,(esp_st + ST_LENGTH + 2) : ld bc,(tmp4+2) : sbc hl,bc : ld (alen+2),hl
    ret c                       ; (alen stays: past the end)
    ld hl,(tmp4) : ld (audio_start),hl
    ld hl,(tmp4+2) : ld (audio_start+2),hl
    ret

;; DEHL = bytes taken * 50 / 4 = the average of the ESP (bit/s) / 32 * T (step);
;; Z unknown or over 2 Mbit/s (a big tag early on)
.bytes:
    ld a,(esp_st + ST_BITRATE + 3)
    or a
    jr nz,.none0
    ld a,(esp_st + ST_BITRATE + 2)
    cp #20
    jr nc,.none0
    ld hl,(esp_st + ST_BITRATE + 1)
    ld a,(esp_st + ST_BITRATE)
    srl h : rr l : rra
    srl h : rr l : rra
    srl h : rr l : rra
    srl h : rr l : rra
    srl h : rr l : rra
    ld h,l
    ld l,a
    ld a,h : or l
    ret z
    ld (m32),hl
    ld hl,0 : ld (m32+2),hl
    ld bc,(step)
    call mul32_16
    or 1                        ; NZ
    ret
.none0:
    xor a
    ret

;; MP3: ur_br within 3 % of a bitrate of the table (MPEG-1 by the sample rate
;; >= 32 kHz, else MPEG-2 / 2.5 layer III) -> that one, and ur_fix
ur_snap:
    ld hl,br_v1l3 + 2
    ld a,(esp_st + ST_RATE + 2)
    or a
    jr nz,.tab
    ld a,(esp_st + ST_RATE + 1)
    cp #7D                      ; 32000 = #7D00
    jr nc,.tab
    ld hl,br_v2l23 + 2
.tab:
    ld b,14
.loop:
    ld e,(hl) : inc hl
    ld d,(hl) : inc hl
    push hl
    push bc
    ld h,d : ld l,e             ; kbit/s * 125 = bytes/s (kbit/s * 128 - 3 * kbit/s)
    add hl,hl : add hl,hl : add hl,hl : add hl,hl
    add hl,hl : add hl,hl : add hl,hl
    or a
    sbc hl,de : sbc hl,de : sbc hl,de
    ld (tmp4),hl
    ld de,(ur_br)
    or a
    sbc hl,de
    jr nc,.abs
    ex de,hl                    ; |table - measured|
    ld hl,0
    or a
    sbc hl,de
.abs:
    ex de,hl                    ; DE = the difference
    ld hl,(tmp4)
    srl h : rr l : srl h : rr l : srl h : rr l
    srl h : rr l : srl h : rr l ; table / 32
    or a
    sbc hl,de
    jr c,.next
    jr z,.next
    ld hl,(tmp4)
    ld (ur_br),hl
    ld a,1
    ld (ur_fix),a
    pop bc
    pop hl
    ret
.next:
    pop bc
    pop hl
    djnz .loop
    ret

;; Radio: a new station name / title (META_SEQ changed): into fname / f_title
;; and on the screen. Called once a frame.
esp_meta:
    ld a,(esp_st + ST_META)
    ld hl,meta_seen
    cp (hl)
    ret z
    ld (hl),a
    ld e,0                      ; the station
    call .get
    jr z,.title
    ld hl,lbuf
    ld de,fname
    ld b,W_VAL
    call pl_conv
    ld hl,fname
    ld de,Y_FILE*256 + X_VAL
    ld c,W_VAL
    ld a,CLR_VALUE
    call prn_fld
.title:
    ld e,1
    call .get
    ld hl,lbuf
    ld de,f_title
    ld b,FLD_LEN
    call pl_conv
    ld hl,f_title
    ld de,Y_TITLE*256 + X_VAL
    ld c,W_VAL
    ld a,CLR_VALUE
    jp prn_fld
;; E = 0 / 1 -> lbuf (0-terminated); Z if empty
.get:
    ld a,E_CMD_META
    call esp_run_p
    ld d,E_REG_STR_SIZE
    call esp_rd8
    cp 57
    jr c,.len
    ld a,56
.len:
    ld (meta_len),a
    or a
    jr z,.term
    ld b,a
    ld d,E_REG_STR_DATA
    ld hl,lbuf
    call esp_rd
.term:
    ld a,(meta_len)
    ld e,a
    ld d,0
    ld hl,lbuf
    add hl,de
    ld (hl),0
    ld a,e
    or a
    ret

;; Stop the sound (leaving the player)
esp_stop:
    ld a,E_CMD_STOP
    jp esp_run

;; DEHL = file offset of the next data: drop what the ESP holds (seek)
esp_flush:
    ld (esp_tmp4),hl
    ld (esp_tmp4+2),de
    ld d,E_REG_OFFSET
    ld hl,esp_tmp4
    call esp_wr32
    xor a
    ld (esp_ended),a
    ld (esp_sent_end),a
    ld a,E_CMD_FLUSH
    call esp_run
    push af
    call esp_rd_state
    pop af                      ; A = the status of FLUSH, CF = 1 no answer
    ret

;; A = 1 pause / 0 go on
esp_pause:
    ld e,a
    ld a,E_CMD_PAUSE
    jp esp_run_p

;; The whole file is sent: play out
esp_end:
    ld a,(esp_sent_end)
    or a
    ret nz
    inc a
    ld (esp_sent_end),a
    ld a,E_CMD_END
    jp esp_run

;; OUT: HL = bytes the next PUSH may take: FREE of the ESP, at most BUFSZ
esp_free:
    ld hl,(esp_st + ST_FREE + 2)
    ld a,h : or l
    ld hl,BUFSZ
    ret nz                          ; >= 64 KB
    ld de,(esp_st + ST_FREE)
    or a
    sbc hl,de
    ex de,hl
    ret nc                          ; FREE <= BUFSZ: FREE
    ld hl,BUFSZ
    ret

;; OUT: A = how full the ESP's 512 KB buffer is, 0..128
esp_fill:
    ld hl,(esp_st + ST_BUFFERED + 1)    ; / 256
    ld a,(esp_st + ST_BUFFERED + 3)
    or a
    ld a,128
    ret nz
    ld a,(esp_st + ST_BUFFERED + 2)
    cp 8
    ld a,128
    ret nc                              ; >= 512 KB
    srl h : rr l                        ; / 4096 -> 0..127
    srl h : rr l
    srl h : rr l
    srl h : rr l
    ld a,l
    ret

;; HL = data, DE = bytes (1..BUFSZ): AUDIO_PUSH
;; OUT: CF = 1 if the ESP refused it (the caller keeps the data)
esp_push:
    ld a,E_CMD_PUSH
;; A = a command that takes DATA_SIZE bytes by a host DMA write (PUSH, SET_URL)
esp_send:
    ld (esp_xcmd),a
    push hl
    push de
    IFDEF FAULT
    ; the test build: every FAULT-th PUSH loses all its W_ENDs, the plugin gives
    ; up and sends the block again (what a W_END the ESP missed leads to)
    ld hl,fault_n
    dec (hl)
    jr nz,.nof
    ld (hl),FAULT
    ld a,1
    ld (fault_on),a
.nof:
    ENDIF
    ld (esp_tmp4),de
    ld hl,0
    ld (esp_tmp4+2),hl
    ld d,E_REG_SIZE
    ld hl,esp_tmp4
    call esp_wr32
    ld a,(esp_xcmd)
    call esp_cmd
    ; M2S may come late (the receiver task of the ESP was seen to arm its DMA
    ; after more than one esp_wait, ~0.6 s): wait up to M2S_WAITS of them
    ld b,M2S_WAITS
.m2s:
    push bc
    ld c,0
    call esp_wait
    pop bc
    jr nc,.got
    djnz .m2s
    scf
.got:
    pop de
    pop hl
    ; no M2S in time: the ESP may arm its DMA a moment later and then wait for
    ; this data for ever (a new PUSH can not get M2S again): send it anyway
    jr c,.blind
    cp E_ST_M2S
    jr nz,.fail                 ; refused (INV_STATE, INV_SIZE ...)
    ld a,WEND_TRIES
    jr .tries
.blind:
    ; sent without M2S: an M2S after the W_END may be of a PUSH queued behind
    ; (the next one), not this one: no second W_END
    ld a,1
.tries:
    ld (esp_wtry),a
.send:
    push de
    call esp_cs_on
    ld a,SPI_WR_DATA : out (SPI_DATA),a
    in a,(SPI_DATA)             ; dummy
    in a,(SPI_DATA)             ; dummy
    pop de
    ld c,SPI_DATA
    ld a,e
    or a
    jr z,.pages
    ld b,a
    otir                        ; the part below 256
.pages:
    ld a,d
    or a
    jr z,.pad
    ld b,0
.page:
    otir                        ; 256 bytes
    dec d
    jr nz,.page
.pad:
    ; the DMA of the ESP takes words: zeros up to a multiple of 4 (the ESP
    ; keeps DATA_SIZE bytes of it)
    ld a,(esp_tmp4)
    neg
    and 3
    jr z,.sent
    ld b,a
    xor a
.z:
    out (SPI_DATA),a
    djnz .z
.sent:
    call esp_cs_off
.wend:
    IFDEF FAULT
    ld a,(fault_on)
    or a
    jr z,.nofault
    ld a,E_ST_M2S               ; this W_END lost: the status stays M2S
    jr .lostw
.nofault:
    ENDIF
    call esp_cs_on
    ld a,SPI_W_END : out (SPI_DATA),a
    in a,(SPI_DATA)
    call esp_cs_off
    ld c,1                      ; M2S counts as busy until the W_END is taken
    call esp_wait
    jr nc,.ended
    ; still M2S: the ESP has the data but missed the W_END (seen on the board
    ; after minutes: every later PUSH then lagged one behind): send it again.
    ; A timeout of esp_wait says BUSY: the status itself is read again
    ld d,E_REG_STATUS
    call esp_rd8
.lostw:
    cp E_ST_M2S
    jr nz,.fail
    ld hl,esp_wtry
    dec (hl)
    jr nz,.wend
    jr .fail
.ended:
    push af
    call esp_rd_state
    pop af
    cp E_ST_READY
    jr nz,.fail
    or a
    ret
.fail:
    IFDEF FAULT
    xor a
    ld (fault_on),a
    ENDIF
    call esp_rd_state
    scf
    ret

;; Once per frame: the state of the ESP
esp_tick:
    ld a,E_CMD_STATE
    call esp_run
    ret c
    call esp_rd_state
    ld a,(esp_st + ST_STATE)
    cp A_ST_ENDED
    jr z,.ended
    cp A_ST_ERROR
    ret nz
.ended:
    ld a,1
    ld (esp_ended),a
    ret

;; Elapsed seconds: esp_base + played / rate, or the time of a seek being
;; gathered. OUT: HL (#FFFF: not known)
esp_elapsed:
    ld a,(seek_wait)
    or a
    jr z,.played
    ld hl,(seek_t)
    ret
.played:
    ld hl,(esp_st + ST_RATE)
    ld a,h : or l
    ld hl,#FFFF
    ret z
    ld a,(esp_st + ST_RATE + 2)         ; rates above 65535 Hz: both / 4
    or a
    ld hl,(esp_st + ST_PLAYED) : ld (dvd),hl
    ld hl,(esp_st + ST_PLAYED + 2) : ld (dvd+2),hl
    ld bc,(esp_st + ST_RATE)
    jr z,.div
    ld hl,(esp_st + ST_RATE + 1)        ; rate / 4 (rate < 2^18)
    ld a,(esp_st + ST_RATE)
    srl h : rr l : rra
    srl h : rr l : rra
    ld b,l
    ld c,a
    ld hl,dvd+3
    srl (hl) : dec hl : rr (hl) : dec hl : rr (hl) : dec hl : rr (hl)
    ld hl,dvd+3
    srl (hl) : dec hl : rr (hl) : dec hl : rr (hl) : dec hl : rr (hl)
.div:
    call div32_16
    ld hl,(dvd)
    ld bc,(esp_base)
    add hl,bc
    ret

;; Total seconds from the ESP: total / rate (WAV, FLAC), else the file length /
;; the bitrate (AAC). OUT: HL, CF = 1 not known
esp_total:
    ld hl,(esp_st + ST_TOTAL)
    ld a,h : or l
    ld hl,(esp_st + ST_TOTAL + 2)
    or h : or l
    jr z,esp_total_br
    ld hl,(esp_st + ST_TOTAL) : ld (dvd),hl
    ld hl,(esp_st + ST_TOTAL + 2) : ld (dvd+2),hl
    ld bc,(esp_st + ST_RATE)
    ld a,(esp_st + ST_RATE + 2)
    or a
    jr z,.div
    ld hl,(esp_st + ST_RATE + 1)
    ld a,(esp_st + ST_RATE)
    srl h : rr l : rra
    srl h : rr l : rra
    ld b,l
    ld c,a
    ld hl,dvd+3
    srl (hl) : dec hl : rr (hl) : dec hl : rr (hl) : dec hl : rr (hl)
    ld hl,dvd+3
    srl (hl) : dec hl : rr (hl) : dec hl : rr (hl) : dec hl : rr (hl)
.div:
    ld a,b : or c
    scf
    ret z
    call div32_16
    ld hl,(dvd)
    or a
    ret

;; alen / (bitrate / 8). OUT: HL seconds, CF = 1 no bitrate
esp_total_br:
    call esp_byterate
    scf
    ret z
    ld b,h
    ld c,l
    ld hl,(alen) : ld (dvd),hl
    ld hl,(alen+2) : ld (dvd+2),hl
    call div32_16
    ld hl,(dvd+2)
    ld a,h : or l
    scf
    ret nz                      ; over 65535 s
    ld hl,(dvd)
    or a
    ret

;; OUT: HL = bitrate / 8 (bytes per second, at most 65535), Z if not known; a
;; file from a URL: only the rate of url_rate (12 s after the start), not the
;; one of the ESP (it counts the tags too)
esp_byterate:
    ld a,(urlfile)
    or a
    jr z,esp_br_esp
    ld hl,(ur_br)
    ld a,h : or l
    ret
;; the average of the ESP alone
esp_br_esp:
    ld hl,(esp_st + ST_BITRATE + 1)     ; bitrate / 256 (< 2^24 / 256)
    ld a,(esp_st + ST_BITRATE)
    srl h : rr l : rra
    srl h : rr l : rra
    srl h : rr l : rra
    ld h,l                              ; (bitrate / 8) = l:a after 3 shifts of h:l:a
    ld l,a
    ld a,h : or l
    ret

;; The format from the extension of fname: A = A_FMT_*
ext_fmt:
    ld hl,fname
    ld de,0                     ; DE = after the last '.'
.scan:
    ld a,(hl)
    or a
    jr z,.got
    inc hl
    cp '.'
    jr nz,.scan
    ld d,h
    ld e,l
    jr .scan
.got:
    ld a,d : or e
    ld a,A_FMT_AUTO
    ret z
    ex de,hl
    ld a,(hl) : or #20 : ld b,a
    inc hl
    ld a,(hl) : or #20 : ld c,a
    inc hl
    ld a,(hl) : or #20 : ld e,a
    ld a,b
    cp 'm' : jr nz,.a4
    ld a,c
    cp '4'                      ; .m4a
    ld a,A_FMT_M4A
    ret z
    ld a,A_FMT_MP3 : ret
.a4:
    cp 'a' : jr nz,.w
    ld a,A_FMT_AAC : ret
.w: cp 'w' : jr nz,.o
    ld a,A_FMT_WAV : ret
.o: cp 'o' : jr nz,.f
    ld a,A_FMT_OGG : ret
.f: cp 'f' : jr nz,.x
    ld a,A_FMT_FLAC : ret
.x: ld a,A_FMT_AUTO
    ret

;; Firmware version into DE, "ZiFi32 a.b.c, API n": OUT: DE at the 0
esp_ver:
    push de
    ld a,E_CMD_GET_VER
    call esp_run
    ld d,#02                    ; ESP_REG_API, FEAT (2), VER0..2
    ld hl,esp_tmp4
    ld b,6
    call esp_rd
    pop de
    ld hl,s_e_ver
    call sapp
    ld a,(esp_tmp4+3)
    call .dec
    ld a,'.' : ld (de),a : inc de
    ld a,(esp_tmp4+4)
    call .dec
    ld a,'.' : ld (de),a : inc de
    ld a,(esp_tmp4+5)
    call .dec
    ld hl,s_e_api
    call sapp
    ld a,(esp_tmp4)
    call .dec
    xor a
    ld (de),a
    ret
.dec:
    ld l,a
    ld h,0
    jp utoa16

s_e_ver:    db "ZiFi32 ",0
s_e_api:    db ", API ",0

;; ---------------------------------------------------------------------------
;; The window

;; Once per frame from frame_tick: when the ESP has opened the stream, the
;; stream line and the length; a failure of the ESP: say it, then go on.
esp_fmt_update:
    ld a,(esp_st + ST_STATE)
    cp A_ST_ERROR
    jr z,.err
    ld a,(esp_fmt_shown)
    or a
    jr nz,.again
    ld a,(esp_st + ST_FMT)
    or a
    ret z
    ld a,1
    ld (esp_fmt_shown),a
    ld a,(esp_fmt)
    cp A_FMT_MP3
    ret z                       ; MP3: the line and the length of mpeg_scan
    call esp_total
    jr c,.line
    ld (total_sec),hl
.line:
    call build_fmt
    ld hl,fmtbuf
    ld de,Y_FMT*256 + 2
    ld c,WIN_W - 3
    ld a,CLR_VALUE
    call prn_fld
    jp ui_total
.again:
    ; AAC / M4A: the length follows the average bitrate of the ESP (every 10 frames)
    ld a,(fcnt)
    or a
    ret nz
    ld a,(urlfile)
    or a
    jr z,.notfile
    call ui_status              ; "Connecting" at a seek or a reconnect, gone after
    jr .len                     ; the length from the ESP (MP3: no frame scan here)
.notfile:
    ld a,(radio)
    or a
    jr z,.aac
    call ui_status              ; radio: "Connecting", the bitrate
    jr .line
.aac:
    ld a,(esp_st + ST_FMT)
    cp A_FMT_AAC
    jr z,.len
    cp A_FMT_M4A
    ret nz
.len:
    call esp_total
    ret c
    ld de,(total_sec)
    or a
    sbc hl,de
    ret z
    add hl,de
    ld (total_sec),hl
    jr .line                    ; the bitrate of the stream line too
.err:
    ld a,(esp_fmt_shown)
    cp 2
    jr z,.wait
    ld a,2
    ld (esp_fmt_shown),a
    xor a
    ld (err_wait),a
    ld de,fmtbuf
    ld hl,s_e_net
    ld a,(esp_st + ST_ERROR)
    cp #C2
    jr z,.netx
    ld hl,s_e_fail
.netx:
    call sapp
    ld a,(esp_st + ST_ERROR)
    call hex8
    xor a
    ld (de),a
    ld hl,fmtbuf
    ld de,Y_FMT*256 + 2
    ld c,WIN_W - 3
    ld a,CLR_VALUE
    jp prn_fld
.wait:
    ld hl,err_wait              ; on the screen a while, then the next file
    inc (hl)
    ld a,(hl)
    cp ERR_FRAMES
    ret c
    ld a,EXIT_END
    ld (exit_req),a
    ret

;; Stream line of WAV / FLAC / Ogg: "FLAC  44.1 kHz  16 bit  Stereo"; DE = fmtbuf
esp_build_fmt:
    ld a,(esp_st + ST_FMT)
    or a
    ld hl,s_e_wait
    jr z,.name
    ld hl,s_e_wav
    cp A_FMT_WAV
    jr z,.name
    ld hl,s_e_ogg
    cp A_FMT_OGG
    jr z,.name
    ld hl,s_e_flac
    cp A_FMT_FLAC
    jr z,.name
    ld hl,s_e_aac
    cp A_FMT_AAC
    jr z,.name
    ld hl,s_e_m4a
    cp A_FMT_M4A
    jr z,.name
    ld hl,s_e_mp3
.name:
    call sapp
    ld a,(esp_st + ST_FMT)
    or a
    jp z,.end
    ld hl,s_2sp
    call sapp
    ; "128 kbps  " when the ESP knows the bitrate (AAC)
    push de
    call esp_byterate
    pop de
    jr z,.rate
    push de
    ld (dvd),hl
    ld hl,0
    ld (dvd+2),hl
    ld bc,125                   ; bytes per second / 125 = kbps
    call div32_16
    pop de
    ld hl,(dvd)
    call utoa16
    ld hl,s_kbps2
    call sapp
.rate:
    ; rate in kHz: rate / 1000, two decimals, trailing zeros dropped
    push de
    ld hl,(esp_st + ST_RATE) : ld (dvd),hl
    ld hl,(esp_st + ST_RATE + 2) : ld (dvd+2),hl
    ld bc,1000
    call div32_16
    ld c,10
    call div16_8                ; HL = hundredths 0..99
    ld a,l
    ld (tmpb),a
    pop de
    ld hl,(dvd)
    call utoa16
    ld a,(tmpb)
    or a
    jr z,.khz
    ld b,a
    ld a,'.'
    ld (de),a
    inc de
    ld a,b
    ld c,'0'-1
.t:
    inc c
    sub 10
    jr nc,.t
    add a,10+'0'
    ex de,hl
    ld (hl),c
    inc hl
    ex de,hl
    cp '0'
    jr z,.khz
    ld (de),a
    inc de
.khz:
    ld hl,s_khz
    call sapp
    ld a,(esp_st + ST_BITS)
    or a
    jr z,.ch
    ld l,a
    ld h,0
    call utoa16
    ld hl,s_e_bit
    call sapp
.ch:
    ld a,(esp_st + ST_CHANNELS)
    ld hl,s_m3                  ; Mono
    cp 1
    jr z,.chn
    ld hl,s_m0                  ; Stereo
    cp 2
    jr z,.chn
    ld l,a
    ld h,0
    call utoa16
    ld hl,s_e_ch
.chn:
    call sapp
.end:
    xor a
    ld (de),a
    ret

;; What the ESP answered, then wait for a key (from the F10 menu, or when it
;; has no player). IN: CF from probe (1 = none)
diag:
    push af
    ld hl,inf_tpl
    ld de,wnd
    ld bc,WND_SIZE
    ldir
    ld a,(WC_HEI)
    ld b,a
    sub INF_H
    srl a
    ld (wnd+3),a
    ld c,(80 - INF_W) / 2
    ld a,b
    cp 36
    jr nz,.wx
    ld c,(90 - INF_W) / 2
.wx:
    ld a,c
    ld (wnd+2),a
    WCALL WCF_GEDPL
    ld ix,wnd
    WCALL WCF_PRWOW
    ld hl,s_head
    ld de,0*256 + (INF_W - S_HEAD_LEN) / 2
    ld bc,S_HEAD_LEN
    ld a,CLR_HEAD
    call prn
    ; "ESP32 answer: #01"
    ld de,linebuf
    ld hl,s_e_ans
    call sapp
    ld a,(esp_ans)
    call hex8
    xor a
    ld (de),a
    ld hl,linebuf
    ld de,2*256 + 2
    ld a,CLR_VALUE
    call prn_z
    pop af
    push af
    ld hl,s_e_ok
    jr nc,.why
    ld a,(esp_ans)
    ld hl,s_e_old
    cp E_ERR_INV_CMD
    jr z,.why
    ld hl,s_e_none
    cp #FF
    jr z,.why
    ld hl,s_e_odd
.why:
    ld de,3*256 + 2
    ld a,CLR_VALUE
    call prn_z
    pop af
    jr c,.key
    ld de,linebuf
    ld hl,s_d_fw
    call sapp
    call esp_ver
    ld hl,linebuf
    ld de,4*256 + 2
    ld a,CLR_VALUE
    call prn_z
    ld hl,s_e_use
    ld de,5*256 + 2
    ld a,CLR_LABEL
    call prn_z
.key:
    ld hl,s_d_key
    ld de,7*256 + 2
    ld a,CLR_KEYS
    call prn_z
    call wait_key
    call keys_up
    ld ix,wnd
    WCALL WCF_RRESB
    ret

s_e_wait:   db "Waiting for the ESP32 to open the stream",0
s_e_wav:    db "WAV",0
s_e_ogg:    db "Ogg Vorbis",0
s_e_flac:   db "FLAC",0
s_e_mp3:    db "MPEG audio",0
s_e_aac:    db "AAC",0
s_e_m4a:    db "M4A (AAC)",0
s_kbps2:    db " kbps  ",0
s_e_bit:    db " bit  ",0
s_e_ch:     db " channels",0
s_e_fail:   db "The ESP32 cannot play this file, error ",0
s_e_net:    db "No stream: no Wi-Fi, or the address does not answer ",0
s_e_ans:    db "ESP32 answer: ",0
s_e_ok:     db "Audio player of ZiFi32 found",0
s_e_old:    db "No audio player in this ZiFi32: update the ESP32",0
s_e_none:   db "No answer: no ESP32 on the SPI of the core",0
s_e_odd:    db "Unexpected answer: the ESP32 is busy or hangs",0
s_e_use:    db "Enter on .mp3 .wav .ogg .flac .aac .m4a plays it",0

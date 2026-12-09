;; Buffered reader over FILEX READ_AT (API 77 of Wild Commander Improved).
;;
;; READ_AT reads any offset of the file of the last FENTRY, so a seek either
;; way is one call (the stock WC build of espplay-wmf skips sectors of the
;; WC stream and rewinds it to go back). rd_rewind (playlist.asm) makes the
;; file played the one of the last FENTRY again. The buffer BUF holds the
;; bytes [buf_base, buf_base + buf_len) of the file, rd_off is the next byte
;; in it; file_pos is the offset the next READ_AT starts at.

BUF_SECT        equ 4           ; small reads keep the FIFO topped up on a slow card
BUFSZ           equ BUF_SECT*512

rd_init:
    call rd_rewind
    ld hl,0
    ld (file_pos),hl : ld (file_pos+2),hl
    ld (buf_base),hl : ld (buf_base+2),hl
    ld (buf_len),hl
    ld (rd_off),hl
    ret

;; Read the next chunk at file_pos into BUF.
;; OUT: NZ = data loaded, Z = end of file or a refused read (buf_len = 0)
rd_refill:
    ld hl,(file_pos) : ld (buf_base),hl
    ld hl,(file_pos+2) : ld (buf_base+2),hl
    ld hl,0
    ld (rd_off),hl
    ld (buf_len),hl
    ; HL:DE = file_size - file_pos
    ld hl,(file_size) : ld bc,(file_pos) : or a : sbc hl,bc : ex de,hl
    ld hl,(file_size+2) : ld bc,(file_pos+2) : sbc hl,bc
    jr c,.eof
    ld a,h : or l
    ld hl,BUFSZ
    jr nz,.len
    ld a,d : or e
    jr z,.eof
    ex de,hl                    ; HL = what is left, < 64 KB
    ld bc,BUFSZ
    or a
    sbc hl,bc
    add hl,bc
    jr c,.len
    ld hl,BUFSZ
.len:
    ; the block: zeros, then the fields of READ_AT
    push hl
    ld hl,fx_blk
    ld de,fx_blk+1
    ld bc,FILEX_BLOCK_SIZE-1
    ld (hl),0
    ldir
    pop hl
    ld (fx_blk+FILEX_P_LENGTH),hl
    ld a,FILEX_BLOCK_SIZE : ld (fx_blk+FILEX_P_SIZE),a
    ld a,FILEX_API_VERSION : ld (fx_blk+FILEX_P_VERSION),a
    ld a,FILEX_OP_READ_AT : ld (fx_blk+FILEX_P_OPERATION),a
    ld hl,(file_pos) : ld (fx_blk+FILEX_P_OFFSET),hl
    ld hl,(file_pos+2) : ld (fx_blk+FILEX_P_OFFSET+2),hl
    ld hl,BUF : ld (fx_blk+FILEX_P_BUFFER),hl
    ld hl,fx_blk
    WCALL WCF_FILEX
    ld a,(fx_blk+FILEX_P_STATUS)
    or a
    jr z,.got
    cp FILEX_STATUS_EOF         ; the prefix up to the end is still data
    jr nz,.eof
.got:
    ld hl,(fx_blk+FILEX_P_RESULT_COUNT)
    ld a,h : or l
    jr z,.eof
    ld (buf_len),hl
    ex de,hl                    ; file_pos += what came
    ld hl,(file_pos)
    add hl,de
    ld (file_pos),hl
    jr nc,.done
    ld hl,(file_pos+2)
    inc hl
    ld (file_pos+2),hl
.done:
    or 1                        ; NZ
    ret
.eof:
    xor a
    ret

;; OUT: A = next byte, CF = 0; CF = 1 at the end of file. Keeps BC, DE, HL.
rd_getbyte:
    push hl
    push de
    ld hl,(rd_off)
    ld de,(buf_len)
    or a
    sbc hl,de
    jr c,.have
    push bc
    call rd_refill
    pop bc
    jr z,.eof
.have:
    ld hl,(rd_off)
    ld de,BUF
    inc hl
    ld (rd_off),hl
    dec hl
    add hl,de
    ld a,(hl)
    pop de
    pop hl
    or a                        ; CF = 0
    ret
.eof:
    pop de
    pop hl
    scf
    ret

;; OUT: DEHL = file position of the next byte
rd_tell:
    ld hl,(buf_base)
    ld bc,(rd_off)
    add hl,bc
    ld de,(buf_base+2)
    ret nc
    inc de
    ret

;; DEHL = new file position (may be behind or ahead)
rd_seek:
    ld (seek_tgt),hl
    ld (seek_tgt+2),de
    ; inside the buffer already?
    ld bc,(buf_base) : or a : sbc hl,bc : push hl
    ex de,hl
    ld bc,(buf_base+2) : sbc hl,bc
    pop de                      ; HL:DE = target - buf_base
    jr c,.far
    ld a,h : or l
    jr nz,.far
    ld hl,(buf_len)
    or a
    sbc hl,de
    jr c,.far
    jr z,.far
    ld (rd_off),de
    ret
.far:
    ld hl,(seek_tgt) : ld (file_pos),hl
    ld hl,(seek_tgt+2) : ld (file_pos+2),hl
    jp rd_refill

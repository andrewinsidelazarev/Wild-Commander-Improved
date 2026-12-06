; mask.inc — маска поиска и сравнение имени с ней.
;
; Маска пользователя: «*» и пробел — любое число любых знаков (и ни одного),
; «?» — ровно один любой знак. Текст без «*» и пробела ищется как часть имени
; («doom» = «*doom*»). Регистр не важен: латиница и кириллица CP866 сводятся
; к заглавным таблицей FOLD.
;
; Разбор (MaskCompile) готовит PATTERN: заглавные, пробелы — «*», подряд идущие
; «*» — одной. Для быстрого отказа считаются MINLEN (знаков, кроме «*») и
; хвост после последней «*» (SUFFIX, SUFLEN): имя короче MINLEN или с другим
; концом отбрасывается до общего сравнения, хвост сверяется с конца имени.
; Общее сравнение — жадное с откатом к последней «*»: на обычных масках
; линейное.

; Таблица FOLD: строчные латиница a-z, кириллица а-п (#A0-#AF), р-я (#E0-#EF)
; и ё (#F1) — в заглавные; прочие знаки — как есть.
FoldInit:
        LD HL,FOLD
        XOR A
.copy:  LD (HL),A
        INC L
        INC A
        JR NZ,.copy
        LD HL,FOLD+'a'
        LD B,26
        LD A,'A'
        CALL .run
        LD HL,FOLD+#A0
        LD B,16
        LD A,#80
        CALL .run
        LD HL,FOLD+#E0
        LD B,16
        LD A,#90
        CALL .run
        LD A,#F0
        LD (FOLD+#F1),A
        RET
.run:   LD (HL),A
        INC L
        INC A
        DJNZ .run
        RET

; MASKTXT (MASKLEN знаков) -> PATTERN (до нуля), MINLEN, SUFFIX, SUFLEN.
MaskCompile:
        LD HL,MASKTXT                   ; C=1 — есть «*» или пробел
        LD C,0
        LD A,(MASKLEN)
        OR A
        JR Z,.scanned
        LD B,A
.scan:  LD A,(HL)
        INC HL
        CP '*'
        JR Z,.wild
        CP ' '
        JR NZ,.next
.wild:  LD C,1
.next:  DJNZ .scan
.scanned:
        LD DE,PATTERN
        LD A,C
        OR A
        JR NZ,.body
        LD A,'*'                        ; часть имени: «*текст*»
        LD (DE),A
        INC DE
.body:  LD HL,MASKTXT
        LD A,(MASKLEN)
        OR A
        JR Z,.tail
        LD B,A
.char:  LD A,(HL)
        INC HL
        CP ' '
        JR Z,.star
        CP '*'
        JR Z,.star
        PUSH HL
        LD H,high FOLD
        LD L,A
        LD A,(HL)
        POP HL
        JR .store
.star:  CALL LastStar
        JR Z,.skip                      ; две «*» подряд — одна
        LD A,'*'
.store: LD (DE),A
        INC DE
.skip:  DJNZ .char
.tail:  LD A,C
        OR A
        JR NZ,.end
        CALL LastStar                   ; «*» в конце, если её ещё нет
        JR Z,.end
        LD A,'*'
        LD (DE),A
        INC DE
.end:   XOR A
        LD (DE),A
        LD HL,PATTERN                   ; MINLEN — знаков, кроме «*»
        LD (SUFFIX),HL                  ; SUFFIX — за последней «*»
        LD C,0
.count: LD A,(HL)
        OR A
        JR Z,.counted
        INC HL
        CP '*'
        JR Z,.mark
        INC C
        JR .count
.mark:  LD (SUFFIX),HL
        JR .count
.counted:
        LD A,C
        LD (MINLEN),A
        LD DE,(SUFFIX)
        OR A
        SBC HL,DE
        LD A,L
        LD (SUFLEN),A                   ; без «*» хвост — вся маска: тоже верно
        RET

; Значащих знаков маски (не «*», не пробел, не «?») — в A. Поиск — от
; двух (AskMask): с одним найдётся почти всё; и имя найденного тогда не
; короче двух знаков — на этом держится раскладка сортировки (sort.inc).
MaskSignif:
        LD HL,MASKTXT
        LD A,(MASKLEN)
        LD C,0
        OR A
        JR Z,.done
        LD B,A
.next:  LD A,(HL)
        INC HL
        CP '*'
        JR Z,.skip
        CP ' '
        JR Z,.skip
        CP '?'
        JR Z,.skip
        INC C
.skip:  DJNZ .next
.done:  LD A,C
        RET

; Z — перед DE в PATTERN стоит «*»; NZ — нет или DE в начале. Меняет A.
LastStar:
        LD A,E
        CP low PATTERN
        JR NZ,.prev
        LD A,D
        CP high PATTERN
        JR NZ,.prev
        OR 1
        RET
.prev:  DEC DE
        LD A,(DE)
        INC DE
        CP '*'
        RET

; Имя DE (до нуля) против PATTERN. Выход: Z — подходит. Меняет все, кроме IX.
MaskMatch:
        PUSH DE
        LD B,0                          ; длина имени (не больше 255)
.len:   LD A,(DE)
        OR A
        JR Z,.measured
        INC DE
        INC B
        JR NZ,.len
        DEC B
.measured:
        LD A,(MINLEN)
        CP B
        JR Z,.long
        JR NC,.fail_pop                 ; короче обязательных знаков
.long:  LD A,(SUFLEN)                   ; хвост — с конца имени
        OR A
        JR Z,.general
        LD C,A
        LD A,B
        SUB C
        JR C,.fail_pop
        POP DE
        PUSH DE
        ADD A,E
        LD E,A
        JR NC,.sufat
        INC D                           ; DE — последние SUFLEN знаков имени
.sufat: LD HL,(SUFFIX)
        LD B,C
.suf:   LD A,(HL)
        CP '?'
        JR Z,.sufok
        PUSH HL
        LD H,high FOLD
        LD A,(DE)
        LD L,A
        LD A,(HL)
        POP HL
        CP (HL)
        JR NZ,.fail_pop
.sufok: INC HL
        INC DE
        DJNZ .suf
.general:
        POP DE
; Жадное сравнение с откатом: STARP — маска за последней «*», STARS — место
; имени, с которого она сейчас пробуется.
        LD HL,PATTERN
        LD BC,0
        LD (STARP),BC
.loop:  LD A,(DE)
        OR A
        JR Z,.rest
        LD A,(HL)
        CP '*'
        JR Z,.star
        CP '?'
        JR Z,.step
        PUSH HL
        LD H,high FOLD
        LD A,(DE)
        LD L,A
        LD C,(HL)
        POP HL
        LD A,(HL)
        CP C
        JR Z,.step
        LD HL,(STARP)                   ; не совпало: откат к «*»
        LD A,H
        OR L
        JR Z,.fail
        LD DE,(STARS)
        INC DE
        LD (STARS),DE
        JR .loop
.step:  INC HL
        INC DE
        JR .loop
.star:  INC HL
        LD A,(HL)
        OR A
        RET Z                           ; «*» в конце — остаток имени любой
        LD (STARP),HL
        LD (STARS),DE
        JR .loop
.rest:  LD A,(HL)                       ; имя кончилось: в маске — только «*»
        CP '*'
        JR NZ,.done
        INC HL
        JR .rest
.done:  OR A
        RET
.fail_pop:
        POP DE
.fail:  OR 1
        RET

; search.inc — обход каталогов и запись найденного.
;
; Обход — в клоне потока панели (API 57, D=#FE): поток самой панели не
; трогается. Каталог читается так:
;   проход A — API 58 (NXTETY2): имена, как их показывает панель (длинные),
;     признак и размер; имя сверяется с маской, подкаталоги кладутся пачкой
;     в стек ожидающих (номер k среди каталогов, кластер пока #FFFFFFFF);
;   проход B — только если подкаталоги есть: «сырые» секторы того же каталога
;     (API 50 + API 48 по сектору), фильтр записей тот же, что у NXTETY2
;     (конец на нуле, #E5 и бит 3 атрибута — мимо); k-му каталогу пачки
;     вписывается кластер. Проход B кончается, как только заполнена пачка.
; API 58 кластеров не отдаёт, а поиск подкаталога по имени (FENTRY) читал
; бы каталог заново на каждый подкаталог. Так каждый сектор каталога
; читается не больше двух раз, у каталога без подкаталогов — один.
;
; Стек ожидающих (страницы 1..2, смещения 0..#7FFF): записи
; [длина имени 1][k 2][кластер 4][имя] не пересекают границу страницы — на
; месте остатка ставится байт 0 («к началу следующей страницы»). Кадр уровня
; (FRAMES): курсор и конец его пачки; начало пачки уровня L — конец пачки
; уровня L-1 (у уровня 0 — ноль). Обход — в глубину, в порядке каталога.
;
; Найденное (страницы 3..6, смещения 0..#FFFF): снизу растут записи
; [ссылка на путь 2][признак 1][размер 4][дата 2][время 2][длина имени 1]
; [имя] (REC_* в consts.inc) и пути
; каталогов [длина 2][путь от начала поиска] — путь пишется при первом
; найденном в каталоге; сверху вниз растёт индекс: слово номера i лежит по
; смещению #10000-2*(i+1). Записи границу страницы не пересекают.

; HL — смещение в стеке ожидающих: подключить его страницу в #C000; HL —
; адрес. Меняет A.
MapPend:
        LD A,H
        RLCA
        RLCA
        AND 3
        ADD A,PEND_PAGE
        JR MapHL
; То же для найденного.
MapRes:
        LD A,H
        RLCA
        RLCA
        AND 3
        ADD A,RES_PAGE
MapHL:  CALL MapPage
        LD A,H
        OR #C0
        LD H,A
        RET
; Страница плагина A — в окно #C000 (API 0). Регистры, кроме AF, целы.
MapPage:
        EX AF,AF'
        LD A,API_PAGE
        JP WLD

; Длина строки HL (до нуля) — в BC. HL цел.
StrLen:
        PUSH HL
        LD BC,0
.next:  LD A,(HL)
        OR A
        JR Z,.done
        INC HL
        INC BC
        JR .next
.done:  POP HL
        RET

; Поиск по маске MaskTxt от начала, выбранного Mode. Путь панели уже в
; PATHBUF (длина PanelPathLen). Выход: Count, Files, Folders, Skipped,
; StopWhy: 0 — пройдено всё, 1 — Esc, 2 — отказ чтения, 3 — нет памяти.
Search:
        LD HL,SearchState
        LD DE,SearchState+1
        LD BC,SearchEnd-SearchState-1
        LD (HL),0
        LDIR
        CALL MaskCompile
        CALL ProgressOpen
        LD A,(TIMER)
        LD (LastUpd),A
        LD D,#FE                        ; клон потока панели, выбран поток 0
        LD A,API_STREAM
        CALL WLD
        LD A,(Mode)
        OR A
        JR Z,.here
        LD D,#FF                        ; корень устройства
        LD A,API_STREAM
        CALL WLD
        LD HL,3                         ; путь — «N:\»
        JR .base
.here:  LD A,1                          ; текущий каталог — в FOUND_CL
        EX AF,AF'
        LD A,API_ADIR
        CALL WLD
        LD HL,(PanelPathLen)
.base:  LD (DEPTHOFF),HL
        LD (PathLen),HL
        LD HL,FOUND_CL
        LD DE,CurCl
        LD BC,4
        LDIR
.dir:   CALL ProcessDir                 ; CF=1 — стоп, StopWhy задан
        RET C
        CALL FramePtr                   ; кадр: курсор — начало пачки
        LD DE,(BatchStart)
        LD (HL),E
        INC HL
        LD (HL),D
        INC HL
        LD DE,(PendTop)
        LD (HL),E
        INC HL
        LD (HL),D
.pick:  CALL Poll
        RET C
        CALL FramePtr
        LD E,(HL)
        INC HL
        LD D,(HL)
        INC HL
        LD C,(HL)
        INC HL
        LD B,(HL)
        EX DE,HL                        ; HL — курсор, BC — конец пачки
        OR A
        SBC HL,BC
        ADD HL,BC
        JR NZ,.take
        LD A,(Level)                    ; уровень пройден
        OR A
        RET Z                           ; CF=0, StopWhy=0: обход закончен
        DEC A
        LD (Level),A
        CALL FramePtr                   ; стек — до конца пачки уровня выше
        INC HL
        INC HL
        LD E,(HL)
        INC HL
        LD D,(HL)
        LD (PendTop),DE
        CALL DepthPtr
        LD E,(HL)
        INC HL
        LD D,(HL)
        LD (PathLen),DE
        JR .pick
.take:  PUSH HL
        CALL MapPend
        LD A,(HL)
        OR A
        JR NZ,.record
        POP HL                          ; метка: к началу следующей страницы
        LD A,H
        OR #3F
        LD H,A
        LD L,#FF
        INC HL
        CALL SetCursor
        JR .pick
.record:
        POP DE                          ; DE — смещение записи
        LD C,A
        LD B,0                          ; BC — длина имени
        PUSH HL
        LD HL,7
        ADD HL,BC
        ADD HL,DE
        CALL SetCursor                  ; курсор — за запись
        POP HL
        INC HL
        INC HL
        INC HL
        LD DE,CurCl
        LDI
        LDI
        LDI
        LDI
        INC BC
        INC BC
        INC BC
        INC BC                          ; HL — имя, BC — его длина
        LD A,(CurCl+3)
        CP #10                          ; #FFFFFFFF — кластер не найден
        JR NC,.skip
        LD A,(CurCl+1)                  ; 0 и 1 — не каталог (0 GLSTCAT
        LD E,A                          ; понял бы как корень)
        LD A,(CurCl+2)
        OR E
        LD E,A
        LD A,(CurCl+3)
        OR E
        JR NZ,.cluster
        LD A,(CurCl)
        CP 2
        JR C,.skip
.cluster:
        LD A,(Level)
        CP MAXDEPTH
        JR NC,.skip
        PUSH HL
        LD HL,(PathLen)                 ; путь + имя + «\» — не длиннее PATHMAX
        ADD HL,BC
        INC HL
        LD DE,PATHMAX+1
        OR A
        SBC HL,DE
        POP HL
        JR NC,.skip
        LD DE,(PathLen)
        PUSH HL
        LD HL,PATHBUF
        ADD HL,DE
        EX DE,HL
        POP HL
        LDIR                            ; страница записи ещё в #C000
        LD A,'\\'
        LD (DE),A
        INC DE
        LD HL,-PATHBUF
        ADD HL,DE
        LD (PathLen),HL
        LD A,(Level)
        INC A
        LD (Level),A
        CALL DepthPtr
        LD DE,(PathLen)
        LD (HL),E
        INC HL
        LD (HL),D
        JP .dir
.skip:  CALL SkipFolder
        JP .pick

; Ещё один каталог не просмотрен (кластер не найден, слишком глубоко,
; длинный путь, нет места в стеке ожидающих).
SkipFolder:
        LD HL,(Skipped)
        INC HL
        LD (Skipped),HL
        RET

; HL — кадр уровня Level (курсор, конец). BC и DE целы.
FramePtr:
        LD A,(Level)
        LD L,A
        LD H,0
        ADD HL,HL
        ADD HL,HL
        PUSH DE
        LD DE,FRAMES
        ADD HL,DE
        POP DE
        RET
; HL — длина пути уровня Level. BC и DE целы.
DepthPtr:
        LD A,(Level)
        LD L,A
        LD H,0
        ADD HL,HL
        PUSH DE
        LD DE,DEPTHOFF
        ADD HL,DE
        POP DE
        RET
; Курсор кадра уровня Level := HL.
SetCursor:
        EX DE,HL
        CALL FramePtr
        LD (HL),E
        INC HL
        LD (HL),D
        RET

; Каталог CurCl: проход A (имена, маска, пачка подкаталогов), затем проход B
; (их кластеры). Выход: CF=1 — стоп (StopWhy).
ProcessDir:
        LD HL,(PendTop)
        LD (BatchStart),HL
        LD HL,#FFFF
        LD (PathRef),HL                 ; пути каталога в найденном ещё нет
        LD HL,0
        LD (KDir),HL
        LD HL,CurCl
        LD DE,FOUND_CL
        LD BC,4
        LDIR
        LD A,API_GDIR                   ; перечисление — с начала каталога
        CALL WLD
.next:  LD DE,ENTBUF
        LD A,ENT_MASK                   ; размер, дата, время; любые записи
        EX AF,AF'
        LD A,API_NXTETY2
        CALL WLD
        JR Z,.listed
        CALL Poll
        RET C
        LD A,(ENT_ATTR)
        AND #10
        JR Z,.match
        LD HL,ENT_NAME                  ; «.» и «..» — только номер
        LD A,(HL)
        CP '.'
        JR NZ,.sub
        INC HL
        LD A,(HL)
        OR A
        JR Z,.count
        CP '.'
        JR NZ,.sub
        INC HL
        LD A,(HL)
        OR A
        JR Z,.count
.sub:   CALL PushPending
        LD HL,(KDir)
        INC HL
        LD (KDir),HL
.match: LD DE,ENT_NAME
        CALL MaskMatch
        JR NZ,.next
        CALL AddResult
        JR NC,.next
        LD A,3
        LD (StopWhy),A
        RET                             ; CF=1
.count: LD HL,(KDir)
        INC HL
        LD (KDir),HL
        JR .next
.listed:
        LD HL,(PendTop)                 ; подкаталогов нет — проход B не нужен
        LD DE,(BatchStart)
        OR A
        SBC HL,DE
        RET Z
        CALL FillClusters
        RET NC
        LD A,2
        LD (StopWhy),A
        SCF
        RET

; Подкаталог ENTBUF в стек ожидающих; места нет — каталог пропускается.
PushPending:
        LD HL,ENT_NAME
        CALL StrLen                     ; BC — длина имени (1..255)
        LD HL,7
        ADD HL,BC
        LD (PendNeed),HL
        LD DE,(PendTop)
        CALL .last
        LD A,H
        XOR D
        AND #C0
        JR Z,.fit
        PUSH DE                         ; через границу страницы: метка 0
        EX DE,HL
        CALL MapPend
        LD (HL),0
        POP DE
        LD A,D
        OR #3F
        LD D,A
        LD E,#FF
        INC DE
        CALL .last
.fit:   LD A,H                          ; HL — последний байт записи
        CP high PEND_SIZE
        JP NC,SkipFolder
        INC HL
        LD (PendTop),HL
        EX DE,HL
        CALL MapPend
        LD (HL),C
        INC HL
        LD DE,(KDir)
        LD (HL),E
        INC HL
        LD (HL),D
        INC HL
        LD A,#FF
        LD (HL),A
        INC HL
        LD (HL),A
        INC HL
        LD (HL),A
        INC HL
        LD (HL),A
        INC HL
        EX DE,HL
        LD HL,ENT_NAME
        LDIR
        RET
.last:  LD HL,(PendNeed)                ; HL := DE + PendNeed - 1
        DEC HL
        ADD HL,DE
        RET

; Проход B: кластеры подкаталогов пачки [BatchStart, PendTop) из «сырых»
; секторов каталога CurCl. Выход: CF=1 — отказ чтения.
FillClusters:
        LD HL,(BatchStart)
        LD (FillPtr),HL
        CALL FillLoad
        LD HL,0
        LD (KRaw),HL
        LD HL,CurCl
        LD DE,BRRR
        LD BC,4
        LDIR
        LD A,API_GIPAG
        CALL WLD
.sector:
        LD HL,SECBUF
        LD B,1
        LD A,API_LOAD512
        CALL WLD
        RET C
        LD (FillEoc),A
        LD A,H                          ; сектор не прочитан — цепочка кончилась
        CP high (SECBUF+512)
        JR NZ,.end
        LD A,L
        CP low (SECBUF+512)
        JR NZ,.end
        LD IX,SECBUF
        LD B,16
.entry: LD A,(IX+0)
        OR A
        JR Z,.end                       ; конец каталога
        CP #E5
        JR Z,.skip
        LD A,(IX+11)
        BIT 3,A
        JR NZ,.skip
        AND #10
        JR Z,.skip
        LD HL,(KRaw)                    ; каталог номер KRaw
        LD DE,(FillK)
        OR A
        SBC HL,DE
        ADD HL,DE
        INC HL
        LD (KRaw),HL
        JR NZ,.skip
        PUSH BC
        CALL FillOne
        POP BC
        JR Z,.end                       ; пачка заполнена
.skip:  LD DE,32
        ADD IX,DE
        DJNZ .entry
        LD A,(FillEoc)
        OR A
        JR Z,.sector
.end:   OR A
        RET

; Кластер записи каталога IX (+26 младшее слово, +20 старшее, 28 бит) — в
; запись FillPtr, затем к следующей. Выход: Z — пачка заполнена.
FillOne:
        LD HL,(FillPtr)
        CALL MapPend
        LD C,(HL)
        INC HL
        INC HL
        INC HL
        LD A,(IX+26)
        LD (HL),A
        INC HL
        LD A,(IX+27)
        LD (HL),A
        INC HL
        LD A,(IX+20)
        LD (HL),A
        INC HL
        LD A,(IX+21)
        AND #0F
        LD (HL),A
        LD HL,(FillPtr)
        LD B,0
        ADD HL,BC
        LD BC,7
        ADD HL,BC
        LD (FillPtr),HL
; FillPtr — на запись (метку перешагнуть), FillK — её k. Z — пачка кончилась.
FillLoad:
        LD HL,(FillPtr)
        LD DE,(PendTop)
        OR A
        SBC HL,DE
        RET Z
        ADD HL,DE
        PUSH HL
        CALL MapPend
        LD A,(HL)
        OR A
        JR NZ,.record
        POP HL
        LD A,H
        OR #3F
        LD H,A
        LD L,#FF
        INC HL
        LD (FillPtr),HL
        JR FillLoad
.record:
        INC HL
        LD E,(HL)
        INC HL
        LD D,(HL)
        LD (FillK),DE
        POP HL
        OR 1                            ; NZ
        RET

; Найденное ENTBUF (размер, дата, время, признак, имя) — в записи; при
; первом найденном в каталоге — и путь каталога. Выход: CF=1 — места нет.
AddResult:
        LD HL,(PathRef)
        INC HL
        LD A,H
        OR L
        JR NZ,.have
        LD HL,(PathLen)                 ; путь от начала поиска
        LD DE,(DEPTHOFF)
        OR A
        SBC HL,DE
        PUSH HL
        INC HL
        INC HL
        CALL ResAlloc
        POP BC
        RET C
        LD (PathRef),DE
        EX DE,HL
        CALL MapRes
        LD (HL),C
        INC HL
        LD (HL),B
        INC HL
        LD A,B
        OR C
        JR Z,.have
        EX DE,HL
        LD HL,(DEPTHOFF)
        PUSH DE
        LD DE,PATHBUF
        ADD HL,DE
        POP DE
        LDIR
.have:  LD HL,ENT_NAME
        CALL StrLen
        LD HL,REC_NAME
        ADD HL,BC
        PUSH BC
        CALL ResAlloc
        POP BC
        RET C
        PUSH DE
        EX DE,HL
        CALL MapRes
        LD DE,(PathRef)
        LD (HL),E                       ; REC_PATH
        INC HL
        LD (HL),D
        INC HL
        LD A,(ENT_ATTR)
        LD (HL),A                       ; REC_ATTR
        INC HL
        EX DE,HL
        LD A,C                          ; длина имени
        LD HL,ENTBUF                    ; REC_SIZE, REC_DATE, REC_TIME
        LD BC,ENT_ATTR-ENTBUF
        LDIR
        LD (DE),A                       ; REC_LEN
        INC DE
        LD C,A
        LD HL,ENT_NAME
        LDIR
        POP DE                          ; DE — смещение записи
        LD HL,(Count)
        INC HL
        LD (Count),HL
        CALL IndexPtr                   ; слово номера Count-1
        LD (HL),E
        INC HL
        LD (HL),D
        LD A,(ENT_ATTR)
        AND #10
        LD HL,Files
        JR Z,.kind
        LD HL,Folders
.kind:  INC (HL)
        JR NZ,.done
        INC HL
        INC (HL)
.done:  OR A
        RET

; HL — номер+1 найденного (1..Count): подключить страницу его слова индекса,
; HL — адрес слова. Меняет A.
IndexPtr:
        ADD HL,HL
        LD A,L
        CPL
        LD L,A
        LD A,H
        CPL
        LD H,A
        INC HL                          ; #10000 - 2*(номер+1)
        JP MapRes

; Место под запись из HL байт в найденном. Выход: DE — её смещение; CF=1 —
; места нет (записи дошли бы до индекса, учитывая слово новой записи).
ResAlloc:
        LD (ResNeed),HL
        LD DE,(ResTop)
        CALL .last
        RET C
        LD A,H
        XOR D
        AND #C0
        JR Z,.fit
        LD A,D                          ; через границу страницы — со следующей
        OR #3F
        LD D,A
        LD E,#FF
        INC DE
        LD A,D
        OR E
        SCF
        RET Z
        CALL .last
        RET C
.fit:   INC HL                          ; HL — конец записи
        LD A,H
        OR L
        SCF
        RET Z
        PUSH HL
        LD BC,(Count)
        INC BC
        SLA C
        RL B
        ADD HL,BC
        POP HL
        RET C
        LD (ResTop),HL
        RET
.last:  LD HL,(ResNeed)                 ; HL := DE + ResNeed - 1, CF — за 64 КиБ
        DEC HL
        ADD HL,DE
        RET

; Раз в 10 кадров: ход поиска на экране и Esc. Выход: CF=1 — Esc.
Poll:
        EI
        LD A,(TIMER)
        LD HL,LastUpd
        SUB (HL)
        CP 10
        CCF
        RET NC                          ; меньше 10 кадров: CF=0
        LD A,(TIMER)
        LD (LastUpd),A
        CALL ProgressUpdate
        LD A,API_ESC
        CALL WLD
        JR NZ,.esc
        OR A
        RET
.esc:   LD A,1
        LD (StopWhy),A
        SCF
        RET

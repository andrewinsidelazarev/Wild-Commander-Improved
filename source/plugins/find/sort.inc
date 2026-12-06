; sort.inc — найденное по полному пути (с 2026-12-06 по просьбе
; пользователя; прежде — в порядке панели по байту +35): каталог по пути, в
; каталоге — по имени. Пути — от начала поиска; «\» меньше любого знака,
; поэтому каталог идёт раньше своих подкаталогов («GAMES» — раньше
; «GAMES\M»), а «A\B» — раньше «A B»; при равном начале раньше короткое
; (найденное в самом начале поиска, путь пустой, — первым). Латиница без
; учёта регистра, прочие знаки — по коду, как имена у панели. Найденные
; каталоги стоят среди файлов своего каталога по имени. Равные остаются в
; порядке обхода: слияние устойчивое.
;
; Два прохода одного слияния снизу вверх (n·log2(n) сравнений):
;   1) каталоги: записи каталога в найденном идут подряд (каталог читается
;      за один проход) и ссылаются на один путь — в массив кладётся номер
;      первой записи каждого каталога, слияние сравнивает их пути; затем
;      всем записям каталога номер r в этом порядке (ранг) пишется на место
;      даты: в списке её нет;
;   2) записи: ранг, при равном — имя.
; Массивы — две половины страницы SORT_PG (#C000 и #E000; стек обхода после
; поиска не нужен), по 2 байта: найденного меньше 4096 — в маске не меньше
; двух значащих знаков (AskMask), значит, имя не короче двух, а запись с
; индексом — не меньше 16 байт из 64 КиБ. Поэтому серии читаются и пишутся
; без смены страницы, а LDIR переносит остаток серии целиком. Страницы
; переключаются напрямую (тень #6003 и порт, как MNGC ядра) и только когда
; нужна другая. Ключи голов слияния сравниваются на месте, если они в одной
; странице; иначе ключ левой копируется в KEYBUF — один раз, пока она голова.

SORT_PG         EQU PEND_PAGE
SORT_SRC        EQU #C0                 ; старшие байты половин страницы
SORT_DST        EQU #E0
KEYBUF          EQU GOREQ               ; ключ левой: запись с признака по имя
                                        ; или путь [длина 2][знаки]; запрос
                                        ; перехода строится уже после
K_DATE          EQU REC_DATE-REC_ATTR   ; ранг каталога — на месте даты
K_LEN           EQU REC_LEN-REC_ATTR
K_NAME          EQU REC_NAME-REC_ATTR
        ASSERT REC_ATTR == 2
        ASSERT KEYBUF+K_NAME+NAMEMAX <= GOREQ+GOREQ_LEN
        ASSERT KEYBUF+2+PATHMAX <= GOREQ+GOREQ_LEN
        ASSERT SORT_DST-SORT_SRC == #20         ; половина — 4096 указателей

SortResults:
        LD HL,(Count)
        LD DE,2
        OR A
        SBC HL,DE
        RET C                           ; меньше двух
        LD A,(Count+1)
        CP #10
        RET NC                          ; 4096 и больше не бывает (см. выше)
        OR A
        JR Z,.quiet                     ; до 256 — мгновенно, без строки
        LD HL,TxtSorting
        LD D,3
        CALL CenterRow
.quiet: LD A,(RUN_PG)
        ADD A,PLGPG
        LD (SortMap.base),A
        LD A,#FF
        LD (SortMap.cur),A
; 1) номера первых записей каталогов — в массив, в порядке обхода
        LD HL,0
        LD (SortNB),HL
        DEC HL
        LD (PrevPath),HL                ; #FFFF — не путь: там индекс
        INC HL
.group: PUSH HL
        CALL RecPath                    ; DE — путь записи HL
        LD HL,(PrevPath)
        OR A
        SBC HL,DE
        JR Z,.same
        LD (PrevPath),DE
        CALL MapArr
        LD HL,(SortNB)
        LD A,H
        ADD A,SORT_SRC
        LD H,A
        POP DE
        PUSH DE
        LD (HL),E
        INC HL
        LD (HL),D
        LD HL,(SortNB)
        INC HL
        INC HL
        LD (SortNB),HL
.same:  POP HL
        INC HL
        CALL BelowCount
        JR C,.group
        LD A,1
        LD (PathPass),A
        CALL MergeAll
; ранги: записям r-го по пути каталога — r на место даты
        LD HL,0
.rank:  LD (Rank),HL
        CALL MapArr
        ADD HL,HL
        LD A,(SrcHi)
        ADD A,H
        LD H,A
        LD E,(HL)
        INC HL
        LD D,(HL)
        EX DE,HL                        ; HL — первая запись каталога
        PUSH HL
        CALL RecPath
        LD (PrevPath),DE
        POP HL
.mark:  PUSH HL
        CALL RecPath                    ; HL — запись, DE — её путь
        PUSH HL
        LD HL,(PrevPath)
        OR A
        SBC HL,DE
        POP HL
        JR NZ,.next                     ; записи каталога кончились
        LD BC,REC_DATE
        ADD HL,BC
        LD BC,(Rank)
        LD (HL),C
        INC HL
        LD (HL),B
        POP HL
        INC HL
        CALL BelowCount
        JR C,.mark
        PUSH HL
.next:  POP HL
        LD HL,(Rank)
        INC HL
        PUSH HL
        ADD HL,HL
        LD DE,(SortNB)
        OR A
        SBC HL,DE
        POP HL
        JR C,.rank
; 2) записи: смещения — в массив, слияние по рангу и имени
        XOR A
        LD (PathPass),A
        LD HL,0
.in:    PUSH HL
        CALL IdxAddr
        LD E,(HL)
        INC HL
        LD D,(HL)
        CALL MapArr
        POP HL
        PUSH HL
        ADD HL,HL
        LD A,H
        ADD A,SORT_SRC
        LD H,A
        LD (HL),E
        INC HL
        LD (HL),D
        POP HL
        INC HL
        CALL BelowCount
        JR C,.in
        LD HL,(Count)
        ADD HL,HL
        LD (SortNB),HL                  ; длина массива в байтах
        CALL MergeAll
        LD HL,0                         ; итог — обратно в индекс
.out:   PUSH HL
        CALL MapArr
        ADD HL,HL
        LD A,(SrcHi)
        ADD A,H
        LD H,A
        LD E,(HL)
        INC HL
        LD D,(HL)
        POP HL
        PUSH HL
        CALL IdxAddr
        LD (HL),E
        INC HL
        LD (HL),D
        POP HL
        INC HL
        CALL BelowCount
        JR C,.out
        RET

; Массив SORT_SRC длиной SortNB байт — слиянием серий 2, 4, 8... байт;
; итог — в половине SrcHi. Ключ — по PathPass.
MergeAll:
        LD A,SORT_SRC
        LD (SrcHi),A
        LD A,SORT_DST
        LD (DstHi),A
        LD HL,2
        LD (SortW),HL                   ; серия — в байтах
.pass:  LD HL,(SortW)
        LD DE,(SortNB)
        OR A
        SBC HL,DE
        RET NC                          ; серия — весь массив
        LD HL,0
.run:   LD (SortOff),HL                 ; начало пары серий
        LD DE,(SortNB)
        OR A
        SBC HL,DE
        JR NC,.swap
        LD HL,(SortOff)
        LD A,(DstHi)
        ADD A,H
        LD H,A
        LD (OPtr),HL
        LD HL,(SortOff)
        LD A,(SrcHi)
        ADD A,H
        LD H,A
        LD (LPtr),HL
        LD HL,(SortOff)
        LD DE,(SortW)
        ADD HL,DE
        CALL MinNB
        LD A,(SrcHi)
        ADD A,H
        LD H,A
        LD (LEnd),HL
        LD (RPtr),HL
        LD HL,(SortOff)
        ADD HL,DE
        ADD HL,DE
        CALL MinNB
        LD (SortOff),HL                 ; следующая пара
        LD A,(SrcHi)
        ADD A,H
        LD H,A
        LD (REnd),HL
        CALL Merge
        LD HL,(SortOff)
        JR .run
.swap:  LD A,(SrcHi)
        LD HL,DstHi
        LD B,(HL)
        LD (HL),A
        LD A,B
        LD (SrcHi),A
        LD HL,(SortW)
        ADD HL,HL
        LD (SortW),HL
        JR .pass

; Слить Src[LPtr..LEnd) и Src[RPtr..REnd) в Dst с OPtr (адреса — в окне
; #C000 страницы SORT_PG). Левая серия не пуста.
Merge:
        CALL MapArr
        LD HL,(RPtr)
        LD DE,(REnd)
        OR A
        SBC HL,DE
        JP Z,.restL                     ; правой серии нет
        ADD HL,DE
        LD E,(HL)
        INC HL
        LD D,(HL)
        CALL NewR                       ; массив снова подключён
        LD HL,(LPtr)
        LD E,(HL)
        INC HL
        LD D,(HL)
        CALL NewL
.cmp:   LD A,(RPg)                      ; R и L в одной странице — L на
        LD HL,LPg                       ; месте, иначе — копией в KEYBUF
        CP (HL)
        LD DE,(LAdr)
        JR Z,.near
        LD A,(KeyOK)
        OR A
        JR NZ,.far
        INC A
        LD (KeyOK),A
        LD A,(HL)
        CALL SortMap
        EX DE,HL
        CALL KeyLoad
.far:   LD A,(RPg)
        LD DE,KEYBUF
.near:  CALL SortMap
        LD HL,(RAdr)
        CALL SortLess                   ; CF=1 — правая раньше
        JR C,.takeR
        CALL MapArr                     ; левая
        LD HL,(OPtr)
        LD DE,(LVal)
        LD (HL),E
        INC HL
        LD (HL),D
        INC HL
        LD (OPtr),HL
        LD HL,(LPtr)
        INC HL
        INC HL
        LD (LPtr),HL
        LD DE,(LEnd)
        OR A
        SBC HL,DE
        JR Z,.restR
        ADD HL,DE
        LD E,(HL)
        INC HL
        LD D,(HL)
        CALL NewL
        JP .cmp
.takeR: CALL MapArr
        LD HL,(OPtr)
        LD DE,(RVal)
        LD (HL),E
        INC HL
        LD (HL),D
        INC HL
        LD (OPtr),HL
        LD HL,(RPtr)
        INC HL
        INC HL
        LD (RPtr),HL
        LD DE,(REnd)
        OR A
        SBC HL,DE
        JR Z,.restL
        ADD HL,DE
        LD E,(HL)
        INC HL
        LD D,(HL)
        CALL NewR
        JP .cmp
.restL: LD HL,(LPtr)                    ; остаток серии — целиком
        LD DE,(LEnd)
        JR .copy
.restR: LD HL,(RPtr)
        LD DE,(REnd)
.copy:  EX DE,HL                        ; DE — откуда, HL — конец
        OR A
        SBC HL,DE
        RET Z
        LD B,H
        LD C,L
        EX DE,HL
        LD DE,(OPtr)
        LDIR
        RET

; Новая левая голова — значение DE: адрес и страница её ключа — в LAdr и
; LPg; копии ключа ещё нет.
NewL:   LD (LVal),DE
        EX DE,HL
        CALL HeadAddr
        LD (LAdr),HL
        LD (LPg),A
        XOR A
        LD (KeyOK),A
        RET
; То же для правой: RAdr, RPg.
NewR:   LD (RVal),DE
        EX DE,HL
        CALL HeadAddr
        LD (RAdr),HL
        LD (RPg),A
        RET
; Значение массива HL — ключ: A — его страница, HL — адрес в окне #C000.
; Записи (PathPass=0): HL — смещение записи, ключ — с признака (REC_ATTR);
; ничего не подключает. Каталоги: HL — номер первой записи, ключ — путь
; [длина 2][знаки]; в конце снова подключён массив. Меняет A, BC, DE.
HeadAddr:
        LD A,(PathPass)
        OR A
        JR Z,ResAddr
        CALL RecPath
        PUSH DE
        CALL MapArr
        POP HL
        JR OffAddr
ResAddr:
        CALL OffAddr
        INC HL
        INC HL
        RET
; Смещение HL в найденном: A — его страница, HL — адрес в окне #C000. Ничего
; не подключает; записи и пути границу страницы не пересекают.
OffAddr:
        LD A,H
        RLCA
        RLCA
        AND 3
        ADD A,RES_PAGE
        SET 6,H
        SET 7,H
        RET

; Запись номер HL: HL — её адрес в окне (страница подключена), DE — ссылка
; на путь её каталога (REC_PATH). Меняет A, BC.
RecPath:
        CALL IdxAddr
        LD A,(HL)
        INC HL
        LD H,(HL)
        LD L,A
        CALL SortRes
        LD E,(HL)
        INC HL
        LD D,(HL)
        DEC HL
        RET

; CF=1 — HL меньше Count. HL и DE целы.
BelowCount:
        PUSH DE
        LD DE,(Count)
        OR A
        SBC HL,DE
        ADD HL,DE                       ; перенос — тот же, что у SBC
        POP DE
        RET
; HL := меньшее из HL и SortNB. DE цел.
MinNB:  PUSH DE
        LD DE,(SortNB)
        OR A
        SBC HL,DE
        ADD HL,DE
        POP DE
        RET C
        LD HL,(SortNB)
        RET

; Адрес слова индекса номер HL (смещение #FFFE-2*HL), страница подключена.
IdxAddr:
        ADD HL,HL
        INC HL
        LD A,L
        CPL
        LD L,A
        LD A,H
        CPL
        LD H,A
; HL — смещение в найденном: его страница — в #C000, HL — адрес. Меняет A, BC.
SortRes:
        LD A,H
        RLCA
        RLCA
        AND 3
        ADD A,RES_PAGE
        CALL SortMap
        LD A,H
        OR #C0
        LD H,A
        RET
; Страница плагина A — в окно #C000 напрямую, если там другая: тень — до
; порта (её возвращает обработчик прерываний). Байты .cur (подключённая) и
; .base (база страниц плагина) ставит SortResults. Меняет A, BC.
MapArr: LD A,SORT_PG
SortMap:
        DB #FE                          ; CP n
.cur:   DB #FF
        RET Z
        LD (.cur),A
        DB #C6                          ; ADD A,n
.base:  DB 0
        LD (WC_PG3),A
        LD BC,PORT_PG3
        OUT (C),A
        RET

; Ключ левой (HL — адрес, страница подключена) — в KEYBUF: путь целиком или
; запись с признака по имя.
KeyLoad:
        LD DE,KEYBUF
        LD A,(PathPass)
        OR A
        JR Z,.rec
        LD C,(HL)
        INC HL
        LD B,(HL)
        DEC HL
        INC BC
        INC BC                          ; длина и знаки
        LDIR
        RET
.rec:   LD BC,K_NAME
        LDIR
        LD A,(KEYBUF+K_LEN)
        LD C,A
        LDIR                            ; имя: 1..255 знаков, B=0
        RET

; R (HL — ключ) против L (DE — ключ на месте или KEYBUF); оба доступны.
; CF=1 — R раньше L. Меняет всё, кроме IX.
SortLess:
        LD A,(PathPass)
        OR A
        JR NZ,PathLess
        PUSH HL                         ; ранг каталога со старшего байта,
        PUSH DE                         ; затем имя
        LD BC,K_DATE+1
        ADD HL,BC
        EX DE,HL
        ADD HL,BC                       ; HL — L, DE — R
        LD A,(DE)
        CP (HL)
        JR NZ,.differ
        DEC HL
        DEC DE
        LD A,(DE)
        CP (HL)
.differ:
        POP DE
        POP HL
        RET NZ                          ; CF=1 — у R меньше
; Имя R (HL — признак R) против имени L (DE — признак L). CF=1 — R раньше.
; Знаки сверяются как есть, FoldLow — только на несовпадении; при равном
; начале раньше короткое.
NameLess:
        LD BC,K_LEN
        ADD HL,BC
        EX DE,HL
        ADD HL,BC                       ; HL — длина L, DE — длина R
        LD C,(HL)
        LD A,(DE)
        LD B,A
        CP C                            ; CF=1 — R короче
        PUSH AF                         ; итог при равном начале
        JR C,.min
        LD B,C
.min:   INC HL
        INC DE
.next:  LD A,(DE)
        CP (HL)
        JR NZ,.diff
.same:  INC HL
        INC DE
        DJNZ .next
        POP AF                          ; равны — CF=0
        RET
.diff:  LD A,(HL)
        CALL FoldLow
        LD C,A
        LD A,(DE)
        CALL FoldLow
        CP C                            ; CF=1 — знак R меньше
        JR Z,.same                      ; разница только в регистре
        POP BC                          ; флаги целы
        RET

; Путь R (HL — [длина 2][знаки]) против пути L (DE). CF=1 — R раньше.
; Как NameLess, но длина — 2 байта (путь до PATHMAX), а «\» — меньше всех.
PathLess:
        LD C,(HL)
        INC HL
        LD B,(HL)
        INC HL                          ; BC — длина R, HL — знаки R
        PUSH HL
        EX DE,HL
        LD E,(HL)
        INC HL
        LD D,(HL)
        INC HL                          ; DE — длина L, HL — знаки L
        EX (SP),HL                      ; HL — знаки R, в стеке — знаки L
        PUSH HL
        LD H,B
        LD L,C
        OR A
        SBC HL,DE                       ; CF=1 — R короче
        JR C,.rmin
        LD B,D
        LD C,E                          ; сверять — длину L
.rmin:  POP DE                          ; DE — знаки R
        POP HL                          ; HL — знаки L
        PUSH AF                         ; итог при равном начале
.next:  LD A,B
        OR C
        JR Z,.tie
        LD A,(DE)
        CP (HL)
        JR NZ,.diff
.same:  INC HL
        INC DE
        DEC BC
        JR .next
.tie:   POP AF                          ; CF=1 — R короче, равны — CF=0
        RET
.diff:  PUSH BC
        LD A,(HL)
        CALL PathKey
        LD C,A
        LD A,(DE)
        CALL PathKey
        CP C                            ; CF=1 — знак R меньше
        POP BC
        JR Z,.same                      ; разница только в регистре
        POP BC                          ; итог при равном начале не нужен,
        RET                             ; флаги целы
; Знак пути для сравнения: «\» — 0, меньше всех; латиница — строчной.
PathKey:
        CP #5C
        JR NZ,FoldLow
        XOR A
        RET

; Латинская заглавная — строчной.
FoldLow:
        CP 'A'
        RET C
        CP 'Z'+1
        RET NC
        OR #20
        RET

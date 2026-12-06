; FIND — поиск файлов и каталогов для Wild Commander по F9. UTF-8 без BOM.
;
; Тип запуска #17 (+197): клавиша F9 в панелях, подпись — +198. Поиск — на
; устройстве текущей панели: от её текущего каталога (с подкаталогами) или по
; всему устройству от корня. Маска: «*» и пробел — любое число любых знаков,
; «?» — ровно один; текст без «*» и пробела ищется как часть имени (doom =
; *doom*); регистр латиницы и кириллицы не важен; сверяется длинное имя, как
; его показывает панель. Найденное — список файлов и каталогов; Enter —
; переход: плагин кладёт запрос «путь, #FF, имя, 0» по адресу из +228 и
; возвращает A=5, ядро (WCINI.PLUGIN_RESULT) ведёт панель по пути и ставит
; курсор на имя.
;
; Скорость: каталог FAT не упорядочен, поэтому каждое имя сравнивается — но
; один раз и быстро (search.inc, mask.inc): маска разбирается заранее, имя
; отсекается по длине и по хвосту после последней «*» до общего сравнения;
; каждый сектор каталога читается не больше двух раз, каталог без
; подкаталогов — один раз; память — стек пачек, без пересортировок.
; Найденное — по полному пути: каталог по пути, в каталоге — по имени
; (sort.inc), слиянием за n·log n сравнений; колонки — имя, путь, размер.
        DEVICE ZXSPECTRUM128
        ORG 0
FileStart:
        DS 16,0
        DB "WildCommanderMDL",#10,0
        DB PAGES,0                      ; +34 страниц, +35 страница входа
        DB 0,(CodeEnd-CodeStart+511)/512
        DS 10,0
        DS 15,0
        DB 0
        DS 96,0                         ; расширений нет
        DB 0
        DD #FFFFFFFF
NameHeader:
        DB "File search"
        DS 32-($-NameHeader),32
        DB #17                          ; +197: по F9
        DB "Find  "                     ; +198: подпись F9
        DS 24,0
        DW GOREQ                        ; +228: адрес запроса перехода (код 5)
        DS 30,0
        DS 252,0
        ASSERT $ == 512
        DISP #8000

        INCLUDE "consts.inc"

CodeStart:
Entry:
        CP #17
        JR Z,.f9
        XOR A                           ; только по F9
        RET
.f9:    PUSH IX
; Прерывания на входе (IFF2 — P/V у LD A,I). На NMOS Z80 IRQ, совпавший с
; LD A,I, даёт ложный P/V=0; обработчик IM2 WC увеличивает счётчик TIMER —
; его изменение к концу обнуления состояния выдаёт, что прерывания были
; разрешены (так же — шлюз ядра, CORE32.ASM; 2026-12-06).
        LD A,(TIMER)
        LD C,A
        LD A,I
        PUSH AF
        PUSH BC
        LD HL,State
        LD DE,State+1
        LD BC,StateEnd-State-1
        LD (HL),0
        LDIR
        LD (PanelIX),IX                 ; после обнуления состояния
        POP BC
        POP AF
        JP PE,.irqon
        LD A,(TIMER)
        CP C
        JR Z,.irqoff
.irqon: LD A,1
        LD (SavedIFF),A
.irqoff:
        CALL ReadPanelPath
        LD A,API_GEDPL                  ; основной текстовый режим WC
        CALL WLD
        CALL FoldInit
        CALL Main
        PUSH AF
        LD A,API_RELEASE                ; клавиша выхода не должна достаться WC
        CALL WLD
        POP AF
        POP IX
        LD B,A
        LD A,(SavedIFF)
        OR A
        LD A,B
        DI                              ; окна ждали кадр с EI: прерывания —
        RET Z                           ; как были на входе (2026-12-06)
        EI
        RET

; Окно маски, поиск, список. Выход: A=0 — просто выйти; A=5 — перейти к
; найденному (запрос в GOREQ).
Main:
.ask:   CALL AskMask
        JR C,.quit
        LD A,(Mode)
        OR A
        JR NZ,.go
        LD A,(PathTooLong)
        OR A
        JR Z,.go
        LD HL,MsgLongPath
        CALL ShowError
        JR .ask
.go:    CALL Search
        CALL SortResults                ; по полному пути (sort.inc)
        CALL Report
        LD HL,(Count)
        LD A,H
        OR L
        JR NZ,.list
        LD A,(StopWhy)
        CP 1
        JR Z,.ask                       ; Esc, ничего не найдено — снова маска
        CALL NothingFound
        JR .ask
.list:  CALL ResultList
        JR C,.ask
        CALL CloseMain
        LD A,5
        RET
.quit:  CALL CloseMain
        XOR A
        RET

; Путь панели («N:\КАТ\», #FF) из страницы путей WC (#F7) — в PATHBUF,
; длина — PanelPathLen. Страница подключается в #C000 напрямую (как MNGP
; ядра: тень #6003 и порт), затем прежняя возвращается. Путь длиннее
; PATHMAX — PathTooLong (поиск из текущего каталога недоступен), в PATHBUF
; тогда только «N:\».
ReadPanelPath:
        LD IX,(PanelIX)
        LD L,(IX+PANEL_PATHEND)
        LD H,(IX+PANEL_PATHEND+1)
        LD E,(IX+PANEL_PATH)
        LD D,(IX+PANEL_PATH+1)
        OR A
        SBC HL,DE                       ; длина пути
        PUSH HL
        LD BC,PATHMAX
        SBC HL,BC                       ; CF=0 после SBC выше
        POP BC
        JR C,.fits
        LD A,1
        LD (PathTooLong),A
        LD BC,3
.fits:  LD (PanelPathLen),BC
        LD A,D
        ADD A,#C0
        LD H,A
        LD L,E
        LD A,(WC_PG3)
        PUSH AF
        PUSH BC
        LD A,PATH_PAGE
        LD (WC_PG3),A
        LD BC,PORT_PG3
        OUT (C),A
        POP BC
        LD DE,PATHBUF
        LD A,B
        OR C
        JR Z,.back
        LDIR
.back:  POP AF
        LD (WC_PG3),A
        LD BC,PORT_PG3
        OUT (C),A
        RET

        INCLUDE "mask.inc"
        INCLUDE "search.inc"
        INCLUDE "sort.inc"
        INCLUDE "ui.inc"
        INCLUDE "state.inc"
CodeEnd:
        ASSERT CodeEnd <= SECBUF
        ENT
        DS ((CodeEnd-CodeStart+511)/512)*512-(CodeEnd-CodeStart),0
FileEnd:
        SAVEBIN "build/FIND.WMF",FileStart,FileEnd-FileStart

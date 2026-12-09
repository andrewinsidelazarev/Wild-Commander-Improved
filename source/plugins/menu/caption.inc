; caption.inc — правка подписи пункта (F4). Вторая часть кода (PART2).
; Подпись строки курсора — в поле ввода на её месте: «[подпись___]», до
; CAPTION_MAX знаков (дальше F2 не показывает); знаки — ASCII и кириллица
; CP866 с раскладкой строкового редактора WC (Ctrl+Shift — язык; флаг общий
; с WC, F6 и FIND). Курсор поля — мигающая клетка за последним знаком, как в
; FIND. Enter — подпись в запись, Esc — оставить как была. Подпись пункта
; меню стала другой — правка (CapDirty, «*» в заголовке).

EditCaption:
        LD HL,(Sel)
        CALL ItemAt
        LD (EdRec),HL
        CALL CapAt
        LD A,(HL)
        LD (EdLen),A
        LD C,A
        LD B,0
        INC HL
        LD DE,EDBUF
        OR A
        JR Z,.foot
        LDIR
.foot:  CALL EditFoot
        LD A,API_RELEASE                ; F4 — не повторять
        CALL Wc
.redraw:
        CALL EditRow
.loop:  EI
        HALT
        CALL EditBlink
        LD A,API_ESC
        CALL Wc
        JR NZ,.done
        LD A,API_ENTER
        CALL Wc
        JR NZ,.accept
        CALL LangKey
        JR NZ,.loop
        LD A,API_BACKSPACE
        CALL Wc
        JR NZ,.back
        XOR A                           ; знак с раскладкой
        EX AF,AF'
        LD A,API_KBSCN
        CALL Wc
        JR Z,.loop
        CALL CapChar
        JR C,.loop
        LD C,A
        LD A,(EdLen)
        CP CAPTION_MAX
        JR NC,.loop
        LD HL,EDBUF
        LD E,A
        LD D,0
        ADD HL,DE
        LD (HL),C
        INC A
        LD (EdLen),A
        JR .redraw
.back:  LD A,(EdLen)
        OR A
        JR Z,.loop
        DEC A
        LD (EdLen),A
        JR .redraw
.accept:
        CALL EditStore
.done:  LD A,API_RELEASE                ; Enter и Esc — не редактору
        CALL Wc
        LD HL,FootKeys
        JP Footer

; Подпись из EDBUF — в запись EdRec, если она другая; запись в меню — правка.
EditStore:
        LD HL,(EdRec)
        CALL CapAt
        LD A,(EdLen)
        CP (HL)
        JR NZ,.store
        OR A
        RET Z
        LD B,A
        PUSH HL
        INC HL
        LD DE,EDBUF
.cmp:   LD A,(DE)
        CP (HL)
        JR NZ,.differ
        INC HL
        INC DE
        DJNZ .cmp
        POP HL
        RET                             ; та же
.differ:
        POP HL
.store: LD A,(EdLen)
        LD (HL),A
        INC HL
        EX DE,HL
        LD HL,EDBUF
        LD C,A
        LD B,0
        OR A
        JR Z,.mark
        LDIR
.mark:  LD HL,(EdRec)
        BIT 0,(HL)                      ; FLAG_ON
        RET Z                           ; не в меню: в wc.mnu её нет
        LD A,1
        LD (CapDirty),A
        JP Compare

; Строка курсора — с полем правки «[подпись___]» с колонки X_CAP-1, цветом
; окна; курсор поля EditBlink нарисует сразу.
EditRow:
        CALL FillLine
        LD HL,(Sel)
        CALL ItemLine
        LD HL,LINE+X_CAP-1
        LD (HL),'['
        INC HL
        EX DE,HL
        LD HL,EDBUF
        LD A,(EdLen)
        LD C,A
        LD B,0
        OR A
        JR Z,.pad
        LDIR
.pad:   LD A,(EdLen)
        SUB CAPTION_MAX
        JR Z,.shut
        NEG
        LD B,A
        LD A,'_'
.fill:  LD (DE),A
        INC DE
        DJNZ .fill
.shut:  LD A,']'
        LD (DE),A
        CALL EditY
        LD A,COL_WINDOW
        CALL PutLine
        LD A,(WC_FRAMES)
        LD (BlinkBase),A                ; курсор — с начала мигания
        LD A,COL_WINDOW
        LD (CurColor),A                 ; клетки курсора ещё нет
        RET
; Строка окна строки курсора — в D. Меняет A, DE, HL.
EditY:  LD HL,(Sel)
        LD DE,(Top)
        OR A
        SBC HL,DE
        LD A,L
        ADD A,LIST_Y
        LD D,A
        RET

; Курсор поля: клетка за последним знаком (поле полно — «]») цветом курсора,
; 16 кадров горит, 16 нет. Меняет всё, кроме IY.
EditBlink:
        LD A,(BlinkBase)
        LD C,A
        LD A,(WC_FRAMES)
        SUB C
        AND #10
        LD A,COL_CURSOR
        JR Z,.want
        LD A,COL_WINDOW
.want:  LD HL,CurColor
        CP (HL)
        RET Z                           ; клетка уже такая
        LD (HL),A
        PUSH AF
        CALL EditY
        LD A,(EdLen)
        LD C,'_'
        CP CAPTION_MAX
        JR C,.char
        LD C,']'
.char:  LD HL,CurChar
        LD (HL),C
        ADD A,X_CAP+1                   ; «[» — в колонке X_CAP окна
        LD E,A
        LD BC,1
        LD IX,Window
        LD A,API_PRSRW
        CALL WLD                        ; без MapData: см. PaintA
        POP AF
        JP PaintA

; Ctrl+Shift — сменить язык ввода, как строковый редактор WC (и FIND): флаг
; LANG общий с WC, знаки API 42 берёт по нему. Ждём отпускания — одно
; нажатие меняет язык один раз — и выводим подсказку рамки заново. Выход:
; Z — Ctrl+Shift не нажаты; NZ — язык сменён.
LangKey:
        LD A,API_CTRL
        CALL Wc
        RET Z
        LD A,API_SHIFT
        CALL Wc
        RET Z
        LD A,(WC_LANG)
        XOR 1
        LD (WC_LANG),A
        LD A,API_RELEASE
        CALL Wc
        CALL EditFoot
        OR 1
        RET
; Подсказка рамки правки — с языком ввода (ENG или RUS по LANG).
EditFoot:
        LD A,(WC_LANG)
        AND 1
        LD HL,TxtEng
        JR Z,.copy
        LD HL,TxtRus
.copy:  LD DE,FootLang
        LD BC,3
        LDIR
        LD HL,FootEdit
; Подсказка HL — в нижнюю рамку окна (как её выводит PRWOW). Подсказки
; редактора одной длины: новая перекрывает прежнюю целиком.
Footer: LD A,(Window+5)
        DEC A
        LD D,A
        LD E,0
        LD IX,Window
        LD A,API_TXTPR
        JP Wc

; Знак подписи: ASCII #20..#7E и буквы кириллицы CP866. CF=1 — не годится.
CapChar:
        CP #20
        RET C
        CP #7F
        CCF
        RET NC
        CP #80
        RET C                           ; #7F
        CP #B0
        CCF
        RET NC                          ; А..п
        CP #E0
        RET C                           ; псевдографика
        CP #F2
        CCF
        RET                             ; р..я, Ё, ё

FootEdit:       DB #0E,#09
FootLang:       DB "ENG  Ctrl+Shift - language  Enter - accept  Esc - cancel",0
        ASSERT $-FootLang-1 == FootKeysLen
TxtEng:         DB "ENG"
TxtRus:         DB "RUS"

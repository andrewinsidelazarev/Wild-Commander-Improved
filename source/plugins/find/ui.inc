; ui.inc — окна плагина. Окна по центру экрана (X, Y = 255 — центрирует WC)
; в любом текстовом режиме; у окна экрана подсказка клавиш — по центру нижней
; рамки, как в WC Setup и FORMAT. Окно маски и окно хода — одного размера,
; окно списка — почти во весь экран: высота от HEI (25, 30, 36 строк).
; Нештатное — модальным красным окном в стиле ERWND поверх окна экрана;
; слишком короткая маска — красной строкой подсказки в самом окне маски.

WIN_W           EQU 52
WIN_H           EQU 8                   ; строки 1..6
TEXT_W          EQU WIN_W-2
COL_WINDOW      EQU #1F                 ; как панели WC: фон синий, текст белый
COL_CURSOR      EQU #F0                 ; курсор: белая полоса, чёрный текст
COL_DIR         EQU #1E                 ; строка папки в списке: жёлтым
MODAL_W         EQU 46
MODAL_TEXT      EQU MODAL_W-2
COL_MODAL       EQU %00101111           ; как ERWND: фон красный, текст белый
COL_ALERT       EQU COL_MODAL           ; строка окна: маска слишком короткая
LIST_W          EQU 76
LIST_TEXT       EQU LIST_W-2            ; 74
LIST_GAP        EQU 6                   ; окно списка ниже экрана на столько строк
                                        ; (было 4; по просьбе пользователя
                                        ; 2026-12-06 — на строку меньше сверху и
                                        ; снизу: видны путь панели и её низ)
; Строка списка (LIST_TEXT = 74): пробел, имя (NAME_W; длинное — начало и
; «...»), пробел, путь каталога от начала поиска (PATH_W; длинный — «...» и
; конец, с 2026-12-06: видно, чем строки различаются), пробел, размер или
; <DIR> справа (SIZE_W), пробел.
NAME_W          EQU 30
PATH_W          EQU 30
NAME_X          EQU 1
PATH_X          EQU NAME_X+NAME_W+1
SIZE_W          EQU 10
        ASSERT PATH_X+PATH_W+1+SIZE_W+1 == LIST_TEXT
INFO_W          EQU LIST_TEXT-2         ; строка пути под разделителем
FIELD_L         EQU (TEXT_W-46)/2       ; подписи полей (14) и значения (32)
VALUE_L         EQU FIELD_L+14

; --- окна -----------------------------------------------------------------

; Окно экрана с подсказкой HL на нижней рамке; прежнее окно закрывается.
OpenScreen:
        PUSH HL
        LD HL,ScreenTemplate
        LD A,TEXT_W
        JR OpenWin
; Окно списка высотой HEI-LIST_GAP, заголовок — TitleBuf.
OpenList:
        PUSH HL
        LD HL,ListTemplate
        LD A,LIST_TEXT
OpenWin:
        LD (TextW),A
        PUSH HL
        CALL CloseMain
        POP HL
        LD DE,Window
        LD BC,22
        LDIR
        POP HL
        LD (Window+14),HL
        LD A,(Window+5)
        OR A
        JR NZ,.height
        LD A,(HEI)
        SUB LIST_GAP
        LD (Window+5),A
.height:
        LD IX,Window
        LD A,API_PRWOW
        CALL WLD
        LD A,1
        LD (WindowOpen),A
        RET
CloseMain:
        LD A,(WindowOpen)
        OR A
        RET Z
        LD IX,Window
        LD A,API_RRESB
        CALL WLD
        XOR A
        LD (WindowOpen),A
        RET
ScreenTemplate:
        DB #84,0,255,255,WIN_W,WIN_H,COL_WINDOW,0
        DW 0
        DB 0,0
        DW Title,0,0,0,0
ListTemplate:
        DB #84,0,255,255,LIST_W,0,COL_WINDOW,0
        DW 0
        DB 2,0                          ; разделитель: под ним строка пути
        DW TitleBuf,0,0,0,0
Title:  DB #0E,#09,"FILE SEARCH",0

; Модальное окно высотой A с заголовком HL и подсказкой DE на нижней рамке.
OpenModal:
        PUSH DE
        PUSH HL
        PUSH AF
        LD HL,ModalTemplate
        LD DE,Modal
        LD BC,22
        LDIR
        POP AF
        LD (Modal+5),A
        POP HL
        LD (Modal+12),HL
        POP DE
        LD (Modal+14),DE
        LD IX,Modal
        LD A,API_PRWOW
        JP WLD
CloseModal:
        LD IX,Modal
        LD A,API_RRESB
        JP WLD
ModalTemplate:
        DB 4+16+128,0,255,255,MODAL_W,4,COL_MODAL,0
        DW 0
        DB 0,0
        DW 0,0,0,0,0
; Строка D модального окна: текст HL (до нуля) по центру.
ModalLine:
        CALL StrLen
        LD A,C
        OR A
        RET Z
        LD A,MODAL_TEXT
        SUB C
        SRL A
        INC A
        LD E,A
        LD IX,Modal
        LD A,API_PRSRW
        JP WLD

; Ошибка (заголовок ERROR) или предупреждение (WarnModal, WARNING) —
; модальным окном поверх окна экрана: текст HL — одна или две строки через
; 0 (вторая может быть пустой). Над текстом пустая строка под заголовком, под
; ним нижняя рамка с «Press any key». Любая клавиша закрывает окно.
ShowError:
        LD DE,TitleError
        JR ShowModal
WarnModal:
        LD DE,TitleWarning
ShowModal:
        LD (ModalTitle),DE
        PUSH HL
.next:  LD A,(HL)                       ; вторая строка — за нулём первой
        INC HL
        OR A
        JR NZ,.next
        LD A,(HL)
        OR A
        LD A,2+2
        JR Z,.height
        INC A
.height:
        PUSH HL
        LD HL,(ModalTitle)
        LD DE,FootKey
        CALL OpenModal
        POP HL
        LD D,3
        CALL ModalLine
        POP HL
        LD D,2
        CALL ModalLine
        CALL WaitKey
        JP CloseModal

; Дождаться отпускания, затем любой клавиши.
WaitKey:
        LD A,API_RELEASE
        CALL WLD
.wait:  EI
        HALT
        LD A,API_ANYKEY
        CALL WLD
        JR Z,.wait
        LD A,API_RELEASE
        JP WLD

; --- строки окна экрана --------------------------------------------------

; LINE — пробелы (80); регистры, кроме A, целы.
FillLine:
        PUSH HL
        PUSH DE
        PUSH BC
        LD HL,LINE
        LD DE,LINE+1
        LD BC,79
        LD (HL),32
        LDIR
        POP BC
        POP DE
        POP HL
        RET
; Строка D окна: текст HL (до нуля) по центру, цвет окна (CenterRow) или A
; (CenterRowA). Для нечётной разницы поле слева меньше на клетку.
CenterRow:
        LD A,COL_WINDOW
CenterRowA:
        LD (RowColor),A
        PUSH DE
        CALL FillLine
        CALL StrLen
        LD A,(TextW)
        CP C
        JR NC,.fits
        LD C,A
.fits:  SUB C
        SRL A
        LD E,A
        LD D,0
        LD A,C
        OR A
        JR Z,.print
        PUSH HL
        LD HL,LINE
        ADD HL,DE
        EX DE,HL
        POP HL
        LDIR
.print: POP DE
        LD A,(RowColor)
; LINE (TextW знаков) — в строку D окна цветом A.
PutLine:
        PUSH AF
        LD E,1
        LD HL,LINE
        LD A,(TextW)
        LD C,A
        LD B,0
        LD IX,Window
        LD A,API_PRSRW
        CALL WLD
        POP AF
; Цвет A — только что выведенным знакам.
Paint:
        EX AF,AF'
        LD A,API_PRIAT
        JP WLD

; (HL) -> (DE) до нуля; DE — за последним знаком (ноль не ставится).
CopyZ:  LD A,(HL)
        OR A
        RET Z
        LD (DE),A
        INC HL
        INC DE
        JR CopyZ

; --- маска ----------------------------------------------------------------

; Окно маски. Выход: CF=1 — Esc (выйти из плагина); CF=0 — Enter (искать).
; Enter при маске меньше чем из двух значащих знаков (MaskSignif) поиск не
; начинает: строка подсказки становится красной, до следующей правки.
AskMask:
        CALL LangFoot
        LD HL,FootMask
        CALL OpenScreen
        XOR A
        LD (HintAlert),A
        CALL MaskHint
        LD A,API_RELEASE
        CALL WLD
.redraw:
        CALL MaskRows
        LD A,(HintAlert)
        OR A
        JR Z,.loop
        XOR A
        LD (HintAlert),A
        CALL MaskHint
.loop:  EI
        HALT
        CALL MaskBlink
        LD A,API_ESC
        CALL WLD
        JP NZ,.esc
        LD A,API_ENTER
        CALL WLD
        JP NZ,.enter
        CALL LangKey
        JP NZ,.loop
        LD A,API_UP
        CALL WLD
        JR NZ,.field0
        LD A,API_DOWN
        CALL WLD
        JR NZ,.field1
        LD A,API_TAB
        CALL WLD
        JR NZ,.swap
        LD A,(Field)
        OR A
        JR Z,.mask
        LD A,API_LEFT                   ; поле «где искать»: стрелки и пробел
        CALL WLD
        JR NZ,.mode
        LD A,API_RIGHT
        CALL WLD
        JR NZ,.mode
        XOR A
        EX AF,AF'
        LD A,API_KBSCN
        CALL WLD
        JR Z,.loop
        CP ' '
        JR NZ,.loop
.mode:  LD A,(Mode)
        XOR 1
        LD (Mode),A
        JR .redraw
.swap:  LD A,(Field)
        XOR 1
        JR .field
.field0:
        XOR A
        JR .field
.field1:
        LD A,1
.field: LD (Field),A
        JR .redraw
.mask:  LD A,API_BACKSPACE
        CALL WLD
        JR NZ,.back
        LD A,API_DELETE
        CALL WLD
        JR NZ,.clear
        XOR A
        EX AF,AF'
        LD A,API_KBSCN                  ; знак с раскладкой
        CALL WLD
        JP Z,.loop
        CALL MaskChar
        JP C,.loop
        LD C,A
        LD A,(MaskLen)
        CP MASKMAX
        JP NC,.loop
        LD HL,MaskTxt
        LD E,A
        LD D,0
        ADD HL,DE
        LD (HL),C
        INC A
        LD (MaskLen),A
        JP .redraw
.back:  LD A,(MaskLen)
        OR A
        JP Z,.loop
        DEC A
        LD (MaskLen),A
        JP .redraw
.clear: XOR A
        LD (MaskLen),A
        JP .redraw
.esc:   SCF
        RET
.enter: CALL MaskSignif
        CP 2
        JR NC,.go
        LD HL,TxtShort
        LD D,5
        LD A,COL_ALERT
        CALL CenterRowA
        LD A,1
        LD (HintAlert),A
        LD A,API_RELEASE
        CALL WLD
        JP .loop
.go:    LD A,API_RELEASE
        CALL WLD
        OR A
        RET
; Ctrl+Shift — сменить язык ввода, как строковый редактор WC (L7143_20 в
; PS2P, им пользуется F6): флаг LANG общий с WC, знаки API 42 берёт по нему.
; Затем ждём отпускания (USPO, как там же), чтобы одно нажатие не переключило
; язык много раз, и выводим подсказку нижней рамки заново — тем же TXTPR, что
; и PRWOW (строка высота-1, X=0); длина та же, старый текст перекрыт целиком.
; Выход: Z — Ctrl+Shift не нажаты; NZ — язык сменён.
LangKey:
        LD A,API_CTRL
        CALL WLD
        RET Z
        LD A,API_SHIFT
        CALL WLD
        RET Z
        LD A,(WC_LANG)
        XOR 1
        LD (WC_LANG),A
        LD A,API_RELEASE
        CALL WLD
        CALL LangFoot
        LD HL,FootMask
        LD DE,256*(WIN_H-1)
        LD IX,Window
        LD A,API_TXTPR
        CALL WLD
        OR 1                            ; NZ: клавиши уже обработаны
        RET
; Язык в подсказке нижней рамки окна маски — ENG или RUS по LANG.
LangFoot:
        LD A,(WC_LANG)
        AND 1
        LD HL,TxtEng
        JR Z,.copy
        LD HL,TxtRus
.copy:  LD DE,FootLang
        LD BC,3
        LDIR
        RET

; Строка 5 окна маски — подсказка.
MaskHint:
        LD HL,TxtHint
        LD D,5
        JP CenterRow

; Знак маски: ASCII #20..#7E и буквы кириллицы CP866. CF=1 — не годится.
MaskChar:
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

; Курсор поля маски (2026-12-06, по просьбе пользователя: маска на белом
; неудобна и не видно, где ввод): клетка за последним знаком цветом курсора,
; 16 кадров горит, 16 нет; после правки (MaskRows) — сразу горит. Только
; когда выбрано поле маски. Меняет всё, кроме IY.
MaskBlink:
        LD A,(Field)
        OR A
        RET NZ                          ; выбрано «Search in» — курсора нет
        LD A,(BlinkBase)
        LD C,A
        LD A,(TIMER)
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
        LD A,(MaskLen)
        LD C,'_'
        CP MASKMAX
        JR C,.char
        LD C,']'                        ; маска полна — на скобке
.char:  LD HL,CurChar
        LD (HL),C
        ADD A,2+VALUE_L                 ; «[» — в столбце 1+VALUE_L
        LD E,A
        LD D,2
        LD BC,1
        LD IX,Window
        LD A,API_PRSRW
        CALL WLD
        POP AF
        JP Paint

; Строки 2 и 3: поля «Name mask» и «Search in». Маска — всегда цветом окна
; (курсор рисует MaskBlink); у «Search in», если оно выбрано, значение —
; цветом курсора.
MaskRows:
        LD A,(TIMER)
        LD (BlinkBase),A                ; курсор — сразу, с начала мигания
        LD A,COL_WINDOW
        LD (CurColor),A                 ; поле перерисовано: клетки нет
        LD DE,LINE2                     ; «[маска_____]»
        LD A,'['
        LD (DE),A
        INC DE
        LD HL,MaskTxt
        LD A,(MaskLen)
        LD C,A
        LD B,0
        OR A
        JR Z,.pad
        LDIR
.pad:   LD A,(MaskLen)
        SUB MASKMAX
        NEG
        JR Z,.shut
        LD B,A
        LD A,'_'
.fill:  LD (DE),A
        INC DE
        DJNZ .fill
.shut:  LD A,']'
        LD (DE),A
        INC DE
        XOR A
        LD (DE),A
        LD HL,TxtMaskLabel
        LD D,2
        OR A                            ; CF=0: значение — цветом окна
        CALL FieldRow
        LD HL,TxtHere
        LD A,(Mode)
        OR A
        JR Z,.where
        LD HL,TxtDrive
.where: LD DE,LINE2
        CALL CopyZ
        XOR A
        LD (DE),A
        LD HL,TxtWhereLabel
        LD D,3
        LD A,(Field)
        NEG                             ; CF=1 — выбрано это поле
; Строка D: подпись HL с FIELD_L и значение LINE2 с VALUE_L; при CF=1
; значение — цветом курсора.
FieldRow:
        PUSH AF
        PUSH DE
        CALL FillLine
        LD DE,LINE+FIELD_L
        CALL CopyZ
        LD HL,LINE2
        LD DE,LINE+VALUE_L
        LD B,0
.copy:  LD A,(HL)
        OR A
        JR Z,.print
        LD (DE),A
        INC HL
        INC DE
        INC B
        JR .copy
.print: POP DE
        PUSH BC
        PUSH DE
        LD A,COL_WINDOW
        CALL PutLine
        POP DE
        POP BC
        POP AF
        RET NC
        LD C,B
        LD B,0
        LD E,1+VALUE_L
        LD HL,LINE+VALUE_L
        LD IX,Window
        LD A,API_PRSRW
        CALL WLD
        LD A,COL_CURSOR
        JP Paint

; --- ход поиска -----------------------------------------------------------

; Окно хода — одно на весь поиск: сразу «Search started», затем каталог и
; счёт найденного (раз в 10 кадров, на месте, без мигания).
ProgressOpen:
        LD HL,FootStop
        CALL OpenScreen
        CALL PatternLine
        LD D,2
        CALL CenterRow
        LD HL,TxtStarted
        LD D,3
        CALL CenterRow
        JP FoundRow
ProgressUpdate:
        LD HL,PATHBUF
        LD BC,(PathLen)
        LD DE,LINE2
        LD A,TEXT_W-4
        CALL TailText
        LD HL,LINE2
        LD D,3
        CALL CenterRow
FoundRow:
        LD DE,LINE2
        LD HL,TxtFound
        CALL CopyZ
        LD HL,(Count)
        CALL Decimal16
        XOR A
        LD (DE),A
        LD HL,LINE2
        LD D,5
        JP CenterRow

; LINE2 — «Searching for МАСКА»; HL = LINE2.
PatternLine:
        LD DE,LINE2
        LD HL,TxtSearchFor
        CALL CopyZ
        LD HL,PATTERN
        CALL CopyZ
        XOR A
        LD (DE),A
        LD HL,LINE2
        RET

; Ничего не найдено — в окне экрана, любая клавиша — снова маска.
NothingFound:
        LD HL,FootKey
        CALL OpenScreen
        LD HL,TxtNothing
        LD D,3
        CALL CenterRow
        LD HL,PATTERN
        LD D,4
        CALL CenterRow
        JP WaitKey

; Итог поиска, если он нештатный: отказ чтения, память, пропущенные каталоги.
Report:
        LD A,(StopWhy)
        CP 2
        LD HL,MsgReadError
        JP Z,ShowError
        CP 3
        LD HL,MsgNoMemory
        JP Z,ShowError
        LD HL,(Skipped)
        LD A,H
        OR L
        RET Z
        PUSH HL
        LD DE,LINE2                     ; «Folders not searched: N»
        LD HL,TxtSkipped
        CALL CopyZ
        POP HL
        CALL Decimal16
        XOR A
        LD (DE),A
        INC DE
        LD HL,TxtSkipped2
        CALL CopyZ
        XOR A
        LD (DE),A
        INC DE
        LD (DE),A
        LD HL,LINE2
        JP WarnModal

; Конец строки HL длиной BC — в DE, не длиннее A знаков: длинная строка —
; «...» и последние A-3 знака. DE — на нуле за текстом.
TailText:
        LD (TailMax),A
        PUSH HL
        LD L,A
        LD H,0
        OR A
        SBC HL,BC                       ; влезает?
        POP HL
        JR NC,.copy
        PUSH HL
        LD A,(TailMax)
        SUB 3
        LD L,A
        LD H,0
        EX DE,HL
        LD (HL),'.'
        INC HL
        LD (HL),'.'
        INC HL
        LD (HL),'.'
        INC HL
        EX DE,HL
        PUSH DE
        LD D,H
        LD E,L                          ; DE — сколько оставить
        POP HL
        EX (SP),HL                      ; HL — строка, в стеке — выход
        ADD HL,BC
        OR A
        SBC HL,DE                       ; HL — начало хвоста
        LD B,D
        LD C,E
        POP DE
.copy:  LD A,B
        OR C
        JR Z,.end
        LDIR
.end:   XOR A
        LD (DE),A
        RET

; --- список найденного ----------------------------------------------------

; Выход: CF=1 — Esc (снова маска); CF=0 — Enter, запрос перехода в GOREQ.
ResultList:
        CALL ListTitle
        LD HL,FootList
        CALL OpenList
        LD A,(Window+5)
        SUB 4
        LD (Rows),A
        LD HL,0
        LD (Sel),HL
        LD (Top),HL
        LD A,API_RELEASE
        CALL WLD
.redraw:
        CALL ListRows
.loop:  EI
        HALT
        LD A,API_ESC
        CALL WLD
        JR NZ,.esc
        LD A,API_ENTER
        CALL WLD
        JR NZ,.enter
        LD BC,-1
        LD A,API_UP
        CALL WLD
        JR NZ,.move
        LD BC,1
        LD A,API_DOWN
        CALL WLD
        JR NZ,.move
        LD A,(Rows)
        DEC A
        LD C,A
        LD B,0
        LD A,API_PGDN
        CALL WLD
        JR NZ,.move
        LD HL,0
        OR A
        SBC HL,BC
        LD B,H
        LD C,L
        LD A,API_PGUP
        CALL WLD
        JR NZ,.move
        LD A,API_HOME
        CALL WLD
        JR NZ,.home
        LD A,API_END
        CALL WLD
        JR Z,.loop
        LD HL,(Count)
        DEC HL
        JR .set
.home:  LD HL,0
        JR .set
.move:  LD HL,(Sel)                     ; Sel + BC в пределах 0..Count-1
        BIT 7,B
        JR NZ,.up
        ADD HL,BC
        PUSH HL
        LD DE,(Count)
        OR A
        SBC HL,DE
        POP HL
        JR C,.set
        LD HL,(Count)                   ; за концом — на последний
        DEC HL
        JR .set
.up:    ADD HL,BC
        JR C,.set
        LD HL,0
.set:   LD (Sel),HL
        CALL KeepVisible
        JP .redraw
.esc:   SCF
        RET
.enter: LD HL,(Sel)
        CALL BuildRequest
        OR A
        RET

; Top — так, чтобы Sel был на экране.
KeepVisible:
        LD HL,(Sel)
        LD DE,(Top)
        OR A
        SBC HL,DE
        JR NC,.below
        LD HL,(Sel)                     ; выше экрана
        LD (Top),HL
        RET
.below: LD A,(Rows)
        LD E,A
        LD D,0
        SBC HL,DE                       ; Sel-Top-Rows, CF=0
        RET C                           ; на экране
        INC HL
        LD DE,(Top)
        ADD HL,DE
        LD (Top),HL
        RET

; Заголовок списка: «FOUND: N FILES, M FOLDERS».
ListTitle:
        LD DE,TitleBuf
        LD A,#0E
        LD (DE),A
        INC DE
        LD A,#09
        LD (DE),A
        INC DE
        LD HL,TxtFoundTitle
        CALL CopyZ
        LD HL,(Files)
        PUSH HL
        CALL Decimal16
        LD HL,TxtFiles
        CALL CopyZ
        POP HL
        CALL Plural
        LD HL,TxtComma
        CALL CopyZ
        LD HL,(Folders)
        PUSH HL
        CALL Decimal16
        LD HL,TxtFolders
        CALL CopyZ
        POP HL
        CALL Plural
        XOR A
        LD (DE),A
        RET
; Число HL не 1 — «S» в (DE).
Plural: DEC HL
        LD A,H
        OR L
        RET Z
        LD A,'S'
        LD (DE),A
        INC DE
        RET

; Строки списка с Top, курсор на Sel, полоса прокрутки, путь выбранного.
; Папки — жёлтым текстом на фоне окна, файлы — белым.
ListRows:
        LD HL,(Top)
        LD (RowItem),HL
        LD A,1
.row:   LD (RowY),A
        CALL FillLine
        XOR A
        LD (RowAttr),A                  ; пустая строка — цветом окна
        LD HL,(RowItem)
        LD DE,(Count)
        OR A
        SBC HL,DE
        JR NC,.paint                    ; за концом списка — пустая строка
        ADD HL,DE
        CALL ItemLine
.paint: LD HL,(RowItem)
        LD DE,(Sel)
        OR A
        SBC HL,DE
        LD A,COL_CURSOR
        JR Z,.color
        LD A,(RowAttr)
        AND #10
        LD A,COL_WINDOW
        JR Z,.color
        LD A,COL_DIR                    ; папка — жёлтым
.color: PUSH AF
        LD A,(RowY)
        LD D,A
        POP AF
        CALL PutLine
        LD HL,(RowItem)
        INC HL
        LD (RowItem),HL
        LD A,(Rows)
        LD B,A
        LD A,(RowY)
        CP B
        INC A
        JR C,.row
        CALL ScrollBar
        LD HL,(Sel)                     ; строка пути
        CALL BuildRequest
        CALL InfoText
        CALL FillLine
        LD HL,LINE2
        LD DE,LINE+1
        CALL CopyZ
        LD A,(Window+5)
        SUB 2
        LD D,A
        LD A,COL_WINDOW
        JP PutLine

; LINE — строка найденного номер HL: имя, путь его каталога от начала поиска
; (без «\» в конце; длинный — «...» и последние знаки), размер или <DIR>
; справа.
ItemLine:
        CALL Record                     ; HL — запись в #C000
        LD E,(HL)                       ; REC_PATH
        INC HL
        LD D,(HL)
        INC HL
        LD (RowPath),DE
        LD A,(HL)                       ; REC_ATTR
        LD (RowAttr),A
        INC HL
        LD DE,RowSize                   ; REC_SIZE
        LDI
        LDI
        LDI
        LDI
        LD BC,REC_LEN-REC_DATE
        ADD HL,BC
        LD C,(HL)                       ; REC_LEN
        INC HL
        LD B,0
        LD DE,LINE+NAME_X
        LD A,NAME_W
        CALL FitText
        LD HL,(RowPath)                 ; [длина 2][путь с «\» в конце]
        CALL MapRes
        LD C,(HL)
        INC HL
        LD B,(HL)
        INC HL
        LD A,B
        OR C
        JR Z,.size                      ; объект в начале поиска
        DEC BC
        LD DE,LINE+PATH_X
        LD A,PATH_W
        CALL FitTail
.size:  LD A,(RowAttr)
        AND #10
        JR Z,.bytes
        LD HL,TxtDir
        LD DE,LINE+LIST_TEXT-1-5
        JP CopyZ
.bytes: LD HL,RowSize
        LD DE,LINE2
        CALL Decimal32
        LD HL,-LINE2
        ADD HL,DE
        LD C,L
        LD B,0                          ; цифр
        LD HL,LINE+LIST_TEXT-1
        OR A
        SBC HL,BC
        EX DE,HL
        LD HL,LINE2
        LDIR
        RET

; (HL), BC знаков — в (DE), не больше A (4..255): длиннее — первые A-3 и
; «...». Меняет A, BC, DE, HL.
FitText:
        PUSH HL
        LD L,A
        LD H,0
        OR A
        SBC HL,BC                       ; CF=1 — не помещается
        POP HL
        JR NC,.all
        SUB 3
        LD C,A
        LD B,0
        LDIR
        EX DE,HL
        LD (HL),'.'
        INC HL
        LD (HL),'.'
        INC HL
        LD (HL),'.'
        RET
.all:   LD A,B
        OR C
        RET Z
        LDIR
        RET
; То же, но длинный текст — «...» и последние A-3 знака (путь: видно, чем
; строки различаются). Меняет A, BC, DE, HL.
FitTail:
        PUSH HL
        LD L,A
        LD H,0
        OR A
        SBC HL,BC                       ; CF=1 — не помещается
        POP HL
        JR NC,FitText.all
        ADD HL,BC                       ; HL — за последним знаком
        SUB 3
        LD C,A
        LD B,0
        OR A
        SBC HL,BC                       ; HL — начало хвоста
        EX DE,HL
        LD (HL),'.'
        INC HL
        LD (HL),'.'
        INC HL
        LD (HL),'.'
        INC HL
        EX DE,HL
        LDIR
        RET

; Номер HL — смещение записи; страница подключена, HL — адрес записи.
Record:
        INC HL
        CALL IndexPtr
        LD A,(HL)
        INC HL
        LD H,(HL)
        LD L,A
        JP MapRes

; Полоса прокрутки на правой рамке строк списка: дорожка #B0, ползунок #DB
; (как BAR в WC Setup). Список в один экран — рамка как есть.
ScrollBar:
        LD HL,(Count)
        LD A,(Rows)
        LD E,A
        LD D,0
        OR A
        SBC HL,DE
        RET C
        RET Z
        LD HL,(Sel)                     ; ползунок: 1 + Sel*(Rows-1)/(Count-1);
        LD DE,(Count)                   ; оба — вдвое, пока Count-1 > 2047:
        DEC DE                          ; произведение — в 16 битах
.scale: LD A,D
        CP 8
        JR C,.fit
        SRL D
        RR E
        SRL H
        RR L
        JR .scale
.fit:   LD A,(Rows)
        DEC A
        CALL Mul16A
        CALL Div16
        INC L
        LD A,L
        LD (Thumb),A
        LD A,1
.row:   LD (RowY),A
        LD HL,Thumb
        CP (HL)
        LD A,#B0
        JR NZ,.cell
        LD A,#DB
.cell:  LD (LINE),A
        LD A,(RowY)
        LD D,A
        LD E,LIST_W-1
        LD HL,LINE
        LD BC,1
        LD IX,Window
        LD A,API_PRSRW
        CALL WLD
        LD A,(RowY)
        LD HL,Rows
        CP (HL)
        INC A
        JR C,.row
        RET

; HL := HL * A (произведение — в 16 битах). DE цел.
Mul16A: PUSH DE
        LD D,H
        LD E,L
        LD HL,0
        LD B,8
.bit:   ADD HL,HL
        RLA
        JR NC,.zero
        ADD HL,DE
.zero:  DJNZ .bit
        POP DE
        RET
; HL := HL / DE (DE от 1 до 32767). Меняет A, BC.
Div16:  LD A,H
        LD C,L                          ; делимое A:C, частное — туда же
        LD HL,0                         ; остаток
        LD B,16
.bit:   SLA C
        RLA
        ADC HL,HL
        SBC HL,DE                       ; CF=0: остаток меньше DE
        JR NC,.one
        ADD HL,DE
        JR .next
.one:   INC C
.next:  DJNZ .bit
        LD H,A
        LD L,C
        RET

; --- запрос перехода ------------------------------------------------------

; GOREQ := путь каталога найденного номер HL, #FF, имя, 0 (код возврата 5:
; ядро идёт по пути и ставит курсор на имя). Путь — полный «N:\...».
BuildRequest:
        PUSH HL
        LD HL,PATHBUF                   ; начало поиска
        LD DE,GOREQ
        LD BC,(DEPTHOFF)
        LD A,B
        OR C
        JR Z,.base
        LDIR
.base:  LD (ReqPtr),DE
        POP HL
        CALL Record
        LD E,(HL)                       ; ссылка на путь каталога
        INC HL
        LD D,(HL)
        LD BC,REC_LEN-REC_PATH-1
        ADD HL,BC                       ; длина имени
        LD C,(HL)
        INC HL
        PUSH DE
        LD DE,SECBUF                    ; имя — пока в SECBUF
        LDIR
        XOR A
        LD (DE),A
        POP HL
        CALL MapRes                     ; [длина 2][путь]
        LD C,(HL)
        INC HL
        LD B,(HL)
        INC HL
        LD DE,(ReqPtr)
        LD A,B
        OR C
        JR Z,.path
        LDIR
.path:  LD A,#FF
        LD (DE),A
        INC DE
        LD HL,SECBUF
.name:  LD A,(HL)
        LD (DE),A
        INC HL
        INC DE
        OR A
        JR NZ,.name
        RET

; LINE2 — «путь имя» из GOREQ (без #FF), не длиннее INFO_W знаков: длинное —
; «...» и конец.
InfoText:
        LD HL,GOREQ                     ; длина пути
        LD BC,0
.path:  LD A,(HL)
        CP #FF
        JR Z,.name
        INC HL
        INC BC
        JR .path
.name:  LD (PathPart),BC
        INC HL
        CALL StrLen                     ; BC — имя
        LD HL,(PathPart)
        ADD HL,BC
        LD (Total),HL
        LD DE,INFO_W+1
        OR A
        SBC HL,DE
        LD HL,0                         ; пропустить знаков
        LD DE,LINE2
        JR C,.copy
        LD HL,(Total)
        LD BC,INFO_W-3
        OR A
        SBC HL,BC
        LD A,'.'
        LD (DE),A
        INC DE
        LD (DE),A
        INC DE
        LD (DE),A
        INC DE
.copy:  LD BC,(PathPart)                ; пропуск внутри пути?
        PUSH HL
        OR A
        SBC HL,BC
        POP HL
        JR NC,.inname
        PUSH HL                         ; путь с HL, затем всё имя
        LD HL,(PathPart)
        POP BC
        PUSH BC
        OR A
        SBC HL,BC
        LD B,H
        LD C,L
        POP HL
        PUSH BC
        LD BC,GOREQ
        ADD HL,BC
        POP BC
        LDIR
        LD HL,(PathPart)
.inname:                                ; имя — с GOREQ+1+HL
        LD BC,GOREQ+1
        ADD HL,BC
        CALL CopyZ
        XOR A
        LD (DE),A
        RET

; --- числа ----------------------------------------------------------------

; Число HL — десятичными цифрами в (DE); DE — за последней.
Decimal16:
        LD (DecWork),HL
        LD HL,0
        LD (DecWork+2),HL
        LD HL,DecWork
; Число 32 бит (HL) — десятичными цифрами в (DE); DE — за последней.
Decimal32:
        PUSH DE
        LD DE,DecWork
        LD BC,4
        LDIR
        LD DE,DecDigits                 ; цифры — с младшей
.digit: LD B,32
        XOR A
.bit:   LD HL,DecWork
        SLA (HL)
        INC HL
        RL (HL)
        INC HL
        RL (HL)
        INC HL
        RL (HL)
        RLA
        CP 10
        JR C,.low
        SUB 10
        LD HL,DecWork
        INC (HL)
.low:   DJNZ .bit
        ADD A,'0'
        LD (DE),A
        INC DE
        LD HL,(DecWork)
        LD A,H
        OR L
        LD HL,(DecWork+2)
        OR H
        OR L
        JR NZ,.digit
        POP HL                          ; выход
.out:   DEC DE
        LD A,(DE)
        LD (HL),A
        INC HL
        LD A,E
        CP low DecDigits
        JR NZ,.out
        EX DE,HL
        RET

; --- тексты ---------------------------------------------------------------

; Подсказка окна маски начинается с языка ввода (LangFoot): 48 знаков в
; рамке шириной WIN_W — отступы по краям поровну.
FootMask:       DB #0E,#09
FootLang:       DB "ENG  Up/Down - field  Enter - search  Esc - exit"
FootMaskLen     EQU $-FootLang
                DB 0
        ASSERT (WIN_W-FootMaskLen)%2 == 0, подсказка окна маски не по центру рамки
TxtEng:         DB "ENG"
TxtRus:         DB "RUS"
FootStop:       DB #0E,#09,"Esc - stop",0
FootKey:        DB #0E,#09,"Press any key",0
FootList:       DB #0E,#09,"Enter - go to  Esc - new search",0
TitleError:     DB #0E,#09,"ERROR",0
TitleWarning:   DB #0E,#09,"WARNING",0
TxtMaskLabel:   DB "Name mask ... ",0
TxtWhereLabel:  DB "Search in ... ",0
TxtHere:        DB "< Current folder >",0
TxtDrive:       DB "< Whole drive >",0
TxtHint:        DB "* or space - any characters    ? - one character",0
TxtShort:       DB "Enter at least 2 characters",0
TxtSearchFor:   DB "Searching for ",0
TxtStarted:     DB "Search started",0
TxtFound:       DB "Found: ",0
TxtSorting:     DB "Sorting found items",0
TxtNothing:     DB "Nothing found for",0
TxtFoundTitle:  DB "FOUND: ",0
TxtFiles:       DB " FILE",0
TxtFolders:     DB " FOLDER",0
TxtComma:       DB ", ",0
TxtDir:         DB "<DIR>",0
TxtSkipped:     DB "Folders not searched: ",0
TxtSkipped2:    DB "Too deep or out of memory",0
MsgReadError:   DB "Read error",0,"Search stopped",0
MsgNoMemory:    DB "Out of memory",0,"Not everything was found",0
MsgLongPath:    DB "Folder path is too long",0,"Search the whole drive",0

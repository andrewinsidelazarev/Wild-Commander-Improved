; editor.inc — окно редактора меню F2 (пункт F10). Одна панель: пункты
; wc.mnu (пути как в нём — и не из /WC/MENU) и файлы .spg и .$C папки
; /WC/MENU; отмеченные — пункты меню F2 в порядке строк, у каждого клавиша.
; Окно по центру экрана (X, Y = 255 — центрирует WC) в любом текстовом
; режиме; строк списка — сколько записей, но не больше HEI-ROWS_GAP, дальше —
; прокрутка с полосой на правой рамке, как в FIND.
;
; Строки окна: 0 — рамка с заголовком; 1 — пусто; LIST_Y..Rows+1 — список;
; Rows+2 — пусто; Rows+3 — разделитель; Rows+4 — путь строки курсора (как в
; wc.mnu; файла нет — красным); Rows+5 — строка статуса (в ней же кнопки
; YES/NO вопроса при выходе); Rows+6 — рамка с подсказкой клавиш. Окно выбора
; файла (Ins, picker.inc) — на его месте, те же строки без статуса.

WIN_W           EQU 62
TEXT_W          EQU WIN_W-2             ; 60
ROWS_GAP        EQU 12                  ; окно не выше HEI-5
LIST_Y          EQU 2
COL_WINDOW      EQU #1F                 ; как FIND: фон синий, текст белый
COL_CURSOR      EQU #F0
COL_TITLE       EQU #F1                 ; заголовок: тетрады окна местами
COL_MARK        EQU #F2                 ; «*» заголовка: красная на белом
COL_MISS        EQU #1A                 ; пункт без файла: красный на синем
COL_MISS_CUR    EQU #F2                 ; он же под курсором: красный на белом
COL_ALERT       EQU %00101111           ; как ERWND: фон красный, текст белый
; Строка списка (LINE — с колонки 1 окна): «[x]», клавиша, подпись (длиннее
; CAP_W — начало и «...»), расширение файла справа. Поля по краям — по два
; знака.
X_BOX           EQU 2
X_KEY           EQU 7
X_CAP           EQU 11
CAP_W           EQU 43
X_EXT           EQU 57                  ; последний знак расширения
PATH_W          EQU TEXT_W-4            ; строка пути: с колонки 2, поле — 2
MISS_W          EQU PATH_W-18           ; путь пункта без файла и TxtNotFound
        ASSERT X_CAP+CAP_W+1+3 == X_EXT+1
        ASSERT X_EXT+3 == TEXT_W
        ASSERT X_CAP+CAPTION_MAX < X_EXT-3  ; поле правки подписи — до «]»
TITLE_X         EQU (WIN_W-8)/2         ; «*F2 MENU»; без «*» — с той же колонки

; --- цикл -------------------------------------------------------------------

Editor:
        CALL OpenWindow
        LD A,API_RELEASE                ; клавиша F10-меню — не нам
        CALL Wc
.redraw:
        CALL Paint
.loop:  EI
        HALT
        LD A,API_ESC
        CALL Wc
        JP NZ,.esc
        LD A,API_F2
        CALL Wc
        JP NZ,.save
        LD A,API_INS
        CALL Wc
        JR NZ,.ins
        LD HL,(Count)
        LD A,H
        OR L
        JR Z,.loop                      ; записей нет: только Ins, F2 и Esc
        LD A,API_SPACE
        CALL Wc
        JR NZ,.space
        LD A,API_F4
        CALL Wc
        JR NZ,.f4
        LD A,API_F5
        CALL Wc
        JR NZ,.f5
        LD A,API_F6
        CALL Wc
        JR NZ,.f6
        CALL NavKeys
        JR NZ,.quiet
        LD A,1                          ; сырой стол: латиница строчными
        EX AF,AF'
        LD A,API_KBSCN
        CALL Wc
        JR Z,.loop
        CALL NormKey
        OR A
        JR Z,.loop
        PUSH AF
        CALL Quiet
        POP AF
        CALL SetKey
        JR .redraw
.quiet: CALL Quiet
        JR .redraw
.space: CALL Quiet
        CALL Toggle
        JR .redraw
.f4:    CALL Quiet
        CALL EditCaption
        JR .redraw
.f5:    CALL Quiet
        CALL MoveUp
        JR .redraw
.f6:    CALL Quiet
        CALL MoveDown
        JP .redraw
.ins:   CALL Quiet
        LD A,(OnCount)                  ; меню полно — и выбирать незачем
        CP MENU_MAX
        JR C,.pick
        LD HL,MsgFull
        CALL Alert
        LD A,API_RELEASE
        CALL Wc
        JP .redraw
.pick:  CALL Picker
        JP .redraw
.save:  CALL Quiet
        CALL Save
        LD A,API_RELEASE                ; F2 не повторяется, пока держат
        CALL Wc
        JP .redraw
.esc:   LD A,(Modified)
        OR A
        JR Z,.quit
        LD A,(CanSave)
        OR A
        JR Z,.quit                      ; записать всё равно нельзя
        CALL Ask
        JP NZ,.redraw
.quit:  LD IX,Window
        LD A,API_RRESB
        JP Wc

; Стрелки, PgUp/PgDn, Home/End — курсор Sel в пределах 0..Count-1 (Count не
; 0), Top — чтобы он был виден. NZ — клавиша была; Z — нет.
NavKeys:
        LD BC,-1
        LD A,API_UP
        CALL Wc
        JR NZ,.move
        LD BC,1
        LD A,API_DOWN
        CALL Wc
        JR NZ,.move
        LD A,(Rows)                     ; страница — на строку меньше окна
        DEC A
        JR NZ,.page
        INC A
.page:  LD C,A
        LD B,0
        LD A,API_PGDN
        CALL Wc
        JR NZ,.move
        LD HL,0
        OR A
        SBC HL,BC
        LD B,H
        LD C,L
        LD A,API_PGUP
        CALL Wc
        JR NZ,.move
        LD A,API_HOME
        CALL Wc
        JR NZ,.home
        LD A,API_END
        CALL Wc
        RET Z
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
        LD HL,(Count)
        DEC HL
        JR .set
.up:    ADD HL,BC
        JR C,.set
        LD HL,0
.set:   LD (Sel),HL
        CALL KeepVisible
        OR 1                            ; NZ
        RET

; Сообщение строки статуса — снять (до следующей клавиши оно и жило).
Quiet:  LD HL,0
        LD (MsgPtr),HL
        XOR A
        LD (MsgColor),A
        RET

; --- правки -----------------------------------------------------------------

; Space: строка курсора — в меню (клавиша ставится сама) или из меню (клавиша
; снимается). Двадцать первого пункта нет — красная строка.
Toggle: LD HL,(Sel)
        CALL ItemAt
        BIT 0,(HL)                      ; FLAG_ON
        JR NZ,.off
        LD A,(OnCount)
        CP MENU_MAX
        JR NC,.full
        INC A
        LD (OnCount),A
        SET 0,(HL)
        CALL GiveKey
        JR Changed
.off:   RES 0,(HL)
        INC HL
        LD (HL),0                       ; у неотмеченных клавиши нет
        LD HL,OnCount
        DEC (HL)
        JR Changed
.full:  LD HL,MsgFull
        JP Alert

; Клавиша A ('A'..'Z', '0'..'9') — строке курсора, если она в меню; у кого
; эта клавиша была — тому прежняя клавиша строки (обмен).
SetKey: LD B,A
        PUSH BC
        LD HL,(Sel)
        CALL ItemAt
        POP BC
        BIT 0,(HL)                      ; FLAG_ON
        RET Z
        INC HL                          ; REC_KEY
        LD A,(HL)
        CP B
        RET Z
        PUSH HL
        PUSH AF                         ; прежняя клавиша
        LD A,B
        CALL KeyOwner                   ; A цел
        JR NC,.free
        POP BC
        PUSH BC
        INC HL
        LD (HL),B                       ; владельцу — прежняя клавиша строки
.free:  POP BC
        POP HL
        LD (HL),A
Changed:
        JP Compare

; F5/F6: строка курсора выше/ниже, курсор — с ней.
MoveUp: LD HL,(Sel)
        LD A,H
        OR L
        RET Z
        DEC HL
        LD (Sel),HL
        JR SwapNext
MoveDown:
        LD HL,(Sel)
        INC HL
        LD DE,(Count)
        OR A
        SBC HL,DE
        RET NC
        ADD HL,DE
        LD (Sel),HL
        DEC HL
; Слова индекса HL и HL+1 — местами.
SwapNext:
        CALL IdxAddr                    ; слово HL; слово HL+1 — на 2 ниже
        LD E,(HL)
        INC HL
        LD D,(HL)
        DEC HL
        DEC HL
        LD B,(HL)
        DEC HL
        LD C,(HL)
        LD (HL),E
        INC HL
        LD (HL),D
        INC HL
        LD (HL),C
        INC HL
        LD (HL),B
        CALL KeepVisible
        JR Changed

; Esc при изменениях (как в WC Setup): «Save changed menu?» в том же окне,
; кнопки WC [ YES ]/[ NO ] (API 8) — в строке статуса. Yes — то же, что F2:
; записан — выход, нет — сообщение и назад к списку; No — выход без записи;
; Esc — назад к списку. Выход: Z — закрывать окно.
Ask:    CALL Question
        LD A,API_RELEASE                ; Esc отпущен — он не ответит за нас
        CALL Wc
        LD A,2                          ; кнопки, выбрана Yes
        CALL .yn
.frame: EI
        HALT
        XOR A                           ; кадр: стрелки выбирают кнопку
        CALL .yn
        LD A,API_ENTER
        CALL Wc
        JR NZ,.chosen
        LD A,API_ESC
        CALL Wc
        JR Z,.frame
        LD A,API_RELEASE
        CALL Wc
        OR 1                            ; NZ — остаться
        RET
.chosen:
        LD A,API_RELEASE
        CALL Wc
        LD A,#FF                        ; Z — выбрана Yes
        CALL .yn
        JP Z,Save                       ; Z — записан
        XOR A                           ; No: выход без записи
        RET
.yn:    EX AF,AF'
        LD IX,Window
        LD A,API_YN
        JP Wc

; Строки списка, пути и статуса — пусты, вопрос — в средней строке списка.
Question:
        LD A,(Rows)
        LD B,A
        LD D,LIST_Y
.clear: PUSH BC
        PUSH DE
        CALL FillLine
        LD A,COL_WINDOW
        CALL PutLine
        POP DE
        POP BC
        INC D
        DJNZ .clear
        CALL PathY
        CALL .blank
        CALL StatusY
        CALL .blank
        LD A,(Rows)
        DEC A
        SRL A
        ADD A,LIST_Y
        LD D,A
        LD HL,MsgAsk
        JP CenterRow
.blank: CALL FillLine
        LD A,COL_WINDOW
        JP PutLine

; --- окно -------------------------------------------------------------------

; Редактор: строк списка — сколько записей, но от 1 до HEI-ROWS_GAP. Окно
; выбора (Mode=1): строк — HEI-ROWS_GAP+1 всегда, статуса нет, свои заголовок
; и подсказка.
OpenWindow:
        LD HL,WinTemplate
        LD DE,Window
        LD BC,22
        LDIR
        LD A,(HEI)
        SUB ROWS_GAP
        LD B,A
        LD A,(Mode)
        OR A
        JR Z,.editor
        LD A,2                          ; разделитель над строкой пути
        LD (Window+10),A
        LD HL,TxtPickTitle
        LD (Window+12),HL
        LD HL,FootPick
        LD (Window+14),HL
        LD A,B
        INC A
        LD (Rows),A
        ADD A,6
        JR .open
.editor:
        LD HL,(Count)
        LD A,H
        OR A
        LD A,B
        JR NZ,.rows
        LD A,L
        CP B
        JR C,.rows
        LD A,B
.rows:  OR A
        JR NZ,.some
        INC A
.some:  LD (Rows),A
        ADD A,7
.open:  LD (Window+5),A
        LD IX,Window
        LD A,API_PRWOW
        JP Wc
WinTemplate:
        DB #84,0,255,255,WIN_W,0,COL_WINDOW,0
        DW 0
        DB 3,0                          ; разделитель над строкой пути
        DW 0,FootKeys,0,0,0             ; заголовок рисует DrawTitle

Paint:  CALL DrawTitle
        CALL ListRows
        CALL ScrollBar
        LD A,(Mode)
        OR A
        JP NZ,PickPathRow
        CALL PathRow
; Строка статуса: сообщение до следующей клавиши; иначе — почему записи нет
; (красным); иначе — сколько пунктов в меню.
StatusRow:
        LD HL,(MsgPtr)
        LD A,H
        OR L
        LD A,(MsgColor)
        JR NZ,.show
        LD HL,(LoadMsg)
        LD A,H
        OR L
        LD A,COL_ALERT
        JR NZ,.show
        CALL CountText
        LD A,COL_WINDOW
.show:  PUSH AF
        CALL StatusY
        POP AF
        JP CenterRowA
StatusY:
        LD A,(Window+5)
        SUB 2
        LD D,A
        RET
PathY:  LD A,(Rows)
        ADD A,LIST_Y+2
        LD D,A
        RET

; Строка пути: путь записи курсора как в wc.mnu (длинный — «...» и конец);
; файла нет — короче, с TxtNotFound, красным.
PathRow:
        CALL FillLine
        LD HL,(Count)
        LD A,H
        OR L
        LD A,COL_WINDOW
        JR Z,.put
        LD HL,(Sel)
        CALL ItemAt
        LD A,(HL)                       ; REC_FLAGS
        INC HL
        INC HL
        INC HL
        LD C,(HL)                       ; REC_LEN
        LD B,0
        INC HL
        LD DE,LINE+2
        BIT 1,A                         ; FLAG_MISS
        LD A,PATH_W
        JR Z,.fit
        LD A,MISS_W
        CALL FitEnd
        LD HL,TxtNotFound
        CALL CopyZ
        LD A,COL_MISS
        JR .put
.fit:   CALL FitEnd
        LD A,COL_WINDOW
.put:   PUSH AF
        CALL PathY
        POP AF
        JP PutLine

; «Menu items: NN of 20» (NN — справа в двух знаках: длина всегда чётная) —
; в NUMBUF. Выход: HL = NUMBUF.
CountText:
        LD HL,TxtItems
        LD DE,NUMBUF
        CALL CopyZ
        LD A,(OnCount)
        LD B,'0'-1
.tens:  INC B
        SUB 10
        JR NC,.tens
        ADD A,10+'0'
        LD C,A
        LD A,B
        CP '0'
        JR NZ,.digit
        LD A,' '
.digit: LD (DE),A
        INC DE
        LD A,C
        LD (DE),A
        INC DE
        LD HL,TxtOf
        CALL CopyZ
        XOR A
        LD (DE),A
        LD HL,NUMBUF
        RET

; Заголовок в строке 0: «F2 MENU» или «*F2 MENU» («*» красная) с колонки
; TITLE_X; клетки, где заголовка нет, — снова рамка. Окно выбора — со своим
; заголовком (PRWOW).
DrawTitle:
        LD A,(Mode)
        OR A
        RET NZ
        LD HL,TitleBar
        LD BC,8
        LD A,COL_WINDOW
        CALL .at
        LD HL,TxtTitle+1
        LD BC,7
        LD A,(Modified)
        OR A
        JR Z,.plain
        DEC HL
        INC C
.plain: LD A,COL_TITLE
        CALL .at
        LD A,(Modified)
        OR A
        RET Z
        LD HL,TxtTitle
        LD BC,1
        LD A,COL_MARK
.at:    PUSH AF
        LD DE,TITLE_X                   ; D=0 — строка рамки
        LD IX,Window
        LD A,API_PRSRW
        CALL WLD                        ; без MapData: см. PaintA
        POP AF
        JP PaintA

; Строки списка с Top, курсор на Sel. Записей нет — строка-пояснение.
ListRows:
        LD HL,(Top)
        LD (RowItem),HL
        LD A,LIST_Y
.row:   LD (RowY),A
        CALL FillLine
        XOR A
        LD (RowMiss),A
        LD HL,(RowItem)
        LD DE,(Count)
        OR A
        SBC HL,DE
        JR NC,.paint                    ; за концом — пустая строка
        ADD HL,DE
        LD A,(Mode)
        OR A
        JR NZ,.pick
        CALL ItemLine
        JR .paint
.pick:  CALL PickLine
.paint: LD HL,(RowItem)
        LD DE,(Sel)
        OR A
        SBC HL,DE
        LD A,(RowMiss)
        JR Z,.cur
        OR A
        LD A,COL_WINDOW
        JR Z,.color
        LD A,COL_MISS
        JR .color
.cur:   OR A
        LD A,COL_CURSOR
        JR Z,.color
        LD A,COL_MISS_CUR
.color: PUSH AF
        LD A,(RowY)
        LD D,A
        POP AF
        CALL PutLine
        LD HL,(RowItem)
        INC HL
        LD (RowItem),HL
        LD A,(Rows)
        ADD A,LIST_Y-1
        LD B,A                          ; последняя строка списка
        LD A,(RowY)
        CP B
        INC A
        JR C,.row
        LD HL,(Count)
        LD A,H
        OR L
        RET NZ
        LD HL,TxtEmpty
        LD A,(Mode)
        OR A
        JR Z,.empty
        LD HL,TxtNoPick
.empty: LD D,LIST_Y
        JP CenterRow

; LINE — строка записи номер HL; RowMiss — файла нет.
ItemLine:
        CALL ItemAt
        PUSH HL
        LD A,'['
        LD (LINE+X_BOX),A
        LD A,']'
        LD (LINE+X_BOX+2),A
        LD A,(HL)                       ; REC_FLAGS
        INC HL
        BIT 1,A                         ; FLAG_MISS
        JR Z,.found
        LD (RowMiss),A
.found: BIT 0,A                         ; FLAG_ON
        JR Z,.off
        LD A,'x'
        LD (LINE+X_BOX+1),A
        LD A,(HL)                       ; REC_KEY
        LD (LINE+X_KEY),A
.off:   POP HL
        PUSH HL
        CALL CapAt
        LD C,(HL)                       ; подпись
        LD B,0
        INC HL
        LD DE,LINE+X_CAP
        LD A,CAP_W
        CALL FitText
        POP HL
        INC HL
        INC HL
        INC HL
        LD A,(HL)                       ; REC_LEN
        INC HL
        CALL LastComp                   ; имя файла пути
; Расширение имени HL длины A (не длиннее трёх) — в LINE до X_EXT.
ExtRight:
        CALL ExtOf
        RET NC
        OR A
        RET Z
        CP 4
        RET NC
        LD C,A
        LD B,0
        LD DE,LINE+X_EXT+1
        EX DE,HL
        OR A
        SBC HL,BC
        EX DE,HL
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

; (HL), BC знаков — в (DE), не больше A (4..255): длиннее — «...» и
; последние A-3 (путь виден концом, как в FIND). DE — за последним знаком.
; Меняет A, BC, HL.
FitEnd: PUSH HL
        LD L,A
        LD H,0
        OR A
        SBC HL,BC                       ; CF=1 — не помещается
        POP HL
        JR NC,FitText.all
        ADD HL,BC                       ; за текстом
        SUB 3
        LD C,A
        LD B,0
        OR A
        SBC HL,BC
        LD A,'.'
        LD (DE),A
        INC DE
        LD (DE),A
        INC DE
        LD (DE),A
        INC DE
        LDIR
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

; Полоса прокрутки на правой рамке строк списка: дорожка #B0, ползунок #DB
; (как в WC Setup и FIND). Список в один экран — рамка как есть.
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
        ADD A,LIST_Y-1
        LD D,A
        LD E,WIN_W-1
        LD HL,LINE
        LD BC,1
        LD IX,Window
        LD A,API_PRSRW
        CALL Wc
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

; --- строки окна ------------------------------------------------------------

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
; Строка D окна: текст HL (до нуля, не длиннее TEXT_W) по центру, цвет окна
; (CenterRow) или A (CenterRowA). Тексты — чётной длины: поля поровну.
CenterRow:
        LD A,COL_WINDOW
CenterRowA:
        PUSH AF
        PUSH DE
        CALL FillLine
        CALL StrLen
        LD A,TEXT_W
        SUB C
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
        POP AF
; LINE (TEXT_W знаков) — в строку D окна цветом A.
PutLine:
        PUSH AF
        LD E,1
        LD HL,LINE
        LD BC,TEXT_W
        LD IX,Window
        LD A,API_PRSRW
        CALL WLD                        ; без MapData: см. PaintA
        POP AF
; Цвет A — только что выведенным знакам. PRSRW оставляет в #C000 текстовую
; страницу WC (тень #6003 = 0), а PRIAT красит только при ней (иначе молча
; отказывается): между ними страницу данных не возвращать — её вернёт Wc
; после PRIAT.
PaintA: EX AF,AF'
        LD A,API_PRIAT
        JP Wc

; Длина строки HL (до нуля) — в BC. HL цел.
StrLen: PUSH HL
        LD BC,0
.next:  LD A,(HL)
        OR A
        JR Z,.done
        INC HL
        INC BC
        JR .next
.done:  POP HL
        RET

; (HL) -> (DE) до нуля; DE — за последним знаком (ноль не ставится).
CopyZ:  LD A,(HL)
        OR A
        RET Z
        LD (DE),A
        INC HL
        INC DE
        JR CopyZ

; --- тексты -----------------------------------------------------------------

FootKeys:       DB #0E,#09,"Space on/off  Ins add  F4 name  F5/F6 move  F2 save  Esc",0
FootKeysLen     EQU $-FootKeys-3
        ASSERT FootKeysLen <= TEXT_W
        ASSERT FootKeysLen%2 == 0
TxtTitle:       DB "*F2 MENU"
TitleBar:       DS 8,#F7
TxtItems:       DB "Menu items: ",0
TxtOf:          DB " of ",'0'+MENU_MAX/10,'0'+MENU_MAX%10,0
TxtNotFound:    DB " - file not found",0
TxtEmpty:       DB "No .spg or .$C files in /WC/MENU",0
MsgAsk:         DB "Save changed menu?",0
MsgFull:        DB "Menu can hold 20 items at most",0
MsgNoWc:        DB "No WC folder on the boot drive",0
MsgNoDir:       DB "No folder /WC/MENU",0
MsgDirUnread:   DB "/WC/MENU could not be read",0
MsgNewMnu:      DB "No wc.mnu yet: F2 creates it",0
MsgMnuLong:     DB "wc.mnu is too long: read in part",0
MsgMnuUnread:   DB "wc.mnu could not be read",0
MsgTooMany:     DB "Too many files in /WC/MENU",0
MsgSaved:       DB "wc.mnu saved",0
MsgFailed:      DB "wc.mnu was NOT saved",0
MsgCheck:       DB "wc.mnu: check the disk",0
MsgTooLong:     DB "wc.mnu would be too long",0
        ASSERT MENU_MAX == 20                   ; MsgFull и TxtOf

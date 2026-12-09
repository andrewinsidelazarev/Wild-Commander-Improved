; picker.inc — окно выбора файла (Ins в редакторе, «ADD FILE»). Вторая часть
; кода (PART2). Каталоги загрузочного тома от корня («..» от каталога WC — так
; F2 ищет пути «..\») и файлы .spg и .$C; Enter на каталоге — в него, на «..»
; и Backspace — выше (курсор — на каталоге, откуда поднялись), на файле —
; пункт меню с его путём под строкой курсора редактора (AddPath). Окно — на
; месте окна редактора (оно не ниже и не шире), строки — те же, без статуса;
; сообщения — в строке пути до следующей клавиши.
;
; Список окна — записи и индекс в странице данных за записями редактора:
; записи — от его FreePtr, индекс — под его IdxLow; переменные списка
; редактора на это время — в LISTSAVE. Запись: признак API 58, 0, порядок
; (0 — «..», 1 — каталог, 2 — файл), длина, имя; Less и SortIndex — общие.

Picker:
        LD HL,ListVars
        LD DE,LISTSAVE
        LD BC,ListVarsEnd-ListVars
        LDIR
        LD IX,Window
        LD A,API_RRESB
        CALL Wc
        LD A,1
        LD (Mode),A
        XOR A
        LD (PickDirLen),A
        LD (PickUpLen),A
        CALL OpenWindow
        LD A,API_RELEASE                ; Ins — не повторять
        CALL Wc
.dir:   CALL PickList
.redraw:
        CALL Paint
.loop:  EI
        HALT
        LD A,API_ESC
        CALL Wc
        JR NZ,.esc
        LD A,API_BACKSPACE
        CALL Wc
        JR NZ,.up
        LD HL,(Count)
        LD A,H
        OR L
        JR Z,.loop
        LD A,API_ENTER
        CALL Wc
        JR NZ,.enter
        CALL NavKeys
        JR Z,.loop
        CALL Quiet
        JR .redraw
.up:    CALL Quiet
        CALL PickUp
        JR NZ,.dir
        JR .redraw                      ; корень: выше некуда
.enter: CALL Quiet
        LD A,API_RELEASE                ; одно нажатие — один шаг
        CALL Wc
        LD HL,(Sel)
        CALL ItemAt
        INC HL
        INC HL
        LD A,(HL)                       ; порядок
        OR A
        JR Z,.up
        DEC A
        JR Z,.into
        CALL MakePath
        JR NC,.add
.long:  LD HL,MsgPathLong
        CALL Alert
        JR .redraw
.into:  CALL PickInto
        JR NC,.dir
        JR .long
.esc:   LD A,API_RELEASE
        CALL Wc
        CALL PickClose
        JR .reopen
.add:   CALL PickClose
        CALL AddPath
.reopen:
        CALL OpenWindow                 ; строк — по новому Count
        JP KeepVisible

; Окно выбора — закрыть, список редактора — на место.
PickClose:
        CALL Quiet
        LD IX,Window
        LD A,API_RRESB
        CALL Wc
        LD HL,LISTSAVE
        LD DE,ListVars
        LD BC,ListVarsEnd-ListVars
        LDIR
        XOR A
        LD (Mode),A
        RET

; Список каталога PICKDIR: «..» (не в корне), каталоги, файлы .spg и .$C —
; в этом порядке, по имени. Курсор — на PICKUP, если он есть. Каталог не
; прочитан — сообщение, список пуст.
PickList:
        LD HL,(LISTSAVE+FreePtr-ListVars)
        LD (FreePtr),HL
        LD HL,(LISTSAVE+IdxLow-ListVars)
        LD (IdxLow),HL                  ; пустой: слово 0 — под ним
        DEC HL
        DEC HL
        LD (IdxBase),HL
        LD HL,0
        LD (Count),HL
        LD (Top),HL
        LD (Sel),HL
        CALL EnterWc
        LD HL,MsgNoWc
        JP NZ,Alert
; Каталоги — по одному: API 59 ищет последнюю часть пути «a\b» только среди
; файлов (L6011_217 даёт ей признак 0), каталог так не найти.
        LD HL,QUp                       ; [#10][".."][0] — корень тома
        CALL PickCd
        JR Z,.unread
        LD HL,PICKDIR
        LD A,(PickDirLen)
        LD B,A                          ; каждая часть кончается «\»
.part:  LD A,B
        OR A
        JR Z,.next
        LD DE,ENTBUF
        LD A,#10
        LD (DE),A
.copy:  INC DE
        LD A,(HL)
        INC HL
        DEC B
        LD (DE),A
        CP '\\'
        JR NZ,.copy
        XOR A
        LD (DE),A
        PUSH HL
        PUSH BC
        LD HL,ENTBUF
        CALL PickCd
        POP BC
        POP HL
        JR NZ,.part
.unread:
        LD HL,MsgPickUnread
        JP Alert
.next:  LD DE,ENTBUF
        XOR A                           ; файлы и каталоги, без размера и дат
        EX AF,AF'
        LD A,API_NXTETY2
        CALL Wc
        JR Z,.sort
        CALL PickAdd
        JR NC,.next
        LD HL,MsgPickMany               ; память кончилась: не все
        CALL Alert
.sort:  CALL SortIndex
        LD A,(PickUpLen)
        OR A
        RET Z
        LD (NameLen),A
        LD HL,PICKUP
        LD (PathAt),HL
        CALL FindPath
        RET NC
        LD (Sel),DE
        JP KeepVisible

; HL — [#10][имя][0]: этот каталог активного каталога становится активным.
; Z — не найден или не прочитан.
PickCd: LD A,API_FENTRY
        CALL Wc
        RET Z
        LD A,API_GDIR
        CALL Wc
        OR #FF                          ; NZ
        RET

; Запись API 58 (ENTBUF: [признак][имя][0]) — в список окна выбора, если это
; каталог (кроме «.», «..» в корне окна) или файл .spg/.$C. CF=1 — места
; больше нет; CF=0 — взята или не наша.
PickAdd:
        LD HL,ENTBUF+1
        LD B,0
.len:   LD A,(HL)
        OR A
        JR Z,.counted
        INC HL
        INC B
        JR NZ,.len
        RET                             ; длиннее 255 не бывает: CF=0
.counted:
        LD A,B
        OR A
        RET Z                           ; CF=0
        LD (NameLen),A
        LD HL,ENTBUF+1
        LD A,(ENTBUF)
        AND #10                         ; каталог
        JR Z,.file
        LD C,1
        LD A,(HL)
        CP '.'
        JR NZ,.take
        INC HL
        LD A,(NameLen)
        DEC A
        RET Z                           ; «.»: CF=0
        DEC A
        JR NZ,.take                     ; «.имя»
        LD A,(HL)
        CP '.'
        JR NZ,.take
        LD A,(PickDirLen)
        OR A
        RET Z                           ; «..» в корне окна: выше — не наше
        LD C,0
        JR .take
.file:  LD A,(NameLen)
        CALL ExtOf
        RET NC                          ; без расширения: CF=0
        CALL IsRunnable
        JR NZ,.skip
        LD C,2
.take:  PUSH BC
        LD A,(NameLen)
        LD C,A
        LD B,0
        LD HL,REC_PATH
        ADD HL,BC
        LD B,H
        LD C,L
        CALL NewRec
        POP BC
        RET C
        PUSH HL
        LD A,(ENTBUF)
        LD (HL),A                       ; признак
        INC HL
        LD (HL),0
        INC HL
        LD (HL),C                       ; порядок
        INC HL
        LD A,(NameLen)
        LD (HL),A
        INC HL
        EX DE,HL
        LD HL,ENTBUF+1
        LD C,A
        LD B,0
        LDIR
        POP HL
.skip:  OR A
        RET

; Выше: последний каталог PICKDIR снимается и становится PICKUP (курсор
; встанет на него). NZ — поднялись; Z — уже корень окна.
PickUp: LD A,(PickDirLen)
        OR A
        RET Z
        DEC A                           ; без последнего «\»
        LD E,A
        LD D,0
        LD HL,PICKDIR
        ADD HL,DE
        LD B,0                          ; знаков каталога
.back:  LD A,E
        OR A
        JR Z,.start
        DEC HL
        LD A,(HL)
        CP '\\'
        JR Z,.slash
        INC B
        DEC E
        JR .back
.slash: INC HL
.start: LD A,E
        LD (PickDirLen),A
        LD A,B
        LD (PickUpLen),A
        LD C,B
        LD B,0
        LD DE,PICKUP
        LDIR
        OR 1                            ; NZ
        RET

; В каталог строки курсора: PICKDIR + имя + «\». CF=1 — длиннее
; PICKDIR_MAX (ничего не меняется).
PickInto:
        LD HL,(Sel)
        CALL ItemAt
        INC HL
        INC HL
        INC HL
        LD C,(HL)                       ; длина имени
        INC HL
        LD A,(PickDirLen)
        LD E,A
        ADD A,C
        JR C,.long
        CP PICKDIR_MAX
        JR NC,.long
        INC A                           ; и «\»
        LD (PickDirLen),A
        LD D,0
        PUSH HL
        LD HL,PICKDIR
        ADD HL,DE
        EX DE,HL
        POP HL
        LD B,0
        LDIR
        LD A,'\\'
        LD (DE),A
        XOR A
        LD (PickUpLen),A                ; CF=0
        RET
.long:  SCF
        RET

; Путь файла строки курсора для wc.mnu — в NEWPATH (NewPathLen): файл
; /WC/MENU — «menu\имя», как у файлов из списка папки; иначе «..\», PICKDIR
; и имя — от каталога WC, как ищет F2. CF=1 — длиннее 255.
MakePath:
        CALL InMenuDir                  ; меняет DE
        LD DE,NEWPATH
        JR NZ,.other
        LD HL,TxtMenuPath
        LD BC,5
        LDIR
        JR .name
.other: LD HL,QUp+1                     ; «..»
        LD BC,2
        LDIR
        LD A,'\\'
        LD (DE),A
        INC DE
        LD A,(PickDirLen)
        OR A
        JR Z,.name
        LD C,A
        LD HL,PICKDIR
        LDIR
.name:  PUSH DE
        LD HL,(Sel)
        CALL ItemAt
        POP DE
        INC HL
        INC HL
        INC HL
        LD C,(HL)                       ; длина имени
        LD B,0
        INC HL
        PUSH HL
        LD HL,-NEWPATH
        ADD HL,DE
        ADD HL,BC                       ; весь путь
        LD A,H
        OR A
        LD A,L
        POP HL
        SCF
        RET NZ                          ; длиннее 255
        LD (NewPathLen),A
        LDIR
        OR A
        RET

; PICKDIR — «WC\MENU\» (без регистра)? Z — да. Меняет A, BC, DE, HL.
InMenuDir:
        LD A,(PickDirLen)
        CP 8
        RET NZ
        LD HL,PICKDIR
        LD DE,TxtWcMenu
        LD B,8
.cmp:   LD A,(DE)
        LD C,A
        LD A,(HL)
        CALL Fold
        CP C
        RET NZ
        INC HL
        INC DE
        DJNZ .cmp
        RET
TxtWcMenu:
        DB "WC\\MENU\\"

; NEWPATH (NewPathLen) — в меню. Запись с тем же путём уже есть — курсор на
; неё (и в меню, если не была); иначе новая запись под строкой курсора и
; курсор на ней. Места нет — сообщение.
AddPath:
        LD HL,NEWPATH
        LD (PathAt),HL
        LD A,(NewPathLen)
        LD (NameLen),A
        CALL FindPath
        JR NC,.new
        LD (Sel),DE
        BIT 0,(HL)                      ; FLAG_ON
        RET NZ
        JP Toggle
.new:   LD HL,NEWPATH
        LD A,(NewPathLen)
        CALL PathRec
        JR NC,.made
        LD HL,MsgNoRoom
        JP Alert
.made:  LD HL,(Count)                   ; новое слово — последнее: номер n
        DEC HL
        LD A,H
        OR L
        JR Z,.at                        ; оно же первое
        LD DE,(Sel)
        INC DE                          ; ему место p = Sel+1 (p <= n)
        OR A
        SBC HL,DE                       ; n-p
        EX DE,HL
        LD (Sel),HL
        LD A,D
        OR E
        JP Z,Toggle                     ; уже на месте
        EX DE,HL
        ADD HL,HL
        LD B,H
        LD C,L                          ; слова p..n-1 — на одно ниже
        LD HL,(IdxLow)
        LD E,(HL)
        INC HL
        LD D,(HL)
        PUSH DE                         ; новое слово
        LD DE,(IdxLow)
        INC HL
        LDIR                            ; DE — на месте слова p
        POP BC
        EX DE,HL
        LD (HL),C
        INC HL
        LD (HL),B
        JP Toggle
.at:    LD (Sel),HL
        JP Toggle

; LINE — строка окна выбора номер HL: имя с X_BOX; у каталога справа
; «<DIR>», у файла — имя без расширения, расширение справа.
PickLine:
        CALL ItemAt
        INC HL
        INC HL
        LD C,(HL)                       ; порядок
        INC HL
        LD A,(HL)                       ; длина имени
        INC HL
        LD (RowName),HL
        LD (RowLen),A
        LD A,C
        CP 2
        JR Z,.file
        OR A
        JR Z,.name                      ; «..»
        LD HL,TxtDir
        LD DE,LINE+X_EXT-4
        LD BC,5
        LDIR
.name:  LD A,(RowLen)
.fit:   LD HL,(RowName)
        LD C,A
        LD B,0
        LD DE,LINE+X_BOX
        LD A,X_EXT-6-X_BOX              ; до «<DIR>» — пробел
        JP FitText
.file:  LD HL,(RowName)
        LD A,(RowLen)
        CALL ExtRight
        LD HL,(RowName)
        LD A,(RowLen)
        CALL CaptionLen                 ; B — без расширения
        LD A,B
        JR .fit

; Строка пути окна выбора: сообщение, если есть; иначе «\», PICKDIR и имя
; строки курсора («\» за каталогом; у «..» — каталог выше), длинный — «...» и
; конец. Собирается в LOBU: текст wc.mnu здесь больше не нужен.
PickPathRow:
        LD HL,(MsgPtr)
        LD A,H
        OR L
        JR Z,.path
        LD A,(MsgColor)
        PUSH AF
        CALL PathY
        POP AF
        JP CenterRowA
.path:  LD DE,LOBU
        LD A,'\\'
        LD (DE),A
        INC DE
        LD A,(PickDirLen)
        OR A
        JR Z,.dir
        LD C,A
        LD B,0
        LD HL,PICKDIR
        LDIR
.dir:   LD HL,(Count)
        LD A,H
        OR L
        JR Z,.show
        PUSH DE
        LD HL,(Sel)
        CALL ItemAt
        POP DE
        INC HL
        INC HL
        LD A,(HL)                       ; порядок
        INC HL
        LD C,(HL)
        LD B,0
        INC HL
        OR A
        JR Z,.parent
        LDIR                            ; имя
        DEC A
        JR NZ,.show                     ; файл
        LD A,'\\'
        LD (DE),A
        INC DE
        JR .show
.parent:
        DEC DE                          ; «\» за PICKDIR («..» — не в корне)
.strip: DEC DE
        LD A,(DE)
        CP '\\'
        JR NZ,.strip                    ; первый «\» — в LOBU
        INC DE
.show:  EX DE,HL
        LD DE,LOBU
        OR A
        SBC HL,DE
        LD B,H
        LD C,L
        EX DE,HL                        ; HL = LOBU
        CALL FillLine
        LD DE,LINE+2
        LD A,PATH_W
        CALL FitEnd
        CALL PathY
        LD A,COL_WINDOW
        JP PutLine

QUp:            DB #10,"..",0
TxtDir:         DB "<DIR>"
TxtPickTitle:   DB #0E,#09,"ADD FILE",0
FootPick:       DB #0E,#09,"Enter - open/add  Backspace - up  Esc - cancel",0
        ASSERT ($-FootPick-3)%2 == 0
TxtNoPick:      DB "No folders or .spg/.$C files",0
MsgPathLong:    DB "Path is too long",0
MsgPickUnread:  DB "Folder could not be read",0
MsgPickMany:    DB "Too many files in the folder",0
MsgNoRoom:      DB "No room for one more menu item",0

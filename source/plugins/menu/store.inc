; store.inc — список файлов /WC/MENU, разбор и сборка wc.mnu, запись.
;
; Формат wc.mnu (его читает меню F2, f2menu.inc): пункт — строка «K: подпись»
; и строка пути «menu\имя.spg», пункты через пустую строку, CR. Редактор
; пишет подпись — имя файла без расширения (не длиннее CAPTION_MAX), путь —
; menu\ и имя как в каталоге; порядок пунктов — порядок строк в окне.

; Вызов WC (номер в A) и снова страница данных в #C000: окна и файловые
; вызовы WC её перекладывают. Флаги и регистры выхода — как вернул WC.
Wc:     CALL WLD
MapData:
        PUSH AF
        PUSH BC
        LD A,(Page1)
        LD (WC_PG3),A
        LD BC,PORT_PG3
        OUT (C),A
        POP BC
        POP AF
        RET

; Служебный поток WC в каталоге WC. Z — выбран; NZ — нет устройства (A=1)
; или каталога WC (A=2).
EnterWc:
        LD D,#FD
        LD A,API_STREAM
        JP Wc

; --- чтение -----------------------------------------------------------------

; Прочитать wc.mnu и /WC/MENU, сопоставить, упорядочить, раздать клавиши,
; запомнить меню без правок (Rebase). Сообщение о нештатном — в MsgPtr;
; запись запрещена (CanSave=0), если что-то из этого не прочитано: иначе F2
; мог бы потерять пункты. Отказ чтения посреди /WC/MENU API 58 отдаёт как
; конец каталога (признак ABT плагину не виден) — пункт wc.mnu без файла в
; списке MatchPath ищет по имени и, если файл есть, добавляет в список.
Load:
        LD HL,ITEMS
        LD (FreePtr),HL
        LD HL,0
        LD (IdxLow),HL                  ; #10000: индекс пуст
        LD A,1
        LD (CanSave),A
        XOR A
        LD (LOBU),A                     ; текст wc.mnu пуст
        CALL EnterWc
        JR Z,.wc
        LD HL,MsgNoWc
        CALL Refuse
        JP .after
.wc:    LD HL,QMnu
        LD A,API_FENTRY
        CALL Wc
        JR NZ,.found
        JR NC,.nomnu                    ; Z, CF=0 — файла нет
        LD HL,MsgMnuUnread              ; Z, CF=1 — каталог не прочитался
        CALL Refuse
        JR .dir
.nomnu: LD HL,MsgNewMnu
        CALL Inform
        JR .dir
.found: LD A,D                          ; размер DE:HL
        OR E
        JR NZ,.long
        LD DE,TXTMAX+1
        OR A
        SBC HL,DE
        ADD HL,DE
        JR C,.fits
.long:  LD HL,MsgMnuLong                ; F2 такой не примет: читаем начало,
        CALL Alert                      ; запись его заменит
        LD HL,TXTMAX
.fits:  LD (MnuLen),HL
        LD A,H
        OR L
        JR Z,.dir                       ; пустой: читать нечего
        LD A,API_GFILE
        CALL Wc
        JR C,.unread
        LD HL,(MnuLen)
        CALL Sectors                    ; не больше MNU_SECT
        PUSH DE
        LD A,API_LOAD512
        CALL Wc
        POP DE
        JR C,.unread
        OR A                            ; конец цепочки (A=#0F, CF=0) раньше
        SBC HL,DE                       ; конца файла — тоже не прочитан
        JR Z,.read
.unread:
        XOR A
        LD (LOBU),A
        LD HL,MsgMnuUnread
        CALL Refuse
        JR .dir
.read:  LD HL,(MnuLen)
        LD DE,LOBU
        ADD HL,DE
        LD (HL),0
.dir:   CALL EnterWc
        JR Z,.wc2
        LD HL,MsgNoWc
        CALL Refuse
        JR .after
.wc2:   LD HL,QMenu
        LD A,API_FENTRY
        CALL Wc
        JR NZ,.menu
        LD HL,MsgNoDir
        JR NC,.nodir
        LD HL,MsgDirUnread
.nodir: CALL Refuse
        JR .after
.menu:  LD A,API_GDIR
        CALL Wc
.next:  LD DE,ENTBUF
        LD A,%00000001                  ; только файлы, без размера и дат
        EX AF,AF'
        LD A,API_NXTETY2
        CALL Wc
        JR Z,.after
        CALL AddItem
        JR NC,.next
        LD HL,MsgTooMany                ; память кончилась: не все файлы
        CALL Refuse
.after: CALL MatchMnu
        CALL SortIndex
        CALL AutoKeys
        JP Rebase

; Длина HL (1..TXTMAX) — B секторов с округлением вверх, HL = LOBU, DE —
; адрес за последним: LOAD512/SAVE512 возвращают HL за переданным, и только
; HL = DE — переданы все (конец цепочки отвечает CF=0 и раньше конца файла).
Sectors:
        DEC HL
        LD A,H
        SRL A
        INC A
        LD B,A
        ADD A,A
        ADD A,high LOBU
        LD D,A
        LD E,low LOBU
        LD HL,LOBU
        RET
        ASSERT low LOBU == 0

; Refuse — запись запрещена, причина HL (первая) — в LoadMsg: она видна
; красным в строке статуса, пока окно открыто. Сообщение HL до следующей
; клавиши: Inform — обычным цветом, Alert — красным; красное не заменяется
; обычным — остаётся первое нештатное.
Refuse: XOR A
        LD (CanSave),A
        LD A,(LoadMsg+1)
        OR A
        RET NZ
        LD (LoadMsg),HL
        RET
Alert:  LD A,COL_ALERT
        JR SetMsg
Inform: LD A,(MsgColor)
        CP COL_ALERT
        RET Z
        LD A,COL_WINDOW
SetMsg: PUSH AF
        LD A,(MsgColor)
        CP COL_ALERT
        JR Z,.keep
        POP AF
        LD (MsgColor),A
        LD (MsgPtr),HL
        RET
.keep:  POP AF
        RET

; Запись API 58 в ENTBUF ([признак][имя][0]) — в список, если это .spg или
; .$C с именем не длиннее NAME_MAX. CF=1 — места в странице данных больше
; нет; CF=0 — взят или не наш.
AddItem:
        LD HL,ENTBUF+1
        LD B,0
.len:   LD A,(HL)
        OR A
        JR Z,.counted
        INC HL
        INC B
        JR NZ,.len
        RET                             ; длиннее 255 не бывает: не наш, CF=0
.counted:
        LD A,B
        OR A
        RET Z                           ; CF=0
        CP NAME_MAX+1
        JR NC,.skip                     ; путь menu\имя длиннее 255: F2 не запустит
        LD (NameLen),A
        LD HL,ENTBUF+1
        CALL ExtOf                      ; A — длина расширения, HL — оно
        RET NC
        CALL IsRunnable
        JR NZ,.skip                     ; не .spg и не .$C
        LD A,(NameLen)
        ADD A,REC_NAME                  ; без переноса: имя — до NAME_MAX
        LD C,A
        LD B,0
        LD HL,(FreePtr)
        ADD HL,BC                       ; конец записи
        RET C                           ; за #FFFF: CF=1
        EX DE,HL
        LD HL,(IdxLow)
        DEC HL
        DEC HL                          ; новое слово индекса
        OR A
        SBC HL,DE
        RET C                           ; запись налезла бы на индекс: CF=1
        LD HL,(FreePtr)
        LD (HL),0                       ; REC_FLAGS
        INC HL
        LD (HL),0                       ; REC_KEY
        INC HL
        LD (HL),#FF                     ; REC_RANK
        INC HL
        LD A,(NameLen)
        LD (HL),A                       ; REC_LEN
        INC HL
        EX DE,HL
        LD HL,ENTBUF+1
        LD C,A
        LDIR
        LD HL,(FreePtr)
        LD (FreePtr),DE
        EX DE,HL                        ; DE — запись
        LD HL,(IdxLow)
        DEC HL
        LD (HL),D
        DEC HL
        LD (HL),E
        LD (IdxLow),HL
        LD HL,(Count)
        INC HL
        LD (Count),HL
.skip:  OR A                            ; CF=0: перенос от CP в IsRunnable и
        RET                             ; NAME_MAX — не «памяти нет»
        ASSERT NAME_MAX+REC_NAME <= 255

; Расширение имени HL длины A (1..255): за последней точкой. CF=1 — есть:
; HL — его начало, A — длина (0, если точка последняя); CF=0 — точки нет.
; Меняет BC, DE.
ExtOf:  LD C,A
        LD B,0
        LD D,A                          ; длина
        ADD HL,BC
        DEC HL                          ; последний знак
        LD E,0                          ; знаков за точкой
.scan:  LD A,(HL)
        CP '.'
        JR Z,.dot
        INC E
        DEC HL
        DEC D
        JR NZ,.scan
        OR A
        RET
.dot:   INC HL
        LD A,E
        SCF
        RET

; Расширение HL длины A — SPG или $C (без регистра)? Z — да.
IsRunnable:
        CP 3
        JR Z,.spg
        CP 2
        RET NZ
        LD A,(HL)
        CP '$'
        RET NZ
        INC HL
        LD A,(HL)
        CALL Upper
        CP 'C'
        RET
.spg:   LD DE,TxtSpg
        LD B,3
.cmp:   LD A,(HL)
        CALL Upper
        EX DE,HL
        CP (HL)
        EX DE,HL
        RET NZ
        INC HL
        INC DE
        DJNZ .cmp
        RET
TxtSpg: DB "SPG"

; Латиница — заглавной; остальное как есть.
Upper:  CP 'a'
        RET C
        CP 'z'+1
        RET NC
        SUB #20
        RET

; Клавиша пункта: 'a'..'z' — заглавной, 'A'..'Z' и '0'..'9' — как есть,
; иначе 0.
NormKey:
        CALL Upper
        CP '0'
        JR C,.none
        CP '9'+1
        RET C
        CP 'A'
        JR C,.none
        CP 'Z'+1
        RET C
.none:  XOR A
        RET

; Адрес записи номер HL (в порядке окна) — в HL. Меняет DE.
ItemAt: ADD HL,HL
        EX DE,HL
        LD HL,#FFFE
        OR A
        SBC HL,DE                       ; слово индекса
ItemWord:
        LD A,(HL)
        INC HL
        LD H,(HL)
        LD L,A
        RET

; Адрес слова индекса номер HL — в HL. Меняет DE.
IdxAddr:
        ADD HL,HL
        EX DE,HL
        LD HL,#FFFE
        OR A
        SBC HL,DE
        RET

; --- пункты прочитанного wc.mnu ---------------------------------------------

; Пункты wc.mnu (LOBU) — по порядку: путь «menu\имя» (без регистра) с файлом
; в списке — этот файл в меню, место — следующее, клавиша — из wc.mnu, если
; годится и свободна. Разбор — как у F2 (PARSMNU): конец строки — CR, LF
; или CR LF; строка без «:» вторым знаком и управляющий знак в подписи
; кончают разбор. Пунктов — не больше MENU_MAX.
MatchMnu:
        LD HL,LOBU
.line:  LD A,(HL)
        OR A
        RET Z
        INC HL
        CP 13
        JR Z,.line
        CP 10
        JR Z,.line
        LD (CurKey),A
        LD A,(HL)
        CP ':'
        RET NZ
.cap:   LD A,(HL)                       ; подпись — до конца строки
        OR A
        RET Z
        INC HL
        CP 13
        JR Z,.cr
        CP 10
        JR Z,.capend
        CP #20
        JR NC,.cap
        RET                             ; F2 на таком знаке кончает разбор
.cr:    LD A,(HL)                       ; CR LF: LF — тот же конец строки
        CP 10
        JR NZ,.capend
        INC HL
.capend:
        LD (PathAt),HL
        LD B,0
.path:  LD A,(HL)
        OR A
        JR Z,.end
        CP 13
        JR Z,.end
        CP 10
        JR Z,.end
        INC HL
        INC B
        JR NZ,.path
.long:  LD A,(HL)                       ; путь длиннее 255 — не наш: строку
        OR A                            ; пропустить, разбор — дальше
        RET Z
        INC HL
        CP 13
        JR Z,.line
        CP 10
        JR NZ,.long
        JR .line
.end:   PUSH HL
        LD A,B
        CALL MatchPath
        POP HL
        LD A,(HL)
        OR A
        RET Z
        INC HL
        JR .line

; Путь (PathAt) длины A: «menu\имя» — отметить файл.
MatchPath:
        SUB 5
        RET C
        RET Z
        LD (NameLen),A
        LD HL,(PathAt)
        LD DE,TxtMenuDir
        LD B,5
.dir:   LD A,(HL)
        CALL Upper
        EX DE,HL
        CP (HL)
        EX DE,HL
        RET NZ
        INC HL
        INC DE
        DJNZ .dir
        LD (PathAt),HL                  ; имя
        LD A,(NameLen)
        LD B,A
.slash: LD A,(HL)                       ; в имени нет «\» — файл в самой папке
        CP '\\'
        RET Z
        INC HL
        DJNZ .slash
        LD A,(OnCount)
        CP MENU_MAX
        RET NC
        LD HL,0
.find:  LD DE,(Count)
        OR A
        SBC HL,DE
        JR NC,.absent                   ; в списке файла нет
        ADD HL,DE
        PUSH HL
        CALL ItemAt
        CALL SameName
        JR Z,.hit
        POP HL
        INC HL
        JR .find
.hit:   POP DE
        LD A,(HL)                       ; уже в меню (путь дважды) — нет
        OR A
        RET NZ
        LD (HL),1                       ; REC_FLAGS
        INC HL
        LD A,(CurKey)
        CALL NormKey
        OR A
        JR Z,.key
        PUSH HL
        CALL KeyOwner
        POP HL
        JR NC,.key                      ; клавиша свободна
        XOR A                           ; занята — раздаст AutoKeys
.key:   LD (HL),A                       ; REC_KEY
        INC HL
        LD A,(OnCount)
        LD (HL),A                       ; REC_RANK
        INC A
        LD (OnCount),A
        RET
; Файла нет в списке: нет в /WC/MENU — пункт выпадет при F2, — или каталог
; дочитан не весь (отказ чтения API 58 отдаёт как конец), или имя в wc.mnu —
; другое имя того же файла (короткое 8.3: поиск ядра его знает, список —
; нет). Пока запись разрешена, .spg/.$C ищется по имени в /WC/MENU (поток —
; там, после перечисления): найден — пункт в список под этим именем и в меню
; (F2 его запустит, пропасть при записи он не должен); не найден — выпадет;
; каталог не прочитался — запись запрещена.
.absent:
        LD A,(CanSave)
        OR A
        RET Z
        LD A,(NameLen)
        LD HL,(PathAt)
        CALL ExtOf
        RET NC
        CALL IsRunnable
        RET NZ                          ; такие файлы не в меню и без отказа
        LD HL,(PathAt)
        LD DE,ENTBUF+1
        LD A,(NameLen)
        LD C,A
        LD B,0
        LDIR
        XOR A
        LD (DE),A
        LD (ENTBUF),A                   ; [#00 — файл][имя][0]: и запрос
        LD HL,ENTBUF                    ; API 59, и запись для AddItem
        LD A,API_FENTRY
        CALL Wc
        JR NZ,.found
        RET NC                          ; Z, CF=0 — файла нет
        LD HL,MsgDirUnread              ; Z, CF=1 — каталог не прочитался
        JP Refuse
.found: LD HL,(Count)
        PUSH HL
        CALL AddItem
        POP DE
        LD HL,MsgTooMany
        JP C,Refuse                     ; места нет
        LD HL,(Count)
        OR A
        SBC HL,DE
        RET Z                           ; не взят (не бывает: имя проверено)
        PUSH DE                         ; на место номера в списке для .hit
        EX DE,HL
        CALL ItemAt                     ; HL — новая запись
        JP .hit
TxtMenuDir:
        DB "MENU\\"

; Имя записи HL — то же, что (PathAt) длины NameLen (без регистра, как
; сравнивает ядро)? Z — да. HL цел.
SameName:
        PUSH HL
        INC HL
        INC HL
        INC HL
        LD A,(NameLen)
        CP (HL)
        JR NZ,.out
        LD B,A
        INC HL
        LD DE,(PathAt)
.cmp:   LD A,(DE)
        CALL Fold
        LD C,A
        LD A,(HL)
        CALL Fold
        CP C
        JR NZ,.out
        INC HL
        INC DE
        DJNZ .cmp
.out:   POP HL
        RET

; Знак A для сравнения имён без регистра — как ACS ядра (CORE32.ASM): латиница
; и кириллица CP866 — заглавной, «ё» — «Ё». Иначе поиск ядра находит файл, а
; список — нет (wc.mnu «ИГРА.spg», файл «игра.spg»).
Fold:   CP 'a'
        JR C,.ru
        CP 'z'+1
        JR NC,.ru
        SUB #20
        RET
.ru:    CP #A0                          ; а..п
        RET C
        CP #B0
        JR NC,.ru2
        SUB #20
        RET
.ru2:   CP #E0                          ; р..я
        RET C
        CP #F0
        JR NC,.yo
        SUB #50
        RET
.yo:    CP #F1                          ; ё
        RET NZ
        DEC A
        RET

; Кто в меню держит клавишу A (не 0)? CF=1 — запись в HL; CF=0 — никто.
; A цел; меняет BC, DE.
KeyOwner:
        LD C,A
        LD HL,(Count)
.next:  LD A,H
        OR L
        LD A,C
        RET Z                           ; CF=0
        DEC HL
        PUSH HL
        CALL ItemAt
        LD A,(HL)                       ; REC_FLAGS
        OR A
        JR Z,.skip
        INC HL
        LD A,(HL)                       ; REC_KEY
        DEC HL
        CP C
        JR NZ,.skip
        POP DE
        SCF
        RET
.skip:  POP HL
        JR .next

; --- порядок и клавиши ------------------------------------------------------

; Индекс: пункты wc.mnu — в их порядке, остальные файлы — по имени
; (латиница без регистра). Вставками: файлов в папке меню немного.
SortIndex:
        LD HL,1
.outer: LD DE,(Count)
        OR A
        SBC HL,DE
        RET NC
        ADD HL,DE
        LD (SortI),HL
        PUSH HL
        CALL IdxAddr
        LD E,(HL)
        INC HL
        LD D,(HL)
        LD (SortX),DE                   ; вставляемая запись
        POP HL
.inner: LD A,H                          ; HL — место j
        OR L
        JR Z,.put
        LD (SortJ),HL
        DEC HL
        CALL IdxAddr                    ; слово j-1
        PUSH HL
        CALL ItemWord
        EX DE,HL                        ; DE — запись j-1
        LD HL,(SortX)
        CALL Less                       ; X раньше записи j-1?
        POP HL
        JR NC,.stay
        LD E,(HL)                       ; слово j-1 -> j
        INC HL
        LD D,(HL)
        DEC HL
        DEC HL
        LD (HL),D
        DEC HL
        LD (HL),E
        LD HL,(SortJ)
        DEC HL
        JR .inner
.stay:  LD HL,(SortJ)
.put:   CALL IdxAddr
        LD DE,(SortX)
        LD (HL),E
        INC HL
        LD (HL),D
        LD HL,(SortI)
        INC HL
        JR .outer

; Запись HL раньше записи DE? CF=1 — да. Место в wc.mnu, затем имя.
Less:   PUSH HL
        PUSH DE
        INC HL
        INC HL
        INC DE
        INC DE
        LD A,(HL)                       ; REC_RANK
        EX DE,HL
        CP (HL)
        EX DE,HL
        JR NZ,.done                     ; CF=1 — у HL меньше
        INC HL
        INC DE
        LD A,(HL)                       ; REC_LEN
        LD C,A
        LD A,(DE)
        LD B,A
        CP C                            ; CF=1 — DE короче
        PUSH AF
        JR C,.min
        LD B,C
.min:   INC HL
        INC DE
.cmp:   LD A,(DE)
        CALL Upper
        LD C,A
        LD A,(HL)
        CALL Upper
        CP C
        JR NZ,.diff                     ; CF=1 — у HL меньше
        INC HL
        INC DE
        DJNZ .cmp
        POP AF                          ; общее начало: короче — раньше
        CCF
        JR NZ,.done
        OR A                            ; равные — не раньше
        JR .done
.diff:  POP BC
.done:  POP DE
        POP HL
        RET

; Пунктам меню без клавиши — клавиши.
AutoKeys:
        LD HL,0
.next:  LD DE,(Count)
        OR A
        SBC HL,DE
        RET NC
        ADD HL,DE
        PUSH HL
        CALL ItemAt
        LD A,(HL)
        OR A
        JR Z,.skip
        INC HL
        LD A,(HL)
        DEC HL
        OR A
        CALL Z,GiveKey
.skip:  POP HL
        INC HL
        JR .next

; Записи HL — клавиша: первая свободная латинская буква подписи, иначе
; первая свободная из A..Z, 0..9. HL цел.
GiveKey:
        PUSH HL
        INC HL
        INC HL
        INC HL
        LD A,(HL)                       ; REC_LEN
        INC HL
        PUSH HL
        CALL CaptionLen                 ; B — знаков подписи
        POP HL
        LD A,B
        CP CAPTION_MAX+1                ; буквы — из той части, что видна в F2
        JR C,.seen
        LD B,CAPTION_MAX
.seen:  LD A,B
        OR A
        JR Z,.any
.letter:
        LD A,(HL)
        CALL Upper
        CP 'A'
        JR C,.skip
        CP 'Z'+1
        JR NC,.skip
        PUSH HL
        PUSH BC
        CALL KeyOwner
        POP BC
        POP HL
        JR NC,.take
.skip:  INC HL
        DJNZ .letter
.any:   LD HL,KeyOrder
.try:   LD A,(HL)
        OR A
        JR Z,.none                      ; все 36 заняты: пунктов не больше 20
        PUSH HL
        CALL KeyOwner
        POP HL
        JR NC,.take
        INC HL
        JR .try
.none:  XOR A
.take:  POP HL
        INC HL
        LD (HL),A                       ; REC_KEY
        DEC HL
        RET
KeyOrder:
        DB "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",0

; Подпись — имя HL длины A без расширения (за последней точкой). B — её
; длина. Меняет A, C, DE, HL.
CaptionLen:
        LD B,A
        PUSH BC
        CALL ExtOf
        POP BC
        RET NC                          ; точки нет — всё имя
        INC A                           ; с точкой
        LD C,A
        LD A,B
        SUB C
        LD B,A
        RET

; --- текст wc.mnu ------------------------------------------------------------

; NEWTXT — wc.mnu для меню в порядке окна. Длиннее TXTMAX — NewOver=1 (текст
; оборван). Пустое меню — один CR: пустых файлов не пишем.
Generate:
        LD DE,NEWTXT
        LD BC,TXTMAX
        XOR A
        LD (NewOver),A
        LD HL,0
        LD (GenI),HL
.next:  LD HL,(GenI)
        PUSH DE
        LD DE,(Count)
        OR A
        SBC HL,DE
        POP DE
        JR NC,.done
        LD HL,(GenI)
        INC HL
        LD (GenI),HL
        DEC HL
        PUSH DE
        CALL ItemAt
        POP DE
        LD A,(HL)
        OR A
        JR Z,.next
        PUSH HL
        LD HL,NEWTXT
        OR A
        SBC HL,DE
        POP HL
        LD A,13
        CALL NZ,Emit                    ; пустая строка между пунктами
        INC HL
        LD A,(HL)                       ; клавиша
        CALL Emit
        LD A,':'
        CALL Emit
        LD A,' '
        CALL Emit
        INC HL
        INC HL
        LD A,(HL)                       ; длина имени
        INC HL                          ; HL — имя
        PUSH AF
        PUSH HL
        PUSH DE
        PUSH BC
        CALL CaptionLen                 ; B — знаков подписи
        LD A,B
        POP BC
        POP DE
        POP HL
        CP CAPTION_MAX+1
        JR C,.short
        LD A,CAPTION_MAX
.short: PUSH HL
        CALL EmitN
        POP HL
        LD A,13
        CALL Emit
        PUSH HL
        LD HL,TxtMenuPath
        LD A,5
        CALL EmitN
        POP HL
        POP AF
        CALL EmitN                      ; имя целиком
        LD A,13
        CALL Emit
        JR .next
.done:  LD HL,NEWTXT
        EX DE,HL
        OR A
        SBC HL,DE
        JR NZ,.len
        LD A,13
        LD (NEWTXT),A
        INC HL
.len:   LD (NewLen),HL
        RET
TxtMenuPath:
        DB "menu\\"

; A знаков (HL) — в текст. HL — за ними. Меняет A.
EmitN:  OR A
        RET Z
        PUSH AF
        LD A,(HL)
        CALL Emit
        INC HL
        POP AF
        DEC A
        JR EmitN

; Знак A — в (DE), если осталось место (BC); иначе NewOver=1.
Emit:   PUSH AF
        LD A,B
        OR C
        JR Z,.full
        POP AF
        LD (DE),A
        INC DE
        DEC BC
        RET
.full:  LD A,1
        LD (NewOver),A
        POP AF
        RET

; Меню — отмеченные записи в порядке окна с их клавишами: текст wc.mnu,
; который пишет F2, — функция этого списка (Generate; записи на месте всё
; время работы окна). Поэтому правка — другой список, и сравнение точно при
; любой длине текста, в том числе длиннее TXTMAX.

; Правки нет, если меню (NEWSNAP) то же, что при открытии или последней
; записи (BASESNAP). Modified := 1 — другое.
Compare:
        LD DE,NEWSNAP
        CALL Snap
        LD HL,BASESNAP
        LD DE,NEWSNAP
        LD A,(DE)                       ; длина снимка: другая — уже первый
        INC A                           ; байт не тот
        LD B,A
        XOR A
        LD (Modified),A
.cmp:   LD A,(DE)
        CP (HL)
        JR NZ,.differ
        INC HL
        INC DE
        DJNZ .cmp
        RET
.differ:
        LD A,1
        LD (Modified),A
        RET

; Меню сейчас — то, что на носителе (открыто или записано): BASESNAP.
Rebase: LD DE,BASESNAP
        CALL Snap
        XOR A
        LD (Modified),A
        RET

; Снимок меню в (DE): байт длины, затем по три байта на пункт — адрес записи
; и клавиша. Пунктов не больше MENU_MAX.
Snap:   PUSH DE
        INC DE
        LD HL,0
.next:  PUSH HL
        PUSH DE
        LD DE,(Count)
        OR A
        SBC HL,DE
        POP DE
        POP HL
        JR NC,.done
        PUSH HL
        PUSH DE
        CALL ItemAt                     ; меняет DE
        POP DE
        LD A,(HL)                       ; REC_FLAGS
        OR A
        JR Z,.skip
        LD A,L
        LD (DE),A
        INC DE
        LD A,H
        LD (DE),A
        INC DE
        INC HL
        LD A,(HL)                       ; REC_KEY
        LD (DE),A
        INC DE
.skip:  POP HL
        INC HL
        JR .next
.done:  POP HL
        LD A,E
        SUB L
        DEC A
        LD (HL),A
        RET

; --- запись -------------------------------------------------------------------

; F2: wc.mnu пишется через временный wcmnu.new, прежний откладывается в
; wcmnu.old и удаляется, только когда новый встал на имя (как wc.ini в WC
; Setup, SETUP.ASM SAVE_INI, — те же проверки хвостов на цепочке файла).
; Выход: Z — записан; NZ — нет, сообщение в MsgPtr.
Save:   LD A,(CanSave)
        OR A
        JP Z,.failed
        CALL Generate
        LD A,(NewOver)
        OR A
        LD HL,MsgTooLong
        JP NZ,.say
        LD HL,(NewLen)
        LD (NewSize),HL
        LD B,H
        LD C,L
        LD HL,NEWTXT
        LD DE,LOBU                      ; пишется из страницы кода
        LDIR
        CALL EnterWc
        JP NZ,.failed
        LD HL,QNew
        CALL TailOnMnuChain
        JP Z,.check
        JR NC,.no_new
        LD HL,QNew
        LD A,API_DELFL
        CALL Wc                         ; хвост прошлой неудачной записи
.no_new:
        LD HL,NewMake
        LD A,API_MKFILE
        CALL Wc
        JP NZ,.failed
        LD HL,QNew
        LD A,API_FENTRY
        CALL Wc
        JP Z,.failed
        LD A,API_GFILE
        CALL Wc
        JP C,.failed
        LD HL,(NewSize)
        CALL Sectors
        PUSH DE
        LD A,API_SAVE512
        CALL Wc
        POP DE
        JP C,.failed
        OR A                            ; цепочка кончилась раньше текста —
        SBC HL,DE                       ; записан не весь
        JP NZ,.failed
        LD HL,QOld
        CALL TailOnMnuChain
        JP Z,.check
        JR NC,.no_old
        LD HL,QOld
        LD A,API_DELFL
        CALL Wc                         ; хвост прошлой неудачной замены
.no_old:
        LD HL,QMnu
        LD DE,QOld+1
        LD A,API_RENAME
        CALL Wc                         ; wc.mnu -> wcmnu.old
        JR NZ,.aside
        CP #FF
        JR Z,.check                     ; исход неизвестен
        LD HL,QMnu                      ; не отложился: был ли он?
        LD A,API_FENTRY
        CALL Wc
        JR NZ,.failed                   ; был и остался — новый не ставим
        JR C,.failed                    ; каталог не прочитался
.aside: LD HL,QNew
        LD DE,QMnu+1
        LD A,API_RENAME
        CALL Wc                         ; wcmnu.new -> wc.mnu
        JR NZ,.placed
        PUSH AF
        LD HL,QOld                      ; не встал — вернуть прежний
        LD DE,QMnu+1
        LD A,API_RENAME
        CALL Wc
        POP BC
        JR NZ,.back
        CP #FF
        JR Z,.check
.back:  LD A,B
        CP #FF
        JR Z,.check
        JR .failed
.placed:
        LD HL,QOld
        LD A,API_DELFL
        CALL Wc                         ; прежний больше не нужен
        LD HL,QMnu                      ; wc.mnu на месте и нужной длины?
        LD A,API_FENTRY
        CALL Wc
        JR Z,.failed
        LD A,D
        OR E
        JR NZ,.failed
        LD DE,(NewSize)
        OR A
        SBC HL,DE
        JR NZ,.failed
        LD A,1
        LD (Saved),A
        CALL Rebase
        LD HL,MsgSaved
        LD A,COL_WINDOW
        LD (MsgColor),A
        LD (MsgPtr),HL
        XOR A                           ; Z
        RET
.check: LD HL,MsgCheck
        JR .say
.failed:
        LD HL,MsgFailed
.say:   LD A,COL_ALERT
        LD (MsgColor),A
        LD (MsgPtr),HL
        OR 1                            ; NZ
        RET

; Z — хвост по HL (wcmnu.new или wcmnu.old) удалять нельзя: он есть, wc.mnu
; тоже есть и начинается с того же первого кластера (вторая запись на цепочке
; wc.mnu после сбоя RENAME), либо каталог не прочитался. NZ и CF=1 —
; удалять можно; NZ и CF=0 — хвоста нет или он остаётся. Как
; TAIL_ON_INI_CHAIN в SETUP.ASM, но wcmnu.old без wc.mnu остаётся: это
; прежний wc.mnu, если прошлая замена не встала на имя и не вернулась
; (удалится, когда новый встанет; не встанет — вернётся на имя wc.mnu).
TailOnMnuChain:
        LD (TailAt),HL
        LD DE,TENTBUF                   ; запись хвоста
        CALL .entry
        RET NC
        LD HL,QMnu
        LD DE,TENTBUF+32                ; запись wc.mnu
        CALL .entry
        JR C,.both
        RET Z                           ; wc.mnu не прочитан: не удалять
        LD HL,(TailAt)                  ; wc.mnu нет
        LD DE,QOld
        OR A
        SBC HL,DE
        JR Z,.keep
        SCF                             ; wcmnu.new: NZ, CF=1 — удалять
        RET
.keep:  OR 1                            ; wcmnu.old: NZ, CF=0 — оставить
        RET
.both:  LD HL,TENTBUF+20
        LD DE,TENTBUF+32+20
        CALL .word                      ; старшее слово кластера
        JR NZ,.differ
        LD L,low (TENTBUF+26)
        LD E,low (TENTBUF+32+26)
        CALL .word
        RET Z                           ; одна цепочка: не удалять
.differ:
        SCF
        RET
.word:  LD A,(DE)
        CP (HL)
        RET NZ
        INC HL
        INC DE
        LD A,(DE)
        CP (HL)
        RET
; FENTRY по HL и TENTRY в DE. CF=1 — запись найдена и скопирована; иначе
; Z — каталог не прочитался, NZ — записи нет.
.entry: PUSH DE
        LD A,API_FENTRY
        CALL Wc
        POP DE
        JR NZ,.found
        CCF
        RET NC
        OR 1
        RET
.found: LD A,API_TENTRY
        CALL Wc
        SCF
        RET
        ASSERT high (TENTBUF+26) == high (TENTBUF+20)
        ASSERT high (TENTBUF+32+26) == high (TENTBUF+32+20)

NewMake:
        DB #00                          ; атрибут
NewSize:
        DW 0,0                          ; размер, 32 бита
        DB "wcmnu.new",0
QNew:   DB #00,"wcmnu.new",0
QOld:   DB #00,"wcmnu.old",0
QMnu:   DB #00,"wc.mnu",0
QMenu:  DB #10,"menu",0

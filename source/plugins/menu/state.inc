; state.inc — переменные редактора. Все зануляются при каждом открытии.

State:
SavedIFF:       DB 0
Page1:          DB 0                    ; физическая страница данных (DATA_PAGE)
CanSave:        DB 0                    ; 0 — wc.mnu или /WC/MENU не прочитаны
LoadMsg:        DW 0                    ; почему записи нет (красным, пока открыто)
MsgPtr:         DW 0                    ; сообщение строки статуса до следующей
MsgColor:       DB 0                    ; клавиши и его цвет
; Список в окне: записи и индекс (store.inc), строки окна. Окно выбора (Ins)
; держит здесь свой список, а список редактора на это время — в LISTSAVE.
ListVars:
FreePtr:        DW 0
IdxLow:         DW 0
IdxBase:        DW 0                    ; слово индекса номер 0
Count:          DW 0
Top:            DW 0
Sel:            DW 0
Rows:           DB 0
ListVarsEnd:
        ASSERT ListVarsEnd-ListVars <= 16
OnCount:        DB 0                    ; отмечено — пунктов меню
NameLen:        DB 0                    ; длина пути (PathAt), имени (AddItem)
CurKey:         DB 0
PathAt:         DW 0
CapPtr:         DW 0                    ; подпись пункта wc.mnu (MatchMnu)
CapLen:         DB 0
MnuLen:         DW 0
SortI:          DW 0
SortJ:          DW 0
SortX:          DW 0
; текст wc.mnu
GenI:           DW 0
NewLen:         DW 0
NewOver:        DB 0
Modified:       DB 0
CapDirty:       DB 0                    ; подпись правили (F4) после записи
Saved:          DB 0
TailAt:         DW 0                    ; TailOnMnuChain: чей хвост
; окно
Window:         DS 22,0
Mode:           DB 0                    ; 0 — редактор, 1 — окно выбора (Ins)
RowItem:        DW 0
RowY:           DB 0
RowName:        DW 0
RowLen:         DB 0
RowMiss:        DB 0                    ; строка — пункт без файла (красная)
Thumb:          DB 0
; окно выбора и правка подписи (picker.inc, caption.inc)
PickDirLen:     DB 0                    ; длина PICKDIR
PickUpLen:      DB 0                    ; длина PICKUP; 0 — курсор на первой
NewPathLen:     DB 0
EdRec:          DW 0                    ; запись, чью подпись правят
EdLen:          DB 0
BlinkBase:      DB 0
CurColor:       DB 0
CurChar:        DB 0
StateEnd:

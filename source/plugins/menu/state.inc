; state.inc — переменные редактора. Все зануляются при каждом открытии.

State:
SavedIFF:       DB 0
Page1:          DB 0                    ; физическая страница данных (DATA_PAGE)
CanSave:        DB 0                    ; 0 — wc.mnu или /WC/MENU не прочитаны
LoadMsg:        DW 0                    ; почему записи нет (красным, пока открыто)
MsgPtr:         DW 0                    ; сообщение строки статуса до следующей
MsgColor:       DB 0                    ; клавиши и его цвет
; список файлов /WC/MENU
FreePtr:        DW 0
IdxLow:         DW 0
Count:          DW 0
OnCount:        DB 0                    ; отмечено — пунктов меню
NameLen:        DB 0
CurKey:         DB 0
PathAt:         DW 0
MnuLen:         DW 0
SortI:          DW 0
SortJ:          DW 0
SortX:          DW 0
; текст wc.mnu
GenI:           DW 0
NewLen:         DW 0
NewOver:        DB 0
Modified:       DB 0
Saved:          DB 0
TailAt:         DW 0                    ; TailOnMnuChain: чей хвост
; окно
Window:         DS 22,0
Rows:           DB 0
Top:            DW 0
Sel:            DW 0
RowItem:        DW 0
RowY:           DB 0
RowName:        DW 0
RowLen:         DB 0
Thumb:          DB 0
StateEnd:

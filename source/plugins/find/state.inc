; state.inc — переменные плагина.

; Переживают запуски, пока плагин в памяти: прошлая маска и область поиска.
MaskLen:        DB 0
MaskTxt:        DS MASKMAX,0
Mode:           DB 0                    ; 0 — текущая папка, 1 — всё устройство

; Разобранная маска (MaskCompile, MaskMatch).
PATTERN:        DS MASKMAX+3,0          ; «*», знаки, «*», 0
MINLEN:         DB 0
SUFFIX:         DW 0
SUFLEN:         DB 0
STARP:          DW 0
STARS:          DW 0
MASKTXT         EQU MaskTxt
MASKLEN         EQU MaskLen

; Зануляется при каждом запуске.
State:
PanelIX:        DW 0
SavedIFF:       DB 0
PanelPathLen:   DW 0
PathTooLong:    DB 0
WindowOpen:     DB 0
Window:         DS 22,0
Modal:          DS 22,0
ModalTitle:     DW 0
TextW:          DB 0
RowColor:       DB 0                    ; цвет строки CenterRowA
HintAlert:      DB 0                    ; подсказка маски — красная
Field:          DB 0
BlinkBase:      DB 0                    ; TIMER при перерисовке поля маски
CurColor:       DB 0                    ; цвет клетки курсора маски сейчас
CurChar:        DB 0                    ; знак под курсором («_» или «]»)
TitleBuf:       DS 64,0
; список
Rows:           DB 0
Top:            DW 0
Sel:            DW 0
RowItem:        DW 0
RowY:           DB 0
RowAttr:        DB 0
RowSize:        DS 4,0
RowPath:        DW 0
Thumb:          DB 0
ReqPtr:         DW 0
PathPart:       DW 0
Total:          DW 0
TailMax:        DB 0
DecWork:        DS 4,0
DecDigits:      DS 11,0
; поиск — зануляется ещё и перед каждым поиском
SearchState:
Count:          DW 0
Files:          DW 0
Folders:        DW 0
Skipped:        DW 0
StopWhy:        DB 0
LastUpd:        DB 0
Level:          DB 0
PathLen:        DW 0
PendTop:        DW 0
PendNeed:       DW 0
ResTop:         DW 0
ResNeed:        DW 0
CurCl:          DS 4,0
BatchStart:     DW 0
PathRef:        DW 0
KDir:           DW 0
KRaw:           DW 0
FillPtr:        DW 0
FillK:          DW 0
FillEoc:        DB 0
; сортировка (sort.inc)
PathPass:       DB 0                    ; 1 — проход каталогов, 0 — записей
PrevPath:       DW 0                    ; ссылка на путь прежней записи
Rank:           DW 0                    ; место каталога по пути
SrcHi:          DB 0                    ; половины массивов: откуда и куда
DstHi:          DB 0
SortNB:         DW 0                    ; длина массива, байт
SortW:          DW 0                    ; длина серии, байт
SortOff:        DW 0
LPtr:           DW 0
LEnd:           DW 0
RPtr:           DW 0
REnd:           DW 0
OPtr:           DW 0
LVal:           DW 0                    ; головы: значения массива,
RVal:           DW 0
LAdr:           DW 0                    ; адреса ключей в окне,
RAdr:           DW 0
LPg:            DB 0                    ; страницы плагина
RPg:            DB 0
KeyOK:          DB 0                    ; ключ L — в KEYBUF
SearchEnd:
StateEnd:

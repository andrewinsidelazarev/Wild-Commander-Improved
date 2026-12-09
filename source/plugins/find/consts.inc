; consts.inc — адреса WC, номера API и раскладка памяти плагина.

WLD             EQU #6006
WC_PG3          EQU #6003               ; тень страницы окна #C000 (её же
                                        ; возвращает обработчик прерываний)
TIMER           EQU #6009               ; кадровый счётчик WC
HEI             EQU #600E               ; строк текстового экрана: 25, 30, 36
BRRR            EQU #7F28               ; кластер для API 50 (GIPAG); WC его
                                        ; сохраняет и возвращает после плагина
FOUND_CL        EQU #7F30               ; кластер для API 63 (GLSTCAT); API 56
                                        ; кладёт сюда текущий каталог
PORT_PG3        EQU #13AF
RUN_PG          EQU #7F15               ; база страниц запущенного плагина
PLGPG           EQU #61                 ; API 0: физическая = PLGPG+(RUN_PG)+n
PATH_PAGE       EQU #F7                 ; пути панелей (MNGP ядра)
PANEL_DEV       EQU 29                  ; +29 панели — устройство 0..6
PANEL_PATH      EQU 30                  ; +30/31 начало пути в #F7 (от #C000),
PANEL_PATHEND   EQU 32                  ; +32/33 — #FF за последним «\»
WC_LANG         EQU #781A               ; LANG строкового редактора WC (PS2P):
                                        ; 0 — ENG, 1 — RUS; по нему API 42
                                        ; выдаёт знаки, общий с F6 и TXTEDIT

API_PAGE        EQU 0                   ; MNGC_PL: A' — страница плагина в #C000
API_PRWOW       EQU 1
API_RRESB       EQU 2
API_PRSRW       EQU 3
API_PRIAT       EQU 4
API_TXTPR       EQU 11
API_GEDPL       EQU 15
API_UP          EQU 17
API_DOWN        EQU 18
API_LEFT        EQU 19
API_RIGHT       EQU 20
API_TAB         EQU 21
API_ENTER       EQU 22
API_ESC         EQU 23
API_BACKSPACE   EQU 24
API_PGUP        EQU 25
API_PGDN        EQU 26
API_HOME        EQU 27
API_END         EQU 28
API_SHIFT       EQU 40                  ; NZ — Shift нажат (автоповтор не трогает)
API_CTRL        EQU 41                  ; NZ — Ctrl нажат
API_KBSCN       EQU 42
API_DELETE      EQU 43
API_ANYKEY      EQU 45
API_RELEASE     EQU 46
API_LOAD512     EQU 48
API_GIPAG       EQU 50                  ; поток — в начало цепочки кластера BRRR
API_ADIR        EQU 56                  ; A'=1: текущий каталог -> FOUND_CL, заново
API_STREAM      EQU 57                  ; D=#FE клон потока панели, D=#FF корень
API_NXTETY2     EQU 58
API_GDIR        EQU 63                  ; активный каталог — кластер FOUND_CL

; Страницы плагина (+34 = PAGES): 0 — код и буферы (окно #8000), 1..2 —
; ожидающие подкаталоги, 3..6 — найденное. Данные подключаются в #C000.
PAGES           EQU 7
PEND_PAGE       EQU 1
PEND_SIZE       EQU #8000               ; две страницы
RES_PAGE        EQU 3                   ; четыре страницы: смещения 0..#FFFF

; Буферы страницы 0 — за кодом (в файл не входят).
SECBUF          EQU #B000               ; сектор каталога (API 48), 512
ENTBUF          EQU #B200               ; запись API 58: размер 4, дата 2,
                                        ; время 2 (изменения), признак, имя, 0
ENT_MASK        EQU %01011100           ; API 58: размер, дата и время изменения
ENT_ATTR        EQU ENTBUF+8
ENT_NAME        EQU ENTBUF+9
        ASSERT ENT_NAME+NAMEMAX+1 <= LINE

; Запись найденного (search.inc): ссылка на путь каталога, признак, размер,
; дата и время изменения (как в ENTBUF), длина имени, имя.
REC_PATH        EQU 0
REC_ATTR        EQU 2
REC_SIZE        EQU 3
REC_DATE        EQU 7
REC_TIME        EQU 9
REC_LEN         EQU 11
REC_NAME        EQU 12
LINE            EQU #B310               ; строка вывода (80)
LINE2           EQU #B360               ; рабочая строка (80)
FOLD            EQU #B400               ; таблица регистра, 256 (выровнена)
FRAMES          EQU #B500               ; кадры обхода: курсор и конец пачки
MAXDEPTH        EQU 120                 ; уровней вложенности от начала поиска
DEPTHOFF        EQU FRAMES+4*(MAXDEPTH+1)       ; длина пути уровня, по 2 байта
PATHBUF         EQU #B800               ; полный путь «N:\КАТ\ПОДКАТ\»
GOREQ           EQU #BB00               ; запрос перехода (код 5): путь, #FF,
GOREQ_LEN       EQU #400                ; имя, 0 — ядро копирует #400 байт
NAMEMAX         EQU 255
PATHMAX         EQU GOREQ_LEN-NAMEMAX-2 ; путь + #FF + имя + 0 — в запросе
        ASSERT DEPTHOFF+2*(MAXDEPTH+1) <= PATHBUF
        ASSERT PATHBUF+PATHMAX <= GOREQ
        ASSERT GOREQ+GOREQ_LEN <= #C000

MASKMAX         EQU 30                  ; знаков маски в поле окна

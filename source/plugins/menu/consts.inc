; consts.inc — адреса WC, номера API и раскладка памяти редактора меню.

WLD             EQU #6006
WC_PG3          EQU #6003               ; тень страницы окна #C000 (её же
                                        ; возвращает обработчик прерываний)
HEI             EQU #600E               ; строк текстового экрана: 25, 30, 36
WC_FRAMES       EQU #6009               ; счётчик кадров обработчика IM2 WC
PORT_PG3        EQU #13AF
WC_LANG         EQU #781A               ; LANG строкового редактора WC (PS2P):
                                        ; 0 — ENG, 1 — RUS; по нему API 42
                                        ; выдаёт знаки, общий с F6 и FIND

API_PAGE        EQU 0                   ; MNGC_PL: A' — страница плагина в #C000
API_PRWOW       EQU 1
API_RRESB       EQU 2
API_PRSRW       EQU 3
API_PRIAT       EQU 4
API_YN          EQU 8                   ; кнопки [ YES ]/[ NO ] в строке H-2 окна
API_TXTPR       EQU 11                  ; управляющая строка (подсказка рамки)
API_GEDPL       EQU 15
API_SPACE       EQU 16
API_UP          EQU 17
API_DOWN        EQU 18
API_ENTER       EQU 22
API_ESC         EQU 23
API_BACKSPACE   EQU 24
API_PGUP        EQU 25
API_PGDN        EQU 26
API_HOME        EQU 27
API_END         EQU 28
API_F2          EQU 30
API_F4          EQU 32
API_F5          EQU 33
API_F6          EQU 34
API_SHIFT       EQU 40                  ; NZ — Shift нажат
API_CTRL        EQU 41                  ; NZ — Ctrl нажат
API_KBSCN       EQU 42                  ; A'=1 — сырой основной стол: латиница;
                                        ; A'=0 — знак с раскладкой (LANG, Shift)
API_RELEASE     EQU 46
API_LOAD512     EQU 48
API_SAVE512     EQU 49
API_TENTRY      EQU 51                  ; за FENTRY: 32 байта записи в DE
API_STREAM      EQU 57                  ; D=#FD — служебный поток, каталог WC
API_NXTETY2     EQU 58
API_FENTRY      EQU 59
API_GFILE       EQU 62
API_GDIR        EQU 63                  ; найденный FENTRY каталог — активный
API_MKFILE      EQU 72
API_RENAME      EQU 74
API_DELFL       EQU 75
API_INS         EQU 85                  ; NZ — Insert нажат

; Страницы плагина (+34 = PAGES): 0 — код и буферы (окно #8000), 1 — данные
; редактора (окно #C000): записи пунктов и файлов /WC/MENU, за ними, пока
; открыто окно выбора (Ins), — список его каталога.
PAGES           EQU 2
DATA_PAGE       EQU 1

; Страница 0. LOBU..#B7FF занимает меню F2 (f2menu.inc, RUNNERS.ASM: LOB2 —
; #B000..#B7FF); редактор и F2 не работают в одном запуске, поэтому редактор
; берёт LOBU под текст wc.mnu (прочитанный; потом — новый, его пишет F2 и
; собирает Generate; в окне выбора — строка пути), а #A800..#B7FF — под свои
; буферы. Код — две части: до LOBU и за буферами F2, с PART2 (2026-12-08):
; #B800..#BFFF F2 не трогает (его загрузчик пишет в #8000.. только когда
; программа уже запускается и в WC не вернётся).
LOBU            EQU F2.LOBU             ; #A000: текст wc.mnu, 4 сектора
MNU_SECT        EQU F2.WCMNUSZ          ; столько секторов читает F2
TXTMAX          EQU MNU_SECT*512-1      ; длиннее F2 не примет («WC.MNU too big!»)
NEWTXT          EQU LOBU                ; новый wc.mnu: пишется из страницы кода
ENTBUF          EQU #A800               ; «menu\», признак API 58 (+4), имя (+5), 0
LINE            EQU #A910               ; строка вывода (80)
TENTBUF         EQU #A960               ; две записи TENTRY по 32 байта
NUMBUF          EQU #A9A0               ; строка «Menu items: NN of 20»
SNAP_SIZE       EQU 1+3*MENU_MAX        ; снимок меню (Snap): длина, пункты
BASESNAP        EQU #A9C0               ; меню на носителе (открыто, записано)
NEWSNAP         EQU BASESNAP+SNAP_SIZE  ; меню сейчас
PICKDIR         EQU #B000               ; каталог окна выбора от корня:
                                        ; «GAMES\VDAC4\» (корень — пусто)
PICKDIR_MAX     EQU 250                 ; запрос — часть пути, в ENTBUF
PICKUP          EQU #B100               ; каталог, из которого поднялись: курсор
NEWPATH         EQU #B200               ; путь выбранного файла для wc.mnu
EDBUF           EQU #B300               ; подпись в правке (F4)
LISTSAVE        EQU EDBUF+CAPTION_MAX   ; список редактора, пока открыт выбор
PART2           EQU #B800               ; вторая часть кода
        ASSERT ENTBUF+5+255+1 <= LINE
        ASSERT LINE+80 <= TENTBUF
        ASSERT TENTBUF+64 <= NUMBUF
        ASSERT NUMBUF+32 <= BASESNAP
        ASSERT NEWSNAP+SNAP_SIZE <= PICKDIR
        ASSERT 3+1+PICKDIR_MAX+1 <= 5+255+1    ; запрос PickList в ENTBUF
        ASSERT 1+PICKDIR_MAX+255+1 <= MNU_SECT*512 ; строка пути выбора в LOBU
        ASSERT LISTSAVE+16 <= PART2
        ASSERT F2.LOB2+#800 <= PART2

; Страница 1 (#C000): записи растут вверх от ITEMS, индекс — вниз от
; IdxBase (у редактора #FFFE): слово i по адресу IdxBase-2i.
ITEMS           EQU #C000

; Запись пункта: путь — как в wc.mnu («menu\имя» у файлов /WC/MENU), за ним
; подпись: байт длины (0..CAPTION_MAX) и CAPTION_MAX знаков места под неё.
; Запись окна выбора — те же первые четыре поля, без подписи: признак API
; 58, 0, порядок (0 — «..», 1 — каталог, 2 — файл), длина, имя.
REC_FLAGS       EQU 0                   ; бит 0 — в меню, бит 1 — файла нет
FLAG_ON         EQU 1
FLAG_MISS       EQU 2
REC_KEY         EQU 1                   ; клавиша 'A'..'Z', '0'..'9'; 0 — нет
REC_RANK        EQU 2                   ; место в прочитанном wc.mnu; #FF — нет
REC_LEN         EQU 3                   ; длина пути 0..255
REC_PATH        EQU 4                   ; путь как в wc.mnu
REC_CAPS        EQU 1+CAPTION_MAX       ; подпись за путём: длина и знаки

MENU_MAX        EQU F2.F2HMAX           ; пунктов в меню F2 — не больше
NAME_MAX        EQU 255-5               ; имя файла: путь «menu\имя» — не
                                        ; длиннее 255 (F2: RUNFOR)
CAPTION_MAX     EQU F2.F2WIDTH-3        ; знаков подписи после «K: »: строка
                                        ; меню F2 — не шире окна изнутри

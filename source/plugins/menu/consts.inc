; consts.inc — адреса WC, номера API и раскладка памяти редактора меню.

WLD             EQU #6006
WC_PG3          EQU #6003               ; тень страницы окна #C000 (её же
                                        ; возвращает обработчик прерываний)
HEI             EQU #600E               ; строк текстового экрана: 25, 30, 36
WC_FRAMES       EQU #6009               ; счётчик кадров обработчика IM2 WC
PORT_PG3        EQU #13AF

API_PAGE        EQU 0                   ; MNGC_PL: A' — страница плагина в #C000
API_PRWOW       EQU 1
API_RRESB       EQU 2
API_PRSRW       EQU 3
API_PRIAT       EQU 4
API_YN          EQU 8                   ; кнопки [ YES ]/[ NO ] в строке H-2 окна
API_GEDPL       EQU 15
API_SPACE       EQU 16
API_UP          EQU 17
API_DOWN        EQU 18
API_ENTER       EQU 22
API_ESC         EQU 23
API_PGUP        EQU 25
API_PGDN        EQU 26
API_HOME        EQU 27
API_END         EQU 28
API_F2          EQU 30
API_F5          EQU 33
API_F6          EQU 34
API_KBSCN       EQU 42                  ; A'=1 — сырой основной стол: латиница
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

; Страницы плагина (+34 = PAGES): 0 — код и буферы (окно #8000), 1 — данные
; редактора (окно #C000): тексты wc.mnu и список файлов /WC/MENU.
PAGES           EQU 2
DATA_PAGE       EQU 1

; Страница 0 за кодом (в файл не входит). LOBU..#B7FF занимает меню F2
; (f2menu.inc); редактор и F2 не работают в одном запуске, поэтому
; редактор берёт LOBU под текст wc.mnu (чтение и запись), а #A800.. — под
; свои буферы. Код обязан кончаться до LOBU.
LOBU            EQU F2.LOBU             ; #A000: текст wc.mnu, 4 сектора
MNU_SECT        EQU F2.WCMNUSZ          ; столько секторов читает F2
TXTMAX          EQU MNU_SECT*512-1      ; длиннее F2 не примет («WC.MNU too big!»)
ENTBUF          EQU #A800               ; запись API 58: признак, имя, 0
LINE            EQU #A910               ; строка вывода (80)
TENTBUF         EQU #A960               ; две записи TENTRY по 32 байта
NUMBUF          EQU #A9A0               ; строка «Menu items: NN of 20»
SNAP_SIZE       EQU 1+3*MENU_MAX        ; снимок меню (Snap): длина, пункты
BASESNAP        EQU #A9C0               ; меню на носителе (открыто, записано)
NEWSNAP         EQU BASESNAP+SNAP_SIZE  ; меню сейчас
        ASSERT ENTBUF+1+255+1 <= LINE
        ASSERT LINE+80 <= TENTBUF
        ASSERT TENTBUF+64 <= NUMBUF
        ASSERT NUMBUF+32 <= BASESNAP
        ASSERT NEWSNAP+SNAP_SIZE <= #B000

; Страница 1 (#C000): текст wc.mnu, который запишет F2 (NEWTXT, собирает
; Generate); записи файлов растут вверх от ITEMS, индекс — вниз от #FFFE:
; слово i по адресу #FFFE-2i.
NEWTXT          EQU #C000
ITEMS           EQU NEWTXT+TXTMAX+1
        ASSERT ITEMS <= #D000

; Запись файла.
REC_FLAGS       EQU 0                   ; бит 0 — в меню
REC_KEY         EQU 1                   ; клавиша 'A'..'Z', '0'..'9'; 0 — нет
REC_RANK        EQU 2                   ; место в прочитанном wc.mnu; #FF — нет
REC_LEN         EQU 3                   ; длина имени 1..255
REC_NAME        EQU 4                   ; имя файла как в каталоге

MENU_MAX        EQU F2.F2HMAX           ; пунктов в меню F2 — не больше
NAME_MAX        EQU 255-5               ; имя файла: путь «menu\имя» — не
                                        ; длиннее 255 (F2: RUNFOR)
CAPTION_MAX     EQU F2.F2WIDTH-3        ; знаков подписи после «K: »: строка
                                        ; меню F2 — не шире окна изнутри

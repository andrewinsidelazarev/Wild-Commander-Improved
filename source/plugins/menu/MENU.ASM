; MENU — меню F2 Wild Commander и его редактор (пункт F10). UTF-8 без BOM.
;
; Тип запуска #11 (+197): F2 в панелях (A=#12) и пункт меню F10 (A=#03),
; подпись F2 — +198. F2 — меню из wc.mnu в каталоге WC: пункт — «K: подпись»
; и путь «menu\имя.spg» (или .$C), K — клавиша; запуск — своим загрузчиком.
; Код F2 перенесён из FILE_CR.WMF (KOSHI/MGN) — f2menu.inc; FILE_CR с тех
; пор только создаёт файлы. Редактор (F10) показывает пункты wc.mnu (пути и
; подписи как в нём, в том числе не из /WC/MENU) и файлы .spg и .$C папки
; /WC/MENU: отмеченные — пункты меню в порядке строк, у каждого клавиша;
; Ins — файл из любого каталога (picker.inc), F4 — подпись (caption.inc);
; F2 в редакторе пишет wc.mnu заново (store.inc, editor.inc).
        DEVICE ZXSPECTRUM128
        ORG 0
FileStart:
        DS 16,0
        DB "WildCommanderMDL",#10,0
        DB PAGES,0                      ; +34 страниц, +35 страница входа
        DB 0,(Code2End-CodeStart+511)/512
        DS 10,0
        DS 15,0
        DB 0
        DS 96,0                         ; расширений нет
        DB 0
        DD #FFFFFFFF
NameHeader:
        DB "F2 Menu Editor"
        DS 32-($-NameHeader),32
        DB #11                          ; +197: F2 и пункт F10
        DB "Menu  "                     ; +198: подпись F2
        DS 24,0
        DW 0                            ; +228: запроса перехода нет
        DS 30,0
        DS 252,0
        ASSERT $ == 512
        DISP #8000

        INCLUDE "consts.inc"

CodeStart:
Entry:
        CP #12
        JR Z,F2Entry
        CP #03
        JR Z,EditEntry
        XOR A
        RET

; F2: меню из wc.mnu. Выбранная программа запускается и в WC не
; возвращается; Esc и ошибки — назад в панели.
F2Entry:
        PUSH IX
        CALL ReadIFF
        PUSH AF
        CALL F2.F2MENU                  ; ждёт кадр с EI
        POP AF
        POP IX
        DI                              ; прерывания — как были на входе
        OR A
        JR Z,.irqoff
        EI
.irqoff:
        XOR A
        RET

; A=1 — прерывания на входе разрешены (IFF2), A=0 — запрещены. На NMOS Z80
; IRQ, совпавший с LD A,I, даёт ложный P/V=0; обработчик IM2 WC до вызова
; обработчиков плагинов увеличивает счётчик #6009 — его изменение между двумя
; чтениями выдаёт такой IRQ (так же — шлюз ядра, CORE32.ASM). Меняет B.
ReadIFF:
        LD A,(WC_FRAMES)
        LD B,A
        LD A,I
        JP PE,.on
        LD A,(WC_FRAMES)
        CP B
        JR NZ,.on
        XOR A
        RET
.on:    LD A,1
        RET

; F10: редактор. Выход A=3 — wc.mnu записан: панели перечитать (у файла
; новые кластер, размер и дата), иначе A=0.
EditEntry:
        PUSH IX
        CALL ReadIFF
        PUSH AF
        LD HL,State
        LD DE,State+1
        LD BC,StateEnd-State-1
        LD (HL),0
        LDIR
        POP AF
        LD (SavedIFF),A
        LD A,DATA_PAGE                  ; страница данных в #C000; её
        EX AF,AF'                       ; физический номер — из тени окна
        LD A,API_PAGE
        CALL WLD
        LD A,(WC_PG3)
        LD (Page1),A
        CALL Load
        CALL Editor
        LD A,API_RELEASE                ; клавиша выхода не должна достаться WC
        CALL WLD
        LD A,#FE                        ; WC — с его страницей в #C000
        EX AF,AF'
        LD A,API_PAGE
        CALL WLD
        POP IX
        LD A,(Saved)
        OR A
        JR Z,.out
        LD A,3
.out:   LD B,A
        LD A,(SavedIFF)
        OR A
        LD A,B
        DI                              ; окно ждало кадр с EI: прерывания —
        RET Z                           ; как были на входе
        EI
        RET

        INCLUDE "store.inc"
        INCLUDE "editor.inc"
        INCLUDE "f2menu.inc"
        INCLUDE "state.inc"
CodeEnd:
        ASSERT CodeEnd <= LOBU
; Вторая часть кода — за буферами F2 и редактора (consts.inc: PART2); в
; файле промежуток — нули, грузится одним блоком с первой частью.
        DS PART2-$,0
        INCLUDE "picker.inc"
        INCLUDE "caption.inc"
Code2End:
        ASSERT Code2End <= #C000
        ENT
        DS ((Code2End-CodeStart+511)/512)*512-(Code2End-CodeStart),0
FileEnd:
        SAVEBIN "build/MENU.WMF",FileStart,FileEnd-FileStart

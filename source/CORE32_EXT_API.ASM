; Codex - 2026-07-17 - begin
; Общие номера шлюза страницы расширения WildDOS. Файл включается как в
; конечный runtime, так и в символический проход основной сборки.
ID_STREAM_WITH_HANDLER        EQU 0
ID_READ_SECTORS               EQU 1
ID_STREAM_IO_ERROR            EQU 2
ID_INIT_FREE_SCAN             EQU 3
ID_SCAN_FREE_SECTOR           EQU 4
ID_NEXT_FREE_FAT_SECTOR       EQU 5
ID_FAT_SECTOR_IN_RANGE        EQU 6
ID_POSITION_FAT_READ          EQU 7
ID_CLASSIFY_FAT_LINK          EQU 8
ID_FAT_LINK_ERROR             EQU 9
ID_SAVE_FAT_SECTOR            EQU 10
ID_REFINE_NAME_CLASSIFICATION EQU 11
ID_IS_EOC_BEFORE_HL           EQU 12
ID_RESET_DIR_HISTORY          EQU 13
ID_SAVE_PREVIOUS_DIR_LBA      EQU 14
ID_PRESERVE_OLDER_DIR_SECTOR  EQU 15
ID_BEGIN_LFN_COMPARE          EQU 16
ID_COMPARE_LFN_CHAR           EQU 17
ID_DELETE_ENTRY_WITH_LFN      EQU 18
ID_ALLOCATE_FILE              EQU 19
ID_RFRH_SAFE                  EQU 20
ID_RECORD_FAT_LINK_ERROR      EQU 21
ID_LOAD_FAT_CONFIG            EQU 22
ID_VALIDATE_NAME              EQU 23
ID_MAP_OLDER_LFN_POINTER      EQU 24
ID_UNPACK_DRIVER              EQU 25

; Экспериментальный source/DSDZC.ASM исторически использует номера 26..35.
; Диагностическая сборка сохраняет эту ABI и прежние номера следующих строк.
; В боевой сборке эти десять шлюзов отсутствуют, а рабочие строки сдвинуты вниз.
        IFDEF WDOS_EXPERIMENTAL_ZC_RUNTIME
ID_ZC_WAIT_READY              EQU 26
ID_ZC_WAIT_TOKEN              EQU 27
ID_ZC_WAIT_BUSY               EQU 28
ID_ZC_DATA_RESPONSE           EQU 29
ID_ZC_DMA_WAIT                EQU 30
ID_ZC_START_READ              EQU 31
ID_ZC_READ_BLOCK              EQU 32
ID_ZC_WRITE_READY             EQU 33
ID_ZC_START_WRITE             EQU 34
ID_ZC_CHECK_TOKEN             EQU 35
ID_ZERO_CLUSTER_TAIL          EQU 36
ID_COPY_ENTRY_AND_CAPTURE     EQU 37
ID_APPEND_BYTES               EQU 38
ID_COPY_TO_ENTRY              EQU 39
ID_FILEX_CONTEXT_BRIDGE       EQU 40
ID_LOAD_FREE_HINT             EQU 41
ID_NOTE_FREED_CHAIN           EQU 42
ID_SAVE_NEXT_FREE_HINT        EQU 43
ID_GET_DATA_CLUSTER_LIMIT     EQU 44
ID_STREAM_NEXT_CLUSTER        EQU 45
ID_STATUS_TAIL                EQU 46
; Claude - 2026-09-25 - begin
ID_CLOCK_NOW                  EQU 47
ID_CREATE_ENTRY               EQU 48
ID_RENAME                     EQU 49
ID_MKDIR                      EQU 50
ID_DIR_ALIVE                  EQU 51
ID_ENTRY_LANDED               EQU 52
; Claude - 2026-09-25 - end
; Claude - 2026-09-26 - begin
ID_CHECK_STAMP                EQU 53
ID_PLAIN_ALIAS                EQU 54
; Claude - 2026-09-26 - end
; Claude - 2026-09-27 - begin
ID_TREE_CHILD                 EQU 55
ID_STREAM_LINK                EQU 56
ID_DIR_LIST_OPEN              EQU 57
ID_DIR_STREAM_OPEN            EQU 58
ID_FILE_CHAIN                 EQU 59
ID_DIR_GROW                   EQU 60
ID_CLASSIFY_DATA              EQU 61
ID_INSTALL_TAIL               EQU 62
ID_ALIAS_RESET                EQU 63
ID_ALIAS_ADD                  EQU 64
ID_ALIAS_SCAN                 EQU 65
ID_FILE_START_CHECK           EQU 66
ID_DIR_NEXT_MARKER            EQU 67           ; Claude - 2026-12-05
ID_COUNT                      EQU 68
; Claude - 2026-09-27 - end
        ELSE
ID_ZERO_CLUSTER_TAIL          EQU 26
ID_COPY_ENTRY_AND_CAPTURE     EQU 27
ID_APPEND_BYTES               EQU 28
ID_COPY_TO_ENTRY              EQU 29
ID_FILEX_CONTEXT_BRIDGE       EQU 30
ID_LOAD_FREE_HINT             EQU 31
ID_NOTE_FREED_CHAIN           EQU 32
ID_SAVE_NEXT_FREE_HINT        EQU 33
ID_GET_DATA_CLUSTER_LIMIT     EQU 34
ID_STREAM_NEXT_CLUSTER        EQU 35
ID_STATUS_TAIL                EQU 36
; Claude - 2026-09-25 - begin
; Текущие время и дата FAT из часов CMOS с проверкой (та же CLOCK_NOW, что у
; CREATE_ENTRY): HL — время, DE — дата. Нужна FILEX, чтобы ставить время
; изменения при записи и усечении.
ID_CLOCK_NOW                  EQU 37
; Перенос шаблона в ENTRY со временем новой записи — для MKFILE/MKDIR самого
; WC (API 72/73). GENTRY (#4033, ID_COPY_TO_ENTRY) остаётся простым переносом.
ID_CREATE_ENTRY               EQU 38
; RENAME ядра (#4D13) с откатом: прежнюю запись не удалось удалить — удаляется
; только что созданная, чтобы две записи не делили одну цепочку (не удался и
; откат — A=#FF, обе могут остаться); после отказа носителя в SVHDFL новая
; запись ищется (ENTRY_LANDED).
ID_RENAME                     EQU 39
; MKDIR ядра (#403C): тело каталога пишется до записи в родителе, при отказе
; цепочка освобождается (DELCHA; при отказе записи FAT могут остаться
; потерянные кластеры) — каталог с мусором свободного кластера не появляется; отказ
; носителя при записи в родителе разбирается поиском (ENTRY_LANDED).
ID_MKDIR                      EQU 40
; Каталог соседней панели жив ли (DEL_REFRESH/OTHER_REFRESH): кластер занят в
; FAT, начинается записями «.» (на себя) и «..» (два байта имени и бит
; каталога), а родитель из «..» ссылается на него записью каталога — не ушёл
; ли кластер под файл после удаления. Сам родитель (FAT, путь от корня) не
; проверяется: это не проверка целостности тома.
ID_DIR_ALIVE                  EQU 41
; После отказа носителя в SVHDFL: легла ли новая запись — поиск NXTBU (MKFILE
; ядра #4039 через MKFILE_FAIL; в расширении так же RENAME и MKDIR).
ID_ENTRY_LANDED               EQU 42
; Claude - 2026-09-25 - end
; Claude - 2026-09-26 - begin
; Штамп FAT с носителя — для программы (API 58 ядра, FILEX GET/SET_METADATA):
; HL — время, DE — дата. Штампа нет в календаре (месяц, день месяца, часы > 23,
; минуты или секунды > 59) — CF=1, HL=0, DE — 2026-01-01; иначе CF=0, HL и DE
; прежние.
ID_CHECK_STAMP                EQU 43
; Короткое имя без «~n» для имени 8.3, которому длинное нужно лишь ради
; заглавных букв (вход LONG в ENTREZ): Z — взято, NZ — «~n», CF — ошибка чтения.
ID_PLAIN_ALIAS                EQU 44
; Claude - 2026-09-26 - end
; Claude - 2026-09-27 - begin
; Можно ли обходу дерева F5/F8 войти в каталог DE:HL (кластер записи из
; текущего каталога): Z — первый сектор начинается «.» на него и «..» на
; текущий каталог; NZ — запись испорчена или не читается.
ID_TREE_CHILD                 EQU 45
; Переход потока по записи FAT (HL — запись в SECBU): ноль — порча ссылки, иначе
; GIPAG (попадание кэша STREAM_NEXT_CACHED; промах — STREAM_NEXT_CLUSTER).
ID_STREAM_LINK                EQU 46
; NXTINI: проверить цепочку каталога LSTCAT, затем GIPAG; испорчена — CF=1.
ID_DIR_LIST_OPEN              EQU 47
; FNDSN и SVHDFL: проверить цепочку каталога LSTCAT, затем поток на его начало
; (CUHL/CUDE, TOS); испорчена — CF=1.
ID_DIR_STREAM_OPEN            EQU 48
; F5 файла: цепочка файла (A=0; HL → первый кластер, DE → размер, по 4 байта)
; цела на всю длину данных: Z — да, NZ — нет; CF=1, A=1 — проверена очередная
; порция (до 1024 кластеров), продолжить вызовом с A≠0 (между порциями — кадр
; IM2).
ID_FILE_CHAIN                 EQU 49
; SVHDFL (FIIL): места нет — читать дальше (Z), продлить каталог не дальше
; 4096 секторов (NZ, CF=0, кластер — как у SRHFCL) или отказ (NZ, CF=1, A=16
; — полон или нет места, #FF — отказ чтения FAT).
ID_DIR_GROW                   EQU 50
; DLSG ядра (освобождение цепочки): ссылка — как ID_CLASSIFY_FAT_LINK с
; границей тома, и кластер цепочки корня тоже недопустим (таблицу кластеров
; корня DLSG строит в начале, ID_NOTE_FREED_CHAIN).
ID_CLASSIFY_DATA              EQU 51
; Только установщик boot.$C, сразу после распаковки обеих частей расширения:
; упакованные драйверы ядра — в страницу #E8, резидентный блок — на их место.
ID_INSTALL_TAIL               EQU 52
; F8 до удаления (WCINI.DL_ALIAS): пустая таблица кластеров отмеченных. A=0 —
; начало проверки; A≠0 — сброс между заходами (хвост каталога продолжится).
ID_ALIAS_RESET                EQU 53
; Отмеченный объект: DE:HL — первый кластер, A — признак панели (0 — каталог:
; и весь хвост цепочки). CF=1 — таблица полна (сначала ID_ALIAS_SCAN и
; ID_ALIAS_RESET с A≠0, потом этот же объект снова: хвост продолжится); иначе
; Z — внесён, NZ — отказ чтения FAT.
ID_ALIAS_ADD                  EQU 54
; Записи текущего каталога на носителе против таблицы: A=0 — начало, CF=1 и
; A=1 — пройдена порция, звать снова с A≠0; Z — ни одна неотмеченная запись не
; стоит на кластере отмеченного; NZ — стоит, или каталог не читается.
ID_ALIAS_SCAN                 EQU 55
; Claude - 2026-10-10 - begin
; Выбор файла (GIPAG_FILE резидента: GFILE): HL → первый кластер
; (не ноль). CF=1 — он из цепочки корня или корень не прочитался
; (ABT=#FE, EOC=#FF); CF=0 — нет.
ID_FILE_START_CHECK           EQU 56
; Claude - 2026-10-10 - end
; Claude - 2026-12-05 - begin
; DIR_END ядра (SVHDFL): записи легли до последнего слота сектора LOBU, сектор
; ещё не записан, цепочка каталога не кончилась (EOC=0). Маркер конца — в
; первый слот следующего сектора: сначала его чтение (LOBU2) и запись нуля,
; сектор с записью ядро пишет последним. Z, DE:HL — номер сектора с записью;
; NZ, A=#FF — отказ чтения или записи, сектор с записью не писался.
ID_DIR_NEXT_MARKER            EQU 57
; Claude - 2026-12-05 - end
ID_COUNT                      EQU 58
; Claude - 2026-09-27 - end
        ENDIF
; Claude - 2026-09-27 - begin
; Резидентный блок расширения живёт в странице ядра #05 на месте упакованных
; драйверов DR1..DR4 (#5176..#5AA9); драйверы установщик переносит в #E8.
RESIDENT_BASE                 EQU #5176
; Claude - 2026-10-10 - begin
; Оверлей FILEX (CORE32_EXT.ASM, OVERLAY_START): 0 — не поставлен (FILEX нет
; или он старый), 1 — поставлен, 2 — FILEX не от этой сборки (штамп). Пишет
; установщик FILEX.WMF; FILEX_REQUIRED (AX_RUN, до автозапуска плагинов)
; при значении ≠1 выводит сообщение и останавливает машину.
OVERLAY_STATE                 EQU RESIDENT_BASE
FILEX_REQUIRED                EQU RESIDENT_BASE+1
; Claude - 2026-11-17 - begin
; Драйверы IDE Nemo и SMUC с адресацией CHS (build.ps1, ключ IDE_CHS) едут
; HR-потоками в FILEX.WMF. Каталог — в его странице сразу за установщиком
; (#C009 окна FILEX): байт-метка и два слова — смещения потоков от начала
; страницы. UNPACK_DRIVER (CORE32_EXT) при OVERLAY_STATE=1 распаковывает
; Nemo и SMUC оттуда (docs/03, 8.1).
FILEX_CHS_DIR_OFFSET          EQU #0009
FILEX_CHS_MAGIC               EQU #C5
FILEX_CHS_NEMO                EQU 1            ; смещение слова в каталоге
FILEX_CHS_SMUC                EQU 3
; Claude - 2026-11-17 - end
; Claude - 2026-12-08 - begin
; Третье слово каталога — SD-ZC со сверкой служебного сектора перед обратной
; записью (source/DSDZC_GUARD.ASM): оба слота SD-ZC распаковывают DR2. Его
; служебную страницу (WC_PHYS_SDGUARD_PAGE) ставит установщик FILEX: образ
; кладётся с #C000 окна, затем зовётся инициализация SDZC_GUARD_INIT.
FILEX_CHS_SDZC                EQU 5
SDZC_GUARD_MAGIC              EQU #5D          ; первый байт страницы
SDZC_GUARD_INIT               EQU #C003        ; ZG_INIT, страница в окне #C000
; Признак «запись отклонена сверкой CRC»: вариант ставит 1 вместе с ABT=1.
; Окно ошибки WC (WCFX.ERR0 -> ERR_TEXT в WCVLS) снимает его и вместо
; «UNKNOWN ERROR!!» пишет причину (TERCRC). Последний байт первого
; резидентного блока: страница #05 всегда в окне #4000.
SDZC_REFUSED                  EQU #52FF
; Claude - 2026-12-08 - end
; Второй резидентный блок: страница #05 от #56C0 до DEHR (#5AAA), за кодом
; WMF #11 (#5300..#567F, запас до #56BF на его рост; с 2026-10-11 блок начат
; на 64 байта раньше — под проверку вынутой карты).
RESIDENT2_BASE                EQU #56C6        ; с 2026-10-11 (MENU_FIT в коде WMF)
; Перевод знаков имени CP866 <-> UTF-16 с полной таблицей #B0..#DF, #F2..#FF
; (входы ядра ORU, UCS, UCH ведут сюда). Прежде псевдографика и №, Є, Ї, Ў, °
; не переводились: длинное имя писалось с «ё» вместо знака, а на диске такие
; имена не находились и не показывались (драйвер FAT32 R10-2, Codex R1).
OEM_UCS_RESIDENT              EQU RESIDENT2_BASE
UCS_RESIDENT                  EQU RESIDENT2_BASE+3
UCH_RESIDENT                  EQU RESIDENT2_BASE+6
; LOAD256 ядра: буфер проверяется до обмена (см. LOAD256_CODE).
LOAD256_RESIDENT              EQU RESIDENT2_BASE+9
; Claude - 2026-10-10 - end
; Claude - 2026-10-11 - begin
; Главный цикл WC (MAIN, вместо CALL CURSOR): загрузочную карту SD-ZC вынимали
; и вставили обратно — перемонтировать её панели (см. MEDIA_IDLE_CODE).
MEDIA_IDLE                    EQU RESIDENT2_BASE+12
; Загрузчик SPG (WCVW): блок не прочитан — красное окно и останов, программа
; не запускается (см. SPG_FAIL_CODE).
SPG_FAIL                      EQU RESIDENT2_BASE+15
; Claude - 2026-10-11 - end
; Claude - 2026-10-01 - begin
; Входы резидентного кода для ядра, по три байта: подмена обработчика потока
; LOAD256/LOADNON, проверка ссылки FAT (GIPAG, GIPP), переход потока по записи
; FAT из кэша (STREAM_NEXT_CACHED).
STREAM_RESIDENT               EQU RESIDENT_BASE+4
CLASSIFY_RESIDENT             EQU RESIDENT_BASE+7
; Claude - 2026-10-10: выбор файла для GFILE (MD20, L6011_228) вместо GIPAG —
; кластер 0 у файла — пустой файл, а не корень; кластер корня — ошибка.
GIPAG_FILE                    EQU RESIDENT_BASE+10
STREAM_LINK_RESIDENT          EQU RESIDENT_BASE+13
; Claude - 2026-10-01 - end
; Claude - 2026-09-27 - end
; Codex - 2026-07-17 - end

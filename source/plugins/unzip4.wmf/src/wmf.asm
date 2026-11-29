; Заголовок WMF плагина UNZIP4.WMF (формат — docs/02-plugins-and-public-api.md, раздел 3).
; Две страницы: 0 — код и буферы (#8000), 1 — обмен с ESP (#C000). Модули ESP
; (UNZIP4.ELF, UNRAR4.ELF) — не здесь, а файлами в /WC/ESP/ (esp_module.asm).
        DEVICE ZXSPECTRUM128
        ORG 0

WmfStart:
        DS 16,0
        DB "WildCommanderMDL"
        DB #10                         ; формат заголовка плагина
        DB 0
        DB 2                           ; страниц: 0 — код, 1 — обмен с ESP и ELF
        DB 0                           ; относительная страница 0 по адресу #8000

        DB 0,CodeBlocks                ; страница 0: исполняемый образ
        DB 1,Page1Blocks               ; страница 1: обмен с ESP
        DB 0,0
        DB 0,0
        DB 0,0
        DB 0,0

        DS 15,0
        DB 1                           ; запуск по расширению: только Enter, без F3

        DB "ZIP"                       ; A'=0
        DB "RAR"                       ; A'=1 (плагин узнаёт формат по имени)
        DS 30*3,0

        DB 0
        DD #FFFFFFFF                   ; полный диапазон размеров файлов FAT32
        DB "ZIP/RAR unpacker ESP32"
        DS 32-22," "
        DB #00                         ; запуск только по расширению
        DS 6,0
        DS 24,0
        DS 32,0
        DS 252,0                       ; параметры INI не используются

        ASSERT $-WmfStart == 512

CodeStart:
        INCBIN "../build/code.bin"
CodeEnd:
CodeBlocks EQU (CodeEnd-CodeStart+511)/512
        ASSERT CodeEnd-CodeStart <= #4000
        DS CodeBlocks*512-(CodeEnd-CodeStart),0
Page1Start:
        INCBIN "../build/page1.bin"
Page1End:
Page1Blocks EQU (Page1End-Page1Start+511)/512
        ASSERT Page1End-Page1Start <= #4000
        DS Page1Blocks*512-(Page1End-Page1Start),0
WmfEnd:

        SAVEBIN "build/UNZIP4.WMF",WmfStart,WmfEnd-WmfStart

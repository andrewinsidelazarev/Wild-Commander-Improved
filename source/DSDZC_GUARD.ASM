; Claude - 2026-12-08
; Вариант драйвера SD-ZC со сверкой служебного сектора перед обратной записью.
;
; Образ — распакованный штатный DOSpSDZC35.CPD (build.ps1 сверяет хэш
; упакованного блока и кладёт распаковку в Build/driver-runtime/DSDZC_STOCK.bin)
; с тремя правками входов по 4 байта и кодом за образом (SDZC_GUARD.INC). Всё
; остальное — байт в байт штатное: это проверяет tools/check_sdzc_guard.py.
; Вариант едет HR-потоком в FILEX.WMF; DOS_SWP после установки FILEX
; распаковывает SD-ZC оттуда (CORE32_EXT.ASM, IDE_CHS_UNPACK), до неё —
; штатный блок из boot.$C.
; Второй выход — образ служебной страницы (SDZC_GUARD_PAGE.INC): установщик
; FILEX кладёт его в физическую страницу WC_PHYS_SDGUARD_PAGE и зовёт ZG_INIT.
; Сборка — из корня проекта (пути SAVEBIN — от него).

        DEVICE NOSLOT64K

        INCLUDE "PHYSICAL_MEMORY_MAP.ASM"
        INCLUDE "CORE32_EXT_API.ASM"
ZG_PAGE                 EQU WC_PHYS_SDGUARD_PAGE

DSDZC_BASE              EQU #3800
DSDZC_STOCK_LENGTH      EQU 1164

        ORG DSDZC_BASE
        INCBIN "../Build/driver-runtime/DSDZC_STOCK.bin"
        ASSERT $ == DSDZC_BASE+DSDZC_STOCK_LENGTH, изменился штатный образ SD-ZC

        INCLUDE "SDZC_GUARD.INC"
        ASSERT ZCC_BASE == DSDZC_BASE+DSDZC_STOCK_LENGTH, код сверки не вплотную к образу
DSDZC_GUARD_END         EQU ZCC_END

        ORG ZCC_PATCH_READ
        JP ZCC_RDDSE
        NOP
        ORG ZCC_PATCH_SECTOR
        CALL ZCC_SECTOR
        NOP
        ORG ZCC_PATCH_WRITE
        JP ZCC_SDDSE
        NOP

        INCLUDE "SDZC_GUARD_PAGE.INC"

        ; установщик FILEX знает страницу по константам CORE32_EXT_API.ASM
        ASSERT ZG_BASE == #C000, служебная страница SD-ZC не с начала окна #C000
        ASSERT ZG_MAGIC == SDZC_GUARD_MAGIC, метка страницы SD-ZC разошлась с API
        ASSERT ZG_INIT == SDZC_GUARD_INIT, вход ZG_INIT разошёлся с API

        SAVEBIN "Build/driver-runtime/DSDZC_GUARD.bin",DSDZC_BASE,DSDZC_GUARD_END-DSDZC_BASE
        SAVEBIN "Build/driver-runtime/SDZC_GUARD_PAGE.bin",ZG_BASE,ZG_IMAGE_END-ZG_BASE

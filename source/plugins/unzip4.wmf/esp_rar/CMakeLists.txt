# UNRAR4.ELF — приложение ESP32-S3 платы VDAC4 для плагина UNZIP4.WMF (распаковка RAR, ядро UnRAR).
# Собирается ESP-IDF как модуль загрузчика ELF прошивки VDAC4: tools/build_esp.ps1.
cmake_minimum_required(VERSION 3.16)
set(VDAC_ROOT "E:/zx/Tang Nano 20k VDAC" CACHE PATH "VDAC4 SDK root")
set(ZM_ROOT "${VDAC_ROOT}/VDAC4/ESP32 S3 Zero N8R8/Firmware")
set(EXTRA_COMPONENT_DIRS "${ZM_ROOT}/components/elf_loader" "${ZM_ROOT}/components/cmake_utilities")
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(unrar4)
include(elf_loader)
project_elf(unrar4)

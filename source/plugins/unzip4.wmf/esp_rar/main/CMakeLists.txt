idf_component_register(SRCS "unrar4.cpp" "../third_party/unrar/unpack.cpp" "../third_party/unrar/rarvm.cpp"
                            "../third_party/unrar/getbits.cpp" "../third_party/unrar/blake2s.cpp"
    PRIV_INCLUDE_DIRS "unrar_shim" "../third_party/unrar" "${ZM_ROOT}/modules/sdk/include")
# -fno-ivopts: без него компилятор может сохранить в коде «адрес минус смещение», а загрузчик ELF
# прошивки переведёт такое число по чужой секции (так падал AMIGA.ELF 0.8, см. VDAC4).
# Без исключений и RTTI (загрузчик их не поддерживает), без защиты статических переменных потоками
# (ей нужны функции libstdc++), -O2 — распаковке важна скорость, а не размер ELF (он лежит на карте).
target_compile_options(${COMPONENT_LIB} PRIVATE -O2 -fno-ivopts
    $<$<COMPILE_LANGUAGE:CXX>:-fno-exceptions -fno-rtti -fno-threadsafe-statics>)
# Ядро UnRAR — чужой код: его предупреждения не наши (-w), свой файл — со всеми проверками.
set_source_files_properties("../third_party/unrar/unpack.cpp" "../third_party/unrar/rarvm.cpp"
    "../third_party/unrar/getbits.cpp" "../third_party/unrar/blake2s.cpp" PROPERTIES COMPILE_OPTIONS "-w")
set_source_files_properties("unrar4.cpp" PROPERTIES COMPILE_OPTIONS "-Wall;-Wextra;-Wframe-larger-than=3072")
target_compile_definitions(${COMPONENT_LIB} PRIVATE NDEBUG)

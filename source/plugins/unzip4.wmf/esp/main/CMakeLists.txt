idf_component_register(SRCS "app.c"
    PRIV_INCLUDE_DIRS "../third_party/miniz" "${ZM_ROOT}/modules/sdk/include")
# -fno-ivopts: без него компилятор может сохранить в коде «адрес минус смещение», а загрузчик ELF
# прошивки переведёт такое число по чужой секции (так падал AMIGA.ELF 0.8, см. VDAC4).
target_compile_options(${COMPONENT_LIB} PRIVATE -O2 -Wall -Wextra -fno-ivopts -Wframe-larger-than=2048)
# NDEBUG: assert из miniz звал бы __assert_func, а её прошивка модулям не даёт (модуль не
# загрузился бы). На стенде ПК (tests/esp_host.c) assert остаётся.
target_compile_definitions(${COMPONENT_LIB} PRIVATE NDEBUG)

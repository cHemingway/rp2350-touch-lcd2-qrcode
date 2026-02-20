# Standalone benchmark executable — no LCD, camera, or UVC needed.
# Embeds captures/grab_qr.bmp and profiles quirc phases with DWT CYCCNT.

# ---- Generate xxd-style C header from the test BMP --------------------
set(BMP_INPUT  ${CMAKE_SOURCE_DIR}/captures/grab_qr.bmp)
set(BMP_HEADER ${CMAKE_CURRENT_BINARY_DIR}/grab_qr_bmp.h)

find_package(Python3 COMPONENTS Interpreter QUIET)
if(NOT Python3_FOUND)
    find_program(Python3_EXECUTABLE NAMES python3 python)
endif()

add_custom_command(
    OUTPUT  ${BMP_HEADER}
    COMMAND ${Python3_EXECUTABLE}
            ${CMAKE_CURRENT_SOURCE_DIR}/gen_bmp_header.py
            ${BMP_INPUT} ${BMP_HEADER} grab_qr_bmp
    DEPENDS ${BMP_INPUT}
            ${CMAKE_CURRENT_SOURCE_DIR}/gen_bmp_header.py
    COMMENT "Generating grab_qr_bmp.h for benchmark"
)

# ---- quirc sources (same set used by main target) ---------------------
aux_source_directory(${CMAKE_SOURCE_DIR}/ext/quirc/lib QUIRC_BENCH_SRCS)

# ---- Benchmark executable ---------------------------------------------
add_executable(bench_quirc
    bench_quirc_hw.c
    ${QUIRC_BENCH_SRCS}
    ${BMP_HEADER}          # ensures the custom command runs
)

target_include_directories(bench_quirc PRIVATE
    ${CMAKE_SOURCE_DIR}/ext/quirc/lib
    ${CMAKE_CURRENT_BINARY_DIR}   # generated header
)

# Use proper optimisation even in Debug builds, and hardware single-precision
# float for the Otsu computation (the M33 FPV5-SP has no hardware double).
target_compile_options(bench_quirc PRIVATE -O2)
target_compile_definitions(bench_quirc PRIVATE
    QUIRC_FLOAT_TYPE=float
    QUIRC_USE_TGMATH=1
    BENCH_QUIRC_INTERNALS
)

target_link_libraries(bench_quirc
    pico_stdlib
    hardware_clocks
)

# USB serial for printf, no UART
pico_enable_stdio_usb(bench_quirc 1)
pico_enable_stdio_uart(bench_quirc 0)

pico_add_extra_outputs(bench_quirc)

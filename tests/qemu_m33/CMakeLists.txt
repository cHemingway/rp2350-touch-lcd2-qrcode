# ---------------------------------------------------------------
# QEMU Cortex-M33 quirc decode test — CMake build
#
# ARM build (cross-compiled):
#   cmake -B build/arm -S . -DCMAKE_TOOLCHAIN_FILE=toolchain-arm-m33.cmake
#   cmake --build build/arm
#
# Native build:
#   cmake -B build/native -S .
#   cmake --build build/native
# ---------------------------------------------------------------

cmake_minimum_required(VERSION 3.20)

# project() triggers toolchain loading and sets CMAKE_CROSSCOMPILING.
# Only declare C here; ASM is conditionally enabled below.
project(qemu_m33_test LANGUAGES C)

set(QUIRC_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../../ext/quirc/lib")
set(RGB565_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../..")
set(BENCH_DIR  "${CMAKE_CURRENT_SOURCE_DIR}/../../bench")

set(QUIRC_SRCS
    "${QUIRC_DIR}/quirc.c"
    "${QUIRC_DIR}/identify.c"
    "${QUIRC_DIR}/decode.c"
    "${QUIRC_DIR}/version_db.c"
)

# ---------------------------------------------------------------
# ARM bare-metal target (built when the toolchain file is given)
# ---------------------------------------------------------------
if(CMAKE_CROSSCOMPILING)
    enable_language(ASM)

    # Common settings for all ARM bare-metal test targets
    set(_ARM_COMPILE_OPTS -O2 -g -Wall -DNDEBUG -fdata-sections -ffunction-sections)
    set(_ARM_LINK_OPTS
        -T "${CMAKE_CURRENT_SOURCE_DIR}/cortex-m33.ld"
        -Wl,--gc-sections
    )
    set(_ARM_BOOT "${CMAKE_CURRENT_SOURCE_DIR}/boot.s")

    # --- quirc decode test ---
    add_executable(test_quirc ${_ARM_BOOT}
        "${CMAKE_CURRENT_SOURCE_DIR}/test_quirc.c"
        ${QUIRC_SRCS}
    )
    target_include_directories(test_quirc PRIVATE "${QUIRC_DIR}" "${CMAKE_CURRENT_SOURCE_DIR}")
    target_link_libraries(test_quirc PRIVATE m)

    # --- RGB565-to-gray conversion test ---
    add_executable(test_rgb565_gray ${_ARM_BOOT}
        "${CMAKE_CURRENT_SOURCE_DIR}/test_rgb565_gray.c"
        "${RGB565_DIR}/rgb565_to_gray.c"
    )
    target_include_directories(test_rgb565_gray PRIVATE
        "${RGB565_DIR}" "${BENCH_DIR}" "${CMAKE_CURRENT_SOURCE_DIR}")

    # Apply common compile/link options and .elf suffix to all ARM targets
    foreach(_tgt test_quirc test_rgb565_gray)
        target_compile_options(${_tgt} PRIVATE ${_ARM_COMPILE_OPTS})
        target_link_options(${_tgt}    PRIVATE ${_ARM_LINK_OPTS})
        set_target_properties(${_tgt}  PROPERTIES SUFFIX ".elf")
    endforeach()

# ---------------------------------------------------------------
# Native host target
# ---------------------------------------------------------------
else()
    set(_NATIVE_COMPILE_OPTS -O2 -g -Wall -DNATIVE_BUILD)

    # --- quirc decode test ---
    add_executable(test_quirc_native
        "${CMAKE_CURRENT_SOURCE_DIR}/test_quirc.c"
        ${QUIRC_SRCS}
    )
    target_include_directories(test_quirc_native PRIVATE "${QUIRC_DIR}" "${CMAKE_CURRENT_SOURCE_DIR}")
    target_link_libraries(test_quirc_native PRIVATE m)

    # --- RGB565-to-gray conversion test ---
    add_executable(test_rgb565_gray_native
        "${CMAKE_CURRENT_SOURCE_DIR}/test_rgb565_gray.c"
        "${RGB565_DIR}/rgb565_to_gray.c"
    )
    target_include_directories(test_rgb565_gray_native PRIVATE
        "${RGB565_DIR}" "${CMAKE_CURRENT_SOURCE_DIR}")

    # Apply common compile options to all native targets
    foreach(_tgt test_quirc_native test_rgb565_gray_native)
        target_compile_options(${_tgt} PRIVATE ${_NATIVE_COMPILE_OPTS})
    endforeach()
endif()

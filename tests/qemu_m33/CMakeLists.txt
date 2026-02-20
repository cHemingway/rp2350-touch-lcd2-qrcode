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

    add_executable(test_quirc
        "${CMAKE_CURRENT_SOURCE_DIR}/boot.s"
        "${CMAKE_CURRENT_SOURCE_DIR}/test_quirc.c"
        ${QUIRC_SRCS}
    )

    target_compile_options(test_quirc PRIVATE
        -O2 -g -Wall -DNDEBUG
        -fdata-sections -ffunction-sections
    )

    target_include_directories(test_quirc PRIVATE
        "${QUIRC_DIR}"
        "${CMAKE_CURRENT_SOURCE_DIR}"
    )

    target_link_options(test_quirc PRIVATE
        -T "${CMAKE_CURRENT_SOURCE_DIR}/cortex-m33.ld"
        -Wl,--gc-sections
        -Wl,-Map="${CMAKE_CURRENT_BINARY_DIR}/test_quirc.map"
    )

    target_link_libraries(test_quirc PRIVATE m)

    # Ensure the output is named test_quirc.elf
    set_target_properties(test_quirc PROPERTIES SUFFIX ".elf")

# ---------------------------------------------------------------
# Native host target
# ---------------------------------------------------------------
else()
    add_executable(test_quirc_native
        "${CMAKE_CURRENT_SOURCE_DIR}/test_quirc.c"
        ${QUIRC_SRCS}
    )

    target_compile_options(test_quirc_native PRIVATE
        -O2 -g -Wall -DNATIVE_BUILD
    )

    target_include_directories(test_quirc_native PRIVATE
        "${QUIRC_DIR}"
        "${CMAKE_CURRENT_SOURCE_DIR}"
    )

    target_link_libraries(test_quirc_native PRIVATE m)
endif()

# Cortex-M33 bare-metal toolchain for QEMU MPS2-AN505
#
# Usage:
#   cmake -B build/arm -S . -DCMAKE_TOOLCHAIN_FILE=toolchain-arm-m33.cmake
#   cmake --build build/arm

set(CMAKE_SYSTEM_NAME      Generic)
set(CMAKE_SYSTEM_PROCESSOR arm)

# Cross-compiler
set(CMAKE_C_COMPILER   arm-none-eabi-gcc)
set(CMAKE_ASM_COMPILER arm-none-eabi-gcc)

# CPU / FPU flags: Cortex-M33 with FPv5-SP FPU, hard-float ABI
set(_CPU_FLAGS "-mcpu=cortex-m33 -mthumb -mfloat-abi=hard -mfpu=fpv5-sp-d16")
set(CMAKE_C_FLAGS_INIT          "${_CPU_FLAGS}" CACHE STRING "" FORCE)
set(CMAKE_ASM_FLAGS_INIT        "${_CPU_FLAGS}" CACHE STRING "" FORCE)
set(CMAKE_EXE_LINKER_FLAGS_INIT "${_CPU_FLAGS} --specs=nano.specs -nostartfiles"
    CACHE STRING "" FORCE)

# Skip compiler smoke-test (bare-metal cross-compiler can't run on host)
set(CMAKE_C_COMPILER_WORKS   TRUE CACHE BOOL "" FORCE)
set(CMAKE_ASM_COMPILER_WORKS TRUE CACHE BOOL "" FORCE)

# Don't search host filesystem for libraries / headers
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)

# == DO NOT EDIT THE FOLLOWING LINES for the Raspberry Pi Pico VS Code Extension to work ==
if(WIN32)
    set(USERHOME $ENV{USERPROFILE})
else()
    set(USERHOME $ENV{HOME})
endif()
set(sdkVersion 2.0.0)
set(toolchainVersion 13_2_Rel1)
set(picotoolVersion 2.0.0)
set(picoVscode ${USERHOME}/.pico-sdk/cmake/pico-vscode.cmake)
if (EXISTS ${picoVscode})
    include(${picoVscode})
endif()
# ====================================================================================
# Generated Cmake Pico project file
cmake_minimum_required(VERSION 3.13)

set(CMAKE_C_STANDARD 11)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

set(PICO_BOARD pico2 CACHE STRING "Board type")

include(pico_sdk_import.cmake)
project(main)
pico_sdk_init()

# add compiled files subdirectory
add_subdirectory(lib/Config)
add_subdirectory(lib/LCD)
add_subdirectory(lib/Fonts)
add_subdirectory(lib/GUI)
add_subdirectory(lib/CAM)
aux_source_directory(./ext/quirc/lib DIR_quirc_SRCS)

# add header file directory
include_directories(./lib/Config)
include_directories(./lib/GUI)
include_directories(./lib/LCD)
include_directories(./lib/CAM)
include_directories(./ext/quirc/lib)

# generate executable file
add_executable(main 
main.c
${DIR_quirc_SRCS}
)

pico_generate_pio_header(main ${CMAKE_CURRENT_LIST_DIR}/lib/CAM/picampinos.pio OUTPUT_DIR ${CMAKE_CURRENT_LIST_DIR}/lib/CAM)

# --- OUTPUT_IMAGE: UVC camera mode vs normal CDC stdio ---
option(OUTPUT_IMAGE "Stream camera as USB Video Class device" OFF)

if(OUTPUT_IMAGE)
    # UVC mode: disable USB stdio, use UART for printf, add UVC sources
    pico_enable_stdio_usb(main 0)
    target_compile_definitions(main PRIVATE OUTPUT_IMAGE=1)
    target_sources(main PRIVATE
        ${CMAKE_CURRENT_SOURCE_DIR}/usb/usb_descriptors.c
    )
    # Our tusb_config.h must be found BEFORE the SDK's default
    target_include_directories(main BEFORE PRIVATE
        ${CMAKE_CURRENT_SOURCE_DIR}/usb
    )
    target_link_libraries(main tinyusb_device tinyusb_board)
else()
    # Normal mode: USB CDC for printf
    pico_enable_stdio_usb(main 1)
    target_compile_definitions(main PRIVATE OUTPUT_IMAGE=0)
endif()

pico_enable_stdio_uart(main 1)

# create map/bin/hex/uf2 file etc.
pico_add_extra_outputs(main)

target_link_libraries(main  
    LCD 
    GUI 
    Fonts 
    Config
    CAM
    pico_stdlib
    hardware_vreg 
    hardware_spi 
    hardware_i2c 
    hardware_pio
    hardware_dma
    hardware_adc
)

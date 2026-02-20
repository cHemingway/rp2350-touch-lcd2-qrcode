# RP2350 Touch LCD2 – Copilot Instructions

## Workspace Rules
- **Never write to `/tmp`** — Copilot cannot write to `/tmp` without prompting the user. Instead, create a `.tmp/` directory within the project folder and use that for any temporary files.

## Build & Flash
- Target board is [Waveshare RP2350-Touch-LCD-2](https://www.waveshare.com/wiki/RP2350-Touch-LCD-2) running Pico2 via Pico SDK 2.0 (see [CMakeLists.txt](CMakeLists.txt)).
- Preferred workflow: `cmake -B build -S . -DPICO_BOARD=pico2` followed by `ninja -C build`; VS Code task "Compile Project" wraps the same ninja command and "Run Project" loads the UF2 with picotool.
- Libraries under [lib](lib) are standalone CMake targets; touching their headers forces broader rebuilds, so confine app-specific logic to [main.c](main.c) when possible.
- **quirc float optimisation:** quirc is compiled with `QUIRC_FLOAT_TYPE=float` and `QUIRC_USE_TGMATH=1` so that Otsu's method and trig use hardware single-precision (the M33 FPV5-SP has no hardware double). This gives ~3× speedup; keep these defines in both the main [CMakeLists.txt](CMakeLists.txt) and [bench/CMakeLists.txt](bench/CMakeLists.txt).

## Runtime Architecture
- `main()` in [main.c](main.c) boots the Waveshare DEV layer, LCD, GUI paint buffer, camera stack, and `quirc` before looping on the global `buffer_ready` flag.
- Frames arrive via DMA into single RGB565 buffer `cam_ptr` in [lib/CAM/cam.c](lib/CAM/cam.c); `cam_handler()` (DMA IRQ) sets `buffer_ready` and immediately re-arms transfers, so consumers must finish before the next capture overwrites the buffer.
- Rendering goes through the RAM-backed `Paint` buffer and only hits the panel through `LCD_2IN_Display()`, so any overlay helpers should modify `Paint.Image` to stay consistent with the LCD refresh path.
- **DWT cycle-counter benchmarking:** the `DWT_BENCH(name, block)` macro in [main.c](main.c) uses the Cortex-M33 DWT CYCCNT register (via `dwt_init()` / `dwt_reset()` / `dwt_read()` from [bench/dwt.h](bench/dwt.h)) and assumes a 150 MHz core clock. It wraps `Paint_DrawImage`, `camera_to_quirc`, `quirc_extract`, and `quirc_decode` in the main loop. Keep added instrumentation lightweight to avoid overflowing USB logs.

## RGB565→Grayscale Conversion
- The conversion is in its own module: [rgb565_to_gray.c](rgb565_to_gray.c) / [rgb565_to_gray.h](rgb565_to_gray.h).
- On Cortex-M33 with `__ARM_FEATURE_DSP`, a SIMD path (SMLAD + REV16) processes two pixels per iteration. A scalar reference (`rgb565_to_gray_scalar()`) is always compiled alongside for testing.
- Fixed-point luminance weights fold the 5/6/5 → 8-bit expansion into the coefficients: `gray = (R5*2519 + G6*2433 + B5*960) >> 10`.
- `camera_to_quirc()` in [main.c](main.c) calls `rgb565_to_gray()` to fill the quirc grayscale buffer.

## Camera & Sensor Notes
- Camera pins are fixed in [lib/CAM/cam.h](lib/CAM/cam.h) (`PIN_PWM=11`, `CAM_BASE_PIN=0`, SCCB on GPIO22/23); adjust there if you reroute hardware.
- `config_cam_buffer()` configures DMA in 16-bit mode while allocating RGB565 words; respect the `msb_first` argument to `camera_to_quirc()` whenever you reinterpret the buffer.
- Sensor register programming lives in [lib/CAM/ov5640.c](lib/CAM/ov5640.c) and assumes a 37 MHz XCLK from `set_pwm_freq_kHz()`; changing the clock often requires editing those tables as well.
- The current capture pipeline uses a single DMA buffer (`cam_ptr`) in [lib/CAM/cam.c](lib/CAM/cam.c); use `print_memory_usage()` in [main.c](main.c) to gauge headroom before adding any extra buffers.

## QR Processing & Display
- `camera_to_quirc()` copies RGB565 pixels into the grayscale buffer returned by `quirc_begin()` (via `rgb565_to_gray()`) and must always end with `quirc_end()` before detection.
- After `quirc_count()`, the first code is outlined with dotted red lines in [main.c](main.c); overlays are drawn into the `Paint` buffer before the single `LCD_2IN_Display()` refresh.
- `Paint_SetMirroring()` is used to render the FPS label upright on the mirrored panel; apply the same mirroring if you add more text overlays.
- Mirrored payloads are retried with `quirc_flip()` when `QUIRC_ERROR_DATA_ECC` occurs; follow this pattern for any extra decode passes or filtering.
- Payload display truncates to 19 chars (`sprintf(buf, "%19s", data.payload)`), so update the UI string or font metrics in [lib/Fonts](lib/Fonts) if longer text is needed.

## USB Composite Device & Debugging
- The firmware always builds as a composite USB device exposing **CDC serial** (printf + picotool reset), a **vendor reset interface**, and a **UVC camera stream**. The board appears as "RP2350 Touch LCD Camera" and streams YUY2 240×320 over bulk USB. Capture with `ffmpeg -f avfoundation -i "UVC Control" -frames:v 1 -update 1 capture.bmp` (macOS) or any UVC-capable viewer.
- Because the composite device includes CDC + the SDK's vendor reset interface, `picotool load -fx` and `picotool reboot` work without pressing the BOOT button.
- The composite descriptors and TinyUSB config live in [usb/](usb/). `pico_enable_stdio_usb` is active alongside `tinyusb_device`; the SDK's `stdio_usb_descriptors.c` is automatically suppressed by the `LIB_TINYUSB_DEVICE` guard so our custom descriptors take precedence.
- `tud_init()` must be called **before** `DEV_Module_Init()` because `stdio_usb_init()` (called from `stdio_init_all()`) asserts `tud_inited()` when `LIB_TINYUSB_DEVICE` is defined. The main loop's `tud_task()` services both CDC and UVC.
- The RGB565→YUY2 conversion and frame submission happen in [main.c](main.c) via `rgb565_to_yuy2_inplace()` and `tud_video_n_frame_xfer()`.
- **CDC serial commands:** the CDC interface accepts commands terminated by `\n` or `\r`. Currently supported:
  - `GRAB` — captures the next grayscale frame (the `camera_to_quirc` output before quirc thresholds it) and sends it back as `IMG:<width>:<height>:<size>\n` followed by `<size>` raw 8-bit pixels. This is the same image the QR decoder sees. Use `uv run tests/test_uvc_capture.py -k grab` to test.
- GPIO28/29 are reserved for analyzer-friendly toggles via `debug_gpio_*()` in [main.c](main.c); avoid reusing them unless you also drop the debug hooks.

## Benchmarking
- [bench/](bench/) contains a standalone benchmark executable (`bench_quirc`) that profiles quirc phases on hardware using DWT cycle counters.
- It embeds [captures/grab_qr.bmp](captures/grab_qr.bmp) via a generated C header and runs without camera, LCD, or UVC — just USB serial output.
- Results show `test_grouping` as the 91% bottleneck (~52 M cycles); decode path is <1.2% of runtime.
- Build with `cmake --build build --target bench_quirc` and flash `build/bench/bench_quirc.uf2`.

## Testing
- Hardware-in-the-loop UVC tests live in [tests/](tests/); they require the device to be flashed and enumerated before running.
- **Shared test utilities** in [tests/build_helpers.py](tests/build_helpers.py) provide build, flash, tool-detection, and QEMU helpers used by all test files. Key exports: `build_firmware()`, `flash_firmware()`, `wait_for_enumeration()`, `build_and_flash()`, `qemu_cmake_build()`, `run_qemu_elf()`, `run_native_test()`, `has_tool()`, `has_cmake()`, `has_picotool()`.
- **UVC test suite (Python 3.10+, unittest):** `uv run tests/test_uvc_capture.py` — dependencies (`pyserial`) are declared inline via PEP 723 and installed automatically by `uv run`. Tests auto-build and flash firmware via `build_helpers` when cmake/picotool are available. Fourteen tests across eight `TestCase` classes:
  - `TestUSBEnumeration.test_usb_enumeration` — verifies VID/PID, product string, and manufacturer via `system_profiler` (macOS) or sysfs (Linux).
  - `TestUSBEnumeration.test_usb_interfaces` — (Linux only) checks the device exposes exactly 5 USB interfaces.
  - `TestCDCSerial.test_cdc_serial` — opens the CDC serial port and reads firmware log output (uses `multiprocessing` for timeout safety on macOS).
  - `TestSingleCapture.test_single_capture` — one capture + BMP header validation.
  - `TestReconnect.test_reconnect` — N sequential captures (with `subTest`) checking reconnection reliability.
  - `TestRapidReconnect.test_rapid_reconnect` — 5 back-to-back captures with no inter-run delay.
  - `TestFrameNotCorrupt.test_frame_not_corrupt` — verifies the captured frame isn't solid-colour garbage.
  - `TestGrayCapture.test_gray_capture` — captures via the Y800 (8-bit grayscale) UVC format and validates the BMP.
  - `TestGrayCapture.test_gray_is_grayscale` — verifies every pixel truly has R == G == B (not colour data repackaged).
  - `TestGrayCapture.test_gray_not_corrupt` — ensures the grayscale frame has real content.
  - `TestGrayCapture.test_gray_format_negotiated` — (Linux only) parses ffmpeg's log to confirm the device delivered a `gray` stream (Y800), not a host-side colour conversion.
  - `TestGrayGrab.test_grab_capture` — sends `GRAB` over CDC serial and validates the returned grayscale image dimensions (240×320, 76800 bytes).
  - `TestGrayGrab.test_grab_not_corrupt` — verifies the grabbed grayscale frame isn't solid-colour garbage.
  - `TestGrayGrab.test_grab_save_pgm` — saves the grabbed data as a PGM file and validates it.
- Use `-k <substring>` to run a subset, e.g. `uv run tests/test_uvc_capture.py -k reconnect`.
- Configure via environment variables: `UVC_DEVICE` (default `"UVC Control"`, use `/dev/videoN` on Linux), `UVC_RUNS` (default `10`).
- These tests exercise the endpoint-state recovery path (see `usbd_edpt_clear_stall` / `usbd_edpt_release` in [main.c](main.c)) that prevents stale TinyUSB busy flags from blocking reconnection.
- **QEMU Cortex-M33 tests** in [tests/qemu_m33/](tests/qemu_m33/) cross-compile bare-metal ELFs and run them on emulated MPS2-AN505 (Cortex-M33 with DSP + FPU). Requires `cmake`, `arm-none-eabi-gcc`, and `qemu-system-arm`. Two test files:
  - `uv run tests/test_qemu_quirc.py` — builds and runs quirc QR-code decoding against an embedded BMP. Tests: `TestNativeQuirc` (host sanity check) and `TestQemuQuirc` (M33 emulation).
  - `uv run tests/test_rgb565_gray.py` — tests the SIMD-optimised `rgb565_to_gray()` against the scalar reference. Tests: `TestNativeRgb565Gray` (host) and `TestQemuRgb565Gray` (M33 SIMD path, verifies SIMD/scalar match and benchmark output).
- Cross-compilation uses [tests/qemu_m33/toolchain-arm-m33.cmake](tests/qemu_m33/toolchain-arm-m33.cmake); build manually with `cmake -B tests/qemu_m33/build/arm -S tests/qemu_m33 -DCMAKE_TOOLCHAIN_FILE=tests/qemu_m33/toolchain-arm-m33.cmake`.

## Contribution Tips
- **Never write to `/tmp`** — use a `.tmp/` directory within the project folder for any temporary files.
- Follow the existing separation: camera-specific work in [lib/CAM](lib/CAM), display primitives in [lib/GUI](lib/GUI), and power/config tweaks in [lib/Config](lib/Config); keep [main.c](main.c) focused on orchestration.
- Any new PIO program must be registered with `pico_generate_pio_header()` inside [CMakeLists.txt](CMakeLists.txt) so the header lands next to the `.pio` file.
- The vendored QR library under [ext/quirc/lib](ext/quirc/lib) is compiled via `DIR_quirc_SRCS`; add new files there rather than creating another target.
- Call `print_memory_usage()` early when adding buffers or lookup tables to stay within Pico2 RAM limits before DMA begins.

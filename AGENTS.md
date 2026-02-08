# RP2350 Touch LCD2 – Copilot Instructions

## Build & Flash
- Target board is [Waveshare RP2350-Touch-LCD-2](https://www.waveshare.com/wiki/RP2350-Touch-LCD-2) running Pico2 via Pico SDK 2.0 (see [CMakeLists.txt](CMakeLists.txt)); `pico_enable_stdio_usb(main 1)` keeps USB CDC logs alive even when streaming image data.
- Preferred workflow: `cmake -B build -S . -DPICO_BOARD=pico2 -DOUTPUT_IMAGE=0` followed by `ninja -C build`; VS Code task "Compile Project" wraps the same ninja command and "Run Project" loads the UF2 with picotool.
- Flip debug features by adding CMake cache flags (`-DOUTPUT_IMAGE=1`, `-DOUTPUT_IMAGE_TYPE=0|1`) during configure instead of editing [main.c](main.c).
- Libraries under [lib](lib) are standalone CMake targets; touching their headers forces broader rebuilds, so confine app-specific logic to [main.c](main.c) when possible.

## Runtime Architecture
- `main()` in [main.c](main.c) boots the Waveshare DEV layer, LCD, GUI paint buffer, camera stack, and `quirc` before looping on the global `buffer_ready` flag.
- Frames arrive via DMA into single RGB565 buffer `cam_ptr` in [lib/CAM/cam.c](lib/CAM/cam.c); `cam_handler()` (DMA IRQ) sets `buffer_ready` and immediately re-arms transfers, so consumers must finish before the next capture overwrites the buffer.
- Rendering goes through the RAM-backed `Paint` buffer and only hits the panel through `LCD_2IN_Display()`, so any overlay helpers should modify `Paint.Image` to stay consistent with the LCD refresh path.
- `MEASURE_TIME` around `camera_to_quirc()` and `quirc_extract()` uses `get_absolute_time()`; keep added instrumentation lightweight to avoid overflowing USB logs.

## Camera & Sensor Notes
- Camera pins are fixed in [lib/CAM/cam.h](lib/CAM/cam.h) (`PIN_PWM=11`, `CAM_BASE_PIN=0`, SCCB on GPIO22/23); adjust there if you reroute hardware.
- `config_cam_buffer()` configures DMA in 16-bit mode while allocating RGB565 words; respect the `msb_first` argument to `camera_to_quirc()` whenever you reinterpret the buffer.
- Sensor register programming lives in [lib/CAM/ov5640.c](lib/CAM/ov5640.c) and assumes a 37 MHz XCLK from `set_pwm_freq_kHz()`; changing the clock often requires editing those tables as well.
- The current capture pipeline uses a single DMA buffer (`cam_ptr`) in [lib/CAM/cam.c](lib/CAM/cam.c); use `print_memory_usage()` in [main.c](main.c) to gauge headroom before adding any extra buffers.

## QR Processing & Display
- `camera_to_quirc()` copies RGB565 pixels into the grayscale buffer returned by `quirc_begin()` and must always end with `quirc_end()` before detection.
- After `quirc_count()`, the first code is outlined with dotted red lines in [main.c](main.c); overlays are drawn into the `Paint` buffer before the single `LCD_2IN_Display()` refresh.
- `Paint_SetMirroring()` is used to render the FPS label upright on the mirrored panel; apply the same mirroring if you add more text overlays.
- Mirrored payloads are retried with `quirc_flip()` when `QUIRC_ERROR_DATA_ECC` occurs; follow this pattern for any extra decode passes or filtering.
- Payload display truncates to 19 chars (`sprintf(buf, "%19s", data.payload)`), so update the UI string or font metrics in [lib/Fonts](lib/Fonts) if longer text is needed.

## Debugging & Telemetry
- Enable `OUTPUT_IMAGE=1` to stream either the grayscale quirc buffer (`OUTPUT_IMAGE_TYPE=0`) or RGB565 camera buffer (`OUTPUT_IMAGE_TYPE=1`) with the `QUIRC_IMG` header, then run `uv run capture_image.py /dev/tty.usbmodem*` to save BMPs.
- [capture_image.py](capture_image.py) lists serial ports, decodes the header, and can loop with `--continuous`; dependencies are declared inline so `uv run` installs Pillow/PySerial automatically.
- GPIO28/29 are reserved for analyzer-friendly toggles via `debug_gpio_*()` in [main.c](main.c); avoid reusing them unless you also drop the debug hooks.
- When `OUTPUT_IMAGE=1`, `printf`/`fprintf`/`perror` are compiled out in [main.c](main.c) so raw frame dumps aren’t corrupted by log text.

## Contribution Tips
- Follow the existing separation: camera-specific work in [lib/CAM](lib/CAM), display primitives in [lib/GUI](lib/GUI), and power/config tweaks in [lib/Config](lib/Config); keep [main.c](main.c) focused on orchestration.
- Any new PIO program must be registered with `pico_generate_pio_header()` inside [CMakeLists.txt](CMakeLists.txt) so the header lands next to the `.pio` file.
- The vendored QR library under [ext/quirc/lib](ext/quirc/lib) is compiled via `DIR_quirc_SRCS`; add new files there rather than creating another target.
- Call `print_memory_usage()` early when adding buffers or lookup tables to stay within Pico2 RAM limits before DMA begins.

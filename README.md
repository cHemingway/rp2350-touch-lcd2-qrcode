## RP2350-Touch-LCD2 QR Code
QR Code scanning demo for Waveshare [RP2350-Touch-LCD-2](https://www.waveshare.com/wiki/RP2350-Touch-LCD-2), connecting to an OV2460 camera

### Debugging
- Define OUTPUT_IMAGE=1 to output the image over serial for debugging, e.g. `cmake -DOUTPUT_IMAGE=1 ...`
- Run capture_image.py with `uv run capture_image.py`, which will use the dependencies embedded in the comments.

### Build
Standard pico project, use VSCode Pico extension or the full pico SDK command line if you prefer.

### Credits
- Camera/LCD/GUI/Fonts library from Waveshare, in [lib](lib) folder. Unknown license.
- QR Code library [dlbeer/quirc](https://github.com/dlbeer/quirc) in [ext/quirc](ext/quirc), under [ISC License](/ext/quirc/LICENSE)

### TODO/Issues
- Considerable image tearing prevents QR code decoding working
    - Not enough RAM for double buffering currently, so need to stop frame and retry
- Image on display is mirrored, including backwards text
- USB data transfer is very slow, reduces down to 0.2 FPS
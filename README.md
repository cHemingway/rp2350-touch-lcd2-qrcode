## RP2350-Touch-LCD2 QR Code
QR Code scanning demo for Waveshare [RP2350-Touch-LCD-2](https://www.waveshare.com/wiki/RP2350-Touch-LCD-2), connecting to an OV2460 camera

### Build
Standard pico project, use VSCode Pico extension or the full pico SDK command line if you prefer.

### UVC Camera
The firmware exposes a USB Video Class (UVC) stream alongside CDC serial. Capture a single frame with:

```sh
ffmpeg -f avfoundation -framerate 5 -i "UVC Control" -frames:v 1 -update 1 capture.bmp
```

Or view the live stream with:

```sh
ffplay -f avfoundation -framerate 5 -i "UVC Control"
```

On Linux, replace `-f avfoundation -i "UVC Control"` with `-f v4l2 -i /dev/videoN` (where N is the device index).

### Credits
- Camera/LCD/GUI/Fonts library from Waveshare, in [lib](lib) folder. Unknown license.
- QR Code library [dlbeer/quirc](https://github.com/dlbeer/quirc) in [ext/quirc](ext/quirc), under [ISC License](/ext/quirc/LICENSE)

### TODO/Issues
- Considerable image tearing prevents QR code decoding working
    - Not enough RAM for double buffering currently, so need to stop frame and retry
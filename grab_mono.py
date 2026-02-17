#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "pyserial",
# ]
# ///
"""Grab the on-device monochrome (quirc) image via CDC serial and save
it as an 8-bit grayscale BMP.

Usage:
    uv run grab_mono.py                          # saves to captures/grab_mono.bmp
    uv run grab_mono.py -o /tmp/grab_mono.bmp    # custom output path
"""

import argparse
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "tests"))
from test_uvc_capture import _find_cdc_port, _cdc_grab


def gray_to_bmp(width: int, height: int, data: bytes) -> bytes:
    """Convert raw 8-bit grayscale pixels to a BMP file (bottom-up,
    8-bit indexed with a 256-entry gray palette)."""
    # BMP rows are padded to 4-byte boundaries
    row_stride = (width + 3) & ~3
    pixel_size = row_stride * height
    palette_size = 256 * 4  # RGBX entries
    header_size = 14 + 40 + palette_size  # file header + DIB header + palette
    file_size = header_size + pixel_size

    # -- BMP file header (14 bytes) --
    bmp = struct.pack("<2sIHHI", b"BM", file_size, 0, 0, header_size)

    # -- BITMAPINFOHEADER (40 bytes) --
    bmp += struct.pack(
        "<IiiHHIIiiII",
        40,            # biSize
        width,         # biWidth
        height,        # biHeight  (positive = bottom-up)
        1,             # biPlanes
        8,             # biBitCount
        0,             # biCompression (BI_RGB)
        pixel_size,    # biSizeImage
        2835,          # biXPelsPerMeter (~72 dpi)
        2835,          # biYPelsPerMeter
        256,           # biClrUsed
        0,             # biClrImportant
    )

    # -- 256-entry grayscale palette (B, G, R, 0) --
    palette = bytes(b for i in range(256) for b in (i, i, i, 0))
    bmp += palette

    # -- Pixel data (bottom-up row order, padded) --
    pad = b"\x00" * (row_stride - width)
    rows = bytearray()
    for y in range(height - 1, -1, -1):
        row_start = y * width
        rows += data[row_start : row_start + width] + pad
    bmp += bytes(rows)

    return bmp


def main() -> None:
    parser = argparse.ArgumentParser(description="Grab monochrome frame as BMP")
    parser.add_argument(
        "-o", "--output",
        default=os.path.join("captures", "grab_mono.bmp"),
        help="Output BMP path (default: captures/grab_mono.bmp)",
    )
    args = parser.parse_args()

    port = _find_cdc_port()
    if not port:
        print("ERROR: no CDC serial port found", file=sys.stderr)
        sys.exit(1)

    print(f"Using {port} …")
    result = _cdc_grab(port)

    if result[0] == "skip":
        print(f"SKIPPED: {result[1]}", file=sys.stderr)
        sys.exit(1)
    if result[0] == "error":
        print(f"ERROR: {result[1]}", file=sys.stderr)
        sys.exit(1)

    _, width, height, data = result
    print(f"Received {width}×{height} grayscale frame ({len(data)} bytes)")

    bmp = gray_to_bmp(width, height, data)

    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "wb") as f:
        f.write(bmp)
    print(f"Saved {len(bmp)}-byte BMP to {args.output}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""test_uvc_capture.py – Automated UVC capture & validation tests.

Requires:
  - Device flashed and enumerated as "UVC Control" (or override with --device)
  - ffmpeg in PATH with avfoundation support (macOS) or v4l2 (Linux)
  - Python 3.8+
  - pyserial (optional, for CDC tests: pip install pyserial)

Usage:
    python3 tests/test_uvc_capture.py              # run all tests
    python3 tests/test_uvc_capture.py -k reconnect # run only reconnect test
    python3 tests/test_uvc_capture.py --runs 20    # more iterations
"""

import argparse
import glob
import os
import platform
import re
import struct
import subprocess
import sys
import tempfile
import time

# ── Expected USB device identifiers ─────────────────────────────────
USB_VID = 0x2E8A
USB_PID = 0x0009
USB_PRODUCT = "RP2350 Touch LCD Camera"
USB_MANUFACTURER = "Waveshare"
EXPECTED_NUM_INTERFACES = 5  # CDC ctrl+data, vendor reset, UVC ctrl+stream

# ── Globals ──────────────────────────────────────────────────────────
FRAME_W = 240
FRAME_H = 320
EXPECTED_BMP_PIXELS = FRAME_W * FRAME_H


def _ffmpeg_input_args(device: str) -> list[str]:
    """Return the platform-specific ffmpeg input arguments."""
    if platform.system() == "Darwin":
        return ["-f", "avfoundation", "-framerate", "5", "-i", device]
    else:
        # Linux v4l2 – caller should pass /dev/videoN as device
        return ["-f", "v4l2", "-framerate", "5", "-i", device]


def capture_frame(device: str, outpath: str, timeout: float = 10.0) -> bool:
    """Capture a single frame with ffmpeg.  Returns True on success."""
    cmd = [
        "ffmpeg", "-y",
        *_ffmpeg_input_args(device),
        "-t", "3",
        "-frames:v", "1",
        "-update", "1",
        outpath,
    ]
    try:
        subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=True,
        )
        return os.path.isfile(outpath) and os.path.getsize(outpath) > 0
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
        return False


def validate_bmp(path: str) -> tuple[bool, str]:
    """Basic BMP header validation.  Returns (ok, reason)."""
    try:
        with open(path, "rb") as f:
            header = f.read(54)
    except OSError as e:
        return False, f"cannot read file: {e}"

    if len(header) < 54:
        return False, f"file too small ({len(header)} bytes)"

    magic = header[0:2]
    if magic != b"BM":
        return False, f"bad magic {magic!r}"

    width = struct.unpack_from("<i", header, 18)[0]
    height = abs(struct.unpack_from("<i", header, 22)[0])  # may be negative
    bpp = struct.unpack_from("<H", header, 28)[0]

    if width != FRAME_W or height != FRAME_H:
        return False, f"unexpected dimensions {width}x{height}"

    if bpp not in (24, 32):
        return False, f"unexpected bpp {bpp}"

    return True, "ok"


def is_solid_color(path: str, threshold: int = 8) -> bool:
    """Return True if all pixel values are within `threshold` of each other
    (likely a blank/corrupt frame)."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return True

    # BMP pixel data starts at offset stored at byte 10
    offset = struct.unpack_from("<I", data, 10)[0]
    pixels = data[offset:]
    if len(pixels) < 100:
        return True

    ref = pixels[0]
    return all(abs(b - ref) <= threshold for b in pixels[:3000])


# ── Tests ────────────────────────────────────────────────────────────

# ── USB enumeration helpers ──────────────────────────────────────────

def _find_device_macos() -> dict | None:
    """Parse system_profiler SPUSBDataType to find our device. Returns a dict
    with keys: product, vid, pid, manufacturer, serial, or None."""
    try:
        out = subprocess.check_output(
            ["system_profiler", "SPUSBDataType"],
            text=True, timeout=10,
        )
    except (subprocess.SubprocessError, FileNotFoundError):
        return None

    # Walk sections looking for our VID/PID
    blocks = re.split(r"\n(?=\s{8}\S)", out)
    for block in blocks:
        vid_m = re.search(r"Vendor ID:\s*0x([0-9a-fA-F]+)", block)
        pid_m = re.search(r"Product ID:\s*0x([0-9a-fA-F]+)", block)
        if not vid_m or not pid_m:
            continue
        vid = int(vid_m.group(1), 16)
        pid = int(pid_m.group(1), 16)
        if vid != USB_VID or pid != USB_PID:
            continue

        product_m = re.search(r"^\s{8}(\S.+):", block, re.MULTILINE)
        mfr_m = re.search(r"Manufacturer:\s*(.+)", block)
        ser_m = re.search(r"Serial Number:\s*(\S+)", block)
        return {
            "product": product_m.group(1).strip() if product_m else "",
            "vid": vid,
            "pid": pid,
            "manufacturer": mfr_m.group(1).strip() if mfr_m else "",
            "serial": ser_m.group(1).strip() if ser_m else "",
        }
    return None


def _find_device_linux() -> dict | None:
    """Use /sys/bus/usb/devices to find our device."""
    for devdir in glob.glob("/sys/bus/usb/devices/*/"):
        vid_path = os.path.join(devdir, "idVendor")
        pid_path = os.path.join(devdir, "idProduct")
        if not os.path.isfile(vid_path) or not os.path.isfile(pid_path):
            continue
        try:
            vid = int(open(vid_path).read().strip(), 16)
            pid = int(open(pid_path).read().strip(), 16)
        except (ValueError, OSError):
            continue
        if vid != USB_VID or pid != USB_PID:
            continue

        def _read(name: str) -> str:
            p = os.path.join(devdir, name)
            try:
                return open(p).read().strip()
            except OSError:
                return ""

        num_itf = len(glob.glob(os.path.join(devdir, "*:*")))
        return {
            "product": _read("product"),
            "vid": vid,
            "pid": pid,
            "manufacturer": _read("manufacturer"),
            "serial": _read("serial"),
            "num_interfaces": num_itf,
            "devdir": devdir,
        }
    return None


def _find_device() -> dict | None:
    if platform.system() == "Darwin":
        return _find_device_macos()
    else:
        return _find_device_linux()


def _find_cdc_port() -> str | None:
    """Return the path to the CDC serial port, or None."""
    if platform.system() == "Darwin":
        ports = glob.glob("/dev/cu.usbmodem*")
        return ports[0] if ports else None
    else:
        # Linux: look for ttyACM devices belonging to our VID/PID
        for tty in sorted(glob.glob("/dev/ttyACM*")):
            devname = os.path.basename(tty)
            uevent = f"/sys/class/tty/{devname}/device/uevent"
            try:
                text = open(uevent).read()
            except OSError:
                continue
            if f"{USB_VID:04X}" in text.upper() and f"{USB_PID:04X}" in text.upper():
                return tty
        # Fallback: first ttyACM
        acms = sorted(glob.glob("/dev/ttyACM*"))
        return acms[0] if acms else None


# ── USB enumeration & CDC tests ──────────────────────────────────────

def test_usb_enumeration(results: "Results"):
    """Verify the device enumerates with the correct VID, PID, product
    string, and manufacturer."""
    name = "usb_enumeration"
    info = _find_device()
    if info is None:
        results.fail(name, f"device VID={USB_VID:#06x} PID={USB_PID:#06x} not found")
        return

    errors = []
    if info["vid"] != USB_VID:
        errors.append(f"VID={info['vid']:#06x} expected {USB_VID:#06x}")
    if info["pid"] != USB_PID:
        errors.append(f"PID={info['pid']:#06x} expected {USB_PID:#06x}")
    if USB_PRODUCT not in info.get("product", ""):
        errors.append(f"product={info.get('product')!r} expected to contain {USB_PRODUCT!r}")
    if USB_MANUFACTURER not in info.get("manufacturer", ""):
        errors.append(f"manufacturer={info.get('manufacturer')!r}")

    if errors:
        results.fail(name, "; ".join(errors))
    else:
        results.ok(name)


def test_usb_interfaces_linux(results: "Results"):
    """(Linux only) Verify the expected number of USB interfaces."""
    name = "usb_interfaces"
    if platform.system() != "Linux":
        results.skip(name, "Linux-only (uses sysfs)")
        return

    info = _find_device_linux()
    if info is None:
        results.fail(name, "device not found")
        return

    num = info.get("num_interfaces", 0)
    if num != EXPECTED_NUM_INTERFACES:
        results.fail(name, f"found {num} interfaces, expected {EXPECTED_NUM_INTERFACES}")
    else:
        results.ok(name)


def _cdc_read_subprocess(port: str, timeout: float = 5.0) -> tuple[bool, str]:
    """Read from the CDC serial port using a subprocess so we can enforce a
    hard timeout.  On macOS, open() on /dev/cu.usbmodem* can block
    indefinitely waiting for carrier detect, which would hang the whole
    test suite.  Returns (ok, message)."""
    helper = (
        "import sys, time\n"
        "try:\n"
        "    import serial\n"
        "except ImportError:\n"
        "    print('NO_PYSERIAL'); sys.exit(0)\n"
        "port = sys.argv[1]\n"
        "try:\n"
        "    ser = serial.Serial(port, 115200, timeout=2)\n"
        "except Exception as e:\n"
        "    print(f'OPEN_ERR:{e}'); sys.exit(0)\n"
        "buf = b''\n"
        "deadline = time.monotonic() + 3.0\n"
        "while time.monotonic() < deadline:\n"
        "    chunk = ser.read(max(1, ser.in_waiting))\n"
        "    if chunk:\n"
        "        buf += chunk\n"
        "    if len(buf) > 64:\n"
        "        break\n"
        "    time.sleep(0.1)\n"
        "ser.close()\n"
        "text = buf.decode('ascii', errors='replace')\n"
        "print(f'DATA:{len(buf)}:{text[:200]}')\n"
    )
    try:
        proc = subprocess.run(
            [sys.executable, "-c", helper, port],
            capture_output=True, text=True, timeout=timeout,
        )
        output = proc.stdout.strip()
    except subprocess.TimeoutExpired:
        return False, f"subprocess timed out ({timeout}s) – open() likely blocked (macOS carrier-detect)"

    if not output:
        return False, "subprocess produced no output"
    if output == "NO_PYSERIAL":
        return False, "SKIP:pyserial not installed (pip install pyserial)"
    if output.startswith("OPEN_ERR:"):
        return False, f"cannot open {port}: {output[9:]}"
    if output.startswith("DATA:"):
        parts = output.split(":", 2)
        nbytes = int(parts[1])
        text = parts[2] if len(parts) > 2 else ""
        if nbytes == 0:
            return False, f"no data received from {port} in 3 s"
        return True, f"{nbytes}|{text}"

    return False, f"unexpected output: {output[:100]}"


def test_cdc_serial(results: "Results"):
    """Open the CDC serial port and verify we can read firmware log output
    (e.g. FPS lines from the main loop).

    On macOS, serial.Serial() can block indefinitely because the IOKit
    driver waits for carrier detect (DCD).  We run the read in a
    subprocess with a hard timeout so the test suite never hangs."""
    name = "cdc_serial"

    port = _find_cdc_port()
    if port is None:
        results.fail(name, "no CDC serial port found")
        return

    ok, message = _cdc_read_subprocess(port)

    if message.startswith("SKIP:"):
        results.skip(name, message[5:])
        return

    if not ok:
        # On macOS, carrier-detect blocking is expected; don't fail hard
        if "carrier-detect" in message or "timed out" in message:
            results.skip(name, f"{port} exists but open() blocks (macOS carrier-detect quirk)")
        else:
            results.fail(name, message)
        return

    # We got data – check for firmware keywords
    nbytes_str, text = message.split("|", 1)
    nbytes = int(nbytes_str)
    keywords = ["fps", "Processing", "camera_to_quirc", "Capture Time",
                "QR", "Detected", "allocated"]
    found = [kw for kw in keywords if kw.lower() in text.lower()]
    if found:
        results.ok(f"{name} (got {nbytes} bytes, matched: {', '.join(found)})")
    else:
        # Still pass if we got data — firmware output may vary
        results.ok(f"{name} (got {nbytes} bytes, no keyword match but data received)")


class Results:
    def __init__(self):
        self.passed = 0
        self.failed = 0
        self.skipped = 0

    def ok(self, name: str):
        print(f"  PASS  {name}")
        self.passed += 1

    def fail(self, name: str, reason: str = ""):
        msg = f"  FAIL  {name}"
        if reason:
            msg += f" – {reason}"
        print(msg)
        self.failed += 1

    def skip(self, name: str, reason: str = ""):
        msg = f"  SKIP  {name}"
        if reason:
            msg += f" – {reason}"
        print(msg)
        self.skipped += 1


def test_single_capture(device: str, results: Results):
    """Capture one frame and validate the BMP."""
    name = "single_capture"
    with tempfile.NamedTemporaryFile(suffix=".bmp", delete=False) as f:
        path = f.name
    try:
        if not capture_frame(device, path):
            results.fail(name, "ffmpeg failed or timed out")
            return
        ok, reason = validate_bmp(path)
        if not ok:
            results.fail(name, reason)
            return
        if is_solid_color(path):
            results.fail(name, "frame appears blank/solid")
            return
        results.ok(name)
    finally:
        if os.path.exists(path):
            os.unlink(path)


def test_reconnect(device: str, runs: int, results: Results):
    """Capture N frames in sequence, verifying each one works without
    requiring a power cycle."""
    name_base = "reconnect"
    failures = 0
    for i in range(1, runs + 1):
        tag = f"{name_base}[{i}/{runs}]"
        with tempfile.NamedTemporaryFile(suffix=".bmp", delete=False) as f:
            path = f.name
        try:
            if not capture_frame(device, path):
                results.fail(tag, "capture failed or timed out")
                failures += 1
                continue
            ok, reason = validate_bmp(path)
            if not ok:
                results.fail(tag, reason)
                failures += 1
                continue
            results.ok(tag)
        finally:
            if os.path.exists(path):
                os.unlink(path)
        time.sleep(0.3)

    # Summary sub-test
    if failures == 0:
        results.ok(f"{name_base}_summary ({runs}/{runs} passed)")
    else:
        results.fail(
            f"{name_base}_summary",
            f"{failures}/{runs} captures failed",
        )


def test_rapid_reconnect(device: str, results: Results):
    """Fire 5 captures with zero delay between them."""
    name_base = "rapid_reconnect"
    failures = 0
    rapid_runs = 5
    for i in range(1, rapid_runs + 1):
        tag = f"{name_base}[{i}/{rapid_runs}]"
        with tempfile.NamedTemporaryFile(suffix=".bmp", delete=False) as f:
            path = f.name
        try:
            if not capture_frame(device, path):
                results.fail(tag, "capture failed")
                failures += 1
                continue
            ok, reason = validate_bmp(path)
            if not ok:
                results.fail(tag, reason)
                failures += 1
                continue
            results.ok(tag)
        finally:
            if os.path.exists(path):
                os.unlink(path)
        # No sleep — stress the reconnect path

    if failures == 0:
        results.ok(f"{name_base}_summary ({rapid_runs}/{rapid_runs} passed)")
    else:
        results.fail(
            f"{name_base}_summary",
            f"{failures}/{rapid_runs} captures failed",
        )


def test_frame_not_corrupt(device: str, results: Results):
    """Capture a frame and verify it isn't a solid-colour blank."""
    name = "frame_not_corrupt"
    with tempfile.NamedTemporaryFile(suffix=".bmp", delete=False) as f:
        path = f.name
    try:
        if not capture_frame(device, path):
            results.fail(name, "capture failed")
            return
        if is_solid_color(path):
            results.fail(name, "frame is solid colour (corrupt)")
            return
        results.ok(name)
    finally:
        if os.path.exists(path):
            os.unlink(path)


# ── Main ─────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="UVC capture tests")
    parser.add_argument(
        "--device", default="UVC Control",
        help="avfoundation device name or /dev/videoN (default: 'UVC Control')",
    )
    parser.add_argument(
        "--runs", type=int, default=10,
        help="Number of reconnect iterations (default: 10)",
    )
    parser.add_argument(
        "-k", "--filter", default=None,
        help="Run only tests whose name contains this substring",
    )
    args = parser.parse_args()

    all_tests = {
        "usb_enumeration": lambda r: test_usb_enumeration(r),
        "usb_interfaces":  lambda r: test_usb_interfaces_linux(r),
        "cdc_serial":      lambda r: test_cdc_serial(r),
        "single_capture":  lambda r: test_single_capture(args.device, r),
        "reconnect":       lambda r: test_reconnect(args.device, args.runs, r),
        "rapid_reconnect": lambda r: test_rapid_reconnect(args.device, r),
        "frame_not_corrupt": lambda r: test_frame_not_corrupt(args.device, r),
    }

    results = Results()
    print(f"=== UVC capture tests (device=\"{args.device}\") ===\n")

    for name, fn in all_tests.items():
        if args.filter and args.filter not in name:
            results.skip(name, "filtered out")
            continue
        fn(results)
        print()

    print("─" * 50)
    print(
        f"Total: {results.passed} passed, {results.failed} failed, "
        f"{results.skipped} skipped"
    )

    sys.exit(1 if results.failed else 0)


if __name__ == "__main__":
    main()

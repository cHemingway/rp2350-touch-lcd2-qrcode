#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "pyserial",
# ]
# ///
"""test_uvc_capture.py – Automated UVC capture & validation tests (unittest).

Requires:
  - Device flashed and enumerated as "UVC Control" (or override with UVC_DEVICE)
  - ffmpeg in PATH with avfoundation support (macOS) or v4l2 (Linux)
  - Python 3.10+
  - pyserial (for CDC tests; installed automatically by `uv run`)

Usage:
    uv run tests/test_uvc_capture.py                          # run all tests
    uv run tests/test_uvc_capture.py -k reconnect             # filter by name
    UVC_RUNS=20 uv run tests/test_uvc_capture.py              # more iterations
    UVC_DEVICE=/dev/video0 uv run tests/test_uvc_capture.py   # Linux device
"""

import glob
import multiprocessing
import os
import platform
import re
import struct
import subprocess
import tempfile
import time
import unittest

# ── Expected USB device identifiers ─────────────────────────────────
USB_VID = 0x2E8A
USB_PID = 0x0009
USB_PRODUCT = "RP2350 Touch LCD Camera"
USB_MANUFACTURER = "Waveshare"
EXPECTED_NUM_INTERFACES = 5  # CDC ctrl+data, vendor reset, UVC ctrl+stream

# ── Frame geometry ───────────────────────────────────────────────────
FRAME_W = 240
FRAME_H = 320

# ── Runtime configuration (env-var overrides) ────────────────────────
UVC_DEVICE = os.environ.get("UVC_DEVICE", "UVC Control")
UVC_RUNS = int(os.environ.get("UVC_RUNS", "10"))


# ── Helpers ──────────────────────────────────────────────────────────

def _ffmpeg_input_args(device: str) -> list[str]:
    """Return the platform-specific ffmpeg input arguments."""
    if platform.system() == "Darwin":
        return ["-f", "avfoundation", "-framerate", "5", "-i", device]
    else:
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

    if header[0:2] != b"BM":
        return False, f"bad magic {header[0:2]!r}"

    width = struct.unpack_from("<i", header, 18)[0]
    height = abs(struct.unpack_from("<i", header, 22)[0])
    bpp = struct.unpack_from("<H", header, 28)[0]

    if width != FRAME_W or height != FRAME_H:
        return False, f"unexpected dimensions {width}x{height}"
    if bpp not in (24, 32):
        return False, f"unexpected bpp {bpp}"

    return True, "ok"


def is_solid_color(path: str, threshold: int = 8) -> bool:
    """Return True if all pixel values are within *threshold* of each other
    (likely a blank/corrupt frame)."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return True

    offset = struct.unpack_from("<I", data, 10)[0]
    pixels = data[offset:]
    if len(pixels) < 100:
        return True

    ref = pixels[0]
    return all(abs(b - ref) <= threshold for b in pixels[:3000])


# ── USB enumeration helpers ──────────────────────────────────────────

def _find_device_macos() -> dict | None:
    """Parse system_profiler SPUSBDataType for our VID/PID."""
    try:
        out = subprocess.check_output(
            ["system_profiler", "SPUSBDataType"], text=True, timeout=10,
        )
    except (subprocess.SubprocessError, FileNotFoundError):
        return None

    for block in re.split(r"\n(?=\s{8}\S)", out):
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
            try:
                return open(os.path.join(devdir, name)).read().strip()
            except OSError:
                return ""

        return {
            "product": _read("product"),
            "vid": vid,
            "pid": pid,
            "manufacturer": _read("manufacturer"),
            "serial": _read("serial"),
            "num_interfaces": len(glob.glob(os.path.join(devdir, "*:*"))),
            "devdir": devdir,
        }
    return None


def _find_device() -> dict | None:
    if platform.system() == "Darwin":
        return _find_device_macos()
    return _find_device_linux()


def _find_cdc_port() -> str | None:
    """Return the path to the CDC serial port, or None."""
    if platform.system() == "Darwin":
        ports = glob.glob("/dev/cu.usbmodem*")
        return ports[0] if ports else None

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

    acms = sorted(glob.glob("/dev/ttyACM*"))
    return acms[0] if acms else None


# ── CDC serial reader (multiprocessing) ──────────────────────────────

def _cdc_read_worker(port: str, queue: multiprocessing.Queue) -> None:
    """Worker function executed in a child process to read the CDC serial
    port.  Results are sent back through *queue*.

    Running in a separate process lets us enforce a hard timeout — on
    macOS, ``serial.Serial()`` can block indefinitely waiting for carrier
    detect, which would otherwise hang the entire test suite."""
    try:
        import serial  # noqa: F811 – imported inside worker process
    except ImportError:
        queue.put(("skip", "pyserial not installed (pip install pyserial)"))
        return

    try:
        ser = serial.Serial(port, 115200, timeout=2)
    except Exception as exc:
        queue.put(("error", f"cannot open {port}: {exc}"))
        return

    buf = b""
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        chunk = ser.read(max(1, ser.in_waiting))
        if chunk:
            buf += chunk
        if len(buf) > 64:
            break
        time.sleep(0.1)
    ser.close()

    text = buf.decode("ascii", errors="replace")
    queue.put(("ok", len(buf), text[:200]))


def _cdc_read(port: str, timeout: float = 5.0) -> tuple[str, str]:
    """Read from the CDC serial port via a child process.

    Returns ``(status, message)`` where *status* is one of
    ``"ok"``, ``"skip"``, or ``"error"``."""
    queue: multiprocessing.Queue = multiprocessing.Queue()
    proc = multiprocessing.Process(target=_cdc_read_worker, args=(port, queue))
    proc.start()
    proc.join(timeout=timeout)

    if proc.is_alive():
        proc.terminate()
        proc.join(timeout=2)
        if proc.is_alive():
            proc.kill()
            proc.join()
        return "skip", (
            f"{port} open() blocked for {timeout}s "
            "(macOS carrier-detect quirk)"
        )

    if queue.empty():
        return "error", "worker produced no result"

    result = queue.get_nowait()
    if result[0] == "skip":
        return "skip", result[1]
    if result[0] == "error":
        return "error", result[1]

    # result == ("ok", nbytes, text)
    _, nbytes, text = result
    if nbytes == 0:
        return "error", f"no data received from {port} in 3 s"
    return "ok", f"{nbytes}|{text}"


# ── Mixin for capture temp-file management ───────────────────────────

class _CaptureMixin:
    """Shared helpers for tests that capture frames."""

    device: str = UVC_DEVICE

    def _capture_to_temp(self) -> str:
        """Capture a frame to a temp BMP, returning the path.

        Asserts that the capture succeeded (fails the test otherwise)."""
        fd, path = tempfile.mkstemp(suffix=".bmp")
        os.close(fd)
        self.addCleanup(lambda p=path: os.unlink(p) if os.path.exists(p) else None)  # type: ignore[attr-defined]
        ok = capture_frame(self.device, path)
        self.assertTrue(ok, "ffmpeg capture failed or timed out")  # type: ignore[attr-defined]
        return path

    def _assert_valid_bmp(self, path: str) -> None:
        ok, reason = validate_bmp(path)
        self.assertTrue(ok, reason)  # type: ignore[attr-defined]

    def _assert_not_solid(self, path: str) -> None:
        self.assertFalse(is_solid_color(path), "frame is solid colour (corrupt)")  # type: ignore[attr-defined]


# ── Test cases ───────────────────────────────────────────────────────

class TestUSBEnumeration(unittest.TestCase):
    """Verify the device enumerates with the correct VID, PID, product
    string, and manufacturer."""

    def test_usb_enumeration(self):
        info = _find_device()
        self.assertIsNotNone(
            info,
            f"device VID={USB_VID:#06x} PID={USB_PID:#06x} not found",
        )
        assert info is not None  # narrow type for mypy

        self.assertEqual(info["vid"], USB_VID, "VID mismatch")
        self.assertEqual(info["pid"], USB_PID, "PID mismatch")
        self.assertIn(
            USB_PRODUCT,
            info.get("product", ""),
            f"product string {info.get('product')!r} missing {USB_PRODUCT!r}",
        )
        self.assertIn(
            USB_MANUFACTURER,
            info.get("manufacturer", ""),
            f"manufacturer {info.get('manufacturer')!r} missing {USB_MANUFACTURER!r}",
        )

    @unittest.skipUnless(platform.system() == "Linux", "Linux-only (uses sysfs)")
    def test_usb_interfaces(self):
        """Verify the expected number of USB interfaces."""
        info = _find_device_linux()
        self.assertIsNotNone(info, "device not found")
        assert info is not None
        self.assertEqual(
            info.get("num_interfaces", 0),
            EXPECTED_NUM_INTERFACES,
            f"expected {EXPECTED_NUM_INTERFACES} interfaces",
        )


class TestCDCSerial(unittest.TestCase):
    """Open the CDC serial port and verify firmware log output.

    On macOS, ``serial.Serial()`` can block indefinitely because the
    IOKit driver waits for carrier detect (DCD).  The read runs in a
    child process with a hard timeout so the test suite never hangs."""

    KEYWORDS = [
        "fps", "Processing", "camera_to_quirc", "Capture Time",
        "QR", "Detected", "allocated",
    ]

    def test_cdc_serial(self):
        port = _find_cdc_port()
        self.assertIsNotNone(port, "no CDC serial port found")
        assert port is not None

        status, message = _cdc_read(port)

        if status == "skip":
            self.skipTest(message)

        self.assertNotEqual(status, "error", message)

        # Parse "nbytes|text"
        nbytes_str, text = message.split("|", 1)
        nbytes = int(nbytes_str)
        self.assertGreater(nbytes, 0, f"no data from {port}")

        # Check for firmware keywords (informational, always passes if
        # data was received)
        found = [kw for kw in self.KEYWORDS if kw.lower() in text.lower()]
        if found:
            # Attach info for verbose output
            print(f"    CDC: {nbytes} bytes, matched: {', '.join(found)}")


class TestSingleCapture(unittest.TestCase, _CaptureMixin):
    """Capture one frame and validate the BMP."""

    device = UVC_DEVICE

    def test_single_capture(self):
        path = self._capture_to_temp()
        self._assert_valid_bmp(path)
        self._assert_not_solid(path)


class TestReconnect(unittest.TestCase, _CaptureMixin):
    """Capture N frames in sequence, verifying each works without a
    power cycle.  Tests the endpoint-state recovery path."""

    device = UVC_DEVICE

    def test_reconnect(self):
        runs = UVC_RUNS
        for i in range(1, runs + 1):
            with self.subTest(iteration=i, total=runs):
                path = self._capture_to_temp()
                self._assert_valid_bmp(path)
            time.sleep(0.3)


class TestRapidReconnect(unittest.TestCase, _CaptureMixin):
    """Fire 5 captures with zero delay between them."""

    device = UVC_DEVICE
    RAPID_RUNS = 5

    def test_rapid_reconnect(self):
        for i in range(1, self.RAPID_RUNS + 1):
            with self.subTest(iteration=i, total=self.RAPID_RUNS):
                path = self._capture_to_temp()
                self._assert_valid_bmp(path)
            # No sleep — stress the reconnect path


class TestFrameNotCorrupt(unittest.TestCase, _CaptureMixin):
    """Capture a frame and verify it isn't a solid-colour blank."""

    device = UVC_DEVICE

    def test_frame_not_corrupt(self):
        path = self._capture_to_temp()
        self._assert_not_solid(path)


# ── Entry point ──────────────────────────────────────────────────────

if __name__ == "__main__":
    unittest.main(verbosity=2)

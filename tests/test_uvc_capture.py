#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "pyserial",
# ]
# ///
"""test_uvc_capture.py – Automated UVC capture & validation tests (unittest).

TestBuildAndFlash runs first (alphabetical ordering) and builds the
firmware from CMakeLists.txt in the repo root, flashes it via picotool,
then waits for the USB device to enumerate before the remaining tests run.
Build and flash steps are skipped automatically when cmake / picotool are
absent (e.g. CI environments without the Pico SDK).

Requires:
  - cmake + Pico SDK (for build step)
  - picotool (for flash step; SDK-managed copy under ~/.pico-sdk is used
    if picotool is not on PATH)
  - Device enumerated as "UVC Control" (or override with UVC_DEVICE)
  - ffmpeg in PATH with avfoundation support (macOS) or v4l2 (Linux)
  - Python 3.10+
  - pyserial (for CDC tests; installed automatically by `uv run`)

Usage:
    uv run tests/test_uvc_capture.py                          # run all tests
    uv run tests/test_uvc_capture.py -k reconnect             # filter by name
    uv run tests/test_uvc_capture.py -k build                 # build+flash only
    UVC_RUNS=20 uv run tests/test_uvc_capture.py              # more iterations
    UVC_DEVICE=/dev/video0 uv run tests/test_uvc_capture.py   # Linux device
"""

import glob
import multiprocessing
import os
import platform
import re
import select
import struct
import subprocess
import sys
import tempfile
import time
import unittest

# Ensure the tests/ directory is on sys.path so build_helpers is importable
# regardless of where the test runner sets cwd (e.g. VS Code picks the repo root).
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from build_helpers import (
    MAIN_UF2,
    build_firmware,
    flash_firmware,
    has_cmake,
    has_picotool,
    wait_for_enumeration,
)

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


def _ffmpeg_input_args_gray(device: str) -> list[str]:
    """Return platform-specific ffmpeg input arguments requesting grayscale.

    On Linux, v4l2 supports ``-pixel_format gray`` which tells the
    driver to negotiate Y800 directly with the UVC device.

    On macOS, AVFoundation does *not* recognise Y800; requesting
    ``-pixel_format gray`` is silently overridden to uyvy422.  We
    therefore omit it and rely on ``-pix_fmt gray`` on the *output*
    side to convert to grayscale."""
    if platform.system() == "Darwin":
        return [
            "-f", "avfoundation", "-framerate", "5",
            "-i", device,
        ]
    else:
        return [
            "-f", "v4l2", "-framerate", "5",
            "-pixel_format", "gray",
            "-i", device,
        ]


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


def capture_frame_gray(
    device: str, outpath: str, timeout: float = 10.0
) -> tuple[bool, str]:
    """Capture a grayscale frame with ffmpeg.

    On Linux the input is negotiated as Y800 (device-side gray).
    On macOS the input is YUY2 and ``-pix_fmt gray`` converts
    to grayscale on the output side.

    Returns ``(success, stderr_text)`` so callers can inspect the
    negotiated pixel format in ffmpeg's log output."""
    cmd = [
        "ffmpeg", "-y",
        *_ffmpeg_input_args_gray(device),
        "-t", "3",
        "-frames:v", "1",
        "-pix_fmt", "gray",
        "-update", "1",
        outpath,
    ]
    try:
        result = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )
        stderr_text = result.stderr.decode("utf-8", errors="replace")
        ok = (
            result.returncode == 0
            and os.path.isfile(outpath)
            and os.path.getsize(outpath) > 0
        )
        return ok, stderr_text
    except subprocess.TimeoutExpired:
        return False, "timeout"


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
    if bpp not in (8, 24, 32):
        return False, f"unexpected bpp {bpp}"

    return True, "ok"


def validate_bmp_gray(path: str) -> tuple[bool, str]:
    """Validate that a BMP is a genuine grayscale image.

    Checks that every pixel has R == G == B (within tolerance) so we
    know ffmpeg didn't just wrap a colour stream as gray.
    Accepts both 8-bpp paletted and 24/32-bpp BMPs."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        return False, f"cannot read file: {e}"

    if len(data) < 54:
        return False, f"file too small ({len(data)} bytes)"

    offset = struct.unpack_from("<I", data, 10)[0]
    bpp = struct.unpack_from("<H", data, 28)[0]
    pixels = data[offset:]

    if bpp == 8:
        # 8-bpp paletted — inherently single-channel
        return True, f"8-bpp grayscale ({len(pixels)} pixel bytes)"

    if bpp not in (24, 32):
        return False, f"unexpected bpp {bpp} for grayscale check"

    # Sample up to 1000 pixels and verify R == G == B (tolerance 2)
    stride = bpp // 8
    n_pixels = len(pixels) // stride
    step = max(1, n_pixels // 1000)
    mismatches = 0
    for i in range(0, n_pixels, step):
        off = i * stride
        b, g, r = pixels[off], pixels[off + 1], pixels[off + 2]
        if abs(int(r) - int(g)) > 2 or abs(int(r) - int(b)) > 2:
            mismatches += 1

    checked = (n_pixels + step - 1) // step
    if mismatches > checked * 0.01:  # allow up to 1 % mismatch (rounding)
        return False, (
            f"not grayscale: {mismatches}/{checked} sampled pixels "
            f"have R != G != B"
        )

    return True, f"grayscale verified ({checked} pixels sampled)"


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

def _open_serial_macos_safe(port: str, baudrate: int = 115200,
                            timeout: float = 2) -> "serial.Serial":
    """Open a serial port in a way that avoids the macOS carrier-detect
    hang.

    On macOS, ``serial.Serial(port)`` can block indefinitely inside the
    kernel waiting for the DCD signal.  The workaround is to open the
    file descriptor with ``O_NONBLOCK`` first (bypasses DCD wait), then
    clear the flag and configure the port with termios before handing
    the fd to pyserial."""
    import serial  # noqa: F811

    if platform.system() != "Darwin":
        return serial.Serial(port, baudrate, timeout=timeout)

    import fcntl, termios

    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    # Clear O_NONBLOCK so reads/writes block normally
    flags = fcntl.fcntl(fd, fcntl.F_GETFL)
    fcntl.fcntl(fd, fcntl.F_SETFL, flags & ~os.O_NONBLOCK)
    # Configure termios for raw mode
    attrs = termios.tcgetattr(fd)
    # cfmakeraw equivalent
    attrs[0] &= ~(termios.IGNBRK | termios.BRKINT | termios.PARMRK |
                   termios.ISTRIP | termios.INLCR | termios.IGNCR |
                   termios.ICRNL | termios.IXON)
    attrs[1] &= ~termios.OPOST
    attrs[2] &= ~(termios.CSIZE | termios.PARENB)
    attrs[2] |= termios.CS8
    attrs[3] &= ~(termios.ECHO | termios.ECHONL | termios.ICANON |
                   termios.ISIG | termios.IEXTEN)
    # VMIN=0, VTIME=timeout*10 (tenths of a second) for read timeout
    attrs[6][termios.VMIN] = 0
    attrs[6][termios.VTIME] = max(1, min(255, int(timeout * 10)))
    termios.tcsetattr(fd, termios.TCSANOW, attrs)

    # Wrap in a file object for pyserial
    ser = serial.Serial()
    ser.baudrate = baudrate
    ser.timeout = timeout
    ser.port = port
    # pyserial on POSIX stores the fd and creates abort pipes in open()
    # We need to set up the abort pipes ourselves
    ser.fd = fd
    ser.pipe_abort_read_r, ser.pipe_abort_read_w = os.pipe()
    ser.pipe_abort_write_r, ser.pipe_abort_write_w = os.pipe()
    ser.is_open = True
    return ser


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
        ser = _open_serial_macos_safe(port, 115200, timeout=2)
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

    def _capture_gray_to_temp(self) -> tuple[str, str]:
        """Capture a grayscale frame to a temp BMP, returning (path, stderr).

        Asserts that the capture succeeded."""
        fd, path = tempfile.mkstemp(suffix=".bmp")
        os.close(fd)
        self.addCleanup(lambda p=path: os.unlink(p) if os.path.exists(p) else None)  # type: ignore[attr-defined]
        ok, stderr = capture_frame_gray(self.device, path)
        self.assertTrue(ok, f"ffmpeg gray capture failed: {stderr[-300:]}")  # type: ignore[attr-defined]
        return path, stderr

    def _assert_valid_bmp(self, path: str) -> None:
        ok, reason = validate_bmp(path)
        self.assertTrue(ok, reason)  # type: ignore[attr-defined]

    def _assert_not_solid(self, path: str) -> None:
        self.assertFalse(is_solid_color(path), "frame is solid colour (corrupt)")  # type: ignore[attr-defined]


# ── Test cases ───────────────────────────────────────────────────────

class TestBuildAndFlash(unittest.TestCase):
    """Build the RP2350 firmware from source and flash it to the device.

    This class is named so that it sorts *before* all other ``Test*``
    classes (B < C < F < G < R < S < T), ensuring the remaining
    hardware-in-the-loop tests always exercise freshly built firmware.

    Skipped automatically when cmake is absent (CI without the Pico SDK)
    or when picotool cannot reach a connected device.
    """

    @unittest.skipUnless(has_cmake(), "cmake not found — skip firmware build")
    def test_build_and_flash(self):
        """Build firmware with cmake, flash via picotool, await USB enumeration."""
        ok, log = build_firmware()
        self.assertTrue(ok, f"Firmware build failed:\n{log[-3000:]}")

        if not has_picotool():
            self.skipTest("picotool not found — skipping flash step")

        ok, flash_log = flash_firmware()
        self.assertTrue(
            ok,
            f"picotool flash failed:\n{flash_log[-1000:]}",
        )

        enumerated = wait_for_enumeration(timeout=20.0)
        self.assertTrue(
            enumerated,
            "USB device (CDC port) did not appear within 20 s after flashing",
        )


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


class TestGrayCapture(unittest.TestCase, _CaptureMixin):
    """Capture using the Y800 (8-bit grayscale) UVC format.

    Verifies that:
      - ffmpeg can negotiate the gray pixel format with the device
      - the resulting image is genuinely grayscale (R == G == B)
      - the frame has real content (not solid colour)
    """

    device = UVC_DEVICE

    def test_gray_capture(self):
        """Basic grayscale capture produces a valid BMP."""
        path, _stderr = self._capture_gray_to_temp()
        self._assert_valid_bmp(path)

    def test_gray_is_grayscale(self):
        """Verify every pixel is truly gray (R == G == B)."""
        path, _stderr = self._capture_gray_to_temp()
        ok, reason = validate_bmp_gray(path)
        self.assertTrue(ok, reason)

    def test_gray_not_corrupt(self):
        """The grayscale frame is not solid colour."""
        path, _stderr = self._capture_gray_to_temp()
        self._assert_not_solid(path)

    @unittest.skipUnless(
        platform.system() == "Linux",
        "macOS AVFoundation does not support Y800 format negotiation",
    )
    def test_gray_format_negotiated(self):
        """Check ffmpeg's log to confirm the device delivered a gray stream.

        ffmpeg logs the input stream as e.g.
          Stream #0:0: Video: rawvideo (...), gray, 240x320
        We only inspect the *input* stream line (before 'Output #0')
        to make sure it is the *device* delivering gray, not ffmpeg
        converting colour to gray on the output side.

        This test is Linux-only because macOS AVFoundation does not
        recognise the Y800 GUID and always falls back to YUY2."""
        path, stderr = self._capture_gray_to_temp()

        # Extract only input-side stream lines (appear before 'Output #0')
        lines = stderr.splitlines()
        input_stream_lines: list[str] = []
        for ln in lines:
            if "Output #0" in ln:
                break  # stop before output section
            if "Stream #" in ln and "Video:" in ln:
                input_stream_lines.append(ln)

        self.assertTrue(
            input_stream_lines,
            "no input 'Stream #...' line found in ffmpeg output",
        )
        got_gray = any("gray" in ln.lower() for ln in input_stream_lines)
        self.assertTrue(
            got_gray,
            f"device did not negotiate gray format; input stream: "
            f"{input_stream_lines[0].strip()!r}",
        )


# ── CDC GRAB helpers ─────────────────────────────────────────────────

def _cdc_grab_worker(port: str, queue: multiprocessing.Queue) -> None:
    """Child-process worker that sends GRAB over CDC and reads the
    grayscale frame back.

    Puts ``("ok", width, height, data_bytes)`` or ``("error", msg)``
    into *queue*."""
    try:
        import serial  # noqa: F811
    except ImportError:
        queue.put(("error", "pyserial not installed"))
        return

    try:
        ser = _open_serial_macos_safe(port, 115200, timeout=5)
    except Exception as exc:
        queue.put(("error", f"cannot open {port}: {exc}"))
        return

    try:
        # Drain stale data
        ser.reset_input_buffer()
        time.sleep(0.2)
        ser.reset_input_buffer()

        # Send command
        ser.write(b"GRAB\n")
        ser.flush()

        # Read lines until IMG header (skip interleaved printf output)
        deadline = time.monotonic() + 10.0
        header_line: str | None = None
        while time.monotonic() < deadline:
            raw = ser.readline()
            if not raw:
                continue
            text = raw.decode("ascii", errors="replace").strip()
            if text.startswith("IMG:"):
                header_line = text
                break

        if not header_line:
            queue.put(("error", "no IMG header received within timeout"))
            return

        parts = header_line.split(":")
        if len(parts) < 4:
            queue.put(("error", f"malformed header: {header_line!r}"))
            return
        width = int(parts[1])
        height = int(parts[2])
        size = int(parts[3])

        # Read raw pixel bytes — use os.read() directly on the fd
        # because pyserial's read(n) waits for exactly n bytes which
        # is slow when CDC sends small packets.
        data = b""
        while len(data) < size and time.monotonic() < deadline:
            remaining = size - len(data)
            tleft = max(0.1, deadline - time.monotonic())
            try:
                ready, _, _ = select.select([ser.fd], [], [], tleft)
            except (ValueError, OSError):
                break
            if not ready:
                break
            chunk = os.read(ser.fd, min(remaining, 65536))
            if not chunk:
                break
            data += chunk

        if len(data) != size:
            queue.put(("error", f"incomplete data: {len(data)}/{size}"))
            return

        queue.put(("ok", width, height, data))

    finally:
        ser.close()


def _cdc_grab(port: str, timeout: float = 15.0) -> tuple[str, ...]:
    """High-level wrapper around :func:`_cdc_grab_worker`.

    Returns ``("ok", width, height, data)`` or
    ``("error", message)`` or ``("skip", reason)``."""
    queue: multiprocessing.Queue = multiprocessing.Queue()
    proc = multiprocessing.Process(target=_cdc_grab_worker, args=(port, queue))
    proc.start()

    # Must drain the queue BEFORE proc.join() to avoid deadlock:
    # the worker's queue.put() of ~77 KB blocks on the pipe buffer
    # (~16 KB on macOS) and proc.join() waits for the worker to exit.
    result = None
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            result = queue.get(timeout=0.5)
            break
        except Exception:          # queue.Empty
            if not proc.is_alive():
                break

    proc.join(timeout=2)
    if proc.is_alive():
        proc.terminate()
        proc.join(timeout=2)
        if proc.is_alive():
            proc.kill()
            proc.join()

    if result is None:
        return ("skip", f"{port} GRAB blocked for {timeout}s")

    return result


def _save_pgm(path: str, width: int, height: int, data: bytes) -> None:
    """Write raw grayscale data as a PGM (P5) file."""
    with open(path, "wb") as f:
        f.write(f"P5\n{width} {height}\n255\n".encode("ascii"))
        f.write(data)


def _is_solid_bytes(data: bytes, threshold: int = 8) -> bool:
    """Return True if all byte values are within *threshold* of each other."""
    if len(data) < 100:
        return True
    ref = data[0]
    return all(abs(b - ref) <= threshold for b in data[:5000])


class TestGrayGrab(unittest.TestCase):
    """Capture the on-device grayscale (quirc) buffer via the CDC GRAB
    command and validate the image.

    This tests the actual ``camera_to_quirc`` output — the same pixels
    that the QR decoder sees — without relying on UVC format negotiation.
    """

    def _grab(self) -> tuple[int, int, bytes]:
        """Send GRAB and return ``(width, height, data)``.

        Skips the test if the serial port is unavailable."""
        port = _find_cdc_port()
        self.assertIsNotNone(port, "no CDC serial port found")
        assert port is not None

        result = _cdc_grab(port)

        if result[0] == "skip":
            self.skipTest(result[1])
        self.assertNotEqual(result[0], "error", result[1])

        _, width, height, data = result
        return width, height, data

    def test_grab_capture(self):
        """GRAB returns data with the expected dimensions."""
        width, height, data = self._grab()
        self.assertEqual(width, FRAME_W)
        self.assertEqual(height, FRAME_H)
        self.assertEqual(len(data), FRAME_W * FRAME_H)

    def test_grab_not_corrupt(self):
        """The grabbed grayscale frame is not a solid-colour blank."""
        _w, _h, data = self._grab()
        self.assertFalse(
            _is_solid_bytes(data),
            "GRAB frame is solid colour (corrupt or blank)",
        )

    def test_grab_save_pgm(self):
        """GRAB data can be saved as a valid PGM image file."""
        width, height, data = self._grab()
        fd, path = tempfile.mkstemp(suffix=".pgm")
        os.close(fd)
        self.addCleanup(lambda p=path: os.unlink(p) if os.path.exists(p) else None)
        _save_pgm(path, width, height, data)
        sz = os.path.getsize(path)
        # PGM header + pixel data
        expected_min = width * height
        self.assertGreater(sz, expected_min, "PGM file too small")
        print(f"    Saved {sz}-byte PGM to {path}")


# ── Entry point ──────────────────────────────────────────────────────

if __name__ == "__main__":
    unittest.main(verbosity=2)

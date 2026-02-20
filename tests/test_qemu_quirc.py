#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""
QEMU Cortex-M33 quirc decode tests.

Builds a bare-metal ELF that runs quirc on grab_qr.bmp inside
QEMU's MPS2-AN505 machine (Cortex-M33 with DSP + FPU) and checks
that the QR code is decoded successfully.

Requirements (system):
    cmake               – CMake 3.20+
    arm-none-eabi-gcc   – ARM cross-compiler
    qemu-system-arm     – QEMU ARM emulator

Build manually:
    cmake -B tests/qemu_m33/build/arm -S tests/qemu_m33 \\
          -DCMAKE_TOOLCHAIN_FILE=tests/qemu_m33/toolchain-arm-m33.cmake
    cmake --build tests/qemu_m33/build/arm

Run:
    python tests/test_qemu_quirc.py            # all tests
    python tests/test_qemu_quirc.py -k native  # native-only
    python tests/test_qemu_quirc.py -k qemu    # qemu-only
"""

import os
import shutil
import subprocess
import sys
import unittest

# Ensure tests/ is on sys.path regardless of the runner's cwd.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from build_helpers import has_tool

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
QEMU_DIR  = os.path.join(TESTS_DIR, "qemu_m33")


def _cmake_clean() -> None:
    """Remove the CMake build tree for tests/qemu_m33."""
    import shutil as _shutil
    _shutil.rmtree(os.path.join(QEMU_DIR, "build"), ignore_errors=True)


def _cmake_build(mode: str) -> str:
    """
    Configure and build via CMake, then (for native) run the binary.

    mode: "arm"    – cross-compiled bare-metal ELF (QEMU target)
          "native" – host build, binary run, output returned

    Returns combined stdout + stderr of all sub-commands.
    """
    build_dir = os.path.join(QEMU_DIR, "build", mode)

    # --- Configure ---
    configure_cmd = ["cmake", "-B", build_dir, "-S", QEMU_DIR]
    if mode == "arm":
        toolchain = os.path.join(QEMU_DIR, "toolchain-arm-m33.cmake")
        configure_cmd += ["-DCMAKE_TOOLCHAIN_FILE=" + toolchain]

    result = subprocess.run(
        configure_cmd,
        capture_output=True, text=True, timeout=60,
    )
    out = result.stdout + "\n" + result.stderr
    if result.returncode != 0:
        return out

    # --- Build ---
    result = subprocess.run(
        ["cmake", "--build", build_dir],
        capture_output=True, text=True, timeout=120,
    )
    out += result.stdout + "\n" + result.stderr
    if result.returncode != 0:
        return out

    # --- Native: copy BMP and run the executable ---
    if mode == "native":
        bmp_src = os.path.join(TESTS_DIR, "grab_qr.bmp")
        bmp_dst = os.path.join(QEMU_DIR, "grab_qr.bmp")
        try:
            shutil.copy2(bmp_src, bmp_dst)
        except FileNotFoundError:
            pass  # binary will report the missing file

        exe = os.path.join(build_dir, "test_quirc_native")
        result = subprocess.run(
            [exe],
            capture_output=True, text=True, timeout=30,
            cwd=QEMU_DIR,
        )
        out += result.stdout + "\n" + result.stderr

    return out


class TestNativeQuirc(unittest.TestCase):
    """Build and run quirc natively (host compiler) as a sanity check."""

    @classmethod
    def setUpClass(cls):
        _cmake_clean()

    def test_native_decode(self):
        """quirc decodes grab_qr.bmp on the host."""
        out = _cmake_build("native")
        self.assertIn("Codes detected:", out,
                       f"Missing detection output.\n{out}")
        self.assertIn("PASS", out, f"Native test did not PASS.\n{out}")


@unittest.skipUnless(
    has_tool("arm-none-eabi-gcc"),
    "arm-none-eabi-gcc not found — skip QEMU tests",
)
@unittest.skipUnless(
    has_tool("qemu-system-arm"),
    "qemu-system-arm not found — skip QEMU tests",
)
class TestQemuQuirc(unittest.TestCase):
    """Build the Cortex-M33 ELF and run it in QEMU (UART output)."""

    @classmethod
    def setUpClass(cls):
        # Build the ELF via CMake (ARM cross-compiled)
        out = _cmake_build("arm")
        if "error:" in out.lower():
            raise RuntimeError(f"ARM build failed:\n{out}")

    def _run_qemu(self) -> str:
        """Launch QEMU and return its console output."""
        elf = os.path.join(QEMU_DIR, "build", "arm", "test_quirc.elf")
        self.assertTrue(os.path.isfile(elf), f"ELF not found: {elf}")

        # BMP is embedded in the ELF — no file copy needed.
        # Use gtimeout (or timeout) because QEMU won't exit on its own;
        # the test_exit() function loops with WFI after printing output.
        timeout_cmd = shutil.which("gtimeout") or shutil.which("timeout")
        cmd = [
            "qemu-system-arm",
            "-machine", "mps2-an505",
            "-cpu", "cortex-m33",
            "-nographic",
            "-no-reboot",
            "-kernel", elf,
        ]
        if timeout_cmd:
            cmd = [timeout_cmd, "10"] + cmd

        result = subprocess.run(
            cmd,
            capture_output=True, text=True, timeout=15,
            cwd=QEMU_DIR,
            stdin=subprocess.DEVNULL,
        )
        return result.stdout + "\n" + result.stderr

    def test_qemu_decode(self):
        """quirc decodes grab_qr.bmp on emulated Cortex-M33."""
        out = self._run_qemu()
        self.assertIn("Codes detected:", out, f"No detection output.\n{out}")
        self.assertIn("PASS", out, f"QEMU test did not PASS.\n{out}")
        self.assertNotIn("FAIL", out, f"QEMU test reported FAIL.\n{out}")

    def test_qemu_payload(self):
        """Decoded payload is a non-empty string."""
        out = self._run_qemu()
        self.assertIn("Payload:", out, f"No payload in output.\n{out}")
        # Extract payload line
        for line in out.splitlines():
            if line.startswith("Payload:"):
                payload = line.split(":", 1)[1].strip()
                self.assertTrue(len(payload) > 0, "Payload is empty")
                break


if __name__ == "__main__":
    unittest.main()

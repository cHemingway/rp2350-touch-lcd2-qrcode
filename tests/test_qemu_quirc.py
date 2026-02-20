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

from build_helpers import (
    has_tool, QEMU_DIR, TESTS_DIR,
    qemu_cmake_build, qemu_cmake_clean, run_qemu_elf,
)


def _cmake_build_quirc(mode: str) -> str:
    """Configure, build, and (for native) run the quirc test binary."""
    out = qemu_cmake_build(mode)

    if mode == "native":
        # Copy BMP fixture and run the host binary
        bmp_src = os.path.join(TESTS_DIR, "grab_qr.bmp")
        bmp_dst = os.path.join(QEMU_DIR, "grab_qr.bmp")
        try:
            shutil.copy2(bmp_src, bmp_dst)
        except FileNotFoundError:
            pass  # binary will report the missing file

        exe = os.path.join(QEMU_DIR, "build", "native", "test_quirc_native")
        result = subprocess.run(
            [exe], capture_output=True, text=True, timeout=30, cwd=QEMU_DIR,
        )
        out += result.stdout + "\n" + result.stderr

    return out


class TestNativeQuirc(unittest.TestCase):
    """Build and run quirc natively (host compiler) as a sanity check."""

    @classmethod
    def setUpClass(cls):
        qemu_cmake_clean()

    def test_native_decode(self):
        """quirc decodes grab_qr.bmp on the host."""
        out = _cmake_build_quirc("native")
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
        out = _cmake_build_quirc("arm")
        if "error:" in out.lower():
            raise RuntimeError(f"ARM build failed:\n{out}")

    def _run_qemu(self) -> str:
        """Launch QEMU and return its console output."""
        return run_qemu_elf("test_quirc.elf")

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

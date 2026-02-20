#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""
QEMU Cortex-M33 RGB565→grayscale conversion tests.

Tests the SIMD-optimised rgb565_to_gray() against the scalar reference
both natively (host compiler) and on emulated Cortex-M33 (QEMU).

Requirements:
    cmake, arm-none-eabi-gcc, qemu-system-arm  (same as test_qemu_quirc.py)

Run:
    uv run tests/test_rgb565_gray.py            # all tests
    uv run tests/test_rgb565_gray.py -k native  # native only
    uv run tests/test_rgb565_gray.py -k qemu    # QEMU only
"""

import os
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_helpers import has_tool

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
QEMU_DIR  = os.path.join(TESTS_DIR, "qemu_m33")


def _cmake_build(mode: str) -> str:
    """Configure + build the qemu_m33 test suite for *mode* ('arm' | 'native')."""
    build_dir = os.path.join(QEMU_DIR, "build", mode)

    configure_cmd = ["cmake", "-B", build_dir, "-S", QEMU_DIR]
    if mode == "arm":
        toolchain = os.path.join(QEMU_DIR, "toolchain-arm-m33.cmake")
        configure_cmd += ["-DCMAKE_TOOLCHAIN_FILE=" + toolchain]

    result = subprocess.run(configure_cmd, capture_output=True, text=True, timeout=60)
    out = result.stdout + "\n" + result.stderr
    if result.returncode != 0:
        return out

    result = subprocess.run(
        ["cmake", "--build", build_dir],
        capture_output=True, text=True, timeout=120,
    )
    out += result.stdout + "\n" + result.stderr
    return out


def _run_native_binary(name: str) -> str:
    """Build the native test suite and run binary *name*."""
    build_out = _cmake_build("native")
    exe = os.path.join(QEMU_DIR, "build", "native", name)
    if not os.path.isfile(exe):
        return build_out + f"\nERROR: {exe} not found"

    result = subprocess.run(
        [exe], capture_output=True, text=True, timeout=30, cwd=QEMU_DIR,
    )
    return build_out + result.stdout + "\n" + result.stderr


def _run_qemu_elf(name: str) -> str:
    """Run an ARM ELF in QEMU MPS2-AN505 and return combined output."""
    elf = os.path.join(QEMU_DIR, "build", "arm", name)
    if not os.path.isfile(elf):
        build_out = _cmake_build("arm")
        if not os.path.isfile(elf):
            return build_out + f"\nERROR: {elf} not found after build"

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


# ── Native tests ──────────────────────────────────────────────────

class TestNativeRgb565Gray(unittest.TestCase):
    """Build and run the RGB565→gray test natively (host compiler)."""

    def test_native_pass(self):
        """Scalar conversion matches expected values on host."""
        out = _run_native_binary("test_rgb565_gray_native")
        self.assertIn("PASS", out, f"Native test did not PASS.\n{out}")
        self.assertNotIn("FAIL", out, f"Native test reported FAIL.\n{out}")


# ── QEMU tests ───────────────────────────────────────────────────

@unittest.skipUnless(
    has_tool("arm-none-eabi-gcc"),
    "arm-none-eabi-gcc not found — skip QEMU tests",
)
@unittest.skipUnless(
    has_tool("qemu-system-arm"),
    "qemu-system-arm not found — skip QEMU tests",
)
class TestQemuRgb565Gray(unittest.TestCase):
    """Run the RGB565→gray test on Cortex-M33 in QEMU (SMLAD SIMD path)."""

    @classmethod
    def setUpClass(cls):
        out = _cmake_build("arm")
        if "error:" in out.lower():
            raise RuntimeError(f"ARM build failed:\n{out}")

    def _run(self) -> str:
        return _run_qemu_elf("test_rgb565_gray.elf")

    def test_qemu_pass(self):
        """All conversion tests pass on emulated Cortex-M33."""
        out = self._run()
        self.assertIn("PASS", out, f"QEMU test did not PASS.\n{out}")
        self.assertNotIn("FAIL", out, f"QEMU test reported FAIL.\n{out}")

    def test_qemu_simd_scalar_match(self):
        """SIMD and scalar produce identical results on M33."""
        out = self._run()
        self.assertIn("Test 2:", out, f"Missing test 2 output.\n{out}")
        self.assertNotIn("mismatches", out,
                         f"SIMD/scalar mismatch detected.\n{out}")

    def test_qemu_benchmark_present(self):
        """Benchmark output is emitted and SIMD cycle count is present."""
        out = self._run()
        self.assertIn("SIMD:", out, f"No SIMD benchmark output.\n{out}")
        self.assertIn("Scalar:", out, f"No scalar benchmark output.\n{out}")
        self.assertIn("Speedup:", out, f"No speedup metric.\n{out}")


if __name__ == "__main__":
    unittest.main()

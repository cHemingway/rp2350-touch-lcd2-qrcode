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
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_helpers import (
    has_tool, qemu_cmake_build, run_native_test, run_qemu_elf,
)


# ── Native tests ──────────────────────────────────────────────────

class TestNativeRgb565Gray(unittest.TestCase):
    """Build and run the RGB565→gray test natively (host compiler)."""

    def test_native_pass(self):
        """Scalar conversion matches expected values on host."""
        out = run_native_test("test_rgb565_gray_native")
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
        out = qemu_cmake_build("arm")
        if "error:" in out.lower():
            raise RuntimeError(f"ARM build failed:\n{out}")

    def _run(self) -> str:
        return run_qemu_elf("test_rgb565_gray.elf")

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

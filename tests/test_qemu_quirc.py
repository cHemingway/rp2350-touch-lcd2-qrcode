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
    arm-none-eabi-gcc   – ARM cross-compiler
    qemu-system-arm     – QEMU ARM emulator

Run:
    python tests/test_qemu_quirc.py            # all tests
    python tests/test_qemu_quirc.py -k native  # native-only
    python tests/test_qemu_quirc.py -k qemu    # qemu-only
"""

import os
import shutil
import subprocess
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
QEMU_DIR  = os.path.join(TESTS_DIR, "qemu_m33")


def _has_tool(name: str) -> bool:
    return shutil.which(name) is not None


def _make(target: str = "", clean: bool = False) -> str:
    """Run a make target inside tests/qemu_m33 and return combined output."""
    if clean:
        subprocess.run(
            ["make", "-C", QEMU_DIR, "clean"],
            capture_output=True, timeout=30,
        )
    result = subprocess.run(
        ["make", "-C", QEMU_DIR, target] if target else ["make", "-C", QEMU_DIR],
        capture_output=True, text=True, timeout=120,
    )
    return result.stdout + "\n" + result.stderr


class TestNativeQuirc(unittest.TestCase):
    """Build and run quirc natively (host compiler) as a sanity check."""

    @classmethod
    def setUpClass(cls):
        _make(clean=True)

    def test_native_decode(self):
        """quirc decodes grab_qr.bmp on the host."""
        out = _make("native")
        self.assertIn("Codes detected:", out,
                       f"Missing detection output.\n{out}")
        self.assertIn("PASS", out, f"Native test did not PASS.\n{out}")


@unittest.skipUnless(
    _has_tool("arm-none-eabi-gcc"),
    "arm-none-eabi-gcc not found — skip QEMU tests",
)
@unittest.skipUnless(
    _has_tool("qemu-system-arm"),
    "qemu-system-arm not found — skip QEMU tests",
)
class TestQemuQuirc(unittest.TestCase):
    """Build the Cortex-M33 ELF and run it in QEMU (UART output)."""

    @classmethod
    def setUpClass(cls):
        # Build the ELF (reuses objects if already compiled by native test)
        out = _make()
        if "error:" in out.lower():
            raise RuntimeError(f"ARM build failed:\n{out}")

    def _run_qemu(self) -> str:
        """Launch QEMU and return its console output."""
        elf = os.path.join(QEMU_DIR, "build", "test_quirc.elf")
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

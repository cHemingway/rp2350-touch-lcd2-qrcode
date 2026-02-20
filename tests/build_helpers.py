"""build_helpers.py – Shared build, flash, and tool-detection utilities.

Used by test_uvc_capture.py (hardware-in-the-loop) and
test_qemu_quirc.py (QEMU-based quirc tests) to avoid duplicating
cmake/picotool logic across test files.
"""

import glob
import os
import platform
import shutil
import subprocess
import time

# ── Repository / build paths ─────────────────────────────────────────

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT  = os.path.dirname(TESTS_DIR)
BUILD_DIR  = os.path.join(REPO_ROOT, "build")
MAIN_UF2   = os.path.join(BUILD_DIR, "main.uf2")
MAIN_ELF   = os.path.join(BUILD_DIR, "main.elf")

# ── Pico SDK tool resolution ─────────────────────────────────────────

_PICO_SDK_HOME = os.path.join(os.path.expanduser("~"), ".pico-sdk")


def _find_pico_tool(name: str, sdk_subpath: str) -> str:
    """Return a usable path for a Pico SDK tool.

    Checks the system PATH first (so a user-installed binary wins),
    then falls back to the SDK-managed location under ``~/.pico-sdk``.
    If neither exists the bare *name* is returned so callers get a
    meaningful error when they try to execute it.
    """
    sys_path = shutil.which(name)
    if sys_path:
        return sys_path
    sdk_path = os.path.join(_PICO_SDK_HOME, sdk_subpath)
    if os.path.isfile(sdk_path):
        return sdk_path
    return name


PICOTOOL = _find_pico_tool(
    "picotool",
    "picotool/2.0.0/picotool/picotool",
)
NINJA = _find_pico_tool(
    "ninja",
    "ninja/v1.12.1/ninja",
)

# ── Tool detection ────────────────────────────────────────────────────


def has_tool(name: str) -> bool:
    """Return True if *name* resolves to an executable on PATH."""
    return shutil.which(name) is not None


def has_cmake() -> bool:
    return has_tool("cmake")


def has_picotool() -> bool:
    return os.path.isfile(PICOTOOL) or has_tool("picotool")


# ── Firmware build ────────────────────────────────────────────────────


def cmake_configure(
    build_dir: str,
    src_dir: str,
    *,
    board: str = "pico2",
    extra_args: list[str] | None = None,
) -> tuple[bool, str]:
    """Run ``cmake -B build_dir -S src_dir``.

    Returns ``(success, combined_stdout_stderr)``."""
    cmd = [
        "cmake", "-B", build_dir, "-S", src_dir,
        f"-DPICO_BOARD={board}",
    ]
    if extra_args:
        cmd.extend(extra_args)
    result = subprocess.run(
        cmd, capture_output=True, text=True, timeout=120,
    )
    return result.returncode == 0, result.stdout + "\n" + result.stderr


def cmake_build(
    build_dir: str,
    *,
    target: str | None = None,
    jobs: int | None = None,
) -> tuple[bool, str]:
    """Run ``cmake --build build_dir``.

    Returns ``(success, combined_stdout_stderr)``."""
    cmd = ["cmake", "--build", build_dir]
    if target:
        cmd += ["--target", target]
    if jobs:
        cmd += ["--parallel", str(jobs)]
    result = subprocess.run(
        cmd, capture_output=True, text=True, timeout=300,
    )
    return result.returncode == 0, result.stdout + "\n" + result.stderr


def build_firmware(
    *,
    board: str = "pico2",
    reconfigure: bool = False,
) -> tuple[bool, str]:
    """Configure (if needed) and build the main RP2350 firmware.

    Skips the cmake configure step when ``build/build.ninja`` already
    exists, unless *reconfigure* is True.

    Returns ``(success, combined_log)``."""
    log_parts: list[str] = []

    needs_configure = reconfigure or not os.path.isfile(
        os.path.join(BUILD_DIR, "build.ninja")
    )

    if needs_configure:
        ok, out = cmake_configure(BUILD_DIR, REPO_ROOT, board=board)
        log_parts.append(out)
        if not ok:
            return False, "\n".join(log_parts)

    ok, out = cmake_build(BUILD_DIR)
    log_parts.append(out)
    return ok, "\n".join(log_parts)


# ── Firmware flash ────────────────────────────────────────────────────


def flash_firmware(
    uf2: str = MAIN_UF2,
    *,
    timeout: float = 30.0,
) -> tuple[bool, str]:
    """Flash *uf2* to the connected device via picotool.

    Returns ``(success, output)``."""
    cmd = [PICOTOOL, "load", uf2, "-fx"]
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
        )
        out = result.stdout + "\n" + result.stderr
        return result.returncode == 0, out
    except subprocess.TimeoutExpired:
        return False, f"picotool timed out after {timeout}s"
    except FileNotFoundError:
        return False, f"picotool not found: {PICOTOOL!r}"


# ── Post-flash USB enumeration wait ──────────────────────────────────


def _find_cdc_port() -> str | None:
    """Return the path to the first CDC serial port, or None."""
    if platform.system() == "Darwin":
        ports = glob.glob("/dev/cu.usbmodem*")
        return ports[0] if ports else None
    # Linux: first ttyACM device
    acms = sorted(glob.glob("/dev/ttyACM*"))
    return acms[0] if acms else None


def wait_for_enumeration(
    *,
    timeout: float = 20.0,
    poll_interval: float = 1.0,
) -> bool:
    """Block until the firmware is running and its CDC port has appeared.

    Uses the presence of a ``/dev/cu.usbmodem*`` (macOS) or
    ``/dev/ttyACM*`` (Linux) node as a proxy for "device is up".

    Returns True when the port appears, False on timeout."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _find_cdc_port() is not None:
            return True
        time.sleep(poll_interval)
    return False


# ── Combined convenience entry-point ─────────────────────────────────


def build_and_flash(
    *,
    board: str = "pico2",
    reconfigure: bool = False,
    wait: bool = True,
    enum_timeout: float = 20.0,
) -> tuple[bool, str]:
    """Build the firmware, flash it, and (optionally) wait for USB.

    Returns ``(success, log_output)``."""
    ok, log = build_firmware(board=board, reconfigure=reconfigure)
    if not ok:
        return False, f"Build failed:\n{log}"

    if not os.path.isfile(MAIN_UF2):
        return False, f"UF2 not found after build: {MAIN_UF2}"

    ok, flash_log = flash_firmware()
    log = log + "\n" + flash_log
    if not ok:
        return False, f"Flash failed:\n{log}"

    if wait:
        if not wait_for_enumeration(timeout=enum_timeout):
            return False, (
                f"Device did not appear within {enum_timeout}s after flash\n{log}"
            )

    return True, log

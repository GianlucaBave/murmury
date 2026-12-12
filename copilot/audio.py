"""Audio sources: float32, mono, 16 kHz audio from the platform's helper.

Every platform has a helper with the same contract: raw float32 samples on stdout, status on stderr.
macOS: audiotap/audiotap (ScreenCaptureKit). Windows: audiotap/audiotap.exe (WASAPI loopback, #87).
`open_source(name)` starts the helper, yields its audio in chunks and always stops it on the way out.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16_000
FRAME = 480  # 30 ms
# inside the packaged app the helper sits in the bundle's resources; from source, next to the code
_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
AUDIOTAP = _ROOT / "audiotap" / ("audiotap.exe" if sys.platform == "win32" else "audiotap")


class AudioHelperError(RuntimeError):
    """Raised when the audiotap helper binary is missing or cannot be executed."""


def _helper_display_path() -> str:
    try:
        return AUDIOTAP.relative_to(_ROOT).as_posix()
    except ValueError:
        return AUDIOTAP.name


def _start_audiotap(source: str) -> subprocess.Popen:
    try:
        return subprocess.Popen([str(AUDIOTAP), source], stdout=subprocess.PIPE)
    except FileNotFoundError as error:
        raise AudioHelperError(
            f"Audio helper not found ({_helper_display_path()}): build it first (see CONTRIBUTING.md)"
        ) from error
    except PermissionError as error:
        raise AudioHelperError(
            f"Audio helper is not executable ({_helper_display_path()}): "
            "check permissions or rebuild it (see CONTRIBUTING.md)"
        ) from error


@contextmanager
def open_source(name: str = "system", chunk_frames: int = 3) -> Iterator[Iterator[np.ndarray]]:
    """Start the helper for `name` ("system" or "mic") and yield an iterator of float32 chunks of
    `chunk_frames` 30 ms frames. The helper is stopped on normal exit, early break or exception."""
    tap = _start_audiotap(name)
    assert tap.stdout is not None
    chunk_bytes = FRAME * 4 * chunk_frames

    def chunks() -> Iterator[np.ndarray]:
        while chunk := tap.stdout.read(chunk_bytes):
            yield np.frombuffer(chunk, dtype=np.float32)

    try:
        yield chunks()
    finally:
        try:
            tap.terminate()
        except OSError:
            pass

"""PCM helpers and a thread-safe playback FIFO for the terminal mic client."""

from __future__ import annotations

import threading

import numpy as np


def float_to_pcm16(samples: np.ndarray) -> bytes:
    """float32 [-1, 1] → little-endian int16 bytes."""
    clipped = np.clip(samples, -1.0, 1.0)
    return (clipped * 32767.0).astype("<i2").tobytes()


def pcm16_to_float(data: bytes) -> np.ndarray:
    return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0


class PlaybackBuffer:
    """FIFO of 24 kHz PCM. `read(n)` zero-fills so the output stream never underruns;
    `flush()` is the `interrupted` handler."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self._lock = threading.Lock()

    def append(self, data: bytes) -> None:
        with self._lock:
            self._buf.extend(data)

    def flush(self) -> int:
        with self._lock:
            n = len(self._buf)
            self._buf.clear()
            return n

    def read(self, nbytes: int) -> bytes:
        with self._lock:
            chunk = bytes(self._buf[:nbytes])
            del self._buf[:nbytes]
        return chunk + b"\x00" * (nbytes - len(chunk))

    def __len__(self) -> int:
        with self._lock:
            return len(self._buf)

"""Stdin line reader for the run shell.

A daemon thread blocks on `readline()` while the render loop keeps drawing; the loop
drains the queue once per tick. No dependency, no async, and a closed or empty stream
simply yields nothing forever instead of spinning.
"""

from __future__ import annotations

import queue
import threading
from typing import TextIO


class LineReader:
    def __init__(self, stream: TextIO) -> None:
        self._stream = stream
        self._queue: queue.Queue[str] = queue.Queue()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._pump, name="dropdeck-stdin", daemon=True)
        self._thread.start()

    def _pump(self) -> None:
        while not self._stop.is_set():
            try:
                line = self._stream.readline()
            except Exception:
                return
            if not line:  # EOF: the stream will never produce more
                return
            text = line.strip()
            if text:
                self._queue.put(text)

    def poll(self) -> str | None:
        try:
            return self._queue.get_nowait()
        except queue.Empty:
            return None

    def stop(self) -> None:
        self._stop.set()
        try:
            self._stream.close()
        except Exception:
            pass

"""Terminal progress line with a spinner when stderr is a TTY."""

from __future__ import annotations

import sys
import threading

_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


class Status:
    """Show the current step. Animates on a terminal and prints lines otherwise."""

    def __init__(self, interactive: bool | None = None) -> None:
        self.interactive = sys.stderr.isatty() if interactive is None else interactive
        self._message = ""
        self._active = False
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def __enter__(self) -> Status:
        if self.interactive:
            sys.stderr.write("\x1b[?25l")
            sys.stderr.flush()
            self._thread = threading.Thread(target=self._spin, name="dd-preview-status", daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *args: object) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
            self._thread = None
        if self.interactive:
            with self._lock:
                sys.stderr.write("\r\x1b[2K\x1b[?25h")
                sys.stderr.flush()

    def update(self, message: str) -> None:
        with self._lock:
            self._message = message
            self._active = True
        if not self.interactive:
            print(message, flush=True)

    def finish(self, message: str, *, error: bool = False) -> None:
        with self._lock:
            self._active = False
            if self.interactive:
                sys.stderr.write("\r\x1b[2K")
                sys.stderr.flush()
        print(message, file=sys.stderr if error else sys.stdout, flush=True)

    def _spin(self) -> None:
        frame = 0
        while not self._stop.is_set():
            with self._lock:
                if self._active and self._message:
                    sys.stderr.write(f"\r{_FRAMES[frame % len(_FRAMES)]} {self._message}\x1b[K")
                    sys.stderr.flush()
                    frame += 1
            self._stop.wait(0.08)

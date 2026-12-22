"""Desktop entry point. The headless commands never import Qt."""

import signal
import sys
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from .theme import apply_theme
from .window import ConverterWindow


def launch(paths: list[Path], target: str | None = None) -> int:
    app = QApplication(sys.argv[:1])
    app.setApplicationName("ROM Format Converter")
    apply_theme(app)
    window = ConverterWindow(paths, target)
    window.show()

    # Qt owns the main loop. Wake Python regularly and request cooperative
    # shutdown outside the signal handler, after outstanding I/O has stopped.
    interrupted = False

    def interrupt(*_) -> None:
        nonlocal interrupted
        interrupted = True

    def poll() -> None:
        if interrupted:
            if window.worker is None:
                app.exit(130)
            else:
                window.stop()

    timer = QTimer()
    timer.timeout.connect(poll)
    previous = {sig: signal.signal(sig, interrupt) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        timer.start(250)
        return app.exec()
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)

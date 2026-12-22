"""One worker per operation. Only immutable job data crosses the Qt thread boundary."""

from pathlib import Path
from threading import Event

from PySide6.QtCore import QThread, Signal

from ..core import Options, Registry, Result, Selection, trash_original


class Worker(QThread):
    error = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.cancel = Event()

    def run(self) -> None:
        try:
            self.work()
        except Exception as exc:
            # Do not let a worker exception look like successful completion.
            self.error.emit(f"{type(exc).__name__}: {exc}")

    def work(self) -> None:
        raise NotImplementedError


class InspectWorker(Worker):
    inspected = Signal(object)

    def __init__(self, registry: Registry, paths: list[Path]) -> None:
        super().__init__()
        self.registry = registry
        self.paths = paths

    def work(self) -> None:
        for path in self.paths:
            if self.cancel.is_set():
                break
            self.inspected.emit(self.registry.inspect(path, self.cancel))


class BatchWorker(Worker):
    progress = Signal(int, str, str)
    log = Signal(str)
    finished_row = Signal(int, object)

    def __init__(
        self, registry: Registry, jobs: list[tuple[Selection, str]], options: Options
    ) -> None:
        super().__init__()
        self.registry = registry
        self.jobs = jobs
        self.options = options

    def work(self) -> None:
        for index, (selection, target) in enumerate(self.jobs):
            if self.cancel.is_set():
                result = Result(selection.source, "Cancelled", "Batch stopped before this file")
            else:
                result = self.registry.run(
                    selection,
                    target or None,
                    self.options,
                    self.cancel,
                    log=self.log.emit,
                    progress=lambda phase, detail, i=index: self.progress.emit(i, phase, detail),
                )
            self.finished_row.emit(index, result)


class TrashWorker(Worker):
    moved = Signal(int)

    def __init__(self, index: int, result: Result) -> None:
        super().__init__()
        self.index = index
        self.result = result

    def work(self) -> None:
        trash_original(self.result)
        self.moved.emit(self.index)

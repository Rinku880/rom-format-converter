"""One local, sequential conversion queue for every registered backend."""

from __future__ import annotations

import re
import time
from collections import Counter
from pathlib import Path

from PySide6.QtCore import QMimeData, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QDragEnterEvent, QDropEvent, QFontDatabase
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from ..backends import default_registry
from ..core import Options, Registry, Result, Retention, Selection
from .queue import Queue
from .theme import button, icon, label, row
from .workers import BatchWorker, InspectWorker, TrashWorker, Worker


def format_size(size: int) -> str:
    for unit, scale in (("GiB", 2**30), ("MiB", 2**20), ("KiB", 2**10)):
        if size >= scale:
            return f"{size / scale:.2f} {unit}"
    return f"{size} B"


class Logs(QDialog):
    def __init__(self, owner: QWidget) -> None:
        super().__init__(owner)
        self.setWindowTitle("Conversion logs")
        self.resize(800, 450)
        layout = QVBoxLayout(self)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.text.setMaximumBlockCount(20000)
        layout.addWidget(self.text)
        bar = row()
        self.copy = button("Copy logs")
        self.copy.clicked.connect(self.copy_logs)
        bar.addWidget(self.copy)
        bar.addStretch()
        done = button("Done", "primary")
        done.clicked.connect(self.close)
        bar.addWidget(done)
        layout.addLayout(bar)

    def append(self, text: str) -> None:
        self.text.appendPlainText(re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text))

    def copy_logs(self) -> None:
        QApplication.clipboard().setText(self.text.toPlainText())
        self.copy.setText("Copied")
        QTimer.singleShot(1500, self, lambda: self.copy.setText("Copy logs"))


class ConverterWindow(QWidget):
    def __init__(
        self, paths: list[Path], target: str | None = None, registry: Registry | None = None
    ) -> None:
        super().__init__()
        self.registry = registry if registry is not None else default_registry()
        self.worker: Worker | None = None
        self.results: dict[int, Result] = {}
        self.trashed: set[int] = set()
        self.finished_batch = False
        self.error = ""
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.tick)
        self.logs = Logs(self)
        self.setWindowTitle("ROM Format Converter")
        self.setWindowIcon(icon("convert"))
        self.resize(1080, 596)
        self.setAcceptDrops(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)

        heading = row(12)
        logo = label()
        logo.setPixmap(icon("convert").pixmap(38, 38))
        heading.addWidget(logo)
        title = QVBoxLayout()
        title.setSpacing(2)
        title.addWidget(label(self.windowTitle(), "title"))
        title.addWidget(label("Outputs are saved beside each original.", "muted"))
        heading.addLayout(title, 1)
        self.clear = button("Clear", "quiet")
        self.clear.clicked.connect(self.reset)
        heading.addWidget(self.clear)
        self.add = button("Add files…")
        self.add.setIcon(icon("add"))
        self.add.clicked.connect(self.choose_files)
        heading.addWidget(self.add)
        layout.addLayout(heading)

        self.queue = Queue(target)
        self.queue.changed.connect(self.update_controls)
        self.queue.table.itemSelectionChanged.connect(self.show_info)
        layout.addWidget(self.queue, 1)
        selection = row()
        self.path = QLineEdit()
        self.path.setAccessibleName("Selected file or output")
        self.path.setReadOnly(True)
        self.path.setFrame(False)
        self.path.setObjectName("path")
        selection.addWidget(self.path, 1)
        self.trash = button("Trash original")
        self.trash.clicked.connect(self.trash_selected)
        selection.addWidget(self.trash)
        layout.addLayout(selection)
        self.detail = label("", "muted", wrap=True)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.detail)
        self.delete = QCheckBox("Delete verified lossless originals")
        self.delete.setToolTip("Permanently remove eligible originals only after all checks pass.")
        self.scrub = QCheckBox("Allow known Low warnings on loader inputs")
        self.scrub.setToolTip(
            "Only recognized warnings are allowed. Loader originals are always kept."
        )
        options = row(20)
        options.addWidget(self.delete)
        options.addWidget(self.scrub)
        options.addStretch()
        layout.addLayout(options)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.hide()
        layout.addWidget(self.progress)
        footer = row()
        self.operation = label("", "accent", wrap=True)
        self.elapsed = label("", "muted")
        footer.addWidget(self.operation, 1)
        footer.addWidget(self.elapsed)
        self.show_logs = button("Show logs", "quiet")
        self.show_logs.clicked.connect(self.logs.show)
        footer.addWidget(self.show_logs)
        self.cancel = button("Cancel")
        self.cancel.clicked.connect(self.close)
        footer.addWidget(self.cancel)
        self.convert = button("Convert", "primary")
        self.convert.clicked.connect(self.start)
        footer.addWidget(self.convert)
        layout.addLayout(footer)
        self.reset()
        self.add_files(paths)

    def reset(self) -> None:
        if self.worker:
            return
        self.finished_batch = False
        self.error = ""
        self.results.clear()
        self.trashed.clear()
        self.queue.clear()
        self.logs.text.clear()
        self.elapsed.clear()
        self.delete.setChecked(False)
        self.scrub.setChecked(False)
        self.update_controls()

    def choose_files(self) -> None:
        names, _ = QFileDialog.getOpenFileNames(self, "Add local files")
        self.add_files([Path(name) for name in names])

    @staticmethod
    def local_paths(data: QMimeData) -> list[Path]:
        return [
            Path(url.toLocalFile()) for url in data.urls() if url.isLocalFile() and not url.host()
        ]

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self.add.isEnabled() and self.local_paths(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = self.local_paths(event.mimeData())
        if self.add.isEnabled() and paths:
            event.acceptProposedAction()
            self.add_files(paths)

    def add_files(self, paths: list[Path]) -> None:
        if self.worker or self.finished_batch:
            return
        existing = {s.source for s in self.queue.rows}
        new = [p for p in dict.fromkeys(path.absolute() for path in paths) if p not in existing]
        if new:
            worker = InspectWorker(self.registry, new)
            worker.inspected.connect(self.inspected)
            self.begin(worker, "Detecting formats and checking tools…")

    def inspected(self, selection: Selection) -> None:
        self.queue.append(selection)
        if selection.notice:
            self.logs.append(selection.notice)
        self.logs.append(
            f"{selection.source}    {selection.reason or ', '.join(selection.targets)}"
        )

    def update_controls(self) -> None:
        editable = not self.worker and not self.finished_batch
        routes = [r for r in self.queue.routes() if r]
        self.add.setEnabled(editable)
        self.add.setVisible(not self.finished_batch)
        self.clear.setVisible(bool(self.queue.rows))
        self.clear.setEnabled(not self.worker)
        self.clear.setText("New batch" if self.finished_batch else "Clear")
        self.convert.setEnabled(editable and bool(routes))
        self.convert.setText("Done" if self.finished_batch else "Convert")
        if self.finished_batch:
            self.convert.setEnabled(not self.worker)
        self.cancel.setVisible(not self.finished_batch)
        self.cancel.setEnabled(not self.worker or not self.worker.cancel.is_set())
        self.show_logs.setEnabled(bool(self.queue.rows or self.worker or self.error))
        self.delete.setVisible(bool(self.queue.rows) and not self.finished_batch)
        self.delete.setEnabled(editable and any(r.retention == Retention.LOSSLESS for r in routes))
        self.scrub.setVisible(any(r.allow_scrub for r in routes) and not self.finished_batch)
        self.scrub.setEnabled(editable and any(r.allow_scrub for r in routes))
        if editable:
            if not self.delete.isEnabled():
                self.delete.setChecked(False)
            if not self.scrub.isEnabled():
                self.scrub.setChecked(False)
            self.operation.setText(
                f"{len(routes)} ready to convert"
                if routes
                else "No eligible files"
                if self.queue.rows
                else "Waiting for files"
            )
        self.show_info()

    def show_info(self) -> None:
        index = self.queue.table.currentRow()
        self.trash.hide()
        self.detail.hide()
        self.path.hide()
        if not 0 <= index < len(self.queue.rows):
            return
        selection = self.queue.rows[index]
        result = self.results.get(index)
        display = str(selection.source)
        detail = selection.reason or selection.notice
        if result:
            if result.output:
                display = f"{format_size(result.size)}    {result.output}"
            detail = result.detail
            if index in self.trashed:
                detail = "Original moved to Trash."
            elif self.finished_batch and result.status == "Completed" and result.trash:
                self.trash.setEnabled(not self.worker)
                self.trash.show()
        elif not self.worker:
            route = selection.route(self.queue.choices[index].currentData())
            if route and route.warning:
                detail = route.warning
        self.path.setText(display)
        self.path.setCursorPosition(0)
        self.path.show()
        self.detail.setText(detail)
        self.detail.setVisible(bool(detail))

    def confirm(self, title: str, message: str) -> bool:
        buttons = QMessageBox.StandardButton
        answer = QMessageBox.question(self, title, message, buttons.Yes | buttons.No, buttons.No)
        return answer == buttons.Yes

    def start(self) -> None:
        if self.worker:
            return
        if self.finished_batch:
            self.close()
            return
        routes = [r for r in self.queue.routes() if r]
        if not routes:
            return
        warnings = dict.fromkeys(
            r.warning for r in routes if r.warning and r.retention == Retention.KEEP
        )
        if warnings and not self.confirm(
            "Create loader copies?", "\n".join(warnings) + "\n\nContinue?"
        ):
            return
        options = Options(delete=self.delete.isChecked(), allow_scrub=self.scrub.isChecked())
        count = sum(r.retention == Retention.LOSSLESS for r in routes)
        originals = "original" if count == 1 else "originals"
        if options.delete and not self.confirm(
            "Permanently delete originals?",
            f"Up to {count} {originals} will be permanently deleted after successful lossless "
            "verification. This bypasses Trash. Continue?",
        ):
            return
        jobs = [(s, c.currentData()) for s, c in zip(self.queue.rows, self.queue.choices)]
        worker = BatchWorker(self.registry, jobs, options)
        worker.progress.connect(self.stage)
        worker.log.connect(self.logs.append)
        worker.finished_row.connect(self.row_done)
        self.begin(worker, "Preparing conversion…")

    def begin(self, worker: Worker, message: str) -> None:
        self.worker = worker
        self.error = ""
        self.queue.refresh(locked=True)
        self.update_controls()
        self.operation.setText(message)
        self.progress.show()
        if isinstance(worker, BatchWorker):
            self.started = time.monotonic()
            self.tick()
            self.timer.start()
        worker.error.connect(self.on_error)
        worker.finished.connect(self.finished)
        worker.start()

    def tick(self) -> None:
        seconds = int(time.monotonic() - self.started)
        hours, remainder = divmod(seconds, 3600)
        self.elapsed.setText(f"{hours:02}:{remainder // 60:02}:{remainder % 60:02}")

    def stage(self, index: int, phase: str, detail: str) -> None:
        if not self.worker or self.worker.cancel.is_set():
            return
        self.queue.table.selectRow(index)
        self.queue.status(index, phase, detail)
        self.operation.setText(f"{index + 1} of {len(self.queue.rows)}  ·  {detail or phase}")

    def row_done(self, index: int, result: Result) -> None:
        self.results[index] = result
        self.queue.status(index, result.status, result.detail)
        if result.output:
            self.logs.append(f"{result.output}    {format_size(result.size)}")
        self.show_info()

    def on_error(self, message: str) -> None:
        self.error = message
        self.logs.append(message)

    def finished(self) -> None:
        worker, self.worker = self.worker, None
        self.progress.hide()
        if isinstance(worker, BatchWorker):
            self.timer.stop()
            self.tick()
            self.finished_batch = True
            for index, selection in enumerate(self.queue.rows):
                if index not in self.results:
                    self.row_done(
                        index, Result(selection.source, "Failed", self.error or "Worker stopped")
                    )
        self.queue.refresh(locked=self.finished_batch)
        if self.finished_batch:
            totals = Counter(result.status for result in self.results.values())
            summary = "    ".join(f"{status}: {count}" for status, count in totals.items())
            self.logs.append(summary)
            self.operation.setText(summary)
            self.update_controls()
        else:
            self.queue.update_routes()
            if worker.cancel.is_set():
                self.operation.setText("File detection cancelled")
        if self.error:
            self.operation.setText(self.error)
        worker.deleteLater()

    def trash_selected(self) -> None:
        index = self.queue.table.currentRow()
        result = self.results.get(index)
        if self.worker or not result or not result.trash or index in self.trashed:
            return
        warning = result.trash.warning
        if result.trash.retention == Retention.CONFIRM and not warning:
            self.operation.setText("Missing data-loss warning. Original kept.")
            return
        message = f"Move this original to Trash?\n\n{result.source}"
        if warning:
            message = f"{warning}\n\n{message}"
        if self.confirm("Trash original?", message):
            worker = TrashWorker(index, result)
            worker.moved.connect(self.on_trashed)
            self.begin(worker, "Moving original to Trash…")

    def on_trashed(self, index: int) -> None:
        self.trashed.add(index)
        self.logs.append(f"Moved to Trash    {self.results[index].source}")
        self.queue.status(index, "Completed", "Original moved to Trash")

    def closeEvent(self, event: QCloseEvent) -> None:
        worker = self.worker
        if worker is None:
            self.logs.close()
            event.accept()
            return
        event.ignore()
        if isinstance(worker, TrashWorker) or worker.cancel.is_set():
            return
        if isinstance(worker, BatchWorker) and not self.confirm(
            "Cancel conversion?",
            "Stop this batch? The converter will wait for a safe stopping point. "
            "Already completed outputs will stay in place.",
        ):
            return
        if worker is self.worker:
            self.stop()

    def stop(self) -> None:
        if self.worker and not isinstance(self.worker, TrashWorker):
            self.worker.cancel.set()
            self.operation.setText("Stopping safely…")
            self.cancel.setEnabled(False)

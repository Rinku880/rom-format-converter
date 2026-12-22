"""Format choices come from the registry; no platform parsers live in the table."""

from html import escape

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHeaderView,
    QStackedLayout,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core import Retention, Route, Selection, common_targets
from .theme import ACCENT, STATUS, icon, label, row


class Queue(QFrame):
    changed = Signal()

    def __init__(self, preferred: str | None) -> None:
        super().__init__()
        self.setObjectName("queue")
        self.preferred = preferred
        self.rows: list[Selection] = []
        self.choices: list[QComboBox] = []
        self.locked = False
        panel = QVBoxLayout(self)
        panel.setContentsMargins(2, 2, 2, 8)
        panel.setSpacing(0)
        bar = row()
        bar.setContentsMargins(14, 8, 12, 8)
        self.count = label("No files", "muted")
        self.bulk = QComboBox()
        self.bulk.setAccessibleName("Convert all to")
        self.bulk.currentIndexChanged.connect(self.apply_bulk)
        self.bulk_label = label("Convert all to", "muted")
        bar.addWidget(self.count)
        bar.addStretch()
        bar.addWidget(self.bulk_label)
        bar.addWidget(self.bulk)
        panel.addLayout(bar)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["File", "Console", "Format", "Convert to", "Status", "Details"]
        )
        self.table.setShowGrid(False)
        self.table.setFrameShape(QFrame.Shape.NoFrame)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 30)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setHighlightSections(False)
        header.setMinimumSectionSize(86)
        for column in (0, 5):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        for column, sample in enumerate(
            ("Nintendo Switch", "Format", "Convert to    ", "●  Verify output"), 1
        ):
            self.table.setColumnWidth(column, self.fontMetrics().horizontalAdvance(sample) + 40)

        empty = QWidget()
        center = QVBoxLayout(empty)
        center.addStretch()
        arrow = label()
        arrow.setPixmap(icon("drop").pixmap(38, 38))
        for item in (
            arrow,
            label("Drop files here", "title"),
            label("Or choose Add files above.", "muted"),
        ):
            center.addWidget(item, 0, Qt.AlignmentFlag.AlignCenter)
        center.addStretch()
        self.stack = QStackedLayout()
        self.stack.addWidget(empty)
        self.stack.addWidget(self.table)
        panel.addLayout(self.stack, 1)
        self.refresh()

    def clear(self) -> None:
        self.rows.clear()
        self.choices.clear()
        self.table.setRowCount(0)
        self.stack.setCurrentIndex(0)
        self.refresh()

    def cell(self, index: int, column: int, text: str, hint: str = "") -> QTableWidgetItem:
        item = QTableWidgetItem(text)
        item.setToolTip(f"<qt>{escape(hint or text)}</qt>")
        self.table.setItem(index, column, item)
        return item

    def status(self, index: int, state: str, detail: str) -> None:
        item = self.cell(index, 4, state)
        color, symbol = STATUS.get(state, (ACCENT, "convert"))
        item.setIcon(icon(symbol, color))
        item.setForeground(QColor(color))
        self.cell(index, 5, detail)

    def append(self, selection: Selection) -> None:
        index = len(self.rows)
        self.rows.append(selection)
        self.table.insertRow(index)
        self.cell(index, 0, selection.source.name, str(selection.source))
        info = selection.info
        self.cell(index, 1, info.platform if info else "—")
        self.cell(index, 2, info.format.upper() if info else "—")
        combo = QComboBox()
        combo.setAccessibleName(f"Convert {selection.source.name} to")
        combo.addItem("Skip", "")
        for target in selection.targets:
            combo.addItem(target.upper(), target)
        # An explicit, unavailable target must never silently become another conversion.
        if self.preferred:
            combo.setCurrentIndex(max(0, combo.findData(self.preferred)))
        elif selection.targets:
            combo.setCurrentIndex(max(1, combo.findData("rvz")))
        combo.setEnabled(not self.locked and bool(selection.routes))
        self.choices.append(combo)
        holder = QWidget()
        layout = row()
        layout.setContentsMargins(4, 6, 8, 6)
        holder.setLayout(layout)
        layout.addWidget(combo)
        self.table.setCellWidget(index, 3, holder)
        combo.currentIndexChanged.connect(self.update_routes)
        self.stack.setCurrentIndex(1)
        self.count.setText(f"{index + 1} file{'s' if index else ''}")
        if index == 0:
            self.table.selectRow(index)

    def routes(self) -> list[Route | None]:
        return [s.route(c.currentData()) for s, c in zip(self.rows, self.choices)]

    def refresh(self, locked: bool = False) -> None:
        self.locked = locked
        if not self.rows:
            self.count.setText("No files")
        for selection, combo in zip(self.rows, self.choices):
            combo.setEnabled(not locked and bool(selection.routes))
        targets = common_targets(self.rows) if len(self.rows) > 1 and not locked else ()
        self.bulk.clear()
        self.bulk.addItem("Choose format…", "")
        for target in targets:
            self.bulk.addItem(target.upper(), target)
        self.bulk_label.setVisible(bool(targets))
        self.bulk.setVisible(bool(targets))

    def apply_bulk(self) -> None:
        target = self.bulk.currentData()
        if not target or self.locked:
            return
        for combo in self.choices:
            index = combo.findData(target)
            if index >= 0:
                with QSignalBlocker(combo):
                    combo.setCurrentIndex(index)
        self.bulk.setCurrentIndex(0)
        self.update_routes()

    def update_routes(self) -> None:
        for index, route in enumerate(self.routes()):
            selection = self.rows[index]
            if route is None:
                detail = selection.reason or "No output selected"
                if self.preferred and selection.targets and self.preferred not in selection.targets:
                    detail = f"{self.preferred.upper()} unavailable for this file"
                self.status(index, "Skipped", detail)
            else:
                detail = {
                    Retention.KEEP: "Original always kept",
                    Retention.LOSSLESS: "Lossless conversion",
                    Retention.MANUAL: "Original kept",
                    Retention.CONFIRM: "Experimental · secure content only",
                }[route.retention]
                self.status(index, "Ready", detail)
        self.changed.emit()

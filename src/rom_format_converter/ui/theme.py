"""The application palette and shared Qt presentation helpers."""

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton

ACCENT = "#72bcff"
MUTED = "#aab7ca"
STATUS = {
    "Ready": (ACCENT, "dot"),
    "Completed": ("#75ddb2", "check"),
    "Skipped": ("#f1c57b", "dash"),
    "Failed": ("#ff949a", "cross"),
    "Cancelled": (MUTED, "cross"),
}
STYLE = """
QLabel[role=muted] { color: #aab7ca; }
QLineEdit#path { color: #b6c8dd; background: transparent; padding: 1px; border: 0; }
QLabel[role=accent] { color: #88c7ff; font-weight: 600; }
QLabel[role=title] { font-weight: 650; }
QFrame#queue {
    background: #1c232d; border: 1px solid #364455; border-radius: 10px;
}
QTableWidget {
    background: #1c232d; border: none; outline: none;
    selection-background-color: #274566; selection-color: #ffffff;
}
QTableWidget::item { padding: 0 8px; border-bottom: 1px solid #2c3542; }
QHeaderView::section {
    background: #252e3b; color: #bfd0e1; border: none;
    padding: 9px 10px; font-weight: 600;
}
QPlainTextEdit {
    background: #11161e; color: #dfebfb;
    border: 1px solid #364455; border-radius: 6px; padding: 8px;
}
QProgressBar { background: #344356; border: 0; border-radius: 3px; }
QProgressBar::chunk { background: #72bcff; border-radius: 3px; }
QPushButton, QComboBox {
    background: #27313f; color: #f0f5fc;
    border: 1px solid #405065; border-radius: 6px;
}
QPushButton { padding: 8px 15px; font-weight: 550; }
QComboBox { padding: 5px 10px; }

QPushButton:hover, QComboBox:hover { background: #334258; border-color: #647d9a; }
QPushButton:pressed { background: #202936; }
QPushButton:disabled, QComboBox:disabled {
    color: #8d9cb0; background: #212a36; border-color: #313e4e;
}
QPushButton[role=primary] {
    color: #101f30; background: #72bcff; border-color: #72bcff;
    font-weight: 600; padding: 8px 24px;
}
QPushButton[role=primary]:hover { background: #9bd1ff; }
QPushButton[role=primary]:pressed { background: #5da8ec; }
QPushButton[role=primary]:disabled {
    background: #2a435e; border-color: #2a435e; color: #9eb4cd;
}
QPushButton[role=quiet] { border-color: transparent; background: transparent; }
QPushButton[role=quiet]:hover { background: #253244; }
QPushButton:focus, QComboBox:focus { border-color: #86c4ff; }
QPushButton[role=primary]:focus { border-color: white; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator:unchecked {
    width: 14px; height: 14px;
    background: #27313f; border: 1px solid #72859c; border-radius: 3px;
}
QCheckBox::indicator:unchecked:disabled { border-color: #445164; }
QCheckBox::indicator:unchecked:hover { border-color: #86c4ff; }
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    font = app.font()
    if 0 < font.pointSizeF() < 10:
        font.setPointSizeF(10)
        app.setFont(font)
    palette = app.palette()
    role = QPalette.ColorRole
    for color, roles in {
        "#161b23": (role.Window, role.Base),
        "#252e3b": (role.AlternateBase, role.Button, role.ToolTipBase),
        "#edf3fb": (role.WindowText, role.Text, role.ButtonText, role.ToolTipText),
        ACCENT: (role.Highlight, role.Link),
        "#101f30": (role.HighlightedText,),
    }.items():
        for item in roles:
            palette.setColor(item, QColor(color))
    for item in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, item, QColor("#909eb2"))
    app.setPalette(palette)
    app.setStyleSheet(STYLE)


def label(text: str = "", role: str = "", wrap: bool = False) -> QLabel:
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setProperty("role", role)
    widget.setWordWrap(wrap)
    if role == "title":
        font = widget.font()
        if font.pointSizeF() > 0:
            font.setPointSizeF(font.pointSizeF() * 1.55)
        else:
            font.setPixelSize(round(font.pixelSize() * 1.55))
        widget.setFont(font)
    return widget


def button(text: str, role: str = "") -> QPushButton:
    widget = QPushButton(text)
    widget.setProperty("role", role)
    widget.setAutoDefault(False)
    return widget


def row(spacing: int = 10) -> QHBoxLayout:
    layout = QHBoxLayout()
    layout.setSpacing(spacing)
    layout.setContentsMargins(0, 0, 0, 0)
    return layout


def icon(symbol: str, color: str = ACCENT) -> QIcon:
    """Small line icons without font or desktop icon theme dependencies."""
    canvas = QPixmap(96, 96)
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    painter.scale(4, 4)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 2)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    paths = {
        "convert": [[(4, 8), (20, 8), (15, 3)], [(20, 16), (4, 16), (9, 21)]],
        "add": [[(4, 12), (20, 12)], [(12, 4), (12, 20)]],
        "check": [[(4, 12), (10, 18), (20, 6)]],
        "cross": [[(6, 6), (18, 18)], [(6, 18), (18, 6)]],
        "dash": [[(5, 12), (19, 12)]],
        "drop": [
            [(12, 3), (12, 15)],
            [(6, 9), (12, 15), (18, 9)],
            [(3, 15), (3, 20), (21, 20), (21, 15)],
        ],
    }
    if symbol == "dot":
        painter.setBrush(QColor(color))
        painter.drawEllipse(QPointF(12, 12), 4, 4)
    else:
        for path in paths[symbol]:
            painter.drawPolyline([QPointF(x, y) for x, y in path])
    painter.end()
    return QIcon(canvas)

"""Reusable native widgets with non-compressible controls and scrollable forms."""

from pathlib import Path
import os
from PySide6.QtCore import Qt, QSize, QLocale
from PySide6.QtGui import QIcon, QFontDatabase
from PySide6.QtWidgets import (
    QWidget,
    QFrame,
    QLabel,
    QPushButton,
    QDoubleSpinBox,
    QSizePolicy,
    QVBoxLayout,
    QFormLayout,
    QLayout,
    QScrollArea,
    QDialog,
    QDialogButtonBox,
)

ASSETS = Path(__file__).parent / "assets"
APP_NAME = "TallyBeam"
from themes import THEMES, apply_theme, stylesheet

STYLE = stylesheet(THEMES["light"])


class Button(QPushButton):
    """Keep text + padding visible even when the parent is short or DPI grows."""

    def __init__(self, text, slot=None, primary=False, variant=None, name=""):
        super().__init__(text)
        self.setObjectName(name)
        self.setProperty("variant", variant or ("primary" if primary else "normal"))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(max(38, self.fontMetrics().height() + 20))
        self.setAutoDefault(False)
        if slot is not None:
            self.clicked.connect(lambda _checked=False: slot())

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        return QSize(hint.width(), max(hint.height(), self.fontMetrics().height() + 20, 38))

    def sizeHint(self):
        hint = super().sizeHint()
        return QSize(hint.width(), max(hint.height(), self.fontMetrics().height() + 20, 38))


def button(text, slot=None, primary=False, **kwargs):
    return Button(text, slot, primary, **kwargs)


def label(text="", role="", wrap=False):
    widget = QLabel(text)
    widget.setObjectName(role)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(wrap)
    widget.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
    return widget


def panel():
    widget = QFrame()
    widget.setProperty("panel", True)
    return widget


def scroll_panel(content, name=""):
    """Scroll the content, never squeeze individual buttons to fit a panel."""
    if content.layout():
        content.layout().setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
    scroll = QScrollArea()
    scroll.setObjectName(name)
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    scroll.setWidget(content)
    scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    scroll.setMinimumSize(0, 0)
    return scroll


def spin(value=0, maxi=1e9, decimals=2):
    widget = QDoubleSpinBox()
    widget.setDecimals(decimals)
    widget.setRange(0, maxi)
    widget.setLocale(QLocale("tr_TR"))
    widget.setValue(value or 0)
    widget.setKeyboardTracking(False)
    widget.setMinimumHeight(38)
    widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return widget


def accepted(dialog):
    return dialog.exec() == QDialog.DialogCode.Accepted


def size_dialog(dialog, width=620, height=560):
    available = dialog.screen().availableGeometry()
    width = min(width, max(320, available.width() - 48))
    height = min(height, max(280, available.height() - 60))
    dialog.resize(width, height)
    dialog.setWindowIcon(QIcon(str(ASSETS / "brand.ico")))


def dialog_buttons(dialog, save_text="Kaydet"):
    box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    box.button(QDialogButtonBox.StandardButton.Ok).setText(save_text)
    box.button(QDialogButtonBox.StandardButton.Cancel).setText("Vazgeç")
    for b in box.buttons():
        b.setMinimumHeight(max(38, b.fontMetrics().height() + 20))
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    return box


def form_dialog(parent, title, fields):
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    root = QVBoxLayout(dialog)
    root.setContentsMargins(20, 18, 20, 18)
    root.setSpacing(14)
    root.addWidget(label(title, "SectionTitle", True))
    content = QWidget()
    form = QFormLayout(content)
    form.setContentsMargins(2, 4, 12, 4)
    form.setSpacing(12)
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    for text, widget in fields:
        if not text:
            form.addRow(widget)
        else:
            form.addRow(label(text, wrap=True), widget)
        if not isinstance(widget, QLabel):
            widget.setMinimumHeight(max(38, widget.minimumHeight()))
    root.addWidget(scroll_panel(content, "FormScroll"), 1)
    root.addWidget(dialog_buttons(dialog))
    size_dialog(dialog, 650, min(660, 170 + len(fields) * 55))
    return dialog


class MetricCard(QFrame):
    def __init__(self, title, accent="#7962CB", compact=False):
        super().__init__()
        self.setProperty("panel", True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(13, 10, 13, 10)
        layout.setSpacing(5)
        self.caption = label(title, "Muted")
        self.value = label("—", "MetricValue")
        self.value.setProperty("compact", compact)
        self.value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        layout.addWidget(self.caption)
        layout.addWidget(self.value)
        self.setMinimumHeight(71 if compact else 78)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_value(self, text):
        self.value.setText(text)
        self.value.setToolTip(text)


def configure_application(app, theme="light"):
    # The offscreen Qt backend can start without any system fonts on Windows.
    # Load actual fonts so headless layout checks use legible, realistic metrics.
    if not QFontDatabase.families():
        fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        for path in (
            fonts / "segoeui.ttf",
            fonts / "segoeuib.ttf",
            ASSETS / "DejaVuSans.ttf",
            ASSETS / "DejaVuSans-Bold.ttf",
        ):
            if path.is_file():
                QFontDatabase.addApplicationFont(str(path))
    QLocale.setDefault(QLocale("tr_TR"))
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("TallyBeam")
    app.setStyle("Fusion")
    apply_theme(app, theme)
    app.setWindowIcon(QIcon(str(ASSETS / "brand.ico")))

"""Complete, system-independent palettes based on the red/black/white brand."""

from PySide6.QtGui import QColor, QPalette

THEMES = {
    "light": dict(
        label="İnci · Açık",
        bg="#F7F5F4",
        surface="#FFFFFF",
        alternate="#FAF8F7",
        text="#29272B",
        muted="#777177",
        border="#E5DFDE",
        accent="#BE3039",
        hover="#F7E8E8",
        selected="#F3DDDF",
        selected_text="#8D2530",
        header="#F0EBEA",
        disabled="#ADA6A8",
        track="#EFE9E8",
        handle="#CDBFC0",
        canvas="#EAE7E5",
        danger="#A62D37",
        brand="#FCF0F0",
    ),
    "soft": dict(
        label="Sis · Soft gri",
        bg="#ECEDEE",
        surface="#F9FAFA",
        alternate="#F0F2F3",
        text="#303137",
        muted="#6B6F77",
        border="#D9DCDF",
        accent="#B83943",
        hover="#F2E3E5",
        selected="#EDDCDF",
        selected_text="#922D37",
        header="#E4E6E8",
        disabled="#969AA0",
        track="#E4E6E8",
        handle="#B6BBC1",
        canvas="#DEE1E4",
        danger="#A62D37",
        brand="#F0E7E9",
    ),
    "dark": dict(
        label="Antrasit · Koyu",
        bg="#202125",
        surface="#2A2C31",
        alternate="#303238",
        text="#F1ECEE",
        muted="#B3ADB3",
        border="#414249",
        accent="#DC666E",
        hover="#443238",
        selected="#54353D",
        selected_text="#FFDADD",
        header="#34353C",
        disabled="#79767D",
        track="#26272C",
        handle="#5F555D",
        canvas="#32343A",
        danger="#F0989E",
        brand="#36292F",
    ),
}
for theme in THEMES.values():
    theme.update(primary="#BE3039", primary_hover="#A72932")


# Complete viewport and editor styling prevents Windows dark colors leaking into light tables.
_STYLE = """
QWidget {font-family:"Segoe UI"; font-size:13px; color:@text;}
QMainWindow,QDialog,QMessageBox {background:@bg;}
QFrame[panel="true"] {background:@surface; border:1px solid @border; border-radius:12px;}
QFrame#BrandBar {background:@surface; border:1px solid @border; border-radius:14px;}
QLabel {background:transparent;}
QLabel#BrandTitle {font-size:21px; font-weight:700; color:@text;}
QLabel#Muted {color:@muted; font-size:12px;}
QLabel#SectionTitle {font-size:15px; font-weight:600; color:@text;}
QLabel#RoomTitle {font-size:19px; font-weight:600; color:@text;}
QLabel#Notice {color:@muted;}
QLabel#Hint {background:@header; border-radius:8px; padding:10px; color:@muted;}
QLabel#MetricValue {color:@accent; font-size:20px; font-weight:600;}
QLabel#MetricValue[compact="true"] {font-size:17px;}
QLabel#ExpertBadge {background:@brand; color:@accent; border:1px solid @border; border-radius:8px; padding:8px 12px; font-size:12px; font-weight:600;}
QPushButton {background:@surface; border:1px solid @border; border-radius:8px; padding:7px 12px; color:@text;}
QPushButton:hover {background:@hover; border-color:@accent;}
QPushButton:pressed {background:@selected;}
QPushButton:focus {border:1px solid @accent;}
QPushButton[variant="primary"] {background:@primary; border-color:@primary; color:#FFFFFF; font-weight:600;}
QPushButton[variant="primary"]:hover {background:@primary_hover; border-color:@primary_hover; color:#FFFFFF;}
QPushButton[variant="mint"] {background:@brand; border-color:@border; color:@accent;}
QPushButton[variant="danger"] {background:@surface; border-color:@border; color:@danger;}
QPushButton:disabled {background:@alternate; color:@disabled; border-color:@border;}
QLineEdit,QDoubleSpinBox,QSpinBox,QComboBox,QTextEdit,QPlainTextEdit {background:@surface; color:@text; border:1px solid @border; border-radius:7px; padding:6px 9px; selection-background-color:@selected; selection-color:@selected_text; min-height:22px;}
QLineEdit:focus,QComboBox:focus,QDoubleSpinBox:focus,QSpinBox:focus,QTextEdit:focus {border-color:@accent;}
QLineEdit:disabled,QComboBox:disabled,QDoubleSpinBox:disabled,QSpinBox:disabled {background:@alternate; color:@disabled;}
QComboBox::drop-down {border:0; width:25px;}
QComboBox QAbstractItemView {background:@surface; color:@text; selection-background-color:@selected; selection-color:@selected_text; border:1px solid @border; padding:4px;}
QAbstractItemView {background:@surface; color:@text; alternate-background-color:@alternate; selection-background-color:@selected; selection-color:@selected_text;}
QListWidget,QTableWidget {background:@surface; color:@text; border:1px solid @border; border-radius:8px; alternate-background-color:@alternate; gridline-color:@border;}
QListWidget::item {padding:10px 8px; border-bottom:1px solid @border;}
QListWidget::item:selected {background:@selected; color:@selected_text;}
QListWidget::item:hover {background:@hover;}
QHeaderView {background:@header;}
QHeaderView::section {background:@header; color:@text; padding:9px 8px; border:0; border-right:1px solid @border; border-bottom:1px solid @border; font-weight:600;}
QTableCornerButton::section {background:@header; border:0;}
QTableWidget::item {padding:4px 8px; border:0;}
QTableWidget::item:selected {background:@selected; color:@selected_text;}
QTableWidget QLineEdit,QTableWidget QComboBox {border:1px solid @accent; border-radius:4px; padding:3px 7px; min-height:0; background:@surface; color:@text;}
QGraphicsView {background:@canvas; border:1px solid @border; border-radius:10px;}
QScrollArea {background:transparent; border:0;}
QScrollArea > QWidget > QWidget {background:transparent;}
QScrollBar:vertical {background:@track; width:10px; margin:2px 0;}
QScrollBar::handle:vertical {background:@handle; min-height:32px; border-radius:4px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent;}
QScrollBar:horizontal {background:@track; height:10px; margin:0 2px;}
QScrollBar::handle:horizontal {background:@handle; min-width:32px; border-radius:4px;}
QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal {width:0;}
QScrollBar::add-page:horizontal,QScrollBar::sub-page:horizontal {background:transparent;}
QTabWidget::pane {border:0; background:@surface; margin-top:5px;}
QTabBar {background:transparent; border:0;}
QTabBar::tab {background:@alternate; color:@muted; border:1px solid transparent; padding:9px 13px; margin:0 4px 0 0; border-radius:7px;}
QTabBar::tab:selected {background:@selected; color:@selected_text; border-color:@selected; font-weight:600;}
QTabBar::tab:hover {background:@hover; color:@text;}
QSplitter::handle {background:@border; border-radius:2px;}
QMenuBar {background:@bg; color:@text; padding:3px;}
QMenuBar::item:selected,QMenu::item:selected {background:@selected; color:@selected_text;}
QMenu {background:@surface; color:@text; border:1px solid @border; padding:5px;}
QMenu::item {padding:8px 24px;}
QMenu::item:disabled {color:@disabled;}
QStatusBar {background:@bg; color:@muted; font-size:11px;}
QToolTip {background:@surface; color:@text; border:1px solid @border; padding:7px;}
QCheckBox {background:transparent; spacing:8px;}
QCheckBox::indicator {width:16px; height:16px;}
QProgressBar {border:1px solid @border; border-radius:5px; background:@alternate; text-align:center;}
QProgressBar::chunk {background:@accent; border-radius:4px;}
"""


def stylesheet(t):
    return _substitute(_STYLE, t)


def _substitute(source, values):
    for key in sorted(values, key=len, reverse=True):
        source = source.replace("@" + key, values[key])
    return source


def apply_theme(app, name="light"):
    name = name if name in THEMES else "light"
    t = THEMES[name]
    palette = QPalette()
    roles = {
        "Window": "bg",
        "WindowText": "text",
        "Base": "surface",
        "AlternateBase": "alternate",
        "Text": "text",
        "Button": "surface",
        "ButtonText": "text",
        "Highlight": "selected",
        "HighlightedText": "selected_text",
        "ToolTipBase": "surface",
        "ToolTipText": "text",
        "PlaceholderText": "muted",
        "Light": "surface",
        "Midlight": "header",
        "Mid": "border",
        "Dark": "border",
        "Shadow": "border",
        "Link": "accent",
        "LinkVisited": "accent",
        "BrightText": "text",
        "Accent": "accent",
    }
    for role, key in roles.items():
        value = getattr(QPalette.ColorRole, role, None)
        if value is not None:
            palette.setColor(value, QColor(t[key]))
    for role in ("WindowText", "Text", "ButtonText", "PlaceholderText"):
        palette.setColor(QPalette.ColorGroup.Disabled, getattr(QPalette.ColorRole, role), QColor(t["disabled"]))
    app.setPalette(palette)
    app.setStyleSheet(stylesheet(t))
    app.setProperty("theme", name)
    return name

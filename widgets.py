"""Общие элементы интерфейса PySide6."""
from decimal import Decimal
from pathlib import Path
from functools import wraps
from PySide6.QtCore import Qt, QSize, QDate, QLocale, QLibraryInfo, QTranslator
from PySide6.QtGui import QIcon, QPainter, QPixmap, QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDateEdit, QDialog, QFrame, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget
)
from PySide6.QtSvg import QSvgRenderer
from sqlalchemy.exc import OperationalError, InterfaceError, SQLAlchemyError
from service import Problem, AVAILABLE, STOP

GREEN = "#22654f"
INK = "#203530"
MUTED = "#63726d"
CSS = """
QWidget { color:#22352f; font-family:"Segoe UI"; font-size:14px; }
QDialog, QMainWindow, QWidget#page {background:white;}
QWidget#sidebar {background:#f5f6f2; border-right:1px solid #e4e9e3;}
QLabel {background:transparent;}
QLabel#title {font-size:26px;font-weight:650;letter-spacing:-0.5px;}
QLabel#brand {font-size:19px;font-weight:650;}
QLabel#heading {font-size:17px;font-weight:600;}
QLabel#small {font-size:13px;color:#63726d;}
QLabel#field {font-size:13px;font-weight:550;color:#40534b;}
QLabel#total {font-size:23px;font-weight:650;color:#1b6049;}
QLabel#error {font-size:13px;color:#a53e2c;}
QFrame#rule {background:#e2e8e3;border:0;}
QPushButton {min-height:36px;border:1px solid #cdd8d1;background:white;
 border-radius:7px; padding:0 15px; font-weight:550;}
QPushButton:hover {background:#eff6f2;border-color:#96b6a7;}
QPushButton:pressed {background:#deede5;}
QPushButton:focus {border-color:#22654f;}
QPushButton#primary {background:#22654f;color:white;border:1px solid #22654f;}
QPushButton#primary:hover {background:#194e3f;}
QPushButton#primary:pressed {background:#123e31;}
QPushButton#nav {text-align:left;padding:0 13px;border:1px solid transparent;
 min-height:41px;background:transparent;font-weight:450;}
QPushButton#nav:hover {background:#e9eee8;}
QPushButton#nav:checked {background:#dcece3;color:#144d3d;font-weight:600;}
QPushButton#nav:focus {border-color:#9cbdad;}
QPushButton#compact {min-width:28px; min-height:28px; padding:0; border-radius:5px;}
QPushButton:disabled,QPushButton#primary:disabled {background:#f0f3f0;color:#829088;border-color:#e4e9e4;}
QLineEdit,QComboBox,QDateEdit,QSpinBox,QDoubleSpinBox {
 border:1px solid #cdd8d1;border-radius:6px;min-height:36px;background:white;
 padding:0 10px;selection-background-color:#24694f;selection-color:white;}
QLineEdit:focus,QComboBox:focus,QDateEdit:focus,QSpinBox:focus,QDoubleSpinBox:focus {border:1px solid #267557;}
QComboBox:disabled,QLineEdit:disabled,QDoubleSpinBox:disabled {background:#f3f5f3;color:#87928d;}
QComboBox::drop-down,QDateEdit::drop-down {width:26px;border:0;background:transparent;}
QCalendarWidget QAbstractItemView {background:white;color:#1f352f;selection-background-color:#22654f;}
QComboBox QLineEdit,QDateEdit QLineEdit,QSpinBox QLineEdit {border:none;padding:0;min-height:22px;}
QComboBox QAbstractItemView,QListView {background:white;selection-background-color:#dbeee4;selection-color:#173d30;outline:0;}
QComboBox QAbstractItemView::item,QListView::item {min-height:30px;}
QTableWidget {background:white;border:1px solid #e0e6e1; border-radius:7px;
 selection-background-color:#e6f3eb;selection-color:#173d30;outline:0;}
QHeaderView {background:#f2f5f2; border:none;}
QHeaderView::section {background:#f2f5f2;color:#53645d;font-weight:600;
 font-size:13px;border:0;border-bottom:1px solid #dfe7df;padding:0 10px;}
QTableWidget::item {border-bottom:1px solid #edf0ed;padding:0 9px;}
QTableWidget::item:hover {background:#f2f8f4;}
QTableWidget::item:selected {background:#e6f3eb;color:#173d30;}
QRadioButton {spacing:7px;min-height:28px;}
QRadioButton::indicator {height:16px;width:16px;border:1px solid #aebfb4;border-radius:9px;background:white;}
QRadioButton::indicator:checked {height:8px;width:8px;border:5px solid #22654f;background:white;}
QScrollBar:vertical {background:#f5f7f5;width:11px;}
QScrollBar::handle:vertical {background:#c9d6ce;min-height:30px;border-radius:4px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QCalendarWidget QToolButton {color:#22352f;background:#edf4ee;padding:4px;}
QCalendarWidget QWidget#qt_calendar_navigationbar {background:#edf4ee;}
"""

# Контурные пиктограммы в едином масштабе 24 × 24.
GLYPHS = {
    "coffee": "M3 9h15v5a6 6 0 0 1-6 6H9a6 6 0 0 1-6-6z M18 10h1a3 3 0 0 1 0 6h-1 M7 2c-2 2 2 2 0 4 M12 2c-2 2 2 2 0 4",
    "sales": "M6 3h12v18l-3-2-3 2-3-2-3 2z M9 7h6 M9 11h6 M9 15h3",
    "cafes": "M4 10v11h16V10 M2 9l2-6h16l2 6a3 3 0 0 1-5 2 3 3 0 0 1-5 0 3 3 0 0 1-5 0 3 3 0 0 1-5-2z M9 21v-6h6v6",
    "employees": "M4 6h16a1 1 0 0 1 1 1v13H3V7a1 1 0 0 1 1-1z M9 6V3h6v3 M7 17c0-3 6-3 6 0 M10 9a2 2 0 1 1-.01 0 M15 11h3 M15 15h3",
    "clients": "M9 4a3.5 3.5 0 1 0 .01 0 M2 20v-1a6 5 0 0 1 6-5h2a6 5 0 0 1 6 5v1 M16 4a3.5 3.5 0 0 1 0 7 M18 14q4 1 4 6",
    "payroll": "M4 6h15v14H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2l12-2v4 M21 11h-5a2 2 0 0 0 0 5h5z",
    "menu": "M3 4h6q3 0 3 3v14q0-3-4-3H3z M21 4h-6q-3 0-3 3v14q0-3 4-3h5z",
    "stock": "M3 7l9-5 9 5v10l-9 5-9-5z M3 7l9 5 9-5 M12 12v10 M7.5 4.5l9 5",
    "orders": "M8 5H4v16h16V5h-4 M8 3h8v4H8z M8 12h8 M8 16h6",
    "new": "M12 3a9 9 0 1 1-.01 0 M12 8v8 M8 12h8",
    "exit": "M10 3H4v18h6 M9 12h12 M16 7l5 5-5 5",
    "plus": "M5 12h14 M12 5v14",
    "minus": "M5 12h14",
    "delete": "M6 6l12 12 M18 6L6 18",
    "edit": "M4 16L17 3l4 4L8 20l-5 1z M14 6l4 4",
    "back": "M20 12H4 M10 5l-7 7 7 7",
    "search": "M10 3a7 7 0 1 0 .01 0 M15 15l6 6"
}


def icon(key, color=GREEN):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           f'<path fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" '
           f'stroke-linejoin="round" d="{GLYPHS[key]}"/></svg>')
    px = QPixmap(96, 96)
    px.fill(Qt.transparent)
    painter = QPainter(px)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    return QIcon(px)


def configure(app):
    app.setStyle("Fusion")
    app.setApplicationName("Сеть кофеен")
    app.setWindowIcon(icon("coffee"))
    arrow = Path(__file__).with_name("down.svg").as_posix()
    app.setStyleSheet(CSS + 'QComboBox::down-arrow,QDateEdit::down-arrow {'
                      f'image:url("{arrow}"); width:14px; height:14px;}}')
    QLocale.setDefault(QLocale(QLocale.Russian, QLocale.Russia))
    app.translator = QTranslator(app)
    path = QLibraryInfo.path(QLibraryInfo.TranslationsPath)
    if app.translator.load("qtbase_ru", path):
        app.installTranslator(app.translator)


def fmt(n, places=2):
    if not places:
        return str(n)
    return f"{n:,.{places}f}".replace(",", " ").replace(".", ",").rstrip("0").rstrip(",")


def rub(n):
    return fmt(n) + " ₽"


def message(exc):
    if isinstance(exc, Problem):
        return str(exc)
    if isinstance(exc, (OperationalError, InterfaceError)):
        return "Нет подключения к базе данных. Проверьте PostgreSQL и перезапустите приложение."
    if isinstance(exc, SQLAlchemyError):
        return "Не удалось выполнить операцию в базе данных. Проверьте введённые значения."
    return "Не удалось выполнить операцию. Проверьте данные и повторите попытку."


def alert(parent, body, title="Проверьте данные", success=False):
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.PlainText)
    box.setText(body)
    box.setIcon(QMessageBox.Information if success else QMessageBox.Warning)
    box.addButton("Понятно", QMessageBox.AcceptRole)
    box.exec()


def safe(fn):
    @wraps(fn)
    def handle(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except Exception as exc:
            alert(self, message(exc))
    return handle


def label(value="", kind="", wrap=False):
    out = QLabel()
    out.setTextFormat(Qt.PlainText)
    out.setObjectName(kind)
    out.setText(value)
    out.setWordWrap(wrap)
    return out


def hbox(*items, gap=10):
    layout = QHBoxLayout()
    layout.setSpacing(gap)
    layout.setContentsMargins(0, 0, 0, 0)
    for item in items:
        if item is None:
            layout.addStretch()
        elif isinstance(item, int):
            layout.addSpacing(item)
        elif isinstance(item, QWidget):
            layout.addWidget(item)
        else:
            layout.addLayout(item)
    return layout


def vbox(parent=None, gap=12, margins=0):
    layout = QVBoxLayout(parent)
    layout.setContentsMargins(margins, margins, margins, margins)
    layout.setSpacing(gap)
    return layout


def rule(vertical=False):
    line = QFrame()
    line.setObjectName("rule")
    if vertical:
        line.setFixedWidth(1)
    else:
        line.setFixedHeight(1)
    return line


def button(title, slot, kind="", glyph=None):
    btn = QPushButton(title)
    btn.setAutoDefault(False)
    btn.setObjectName(kind)
    if glyph:
        btn.setIcon(icon(glyph, "#ffffff" if kind == "primary" else GREEN))
        btn.setIconSize(QSize(18, 18))
    btn.setCursor(Qt.PointingHandCursor)
    btn.clicked.connect(lambda _: slot())
    return btn


def entry(hint="", limit=100):
    obj = QLineEdit()
    obj.setMaxLength(limit)
    obj.setPlaceholderText(hint)
    obj.setClearButtonEnabled(True)
    return obj


def combo(options):
    box = QComboBox()
    box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(5)
    for option in options:
        title, key = option if isinstance(option, tuple) else (option, option)
        box.addItem(title, key)
    return box


def date_edit(first=False):
    day = QDate.currentDate()
    obj = QDateEdit(QDate(day.year(), day.month(), 1) if first else day)
    obj.setDisplayFormat("dd.MM.yyyy")
    obj.setCalendarPopup(True)
    obj.setMinimumWidth(140)
    return obj


class Table(QTableWidget):
    def __init__(self, headers, stretch=0, right=(), empty="Список пока пуст"):
        super().__init__(0, len(headers))
        self.keys = []
        self.right = right
        self.setHorizontalHeaderLabels(headers)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(46)
        head = self.horizontalHeader()
        head.setHighlightSections(False)
        head.setFixedHeight(41)
        wide = [stretch] if isinstance(stretch, int) else stretch
        for i in range(len(headers)):
            mode = QHeaderView.Stretch if i in wide else QHeaderView.ResizeToContents
            head.setSectionResizeMode(i, mode)
            self.horizontalHeaderItem(i).setTextAlignment(
                Qt.AlignVCenter | (Qt.AlignRight if i in right else Qt.AlignLeft))
        head.setMinimumSectionSize(80)
        self.empty = label(empty, "small", True)
        self.empty.setParent(self.viewport())
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setAttribute(Qt.WA_TransparentForMouseEvents)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.empty.setGeometry(self.viewport().rect())

    def load(self, data, formatter, selected=None):
        self.setUpdatesEnabled(False)
        self.setRowCount(0)
        self.keys = list(data)
        self.setRowCount(len(data))
        self.empty.setVisible(not data)
        self.empty.setGeometry(self.viewport().rect())
        colors = {AVAILABLE: GREEN, STOP: "#a84d31", "В наличии": GREEN,
                  "Заканчивается": "#9a601b", "Нет в наличии": "#a84d31",
                  "Оформлен": "#965b1d", "Готов": GREEN, "Выдан": MUTED}
        for r, record in enumerate(data):
            for col, value in enumerate(formatter(record)):
                item = QTableWidgetItem(str(value))
                item.setToolTip(str(value))
                if col in self.right:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if value in colors:
                    item.setForeground(QColor(colors[value]))
                self.setItem(r, col, item)
            if selected is not None and record.get("id") == selected:
                self.selectRow(r)
        self.setUpdatesEnabled(True)

    def current(self):
        return self.keys[self.currentRow()] if self.selectedItems() and 0 <= self.currentRow() < len(self.keys) else None


class Page(QWidget):
    def __init__(self, service, title):
        super().__init__()
        self.service = service
        self.setObjectName("page")
        self.body = vbox(self, 18, 26)
        self.top = hbox(label(title, "title"), None)
        self.body.addLayout(self.top)


class Form(QDialog):
    def __init__(self, parent, title, action="Сохранить"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(465)
        self.fields = {}
        self.result_data = None
        self.body = vbox(self, 10, 23)
        self.body.addWidget(label(title, "brand"))
        self.body.addSpacing(3)
        self.submit = button(action, self.save, "primary")
        self.submit.setDefault(True)
        self.bottom = hbox(None, button("Отмена", self.reject), self.submit)
        self.body.addLayout(self.bottom)

    def field(self, key, title, obj, value=None):
        if value is not None:
            if isinstance(obj, QComboBox):
                obj.setCurrentIndex(obj.findData(value))
            elif isinstance(obj, QDateEdit):
                obj.setDate(QDate(value.year, value.month, value.day))
            else:
                obj.setText(fmt(value, 3) if isinstance(value, Decimal) else str(value))
        self.fields[key] = obj
        row = hbox()
        caption = label(title, "field")
        caption.setFixedWidth(133)
        row.addWidget(caption)
        row.addWidget(obj, 1)
        self.body.insertLayout(self.body.count()-1, row)
        return obj

    def values(self):
        result = {}
        for key, obj in self.fields.items():
            if isinstance(obj, QComboBox):
                result[key] = obj.currentText() if obj.isEditable() else obj.currentData()
            elif isinstance(obj, QDateEdit):
                result[key] = obj.date().toPython()
            else:
                result[key] = obj.text()
        return result

    @safe
    def save(self):
        self.result_data = self.commit(**self.values())
        self.accept()


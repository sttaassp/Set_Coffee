import os
import socket
import sys
import tempfile
from pathlib import Path
from PySide6.QtCore import QThread, Qt, QSize
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication, QMainWindow, QStackedWidget, QWidget, QDialog
from database import Database, StartupError
from service import Service, MANAGER, Problem, cafe_values, create_first_manager, has_manager
from widgets import alert, button, configure, entry, hbox, icon, label, message, rule, safe, vbox
from pages import Directory, Report, ReportForm, Stock, edit_form
from orders import Checkout, Orders

SECTIONS = {
    "new": "Новый заказ", "orders": "Заказы", "sales": "Продажи", "cafes": "Кофейни",
    "employees": "Сотрудники", "clients": "Клиенты", "payroll": "Зарплата",
    "menu": "Меню", "stock": "Остатки"
}
MANAGER_PAGES = ("sales", "orders", "cafes", "employees", "clients", "payroll", "menu", "stock")
BARISTA_PAGES = ("new", "orders", "clients", "menu", "stock")


class Startup(QThread):
    def __init__(self, database):
        super().__init__()
        self.database = database
        self.error = ""

    def run(self):
        try:
            self.database.start()
        except (StartupError, Problem) as exc:
            self.error = str(exc)
        except Exception:
            self.error = ("Не удалось подключиться к PostgreSQL. Проверьте установку сервера, "
                          "доступ к папке данных и свободное место.")


class Login(QWidget):
    def __init__(self, submit):
        super().__init__()
        self.setObjectName("page")
        box = vbox(self, 9)
        box.setContentsMargins(48, 28, 48, 30)
        box.addStretch()
        mark = label()
        mark.setPixmap(icon("coffee").pixmap(43, 43))
        box.addLayout(hbox(mark, label("Сеть кофеен", "brand"), None))
        box.addSpacing(15)
        box.addWidget(label("Вход в систему", "title"))
        box.addSpacing(9)
        self.login = entry("Введите логин", 64)
        self.password = entry("Введите пароль", 128)
        self.password.setEchoMode(self.password.EchoMode.Password)
        self.go = button("Войти", submit, "primary")
        self.go.setMinimumHeight(43)
        self.go.setEnabled(False)
        self.login.returnPressed.connect(self.password.setFocus)
        self.password.returnPressed.connect(self.go.click)
        box.addWidget(label("Логин", "field"))
        box.addWidget(self.login)
        box.addSpacing(4)
        box.addWidget(label("Пароль", "field"))
        box.addWidget(self.password)
        box.addSpacing(10)
        box.addWidget(self.go)
        self.hint = label("Подготовка PostgreSQL… Первый запуск может занять несколько минут.", "small", True)
        self.hint.setMinimumHeight(43)
        self.hint.setAlignment(Qt.AlignCenter)
        box.addWidget(self.hint)
        box.addStretch()

    def error(self, text):
        self.hint.setStyleSheet("color:#a53e2c")
        self.hint.setText(text)


class Workspace(QWidget):
    def __init__(self, service, logout):
        super().__init__()
        self.setObjectName("page")
        self.service = service
        self.user = service.profile()
        self.buttons = {}
        self.current = None
        self.order = None
        self.params = None
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(219)
        layout = vbox(sidebar, 4)
        layout.setContentsMargins(14, 21, 14, 15)
        mark = label()
        mark.setPixmap(icon("coffee").pixmap(32, 32))
        layout.addLayout(hbox(8, mark, label("Сеть кофеен", "brand"), None, gap=7))
        layout.addSpacing(17)
        manager = self.user["role"] == MANAGER
        for key in MANAGER_PAGES if manager else BARISTA_PAGES:
            nav = button(SECTIONS[key], lambda k=key: self.open(k), "nav")
            nav.setIconSize(QSize(20, 20))
            nav.setCheckable(True)
            self.buttons[key] = nav
            layout.addWidget(nav)
        layout.addStretch()
        layout.addWidget(rule())
        layout.addSpacing(6)
        self.person = label("", "field")
        self.role = label("", "small")
        self.refresh_identity()
        layout.addLayout(hbox(6, self.person, None))
        layout.addLayout(hbox(6, self.role, None))
        layout.addSpacing(2)
        layout.addWidget(button("Выход", logout, "nav"))
        self.stack = QStackedWidget()
        self.setLayout(hbox(sidebar, self.stack, gap=0))
        self.open("cafes" if manager else "new")

    def refresh_identity(self):
        self.user = self.service.profile()
        name = " ".join(self.user["name"].split()[:2])
        self.person.setText(self.person.fontMetrics().elidedText(name, Qt.ElideRight, 172))
        self.person.setToolTip(self.user["name"])
        self.role.setText(self.user["role"])

    def highlight(self):
        for key, nav in self.buttons.items():
            nav.setChecked(key == self.current)

    @safe
    def open(self, key):
        self.highlight()
        if key == "sales":
            dialog = ReportForm(self, self.service, self.params)
            if dialog.exec() != QDialog.Accepted:
                return
            self.params = dialog.values()
            page = Report(self.service, dialog, lambda: self.open("sales"))
        elif key == "orders":
            page = Orders(self.service)
        elif key == "new":
            if self.order is None:
                self.order = Checkout(self.service)
            else:
                self.order.update_products()
                if self.order.client:
                    client = self.service.find_client(self.order.client["phone"])
                    if client and client["id"] == self.order.client["id"]:
                        self.order.bind(client)
                    else:
                        self.order.forget()
            page = self.order
        elif key == "stock":
            page = Stock(self.service)
        else:
            page = Directory(self.service, key, self.refresh_identity)
        old = self.stack.currentWidget()
        if old is not page:
            self.stack.addWidget(page)
            self.stack.setCurrentWidget(page)
            if old is not None and old is not self.order:
                self.stack.removeWidget(old)
                old.deleteLater()
        self.current = key
        self.highlight()
        if key == "new":
            self.order.query.setFocus()


class Window(QMainWindow):
    def __init__(self, database):
        super().__init__()
        self.database = database
        self.setWindowTitle("Сеть кофеен")
        self.service = None
        self.first_run = False
        self.show_login()

    def show_login(self):
        self.signin = Login(self.authenticate)
        self.setCentralWidget(self.signin)
        self.setMinimumSize(415, 460)
        self.resize(446, 510)
        if self.service:
            self.signin.hint.clear()
            self.signin.go.setEnabled(True)
        self.signin.login.setFocus()
        self.center()

    def center(self):
        rect = self.screen().availableGeometry()
        self.move(rect.center()-self.rect().center())

    def ready(self):
        self.service = Service(self.database.engine)
        self.first_run = not has_manager(self.database.engine)
        self.signin.go.setEnabled(True)
        self.signin.hint.clear()
        if self.first_run:
            self.signin.hint.setText("Добавьте первую кофейню и учётную запись управляющего.")
            self.signin.go.setText("Начать работу")
            self.signin.login.setEnabled(False)
            self.signin.password.setEnabled(False)

    @safe
    def setup(self):
        cafe = edit_form(self, self.service, "cafes", {}, commit=cafe_values)
        if cafe.exec() != QDialog.Accepted:
            return
        data = cafe.values()
        create = lambda **employee: create_first_manager(self.database.engine, data, employee)
        owner = edit_form(self, self.service, "employees", {}, first_cafe=data["name"], commit=create)
        if owner.exec() == QDialog.Accepted:
            self.first_run = False
            self.show_login()
            self.signin.login.setText(owner.values()["login"])
            self.signin.password.setFocus()

    def authenticate(self):
        if self.first_run:
            self.setup()
            return
        try:
            self.service.login(self.signin.login.text(), self.signin.password.text())
            panel = Workspace(self.service, self.logout)
        except Exception as exc:
            self.signin.error(message(exc))
            self.signin.password.selectAll()
            self.signin.password.setFocus()
            return
        self.signin.password.clear()
        self.setCentralWidget(panel)
        self.panel = panel
        screen = self.screen().availableGeometry()
        self.setMinimumSize(960, 565)
        self.resize(min(1200, screen.width()-16), min(760, screen.height()-44))
        self.center()

    def logout(self):
        self.service.logout()
        self.panel = None
        if self.isMaximized():
            self.showNormal()
        self.show_login()


def main():
    # Проверка готовой сборки получает одноразовую БД и не читает данные пользователя.
    check = "--check" in sys.argv
    if check:
        temp = tempfile.TemporaryDirectory(prefix="CoffeeNetCheck-")
        with socket.socket() as test_socket:
            test_socket.bind(("127.0.0.1", 0))
            port = test_socket.getsockname()[1]
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QApplication(sys.argv)
    configure(app)
    if os.name == "nt" and "Segoe UI" not in QFontDatabase.families():
        for font in ("segoeui.ttf", "seguisb.ttf", "segoeuib.ttf"):
            QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"]) / "Fonts" / font))
    sys.excepthook = lambda _, exc, tb: app.exit(3) if check else alert(app.activeWindow(), message(exc))
    db = Database(temp.name, port) if check else Database()
    window = Window(db)
    worker = Startup(db)

    def connected():
        if worker.error:
            window.signin.error(worker.error)
            if check:
                app.exit(2)
        else:
            window.ready()
            if check:
                if not window.first_run:
                    app.exit(6)
                    return
                create_first_manager(db.engine,
                                     dict(name="Кофейня", address="Киров, Спасская, 1", phone="89000000111"),
                                     dict(name="Управляющий", login="admin", password="check123", phone="89000000112"))
                window.ready()
                window.show_login()
                window.service.login("admin", "check123")
                cafe = window.service.cafes()[0]["id"]
                window.service.save_employee("Бариста", "barista", "check123", "Бариста", cafe, "89000000113")
                for login, section in (("admin", "cafes"), ("barista", "new")):
                    window.signin.login.setText(login)
                    window.signin.password.setText("check123")
                    window.authenticate()
                    if not getattr(window, "panel", None) or window.panel.current != section:
                        app.exit(4)
                        return
                    window.logout()
                app.exit(0)

    worker.finished.connect(connected)
    window.show()
    worker.start()
    code = app.exec()
    worker.wait()
    try:
        db.close()
    except Exception:
        if check:
            return 5
        alert(None, "Не удалось завершить работу PostgreSQL. Проверьте журнал базы данных.")
    if check:
        temp.cleanup()
    return code


if __name__ == "__main__":
    sys.exit(main())


"""Касса бариста и журнал заказов."""
from functools import partial
from PySide6.QtCore import Qt, QStringListModel
from PySide6.QtWidgets import QCompleter, QDialog, QRadioButton, QWidget, QLineEdit
from PySide6.QtGui import QIntValidator
from pages import client_form
from widgets import (Page, Table, alert, button, entry, fmt, hbox, label, rub, safe)
from service import (CASH, CARD, MANAGER, STATUSES, ZERO, Problem, number, require)


class Orders(Page):
    def __init__(self, service):
        super().__init__(service, "Заказы")
        self.manager = service.profile()["role"] == MANAGER
        self.search = entry("Номер заказа", 10)
        self.search.setFixedWidth(180)
        self.search.returnPressed.connect(self.refresh)
        self.search.textChanged.connect(lambda t: None if t else self.refresh())
        self.advance_button = button("Изменить статус", self.advance, "primary")
        self.body.addLayout(hbox(self.search, button("Найти", self.refresh, glyph="search"),
                                 None, self.advance_button))
        self.table = Table(["№ заказа", "Время", "Позиции", "Сумма", "Тип оплаты", "Статус"],
                           2, (3,), "Заказы не найдены")
        self.body.addWidget(self.table, 1)
        self.info = label("", "small", True)
        self.body.addWidget(self.info)
        self.table.itemSelectionChanged.connect(self.selection)
        self.refresh()

    @safe
    def refresh(self, selected=None):
        value = self.search.text().strip()
        require(not value or (value.isdecimal() and 0 < int(value) <= 2147483647),
                "Введите целый положительный номер заказа.")
        data = self.service.orders(int(value) if value else None)
        self.table.load(data, lambda r: (r["id"], r["created_at"].strftime("%d.%m.%y  %H:%M"),
                                        r["items"], rub(r["amount"]), r["method"], r["status"]),
                        selected or (data[0]["id"] if len(data) == 1 else None))
        self.selection()

    def selection(self):
        order = self.table.current()
        state = order["status"] if order else None
        self.advance_button.setEnabled(state in STATUSES[:2])
        self.advance_button.setText({STATUSES[0]: "Отметить готовым", STATUSES[1]: "Выдать заказ",
                                     STATUSES[2]: "Заказ выдан"}.get(state, "Изменить статус"))
        info = ""
        if order:
            prefix = order["cafe"]+"     " if self.manager else ""
            info = prefix + order["items"]
            if order["amount"] != order["total"]:
                info += "     Списано бонусов  " + fmt(order["total"]-order["amount"])
        self.info.setText(info)
        self.info.setVisible(bool(info))

    @safe
    def advance(self):
        order = self.table.current()
        require(order, "Сначала выберите заказ.")
        self.service.advance(order["id"], order["status"])
        self.refresh(order["id"])


def read_amount(widget):
    return number(widget.text().strip() or "0", "Сумма", maximum=99999999999999)


class Checkout(Page):
    def __init__(self, service):
        super().__init__(service, "Новый заказ")
        self.cart = {}
        self.client = None
        self.top.addWidget(label(service.profile()["cafe"], "field"))
        self.body.setSpacing(9)
        self.query = entry("Название позиции меню")
        self.matches = QStringListModel(self)
        self.suggestions = QCompleter(self.matches, self)
        self.suggestions.setCaseSensitivity(Qt.CaseInsensitive)
        self.suggestions.setFilterMode(Qt.MatchContains)
        self.suggestions.setWidget(self.query)
        self.suggestions.activated[str].connect(self.choose_item)
        self.query.textEdited.connect(self.suggest)
        self.query.returnPressed.connect(self.find_item)
        self.body.addLayout(hbox(self.query, button("Найти", self.find_item)))
        self.body.addWidget(label("Текущий заказ", "heading"))
        self.table = Table(["Позиция", "Количество", "Цена", ""], 0, (2,),
                           "Введите название позиции или нажмите «Найти»")
        self.table.setSelectionMode(Table.NoSelection)
        head = self.table.horizontalHeader()
        head.setMinimumSectionSize(38)
        for column, width in [(1, 138), (2, 107), (3, 54)]:
            head.setSectionResizeMode(column, head.ResizeMode.Fixed)
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeaderItem(1).setTextAlignment(Qt.AlignCenter)
        self.table.verticalHeader().setDefaultSectionSize(54)
        self.body.addWidget(self.table, 1)
        self.gross = label("0 ₽", "heading")
        self.gross_title = label("Стоимость заказа", "small")
        self.due = label("0 ₽", "total")
        self.body.addLayout(hbox(label("К оплате", "heading"), self.due, None, self.gross_title, self.gross))
        self.body.addWidget(label("Поиск клиента", "heading"))
        self.phone = entry("Телефон клиента", 32)
        self.phone.setFixedWidth(180)
        self.phone.returnPressed.connect(self.find_client)
        self.phone.textEdited.connect(self.forget)
        self.add_client = button("Добавить", self.create_client)
        self.client_name = label("", "field", True)
        self.client_name.setMinimumWidth(10)
        client_row = hbox(self.phone, button("Найти", self.find_client), self.add_client, self.client_name)
        client_row.setStretch(3, 1)
        self.body.addLayout(client_row)
        self.balance = label("Бонусы", "small")
        self.spent = entry("0", 16)
        self.spent.setFixedWidth(115)
        self.spent.setEnabled(False)
        self.spent.textChanged.connect(self.calculate)
        self.body.addLayout(hbox(self.balance, 12, label("Списать бонусы", "small"), self.spent, None))
        self.cash, self.card = QRadioButton(CASH), QRadioButton(CARD)
        self.cash.setChecked(True)
        self.body.addLayout(hbox(label("Тип оплаты", "field"), self.cash, self.card, None, gap=12))
        self.received = entry("0,00", 18)
        self.received.setFixedWidth(147)
        self.received.textChanged.connect(self.calculate)
        self.received.returnPressed.connect(self.pay)
        self.given = label("Получено, ₽", "field")
        self.change_title, self.change = label("Сдача", "small"), label("0 ₽", "field")
        self.cash.toggled.connect(self.payment_mode)
        self.pay_button = button("Оплатить", self.pay, "primary")
        self.body.addLayout(hbox(self.given, self.received, self.change_title, self.change,
                                 None, self.pay_button))
        self.update_products()
        self.render_cart()

    def update_products(self):
        self.products = {p["name"]: p for p in self.service.menu(True)}
        self.matches.setStringList(list(self.products))

    def suggest(self, value):
        self.suggestions.setCompletionPrefix(value.strip())
        if value.strip():
            self.suggestions.complete()
        else:
            self.suggestions.popup().hide()

    @safe
    def find_item(self):
        self.update_products()
        value = self.query.text().casefold().strip()
        names = [name for name in self.products if value in name.casefold()]
        exact = [name for name in names if value == name.casefold()]
        require(names, "Нет доступных позиций. Измените запрос или проверьте стоп-лист.")
        if len(names) == 1 or exact:
            self.choose_item((exact or names)[0])
        else:
            self.query.setFocus()
            self.suggestions.setCompletionPrefix(self.query.text().strip())
            self.suggestions.complete()

    @safe
    def choose_item(self, name):
        self.suggestions.popup().hide()
        item = self.products.get(name)
        require(item, "Позиция недоступна.")
        key = item["id"]
        if key in self.cart:
            require(self.cart[key]["qty"] < 999, "Не более 999 единиц одной позиции.")
            self.cart[key]["qty"] += 1
        else:
            self.cart[key] = dict(item, qty=1)
        self.query.clear()
        self.render_cart()
        self.query.setFocus()

    def remove(self, key):
        self.cart.pop(key, None)
        self.render_cart()

    def quantity(self, key, value):
        if key in self.cart:
            self.cart[key]["qty"] = value
            self.calculate()

    def render_cart(self):
        self.table.load(list(self.cart.values()), lambda p: (p["name"], "", rub(p["price"]), ""))
        for row, (key, p) in enumerate(self.cart.items()):
            qty = QLineEdit(str(p["qty"]))
            qty.setValidator(QIntValidator(1, 999, qty))
            qty.setStyleSheet("QLineEdit { padding:0; min-height:28px; }")
            qty.setFixedSize(44, 30)
            qty.setAlignment(Qt.AlignCenter)
            qty.setAccessibleName("Количество — " + p["name"])
            qty.textChanged.connect(lambda t, k=key: self.quantity(k, int(t) if t.isdecimal() and int(t) else 1))
            qty.editingFinished.connect(lambda q=qty, r=p: q.setText(str(r["qty"])))
            minus = button("", lambda q=qty, r=p: q.setText(str(max(1, r["qty"]-1))), "compact", "minus")
            plus = button("", lambda q=qty, r=p: q.setText(str(min(999, r["qty"]+1))), "compact", "plus")
            minus.setAccessibleName("Уменьшить количество")
            plus.setAccessibleName("Увеличить количество")
            group = QWidget()
            group.setLayout(hbox(None, minus, qty, plus, None, gap=4))
            delete = button("", partial(self.remove, key), "compact", "delete")
            delete.setFixedSize(30, 30)
            delete.setToolTip("Убрать позицию")
            delete.setAccessibleName("Убрать " + p["name"])
            for col, control in [(1, group), (3, delete)]:
                cell = QWidget()
                layout = hbox(None, control, None, gap=0)
                cell.setLayout(layout)
                self.table.setCellWidget(row, col, cell)
        self.calculate()

    def forget(self):
        self.client = None
        self.client_name.clear()
        self.balance.setText("Бонусы")
        self.spent.clear()
        self.spent.setEnabled(False)
        self.add_client.show()

    def bind(self, record):
        self.client = record
        self.client_name.setText(record["name"])
        self.phone.setText(record["phone"])
        self.balance.setText("Бонусы  " + fmt(record["points"]))
        self.add_client.hide()
        self.spent.clear()
        self.spent.setEnabled(record["points"] > 0)

    @safe
    def find_client(self):
        self.forget()
        client = self.service.find_client(self.phone.text())
        if client:
            self.bind(client)
        else:
            self.client_name.setText("Клиент не найден")

    @safe
    def create_client(self):
        dialog = client_form(self, self.service, phone=self.phone.text())
        if dialog.exec() == QDialog.Accepted:
            self.bind(dialog.result_data)

    def payment_mode(self, cash):
        for w in (self.given, self.received, self.change_title, self.change):
            w.setVisible(cash)
        self.calculate()

    def calculate(self):
        total = sum((p["qty"] * p["price"] for p in self.cart.values()), ZERO)
        self.gross.setText(rub(total))
        show_gross = bool(self.spent.text().strip())
        self.gross_title.setVisible(show_gross)
        self.gross.setVisible(show_gross)
        try:
            spent = read_amount(self.spent)
            require(spent <= total and spent <= (self.client["points"] if self.client else 0))
            due = total - spent
            self.due.setText(rub(due))
        except Problem:
            self.due.setText("Проверьте бонусы")
            self.change.setText("—")
            return
        try:
            change = read_amount(self.received) - due
            self.change.setText(rub(change) if change >= 0 else "—")
        except Problem:
            self.change.setText("—")

    @safe
    def pay(self):
        require(self.cart, "Добавьте хотя бы одну позицию.")
        require(self.client, "Найдите или добавьте клиента по телефону.")
        self.pay_button.setEnabled(False)
        try:
            payment = self.service.checkout(
                self.client["id"], {k: v["qty"] for k, v in self.cart.items()},
                CASH if self.cash.isChecked() else CARD, read_amount(self.spent),
                read_amount(self.received) if self.cash.isChecked() else None,
                expected={k: v["price"] for k, v in self.cart.items()})
            body = f"Оплачено   {rub(payment['due'])}"
            if self.cash.isChecked():
                body += f"\nСдача   {rub(payment['change'])}"
            body += f"\nНачислено бонусов   {fmt(payment['earned'])}"
            self.cart.clear()
            self.phone.clear()
            self.query.clear()
            self.received.clear()
            self.forget()
            self.render_cart()
            alert(self, body, f"Заказ № {payment['id']} оформлен", True)
            self.update_products()
            self.query.setFocus()
        finally:
            self.pay_button.setEnabled(True)


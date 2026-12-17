"""Справочники, склад, зарплата и отчёт о продажах."""
from functools import partial
from PySide6.QtWidgets import QDialog
from service import MANAGER, BARISTA, CATEGORIES, AVAILABLE, STOP, INCOMING, WRITEOFF, UNITS, require
from widgets import (Form, Page, Table, button, combo, date_edit, entry, fmt,
                     hbox, label, rub, safe, rule)


def options(data):
    return [(x["name"], x["id"]) for x in data]


def client_form(parent, service, record=None, phone=""):
    data = record or {}
    form = Form(parent, "Клиент")
    form.field("name", "ФИО", entry("Фамилия, имя, отчество", 120), data.get("name"))
    form.field("phone", "Телефон", entry("+7 (___) ___-__-__", 32), data.get("phone", phone))
    form.commit = partial(service.save_client, record_id=data.get("id"))
    return form


def edit_form(parent, service, kind, data, *, first_cafe=None, commit=None):
    if kind == "clients":
        return client_form(parent, service, data)
    title, save = {
        "cafes": ("Кофейня", service.save_cafe),
        "employees": ("Сотрудник", service.save_employee),
        "menu": ("Позиция меню", service.save_item),
        "payroll": ("Зарплата сотрудника", service.save_salary)
    }[kind]
    form = Form(parent, title)
    form.commit = commit if commit is not None else partial(save, record_id=data.get("id"))

    def field(key, caption, widget):
        return form.field(key, caption, widget, data.get(key))

    if kind == "cafes":
        field("name", "Название", entry("Название кофейни"))
        field("address", "Адрес", entry("Город, улица, дом", 200))
        field("phone", "Телефон", entry("+7 (___) ___-__-__", 32))
    elif kind == "employees":
        field("name", "ФИО", entry("Фамилия, имя, отчество", 120))
        roles = [MANAGER] if first_cafe else [BARISTA, MANAGER]
        cafes = [(first_cafe, 0)] if first_cafe else options(service.cafes())
        field("role", "Должность", combo(roles))
        field("cafe_id", "Кофейня", combo(cafes))
        field("phone", "Телефон", entry("+7 (___) ___-__-__", 32))
        field("login", "Логин", entry("Логин для входа", 64))
        password = field("password", "Пароль", entry("Пусто — оставить прежний" if data else "Пароль для входа", 128))
        password.setEchoMode(password.EchoMode.Password)
    elif kind == "menu":
        field("name", "Название", entry("Название позиции"))
        field("category", "Категория", combo(CATEGORIES))
        field("price", "Цена, ₽", entry("0,00"))
        field("status", "Статус", combo([AVAILABLE, STOP]))
    else:
        field("employee_id", "Сотрудник", combo(options(service.employees())))
        field("starts", "Начало периода", date_edit(True))
        field("ends", "Конец периода", date_edit())
        field("hours", "Часы", entry("Часов за период"))
        field("rate", "Ставка, ₽/ч", entry("Оплата за час"))
        field("percent", "От продаж, %", entry("От 0 до 100"))
    return form


# Заголовки, растягиваемые и числовые колонки, способ отображения строки.
DIRECTORIES = {
    "cafes": ("Кофейни", ["Название", "Адрес", "Телефон"], (0, 1), (),
              lambda r: (r["name"], r["address"], r["phone"])),
    "employees": ("Сотрудники (пользователи)", ["Сотрудник", "Должность", "Кофейня", "Телефон"], 0, (),
                  lambda r: (r["name"], r["role"], r["cafe"], r["phone"])),
    "clients": ("Клиенты", ["ФИО", "Телефон", "Бонусы"], 0, (2,),
                lambda r: (r["name"], r["phone"], fmt(r["points"]))),
    "menu": ("Меню", ["Категория", "Позиция", "Цена", "Статус"], 1, (2,),
             lambda r: (r["category"], r["name"], rub(r["price"]), r["status"])),
    "payroll": ("Зарплата", ["Сотрудник", "Часы", "Ставка", "Процент", "К выплате"], 0, (1, 2, 3, 4),
                lambda r: (r["name"], fmt(r["hours"]), rub(r["rate"]), fmt(r["percent"])+" %", rub(r["payout"])))
}


class Directory(Page):
    def __init__(self, service, kind, refresh_identity):
        title, headers, stretch, right, self.formatter = DIRECTORIES[kind]
        super().__init__(service, title)
        self.kind = kind
        self.refresh_identity = refresh_identity
        self.table = Table(headers, stretch, right)
        if kind != "menu" or service.profile()["role"] == MANAGER:
            self.add = button("Добавить", self.edit, "primary", "plus")
            self.change = button("Изменить", lambda: self.edit(True), glyph="edit")
            self.top.addWidget(self.change)
            self.top.addWidget(self.add)
            self.change.setEnabled(False)
            self.table.cellDoubleClicked.connect(lambda *_: self.edit(True))
            self.table.itemSelectionChanged.connect(
                lambda: self.change.setEnabled(self.table.current() is not None))
        self.body.addWidget(self.table, 1)
        if kind == "payroll":
            self.detail = label("", "small", True)
            self.body.addWidget(self.detail)
            self.table.itemSelectionChanged.connect(self.details)
        self.refresh()

    def details(self):
        r = self.table.current()
        text = (f"Период с {r['starts']:%d.%m.%Y} по {r['ends']:%d.%m.%Y}     "
                f"Продажи за период   {rub(r['sales'])}") if r else "Выберите расчёт, чтобы увидеть период и продажи."
        self.detail.setText(text)
        self.detail.setVisible(bool(text))

    def refresh(self, selected=None):
        get = self.service.salaries if self.kind == "payroll" else getattr(self.service, self.kind)
        self.table.load(get(), self.formatter, selected)
        if self.kind == "payroll":
            self.details()

    @safe
    def edit(self, editing=False):
        data = self.table.current() if editing else {}
        require(data is not None, "Выберите строку в таблице.")
        dialog = edit_form(self, self.service, self.kind, data)
        if dialog.exec() == QDialog.Accepted:
            result = dialog.result_data
            self.refresh(result["id"] if isinstance(result, dict) else result)
            if self.kind in ("employees", "cafes"):
                self.refresh_identity()


class Stock(Page):
    def __init__(self, service):
        super().__init__(service, "Остатки")
        user = service.profile()
        self.cafe = user["cafe_id"]
        self.move_button = button("Движение ингредиента", self.movement, "primary", "plus")
        self.top.addWidget(self.move_button)
        if user["role"] == MANAGER:
            self.choose = combo(options(service.cafes()))
            self.choose.setMinimumWidth(255)
            self.choose.setCurrentIndex(self.choose.findData(self.cafe))
            self.select = button("Выбрать", self.switch)
            self.body.addLayout(hbox(label("Кофейня", "field"), self.choose, self.select, None))
            self.choose.currentIndexChanged.connect(self.pending)
        self.table = Table(["Ингредиент", "Остаток", "Состояние"], 0, (1,), "Зарегистрируйте первое поступление")
        self.body.addWidget(self.table)
        self.refresh()

    def pending(self):
        active = self.choose.currentData() == self.cafe
        self.move_button.setEnabled(active)
        self.table.setEnabled(active)
        self.select.setDefault(not active)

    @safe
    def switch(self):
        data = self.service.stock(self.choose.currentData())
        self.cafe = self.choose.currentData()
        self.refresh(data)
        self.pending()

    def refresh(self, data=None):
        self.items = self.service.stock(self.cafe) if data is None else data
        self.table.load(self.items, lambda x: (x["name"], fmt(x["quantity"], 3)+" "+x["unit"], x["state"]))

    @safe
    def movement(self):
        selected = self.table.current()
        dialog = Form(self, "Движение ингредиента")
        action = dialog.field("operation", "Тип операции", combo([INCOMING, WRITEOFF]))
        choices = combo([r["name"] for r in self.items])
        choices.setEditable(True)
        choices.setInsertPolicy(choices.InsertPolicy.NoInsert)
        choices.lineEdit().setMaxLength(100)
        choices.lineEdit().setPlaceholderText("Выберите или введите название")
        choices.setCurrentIndex(-1)
        dialog.field("name", "Ингредиент", choices)
        dialog.field("quantity", "Количество", entry("0"))
        unit = dialog.field("unit", "Ед. измерения", combo(UNITS))
        note = dialog.field("note", "Комментарий", entry("Сведения о поставке", 300))
        units = {r["name"].casefold(): r["unit"] for r in self.items}

        def sync_unit(name):
            known = units.get(name.strip().casefold())
            unit.setEnabled(not known)
            if known:
                unit.setCurrentText(known)

        action.currentTextChanged.connect(lambda t: note.setPlaceholderText(
            "Причина, например «Приготовление»" if t == WRITEOFF else "Сведения о поставке"))
        choices.currentTextChanged.connect(sync_unit)
        if selected:
            choices.setCurrentText(selected["name"])
        dialog.commit = partial(self.service.movement, cafe_id=self.cafe)
        if dialog.exec() == QDialog.Accepted:
            self.refresh()


class ReportForm(Form):
    def __init__(self, parent, service, params=None):
        super().__init__(parent, "Формирование отчета о продажах", "Сформировать")
        self.setMinimumWidth(495)
        self.service = service
        params = params or {}
        self.field("starts", "Начало периода", date_edit(True), params.get("starts"))
        self.field("ends", "Конец периода", date_edit(), params.get("ends"))
        self.cafe = self.field("cafe_id", "Кофейня",
                               combo([("Все кофейни", None)]+options(service.cafes())), params.get("cafe_id"))
        self.employee = self.field("employee_id", "Сотрудник", combo([]))
        self.cafe.currentIndexChanged.connect(lambda _: self.fill_employees())
        self.fill_employees()
        if params.get("employee_id"):
            self.employee.setCurrentIndex(max(0, self.employee.findData(params["employee_id"])))

    @safe
    def fill_employees(self):
        self.employee.clear()
        self.employee.addItem("Все сотрудники", None)
        cafe = self.cafe.currentData()
        self.employee.setEnabled(cafe is not None)
        if cafe is not None:
            for title, key in options(self.service.employees(cafe)):
                self.employee.addItem(title, key)

    def commit(self, **params):
        return self.service.report(**params)


class Report(Page):
    def __init__(self, service, dialog, back):
        super().__init__(service, "Продажи (отчёт)")
        self.top.addWidget(button("Назад", back, glyph="back"))
        params = dialog.values()
        data = dialog.result_data
        period = f"{params['starts']:%d.%m.%Y} — {params['ends']:%d.%m.%Y}"
        self.body.addLayout(hbox(label(dialog.cafe.currentText(), "field"), 10,
                                 label(dialog.employee.currentText(), "field"), None, label(period, "field")))
        self.table = Table(["Кофейня", "Сотрудник", "Позиция", "Количество", "Сумма"],
                           (1, 2), (3, 4), "За выбранный период продаж нет")
        self.table.load(data["rows"], lambda r: (r["cafe"], r["employee"], r["item_name"],
                                                r["qty"], rub(r["amount"])))
        self.body.addWidget(self.table, 1)
        self.body.addLayout(hbox(label("Наличные", "small"), label(rub(data["cash"]), "heading"), 12,
                                 label("Безналичные", "small"), label(rub(data["card"]), "heading"),
                                 None, label("Всего", "field"), label(rub(data["total"]), "total")))


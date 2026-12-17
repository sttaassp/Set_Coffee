from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import wraps
from hashlib import pbkdf2_hmac
from hmac import compare_digest
from pathlib import Path
import re
import secrets

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

MANAGER, BARISTA = "Управляющий", "Бариста"
CATEGORIES = ("Напитки", "Десерты", "Блюда")
AVAILABLE, STOP = "В продаже", "В стоп-листе"
CASH, CARD = "Наличные", "Безналичные"
STATUSES = ("Оформлен", "Готов", "Выдан")
UNITS = ("кг", "л", "шт")
INCOMING, WRITEOFF = "Поступление", "Списание"
BONUS_PERCENT = Decimal("5")
CENT = Decimal("0.01")
ZERO = Decimal(0)


class Problem(Exception):
    """Сообщение, которое можно показать пользователю."""


def require(condition, message="Проверьте введённые данные."):
    if not condition:
        raise Problem(message)


def clean(value, title, size=100, optional=False):
    value = str(value or "").strip()
    require(optional or value, f"Заполните поле «{title}».")
    require(len(value) <= size and "\x00" not in value, f"Проверьте поле «{title}» (до {size} знаков).")
    return value


def phone_key(phone):
    phone = clean(phone, "Телефон", 32)
    digits = re.sub("[^0-9]", "", phone)
    require(re.fullmatch(r"\+?[0-9 ()\-]+", phone) and 7 <= len(digits) <= 15,
            "Введите телефон из 7–15 цифр.")
    if len(digits) == 10:
        return "7" + digits
    if len(digits) == 11 and digits.startswith("8"):
        return "7" + digits[1:]
    return digits


def number(value, title, minimum=0, maximum=999999999, places=2):
    try:
        n = Decimal(str(value).strip().replace(",", ".").replace(" ", ""))
        if n.is_finite() and minimum <= n <= maximum and n == n.quantize(Decimal(1).scaleb(-places)):
            return n
    except (InvalidOperation, ValueError):
        pass
    raise Problem(f"Проверьте поле «{title}». Допустимо от {minimum} до {maximum}, "
                  f"знаков после запятой — до {places}.")


def money(n):
    return n.quantize(CENT, rounding=ROUND_HALF_UP)


def hash_password(password, salt=None):
    require(isinstance(password, str) and password.strip(), "Введите пароль.")
    require(len(password) <= 128, "Пароль должен содержать не более 128 символов.")
    salt = salt or secrets.token_hex(16)
    digest = pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600_000)
    return salt + "$" + digest.hex()


def rows(db, sql, **values):
    return [dict(row) for row in db.execute(text(sql), values).mappings()]


def one(db, sql, **values):
    row = db.execute(text(sql), values).mappings().first()
    require(row is not None, "Запись не найдена или уже изменена. Обновите список.")
    return dict(row)


def run(db, sql, **values):
    return db.execute(text(sql), values)


def initialize(engine):
    """Создаёт только структуру. Все справочники остаются пустыми."""
    with engine.begin() as db:
        if not db.scalar(text("SELECT to_regclass('public.employees') IS NOT NULL")):
            schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
            db.exec_driver_sql(schema)


def has_manager(engine):
    with engine.connect() as db:
        return bool(db.scalar(text("SELECT EXISTS(SELECT 1 FROM employees WHERE role='Управляющий')")))


def cafe_values(name, address, phone):
    phone_key(phone)
    return dict(n=clean(name, "Название"), a=clean(address, "Адрес", 200), p=phone.strip())


def create_first_manager(engine, cafe, employee):
    """Создаёт первую кофейню и её управляющего одной операцией."""
    cafe_data = cafe_values(**cafe)
    phone_key(employee["phone"])
    credentials = {
        "n": clean(employee["name"], "ФИО", 120),
        "l": clean(employee["login"], "Логин", 64),
        "h": hash_password(employee["password"]),
        "p": employee["phone"].strip(),
    }
    with engine.begin() as db:
        run(db, "LOCK TABLE employees IN EXCLUSIVE MODE")
        require(not db.scalar(text("SELECT EXISTS(SELECT 1 FROM employees)")),
                "Первый управляющий уже создан.")
        first_cafe = one(db, """INSERT INTO cafes(name,address,phone)
                                VALUES(:n,:a,:p) RETURNING id""", **cafe_data)
        run(db, """INSERT INTO employees(name,login,password_hash,role,cafe_id,phone)
                   VALUES(:n,:l,:h,'Управляющий',:c,:p)""", **credentials, c=first_cafe["id"])


def operation(manager=False):
    def decorate(method):
        @wraps(method)
        def guarded(self, *args, **kwargs):
            require(self._uid is not None, "Сначала войдите в систему.")
            try:
                with self._engine.begin() as db:
                    user = one(db, """SELECT e.id,e.name,e.role,e.cafe_id,c.name AS cafe
                                      FROM employees e JOIN cafes c ON e.cafe_id=c.id
                                      WHERE e.id=:uid FOR SHARE OF e""", uid=self._uid)
                    require(not manager or user["role"] == MANAGER,
                            "Операция доступна только управляющему.")
                    return method(self, db, user, *args, **kwargs)
            except IntegrityError as exc:
                raise Problem("Запись с такими данными уже существует или связанная запись изменилась.") from exc
        return guarded
    return decorate


def allowed_cafe(db, user, cafe_id):
    cafe = user["cafe_id"] if cafe_id is None else cafe_id
    require(user["role"] == MANAGER or cafe == user["cafe_id"], "Нет доступа к другой кофейне.")
    one(db, "SELECT id FROM cafes WHERE id=:i", i=cafe)
    return cafe


def _move(db, cafe, employee, operation, name, quantity, unit, note):
    name = clean(name, "Ингредиент")
    require(operation in (INCOMING, WRITEOFF) and unit in UNITS)
    qty = number(quantity, "Количество", Decimal("0.001"), places=3)
    require(unit != "шт" or qty == int(qty), "Количество в штуках должно быть целым.")
    note = clean(note, "Комментарий", 300, optional=operation == INCOMING)
    key = " ".join(name.casefold().split())
    if operation == INCOMING:
        run(db, """INSERT INTO ingredients(name,name_key,unit) VALUES(:name,:key,:unit)
                   ON CONFLICT(name_key) DO NOTHING""", name=name, key=key, unit=unit)
    ingredient = rows(db, "SELECT id,unit FROM ingredients WHERE name_key=:key", key=key)
    require(ingredient, "Ингредиент не поступал в кофейню.")
    require(ingredient[0]["unit"] == unit, "Единица измерения этого ингредиента — " + ingredient[0]["unit"] + ".")
    item = ingredient[0]["id"]
    run(db, """INSERT INTO balances(cafe_id,ingredient_id) VALUES(:c,:i)
               ON CONFLICT DO NOTHING""", c=cafe, i=item)
    delta = qty if operation == INCOMING else -qty
    updated = run(db, """UPDATE balances SET quantity=quantity+:d
                        WHERE cafe_id=:c AND ingredient_id=:i AND quantity+:d>=0
                        RETURNING quantity""", d=delta, c=cafe, i=item).scalar()
    require(updated is not None, "Для списания недостаточно остатка в этой кофейне.")
    kind = "Расход" if operation == WRITEOFF and note.casefold().startswith("приготовление") else operation
    run(db, """INSERT INTO movements(cafe_id,ingredient_id,employee_id,operation,quantity,note)
               VALUES(:c,:i,:e,:k,:q,:n)""", c=cafe, i=item, e=employee, k=kind, q=qty, n=note)
    return updated


def check_period(start, end):
    require(isinstance(start, date) and isinstance(end, date) and start <= end,
            "Дата начала периода должна быть не позже даты окончания.")


class Service:
    def __init__(self, engine):
        self._engine = engine
        self._uid = None

    def login(self, login, password):
        self.logout()
        login = clean(login, "Логин", 64)
        with self._engine.connect() as db:
            data = rows(db, "SELECT id,password_hash FROM employees WHERE login=:l", l=login)
        stored = data[0]["password_hash"] if data else "0" * 32 + "$"
        test = hash_password(password, stored.split("$")[0])
        require(compare_digest(test, stored) and data, "Неверный логин или пароль.")
        self._uid = data[0]["id"]
        return self.profile()

    def logout(self):
        self._uid = None

    @operation()
    def profile(self, db, user):
        return user

    @operation(manager=True)
    def cafes(self, db, user):
        return rows(db, "SELECT * FROM cafes ORDER BY name")

    @operation(manager=True)
    def save_cafe(self, db, user, name, address, phone, record_id=None):
        args = cafe_values(name, address, phone)
        require(not rows(db, "SELECT id FROM cafes WHERE name=:n AND id IS DISTINCT FROM :i",
                         n=args["n"], i=record_id), "Кофейня с таким названием уже есть.")
        if record_id is None:
            sql = "INSERT INTO cafes(name,address,phone) VALUES(:n,:a,:p)"
        else:
            sql = "UPDATE cafes SET name=:n,address=:a,phone=:p WHERE id=:i"
        return one(db, sql + " RETURNING id", **args, i=record_id)["id"]

    @operation(manager=True)
    def employees(self, db, user, cafe_id=None):
        sql = """SELECT e.id,e.name,e.login,e.role,e.cafe_id,e.phone,c.name AS cafe FROM employees e
                 JOIN cafes c ON e.cafe_id=c.id"""
        if cafe_id is not None:
            sql += " WHERE e.cafe_id=:c"
        return rows(db, sql + " ORDER BY e.name", c=cafe_id)

    @operation(manager=True)
    def save_employee(self, db, user, name, login, password, role, cafe_id, phone, record_id=None):
        require(role in (MANAGER, BARISTA), "Выберите должность.")
        require(record_id != user["id"] or role == MANAGER, "Нельзя лишить себя прав управляющего.")
        require(cafe_id is not None, "Выберите кофейню.")
        phone_key(phone)
        login = clean(login, "Логин", 64)
        require(not rows(db, "SELECT id FROM employees WHERE login=:l AND id IS DISTINCT FROM :i",
                         l=login, i=record_id), "Этот логин уже занят.")
        values = dict(n=clean(name, "ФИО", 120), l=login, r=role, c=cafe_id, p=phone.strip(),
                      h=hash_password(password) if password or record_id is None else None, i=record_id)
        if record_id is None:
            sql = """INSERT INTO employees(name,login,password_hash,role,cafe_id,phone)
                     VALUES(:n,:l,:h,:r,:c,:p)"""
        else:
            sql = """UPDATE employees SET name=:n,login=:l,password_hash=coalesce(:h,password_hash),
                     role=:r,cafe_id=:c,phone=:p WHERE id=:i"""
        return one(db, sql + " RETURNING id", **values)["id"]

    @operation()
    def menu(self, db, user, available_only=False):
        sql = "SELECT * FROM current_menu"
        if available_only:
            sql += " WHERE status='В продаже'"
        return rows(db, sql + " ORDER BY CASE category WHEN 'Напитки' THEN 1 WHEN 'Десерты' THEN 2 ELSE 3 END,name")

    @operation(manager=True)
    def save_item(self, db, user, name, category, price, status, record_id=None):
        price = number(price, "Цена", CENT)
        require(category in CATEGORIES and status in (AVAILABLE, STOP))
        args = dict(n=clean(name, "Название"), c=category, s=status, i=record_id)
        require(not rows(db, "SELECT id FROM menu WHERE name=:n AND id IS DISTINCT FROM :i",
                         n=args["n"], i=record_id), "Такая позиция уже есть в меню.")
        old = None
        if record_id is None:
            record_id = one(db, """INSERT INTO menu(name,category,status) VALUES(:n,:c,:s) RETURNING id""", **args)["id"]
        else:
            one(db, """UPDATE menu SET name=:n,category=:c,status=:s
                       WHERE id=:i RETURNING id""", **args)
            old = one(db, "SELECT price FROM current_menu WHERE id=:i", i=record_id)["price"]
        if price != old:
            run(db, "INSERT INTO prices(item_id,price) VALUES(:i,:p)", i=record_id, p=price)
        return record_id

    @operation()
    def clients(self, db, user):
        return rows(db, "SELECT id,name,phone,points FROM clients ORDER BY name")

    @operation()
    def find_client(self, db, user, phone):
        found = rows(db, "SELECT id,name,phone,points FROM clients WHERE phone_key=:p", p=phone_key(phone))
        return found[0] if found else None

    @operation()
    def save_client(self, db, user, name, phone, record_id=None):
        key = phone_key(phone)
        require(not rows(db, "SELECT id FROM clients WHERE phone_key=:k AND id IS DISTINCT FROM :i",
                         k=key, i=record_id), "Клиент с таким телефоном уже зарегистрирован.")
        if record_id is None:
            sql = "INSERT INTO clients(name,phone,phone_key) VALUES(:n,:p,:k)"
        else:
            sql = "UPDATE clients SET name=:n,phone=:p,phone_key=:k WHERE id=:i"
        return one(db, sql + " RETURNING id,name,phone,points",
                   n=clean(name, "ФИО", 120), p=phone.strip(), k=key, i=record_id)

    @operation()
    def stock(self, db, user, cafe_id=None):
        cafe = allowed_cafe(db, user, cafe_id)
        return rows(db, """SELECT i.id,i.name,b.quantity,i.unit,
                     CASE WHEN b.quantity=0 THEN 'Нет в наличии'
                     WHEN b.quantity<=1 THEN 'Заканчивается' ELSE 'В наличии' END AS state
                     FROM balances b JOIN ingredients i ON i.id=b.ingredient_id
                     WHERE b.cafe_id=:c ORDER BY i.name""", c=cafe)

    @operation()
    def movement(self, db, user, cafe_id, operation, name, quantity, unit, note):
        cafe = allowed_cafe(db, user, cafe_id)
        return _move(db, cafe, user["id"], operation, name, quantity, unit, note)

    @operation()
    def checkout(self, db, user, client_id, cart, method, spent=0, received=None, expected=None):
        """cart = {id позиции: количество}. Цены проверяются повторно под блокировкой."""
        require(user["role"] == BARISTA, "Заказы оформляет бариста.")
        require(cart, "Добавьте хотя бы одну позицию.")
        require(client_id, "Найдите или добавьте клиента.")
        require(method in (CASH, CARD), "Выберите тип оплаты.")
        client = one(db, "SELECT points FROM clients WHERE id=:i FOR UPDATE", i=client_id)
        ids = sorted(cart)
        run(db, "SELECT id FROM menu WHERE id=ANY(:ids) ORDER BY id FOR SHARE", ids=ids)
        products = rows(db, "SELECT * FROM current_menu WHERE id=ANY(:ids) ORDER BY id", ids=ids)
        require(len(products) == len(cart), "Состав меню изменился. Проверьте заказ.")
        gross = ZERO
        for item in products:
            i = item["id"]
            require(item["status"] == AVAILABLE, f"«{item['name']}» в стоп-листе. Уберите позицию.")
            require(expected is None or expected.get(i) == item["price"],
                    f"Цена «{item['name']}» изменилась. Удалите и добавьте позицию заново.")
            require(type(cart[i]) is int and 1 <= cart[i] <= 999, "Количество должно быть от 1 до 999.")
            gross += item["price"] * cart[i]
        spent = number(spent, "Списать бонусы", maximum=9999999999999)
        require(spent <= min(gross, client["points"]), "Проверьте сумму списания и баланс клиента.")
        earned = money(gross * BONUS_PERCENT / 100)
        due = gross - spent
        cash = number(received, "Получено", maximum=99999999999999) if method == CASH else due
        require(cash >= due, "Внесённой суммы недостаточно.")
        oid = one(db, """INSERT INTO orders(cafe_id,employee_id,client_id,total,earned,spent)
                         VALUES(:c,:e,:client,:gross,:earn,:spent) RETURNING id""",
                  c=user["cafe_id"], e=user["id"], client=client_id, gross=gross,
                  earn=earned, spent=spent)["id"]

        subtotal = allocated = ZERO
        for item in products:
            i = item["id"]
            subtotal += item["price"] * cart[i]
            target = money(subtotal * due / gross)
            run(db, """INSERT INTO order_items(order_id,item_id,item_name,qty,price,amount)
                       VALUES(:o,:i,:n,:q,:p,:a)""", o=oid, i=i, n=item["name"], q=cart[i],
                p=item["price"], a=target-allocated)
            allocated = target
        run(db, """INSERT INTO payments(order_id,method,amount,received) VALUES(:o,:m,:a,:r)""",
            o=oid, m=method, a=due, r=cash)
        run(db, "UPDATE clients SET points=points+:earned-:spent WHERE id=:i",
            i=client_id, earned=earned, spent=spent)
        return dict(id=oid, total=gross, due=due, change=cash-due, earned=earned, spent=spent)

    @operation()
    def orders(self, db, user, order_id=None):
        sql = """SELECT o.id,o.created_at,c.name AS cafe,o.total,p.amount,p.method,o.status,
                 string_agg(i.item_name || ' × ' || i.qty::text, ', ' ORDER BY i.item_id) AS items
                 FROM orders o JOIN cafes c ON o.cafe_id=c.id
                 JOIN order_items i ON i.order_id=o.id JOIN payments p ON p.order_id=o.id
                 WHERE true"""
        if user["role"] != MANAGER:
            sql += " AND o.cafe_id=:c"
        if order_id is not None:
            sql += " AND o.id=:oid"
        return rows(db, sql + " GROUP BY o.id,c.name,p.order_id ORDER BY o.id DESC",
                    c=user["cafe_id"], oid=order_id)

    @operation()
    def advance(self, db, user, order_id, expected_status):
        require(expected_status in STATUSES[:2], "Заказ уже выдан.")
        next_status = STATUSES[STATUSES.index(expected_status)+1]
        sql = "UPDATE orders SET status=:new WHERE id=:i AND status=:old"
        if user["role"] != MANAGER:
            sql += " AND cafe_id=:c"
        result = run(db, sql, new=next_status, i=order_id, old=expected_status, c=user["cafe_id"])
        require(result.rowcount == 1, "Заказ не найден или его статус уже изменился.")
        return next_status

    @operation(manager=True)
    def salaries(self, db, user):
        return rows(db, """SELECT p.*,e.name FROM payroll p JOIN employees e ON e.id=p.employee_id
                           WHERE p.current_version ORDER BY p.ends DESC,e.name,p.id DESC""")

    @operation(manager=True)
    def save_salary(self, db, user, employee_id, starts, ends, hours, rate, percent, record_id=None):
        check_period(starts, ends)
        hours = number(hours, "Часы", maximum=9999999)
        rate = number(rate, "Ставка")
        percent = number(percent, "Процент", maximum=100)
        one(db, "SELECT id FROM employees WHERE id=:i", i=employee_id)
        if record_id is not None:
            one(db, """UPDATE payroll SET current_version=false
                       WHERE id=:i AND current_version RETURNING id""", i=record_id)
        period = dict(e=employee_id, start=starts, end=ends)
        require(not rows(db, """SELECT id FROM payroll WHERE current_version AND employee_id=:e
                                AND starts=:start AND ends=:end""", **period),
                "Расчёт за этот период уже есть. Выберите его и нажмите «Изменить».")
        sales = db.scalar(text("""SELECT coalesce(sum(p.amount),0) FROM payments p
                        JOIN orders o ON o.id=p.order_id WHERE o.employee_id=:e
                        AND o.created_at>=:start AND o.created_at<(:end + 1)"""), period)
        payout = money(hours*rate + sales*percent/100)
        return one(db, """INSERT INTO payroll(employee_id,starts,ends,hours,rate,percent,sales,payout,previous_id)
                          VALUES(:e,:start,:end,:h,:r,:pct,:sales,:pay,:prev) RETURNING id,payout,sales""",
                   **period, h=hours, r=rate, pct=percent, sales=sales, pay=payout, prev=record_id)

    @operation(manager=True)
    def report(self, db, user, starts, ends, cafe_id=None, employee_id=None):
        check_period(starts, ends)
        require(cafe_id is not None or employee_id is None, "Сначала укажите кофейню.")
        filters = "created_at>=:start AND created_at<(:end + 1)"
        if cafe_id is not None:
            allowed_cafe(db, user, cafe_id)
            filters += " AND s.cafe_id=:c"
        if employee_id is not None:
            require(rows(db, "SELECT id FROM employees WHERE id=:e AND cafe_id=:c",
                         c=cafe_id, e=employee_id), "Сотрудник не закреплён за этой кофейней.")
            filters += " AND s.employee_id=:e"
        data = rows(db, f"""SELECT c.name AS cafe,e.name AS employee,s.item_name,
                        sum(s.qty) AS qty,sum(s.amount) AS amount,
                        coalesce(sum(s.amount) FILTER(WHERE s.method='Наличные'),0) AS cash
                        FROM sales s JOIN cafes c ON s.cafe_id=c.id JOIN employees e ON s.employee_id=e.id
                        WHERE {filters} GROUP BY c.id,e.id,s.item_id,s.item_name
                        ORDER BY c.name,e.name,s.item_name""",
                    start=starts, end=ends, c=cafe_id, e=employee_id)
        total = sum((x["amount"] for x in data), ZERO)
        cash = sum((x["cash"] for x in data), ZERO)
        return dict(rows=data, total=total, cash=cash, card=total-cash)



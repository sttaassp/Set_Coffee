-- Сеть кофеен. Схема создаётся один раз внутри отдельной локальной БД.
CREATE TABLE IF NOT EXISTS cafes (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name varchar(100) NOT NULL UNIQUE,
    address varchar(200) NOT NULL,
    phone varchar(32) NOT NULL
);

CREATE TABLE IF NOT EXISTS employees (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name varchar(120) NOT NULL,
    login varchar(64) NOT NULL UNIQUE,
    password_hash text NOT NULL,
    role varchar(20) NOT NULL CHECK (role IN ('Управляющий', 'Бариста')),
    cafe_id integer NOT NULL REFERENCES cafes,
    phone varchar(32) NOT NULL
);

CREATE TABLE IF NOT EXISTS clients (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name varchar(120) NOT NULL,
    phone varchar(32) NOT NULL,
    phone_key varchar(15) UNIQUE NOT NULL,
    points numeric(16,2) NOT NULL DEFAULT 0 CHECK (points >= 0)
);

CREATE TABLE IF NOT EXISTS menu (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name varchar(100) NOT NULL UNIQUE,
    category varchar(20) NOT NULL CHECK (category IN ('Напитки', 'Десерты', 'Блюда')),
    status varchar(20) NOT NULL CHECK (status IN ('В продаже', 'В стоп-листе'))
);

CREATE TABLE IF NOT EXISTS prices (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    item_id integer NOT NULL REFERENCES menu,
    valid_from timestamptz NOT NULL DEFAULT clock_timestamp(),
    price numeric(12,2) NOT NULL CHECK (price > 0)
);
CREATE INDEX IF NOT EXISTS prices_current ON prices(item_id,valid_from DESC,id DESC);

CREATE OR REPLACE VIEW current_menu AS
SELECT m.*, p.price FROM menu m
JOIN LATERAL (
    SELECT price FROM prices WHERE item_id=m.id AND valid_from <= statement_timestamp()
    ORDER BY valid_from DESC, id DESC LIMIT 1
) p ON true;

CREATE TABLE IF NOT EXISTS orders (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    cafe_id integer NOT NULL REFERENCES cafes,
    employee_id integer NOT NULL REFERENCES employees,
    client_id integer NOT NULL REFERENCES clients,
    status varchar(16) NOT NULL DEFAULT 'Оформлен' CHECK (status IN ('Оформлен', 'Готов', 'Выдан')),
    total numeric(16,2) NOT NULL CHECK (total > 0),
    spent numeric(16,2) NOT NULL CHECK (spent >= 0 AND spent <= total),
    earned numeric(16,2) NOT NULL CHECK (earned >= 0)
);
CREATE INDEX IF NOT EXISTS orders_cafe ON orders(cafe_id, created_at);
CREATE INDEX IF NOT EXISTS orders_employee ON orders(employee_id, created_at);
CREATE INDEX IF NOT EXISTS orders_time ON orders(created_at);

-- Строки связаны с меню, но сохраняют и название, и цену на момент оформления.
CREATE TABLE IF NOT EXISTS order_items (
    order_id integer NOT NULL REFERENCES orders,
    item_id integer NOT NULL REFERENCES menu,
    item_name varchar(100) NOT NULL,
    qty integer NOT NULL CHECK (qty > 0),
    price numeric(12,2) NOT NULL CHECK (price > 0),
    amount numeric(16,2) NOT NULL CHECK (amount BETWEEN 0 AND qty*price),
    PRIMARY KEY (order_id,item_id)
);

CREATE TABLE IF NOT EXISTS payments (
    order_id integer PRIMARY KEY REFERENCES orders,
    method varchar(20) NOT NULL CHECK (method IN ('Наличные','Безналичные')),
    amount numeric(16,2) NOT NULL CHECK (amount >= 0),
    received numeric(16,2) NOT NULL CHECK (received >= amount),
    CHECK (method = 'Наличные' OR amount = received)
);

-- Оплаченная строка заказа является продажей. Представление исключает дублирование.
CREATE OR REPLACE VIEW sales AS
SELECT o.created_at, o.cafe_id, o.employee_id, p.method, i.*
FROM orders o JOIN payments p ON p.order_id=o.id
JOIN order_items i ON i.order_id=o.id;

CREATE TABLE IF NOT EXISTS ingredients (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name varchar(100) NOT NULL,
    name_key varchar(200) UNIQUE NOT NULL,
    unit varchar(4) NOT NULL CHECK (unit IN ('кг','л','шт'))
);

CREATE TABLE IF NOT EXISTS balances (
    cafe_id integer REFERENCES cafes,
    ingredient_id integer REFERENCES ingredients,
    quantity numeric(16,3) NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    PRIMARY KEY (cafe_id,ingredient_id)
);

CREATE TABLE IF NOT EXISTS movements (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    cafe_id integer NOT NULL,
    ingredient_id integer NOT NULL,
    employee_id integer NOT NULL REFERENCES employees,
    operation varchar(20) NOT NULL CHECK (operation IN ('Поступление','Расход','Списание')),
    quantity numeric(16,3) NOT NULL CHECK (quantity > 0),
    note varchar(300) NOT NULL,
    FOREIGN KEY (cafe_id,ingredient_id) REFERENCES balances
);

-- При редактировании сохраняется предыдущая версия расчёта.
CREATE TABLE IF NOT EXISTS payroll (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    employee_id integer NOT NULL REFERENCES employees,
    starts date NOT NULL,
    ends date NOT NULL CHECK (ends >= starts),
    hours numeric(9,2) NOT NULL CHECK (hours >= 0),
    rate numeric(12,2) NOT NULL CHECK (rate >= 0),
    percent numeric(5,2) NOT NULL CHECK (percent BETWEEN 0 AND 100),
    sales numeric(18,2) NOT NULL CHECK (sales >= 0),
    payout numeric(18,2) NOT NULL CHECK (payout >= 0),
    saved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    previous_id integer UNIQUE REFERENCES payroll,
    current_version boolean NOT NULL DEFAULT true
);
CREATE UNIQUE INDEX IF NOT EXISTS payroll_period ON payroll(employee_id,starts,ends) WHERE current_version;


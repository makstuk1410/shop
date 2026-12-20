from flask import Flask, render_template, request, jsonify
import psycopg
import os

app = Flask(__name__)
DATABASE_URL = os.environ.get('DATABASE_URL', 'postgresql://localhost/bakery')

def get_db():
    # psycopg 3 connect
    conn = psycopg.connect(DATABASE_URL)
    conn.autocommit = False
    return conn

def dict_from_row(cursor, row):
    """Konwertuj wiersz PostgreSQL do słownika"""
    if row is None:
        return None
    columns = [desc[0] for desc in cursor.description]
    return dict(zip(columns, row))

def init_db():
    """Inicjalizuj bazę danych PostgreSQL"""
    conn = get_db()
    cursor = conn.cursor()
    
    # Twórz tabele jeśli nie istnieją
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS customers (
            id SERIAL PRIMARY KEY,
            name TEXT NOT NULL,
            phone TEXT NOT NULL,
            delivery_date TEXT NOT NULL DEFAULT '23.12',
            notes TEXT DEFAULT ''
        )
    ''')
    
    cursor.execute("ALTER TABLE customers ADD COLUMN IF NOT EXISTS notes TEXT DEFAULT ''")

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS products (
            id SERIAL PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            price REAL NOT NULL DEFAULT 0
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS orders (
            id SERIAL PRIMARY KEY,
            customer_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL,
            delivered BOOLEAN DEFAULT FALSE,
            delivery_date TEXT NOT NULL DEFAULT '23.12',
            FOREIGN KEY (customer_id) REFERENCES customers(id),
            FOREIGN KEY (product_id) REFERENCES products(id)
        )
    ''')
    
    cursor.execute('ALTER TABLE products ADD COLUMN IF NOT EXISTS active BOOLEAN NOT NULL DEFAULT TRUE')
    cursor.execute('ALTER TABLE orders ADD COLUMN IF NOT EXISTS unit_price NUMERIC(10,2)')
    # Snapshot historical prices BEFORE updating the offer.
    cursor.execute('UPDATE orders o SET unit_price = p.price FROM products p WHERE o.product_id = p.id AND o.unit_price IS NULL')
    cursor.execute('UPDATE orders o SET delivery_date = c.delivery_date FROM customers c WHERE o.customer_id = c.id AND o.delivery_date <> c.delivery_date')
    sync_offer(cursor)
    conn.commit()
    conn.close()


OFFER = [
    ('pszenny czysty', 'Pszenny czysty 500 g', 13),
    ('pszenny mak', 'Pszenny mak 500 g', 13),
    ('pszenny sezam', 'Pszenny sezam 500 g', 13),
    ('pszenno-żytni', 'Pszenno-żytni 500 g', 13),
    ('pszenno-orkiszowy', 'Pszenno-orkiszowy 500 g', 13),
    (None, 'Chleb Borodyński 500 g', 13),
    ('foremowy duży pszenno-żytni', 'Foremkowy duży pszenno-żytni 1000 g', 18),
    ('foremowy duży pszenno-orkiszowy', 'Foremkowy duży pszenno-orkiszowy 1000 g', 18),
    ('foremowy żytni 100% z ziarnami', 'Foremkowy żytni 100% z ziarnami 1000 g', 18),
    ('foremowy żytni 100% czysty', 'Foremkowy żytni 100% czysty 1000 g', 18),
    (None, 'Makowiec Austriacki (gluten free)', 65),
    (None, 'Sernik Baskijski waniliowy', 70),
    (None, 'Strucla z jabłkiem, wanilią i cynamonem', 50),
    (None, 'Ciasto pomarańczowe (gluten free)', 40),
    (None, 'Stollen z marcepanem i bakaliami', 50),
    ('panettone 300g', 'Panettone 300 g', 55),
    ('panettone 500g', 'Panettone 500 g', 75),
]


def sync_offer(cursor):
    cursor.execute('UPDATE products SET active = FALSE')
    for old_name, name, price in OFFER:
        if old_name:
            cursor.execute('UPDATE products SET name = %s WHERE name = %s AND NOT EXISTS (SELECT 1 FROM products WHERE name = %s)', (name, old_name, name))
        cursor.execute('INSERT INTO products (name, price, active) VALUES (%s, %s, TRUE) ON CONFLICT (name) DO UPDATE SET price = EXCLUDED.price, active = TRUE', (name, price))


@app.before_request
def validate_request():
    if request.method in ('POST', 'PUT') and request.endpoint not in ('mark_delivered', 'ensure_default_products'):
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify(error='Wymagany obiekt JSON'), 400
        if 'delivery_date' in data and data['delivery_date'] not in ('23.12', '24.12'):
            return jsonify(error='Nieprawidłowy dzień odbioru'), 400
    if request.args.get('delivery_date', '23.12') not in ('23.12', '24.12'):
        return jsonify(error='Nieprawidłowy dzień odbioru'), 400


@app.route('/')
def index():
    return render_template('index.html', offer_names=[name for _, name, _ in OFFER])

@app.route('/customers', methods=['GET'])
def get_customers():
    delivery_date = request.args.get('delivery_date', '23.12')
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM customers WHERE delivery_date = %s ORDER BY name', (delivery_date,))
    customers = [dict_from_row(cursor, row) for row in cursor.fetchall()]
    conn.close()
    return jsonify(customers)

@app.route('/customer/add', methods=['POST'])
def add_customer():
    return save_customers([request.json], single=True)


@app.post('/customers/bulk')
def bulk_customers():
    return save_customers(request.json.get('rows'), single=False)


def phone_key(phone):
    digits = ''.join(c for c in phone if c.isdecimal())
    return digits[-9:] if len(digits) in (11, 13) and digits[:-9] in ('48', '0048') else digits


def save_customers(rows, single):
    day = request.json.get('delivery_date')
    if single and day is None:
        day = '23.12'
    if not day or not isinstance(rows, list) or not rows:
        return jsonify(error='Wybierz dzień i dodaj klientów.'), 400

    with get_db() as conn:
        # Serialize duplicate checks for the same pickup day across workers.
        conn.execute('SELECT pg_advisory_xact_lock(8135, %s)', (int(day[:2]),))
        phones = {phone_key(r[0]) for r in conn.execute(
            'SELECT phone FROM customers WHERE delivery_date = %s', (day,))}
        prices = dict(conn.execute('SELECT id, price FROM products WHERE active FOR SHARE').fetchall())
        validated = []
        for number, row in enumerate(rows, 1):
            if isinstance(row, dict) and type(row.get('line')) is int:
                number = row['line']
            prefix = f'Wiersz {number}: ' if not single else ''
            if not isinstance(row, dict) or not all(isinstance(row.get(k, ''), str) for k in ('name', 'phone', 'notes')):
                return jsonify(error=prefix + 'Nieprawidłowe dane.'), 400
            name = row.get('name', '').strip()
            phone = row.get('phone', '').strip()
            key = phone_key(phone)
            if not name or not key:
                return jsonify(error=prefix + 'Podaj imię i telefon.'), 400
            if key in phones:
                return jsonify(error=prefix + f'Telefon {phone} już występuje w dniu {day}. Sprawdź klientów i tabelę.'), 409
            phones.add(key)
            items = row.get('items', [])
            if not isinstance(items, list) or (not items and not single):
                return jsonify(error=prefix + 'Dodaj produkty.'), 400
            order = {}
            try:
                for item in items:
                    pid = positive_int(item['product_id'])
                    if pid not in prices or pid in order:
                        raise ValueError()
                    order[pid] = positive_int(item['quantity'])
            except (TypeError, KeyError, ValueError):
                return jsonify(error=prefix + 'Sprawdź produkt i ilość.'), 400
            validated.append((name, phone, row.get('notes', ''), order))

        for name, phone, notes, order in validated:
            customer_id = conn.execute(
                'INSERT INTO customers (name, phone, delivery_date, notes) VALUES (%s, %s, %s, %s) RETURNING id',
                (name, phone, day, notes)).fetchone()[0]
            if order:
                conn.cursor().executemany(
                    'INSERT INTO orders (customer_id, product_id, quantity, delivery_date, unit_price) VALUES (%s,%s,%s,%s,%s)',
                    [(customer_id, pid, qty, day, prices[pid]) for pid, qty in order.items()])
    if single:
        return jsonify(id=customer_id, name=name, phone=phone, delivery_date=day, notes=notes)
    return jsonify(inserted=len(validated))


@app.put('/customer/<int:customer_id>/phone')
def update_phone(customer_id):
    phone = request.json.get('phone')
    if not isinstance(phone, str) or not phone_key(phone):
        return jsonify(error='Podaj numer telefonu.'), 400
    phone = phone.strip()
    with get_db() as conn:
        customer = conn.execute('SELECT delivery_date FROM customers WHERE id = %s FOR UPDATE',
                                (customer_id,)).fetchone()
        if not customer:
            return jsonify(error='Nie znaleziono klienta.'), 404
        day = customer[0]
        conn.execute('SELECT pg_advisory_xact_lock(8135, %s)', (int(day[:2]),))
        others = conn.execute('SELECT phone FROM customers WHERE delivery_date = %s AND id <> %s',
                              (day, customer_id))
        key = phone_key(phone)
        if any(phone_key(row[0]) == key for row in others):
            return jsonify(error=f'Inny klient ma już ten numer na {day}.'), 409
        conn.execute('UPDATE customers SET phone = %s WHERE id = %s', (phone, customer_id))
    return jsonify(phone=phone)


@app.route('/customer/<int:customer_id>/update', methods=['PUT'])
def update_customer(customer_id):
    data = request.json
    notes = data.get('notes', '')
    if not isinstance(notes, str):
        return jsonify(error='Notatki muszą być tekstem'), 400
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('UPDATE customers SET notes = %s WHERE id = %s', (notes, customer_id))
    conn.commit()
    conn.close()
    return jsonify({'success': True})

@app.route('/customer/<int:customer_id>/delete', methods=['DELETE'])
def delete_customer(customer_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('DELETE FROM orders WHERE customer_id = %s', (customer_id,))
    cursor.execute('DELETE FROM customers WHERE id = %s', (customer_id,))
    conn.commit()
    conn.close()
    return jsonify({'success': True})

@app.route('/customer/<int:customer_id>', methods=['GET'])
def get_customer_details(customer_id):
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute('SELECT * FROM customers WHERE id = %s', (customer_id,))
    customer_row = cursor.fetchone()
    
    if not customer_row:
        conn.close()
        return jsonify({'error': 'Klient nie znaleziony'}), 404
    
    customer = dict_from_row(cursor, customer_row)
    
    cursor.execute('''
        SELECT o.id, p.name, o.unit_price::float AS price, o.quantity, o.delivered
        FROM orders o
        JOIN products p ON o.product_id = p.id
        WHERE o.customer_id = %s
        ORDER BY p.name
    ''', (customer_id,))
    orders = [dict_from_row(cursor, row) for row in cursor.fetchall()]
    
    # Oblicz sumę wartości zamówień
    total_price = sum(o['price'] * o['quantity'] for o in orders if not o['delivered'])
    
    conn.close()
    
    return jsonify({
        'id': customer['id'],
        'name': customer['name'],
        'phone': customer['phone'],
        'notes': customer.get('notes', ''),
        'orders': orders,
        'total_price': total_price
    })

def positive_int(value):
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError()
    result = int(value)
    if result <= 0 or result > 100000:
        raise ValueError()
    return result


def insert_orders(customer_id, items):
    if not isinstance(items, list) or not items:
        return jsonify(error='Lista items jest wymagana'), 400
    try:
        parsed = [(positive_int(it['product_id']), positive_int(it['quantity'])) for it in items]
    except (ValueError, TypeError, KeyError):
        return jsonify(error='Produkt i ilość muszą być dodatnimi liczbami całkowitymi'), 400
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute('SELECT delivery_date FROM customers WHERE id = %s', (customer_id,))
        customer = cursor.fetchone()
        if not customer:
            return jsonify(error='Klient nie znaleziony'), 404
        prices = []
        for product_id, quantity in parsed:
            cursor.execute('SELECT price FROM products WHERE id = %s AND active = TRUE', (product_id,))
            product = cursor.fetchone()
            if not product:
                return jsonify(error='Produkt niedostępny w aktualnej ofercie'), 400
            prices.append(product[0])
        for (product_id, quantity), price in zip(parsed, prices):
            cursor.execute('INSERT INTO orders (customer_id, product_id, quantity, delivery_date, unit_price) VALUES (%s, %s, %s, %s, %s)', (customer_id, product_id, quantity, customer[0], price))
    return jsonify(success=True, inserted=len(parsed))


@app.route('/customer/<int:customer_id>/add-order', methods=['POST'])
def add_order(customer_id):
    return insert_orders(customer_id, [request.json])


@app.route('/customer/<int:customer_id>/add-orders', methods=['POST'])
def add_orders(customer_id):
    return insert_orders(customer_id, request.json.get('items'))


@app.route('/orders/mark-all-delivered', methods=['POST', 'PUT'])
def mark_all_delivered():
    delivery_date = request.json.get('delivery_date')
    if delivery_date not in ('23.12', '24.12'):
        return jsonify(error='Wybierz dzień odbioru'), 400
    with get_db() as conn:
        conn.execute('UPDATE orders SET delivered = TRUE WHERE delivery_date = %s', (delivery_date,))
    return jsonify(success=True)


@app.route('/products', methods=['GET'])
def get_products():
    delivery_date = request.args.get('delivery_date', '23.12')
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('''
        SELECT p.id, p.name, p.price, p.active, COALESCE(SUM(o.quantity), 0) as total_quantity
        FROM products p
        LEFT JOIN orders o ON p.id = o.product_id AND o.delivered = FALSE AND o.delivery_date = %s
        GROUP BY p.id, p.name, p.price
        HAVING p.active = TRUE OR COALESCE(SUM(o.quantity), 0) > 0
        ORDER BY p.name
    ''', (delivery_date,))
    products = [dict_from_row(cursor, row) for row in cursor.fetchall()]
    conn.close()
    return jsonify(products)


@app.route('/products/ensure-defaults', methods=['POST'])
def ensure_default_products():
    with get_db() as conn:
        sync_offer(conn.cursor())
    return jsonify(success=True)


@app.route('/customers/status', methods=['GET'])
def customers_status():
    delivery_date = request.args.get('delivery_date', '23.12')
    conn = get_db()
    cursor = conn.cursor()

    # Dla każdego klienta policz sumę ilości zamówień nieoznaczonych jako dostarczone
    cursor.execute('''
        SELECT c.id, c.name, c.phone,
               COALESCE(SUM(CASE WHEN o.delivered = FALSE THEN o.quantity ELSE 0 END), 0) as pending_quantity
        FROM customers c
        LEFT JOIN orders o ON c.id = o.customer_id AND o.delivery_date = %s
        WHERE c.delivery_date = %s
        GROUP BY c.id
        HAVING COUNT(o.id) > 0
        ORDER BY c.name
    ''', (delivery_date, delivery_date))
    rows = cursor.fetchall()
    pending = []
    delivered = []
    for r in rows:
        row_dict = dict_from_row(cursor, r)
        if row_dict['pending_quantity'] and row_dict['pending_quantity'] > 0:
            pending.append(row_dict)
        else:
            delivered.append(row_dict)

    conn.close()
    return jsonify({'pending': pending, 'delivered': delivered})

@app.route('/order/<int:order_id>/mark-delivered', methods=['PUT'])
def mark_delivered(order_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('UPDATE orders SET delivered = TRUE WHERE id = %s', (order_id,))
    conn.commit()
    conn.close()
    return jsonify({'success': True})

@app.route('/order/<int:order_id>/delete', methods=['DELETE'])
def delete_order(order_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('DELETE FROM orders WHERE id = %s', (order_id,))
    conn.commit()
    conn.close()
    return jsonify({'success': True})

@app.route('/search', methods=['GET'])
def search():
    query = request.args.get('q', '')
    delivery_date = request.args.get('delivery_date', '23.12')
    conn = get_db()
    cursor = conn.cursor()
    
    # Szukaj po imieniu lub numerze telefonu
    cursor.execute('''
        SELECT * FROM customers
        WHERE (name ILIKE %s OR phone ILIKE %s) AND delivery_date = %s
        ORDER BY name
    ''', (f'%{query}%', f'%{query}%', delivery_date))
    customers = [dict_from_row(cursor, row) for row in cursor.fetchall()]
    conn.close()
    
    return jsonify(customers)

# Initialize DB on startup
with app.app_context():
    init_db()

if __name__ == '__main__':
    app.run(debug=False)

"""Integration checks against a disposable PostgreSQL database only."""
import os
import unittest
import psycopg

URL = os.environ['TEST_DATABASE_URL']
os.environ['DATABASE_URL'] = URL
# Seed the previous schema and an existing order before importing the app.
with psycopg.connect(URL) as conn:
    conn.execute('CREATE TABLE customers (id SERIAL PRIMARY KEY, name TEXT NOT NULL, phone TEXT NOT NULL, delivery_date TEXT NOT NULL)')
    conn.execute('CREATE TABLE products (id SERIAL PRIMARY KEY, name TEXT UNIQUE NOT NULL, price REAL NOT NULL)')
    conn.execute("CREATE TABLE orders (id SERIAL PRIMARY KEY, customer_id INTEGER REFERENCES customers(id), product_id INTEGER REFERENCES products(id), quantity INTEGER, delivered BOOLEAN DEFAULT FALSE, delivery_date TEXT DEFAULT '23.12')")
    conn.execute("INSERT INTO customers VALUES (1, 'History', '123', '24.12')")
    conn.execute("SELECT setval('customers_id_seq', 1)")
    conn.execute("INSERT INTO products (name, price) VALUES ('panettone 300g', 50), ('karpatka', 45)")
    conn.execute('INSERT INTO orders (customer_id, product_id, quantity) VALUES (1, 1, 2), (1, 2, 1)')

from app import app, init_db

class OfferTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_entry(self):
        pid = self.client.get('/products').json[0]['id']
        first = dict(name='A', phone='500 111 222', items=[dict(product_id=pid, quantity=3)])
        second = dict(first, name='B', phone='500111223')
        def send(rows):
            return self.client.post('/customers/bulk', json=dict(delivery_date='23.12', rows=rows))
        self.assertEqual(send([first, dict(second, items=[])]).status_code, 400)
        self.assertEqual(send([first, dict(second, phone='+48500111222')]).status_code, 409)
        self.assertEqual(send([first, second]).json['inserted'], 2)
        self.assertEqual(send([first, second]).status_code, 409)
        response = self.client.post('/customer/add', json=dict(first, delivery_date='24.12'))
        detail = self.client.get('/customer/' + str(response.json['id'])).json
        self.assertEqual(detail['orders'][0]['quantity'], 3)
        for day in ['23.12', '24.12']:
            for customer in self.client.get('/customers?delivery_date='+day).json:
                if customer['phone'] in (first['phone'], second['phone']):
                    self.client.delete('/customer/' + str(customer['id']) + '/delete')

    def test_phone_edit(self):
        product = self.client.get('/products').json[0]
        data = dict(name='Edit', phone='500000001', notes='Test', delivery_date='24.12',
                    items=[dict(product_id=product['id'], quantity=2)])
        customer = self.client.post('/customer/add', json=data).json['id']
        url = f'/customer/{customer}'
        before = self.client.get(url).json
        for phone, code in [(' ', 400), ('123', 409), ('+48 500 000 001', 200), ('500000002', 200)]:
            self.assertEqual(self.client.put(url+'/phone', json={'phone': phone}).status_code, code)
        self.assertEqual(self.client.get(url).json, dict(before, phone='500000002'))
        self.client.delete(url+'/delete')

    def test_migration(self):
        init_db()
        products = self.client.get('/products?delivery_date=24.12').json
        self.assertEqual(len([p for p in products if p['active']]), 17)
        self.assertEqual(next(p['price'] for p in products if p['name'] == 'Panettone 300 g'), 55)
        details = self.client.get('/customer/1').json
        self.assertEqual(details['total_price'], 145)
        self.assertTrue(any(p['name'] == 'karpatka' and p['total_quantity'] == 1 for p in products))

    def test_order_flow(self):
        products = self.client.get('/products').json
        product = next(p for p in products if p['name'] == 'Panettone 500 g')
        customer = self.client.post('/customer/add', json={'name':'Test', 'phone':'555', 'delivery_date':'24.12'}).json['id']
        url = f'/customer/{customer}'
        self.assertEqual(self.client.post(url+'/add-order', json={'product_id':product['id'], 'quantity':2}).status_code, 200)
        self.assertEqual(self.client.get(url).json['total_price'], 150)
        quantities = self.client.get('/products?delivery_date=24.12').json
        self.assertEqual(next(p['total_quantity'] for p in quantities if p['id']==product['id']), 2)
        for quantity in [0, -1, 1.5, True, [], None]:
            self.assertEqual(self.client.post(url+'/add-order', json={'product_id':product['id'], 'quantity':quantity}).status_code, 400)
        self.assertEqual(self.client.post(url+'/add-orders', json={'items':[{'product_id':product['id'],'quantity':1}, {'product_id':99999,'quantity':1}]}).status_code, 400)
        self.assertEqual(len(self.client.get(url).json['orders']), 1)
        order = self.client.get(url).json['orders'][0]['id']
        self.assertEqual(self.client.put(f'/order/{order}/mark-delivered').status_code, 200)
        self.assertEqual(self.client.put(f'/order/{order}/mark-delivered', json={}).status_code, 200)
        self.assertEqual(self.client.get(url).json['total_price'], 0)
        self.client.delete(url+'/delete')
        self.assertEqual(self.client.get(url).status_code,404)

    def test_validation_and_ui(self):
        self.assertEqual(self.client.get('/orders/mark-all-delivered').status_code,405)
        self.assertEqual(self.client.post('/customer/add',json=[]).status_code,400)
        self.assertEqual(self.client.get('/products?delivery_date=03.04').status_code,400)
        page=self.client.get('/').get_data(as_text=True)
        self.assertIn('23.12 · do 19:00',page)
        self.assertNotIn('03.04',page)

if __name__ == '__main__':
    unittest.main()

"""Catalog + customers (SQLite). All data is SYNTHETIC (allowed by the PS).

A Mumbai FMCG distributor's catalogue: ~50 SKUs with Hindi aliases
(Devanagari + romanised) so messy Hinglish/Hindi mentions can be matched,
plus stock levels, 8 kirana customers with credit limits, outstanding
balances and payment history.
"""
import os
import sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(HERE, "..", "data", "catalog.db")

# code, name, category, pack, unit, price_inr, stock, aliases (comma-sep)
# Aliases include common ASR mis-hearings (e.g. whisper hears टाटा as
# ताता, मैगी as मेगी) so a transcribed voice note still matches.
SKUS = [
    ("MAG-2MIN-70G", "Maggi 2-Minute Noodles 70g", "noodles", "70g", "packet", 14, 400, "maggi, maggie, मैगी, maggi noodles, 2 minute noodles, मेगी"),
    ("MAG-2MIN-BOX12", "Maggi 2-Minute Noodles 12-pack box", "noodles", "12x70g", "box", 165, 120, "maggi box, maggi 12 wala box, मैगी बॉक्स, 12 wala box"),
    ("YIP-70G", "Sunfeast Yippee Noodles 70g", "noodles", "70g", "packet", 13, 250, "yippee, yipee, यिप्पी"),
    ("TOP-70G", "Top Ramen Noodles 70g", "noodles", "70g", "packet", 13, 180, "top ramen, टॉप रेमन"),
    ("AAS-ATTA-10KG", "Aashirvaad Atta 10kg", "staples", "10kg", "bag", 520, 90, "aashirvaad atta, ashirwad atta, आटा, atta, aashirwad"),
    ("AAS-ATTA-5KG", "Aashirvaad Atta 5kg", "staples", "5kg", "bag", 265, 140, "aashirvaad atta 5kg, आटा 5 किलो"),
    ("IG-BAS-1KG", "India Gate Basmati Rice 1kg", "staples", "1kg", "packet", 145, 200, "india gate basmati, basmati, बासमती"),
    ("DAA-BAS-5KG", "Daawat Basmati Rice 5kg", "staples", "5kg", "bag", 690, 60, "daawat basmati, दावत बासमती"),
    ("TATA-SALT-1KG", "Tata Salt 1kg", "staples", "1kg", "packet", 28, 500, "tata salt, tata namak, टाटा नमक, namak, ताता नमक, ताता साल्ट"),
    ("TATA-SALT-LITE-1KG", "Tata Salt Lite 1kg", "staples", "1kg", "packet", 32, 220, "tata salt lite, lite namak"),
    ("SUGAR-1KG", "Sugar 1kg", "staples", "1kg", "packet", 45, 300, "sugar, chini, चीनी, sakkar"),
    ("JAGGERY-1KG", "Jaggery 1kg", "staples", "1kg", "packet", 60, 120, "jaggery, gud, गुड़"),
    ("FOR-SUN-1L", "Fortune Sunflower Oil 1L", "staples", "1L", "bottle", 145, 160, "fortune oil, sunflower oil, फॉर्च्यून तेल"),
    ("SAF-GOLD-1L", "Saffola Gold Oil 1L", "staples", "1L", "bottle", 175, 110, "saffola, saffola gold, सफोला"),
    ("DHA-MUS-1L", "Dhara Mustard Oil 1L", "staples", "1L", "bottle", 165, 90, "dhara mustard, sarso tel, सरसों तेल"),
    ("PARLEG-200G", "Parle-G Biscuits 200g", "biscuits", "200g", "packet", 25, 600, "parle-g, parle g, parleji, पारले जी, parle biscuit"),
    ("PARLEG-GOLD-200G", "Parle-G Gold Biscuits 200g", "biscuits", "200g", "packet", 30, 300, "parle gold, parle-g gold"),
    ("BRIT-GD-200G", "Britannia Good Day Biscuits 200g", "biscuits", "200g", "packet", 35, 350, "good day, britannia good day, गुड डे"),
    ("BRIT-MG-200G", "Britannia Marie Gold 200g", "biscuits", "200g", "packet", 30, 280, "marie gold, marie, मैरी गोल्ड"),
    ("OREO-120G", "Oreo Biscuits 120g", "biscuits", "120g", "packet", 40, 200, "oreo, ओरियो"),
    ("SDF-DF-150G", "Sunfeast Dark Fantasy 150g", "biscuits", "150g", "packet", 45, 150, "dark fantasy, sunfeast dark fantasy"),
    ("BBL-RED-250G", "Brooke Bond Red Label Tea 250g", "tea_coffee", "250g", "packet", 145, 260, "red label, brooke bond, red label tea, रेड लेबल, lal chai"),
    ("TATA-TEA-250G", "Tata Tea Gold 250g", "tea_coffee", "250g", "packet", 155, 240, "tata tea, tata tea gold, टाटा चाय"),
    ("LIP-GREEN-25", "Lipton Green Tea 25 bags", "tea_coffee", "25 bags", "box", 140, 130, "lipton green tea, green tea, ग्रीन टी"),
    ("NES-CL-50G", "Nescafe Classic Coffee 50g", "tea_coffee", "50g", "jar", 145, 170, "nescafe, nescafe classic, नेस्कैफे"),
    ("BRU-50G", "Bru Instant Coffee 50g", "tea_coffee", "50g", "jar", 140, 140, "bru coffee, bru, ब्रू"),
    ("AMUL-GHEE-1L", "Amul Ghee 1L", "dairy", "1L", "tin", 650, 70, "amul ghee, ghee, घी"),
    ("AMUL-BUT-500G", "Amul Butter 500g", "dairy", "500g", "pack", 285, 120, "amul butter, butter, मक्खन"),
    ("AMUL-MP-500G", "Amul Milk Powder 500g", "dairy", "500g", "packet", 240, 100, "amul milk powder, milk powder, दूध पाउडर"),
    ("MDH-CHANA-100G", "MDH Chana Masala 100g", "spices", "100g", "box", 55, 300, "mdh chana masala, chana masala, चना मसाला"),
    ("MDH-GARAM-100G", "MDH Garam Masala 100g", "spices", "100g", "box", 60, 280, "mdh garam masala, garam masala, गरम मसाला"),
    ("EVE-TUR-100G", "Everest Turmeric Powder 100g", "spices", "100g", "packet", 45, 320, "everest turmeric, haldi, हल्दी"),
    ("EVE-CHILLI-100G", "Everest Red Chilli Powder 100g", "spices", "100g", "packet", 50, 300, "everest chilli, lal mirch, लाल मिर्च"),
    ("CATCH-DHAN-100G", "Catch Coriander Powder 100g", "spices", "100g", "packet", 42, 260, "catch dhaniya, dhaniya, धनिया"),
    ("SURF-1KG", "Surf Excel Detergent 1kg", "home_care", "1kg", "packet", 118, 200, "surf excel, surf, सर्फ एक्सेल"),
    ("SURF-BAR-200G", "Surf Excel Bar 200g", "home_care", "200g", "bar", 28, 400, "surf bar, surf excel bar"),
    ("ARIEL-1KG", "Ariel Detergent 1kg", "home_care", "1kg", "packet", 125, 150, "ariel, एरियल"),
    ("RIN-BAR-200G", "Rin Bar 200g", "home_care", "200g", "bar", 26, 350, "rin bar, rin, रिन"),
    ("LIFE-SOAP-125G", "Lifebuoy Soap 125g", "personal_care", "125g", "bar", 32, 450, "lifebuoy, lifebuoy soap, लाइफबॉय"),
    ("DOVE-SOAP-100G", "Dove Soap 100g", "personal_care", "100g", "bar", 45, 300, "dove soap, dove, डव"),
    ("LUX-SOAP-100G", "Lux Soap 100g", "personal_care", "100g", "bar", 30, 380, "lux soap, lux, लक्स"),
    ("COLG-MF-100G", "Colgate MaxFresh Toothpaste 100g", "personal_care", "100g", "tube", 55, 320, "colgate, colgate maxfresh, कोलगेट"),
    ("COLG-ST-200G", "Colgate Strong Teeth 200g", "personal_care", "200g", "tube", 105, 180, "colgate strong teeth"),
    ("HNS-340ML", "Head & Shoulders Shampoo 340ml", "personal_care", "340ml", "bottle", 210, 130, "head and shoulders, head & shoulders, h&s shampoo"),
    ("CLINIC-650ML", "Clinic Plus Shampoo 650ml", "personal_care", "650ml", "bottle", 180, 120, "clinic plus, clinic shampoo, क्लिनिक प्लस"),
    ("PONDS-50G", "Ponds Cream 50g", "personal_care", "50g", "jar", 60, 200, "ponds, ponds cream, पॉन्ड्स"),
    ("NIVEA-100ML", "Nivea Cream 100ml", "personal_care", "100ml", "jar", 120, 150, "nivea, nivea cream, निविया"),
    ("LAYS-MM-90G", "Lays Magic Masala 90g", "snacks", "90g", "packet", 35, 260, "lays, lays magic masala, लेज़"),
    ("KURK-90G", "Kurkure Masala Munch 90g", "snacks", "90g", "packet", 30, 280, "kurkure, कुरकुरे"),
    ("HAL-BHUJ-400G", "Haldiram's Bhujia 400g", "snacks", "400g", "packet", 110, 140, "haldiram bhujia, bhujia, भुजिया"),
    ("BAL-WAF-150G", "Balaji Wafers 150g", "snacks", "150g", "packet", 55, 160, "balaji wafers, balaji, बालाजी"),
    ("FROOTI-1L", "Frooti Mango Drink 1L", "beverages", "1L", "bottle", 70, 200, "frooti, फ्रूटी"),
    ("REAL-1L", "Real Fruit Juice 1L", "beverages", "1L", "tetra", 110, 130, "real juice, real, रियल जूस"),
    ("COKE-750ML", "Coca-Cola 750ml", "beverages", "750ml", "bottle", 40, 300, "coca cola, coke, कोका कोला"),
    ("SPRITE-750ML", "Sprite 750ml", "beverages", "750ml", "bottle", 40, 300, "sprite, स्प्राइट"),
]

# id, name, city, credit_limit_inr, outstanding_inr, late_payments, on_time_pct
CUSTOMERS = [
    ("CUST-001", "Ramesh Kirana", "Andheri West, Mumbai", 50000, 12000, 0, 100),
    ("CUST-002", "Sharma General Store", "Borivali, Mumbai", 30000, 28500, 2, 60),
    ("CUST-003", "Patel Provision", "Ahmedabad", 75000, 8000, 0, 100),
    ("CUST-004", "Gupta Store", "Karol Bagh, New Delhi", 40000, 0, 1, 90),
    ("CUST-005", "Khan Mart", "Hyderabad", 60000, 22000, 0, 100),
    ("CUST-006", "Iyer Stores", "Chennai", 25000, 5000, 0, 100),
    ("CUST-007", "Verma Traders", "Jaipur", 45000, 40000, 3, 55),
    ("CUST-008", "Nair General", "Kochi", 35000, 3000, 0, 100),
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS skus (
    code TEXT PRIMARY KEY, name TEXT, category TEXT, pack TEXT, unit TEXT,
    price_inr REAL, stock INTEGER, aliases TEXT);
CREATE TABLE IF NOT EXISTS customers (
    id TEXT PRIMARY KEY, name TEXT, city TEXT, credit_limit_inr REAL,
    outstanding_inr REAL, late_payments INTEGER, on_time_pct INTEGER);
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY, customer_id TEXT, status TEXT,
    total_inr REAL, created_at TEXT, payload_json TEXT);
"""


def connect(db_path=DB_PATH):
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    # check_same_thread=False: FastAPI runs the async /run endpoint on the
    # event loop but the sync /approve endpoint in a threadpool, while both
    # share the one OrderDesk connection. Requests are sequential in the
    # demo, so sharing the connection across those two threads is safe.
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path=DB_PATH):
    conn = connect(db_path)
    conn.executescript(SCHEMA)
    conn.execute("DELETE FROM skus")
    conn.execute("DELETE FROM customers")
    conn.executemany(
        "INSERT INTO skus VALUES (?,?,?,?,?,?,?,?)", SKUS)
    conn.executemany(
        "INSERT INTO customers VALUES (?,?,?,?,?,?,?)", CUSTOMERS)
    conn.commit()
    n_sku = conn.execute("SELECT COUNT(*) FROM skus").fetchone()[0]
    n_cust = conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
    conn.close()
    return n_sku, n_cust


def all_skus(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM skus").fetchall()]


def get_customer(conn, customer_id):
    row = conn.execute("SELECT * FROM customers WHERE id=?",
                       (customer_id,)).fetchone()
    return dict(row) if row else None


def find_customer_by_name(conn, name_fragment):
    rows = conn.execute(
        "SELECT * FROM customers WHERE LOWER(name) LIKE ?",
        ("%" + name_fragment.lower() + "%",)).fetchall()
    return [dict(r) for r in rows]


if __name__ == "__main__":
    n_sku, n_cust = init_db()
    print(f"seeded {n_sku} SKUs, {n_cust} customers -> {DB_PATH}")

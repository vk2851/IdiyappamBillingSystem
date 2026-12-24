
import sqlite3

DATABASE_NAME = "billing.db"


def get_connection():
    connection = sqlite3.connect(DATABASE_NAME)
    connection.row_factory = sqlite3.Row
    return connection


def create_tables():

    connection = get_connection()

    # Shops table
    connection.execute("""
        CREATE TABLE IF NOT EXISTS shops (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shop_name TEXT NOT NULL,
            whatsapp_number TEXT NOT NULL,
            price_per_piece REAL NOT NULL DEFAULT 0,
            opening_balance REAL NOT NULL DEFAULT 0,
            payment_schedule TEXT NOT NULL DEFAULT 'As needed',
            is_active INTEGER NOT NULL DEFAULT 1,
            has_idiyappam INTEGER NOT NULL DEFAULT 1,
            has_sevai INTEGER NOT NULL DEFAULT 0,
            price_per_kg REAL NOT NULL DEFAULT 0
        )
    """)

    # Safely migrate existing shops table
    columns = [
        row["name"]
        for row in connection.execute(
            "PRAGMA table_info(shops)"
        ).fetchall()
    ]

    migrations = {
        "opening_balance":
            "ALTER TABLE shops ADD COLUMN opening_balance REAL NOT NULL DEFAULT 0",

        "payment_schedule":
            "ALTER TABLE shops ADD COLUMN payment_schedule TEXT NOT NULL DEFAULT 'As needed'",

        "is_active":
            "ALTER TABLE shops ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1",

        "has_idiyappam":
            "ALTER TABLE shops ADD COLUMN has_idiyappam INTEGER NOT NULL DEFAULT 1",

        "has_sevai":
            "ALTER TABLE shops ADD COLUMN has_sevai INTEGER NOT NULL DEFAULT 0",

        "price_per_kg":
            "ALTER TABLE shops ADD COLUMN price_per_kg REAL NOT NULL DEFAULT 0"
    }

    for column, sql in migrations.items():
        if column not in columns:
            connection.execute(sql)

    # Idiyappam Bills table
    connection.execute("""
        CREATE TABLE IF NOT EXISTS bills (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shop_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL,
            price_per_piece REAL NOT NULL,
            total_amount REAL NOT NULL,
            bill_date TEXT NOT NULL,
            previous_balance REAL NOT NULL DEFAULT 0,
            FOREIGN KEY (shop_id) REFERENCES shops(id)
        )
    """)

    # Safely migrate existing bills table
    columns = [
        row["name"]
        for row in connection.execute(
            "PRAGMA table_info(bills)"
        ).fetchall()
    ]

    if "previous_balance" not in columns:
        connection.execute("""
            ALTER TABLE bills
            ADD COLUMN previous_balance REAL NOT NULL DEFAULT 0
        """)

    # Payments table (existing Idiyappam payment system)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shop_id INTEGER NOT NULL,
            amount REAL NOT NULL,
            payment_date TEXT NOT NULL,
            payment_mode TEXT,
            notes TEXT,
            FOREIGN KEY (shop_id) REFERENCES shops(id)
        )
    """)


    # Sevai Bills table
    connection.execute("""
        CREATE TABLE IF NOT EXISTS sevai_bills (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shop_id INTEGER NOT NULL,
            quantity_kg REAL NOT NULL,
            price_per_kg REAL NOT NULL,
            total_amount REAL NOT NULL,
            bill_date TEXT NOT NULL,
            previous_balance REAL NOT NULL DEFAULT 0,
            FOREIGN KEY (shop_id) REFERENCES shops(id)
        )
    """)

    # Sevai Payments table
    connection.execute("""
        CREATE TABLE IF NOT EXISTS sevai_payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shop_id INTEGER NOT NULL,
            amount REAL NOT NULL,
            payment_date TEXT NOT NULL,
            payment_mode TEXT,
            notes TEXT,
            FOREIGN KEY (shop_id) REFERENCES shops(id)
        )
    """)

    connection.commit()
    connection.close()

    print("Database tables created successfully!")


create_tables()

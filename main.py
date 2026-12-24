
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
import sqlite3
from datetime import date
from urllib.parse import quote
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import calendar
from database import create_tables  

# Create tables and safely migrate existing database
create_tables()

app = FastAPI(title="Idiyappam Billing System")

app.mount("/static", StaticFiles(directory="static"), name="static")


# Database connection
def get_connection():
    connection = sqlite3.connect("billing.db")
    connection.row_factory = sqlite3.Row
    return connection


# Shop input structure

class Shop(BaseModel):
    shop_name: str
    whatsapp_number: str

    price_per_piece: float = Field(default=5, ge=0)
    opening_balance: float = Field(default=0, ge=0)

    payment_schedule: str = Field(
        default="As needed",
        pattern="^(Daily|Weekly|Monthly|As needed)$"
    )

    has_idiyappam: bool = True
    has_sevai: bool = False
    price_per_kg: float = Field(default=0, ge=0)



# Bill input structure
class BillRequest(BaseModel):
    shop_id: int
    quantity: int

class SevaiBillRequest(BaseModel):
    shop_id: int
    quantity_kg: float = Field(gt=0)

# Payment input structure
class PaymentRequest(BaseModel):
    shop_id: int
    amount: float
    payment_mode: str = "Cash"
    notes: str = ""

class SevaiPaymentRequest(BaseModel):
    shop_id: int
    amount: float = Field(gt=0)
    payment_mode: str = "Cash"
    notes: str = ""

# Homepage
@app.get("/")
def home():
    return {
        "message": "Idiyappam Billing System",
        "status": "Running successfully"
    }


# Add a new shop

@app.post("/shops")
def add_shop(shop: Shop):

    if not shop.has_idiyappam and not shop.has_sevai:
        raise HTTPException(
            status_code=400,
            detail="Select at least one product for this shop"
        )

    if shop.has_idiyappam and shop.price_per_piece <= 0:
        raise HTTPException(
            status_code=400,
            detail="Idiyappam price per piece must be greater than zero"
        )

    if shop.has_sevai and shop.price_per_kg <= 0:
        raise HTTPException(
            status_code=400,
            detail="Sevai price per kg must be greater than zero"
        )

    connection = get_connection()

    cursor = connection.execute(
        """
        INSERT INTO shops (
            shop_name,
            whatsapp_number,
            price_per_piece,
            opening_balance,
            payment_schedule,
            has_idiyappam,
            has_sevai,
            price_per_kg
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            shop.shop_name,
            shop.whatsapp_number,
            shop.price_per_piece,
            shop.opening_balance,
            shop.payment_schedule,
            int(shop.has_idiyappam),
            int(shop.has_sevai),
            shop.price_per_kg
        )
    )

    connection.commit()
    shop_id = cursor.lastrowid
    connection.close()

    return {
        "message": "Shop added successfully",
        "shop_id": shop_id,
        "shop_name": shop.shop_name,
        "has_idiyappam": shop.has_idiyappam,
        "has_sevai": shop.has_sevai,
        "price_per_piece": shop.price_per_piece,
        "price_per_kg": shop.price_per_kg
    }



# Search shops by ID or name
@app.get("/shops/search")
def search_shops(query: str):

    query = query.strip()

    if not query:
        raise HTTPException(
            status_code=400,
            detail="Please enter a shop ID or shop name"
        )

    connection = get_connection()

    if query.isdigit():
        shops = connection.execute(
            """
            SELECT *
            FROM shops
            WHERE is_active = 1
            AND (id = ? OR shop_name LIKE ?)
            ORDER BY id
            """,
            (int(query), f"%{query}%")
        ).fetchall()

    else:
        shops = connection.execute(
            """
            SELECT *
            FROM shops
            WHERE is_active = 1
            AND shop_name LIKE ?
            ORDER BY id
            """,
            (f"%{query}%",)
        ).fetchall()

    connection.close()

    return [dict(shop) for shop in shops]


# Get all shops (active and inactive)
@app.get("/shops")
def get_shops():

    connection = get_connection()

    shops = connection.execute(
        """
        SELECT *
        FROM shops
        ORDER BY id
        """
    ).fetchall()

    connection.close()

    return [dict(shop) for shop in shops]


# Deactivate a shop (safe delete)
@app.delete("/shops/{shop_id}")
def deactivate_shop(shop_id: int):

    connection = get_connection()

    shop = connection.execute(
        """
        SELECT *
        FROM shops
        WHERE id = ? AND is_active = 1
        """,
        (shop_id,)
    ).fetchone()

    if shop is None:
        connection.close()
        raise HTTPException(
            status_code=404,
            detail="Active shop not found"
        )

    connection.execute(
        """
        UPDATE shops
        SET is_active = 0
        WHERE id = ?
        """,
        (shop_id,)
    )

    connection.commit()
    connection.close()

    return {
        "message": "Shop deactivated successfully",
        "shop_id": shop_id,
        "shop_name": shop["shop_name"],
        "history_preserved": True
    }


# Generate bill
@app.post("/bills")
def generate_bill(bill: BillRequest):

    if bill.quantity <= 0:
        raise HTTPException(
            status_code=400,
            detail="Quantity must be greater than zero"
        )

    connection = get_connection()

    # Only active shops can receive new bills
    shop = connection.execute(
        """
        SELECT *
        FROM shops
        WHERE id = ? AND is_active = 1
        """,
        (bill.shop_id,)
    ).fetchone()

    if shop is None:
        connection.close()
        raise HTTPException(
            status_code=404,
            detail="Active shop not found"
        )

    price = shop["price_per_piece"]
    total = bill.quantity * price

    previous_bills = connection.execute(
        """
        SELECT COALESCE(SUM(total_amount), 0)
        FROM bills
        WHERE shop_id = ?
        """,
        (bill.shop_id,)
    ).fetchone()[0]

    previous_payments = connection.execute(
        """
        SELECT COALESCE(SUM(amount), 0)
        FROM payments
        WHERE shop_id = ?
        """,
        (bill.shop_id,)
    ).fetchone()[0]

    previous_balance = (
        shop["opening_balance"]
        + previous_bills
        - previous_payments
    )

    cursor = connection.execute(
        """
        INSERT INTO bills
        (
            shop_id,
            quantity,
            price_per_piece,
            total_amount,
            bill_date,
            previous_balance
        )
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            bill.shop_id,
            bill.quantity,
            price,
            total,
            date.today().isoformat(),
            previous_balance
        )
    )

    connection.commit()
    bill_id = cursor.lastrowid
    connection.close()

    return {
        "message": "Bill generated successfully",
        "bill_id": bill_id,
        "shop_name": shop["shop_name"],
        "quantity": bill.quantity,
        "price_per_piece": price,
        "previous_balance": round(previous_balance, 2),
        "total_amount": round(total, 2),
        "total_amount_due": round(previous_balance + total, 2)
    }


# Generate Sevai Bill
@app.post("/sevai-bills")
def generate_sevai_bill(bill: SevaiBillRequest):

    connection = get_connection()

    # Check whether shop is active and receives Sevai
    shop = connection.execute(
        """
        SELECT *
        FROM shops
        WHERE id = ?
        AND is_active = 1
        AND has_sevai = 1
        """,
        (bill.shop_id,)
    ).fetchone()

    if shop is None:
        connection.close()
        raise HTTPException(
            status_code=404,
            detail="Shop not found or Sevai is not enabled for this shop"
        )

    price = shop["price_per_kg"]
    total = bill.quantity_kg * price

    # Calculate previous Sevai balance
    previous_bills = connection.execute(
        """
        SELECT COALESCE(SUM(total_amount), 0)
        FROM sevai_bills
        WHERE shop_id = ?
        """,
        (bill.shop_id,)
    ).fetchone()[0]

    previous_payments = connection.execute(
        """
        SELECT COALESCE(SUM(amount), 0)
        FROM sevai_payments
        WHERE shop_id = ?
        """,
        (bill.shop_id,)
    ).fetchone()[0]

    previous_balance = previous_bills - previous_payments

    cursor = connection.execute(
        """
        INSERT INTO sevai_bills (
            shop_id,
            quantity_kg,
            price_per_kg,
            total_amount,
            bill_date,
            previous_balance
        )
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            bill.shop_id,
            bill.quantity_kg,
            price,
            total,
            date.today().isoformat(),
            previous_balance
        )
    )

    connection.commit()
    bill_id = cursor.lastrowid
    connection.close()

    return {
        "message": "Sevai bill generated successfully",
        "bill_id": bill_id,
        "shop_name": shop["shop_name"],
        "quantity_kg": bill.quantity_kg,
        "price_per_kg": price,
        "previous_balance": round(previous_balance, 2),
        "total_amount": round(total, 2),
        "total_amount_due": round(previous_balance + total, 2)
    }


# Sevai WhatsApp Bill
@app.get("/sevai-bills/{bill_id}/whatsapp")
def whatsapp_sevai_bill(bill_id: int):

    connection = get_connection()

    bill = connection.execute(
        """
        SELECT
            sevai_bills.*,
            shops.shop_name,
            shops.whatsapp_number
        FROM sevai_bills
        JOIN shops ON sevai_bills.shop_id = shops.id
        WHERE sevai_bills.id = ?
        """,
        (bill_id,)
    ).fetchone()

    connection.close()

    if bill is None:
        raise HTTPException(
            status_code=404,
            detail="Sevai bill not found"
        )

    previous_balance = bill["previous_balance"]
    today_bill = bill["total_amount"]
    total_due = previous_balance + today_bill

    message = f"""
*SEVAI SUPPLY BILL*

Shop: {bill['shop_name']}
Bill No: {bill['id']}
Date: {bill['bill_date']}

Product: Sevai
Quantity: {bill['quantity_kg']} kg
Rate: Rs. {bill['price_per_kg']:.2f} / kg

Previous Balance: Rs. {previous_balance:.2f}
Today's Bill: Rs. {today_bill:.2f}

*Total Amount Due: Rs. {total_due:.2f}*

Thank you!
"""

    whatsapp_url = (
        f"https://wa.me/{bill['whatsapp_number']}"
        f"?text={quote(message)}"
    )

    return {
        "message": "Sevai WhatsApp bill ready",
        "shop_name": bill["shop_name"],
        "total_amount_due": round(total_due, 2),
        "whatsapp_url": whatsapp_url,
        "bill_message": message
    }


# Record Sevai Payment
@app.post("/sevai-payments")
def add_sevai_payment(payment: SevaiPaymentRequest):

    connection = get_connection()

    shop = connection.execute(
        """
        SELECT *
        FROM shops
        WHERE id = ?
        AND is_active = 1
        AND has_sevai = 1
        """,
        (payment.shop_id,)
    ).fetchone()

    if shop is None:
        connection.close()
        raise HTTPException(
            status_code=404,
            detail="Shop not found or Sevai is not enabled"
        )

    connection.execute(
        """
        INSERT INTO sevai_payments
        (shop_id, amount, payment_date, payment_mode, notes)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            payment.shop_id,
            payment.amount,
            date.today().isoformat(),
            payment.payment_mode,
            payment.notes
        )
    )

    connection.commit()
    connection.close()

    return {
        "message": "Sevai payment recorded successfully",
        "shop_name": shop["shop_name"],
        "amount_received": payment.amount
    }


# Get Sevai Shop Balance
@app.get("/shops/{shop_id}/sevai-balance")
def get_sevai_balance(shop_id: int):

    connection = get_connection()

    shop = connection.execute(
        "SELECT * FROM shops WHERE id = ?",
        (shop_id,)
    ).fetchone()

    if shop is None:
        connection.close()
        raise HTTPException(
            status_code=404,
            detail="Shop not found"
        )

    total_bills = connection.execute(
        """
        SELECT COALESCE(SUM(total_amount), 0)
        FROM sevai_bills
        WHERE shop_id = ?
        """,
        (shop_id,)
    ).fetchone()[0]

    total_payments = connection.execute(
        """
        SELECT COALESCE(SUM(amount), 0)
        FROM sevai_payments
        WHERE shop_id = ?
        """,
        (shop_id,)
    ).fetchone()[0]

    outstanding = total_bills - total_payments

    connection.close()

    return {
        "shop_name": shop["shop_name"],
        "total_sevai_bills": round(total_bills, 2),
        "total_sevai_payments": round(total_payments, 2),
        "sevai_outstanding_balance": round(outstanding, 2)
    }


@app.get("/shop-balances")
def get_all_shop_balances():

    connection = get_connection()

    try:
        shops = connection.execute(
            """
            SELECT
                s.id,
                s.shop_name,
                s.is_active,
                s.opening_balance,

                (
                    SELECT COALESCE(SUM(total_amount), 0)
                    FROM bills
                    WHERE shop_id = s.id
                ) AS idiyappam_bills,

                (
                    SELECT COALESCE(SUM(amount), 0)
                    FROM payments
                    WHERE shop_id = s.id
                ) AS idiyappam_payments,

                (
                    SELECT COALESCE(SUM(total_amount), 0)
                    FROM sevai_bills
                    WHERE shop_id = s.id
                ) AS sevai_bills,

                (
                    SELECT COALESCE(SUM(amount), 0)
                    FROM sevai_payments
                    WHERE shop_id = s.id
                ) AS sevai_payments

            FROM shops s
            ORDER BY s.shop_name
            """
        ).fetchall()

        shop_balances = []

        total_idiyappam_outstanding = 0
        total_sevai_outstanding = 0

        for shop in shops:

            idiyappam_outstanding = (
                shop["opening_balance"]
                + shop["idiyappam_bills"]
                - shop["idiyappam_payments"]
            )

            sevai_outstanding = (
                shop["sevai_bills"]
                - shop["sevai_payments"]
            )

            total_outstanding = (
                idiyappam_outstanding + sevai_outstanding
            )

            total_idiyappam_outstanding += idiyappam_outstanding
            total_sevai_outstanding += sevai_outstanding

            shop_balances.append({
                "shop_id": shop["id"],
                "shop_name": shop["shop_name"],
                "is_active": shop["is_active"],
                "idiyappam_outstanding": round(idiyappam_outstanding, 2),
                "sevai_outstanding": round(sevai_outstanding, 2),
                "total_outstanding": round(total_outstanding, 2)
            })

        return {
            "shops": shop_balances,
            "grand_total": {
                "idiyappam_outstanding": round(
                    total_idiyappam_outstanding, 2
                ),
                "sevai_outstanding": round(
                    total_sevai_outstanding, 2
                ),
                "total_outstanding": round(
                    total_idiyappam_outstanding
                    + total_sevai_outstanding, 2
                )
            }
        }

    finally:
        connection.close()

# Get Sevai Bill History
@app.get("/shops/{shop_id}/sevai-bills")
def get_sevai_bills(shop_id: int):

    connection = get_connection()

    shop = connection.execute(
        "SELECT * FROM shops WHERE id = ?",
        (shop_id,)
    ).fetchone()

    if shop is None:
        connection.close()
        raise HTTPException(status_code=404, detail="Shop not found")

    bills = connection.execute(
        """
        SELECT *
        FROM sevai_bills
        WHERE shop_id = ?
        ORDER BY id DESC
        """,
        (shop_id,)
    ).fetchall()

    connection.close()

    return {
        "shop_name": shop["shop_name"],
        "bills": [dict(bill) for bill in bills]
    }


# Sevai Shop Ledger
@app.get("/shops/{shop_id}/sevai-ledger")
def get_sevai_ledger(shop_id: int):

    connection = get_connection()

    shop = connection.execute(
        "SELECT * FROM shops WHERE id = ?",
        (shop_id,)
    ).fetchone()

    if shop is None:
        connection.close()
        raise HTTPException(status_code=404, detail="Shop not found")

    bills = connection.execute(
        """
        SELECT id, bill_date AS entry_date,
               'Sevai Bill' AS entry_type,
               total_amount AS amount,
               quantity_kg, price_per_kg
        FROM sevai_bills
        WHERE shop_id = ?
        """,
        (shop_id,)
    ).fetchall()

    payments = connection.execute(
        """
        SELECT id, payment_date AS entry_date,
               'Payment' AS entry_type,
               amount, payment_mode, notes
        FROM sevai_payments
        WHERE shop_id = ?
        """,
        (shop_id,)
    ).fetchall()

    connection.close()

    entries = [dict(item) for item in bills] + [
        dict(item) for item in payments
    ]

    entries.sort(key=lambda item: (item["entry_date"], item["id"]))

    running_balance = 0

    for entry in entries:
        if entry["entry_type"] == "Sevai Bill":
            running_balance += entry["amount"]
        else:
            running_balance -= entry["amount"]

        entry["running_balance"] = round(running_balance, 2)

    return {
        "shop_name": shop["shop_name"],
        "total_entries": len(entries),
        "sevai_ledger": entries,
        "outstanding_balance": round(running_balance, 2)
    }


# WhatsApp bill
@app.get("/bills/{bill_id}/whatsapp")
def whatsapp_bill(bill_id: int):

    connection = get_connection()

    bill = connection.execute(
        """
        SELECT
            bills.*,
            shops.shop_name,
            shops.whatsapp_number
        FROM bills
        JOIN shops ON bills.shop_id = shops.id
        WHERE bills.id = ?
        """,
        (bill_id,)
    ).fetchone()

    connection.close()

    if bill is None:
        raise HTTPException(
            status_code=404,
            detail="Bill not found"
        )

    previous_balance = bill["previous_balance"]
    today_bill = bill["total_amount"]
    total_due = previous_balance + today_bill

    message = f"""
*Idiyappam Supply Bill*

Shop: {bill['shop_name']}
Bill No: {bill['id']}
Date: {bill['bill_date']}

Product: Idiyappam
Quantity: {bill['quantity']} pieces
Rate: Rs. {bill['price_per_piece']:.2f}

Previous Balance: Rs. {previous_balance:.2f}
Today's Bill: Rs. {today_bill:.2f}

*Total Amount Due: Rs. {total_due:.2f}*

Thank you!
"""

    whatsapp_url = (
        f"https://wa.me/{bill['whatsapp_number']}"
        f"?text={quote(message)}"
    )

    return {
        "message": "WhatsApp bill ready",
        "shop_name": bill["shop_name"],
        "previous_balance": round(previous_balance, 2),
        "today_bill": round(today_bill, 2),
        "total_amount_due": round(total_due, 2),
        "whatsapp_url": whatsapp_url,
        "bill_message": message
    }


# Record a payment
@app.post("/payments")
def add_payment(payment: PaymentRequest):

    if payment.amount <= 0:
        raise HTTPException(
            status_code=400,
            detail="Payment must be greater than zero"
        )

    connection = get_connection()

    # Only active shops can receive new payments
    shop = connection.execute(
        """
        SELECT *
        FROM shops
        WHERE id = ? AND is_active = 1
        """,
        (payment.shop_id,)
    ).fetchone()

    if shop is None:
        connection.close()
        raise HTTPException(
            status_code=404,
            detail="Active shop not found"
        )

    connection.execute(
        """
        INSERT INTO payments
        (shop_id, amount, payment_date, payment_mode, notes)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            payment.shop_id,
            payment.amount,
            date.today().isoformat(),
            payment.payment_mode,
            payment.notes
        )
    )

    connection.commit()
    connection.close()

    return {
        "message": "Payment recorded successfully",
        "shop_name": shop["shop_name"],
        "amount_received": payment.amount
    }


# Get shop account summary
@app.get("/shops/{shop_id}/balance")
def get_shop_balance(shop_id: int):

    connection = get_connection()

    shop = connection.execute(
        "SELECT * FROM shops WHERE id = ?",
        (shop_id,)
    ).fetchone()

    if shop is None:
        connection.close()
        raise HTTPException(
            status_code=404,
            detail="Shop not found"
        )

    total_bills = connection.execute(
        """
        SELECT COALESCE(SUM(total_amount), 0)
        FROM bills
        WHERE shop_id = ?
        """,
        (shop_id,)
    ).fetchone()[0]

    total_payments = connection.execute(
        """
        SELECT COALESCE(SUM(amount), 0)
        FROM payments
        WHERE shop_id = ?
        """,
        (shop_id,)
    ).fetchone()[0]

    opening_balance = shop["opening_balance"]
    outstanding = opening_balance + total_bills - total_payments

    connection.close()

    return {
        "shop_name": shop["shop_name"],
        "opening_balance": round(opening_balance, 2),
        "total_bills": round(total_bills, 2),
        "total_payments": round(total_payments, 2),
        "outstanding_balance": round(outstanding, 2)
    }


# Get bill history for a shop
@app.get("/shops/{shop_id}/bills")
def get_shop_bills(shop_id: int):

    connection = get_connection()

    shop = connection.execute(
        "SELECT * FROM shops WHERE id = ?",
        (shop_id,)
    ).fetchone()

    if shop is None:
        connection.close()
        raise HTTPException(
            status_code=404,
            detail="Shop not found"
        )

    bills = connection.execute(
        """
        SELECT *
        FROM bills
        WHERE shop_id = ?
        ORDER BY id DESC
        """,
        (shop_id,)
    ).fetchall()

    connection.close()

    return {
        "shop_name": shop["shop_name"],
        "bill_history": [dict(bill) for bill in bills]
    }


# Daily Summary
@app.get("/daily-summary")
def get_daily_summary():

    today = date.today().isoformat()

    connection = get_connection()

    total_pieces = connection.execute(
        """
        SELECT COALESCE(SUM(quantity), 0)
        FROM bills
        WHERE bill_date = ?
        """,
        (today,)
    ).fetchone()[0]

    total_sales = connection.execute(
        """
        SELECT COALESCE(SUM(total_amount), 0)
        FROM bills
        WHERE bill_date = ?
        """,
        (today,)
    ).fetchone()[0]

    payments_received = connection.execute(
        """
        SELECT COALESCE(SUM(amount), 0)
        FROM payments
        WHERE payment_date = ?
        """,
        (today,)
    ).fetchone()[0]

    total_bills = connection.execute(
        "SELECT COALESCE(SUM(total_amount), 0) FROM bills"
    ).fetchone()[0]

    total_payments = connection.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM payments"
    ).fetchone()[0]

    # Include all shops, including inactive shops,
    # because their outstanding balances still matter.
    total_opening_balances = connection.execute(
        "SELECT COALESCE(SUM(opening_balance), 0) FROM shops"
    ).fetchone()[0]

    connection.close()

    total_outstanding = (
        total_opening_balances + total_bills - total_payments
    )

    return {
        "date": today,
        "total_pieces": total_pieces,
        "total_sales": round(total_sales, 2),
        "payments_received": round(payments_received, 2),
        "total_outstanding": round(total_outstanding, 2)
    }


@app.get("/sevai-daily-summary")
def get_sevai_daily_summary():

    today = date.today().isoformat()

    connection = get_connection()

    # Today's Sevai quantity
    total_kg = connection.execute(
        """
        SELECT COALESCE(SUM(quantity_kg), 0)
        FROM sevai_bills
        WHERE bill_date = ?
        """,
        (today,)
    ).fetchone()[0]

    # Today's Sevai sales
    total_sales = connection.execute(
        """
        SELECT COALESCE(SUM(total_amount), 0)
        FROM sevai_bills
        WHERE bill_date = ?
        """,
        (today,)
    ).fetchone()[0]

    # Today's Sevai payments
    payments_received = connection.execute(
        """
        SELECT COALESCE(SUM(amount), 0)
        FROM sevai_payments
        WHERE payment_date = ?
        """,
        (today,)
    ).fetchone()[0]

    # Total Sevai outstanding
    total_bills = connection.execute(
        "SELECT COALESCE(SUM(total_amount), 0) FROM sevai_bills"
    ).fetchone()[0]

    total_payments = connection.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM sevai_payments"
    ).fetchone()[0]

    connection.close()

    total_outstanding = total_bills - total_payments

    return {
        "date": today,
        "total_kg": round(total_kg, 2),
        "total_sales": round(total_sales, 2),
        "payments_received": round(payments_received, 2),
        "total_outstanding": round(total_outstanding, 2)
    }

@app.get("/combined-dashboard")
def get_combined_dashboard():

    today = date.today().isoformat()
    connection = get_connection()

    # IDIYAPPAM - Today's figures
    idiyappam_pieces = connection.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM bills WHERE bill_date = ?",
        (today,)
    ).fetchone()[0]

    idiyappam_sales = connection.execute(
        "SELECT COALESCE(SUM(total_amount), 0) FROM bills WHERE bill_date = ?",
        (today,)
    ).fetchone()[0]

    idiyappam_payments = connection.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM payments WHERE payment_date = ?",
        (today,)
    ).fetchone()[0]

    idiyappam_outstanding = connection.execute(
        """
        SELECT
            (SELECT COALESCE(SUM(opening_balance), 0) FROM shops)
            + (SELECT COALESCE(SUM(total_amount), 0) FROM bills)
            - (SELECT COALESCE(SUM(amount), 0) FROM payments)
        """
    ).fetchone()[0]

    # SEVAI - Today's figures
    sevai_kg = connection.execute(
        "SELECT COALESCE(SUM(quantity_kg), 0) FROM sevai_bills WHERE bill_date = ?",
        (today,)
    ).fetchone()[0]

    sevai_sales = connection.execute(
        "SELECT COALESCE(SUM(total_amount), 0) FROM sevai_bills WHERE bill_date = ?",
        (today,)
    ).fetchone()[0]

    sevai_payments = connection.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM sevai_payments WHERE payment_date = ?",
        (today,)
    ).fetchone()[0]

    sevai_outstanding = connection.execute(
        """
        SELECT
            (SELECT COALESCE(SUM(total_amount), 0) FROM sevai_bills)
            - (SELECT COALESCE(SUM(amount), 0) FROM sevai_payments)
        """
    ).fetchone()[0]

    connection.close()

    return {
        "date": today,

        "idiyappam": {
            "total_pieces": idiyappam_pieces,
            "sales": round(idiyappam_sales, 2),
            "payments_received": round(idiyappam_payments, 2),
            "outstanding": round(idiyappam_outstanding, 2)
        },

        "sevai": {
            "total_kg": round(sevai_kg, 2),
            "sales": round(sevai_sales, 2),
            "payments_received": round(sevai_payments, 2),
            "outstanding": round(sevai_outstanding, 2)
        },

        "combined": {
            "sales": round(idiyappam_sales + sevai_sales, 2),
            "payments_received": round(
                idiyappam_payments + sevai_payments, 2
            ),
            "outstanding": round(
                idiyappam_outstanding + sevai_outstanding, 2
            )
        }
    }

# Dashboard page
@app.get("/dashboard")
def dashboard():
    return FileResponse("static/index.html")


# Shop Ledger
@app.get("/shops/{shop_id}/ledger")
def get_shop_ledger(shop_id: int):

    connection = get_connection()

    shop = connection.execute(
        "SELECT * FROM shops WHERE id = ?",
        (shop_id,)
    ).fetchone()

    if shop is None:
        connection.close()
        raise HTTPException(
            status_code=404,
            detail="Shop not found"
        )

    bills = connection.execute(
        """
        SELECT id, bill_date, quantity, price_per_piece, total_amount
        FROM bills
        WHERE shop_id = ?
        """,
        (shop_id,)
    ).fetchall()

    payments = connection.execute(
        """
        SELECT id, payment_date, amount, payment_mode, notes
        FROM payments
        WHERE shop_id = ?
        """,
        (shop_id,)
    ).fetchall()

    connection.close()

    opening_balance = shop["opening_balance"]
    transactions = []

    transactions.append({
        "date": "Opening Balance",
        "type": "Opening Balance",
        "reference": "Previous Balance",
        "amount": opening_balance,
        "details": "Balance brought forward",
        "balance": round(opening_balance, 2)
    })

    # Add bills
    for bill in bills:
        transactions.append({
            "date": bill["bill_date"],
            "type": "Bill",
            "reference": f"Bill #{bill['id']}",
            "amount": bill["total_amount"],
            "details": (
                f"{bill['quantity']} pieces x "
                f"Rs. {bill['price_per_piece']}"
            ),
            "order": 1,
            "id": bill["id"]
        })

    # Add payments
    for payment in payments:
        transactions.append({
            "date": payment["payment_date"],
            "type": "Payment",
            "reference": f"Payment #{payment['id']}",
            "amount": -payment["amount"],
            "details": payment["payment_mode"] or "Payment",
            "notes": payment["notes"],
            "order": 2,
            "id": payment["id"]
        })

    other_transactions = transactions[1:]

    other_transactions.sort(
        key=lambda x: (x["date"], x["order"], x["id"])
    )

    running_balance = opening_balance

    for transaction in other_transactions:
        running_balance += transaction["amount"]
        transaction["balance"] = round(running_balance, 2)

    for transaction in other_transactions:
        transaction.pop("order")
        transaction.pop("id")

    transactions = [transactions[0]] + other_transactions

    total_bills = sum(bill["total_amount"] for bill in bills)
    total_payments = sum(payment["amount"] for payment in payments)

    outstanding = opening_balance + total_bills - total_payments

    return {
        "shop_name": shop["shop_name"],
        "opening_balance": round(opening_balance, 2),
        "payment_schedule": shop["payment_schedule"],
        "total_bills": round(total_bills, 2),
        "total_payments": round(total_payments, 2),
        "outstanding_balance": round(outstanding, 2),
        "ledger": transactions
    }


# Monthly Sales Report
@app.get("/monthly-report")
def get_monthly_report(month: int, year: int):

    if month < 1 or month > 12:
        raise HTTPException(status_code=400, detail="Invalid month")

    if year < 2000 or year > 2100:
        raise HTTPException(status_code=400, detail="Invalid year")

    start_date = date(year, month, 1).isoformat()
    last_day = calendar.monthrange(year, month)[1]
    end_date = date(year, month, last_day).isoformat()

    connection = get_connection()

    try:
        # Idiyappam sales and quantity
        idiyappam = connection.execute("""
            SELECT
                COALESCE(SUM(quantity), 0) AS total_pieces,
                COALESCE(SUM(total_amount), 0) AS total_sales
            FROM bills
            WHERE bill_date BETWEEN ? AND ?
        """, (start_date, end_date)).fetchone()

        # Idiyappam payments
        idiyappam_payments = connection.execute("""
            SELECT COALESCE(SUM(amount), 0)
            FROM payments
            WHERE payment_date BETWEEN ? AND ?
        """, (start_date, end_date)).fetchone()[0]

        # Sevai sales and quantity
        sevai = connection.execute("""
            SELECT
                COALESCE(SUM(quantity_kg), 0) AS total_kg,
                COALESCE(SUM(total_amount), 0) AS total_sales
            FROM sevai_bills
            WHERE bill_date BETWEEN ? AND ?
        """, (start_date, end_date)).fetchone()

        # Sevai payments
        sevai_payments = connection.execute("""
            SELECT COALESCE(SUM(amount), 0)
            FROM sevai_payments
            WHERE payment_date BETWEEN ? AND ?
        """, (start_date, end_date)).fetchone()[0]

        # Outstanding balances as of month end
        idiyappam_outstanding = connection.execute("""
            SELECT
                (SELECT COALESCE(SUM(opening_balance), 0)
                 FROM shops)
                +
                (SELECT COALESCE(SUM(total_amount), 0)
                 FROM bills WHERE bill_date <= ?)
                -
                (SELECT COALESCE(SUM(amount), 0)
                 FROM payments WHERE payment_date <= ?)
        """, (end_date, end_date)).fetchone()[0]

        sevai_outstanding = connection.execute("""
            SELECT
                (SELECT COALESCE(SUM(total_amount), 0)
                 FROM sevai_bills WHERE bill_date <= ?)
                -
                (SELECT COALESCE(SUM(amount), 0)
                 FROM sevai_payments WHERE payment_date <= ?)
        """, (end_date, end_date)).fetchone()[0]

        # Shop-wise sales
        shops = connection.execute("""
            SELECT
                s.id AS shop_id,
                s.shop_name,

                (SELECT COALESCE(SUM(total_amount), 0)
                 FROM bills
                 WHERE shop_id = s.id
                 AND bill_date BETWEEN ? AND ?) AS idiyappam_sales,

                (SELECT COALESCE(SUM(quantity), 0)
                 FROM bills
                 WHERE shop_id = s.id
                 AND bill_date BETWEEN ? AND ?) AS idiyappam_pieces,

                (SELECT COALESCE(SUM(total_amount), 0)
                 FROM sevai_bills
                 WHERE shop_id = s.id
                 AND bill_date BETWEEN ? AND ?) AS sevai_sales,

                (SELECT COALESCE(SUM(quantity_kg), 0)
                 FROM sevai_bills
                 WHERE shop_id = s.id
                 AND bill_date BETWEEN ? AND ?) AS sevai_kg

            FROM shops s
            ORDER BY s.shop_name
        """, (
            start_date, end_date,
            start_date, end_date,
            start_date, end_date,
            start_date, end_date
        )).fetchall()

        shop_report = []

        for shop in shops:
            shop_report.append({
                "shop_id": shop["shop_id"],
                "shop_name": shop["shop_name"],
                "idiyappam_pieces": shop["idiyappam_pieces"],
                "idiyappam_sales": round(shop["idiyappam_sales"], 2),
                "sevai_kg": round(shop["sevai_kg"], 2),
                "sevai_sales": round(shop["sevai_sales"], 2),
                "total_sales": round(
                    shop["idiyappam_sales"] + shop["sevai_sales"], 2
                )
            })

        total_sales = idiyappam["total_sales"] + sevai["total_sales"]
        total_payments = idiyappam_payments + sevai_payments
        total_outstanding = idiyappam_outstanding + sevai_outstanding

        return {
            "month": month,
            "year": year,
            "period": f"{start_date} to {end_date}",

            "idiyappam": {
                "total_pieces": idiyappam["total_pieces"],
                "sales": round(idiyappam["total_sales"], 2),
                "payments_received": round(idiyappam_payments, 2),
                "outstanding": round(idiyappam_outstanding, 2)
            },

            "sevai": {
                "total_kg": round(sevai["total_kg"], 2),
                "sales": round(sevai["total_sales"], 2),
                "payments_received": round(sevai_payments, 2),
                "outstanding": round(sevai_outstanding, 2)
            },

            "combined": {
                "total_sales": round(total_sales, 2),
                "payments_received": round(total_payments, 2),
                "outstanding": round(total_outstanding, 2)
            },

            "shop_wise_sales": shop_report
        }

    finally:
        connection.close()

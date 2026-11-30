import os
import csv
import io
import hmac
import sqlite3
from flask import Flask, render_template, request, redirect, url_for

app = Flask(__name__)

DATABASE = "smart_dukaan.db"


# DATABASE CONNECTION
def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


# CREATE DATABASE TABLES
def create_table():
    conn = get_db()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            price REAL NOT NULL,
            quantity INTEGER NOT NULL
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS sales (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL,
            product_name TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            unit_price REAL NOT NULL,
            total_price REAL NOT NULL,
            sale_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.commit()
    conn.close()


# HOME / DASHBOARD / PRODUCT SEARCH
@app.route("/")
def home():

    search_query = request.args.get("search", "").strip()

    conn = get_db()

    # Get ALL products
    products = conn.execute("""
        SELECT * FROM products
        ORDER BY id DESC
    """).fetchall()

    # Search products by name
    if search_query:
        filtered_products = conn.execute("""
            SELECT * FROM products
            WHERE LOWER(name) LIKE LOWER(?)
            ORDER BY id DESC
        """, ("%" + search_query + "%",)).fetchall()
    else:
        filtered_products = products

    # Total products
    total_products = conn.execute("""
        SELECT COUNT(*) FROM products
    """).fetchone()[0]

    # Daily sales (today)
    daily_sales = conn.execute("""
        SELECT COALESCE(SUM(total_price), 0)
        FROM sales
        WHERE DATE(sale_date) = DATE('now', 'localtime')
    """).fetchone()[0]

    # Weekly sales (last 7 days)
    weekly_sales = conn.execute("""
        SELECT COALESCE(SUM(total_price), 0)
        FROM sales
        WHERE DATE(sale_date) >= DATE('now', 'localtime', '-6 days')
        AND DATE(sale_date) <= DATE('now', 'localtime')
    """).fetchone()[0]

    # Monthly sales (current month)
    monthly_sales = conn.execute("""
        SELECT COALESCE(SUM(total_price), 0)
        FROM sales
        WHERE strftime('%Y-%m', sale_date, 'localtime')
        = strftime('%Y-%m', 'now', 'localtime')
    """).fetchone()[0]

    # Low stock count
    low_stock = conn.execute("""
        SELECT COUNT(*) FROM products
        WHERE quantity <= 5
    """).fetchone()[0]

    # Total sales amount
    total_sales = conn.execute("""
        SELECT COALESCE(SUM(total_price), 0)
        FROM sales
    """).fetchone()[0]

    # Total orders
    total_orders = conn.execute("""
        SELECT COUNT(*) FROM sales
    """).fetchone()[0]

    # Sales history
    sales = conn.execute("""
        SELECT * FROM sales
        ORDER BY sale_date DESC
    """).fetchall()

    # Best-selling products
    best_selling = conn.execute("""
        SELECT
            product_name,
            SUM(quantity) AS total_quantity,
            SUM(total_price) AS total_revenue
        FROM sales
        GROUP BY product_name
        ORDER BY total_quantity DESC
        LIMIT 5
    """).fetchall()

    # IMPORTANT: Close database AFTER all queries
    conn.close()

    return render_template(
        "index.html",
        products=products,
        filtered_products=filtered_products,
        total_products=total_products,
        low_stock=low_stock,
        total_sales=total_sales,
        total_orders=total_orders,
        daily_sales=daily_sales,
        weekly_sales=weekly_sales,
        monthly_sales=monthly_sales,
        sales=sales,
        best_selling=best_selling,
        search_query=search_query
    )


# ADD PRODUCT
@app.route("/add-product", methods=["POST"])
def add_product():

    name = request.form.get("name", "").strip()
    category = request.form.get("category", "").strip()
    price = request.form.get("price", "")
    quantity = request.form.get("quantity", "")

    try:
        price = float(price)
        quantity = int(quantity)

        if not name or not category or price < 0 or quantity < 0:
            raise ValueError()

    except ValueError:
        return "Please enter valid product details.", 400

    conn = get_db()

    conn.execute("""
        INSERT INTO products (name, category, price, quantity)
        VALUES (?, ?, ?, ?)
    """, (name, category, price, quantity))

    conn.commit()
    conn.close()

    return redirect(url_for("home"))


# DELETE PRODUCT
@app.route("/delete-product/<int:product_id>", methods=["POST"])
def delete_product(product_id):

    conn = get_db()

    conn.execute("""
        DELETE FROM products
        WHERE id = ?
    """, (product_id,))

    conn.commit()
    conn.close()

    return redirect(url_for("home"))


# RECORD SALE
@app.route("/record-sale", methods=["POST"])
def record_sale():

    product_id = request.form.get("product_id", "")
    quantity = request.form.get("quantity", "")

    try:
        product_id = int(product_id)
        quantity = int(quantity)

        if product_id <= 0 or quantity <= 0:
            raise ValueError()

    except ValueError:
        return "Please enter a valid product and quantity.", 400

    conn = get_db()

    try:
        conn.execute("BEGIN IMMEDIATE")

        product = conn.execute("""
            SELECT * FROM products
            WHERE id = ?
        """, (product_id,)).fetchone()

        if product is None:
            conn.rollback()
            return "Product not found.", 404

        if product["quantity"] < quantity:
            conn.rollback()
            return "Not enough stock available.", 400

        unit_price = product["price"]
        total_price = unit_price * quantity

        # Save sale
        conn.execute("""
            INSERT INTO sales (
                product_id,
                product_name,
                quantity,
                unit_price,
                total_price
            )
            VALUES (?, ?, ?, ?, ?)
        """, (
            product_id,
            product["name"],
            quantity,
            unit_price,
            total_price
        ))

        # Reduce stock automatically
        conn.execute("""
            UPDATE products
            SET quantity = quantity - ?
            WHERE id = ?
        """, (quantity, product_id))

        conn.commit()

    except sqlite3.Error:
        conn.rollback()
        return "Unable to record sale. Please try again.", 500

    finally:
        conn.close()

    return redirect(url_for("home"))


# EDIT PRODUCT
@app.route("/edit-product/<int:product_id>", methods=["GET", "POST"])
def edit_product(product_id):

    conn = get_db()

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        category = request.form.get("category", "").strip()
        price = request.form.get("price", "")
        quantity = request.form.get("quantity", "")

        try:
            price = float(price)
            quantity = int(quantity)

            if not name or not category or price < 0 or quantity < 0:
                raise ValueError()

        except ValueError:
            conn.close()
            return "Please enter valid product details.", 400

        conn.execute("""
            UPDATE products
            SET name = ?, category = ?, price = ?, quantity = ?
            WHERE id = ?
        """, (name, category, price, quantity, product_id))

        conn.commit()
        conn.close()

        return redirect(url_for("home"))

    product = conn.execute("""
        SELECT * FROM products
        WHERE id = ?
    """, (product_id,)).fetchone()

    conn.close()

    if product is None:
        return "Product not found.", 404

    return render_template("edit_product.html", product=product)


# CREATE TABLES WHEN APP STARTS
create_table()

# START APPLICATION
if __name__ == "__main__":
    app.run(debug=True)

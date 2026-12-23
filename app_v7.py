import calendar
import csv
import os
import sqlite3
import subprocess
import sys
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import customtkinter as ctk
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas


def _resolve_app_root() -> Path:
    if getattr(sys, "frozen", False):
        install_dir = Path(sys.executable).resolve().parent
    else:
        install_dir = Path(__file__).resolve().parent

    # Verify write access (Program Files can reject direct writes without elevation/manifest)
    try:
        install_dir.mkdir(parents=True, exist_ok=True)
        probe = install_dir / ".write_probe.tmp"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return install_dir
    except OSError:
        if sys.platform.startswith("win"):
            base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
            return base / "RetailManagerPro"
        return Path.home() / ".local" / "share" / "RetailManagerPro"


APP_ROOT = _resolve_app_root()
DATA_DIR = APP_ROOT / "data"
BACKUP_DIR = APP_ROOT / "backups"
INVOICE_DIR = APP_ROOT / "invoices"
EXPORT_DIR = APP_ROOT / "exports"
DB_PATH = DATA_DIR / "store_data.db"

THEMES = {
    "light": {
        "app_bg": "#E5E7EB",
        "sidebar_bg": "#1E293B",
        "sidebar_text": "#E2E8F0",
        "sidebar_muted": "#94A3B8",
        "card_bg": "#F3F4F6",
        "card_border": "#CBD5E1",
        "panel_bg": "#FFFFFF",
        "text": "#0F172A",
        "muted": "#64748B",
        "nav_active": "#2563EB",
        "nav_active_text": "#FFFFFF",
        "nav_hover": "#334155",
        "accent": "#2563EB",
        "accent_hover": "#1D4ED8",
        "success": "#16A34A",
        "success_hover": "#15803D",
        "warning": "#D97706",
        "warning_hover": "#B45309",
        "danger": "#DC2626",
        "danger_hover": "#B91C1C",
        "slate": "#475569",
        "slate_hover": "#334155",
        "tree_bg": "#FFFFFF",
        "tree_fg": "#0F172A",
        "tree_header_bg": "#E2E8F0",
        "tree_header_fg": "#0F172A",
        "tree_select_bg": "#BFDBFE",
        "tree_select_fg": "#0F172A",
        "tag_low": "#FEE2E2",
        "tag_expired": "#FCA5A5",
        "tag_near_expiry": "#FEF3C7",
        "tag_fg": "#0F172A",
        "kpi_sales": "#2563EB",
        "kpi_profit": "#16A34A",
        "kpi_expense": "#D97706",
        "kpi_net_pos": "#15803D",
        "kpi_net_neg": "#DC2626",
    },
    "dark": {
        "app_bg": "#0B1120",
        "sidebar_bg": "#0F172A",
        "sidebar_text": "#F1F5F9",
        "sidebar_muted": "#94A3B8",
        "card_bg": "#111827",
        "card_border": "#1F2937",
        "panel_bg": "#1E293B",
        "text": "#F8FAFC",
        "muted": "#94A3B8",
        "nav_active": "#2563EB",
        "nav_active_text": "#FFFFFF",
        "nav_hover": "#1E293B",
        "accent": "#3B82F6",
        "accent_hover": "#2563EB",
        "success": "#22C55E",
        "success_hover": "#16A34A",
        "warning": "#F59E0B",
        "warning_hover": "#D97706",
        "danger": "#EF4444",
        "danger_hover": "#DC2626",
        "slate": "#475569",
        "slate_hover": "#334155",
        "tree_bg": "#111827",
        "tree_fg": "#E5E7EB",
        "tree_header_bg": "#1F2937",
        "tree_header_fg": "#F8FAFC",
        "tree_select_bg": "#1D4ED8",
        "tree_select_fg": "#FFFFFF",
        "tag_low": "#451A1A",
        "tag_expired": "#7F1D1D",
        "tag_near_expiry": "#452C08",
        "tag_fg": "#F8FAFC",
        "kpi_sales": "#60A5FA",
        "kpi_profit": "#4ADE80",
        "kpi_expense": "#FBBF24",
        "kpi_net_pos": "#34D399",
        "kpi_net_neg": "#F87171",
    },
}


def round_half_up(value) -> int:
    return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def generate_invoice_pdf(bill_data: dict) -> Path:
    INVOICE_DIR.mkdir(parents=True, exist_ok=True)
    pdf_path = INVOICE_DIR / f"{bill_data['bill_no']}.pdf"
    c = canvas.Canvas(str(pdf_path), pagesize=A4)
    width, height = A4

    y = height - 45
    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, y, "TAX INVOICE")
    c.setFont("Helvetica-Bold", 11)
    c.drawRightString(width - 50, y, f"Invoice: {bill_data['bill_no']}")

    y -= 20
    c.setFont("Helvetica", 10)
    c.drawString(50, y, "Hasvika Medical & Fancy")
    c.drawRightString(width - 50, y, f"Date: {bill_data['created_at']}")

    y -= 26
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, y, f"Customer: {bill_data['customer_name']}")
    if bill_data.get("customer_phone"):
        c.drawRightString(width - 50, y, f"Phone: {bill_data['customer_phone']}")

    y -= 20
    c.line(50, y, width - 50, y)
    y -= 16

    # Purchase rate (PR Rate) is intentionally excluded from printed/PDF invoices.
    c.setFont("Helvetica-Bold", 9)
    c.drawString(50, y, "Item")
    c.drawString(215, y, "Batch")
    c.drawString(280, y, "MRP")
    c.drawString(335, y, "Qty")
    c.drawString(385, y, "Rate")
    c.drawRightString(width - 50, y, "Total")
    y -= 6
    c.line(50, y, width - 50, y)

    c.setFont("Helvetica", 9)
    for item in bill_data["items"]:
        y -= 18
        if y < 90:
            c.showPage()
            y = height - 50
        line_total = float(item["qty"]) * float(item["price"])
        c.drawString(50, y, str(item["name"])[:26])
        c.drawString(215, y, str(item.get("batch_no") or "-")[:10])
        c.drawString(280, y, f"{float(item.get('mrp', 0.0)):.2f}")
        c.drawString(335, y, str(item["qty"]))
        c.drawString(385, y, f"{float(item['price']):.2f}")
        c.drawRightString(width - 50, y, f"{line_total:.2f}")

    y -= 16
    c.line(50, y, width - 50, y)
    y -= 22
    c.setFont("Helvetica", 10)
    subtotal_val = float(bill_data["subtotal"])
    discount_val = float(bill_data.get("discount", 0.0) or 0.0)
    c.drawRightString(width - 50, y, f"Subtotal: Rs. {subtotal_val:.2f}")
    y -= 16
    c.drawRightString(width - 50, y, f"Discount: - Rs. {discount_val:.2f}")
    y -= 16
    c.drawRightString(width - 50, y, f"GST Total: Rs. {float(bill_data['gst_total']):.2f}")
    y -= 20
    c.setFont("Helvetica-Bold", 12)
    c.drawRightString(width - 50, y, f"Grand Total (Rounded): Rs. {bill_data['grand_total']}")

    y -= 45
    c.setFont("Helvetica-Oblique", 9)
    c.drawString(50, y, "Thank you for your business.")
    c.save()
    return pdf_path


def print_pdf(pdf_path: Path):
    if not pdf_path.exists():
        raise FileNotFoundError(f"Invoice PDF not found: {pdf_path}")

    if sys.platform.startswith("win"):
        try:
            os.startfile(str(pdf_path), "print")
        except OSError:
            os.startfile(str(pdf_path))
    elif sys.platform == "darwin":
        subprocess.run(["lp", str(pdf_path)], check=True)
    else:
        subprocess.run(["lpr", str(pdf_path)], check=True)


class DatabaseManager:
    def __init__(self, db_path: Path = DB_PATH):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        EXPORT_DIR.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path.resolve()
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.execute("PRAGMA synchronous=FULL;")
        self.conn.execute("PRAGMA foreign_keys=ON;")
        self.init_schema()
        self.conn.commit()

    def init_schema(self):
        cur = self.conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sku TEXT UNIQUE,
                batch_no TEXT,
                name TEXT NOT NULL,
                pr_rate REAL NOT NULL DEFAULT 0.0,
                mrp REAL NOT NULL DEFAULT 0.0,
                price REAL NOT NULL,
                stock INTEGER NOT NULL DEFAULT 0,
                gst_percent REAL NOT NULL DEFAULT 0.0,
                expiry_date TEXT
            )
        """)
        cols = [row["name"] for row in cur.execute("PRAGMA table_info(products)").fetchall()]
        if "batch_no" not in cols:
            cur.execute("ALTER TABLE products ADD COLUMN batch_no TEXT")
        if "pr_rate" not in cols:
            cur.execute("ALTER TABLE products ADD COLUMN pr_rate REAL NOT NULL DEFAULT 0.0")
        if "mrp" not in cols:
            cur.execute("ALTER TABLE products ADD COLUMN mrp REAL NOT NULL DEFAULT 0.0")
        if "expiry_date" not in cols:
            cur.execute("ALTER TABLE products ADD COLUMN expiry_date TEXT")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS bills (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bill_no TEXT UNIQUE NOT NULL,
                customer_name TEXT NOT NULL,
                customer_phone TEXT,
                subtotal REAL NOT NULL,
                gst_total REAL NOT NULL,
                grand_total INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'FINAL'
            )
        """)
        bill_cols = [row["name"] for row in cur.execute("PRAGMA table_info(bills)").fetchall()]
        if "status" not in bill_cols:
            cur.execute("ALTER TABLE bills ADD COLUMN status TEXT NOT NULL DEFAULT 'FINAL'")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS bill_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bill_id INTEGER NOT NULL,
                product_id INTEGER,
                product_name TEXT NOT NULL,
                batch_no TEXT,
                pr_rate REAL NOT NULL DEFAULT 0.0,
                mrp REAL NOT NULL DEFAULT 0.0,
                qty INTEGER NOT NULL,
                unit_price REAL NOT NULL,
                discount_percent REAL NOT NULL DEFAULT 0.0,
                gst_percent REAL NOT NULL,
                line_total REAL NOT NULL,
                FOREIGN KEY (bill_id) REFERENCES bills(id) ON DELETE CASCADE
            )
        """)
        item_cols = [row["name"] for row in cur.execute("PRAGMA table_info(bill_items)").fetchall()]
        if "batch_no" not in item_cols:
            cur.execute("ALTER TABLE bill_items ADD COLUMN batch_no TEXT")
        if "discount_percent" not in item_cols:
            cur.execute("ALTER TABLE bill_items ADD COLUMN discount_percent REAL NOT NULL DEFAULT 0.0")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                amount REAL NOT NULL,
                expense_date TEXT NOT NULL,
                notes TEXT
            )
        """)
        self.conn.commit()

    def count_products(self, search: str = "") -> int:
        if search:
            q = f"%{search}%"
            row = self.conn.execute(
                """SELECT COUNT(*) AS cnt FROM products
                   WHERE name LIKE ? OR COALESCE(sku, '') LIKE ? OR COALESCE(batch_no, '') LIKE ?""",
                (q, q, q),
            ).fetchone()
        else:
            row = self.conn.execute("SELECT COUNT(*) AS cnt FROM products").fetchone()
        return int(row["cnt"]) if row else 0

    def get_products(self, search: str = "", limit: int | None = None, offset: int = 0):
        sql = "SELECT * FROM products"
        params: list = []
        if search:
            q = f"%{search}%"
            sql += " WHERE name LIKE ? OR COALESCE(sku, '') LIKE ? OR COALESCE(batch_no, '') LIKE ?"
            params.extend([q, q, q])
        sql += " ORDER BY name"
        if limit is not None:
            sql += " LIMIT ? OFFSET ?"
            params.extend([limit, offset])
        return self.conn.execute(sql, params).fetchall()

    def upsert_product(
        self, sku, batch_no, name, pr_rate, mrp, price, stock, gst_percent, expiry_date=None, product_id=None
    ):
        if product_id:
            self.conn.execute(
                """UPDATE products
                   SET sku=?, batch_no=?, name=?, pr_rate=?, mrp=?, price=?, stock=?, gst_percent=?, expiry_date=?
                   WHERE id=?""",
                (sku, batch_no, name, pr_rate, mrp, price, stock, gst_percent, expiry_date, product_id),
            )
        else:
            self.conn.execute(
                """INSERT INTO products
                   (sku, batch_no, name, pr_rate, mrp, price, stock, gst_percent, expiry_date)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (sku, batch_no, name, pr_rate, mrp, price, stock, gst_percent, expiry_date),
            )
        self.conn.commit()

    def delete_product(self, product_id: int):
        self.conn.execute("DELETE FROM products WHERE id = ?", (product_id,))
        self.conn.commit()

    def create_bill(self, customer_name, customer_phone, cart_items):
        subtotal = 0.0
        gst_total = 0.0
        for item in cart_items:
            base = item["qty"] * item["price"]
            gst_amt = base * (item["gst_percent"] / 100.0)
            subtotal += base
            gst_total += gst_amt

        grand_total = round_half_up(subtotal + gst_total)
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        bill_no = f"INV-{datetime.now().strftime('%Y%m%d%H%M%S')}"

        cur = self.conn.cursor()
        cur.execute(
            """INSERT INTO bills
               (bill_no, customer_name, customer_phone, subtotal, gst_total, grand_total, created_at, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'FINAL')""",
            (bill_no, customer_name, customer_phone, subtotal, gst_total, grand_total, now),
        )
        bill_id = cur.lastrowid

        for item in cart_items:
            line_total = item["qty"] * item["price"] * (1 + item["gst_percent"] / 100.0)
            cur.execute(
                """INSERT INTO bill_items
                   (bill_id, product_id, product_name, batch_no, pr_rate, mrp, qty, unit_price, discount_percent, gst_percent, line_total)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    bill_id,
                    item.get("id"),
                    item["name"],
                    item.get("batch_no"),
                    item.get("pr_rate", 0.0),
                    item.get("mrp", 0.0),
                    item["qty"],
                    item["price"],
                    float(item.get("discount_percent", 0.0) or 0.0),
                    item["gst_percent"],
                    line_total,
                ),
            )
            if item.get("id") is not None:
                cur.execute(
                    "UPDATE products SET stock = stock - ? WHERE id = ?",
                    (item["qty"], item["id"]),
                )

        self.conn.commit()
        return {
            "id": bill_id,
            "bill_no": bill_no,
            "customer_name": customer_name,
            "customer_phone": customer_phone,
            "subtotal": subtotal,
            "gst_total": gst_total,
            "grand_total": grand_total,
            "created_at": now,
            "items": cart_items,
        }

    def save_held_bill(
        self,
        customer_name,
        customer_phone,
        cart_items,
        bill_id: int | None = None,
        status: str = "HOLD",
    ) -> int:
        subtotal = sum(item["qty"] * item["price"] for item in cart_items)
        gst_total = sum(
            item["qty"] * item["price"] * (item["gst_percent"] / 100.0) for item in cart_items
        )
        grand_total = round_half_up(subtotal + gst_total)
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur = self.conn.cursor()

        if bill_id:
            cur.execute(
                """UPDATE bills
                   SET customer_name=?, customer_phone=?, subtotal=?, gst_total=?, grand_total=?, created_at=?, status=?
                   WHERE id=? AND status IN ('HOLD', 'AUTOSAVE')""",
                (customer_name, customer_phone, subtotal, gst_total, grand_total, now, status, bill_id),
            )
            cur.execute("DELETE FROM bill_items WHERE bill_id = ?", (bill_id,))
        else:
            prefix = "AUTOSAVE" if status == "AUTOSAVE" else "HOLD"
            hold_no = f"{prefix}-{datetime.now().strftime('%Y%m%d%H%M%S')}"
            cur.execute(
                """INSERT INTO bills
                   (bill_no, customer_name, customer_phone, subtotal, gst_total, grand_total, created_at, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (hold_no, customer_name, customer_phone, subtotal, gst_total, grand_total, now, status),
            )
            bill_id = cur.lastrowid

        for item in cart_items:
            line_total = item["qty"] * item["price"] * (1 + item["gst_percent"] / 100.0)
            cur.execute(
                """INSERT INTO bill_items
                   (bill_id, product_id, product_name, batch_no, pr_rate, mrp, qty, unit_price, discount_percent, gst_percent, line_total)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    bill_id,
                    item.get("id"),
                    item["name"],
                    item.get("batch_no"),
                    item.get("pr_rate", 0.0),
                    item.get("mrp", 0.0),
                    item["qty"],
                    item["price"],
                    float(item.get("discount_percent", 0.0) or 0.0),
                    item["gst_percent"],
                    line_total,
                ),
            )

        self.conn.commit()
        return bill_id

    def get_held_bills(self):
        return self.conn.execute(
            "SELECT * FROM bills WHERE status = 'HOLD' ORDER BY id DESC"
        ).fetchall()

    def get_autosave_bill(self):
        return self.conn.execute(
            "SELECT * FROM bills WHERE status = 'AUTOSAVE' ORDER BY id DESC LIMIT 1"
        ).fetchone()

    def clear_autosave_bills(self):
        self.conn.execute("DELETE FROM bills WHERE status = 'AUTOSAVE'")
        self.conn.commit()

    def delete_bill(self, bill_id: int):
        self.conn.execute("DELETE FROM bills WHERE id = ?", (bill_id,))
        self.conn.commit()

    def count_bills(self, search: str = "") -> int:
        sql = "SELECT COUNT(*) AS cnt FROM bills WHERE status = 'FINAL'"
        params: list = []
        if search:
            q = f"%{search}%"
            sql += " AND (bill_no LIKE ? OR customer_name LIKE ? OR COALESCE(customer_phone, '') LIKE ?)"
            params.extend([q, q, q])
        row = self.conn.execute(sql, params).fetchone()
        return int(row["cnt"]) if row else 0

    def get_bills(self, search: str = "", limit: int | None = None, offset: int = 0):
        base_sql = """
            SELECT b.*,
                   COALESCE(SUM((bi.unit_price - COALESCE(bi.pr_rate, 0.0)) * bi.qty), 0.0) AS profit
            FROM bills b
            LEFT JOIN bill_items bi ON bi.bill_id = b.id
            WHERE b.status = 'FINAL'
        """
        params: list = []
        if search:
            q = f"%{search}%"
            base_sql += " AND (b.bill_no LIKE ? OR b.customer_name LIKE ? OR COALESCE(b.customer_phone, '') LIKE ?)"
            params.extend([q, q, q])
        base_sql += " GROUP BY b.id ORDER BY b.id DESC"
        if limit is not None:
            base_sql += " LIMIT ? OFFSET ?"
            params.extend([limit, offset])
        return self.conn.execute(base_sql, params).fetchall()

    def get_bill_with_items(self, bill_id: int) -> dict | None:
        bill = self.conn.execute("SELECT * FROM bills WHERE id = ?", (bill_id,)).fetchone()
        if not bill:
            return None
        items = self.conn.execute(
            """SELECT product_id AS id, product_name AS name, batch_no, pr_rate, mrp,
                      qty, unit_price AS price, COALESCE(discount_percent, 0.0) AS discount_percent,
                      gst_percent, line_total
               FROM bill_items WHERE bill_id = ? ORDER BY id""",
            (bill_id,),
        ).fetchall()
        data = dict(bill)
        data["items"] = [dict(i) for i in items]
        return data

    def get_sales_and_expense_summary(self) -> dict:
        today_str = date.today().strftime("%Y-%m-%d")
        month_prefix = date.today().strftime("%Y-%m")

        today_sales = self.conn.execute(
            """SELECT COALESCE(SUM(grand_total), 0) AS total FROM bills
               WHERE status = 'FINAL' AND substr(created_at, 1, 10) = ?""",
            (today_str,),
        ).fetchone()["total"]
        today_profit = self.conn.execute(
            """SELECT COALESCE(SUM((bi.unit_price - COALESCE(bi.pr_rate, 0.0)) * bi.qty), 0.0) AS profit
               FROM bill_items bi
               JOIN bills b ON b.id = bi.bill_id
               WHERE b.status = 'FINAL' AND substr(b.created_at, 1, 10) = ?""",
            (today_str,),
        ).fetchone()["profit"]
        month_sales = self.conn.execute(
            """SELECT COALESCE(SUM(grand_total), 0) AS total FROM bills
               WHERE status = 'FINAL' AND substr(created_at, 1, 7) = ?""",
            (month_prefix,),
        ).fetchone()["total"]
        month_profit = self.conn.execute(
            """SELECT COALESCE(SUM((bi.unit_price - COALESCE(bi.pr_rate, 0.0)) * bi.qty), 0.0) AS profit
               FROM bill_items bi
               JOIN bills b ON b.id = bi.bill_id
               WHERE b.status = 'FINAL' AND substr(b.created_at, 1, 7) = ?""",
            (month_prefix,),
        ).fetchone()["profit"]
        month_exp = self.conn.execute(
            "SELECT COALESCE(SUM(amount), 0.0) AS total FROM expenses WHERE substr(expense_date, 1, 7) = ?",
            (month_prefix,),
        ).fetchone()["total"]

        t_sales = round_half_up(today_sales)
        t_profit = round_half_up(today_profit)
        m_sales = round_half_up(month_sales)
        m_profit = round_half_up(month_profit)
        m_exp = round_half_up(month_exp)
        return {
            "today_sales": t_sales,
            "today_profit": t_profit,
            "month_sales": m_sales,
            "month_profit": m_profit,
            "month_expenses": m_exp,
            "net_month": m_sales - m_exp,
            "net_profit": m_profit - m_exp,
        }

    def add_expense(self, title, category, amount, expense_date, notes=""):
        self.conn.execute(
            "INSERT INTO expenses (title, category, amount, expense_date, notes) VALUES (?, ?, ?, ?, ?)",
            (title, category, amount, expense_date, notes),
        )
        self.conn.commit()

    def count_expenses(self, search: str = "") -> int:
        if search:
            q = f"%{search}%"
            row = self.conn.execute(
                """SELECT COUNT(*) AS cnt FROM expenses
                   WHERE title LIKE ? OR category LIKE ? OR COALESCE(notes, '') LIKE ? OR expense_date LIKE ?""",
                (q, q, q, q),
            ).fetchone()
        else:
            row = self.conn.execute("SELECT COUNT(*) AS cnt FROM expenses").fetchone()
        return int(row["cnt"]) if row else 0

    def get_expenses(self, search: str = "", limit: int | None = None, offset: int = 0):
        sql = "SELECT * FROM expenses"
        params: list = []
        if search:
            q = f"%{search}%"
            sql += " WHERE title LIKE ? OR category LIKE ? OR COALESCE(notes, '') LIKE ? OR expense_date LIKE ?"
            params.extend([q, q, q, q])
        sql += " ORDER BY id DESC"
        if limit is not None:
            sql += " LIMIT ? OFFSET ?"
            params.extend([limit, offset])
        return self.conn.execute(sql, params).fetchall()

    def delete_expense(self, expense_id: int):
        self.conn.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
        self.conn.commit()

    def create_backup(self, target_dir: Path | None = None) -> Path:
        dest_dir = target_dir or BACKUP_DIR
        dest_dir.mkdir(parents=True, exist_ok=True)
        out_path = dest_dir / f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
        backup_conn = sqlite3.connect(str(out_path))
        try:
            self.conn.backup(backup_conn)
        finally:
            backup_conn.close()
        return out_path

    def restore_backup(self, source_path: Path):
        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        src_conn = sqlite3.connect(str(source_path))
        try:
            src_conn.backup(self.conn)
            self.conn.commit()
        finally:
            src_conn.close()
        self.init_schema()

    def close(self):
        try:
            self.conn.commit()
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        except sqlite3.Error as exc:
            print(f"[DB close warning] {exc}", file=sys.stderr)
        finally:
            self.conn.close()


class DatePickerModal(ctk.CTkToplevel):
    """Lightweight calendar popup with zero external dependencies."""

    def __init__(self, master, theme: dict, target_entry: ctk.CTkEntry):
        super().__init__(master)
        self.t = theme
        self.target_entry = target_entry

        self.title("Select Expiry Date")
        self.geometry("330x340")
        self.resizable(False, False)
        self.configure(fg_color=theme["panel_bg"])
        self.transient(master)
        self.grab_set()

        self.update_idletasks()
        x = master.winfo_x() + (master.winfo_width() - 330) // 2
        y = master.winfo_y() + (master.winfo_height() - 340) // 2
        self.geometry(f"+{max(0, x)}+{max(0, y)}")

        initial = date.today()
        existing = target_entry.get().strip()
        if existing:
            try:
                initial = date.fromisoformat(existing)
            except ValueError:
                pass
        self.year = initial.year
        self.month = initial.month

        nav = ctk.CTkFrame(self, fg_color="transparent")
        nav.pack(fill="x", padx=14, pady=(14, 8))

        ctk.CTkButton(
            nav, text="<", width=36, height=32, fg_color=theme["slate"], command=self.prev_month
        ).pack(side="left")
        self.month_label = ctk.CTkLabel(
            nav, text="", font=ctk.CTkFont(size=15, weight="bold"), text_color=theme["text"]
        )
        self.month_label.pack(side="left", expand=True)
        ctk.CTkButton(
            nav, text=">", width=36, height=32, fg_color=theme["slate"], command=self.next_month
        ).pack(side="right")

        days_hdr = ctk.CTkFrame(self, fg_color="transparent")
        days_hdr.pack(fill="x", padx=14)
        for d_name in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"):
            ctk.CTkLabel(
                days_hdr, text=d_name, width=38, font=ctk.CTkFont(size=11, weight="bold"), text_color=theme["muted"]
            ).pack(side="left", padx=1)

        self.grid_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.grid_frame.pack(fill="both", expand=True, padx=14, pady=6)

        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.pack(fill="x", padx=14, pady=(0, 12))
        ctk.CTkButton(
            bottom, text="Today", width=75, height=30, fg_color=theme["accent"], command=self.pick_today
        ).pack(side="left")
        ctk.CTkButton(
            bottom, text="Clear", width=70, height=30, fg_color=theme["danger"], command=self.clear_date
        ).pack(side="right")

        self.render_calendar()

    def prev_month(self):
        if self.month == 1:
            self.month = 12
            self.year -= 1
        else:
            self.month -= 1
        self.render_calendar()

    def next_month(self):
        if self.month == 12:
            self.month = 1
            self.year += 1
        else:
            self.month += 1
        self.render_calendar()

    def render_calendar(self):
        for w in self.grid_frame.winfo_children():
            w.destroy()
        self.month_label.configure(text=f"{calendar.month_name[self.month]} {self.year}")
        today = date.today()

        cal = calendar.Calendar(firstweekday=0)
        for r_idx, week in enumerate(cal.monthdatescalendar(self.year, self.month)):
            for c_idx, day_obj in enumerate(week):
                in_month = day_obj.month == self.month
                is_today = day_obj == today
                bg = (
                    self.t["accent"]
                    if is_today
                    else (self.t["card_bg"] if in_month else "transparent")
                )
                fg = (
                    "#FFFFFF"
                    if is_today
                    else (self.t["text"] if in_month else self.t["muted"])
                )
                btn = ctk.CTkButton(
                    self.grid_frame,
                    text=str(day_obj.day),
                    width=38,
                    height=32,
                    corner_radius=6,
                    fg_color=bg,
                    hover_color=self.t["nav_hover"],
                    text_color=fg,
                    command=lambda d=day_obj: self.select_date(d),
                )
                btn.grid(row=r_idx, column=c_idx, padx=1, pady=1)

    def select_date(self, day_obj: date):
        self.target_entry.delete(0, "end")
        self.target_entry.insert(0, day_obj.isoformat())
        self.destroy()

    def pick_today(self):
        self.select_date(date.today())

    def clear_date(self):
        self.target_entry.delete(0, "end")
        self.destroy()


class ResumeHoldModal(ctk.CTkToplevel):
    """Modal dialog matching the 'Resume Held Cart' mockup."""

    def __init__(self, master, db: DatabaseManager, theme: dict, on_load_callback):
        super().__init__(master)
        self.db = db
        self.t = theme
        self.on_load_callback = on_load_callback

        self.title("Resume Held Cart")
        self.geometry("780x465")
        self.minsize(720, 420)
        self.configure(fg_color=theme["panel_bg"])
        self.transient(master)
        self.grab_set()

        self.update_idletasks()
        x = master.winfo_x() + (master.winfo_width() - 780) // 2
        y = master.winfo_y() + (master.winfo_height() - 465) // 2
        self.geometry(f"+{max(0, x)}+{max(0, y)}")

        btn_bar = ctk.CTkFrame(self, fg_color="transparent")
        btn_bar.pack(side="bottom", fill="x", padx=22, pady=(0, 18))

        ctk.CTkButton(
            btn_bar,
            text="Delete Draft",
            width=120,
            height=36,
            corner_radius=8,
            fg_color=theme["danger"],
            hover_color=theme["danger_hover"],
            font=ctk.CTkFont(weight="bold"),
            command=self.delete_selected,
        ).pack(side="left")

        ctk.CTkButton(
            btn_bar,
            text="Load into POS",
            width=130,
            height=36,
            corner_radius=8,
            fg_color=theme["success"],
            hover_color=theme["success_hover"],
            font=ctk.CTkFont(weight="bold"),
            command=self.load_selected,
        ).pack(side="right")

        ctk.CTkButton(
            btn_bar,
            text="Cancel",
            width=90,
            height=36,
            corner_radius=8,
            fg_color=theme["slate"],
            hover_color=theme["slate_hover"],
            command=self.destroy,
        ).pack(side="right", padx=(0, 10))

        ctk.CTkLabel(
            self,
            text="Resume Held Cart",
            font=ctk.CTkFont(size=20, weight="bold"),
            text_color=theme["text"],
        ).pack(anchor="w", padx=22, pady=(18, 2))

        ctk.CTkLabel(
            self,
            text="Select a saved draft bill to resume billing or discard",
            font=ctk.CTkFont(size=12),
            text_color=theme["muted"],
        ).pack(anchor="w", padx=22, pady=(0, 12))

        table_wrap = ctk.CTkFrame(
            self,
            corner_radius=8,
            border_width=1,
            fg_color=theme["tree_bg"],
            border_color=theme["card_border"],
        )
        table_wrap.pack(fill="both", expand=True, padx=22, pady=(0, 14))

        cols = ("id", "draft_no", "customer", "phone", "total", "updated")
        self.tree = ttk.Treeview(
            table_wrap, columns=cols, show="headings", style="Retail.Treeview"
        )
        for col, title, w, anchor in [
            ("id", "ID", 45, "center"),
            ("draft_no", "Draft No", 155, "w"),
            ("customer", "Customer", 145, "w"),
            ("phone", "Phone", 115, "center"),
            ("total", "Total (₹)", 90, "e"),
            ("updated", "Updated", 155, "center"),
        ]:
            self.tree.heading(col, text=title)
            self.tree.column(col, width=w, anchor=anchor)
        self.tree.pack(fill="both", expand=True, padx=4, pady=4)
        self.tree.bind("<Double-1>", lambda e: self.load_selected())

        self.refresh()

    def refresh(self):
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        for h in self.db.get_held_bills():
            self.tree.insert(
                "",
                "end",
                values=(
                    h["id"],
                    h["bill_no"],
                    h["customer_name"],
                    h["customer_phone"] or "-",
                    f"{int(h['grand_total']):,}",
                    h["created_at"],
                ),
            )
        children = self.tree.get_children()
        if children:
            self.tree.selection_set(children[0])
            self.tree.focus(children[0])

    def delete_selected(self):
        sel = self.tree.selection()
        if not sel:
            return
        hold_id = int(self.tree.item(sel[0], "values")[0])
        if messagebox.askyesno("Delete Draft", "Delete the selected held draft?", parent=self):
            self.db.delete_bill(hold_id)
            self.refresh()

    def load_selected(self):
        sel = self.tree.selection()
        if not sel:
            return
        hold_id = int(self.tree.item(sel[0], "values")[0])
        data = self.db.get_bill_with_items(hold_id)
        if data:
            self.on_load_callback(hold_id, data)
            self.destroy()


class RetailApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Hasvika M & F")
        self.geometry("1320x800")
        self.mode_name = "light"
        self.t = THEMES[self.mode_name]
        ctk.set_appearance_mode(self.mode_name)
        ctk.set_default_color_theme("blue")

        self.db = DatabaseManager()
        self.cart: list[dict] = []
        self._pos_search_rows: dict[str, dict] = {}
        self._search_after_id: str | None = None
        self.editing_product_id: int | None = None
        self.active_hold_bill_id: int | None = None
        self.active_autosave_id: int | None = None
        self.last_pdf_path: Path | None = None

        self.page_size = 15
        self.current_page = 1
        self.total_pages = 1

        self.hist_page_size = 15
        self.hist_current_page = 1
        self.hist_total_pages = 1

        self.exp_page_size = 15
        self.exp_current_page = 1
        self.exp_total_pages = 1
        self.active_frame_name = "billing"

        self.nav_buttons: dict[str, ctk.CTkButton] = {}
        self.frames: dict[str, ctk.CTkFrame] = {}
        self.cards: list[ctk.CTkFrame] = []
        self.trees: list[ttk.Treeview] = []

        self._build_layout()
        self.apply_theme_styles()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.show_frame("billing")
        self.after(150, self._check_autosave_on_startup)

    def _check_autosave_on_startup(self):
        autosave = self.db.get_autosave_bill()
        if not autosave:
            return
        data = self.db.get_bill_with_items(autosave["id"])
        if not data or not data["items"]:
            self.db.clear_autosave_bills()
            return
        prompt = (
            f"An unsaved cart from {autosave['created_at']} "
            f"({len(data['items'])} item(s), ₹{int(autosave['grand_total']):,}) was found.\n"
            "Restore it into Customer Billing (POS)?"
        )
        if messagebox.askyesno("Restore Unsaved Cart", prompt):
            self.cart = data["items"]
            self.active_autosave_id = autosave["id"]
            self.cust_name.delete(0, "end")
            self.cust_name.insert(0, "" if data["customer_name"] == "Walk-in Customer" else data["customer_name"])
            self.cust_phone.delete(0, "end")
            self.cust_phone.insert(0, data.get("customer_phone") or "")
            self.render_cart()
        else:
            self.db.clear_autosave_bills()

    def _make_card(self, parent, **kwargs) -> ctk.CTkFrame:
        card = ctk.CTkFrame(
            parent,
            corner_radius=kwargs.pop("corner_radius", 10),
            border_width=kwargs.pop("border_width", 1),
            fg_color=self.t["card_bg"],
            border_color=self.t["card_border"],
            **kwargs,
        )
        self.cards.append(card)
        return card

    def apply_theme_styles(self):
        t = self.t
        self.configure(fg_color=t["app_bg"])
        self.sidebar.configure(fg_color=t["sidebar_bg"])
        self.brand_label.configure(text_color=t["sidebar_text"])
        self.theme_switch.configure(text_color=t["sidebar_muted"])

        for card in self.cards:
            try:
                card.configure(fg_color=t["card_bg"], border_color=t["card_border"])
            except Exception:
                pass

        self._restyle_kpi_tiles()

        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(
            "Retail.Treeview",
            background=t["tree_bg"],
            foreground=t["tree_fg"],
            fieldbackground=t["tree_bg"],
            bordercolor=t["card_border"],
            rowheight=30,
            font=("Segoe UI", 10),
        )
        style.configure(
            "Retail.Treeview.Heading",
            background=t["tree_header_bg"],
            foreground=t["tree_header_fg"],
            relief="flat",
            font=("Segoe UI", 10, "bold"),
        )
        style.map(
            "Retail.Treeview",
            background=[("selected", t["tree_select_bg"])],
            foreground=[("selected", t["tree_select_fg"])],
        )

        for tree in self.trees:
            tree.configure(style="Retail.Treeview")
            tree.tag_configure("low", background=t["tag_low"], foreground=t["tag_fg"])
            tree.tag_configure("expired", background=t["tag_expired"], foreground=t["tag_fg"])
            tree.tag_configure("near_expiry", background=t["tag_near_expiry"], foreground=t["tag_fg"])

        self._refresh_nav_colors()

    def _refresh_nav_colors(self):
        t = self.t
        for key, btn in self.nav_buttons.items():
            if key == self.active_frame_name:
                btn.configure(fg_color=t["nav_active"], text_color=t["nav_active_text"])
            else:
                btn.configure(
                    fg_color="transparent",
                    text_color=t["sidebar_text"],
                    hover_color=t["nav_hover"],
                )

    def _build_layout(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.sidebar = ctk.CTkFrame(self, width=230, corner_radius=0)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_propagate(False)

        self.brand_label = ctk.CTkLabel(
            self.sidebar, text="Hasvika M & F", font=ctk.CTkFont(size=18, weight="bold")
        )
        self.brand_label.pack(pady=(24, 24), padx=18, anchor="w")

        nav_items = [
            ("products", "Products & Stock"),
            ("add_product", "+ Add New Product"),
            ("billing", "Customer Billing (POS)"),
            ("history", "Bill History & Summary"),
            ("expenses", "Expenses Tracker"),
            ("backup", "DB Backup & Safety"),
        ]
        for key, label in nav_items:
            btn = ctk.CTkButton(
                self.sidebar,
                text=label,
                anchor="w",
                height=42,
                corner_radius=8,
                font=ctk.CTkFont(size=13, weight="bold"),
                command=lambda k=key: self.show_frame(k),
            )
            btn.pack(fill="x", padx=14, pady=4)
            self.nav_buttons[key] = btn

        self.theme_switch = ctk.CTkSwitch(
            self.sidebar,
            text="Theme: Light Mode",
            font=ctk.CTkFont(size=12),
            command=self.toggle_theme,
        )
        self.theme_switch.pack(side="bottom", pady=20, padx=16, anchor="w")

        self.container = ctk.CTkFrame(self, fg_color="transparent")
        self.container.grid(row=0, column=1, sticky="nsew", padx=20, pady=16)

        self.frames = {
            "products": self._build_products_frame(),
            "add_product": self._build_add_product_frame(),
            "edit_product": self._build_edit_product_frame(),
            "billing": self._build_billing_frame(),
            "history": self._build_history_frame(),
            "expenses": self._build_expenses_frame(),
            "backup": self._build_backup_frame(),
        }

    def toggle_theme(self):
        self.mode_name = "dark" if self.theme_switch.get() else "light"
        self.t = THEMES[self.mode_name]
        self.theme_switch.configure(
            text="Theme: Dark Mode" if self.mode_name == "dark" else "Theme: Light Mode"
        )
        ctk.set_appearance_mode(self.mode_name)
        self.apply_theme_styles()
        if self.active_frame_name == "history":
            self.refresh_history()

    def show_frame(self, name: str):
        self.active_frame_name = name
        for frame in self.frames.values():
            frame.pack_forget()
        self.frames[name].pack(fill="both", expand=True)
        self._refresh_nav_colors()

        if name == "products":
            self.refresh_products()
        elif name == "billing":
            self.refresh_billing_product_list()
        elif name == "history":
            self.refresh_history()
        elif name == "expenses":
            self.refresh_expenses()

    def open_calendar_for(self, entry: ctk.CTkEntry):
        DatePickerModal(self, self.t, entry)

    # --- Customer Billing (POS) ---
    def _build_billing_frame(self):
        t = self.t
        frame = ctk.CTkFrame(self.container, fg_color="transparent")

        header = ctk.CTkFrame(frame, fg_color="transparent")
        header.pack(fill="x", pady=(0, 12))
        ctk.CTkLabel(
            header, text="Customer Billing (POS)", font=ctk.CTkFont(size=24, weight="bold")
        ).pack(side="left")

        self.manual_mode_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            header,
            text="Manual Entry Mode",
            variable=self.manual_mode_var,
            command=self._toggle_manual_row,
            font=ctk.CTkFont(weight="bold"),
        ).pack(side="right")

        cust_card = self._make_card(frame)
        cust_card.pack(fill="x", pady=(0, 10))
        cust_grid = ctk.CTkFrame(cust_card, fg_color="transparent")
        cust_grid.pack(fill="x", padx=14, pady=10)
        cust_grid.grid_columnconfigure(0, weight=1)
        cust_grid.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(cust_grid, text="Customer Name", font=ctk.CTkFont(weight="bold")).grid(
            row=0, column=0, sticky="w", padx=(0, 10), pady=(0, 4)
        )
        ctk.CTkLabel(cust_grid, text="Phone (optional)", font=ctk.CTkFont(weight="bold")).grid(
            row=0, column=1, sticky="w", pady=(0, 4)
        )
        self.cust_name = ctk.CTkEntry(cust_grid, placeholder_text="Walk-in Customer", height=36)
        self.cust_name.grid(row=1, column=0, sticky="ew", padx=(0, 10))
        self.cust_phone = ctk.CTkEntry(cust_grid, placeholder_text="10-digit phone", height=36)
        self.cust_phone.grid(row=1, column=1, sticky="ew")

        cat_card = self._make_card(frame)
        cat_card.pack(fill="x", pady=(0, 10))
        cat_row = ctk.CTkFrame(cat_card, fg_color="transparent")
        cat_row.pack(fill="x", padx=14, pady=(10, 6))

        self.pos_search_entry = ctk.CTkEntry(
            cat_row,
            placeholder_text="Search catalog product (SKU, name, or batch no)... Enter to add",
            height=36,
        )
        self.pos_search_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))

        self.pos_qty_entry = ctk.CTkEntry(cat_row, width=65, height=36, placeholder_text="Qty")
        self.pos_qty_entry.insert(0, "1")
        self.pos_qty_entry.pack(side="left", padx=(0, 8))

        self.pos_discount_entry = ctk.CTkEntry(
            cat_row, width=75, height=36, placeholder_text="Disc %"
        )
        self.pos_discount_entry.insert(0, "0")
        self.pos_discount_entry.pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            cat_row,
            text="+ Add to Cart",
            width=120,
            height=36,
            fg_color=t["accent"],
            hover_color=t["accent_hover"],
            font=ctk.CTkFont(weight="bold"),
            command=self.add_selected_pos_product,
        ).pack(side="left")

        results_cols = ("sku", "batch", "name", "mrp", "price", "stock", "gst", "expiry")
        self.pos_results_tree = ttk.Treeview(
            cat_card, columns=results_cols, show="headings", height=3
        )
        self.trees.append(self.pos_results_tree)
        for col, title, w in [
            ("sku", "SKU", 85),
            ("batch", "Batch", 90),
            ("name", "Product Name", 240),
            ("mrp", "MRP", 75),
            ("price", "Rate", 75),
            ("stock", "Stock", 60),
            ("gst", "GST %", 60),
            ("expiry", "Expiry", 95),
        ]:
            self.pos_results_tree.heading(col, text=title)
            self.pos_results_tree.column(col, width=w, anchor="w" if col == "name" else "center")
        self.pos_results_tree.pack(fill="x", padx=14, pady=(0, 10))

        self.pos_search_entry.bind("<KeyRelease>", self.on_pos_search_key)
        self.pos_search_entry.bind("<Return>", self.on_pos_search_enter)
        self.pos_search_entry.bind("<Down>", self.focus_pos_results)
        self.pos_search_entry.bind("<Escape>", lambda e: self.clear_pos_search())
        self.pos_results_tree.bind("<Return>", lambda e: self.add_selected_pos_product())
        self.pos_results_tree.bind("<Double-1>", lambda e: self.add_selected_pos_product())

        self.manual_card = self._make_card(frame)
        self.manual_card.pack(fill="x", pady=(0, 10))
        m_row = ctk.CTkFrame(self.manual_card, fg_color="transparent")
        m_row.pack(fill="x", padx=14, pady=10)

        self.m_name = ctk.CTkEntry(m_row, placeholder_text="Item Name", height=34)
        self.m_name.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.m_amount = ctk.CTkEntry(m_row, placeholder_text="Amount (₹)", width=130, height=34)
        self.m_amount.pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            m_row,
            text="+ Add Manual",
            width=120,
            height=34,
            fg_color=t["accent"],
            hover_color=t["accent_hover"],
            font=ctk.CTkFont(weight="bold"),
            command=self.add_manual_item,
        ).pack(side="left")

        cart_card = self._make_card(frame)
        cart_card.pack(fill="both", expand=True, pady=(0, 10))
        cart_cols = ("name", "batch", "mrp", "qty", "discount", "gst", "total")
        self.cart_tree = ttk.Treeview(cart_card, columns=cart_cols, show="headings")
        self.trees.append(self.cart_tree)
        for col, title, w in [
            ("name", "Product Name", 280),
            ("batch", "Batch", 95),
            ("mrp", "MRP (₹)", 85),
            ("qty", "Qty", 60),
            ("discount", "Discount (%)", 95),
            ("gst", "GST %", 70),
            ("total", "Total (₹)", 100),
        ]:
            self.cart_tree.heading(col, text=title)
            self.cart_tree.column(col, width=w, anchor="w" if col == "name" else "center")
        self.cart_tree.pack(fill="both", expand=True, padx=10, pady=(10, 6))
        self.cart_tree.bind("<Double-1>", lambda e: self.edit_cart_item_discount())
        self.cart_tree.bind("<Return>", lambda e: self.edit_cart_item_qty())
        self.cart_tree.bind("<Delete>", lambda e: self.remove_cart_item())

        cart_actions = ctk.CTkFrame(cart_card, fg_color="transparent")
        cart_actions.pack(fill="x", padx=10, pady=(0, 8))
        ctk.CTkButton(
            cart_actions,
            text="- Qty",
            width=70,
            height=30,
            fg_color=t["slate"],
            hover_color=t["slate_hover"],
            command=lambda: self.adjust_cart_qty(-1),
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            cart_actions,
            text="+ Qty",
            width=70,
            height=30,
            fg_color=t["accent"],
            hover_color=t["accent_hover"],
            command=lambda: self.adjust_cart_qty(1),
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            cart_actions,
            text="Edit Qty...",
            width=90,
            height=30,
            fg_color=t["slate"],
            hover_color=t["slate_hover"],
            command=self.edit_cart_item_qty,
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            cart_actions,
            text="Edit Disc %...",
            width=105,
            height=30,
            fg_color=t["warning"],
            hover_color=t["warning_hover"],
            command=self.edit_cart_item_discount,
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            cart_actions,
            text="Remove Item",
            width=110,
            height=30,
            fg_color=t["danger"],
            hover_color=t["danger_hover"],
            command=self.remove_cart_item,
        ).pack(side="right")

        footer = ctk.CTkFrame(frame, fg_color="transparent")
        footer.pack(fill="x", pady=(2, 0))

        self.summary_label = ctk.CTkLabel(
            footer,
            text="Subtotal: ₹0.00  |  GST: ₹0.00  |  Grand Total (Rounded): ₹0",
            font=ctk.CTkFont(size=15, weight="bold"),
        )
        self.summary_label.pack(side="left")

        self.reprint_btn = ctk.CTkButton(
            footer,
            text="Print Last PDF",
            width=120,
            height=38,
            fg_color=t["slate"],
            hover_color=t["slate_hover"],
            state="disabled",
            font=ctk.CTkFont(weight="bold"),
            command=self.print_last_invoice,
        )
        self.reprint_btn.pack(side="right")

        ctk.CTkButton(
            footer,
            text="Save Bill & Export PDF",
            width=165,
            height=38,
            fg_color=t["success"],
            hover_color=t["success_hover"],
            font=ctk.CTkFont(weight="bold"),
            command=self.checkout_bill,
        ).pack(side="right", padx=(0, 8))

        ctk.CTkButton(
            footer,
            text="Resume Cart",
            width=115,
            height=38,
            fg_color=t["accent"],
            hover_color=t["accent_hover"],
            font=ctk.CTkFont(weight="bold"),
            command=self.open_resume_hold_modal,
        ).pack(side="right", padx=(0, 8))

        ctk.CTkButton(
            footer,
            text="Hold Cart",
            width=100,
            height=38,
            fg_color=t["warning"],
            hover_color=t["warning_hover"],
            font=ctk.CTkFont(weight="bold"),
            command=self.hold_current_bill,
        ).pack(side="right", padx=(0, 8))

        return frame

    def _toggle_manual_row(self):
        if self.manual_mode_var.get():
            self.manual_card.pack(fill="x", pady=(0, 10), before=self.cart_tree.master)
        else:
            self.manual_card.pack_forget()

    def refresh_billing_product_list(self):
        self.on_pos_search_change()
        self.pos_search_entry.focus_set()

    def clear_pos_search(self):
        if self._search_after_id:
            self.after_cancel(self._search_after_id)
            self._search_after_id = None
        self.pos_search_entry.delete(0, "end")
        self._populate_pos_results([])
        self.pos_search_entry.focus_set()

    def on_pos_search_key(self, event):
        if event.keysym in ("Return", "KP_Enter", "Down", "Up", "Escape"):
            return
        if self._search_after_id:
            self.after_cancel(self._search_after_id)
        self._search_after_id = self.after(120, self.on_pos_search_change)

    def on_pos_search_change(self):
        self._search_after_id = None
        term = self.pos_search_entry.get().strip()
        rows = self.db.get_products(search=term, limit=25, offset=0)
        self._populate_pos_results(rows)

    def _populate_pos_results(self, rows):
        self._pos_search_rows.clear()
        for iid in self.pos_results_tree.get_children():
            self.pos_results_tree.delete(iid)

        for r in rows:
            d = dict(r)
            iid = str(d["id"])
            self._pos_search_rows[iid] = d
            self.pos_results_tree.insert(
                "",
                "end",
                iid=iid,
                values=(
                    d.get("sku") or "-",
                    d.get("batch_no") or "-",
                    d["name"],
                    f"{float(d.get('mrp', 0.0)):.2f}",
                    f"{float(d['price']):.2f}",
                    d["stock"],
                    f"{float(d['gst_percent']):.1f}",
                    d.get("expiry_date") or "-",
                ),
            )

        children = self.pos_results_tree.get_children()
        if children:
            self.pos_results_tree.selection_set(children[0])
            self.pos_results_tree.focus(children[0])

    def focus_pos_results(self, event=None):
        children = self.pos_results_tree.get_children()
        if children:
            self.pos_results_tree.focus_set()
            self.pos_results_tree.selection_set(children[0])
            self.pos_results_tree.focus(children[0])
            return "break"

    def on_pos_search_enter(self, event=None):
        term = self.pos_search_entry.get().strip().lower()
        if term:
            for prod in self._pos_search_rows.values():
                sku = (prod.get("sku") or "").lower()
                batch = (prod.get("batch_no") or "").lower()
                if term in (sku, batch):
                    self._add_product_to_cart(prod)
                    return "break"
        self.add_selected_pos_product()
        return "break"

    def add_selected_pos_product(self):
        sel = self.pos_results_tree.selection()
        if not sel:
            return
        prod = self._pos_search_rows.get(sel[0])
        if prod:
            self._add_product_to_cart(prod)

    def _add_product_to_cart(self, prod: dict):
        try:
            qty_to_add = max(1, int(self.pos_qty_entry.get().strip() or "1"))
        except ValueError:
            qty_to_add = 1

        try:
            disc_pct = float(self.pos_discount_entry.get().strip() or "0")
            disc_pct = max(0.0, min(100.0, disc_pct))
        except ValueError:
            disc_pct = 0.0

        if int(prod["stock"]) <= 0:
            messagebox.showwarning("Out of Stock", f"{prod['name']} has 0 stock.")
            return

        mrp = float(prod.get("mrp", 0.0)) or float(prod["price"])
        if disc_pct > 0:
            sell_rate = round(mrp * (1.0 - disc_pct / 100.0), 2)
        else:
            sell_rate = float(prod["price"])
            disc_pct = round(((mrp - sell_rate) / mrp * 100.0), 1) if (mrp > 0 and sell_rate <= mrp) else 0.0

        for item in self.cart:
            if item["id"] == prod["id"] and item.get("batch_no") == prod.get("batch_no"):
                item["qty"] = min(int(prod["stock"]), item["qty"] + qty_to_add)
                break
        else:
            self.cart.append(
                {
                    "id": prod["id"],
                    "name": prod["name"],
                    "batch_no": prod.get("batch_no"),
                    "pr_rate": float(prod.get("pr_rate", 0.0)),
                    "mrp": mrp,
                    "price": sell_rate,
                    "discount_percent": disc_pct,
                    "gst_percent": float(prod["gst_percent"]),
                    "qty": min(int(prod["stock"]), qty_to_add),
                }
            )

        self.render_cart()
        self.pos_search_entry.delete(0, "end")
        self.pos_qty_entry.delete(0, "end")
        self.pos_qty_entry.insert(0, "1")
        self.pos_discount_entry.delete(0, "end")
        self.pos_discount_entry.insert(0, "0")
        self.on_pos_search_change()
        self.pos_search_entry.focus_set()

    def add_manual_item(self):
        name = self.m_name.get().strip()
        if not name:
            messagebox.showwarning("Missing Name", "Enter an item name.")
            return
        try:
            amount = float(self.m_amount.get().strip())
            if amount <= 0:
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid Input", "Enter a valid positive amount.")
            return

        self.cart.append(
            {
                "id": None,
                "name": f"{name} (Manual)",
                "batch_no": None,
                "pr_rate": 0.0,
                "mrp": amount,
                "price": amount,
                "discount_percent": 0.0,
                "gst_percent": 0.0,
                "qty": 1,
            }
        )
        self.render_cart()
        self.m_name.delete(0, "end")
        self.m_amount.delete(0, "end")

    def _get_selected_cart_index(self) -> int | None:
        sel = self.cart_tree.selection()
        if not sel:
            messagebox.showinfo("Select Item", "Select a row in the cart first.")
            return None
        return int(sel[0])

    def _get_max_stock_for_item(self, item: dict) -> int | None:
        if item.get("id") is None:
            return None
        row = self.db.conn.execute(
            "SELECT stock FROM products WHERE id = ?", (item["id"],)
        ).fetchone()
        return int(row["stock"]) if row else None

    def adjust_cart_qty(self, delta: int):
        idx = self._get_selected_cart_index()
        if idx is None:
            return
        item = self.cart[idx]
        new_qty = item["qty"] + delta
        if new_qty <= 0:
            self.cart.pop(idx)
        else:
            max_stock = self._get_max_stock_for_item(item)
            if max_stock is not None and new_qty > max_stock:
                messagebox.showwarning("Stock Limit", f"Only {max_stock} in stock for {item['name']}.")
                new_qty = max_stock
            item["qty"] = new_qty
        self.render_cart()
        if idx < len(self.cart):
            self.cart_tree.selection_set(str(idx))
            self.cart_tree.focus(str(idx))

    def edit_cart_item_qty(self):
        idx = self._get_selected_cart_index()
        if idx is None:
            return
        item = self.cart[idx]
        new_qty = simpledialog.askinteger(
            "Update Quantity",
            f"Enter quantity for {item['name']} (0 to remove):",
            initialvalue=item["qty"],
            minvalue=0,
            parent=self,
        )
        if new_qty is None:
            return
        if new_qty == 0:
            self.cart.pop(idx)
        else:
            max_stock = self._get_max_stock_for_item(item)
            if max_stock is not None and new_qty > max_stock:
                messagebox.showwarning("Stock Limit", f"Only {max_stock} in stock for {item['name']}.")
                new_qty = max_stock
            item["qty"] = new_qty
        self.render_cart()
        if idx < len(self.cart):
            self.cart_tree.selection_set(str(idx))
            self.cart_tree.focus(str(idx))

    def edit_cart_item_discount(self):
        idx = self._get_selected_cart_index()
        if idx is None:
            return
        item = self.cart[idx]
        mrp = float(item.get("mrp", 0.0))
        if mrp <= 0:
            mrp = float(item.get("price", 0.0))
            item["mrp"] = mrp
        current_disc = float(item.get("discount_percent", 0.0))
        new_disc = simpledialog.askfloat(
            "Update Discount (%)",
            f"Enter discount % for {item['name']} (MRP ₹{mrp:.2f}):",
            initialvalue=current_disc,
            minvalue=0.0,
            maxvalue=100.0,
            parent=self,
        )
        if new_disc is None:
            return
        item["discount_percent"] = round(float(new_disc), 2)
        item["price"] = round(mrp * (1.0 - item["discount_percent"] / 100.0), 2)
        self.render_cart()
        if idx < len(self.cart):
            self.cart_tree.selection_set(str(idx))
            self.cart_tree.focus(str(idx))

    def remove_cart_item(self):
        idx = self._get_selected_cart_index()
        if idx is None:
            return
        self.cart.pop(idx)
        self.render_cart()

    def render_cart(self):
        for iid in self.cart_tree.get_children():
            self.cart_tree.delete(iid)

        subtotal = 0.0
        gst_total = 0.0
        for idx, item in enumerate(self.cart):
            base = item["qty"] * item["price"]
            gst_amt = base * (item["gst_percent"] / 100.0)
            line_total = base + gst_amt
            subtotal += base
            gst_total += gst_amt
            mrp = float(item.get("mrp", 0.0))
            if "discount_percent" in item:
                disc = float(item["discount_percent"])
            else:
                disc = round(((mrp - float(item["price"])) / mrp * 100.0), 1) if (mrp > 0 and float(item["price"]) <= mrp) else 0.0
            self.cart_tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(
                    item["name"],
                    item.get("batch_no") or "-",
                    f"{mrp:.2f}",
                    item["qty"],
                    f"{disc:.1f}%",
                    f"{item['gst_percent']:.1f}%",
                    f"{line_total:.2f}",
                ),
            )
        grand_total = round_half_up(subtotal + gst_total)
        self.summary_label.configure(
            text=f"Subtotal: ₹{subtotal:,.2f}  |  GST: ₹{gst_total:,.2f}  |  Grand Total (Rounded): ₹{grand_total:,}"
        )

    def hold_current_bill(self):
        if not self.cart:
            messagebox.showinfo("Empty Cart", "Add items before holding a cart.")
            return
        cust_name = self.cust_name.get().strip() or "Walk-in Customer"
        cust_phone = self.cust_phone.get().strip() or None
        self.active_hold_bill_id = self.db.save_held_bill(
            cust_name, cust_phone, self.cart, bill_id=self.active_hold_bill_id, status="HOLD"
        )
        if self.active_autosave_id:
            self.db.delete_bill(self.active_autosave_id)
            self.active_autosave_id = None
        self.cart.clear()
        self.active_hold_bill_id = None
        self.cust_name.delete(0, "end")
        self.cust_phone.delete(0, "end")
        self.render_cart()
        messagebox.showinfo("Held", "Cart saved as a held draft.")

    def open_resume_hold_modal(self):
        ResumeHoldModal(self, self.db, self.t, self._on_load_held_cart)

    def _on_load_held_cart(self, hold_id: int, data: dict):
        self.active_hold_bill_id = hold_id
        self.cart = data["items"]
        self.cust_name.delete(0, "end")
        self.cust_name.insert(0, data["customer_name"])
        self.cust_phone.delete(0, "end")
        self.cust_phone.insert(0, data.get("customer_phone") or "")
        self.render_cart()

    def checkout_bill(self):
        if not self.cart:
            messagebox.showinfo("Empty Cart", "Add items to the cart first.")
            return
        cust_name = self.cust_name.get().strip() or "Walk-in Customer"
        cust_phone = self.cust_phone.get().strip() or None
        bill_data = self.db.create_bill(cust_name, cust_phone, self.cart)
        if self.active_hold_bill_id:
            self.db.delete_bill(self.active_hold_bill_id)
            self.active_hold_bill_id = None
        if self.active_autosave_id:
            self.db.delete_bill(self.active_autosave_id)
            self.active_autosave_id = None
        self.db.clear_autosave_bills()

        pdf_path = generate_invoice_pdf(bill_data)
        self.last_pdf_path = pdf_path
        self.reprint_btn.configure(state="normal")
        self.cart.clear()
        self.cust_name.delete(0, "end")
        self.cust_phone.delete(0, "end")
        self.render_cart()
        self.refresh_billing_product_list()
        messagebox.showinfo("Invoice Created", f"Saved {pdf_path.name}")

    def print_last_invoice(self):
        if not self.last_pdf_path or not self.last_pdf_path.exists():
            return
        try:
            print_pdf(self.last_pdf_path)
        except FileNotFoundError as exc:
            messagebox.showerror("Missing PDF", str(exc))
        except Exception as exc:
            messagebox.showerror("Print Error", f"Could not print {self.last_pdf_path.name}:\n{exc}")

    # --- Products & Stock ---
    def _build_products_frame(self):
        t = self.t
        frame = ctk.CTkFrame(self.container, fg_color="transparent")

        header = ctk.CTkFrame(frame, fg_color="transparent")
        header.pack(fill="x", pady=(0, 12))
        ctk.CTkLabel(
            header, text="Products & Stock Management", font=ctk.CTkFont(size=22, weight="bold")
        ).pack(side="left")

        ctk.CTkButton(
            header,
            text="+ Add New Product",
            width=165,
            height=34,
            fg_color=t["success"],
            hover_color=t["success_hover"],
            font=ctk.CTkFont(weight="bold"),
            command=lambda: self.show_frame("add_product"),
        ).pack(side="right", padx=(10, 0))

        self.prod_search = ctk.CTkEntry(
            header, placeholder_text="Search name, SKU, or batch...", width=240, height=34
        )
        self.prod_search.pack(side="right")
        self.prod_search.bind("<KeyRelease>", lambda e: self.on_search_change())

        table_card = self._make_card(frame)
        table_card.pack(fill="both", expand=True)

        cols = ("id", "sku", "batch_no", "name", "pr_rate", "mrp", "price", "stock", "gst", "expiry")
        self.prod_tree = ttk.Treeview(table_card, columns=cols, show="headings")
        self.trees.append(self.prod_tree)
        for col, title, w in [
            ("id", "ID", 45),
            ("sku", "SKU", 85),
            ("batch_no", "Batch No", 95),
            ("name", "Product Name", 205),
            ("pr_rate", "PR Rate", 85),
            ("mrp", "MRP", 80),
            ("price", "Sell Rate", 85),
            ("stock", "Stock", 65),
            ("gst", "GST %", 65),
            ("expiry", "Expiry Date", 110),
        ]:
            self.prod_tree.heading(col, text=title)
            self.prod_tree.column(col, width=w, anchor="w" if col == "name" else "center")
        self.prod_tree.pack(fill="both", expand=True, padx=6, pady=6)
        self.prod_tree.bind("<Double-1>", lambda e: self.open_edit_product_page())

        actions = ctk.CTkFrame(frame, fg_color="transparent")
        actions.pack(fill="x", pady=(10, 0))
        ctk.CTkLabel(
            actions, text="Red = Expired / Low Stock (<=5) • Amber = Expiring <=30d", text_color=t["muted"]
        ).pack(side="left")

        ctk.CTkButton(
            actions, text="Delete Selected", width=120, fg_color=t["danger"], hover_color=t["danger_hover"], command=self.delete_selected_product
        ).pack(side="right", padx=(6, 0))
        ctk.CTkButton(
            actions, text="Edit Selected", width=110, fg_color=t["accent"], hover_color=t["accent_hover"], command=self.open_edit_product_page
        ).pack(side="right", padx=(6, 0))
        self.next_page_btn = ctk.CTkButton(actions, text="Next >", width=75, command=self.next_page)
        self.next_page_btn.pack(side="right", padx=(14, 4))
        self.page_label = ctk.CTkLabel(actions, text="Page 1 of 1", font=ctk.CTkFont(weight="bold"))
        self.page_label.pack(side="right", padx=6)
        self.prev_page_btn = ctk.CTkButton(actions, text="< Prev", width=75, command=self.prev_page)
        self.prev_page_btn.pack(side="right")
        return frame

    # --- Dedicated Add New Product Page (with Calendar Picker) ---
    def _build_add_product_frame(self):
        t = self.t
        frame = ctk.CTkFrame(self.container, fg_color="transparent")
        ctk.CTkLabel(
            frame, text="Add New Product", font=ctk.CTkFont(size=22, weight="bold")
        ).pack(anchor="w", pady=(0, 12))

        card = self._make_card(frame)
        card.pack(fill="x", padx=4, pady=6, ipadx=12, ipady=16)
        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(fill="x", padx=16, pady=8)
        grid.grid_columnconfigure(0, weight=1)
        grid.grid_columnconfigure(1, weight=1)

        def field(row, col, label, placeholder=""):
            ctk.CTkLabel(grid, text=label, font=ctk.CTkFont(weight="bold")).grid(
                row=row * 2, column=col, sticky="w", padx=8, pady=(8, 2)
            )
            entry = ctk.CTkEntry(grid, height=36, placeholder_text=placeholder)
            entry.grid(row=row * 2 + 1, column=col, sticky="ew", padx=8, pady=(0, 6))
            return entry

        self.ap_sku = field(0, 0, "SKU", "e.g. MED-101")
        self.ap_batch = field(0, 1, "Batch No", "e.g. B2612A")
        self.ap_name = field(1, 0, "Product Name", "Required")
        self.ap_pr_rate = field(1, 1, "PR Rate (Internal)", "0.00")
        self.ap_mrp = field(2, 0, "MRP (₹)", "0.00")
        self.ap_price = field(2, 1, "Sell Rate (₹)", "0.00")
        self.ap_stock = field(3, 0, "Opening Stock", "0")
        self.ap_gst = field(3, 1, "GST %", "12.0")

        ctk.CTkLabel(grid, text="Expiry Date (YYYY-MM-DD)", font=ctk.CTkFont(weight="bold")).grid(
            row=8, column=0, columnspan=2, sticky="w", padx=8, pady=(8, 2)
        )
        exp_row = ctk.CTkFrame(grid, fg_color="transparent")
        exp_row.grid(row=9, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 6))
        self.ap_expiry = ctk.CTkEntry(exp_row, height=36, placeholder_text="YYYY-MM-DD")
        self.ap_expiry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(
            exp_row,
            text="Calendar",
            width=110,
            height=36,
            fg_color=t["accent"],
            hover_color=t["accent_hover"],
            command=lambda: self.open_calendar_for(self.ap_expiry),
        ).pack(side="left")

        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.pack(fill="x", padx=24, pady=(14, 4))
        ctk.CTkButton(
            btns,
            text="Save Product",
            width=140,
            height=38,
            fg_color=t["success"],
            hover_color=t["success_hover"],
            font=ctk.CTkFont(weight="bold"),
            command=self.save_new_product_from_page,
        ).pack(side="left", padx=(0, 10))
        ctk.CTkButton(
            btns,
            text="Clear",
            width=90,
            height=38,
            fg_color=t["slate"],
            hover_color=t["slate_hover"],
            command=self.clear_add_product_form,
        ).pack(side="left", padx=(0, 10))
        ctk.CTkButton(
            btns,
            text="Back to Stock",
            width=120,
            height=38,
            fg_color=t["muted"],
            command=lambda: self.show_frame("products"),
        ).pack(side="left")
        return frame

    def clear_add_product_form(self):
        for e in (
            self.ap_sku, self.ap_batch, self.ap_name, self.ap_pr_rate,
            self.ap_mrp, self.ap_price, self.ap_stock, self.ap_gst, self.ap_expiry,
        ):
            e.delete(0, "end")

    def save_new_product_from_page(self):
        parsed = self._parse_product_entries(
            self.ap_sku, self.ap_batch, self.ap_name, self.ap_pr_rate,
            self.ap_mrp, self.ap_price, self.ap_stock, self.ap_gst, self.ap_expiry,
        )
        if not parsed:
            return
        try:
            self.db.upsert_product(*parsed, product_id=None)
            self.clear_add_product_form()
            messagebox.showinfo("Saved", "Product added to stock.")
            self.show_frame("products")
        except sqlite3.IntegrityError:
            messagebox.showerror("Duplicate SKU", "A product with this SKU already exists.")

    def on_search_change(self):
        self.current_page = 1
        self.refresh_products()

    def prev_page(self):
        if self.current_page > 1:
            self.current_page -= 1
            self.refresh_products()

    def next_page(self):
        if self.current_page < self.total_pages:
            self.current_page += 1
            self.refresh_products()

    def refresh_products(self):
        for row in self.prod_tree.get_children():
            self.prod_tree.delete(row)

        search = self.prod_search.get().strip()
        total_items = self.db.count_products(search)
        self.total_pages = max(1, (total_items + self.page_size - 1) // self.page_size)
        if self.current_page > self.total_pages:
            self.current_page = self.total_pages

        offset = (self.current_page - 1) * self.page_size
        today = date.today()
        for r in self.db.get_products(search, limit=self.page_size, offset=offset):
            exp_str = r["expiry_date"] or ""
            tag = ""
            if exp_str:
                try:
                    days_left = (date.fromisoformat(exp_str) - today).days
                    if days_left < 0:
                        tag = "expired"
                    elif days_left <= 30:
                        tag = "near_expiry"
                except ValueError:
                    pass
            if r["stock"] <= 5 and tag != "expired":
                tag = "low"

            self.prod_tree.insert(
                "",
                "end",
                values=(
                    r["id"],
                    r["sku"] or "-",
                    r["batch_no"] or "-",
                    r["name"],
                    f"{r['pr_rate']:.2f}",
                    f"{r['mrp']:.2f}",
                    f"{r['price']:.2f}",
                    r["stock"],
                    f"{r['gst_percent']:.1f}",
                    exp_str or "-",
                ),
                tags=(tag,) if tag else (),
            )

        self.page_label.configure(
            text=f"Page {self.current_page} of {self.total_pages} ({total_items} items)"
        )
        self.prev_page_btn.configure(state="normal" if self.current_page > 1 else "disabled")
        self.next_page_btn.configure(
            state="normal" if self.current_page < self.total_pages else "disabled"
        )

    def delete_selected_product(self):
        sel = self.prod_tree.selection()
        if not sel:
            messagebox.showinfo("Select Row", "Please select a product to delete.")
            return
        prod_id = int(self.prod_tree.item(sel[0], "values")[0])
        if messagebox.askyesno("Confirm", "Delete selected product?"):
            self.db.delete_product(prod_id)
            self.refresh_products()

    # --- Edit Product Page (with Calendar Picker) ---
    def _build_edit_product_frame(self):
        t = self.t
        frame = ctk.CTkFrame(self.container, fg_color="transparent")
        ctk.CTkLabel(
            frame, text="Edit Existing Product", font=ctk.CTkFont(size=22, weight="bold")
        ).pack(anchor="w", pady=(0, 12))

        card = self._make_card(frame)
        card.pack(fill="x", padx=4, pady=6, ipadx=12, ipady=14)
        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(fill="x", padx=16, pady=8)
        grid.grid_columnconfigure(0, weight=1)
        grid.grid_columnconfigure(1, weight=1)

        def field(row, col, label):
            ctk.CTkLabel(grid, text=label, font=ctk.CTkFont(weight="bold")).grid(
                row=row * 2, column=col, sticky="w", padx=8, pady=(8, 2)
            )
            entry = ctk.CTkEntry(grid, height=36)
            entry.grid(row=row * 2 + 1, column=col, sticky="ew", padx=8, pady=(0, 6))
            return entry

        self.ep_sku = field(0, 0, "SKU")
        self.ep_batch_no = field(0, 1, "Batch No")
        self.ep_name = field(1, 0, "Product Name")
        self.ep_pr_rate = field(1, 1, "PR Rate")
        self.ep_mrp = field(2, 0, "MRP")
        self.ep_price = field(2, 1, "Sell Rate")
        self.ep_stock = field(3, 0, "Stock")
        self.ep_gst = field(3, 1, "GST %")

        ctk.CTkLabel(grid, text="Expiry Date (YYYY-MM-DD)", font=ctk.CTkFont(weight="bold")).grid(
            row=8, column=0, columnspan=2, sticky="w", padx=8, pady=(8, 2)
        )
        exp_row = ctk.CTkFrame(grid, fg_color="transparent")
        exp_row.grid(row=9, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 6))
        self.ep_expiry = ctk.CTkEntry(exp_row, height=36)
        self.ep_expiry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(
            exp_row,
            text="Calendar",
            width=110,
            height=36,
            fg_color=t["accent"],
            hover_color=t["accent_hover"],
            command=lambda: self.open_calendar_for(self.ep_expiry),
        ).pack(side="left")

        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.pack(fill="x", padx=24, pady=(12, 4))
        ctk.CTkButton(
            btns, text="Save Changes", fg_color=t["success"], hover_color=t["success_hover"], command=self.update_existing_product
        ).pack(side="left", padx=(0, 10))
        ctk.CTkButton(
            btns, text="Cancel", fg_color=t["slate"], hover_color=t["slate_hover"], command=lambda: self.show_frame("products")
        ).pack(side="left")
        return frame

    def open_edit_product_page(self):
        sel = self.prod_tree.selection()
        if not sel:
            messagebox.showinfo("Select Row", "Please select a product to edit.")
            return
        vals = self.prod_tree.item(sel[0], "values")
        self.editing_product_id = int(vals[0])

        self.ep_sku.delete(0, "end"); self.ep_sku.insert(0, "" if vals[1] in ("None", "-") else vals[1])
        self.ep_batch_no.delete(0, "end"); self.ep_batch_no.insert(0, "" if vals[2] in ("None", "-") else vals[2])
        self.ep_name.delete(0, "end"); self.ep_name.insert(0, vals[3])
        self.ep_pr_rate.delete(0, "end"); self.ep_pr_rate.insert(0, vals[4])
        self.ep_mrp.delete(0, "end"); self.ep_mrp.insert(0, vals[5])
        self.ep_price.delete(0, "end"); self.ep_price.insert(0, vals[6])
        self.ep_stock.delete(0, "end"); self.ep_stock.insert(0, vals[7])
        self.ep_gst.delete(0, "end"); self.ep_gst.insert(0, vals[8])
        self.ep_expiry.delete(0, "end"); self.ep_expiry.insert(0, "" if vals[9] == "-" else vals[9])
        self.show_frame("edit_product")

    def update_existing_product(self):
        if not self.editing_product_id:
            self.show_frame("products")
            return
        parsed = self._parse_product_entries(
            self.ep_sku, self.ep_batch_no, self.ep_name, self.ep_pr_rate, self.ep_mrp, self.ep_price, self.ep_stock, self.ep_gst, self.ep_expiry
        )
        if not parsed:
            return
        try:
            self.db.upsert_product(*parsed, product_id=self.editing_product_id)
            self.editing_product_id = None
            self.show_frame("products")
        except sqlite3.IntegrityError:
            messagebox.showerror("Duplicate SKU", "A product with this SKU already exists.")

    def _parse_product_entries(self, sku_e, batch_e, name_e, pr_e, mrp_e, price_e, stock_e, gst_e, exp_e):
        sku = sku_e.get().strip() or None
        batch_no = batch_e.get().strip() or None
        name = name_e.get().strip()
        exp_raw = exp_e.get().strip()
        expiry_date = None
        if not name:
            messagebox.showwarning("Missing Name", "Product name is required.")
            return None
        if exp_raw:
            try:
                expiry_date = date.fromisoformat(exp_raw).isoformat()
            except ValueError:
                messagebox.showerror("Invalid Date", "Expiry date must be YYYY-MM-DD.")
                return None
        try:
            pr_rate = float(pr_e.get().strip() or 0.0)
            mrp = float(mrp_e.get().strip() or 0.0)
            price = float(price_e.get().strip())
            stock = int(stock_e.get().strip() or 0)
            gst_percent = float(gst_e.get().strip() or 0.0)
        except ValueError:
            messagebox.showerror("Invalid Input", "Check numeric fields (PR Rate, MRP, Rate, Stock, GST).")
            return None
        return (sku, batch_no, name, pr_rate, mrp, price, stock, gst_percent, expiry_date)

    # --- Bill History & Summary ---
    def _make_kpi_tile(self, parent, title: str, accent_color: str):
        tile = ctk.CTkFrame(
            parent,
            corner_radius=8,
            border_width=1,
            fg_color=self.t["panel_bg"],
            border_color=self.t["card_border"],
        )
        stripe = ctk.CTkFrame(tile, width=5, corner_radius=4, fg_color=accent_color)
        stripe.pack(side="left", fill="y", padx=(6, 10), pady=8)

        body = ctk.CTkFrame(tile, fg_color="transparent")
        body.pack(side="left", fill="both", expand=True, pady=8, padx=(0, 8))

        lbl_title = ctk.CTkLabel(
            body,
            text=title,
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=self.t["muted"],
        )
        lbl_title.pack(anchor="w")

        lbl_val = ctk.CTkLabel(
            body,
            text="₹0",
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color=accent_color,
        )
        lbl_val.pack(anchor="w")

        lbl_sub = ctk.CTkLabel(
            body,
            text="",
            font=ctk.CTkFont(size=11),
            text_color=self.t["muted"],
        )
        lbl_sub.pack(anchor="w")

        return {
            "frame": tile,
            "stripe": stripe,
            "title": lbl_title,
            "value": lbl_val,
            "sub": lbl_sub,
        }

    def _build_history_frame(self):
        t = self.t
        frame = ctk.CTkFrame(self.container, fg_color="transparent")

        top = ctk.CTkFrame(frame, fg_color="transparent")
        top.pack(fill="x", pady=(0, 12))
        ctk.CTkLabel(
            top, text="Bill History & Sales Summary", font=ctk.CTkFont(size=22, weight="bold")
        ).pack(side="left")

        self.hist_search = ctk.CTkEntry(
            top, placeholder_text="Search invoice, customer, phone...", width=260, height=34
        )
        self.hist_search.pack(side="right")
        self.hist_search.bind("<KeyRelease>", lambda e: self.on_hist_search_change())

        kpi_card = self._make_card(frame)
        kpi_card.pack(fill="x", pady=(0, 10))
        kpi_grid = ctk.CTkFrame(kpi_card, fg_color="transparent")
        kpi_grid.pack(fill="x", padx=10, pady=10)
        for col in range(6):
            kpi_grid.grid_columnconfigure(col, weight=1, uniform="kpi")

        self.kpi_tiles = {
            "today_sales": self._make_kpi_tile(kpi_grid, "TODAY SALES", t["kpi_sales"]),
            "today_profit": self._make_kpi_tile(kpi_grid, "TODAY PROFIT", t["kpi_profit"]),
            "month_sales": self._make_kpi_tile(kpi_grid, "MONTH SALES", t["kpi_sales"]),
            "month_profit": self._make_kpi_tile(kpi_grid, "MONTH PROFIT", t["kpi_profit"]),
            "expenses": self._make_kpi_tile(kpi_grid, "MONTH EXPENSES", t["kpi_expense"]),
            "net_profit": self._make_kpi_tile(kpi_grid, "NET PROFIT", t["kpi_net_pos"]),
        }
        for idx, key in enumerate(
            ("today_sales", "today_profit", "month_sales", "month_profit", "expenses", "net_profit")
        ):
            self.kpi_tiles[key]["frame"].grid(row=0, column=idx, sticky="nsew", padx=4)

        table_card = self._make_card(frame)
        table_card.pack(fill="both", expand=True)

        cols = ("id", "bill_no", "customer", "phone", "subtotal", "gst", "total", "profit", "date")
        self.hist_tree = ttk.Treeview(table_card, columns=cols, show="headings")
        self.trees.append(self.hist_tree)
        for col, title, w in [
            ("id", "ID", 45),
            ("bill_no", "Invoice No", 150),
            ("customer", "Customer", 180),
            ("phone", "Phone", 120),
            ("subtotal", "Subtotal", 95),
            ("gst", "GST", 80),
            ("total", "Grand Total", 100),
            ("profit", "Profit (₹)", 100),
            ("date", "Date & Time", 160),
        ]:
            self.hist_tree.heading(col, text=title)
            self.hist_tree.column(col, width=w, anchor="center")
        self.hist_tree.pack(fill="both", expand=True, padx=6, pady=6)

        bottom = ctk.CTkFrame(frame, fg_color="transparent")
        bottom.pack(fill="x", pady=(10, 0))
        ctk.CTkButton(
            bottom, text="Export Bills CSV", width=150, fg_color=t["accent"], hover_color=t["accent_hover"], command=self.export_bills_csv
        ).pack(side="left")
        ctk.CTkButton(
            bottom, text="Reprint Selected PDF", width=170, command=self.reprint_selected_bill
        ).pack(side="right")

        self.hist_next_btn = ctk.CTkButton(
            bottom, text="Next >", width=75, command=self.hist_next_page
        )
        self.hist_next_btn.pack(side="right", padx=(14, 4))
        self.hist_page_label = ctk.CTkLabel(
            bottom, text="Page 1 of 1", font=ctk.CTkFont(weight="bold")
        )
        self.hist_page_label.pack(side="right", padx=6)
        self.hist_prev_btn = ctk.CTkButton(
            bottom, text="< Prev", width=75, command=self.hist_prev_page
        )
        self.hist_prev_btn.pack(side="right", padx=(0, 8))
        return frame

    def on_hist_search_change(self):
        self.hist_current_page = 1
        self.refresh_history()

    def hist_prev_page(self):
        if self.hist_current_page > 1:
            self.hist_current_page -= 1
            self.refresh_history()

    def hist_next_page(self):
        if self.hist_current_page < self.hist_total_pages:
            self.hist_current_page += 1
            self.refresh_history()

    def _restyle_kpi_tiles(self):
        if not hasattr(self, "kpi_tiles"):
            return
        t = self.t
        color_map = {
            "today_sales": t["kpi_sales"],
            "today_profit": t["kpi_profit"],
            "month_sales": t["kpi_sales"],
            "month_profit": t["kpi_profit"],
            "expenses": t["kpi_expense"],
        }
        for key, tile in self.kpi_tiles.items():
            tile["frame"].configure(fg_color=t["panel_bg"], border_color=t["card_border"])
            tile["title"].configure(text_color=t["muted"])
            tile["sub"].configure(text_color=t["muted"])
            if key in color_map:
                c = color_map[key]
                tile["stripe"].configure(fg_color=c)
                tile["value"].configure(text_color=c)

    def refresh_history(self):
        t = self.t
        summary = self.db.get_sales_and_expense_summary()
        self._restyle_kpi_tiles()

        net_profit = summary["net_profit"]
        net_color = t["kpi_net_pos"] if net_profit >= 0 else t["kpi_net_neg"]

        self.kpi_tiles["today_sales"]["value"].configure(text=f"₹{summary['today_sales']:,}")
        self.kpi_tiles["today_sales"]["sub"].configure(text="Gross billed today")

        self.kpi_tiles["today_profit"]["value"].configure(text=f"₹{summary['today_profit']:,}")
        self.kpi_tiles["today_profit"]["sub"].configure(text="Sell − PR margin")

        self.kpi_tiles["month_sales"]["value"].configure(text=f"₹{summary['month_sales']:,}")
        self.kpi_tiles["month_sales"]["sub"].configure(text=f"Net: ₹{summary['net_month']:,}")

        self.kpi_tiles["month_profit"]["value"].configure(text=f"₹{summary['month_profit']:,}")
        self.kpi_tiles["month_profit"]["sub"].configure(text="Before expenses")

        self.kpi_tiles["expenses"]["value"].configure(text=f"₹{summary['month_expenses']:,}")
        self.kpi_tiles["expenses"]["sub"].configure(text="Logged this month")

        self.kpi_tiles["net_profit"]["stripe"].configure(fg_color=net_color)
        self.kpi_tiles["net_profit"]["value"].configure(text=f"₹{net_profit:,}", text_color=net_color)
        self.kpi_tiles["net_profit"]["sub"].configure(text="Month profit − expenses")

        search = self.hist_search.get().strip()
        total_bills = self.db.count_bills(search)
        self.hist_total_pages = max(
            1, (total_bills + self.hist_page_size - 1) // self.hist_page_size
        )
        if self.hist_current_page > self.hist_total_pages:
            self.hist_current_page = self.hist_total_pages

        offset = (self.hist_current_page - 1) * self.hist_page_size

        for iid in self.hist_tree.get_children():
            self.hist_tree.delete(iid)
        for b in self.db.get_bills(search, limit=self.hist_page_size, offset=offset):
            self.hist_tree.insert(
                "",
                "end",
                values=(
                    b["id"],
                    b["bill_no"],
                    b["customer_name"],
                    b["customer_phone"] or "-",
                    f"{b['subtotal']:.2f}",
                    f"{b['gst_total']:.2f}",
                    f"{b['grand_total']:,}",
                    f"{float(b['profit']):.2f}",
                    b["created_at"],
                ),
            )

        self.hist_page_label.configure(
            text=f"Page {self.hist_current_page} of {self.hist_total_pages} ({total_bills} bills)"
        )
        self.hist_prev_btn.configure(
            state="normal" if self.hist_current_page > 1 else "disabled"
        )
        self.hist_next_btn.configure(
            state="normal" if self.hist_current_page < self.hist_total_pages else "disabled"
        )

    def reprint_selected_bill(self):
        sel = self.hist_tree.selection()
        if not sel:
            return
        bill_id = int(self.hist_tree.item(sel[0], "values")[0])
        data = self.db.get_bill_with_items(bill_id)
        if not data:
            return
        pdf_path = generate_invoice_pdf(data)
        self.last_pdf_path = pdf_path
        self.reprint_btn.configure(state="normal")
        try:
            print_pdf(pdf_path)
        except FileNotFoundError as exc:
            messagebox.showerror("Missing PDF", str(exc))
        except Exception as exc:
            messagebox.showerror("Print Error", f"Could not print {pdf_path.name}:\n{exc}")

    def export_bills_csv(self):
        out = EXPORT_DIR / f"bills_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        rows = self.db.get_bills(self.hist_search.get().strip())
        with out.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(
                ["bill_no", "customer_name", "customer_phone", "subtotal", "gst_total", "grand_total", "profit", "created_at"]
            )
            for r in rows:
                writer.writerow(
                    [r["bill_no"], r["customer_name"], r["customer_phone"] or "", r["subtotal"], r["gst_total"], r["grand_total"], round(float(r["profit"]), 2), r["created_at"]]
                )
        messagebox.showinfo("Exported", f"Saved CSV to {out}")

    # --- Expenses Tracker ---
    def _build_expenses_frame(self):
        t = self.t
        frame = ctk.CTkFrame(self.container, fg_color="transparent")
        top = ctk.CTkFrame(frame, fg_color="transparent")
        top.pack(fill="x", pady=(0, 12))
        ctk.CTkLabel(
            top, text="Expenses Tracker", font=ctk.CTkFont(size=22, weight="bold")
        ).pack(side="left")

        self.exp_search = ctk.CTkEntry(
            top, placeholder_text="Search title, category, date...", width=240, height=34
        )
        self.exp_search.pack(side="right")
        self.exp_search.bind("<KeyRelease>", lambda e: self.on_exp_search_change())

        form = self._make_card(frame)
        form.pack(fill="x", pady=(0, 12), ipady=6)
        self.exp_title = ctk.CTkEntry(form, placeholder_text="Title", width=220)
        self.exp_title.pack(side="left", padx=6, pady=8)
        self.exp_cat = ctk.CTkEntry(form, placeholder_text="Category", width=150)
        self.exp_cat.pack(side="left", padx=6)
        self.exp_amt = ctk.CTkEntry(form, placeholder_text="Amount", width=110)
        self.exp_amt.pack(side="left", padx=6)
        self.exp_date = ctk.CTkEntry(form, placeholder_text="YYYY-MM-DD", width=120)
        self.exp_date.insert(0, date.today().isoformat())
        self.exp_date.pack(side="left", padx=4)
        ctk.CTkButton(
            form, text="Cal", width=48, fg_color=t["slate"], command=lambda: self.open_calendar_for(self.exp_date)
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            form, text="Add Expense", fg_color=t["accent"], hover_color=t["accent_hover"], command=self.add_expense_row
        ).pack(side="left", padx=6)

        table_card = self._make_card(frame)
        table_card.pack(fill="both", expand=True)
        cols = ("id", "title", "category", "amount", "date")
        self.exp_tree = ttk.Treeview(table_card, columns=cols, show="headings")
        self.trees.append(self.exp_tree)
        for col, title, w in [
            ("id", "ID", 50),
            ("title", "Title", 320),
            ("category", "Category", 180),
            ("amount", "Amount", 120),
            ("date", "Date", 140),
        ]:
            self.exp_tree.heading(col, text=title)
            self.exp_tree.column(col, width=w, anchor="center")
        self.exp_tree.pack(fill="both", expand=True, padx=6, pady=6)

        bottom = ctk.CTkFrame(frame, fg_color="transparent")
        bottom.pack(fill="x", pady=(10, 0))
        ctk.CTkButton(
            bottom, text="Delete Selected", fg_color=t["danger"], hover_color=t["danger_hover"], command=self.delete_expense_row
        ).pack(side="right")

        self.exp_next_btn = ctk.CTkButton(
            bottom, text="Next >", width=75, command=self.exp_next_page
        )
        self.exp_next_btn.pack(side="right", padx=(14, 10))
        self.exp_page_label = ctk.CTkLabel(
            bottom, text="Page 1 of 1", font=ctk.CTkFont(weight="bold")
        )
        self.exp_page_label.pack(side="right", padx=6)
        self.exp_prev_btn = ctk.CTkButton(
            bottom, text="< Prev", width=75, command=self.exp_prev_page
        )
        self.exp_prev_btn.pack(side="right", padx=(0, 8))
        return frame

    def on_exp_search_change(self):
        self.exp_current_page = 1
        self.refresh_expenses()

    def exp_prev_page(self):
        if self.exp_current_page > 1:
            self.exp_current_page -= 1
            self.refresh_expenses()

    def exp_next_page(self):
        if self.exp_current_page < self.exp_total_pages:
            self.exp_current_page += 1
            self.refresh_expenses()

    def refresh_expenses(self):
        search = self.exp_search.get().strip()
        total_expenses = self.db.count_expenses(search)
        self.exp_total_pages = max(
            1, (total_expenses + self.exp_page_size - 1) // self.exp_page_size
        )
        if self.exp_current_page > self.exp_total_pages:
            self.exp_current_page = self.exp_total_pages

        offset = (self.exp_current_page - 1) * self.exp_page_size
        for iid in self.exp_tree.get_children():
            self.exp_tree.delete(iid)
        for e in self.db.get_expenses(search, limit=self.exp_page_size, offset=offset):
            self.exp_tree.insert(
                "", "end", values=(e["id"], e["title"], e["category"], f"{e['amount']:.2f}", e["expense_date"])
            )

        self.exp_page_label.configure(
            text=f"Page {self.exp_current_page} of {self.exp_total_pages} ({total_expenses} items)"
        )
        self.exp_prev_btn.configure(state="normal" if self.exp_current_page > 1 else "disabled")
        self.exp_next_btn.configure(
            state="normal" if self.exp_current_page < self.exp_total_pages else "disabled"
        )

    def add_expense_row(self):
        title = self.exp_title.get().strip()
        cat = self.exp_cat.get().strip() or "General"
        exp_date = self.exp_date.get().strip() or date.today().isoformat()
        if not title:
            return
        try:
            amt = float(self.exp_amt.get().strip())
        except ValueError:
            messagebox.showerror("Invalid Amount", "Enter a valid expense amount.")
            return
        self.db.add_expense(title, cat, amt, exp_date)
        self.exp_title.delete(0, "end")
        self.exp_amt.delete(0, "end")
        self.exp_current_page = 1
        self.refresh_expenses()

    def delete_expense_row(self):
        sel = self.exp_tree.selection()
        if not sel:
            return
        self.db.delete_expense(int(self.exp_tree.item(sel[0], "values")[0]))
        self.refresh_expenses()

    # --- DB Backup & Safety ---
    def _build_backup_frame(self):
        t = self.t
        frame = ctk.CTkFrame(self.container, fg_color="transparent")
        ctk.CTkLabel(
            frame, text="DB Backup & Safety (SQLite WAL)", font=ctk.CTkFont(size=22, weight="bold")
        ).pack(anchor="w", pady=(0, 12))

        card = self._make_card(frame)
        card.pack(fill="x", padx=4, pady=8, ipadx=16, ipady=16)
        ctk.CTkLabel(
            card, text=f"Active Database: {DB_PATH}", font=ctk.CTkFont(size=13)
        ).pack(anchor="w", padx=16, pady=(4, 14))

        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.pack(anchor="w", padx=16)
        ctk.CTkButton(
            btns, text="Create Backup Now", fg_color=t["success"], hover_color=t["success_hover"], command=self.backup_now
        ).pack(side="left", padx=(0, 10))
        ctk.CTkButton(
            btns, text="Restore Backup...", fg_color=t["warning"], hover_color=t["warning_hover"], command=self.restore_from_file
        ).pack(side="left")
        return frame

    def backup_now(self):
        path = self.db.create_backup()
        messagebox.showinfo("Backup Saved", f"Created backup:\n{path}")

    def restore_from_file(self):
        chosen = filedialog.askopenfilename(
            initialdir=str(BACKUP_DIR),
            title="Select SQLite Backup",
            filetypes=[("SQLite DB", "*.db"), ("All files", "*.*")],
        )
        if not chosen:
            return
        if messagebox.askyesno("Confirm Restore", "Overwrite current database with selected backup?"):
            self.db.restore_backup(Path(chosen))
            self.refresh_products()
            messagebox.showinfo("Restored", "Database restored successfully.")

    def on_close(self):
        if self._search_after_id:
            self.after_cancel(self._search_after_id)
        if self.cart:
            cust_name = self.cust_name.get().strip() or "Walk-in Customer"
            cust_phone = self.cust_phone.get().strip() or None
            try:
                self.db.save_held_bill(
                    cust_name,
                    cust_phone,
                    self.cart,
                    bill_id=self.active_autosave_id,
                    status="AUTOSAVE",
                )
            except sqlite3.Error as exc:
                print(f"[Autosave warning] {exc}", file=sys.stderr)
        else:
            try:
                self.db.clear_autosave_bills()
            except sqlite3.Error as exc:
                print(f"[Autosave clear warning] {exc}", file=sys.stderr)
        self.db.close()
        self.destroy()


if __name__ == "__main__":
    app = RetailApp()
    app.mainloop()
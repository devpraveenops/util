import calendar
import csv
import math
import os
import re
import sqlite3
import subprocess
import sys
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import customtkinter as ctk
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, A5
from reportlab.pdfgen import canvas


def _resolve_app_root() -> Path:
    if getattr(sys, "frozen", False):
        install_dir = Path(sys.executable).resolve().parent
    else:
        install_dir = Path(__file__).resolve().parent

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


def _resolve_resource_path(filename: str) -> Path:
    """Resolve bundled assets (like app.ico / app.png) in frozen PyInstaller or dev runs."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / filename)
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.extend([exe_dir / filename, exe_dir / "assets" / filename])
    script_dir = Path(__file__).resolve().parent
    candidates.extend([script_dir / filename, script_dir / "assets" / filename, APP_ROOT / filename])
    for p in candidates:
        if p.exists():
            return p
    return script_dir / filename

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

_UPPER_TOKENS = {
    "CV", "DS", "DT", "SR", "XR", "ER", "MR", "CR", "PR", "DR", "XL", "LP", "MD",
    "OD", "BD", "TD", "IV", "IM", "SC", "LB", "OZ", "AF", "LM", "HC",
    "AM", "PM", "SP", "DP", "TR", "TZ", "CP", "BR", "GR", "KT", "MF",
}


def round_half_up(value) -> int:
    return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def floor_discount(value) -> int:
    """Floor discount amounts so e.g. 10.80 becomes 10."""
    amt = max(0.0, float(value or 0.0))
    return int(math.floor(amt + 1e-9))


def format_product_name(name: str) -> str:
    """Title/camel-case product names while keeping pharma abbreviations like CV, DS, SR uppercase."""
    cleaned = re.sub(r"\s+", " ", (name or "").strip())
    if not cleaned:
        return ""
    tokens = []
    for tok in cleaned.split(" "):
        upper_tok = tok.upper()
        if re.fullmatch(r"\d+(?:MG|ML|MCG|G|KG|IU|%)?", upper_tok) and any(c.isdigit() for c in tok):
            tokens.append(re.sub(r"[A-Z]+", lambda m: m.group(0).lower(), upper_tok))
        elif upper_tok in _UPPER_TOKENS or (tok.isalpha() and 2 <= len(tok) <= 3 and tok.isupper()):
            tokens.append(upper_tok)
        elif any(c.isupper() for c in tok[1:]) and any(c.islower() for c in tok):
            tokens.append(tok)
        else:
            tokens.append(tok.capitalize())
    return " ".join(tokens)


def calculate_landed_cost(pr_rate: float, discount_percent: float, gst_percent: float) -> float:
    discounted = pr_rate * (1.0 - max(0.0, min(100.0, discount_percent)) / 100.0)
    return round(discounted * (1.0 + max(0.0, gst_percent) / 100.0), 2)


def compute_item_discount_amount(item: dict) -> float:
    qty = float(item.get("qty", 0) or 0)
    mrp = float(item.get("mrp", 0.0) or 0.0)
    price = float(item.get("price", 0.0) or 0.0)
    disc_pct = float(item.get("discount_percent", 0.0) or 0.0)
    if mrp > price and qty > 0:
        return round((mrp - price) * qty, 2)
    if disc_pct > 0 and qty > 0:
        base = mrp if mrp > 0 else price
        return round(base * qty * (disc_pct / 100.0), 2)
    return 0.0


def generate_invoice_pdf(bill_data: dict, paper_size: str = "A5") -> Path:
    INVOICE_DIR.mkdir(parents=True, exist_ok=True)
    fmt = (paper_size or "A5").upper()
    if fmt not in ("A4", "A5"):
        fmt = "A5"

    suffix = f"_{fmt}"
    pdf_path = INVOICE_DIR / f"{bill_data['bill_no']}{suffix}.pdf"
    page_size = A5 if fmt == "A5" else A4
    c = canvas.Canvas(str(pdf_path), pagesize=page_size)
    width, height = page_size

    is_a5 = fmt == "A5"
    left = 20 if is_a5 else 42
    right = width - left
    table_w = right - left

    border_col = colors.HexColor("#CBD5E1")
    brand_blue = colors.HexColor("#1B3B82")
    dark_text = colors.HexColor("#0F172A")
    muted_text = colors.HexColor("#475569")

    y = height - (26 if is_a5 else 42)
    c.setFont("Helvetica-Bold", 15 if is_a5 else 19)
    c.setFillColor(brand_blue)
    c.drawString(left, y, "Hasvika Medical & Fancy")

    y -= 13 if is_a5 else 17
    c.setFont("Helvetica", 8.2 if is_a5 else 10)
    c.setFillColor(muted_text)
    c.drawString(left, y, "Kavali, Andhra Pradesh  |  Retail Pharmacy & Personal Care")

    customer_display = bill_data.get("customer_name") or "Walk-in"
    if customer_display == "Walk-in Customer":
        customer_display = "Walk-in"
    customer_display = format_product_name(str(customer_display))
    payment_mode = bill_data.get("payment_mode") or "Cash"

    def draw_meta_line(x_pos: float, y_pos: float, pairs: list[tuple[str, str]], font_size: float):
        cur_x = x_pos
        sep = "  |  " if is_a5 else "   |   "
        for idx, (label, val) in enumerate(pairs):
            if idx > 0:
                c.setFont("Helvetica-Bold", font_size)
                c.setFillColor(dark_text)
                c.drawString(cur_x, y_pos, sep)
                cur_x += c.stringWidth(sep, "Helvetica-Bold", font_size)
            c.setFont("Helvetica-Bold", font_size)
            c.setFillColor(dark_text)
            c.drawString(cur_x, y_pos, label)
            cur_x += c.stringWidth(label, "Helvetica-Bold", font_size)
            c.setFont("Helvetica", font_size)
            c.setFillColor(dark_text)
            c.drawString(cur_x, y_pos, val)
            cur_x += c.stringWidth(val, "Helvetica", font_size)

    meta_size = 8.2 if is_a5 else 9.8
    y -= 18 if is_a5 else 24
    draw_meta_line(
        left,
        y,
        [("Invoice No: ", str(bill_data["bill_no"])), ("Date: ", str(bill_data["created_at"]))],
        meta_size,
    )
    y -= 13 if is_a5 else 16
    draw_meta_line(
        left,
        y,
        [("Customer: ", customer_display), ("Payment: ", str(payment_mode))],
        meta_size,
    )
    if bill_data.get("customer_phone"):
        c.setFont("Helvetica-Bold", meta_size)
        c.setFillColor(dark_text)
        c.drawRightString(right, y, f"Phone: {bill_data['customer_phone']}")

    # Columns: Item, Batch, MRP, Qty, Total (Qty x MRP)
    if is_a5:
        col_widths = [table_w - 236, 56, 56, 42, 82]
    else:
        col_widths = [table_w - 345, 76, 86, 63, 120]

    headers = ["Item", "Batch", "MRP", "Qty", "Total"]
    aligns = ["L", "C", "R", "R", "R"]
    hdr_h = 24 if is_a5 else 28
    row_h = 21 if is_a5 else 25

    col_edges = [left]
    for w in col_widths:
        col_edges.append(col_edges[-1] + w)

    def draw_table_header(top_y: float) -> float:
        bottom_y = top_y - hdr_h
        c.setStrokeColor(border_col)
        c.setLineWidth(0.8)
        c.rect(left, bottom_y, table_w, hdr_h, fill=0, stroke=1)
        hdr_font = 8.2 if is_a5 else 9.5
        c.setFont("Helvetica-Bold", hdr_font)
        c.setFillColor(dark_text)
        text_y = bottom_y + (hdr_h - hdr_font) / 2 + 1
        for i, title in enumerate(headers):
            x0, x1 = col_edges[i], col_edges[i + 1]
            if i > 0:
                c.line(x0, bottom_y, x0, top_y)
            if aligns[i] == "R":
                c.drawRightString(x1 - 6, text_y, title)
            elif aligns[i] == "C":
                c.drawCentredString((x0 + x1) / 2, text_y, title)
            else:
                c.drawString(x0 + 6, text_y, title)
        return bottom_y

    y -= 14 if is_a5 else 18
    y = draw_table_header(y)

    entries_subtotal = 0.0
    computed_discount_total = 0.0
    body_size = 8.0 if is_a5 else 9.4
    pad_x = 6
    name_max = 30 if is_a5 else 46

    for row_idx, item in enumerate(bill_data["items"]):
        if y - row_h < (112 if is_a5 else 150):
            c.showPage()
            y = height - (32 if is_a5 else 48)
            y = draw_table_header(y)

        top_y = y
        bottom_y = y - row_h

        c.setStrokeColor(border_col)
        c.setLineWidth(0.6)
        c.rect(left, bottom_y, table_w, row_h, fill=0, stroke=1)
        for edge in col_edges[1:-1]:
            c.line(edge, bottom_y, edge, top_y)

        qty = float(item["qty"])
        price = float(item.get("price", 0.0) or 0.0)
        mrp = float(item.get("mrp", 0.0) or price)
        line_mrp_total = qty * mrp

        entries_subtotal += line_mrp_total
        computed_discount_total += compute_item_discount_amount(item)

        name_val = format_product_name(str(item["name"]))[:name_max]
        batch_val = str(item.get("batch_no") or "-")[:12]
        qty_str = str(int(qty)) if qty.is_integer() else f"{qty:.2f}"

        cells = [
            name_val,
            batch_val,
            f"{mrp:.2f}",
            qty_str,
            f"{line_mrp_total:.2f}",
        ]

        c.setFont("Helvetica", body_size)
        c.setFillColor(dark_text)
        text_y = bottom_y + (row_h - body_size) / 2 + 1
        for i, val in enumerate(cells):
            x0, x1 = col_edges[i], col_edges[i + 1]
            if aligns[i] == "R":
                c.drawRightString(x1 - pad_x, text_y, val)
            elif aligns[i] == "C":
                c.drawCentredString((x0 + x1) / 2, text_y, val)
            else:
                c.drawString(x0 + pad_x, text_y, val)

        y = bottom_y

    discount_val = bill_data.get("discount_total")
    if discount_val is None:
        discount_val = bill_data.get("discount")
    raw_discount = float(discount_val if discount_val is not None else computed_discount_total)
    discount_amount = floor_discount(raw_discount)

    exact_net = entries_subtotal - discount_amount
    grand_total_rounded = round_half_up(exact_net)
    round_off = round(grand_total_rounded - exact_net, 2)

    label_x = col_edges[-2] - 10
    tot_size = 9.2 if is_a5 else 10.8

    y -= 18 if is_a5 else 24
    c.setFont("Helvetica", tot_size)
    c.setFillColor(dark_text)
    c.drawRightString(label_x, y, "Subtotal")
    c.drawRightString(right, y, f"Rs. {entries_subtotal:.2f}")

    y -= 16 if is_a5 else 21
    c.drawRightString(label_x, y, "Discount")
    c.drawRightString(right, y, f"- Rs. {discount_amount:.2f}")

    y -= 16 if is_a5 else 21
    c.drawRightString(label_x, y, "Round Off")
    sign_str = "+" if round_off >= 0 else "-"
    c.drawRightString(right, y, f"{sign_str} Rs. {abs(round_off):.2f}")

    y -= 12 if is_a5 else 15
    c.setStrokeColor(dark_text)
    c.setLineWidth(1.1)
    c.line(left, y, right, y)

    y -= 19 if is_a5 else 25
    c.setFont("Helvetica-Bold", 11 if is_a5 else 13)
    c.setFillColor(dark_text)
    c.drawRightString(label_x, y, "GRAND TOTAL")
    c.drawRightString(right, y, f"Rs. {grand_total_rounded:.2f}")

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

        prod_table_exists = cur.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='products'"
        ).fetchone()
        prod_cols = (
            [r["name"] for r in cur.execute("PRAGMA table_info(products)").fetchall()]
            if prod_table_exists
            else []
        )

        cur.execute("""
            CREATE TABLE IF NOT EXISTS products_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sku TEXT UNIQUE,
                name TEXT NOT NULL,
                brand_name TEXT NOT NULL DEFAULT '',
                default_gst_percent REAL NOT NULL DEFAULT 0.0,
                default_discount_percent REAL NOT NULL DEFAULT 0.0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL,
                batch_no TEXT NOT NULL DEFAULT 'DEFAULT',
                pr_rate REAL NOT NULL DEFAULT 0.0,
                landed_cost REAL NOT NULL DEFAULT 0.0,
                mrp REAL NOT NULL DEFAULT 0.0,
                price REAL NOT NULL DEFAULT 0.0,
                discount_percent REAL NOT NULL DEFAULT 0.0,
                gst_percent REAL NOT NULL DEFAULT 0.0,
                stock INTEGER NOT NULL DEFAULT 0,
                expiry_date TEXT,
                UNIQUE(product_id, batch_no),
                FOREIGN KEY (product_id) REFERENCES products_new(id) ON DELETE CASCADE
            )
        """)

        if prod_table_exists and "stock" in prod_cols:
            legacy_rows = cur.execute("SELECT * FROM products ORDER BY id").fetchall()
            for r in legacy_rows:
                keys = r.keys()
                sku = r["sku"] if "sku" in keys else None
                name = format_product_name(r["name"])
                brand_name = format_product_name(r["brand_name"]) if "brand_name" in keys and r["brand_name"] else ""
                gst = float(r["gst_percent"]) if "gst_percent" in keys and r["gst_percent"] is not None else 0.0
                pr = float(r["pr_rate"]) if "pr_rate" in keys and r["pr_rate"] is not None else 0.0
                mrp = float(r["mrp"]) if "mrp" in keys and r["mrp"] is not None else 0.0
                price = float(r["price"]) if "price" in keys and r["price"] is not None else mrp
                stock = int(r["stock"]) if "stock" in keys and r["stock"] is not None else 0
                batch_no = (r["batch_no"] if "batch_no" in keys and r["batch_no"] else "DEFAULT").strip()
                expiry = r["expiry_date"] if "expiry_date" in keys else None
                disc = round(((mrp - price) / mrp) * 100.0, 2) if (mrp > 0 and price < mrp) else 0.0
                landed = calculate_landed_cost(pr, disc, gst)

                existing = None
                if sku:
                    existing = cur.execute("SELECT id FROM products_new WHERE sku = ?", (sku,)).fetchone()
                if existing:
                    pid = existing["id"]
                else:
                    cur.execute(
                        """INSERT INTO products_new (sku, name, brand_name, default_gst_percent, default_discount_percent)
                           VALUES (?, ?, ?, ?, ?)""",
                        (sku, name, brand_name, gst, disc),
                    )
                    pid = cur.lastrowid

                cur.execute(
                    """INSERT OR IGNORE INTO batches
                       (product_id, batch_no, pr_rate, landed_cost, mrp, price, discount_percent, gst_percent, stock, expiry_date)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (pid, batch_no, pr, landed, mrp, price, disc, gst, stock, expiry),
                )

            cur.execute("DROP TABLE products")
            cur.execute("ALTER TABLE products_new RENAME TO products")
        elif not prod_table_exists:
            cur.execute("ALTER TABLE products_new RENAME TO products")
        else:
            if "brand_name" not in prod_cols:
                cur.execute("ALTER TABLE products ADD COLUMN brand_name TEXT NOT NULL DEFAULT ''")
            if "default_gst_percent" not in prod_cols:
                cur.execute("ALTER TABLE products ADD COLUMN default_gst_percent REAL NOT NULL DEFAULT 0.0")
            if "default_discount_percent" not in prod_cols:
                cur.execute("ALTER TABLE products ADD COLUMN default_discount_percent REAL NOT NULL DEFAULT 0.0")
            cur.execute("DROP TABLE IF EXISTS products_new")

        batch_cols = [r["name"] for r in cur.execute("PRAGMA table_info(batches)").fetchall()]
        if "pr_rate" not in batch_cols:
            cur.execute("ALTER TABLE batches ADD COLUMN pr_rate REAL NOT NULL DEFAULT 0.0")
        if "landed_cost" not in batch_cols:
            cur.execute("ALTER TABLE batches ADD COLUMN landed_cost REAL NOT NULL DEFAULT 0.0")
        if "discount_percent" not in batch_cols:
            cur.execute("ALTER TABLE batches ADD COLUMN discount_percent REAL NOT NULL DEFAULT 0.0")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS bills (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bill_no TEXT UNIQUE NOT NULL,
                customer_name TEXT NOT NULL,
                customer_phone TEXT,
                subtotal REAL NOT NULL,
                discount_total REAL NOT NULL DEFAULT 0.0,
                gst_total REAL NOT NULL DEFAULT 0.0,
                grand_total INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'FINAL'
            )
        """)
        bill_cols = [row["name"] for row in cur.execute("PRAGMA table_info(bills)").fetchall()]
        if "status" not in bill_cols:
            cur.execute("ALTER TABLE bills ADD COLUMN status TEXT NOT NULL DEFAULT 'FINAL'")
        if "discount_total" not in bill_cols:
            cur.execute("ALTER TABLE bills ADD COLUMN discount_total REAL NOT NULL DEFAULT 0.0")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS bill_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bill_id INTEGER NOT NULL,
                product_id INTEGER,
                batch_id INTEGER,
                product_name TEXT NOT NULL,
                batch_no TEXT,
                landed_cost REAL NOT NULL DEFAULT 0.0,
                pr_rate REAL NOT NULL DEFAULT 0.0,
                mrp REAL NOT NULL DEFAULT 0.0,
                qty INTEGER NOT NULL,
                unit_price REAL NOT NULL,
                discount_percent REAL NOT NULL DEFAULT 0.0,
                discount_amount REAL NOT NULL DEFAULT 0.0,
                gst_percent REAL NOT NULL DEFAULT 0.0,
                line_total REAL NOT NULL,
                FOREIGN KEY (bill_id) REFERENCES bills(id) ON DELETE CASCADE
            )
        """)
        item_cols = [row["name"] for row in cur.execute("PRAGMA table_info(bill_items)").fetchall()]
        if "batch_id" not in item_cols:
            cur.execute("ALTER TABLE bill_items ADD COLUMN batch_id INTEGER")
        if "landed_cost" not in item_cols:
            cur.execute("ALTER TABLE bill_items ADD COLUMN landed_cost REAL NOT NULL DEFAULT 0.0")
        if "discount_amount" not in item_cols:
            cur.execute("ALTER TABLE bill_items ADD COLUMN discount_amount REAL NOT NULL DEFAULT 0.0")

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
        cur.execute("""
            CREATE TABLE IF NOT EXISTS supplies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                unit TEXT NOT NULL DEFAULT 'Bundle',
                stock REAL NOT NULL DEFAULT 0.0,
                reorder_level REAL NOT NULL DEFAULT 1.0,
                last_rate REAL NOT NULL DEFAULT 0.0,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        self.conn.commit()

    def get_all_product_masters(self):
        return self.conn.execute(
            "SELECT id, sku, name, brand_name, default_gst_percent, default_discount_percent FROM products ORDER BY name"
        ).fetchall()

    def _generate_dynamic_sku(self, cur) -> str:
        next_id = int(cur.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM products").fetchone()["n"])
        while True:
            candidate = f"SKU-{next_id:04d}"
            exists = cur.execute("SELECT 1 FROM products WHERE sku = ?", (candidate,)).fetchone()
            if not exists:
                return candidate
            next_id += 1

    def create_product_master(
        self, sku: str | None, name: str, brand_name: str, default_gst: float, default_disc: float
    ) -> int:
        cur = self.conn.cursor()
        sku_clean = (sku or "").strip().upper() or self._generate_dynamic_sku(cur)
        name_clean = format_product_name(name)
        brand_clean = format_product_name(brand_name)
        cur.execute(
            """INSERT INTO products (sku, name, brand_name, default_gst_percent, default_discount_percent)
               VALUES (?, ?, ?, ?, ?)""",
            (sku_clean, name_clean, brand_clean, default_gst, default_disc),
        )
        self.conn.commit()
        return cur.lastrowid

    def update_product_master(
        self, product_id: int, name: str, brand_name: str, default_gst: float, default_disc: float
    ):
        """Update an existing product master's name, brand, and defaults while keeping SKU intact."""
        name_clean = format_product_name(name)
        brand_clean = format_product_name(brand_name)
        self.conn.execute(
            """UPDATE products
               SET name = ?, brand_name = ?, default_gst_percent = ?, default_discount_percent = ?
               WHERE id = ?""",
            (name_clean, brand_clean, default_gst, default_disc, product_id),
        )
        self.conn.commit()

    def _batch_select_base(self) -> str:
        return """
            SELECT
                b.id AS batch_id,
                p.id AS product_id,
                p.sku,
                b.batch_no,
                p.name,
                COALESCE(p.brand_name, '') AS brand_name,
                b.pr_rate,
                b.landed_cost,
                b.mrp,
                b.price,
                b.discount_percent,
                b.stock,
                b.gst_percent,
                b.expiry_date
            FROM batches b
            JOIN products p ON p.id = b.product_id
        """

    def count_products(self, search: str = "") -> int:
        if search:
            q = f"%{search}%"
            row = self.conn.execute(
                """SELECT COUNT(*) AS cnt
                   FROM batches b
                   JOIN products p ON p.id = b.product_id
                   WHERE p.name LIKE ? OR COALESCE(p.brand_name, '') LIKE ? OR COALESCE(p.sku, '') LIKE ? OR COALESCE(b.batch_no, '') LIKE ?""",
                (q, q, q, q),
            ).fetchone()
        else:
            row = self.conn.execute("SELECT COUNT(*) AS cnt FROM batches").fetchone()
        return int(row["cnt"]) if row else 0

    def get_products(self, search: str = "", limit: int | None = None, offset: int = 0):
        sql = self._batch_select_base()
        params: list = []
        if search:
            q = f"%{search}%"
            sql += " WHERE p.name LIKE ? OR COALESCE(p.brand_name, '') LIKE ? OR COALESCE(p.sku, '') LIKE ? OR COALESCE(b.batch_no, '') LIKE ?"
            params.extend([q, q, q, q])
        sql += " ORDER BY p.name, b.expiry_date IS NULL, b.expiry_date, b.id"
        if limit is not None:
            sql += " LIMIT ? OFFSET ?"
            params.extend([limit, offset])
        return self.conn.execute(sql, params).fetchall()

    def upsert_batch(
        self,
        product_id: int,
        batch_no: str,
        pr_rate: float,
        landed_cost: float,
        mrp: float,
        price: float,
        discount_percent: float,
        stock: int,
        gst_percent: float,
        expiry_date=None,
        batch_id: int | None = None,
    ):
        batch_no_clean = (batch_no or "DEFAULT").strip().upper()
        cur = self.conn.cursor()

        if batch_id:
            cur.execute(
                """UPDATE batches
                   SET product_id=?, batch_no=?, pr_rate=?, landed_cost=?, mrp=?, price=?,
                       discount_percent=?, gst_percent=?, stock=?, expiry_date=?
                   WHERE id=?""",
                (
                    product_id, batch_no_clean, pr_rate, landed_cost, mrp, price,
                    discount_percent, gst_percent, stock, expiry_date, batch_id,
                ),
            )
        else:
            existing_batch = cur.execute(
                "SELECT id FROM batches WHERE product_id = ? AND batch_no = ?",
                (product_id, batch_no_clean),
            ).fetchone()
            if existing_batch:
                cur.execute(
                    """UPDATE batches
                       SET pr_rate=?, landed_cost=?, mrp=?, price=?, discount_percent=?,
                           gst_percent=?, stock=?, expiry_date=?
                       WHERE id=?""",
                    (
                        pr_rate, landed_cost, mrp, price, discount_percent,
                        gst_percent, stock, expiry_date, existing_batch["id"],
                    ),
                )
            else:
                cur.execute(
                    """INSERT INTO batches
                       (product_id, batch_no, pr_rate, landed_cost, mrp, price, discount_percent, gst_percent, stock, expiry_date)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        product_id, batch_no_clean, pr_rate, landed_cost, mrp, price,
                        discount_percent, gst_percent, stock, expiry_date,
                    ),
                )
        self.conn.commit()

    def delete_batch(self, batch_id: int):
        # Only delete the batch row; keep the parent product master intact.
        self.conn.execute("DELETE FROM batches WHERE id = ?", (batch_id,))
        self.conn.commit()

    def get_stock_dashboard_summary(self) -> dict:
        """Aggregate product master, batch, stock valuation, and expiry/low-stock counts."""
        totals = self.conn.execute(
            """SELECT
                   (SELECT COUNT(*) FROM products) AS total_products,
                   COUNT(b.id) AS total_batches,
                   COALESCE(SUM(b.stock), 0) AS total_units,
                   COALESCE(SUM(b.stock * COALESCE(b.landed_cost, b.pr_rate, 0.0)), 0.0) AS stock_landed_value,
                   COALESCE(SUM(b.stock * COALESCE(b.mrp, b.price, 0.0)), 0.0) AS stock_mrp_value,
                   COALESCE(SUM(CASE WHEN b.stock <= 5 THEN 1 ELSE 0 END), 0) AS low_stock_batches
               FROM batches b"""
        ).fetchone()

        today_str = date.today().isoformat()
        soon_str = date.fromordinal(date.today().toordinal() + 30).isoformat()

        expired_count = self.conn.execute(
            """SELECT COUNT(*) AS cnt FROM batches
               WHERE expiry_date IS NOT NULL AND expiry_date != '' AND expiry_date < ?""",
            (today_str,),
        ).fetchone()["cnt"]

        near_expiry_count = self.conn.execute(
            """SELECT COUNT(*) AS cnt FROM batches
               WHERE expiry_date IS NOT NULL AND expiry_date != ''
                 AND expiry_date >= ? AND expiry_date <= ?""",
            (today_str, soon_str),
        ).fetchone()["cnt"]

        alert_rows = self.conn.execute(
            """SELECT
                   b.id AS batch_id,
                   p.sku,
                   p.name,
                   b.batch_no,
                   b.stock,
                   b.mrp,
                   b.expiry_date,
                   CASE
                       WHEN b.expiry_date IS NOT NULL AND b.expiry_date != '' AND b.expiry_date < ? THEN 'EXPIRED'
                       WHEN b.expiry_date IS NOT NULL AND b.expiry_date != '' AND b.expiry_date <= ? THEN 'NEAR EXPIRY'
                       WHEN b.stock <= 5 THEN 'LOW STOCK'
                       ELSE 'OK'
                   END AS alert_type
               FROM batches b
               JOIN products p ON p.id = b.product_id
               WHERE b.stock <= 5
                  OR (b.expiry_date IS NOT NULL AND b.expiry_date != '' AND b.expiry_date <= ?)
               ORDER BY
                   CASE
                       WHEN b.expiry_date IS NOT NULL AND b.expiry_date != '' AND b.expiry_date < ? THEN 0
                       WHEN b.stock <= 5 THEN 1
                       ELSE 2
                   END,
                   b.stock ASC,
                   b.expiry_date ASC
               LIMIT 50""",
            (today_str, soon_str, soon_str, today_str),
        ).fetchall()

        return {
            "total_products": int(totals["total_products"] or 0),
            "total_batches": int(totals["total_batches"] or 0),
            "total_units": int(totals["total_units"] or 0),
            "stock_landed_value": round(float(totals["stock_landed_value"] or 0.0), 2),
            "stock_mrp_value": round(float(totals["stock_mrp_value"] or 0.0), 2),
            "low_stock_batches": int(totals["low_stock_batches"] or 0),
            "expired_batches": int(expired_count or 0),
            "near_expiry_batches": int(near_expiry_count or 0),
            "alerts": [dict(r) for r in alert_rows],
        }

    def create_bill(self, customer_name, customer_phone, cart_items, payment_mode: str = "Cash"):
        subtotal = 0.0
        raw_discount_total = 0.0
        for item in cart_items:
            base = float(item["qty"]) * float(item["price"])
            disc_amt = compute_item_discount_amount(item)
            subtotal += base
            raw_discount_total += disc_amt

        discount_total = float(floor_discount(raw_discount_total))
        gst_total = 0.0
        grand_total = round_half_up(subtotal - discount_total)
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        bill_no = f"INV-{datetime.now().strftime('%Y%m%d%H%M%S')}"

        cur = self.conn.cursor()
        cur.execute(
            """INSERT INTO bills
               (bill_no, customer_name, customer_phone, subtotal, discount_total, gst_total, grand_total, created_at, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'FINAL')""",
            (bill_no, customer_name, customer_phone, subtotal, discount_total, gst_total, grand_total, now),
        )
        bill_id = cur.lastrowid

        for item in cart_items:
            qty = int(item["qty"])
            price = float(item["price"])
            mrp = float(item.get("mrp", 0.0) or price)
            disc_pct = float(item.get("discount_percent", 0.0) or 0.0)
            disc_amt = compute_item_discount_amount(item)
            landed = float(item.get("landed_cost", item.get("pr_rate", 0.0)) or 0.0)
            line_total = qty * mrp
            cur.execute(
                """INSERT INTO bill_items
                   (bill_id, product_id, batch_id, product_name, batch_no, landed_cost, pr_rate, mrp,
                    qty, unit_price, discount_percent, discount_amount, gst_percent, line_total)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0.0, ?)""",
                (
                    bill_id,
                    item.get("product_id") or item.get("id"),
                    item.get("batch_id"),
                    format_product_name(item["name"]),
                    item.get("batch_no"),
                    landed,
                    landed,
                    mrp,
                    qty,
                    price,
                    disc_pct,
                    disc_amt,
                    line_total,
                ),
            )
            if item.get("batch_id") is not None:
                cur.execute(
                    "UPDATE batches SET stock = MAX(0, stock - ?) WHERE id = ?",
                    (qty, item["batch_id"]),
                )

        self.conn.commit()
        return {
            "id": bill_id,
            "bill_no": bill_no,
            "customer_name": customer_name,
            "customer_phone": customer_phone,
            "payment_mode": payment_mode,
            "subtotal": subtotal,
            "discount_total": discount_total,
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
        subtotal = sum(float(item["qty"]) * float(item["price"]) for item in cart_items)
        raw_discount = sum(compute_item_discount_amount(item) for item in cart_items)
        discount_total = float(floor_discount(raw_discount))
        gst_total = 0.0
        grand_total = round_half_up(subtotal - discount_total)
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur = self.conn.cursor()

        if bill_id:
            cur.execute(
                """UPDATE bills
                   SET customer_name=?, customer_phone=?, subtotal=?, discount_total=?, gst_total=?,
                       grand_total=?, created_at=?, status=?
                   WHERE id=? AND status IN ('HOLD', 'AUTOSAVE')""",
                (customer_name, customer_phone, subtotal, discount_total, gst_total, grand_total, now, status, bill_id),
            )
            cur.execute("DELETE FROM bill_items WHERE bill_id = ?", (bill_id,))
        else:
            prefix = "AUTOSAVE" if status == "AUTOSAVE" else "HOLD"
            hold_no = f"{prefix}-{datetime.now().strftime('%Y%m%d%H%M%S')}"
            cur.execute(
                """INSERT INTO bills
                   (bill_no, customer_name, customer_phone, subtotal, discount_total, gst_total, grand_total, created_at, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (hold_no, customer_name, customer_phone, subtotal, discount_total, gst_total, grand_total, now, status),
            )
            bill_id = cur.lastrowid

        for item in cart_items:
            qty = int(item["qty"])
            price = float(item["price"])
            mrp = float(item.get("mrp", 0.0) or price)
            disc_pct = float(item.get("discount_percent", 0.0) or 0.0)
            disc_amt = compute_item_discount_amount(item)
            landed = float(item.get("landed_cost", item.get("pr_rate", 0.0)) or 0.0)
            line_total = qty * mrp
            cur.execute(
                """INSERT INTO bill_items
                   (bill_id, product_id, batch_id, product_name, batch_no, landed_cost, pr_rate, mrp,
                    qty, unit_price, discount_percent, discount_amount, gst_percent, line_total)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0.0, ?)""",
                (
                    bill_id,
                    item.get("product_id") or item.get("id"),
                    item.get("batch_id"),
                    format_product_name(item["name"]),
                    item.get("batch_no"),
                    landed,
                    landed,
                    mrp,
                    qty,
                    price,
                    disc_pct,
                    disc_amt,
                    line_total,
                ),
            )

        self.conn.commit()
        return bill_id

    def get_held_bills(self):
        return self.conn.execute("SELECT * FROM bills WHERE status = 'HOLD' ORDER BY id DESC").fetchall()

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
                   COALESCE(SUM((bi.unit_price - COALESCE(bi.landed_cost, bi.pr_rate, 0.0)) * bi.qty), 0.0) AS profit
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
            """SELECT product_id, batch_id, product_name AS name, batch_no,
                      COALESCE(landed_cost, pr_rate, 0.0) AS landed_cost,
                      mrp, qty, unit_price AS price,
                      COALESCE(discount_percent, 0.0) AS discount_percent,
                      COALESCE(discount_amount, 0.0) AS discount_amount,
                      line_total
               FROM bill_items WHERE bill_id = ? ORDER BY id""",
            (bill_id,),
        ).fetchall()
        data = dict(bill)
        data["items"] = [dict(i) for i in items]
        if data.get("discount_total") is None or float(data["discount_total"]) == 0.0:
            raw_disc = sum(compute_item_discount_amount(i) for i in data["items"])
            data["discount_total"] = float(floor_discount(raw_disc))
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
            """SELECT COALESCE(SUM((bi.unit_price - COALESCE(bi.landed_cost, bi.pr_rate, 0.0)) * bi.qty), 0.0) AS profit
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
            """SELECT COALESCE(SUM((bi.unit_price - COALESCE(bi.landed_cost, bi.pr_rate, 0.0)) * bi.qty), 0.0) AS profit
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

    def get_supplies(self, search: str = ""):
        if search:
            q = f"%{search}%"
            return self.conn.execute(
                "SELECT * FROM supplies WHERE name LIKE ? OR unit LIKE ? ORDER BY name",
                (q, q),
            ).fetchall()
        return self.conn.execute("SELECT * FROM supplies ORDER BY name").fetchall()

    def upsert_supply(self, name: str, unit: str, reorder_level: float, last_rate: float = 0.0):
        name_clean = format_product_name(name).upper()
        unit_clean = (unit or "Bundle").strip().title()
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur = self.conn.cursor()
        existing = cur.execute("SELECT id FROM supplies WHERE name = ?", (name_clean,)).fetchone()
        if existing:
            cur.execute(
                """UPDATE supplies
                   SET unit=?, reorder_level=?, last_rate=?, updated_at=?
                   WHERE id=?""",
                (unit_clean, reorder_level, last_rate, now, existing["id"]),
            )
        else:
            cur.execute(
                """INSERT INTO supplies (name, unit, stock, reorder_level, last_rate, updated_at)
                   VALUES (?, ?, 0.0, ?, ?, ?)""",
                (name_clean, unit_clean, reorder_level, last_rate, now),
            )
        self.conn.commit()

    def purchase_supply(self, supply_id: int, qty: float, amount: float, purchase_date: str, notes: str = ""):
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        unit_rate = round(amount / qty, 2) if qty > 0 else 0.0
        cur = self.conn.cursor()
        row = cur.execute("SELECT name, unit FROM supplies WHERE id = ?", (supply_id,)).fetchone()
        if not row:
            return
        cur.execute(
            """UPDATE supplies
               SET stock = stock + ?, last_rate = ?, updated_at = ?
               WHERE id = ?""",
            (qty, unit_rate, now, supply_id),
        )
        title = f"{row['name']} ({qty:g} {row['unit']})"
        detail_notes = notes.strip() or f"Supply purchase: {qty:g} {row['unit']}"
        cur.execute(
            "INSERT INTO expenses (title, category, amount, expense_date, notes) VALUES (?, 'SUPPLIES', ?, ?, ?)",
            (title, amount, purchase_date, detail_notes),
        )
        self.conn.commit()

    def use_supply(self, supply_id: int, qty: float):
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.conn.execute(
            """UPDATE supplies
               SET stock = MAX(0.0, stock - ?), updated_at = ?
               WHERE id = ?""",
            (qty, now, supply_id),
        )
        self.conn.commit()

    def delete_supply(self, supply_id: int):
        self.conn.execute("DELETE FROM supplies WHERE id = ?", (supply_id,))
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
            nav, text="<<", width=34, height=32, fg_color=theme["slate"], command=self.prev_year
        ).pack(side="left", padx=(0, 3))
        ctk.CTkButton(
            nav, text="<", width=32, height=32, fg_color=theme["slate"], command=self.prev_month
        ).pack(side="left")

        center_nav = ctk.CTkFrame(nav, fg_color="transparent")
        center_nav.pack(side="left", expand=True)
        self.month_label = ctk.CTkLabel(
            center_nav, text="", font=ctk.CTkFont(size=14, weight="bold"), text_color=theme["text"]
        )
        self.month_label.pack(side="left", padx=(0, 6))
        self.year_var = ctk.StringVar(value=str(self.year))
        self.year_menu = ctk.CTkOptionMenu(
            center_nav,
            values=[str(y) for y in range(date.today().year - 2, date.today().year + 11)],
            variable=self.year_var,
            width=82,
            height=28,
            command=self.on_year_selected,
        )
        self.year_menu.pack(side="left")

        ctk.CTkButton(
            nav, text=">", width=32, height=32, fg_color=theme["slate"], command=self.next_month
        ).pack(side="right")
        ctk.CTkButton(
            nav, text=">>", width=34, height=32, fg_color=theme["slate"], command=self.next_year
        ).pack(side="right", padx=(0, 3))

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

    def prev_year(self):
        self.year -= 1
        self.render_calendar()

    def next_year(self):
        self.year += 1
        self.render_calendar()

    def on_year_selected(self, value: str):
        try:
            self.year = int(value)
        except ValueError:
            return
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
        self.year_var.set(str(self.year))
        self.month_label.configure(text=f"{calendar.month_name[self.month]}")
        today = date.today()

        cal = calendar.Calendar(firstweekday=0)
        for r_idx, week in enumerate(cal.monthdatescalendar(self.year, self.month)):
            for c_idx, day_obj in enumerate(week):
                in_month = day_obj.month == self.month
                is_today = day_obj == today
                bg = self.t["accent"] if is_today else (self.t["card_bg"] if in_month else "transparent")
                fg = "#FFFFFF" if is_today else (self.t["text"] if in_month else self.t["muted"])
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
            btn_bar, text="Delete Draft", width=120, height=36, corner_radius=8,
            fg_color=theme["danger"], hover_color=theme["danger_hover"],
            font=ctk.CTkFont(weight="bold"), command=self.delete_selected,
        ).pack(side="left")

        ctk.CTkButton(
            btn_bar, text="Load into POS", width=130, height=36, corner_radius=8,
            fg_color=theme["success"], hover_color=theme["success_hover"],
            font=ctk.CTkFont(weight="bold"), command=self.load_selected,
        ).pack(side="right")

        ctk.CTkButton(
            btn_bar, text="Cancel", width=90, height=36, corner_radius=8,
            fg_color=theme["slate"], hover_color=theme["slate_hover"],
            command=self.destroy,
        ).pack(side="right", padx=(0, 10))

        ctk.CTkLabel(
            self, text="Resume Held Cart", font=ctk.CTkFont(size=20, weight="bold"), text_color=theme["text"]
        ).pack(anchor="w", padx=22, pady=(18, 2))

        ctk.CTkLabel(
            self, text="Select a saved draft bill to resume billing or discard",
            font=ctk.CTkFont(size=12), text_color=theme["muted"],
        ).pack(anchor="w", padx=22, pady=(0, 12))

        table_wrap = ctk.CTkFrame(
            self, corner_radius=8, border_width=1, fg_color=theme["tree_bg"], border_color=theme["card_border"]
        )
        table_wrap.pack(fill="both", expand=True, padx=22, pady=(0, 14))

        cols = ("id", "draft_no", "customer", "phone", "total", "updated")
        self.tree = ttk.Treeview(table_wrap, columns=cols, show="headings", style="Retail.Treeview")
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


class InvoiceDetailsModal(ctk.CTkToplevel):
    """Modal viewer displaying full invoice metadata, line items, discount, round-off, and PDF actions."""

    def __init__(self, master, bill_data: dict, theme: dict, pdf_size_var: ctk.StringVar, on_print_callback):
        super().__init__(master)
        self.bill_data = bill_data
        self.t = theme
        self.pdf_size_var = pdf_size_var
        self.on_print_callback = on_print_callback

        bill_no = bill_data.get("bill_no", "Invoice")
        self.title(f"Invoice Details — {bill_no}")
        self.geometry("860x540")
        self.minsize(740, 440)
        self.configure(fg_color=theme["panel_bg"])
        self.transient(master)
        self.grab_set()

        self.update_idletasks()
        x = master.winfo_x() + (master.winfo_width() - 860) // 2
        y = master.winfo_y() + (master.winfo_height() - 540) // 2
        self.geometry(f"+{max(0, x)}+{max(0, y)}")

        # Header
        hdr = ctk.CTkFrame(self, fg_color="transparent")
        hdr.pack(fill="x", padx=20, pady=(16, 8))
        ctk.CTkLabel(
            hdr, text=f"Invoice {bill_no}", font=ctk.CTkFont(size=20, weight="bold"), text_color=theme["text"]
        ).pack(side="left")
        ctk.CTkLabel(
            hdr, text=f"Date: {bill_data.get('created_at', '-')}", font=ctk.CTkFont(size=12), text_color=theme["muted"]
        ).pack(side="right")

        # Customer & Payment meta card
        meta_card = ctk.CTkFrame(
            self, corner_radius=8, border_width=1, fg_color=theme["card_bg"], border_color=theme["card_border"]
        )
        meta_card.pack(fill="x", padx=20, pady=(0, 10))
        cust = format_product_name(str(bill_data.get("customer_name") or "Walk-in"))
        phone = bill_data.get("customer_phone") or "-"
        mode = bill_data.get("payment_mode") or "Cash"
        ctk.CTkLabel(
            meta_card,
            text=f"Customer: {cust}    |    Phone: {phone}    |    Payment: {mode}",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=theme["text"],
        ).pack(anchor="w", padx=14, pady=10)

        # Items table
        table_wrap = ctk.CTkFrame(
            self, corner_radius=8, border_width=1, fg_color=theme["tree_bg"], border_color=theme["card_border"]
        )
        table_wrap.pack(fill="both", expand=True, padx=20, pady=(0, 12))

        cols = ("name", "batch", "mrp", "qty", "disc_pct", "line_mrp_total")
        tree = ttk.Treeview(table_wrap, columns=cols, show="headings", style="Retail.Treeview")
        for col, title, w, anchor in [
            ("name", "Item Name", 280, "w"),
            ("batch", "Batch", 105, "center"),
            ("mrp", "MRP (₹)", 95, "e"),
            ("qty", "Qty", 65, "center"),
            ("disc_pct", "Disc %", 85, "e"),
            ("line_mrp_total", "Total (Qty×MRP)", 125, "e"),
        ]:
            tree.heading(col, text=title)
            tree.column(col, width=w, anchor=anchor)

        sb = ttk.Scrollbar(table_wrap, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.pack(side="left", fill="both", expand=True, padx=(4, 0), pady=4)
        sb.pack(side="right", fill="y", pady=4, padx=(0, 4))

        subtotal_mrp = 0.0
        computed_disc = 0.0
        for item in bill_data.get("items", []):
            qty = float(item.get("qty", 0) or 0)
            mrp = float(item.get("mrp", item.get("price", 0.0)) or 0.0)
            line_total = qty * mrp
            subtotal_mrp += line_total
            computed_disc += compute_item_discount_amount(item)
            qty_str = str(int(qty)) if qty.is_integer() else f"{qty:.2f}"
            disc_pct = float(item.get("discount_percent", 0.0) or 0.0)
            tree.insert(
                "",
                "end",
                values=(
                    format_product_name(str(item.get("name", ""))),
                    item.get("batch_no") or "-",
                    f"{mrp:.2f}",
                    qty_str,
                    f"{disc_pct:.1f}%",
                    f"{line_total:.2f}",
                ),
            )

        # Totals & Action bar
        raw_disc = bill_data.get("discount_total")
        discount_amt = floor_discount(raw_disc if raw_disc is not None else computed_disc)
        exact_net = subtotal_mrp - discount_amt
        grand_rounded = round_half_up(exact_net)
        round_off = round(grand_rounded - exact_net, 2)
        sign_str = "+" if round_off >= 0 else "-"

        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.pack(fill="x", padx=20, pady=(0, 16))

        ctk.CTkLabel(
            bottom,
            text=(
                f"Subtotal: ₹{subtotal_mrp:,.2f}  |  Discount: -₹{discount_amt:,}  |  "
                f"Round Off: {sign_str}₹{abs(round_off):.2f}  |  Grand Total: ₹{grand_rounded:,}"
            ),
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=theme["text"],
        ).pack(side="left")

        ctk.CTkButton(
            bottom, text="Close", width=90, height=34, corner_radius=8,
            fg_color=theme["slate"], hover_color=theme["slate_hover"],
            command=self.destroy,
        ).pack(side="right")

        ctk.CTkButton(
            bottom, text="Print / Export PDF", width=150, height=34, corner_radius=8,
            fg_color=theme["accent"], hover_color=theme["accent_hover"],
            font=ctk.CTkFont(weight="bold"), command=self._trigger_print,
        ).pack(side="right", padx=(0, 8))

    def _trigger_print(self):
        self.on_print_callback(self.bill_data)


class EditProductMasterModal(ctk.CTkToplevel):
    """Modal editor for updating product master details (Name, Brand, Default GST %, Default Discount %)."""

    def __init__(self, master, db: DatabaseManager, theme: dict, product: dict, on_saved_callback):
        super().__init__(master)
        self.db = db
        self.t = theme
        self.product = product
        self.on_saved_callback = on_saved_callback

        sku = product.get("sku") or "-"
        self.title(f"Edit Product Master — {sku}")
        self.geometry("480x360")
        self.resizable(False, False)
        self.configure(fg_color=theme["panel_bg"])
        self.transient(master)
        self.grab_set()

        self.update_idletasks()
        x = master.winfo_x() + (master.winfo_width() - 480) // 2
        y = master.winfo_y() + (master.winfo_height() - 360) // 2
        self.geometry(f"+{max(0, x)}+{max(0, y)}")

        ctk.CTkLabel(
            self,
            text=f"Edit Product Master (SKU: {sku})",
            font=ctk.CTkFont(size=18, weight="bold"),
            text_color=theme["text"],
        ).pack(anchor="w", padx=20, pady=(16, 10))

        form = ctk.CTkFrame(self, fg_color="transparent")
        form.pack(fill="both", expand=True, padx=20)
        form.grid_columnconfigure(0, weight=1)
        form.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(form, text="Product Name", font=ctk.CTkFont(weight="bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(4, 2)
        )
        self.name_entry = ctk.CTkEntry(form, height=34)
        self.name_entry.insert(0, format_product_name(str(product.get("name") or "")))
        self.name_entry.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 8))

        ctk.CTkLabel(form, text="Brand Name", font=ctk.CTkFont(weight="bold")).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(4, 2)
        )
        self.brand_entry = ctk.CTkEntry(form, height=34)
        self.brand_entry.insert(0, format_product_name(str(product.get("brand_name") or "")))
        self.brand_entry.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(0, 8))

        ctk.CTkLabel(form, text="Default GST %", font=ctk.CTkFont(weight="bold")).grid(
            row=4, column=0, sticky="w", padx=(0, 8), pady=(4, 2)
        )
        self.gst_entry = ctk.CTkEntry(form, height=34)
        self.gst_entry.insert(0, f"{float(product.get('default_gst_percent') or 0.0):.1f}")
        self.gst_entry.grid(row=5, column=0, sticky="ew", padx=(0, 8), pady=(0, 8))

        ctk.CTkLabel(form, text="Default Discount %", font=ctk.CTkFont(weight="bold")).grid(
            row=4, column=1, sticky="w", padx=(8, 0), pady=(4, 2)
        )
        self.disc_entry = ctk.CTkEntry(form, height=34)
        self.disc_entry.insert(0, f"{float(product.get('default_discount_percent') or 0.0):.1f}")
        self.disc_entry.grid(row=5, column=1, sticky="ew", padx=(8, 0), pady=(0, 8))

        btns = ctk.CTkFrame(self, fg_color="transparent")
        btns.pack(fill="x", padx=20, pady=(6, 18))
        ctk.CTkButton(
            btns, text="Save Changes", width=135, height=36,
            fg_color=theme["success"], hover_color=theme["success_hover"],
            font=ctk.CTkFont(weight="bold"), command=self.save_changes,
        ).pack(side="left", padx=(0, 10))
        ctk.CTkButton(
            btns, text="Cancel", width=95, height=36,
            fg_color=theme["slate"], hover_color=theme["slate_hover"],
            command=self.destroy,
        ).pack(side="left")

    def save_changes(self):
        name = format_product_name(self.name_entry.get())
        if not name:
            messagebox.showwarning("Missing Name", "Product name is required.", parent=self)
            return
        brand = format_product_name(self.brand_entry.get())
        try:
            gst = float(self.gst_entry.get().strip() or 0.0)
            disc = max(0.0, min(100.0, float(self.disc_entry.get().strip() or 0.0)))
        except ValueError:
            messagebox.showerror("Invalid Input", "Default GST % and Discount % must be numbers.", parent=self)
            return

        try:
            self.db.update_product_master(int(self.product["id"]), name, brand, gst, disc)
        except sqlite3.Error as exc:
            messagebox.showerror("Database Error", f"Could not update product master:\n{exc}", parent=self)
            return

        self.on_saved_callback(int(self.product["id"]))
        self.destroy()


class RetailApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Hasvika M & F")
        self.geometry("1360x820")
        self.mode_name = "light"
        self.t = THEMES[self.mode_name]
        ctk.set_appearance_mode(self.mode_name)
        ctk.set_default_color_theme("blue")

        self.db = DatabaseManager()
        self.cart: list[dict] = []
        self._pos_search_rows: dict[str, dict] = {}
        self._search_after_id: str | None = None
        self._product_master_map: dict[str, dict] = {}
        self._case_guard: set[int] = set()
        self.editing_product_id: int | None = None
        self.editing_batch_id: int | None = None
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
        self.stock_kpi_tiles: dict[str, dict] = {}

        self._build_layout()
        self._apply_app_icon()
        self.apply_theme_styles()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.show_frame("billing")
        self.after(150, self._check_autosave_on_startup)

    def _apply_app_icon(self):
        """Apply custom .ico (Windows) or .png icon to the main window."""
        ico_path = _resolve_resource_path("app.ico")
        if ico_path.exists() and sys.platform.startswith("win"):
            try:
                self.iconbitmap(str(ico_path))
            except Exception:
                pass
            try:
                self.after(200, lambda p=str(ico_path): self._safe_iconbitmap(p))
            except Exception:
                pass

        png_path = _resolve_resource_path("app.png")
        if png_path.exists():
            try:
                from tkinter import PhotoImage

                self._icon_photo = PhotoImage(file=str(png_path))
                self.iconphoto(True, self._icon_photo)
            except Exception:
                pass

    def _safe_iconbitmap(self, ico_path: str):
        try:
            if self.winfo_exists():
                self.wm_iconbitmap(ico_path)
        except Exception:
            pass

    def _bind_case_formatter(self, entry: ctk.CTkEntry, mode: str = "upper"):
        def _format(event=None):
            entry_id = id(entry)
            if entry_id in self._case_guard:
                return
            current = entry.get()
            if mode == "title":
                formatted = format_product_name(current)
                if current.endswith(" "):
                    formatted += " "
            else:
                formatted = current.upper()
            if current == formatted:
                return
            self._case_guard.add(entry_id)
            try:
                cursor_pos = entry.index("insert")
                entry.delete(0, "end")
                entry.insert(0, formatted)
                entry.icursor(min(cursor_pos, len(formatted)))
            except Exception:
                pass
            finally:
                self._case_guard.discard(entry_id)

        entry.bind("<KeyRelease>", _format, add="+")

    def _bind_uppercase(self, entry: ctk.CTkEntry):
        self._bind_case_formatter(entry, mode="upper")

    def _bind_titlecase(self, entry: ctk.CTkEntry):
        self._bind_case_formatter(entry, mode="title")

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
            self.cust_name.insert(0, "" if data["customer_name"] == "Walk-in Customer" else data["customer_name"].upper())
            self.cust_phone.delete(0, "end")
            self.cust_phone.insert(0, data.get("customer_phone") or "")
            self.render_cart()
        else:
            self.db.clear_autosave_bills()

    def _make_card(self, parent, **kwargs) -> ctk.CTkFrame:
        card = ctk.CTkFrame(
            parent,
            corner_radius=kwargs.pop("corner_radius", 6),
            border_width=kwargs.pop("border_width", 0),
            fg_color=self.t["panel_bg"],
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

        self.sidebar = ctk.CTkFrame(self, width=205, corner_radius=0)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_propagate(False)

        self.brand_label = ctk.CTkLabel(
            self.sidebar, text="Hasvika M & F", font=ctk.CTkFont(size=17, weight="bold")
        )
        self.brand_label.pack(pady=(18, 14), padx=14, anchor="w")

        nav_items = [
            ("stock_dashboard", "Dashboard"),
            ("products", "Products & Stock"),
            ("add_product", "+ Product Master"),
            ("add_batch", "+ Batch Stock"),
            ("billing", "Billing (POS)"),
            ("history", "Bill History"),
            ("expenses", "Expenses"),
            ("supplies", "Supplies"),
            ("backup", "Backup"),
        ]
        for key, label in nav_items:
            btn = ctk.CTkButton(
                self.sidebar,
                text=label,
                anchor="w",
                height=36,
                corner_radius=6,
                font=ctk.CTkFont(size=13, weight="bold"),
                command=lambda k=key: self.show_frame(k),
            )
            btn.pack(fill="x", padx=10, pady=2)
            self.nav_buttons[key] = btn

        self.theme_switch = ctk.CTkSwitch(
            self.sidebar,
            text="Dark Mode",
            font=ctk.CTkFont(size=12),
            command=self.toggle_theme,
        )
        self.theme_switch.pack(side="bottom", pady=14, padx=14, anchor="w")

        self.container = ctk.CTkFrame(self, fg_color="transparent")
        self.container.grid(row=0, column=1, sticky="nsew", padx=14, pady=12)

        self.frames = {
            "stock_dashboard": self._build_stock_dashboard_frame(),
            "products": self._build_products_frame(),
            "add_product": self._build_add_product_master_frame(),
            "add_batch": self._build_add_batch_frame(),
            "edit_product": self._build_edit_batch_frame(),
            "billing": self._build_billing_frame(),
            "history": self._build_history_frame(),
            "expenses": self._build_expenses_frame(),
            "supplies": self._build_supplies_frame(),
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
        if name == "stock_dashboard":
            self.refresh_stock_dashboard()
        elif name == "products":
            self.refresh_products()
        elif name == "add_batch":
            self.refresh_product_master_dropdown()
        elif name == "billing":
            self.refresh_billing_product_list()
        elif name == "history":
            self.refresh_history()
        elif name == "expenses":
            self.refresh_expenses()
        elif name == "supplies":
            self.refresh_supplies()

    def open_calendar_for(self, entry: ctk.CTkEntry):
        DatePickerModal(self, self.t, entry)

    def _auto_update_landed_cost(self, pr_entry, disc_entry, gst_entry, landed_entry):
        pr_raw = pr_entry.get().strip()
        if not pr_raw:
            return
        try:
            pr_val = float(pr_raw)
            disc_val = float(disc_entry.get().strip() or 0.0)
            gst_val = float(gst_entry.get().strip() or 0.0)
        except ValueError:
            return
        landed = calculate_landed_cost(pr_val, disc_val, gst_val)
        landed_entry.delete(0, "end")
        landed_entry.insert(0, f"{landed:.2f}")

    # --- Customer Billing (POS - Stock Only, No GST) ---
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
        cust_grid.grid_columnconfigure(0, weight=2)
        cust_grid.grid_columnconfigure(1, weight=1)
        cust_grid.grid_columnconfigure(2, weight=1)

        ctk.CTkLabel(cust_grid, text="Customer Name", font=ctk.CTkFont(weight="bold")).grid(
            row=0, column=0, sticky="w", padx=(0, 10), pady=(0, 4)
        )
        ctk.CTkLabel(cust_grid, text="Phone (optional)", font=ctk.CTkFont(weight="bold")).grid(
            row=0, column=1, sticky="w", padx=(0, 10), pady=(0, 4)
        )
        ctk.CTkLabel(cust_grid, text="Payment Mode", font=ctk.CTkFont(weight="bold")).grid(
            row=0, column=2, sticky="w", pady=(0, 4)
        )
        self.cust_name = ctk.CTkEntry(cust_grid, placeholder_text="WALK-IN CUSTOMER", height=36)
        self.cust_name.grid(row=1, column=0, sticky="ew", padx=(0, 10))
        self._bind_uppercase(self.cust_name)
        self.cust_phone = ctk.CTkEntry(cust_grid, placeholder_text="10-digit phone", height=36)
        self.cust_phone.grid(row=1, column=1, sticky="ew", padx=(0, 10))
        self.payment_mode_var = ctk.StringVar(value="Cash")
        self.payment_mode_menu = ctk.CTkOptionMenu(
            cust_grid, values=["Cash", "UPI", "Card"], variable=self.payment_mode_var, height=36
        )
        self.payment_mode_menu.grid(row=1, column=2, sticky="ew")

        cat_card = self._make_card(frame)
        cat_card.pack(fill="x", pady=(0, 10))
        cat_row = ctk.CTkFrame(cat_card, fg_color="transparent")
        cat_row.pack(fill="x", padx=14, pady=(10, 6))

        self.pos_search_entry = ctk.CTkEntry(
            cat_row,
            placeholder_text="Search stock (SKU, name, brand, or batch no)... Enter to add",
            height=36,
        )
        self.pos_search_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self._bind_uppercase(self.pos_search_entry)

        self.pos_qty_entry = ctk.CTkEntry(cat_row, width=65, height=36, placeholder_text="Qty")
        self.pos_qty_entry.insert(0, "1")
        self.pos_qty_entry.pack(side="left", padx=(0, 8))

        self.pos_discount_entry = ctk.CTkEntry(cat_row, width=75, height=36, placeholder_text="Disc %")
        self.pos_discount_entry.insert(0, "0")
        self.pos_discount_entry.pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            cat_row, text="+ Add to Cart", width=120, height=36,
            fg_color=t["accent"], hover_color=t["accent_hover"],
            font=ctk.CTkFont(weight="bold"), command=self.add_selected_pos_product,
        ).pack(side="left")

        results_cols = ("sku", "batch", "name", "brand", "mrp", "landed", "disc", "stock", "expiry")
        self.pos_results_tree = ttk.Treeview(cat_card, columns=results_cols, show="headings", height=3)
        self.trees.append(self.pos_results_tree)
        for col, title, w in [
            ("sku", "SKU", 80),
            ("batch", "Batch", 85),
            ("name", "Product Name", 220),
            ("brand", "Brand", 120),
            ("mrp", "MRP", 70),
            ("landed", "Landed", 70),
            ("disc", "Disc %", 65),
            ("stock", "Stock", 55),
            ("expiry", "Expiry", 90),
        ]:
            self.pos_results_tree.heading(col, text=title)
            self.pos_results_tree.column(col, width=w, anchor="w" if col in ("name", "brand") else "center")
        self.pos_results_tree.pack(fill="x", padx=14, pady=(0, 10))

        self.pos_search_entry.bind("<KeyRelease>", self.on_pos_search_key, add="+")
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
        self._bind_titlecase(self.m_name)
        self.m_amount = ctk.CTkEntry(m_row, placeholder_text="Amount (₹)", width=130, height=34)
        self.m_amount.pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            m_row, text="+ Add Manual", width=120, height=34,
            fg_color=t["accent"], hover_color=t["accent_hover"],
            font=ctk.CTkFont(weight="bold"), command=self.add_manual_item,
        ).pack(side="left")

        cart_card = self._make_card(frame)
        cart_card.pack(fill="both", expand=True, pady=(0, 10))
        cart_cols = ("name", "batch", "mrp", "landed", "qty", "discount", "total")
        self.cart_tree = ttk.Treeview(cart_card, columns=cart_cols, show="headings")
        self.trees.append(self.cart_tree)
        for col, title, w in [
            ("name", "Product Name", 285),
            ("batch", "Batch", 95),
            ("mrp", "MRP (₹)", 85),
            ("landed", "Landed (₹)", 90),
            ("qty", "Qty", 60),
            ("discount", "Discount (%)", 95),
            ("total", "Total (₹)", 105),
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
            cart_actions, text="- Qty", width=70, height=30,
            fg_color=t["slate"], hover_color=t["slate_hover"],
            command=lambda: self.adjust_cart_qty(-1),
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            cart_actions, text="+ Qty", width=70, height=30,
            fg_color=t["accent"], hover_color=t["accent_hover"],
            command=lambda: self.adjust_cart_qty(1),
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            cart_actions, text="Edit Qty...", width=90, height=30,
            fg_color=t["slate"], hover_color=t["slate_hover"],
            command=self.edit_cart_item_qty,
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            cart_actions, text="Edit Disc %...", width=105, height=30,
            fg_color=t["warning"], hover_color=t["warning_hover"],
            command=self.edit_cart_item_discount,
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            cart_actions, text="Remove Item", width=110, height=30,
            fg_color=t["danger"], hover_color=t["danger_hover"],
            command=self.remove_cart_item,
        ).pack(side="right")

        footer = ctk.CTkFrame(frame, fg_color="transparent")
        footer.pack(fill="x", pady=(2, 0))

        self.summary_label = ctk.CTkLabel(
            footer,
            text="Subtotal: ₹0.00  |  Discount: ₹0  |  Grand Total: ₹0",
            font=ctk.CTkFont(size=14, weight="bold"),
        )
        self.summary_label.pack(side="left")

        self.reprint_btn = ctk.CTkButton(
            footer, text="Print Last PDF", width=120, height=38,
            fg_color=t["slate"], hover_color=t["slate_hover"], state="disabled",
            font=ctk.CTkFont(weight="bold"), command=self.print_last_invoice,
        )
        self.reprint_btn.pack(side="right")

        ctk.CTkButton(
            footer, text="Save Bill & Export PDF", width=165, height=38,
            fg_color=t["success"], hover_color=t["success_hover"],
            font=ctk.CTkFont(weight="bold"), command=self.checkout_bill,
        ).pack(side="right", padx=(0, 8))

        self.pdf_size_var = ctk.StringVar(value="A4")
        ctk.CTkOptionMenu(
            footer, values=["A4", "A5"], variable=self.pdf_size_var, width=72, height=38
        ).pack(side="right", padx=(0, 8))

        ctk.CTkButton(
            footer, text="Resume Cart", width=115, height=38,
            fg_color=t["accent"], hover_color=t["accent_hover"],
            font=ctk.CTkFont(weight="bold"), command=self.open_resume_hold_modal,
        ).pack(side="right", padx=(0, 8))

        ctk.CTkButton(
            footer, text="Hold Cart", width=100, height=38,
            fg_color=t["warning"], hover_color=t["warning_hover"],
            font=ctk.CTkFont(weight="bold"), command=self.hold_current_bill,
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
        term = self.pos_search_entry.get().strip().upper()
        rows = self.db.get_products(search=term, limit=25, offset=0)
        self._populate_pos_results(rows)

    def _populate_pos_results(self, rows):
        self._pos_search_rows.clear()
        for iid in self.pos_results_tree.get_children():
            self.pos_results_tree.delete(iid)

        for r in rows:
            d = dict(r)
            iid = str(d["batch_id"])
            self._pos_search_rows[iid] = d
            landed = float(d.get("landed_cost", d.get("pr_rate", 0.0)) or 0.0)
            self.pos_results_tree.insert(
                "",
                "end",
                iid=iid,
                values=(
                    d.get("sku") or "-",
                    d.get("batch_no") or "-",
                    format_product_name(d["name"]),
                    format_product_name(d.get("brand_name") or "") or "-",
                    f"{float(d.get('mrp', 0.0)):.2f}",
                    f"{landed:.2f}",
                    f"{float(d.get('discount_percent', 0.0)):.1f}%",
                    d["stock"],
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

        if int(prod["stock"]) <= 0:
            messagebox.showwarning("Out of Stock", f"{prod['name']} has 0 stock.")
            return

        disc_pct = 0.0
        landed = float(prod.get("landed_cost", prod.get("pr_rate", 0.0)) or 0.0)
        stored_price = float(prod.get("price", 0.0) or 0.0)
        mrp = float(prod.get("mrp", 0.0)) or (stored_price if stored_price > 0 else landed)
        sell_rate = mrp

        batch_id = prod["batch_id"]
        for item in self.cart:
            if item.get("batch_id") == batch_id:
                item["qty"] = min(int(prod["stock"]), item["qty"] + qty_to_add)
                break
        else:
            self.cart.append(
                {
                    "id": prod["product_id"],
                    "product_id": prod["product_id"],
                    "batch_id": batch_id,
                    "name": format_product_name(prod["name"]),
                    "batch_no": prod.get("batch_no"),
                    "landed_cost": landed,
                    "pr_rate": landed,
                    "mrp": mrp,
                    "price": sell_rate,
                    "discount_percent": disc_pct,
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
        name = format_product_name(self.m_name.get())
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
                "product_id": None,
                "batch_id": None,
                "name": f"{name} (Manual)",
                "batch_no": None,
                "landed_cost": 0.0,
                "pr_rate": 0.0,
                "mrp": amount,
                "price": amount,
                "discount_percent": 0.0,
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
        batch_id = item.get("batch_id")
        if batch_id is None:
            return None
        row = self.db.conn.execute("SELECT stock FROM batches WHERE id = ?", (batch_id,)).fetchone()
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
        mrp = float(item.get("mrp", 0.0)) or float(item.get("price", 0.0))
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
        raw_discount_total = 0.0
        for idx, item in enumerate(self.cart):
            line_total = float(item["qty"]) * float(item["price"])
            disc_amt = compute_item_discount_amount(item)
            subtotal += line_total
            raw_discount_total += disc_amt
            mrp = float(item.get("mrp", 0.0))
            landed = float(item.get("landed_cost", item.get("pr_rate", 0.0)) or 0.0)
            disc = float(item.get("discount_percent", 0.0))
            self.cart_tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(
                    format_product_name(item["name"]),
                    item.get("batch_no") or "-",
                    f"{mrp:.2f}",
                    f"{landed:.2f}",
                    item["qty"],
                    f"{disc:.1f}%",
                    f"{line_total:.2f}",
                ),
            )
        discount_total = floor_discount(raw_discount_total)
        grand_total = round_half_up(subtotal - discount_total)
        self.summary_label.configure(
            text=(
                f"Subtotal: ₹{subtotal:,.2f}  |  Discount: ₹{discount_total:,}  |  "
                f"Grand Total: ₹{grand_total:,}"
            )
        )

    def hold_current_bill(self):
        if not self.cart:
            messagebox.showinfo("Empty Cart", "Add items before holding a cart.")
            return
        cust_name = (self.cust_name.get().strip() or "Walk-in Customer").upper()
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
        self.payment_mode_var.set("Cash")
        self.render_cart()
        messagebox.showinfo("Held", "Cart saved as a held draft.")

    def open_resume_hold_modal(self):
        ResumeHoldModal(self, self.db, self.t, self._on_load_held_cart)

    def _on_load_held_cart(self, hold_id: int, data: dict):
        self.active_hold_bill_id = hold_id
        self.cart = data["items"]
        self.cust_name.delete(0, "end")
        self.cust_name.insert(0, (data["customer_name"] or "").upper())
        self.cust_phone.delete(0, "end")
        self.cust_phone.insert(0, data.get("customer_phone") or "")
        self.render_cart()

    def checkout_bill(self):
        if not self.cart:
            messagebox.showinfo("Empty Cart", "Add items to the cart first.")
            return
        cust_name = (self.cust_name.get().strip() or "Walk-in Customer").upper()
        cust_phone = self.cust_phone.get().strip() or None
        payment_mode = self.payment_mode_var.get() or "Cash"
        bill_data = self.db.create_bill(cust_name, cust_phone, self.cart, payment_mode=payment_mode)
        if self.active_hold_bill_id:
            self.db.delete_bill(self.active_hold_bill_id)
            self.active_hold_bill_id = None
        if self.active_autosave_id:
            self.db.delete_bill(self.active_autosave_id)
            self.active_autosave_id = None
        self.db.clear_autosave_bills()

        paper_size = self.pdf_size_var.get() if hasattr(self, "pdf_size_var") else "A4"
        pdf_path = generate_invoice_pdf(bill_data, paper_size=paper_size)
        self.last_pdf_path = pdf_path
        self.reprint_btn.configure(state="normal")
        self.cart.clear()
        self.cust_name.delete(0, "end")
        self.cust_phone.delete(0, "end")
        self.payment_mode_var.set("Cash")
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

    # --- Stock Dashboard ---
    def _build_stock_dashboard_frame(self):
        t = self.t
        frame = ctk.CTkFrame(self.container, fg_color="transparent")

        header = ctk.CTkFrame(frame, fg_color="transparent")
        header.pack(fill="x", pady=(0, 12))
        ctk.CTkLabel(
            header, text="Product Stock Dashboard", font=ctk.CTkFont(size=22, weight="bold")
        ).pack(side="left")

        ctk.CTkButton(
            header, text="Refresh", width=95, height=34,
            fg_color=t["slate"], hover_color=t["slate_hover"],
            command=self.refresh_stock_dashboard,
        ).pack(side="right")
        ctk.CTkButton(
            header, text="+ Add Batch Stock", width=150, height=34,
            fg_color=t["success"], hover_color=t["success_hover"],
            font=ctk.CTkFont(weight="bold"), command=lambda: self.show_frame("add_batch"),
        ).pack(side="right", padx=(0, 8))
        ctk.CTkButton(
            header, text="View All Stock", width=125, height=34,
            fg_color=t["accent"], hover_color=t["accent_hover"],
            font=ctk.CTkFont(weight="bold"), command=lambda: self.show_frame("products"),
        ).pack(side="right", padx=(0, 8))

        kpi_card = self._make_card(frame)
        kpi_card.pack(fill="x", pady=(0, 12))
        kpi_grid = ctk.CTkFrame(kpi_card, fg_color="transparent")
        kpi_grid.pack(fill="x", padx=10, pady=10)
        for col in range(4):
            kpi_grid.grid_columnconfigure(col, weight=1, uniform="stock_kpi")

        tile_defs = [
            ("products", "PRODUCT MASTERS", t["kpi_sales"]),
            ("batches", "ACTIVE BATCHES", t["accent"]),
            ("units", "TOTAL STOCK QTY", t["kpi_profit"]),
            ("landed_val", "LANDED VALUE", t["kpi_expense"]),
            ("mrp_val", "MRP VALUE", t["kpi_sales"]),
            ("low_stock", "LOW STOCK (<=5)", t["kpi_expense"]),
            ("near_expiry", "EXPIRING <=30D", t["warning"]),
            ("expired", "EXPIRED BATCHES", t["kpi_net_neg"]),
        ]
        self.stock_kpi_tiles.clear()
        for idx, (key, title, color) in enumerate(tile_defs):
            tile = self._make_kpi_tile(kpi_grid, title, color)
            r, c = divmod(idx, 4)
            tile["frame"].grid(row=r, column=c, sticky="nsew", padx=5, pady=5)
            self.stock_kpi_tiles[key] = tile

        alert_card = self._make_card(frame)
        alert_card.pack(fill="both", expand=True)

        alert_hdr = ctk.CTkFrame(alert_card, fg_color="transparent")
        alert_hdr.pack(fill="x", padx=12, pady=(10, 4))
        ctk.CTkLabel(
            alert_hdr, text="Stock & Expiry Alerts", font=ctk.CTkFont(size=15, weight="bold")
        ).pack(side="left")
        ctk.CTkLabel(
            alert_hdr, text="Double-click a batch to edit stock/expiry", text_color=t["muted"]
        ).pack(side="right")

        cols = ("batch_id", "sku", "name", "batch_no", "stock", "mrp", "expiry", "alert")
        self.stock_alert_tree = ttk.Treeview(alert_card, columns=cols, show="headings")
        self.trees.append(self.stock_alert_tree)
        for col, title, w in [
            ("batch_id", "ID", 55),
            ("sku", "SKU", 95),
            ("name", "Product Name", 280),
            ("batch_no", "Batch No", 110),
            ("stock", "Stock", 75),
            ("mrp", "MRP (₹)", 95),
            ("expiry", "Expiry", 110),
            ("alert", "Alert", 130),
        ]:
            self.stock_alert_tree.heading(col, text=title)
            self.stock_alert_tree.column(col, width=w, anchor="w" if col == "name" else "center")
        self.stock_alert_tree.pack(fill="both", expand=True, padx=10, pady=(4, 10))
        self.stock_alert_tree.bind("<Double-1>", lambda e: self._open_alert_batch_for_edit())

        return frame

    def refresh_stock_dashboard(self):
        if not hasattr(self, "stock_kpi_tiles"):
            return
        t = self.t
        summary = self.db.get_stock_dashboard_summary()

        tiles = self.stock_kpi_tiles
        tiles["products"]["value"].configure(text=f"{summary['total_products']:,}")
        tiles["products"]["sub"].configure(text="Defined masters")

        tiles["batches"]["value"].configure(text=f"{summary['total_batches']:,}")
        tiles["batches"]["sub"].configure(text="Batch records")

        tiles["units"]["value"].configure(text=f"{summary['total_units']:,}")
        tiles["units"]["sub"].configure(text="Total units on hand")

        tiles["landed_val"]["value"].configure(text=f"₹{summary['stock_landed_value']:,.0f}")
        tiles["landed_val"]["sub"].configure(text="Cost basis")

        tiles["mrp_val"]["value"].configure(text=f"₹{summary['stock_mrp_value']:,.0f}")
        tiles["mrp_val"]["sub"].configure(text="Retail value")

        low_cnt = summary["low_stock_batches"]
        tiles["low_stock"]["value"].configure(
            text=f"{low_cnt:,}", text_color=t["kpi_net_neg"] if low_cnt else t["kpi_profit"]
        )
        tiles["low_stock"]["sub"].configure(text="Needs reorder")

        near_cnt = summary["near_expiry_batches"]
        tiles["near_expiry"]["value"].configure(
            text=f"{near_cnt:,}", text_color=t["warning"] if near_cnt else t["kpi_profit"]
        )
        tiles["near_expiry"]["sub"].configure(text="Next 30 days")

        exp_cnt = summary["expired_batches"]
        tiles["expired"]["value"].configure(
            text=f"{exp_cnt:,}", text_color=t["kpi_net_neg"] if exp_cnt else t["kpi_profit"]
        )
        tiles["expired"]["sub"].configure(text="Remove / return")

        for iid in self.stock_alert_tree.get_children():
            self.stock_alert_tree.delete(iid)

        for row in summary["alerts"]:
            alert_type = row["alert_type"]
            tag = "expired" if alert_type == "EXPIRED" else ("near_expiry" if alert_type == "NEAR EXPIRY" else "low")
            self.stock_alert_tree.insert(
                "",
                "end",
                values=(
                    row["batch_id"],
                    row["sku"] or "-",
                    format_product_name(row["name"]),
                    row["batch_no"] or "-",
                    row["stock"],
                    f"{float(row['mrp'] or 0.0):.2f}",
                    row["expiry_date"] or "-",
                    alert_type,
                ),
                tags=(tag,),
            )

    def _open_alert_batch_for_edit(self):
        sel = self.stock_alert_tree.selection()
        if not sel:
            return
        batch_id = int(self.stock_alert_tree.item(sel[0], "values")[0])
        row = self.db.conn.execute(
            self._batch_select_base() + " WHERE b.id = ?", (batch_id,)
        ).fetchone()
        if not row:
            return
        self.editing_batch_id = int(row["batch_id"])
        self.editing_product_id = int(row["product_id"])
        brand_display = f" | Brand: {row['brand_name']}" if row["brand_name"] else ""
        self.ep_title_label.configure(
            text=f"Product: {format_product_name(row['name'])}{brand_display} (SKU: {row['sku'] or '-'})"
        )
        self.ep_batch_no.delete(0, "end"); self.ep_batch_no.insert(0, row["batch_no"] or "")
        self.ep_pr.delete(0, "end"); self.ep_pr.insert(0, f"{float(row['pr_rate'] or 0.0):.2f}")
        self.ep_landed.delete(0, "end"); self.ep_landed.insert(0, f"{float(row['landed_cost'] or 0.0):.2f}")
        self.ep_mrp.delete(0, "end"); self.ep_mrp.insert(0, f"{float(row['mrp'] or 0.0):.2f}")
        self.ep_price.delete(0, "end"); self.ep_price.insert(0, f"{float(row['price'] or 0.0):.2f}")
        self.ep_discount.delete(0, "end"); self.ep_discount.insert(0, f"{float(row['discount_percent'] or 0.0):.1f}")
        self.ep_stock.delete(0, "end"); self.ep_stock.insert(0, str(row["stock"] or 0))
        self.ep_gst.delete(0, "end"); self.ep_gst.insert(0, f"{float(row['gst_percent'] or 0.0):.1f}")
        self.ep_expiry.delete(0, "end"); self.ep_expiry.insert(0, row["expiry_date"] or "")
        self.show_frame("edit_product")

    # --- Products & Batches Stock ---
    def _build_products_frame(self):
        t = self.t
        frame = ctk.CTkFrame(self.container, fg_color="transparent")

        header = ctk.CTkFrame(frame, fg_color="transparent")
        header.pack(fill="x", pady=(0, 12))
        ctk.CTkLabel(
            header, text="Products & Batches Stock", font=ctk.CTkFont(size=22, weight="bold")
        ).pack(side="left")

        ctk.CTkButton(
            header, text="+ Add Batch Stock", width=155, height=34,
            fg_color=t["success"], hover_color=t["success_hover"],
            font=ctk.CTkFont(weight="bold"), command=self.open_add_batch_for_selected,
        ).pack(side="right", padx=(8, 0))

        ctk.CTkButton(
            header, text="+ Product Master", width=145, height=34,
            fg_color=t["accent"], hover_color=t["accent_hover"],
            font=ctk.CTkFont(weight="bold"), command=lambda: self.show_frame("add_product"),
        ).pack(side="right", padx=(8, 0))

        self.prod_search = ctk.CTkEntry(
            header, placeholder_text="Search name, brand, SKU, batch...", width=240, height=34
        )
        self.prod_search.pack(side="right")
        self._bind_uppercase(self.prod_search)
        self.prod_search.bind("<KeyRelease>", lambda e: self.on_search_change(), add="+")

        table_card = self._make_card(frame)
        table_card.pack(fill="both", expand=True)

        cols = (
            "batch_id", "product_id", "sku", "batch_no", "name", "brand",
            "pr_rate", "landed", "mrp", "price", "disc", "stock", "gst", "expiry",
        )
        self.prod_tree = ttk.Treeview(table_card, columns=cols, show="headings")
        self.trees.append(self.prod_tree)
        for col, title, w in [
            ("batch_id", "Batch ID", 55),
            ("product_id", "Prod ID", 55),
            ("sku", "SKU", 72),
            ("batch_no", "Batch No", 80),
            ("name", "Product Name", 155),
            ("brand", "Brand", 110),
            ("pr_rate", "PR Rate", 68),
            ("landed", "Landed", 70),
            ("mrp", "MRP", 65),
            ("price", "Sell Rate", 70),
            ("disc", "Disc %", 58),
            ("stock", "Stock", 50),
            ("gst", "GST %", 50),
            ("expiry", "Expiry", 86),
        ]:
            self.prod_tree.heading(col, text=title)
            self.prod_tree.column(col, width=w, anchor="w" if col in ("name", "brand") else "center")
        self.prod_tree.pack(fill="both", expand=True, padx=6, pady=6)
        self.prod_tree.bind("<Double-1>", lambda e: self.open_edit_product_page())

        actions = ctk.CTkFrame(frame, fg_color="transparent")
        actions.pack(fill="x", pady=(10, 0))
        ctk.CTkLabel(
            actions, text="Red = Expired / Low Stock (<=5) • Amber = Expiring <=30d", text_color=t["muted"]
        ).pack(side="left")

        ctk.CTkButton(
            actions, text="Delete Batch", width=115, fg_color=t["danger"], hover_color=t["danger_hover"],
            command=self.delete_selected_product,
        ).pack(side="right", padx=(6, 0))
        ctk.CTkButton(
            actions, text="Edit Batch", width=105, fg_color=t["accent"], hover_color=t["accent_hover"],
            command=self.open_edit_product_page,
        ).pack(side="right", padx=(6, 0))
        self.next_page_btn = ctk.CTkButton(actions, text="Next >", width=75, command=self.next_page)
        self.next_page_btn.pack(side="right", padx=(14, 4))
        self.page_label = ctk.CTkLabel(actions, text="Page 1 of 1", font=ctk.CTkFont(weight="bold"))
        self.page_label.pack(side="right", padx=6)
        self.prev_page_btn = ctk.CTkButton(actions, text="< Prev", width=75, command=self.prev_page)
        self.prev_page_btn.pack(side="right")
        return frame

    # --- 1. Product Master Form ---
    def _build_add_product_master_frame(self):
        t = self.t
        frame = ctk.CTkFrame(self.container, fg_color="transparent")
        ctk.CTkLabel(
            frame, text="Product Master (Define Once)", font=ctk.CTkFont(size=22, weight="bold")
        ).pack(anchor="w", pady=(0, 4))
        ctk.CTkLabel(
            frame,
            text="Create the product here first. SKU is auto-generated and not editable.",
            font=ctk.CTkFont(size=12),
            text_color=t["muted"],
        ).pack(anchor="w", pady=(0, 12))

        card = self._make_card(frame)
        card.pack(fill="x", padx=4, pady=6, ipadx=12, ipady=16)
        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(fill="x", padx=16, pady=8)
        grid.grid_columnconfigure(0, weight=1)
        grid.grid_columnconfigure(1, weight=1)

        def field(row, col, label, placeholder="", default_value="", case_mode=None, readonly=False, colspan=1):
            ctk.CTkLabel(grid, text=label, font=ctk.CTkFont(weight="bold")).grid(
                row=row * 2, column=col, columnspan=colspan, sticky="w", padx=8, pady=(8, 2)
            )
            entry = ctk.CTkEntry(grid, height=36, placeholder_text=placeholder)
            if default_value != "":
                entry.insert(0, default_value)
            if readonly:
                entry.configure(state="readonly")
            elif case_mode == "upper":
                self._bind_uppercase(entry)
            elif case_mode == "title":
                self._bind_titlecase(entry)
            entry.grid(row=row * 2 + 1, column=col, columnspan=colspan, sticky="ew", padx=8, pady=(0, 6))
            return entry

        self.pm_sku = field(
            0, 0, "SKU (Auto-generated, Read-only)",
            placeholder="AUTO-GENERATED ON SAVE",
            default_value="AUTO-GENERATED",
            readonly=True,
        )
        self.pm_name = field(0, 1, "Product Name (Required)", "e.g. Atrift CV", case_mode="title")
        self.pm_brand = field(1, 0, "Brand Name", "e.g. Sun Pharma / Cipla", case_mode="title", colspan=2)
        self.pm_gst = field(2, 0, "Default GST % (Stock/Landed)", "0.0", default_value="0.0")
        self.pm_discount = field(2, 1, "Default Discount %", "0.0", default_value="0.0")

        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.pack(fill="x", padx=24, pady=(16, 4))
        ctk.CTkButton(
            btns, text="Save Product Master", width=175, height=38,
            fg_color=t["success"], hover_color=t["success_hover"],
            font=ctk.CTkFont(weight="bold"), command=self.save_product_master,
        ).pack(side="left", padx=(0, 10))
        ctk.CTkButton(
            btns, text="Save & Add Batch", width=160, height=38,
            fg_color=t["accent"], hover_color=t["accent_hover"],
            font=ctk.CTkFont(weight="bold"), command=lambda: self.save_product_master(go_to_batch=True),
        ).pack(side="left", padx=(0, 10))
        ctk.CTkButton(
            btns, text="Clear", width=90, height=38,
            fg_color=t["slate"], hover_color=t["slate_hover"],
            command=self.clear_product_master_form,
        ).pack(side="left", padx=(0, 10))
        ctk.CTkButton(
            btns, text="Edit Existing Master...", width=180, height=38,
            fg_color=t["warning"], hover_color=t["warning_hover"],
            command=self.open_edit_product_master_modal,
        ).pack(side="left")
        return frame

    def _set_readonly_entry(self, entry: ctk.CTkEntry, text: str):
        entry.configure(state="normal")
        entry.delete(0, "end")
        entry.insert(0, text)
        entry.configure(state="readonly")

    def clear_product_master_form(self):
        self._set_readonly_entry(self.pm_sku, "AUTO-GENERATED")
        for e in (self.pm_name, self.pm_brand, self.pm_gst, self.pm_discount):
            e.delete(0, "end")
        self.pm_gst.insert(0, "0.0")
        self.pm_discount.insert(0, "0.0")

    def save_product_master(self, go_to_batch: bool = False):
        sku = None
        name = format_product_name(self.pm_name.get())
        brand_name = format_product_name(self.pm_brand.get())
        if not name:
            messagebox.showwarning("Missing Name", "Product name is required.")
            return
        try:
            default_gst = float(self.pm_gst.get().strip() or 0.0)
            default_disc = max(0.0, min(100.0, float(self.pm_discount.get().strip() or 0.0)))
        except ValueError:
            messagebox.showerror("Invalid Input", "Default GST % and Discount % must be numbers.")
            return

        try:
            pid = self.db.create_product_master(sku, name, brand_name, default_gst, default_disc)
        except sqlite3.IntegrityError:
            messagebox.showerror("Duplicate SKU", "A product with this SKU already exists.")
            return

        saved_sku = self.db.conn.execute("SELECT sku FROM products WHERE id = ?", (pid,)).fetchone()["sku"]
        self.clear_product_master_form()
        if go_to_batch:
            self.show_frame("add_batch")
            self._select_product_in_dropdown(pid)
        else:
            messagebox.showinfo("Saved", f"Product master '{name}' saved (SKU: {saved_sku}).")

    def open_edit_product_master_modal(self, product_id: int | None = None):
        masters = [dict(r) for r in self.db.get_all_product_masters()]
        if not masters:
            messagebox.showinfo("No Products", "Create a product master first.")
            return

        target = None
        if product_id is not None:
            target = next((m for m in masters if int(m["id"]) == int(product_id)), None)
        if target is None and hasattr(self, "ab_product_var"):
            selected_label = self.ab_product_var.get()
            selected_data = self._product_master_map.get(selected_label)
            if selected_data:
                target = next((m for m in masters if int(m["id"]) == int(selected_data["id"])), None)
        if target is None:
            target = masters[0]

        def _after_save(saved_pid: int):
            self.refresh_product_master_dropdown()
            self._select_product_in_dropdown(saved_pid)
            if hasattr(self, "prod_tree"):
                self.refresh_products()
            if hasattr(self, "stock_kpi_tiles"):
                self.refresh_stock_dashboard()
            messagebox.showinfo("Updated", "Product master details updated.")

        EditProductMasterModal(self, self.db, self.t, target, _after_save)

    # --- 2. Add Batch Stock Form ---
    def _build_add_batch_frame(self):
        t = self.t
        frame = ctk.CTkFrame(self.container, fg_color="transparent")
        ctk.CTkLabel(
            frame, text="Add Batch Stock", font=ctk.CTkFont(size=22, weight="bold")
        ).pack(anchor="w", pady=(0, 4))
        ctk.CTkLabel(
            frame,
            text="Select an existing product and enter batch details. Landed Cost auto-calculates from PR Rate, Discount %, and GST %.",
            font=ctk.CTkFont(size=12),
            text_color=t["muted"],
        ).pack(anchor="w", pady=(0, 12))

        card = self._make_card(frame)
        card.pack(fill="x", padx=4, pady=6, ipadx=12, ipady=16)
        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(fill="x", padx=16, pady=8)
        grid.grid_columnconfigure(0, weight=1)
        grid.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(grid, text="Select Product (from Master)", font=ctk.CTkFont(weight="bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=8, pady=(8, 2)
        )
        prod_row = ctk.CTkFrame(grid, fg_color="transparent")
        prod_row.grid(row=1, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 6))
        self.ab_product_var = ctk.StringVar(value="")
        self.ab_product_menu = ctk.CTkOptionMenu(
            prod_row,
            variable=self.ab_product_var,
            values=["-- No products yet --"],
            height=36,
            command=self._on_batch_product_selected,
        )
        self.ab_product_menu.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(
            prod_row, text="Edit Master", width=110, height=36,
            fg_color=t["warning"], hover_color=t["warning_hover"],
            command=lambda: self.open_edit_product_master_modal(),
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            prod_row, text="+ New Product", width=130, height=36,
            fg_color=t["accent"], hover_color=t["accent_hover"],
            command=lambda: self.show_frame("add_product"),
        ).pack(side="left")

        def field(row, col, label, placeholder="", uppercase=False):
            ctk.CTkLabel(grid, text=label, font=ctk.CTkFont(weight="bold")).grid(
                row=row * 2, column=col, sticky="w", padx=8, pady=(8, 2)
            )
            entry = ctk.CTkEntry(grid, height=36, placeholder_text=placeholder)
            if uppercase:
                self._bind_uppercase(entry)
            entry.grid(row=row * 2 + 1, column=col, sticky="ew", padx=8, pady=(0, 6))
            return entry

        self.ab_batch = field(1, 0, "Batch No", "e.g. B2612A", uppercase=True)
        self.ab_stock = field(1, 1, "Opening Stock", "0")
        self.ab_pr = field(2, 0, "Purchase Rate / PR (₹)", "0.00")
        self.ab_discount = field(2, 1, "Discount %", "0.0")
        self.ab_gst = field(3, 0, "GST % (Stock/Landed)", "12.0")
        self.ab_landed = field(3, 1, "Landed Cost (₹) — Auto", "0.00")
        self.ab_mrp = field(4, 0, "MRP (₹)", "0.00")
        self.ab_price = field(4, 1, "Sell Rate (₹) — Optional", "Defaults to MRP")

        for e in (self.ab_pr, self.ab_discount, self.ab_gst):
            e.bind(
                "<KeyRelease>",
                lambda ev: self._auto_update_landed_cost(
                    self.ab_pr, self.ab_discount, self.ab_gst, self.ab_landed
                ),
                add="+",
            )

        ctk.CTkLabel(grid, text="Expiry Date (YYYY-MM-DD)", font=ctk.CTkFont(weight="bold")).grid(
            row=10, column=0, columnspan=2, sticky="w", padx=8, pady=(8, 2)
        )
        exp_row = ctk.CTkFrame(grid, fg_color="transparent")
        exp_row.grid(row=11, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 6))
        self.ab_expiry = ctk.CTkEntry(exp_row, height=36, placeholder_text="YYYY-MM-DD")
        self.ab_expiry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(
            exp_row, text="Calendar", width=110, height=36,
            fg_color=t["accent"], hover_color=t["accent_hover"],
            command=lambda: self.open_calendar_for(self.ab_expiry),
        ).pack(side="left")

        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.pack(fill="x", padx=24, pady=(14, 4))
        ctk.CTkButton(
            btns, text="Save Batch Stock", width=165, height=38,
            fg_color=t["success"], hover_color=t["success_hover"],
            font=ctk.CTkFont(weight="bold"), command=self.save_new_batch,
        ).pack(side="left", padx=(0, 10))
        ctk.CTkButton(
            btns, text="Clear", width=90, height=38,
            fg_color=t["slate"], hover_color=t["slate_hover"],
            command=self.clear_add_batch_form,
        ).pack(side="left", padx=(0, 10))
        ctk.CTkButton(
            btns, text="Back to Stock", width=120, height=38,
            fg_color=t["muted"], command=lambda: self.show_frame("products"),
        ).pack(side="left")
        return frame

    def refresh_product_master_dropdown(self):
        rows = self.db.get_all_product_masters()
        self._product_master_map.clear()
        labels: list[str] = []
        for r in rows:
            sku_part = f" [{r['sku']}]" if r["sku"] else ""
            brand_part = f" — {format_product_name(r['brand_name'])}" if r["brand_name"] else ""
            label = f"{format_product_name(r['name'])}{brand_part}{sku_part} (ID:{r['id']})"
            self._product_master_map[label] = dict(r)
            labels.append(label)

        if labels:
            self.ab_product_menu.configure(values=labels)
            if self.ab_product_var.get() not in self._product_master_map:
                self.ab_product_var.set(labels[0])
                self._on_batch_product_selected(labels[0])
        else:
            placeholder = "-- No products yet --"
            self.ab_product_menu.configure(values=[placeholder])
            self.ab_product_var.set(placeholder)

    def _select_product_in_dropdown(self, product_id: int):
        for label, data in self._product_master_map.items():
            if int(data["id"]) == int(product_id):
                self.ab_product_var.set(label)
                self._on_batch_product_selected(label)
                break

    def _on_batch_product_selected(self, label: str):
        data = self._product_master_map.get(label)
        if not data:
            return
        self.ab_gst.delete(0, "end")
        self.ab_gst.insert(0, f"{float(data['default_gst_percent']):.1f}")
        self.ab_discount.delete(0, "end")
        self.ab_discount.insert(0, f"{float(data['default_discount_percent']):.1f}")
        self._auto_update_landed_cost(self.ab_pr, self.ab_discount, self.ab_gst, self.ab_landed)

    def open_add_batch_for_selected(self):
        sel = self.prod_tree.selection()
        selected_pid = int(self.prod_tree.item(sel[0], "values")[1]) if sel else None
        self.show_frame("add_batch")
        if selected_pid is not None:
            self._select_product_in_dropdown(selected_pid)

    def clear_add_batch_form(self):
        for e in (
            self.ab_batch, self.ab_stock, self.ab_pr, self.ab_discount,
            self.ab_gst, self.ab_landed, self.ab_mrp, self.ab_price, self.ab_expiry,
        ):
            e.delete(0, "end")

    def save_new_batch(self):
        prod = self._product_master_map.get(self.ab_product_var.get())
        if not prod:
            messagebox.showwarning("No Product", "Create or select a product from Product Master first.")
            return
        parsed = self._parse_batch_entries(
            self.ab_batch, self.ab_pr, self.ab_landed, self.ab_mrp,
            self.ab_price, self.ab_discount, self.ab_stock, self.ab_gst, self.ab_expiry,
        )
        if not parsed:
            return
        self.db.upsert_batch(prod["id"], *parsed, batch_id=None)
        self.clear_add_batch_form()
        messagebox.showinfo("Saved", f"Batch added for {format_product_name(prod['name'])}.")
        self.show_frame("products")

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

        search = self.prod_search.get().strip().upper()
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
                    r["batch_id"],
                    r["product_id"],
                    r["sku"] or "-",
                    r["batch_no"] or "-",
                    format_product_name(r["name"]),
                    format_product_name(r["brand_name"]) or "-",
                    f"{float(r['pr_rate']):.2f}",
                    f"{float(r['landed_cost']):.2f}",
                    f"{float(r['mrp']):.2f}",
                    f"{float(r['price']):.2f}",
                    f"{float(r['discount_percent']):.1f}%",
                    r["stock"],
                    f"{float(r['gst_percent']):.1f}",
                    exp_str or "-",
                ),
                tags=(tag,) if tag else (),
            )

        self.page_label.configure(
            text=f"Page {self.current_page} of {self.total_pages} ({total_items} batches)"
        )
        self.prev_page_btn.configure(state="normal" if self.current_page > 1 else "disabled")
        self.next_page_btn.configure(
            state="normal" if self.current_page < self.total_pages else "disabled"
        )

    def delete_selected_product(self):
        sel = self.prod_tree.selection()
        if not sel:
            messagebox.showinfo("Select Row", "Please select a batch to delete.")
            return
        batch_id = int(self.prod_tree.item(sel[0], "values")[0])
        if messagebox.askyesno("Confirm", "Delete selected batch? Product details will be kept."):
            self.db.delete_batch(batch_id)
            self.refresh_products()

    # --- Edit Batch Page ---
    def _build_edit_batch_frame(self):
        t = self.t
        frame = ctk.CTkFrame(self.container, fg_color="transparent")
        ctk.CTkLabel(
            frame, text="Edit Batch Details", font=ctk.CTkFont(size=22, weight="bold")
        ).pack(anchor="w", pady=(0, 12))

        card = self._make_card(frame)
        card.pack(fill="x", padx=4, pady=6, ipadx=12, ipady=14)
        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(fill="x", padx=16, pady=8)
        grid.grid_columnconfigure(0, weight=1)
        grid.grid_columnconfigure(1, weight=1)

        self.ep_title_label = ctk.CTkLabel(
            grid, text="", font=ctk.CTkFont(size=14, weight="bold"), text_color=t["accent"]
        )
        self.ep_title_label.grid(row=0, column=0, columnspan=2, sticky="w", padx=8, pady=(4, 8))

        def field(row, col, label, uppercase=False):
            ctk.CTkLabel(grid, text=label, font=ctk.CTkFont(weight="bold")).grid(
                row=row * 2, column=col, sticky="w", padx=8, pady=(8, 2)
            )
            entry = ctk.CTkEntry(grid, height=36)
            if uppercase:
                self._bind_uppercase(entry)
            entry.grid(row=row * 2 + 1, column=col, sticky="ew", padx=8, pady=(0, 6))
            return entry

        self.ep_batch_no = field(1, 0, "Batch No", uppercase=True)
        self.ep_stock = field(1, 1, "Stock")
        self.ep_pr = field(2, 0, "Purchase Rate / PR (₹)")
        self.ep_discount = field(2, 1, "Discount %")
        self.ep_gst = field(3, 0, "GST % (Stock/Landed)")
        self.ep_landed = field(3, 1, "Landed Cost (₹) — Auto")
        self.ep_mrp = field(4, 0, "MRP (₹)")
        self.ep_price = field(4, 1, "Sell Rate (₹) — Optional")

        for e in (self.ep_pr, self.ep_discount, self.ep_gst):
            e.bind(
                "<KeyRelease>",
                lambda ev: self._auto_update_landed_cost(
                    self.ep_pr, self.ep_discount, self.ep_gst, self.ep_landed
                ),
                add="+",
            )

        ctk.CTkLabel(grid, text="Expiry Date (YYYY-MM-DD)", font=ctk.CTkFont(weight="bold")).grid(
            row=10, column=0, columnspan=2, sticky="w", padx=8, pady=(8, 2)
        )
        exp_row = ctk.CTkFrame(grid, fg_color="transparent")
        exp_row.grid(row=11, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 6))
        self.ep_expiry = ctk.CTkEntry(exp_row, height=36)
        self.ep_expiry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(
            exp_row, text="Calendar", width=100, height=36,
            fg_color=t["accent"], hover_color=t["accent_hover"],
            command=lambda: self.open_calendar_for(self.ep_expiry),
        ).pack(side="left")

        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.pack(fill="x", padx=24, pady=(12, 4))
        ctk.CTkButton(
            btns, text="Save Changes", fg_color=t["success"], hover_color=t["success_hover"],
            command=self.update_existing_batch,
        ).pack(side="left", padx=(0, 10))
        ctk.CTkButton(
            btns, text="Cancel", fg_color=t["slate"], hover_color=t["slate_hover"],
            command=lambda: self.show_frame("products"),
        ).pack(side="left")
        return frame

    def open_edit_product_page(self):
        sel = self.prod_tree.selection()
        if not sel:
            messagebox.showinfo("Select Row", "Please select a batch to edit.")
            return
        vals = self.prod_tree.item(sel[0], "values")
        self.editing_batch_id = int(vals[0])
        self.editing_product_id = int(vals[1])
        brand_display = f" | Brand: {vals[5]}" if vals[5] not in ("", "-", "None") else ""
        self.ep_title_label.configure(text=f"Product: {vals[4]}{brand_display} (SKU: {vals[2]})")

        self.ep_batch_no.delete(0, "end"); self.ep_batch_no.insert(0, "" if vals[3] in ("None", "-") else vals[3])
        self.ep_pr.delete(0, "end"); self.ep_pr.insert(0, vals[6])
        self.ep_landed.delete(0, "end"); self.ep_landed.insert(0, vals[7])
        self.ep_mrp.delete(0, "end"); self.ep_mrp.insert(0, vals[8])
        self.ep_price.delete(0, "end"); self.ep_price.insert(0, "" if float(vals[9] or 0) == 0 else vals[9])
        self.ep_discount.delete(0, "end"); self.ep_discount.insert(0, str(vals[10]).rstrip("%"))
        self.ep_stock.delete(0, "end"); self.ep_stock.insert(0, vals[11])
        self.ep_gst.delete(0, "end"); self.ep_gst.insert(0, vals[12])
        self.ep_expiry.delete(0, "end"); self.ep_expiry.insert(0, "" if vals[13] == "-" else vals[13])
        self.show_frame("edit_product")

    def update_existing_batch(self):
        if not self.editing_batch_id or not self.editing_product_id:
            self.show_frame("products")
            return
        parsed = self._parse_batch_entries(
            self.ep_batch_no, self.ep_pr, self.ep_landed, self.ep_mrp,
            self.ep_price, self.ep_discount, self.ep_stock, self.ep_gst, self.ep_expiry,
        )
        if not parsed:
            return
        self.db.upsert_batch(self.editing_product_id, *parsed, batch_id=self.editing_batch_id)
        self.editing_batch_id = None
        self.editing_product_id = None
        self.show_frame("products")

    def _parse_batch_entries(
        self, batch_e, pr_e, landed_e, mrp_e, price_e, disc_e, stock_e, gst_e, exp_e
    ):
        batch_no = (batch_e.get().strip() or "DEFAULT").upper()
        exp_raw = exp_e.get().strip()
        expiry_date = None
        if exp_raw:
            try:
                expiry_date = date.fromisoformat(exp_raw).isoformat()
            except ValueError:
                messagebox.showerror("Invalid Date", "Expiry date must be YYYY-MM-DD.")
                return None
        try:
            pr_rate = float(pr_e.get().strip() or 0.0)
            discount_percent = max(0.0, min(100.0, float(disc_e.get().strip() or 0.0)))
            gst_percent = float(gst_e.get().strip() or 0.0)
            landed_raw = landed_e.get().strip()
            landed_cost = (
                float(landed_raw)
                if landed_raw
                else calculate_landed_cost(pr_rate, discount_percent, gst_percent)
            )
            mrp = float(mrp_e.get().strip() or 0.0)
            price_raw = price_e.get().strip()
            if price_raw:
                price = float(price_raw)
                if price == 0.0:
                    price = mrp if mrp > 0 else landed_cost
            else:
                price = mrp if mrp > 0 else landed_cost
            stock = int(stock_e.get().strip() or 0)
        except ValueError:
            messagebox.showerror(
                "Invalid Input",
                "Check numeric fields (PR Rate, Landed Cost, MRP, Sell Rate, Discount %, Stock, GST %).",
            )
            return None
        return (batch_no, pr_rate, landed_cost, mrp, price, discount_percent, stock, gst_percent, expiry_date)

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
            body, text=title, font=ctk.CTkFont(size=11, weight="bold"), text_color=self.t["muted"]
        )
        lbl_title.pack(anchor="w")

        lbl_val = ctk.CTkLabel(
            body, text="₹0", font=ctk.CTkFont(size=16, weight="bold"), text_color=accent_color
        )
        lbl_val.pack(anchor="w")

        lbl_sub = ctk.CTkLabel(
            body, text="", font=ctk.CTkFont(size=11), text_color=self.t["muted"]
        )
        lbl_sub.pack(anchor="w")

        return {"frame": tile, "stripe": stripe, "title": lbl_title, "value": lbl_val, "sub": lbl_sub}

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
        self._bind_uppercase(self.hist_search)
        self.hist_search.bind("<KeyRelease>", lambda e: self.on_hist_search_change(), add="+")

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

        cols = ("id", "bill_no", "customer", "phone", "subtotal", "discount", "total", "profit", "date")
        self.hist_tree = ttk.Treeview(table_card, columns=cols, show="headings")
        self.trees.append(self.hist_tree)
        for col, title, w in [
            ("id", "ID", 45),
            ("bill_no", "Invoice No", 150),
            ("customer", "Customer", 175),
            ("phone", "Phone", 115),
            ("subtotal", "Subtotal", 95),
            ("discount", "Discount", 90),
            ("total", "Grand Total", 100),
            ("profit", "Profit (₹)", 100),
            ("date", "Date & Time", 155),
        ]:
            self.hist_tree.heading(col, text=title)
            self.hist_tree.column(col, width=w, anchor="center")
        self.hist_tree.pack(fill="both", expand=True, padx=6, pady=6)
        self.hist_tree.bind("<Double-1>", lambda e: self.view_selected_bill())

        bottom = ctk.CTkFrame(frame, fg_color="transparent")
        bottom.pack(fill="x", pady=(10, 0))
        ctk.CTkButton(
            bottom, text="Export Bills CSV", width=150, fg_color=t["accent"], hover_color=t["accent_hover"],
            command=self.export_bills_csv,
        ).pack(side="left")
        ctk.CTkButton(
            bottom, text="Reprint Selected PDF", width=170, command=self.reprint_selected_bill
        ).pack(side="right")
        ctk.CTkButton(
            bottom, text="View Details", width=125, fg_color=t["accent"], hover_color=t["accent_hover"],
            command=self.view_selected_bill,
        ).pack(side="right", padx=(0, 8))

        self.hist_next_btn = ctk.CTkButton(bottom, text="Next >", width=75, command=self.hist_next_page)
        self.hist_next_btn.pack(side="right", padx=(14, 4))
        self.hist_page_label = ctk.CTkLabel(bottom, text="Page 1 of 1", font=ctk.CTkFont(weight="bold"))
        self.hist_page_label.pack(side="right", padx=6)
        self.hist_prev_btn = ctk.CTkButton(bottom, text="< Prev", width=75, command=self.hist_prev_page)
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
        self.kpi_tiles["today_profit"]["sub"].configure(text="Sell − Landed margin")
        self.kpi_tiles["month_sales"]["value"].configure(text=f"₹{summary['month_sales']:,}")
        self.kpi_tiles["month_sales"]["sub"].configure(text=f"Net: ₹{summary['net_month']:,}")
        self.kpi_tiles["month_profit"]["value"].configure(text=f"₹{summary['month_profit']:,}")
        self.kpi_tiles["month_profit"]["sub"].configure(text="Before expenses")
        self.kpi_tiles["expenses"]["value"].configure(text=f"₹{summary['month_expenses']:,}")
        self.kpi_tiles["expenses"]["sub"].configure(text="Logged this month")
        self.kpi_tiles["net_profit"]["stripe"].configure(fg_color=net_color)
        self.kpi_tiles["net_profit"]["value"].configure(text=f"₹{net_profit:,}", text_color=net_color)
        self.kpi_tiles["net_profit"]["sub"].configure(text="Month profit − expenses")

        search = self.hist_search.get().strip().upper()
        total_bills = self.db.count_bills(search)
        self.hist_total_pages = max(1, (total_bills + self.hist_page_size - 1) // self.hist_page_size)
        if self.hist_current_page > self.hist_total_pages:
            self.hist_current_page = self.hist_total_pages

        offset = (self.hist_current_page - 1) * self.hist_page_size

        for iid in self.hist_tree.get_children():
            self.hist_tree.delete(iid)
        for b in self.db.get_bills(search, limit=self.hist_page_size, offset=offset):
            b_keys = b.keys()
            disc_val = floor_discount(b["discount_total"]) if "discount_total" in b_keys and b["discount_total"] is not None else 0
            self.hist_tree.insert(
                "",
                "end",
                values=(
                    b["id"], b["bill_no"], b["customer_name"], b["customer_phone"] or "-",
                    f"{b['subtotal']:.2f}", f"{disc_val}",
                    f"{b['grand_total']:,}", f"{float(b['profit']):.2f}", b["created_at"],
                ),
            )

        self.hist_page_label.configure(
            text=f"Page {self.hist_current_page} of {self.hist_total_pages} ({total_bills} bills)"
        )
        self.hist_prev_btn.configure(state="normal" if self.hist_current_page > 1 else "disabled")
        self.hist_next_btn.configure(
            state="normal" if self.hist_current_page < self.hist_total_pages else "disabled"
        )

    def view_selected_bill(self):
        sel = self.hist_tree.selection()
        if not sel:
            messagebox.showinfo("Select Invoice", "Select an invoice row to view details.")
            return
        bill_id = int(self.hist_tree.item(sel[0], "values")[0])
        data = self.db.get_bill_with_items(bill_id)
        if not data:
            messagebox.showwarning("Not Found", "Could not load invoice details.")
            return

        def _print_bill(bill_dict: dict):
            paper_size = self.pdf_size_var.get() if hasattr(self, "pdf_size_var") else "A4"
            pdf_path = generate_invoice_pdf(bill_dict, paper_size=paper_size)
            self.last_pdf_path = pdf_path
            self.reprint_btn.configure(state="normal")
            try:
                print_pdf(pdf_path)
            except FileNotFoundError as exc:
                messagebox.showerror("Missing PDF", str(exc))
            except Exception as exc:
                messagebox.showerror("Print Error", f"Could not print {pdf_path.name}:\n{exc}")

        InvoiceDetailsModal(self, data, self.t, self.pdf_size_var, _print_bill)

    def reprint_selected_bill(self):
        sel = self.hist_tree.selection()
        if not sel:
            return
        bill_id = int(self.hist_tree.item(sel[0], "values")[0])
        data = self.db.get_bill_with_items(bill_id)
        if not data:
            return
        paper_size = self.pdf_size_var.get() if hasattr(self, "pdf_size_var") else "A4"
        pdf_path = generate_invoice_pdf(data, paper_size=paper_size)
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
        rows = self.db.get_bills(self.hist_search.get().strip().upper())
        with out.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(
                ["bill_no", "customer_name", "customer_phone", "subtotal", "discount_total", "grand_total", "profit", "created_at"]
            )
            for r in rows:
                r_keys = r.keys()
                disc_val = floor_discount(r["discount_total"]) if "discount_total" in r_keys and r["discount_total"] is not None else 0
                writer.writerow(
                    [r["bill_no"], r["customer_name"], r["customer_phone"] or "", r["subtotal"], disc_val, r["grand_total"], round(float(r["profit"]), 2), r["created_at"]]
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
        self._bind_uppercase(self.exp_search)
        self.exp_search.bind("<KeyRelease>", lambda e: self.on_exp_search_change(), add="+")

        form = self._make_card(frame)
        form.pack(fill="x", pady=(0, 12), ipady=6)
        self.exp_title = ctk.CTkEntry(form, placeholder_text="Title", width=220)
        self.exp_title.pack(side="left", padx=6, pady=8)
        self._bind_uppercase(self.exp_title)
        self.exp_cat = ctk.CTkEntry(form, placeholder_text="Category", width=150)
        self.exp_cat.pack(side="left", padx=6)
        self._bind_uppercase(self.exp_cat)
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

        self.exp_next_btn = ctk.CTkButton(bottom, text="Next >", width=75, command=self.exp_next_page)
        self.exp_next_btn.pack(side="right", padx=(14, 10))
        self.exp_page_label = ctk.CTkLabel(bottom, text="Page 1 of 1", font=ctk.CTkFont(weight="bold"))
        self.exp_page_label.pack(side="right", padx=6)
        self.exp_prev_btn = ctk.CTkButton(bottom, text="< Prev", width=75, command=self.exp_prev_page)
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
        search = self.exp_search.get().strip().upper()
        total_expenses = self.db.count_expenses(search)
        self.exp_total_pages = max(1, (total_expenses + self.exp_page_size - 1) // self.exp_page_size)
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
        title = self.exp_title.get().strip().upper()
        cat = (self.exp_cat.get().strip() or "General").upper()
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

    # --- Supplies / Consumables Stock (Logs Purchase to Expenses) ---
    def _build_supplies_frame(self):
        t = self.t
        frame = ctk.CTkFrame(self.container, fg_color="transparent")

        top = ctk.CTkFrame(frame, fg_color="transparent")
        top.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(
            top, text="Supplies & Consumables Stock", font=ctk.CTkFont(size=22, weight="bold")
        ).pack(side="left")

        self.sup_search = ctk.CTkEntry(
            top, placeholder_text="Search A4 paper, photo paper, lamination...", width=280, height=34
        )
        self.sup_search.pack(side="right")
        self._bind_uppercase(self.sup_search)
        self.sup_search.bind("<KeyRelease>", lambda e: self.refresh_supplies(), add="+")

        # Add / Define Supply Item card
        add_card = self._make_card(frame)
        add_card.pack(fill="x", pady=(0, 10), ipady=6)
        self.sup_name = ctk.CTkEntry(add_card, placeholder_text="Item (e.g. A4 PAPER BUNDLE)", width=250)
        self.sup_name.pack(side="left", padx=6, pady=8)
        self._bind_uppercase(self.sup_name)
        self.sup_unit = ctk.CTkEntry(add_card, placeholder_text="Unit (Bundle/Box/Pack)", width=155)
        self.sup_unit.insert(0, "Bundle")
        self.sup_unit.pack(side="left", padx=6)
        self.sup_reorder = ctk.CTkEntry(add_card, placeholder_text="Reorder At", width=105)
        self.sup_reorder.insert(0, "1")
        self.sup_reorder.pack(side="left", padx=6)
        ctk.CTkButton(
            add_card, text="+ Add Supply", fg_color=t["accent"], hover_color=t["accent_hover"],
            command=self.add_supply_item,
        ).pack(side="left", padx=6)

        # Purchase & Log Expense card
        pur_card = self._make_card(frame)
        pur_card.pack(fill="x", pady=(0, 10), ipady=6)
        self.sup_pur_qty = ctk.CTkEntry(pur_card, placeholder_text="Qty Bought", width=110)
        self.sup_pur_qty.pack(side="left", padx=6, pady=8)
        self.sup_pur_amt = ctk.CTkEntry(pur_card, placeholder_text="Total Cost (₹)", width=130)
        self.sup_pur_amt.pack(side="left", padx=6)
        self.sup_pur_date = ctk.CTkEntry(pur_card, placeholder_text="YYYY-MM-DD", width=120)
        self.sup_pur_date.insert(0, date.today().isoformat())
        self.sup_pur_date.pack(side="left", padx=4)
        ctk.CTkButton(
            pur_card, text="Cal", width=48, fg_color=t["slate"],
            command=lambda: self.open_calendar_for(self.sup_pur_date),
        ).pack(side="left", padx=(0, 6))
        self.sup_pur_notes = ctk.CTkEntry(pur_card, placeholder_text="Vendor / Notes (optional)", width=210)
        self.sup_pur_notes.pack(side="left", padx=6)
        ctk.CTkButton(
            pur_card, text="Log Purchase & Expense", fg_color=t["success"], hover_color=t["success_hover"],
            font=ctk.CTkFont(weight="bold"), command=self.log_supply_purchase,
        ).pack(side="left", padx=6)

        table_card = self._make_card(frame)
        table_card.pack(fill="both", expand=True)
        cols = ("id", "name", "unit", "stock", "reorder", "last_rate", "status")
        self.sup_tree = ttk.Treeview(table_card, columns=cols, show="headings")
        self.trees.append(self.sup_tree)
        for col, title, w in [
            ("id", "ID", 50),
            ("name", "Supply Item", 280),
            ("unit", "Unit", 100),
            ("stock", "In Stock", 95),
            ("reorder", "Reorder At", 95),
            ("last_rate", "Last Rate (₹)", 115),
            ("status", "Status", 110),
        ]:
            self.sup_tree.heading(col, text=title)
            self.sup_tree.column(col, width=w, anchor="w" if col == "name" else "center")
        self.sup_tree.pack(fill="both", expand=True, padx=6, pady=6)

        bottom = ctk.CTkFrame(frame, fg_color="transparent")
        bottom.pack(fill="x", pady=(10, 0))
        ctk.CTkLabel(
            bottom, text="Purchases automatically post to Expenses under category SUPPLIES.", text_color=t["muted"]
        ).pack(side="left")
        ctk.CTkButton(
            bottom, text="Delete Item", fg_color=t["danger"], hover_color=t["danger_hover"],
            command=self.delete_supply_item,
        ).pack(side="right")
        ctk.CTkButton(
            bottom, text="Use Qty...", fg_color=t["warning"], hover_color=t["warning_hover"],
            command=self.use_supply_qty,
        ).pack(side="right", padx=(0, 8))
        return frame

    def refresh_supplies(self):
        if not hasattr(self, "sup_tree"):
            return
        for iid in self.sup_tree.get_children():
            self.sup_tree.delete(iid)
        search = self.sup_search.get().strip().upper()
        for s in self.db.get_supplies(search):
            stock = float(s["stock"] or 0.0)
            reorder = float(s["reorder_level"] or 0.0)
            is_low = stock <= reorder
            tag = "low" if is_low else ""
            status = "LOW / REORDER" if is_low else "OK"
            self.sup_tree.insert(
                "",
                "end",
                values=(
                    s["id"], s["name"], s["unit"],
                    f"{stock:g}", f"{reorder:g}", f"{float(s['last_rate'] or 0.0):.2f}", status,
                ),
                tags=(tag,) if tag else (),
            )

    def add_supply_item(self):
        name = self.sup_name.get().strip().upper()
        if not name:
            messagebox.showwarning("Missing Name", "Enter a supply item name (e.g. A4 PAPER BUNDLE).")
            return
        unit = self.sup_unit.get().strip() or "Bundle"
        try:
            reorder = max(0.0, float(self.sup_reorder.get().strip() or 1.0))
        except ValueError:
            messagebox.showerror("Invalid Input", "Reorder level must be a number.")
            return
        self.db.upsert_supply(name, unit, reorder)
        self.sup_name.delete(0, "end")
        self.refresh_supplies()

    def log_supply_purchase(self):
        sel = self.sup_tree.selection()
        if not sel:
            messagebox.showinfo("Select Supply", "Select a supply item first.")
            return
        supply_id = int(self.sup_tree.item(sel[0], "values")[0])
        try:
            qty = float(self.sup_pur_qty.get().strip())
            amt = float(self.sup_pur_amt.get().strip())
            if qty <= 0 or amt <= 0:
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid Input", "Enter valid positive Qty Bought and Total Cost.")
            return
        p_date = self.sup_pur_date.get().strip() or date.today().isoformat()
        notes = self.sup_pur_notes.get().strip()
        self.db.purchase_supply(supply_id, qty, amt, p_date, notes)
        self.sup_pur_qty.delete(0, "end")
        self.sup_pur_amt.delete(0, "end")
        self.sup_pur_notes.delete(0, "end")
        self.refresh_supplies()
        messagebox.showinfo("Logged", "Purchase added to stock and logged to Expenses (SUPPLIES).")

    def use_supply_qty(self):
        sel = self.sup_tree.selection()
        if not sel:
            messagebox.showinfo("Select Supply", "Select a supply item first.")
            return
        vals = self.sup_tree.item(sel[0], "values")
        supply_id = int(vals[0])
        used = simpledialog.askfloat(
            "Use Supply", f"Quantity used for {vals[1]} ({vals[2]}):", minvalue=0.1, parent=self
        )
        if used is None:
            return
        self.db.use_supply(supply_id, used)
        self.refresh_supplies()

    def delete_supply_item(self):
        sel = self.sup_tree.selection()
        if not sel:
            return
        if messagebox.askyesno("Confirm", "Delete selected supply item?"):
            self.db.delete_supply(int(self.sup_tree.item(sel[0], "values")[0]))
            self.refresh_supplies()

    # --- DB Backup & Safety ---
    def _build_backup_frame(self):
        t = self.t
        frame = ctk.CTkFrame(self.container, fg_color="transparent")
        ctk.CTkLabel(
            frame, text="DB Backup & Safety (SQLite WAL)", font=ctk.CTkFont(size=22, weight="bold")
        ).pack(anchor="w", pady=(0, 12))

        card = self._make_card(frame)
        card.pack(fill="x", padx=4, pady=8, ipadx=16, ipady=16)
        ctk.CTkLabel(card, text=f"Active Database: {DB_PATH}", font=ctk.CTkFont(size=13)).pack(
            anchor="w", padx=16, pady=(4, 14)
        )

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
            cust_name = (self.cust_name.get().strip() or "Walk-in Customer").upper()
            cust_phone = self.cust_phone.get().strip() or None
            try:
                self.db.save_held_bill(
                    cust_name, cust_phone, self.cart, bill_id=self.active_autosave_id, status="AUTOSAVE"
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
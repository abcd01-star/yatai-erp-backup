# -*- coding: utf-8 -*-
"""
亞鈦五金有限公司 進銷存＋內帳系統
Python 3 標準函式庫 only（http.server + sqlite3 + hashlib），零外部相依。
啟動：python app.py  →  http://127.0.0.1:8765
資料庫：同目錄 data.db；每日自動備份到 backup/（保留最近 30 份）。
"""
import hashlib
import hmac
import html
import io
import csv
import json
import os
import re
import secrets
import shutil
import sqlite3
import mimetypes
import uuid
import zipfile
import threading
import webbrowser
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, quote

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "data.db")
BACKUP_DIR = os.path.join(BASE_DIR, "backup")
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
EXPORT_DIR = os.path.join(BASE_DIR, "customer-app-export")
PORT = 8765

COMPANY = "亞鈦五金有限公司"
COMPANY_ADDR = "新北市土城區亞洲路108巷12號"
COMPANY_TEL = "(02)2269-4909"

ROLES = {
    "admin": "管理員",
    "accounting": "會計",
    "production": "生管",
    "general": "一般",
}

DEFAULT_CATEGORIES = [
    "有頭內六角螺絲", "外六角螺絲", "盤頭螺絲", "盤頭B", "薄頭（I頭十字）螺絲",
    "傘頭螺絲", "六角子母銅柱", "六角雙母銅柱", "熱熔銅柱", "客戶訂製品",
]

# 運費級距預設值：參考公開文章整理的大榮貨運計價行情（非官方定價），可在設定頁修改。
DEFAULT_FREIGHT = [
    (5, 120), (10, 150), (20, 180), (30, 250),
    (50, 350), (100, 500), (200, 700), (99999, 1000),
]

# 預建帳號：(帳號, 預設密碼, 顯示名稱, 角色) —— 首次登入後請立即改密碼
DEFAULT_USERS = [
    ("admin", "admin123", "管理員（老闆）", "admin"),
    ("jiang", "jiang123", "蔣可欣", "accounting"),
    ("hu", "hu123", "胡姵宇", "production"),
    ("long", "long123", "龍夏", "general"),
]

DEFAULT_EMPLOYEES = [
    ("蔣可欣", "會計"),
    ("胡姵宇", "生管"),
    ("龍夏", "作業員"),
]

DEFAULT_LOANS = ["玉山銀行", "永豐銀行"]


# ---------------------------------------------------------------- 資料庫
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL,
  pw_hash TEXT NOT NULL, salt TEXT NOT NULL,
  display_name TEXT, role TEXT NOT NULL, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS sessions(
  token TEXT PRIMARY KEY, user_id INTEGER NOT NULL, created_at TEXT);
CREATE TABLE IF NOT EXISTS categories(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, sort INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS suppliers(
  id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
  contact TEXT, phone TEXT, pay_days INTEGER DEFAULT 30, note TEXT);
CREATE TABLE IF NOT EXISTS customers(
  id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
  contact TEXT, phone TEXT, address TEXT, pay_days INTEGER DEFAULT 30, note TEXT,
  email TEXT, remind_enabled INTEGER DEFAULT 1, manual_interval_days INTEGER,
  remind_tolerance_days INTEGER DEFAULT 7, contact_pause_days INTEGER DEFAULT 14,
  pause_until TEXT, last_contacted_date TEXT);
CREATE TABLE IF NOT EXISTS items(
  id INTEGER PRIMARY KEY, category_id INTEGER, our_code TEXT, cust_code TEXT,
  name TEXT, spec TEXT, material TEXT, heat TEXT, plating TEXT,
  h_size TEXT, m_thread TEXT, body_len TEXT, ext_len TEXT,
  outer_dia TEXT, inner_thread TEXT,
  buy_price REAL DEFAULT 0, sell_price REAL DEFAULT 0,
  unit_weight_g REAL DEFAULT 0, safety_stock INTEGER DEFAULT 0,
  supplier_code TEXT, stock INTEGER DEFAULT 0, outsource_stock INTEGER DEFAULT 0,
  photo TEXT, dimension_image TEXT, web_price REAL, app_listed INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS purchase_orders(
  id INTEGER PRIMARY KEY, po_no TEXT, supplier_code TEXT, order_date TEXT,
  expect_date TEXT, status TEXT DEFAULT '未進料', note TEXT, created_by TEXT);
CREATE TABLE IF NOT EXISTS po_items(
  id INTEGER PRIMARY KEY, po_id INTEGER, item_id INTEGER,
  qty INTEGER, price REAL, received_qty INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS receipts(
  id INTEGER PRIMARY KEY, po_id INTEGER, supplier_code TEXT, item_id INTEGER,
  qty INTEGER, price REAL, recv_date TEXT, closing_month TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS payables(
  id INTEGER PRIMARY KEY, supplier_code TEXT, source_type TEXT, source_id INTEGER,
  amount REAL, closing_month TEXT, due_month TEXT,
  paid_amount REAL DEFAULT 0, created_date TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS payable_payments(
  id INTEGER PRIMARY KEY, payable_id INTEGER, pay_date TEXT, amount REAL);
CREATE TABLE IF NOT EXISTS outsource(
  id INTEGER PRIMARY KEY, item_id INTEGER, factory_code TEXT, factory_name TEXT,
  qty_out INTEGER, out_date TEXT, qty_back INTEGER DEFAULT 0, back_date TEXT,
  fee REAL DEFAULT 0, status TEXT DEFAULT '加工中', note TEXT);
CREATE TABLE IF NOT EXISTS shipments(
  id INTEGER PRIMARY KEY, ship_no TEXT, customer_code TEXT, ship_date TEXT,
  closing_month TEXT, freight REAL DEFAULT 0, goods_amount REAL DEFAULT 0,
  total_amount REAL DEFAULT 0, total_cost REAL DEFAULT 0,
  total_profit REAL DEFAULT 0, total_weight_g REAL DEFAULT 0,
  note TEXT, created_by TEXT);
CREATE TABLE IF NOT EXISTS shipment_items(
  id INTEGER PRIMARY KEY, shipment_id INTEGER, item_id INTEGER,
  qty INTEGER, price REAL, cost_price REAL, weight_g REAL);
CREATE TABLE IF NOT EXISTS receivables(
  id INTEGER PRIMARY KEY, customer_code TEXT, shipment_id INTEGER,
  amount REAL, closing_month TEXT, due_month TEXT,
  received_amount REAL DEFAULT 0, created_date TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS receivable_payments(
  id INTEGER PRIMARY KEY, receivable_id INTEGER, pay_date TEXT, amount REAL);
CREATE TABLE IF NOT EXISTS stock_moves(
  id INTEGER PRIMARY KEY, item_id INTEGER, move_type TEXT, qty INTEGER,
  ref_type TEXT, ref_id INTEGER, move_date TEXT, note TEXT, created_by TEXT);
CREATE TABLE IF NOT EXISTS employees(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, title TEXT, hire_date TEXT,
  base_salary REAL DEFAULT 0, position_bonus REAL DEFAULT 0,
  position_allowance REAL DEFAULT 0, lunch_allowance REAL DEFAULT 0,
  labor_insurance REAL DEFAULT 0, health_insurance REAL DEFAULT 0,
  active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS loans(
  id INTEGER PRIMARY KEY, bank TEXT, monthly_amount REAL DEFAULT 0,
  pay_day INTEGER DEFAULT 1, start_date TEXT, end_date TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS expenses(
  id INTEGER PRIMARY KEY, exp_date TEXT, category TEXT, amount REAL, note TEXT);
CREATE TABLE IF NOT EXISTS leaves(
  id INTEGER PRIMARY KEY, employee_id INTEGER, leave_type TEXT,
  start_date TEXT, days REAL, note TEXT);
CREATE TABLE IF NOT EXISTS freight_rates(
  id INTEGER PRIMARY KEY, max_weight_kg REAL, fee REAL, sort INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS customer_orders(
  id INTEGER PRIMARY KEY, order_no TEXT, customer_code TEXT, order_date TEXT,
  status TEXT DEFAULT '未出貨', note TEXT, created_by TEXT, shipment_id INTEGER);
CREATE TABLE IF NOT EXISTS customer_order_items(
  id INTEGER PRIMARY KEY, order_id INTEGER, item_id INTEGER,
  qty INTEGER, price REAL);
CREATE TABLE IF NOT EXISTS customer_contact_logs(
  id INTEGER PRIMARY KEY, customer_code TEXT, log_type TEXT, log_date TEXT,
  detail TEXT, created_by TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
"""


def hash_password(password, salt=None):
    if salt is None:
        salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                             bytes.fromhex(salt), 120000)
    return dk.hex(), salt


def check_password(password, pw_hash, salt):
    dk, _ = hash_password(password, salt)
    return hmac.compare_digest(dk, pw_hash)


def _add_column(conn, table, column, decl):
    cols = [r[1] for r in conn.execute("PRAGMA table_info(%s)" % table)]
    if column not in cols:
        conn.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, column, decl))


def migrate_db(conn):
    """舊版 data.db 自動升級：只新增欄位/新表，不動既有資料。"""
    for col, decl in [
            ("email", "TEXT"), ("remind_enabled", "INTEGER DEFAULT 1"),
            ("manual_interval_days", "INTEGER"),
            ("remind_tolerance_days", "INTEGER DEFAULT 7"),
            ("contact_pause_days", "INTEGER DEFAULT 14"),
            ("pause_until", "TEXT"), ("last_contacted_date", "TEXT")]:
        _add_column(conn, "customers", col, decl)
    conn.execute(
        "UPDATE customers SET remind_enabled=1 WHERE remind_enabled IS NULL")
    conn.execute(
        "UPDATE customers SET remind_tolerance_days=7 "
        "WHERE remind_tolerance_days IS NULL")
    conn.execute(
        "UPDATE customers SET contact_pause_days=14 "
        "WHERE contact_pause_days IS NULL")
    for col, decl in [("photo", "TEXT"), ("dimension_image", "TEXT"),
                      ("web_price", "REAL"),
                      ("app_listed", "INTEGER DEFAULT 1")]:
        _add_column(conn, "items", col, decl)
    conn.execute("UPDATE items SET app_listed=1 WHERE app_listed IS NULL")


def init_db():
    conn = db()
    conn.executescript(SCHEMA)
    migrate_db(conn)
    if conn.execute("SELECT COUNT(*) c FROM users").fetchone()["c"] == 0:
        for username, pw, name, role in DEFAULT_USERS:
            h, s = hash_password(pw)
            conn.execute(
                "INSERT INTO users(username,pw_hash,salt,display_name,role) VALUES(?,?,?,?,?)",
                (username, h, s, name, role))
    if conn.execute("SELECT COUNT(*) c FROM categories").fetchone()["c"] == 0:
        for i, name in enumerate(DEFAULT_CATEGORIES):
            conn.execute("INSERT INTO categories(name,sort) VALUES(?,?)", (name, i))
    if conn.execute("SELECT COUNT(*) c FROM employees").fetchone()["c"] == 0:
        for name, title in DEFAULT_EMPLOYEES:
            conn.execute("INSERT INTO employees(name,title) VALUES(?,?)", (name, title))
    if conn.execute("SELECT COUNT(*) c FROM loans").fetchone()["c"] == 0:
        for bank in DEFAULT_LOANS:
            conn.execute("INSERT INTO loans(bank) VALUES(?)", (bank,))
    if conn.execute("SELECT COUNT(*) c FROM freight_rates").fetchone()["c"] == 0:
        for i, (w, fee) in enumerate(DEFAULT_FREIGHT):
            conn.execute("INSERT INTO freight_rates(max_weight_kg,fee,sort) VALUES(?,?,?)",
                         (w, fee, i))
    conn.commit()
    conn.close()


def daily_backup():
    """每天備份一份 data.db 到 backup/，保留最近 30 份。"""
    try:
        os.makedirs(BACKUP_DIR, exist_ok=True)
        today = date.today().strftime("%Y%m%d")
        dest = os.path.join(BACKUP_DIR, "data-%s.db" % today)
        if not os.path.exists(dest) and os.path.exists(DB_PATH):
            src = sqlite3.connect(DB_PATH)
            dst = sqlite3.connect(dest)
            with dst:
                src.backup(dst)
            dst.close()
            src.close()
        files = sorted(f for f in os.listdir(BACKUP_DIR)
                       if f.startswith("data-") and f.endswith(".db"))
        for old in files[:-30]:
            os.remove(os.path.join(BACKUP_DIR, old))
    except Exception as e:  # 備份失敗不影響系統運作
        print("備份失敗：", e)


# ---------------------------------------------------------------- 日期/金額工具
def today_str():
    return date.today().isoformat()


def parse_date(s):
    return datetime.strptime(s, "%Y-%m-%d").date()


def closing_month(d):
    """每月25號關帳：25號（含）以前算當月，26號以後算次月。回傳 'YYYY-MM'。"""
    if isinstance(d, str):
        d = parse_date(d)
    y, m = d.year, d.month
    if d.day >= 26:
        m += 1
        if m > 12:
            m = 1
            y += 1
    return "%04d-%02d" % (y, m)


def add_months(ym, n):
    y, m = int(ym[:4]), int(ym[5:7])
    m += n
    while m > 12:
        m -= 12
        y += 1
    while m < 1:
        m += 12
        y -= 1
    return "%04d-%02d" % (y, m)


def due_month(cm, pay_days):
    """付款天數換算應收/應付月份：0天=關帳當月、30天=次月、60天=次次月（月底到期）。"""
    try:
        days = int(pay_days or 0)
    except (TypeError, ValueError):
        days = 0
    return add_months(cm, int(round(days / 30.0)))


def month_end(ym):
    y, m = int(ym[:4]), int(ym[5:7])
    if m == 12:
        return date(y, 12, 31)
    return date(y, m + 1, 1) - timedelta(days=1)


def money(v):
    try:
        v = float(v or 0)
    except (TypeError, ValueError):
        v = 0
    if abs(v - round(v)) < 0.005:
        return "{:,.0f}".format(v)
    return "{:,.2f}".format(v)


def esc(v):
    return html.escape("" if v is None else str(v), quote=True)


ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp"}


def image_url(filename):
    return "/uploads/" + quote(os.path.basename(filename)) if filename else ""


def _valid_image(data, ext):
    if ext in (".jpg", ".jpeg"):
        return data.startswith(b"\xff\xd8\xff")
    if ext == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == ".gif":
        return data.startswith((b"GIF87a", b"GIF89a"))
    if ext == ".webp":
        return len(data) > 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


def save_uploaded_image(file_info, item_id, kind):
    """儲存上傳圖片到 uploads/，回傳檔名；無檔案回傳 None。"""
    if not file_info or not file_info.get("filename") or not file_info.get("data"):
        return None
    ext = os.path.splitext(file_info["filename"])[1].lower()
    data = file_info["data"]
    if ext not in ALLOWED_IMAGE_EXTS or not _valid_image(data, ext):
        raise ValueError("圖片格式不支援，請上傳 JPG、PNG、GIF 或 WebP 圖片")
    if len(data) > 10 * 1024 * 1024:
        raise ValueError("圖片檔案太大，請上傳 10MB 以下的圖片")
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    filename = "item-%s-%s-%s%s" % (item_id, kind, uuid.uuid4().hex[:10], ext)
    with open(os.path.join(UPLOAD_DIR, filename), "wb") as f:
        f.write(data)
    return filename


def remove_uploaded_image(filename):
    if filename:
        path = os.path.join(UPLOAD_DIR, os.path.basename(filename))
        if os.path.isfile(path):
            os.remove(path)


def item_spec_text(r):
    parts = []
    if r["spec"]:
        parts.append(r["spec"])
    labels = [("material", "材質"), ("heat", "熱處理"), ("plating", "電鍍"),
              ("h_size", "H"), ("m_thread", "M牙"), ("body_len", "本體長"),
              ("ext_len", "外牙長"), ("outer_dia", "外徑"),
              ("inner_thread", "內牙")]
    for key, label in labels:
        try:
            value = r[key]
        except (KeyError, IndexError):
            value = None
        if value:
            parts.append("%s：%s" % (label, value))
    return "／".join(parts)


def export_customer_app(conn):
    """產生 customer-app-export/product-data.js、images/ 與 zip，回傳 zip 路徑。"""
    images_dir = os.path.join(EXPORT_DIR, "images")
    os.makedirs(images_dir, exist_ok=True)
    for old in os.listdir(images_dir):
        old_path = os.path.join(images_dir, old)
        if os.path.isfile(old_path):
            os.remove(old_path)
    cats = conn.execute("SELECT * FROM categories ORDER BY sort,id").fetchall()
    categories = []
    for c in cats:
        rows = conn.execute(
            "SELECT * FROM items WHERE category_id=? AND COALESCE(app_listed,1)=1 "
            "ORDER BY our_code,id", (c["id"],)).fetchall()
        products = []
        for r in rows:
            copied = {}
            for field, prefix in (("photo", "photo"), ("dimension_image", "dimension")):
                filename = r[field] if field in r.keys() else None
                copied[field] = ""
                if filename:
                    src = os.path.join(UPLOAD_DIR, os.path.basename(filename))
                    if os.path.isfile(src):
                        ext = os.path.splitext(filename)[1].lower()
                        dest_name = "%s-%s%s" % (prefix, r["id"], ext)
                        shutil.copyfile(src, os.path.join(images_dir, dest_name))
                        copied[field] = "images/" + dest_name
            products.append({
                "id": "item-%d" % r["id"],
                "code": r["our_code"] or "",
                "customerCode": r["cust_code"] or "",
                "name": r["name"] or r["our_code"] or "未命名品項",
                "spec": item_spec_text(r),
                "webPrice": float(r["web_price"]) if r["web_price"] is not None else None,
                "photo": copied["photo"],
                "dimensionImage": copied["dimension_image"],
            })
        categories.append({"id": "cat-%d" % c["id"], "name": c["name"],
                           "products": products})
    data = {
        "company": {"name": COMPANY, "address": COMPANY_ADDR, "tel": COMPANY_TEL,
                    "orderEmail": "your-email@example.com", "lineUrl": ""},
        "settings": {
            "minimumOrder": 500,
            "discountTiers": [
                {"minAmount": 9000, "rate": 0.10},
                {"minAmount": 8000, "rate": 0.09},
                {"minAmount": 7000, "rate": 0.06},
                {"minAmount": 6000, "rate": 0.03},
                {"minAmount": 0, "rate": 0},
            ],
            "freightTiers": [
                {"maxAmount": 1500, "fee": 250},
                {"maxAmount": 2500, "fee": 200},
                {"maxAmount": 4000, "fee": 150},
                {"maxAmount": None, "fee": 0},
            ],
        },
        "categories": categories,
    }
    js_path = os.path.join(EXPORT_DIR, "product-data.js")
    with open(js_path, "w", encoding="utf-8") as f:
        f.write("window.PRODUCT_DATA = ")
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write(";\n")
    zip_path = os.path.join(EXPORT_DIR, "customer-app-product-data.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(js_path, "product-data.js")
        for name in sorted(os.listdir(images_dir)):
            z.write(os.path.join(images_dir, name), "images/" + name)
    return zip_path


def freight_for_weight(conn, weight_g):
    kg = (weight_g or 0) / 1000.0
    rows = conn.execute(
        "SELECT * FROM freight_rates ORDER BY max_weight_kg").fetchall()
    for r in rows:
        if kg <= r["max_weight_kg"]:
            return float(r["fee"])
    return float(rows[-1]["fee"]) if rows else 0


# ---------------------------------------------------------------- 特休（勞基法）
def annual_leave_days(hire_date_str, on=None):
    """依到職日年資計算特休天數（勞基法第38條）。"""
    if not hire_date_str:
        return 0
    hire = parse_date(hire_date_str)
    on = on or date.today()
    months = (on.year - hire.year) * 12 + (on.month - hire.month)
    if on.day < hire.day:
        months -= 1
    years = months // 12
    if months < 6:
        return 0
    if years < 1:
        return 3
    if years < 2:
        return 7
    if years < 3:
        return 10
    if years < 5:
        return 14
    if years < 10:
        return 15
    return min(15 + (years - 9), 30)


def seniority_text(hire_date_str):
    if not hire_date_str:
        return "未填到職日"
    hire = parse_date(hire_date_str)
    on = date.today()
    months = (on.year - hire.year) * 12 + (on.month - hire.month)
    if on.day < hire.day:
        months -= 1
    return "%d年%d個月" % (months // 12, months % 12)


# ---------------------------------------------------------------- 權限
def can_internal(user):
    return user["role"] in ("admin", "accounting")


def can_cost(user):
    return user["role"] in ("admin", "accounting", "production")


def can_manage(user):
    return user["role"] in ("admin", "accounting", "production")


def can_arap(user):
    return user["role"] in ("admin", "accounting", "production")


def can_pay(user):
    return user["role"] in ("admin", "accounting")


# ---------------------------------------------------------------- 版面
CSS = """
*{box-sizing:border-box}
body{font-family:"Microsoft JhengHei","PingFang TC",sans-serif;margin:0;background:#f2f4f7;color:#1c2733}
header{background:#1f3a5f;color:#fff;padding:10px 18px;display:flex;align-items:center;gap:16px;flex-wrap:wrap}
header .co{font-size:19px;font-weight:700;letter-spacing:2px}
header .who{margin-left:auto;font-size:14px}
header a{color:#cfe2ff;text-decoration:none;margin-left:10px}
nav{background:#2c4f7c;padding:6px 14px;display:flex;flex-wrap:wrap;gap:4px}
nav a{color:#fff;text-decoration:none;padding:6px 12px;border-radius:4px;font-size:15px}
nav a:hover{background:#3d6599}
main{max-width:1180px;margin:18px auto;padding:0 14px 40px}
.card{background:#fff;border-radius:8px;padding:18px;margin-bottom:16px;box-shadow:0 1px 4px rgba(0,0,0,.08)}
h2{margin:4px 0 14px;font-size:20px;color:#1f3a5f}
h3{margin:16px 0 8px;font-size:16px;color:#1f3a5f}
table{width:100%;border-collapse:collapse;font-size:14px}
th,td{border:1px solid #d7dee8;padding:7px 8px;text-align:left;vertical-align:top}
th{background:#e8eef6;color:#1f3a5f;white-space:nowrap}
td.num,th.num{text-align:right}
tr:hover td{background:#f7faff}
input,select,textarea{padding:7px 9px;border:1px solid #b9c6d6;border-radius:4px;font-size:15px;font-family:inherit}
input[type=number]{width:110px}
label{font-size:14px;color:#40536b;display:block;margin-bottom:3px}
.frow{display:flex;flex-wrap:wrap;gap:14px;margin-bottom:12px}
.frow>div{min-width:150px}
button,.btn{background:#1f3a5f;color:#fff;border:0;padding:9px 20px;border-radius:5px;font-size:15px;cursor:pointer;text-decoration:none;display:inline-block}
button:hover,.btn:hover{background:#2c4f7c}
.btn.gray{background:#6b7c90}
.btn.small{padding:5px 12px;font-size:13px}
.msg{background:#e6f4ea;border:1px solid #8fce9f;padding:10px 14px;border-radius:6px;margin-bottom:14px}
.err{background:#fdecec;border:1px solid #f0a3a3;padding:10px 14px;border-radius:6px;margin-bottom:14px}
.warn{color:#b3261e;font-weight:700}
.tag{display:inline-block;padding:2px 9px;border-radius:10px;font-size:12px;background:#e8eef6;color:#1f3a5f}
.tag.red{background:#fdecec;color:#b3261e}
.tag.green{background:#e6f4ea;color:#1e7a34}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:14px}
.stat{background:#fff;border-radius:8px;padding:16px;box-shadow:0 1px 4px rgba(0,0,0,.08)}
.stat .t{font-size:13px;color:#5b6f86}
.stat .v{font-size:24px;font-weight:700;color:#1f3a5f;margin-top:4px}
.note{font-size:13px;color:#5b6f86;line-height:1.7}
.login{max-width:380px;margin:70px auto}
.login input{width:100%;margin-bottom:12px}
@media print{header,nav,.noprint{display:none!important}body{background:#fff}main{max-width:none;margin:0}}
.print-head{text-align:center;margin-bottom:10px}
.print-head .co{font-size:24px;font-weight:700;letter-spacing:4px}
.thumb{width:58px;height:58px;object-fit:cover;border:1px solid #d7dee8;border-radius:6px;background:#fff}
.thumb-lg{max-width:320px;max-height:320px;width:100%;object-fit:contain;border:1px solid #d7dee8;border-radius:8px;background:#fff}
.img-pair{display:flex;gap:18px;flex-wrap:wrap}.img-pair figure{margin:0}.img-pair figcaption{font-size:13px;color:#5b6f86;margin-top:5px}
.checkline{display:flex;align-items:center;gap:8px;font-size:15px;color:#1c2733}.checkline input{width:20px;height:20px}
"""


def layout(user, title, body):
    nav_items = [("/", "首頁"), ("/items", "品項"), ("/stock", "庫存查詢")]
    if can_manage(user):
        nav_items += [("/suppliers", "廠商"), ("/customers", "客戶"),
                      ("/orders", "客戶訂單"), ("/reminders", "訂貨提醒"),
                      ("/purchase", "採購單"), ("/receive", "進料登記"),
                      ("/outsource", "外包加工")]
    nav_items += [("/shipments", "出貨單")]
    if can_arap(user):
        nav_items += [("/receivables", "應收帳款"), ("/payables", "應付帳款"),
                      ("/monthly", "月結報表")]
    if can_internal(user):
        nav_items += [("/internal", "公司內帳"), ("/employees", "員工薪資"),
                      ("/leaves", "請假管理"), ("/netprofit", "月淨利")]
    if user["role"] in ("admin", "accounting"):
        nav_items += [("/settings", "設定")]
    if user["role"] == "admin":
        nav_items += [("/users", "帳號管理")]
    nav = "".join('<a href="%s">%s</a>' % (u, t) for u, t in nav_items)
    return """<!DOCTYPE html><html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>%s｜%s進銷存</title><style>%s</style></head><body>
<header><div class="co">%s</div><div>進銷存＋內帳系統</div>
<div class="who">%s（%s）<a href="/password">改密碼</a><a href="/logout">登出</a></div></header>
<nav>%s</nav><main>%s</main></body></html>""" % (
        esc(title), COMPANY, CSS, COMPANY,
        esc(user["display_name"] or user["username"]),
        ROLES.get(user["role"], user["role"]), nav, body)


def login_page(err=""):
    e = '<div class="err">%s</div>' % esc(err) if err else ""
    return """<!DOCTYPE html><html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>登入｜%s進銷存</title><style>%s</style></head><body>
<div class="login"><div class="card">
<div class="print-head"><div class="co">%s</div><div>進銷存＋內帳系統</div></div>
%s
<form method="post" action="/login">
<label>帳號</label><input name="username" required autofocus>
<label>密碼</label><input name="password" type="password" required>
<button type="submit" style="width:100%%">登入</button>
</form></div></div></body></html>""" % (COMPANY, CSS, COMPANY, e)


def msg_html(q):
    out = ""
    if q.get("msg"):
        out += '<div class="msg">%s</div>' % esc(q["msg"][0])
    if q.get("err"):
        out += '<div class="err">%s</div>' % esc(q["err"][0])
    return out


# ---------------------------------------------------------------- 首頁
def page_dashboard(conn, user, q):
    cm = closing_month(date.today())
    low = conn.execute(
        "SELECT i.*, c.name cat_name FROM items i LEFT JOIN categories c ON c.id=i.category_id "
        "WHERE i.safety_stock>0 AND i.stock<i.safety_stock ORDER BY i.stock").fetchall()
    stats = []
    total_items = conn.execute("SELECT COUNT(*) c FROM items").fetchone()["c"]
    stats.append(("品項總數", "%d 種" % total_items))
    stats.append(("低於安全庫存", "%d 種" % len(low)))
    if can_cost(user):
        ship = conn.execute(
            "SELECT COALESCE(SUM(goods_amount),0) amt, COALESCE(SUM(total_profit),0) prof "
            "FROM shipments WHERE closing_month=?", (cm,)).fetchone()
        stats.append(("本月（%s 關帳）出貨金額" % cm, money(ship["amt"])))
        stats.append(("本月毛利", money(ship["prof"])))
    if can_arap(user):
        ar = conn.execute(
            "SELECT COALESCE(SUM(amount-received_amount),0) v FROM receivables "
            "WHERE amount>received_amount").fetchone()["v"]
        ap = conn.execute(
            "SELECT COALESCE(SUM(amount-paid_amount),0) v FROM payables "
            "WHERE amount>paid_amount").fetchone()["v"]
        stats.append(("應收帳款未收總額", money(ar)))
        stats.append(("應付帳款未付總額", money(ap)))
    due = due_reminders(conn) if can_manage(user) else []
    if can_manage(user):
        stats.append(("客戶逾期未下單提醒", "%d 位" % len(due)))
    cards = "".join('<div class="stat"><div class="t">%s</div><div class="v">%s</div></div>'
                    % (esc(t), esc(v)) for t, v in stats)
    low_rows = "".join(
        "<tr><td>%s</td><td>%s</td><td>%s</td><td class='num warn'>%d</td><td class='num'>%d</td></tr>"
        % (esc(r["cat_name"]), esc(r["our_code"]), esc(r["spec"] or r["name"]),
           r["stock"], r["safety_stock"]) for r in low)
    low_html = ""
    if low:
        low_html = ("<div class='card'><h2>低於安全庫存提醒</h2><table>"
                    "<tr><th>大類</th><th>我司料號</th><th>規格</th>"
                    "<th class='num'>目前庫存</th><th class='num'>安全庫存</th></tr>"
                    + low_rows + "</table></div>")
    remind_html = ""
    if due:
        rrows = "".join(
            "<tr><td>%s %s</td><td>%s</td><td>%d天</td><td>%s</td><td>%s</td>"
            "<td class='num warn'>逾期 %d 天</td>"
            "<td><a href='/customers/%d/mail'>生成關心 Mail</a></td></tr>" % (
                esc(c["code"]), esc(c["name"]), esc(c["contact"]),
                info["interval"], info["last_date"].isoformat(),
                info["expected_date"].isoformat(), info["overdue_days"],
                c["id"]) for c, info in due[:10])
        remind_html = ("<div class='card'><h2>客戶訂貨提醒（%d 位逾期未下單）</h2>"
                       "<table><tr><th>客戶</th><th>聯絡人</th><th>平均間隔</th>"
                       "<th>上次下單</th><th>預計下單</th><th class='num'>狀態</th>"
                       "<th></th></tr>" + rrows + "</table>"
                       "<p><a class='btn' href='/reminders'>查看完整提醒清單</a></p></div>"
                       ) % len(due)
    body = (msg_html(q) + "<div class='grid'>" + cards + "</div><br>"
            + remind_html + low_html)
    body += ("<div class='card'><h2>快速入口</h2>"
             "<a class='btn' href='/shipments/new'>開出貨單</a> ")
    if can_manage(user):
        body += ("<a class='btn' href='/purchase/new'>開採購單</a> "
                 "<a class='btn' href='/receive'>進料登記</a> "
                 "<a class='btn' href='/items/new'>新增品項</a>")
    body += "</div>"
    return layout(user, "首頁", body)


# ---------------------------------------------------------------- 品項
ITEM_FIELDS = [
    ("our_code", "我司料號"), ("cust_code", "客戶料號"), ("name", "品名"),
    ("spec", "規格尺寸"), ("material", "材質"), ("heat", "熱處理"),
    ("plating", "電鍍"), ("h_size", "H（螺絲=十字穴號／銅柱=六角對邊）"),
    ("m_thread", "M牙規格"), ("body_len", "本體長"), ("ext_len", "外牙長"),
    ("outer_dia", "外徑"), ("inner_thread", "內牙"),
]


def item_label(r):
    parts = [r["our_code"] or "", r["name"] or "", r["spec"] or ""]
    s = " ".join(p for p in parts if p)
    return s or ("品項#%d" % r["id"])


def page_items(conn, user, q):
    cats = conn.execute("SELECT * FROM categories ORDER BY sort,id").fetchall()
    cat_id = q.get("cat", [""])[0]
    kw = q.get("q", [""])[0].strip()
    sql = ("SELECT i.*, c.name cat_name FROM items i "
           "LEFT JOIN categories c ON c.id=i.category_id WHERE 1=1")
    args = []
    if cat_id:
        sql += " AND i.category_id=?"
        args.append(cat_id)
    if kw:
        sql += (" AND (i.our_code LIKE ? OR i.cust_code LIKE ? OR i.name LIKE ? "
                "OR i.spec LIKE ? OR i.supplier_code LIKE ?)")
        args += ["%" + kw + "%"] * 5
    sql += " ORDER BY i.category_id, i.our_code, i.id"
    rows = conn.execute(sql, args).fetchall()
    cat_links = "<a class='btn small %s' href='/items'>全部</a> " % (
        "" if cat_id else "gray")
    for c in cats:
        cat_links += "<a class='btn small %s' href='/items?cat=%d'>%s</a> " % (
            "gray" if str(c["id"]) == cat_id else "", c["id"], esc(c["name"]))
    price_cols = can_cost(user)
    head = ("<tr><th>照片</th><th>尺寸圖</th><th>大類</th><th>我司料號</th><th>客戶料號</th><th>品名/規格</th>"
            "<th>材質</th><th>電鍍</th><th>廠代</th>")
    if price_cols:
        head += "<th class='num'>進價</th><th class='num'>賣價</th><th class='num'>網站價</th>"
    head += ("<th class='num'>單重(g)</th><th class='num'>庫存(PCS)</th>"
             "<th class='num'>外包中</th><th>客戶App</th><th></th></tr>")
    trs = ""
    for r in rows:
        low = r["safety_stock"] and r["stock"] < r["safety_stock"]
        photo_html = ("<a href='%s' target='_blank'><img class='thumb' src='%s' alt='品項照片'></a>"
                      % (image_url(r["photo"]), image_url(r["photo"]))) if r["photo"] else "—"
        dim_html = ("<a href='%s' target='_blank'><img class='thumb' src='%s' alt='尺寸圖'></a>"
                    % (image_url(r["dimension_image"]), image_url(r["dimension_image"]))) if r["dimension_image"] else "—"
        trs += "<tr><td>%s</td><td>%s</td><td>%s</td><td><a href='/items/%d'>%s</a></td><td>%s</td><td>%s %s</td><td>%s</td><td>%s</td><td>%s</td>" % (
            photo_html, dim_html, esc(r["cat_name"]), r["id"], esc(r["our_code"]), esc(r["cust_code"]),
            esc(r["name"]), esc(r["spec"]), esc(r["material"]),
            esc(r["plating"]), esc(r["supplier_code"]))
        if price_cols:
            trs += "<td class='num'>%s</td><td class='num'>%s</td><td class='num'>%s</td>" % (
                money(r["buy_price"]), money(r["sell_price"]),
                money(r["web_price"]) if r["web_price"] is not None else "—")
        edit_link = (" <a href='/items/%d/edit'>編輯</a>" % r["id"]) if can_manage(user) else ""
        trs += ("<td class='num'>%s</td><td class='num %s'>%d</td>"
                "<td class='num'>%d</td><td>%s</td>"
                "<td><a href='/items/%d'>詳情</a>%s<br><a href='/moves?item=%d'>進出明細</a></td></tr>"
                % (money(r["unit_weight_g"]), "warn" if low else "",
                   r["stock"], r["outsource_stock"],
                   "上架" if r["app_listed"] else "不上架", r["id"], edit_link, r["id"]))
    add_btn = "<a class='btn' href='/items/new'>新增品項</a>" if can_manage(user) else ""
    body = msg_html(q) + """<div class='card'><h2>品項管理</h2>
<p>%s</p>
<form method='get' action='/items'><input name='q' value='%s' placeholder='搜尋料號/規格/廠代'>
<button type='submit'>搜尋</button> %s
<a class='btn gray' href='/export/stock.csv'>匯出庫存CSV</a>
<a class='btn' href='/export/customer-app.zip'>匯出客戶App產品資料</a></form>
<br><table>%s%s</table>
<p class='note'>共 %d 種品項。庫存紅字表示低於安全庫存。</p></div>""" % (
        cat_links, esc(kw), add_btn, head, trs, len(rows))
    return layout(user, "品項", body)


def item_form(conn, user, item=None, preset_supplier="", preset_cat=""):
    cats = conn.execute("SELECT * FROM categories ORDER BY sort,id").fetchall()
    sups = conn.execute("SELECT * FROM suppliers ORDER BY code").fetchall()
    v = (lambda k: esc(item[k]) if item else "")
    cat_opts = "".join(
        "<option value='%d'%s>%s</option>" % (
            c["id"],
            " selected" if (item and item["category_id"] == c["id"])
            or str(c["id"]) == str(preset_cat) else "",
            esc(c["name"])) for c in cats)
    sup_opts = "<option value=''>（未指定）</option>" + "".join(
        "<option value='%s'%s>%s %s</option>" % (
            esc(s["code"]),
            " selected" if (item and item["supplier_code"] == s["code"])
            or preset_supplier == s["code"] else "",
            esc(s["code"]), esc(s["name"])) for s in sups)
    fields = ""
    for key, label in ITEM_FIELDS:
        fields += ("<div><label>%s</label><input name='%s' value='%s'></div>"
                   % (label, key, v(key)))
    action = "/items/%d/edit" % item["id"] if item else "/items/new"
    title = "編輯品項" if item else "新增品項"
    stock_field = ""
    if not item:
        stock_field = ("<div><label>期初庫存(PCS)</label>"
                       "<input name='stock' type='number' value='0'></div>")
    else:
        stock_field = ("<div><label>目前庫存(PCS)（由進出貨自動增減，不可直接改）</label>"
                       "<input value='%d' disabled></div>" % item["stock"])
    photo_html = ""
    dim_html = ""
    if item and item["photo"]:
        photo_html = ("<div><a href='%s' target='_blank'><img class='thumb-lg' src='%s' alt='目前照片'></a>"
                      "<label class='checkline'><input type='checkbox' name='remove_photo' value='1'>移除目前照片</label></div>"
                      % (image_url(item["photo"]), image_url(item["photo"])))
    if item and item["dimension_image"]:
        dim_html = ("<div><a href='%s' target='_blank'><img class='thumb-lg' src='%s' alt='目前尺寸圖'></a>"
                    "<label class='checkline'><input type='checkbox' name='remove_dimension_image' value='1'>移除目前尺寸圖</label></div>"
                    % (image_url(item["dimension_image"]), image_url(item["dimension_image"])))
    app_checked = " checked" if (not item or item["app_listed"]) else ""
    return """<div class='card'><h2>%s</h2>
<form method='post' action='%s' enctype='multipart/form-data'>
<input type='hidden' name='app_listed_present' value='1'>
<div class='frow'><div><label>大類</label><select name='category_id'>%s</select></div>
<div><label>廠商代號</label><select name='supplier_code'>%s</select></div></div>
<div class='frow'>%s</div>
<div class='frow'>
<div><label>進價（元/PCS）</label><input name='buy_price' type='number' step='any' value='%s'></div>
<div><label>賣價（元/PCS）</label><input name='sell_price' type='number' step='any' value='%s'></div>
<div><label>單重（g/PCS）</label><input name='unit_weight_g' type='number' step='any' value='%s'></div>
<div><label>安全庫存(PCS)</label><input name='safety_stock' type='number' value='%s'></div>
<div><label>網站價（元/PCS，可留空）</label><input name='web_price' type='number' step='any' min='0' value='%s'></div>
%s</div>
<div class='frow'>
<div><label>品項照片（JPG/PNG/GIF/WebP，10MB以下）</label>
<input name='photo' type='file' accept='image/jpeg,image/png,image/gif,image/webp'>%s</div>
<div><label>部位尺寸規格圖（JPG/PNG/GIF/WebP，10MB以下）</label>
<input name='dimension_image' type='file' accept='image/jpeg,image/png,image/gif,image/webp'>%s</div>
<div><label>客戶 App</label><label class='checkline'>
<input type='checkbox' name='app_listed' value='1'%s>上架到客戶 App</label></div>
</div>
<button type='submit'>儲存</button> <a class='btn gray' href='/items'>返回</a>
</form>
<p class='note'>欄位說明：螺絲填 H=十字穴號（如 PH2）、材質、熱處理、電鍍；
六角銅柱填 H=六角對邊、M牙規格、本體長、外牙長（子母才有外牙）；
熱熔銅柱填外徑、內牙、規格尺寸填長度。不用的欄位留空即可。</p></div>""" % (
        title, action, cat_opts, sup_opts, fields,
        v("buy_price"), v("sell_price"), v("unit_weight_g"),
        v("safety_stock"), v("web_price"), stock_field,
        photo_html, dim_html, app_checked)


def save_item(conn, form, item_id=None, files=None):
    def g(k):
        return form.get(k, [""])[0].strip()

    def num(k):
        try:
            return float(g(k) or 0)
        except ValueError:
            return 0
    data = {k: g(k) for k, _ in ITEM_FIELDS}
    data.update({
        "category_id": int(g("category_id") or 0) or None,
        "supplier_code": g("supplier_code"),
        "buy_price": num("buy_price"), "sell_price": num("sell_price"),
        "unit_weight_g": num("unit_weight_g"),
        "safety_stock": int(num("safety_stock")),
    })
    if "web_price" in form:
        data["web_price"] = num("web_price") if g("web_price") else None
    if "app_listed_present" in form:
        data["app_listed"] = 1 if g("app_listed") else 0
    old = None
    if item_id:
        old = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        cols = ", ".join("%s=?" % k for k in data)
        conn.execute("UPDATE items SET %s WHERE id=?" % cols,
                     list(data.values()) + [item_id])
    else:
        data["stock"] = int(num("stock"))
        cols = ", ".join(data.keys())
        ph = ", ".join("?" * len(data))
        cur = conn.execute("INSERT INTO items(%s) VALUES(%s)" % (cols, ph),
                           list(data.values()))
        item_id = cur.lastrowid
    files = files or {}
    for field, kind in (("photo", "photo"), ("dimension_image", "dimension")):
        new_name = save_uploaded_image(files.get(field), item_id, kind)
        remove = bool(g("remove_" + field))
        if new_name or remove:
            old_name = old[field] if old else None
            conn.execute("UPDATE items SET %s=? WHERE id=?" % field,
                         (new_name, item_id))
            if old_name and old_name != new_name:
                remove_uploaded_image(old_name)
    return item_id


def page_item_detail(conn, user, item_id):
    r = conn.execute(
        "SELECT i.*, c.name cat_name FROM items i "
        "LEFT JOIN categories c ON c.id=i.category_id WHERE i.id=?",
        (item_id,)).fetchone()
    if not r:
        return layout(user, "品項詳情", "<div class='card'>找不到品項。</div>")
    rows = [
        ("大類", r["cat_name"]), ("我司料號", r["our_code"]),
        ("客戶料號", r["cust_code"]), ("品名", r["name"]),
        ("規格尺寸", item_spec_text(r)), ("廠商代號", r["supplier_code"]),
        ("單重", "%s g" % money(r["unit_weight_g"])),
        ("庫存", "%d PCS（外包中 %d PCS）" % (r["stock"], r["outsource_stock"])),
        ("網站價", money(r["web_price"]) if r["web_price"] is not None else "未設定"),
        ("客戶 App", "上架" if r["app_listed"] else "不上架"),
    ]
    if can_cost(user):
        rows += [("進價", money(r["buy_price"])), ("賣價", money(r["sell_price"]))]
    trs = "".join("<tr><th style='width:180px'>%s</th><td>%s</td></tr>"
                  % (esc(k), esc(v)) for k, v in rows)
    figures = ""
    for field, caption in (("photo", "品項照片（點圖放大）"),
                           ("dimension_image", "部位尺寸規格圖（點圖放大）")):
        if r[field]:
            figures += ("<figure><a href='%s' target='_blank'>"
                        "<img class='thumb-lg' src='%s' alt='%s'></a>"
                        "<figcaption>%s</figcaption></figure>"
                        % (image_url(r[field]), image_url(r[field]), caption, caption))
    if not figures:
        figures = "<p class='note'>尚未上傳照片或尺寸圖。</p>"
    edit_btn = ("<a class='btn' href='/items/%d/edit'>編輯品項</a> " % r["id"]
                if can_manage(user) else "")
    body = ("<div class='card'><h2>品項詳情：%s</h2><div class='img-pair'>%s</div>"
            "<br><table>%s</table><p>%s<a class='btn gray' href='/items'>返回品項</a> "
            "<a class='btn gray' href='/moves?item=%d'>進出明細</a></p></div>"
            % (esc(item_label(r)), figures, trs, edit_btn, r["id"]))
    return layout(user, "品項詳情", body)


# ---------------------------------------------------------------- 廠商/客戶
def page_suppliers(conn, user, q):
    rows = conn.execute("SELECT * FROM suppliers ORDER BY code").fetchall()
    trs = ""
    for r in rows:
        cnt = conn.execute("SELECT COUNT(*) c FROM items WHERE supplier_code=?",
                           (r["code"],)).fetchone()["c"]
        trs += ("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
                "<td class='num'>%s天</td><td class='num'>%d</td><td>%s</td>"
                "<td><a href='/suppliers/%d/edit'>編輯</a></td></tr>" % (
                    esc(r["code"]), esc(r["name"]), esc(r["contact"]),
                    esc(r["phone"]), r["pay_days"], cnt, esc(r["note"]), r["id"]))
    body = msg_html(q) + """<div class='card'><h2>廠商主檔</h2>
<p><a class='btn' href='/suppliers/new'>新增廠商</a></p>
<table><tr><th>廠商代號</th><th>名稱</th><th>聯絡人</th><th>電話</th>
<th class='num'>付款條件</th><th class='num'>品項數</th><th>備註</th><th></th></tr>
%s</table>
<p class='note'>付款條件：0天=關帳當月付、30天=次月底、60天=次次月底。</p></div>""" % trs
    return layout(user, "廠商", body)


def supplier_form(s=None):
    v = (lambda k: esc(s[k]) if s else "")
    action = "/suppliers/%d/edit" % s["id"] if s else "/suppliers/new"
    return """<div class='card'><h2>%s廠商</h2><form method='post' action='%s'>
<div class='frow'>
<div><label>廠商代號（必填，如 F001）</label><input name='code' value='%s' required></div>
<div><label>廠商名稱</label><input name='name' value='%s' required></div>
<div><label>聯絡人</label><input name='contact' value='%s'></div>
<div><label>電話</label><input name='phone' value='%s'></div>
<div><label>付款條件（天）</label><input name='pay_days' type='number' value='%s'></div>
<div><label>備註</label><input name='note' value='%s'></div></div>
<button type='submit'>儲存</button> <a class='btn gray' href='/suppliers'>返回</a>
</form></div>""" % ("編輯" if s else "新增", action, v("code"), v("name"),
                    v("contact"), v("phone"),
                    v("pay_days") if s else "30", v("note"))


# ---------------------------------------------------------------- 客戶/訂單/訂貨提醒
def _cust_col(cust, key, default=None):
    try:
        v = cust[key]
    except (KeyError, IndexError):
        return default
    return default if v is None else v


def customer_order_dates(conn, code):
    """回傳 (日期清單, 來源)：優先用客戶訂單（取消除外），沒有訂單時用出貨日期。"""
    rows = conn.execute(
        "SELECT order_date d FROM customer_orders WHERE customer_code=? "
        "AND status<>'取消' AND order_date IS NOT NULL ORDER BY order_date",
        (code,)).fetchall()
    dates = [parse_date(r["d"]) for r in rows if r["d"]]
    if dates:
        return dates, "訂單"
    rows = conn.execute(
        "SELECT ship_date d FROM shipments WHERE customer_code=? "
        "AND ship_date IS NOT NULL ORDER BY ship_date", (code,)).fetchall()
    return [parse_date(r["d"]) for r in rows if r["d"]], "出貨"


def customer_reminder_info(conn, cust, today=None):
    """計算單一客戶的訂貨間隔與提醒狀態。

    間隔：手動設定優先；否則取歷史訂單（無訂單時取出貨）相鄰日期間隔的平均（四捨五入到天）。
    預計下單日 = 最後一次訂單/出貨日 + 間隔。
    今天 > 預計下單日 + 容忍天數（預設7天）且未暫停、提醒開啟 → 逾期提醒。
    標記已聯繫/暫停後，pause_until 日期（含）之前不提醒，之後恢復。
    """
    today = today or date.today()
    dates, source = customer_order_dates(conn, cust["code"])
    manual = _cust_col(cust, "manual_interval_days")
    interval, interval_source = None, ""
    if manual:
        interval, interval_source = int(manual), "手動設定"
    elif len(dates) >= 2:
        gaps = [(dates[i + 1] - dates[i]).days for i in range(len(dates) - 1)]
        interval = int(round(sum(gaps) / float(len(gaps))))
        interval_source = "%s平均（%d次）" % (source, len(dates))
    last = dates[-1] if dates else None
    expected = last + timedelta(days=interval) if (last and interval) else None
    tolerance = _cust_col(cust, "remind_tolerance_days", 7)
    tolerance = 7 if tolerance is None else int(tolerance)
    enabled = bool(_cust_col(cust, "remind_enabled", 1))
    pause_until = _cust_col(cust, "pause_until")
    paused = bool(pause_until and today <= parse_date(pause_until))
    overdue = (today - expected).days if expected else None
    is_due = bool(enabled and expected and not paused
                  and today > expected + timedelta(days=tolerance))
    return {
        "dates": dates, "source": source, "interval": interval,
        "interval_source": interval_source, "last_date": last,
        "expected_date": expected, "tolerance": tolerance,
        "enabled": enabled, "paused": paused, "pause_until": pause_until,
        "overdue_days": overdue, "is_due": is_due,
        "last_contacted": _cust_col(cust, "last_contacted_date"),
    }


def customer_item_stats(conn, code):
    """往來品項統計：優先依客戶訂單明細，沒有訂單時依出貨明細。"""
    rows = conn.execute(
        "SELECT coi.item_id, coi.qty, co.order_date d FROM customer_order_items coi "
        "JOIN customer_orders co ON co.id=coi.order_id "
        "WHERE co.customer_code=? AND co.status<>'取消' ORDER BY co.order_date, co.id",
        (code,)).fetchall()
    if not rows:
        rows = conn.execute(
            "SELECT si.item_id, si.qty, s.ship_date d FROM shipment_items si "
            "JOIN shipments s ON s.id=si.shipment_id WHERE s.customer_code=? "
            "ORDER BY s.ship_date, s.id", (code,)).fetchall()
    stats = {}
    for r in rows:
        st = stats.setdefault(r["item_id"], {"item_id": r["item_id"], "qtys": [],
                                              "last_qty": None, "last_date": None})
        st["qtys"].append(r["qty"])
        st["last_qty"], st["last_date"] = r["qty"], r["d"]
    out = []
    for item_id, st in stats.items():
        item = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        if not item:
            continue
        st["item"] = item
        st["count"] = len(st["qtys"])
        st["avg_qty"] = sum(st["qtys"]) / float(len(st["qtys"]))
        out.append(st)
    out.sort(key=lambda s: (-s["count"], s["item"]["our_code"] or ""))
    return out


def due_reminders(conn, today=None):
    out = []
    for cust in conn.execute("SELECT * FROM customers ORDER BY code").fetchall():
        info = customer_reminder_info(conn, cust, today)
        if info["is_due"]:
            out.append((cust, info))
    out.sort(key=lambda x: -(x[1]["overdue_days"] or 0))
    return out


def reminder_status_tag(info):
    if not info["enabled"]:
        return "<span class='tag'>提醒關閉</span>"
    if info["paused"]:
        return "<span class='tag'>暫停至 %s</span>" % esc(info["pause_until"])
    if info["is_due"]:
        return "<span class='tag red'>逾期 %d 天未下單</span>" % info["overdue_days"]
    if info["expected_date"]:
        return "<span class='tag green'>正常</span>"
    return "<span class='tag'>資料不足</span>"


def page_customers(conn, user, q):
    rows = conn.execute("SELECT * FROM customers ORDER BY code").fetchall()
    trs = ""
    for r in rows:
        info = customer_reminder_info(conn, r)
        trs += ("<tr><td>%s</td><td><a href='/customers/%d'>%s</a></td><td>%s</td>"
                "<td>%s</td><td>%s</td><td class='num'>%s天</td>"
                "<td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
                "<td><a href='/customers/%d'>詳情</a> "
                "<a href='/customers/%d/edit'>編輯</a></td></tr>" % (
                    esc(r["code"]), r["id"], esc(r["name"]), esc(r["contact"]),
                    esc(r["phone"]), esc(_cust_col(r, "email")),
                    r["pay_days"],
                    ("%d天" % info["interval"]) if info["interval"] else "—",
                    info["last_date"].isoformat() if info["last_date"] else "—",
                    info["expected_date"].isoformat() if info["expected_date"] else "—",
                    reminder_status_tag(info), r["id"], r["id"]))
    due = due_reminders(conn)
    due_note = ("<p class='warn'>目前有 %d 位客戶逾期未下單，"
                "<a href='/reminders'>查看訂貨提醒清單</a></p>" % len(due)) if due else ""
    body = msg_html(q) + """<div class='card'><h2>客戶主檔</h2>
<p><a class='btn' href='/customers/new'>新增客戶</a>
<a class='btn' href='/orders/new'>新增客戶訂單</a>
<a class='btn gray' href='/reminders'>訂貨提醒清單</a></p>%s
<table><tr><th>客戶代號</th><th>名稱</th><th>聯絡人</th><th>電話</th><th>Email</th>
<th class='num'>付款天數</th><th>平均訂貨間隔</th><th>上次下單</th>
<th>預計下單</th><th>提醒狀態</th><th></th></tr>%s</table>
<p class='note'>付款天數：0天=關帳當月收、30天=次月底、60天=次次月底。
平均訂貨間隔依歷史訂單自動計算（沒有訂單紀錄時依出貨日期），
也可在客戶編輯頁手動設定；超過預計下單日＋容忍天數（預設7天）仍未下單，
就會出現在訂貨提醒清單。</p></div>""" % (due_note, trs)
    return layout(user, "客戶", body)


def customer_form(c=None):
    v = (lambda k: esc(c[k]) if c and _cust_col(c, k) is not None else "")
    action = "/customers/%d/edit" % c["id"] if c else "/customers/new"
    enabled = _cust_col(c, "remind_enabled", 1) if c else 1
    en_opts = "".join(
        "<option value='%d'%s>%s</option>" % (val, " selected" if int(enabled or 0) == val else "", label)
        for val, label in [(1, "開啟"), (0, "關閉")])
    tol = v("remind_tolerance_days") if c and _cust_col(c, "remind_tolerance_days") is not None else "7"
    pause_days = v("contact_pause_days") if c and _cust_col(c, "contact_pause_days") is not None else "14"
    return """<div class='card'><h2>%s客戶</h2><form method='post' action='%s'>
<div class='frow'>
<div><label>客戶代號（必填，如 C001）</label><input name='code' value='%s' required></div>
<div><label>客戶名稱</label><input name='name' value='%s' required></div>
<div><label>聯絡人</label><input name='contact' value='%s'></div>
<div><label>電話</label><input name='phone' value='%s'></div>
<div><label>Email（寄關心信草稿用）</label><input name='email' type='email' value='%s' style='width:260px'></div>
<div><label>地址</label><input name='address' value='%s' style='width:320px'></div>
<div><label>付款天數</label><input name='pay_days' type='number' value='%s'></div>
<div><label>備註</label><input name='note' value='%s'></div></div>
<h3>訂貨提醒設定</h3>
<div class='frow'>
<div><label>訂貨提醒</label><select name='remind_enabled'>%s</select></div>
<div><label>預期訂貨間隔天數（留空=依歷史自動計算）</label>
<input name='manual_interval_days' type='number' min='1' value='%s' placeholder='例如 60'></div>
<div><label>提醒容忍天數（超過預計日幾天才提醒）</label>
<input name='remind_tolerance_days' type='number' min='0' value='%s'></div>
<div><label>標記已聯繫後暫停提醒天數</label>
<input name='contact_pause_days' type='number' min='0' value='%s'></div></div>
<button type='submit'>儲存</button> <a class='btn gray' href='/customers'>返回</a>
</form>
<p class='note'>例：客戶平均 2 個月下一次單，可手動填間隔 60 天；
或留空，系統會用過去訂單日期自動算平均間隔。</p></div>""" % (
        "編輯" if c else "新增", action, v("code"), v("name"), v("contact"),
        v("phone"), v("email"), v("address"),
        v("pay_days") if c else "30", v("note"), en_opts,
        v("manual_interval_days"), tol, pause_days)



def page_customer_detail(conn, user, cust_id, q):
    cust = conn.execute("SELECT * FROM customers WHERE id=?", (cust_id,)).fetchone()
    if not cust:
        return layout(user, "客戶", "<div class='card'>找不到客戶。</div>")
    info = customer_reminder_info(conn, cust)
    stats = customer_item_stats(conn, cust["code"])
    stat_rows = "".join(
        "<tr><td>%s</td><td>%s</td><td>%s %s</td><td class='num'>%d</td>"
        "<td class='num'>%s</td><td>%s</td><td class='num'>%d</td></tr>" % (
            esc(s["item"]["cust_code"]), esc(s["item"]["our_code"]),
            esc(s["item"]["name"]), esc(s["item"]["spec"]),
            s["last_qty"], money(round(s["avg_qty"], 1)),
            esc(s["last_date"]), s["count"]) for s in stats)
    orders = conn.execute(
        "SELECT * FROM customer_orders WHERE customer_code=? ORDER BY order_date DESC,id DESC",
        (cust["code"],)).fetchall()
    order_rows = ""
    for o in orders:
        amt = conn.execute(
            "SELECT COALESCE(SUM(qty*price),0) v FROM customer_order_items WHERE order_id=?",
            (o["id"],)).fetchone()["v"]
        order_rows += ("<tr><td><a href='/orders/%d'>%s</a></td><td>%s</td>"
                       "<td>%s</td><td class='num'>%s</td></tr>" % (
                           o["id"], esc(o["order_no"]), esc(o["order_date"]),
                           esc(o["status"]), money(amt)))
    ships = conn.execute(
        "SELECT * FROM shipments WHERE customer_code=? ORDER BY ship_date DESC,id DESC",
        (cust["code"],)).fetchall()
    ship_rows = "".join(
        "<tr><td><a href='/shipments/%d'>%s</a></td><td>%s</td>"
        "<td class='num'>%s</td></tr>" % (
            s["id"], esc(s["ship_no"]), esc(s["ship_date"]),
            money(s["total_amount"])) for s in ships)
    logs = conn.execute(
        "SELECT * FROM customer_contact_logs WHERE customer_code=? "
        "ORDER BY log_date DESC,id DESC LIMIT 20", (cust["code"],)).fetchall()
    log_rows = "".join(
        "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
            esc(l["log_date"]), esc(l["log_type"]), esc(l["detail"]),
            esc(l["created_by"])) for l in logs)
    body = msg_html(q) + """<div class='card'><h2>客戶：%s %s</h2>
<p>聯絡人：%s　電話：%s　Email：%s<br>地址：%s　付款天數：%s天　備註：%s</p>
<p>平均訂貨間隔：<b>%s</b>（%s）　上次下單：<b>%s</b>　預計下次下單：<b>%s</b>　
提醒狀態：%s</p>
<p><a class='btn' href='/orders/new?customer=%s'>新增客戶訂單</a>
<a class='btn' href='/customers/%d/mail'>生成關心 Mail 草稿</a>
<a class='btn gray' href='/customers/%d/edit'>編輯客戶</a>
<a class='btn gray' href='/customers'>返回客戶列表</a></p>
<form method='post' action='/customers/%d/contacted' style='display:inline'>
<button type='submit'>標記已聯繫（暫停提醒 %s 天）</button></form>
<form method='post' action='/customers/%d/pause' style='display:inline'>
<input name='days' type='number' value='30' min='1' style='width:70px'> 天
<button type='submit' class='btn gray'>暫停提醒</button></form>
<form method='post' action='/customers/%d/resume' style='display:inline'>
<button type='submit' class='btn gray'>恢復提醒</button></form>
</div>
<div class='card'><h2>往來品項</h2>
<table><tr><th>客戶料號</th><th>我司料號</th><th>品名/規格</th>
<th class='num'>上次訂購數量</th><th class='num'>平均訂購數量</th>
<th>最後訂購日期</th><th class='num'>訂購次數</th></tr>%s</table></div>
<div class='card'><h2>歷史訂單</h2>
<table><tr><th>訂單號</th><th>訂單日期</th><th>狀態</th><th class='num'>金額</th></tr>
%s</table>
<h2>歷史出貨</h2>
<table><tr><th>出貨單號</th><th>出貨日期</th><th class='num'>總額</th></tr>%s</table></div>
<div class='card'><h2>聯繫紀錄</h2>
<table><tr><th>日期</th><th>類型</th><th>內容</th><th>經手人</th></tr>%s</table></div>""" % (
        esc(cust["code"]), esc(cust["name"]), esc(cust["contact"]),
        esc(cust["phone"]), esc(_cust_col(cust, "email")), esc(cust["address"]),
        cust["pay_days"], esc(cust["note"]),
        ("%d 天" % info["interval"]) if info["interval"] else "尚未建立",
        esc(info["interval_source"] or "需至少兩次訂單，或手動設定間隔"),
        info["last_date"].isoformat() if info["last_date"] else "—",
        info["expected_date"].isoformat() if info["expected_date"] else "—",
        reminder_status_tag(info), esc(cust["code"]), cust["id"], cust["id"],
        cust["id"], _cust_col(cust, "contact_pause_days", 14) or 14,
        cust["id"], cust["id"],
        stat_rows or "<tr><td colspan='7'>尚無往來品項紀錄</td></tr>",
        order_rows or "<tr><td colspan='4'>尚無訂單紀錄</td></tr>",
        ship_rows or "<tr><td colspan='3'>尚無出貨紀錄</td></tr>",
        log_rows or "<tr><td colspan='4'>尚無聯繫紀錄</td></tr>")
    return layout(user, "客戶 " + (cust["name"] or ""), body)


# ---------------------------------------------------------------- 客戶訂單
def page_orders_list(conn, user, q):
    rows = conn.execute(
        "SELECT o.*, c.name cust_name FROM customer_orders o "
        "LEFT JOIN customers c ON c.code=o.customer_code "
        "ORDER BY o.order_date DESC, o.id DESC").fetchall()
    show_price = can_cost(user)
    head = ("<tr><th>訂單號</th><th>客戶</th><th>訂單日期</th><th>狀態</th>")
    if show_price:
        head += "<th class='num'>金額</th>"
    head += "<th>備註</th></tr>"
    trs = ""
    for r in rows:
        trs += ("<tr><td><a href='/orders/%d'>%s</a></td><td>%s %s</td>"
                "<td>%s</td><td>%s</td>" % (
                    r["id"], esc(r["order_no"]), esc(r["customer_code"]),
                    esc(r["cust_name"]), esc(r["order_date"]), esc(r["status"])))
        if show_price:
            amt = conn.execute(
                "SELECT COALESCE(SUM(qty*price),0) v FROM customer_order_items "
                "WHERE order_id=?", (r["id"],)).fetchone()["v"]
            trs += "<td class='num'>%s</td>" % money(amt)
        trs += "<td>%s</td></tr>" % esc(r["note"])
    body = msg_html(q) + """<div class='card'><h2>客戶訂單</h2>
<p><a class='btn' href='/orders/new'>新增客戶訂單</a></p>
<table>%s%s</table>
<p class='note'>登記客戶訂單後，系統會依訂單日期計算每位客戶的平均訂貨間隔，
逾期未下單時在「訂貨提醒」提醒。訂單可一鍵轉成出貨單。</p></div>""" % (head, trs)
    return layout(user, "客戶訂單", body)


def page_order_new(conn, user, q):
    custs = conn.execute("SELECT * FROM customers ORDER BY code").fetchall()
    preset = q.get("customer", [""])[0]
    cust_opts = "".join(
        "<option value='%s'%s>%s %s</option>" % (
            esc(c["code"]), " selected" if c["code"] == preset else "",
            esc(c["code"]), esc(c["name"])) for c in custs)
    show_price = can_cost(user)
    price_head = "<th>單價</th>" if show_price else ""
    body = msg_html(q) + """<div class='card'><h2>新增客戶訂單</h2>
<form method='post' action='/orders/new'>
<div class='frow'>
<div><label>客戶</label><select name='customer_code' required>
<option value=''>-- 請選擇客戶 --</option>%s</select></div>
<div><label>訂單日期</label><input name='order_date' type='date' value='%s'></div>
<div><label>備註</label><input name='note'></div></div>
<h3>加入品項（搜尋我司料號／客戶料號／規格，點選加入）</h3>
<input id='kw' placeholder='輸入關鍵字搜尋品項' style='width:320px' oninput='search()'>
<div id='results'></div><br>
<table><tr><th>我司料號</th><th>客戶料號</th><th>品名/規格</th><th>庫存</th>
<th>數量(PCS)</th>%s<th></th></tr><tbody id='rows'></tbody></table>
<br><button type='submit'>建立訂單</button>
<a class='btn gray' href='/orders'>返回</a></form>
<p class='note'>單價預設帶賣價可改。建立訂單不會扣庫存，出貨時再由訂單轉出貨單。</p></div>
<script>
var SHOW_PRICE=%s; var added={};
function search(){
  var kw=document.getElementById('kw').value.trim();
  if(kw.length<1){document.getElementById('results').innerHTML='';return;}
  fetch('/api/item-search?q='+encodeURIComponent(kw)).then(r=>r.json())
   .then(function(list){
     document.getElementById('results').innerHTML=list.map(function(it){
       return "<div><a href='#' onclick='addItem("+JSON.stringify(it)+");return false;'>"
        +"＋ "+(it.our_code||"")+" "+(it.cust_code||"")+" "+(it.name||"")
        +" "+(it.spec||"")+"（庫存 "+it.stock+"）</a></div>";
     }).join('')||"<div class='note'>查無品項</div>";
   });
}
function addItem(it,presetQty,presetPrice){
  if(added[it.id]){alert('此品項已加入');return;}
  added[it.id]=it;
  var priceCell=SHOW_PRICE
    ? "<td><input type='number' step='any' name='price_"+it.id+"' value='"+it.sell_price+"'></td>"
    : "<input type='hidden' name='price_"+it.id+"' value='"+it.sell_price+"'>";
  var tr="<tr id='row_"+it.id+"'><td>"+(it.our_code||"")
   +"<input type='hidden' name='item_id' value='"+it.id+"'></td>"
   +"<td>"+(it.cust_code||"")+"</td><td>"+(it.name||"")+" "+(it.spec||"")+"</td>"
   +"<td>"+it.stock+"</td>"
   +"<td><input type='number' name='qty_"+it.id+"' min='1'></td>"
   +priceCell
   +"<td><a href='#' onclick='delItem("+it.id+");return false;'>移除</a></td></tr>";
  document.getElementById('rows').insertAdjacentHTML('beforeend',tr);
  document.getElementById('results').innerHTML='';
  document.getElementById('kw').value='';
}
function delItem(id){delete added[id];document.getElementById('row_'+id).remove();}
</script>""" % (cust_opts, today_str(), price_head,
                "true" if show_price else "false")
    return layout(user, "新增客戶訂單", body)


def create_order(conn, user, form):
    cust_code = form.get("customer_code", [""])[0].strip()
    if not cust_code:
        raise ValueError("請選擇客戶")
    order_date = form.get("order_date", [today_str()])[0] or today_str()
    lines = []
    for sid in form.get("item_id", []):
        qty = int(float(form.get("qty_" + sid, ["0"])[0] or 0))
        price = float(form.get("price_" + sid, ["0"])[0] or 0)
        if qty > 0:
            lines.append((int(sid), qty, price))
    if not lines:
        raise ValueError("請至少加入一個品項並填數量")
    cur = conn.execute(
        "INSERT INTO customer_orders(customer_code,order_date,status,note,created_by)"
        " VALUES(?,?,'未出貨',?,?)",
        (cust_code, order_date, form.get("note", [""])[0],
         user["display_name"]))
    order_id = cur.lastrowid
    conn.execute("UPDATE customer_orders SET order_no=? WHERE id=?",
                 ("CO%s-%04d" % (order_date.replace("-", ""), order_id), order_id))
    for item_id, qty, price in lines:
        if not conn.execute("SELECT id FROM items WHERE id=?",
                            (item_id,)).fetchone():
            raise ValueError("品項不存在")
        conn.execute(
            "INSERT INTO customer_order_items(order_id,item_id,qty,price)"
            " VALUES(?,?,?,?)", (order_id, item_id, qty, price))
    conn.execute("UPDATE customers SET pause_until=NULL WHERE code=?", (cust_code,))
    return order_id


def page_order_detail(conn, user, order_id, q):
    o = conn.execute(
        "SELECT o.*, c.name cust_name, c.id cust_id FROM customer_orders o "
        "LEFT JOIN customers c ON c.code=o.customer_code WHERE o.id=?",
        (order_id,)).fetchone()
    if not o:
        return layout(user, "客戶訂單", "<div class='card'>找不到訂單。</div>")
    items = conn.execute(
        "SELECT coi.*, i.our_code, i.cust_code, i.name, i.spec, i.stock "
        "FROM customer_order_items coi JOIN items i ON i.id=coi.item_id "
        "WHERE coi.order_id=?", (order_id,)).fetchall()
    show_price = can_cost(user)
    head = ("<tr><th>我司料號</th><th>客戶料號</th><th>品名/規格</th>"
            "<th class='num'>數量(PCS)</th><th class='num'>目前庫存</th>")
    if show_price:
        head += "<th class='num'>單價</th><th class='num'>金額</th>"
    head += "</tr>"
    trs, total = "", 0
    for r in items:
        total += r["qty"] * r["price"]
        trs += ("<tr><td>%s</td><td>%s</td><td>%s %s</td>"
                "<td class='num'>%d</td><td class='num'>%d</td>" % (
                    esc(r["our_code"]), esc(r["cust_code"]), esc(r["name"]),
                    esc(r["spec"]), r["qty"], r["stock"]))
        if show_price:
            trs += "<td class='num'>%s</td><td class='num'>%s</td>" % (
                money(r["price"]), money(r["qty"] * r["price"]))
        trs += "</tr>"
    actions = ""
    if o["status"] == "未出貨":
        actions += ("<a class='btn' href='/shipments/new?order=%d'>轉出貨單</a> "
                    "<form method='post' action='/orders/%d/cancel' "
                    "style='display:inline' onsubmit=\"return confirm('確定取消這張訂單？')\">"
                    "<button type='submit' class='btn gray'>取消訂單</button></form>"
                    % (o["id"], o["id"]))
    elif o["status"] == "已出貨" and o["shipment_id"]:
        actions += "<a class='btn' href='/shipments/%d'>查看出貨單</a>" % o["shipment_id"]
    body = msg_html(q) + """<div class='card'><h2>客戶訂單 %s</h2>
<p>客戶：%s %s　訂單日期：%s　狀態：<b>%s</b>　備註：%s</p>
<table>%s%s</table>
%s<p>%s <a class='btn gray' href='/orders'>返回訂單列表</a></p></div>""" % (
        esc(o["order_no"]), esc(o["customer_code"]), esc(o["cust_name"]),
        esc(o["order_date"]), esc(o["status"]), esc(o["note"]), head, trs,
        ("<p style='text-align:right;font-size:16px'><b>訂單金額：%s 元</b></p>"
         % money(total)) if show_price else "", actions)
    return layout(user, "訂單 " + (o["order_no"] or ""), body)



# ---------------------------------------------------------------- 訂貨提醒/關心信
def page_reminders(conn, user, q):
    due = due_reminders(conn)
    cards = ""
    for cust, info in due:
        stats = customer_item_stats(conn, cust["code"])[:5]
        stat_rows = "".join(
            "<tr><td>%s</td><td>%s %s</td><td class='num'>%d</td>"
            "<td class='num'>%s</td><td>%s</td></tr>" % (
                esc(s["item"]["cust_code"]), esc(s["item"]["name"]),
                esc(s["item"]["spec"]), s["last_qty"],
                money(round(s["avg_qty"], 1)), esc(s["last_date"]))
            for s in stats)
        cards += """<div class='card'>
<h2>%s %s <span class='tag red'>逾期 %d 天未下單</span></h2>
<p>聯絡人：%s　電話：%s　Email：%s<br>
平均訂貨間隔：%d 天（%s）　上次下單：%s　預計下單：%s（容忍 %d 天）</p>
<table><tr><th>客戶料號</th><th>品名/規格</th><th class='num'>上次數量</th>
<th class='num'>平均數量</th><th>最後訂購日期</th></tr>%s</table>
<p><a class='btn' href='/customers/%d/mail'>生成關心 Mail 草稿</a>
<a class='btn gray' href='/customers/%d'>客戶詳情</a></p>
<form method='post' action='/customers/%d/contacted' style='display:inline'>
<button type='submit'>標記已聯繫（暫停 %s 天）</button></form>
<form method='post' action='/customers/%d/pause' style='display:inline'>
<input name='days' type='number' value='30' min='1' style='width:70px'> 天
<button type='submit' class='btn gray'>暫停提醒</button></form>
</div>""" % (
            esc(cust["code"]), esc(cust["name"]), info["overdue_days"],
            esc(cust["contact"]), esc(cust["phone"]),
            esc(_cust_col(cust, "email")), info["interval"],
            esc(info["interval_source"]),
            info["last_date"].isoformat(), info["expected_date"].isoformat(),
            info["tolerance"],
            stat_rows or "<tr><td colspan='5'>尚無品項紀錄</td></tr>",
            cust["id"], cust["id"], cust["id"],
            _cust_col(cust, "contact_pause_days", 14) or 14, cust["id"])
    if not due:
        cards = ("<div class='card'><h2>訂貨提醒</h2>"
                 "<p>目前沒有逾期未下單的客戶。</p></div>")
    body = msg_html(q) + """<div class='card'><h2>客戶訂貨區間提醒</h2>
<p class='note'>算法：每位客戶的平均訂貨間隔，優先用客戶編輯頁手動設定的天數，
否則用歷史訂單日期的平均間隔（沒有訂單紀錄時用出貨日期）。
預計下單日＝上次下單日＋平均間隔；今天超過預計下單日＋容忍天數（預設7天）
仍未收到新訂單，就會列在這裡。標記已聯繫後會暫停提醒一段期間（預設14天，
可在客戶編輯頁調整）。</p></div>""" + cards
    return layout(user, "訂貨提醒", body)


def build_care_mail(conn, cust):
    info = customer_reminder_info(conn, cust)
    stats = customer_item_stats(conn, cust["code"])[:5]
    contact = cust["contact"] or "採購窗口"
    subject = "【%s】關心貴公司近期補貨需求" % COMPANY
    lines = []
    for s in stats:
        lines.append("・客戶料號 %s｜%s %s｜上次訂購 %d PCS（%s），平均每次約 %s PCS"
                     % (s["item"]["cust_code"] or "—", s["item"]["name"] or "",
                        s["item"]["spec"] or "", s["last_qty"],
                        s["last_date"], money(round(s["avg_qty"], 1))))
    items_text = "\n".join(lines) if lines else "・（尚無往來品項紀錄）"
    last_text = info["last_date"].isoformat() if info["last_date"] else "—"
    body = """%s 您好：

我是%s。距貴公司上次下單（%s）已有一段時間，
平常貴公司大約每 %s 天會訂購一次，這次尚未收到新訂單，
特地來關心一下，是否需要補貨，或是訂單還在作業中忘了寄出呢？

貴公司常訂購的品項如下，方便您確認：
%s

如需補貨，歡迎回覆數量，我們會儘快為您安排出貨；
若近期暫無需求，也請不吝告知，謝謝您。

敬祝 商祺

%s
地址：%s
電話：%s""" % (
        contact, COMPANY, last_text,
        info["interval"] if info["interval"] else "—",
        items_text, COMPANY, COMPANY_ADDR, COMPANY_TEL)
    return subject, body


def page_mail_draft(conn, user, cust_id, q):
    cust = conn.execute("SELECT * FROM customers WHERE id=?", (cust_id,)).fetchone()
    if not cust:
        return layout(user, "關心 Mail", "<div class='card'>找不到客戶。</div>")
    subject, mail_body = build_care_mail(conn, cust)
    already = conn.execute(
        "SELECT id FROM customer_contact_logs WHERE customer_code=? "
        "AND log_type='關心Mail草稿' AND log_date=?",
        (cust["code"], today_str())).fetchone()
    if not already:
        conn.execute(
            "INSERT INTO customer_contact_logs(customer_code,log_type,log_date,"
            "detail,created_by) VALUES(?,?,?,?,?)",
            (cust["code"], "關心Mail草稿", today_str(),
             "生成關心信草稿（尚未寄出）", user["display_name"]))
        conn.commit()
    email = _cust_col(cust, "email") or ""
    body = msg_html(q) + """<div class='card'><h2>關心 Mail 草稿：%s %s</h2>
<p class='warn'>系統不會自動寄信。請確認內容後，用「複製內容」貼到你的信箱，
或用「郵件程式開啟」帶入草稿，再由你本人按下寄出。</p>
<div class='frow'>
<div><label>收件人 Email</label>
<input id='mail_to' type='email' value='%s' style='width:300px'></div>
<div><label>主旨</label>
<input id='mail_subject' value='%s' style='width:420px'></div></div>
<label>內文（可直接修改）</label>
<textarea id='mail_body' rows='18' style='width:100%%'>%s</textarea>
<p><button type='button' onclick='copyMail()'>複製內容（主旨＋內文）</button>
<button type='button' onclick='openMail()'>用郵件程式開啟</button>
<a class='btn gray' href='/reminders'>返回提醒清單</a>
<a class='btn gray' href='/customers/%d'>客戶詳情</a></p>
<form method='post' action='/customers/%d/contacted'>
<button type='submit'>已寄出／已聯繫，標記並暫停提醒 %s 天</button></form>
<p class='note'>生成草稿已記錄在客戶聯繫紀錄；標記已聯繫後，
這段期間內不會再提醒這位客戶。</p></div>
<script>
function copyMail(){
  var text="主旨："+document.getElementById('mail_subject').value+"\\n\\n"
          +document.getElementById('mail_body').value;
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(text).then(function(){alert('已複製，可貼到你的信箱寄出。');});
  }else{
    var ta=document.getElementById('mail_body');ta.select();
    document.execCommand('copy');alert('已複製內文，可貼到你的信箱寄出。');
  }
}
function openMail(){
  var to=document.getElementById('mail_to').value.trim();
  var url='mailto:'+encodeURIComponent(to)
    +'?subject='+encodeURIComponent(document.getElementById('mail_subject').value)
    +'&body='+encodeURIComponent(document.getElementById('mail_body').value);
  window.location.href=url;
}
</script>""" % (
        esc(cust["code"]), esc(cust["name"]), esc(email), esc(subject),
        esc(mail_body), cust["id"], cust["id"],
        _cust_col(cust, "contact_pause_days", 14) or 14)
    return layout(user, "關心 Mail 草稿", body)



# ---------------------------------------------------------------- 庫存/進出明細
def page_stock(conn, user, q):
    return page_items(conn, user, q)


def page_moves(conn, user, q):
    item_id = q.get("item", [""])[0]
    item = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
    if not item:
        return layout(user, "進出明細", "<div class='card'>找不到品項。</div>")
    rows = conn.execute(
        "SELECT * FROM stock_moves WHERE item_id=? ORDER BY move_date DESC,id DESC",
        (item_id,)).fetchall()
    trs = "".join(
        "<tr><td>%s</td><td>%s</td><td class='num'>%+d</td><td>%s</td><td>%s</td></tr>"
        % (esc(r["move_date"]), esc(r["move_type"]), r["qty"],
           esc(r["note"]), esc(r["created_by"])) for r in rows)
    body = """<div class='card'><h2>進出明細：%s</h2>
<p>目前庫存 <b>%d PCS</b>，外包中 <b>%d PCS</b></p>
<table><tr><th>日期</th><th>類型</th><th class='num'>數量增減</th><th>備註</th><th>經手人</th></tr>
%s</table><p><a class='btn gray' href='/items'>返回品項</a></p></div>""" % (
        esc(item_label(item)), item["stock"], item["outsource_stock"], trs)
    return layout(user, "進出明細", body)


def add_move(conn, item_id, move_type, qty, ref_type, ref_id, move_date, note, user):
    conn.execute(
        "INSERT INTO stock_moves(item_id,move_type,qty,ref_type,ref_id,move_date,note,created_by)"
        " VALUES(?,?,?,?,?,?,?,?)",
        (item_id, move_type, qty, ref_type, ref_id, move_date, note,
         user["display_name"] or user["username"]))


# ---------------------------------------------------------------- 採購單
def page_purchase_list(conn, user, q):
    rows = conn.execute(
        "SELECT p.*, s.name sup_name FROM purchase_orders p "
        "LEFT JOIN suppliers s ON s.code=p.supplier_code ORDER BY p.id DESC").fetchall()
    trs = ""
    for r in rows:
        amt = conn.execute(
            "SELECT COALESCE(SUM(qty*price),0) v FROM po_items WHERE po_id=?",
            (r["id"],)).fetchone()["v"]
        trs += ("<tr><td><a href='/purchase/%d'>%s</a></td><td>%s %s</td><td>%s</td>"
                "<td>%s</td><td class='num'>%s</td><td><span class='tag'>%s</span></td></tr>"
                % (r["id"], esc(r["po_no"]), esc(r["supplier_code"]),
                   esc(r["sup_name"]), esc(r["order_date"]),
                   esc(r["expect_date"]), money(amt), esc(r["status"])))
    body = msg_html(q) + """<div class='card'><h2>採購單</h2>
<p><a class='btn' href='/purchase/new'>開採購單</a></p>
<table><tr><th>採購單號</th><th>廠商</th><th>訂購日</th><th>預計交期</th>
<th class='num'>金額</th><th>狀態</th></tr>%s</table></div>""" % trs
    return layout(user, "採購單", body)


def page_purchase_new(conn, user, q):
    sups = conn.execute("SELECT * FROM suppliers ORDER BY code").fetchall()
    cats = conn.execute("SELECT * FROM categories ORDER BY sort,id").fetchall()
    sup_opts = "".join("<option value='%s'>%s %s</option>"
                       % (esc(s["code"]), esc(s["code"]), esc(s["name"]))
                       for s in sups)
    cat_opts = "".join("<option value='%d'>%s</option>" % (c["id"], esc(c["name"]))
                       for c in cats)
    body = msg_html(q) + """<div class='card'><h2>開採購單</h2>
<form method='post' action='/purchase/new' id='poform'>
<div class='frow'>
<div><label>廠商代號（選了自動帶出該廠商品項）</label>
<select name='supplier_code' id='sup' required onchange='loadItems()'>
<option value=''>-- 請選擇廠商 --</option>%s</select></div>
<div><label>訂購日</label><input name='order_date' type='date' value='%s'></div>
<div><label>預計交期</label><input name='expect_date' type='date'></div>
<div><label>備註</label><input name='note'></div></div>
<h3>品項（勾選要採購的，填數量；單價預設帶進價可改）</h3>
<table><tr><th>選</th><th>我司料號</th><th>品名/規格</th><th>目前庫存</th>
<th>採購數量(PCS)</th><th>單價</th></tr><tbody id='rows'>
<tr><td colspan='6' class='note'>請先選擇廠商代號</td></tr></tbody></table>
<br><button type='submit'>建立採購單</button>
<a class='btn gray' href='/purchase'>返回</a></form></div>
<div class='card'><h3>這家廠商還沒有的品項？當場新增（自動綁定廠商代號）</h3>
<div class='frow'>
<div><label>大類</label><select id='qi_cat'>%s</select></div>
<div><label>我司料號</label><input id='qi_our'></div>
<div><label>客戶料號</label><input id='qi_cust'></div>
<div><label>品名</label><input id='qi_name'></div>
<div><label>規格尺寸</label><input id='qi_spec'></div>
<div><label>材質</label><input id='qi_mat'></div>
<div><label>電鍍</label><input id='qi_plat'></div>
<div><label>進價</label><input id='qi_buy' type='number' step='any'></div>
<div><label>賣價</label><input id='qi_sell' type='number' step='any'></div>
<div><label>單重(g)</label><input id='qi_w' type='number' step='any'></div></div>
<button type='button' onclick='quickAdd()'>新增品項並加入採購單</button>
<span id='qi_msg' class='note'></span></div>
<script>
function rowHtml(it){
  return "<tr><td><input type='checkbox' name='sel' value='"+it.id+"' checked></td>"
   +"<td>"+(it.our_code||"")+"</td><td>"+(it.name||"")+" "+(it.spec||"")+"</td>"
   +"<td>"+it.stock+"</td>"
   +"<td><input type='number' name='qty_"+it.id+"' min='1'></td>"
   +"<td><input type='number' step='any' name='price_"+it.id+"' value='"+it.buy_price+"'></td></tr>";
}
function loadItems(){
  var code=document.getElementById('sup').value;
  if(!code)return;
  fetch('/api/supplier-items?code='+encodeURIComponent(code))
   .then(r=>r.json()).then(function(list){
     var tb=document.getElementById('rows');
     if(!list.length){tb.innerHTML="<tr><td colspan='6' class='note'>這家廠商尚無品項，請用下方表單新增</td></tr>";return;}
     tb.innerHTML=list.map(rowHtml).join('');
   });
}
function quickAdd(){
  var code=document.getElementById('sup').value;
  if(!code){alert('請先選擇廠商代號');return;}
  var fd=new FormData();
  fd.append('supplier_code',code);
  fd.append('category_id',document.getElementById('qi_cat').value);
  fd.append('our_code',document.getElementById('qi_our').value);
  fd.append('cust_code',document.getElementById('qi_cust').value);
  fd.append('name',document.getElementById('qi_name').value);
  fd.append('spec',document.getElementById('qi_spec').value);
  fd.append('material',document.getElementById('qi_mat').value);
  fd.append('plating',document.getElementById('qi_plat').value);
  fd.append('buy_price',document.getElementById('qi_buy').value||0);
  fd.append('sell_price',document.getElementById('qi_sell').value||0);
  fd.append('unit_weight_g',document.getElementById('qi_w').value||0);
  fetch('/api/items/quick',{method:'POST',body:new URLSearchParams(fd)})
   .then(r=>r.json()).then(function(it){
     var tb=document.getElementById('rows');
     if(tb.querySelector('td[colspan]'))tb.innerHTML='';
     tb.insertAdjacentHTML('beforeend',rowHtml(it));
     document.getElementById('qi_msg').textContent='已新增品項並加入採購單';
   });
}
</script>""" % (sup_opts, today_str(), cat_opts)
    return layout(user, "開採購單", body)


def create_purchase(conn, user, form):
    sup = form.get("supplier_code", [""])[0].strip()
    if not sup:
        raise ValueError("請選擇廠商")
    sels = form.get("sel", [])
    lines = []
    for sid in sels:
        qty = int(float(form.get("qty_" + sid, ["0"])[0] or 0))
        price = float(form.get("price_" + sid, ["0"])[0] or 0)
        if qty > 0:
            lines.append((int(sid), qty, price))
    if not lines:
        raise ValueError("請至少勾選一個品項並填數量")
    order_date = form.get("order_date", [today_str()])[0] or today_str()
    cur = conn.execute(
        "INSERT INTO purchase_orders(supplier_code,order_date,expect_date,note,created_by)"
        " VALUES(?,?,?,?,?)",
        (sup, order_date, form.get("expect_date", [""])[0],
         form.get("note", [""])[0], user["display_name"]))
    po_id = cur.lastrowid
    po_no = "PO%s-%04d" % (order_date.replace("-", ""), po_id)
    conn.execute("UPDATE purchase_orders SET po_no=? WHERE id=?", (po_no, po_id))
    for item_id, qty, price in lines:
        conn.execute("INSERT INTO po_items(po_id,item_id,qty,price) VALUES(?,?,?,?)",
                     (po_id, item_id, qty, price))
    return po_id


def page_purchase_detail(conn, user, po_id):
    po = conn.execute(
        "SELECT p.*, s.name sup_name, s.contact, s.phone FROM purchase_orders p "
        "LEFT JOIN suppliers s ON s.code=p.supplier_code WHERE p.id=?",
        (po_id,)).fetchone()
    if not po:
        return layout(user, "採購單", "<div class='card'>找不到採購單。</div>")
    items = conn.execute(
        "SELECT pi.*, i.our_code, i.cust_code, i.name, i.spec, i.material, i.plating "
        "FROM po_items pi JOIN items i ON i.id=pi.item_id WHERE pi.po_id=?",
        (po_id,)).fetchall()
    total = sum(r["qty"] * r["price"] for r in items)
    trs = "".join(
        "<tr><td>%d</td><td>%s</td><td>%s %s</td><td>%s</td><td>%s</td>"
        "<td class='num'>%d</td><td class='num'>%s</td><td class='num'>%s</td>"
        "<td class='num'>%d</td></tr>" % (
            i + 1, esc(r["our_code"]), esc(r["name"]), esc(r["spec"]),
            esc(r["material"]), esc(r["plating"]), r["qty"], money(r["price"]),
            money(r["qty"] * r["price"]), r["received_qty"])
        for i, r in enumerate(items))
    body = """<div class='card'>
<div class='print-head'><div class='co'>%s</div>
<div>%s　電話 %s</div><h2>採 購 單</h2></div>
<p>採購單號：%s　訂購日：%s　預計交期：%s　狀態：%s</p>
<p>廠商：%s %s　聯絡人：%s　電話：%s</p>
<table><tr><th>項次</th><th>我司料號</th><th>品名/規格</th><th>材質</th><th>電鍍</th>
<th class='num'>數量(PCS)</th><th class='num'>單價</th><th class='num'>金額</th>
<th class='num'>已進料</th></tr>%s
<tr><td colspan='7' class='num'><b>合計</b></td><td class='num'><b>%s</b></td><td></td></tr>
</table><p>備註：%s</p>
<p class='noprint'><button onclick='window.print()'>列印採購單</button>
<a class='btn' href='/receive?po=%d'>依此單進料登記</a>
<a class='btn gray' href='/purchase'>返回列表</a></p></div>""" % (
        COMPANY, COMPANY_ADDR, COMPANY_TEL, esc(po["po_no"]),
        esc(po["order_date"]), esc(po["expect_date"]), esc(po["status"]),
        esc(po["supplier_code"]), esc(po["sup_name"]), esc(po["contact"]),
        esc(po["phone"]), trs, money(total), esc(po["note"]), po_id)
    return layout(user, "採購單 " + (po["po_no"] or ""), body)


# ---------------------------------------------------------------- 進料登記
def page_receive(conn, user, q):
    po_id = q.get("po", [""])[0]
    pos = conn.execute(
        "SELECT p.*, s.name sup_name FROM purchase_orders p "
        "LEFT JOIN suppliers s ON s.code=p.supplier_code "
        "WHERE p.status!='已進料完成' ORDER BY p.id DESC").fetchall()
    po_opts = "<option value=''>（直接進料，不依採購單）</option>" + "".join(
        "<option value='%d'%s>%s %s %s</option>" % (
            p["id"], " selected" if str(p["id"]) == po_id else "",
            esc(p["po_no"]), esc(p["supplier_code"]), esc(p["sup_name"]))
        for p in pos)
    sups = conn.execute("SELECT * FROM suppliers ORDER BY code").fetchall()
    sup_opts = "".join("<option value='%s'>%s %s</option>"
                       % (esc(s["code"]), esc(s["code"]), esc(s["name"]))
                       for s in sups)
    recent = conn.execute(
        "SELECT r.*, i.our_code, i.name, i.spec FROM receipts r "
        "JOIN items i ON i.id=r.item_id ORDER BY r.id DESC LIMIT 20").fetchall()
    trs = "".join(
        "<tr><td>%s</td><td>%s</td><td>%s %s %s</td><td class='num'>%d</td>"
        "<td class='num'>%s</td><td class='num'>%s</td><td>%s</td></tr>" % (
            esc(r["recv_date"]), esc(r["supplier_code"]), esc(r["our_code"]),
            esc(r["name"]), esc(r["spec"]), r["qty"], money(r["price"]),
            money(r["qty"] * r["price"]), esc(r["closing_month"]))
        for r in recent)
    body = msg_html(q) + """<div class='card'><h2>進料登記</h2>
<form method='post' action='/receive'>
<div class='frow'>
<div><label>依採購單進料（選了自動帶出未進完品項）</label>
<select name='po_id' id='po' onchange='loadPo()'>%s</select></div>
<div><label>廠商代號（直接進料時選）</label>
<select name='supplier_code' id='sup' onchange='loadSupItems()'>
<option value=''>-- 選擇廠商 --</option>%s</select></div>
<div><label>進料日期</label><input name='recv_date' type='date' value='%s'></div>
<div><label>備註</label><input name='note'></div></div>
<table><tr><th>選</th><th>我司料號</th><th>品名/規格</th><th>未進數量</th>
<th>本次進料數量(PCS)</th><th>單價</th></tr><tbody id='rows'>
<tr><td colspan='6' class='note'>請先選擇採購單或廠商</td></tr></tbody></table>
<br><button type='submit'>登記進料（庫存增加、產生應付帳款）</button></form>
<p class='note'>進料後庫存自動增加，並依廠商付款條件產生應付帳款；
關帳月份以進料日期判定（25號含以前算當月，26號以後算次月）。</p></div>
<div class='card'><h2>最近進料紀錄</h2>
<table><tr><th>日期</th><th>廠代</th><th>品項</th><th class='num'>數量</th>
<th class='num'>單價</th><th class='num'>金額</th><th>關帳月</th></tr>%s</table></div>
<script>
function rowHtml(it,remain){
  return "<tr><td><input type='checkbox' name='sel' value='"+it.id+"' checked></td>"
   +"<td>"+(it.our_code||"")+"</td><td>"+(it.name||"")+" "+(it.spec||"")+"</td>"
   +"<td>"+(remain===null?"-":remain)+"</td>"
   +"<td><input type='number' name='qty_"+it.id+"' min='1' value='"+(remain||"")+"'></td>"
   +"<td><input type='number' step='any' name='price_"+it.id+"' value='"+it.price+"'></td></tr>";
}
function loadPo(){
  var id=document.getElementById('po').value; if(!id)return;
  fetch('/api/po-items?po='+id).then(r=>r.json()).then(function(list){
    document.getElementById('rows').innerHTML=
      list.length?list.map(function(it){return rowHtml(it,it.remain)}).join('')
      :"<tr><td colspan='6' class='note'>此採購單已全部進料完成</td></tr>";
  });
}
function loadSupItems(){
  var code=document.getElementById('sup').value; if(!code)return;
  fetch('/api/supplier-items?code='+encodeURIComponent(code))
   .then(r=>r.json()).then(function(list){
     document.getElementById('rows').innerHTML=list.map(function(it){
       it.price=it.buy_price; return rowHtml(it,null)}).join('');
   });
}
if(document.getElementById('po').value)loadPo();
</script>""" % (po_opts, sup_opts, today_str(), trs)
    return layout(user, "進料登記", body)


def do_receive(conn, user, form):
    po_id = form.get("po_id", [""])[0]
    recv_date = form.get("recv_date", [today_str()])[0] or today_str()
    cm = closing_month(recv_date)
    if po_id:
        po = conn.execute("SELECT * FROM purchase_orders WHERE id=?",
                          (po_id,)).fetchone()
        if not po:
            raise ValueError("找不到採購單")
        sup_code = po["supplier_code"]
    else:
        sup_code = form.get("supplier_code", [""])[0].strip()
        if not sup_code:
            raise ValueError("請選擇採購單或廠商")
    sup = conn.execute("SELECT * FROM suppliers WHERE code=?",
                       (sup_code,)).fetchone()
    pay_days = sup["pay_days"] if sup else 30
    total = 0
    count = 0
    for sid in form.get("sel", []):
        qty = int(float(form.get("qty_" + sid, ["0"])[0] or 0))
        price = float(form.get("price_" + sid, ["0"])[0] or 0)
        if qty <= 0:
            continue
        item_id = int(sid)
        cur = conn.execute(
            "INSERT INTO receipts(po_id,supplier_code,item_id,qty,price,recv_date,closing_month,note)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (int(po_id) if po_id else None, sup_code, item_id, qty, price,
             recv_date, cm, form.get("note", [""])[0]))
        conn.execute("UPDATE items SET stock=stock+? WHERE id=?", (qty, item_id))
        add_move(conn, item_id, "進料", qty, "receipt", cur.lastrowid,
                 recv_date, "廠代 %s" % sup_code, user)
        if po_id:
            conn.execute(
                "UPDATE po_items SET received_qty=received_qty+? "
                "WHERE po_id=? AND item_id=?", (qty, int(po_id), item_id))
        total += qty * price
        count += 1
    if count == 0:
        raise ValueError("請勾選品項並填進料數量")
    if total > 0:
        conn.execute(
            "INSERT INTO payables(supplier_code,source_type,source_id,amount,"
            "closing_month,due_month,created_date,note) VALUES(?,?,?,?,?,?,?,?)",
            (sup_code, "receipt", int(po_id) if po_id else None, total, cm,
             due_month(cm, pay_days), recv_date,
             "進料應付（%s）" % (po["po_no"] if po_id else "直接進料")))
    if po_id:
        remain = conn.execute(
            "SELECT COALESCE(SUM(qty-received_qty),0) v FROM po_items WHERE po_id=?",
            (po_id,)).fetchone()["v"]
        status = "已進料完成" if remain <= 0 else "部分進料"
        conn.execute("UPDATE purchase_orders SET status=? WHERE id=?",
                     (status, int(po_id)))
    return total


# ---------------------------------------------------------------- 外包加工
def page_outsource(conn, user, q):
    items = conn.execute(
        "SELECT i.*, c.name cat_name FROM items i "
        "LEFT JOIN categories c ON c.id=i.category_id ORDER BY i.our_code").fetchall()
    item_opts = "".join(
        "<option value='%d'>%s（庫存%d）</option>"
        % (i["id"], esc(item_label(i)), i["stock"]) for i in items)
    rows = conn.execute(
        "SELECT o.*, i.our_code, i.name, i.spec FROM outsource o "
        "JOIN items i ON i.id=o.item_id ORDER BY o.id DESC LIMIT 50").fetchall()
    trs = ""
    for r in rows:
        back_form = ""
        if r["status"] == "加工中":
            back_form = ("""<form method='post' action='/outsource/%d/back' style='display:inline'>
<input name='qty_back' type='number' min='1' placeholder='回來數量' style='width:90px'>
<input name='fee' type='number' step='any' placeholder='加工費' style='width:90px'>
<button class='small' type='submit'>登記回來</button></form>""" % r["id"])
        trs += ("<tr><td>%s</td><td>%s %s %s</td><td>%s %s</td>"
                "<td class='num'>%d</td><td class='num'>%d</td><td>%s</td>"
                "<td class='num'>%s</td><td><span class='tag %s'>%s</span></td><td>%s</td></tr>"
                % (esc(r["out_date"]), esc(r["our_code"]), esc(r["name"]),
                   esc(r["spec"]), esc(r["factory_code"]), esc(r["factory_name"]),
                   r["qty_out"], r["qty_back"], esc(r["back_date"]),
                   money(r["fee"]), "green" if r["status"] == "已回來" else "",
                   esc(r["status"]), back_form))
    body = msg_html(q) + """<div class='card'><h2>外包加工送出登記</h2>
<form method='post' action='/outsource'>
<div class='frow'>
<div><label>品項</label><select name='item_id' required>%s</select></div>
<div><label>加工廠代號</label><input name='factory_code'></div>
<div><label>加工廠名稱</label><input name='factory_name'></div>
<div><label>送出數量(PCS)</label><input name='qty_out' type='number' min='1' required></div>
<div><label>送出日期</label><input name='out_date' type='date' value='%s'></div>
<div><label>備註</label><input name='note'></div></div>
<button type='submit'>登記送出（在庫減少、外包中增加）</button></form></div>
<div class='card'><h2>外包加工紀錄</h2>
<table><tr><th>送出日</th><th>品項</th><th>加工廠</th><th class='num'>送出</th>
<th class='num'>已回來</th><th>回來日</th><th class='num'>加工費</th><th>狀態</th>
<th>登記回來</th></tr>%s</table>
<p class='note'>加工費登記後會產生應付帳款（依加工廠代號對應廠商付款條件，
找不到廠商時以30天計）。</p></div>""" % (item_opts, today_str(), trs)
    return layout(user, "外包加工", body)


def do_outsource_out(conn, user, form):
    item_id = int(form.get("item_id", ["0"])[0])
    qty = int(float(form.get("qty_out", ["0"])[0] or 0))
    out_date = form.get("out_date", [today_str()])[0] or today_str()
    if qty <= 0:
        raise ValueError("數量必須大於 0")
    cur = conn.execute(
        "INSERT INTO outsource(item_id,factory_code,factory_name,qty_out,out_date,note)"
        " VALUES(?,?,?,?,?,?)",
        (item_id, form.get("factory_code", [""])[0].strip(),
         form.get("factory_name", [""])[0].strip(), qty, out_date,
         form.get("note", [""])[0]))
    conn.execute(
        "UPDATE items SET stock=stock-?, outsource_stock=outsource_stock+? WHERE id=?",
        (qty, qty, item_id))
    add_move(conn, item_id, "外包送出", -qty, "outsource", cur.lastrowid,
             out_date, form.get("factory_name", [""])[0], user)


def do_outsource_back(conn, user, oid, form):
    o = conn.execute("SELECT * FROM outsource WHERE id=?", (oid,)).fetchone()
    if not o:
        raise ValueError("找不到外包紀錄")
    qty = int(float(form.get("qty_back", ["0"])[0] or 0))
    fee = float(form.get("fee", ["0"])[0] or 0)
    if qty <= 0:
        raise ValueError("回來數量必須大於 0")
    back_date = today_str()
    new_back = o["qty_back"] + qty
    status = "已回來" if new_back >= o["qty_out"] else "加工中"
    conn.execute(
        "UPDATE outsource SET qty_back=?, back_date=?, fee=fee+?, status=? WHERE id=?",
        (new_back, back_date, fee, status, oid))
    conn.execute(
        "UPDATE items SET stock=stock+?, outsource_stock=outsource_stock-? WHERE id=?",
        (qty, qty, o["item_id"]))
    add_move(conn, o["item_id"], "外包回來", qty, "outsource", oid,
             back_date, o["factory_name"] or "", user)
    if fee > 0:
        sup = conn.execute("SELECT * FROM suppliers WHERE code=?",
                           (o["factory_code"],)).fetchone()
        pay_days = sup["pay_days"] if sup else 30
        cm = closing_month(back_date)
        conn.execute(
            "INSERT INTO payables(supplier_code,source_type,source_id,amount,"
            "closing_month,due_month,created_date,note) VALUES(?,?,?,?,?,?,?,?)",
            (o["factory_code"] or o["factory_name"], "outsource", oid, fee, cm,
             due_month(cm, pay_days), back_date, "外包加工費"))


# ---------------------------------------------------------------- 出貨單
def page_shipments_list(conn, user, q):
    rows = conn.execute(
        "SELECT s.*, c.name cust_name FROM shipments s "
        "LEFT JOIN customers c ON c.code=s.customer_code ORDER BY s.id DESC").fetchall()
    show_cost = can_cost(user)
    head = ("<tr><th>出貨單號</th><th>客戶</th><th>出貨日</th><th>關帳月</th>"
            "<th class='num'>貨款</th><th class='num'>運費</th><th class='num'>總額</th>")
    if show_cost:
        head += "<th class='num'>成本</th><th class='num'>利潤</th>"
    head += "<th class='num'>總重量(kg)</th></tr>"
    trs = ""
    for r in rows:
        trs += ("<tr><td><a href='/shipments/%d'>%s</a></td><td>%s %s</td><td>%s</td>"
                "<td>%s</td><td class='num'>%s</td><td class='num'>%s</td>"
                "<td class='num'>%s</td>" % (
                    r["id"], esc(r["ship_no"]), esc(r["customer_code"]),
                    esc(r["cust_name"]), esc(r["ship_date"]),
                    esc(r["closing_month"]), money(r["goods_amount"]),
                    money(r["freight"]), money(r["total_amount"])))
        if show_cost:
            trs += "<td class='num'>%s</td><td class='num'>%s</td>" % (
                money(r["total_cost"]), money(r["total_profit"]))
        trs += "<td class='num'>%.2f</td></tr>" % (r["total_weight_g"] / 1000.0)
    body = msg_html(q) + """<div class='card'><h2>出貨單</h2>
<p><a class='btn' href='/shipments/new'>開出貨單</a></p>
<table>%s%s</table></div>""" % (head, trs)
    return layout(user, "出貨單", body)


def page_shipment_new(conn, user, q):
    custs = conn.execute("SELECT * FROM customers ORDER BY code").fetchall()
    cust_opts = "".join("<option value='%s'>%s %s</option>"
                        % (esc(c["code"]), esc(c["code"]), esc(c["name"]))
                        for c in custs)
    rates = conn.execute(
        "SELECT * FROM freight_rates ORDER BY max_weight_kg").fetchall()
    rates_js = json.dumps([[r["max_weight_kg"], r["fee"]] for r in rates])
    body = msg_html(q) + """<div class='card'><h2>開出貨單</h2>
<form method='post' action='/shipments/new' id='shipform'>
<div class='frow'>
<div><label>客戶</label><select name='customer_code' required>
<option value=''>-- 請選擇客戶 --</option>%s</select></div>
<div><label>出貨日期</label><input name='ship_date' type='date' value='%s'></div>
<div><label>備註</label><input name='note'></div></div>
<h3>加入品項（搜尋我司料號／客戶料號／規格，點選加入）</h3>
<input id='kw' placeholder='輸入關鍵字搜尋品項' style='width:320px' oninput='search()'>
<div id='results'></div><br>
<table><tr><th>我司料號</th><th>品名/規格</th><th>庫存</th><th>數量(PCS)</th>
<th>單價</th><th>小計</th><th>重量(kg)</th><th></th></tr>
<tbody id='rows'></tbody></table>
<p style='font-size:16px'>貨款小計：<b id='goods'>0</b> 元　
總重量：<b id='weight'>0</b> kg　運費（依重量級距）：<b id='freight'>0</b> 元　
總額：<b id='total'>0</b> 元</p>
<button type='submit'>建立出貨單（扣庫存、產生應收帳款）</button>
<a class='btn gray' href='/shipments'>返回</a></form>
<p class='note'>單價預設帶賣價可改；運費依總重量級距自動計算（設定頁可修改級距），
計入應收總額。關帳月份：出貨日25號含以前算當月，26號以後算次月。</p></div>
<script>
var RATES=%s;
var added={};
function freight(kg){for(var i=0;i<RATES.length;i++){if(kg<=RATES[i][0])return RATES[i][1];}
 return RATES.length?RATES[RATES.length-1][1]:0;}
function search(){
  var kw=document.getElementById('kw').value.trim();
  if(kw.length<1){document.getElementById('results').innerHTML='';return;}
  fetch('/api/item-search?q='+encodeURIComponent(kw)).then(r=>r.json())
   .then(function(list){
     document.getElementById('results').innerHTML=list.map(function(it){
       return "<div><a href='#' onclick='addItem("+JSON.stringify(it)+");return false;'>"
        +"＋ "+(it.our_code||"")+" "+(it.name||"")+" "+(it.spec||"")
        +"（庫存 "+it.stock+"，賣價 "+it.sell_price+"）</a></div>";
     }).join('')||"<div class='note'>查無品項</div>";
   });
}
function addItem(it){
  if(added[it.id]){alert('此品項已加入');return;}
  added[it.id]=it;
  var tr="<tr id='row_"+it.id+"'><td>"+(it.our_code||"")
   +"<input type='hidden' name='item_id' value='"+it.id+"'></td>"
   +"<td>"+(it.name||"")+" "+(it.spec||"")+"</td><td>"+it.stock+"</td>"
   +"<td><input type='number' name='qty_"+it.id+"' min='1' value='"+(presetQty||"")+"' oninput='calc()'></td>"
   +"<td><input type='number' step='any' name='price_"+it.id+"' value='"+(presetPrice!=null?presetPrice:it.sell_price)+"' oninput='calc()'></td>"
   +"<td id='sub_"+it.id+"'>0</td><td id='w_"+it.id+"'>0</td>"
   +"<td><a href='#' onclick='delItem("+it.id+");return false;'>移除</a></td></tr>";
  document.getElementById('rows').insertAdjacentHTML('beforeend',tr);
  document.getElementById('results').innerHTML='';
  document.getElementById('kw').value='';
}
function delItem(id){delete added[id];document.getElementById('row_'+id).remove();calc();}
function calc(){
  var goods=0,kg=0;
  for(var id in added){
    var q=parseFloat(document.querySelector("[name=qty_"+id+"]").value)||0;
    var p=parseFloat(document.querySelector("[name=price_"+id+"]").value)||0;
    var w=q*(added[id].unit_weight_g||0)/1000;
    goods+=q*p;kg+=w;
    document.getElementById('sub_'+id).textContent=(q*p).toLocaleString();
    document.getElementById('w_'+id).textContent=w.toFixed(2);
  }
  var f=goods>0?freight(kg):0;
  document.getElementById('goods').textContent=goods.toLocaleString();
  document.getElementById('weight').textContent=kg.toFixed(2);
  document.getElementById('freight').textContent=f.toLocaleString();
  document.getElementById('total').textContent=(goods+f).toLocaleString();
}
</script>""" % (cust_opts, today_str(), rates_js)
    order_id = q.get("order", [""])[0]
    if order_id:
        order = conn.execute(
            "SELECT * FROM customer_orders WHERE id=? AND status='未出貨'",
            (order_id,)).fetchone()
        if order:
            body = body.replace(
                "<option value='%s'>" % esc(order["customer_code"]),
                "<option value='%s' selected>" % esc(order["customer_code"]), 1)
            body = body.replace(
                "<form method='post' action='/shipments/new' id='shipform'>",
                "<form method='post' action='/shipments/new' id='shipform'>"
                "<input type='hidden' name='order_id' value='%d'>"
                "<p class='msg'>已由客戶訂單 %s 帶入客戶與品項明細，"
                "請確認數量後建立出貨單；建立後訂單會標記為已出貨。</p>"
                % (order["id"], esc(order["order_no"])), 1)
            oitems = conn.execute(
                "SELECT coi.qty, coi.price, i.id, i.our_code, i.cust_code, "
                "i.name, i.spec, i.stock, i.sell_price, i.unit_weight_g "
                "FROM customer_order_items coi JOIN items i ON i.id=coi.item_id "
                "WHERE coi.order_id=?", (order["id"],)).fetchall()
            init = "".join(
                "addItem(%s,%d,%s);" % (
                    json.dumps({k: r[k] for k in
                                ("id", "our_code", "cust_code", "name", "spec",
                                 "stock", "sell_price", "unit_weight_g")},
                               ensure_ascii=False),
                    r["qty"], r["price"]) for r in oitems)
            body += "<script>%scalc();</script>" % init
    return layout(user, "開出貨單", body)


def create_shipment(conn, user, form):
    cust_code = form.get("customer_code", [""])[0].strip()
    if not cust_code:
        raise ValueError("請選擇客戶")
    ship_date = form.get("ship_date", [today_str()])[0] or today_str()
    cm = closing_month(ship_date)
    lines = []
    for sid in form.get("item_id", []):
        qty = int(float(form.get("qty_" + sid, ["0"])[0] or 0))
        price = float(form.get("price_" + sid, ["0"])[0] or 0)
        if qty > 0:
            lines.append((int(sid), qty, price))
    if not lines:
        raise ValueError("請至少加入一個品項並填數量")
    goods = cost = weight_g = 0
    details = []
    for item_id, qty, price in lines:
        item = conn.execute("SELECT * FROM items WHERE id=?",
                            (item_id,)).fetchone()
        if not item:
            raise ValueError("品項不存在")
        w = qty * (item["unit_weight_g"] or 0)
        goods += qty * price
        cost += qty * (item["buy_price"] or 0)
        weight_g += w
        details.append((item, qty, price, w))
    freight = freight_for_weight(conn, weight_g)
    total = goods + freight
    profit = goods - cost
    cur = conn.execute(
        "INSERT INTO shipments(customer_code,ship_date,closing_month,freight,"
        "goods_amount,total_amount,total_cost,total_profit,total_weight_g,note,created_by)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (cust_code, ship_date, cm, freight, goods, total, cost, profit,
         weight_g, form.get("note", [""])[0], user["display_name"]))
    ship_id = cur.lastrowid
    ship_no = "SO%s-%04d" % (ship_date.replace("-", ""), ship_id)
    conn.execute("UPDATE shipments SET ship_no=? WHERE id=?", (ship_no, ship_id))
    for item, qty, price, w in details:
        conn.execute(
            "INSERT INTO shipment_items(shipment_id,item_id,qty,price,cost_price,weight_g)"
            " VALUES(?,?,?,?,?,?)",
            (ship_id, item["id"], qty, price, item["buy_price"] or 0, w))
        conn.execute("UPDATE items SET stock=stock-? WHERE id=?",
                     (qty, item["id"]))
        add_move(conn, item["id"], "出貨", -qty, "shipment", ship_id,
                 ship_date, "客戶 %s" % cust_code, user)
    cust = conn.execute("SELECT * FROM customers WHERE code=?",
                        (cust_code,)).fetchone()
    pay_days = cust["pay_days"] if cust else 30
    conn.execute(
        "INSERT INTO receivables(customer_code,shipment_id,amount,closing_month,"
        "due_month,created_date,note) VALUES(?,?,?,?,?,?,?)",
        (cust_code, ship_id, total, cm, due_month(cm, pay_days), ship_date,
         "出貨單 %s" % ship_no))
    order_id = form.get("order_id", [""])[0].strip()
    if order_id:
        conn.execute(
            "UPDATE customer_orders SET status='已出貨', shipment_id=? "
            "WHERE id=? AND status='未出貨'", (ship_id, int(order_id)))
    return ship_id


def page_shipment_detail(conn, user, ship_id):
    s = conn.execute(
        "SELECT s.*, c.name cust_name, c.contact, c.phone, c.address "
        "FROM shipments s LEFT JOIN customers c ON c.code=s.customer_code "
        "WHERE s.id=?", (ship_id,)).fetchone()
    if not s:
        return layout(user, "出貨單", "<div class='card'>找不到出貨單。</div>")
    items = conn.execute(
        "SELECT si.*, i.our_code, i.cust_code, i.name, i.spec, i.material, i.plating "
        "FROM shipment_items si JOIN items i ON i.id=si.item_id "
        "WHERE si.shipment_id=?", (ship_id,)).fetchall()
    show_cost = can_cost(user)
    head = ("<tr><th>項次</th><th>我司料號</th><th>客戶料號</th><th>品名/規格</th>"
            "<th>材質</th><th>電鍍</th><th class='num'>數量(PCS)</th>"
            "<th class='num'>單價</th><th class='num'>金額</th>")
    if show_cost:
        head += "<th class='num'>成本</th><th class='num'>利潤</th>"
    head += "</tr>"
    trs = ""
    for i, r in enumerate(items):
        trs += ("<tr><td>%d</td><td>%s</td><td>%s</td><td>%s %s</td><td>%s</td>"
                "<td>%s</td><td class='num'>%d</td><td class='num'>%s</td>"
                "<td class='num'>%s</td>" % (
                    i + 1, esc(r["our_code"]), esc(r["cust_code"]),
                    esc(r["name"]), esc(r["spec"]), esc(r["material"]),
                    esc(r["plating"]), r["qty"], money(r["price"]),
                    money(r["qty"] * r["price"])))
        if show_cost:
            trs += "<td class='num'>%s</td><td class='num'>%s</td>" % (
                money(r["qty"] * r["cost_price"]),
                money(r["qty"] * (r["price"] - r["cost_price"])))
        trs += "</tr>"
    body = """<div class='card'>
<div class='print-head'><div class='co'>%s</div>
<div>%s　電話 %s</div><h2>出 貨 單</h2></div>
<p>出貨單號：%s　出貨日期：%s　關帳月份：%s</p>
<p>客戶：%s %s　聯絡人：%s　電話：%s　地址：%s</p>
<table>%s%s</table>
<p style='text-align:right;font-size:16px'>貨款小計：%s 元<br>
運費（總重量 %.2f kg）：%s 元<br><b>總計：%s 元</b></p>
<p>備註：%s</p>
<p class='noprint'><button onclick='window.print()'>列印出貨單</button>
<a class='btn gray' href='/shipments'>返回列表</a></p></div>""" % (
        COMPANY, COMPANY_ADDR, COMPANY_TEL, esc(s["ship_no"]),
        esc(s["ship_date"]), esc(s["closing_month"]), esc(s["customer_code"]),
        esc(s["cust_name"]), esc(s["contact"]), esc(s["phone"]),
        esc(s["address"]), head, trs, money(s["goods_amount"]),
        s["total_weight_g"] / 1000.0, money(s["freight"]),
        money(s["total_amount"]), esc(s["note"]))
    return layout(user, "出貨單 " + (s["ship_no"] or ""), body)


# ---------------------------------------------------------------- 應收/應付
def ar_status(r):
    if r["received_amount"] >= r["amount"]:
        return "<span class='tag green'>已收清</span>"
    if r["received_amount"] > 0:
        return "<span class='tag'>部分收款</span>"
    return "<span class='tag red'>未收</span>"


def ap_status(r):
    if r["paid_amount"] >= r["amount"]:
        return "<span class='tag green'>已付清</span>"
    if r["paid_amount"] > 0:
        return "<span class='tag'>部分付款</span>"
    return "<span class='tag red'>未付</span>"


def page_receivables(conn, user, q):
    month = q.get("month", [""])[0]
    sql = ("SELECT r.*, c.name cust_name FROM receivables r "
           "LEFT JOIN customers c ON c.code=r.customer_code WHERE 1=1")
    args = []
    if month:
        sql += " AND r.due_month=?"
        args.append(month)
    sql += " ORDER BY r.due_month, r.id"
    rows = conn.execute(sql, args).fetchall()
    trs = ""
    tot = tot_recv = 0
    for r in rows:
        remain = r["amount"] - r["received_amount"]
        tot += r["amount"]
        tot_recv += r["received_amount"]
        pay_form = ""
        if remain > 0 and can_pay(user):
            pay_form = ("""<form method='post' action='/receivables/%d/pay' style='display:inline'>
<input name='pay_date' type='date' value='%s' style='width:140px'>
<input name='amount' type='number' step='any' value='%s' style='width:100px'>
<button class='small' type='submit'>登記收款</button></form>"""
                        % (r["id"], today_str(), remain))
        trs += ("<tr><td>%s %s</td><td>%s</td><td>%s</td><td class='num'>%s</td>"
                "<td class='num'>%s</td><td class='num'>%s</td><td>%s</td>"
                "<td>%s</td><td>%s</td></tr>" % (
                    esc(r["customer_code"]), esc(r["cust_name"]),
                    esc(r["closing_month"]), esc(r["due_month"]),
                    money(r["amount"]), money(r["received_amount"]),
                    money(remain), ar_status(r), esc(r["note"]), pay_form))
    body = msg_html(q) + """<div class='card'><h2>應收帳款</h2>
<form method='get' action='/receivables'>
<label>依應收月份查詢（YYYY-MM，空白=全部）</label>
<input name='month' value='%s' placeholder='2027-01'>
<button type='submit'>查詢</button>
<a class='btn gray' href='/export/receivables.csv'>匯出CSV</a></form><br>
<table><tr><th>客戶</th><th>關帳月</th><th>應收月份</th><th class='num'>金額</th>
<th class='num'>已收</th><th class='num'>未收</th><th>狀態</th><th>備註</th>
<th>登記收款</th></tr>%s
<tr><td colspan='3'><b>合計</b></td><td class='num'><b>%s</b></td>
<td class='num'><b>%s</b></td><td class='num'><b>%s</b></td><td colspan='3'></td></tr>
</table>
<p class='note'>應收月份算法：出貨日25號含以前算當月關帳、26號以後算次月；
再依客戶付款天數往後推（30天=次月底、60天=次次月底）。可部分收款。</p></div>""" % (
        esc(month), trs, money(tot), money(tot_recv), money(tot - tot_recv))
    return layout(user, "應收帳款", body)


def page_payables(conn, user, q):
    month = q.get("month", [""])[0]
    sql = ("SELECT p.*, s.name sup_name FROM payables p "
           "LEFT JOIN suppliers s ON s.code=p.supplier_code WHERE 1=1")
    args = []
    if month:
        sql += " AND p.due_month=?"
        args.append(month)
    sql += " ORDER BY p.due_month, p.id"
    rows = conn.execute(sql, args).fetchall()
    trs = ""
    tot = tot_paid = 0
    for r in rows:
        remain = r["amount"] - r["paid_amount"]
        tot += r["amount"]
        tot_paid += r["paid_amount"]
        pay_form = ""
        if remain > 0 and can_pay(user):
            pay_form = ("""<form method='post' action='/payables/%d/pay' style='display:inline'>
<input name='pay_date' type='date' value='%s' style='width:140px'>
<input name='amount' type='number' step='any' value='%s' style='width:100px'>
<button class='small' type='submit'>登記付款</button></form>"""
                        % (r["id"], today_str(), remain))
        trs += ("<tr><td>%s %s</td><td>%s</td><td>%s</td><td class='num'>%s</td>"
                "<td class='num'>%s</td><td class='num'>%s</td><td>%s</td>"
                "<td>%s</td><td>%s</td></tr>" % (
                    esc(r["supplier_code"]), esc(r["sup_name"]),
                    esc(r["closing_month"]), esc(r["due_month"]),
                    money(r["amount"]), money(r["paid_amount"]),
                    money(remain), ap_status(r), esc(r["note"]), pay_form))
    body = msg_html(q) + """<div class='card'><h2>應付帳款</h2>
<form method='get' action='/payables'>
<label>依應付月份查詢（YYYY-MM，空白=全部）</label>
<input name='month' value='%s' placeholder='2027-01'>
<button type='submit'>查詢</button>
<a class='btn gray' href='/export/payables.csv'>匯出CSV</a></form><br>
<table><tr><th>廠商</th><th>關帳月</th><th>應付月份</th><th class='num'>金額</th>
<th class='num'>已付</th><th class='num'>未付</th><th>狀態</th><th>備註</th>
<th>登記付款</th></tr>%s
<tr><td colspan='3'><b>合計</b></td><td class='num'><b>%s</b></td>
<td class='num'><b>%s</b></td><td class='num'><b>%s</b></td><td colspan='3'></td></tr>
</table>
<p class='note'>應付月份算法同應收：進料日25號含以前算當月關帳、26號以後算次月；
再依廠商付款條件往後推。可部分付款。</p></div>""" % (
        esc(month), trs, money(tot), money(tot_paid), money(tot - tot_paid))
    return layout(user, "應付帳款", body)


# ---------------------------------------------------------------- 月結報表
def page_monthly(conn, user, q):
    month = q.get("month", [closing_month(date.today())])[0]
    ship = conn.execute(
        "SELECT COUNT(*) cnt, COALESCE(SUM(goods_amount),0) goods, "
        "COALESCE(SUM(freight),0) freight, COALESCE(SUM(total_amount),0) total, "
        "COALESCE(SUM(total_cost),0) cost, COALESCE(SUM(total_profit),0) profit "
        "FROM shipments WHERE closing_month=?", (month,)).fetchone()
    recv = conn.execute(
        "SELECT COALESCE(SUM(qty*price),0) v FROM receipts WHERE closing_month=?",
        (month,)).fetchone()["v"]
    ar_due = conn.execute(
        "SELECT COALESCE(SUM(amount),0) amt, COALESCE(SUM(received_amount),0) got "
        "FROM receivables WHERE due_month=?", (month,)).fetchone()
    ap_due = conn.execute(
        "SELECT COALESCE(SUM(amount),0) amt, COALESCE(SUM(paid_amount),0) got "
        "FROM payables WHERE due_month=?", (month,)).fetchone()
    by_cust = conn.execute(
        "SELECT s.customer_code, c.name, SUM(s.goods_amount) goods, "
        "SUM(s.total_profit) profit FROM shipments s "
        "LEFT JOIN customers c ON c.code=s.customer_code "
        "WHERE s.closing_month=? GROUP BY s.customer_code ORDER BY goods DESC",
        (month,)).fetchall()
    cust_rows = "".join(
        "<tr><td>%s %s</td><td class='num'>%s</td><td class='num'>%s</td></tr>"
        % (esc(r["customer_code"]), esc(r["name"]), money(r["goods"]),
           money(r["profit"])) for r in by_cust)
    body = msg_html(q) + """<div class='card'><h2>月結報表</h2>
<form method='get' action='/monthly'><label>關帳月份（YYYY-MM）</label>
<input name='month' value='%s'><button type='submit'>查詢</button>
<a class='btn gray' href='/export/monthly.csv?month=%s'>匯出CSV</a></form>
<h3>%s 關帳月份彙總</h3>
<table>
<tr><th>出貨單數</th><td class='num'>%d</td><th>貨款總額</th><td class='num'>%s</td></tr>
<tr><th>運費總額</th><td class='num'>%s</td><th>出貨總額（含運費）</th><td class='num'>%s</td></tr>
<tr><th>出貨成本</th><td class='num'>%s</td><th>毛利</th><td class='num'><b>%s</b></td></tr>
<tr><th>進貨總額</th><td class='num'>%s</td><th></th><td></td></tr>
<tr><th>本月到期應收</th><td class='num'>%s（已收 %s）</td>
<th>本月到期應付</th><td class='num'>%s（已付 %s）</td></tr>
</table>
<h3>依客戶出貨彙總</h3>
<table><tr><th>客戶</th><th class='num'>貨款</th><th class='num'>毛利</th></tr>%s</table>
<p class='note'>關帳規則：每月25號關帳，出貨/進貨日在25號含以前算當月，26號以後算次月。</p>
</div>""" % (
        esc(month), esc(month), esc(month), ship["cnt"], money(ship["goods"]),
        money(ship["freight"]), money(ship["total"]), money(ship["cost"]),
        money(ship["profit"]), money(recv), money(ar_due["amt"]),
        money(ar_due["got"]), money(ap_due["amt"]), money(ap_due["got"]),
        cust_rows)
    return layout(user, "月結報表", body)


# ---------------------------------------------------------------- 內帳：員工/薪資
def emp_monthly_pay(emp):
    return ((emp["base_salary"] or 0) + (emp["position_bonus"] or 0)
            + (emp["position_allowance"] or 0) + (emp["lunch_allowance"] or 0))


def leave_deduction(conn, emp, month):
    """回傳 (事假天數, 病假半薪天數, 病假全薪天數, 扣款金額)。日薪=月薪/30。"""
    daily = emp_monthly_pay(emp) / 30.0
    personal = conn.execute(
        "SELECT COALESCE(SUM(days),0) v FROM leaves WHERE employee_id=? "
        "AND leave_type='事假' AND substr(start_date,1,7)=?",
        (emp["id"], month)).fetchone()["v"]
    sick_month = conn.execute(
        "SELECT COALESCE(SUM(days),0) v FROM leaves WHERE employee_id=? "
        "AND leave_type='病假' AND substr(start_date,1,7)=?",
        (emp["id"], month)).fetchone()["v"]
    year = month[:4]
    sick_before = conn.execute(
        "SELECT COALESCE(SUM(days),0) v FROM leaves WHERE employee_id=? "
        "AND leave_type='病假' AND substr(start_date,1,4)=? "
        "AND substr(start_date,1,7)<?",
        (emp["id"], year, month)).fetchone()["v"]
    half = max(0.0, min(30.0 - sick_before, sick_month))
    full = sick_month - half
    deduction = daily * personal + daily * 0.5 * half + daily * full
    return personal, half, full, deduction


def payroll_rows(conn, month):
    emps = conn.execute(
        "SELECT * FROM employees WHERE active=1 ORDER BY id").fetchall()
    out = []
    for e in emps:
        pay = emp_monthly_pay(e)
        personal, half, full, ded = leave_deduction(conn, e, month)
        net = pay - ded
        insurance = (e["labor_insurance"] or 0) + (e["health_insurance"] or 0)
        out.append({"emp": e, "pay": pay, "personal": personal, "half": half,
                    "full": full, "deduction": ded, "net": net,
                    "insurance": insurance, "company_cost": net + insurance})
    return out


def page_employees(conn, user, q):
    month = q.get("month", [date.today().strftime("%Y-%m")])[0]
    rows = payroll_rows(conn, month)
    trs = ""
    tot_net = tot_cost = 0
    for r in rows:
        e = r["emp"]
        tot_net += r["net"]
        tot_cost += r["company_cost"]
        trs += ("<tr><td>%s</td><td>%s</td><td>%s</td>"
                "<td class='num'>%s</td><td class='num'>%s</td>"
                "<td class='num'>%s</td><td class='num'>%s</td>"
                "<td class='num'>%s</td><td class='num'>%s</td>"
                "<td class='num'><b>%s</b></td><td class='num'>%s</td>"
                "<td><a href='/employees/%d/edit'>編輯</a></td></tr>" % (
                    esc(e["name"]), esc(e["title"]), esc(e["hire_date"]),
                    money(e["base_salary"]), money(e["position_bonus"]),
                    money(e["position_allowance"]), money(e["lunch_allowance"]),
                    money(r["deduction"]), money(e["labor_insurance"] + e["health_insurance"]),
                    money(r["net"]), money(r["company_cost"]), e["id"]))
    body = msg_html(q) + """<div class='card'><h2>員工薪資（%s）</h2>
<form method='get' action='/employees'><label>薪資月份（YYYY-MM）</label>
<input name='month' value='%s'><button type='submit'>查詢</button>
<a class='btn' href='/employees/new'>新增員工</a></form><br>
<table><tr><th>姓名</th><th>職稱</th><th>到職日</th><th class='num'>基本薪</th>
<th class='num'>職務加給</th><th class='num'>職務津貼</th><th class='num'>午餐津貼</th>
<th class='num'>請假扣款</th><th class='num'>勞健保公司提繳</th>
<th class='num'>實領薪資</th><th class='num'>公司成本</th><th></th></tr>%s
<tr><td colspan='9'><b>合計</b></td><td class='num'><b>%s</b></td>
<td class='num'><b>%s</b></td><td></td></tr></table>
<p class='note'>實領＝基本薪＋職務加給＋職務津貼＋午餐津貼－請假扣款。
日薪＝月薪總額÷30。事假扣全日薪；病假一年30天內扣半日薪、超過扣全日薪；
特休不扣款。公司成本＝實領＋勞保公司提繳＋健保公司提繳。</p></div>""" % (
        esc(month), esc(month), trs, money(tot_net), money(tot_cost))
    return layout(user, "員工薪資", body)


def employee_form(e=None):
    v = (lambda k: esc(e[k]) if e else "")
    action = "/employees/%d/edit" % e["id"] if e else "/employees/new"
    return """<div class='card'><h2>%s員工</h2><form method='post' action='%s'>
<div class='frow'>
<div><label>姓名</label><input name='name' value='%s' required></div>
<div><label>職稱</label><input name='title' value='%s'></div>
<div><label>到職日</label><input name='hire_date' type='date' value='%s'></div></div>
<div class='frow'>
<div><label>基本薪</label><input name='base_salary' type='number' step='any' value='%s'></div>
<div><label>職務加給</label><input name='position_bonus' type='number' step='any' value='%s'></div>
<div><label>職務津貼</label><input name='position_allowance' type='number' step='any' value='%s'></div>
<div><label>午餐津貼</label><input name='lunch_allowance' type='number' step='any' value='%s'></div></div>
<div class='frow'>
<div><label>勞保公司提繳（每月）</label><input name='labor_insurance' type='number' step='any' value='%s'></div>
<div><label>健保公司提繳（每月）</label><input name='health_insurance' type='number' step='any' value='%s'></div>
<div><label>在職狀態</label><select name='active'>
<option value='1'%s>在職</option><option value='0'%s>離職</option></select></div></div>
<button type='submit'>儲存</button> <a class='btn gray' href='/employees'>返回</a>
</form></div>""" % (
        "編輯" if e else "新增", action, v("name"), v("title"), v("hire_date"),
        v("base_salary"), v("position_bonus"), v("position_allowance"),
        v("lunch_allowance"), v("labor_insurance"), v("health_insurance"),
        " selected" if not e or e["active"] else "",
        " selected" if e and not e["active"] else "")


# ---------------------------------------------------------------- 內帳：貸款/支出
def loan_amount_for_month(loan, month):
    amt = loan["monthly_amount"] or 0
    if amt <= 0:
        return 0
    m_start = month + "-01"
    m_end = month_end(month).isoformat()
    if loan["start_date"] and loan["start_date"] > m_end:
        return 0
    if loan["end_date"] and loan["end_date"] < m_start:
        return 0
    return amt


def page_internal(conn, user, q):
    month = q.get("month", [date.today().strftime("%Y-%m")])[0]
    loans = conn.execute("SELECT * FROM loans ORDER BY id").fetchall()
    loan_rows = ""
    for ln in loans:
        loan_rows += ("""<tr><form method='post' action='/loans/%d/edit'>
<td><input name='bank' value='%s' style='width:130px'></td>
<td><input name='monthly_amount' type='number' step='any' value='%s' style='width:110px'></td>
<td><input name='pay_day' type='number' min='1' max='31' value='%s' style='width:70px'></td>
<td><input name='start_date' type='date' value='%s'></td>
<td><input name='end_date' type='date' value='%s'></td>
<td class='num'>%s</td>
<td><button class='small' type='submit'>儲存</button></td></form></tr>""" % (
            ln["id"], esc(ln["bank"]), ln["monthly_amount"] or "",
            ln["pay_day"] or 1, esc(ln["start_date"]), esc(ln["end_date"]),
            money(loan_amount_for_month(ln, month))))
    exps = conn.execute(
        "SELECT * FROM expenses WHERE substr(exp_date,1,7)=? ORDER BY exp_date",
        (month,)).fetchall()
    exp_rows = "".join(
        "<tr><td>%s</td><td>%s</td><td class='num'>%s</td><td>%s</td>"
        "<td><form method='post' action='/expenses/%d/delete' "
        "onsubmit=\"return confirm('確定刪除這筆支出？')\">"
        "<button class='small gray' type='submit'>刪除</button></form></td></tr>"
        % (esc(e["exp_date"]), esc(e["category"]), money(e["amount"]),
           esc(e["note"]), e["id"]) for e in exps)
    exp_total = sum(e["amount"] for e in exps)
    body = msg_html(q) + """<div class='card'><h2>公司內帳（%s）</h2>
<form method='get' action='/internal'><label>月份（YYYY-MM）</label>
<input name='month' value='%s'><button type='submit'>查詢</button>
<a class='btn' href='/netprofit?month=%s'>看月淨利報表</a></form>
<h3>公司貸款（每月自動計入支出，到繳清日後自動停止）</h3>
<table><tr><th>銀行</th><th>每月繳款金額</th><th>每月繳款日</th><th>開始日期</th>
<th>繳清日期</th><th class='num'>本月計入</th><th></th></tr>%s</table>
<form method='post' action='/loans/new'><button class='small gray' type='submit'>
新增一筆貸款</button></form>
<h3>其他支出登記（水費／電費／文具用品／飲用水／其他）</h3>
<form method='post' action='/expenses/new'><div class='frow'>
<div><label>日期</label><input name='exp_date' type='date' value='%s'></div>
<div><label>類別</label><select name='category'>
<option>水費</option><option>電費</option><option>文具用品</option>
<option>飲用水</option><option>其他</option></select></div>
<div><label>金額</label><input name='amount' type='number' step='any' required></div>
<div><label>備註</label><input name='note'></div>
<div><label>&nbsp;</label><button type='submit'>新增支出</button></div></div></form>
<table><tr><th>日期</th><th>類別</th><th class='num'>金額</th><th>備註</th><th></th></tr>
%s<tr><td colspan='2'><b>本月支出合計</b></td><td class='num'><b>%s</b></td>
<td colspan='2'></td></tr></table></div>""" % (
        esc(month), esc(month), esc(month), loan_rows, today_str(),
        exp_rows, money(exp_total))
    return layout(user, "公司內帳", body)


# ---------------------------------------------------------------- 請假管理
def page_leaves(conn, user, q):
    year = str(date.today().year)
    emps = conn.execute(
        "SELECT * FROM employees WHERE active=1 ORDER BY id").fetchall()
    summary = ""
    for e in emps:
        entitled = annual_leave_days(e["hire_date"])
        used = {}
        for lt in ("特休", "事假", "病假"):
            used[lt] = conn.execute(
                "SELECT COALESCE(SUM(days),0) v FROM leaves WHERE employee_id=? "
                "AND leave_type=? AND substr(start_date,1,4)=?",
                (e["id"], lt, year)).fetchone()["v"]
        summary += ("<tr><td>%s</td><td>%s</td><td>%s</td>"
                    "<td class='num'>%d天</td><td class='num'>%s天</td>"
                    "<td class='num'><b>%s天</b></td>"
                    "<td class='num'>%s / 14天</td><td class='num'>%s / 30天</td></tr>"
                    % (esc(e["name"]), esc(e["hire_date"]),
                       seniority_text(e["hire_date"]), entitled,
                       money(used["特休"]), money(entitled - used["特休"]),
                       money(used["事假"]), money(used["病假"])))
    emp_opts = "".join("<option value='%d'>%s</option>" % (e["id"], esc(e["name"]))
                       for e in emps)
    records = conn.execute(
        "SELECT l.*, e.name FROM leaves l JOIN employees e ON e.id=l.employee_id "
        "ORDER BY l.start_date DESC, l.id DESC LIMIT 50").fetchall()
    rec_rows = "".join(
        "<tr><td>%s</td><td>%s</td><td>%s</td><td class='num'>%s天</td><td>%s</td>"
        "<td><form method='post' action='/leaves/%d/delete' "
        "onsubmit=\"return confirm('確定刪除這筆請假？')\">"
        "<button class='small gray' type='submit'>刪除</button></form></td></tr>"
        % (esc(r["name"]), esc(r["leave_type"]), esc(r["start_date"]),
           money(r["days"]), esc(r["note"]), r["id"]) for r in records)
    body = msg_html(q) + """<div class='card'><h2>請假管理（%s年）</h2>
<table><tr><th>姓名</th><th>到職日</th><th>年資</th><th class='num'>特休應有</th>
<th class='num'>特休已請</th><th class='num'>特休剩餘</th>
<th class='num'>事假已用</th><th class='num'>病假已用</th></tr>%s</table>
<p class='note'>特休依勞基法年資：滿6個月3天、滿1年7天、滿2年10天、滿3年14天、
滿5年15天、滿10年起每年加1天至30天。事假一年14天、無薪（扣全日薪）；
病假一年30天內半薪、超過扣全薪。扣款自動帶入當月薪資（日薪＝月薪總額÷30）。
到職日請在「員工薪資」頁編輯員工資料填寫。</p>
<h3>登記請假</h3>
<form method='post' action='/leaves/new'><div class='frow'>
<div><label>員工</label><select name='employee_id'>%s</select></div>
<div><label>假別</label><select name='leave_type'>
<option>特休</option><option>事假</option><option>病假</option></select></div>
<div><label>開始日期</label><input name='start_date' type='date' value='%s'></div>
<div><label>天數（半天填0.5）</label><input name='days' type='number' step='0.5' min='0.5' required></div>
<div><label>備註</label><input name='note'></div>
<div><label>&nbsp;</label><button type='submit'>登記</button></div></div></form>
<h3>請假紀錄</h3>
<table><tr><th>姓名</th><th>假別</th><th>日期</th><th class='num'>天數</th>
<th>備註</th><th></th></tr>%s</table></div>""" % (
        year, summary, emp_opts, today_str(), rec_rows)
    return layout(user, "請假管理", body)


# ---------------------------------------------------------------- 月淨利
def page_netprofit(conn, user, q):
    month = q.get("month", [closing_month(date.today())])[0]
    next_month = add_months(month, 1)
    profit = conn.execute(
        "SELECT COALESCE(SUM(total_profit),0) v FROM shipments "
        "WHERE closing_month=?", (month,)).fetchone()["v"]
    goods = conn.execute(
        "SELECT COALESCE(SUM(goods_amount),0) v FROM shipments "
        "WHERE closing_month=?", (month,)).fetchone()["v"]
    payroll = payroll_rows(conn, month)
    salary_cost = sum(r["company_cost"] for r in payroll)
    salary_net = sum(r["net"] for r in payroll)
    insurance = sum(r["insurance"] for r in payroll)
    loans = conn.execute("SELECT * FROM loans").fetchall()
    loan_total = sum(loan_amount_for_month(ln, month) for ln in loans)
    loan_next = sum(loan_amount_for_month(ln, next_month) for ln in loans)
    exp_rows_data = conn.execute(
        "SELECT category, SUM(amount) v FROM expenses "
        "WHERE substr(exp_date,1,7)=? GROUP BY category", (month,)).fetchall()
    exp_total = sum(r["v"] for r in exp_rows_data)
    exp_detail = "、".join("%s %s" % (r["category"], money(r["v"]))
                           for r in exp_rows_data) or "無"
    net = profit - salary_cost - loan_total - exp_total
    ar_next = conn.execute(
        "SELECT COALESCE(SUM(amount-received_amount),0) v FROM receivables "
        "WHERE due_month=? AND amount>received_amount",
        (next_month,)).fetchone()["v"]
    ap_next = conn.execute(
        "SELECT COALESCE(SUM(amount-paid_amount),0) v FROM payables "
        "WHERE due_month=? AND amount>paid_amount",
        (next_month,)).fetchone()["v"]
    fixed_est = salary_cost + loan_next + exp_total
    est_net = ar_next - ap_next - fixed_est
    body = msg_html(q) + """<div class='card'><h2>月淨利報表（%s）</h2>
<form method='get' action='/netprofit'><label>月份（YYYY-MM，關帳月）</label>
<input name='month' value='%s'><button type='submit'>查詢</button>
<a class='btn gray' href='/export/monthly.csv?month=%s'>匯出月報表CSV</a></form>
<h3>當月淨賺</h3>
<table>
<tr><th>出貨貨款總額</th><td class='num'>%s</td></tr>
<tr><th>出貨毛利（貨款－成本）</th><td class='num'>%s</td></tr>
<tr><th>減：薪資成本（實領 %s＋勞健保公司提繳 %s）</th><td class='num'>-%s</td></tr>
<tr><th>減：公司貸款（玉山/永豐等）</th><td class='num'>-%s</td></tr>
<tr><th>減：其他支出（%s）</th><td class='num'>-%s</td></tr>
<tr><th>當月淨賺</th><td class='num' style='font-size:20px'><b>%s</b></td></tr>
</table>
<h3>下個月（%s）預估</h3>
<table>
<tr><th>下月應收帳款（到期未收）</th><td class='num'>%s</td></tr>
<tr><th>下月應付帳款（到期未付）</th><td class='num'>%s</td></tr>
<tr><th>固定支出估計（薪資成本＋下月貸款＋本月其他支出）</th><td class='num'>%s</td></tr>
<tr><th>下月預估淨賺</th><td class='num' style='font-size:20px'><b>%s</b></td></tr>
</table>
<p class='note'>算法說明：當月淨賺＝出貨毛利－薪資成本（含勞健保公司提繳）
－公司貸款－水電/文具/飲用水等支出。下月預估淨賺＝下月到期應收－下月到期應付
－固定支出估計（以本月薪資成本、本月其他支出與下月貸款金額估算），
僅供參考，實際以當月出貨與收款為準。</p></div>""" % (
        esc(month), esc(month), esc(month), money(goods), money(profit),
        money(salary_net), money(insurance), money(salary_cost),
        money(loan_total), esc(exp_detail), money(exp_total), money(net),
        esc(next_month), money(ar_next), money(ap_next), money(fixed_est),
        money(est_net))
    return layout(user, "月淨利", body)


# ---------------------------------------------------------------- 設定/帳號
def page_settings(conn, user, q):
    rates = conn.execute(
        "SELECT * FROM freight_rates ORDER BY max_weight_kg").fetchall()
    rate_rows = ""
    for r in rates:
        rate_rows += ("""<tr><td>重量 ≤ <input name='w_%d' type='number' step='any'
value='%s' style='width:90px'> kg</td>
<td>運費 <input name='f_%d' type='number' step='any' value='%s' style='width:90px'> 元</td></tr>"""
                      % (r["id"], r["max_weight_kg"], r["id"], r["fee"]))
    cats = conn.execute("SELECT * FROM categories ORDER BY sort,id").fetchall()
    cat_rows = ""
    for c in cats:
        cnt = conn.execute("SELECT COUNT(*) c FROM items WHERE category_id=?",
                           (c["id"],)).fetchone()["c"]
        cat_rows += ("""<tr><form method='post' action='/settings/category/%d/rename'>
<td><input name='name' value='%s' style='width:260px'></td>
<td class='num'>%d 種品項</td>
<td><button class='small' type='submit'>改名</button></td></form></tr>"""
                     % (c["id"], esc(c["name"]), cnt))
    body = msg_html(q) + """<div class='card'><h2>運費級距設定</h2>
<form method='post' action='/settings/freight'>
<table>%s</table><br><button type='submit'>儲存運費級距</button></form>
<p class='note'>出貨時依總重量（單重×數量加總）套用級距計算運費。
預設值參考公開文章整理的大榮貨運計價行情（5kg內約120元、20kg內約180元、
30kg內約250元起），非官方定價，請依實際簽約或寄件金額自行修改。
大榮貨運另以才積（長×寬×高÷27000，1才=10kg）與重量擇大計費，
本系統以實際重量計算，體積大重量輕的貨請自行留意。</p></div>
<div class='card'><h2>品項大類管理</h2>
<table>%s</table>
<form method='post' action='/settings/category/new'><div class='frow'>
<div><label>新增大類名稱</label><input name='name' required></div>
<div><label>&nbsp;</label><button type='submit'>新增大類</button></div></div></form>
</div>""" % (rate_rows, cat_rows)
    return layout(user, "設定", body)


def page_users(conn, user, q):
    rows = conn.execute("SELECT * FROM users ORDER BY id").fetchall()
    trs = ""
    for r in rows:
        role_opts = "".join(
            "<option value='%s'%s>%s</option>"
            % (k, " selected" if r["role"] == k else "", v)
            for k, v in ROLES.items())
        trs += ("""<tr><form method='post' action='/users/%d/update'>
<td>%s</td><td><input name='display_name' value='%s' style='width:130px'></td>
<td><select name='role'>%s</select></td>
<td><select name='active'><option value='1'%s>啟用</option>
<option value='0'%s>停用</option></select></td>
<td><input name='new_password' placeholder='重設密碼（空白不改）' style='width:160px'></td>
<td><button class='small' type='submit'>儲存</button></td></form></tr>""" % (
            r["id"], esc(r["username"]), esc(r["display_name"]), role_opts,
            " selected" if r["active"] else "",
            " selected" if not r["active"] else ""))
    body = msg_html(q) + """<div class='card'><h2>帳號管理</h2>
<table><tr><th>帳號</th><th>顯示名稱</th><th>權限</th><th>狀態</th>
<th>重設密碼</th><th></th></tr>%s</table>
<h3>新增帳號（未來新成員）</h3>
<form method='post' action='/users/new'><div class='frow'>
<div><label>帳號（英文/數字）</label><input name='username' required></div>
<div><label>顯示名稱</label><input name='display_name'></div>
<div><label>初始密碼</label><input name='password' required></div>
<div><label>權限</label><select name='role'>
<option value='general'>一般（庫存查詢、出貨登記）</option>
<option value='production'>生管（進銷存、採購、出貨）</option>
<option value='accounting'>會計（全部含內帳薪資）</option>
<option value='admin'>管理員（全部＋帳號管理）</option></select></div>
<div><label>&nbsp;</label><button type='submit'>新增帳號</button></div></div></form>
<p class='note'>權限說明：管理員=全部功能＋帳號管理；會計=全部功能含內帳與薪資；
生管=進銷存、採購單、進料、出貨單（不可看內帳與薪資）；
一般=庫存查詢、出貨登記（不可看成本、利潤與內帳）。</p></div>""" % trs
    return layout(user, "帳號管理", body)


def page_password(user, q):
    body = msg_html(q) + """<div class='card'><h2>更改密碼</h2>
<form method='post' action='/password'>
<div class='frow'><div><label>目前密碼</label>
<input name='old_password' type='password' required></div>
<div><label>新密碼</label><input name='new_password' type='password' required></div>
<div><label>再次輸入新密碼</label>
<input name='new_password2' type='password' required></div></div>
<button type='submit'>更改密碼</button></form>
<p class='note'>首次登入請務必更改預設密碼。</p></div>"""
    return layout(user, "改密碼", body)


# ---------------------------------------------------------------- CSV 匯出
def csv_bytes(header, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow(r)
    return buf.getvalue().encode("utf-8-sig")


def export_stock(conn):
    rows = conn.execute(
        "SELECT c.name, i.our_code, i.cust_code, i.name, i.spec, i.material, "
        "i.plating, i.supplier_code, i.buy_price, i.sell_price, i.unit_weight_g, "
        "i.stock, i.outsource_stock, i.safety_stock FROM items i "
        "LEFT JOIN categories c ON c.id=i.category_id ORDER BY c.sort, i.our_code"
    ).fetchall()
    return csv_bytes(
        ["大類", "我司料號", "客戶料號", "品名", "規格尺寸", "材質", "電鍍",
         "廠商代號", "進價", "賣價", "單重(g)", "庫存(PCS)", "外包中(PCS)",
         "安全庫存"],
        [list(r) for r in rows])


def export_receivables(conn):
    rows = conn.execute(
        "SELECT r.customer_code, c.name, r.closing_month, r.due_month, r.amount, "
        "r.received_amount, r.amount-r.received_amount, r.note FROM receivables r "
        "LEFT JOIN customers c ON c.code=r.customer_code ORDER BY r.due_month"
    ).fetchall()
    return csv_bytes(
        ["客戶代號", "客戶名稱", "關帳月", "應收月份", "金額", "已收", "未收", "備註"],
        [list(r) for r in rows])


def export_payables(conn):
    rows = conn.execute(
        "SELECT p.supplier_code, s.name, p.closing_month, p.due_month, p.amount, "
        "p.paid_amount, p.amount-p.paid_amount, p.note FROM payables p "
        "LEFT JOIN suppliers s ON s.code=p.supplier_code ORDER BY p.due_month"
    ).fetchall()
    return csv_bytes(
        ["廠商代號", "廠商名稱", "關帳月", "應付月份", "金額", "已付", "未付", "備註"],
        [list(r) for r in rows])


def export_monthly(conn, month):
    ship = conn.execute(
        "SELECT COALESCE(SUM(goods_amount),0), COALESCE(SUM(freight),0), "
        "COALESCE(SUM(total_cost),0), COALESCE(SUM(total_profit),0) "
        "FROM shipments WHERE closing_month=?", (month,)).fetchone()
    recv = conn.execute(
        "SELECT COALESCE(SUM(qty*price),0) FROM receipts WHERE closing_month=?",
        (month,)).fetchone()[0]
    ar = conn.execute(
        "SELECT COALESCE(SUM(amount),0), COALESCE(SUM(received_amount),0) "
        "FROM receivables WHERE due_month=?", (month,)).fetchone()
    ap = conn.execute(
        "SELECT COALESCE(SUM(amount),0), COALESCE(SUM(paid_amount),0) "
        "FROM payables WHERE due_month=?", (month,)).fetchone()
    return csv_bytes(["項目", "金額"], [
        ["關帳月份", month],
        ["出貨貨款總額", ship[0]], ["運費總額", ship[1]],
        ["出貨成本", ship[2]], ["毛利", ship[3]],
        ["進貨總額", recv],
        ["本月到期應收", ar[0]], ["本月到期應收已收", ar[1]],
        ["本月到期應付", ap[0]], ["本月到期應付已付", ap[1]],
    ])


def parse_multipart(raw, content_type):
    """解析 multipart/form-data（標準函式庫），回傳 (form, files)。"""
    m = re.search(r"boundary=([^;]+)", content_type)
    if not m:
        raise ValueError("上傳格式錯誤")
    boundary = m.group(1).strip().strip('"').encode("utf-8")
    form, files = {}, {}
    for part in raw.split(b"--" + boundary):
        if part in (b"", b"--", b"--\r\n", b"\r\n"):
            continue
        if part.startswith(b"\r\n"):
            part = part[2:]
        if part.endswith(b"\r\n"):
            part = part[:-2]
        if part.endswith(b"--"):
            part = part[:-2]
            if part.endswith(b"\r\n"):
                part = part[:-2]
        header_blob, sep, body = part.partition(b"\r\n\r\n")
        if not sep:
            continue
        headers = header_blob.decode("utf-8", "replace")
        disp = re.search(r'Content-Disposition:[^\r\n]*', headers, re.I)
        if not disp:
            continue
        name_m = re.search(r'name="([^"]*)"', disp.group(0))
        if not name_m:
            continue
        name = name_m.group(1)
        filename_m = re.search(r'filename="([^"]*)"', disp.group(0))
        if filename_m is not None:
            files[name] = {"filename": filename_m.group(1), "data": body}
        else:
            form.setdefault(name, []).append(body.decode("utf-8", "replace"))
    return form, files


# ---------------------------------------------------------------- HTTP 處理
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    # ---- 基礎回應
    def send_html(self, body, status=200):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_file(self, path, filename=None, content_type=None):
        with open(path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", content_type or
                         mimetypes.guess_type(path)[0] or "application/octet-stream")
        if filename:
            self.send_header("Content-Disposition",
                             "attachment; filename*=UTF-8''" + quote(filename))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_csv(self, data, filename):
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition",
                         "attachment; filename*=UTF-8''" + quote(filename))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, url, cookie=None):
        self.send_response(303)
        self.send_header("Location", url)
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def current_user(self, conn):
        cookie = self.headers.get("Cookie", "")
        m = re.search(r"sid=([A-Za-z0-9_-]+)", cookie)
        if not m:
            return None
        row = conn.execute(
            "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id "
            "WHERE s.token=? AND u.active=1", (m.group(1),)).fetchone()
        return row

    def forbidden(self, user):
        self.send_html(layout(user, "權限不足",
                              "<div class='card'><h2>權限不足</h2>"
                              "<p>你的帳號權限無法使用這個功能。</p></div>"), 403)

    # ---- GET
    def do_GET(self):
        parsed = urlparse(self.path)
        path, q = parsed.path, parse_qs(parsed.query)
        conn = db()
        try:
            if path == "/login":
                self.send_html(login_page())
                return
            user = self.current_user(conn)
            if not user:
                self.redirect("/login")
                return
            if path == "/logout":
                cookie = self.headers.get("Cookie", "")
                m = re.search(r"sid=([A-Za-z0-9_-]+)", cookie)
                if m:
                    conn.execute("DELETE FROM sessions WHERE token=?",
                                 (m.group(1),))
                    conn.commit()
                self.redirect("/login", "sid=; Path=/; Max-Age=0")
                return
            self.route_get(conn, user, path, q)
        finally:
            conn.close()

    def route_get(self, conn, user, path, q):
        m = re.match(r"^/items/(\d+)/edit$", path)
        m2 = re.match(r"^/suppliers/(\d+)/edit$", path)
        m3 = re.match(r"^/customers/(\d+)/edit$", path)
        m4 = re.match(r"^/purchase/(\d+)$", path)
        m5 = re.match(r"^/shipments/(\d+)$", path)
        m6 = re.match(r"^/employees/(\d+)/edit$", path)
        m_cust_detail = re.match(r"^/customers/(\d+)$", path)
        m_cust_mail = re.match(r"^/customers/(\d+)/mail$", path)
        m_order = re.match(r"^/orders/(\d+)$", path)
        m_item_detail = re.match(r"^/items/(\d+)$", path)
        m_upload = re.match(r"^/uploads/([^/]+)$", path)

        if path == "/":
            self.send_html(page_dashboard(conn, user, q))
        elif path == "/password":
            self.send_html(page_password(user, q))
        elif path == "/items" or path == "/stock":
            self.send_html(page_items(conn, user, q))
        elif path == "/items/new":
            if not can_manage(user):
                return self.forbidden(user)
            self.send_html(layout(user, "新增品項", msg_html(q) + item_form(
                conn, user, preset_supplier=q.get("supplier", [""])[0],
                preset_cat=q.get("cat", [""])[0])))
        elif m:
            if not can_manage(user):
                return self.forbidden(user)
            item = conn.execute("SELECT * FROM items WHERE id=?",
                                (m.group(1),)).fetchone()
            self.send_html(layout(user, "編輯品項",
                                  msg_html(q) + item_form(conn, user, item)))
        elif m_item_detail:
            self.send_html(page_item_detail(conn, user, int(m_item_detail.group(1))))
        elif m_upload:
            filename = os.path.basename(m_upload.group(1))
            path_file = os.path.join(UPLOAD_DIR, filename)
            if os.path.splitext(filename)[1].lower() not in ALLOWED_IMAGE_EXTS \
                    or not os.path.isfile(path_file):
                self.send_html(layout(user, "找不到圖片",
                                      "<div class='card'>找不到圖片。</div>"), 404)
            else:
                self.send_file(path_file)
        elif path == "/moves":
            self.send_html(page_moves(conn, user, q))
        elif path == "/suppliers":
            if not can_manage(user):
                return self.forbidden(user)
            self.send_html(page_suppliers(conn, user, q))
        elif path == "/suppliers/new":
            if not can_manage(user):
                return self.forbidden(user)
            self.send_html(layout(user, "新增廠商", msg_html(q) + supplier_form()))
        elif m2:
            if not can_manage(user):
                return self.forbidden(user)
            s = conn.execute("SELECT * FROM suppliers WHERE id=?",
                             (m2.group(1),)).fetchone()
            self.send_html(layout(user, "編輯廠商",
                                  msg_html(q) + supplier_form(s)))
        elif path == "/customers":
            if not can_manage(user):
                return self.forbidden(user)
            self.send_html(page_customers(conn, user, q))
        elif path == "/customers/new":
            if not can_manage(user):
                return self.forbidden(user)
            self.send_html(layout(user, "新增客戶", msg_html(q) + customer_form()))
        elif m3:
            if not can_manage(user):
                return self.forbidden(user)
            c = conn.execute("SELECT * FROM customers WHERE id=?",
                             (m3.group(1),)).fetchone()
            self.send_html(layout(user, "編輯客戶",
                                  msg_html(q) + customer_form(c)))
        elif m_cust_detail:
            if not can_manage(user):
                return self.forbidden(user)
            self.send_html(page_customer_detail(
                conn, user, int(m_cust_detail.group(1)), q))
        elif m_cust_mail:
            if not can_manage(user):
                return self.forbidden(user)
            self.send_html(page_mail_draft(
                conn, user, int(m_cust_mail.group(1)), q))
        elif path == "/orders":
            self.send_html(page_orders_list(conn, user, q))
        elif path == "/orders/new":
            self.send_html(page_order_new(conn, user, q))
        elif m_order:
            self.send_html(page_order_detail(
                conn, user, int(m_order.group(1)), q))
        elif path == "/reminders":
            if not can_manage(user):
                return self.forbidden(user)
            self.send_html(page_reminders(conn, user, q))
        elif path == "/purchase":
            if not can_manage(user):
                return self.forbidden(user)
            self.send_html(page_purchase_list(conn, user, q))
        elif path == "/purchase/new":
            if not can_manage(user):
                return self.forbidden(user)
            self.send_html(page_purchase_new(conn, user, q))
        elif m4:
            if not can_manage(user):
                return self.forbidden(user)
            self.send_html(page_purchase_detail(conn, user, int(m4.group(1))))
        elif path == "/receive":
            if not can_manage(user):
                return self.forbidden(user)
            self.send_html(page_receive(conn, user, q))
        elif path == "/outsource":
            if not can_manage(user):
                return self.forbidden(user)
            self.send_html(page_outsource(conn, user, q))
        elif path == "/shipments":
            self.send_html(page_shipments_list(conn, user, q))
        elif path == "/shipments/new":
            self.send_html(page_shipment_new(conn, user, q))
        elif m5:
            self.send_html(page_shipment_detail(conn, user, int(m5.group(1))))
        elif path == "/receivables":
            if not can_arap(user):
                return self.forbidden(user)
            self.send_html(page_receivables(conn, user, q))
        elif path == "/payables":
            if not can_arap(user):
                return self.forbidden(user)
            self.send_html(page_payables(conn, user, q))
        elif path == "/monthly":
            if not can_arap(user):
                return self.forbidden(user)
            self.send_html(page_monthly(conn, user, q))
        elif path == "/internal":
            if not can_internal(user):
                return self.forbidden(user)
            self.send_html(page_internal(conn, user, q))
        elif path == "/employees":
            if not can_internal(user):
                return self.forbidden(user)
            self.send_html(page_employees(conn, user, q))
        elif path == "/employees/new":
            if not can_internal(user):
                return self.forbidden(user)
            self.send_html(layout(user, "新增員工", msg_html(q) + employee_form()))
        elif m6:
            if not can_internal(user):
                return self.forbidden(user)
            e = conn.execute("SELECT * FROM employees WHERE id=?",
                             (m6.group(1),)).fetchone()
            self.send_html(layout(user, "編輯員工",
                                  msg_html(q) + employee_form(e)))
        elif path == "/leaves":
            if not can_internal(user):
                return self.forbidden(user)
            self.send_html(page_leaves(conn, user, q))
        elif path == "/netprofit":
            if not can_internal(user):
                return self.forbidden(user)
            self.send_html(page_netprofit(conn, user, q))
        elif path == "/settings":
            if user["role"] not in ("admin", "accounting"):
                return self.forbidden(user)
            self.send_html(page_settings(conn, user, q))
        elif path == "/users":
            if user["role"] != "admin":
                return self.forbidden(user)
            self.send_html(page_users(conn, user, q))
        elif path == "/export/customer-app.zip":
            if not can_manage(user):
                return self.forbidden(user)
            zip_path = export_customer_app(conn)
            self.send_file(zip_path, "customer-app-product-data.zip",
                           "application/zip")
        elif path == "/export/stock.csv":
            self.send_csv(export_stock(conn), "庫存.csv")
        elif path == "/export/receivables.csv":
            if not can_arap(user):
                return self.forbidden(user)
            self.send_csv(export_receivables(conn), "應收帳款.csv")
        elif path == "/export/payables.csv":
            if not can_arap(user):
                return self.forbidden(user)
            self.send_csv(export_payables(conn), "應付帳款.csv")
        elif path == "/export/monthly.csv":
            if not can_arap(user):
                return self.forbidden(user)
            month = q.get("month", [closing_month(date.today())])[0]
            self.send_csv(export_monthly(conn, month), "月報表-%s.csv" % month)
        elif path == "/api/supplier-items":
            code = q.get("code", [""])[0]
            rows = conn.execute(
                "SELECT id,our_code,cust_code,name,spec,stock,buy_price,sell_price,"
                "unit_weight_g FROM items WHERE supplier_code=? ORDER BY our_code",
                (code,)).fetchall()
            self.send_json([dict(r) for r in rows])
        elif path == "/api/po-items":
            po = q.get("po", ["0"])[0]
            rows = conn.execute(
                "SELECT i.id,i.our_code,i.name,i.spec,i.stock,pi.price,"
                "pi.qty-pi.received_qty AS remain FROM po_items pi "
                "JOIN items i ON i.id=pi.item_id WHERE pi.po_id=? "
                "AND pi.qty>pi.received_qty", (po,)).fetchall()
            self.send_json([dict(r) for r in rows])
        elif path == "/api/item-search":
            kw = q.get("q", [""])[0].strip()
            rows = conn.execute(
                "SELECT id,our_code,cust_code,name,spec,stock,buy_price,sell_price,"
                "unit_weight_g FROM items WHERE our_code LIKE ? OR cust_code LIKE ? "
                "OR name LIKE ? OR spec LIKE ? ORDER BY our_code LIMIT 30",
                tuple(["%" + kw + "%"] * 4)).fetchall()
            self.send_json([dict(r) for r in rows])
        else:
            self.send_html(layout(user, "找不到頁面",
                                  "<div class='card'>找不到這個頁面。</div>"), 404)

    # ---- POST
    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        length = int(self.headers.get("Content-Length", 0))
        raw_bytes = self.rfile.read(length)
        content_type = self.headers.get("Content-Type", "")
        files = {}
        if content_type.startswith("multipart/form-data"):
            form, files = parse_multipart(raw_bytes, content_type)
        else:
            form = parse_qs(raw_bytes.decode("utf-8"))
        conn = db()
        try:
            if path == "/login":
                username = form.get("username", [""])[0].strip()
                password = form.get("password", [""])[0]
                u = conn.execute(
                    "SELECT * FROM users WHERE username=? AND active=1",
                    (username,)).fetchone()
                if u and check_password(password, u["pw_hash"], u["salt"]):
                    token = secrets.token_urlsafe(32)
                    conn.execute(
                        "INSERT INTO sessions(token,user_id,created_at) VALUES(?,?,?)",
                        (token, u["id"], datetime.now().isoformat()))
                    conn.commit()
                    self.redirect("/", "sid=%s; Path=/; HttpOnly" % token)
                else:
                    self.send_html(login_page("帳號或密碼錯誤，請再試一次。"))
                return
            user = self.current_user(conn)
            if not user:
                self.redirect("/login")
                return
            self.route_post(conn, user, path, form, files)
        except ValueError as e:
            conn.rollback()
            self.redirect("/?err=" + quote(str(e)))
        except sqlite3.IntegrityError as e:
            conn.rollback()
            self.redirect("/?err=" + quote("資料重複或格式錯誤：" + str(e)))
        finally:
            conn.close()

    def route_post(self, conn, user, path, form, files=None):
        def g(k):
            return form.get(k, [""])[0].strip()

        def num(k):
            try:
                return float(g(k) or 0)
            except ValueError:
                return 0

        m_item = re.match(r"^/items/(\d+)/edit$", path)
        m_sup = re.match(r"^/suppliers/(\d+)/edit$", path)
        m_cust = re.match(r"^/customers/(\d+)/edit$", path)
        m_out = re.match(r"^/outsource/(\d+)/back$", path)
        m_ar = re.match(r"^/receivables/(\d+)/pay$", path)
        m_ap = re.match(r"^/payables/(\d+)/pay$", path)
        m_emp = re.match(r"^/employees/(\d+)/edit$", path)
        m_loan = re.match(r"^/loans/(\d+)/edit$", path)
        m_exp = re.match(r"^/expenses/(\d+)/delete$", path)
        m_leave = re.match(r"^/leaves/(\d+)/delete$", path)
        m_cat = re.match(r"^/settings/category/(\d+)/rename$", path)
        m_user = re.match(r"^/users/(\d+)/update$", path)

        if path == "/password":
            if not check_password(g("old_password"), user["pw_hash"], user["salt"]):
                return self.redirect("/password?err=" + quote("目前密碼不正確"))
            if g("new_password") != g("new_password2") or not g("new_password"):
                return self.redirect("/password?err=" + quote("新密碼兩次輸入不一致"))
            h, s = hash_password(g("new_password"))
            conn.execute("UPDATE users SET pw_hash=?,salt=? WHERE id=?",
                         (h, s, user["id"]))
            conn.commit()
            return self.redirect("/?msg=" + quote("密碼已更改"))
        if path == "/items/new" or m_item:
            if not can_manage(user):
                return self.forbidden(user)
            save_item(conn, form, int(m_item.group(1)) if m_item else None, files)
            conn.commit()
            return self.redirect("/items?msg=" + quote("品項已儲存"))
        if path == "/api/items/quick":
            if not can_manage(user):
                return self.forbidden(user)
            item_id = save_item(conn, form)
            conn.commit()
            r = conn.execute(
                "SELECT id,our_code,cust_code,name,spec,stock,buy_price,sell_price,"
                "unit_weight_g FROM items WHERE id=?", (item_id,)).fetchone()
            return self.send_json(dict(r))
        if path == "/suppliers/new" or m_sup:
            if not can_manage(user):
                return self.forbidden(user)
            vals = (g("code"), g("name"), g("contact"), g("phone"),
                    int(num("pay_days")), g("note"))
            if m_sup:
                conn.execute(
                    "UPDATE suppliers SET code=?,name=?,contact=?,phone=?,"
                    "pay_days=?,note=? WHERE id=?", vals + (int(m_sup.group(1)),))
            else:
                conn.execute(
                    "INSERT INTO suppliers(code,name,contact,phone,pay_days,note)"
                    " VALUES(?,?,?,?,?,?)", vals)
            conn.commit()
            return self.redirect("/suppliers?msg=" + quote("廠商已儲存"))
        if path == "/customers/new" or m_cust:
            if not can_manage(user):
                return self.forbidden(user)
            manual = int(num("manual_interval_days")) or None
            vals = (g("code"), g("name"), g("contact"), g("phone"),
                    g("address"), int(num("pay_days")), g("note"),
                    g("email"), int(g("remind_enabled") or 1), manual,
                    int(num("remind_tolerance_days")),
                    int(num("contact_pause_days")) or 14)
            if m_cust:
                conn.execute(
                    "UPDATE customers SET code=?,name=?,contact=?,phone=?,"
                    "address=?,pay_days=?,note=?,email=?,remind_enabled=?,"
                    "manual_interval_days=?,remind_tolerance_days=?,"
                    "contact_pause_days=? WHERE id=?",
                    vals + (int(m_cust.group(1)),))
            else:
                conn.execute(
                    "INSERT INTO customers(code,name,contact,phone,address,"
                    "pay_days,note,email,remind_enabled,manual_interval_days,"
                    "remind_tolerance_days,contact_pause_days)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", vals)
            conn.commit()
            return self.redirect("/customers?msg=" + quote("客戶已儲存"))
        m_order_cancel = re.match(r"^/orders/(\d+)/cancel$", path)
        m_contacted = re.match(r"^/customers/(\d+)/contacted$", path)
        m_pause = re.match(r"^/customers/(\d+)/pause$", path)
        m_resume = re.match(r"^/customers/(\d+)/resume$", path)
        if path == "/orders/new":
            order_id = create_order(conn, user, form)
            conn.commit()
            return self.redirect("/orders/%d?msg=" % order_id
                                 + quote("客戶訂單已建立"))
        if m_order_cancel:
            conn.execute(
                "UPDATE customer_orders SET status='取消' "
                "WHERE id=? AND status='未出貨'", (int(m_order_cancel.group(1)),))
            conn.commit()
            return self.redirect("/orders?msg=" + quote("訂單已取消"))
        if m_contacted or m_pause or m_resume:
            if not can_manage(user):
                return self.forbidden(user)
            cid = int((m_contacted or m_pause or m_resume).group(1))
            cust = conn.execute("SELECT * FROM customers WHERE id=?",
                                (cid,)).fetchone()
            if not cust:
                raise ValueError("找不到客戶")
            if m_resume:
                conn.execute("UPDATE customers SET pause_until=NULL WHERE id=?",
                             (cid,))
                conn.execute(
                    "INSERT INTO customer_contact_logs(customer_code,log_type,"
                    "log_date,detail,created_by) VALUES(?,?,?,?,?)",
                    (cust["code"], "恢復提醒", today_str(), "",
                     user["display_name"]))
                conn.commit()
                return self.redirect("/customers/%d?msg=" % cid
                                     + quote("已恢復訂貨提醒"))
            if m_contacted:
                days = int(_cust_col(cust, "contact_pause_days", 14) or 14)
                pause_until = (date.today() + timedelta(days=days)).isoformat()
                conn.execute(
                    "UPDATE customers SET last_contacted_date=?,pause_until=? "
                    "WHERE id=?", (today_str(), pause_until, cid))
                conn.execute(
                    "INSERT INTO customer_contact_logs(customer_code,log_type,"
                    "log_date,detail,created_by) VALUES(?,?,?,?,?)",
                    (cust["code"], "已聯繫", today_str(),
                     "標記已聯繫，暫停提醒至 %s（%d天）" % (pause_until, days),
                     user["display_name"]))
                conn.commit()
                return self.redirect("/reminders?msg=" + quote(
                    "已標記聯繫 %s，暫停提醒 %d 天" % (cust["name"], days)))
            days = int(num("days")) or 30
            pause_until = (date.today() + timedelta(days=days)).isoformat()
            conn.execute("UPDATE customers SET pause_until=? WHERE id=?",
                         (pause_until, cid))
            conn.execute(
                "INSERT INTO customer_contact_logs(customer_code,log_type,"
                "log_date,detail,created_by) VALUES(?,?,?,?,?)",
                (cust["code"], "暫停提醒", today_str(),
                 "暫停提醒至 %s（%d天）" % (pause_until, days),
                 user["display_name"]))
            conn.commit()
            return self.redirect("/reminders?msg=" + quote(
                "已暫停 %s 的訂貨提醒 %d 天" % (cust["name"], days)))
        if path == "/purchase/new":
            if not can_manage(user):
                return self.forbidden(user)
            po_id = create_purchase(conn, user, form)
            conn.commit()
            return self.redirect("/purchase/%d" % po_id)
        if path == "/receive":
            if not can_manage(user):
                return self.forbidden(user)
            total = do_receive(conn, user, form)
            conn.commit()
            return self.redirect("/receive?msg=" + quote(
                "進料登記完成，金額 %s 元，已產生應付帳款" % money(total)))
        if path == "/outsource":
            if not can_manage(user):
                return self.forbidden(user)
            do_outsource_out(conn, user, form)
            conn.commit()
            return self.redirect("/outsource?msg=" + quote("外包送出已登記"))
        if m_out:
            if not can_manage(user):
                return self.forbidden(user)
            do_outsource_back(conn, user, int(m_out.group(1)), form)
            conn.commit()
            return self.redirect("/outsource?msg=" + quote("外包回來已登記"))
        if path == "/shipments/new":
            ship_id = create_shipment(conn, user, form)
            conn.commit()
            return self.redirect("/shipments/%d" % ship_id)
        if m_ar:
            if not can_pay(user):
                return self.forbidden(user)
            amt = num("amount")
            conn.execute(
                "INSERT INTO receivable_payments(receivable_id,pay_date,amount)"
                " VALUES(?,?,?)", (int(m_ar.group(1)), g("pay_date"), amt))
            conn.execute(
                "UPDATE receivables SET received_amount=received_amount+? WHERE id=?",
                (amt, int(m_ar.group(1))))
            conn.commit()
            return self.redirect("/receivables?msg=" + quote("收款已登記"))
        if m_ap:
            if not can_pay(user):
                return self.forbidden(user)
            amt = num("amount")
            conn.execute(
                "INSERT INTO payable_payments(payable_id,pay_date,amount)"
                " VALUES(?,?,?)", (int(m_ap.group(1)), g("pay_date"), amt))
            conn.execute(
                "UPDATE payables SET paid_amount=paid_amount+? WHERE id=?",
                (amt, int(m_ap.group(1))))
            conn.commit()
            return self.redirect("/payables?msg=" + quote("付款已登記"))
        if path == "/employees/new" or m_emp:
            if not can_internal(user):
                return self.forbidden(user)
            vals = (g("name"), g("title"), g("hire_date") or None,
                    num("base_salary"), num("position_bonus"),
                    num("position_allowance"), num("lunch_allowance"),
                    num("labor_insurance"), num("health_insurance"),
                    int(g("active") or 1))
            if m_emp:
                conn.execute(
                    "UPDATE employees SET name=?,title=?,hire_date=?,base_salary=?,"
                    "position_bonus=?,position_allowance=?,lunch_allowance=?,"
                    "labor_insurance=?,health_insurance=?,active=? WHERE id=?",
                    vals + (int(m_emp.group(1)),))
            else:
                conn.execute(
                    "INSERT INTO employees(name,title,hire_date,base_salary,"
                    "position_bonus,position_allowance,lunch_allowance,"
                    "labor_insurance,health_insurance,active)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?)", vals)
            conn.commit()
            return self.redirect("/employees?msg=" + quote("員工資料已儲存"))
        if path == "/loans/new":
            if not can_internal(user):
                return self.forbidden(user)
            conn.execute("INSERT INTO loans(bank) VALUES('')")
            conn.commit()
            return self.redirect("/internal")
        if m_loan:
            if not can_internal(user):
                return self.forbidden(user)
            conn.execute(
                "UPDATE loans SET bank=?,monthly_amount=?,pay_day=?,start_date=?,"
                "end_date=? WHERE id=?",
                (g("bank"), num("monthly_amount"), int(num("pay_day") or 1),
                 g("start_date") or None, g("end_date") or None,
                 int(m_loan.group(1))))
            conn.commit()
            return self.redirect("/internal?msg=" + quote("貸款資料已儲存"))
        if path == "/expenses/new":
            if not can_internal(user):
                return self.forbidden(user)
            conn.execute(
                "INSERT INTO expenses(exp_date,category,amount,note) VALUES(?,?,?,?)",
                (g("exp_date") or today_str(), g("category"), num("amount"),
                 g("note")))
            conn.commit()
            return self.redirect("/internal?msg=" + quote("支出已登記"))
        if m_exp:
            if not can_internal(user):
                return self.forbidden(user)
            conn.execute("DELETE FROM expenses WHERE id=?",
                         (int(m_exp.group(1)),))
            conn.commit()
            return self.redirect("/internal?msg=" + quote("支出已刪除"))
        if path == "/leaves/new":
            if not can_internal(user):
                return self.forbidden(user)
            conn.execute(
                "INSERT INTO leaves(employee_id,leave_type,start_date,days,note)"
                " VALUES(?,?,?,?,?)",
                (int(g("employee_id")), g("leave_type"),
                 g("start_date") or today_str(), num("days"), g("note")))
            conn.commit()
            return self.redirect("/leaves?msg=" + quote("請假已登記"))
        if m_leave:
            if not can_internal(user):
                return self.forbidden(user)
            conn.execute("DELETE FROM leaves WHERE id=?",
                         (int(m_leave.group(1)),))
            conn.commit()
            return self.redirect("/leaves?msg=" + quote("請假紀錄已刪除"))
        if path == "/settings/freight":
            if user["role"] not in ("admin", "accounting"):
                return self.forbidden(user)
            rates = conn.execute("SELECT id FROM freight_rates").fetchall()
            for r in rates:
                conn.execute(
                    "UPDATE freight_rates SET max_weight_kg=?,fee=? WHERE id=?",
                    (num("w_%d" % r["id"]), num("f_%d" % r["id"]), r["id"]))
            conn.commit()
            return self.redirect("/settings?msg=" + quote("運費級距已儲存"))
        if path == "/settings/category/new":
            if user["role"] not in ("admin", "accounting"):
                return self.forbidden(user)
            mx = conn.execute(
                "SELECT COALESCE(MAX(sort),0) v FROM categories").fetchone()["v"]
            conn.execute("INSERT INTO categories(name,sort) VALUES(?,?)",
                         (g("name"), mx + 1))
            conn.commit()
            return self.redirect("/settings?msg=" + quote("大類已新增"))
        if m_cat:
            if user["role"] not in ("admin", "accounting"):
                return self.forbidden(user)
            conn.execute("UPDATE categories SET name=? WHERE id=?",
                         (g("name"), int(m_cat.group(1))))
            conn.commit()
            return self.redirect("/settings?msg=" + quote("大類已改名"))
        if path == "/users/new":
            if user["role"] != "admin":
                return self.forbidden(user)
            h, s = hash_password(g("password"))
            conn.execute(
                "INSERT INTO users(username,pw_hash,salt,display_name,role)"
                " VALUES(?,?,?,?,?)",
                (g("username"), h, s, g("display_name"), g("role")))
            conn.commit()
            return self.redirect("/users?msg=" + quote("帳號已新增"))
        if m_user:
            if user["role"] != "admin":
                return self.forbidden(user)
            conn.execute(
                "UPDATE users SET display_name=?,role=?,active=? WHERE id=?",
                (g("display_name"), g("role"), int(g("active") or 1),
                 int(m_user.group(1))))
            if g("new_password"):
                h, s = hash_password(g("new_password"))
                conn.execute("UPDATE users SET pw_hash=?,salt=? WHERE id=?",
                             (h, s, int(m_user.group(1))))
            conn.commit()
            return self.redirect("/users?msg=" + quote("帳號已更新"))
        self.send_html(layout(user, "找不到頁面",
                              "<div class='card'>找不到這個頁面。</div>"), 404)


def main():
    init_db()
    daily_backup()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print("亞鈦進銷存系統已啟動：http://127.0.0.1:%d" % PORT)
    print("公司內網其他電腦請連 http://<本機內網IP>:%d" % PORT)
    print("關閉系統請直接關閉這個視窗。")
    if os.environ.get("NO_BROWSER") != "1":
        threading.Timer(1.0, lambda: webbrowser.open(
            "http://127.0.0.1:%d" % PORT)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

import calendar
import datetime
import logging
import math
import re
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)


BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "hotel.db"
RECEIPT_DIR = BASE_DIR / "receipts"
ICON_PATH = BASE_DIR / "icon.ico"

HOTEL_NAME = "Infrequent's Hotel"
APP_ID = "infrequent.hotel.management.1"
ROOM_TYPES = ["Regular", "VIP", "Suite"]
DURATIONS = [3, 10, 12, 24]
ID_TYPES = [
    "Driver's License", "Passport", "National ID", "SSS ID",
    "PhilHealth ID", "TIN ID", "Voter's ID",
]
PAYMENT_METHODS = ["Cash", "GCash", "Card", "Bank Transfer"]

PRICING_PHP = {
    "Regular": {3: 300, 10: 550, 12: 750, 24: 1100},
    "VIP": {3: 500, 10: 900, 12: 1200, 24: 1800},
    "Suite": {3: 800, 10: 1500, 12: 2000, 24: 3000},
}

OVERTIME_GRACE_MINUTES = 15
OVERTIME_RATE_PHP = {"Regular": 100, "VIP": 170, "Suite": 270}

ROOM_LAYOUT = {
    "Regular": ["101", "102", "103", "104", "105"],
    "VIP": ["201", "202", "203", "204"],
    "Suite": ["301", "302", "303"],
}

DT_FORMAT = "%Y-%m-%d %H:%M"

BADGE_WIDTH = 104


BG = "#141416"
SIDEBAR = "#0E0E10"
SURFACE = "#1C1C1F"
SURFACE_ALT = "#242428"
BORDER = "#33333A"
TEXT = "#F2F2F4"
MUTED = "#8E8E99"
ACCENT = "#E50914"
SUCCESS = "#2ECC71"
WARN = "#F5A623"
DANGER = "#FF4D4F"
INFO = "#4DA3FF"


def rgba(hex_color, alpha=0.15):
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r}, {g}, {b}, {alpha})"


@contextmanager
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS rooms (
                number TEXT PRIMARY KEY,
                type   TEXT NOT NULL,
                status TEXT NOT NULL
            )""")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS bookings (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                name            TEXT NOT NULL,
                phone           TEXT NOT NULL,
                id_type         TEXT NOT NULL,
                room_number     TEXT NOT NULL,
                room_type       TEXT NOT NULL,
                checkin         TEXT NOT NULL,
                duration        INTEGER NOT NULL,
                price           REAL NOT NULL,
                status          TEXT NOT NULL DEFAULT 'Active',
                checkout_actual TEXT,
                payment_method  TEXT NOT NULL DEFAULT 'Cash',
                deposit         REAL NOT NULL DEFAULT 0,
                discount        REAL NOT NULL DEFAULT 0,
                extra_charges   REAL NOT NULL DEFAULT 0,
                extra_notes     TEXT NOT NULL DEFAULT '',
                overtime_fee    REAL NOT NULL DEFAULT 0,
                total_amount    REAL NOT NULL DEFAULT 0,
                cancel_reason   TEXT NOT NULL DEFAULT '',
                FOREIGN KEY (room_number) REFERENCES rooms (number)
            )""")

        cols = {r["name"] for r in conn.execute("PRAGMA table_info(bookings)")}
        migrations = [
            ("status", "TEXT NOT NULL DEFAULT 'Active'"),
            ("checkout_actual", "TEXT"),
            ("payment_method", "TEXT NOT NULL DEFAULT 'Cash'"),
            ("deposit", "REAL NOT NULL DEFAULT 0"),
            ("discount", "REAL NOT NULL DEFAULT 0"),
            ("extra_charges", "REAL NOT NULL DEFAULT 0"),
            ("extra_notes", "TEXT NOT NULL DEFAULT ''"),
            ("overtime_fee", "REAL NOT NULL DEFAULT 0"),
            ("total_amount", "REAL NOT NULL DEFAULT 0"),
            ("cancel_reason", "TEXT NOT NULL DEFAULT ''"),
        ]
        for col, definition in migrations:
            if col not in cols:
                conn.execute(f"ALTER TABLE bookings ADD COLUMN {col} {definition}")

        conn.execute("UPDATE bookings SET total_amount = price WHERE total_amount = 0 AND price > 0")

        if conn.execute("SELECT COUNT(*) FROM rooms").fetchone()[0] == 0:
            for room_type, numbers in ROOM_LAYOUT.items():
                for number in numbers:
                    conn.execute(
                        "INSERT INTO rooms (number, type, status) VALUES (?, ?, 'Available')",
                        (number, room_type),
                    )
    logger.info("Database ready at %s", DB_PATH)


def calc_total(base_price, extra_charges=0.0, overtime_fee=0.0, discount=0.0):
    return round(max(0.0, float(base_price) + float(extra_charges) + float(overtime_fee) - float(discount)), 2)


def booking_total(booking):
    total = booking.get("total_amount")
    if total is None or (total == 0 and booking.get("price", 0) > 0 and booking.get("discount", 0) == 0):
        return calc_total(
            booking.get("price", 0),
            booking.get("extra_charges", 0),
            booking.get("overtime_fee", 0),
            booking.get("discount", 0),
        )
    return float(total)


def booking_balance(booking):
    return round(max(0.0, booking_total(booking) - float(booking.get("deposit", 0))), 2)


def base_rate(room_type, hours):
    table = PRICING_PHP.get(room_type, {})
    if hours in table:
        return float(table[hours])
    if hours > 24 and hours % 24 == 0 and 24 in table:
        return float(table[24] * (hours // 24))
    return None


def extension_rate(room_type, extra_hours):
    rate = base_rate(room_type, extra_hours)
    if rate is not None:
        return rate
    hourly = PRICING_PHP.get(room_type, {}).get(3, 300) / 3.0
    return round(hourly * extra_hours, 2)


def parse_dt(value):
    for fmt in (DT_FORMAT, "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime((value or "").strip(), fmt)
        except ValueError:
            continue
    return None


def checkout_dt(booking):
    start = parse_dt(booking.get("checkin"))
    if not start:
        return None
    return start + datetime.timedelta(hours=int(booking.get("duration", 0)))


def compute_overtime(booking, at_dt=None):
    if booking.get("status") != "Active":
        return 0, 0.0
    co = checkout_dt(booking)
    if not co:
        return 0, 0.0
    now = at_dt or datetime.datetime.now()
    overdue_mins = int((now - co).total_seconds() // 60)
    if overdue_mins <= OVERTIME_GRACE_MINUTES:
        return max(0, overdue_mins), 0.0
    billable_hours = math.ceil(overdue_mins / 60)
    rate = OVERTIME_RATE_PHP.get(booking.get("room_type"), 100)
    return overdue_mins, float(billable_hours * rate)


def sync_room_status(conn, room_number):
    has_active = conn.execute(
        "SELECT 1 FROM bookings WHERE room_number = ? AND status = 'Active' LIMIT 1",
        (room_number,),
    ).fetchone()
    new_status = "Occupied" if has_active else "Available"
    conn.execute("UPDATE rooms SET status = ? WHERE number = ?", (new_status, room_number))


def find_conflict(conn, room_number, start_dt, duration_hours, exclude_booking_id=None):
    end_dt = start_dt + datetime.timedelta(hours=int(duration_hours))
    sql = "SELECT * FROM bookings WHERE room_number = ? AND status IN ('Active', 'Reserved')"
    args = [room_number]
    if exclude_booking_id is not None:
        sql += " AND id != ?"
        args.append(exclude_booking_id)
    for row in conn.execute(sql, args):
        b = dict(row)
        b_start = parse_dt(b["checkin"])
        if not b_start:
            continue
        b_end = b_start + datetime.timedelta(hours=int(b["duration"]))
        if start_dt < b_end and end_dt > b_start:
            return b
    return None


def list_rooms(room_type=None, status=None):
    sql, args = "SELECT number, type, status FROM rooms WHERE 1=1", []
    if room_type:
        sql += " AND type = ?"
        args.append(room_type)
    if status:
        sql += " AND status = ?"
        args.append(status)
    sql += " ORDER BY number"
    with db() as conn:
        return [dict(r) for r in conn.execute(sql, args)]


def list_bookings(status="Active", query=""):
    if isinstance(status, (list, tuple)):
        placeholders = ",".join("?" for _ in status)
        sql, args = f"SELECT * FROM bookings WHERE status IN ({placeholders})", list(status)
    else:
        sql, args = "SELECT * FROM bookings WHERE status = ?", [status]
    query = (query or "").strip()
    if query:
        sql += " AND (name LIKE ? OR phone LIKE ? OR room_number LIKE ?)"
        like = f"%{query}%"
        args += [like, like, like]
    sql += " ORDER BY id DESC"
    with db() as conn:
        return [dict(r) for r in conn.execute(sql, args)]


def bookings_on_date(day, room_number=None):
    day_start = datetime.datetime.combine(day, datetime.time.min)
    day_end = day_start + datetime.timedelta(days=1)
    now = datetime.datetime.now()
    items = list_bookings(["Active", "Reserved"])
    matched = []
    for b in items:
        if room_number and b["room_number"] != room_number:
            continue
        b_start = parse_dt(b["checkin"])
        b_end = checkout_dt(b)
        if not b_start or not b_end:
            continue
        effective_end = max(b_end, now) if b["status"] == "Active" else b_end
        if b_start < day_end and effective_end > day_start:
            matched.append(b)
    matched.sort(key=lambda b: (b["room_number"], parse_dt(b["checkin"]) or datetime.datetime.max))
    return matched


def get_booking(booking_id):
    with db() as conn:
        row = conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
        return dict(row) if row else None


def get_active_booking_for_room(room_number):
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM bookings WHERE room_number = ? AND status = 'Active' ORDER BY id DESC LIMIT 1",
            (room_number,),
        ).fetchone()
        return dict(row) if row else None


def get_next_reservation_for_room(room_number):
    with db() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM bookings WHERE room_number = ? AND status = 'Reserved'",
                (room_number,),
            )
        ]
    rows.sort(key=lambda b: parse_dt(b["checkin"]) or datetime.datetime.max)
    return rows[0] if rows else None


def create_booking(
    name,
    phone,
    id_type,
    room_number,
    checkin,
    duration,
    mode="Active",
    payment_method="Cash",
    deposit=0.0,
    discount=0.0,
    extra_charges=0.0,
    extra_notes="",
):
    if mode not in ("Active", "Reserved"):
        raise ValueError("Invalid booking mode.")
    start_dt = parse_dt(checkin)
    if not start_dt:
        raise ValueError("Invalid check-in date or time.")

    with db() as conn:
        room = conn.execute("SELECT type, status FROM rooms WHERE number = ?", (room_number,)).fetchone()
        if not room:
            raise ValueError("Selected room does not exist.")

        if mode == "Active":
            active = conn.execute(
                "SELECT name FROM bookings WHERE room_number = ? AND status = 'Active' LIMIT 1",
                (room_number,),
            ).fetchone()
            if active or room["status"] != "Available":
                raise ValueError(f"Room {room_number} is currently occupied.")
        else:
            active = conn.execute(
                "SELECT checkin, duration FROM bookings WHERE room_number = ? AND status = 'Active' LIMIT 1",
                (room_number,),
            ).fetchone()
            if active and start_dt <= datetime.datetime.now():
                raise ValueError("Cannot reserve for right now while the room is occupied. Pick a future time.")

        conflict = find_conflict(conn, room_number, start_dt, duration)
        if conflict:
            c_end = fmt_dt(checkout_dt(conflict))
            raise ValueError(
                f"Time conflict with {conflict['name']} ({conflict['status']}: "
                f"{fmt_dt(parse_dt(conflict['checkin']))} - {c_end})."
            )

        base_price = base_rate(room["type"], duration)
        if not base_price:
            raise ValueError("No rate is defined for this room type and duration.")

        total_amount = calc_total(base_price, extra_charges, 0.0, discount)
        if deposit > total_amount:
            raise ValueError("Deposit cannot exceed the total bill.")

        cur = conn.execute(
            """INSERT INTO bookings (
                   name, phone, id_type, room_number, room_type, checkin, duration,
                   price, status, payment_method, deposit, discount, extra_charges,
                   extra_notes, overtime_fee, total_amount
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)""",
            (
                name, phone, id_type, room_number, room["type"], checkin, duration,
                base_price, mode, payment_method, deposit, discount, extra_charges,
                extra_notes, total_amount,
            ),
        )
        sync_room_status(conn, room_number)
        return cur.lastrowid


def checkin_reservation(booking_id):
    with db() as conn:
        b = conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
        if not b or b["status"] != "Reserved":
            raise ValueError("This reservation is no longer pending.")
        b = dict(b)
        active = conn.execute(
            "SELECT name FROM bookings WHERE room_number = ? AND status = 'Active' LIMIT 1",
            (b["room_number"],),
        ).fetchone()
        if active:
            raise ValueError(f"Room {b['room_number']} is still occupied by {active['name']}. Check them out first.")

        now = datetime.datetime.now()
        conflict = find_conflict(conn, b["room_number"], now, b["duration"], exclude_booking_id=booking_id)
        if conflict:
            raise ValueError(f"Checking in now conflicts with {conflict['name']}'s reservation.")

        conn.execute(
            "UPDATE bookings SET status = 'Active', checkin = ? WHERE id = ?",
            (now.strftime(DT_FORMAT), booking_id),
        )
        sync_room_status(conn, b["room_number"])


def extend_booking(booking_id, extra_hours, extra_price):
    if extra_hours <= 0:
        raise ValueError("Extension hours must be greater than zero.")
    if extra_price < 0:
        raise ValueError("Extension price cannot be negative.")
    with db() as conn:
        row = conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
        if not row or row["status"] not in ("Active", "Reserved"):
            raise ValueError("Only active or reserved bookings can be extended.")
        b = dict(row)
        new_duration = int(b["duration"]) + int(extra_hours)
        start_dt = parse_dt(b["checkin"])
        if start_dt:
            conflict = find_conflict(conn, b["room_number"], start_dt, new_duration, exclude_booking_id=booking_id)
            if conflict:
                raise ValueError(
                    f"Cannot extend: overlaps with {conflict['name']} ({fmt_dt(parse_dt(conflict['checkin']))})."
                )
        new_price = float(b["price"]) + float(extra_price)
        new_total = calc_total(new_price, b["extra_charges"], b["overtime_fee"], b["discount"])
        conn.execute(
            "UPDATE bookings SET duration = ?, price = ?, total_amount = ? WHERE id = ?",
            (new_duration, new_price, new_total, booking_id),
        )


def update_booking_details(
    booking_id,
    name,
    phone,
    id_type,
    room_number,
    payment_method,
    deposit,
    discount,
    extra_charges,
    extra_notes,
):
    with db() as conn:
        row = conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
        if not row or row["status"] not in ("Active", "Reserved"):
            raise ValueError("Only active or reserved bookings can be edited.")
        old = dict(row)
        new_room = conn.execute("SELECT type, status FROM rooms WHERE number = ?", (room_number,)).fetchone()
        if not new_room:
            raise ValueError("Selected room does not exist.")

        if room_number != old["room_number"]:
            if old["status"] == "Active":
                occupied = conn.execute(
                    "SELECT name FROM bookings WHERE room_number = ? AND status = 'Active' AND id != ? LIMIT 1",
                    (room_number, booking_id),
                ).fetchone()
                if occupied or new_room["status"] != "Available":
                    raise ValueError(f"Room {room_number} is currently occupied.")
            start_dt = parse_dt(old["checkin"])
            if start_dt:
                conflict = find_conflict(conn, room_number, start_dt, old["duration"], exclude_booking_id=booking_id)
                if conflict:
                    raise ValueError(f"Transfer conflicts with {conflict['name']}'s booking.")

        new_total = calc_total(old["price"], extra_charges, old["overtime_fee"], discount)
        if deposit > new_total:
            raise ValueError("Deposit cannot exceed the total bill.")

        conn.execute(
            """UPDATE bookings
               SET name = ?, phone = ?, id_type = ?, room_number = ?, room_type = ?,
                   payment_method = ?, deposit = ?, discount = ?, extra_charges = ?,
                   extra_notes = ?, total_amount = ?
               WHERE id = ?""",
            (
                name, phone, id_type, room_number, new_room["type"],
                payment_method, deposit, discount, extra_charges,
                extra_notes, new_total, booking_id,
            ),
        )
        sync_room_status(conn, old["room_number"])
        sync_room_status(conn, room_number)


def cancel_booking(booking_id, reason=""):
    with db() as conn:
        row = conn.execute("SELECT room_number, status FROM bookings WHERE id = ?", (booking_id,)).fetchone()
        if not row or row["status"] not in ("Active", "Reserved"):
            raise ValueError("Only active or reserved bookings can be cancelled.")
        conn.execute(
            "UPDATE bookings SET status = 'Cancelled', cancel_reason = ?, checkout_actual = ? WHERE id = ?",
            ((reason or "").strip(), datetime.datetime.now().strftime(DT_FORMAT), booking_id),
        )
        sync_room_status(conn, row["room_number"])


def checkout_booking(booking_id, overtime_fee=0.0, extra_charges=0.0, discount=0.0, payment_method="Cash", deposit=0.0):
    with db() as conn:
        row = conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
        if not row or row["status"] != "Active":
            raise ValueError("This booking is not active.")
        b = dict(row)
        total_amount = calc_total(b["price"], extra_charges, overtime_fee, discount)
        conn.execute(
            """UPDATE bookings
               SET status = 'Checked Out',
                   checkout_actual = ?,
                   overtime_fee = ?,
                   extra_charges = ?,
                   discount = ?,
                   payment_method = ?,
                   deposit = ?,
                   total_amount = ?
               WHERE id = ?""",
            (
                datetime.datetime.now().strftime(DT_FORMAT),
                overtime_fee,
                extra_charges,
                discount,
                payment_method,
                deposit,
                total_amount,
                booking_id,
            ),
        )
        sync_room_status(conn, b["room_number"])


def get_stats():
    today = datetime.date.today().isoformat()
    with db() as conn:
        available = conn.execute("SELECT COUNT(*) FROM rooms WHERE status = 'Available'").fetchone()[0]
        occupied = conn.execute("SELECT COUNT(*) FROM rooms WHERE status = 'Occupied'").fetchone()[0]
        active = conn.execute("SELECT COUNT(*) FROM bookings WHERE status = 'Active'").fetchone()[0]
        reserved = conn.execute("SELECT COUNT(*) FROM bookings WHERE status = 'Reserved'").fetchone()[0]
        revenue = conn.execute(
            """SELECT COALESCE(SUM(CASE WHEN total_amount > 0 THEN total_amount ELSE price END), 0)
               FROM bookings
               WHERE status != 'Cancelled' AND substr(checkin, 1, 10) = ?""",
            (today,),
        ).fetchone()[0]
    return {
        "available": available,
        "occupied": occupied,
        "active": active,
        "reserved": reserved,
        "revenue": revenue,
    }


def fmt_duration(hours, short=False):
    hours = int(hours)
    if hours > 24 and hours % 24 == 0:
        days = hours // 24
        if short:
            return f"{days}d"
        return f"{days} days ({hours} hours)"
    return f"{hours}h" if short else f"{hours} hours"


def money(amount):
    return f"PHP {float(amount):,.2f}"


def fmt_dt(dt):
    return dt.strftime("%b %d, %Y  %I:%M %p") if dt else "N/A"


def receipt_number(booking):
    return f"INF-{booking['id']:05d}"


def booking_state(booking):
    st = booking.get("status")
    if st == "Checked Out":
        return "Checked Out", MUTED
    if st == "Cancelled":
        return "Cancelled", DANGER
    if st == "Reserved":
        return "Reserved", INFO
    co = checkout_dt(booking)
    if co is None:
        return "Active", SUCCESS
    now = datetime.datetime.now()
    if now > co:
        return "Overdue", DANGER
    if co - now <= datetime.timedelta(minutes=30):
        return "Ending Soon", WARN
    return "Active", SUCCESS


def time_left(booking):
    if booking.get("status") == "Reserved":
        start = parse_dt(booking.get("checkin"))
        if not start:
            return ""
        delta = (start - datetime.datetime.now()).total_seconds()
        secs = int(abs(delta))
        hours, minutes = secs // 3600, (secs % 3600) // 60
        span = f"{hours}h {minutes}m" if hours else f"{minutes}m"
        return f"starts in {span}" if delta >= 0 else f"{span} past start"
    co = checkout_dt(booking)
    if not co:
        return ""
    delta = (co - datetime.datetime.now()).total_seconds()
    secs = int(abs(delta))
    hours, minutes = secs // 3600, (secs % 3600) // 60
    span = f"{hours}h {minutes}m" if hours else f"{minutes}m"
    return f"{span} overdue" if delta < 0 else f"{span} left"


def receipt_rows(booking):
    co = checkout_dt(booking)
    rows = [
        ("Receipt No.", receipt_number(booking)),
        ("Issued", datetime.datetime.now().strftime("%b %d, %Y  %I:%M %p")),
        ("Guest", booking["name"]),
        ("Phone", booking["phone"]),
        ("ID Type", booking["id_type"]),
        ("Room", f"{booking['room_number']} ({booking['room_type']})"),
        ("Check-In", fmt_dt(parse_dt(booking["checkin"]))),
        ("Scheduled Check-Out", fmt_dt(co)),
        ("Duration", fmt_duration(booking["duration"])),
        ("Status", booking.get("status", "Active")),
        ("Base Room Charge", money(booking["price"])),
    ]
    if booking.get("checkout_actual"):
        label = "Cancelled At" if booking.get("status") == "Cancelled" else "Actual Check-Out"
        rows.insert(8, (label, fmt_dt(parse_dt(booking["checkout_actual"]))))
    if float(booking.get("extra_charges", 0)) > 0:
        note = f" ({booking['extra_notes']})" if booking.get("extra_notes") else ""
        rows.append((f"Extra Charges{note}", money(booking["extra_charges"])))
    if float(booking.get("overtime_fee", 0)) > 0:
        rows.append(("Overtime Fee", money(booking["overtime_fee"])))
    if float(booking.get("discount", 0)) > 0:
        rows.append(("Discount", f"-{money(booking['discount'])}"))
    rows.append(("Payment Method", booking.get("payment_method", "Cash")))
    rows.append(("Paid / Deposit", money(booking.get("deposit", 0))))
    rows.append(("Balance Due", money(booking_balance(booking))))
    if booking.get("status") == "Cancelled" and booking.get("cancel_reason"):
        rows.append(("Cancel Reason", booking["cancel_reason"]))
    return rows


def receipt_text(booking):
    lines = [HOTEL_NAME.upper(), "OFFICIAL RECEIPT", "=" * 48]
    for label, value in receipt_rows(booking):
        lines.append(f"{label:<24}{value}")
    lines += [
        "-" * 48,
        f"{'TOTAL':<24}{money(booking_total(booking))}",
        "=" * 48,
        f"Thank you for choosing {HOTEL_NAME}.",
    ]
    return "\n".join(lines)


def parse_nonneg(value, field_name):
    raw = (value or "").strip()
    if not raw:
        return 0.0
    try:
        num = float(raw)
    except ValueError:
        raise ValueError(f"Enter a valid amount for {field_name}.")
    if num < 0:
        raise ValueError(f"{field_name} cannot be negative.")
    return round(num, 2)


def build_app_icon():
    if ICON_PATH.exists():
        icon = QIcon(str(ICON_PATH))
        if not icon.isNull():
            return icon

    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(ACCENT))
        radius = size * 0.22
        p.drawRoundedRect(QRectF(0, 0, size, size), radius, radius)
        p.setPen(QColor("#FFFFFF"))
        font = QFont("Segoe UI")
        font.setBold(True)
        font.setPixelSize(max(6, int(size * 0.46)))
        p.setFont(font)
        p.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, "IH")
        p.end()
        icon.addPixmap(pm)
    return icon


def nav_icon(name, color):
    size, scale = 20, 2
    pm = QPixmap(size * scale, size * scale)
    pm.fill(Qt.GlobalColor.transparent)
    pm.setDevicePixelRatio(scale)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color))
    pen.setWidthF(1.7)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    if name == "dashboard":
        for x, y in ((3, 3), (11, 3), (3, 11), (11, 11)):
            p.drawRoundedRect(QRectF(x, y, 6, 6), 1.5, 1.5)
    elif name == "calendar":
        p.drawRoundedRect(QRectF(3, 4.5, 14, 12.5), 2, 2)
        p.drawLine(QPointF(3, 8.5), QPointF(17, 8.5))
        p.drawLine(QPointF(7, 2.5), QPointF(7, 6))
        p.drawLine(QPointF(13, 2.5), QPointF(13, 6))
    elif name == "checkin":
        p.drawLine(QPointF(10, 4), QPointF(10, 16))
        p.drawLine(QPointF(4, 10), QPointF(16, 10))
    elif name == "reservations":
        p.drawPolygon(QPolygonF([
            QPointF(5, 3), QPointF(15, 3), QPointF(15, 17), QPointF(10, 13), QPointF(5, 17),
        ]))
    elif name == "bookings":
        for y in (5, 10, 15):
            p.drawLine(QPointF(8, y), QPointF(17, y))
            p.drawEllipse(QPointF(3.8, y), 0.8, 0.8)
    elif name == "rooms":
        p.drawRoundedRect(QRectF(4, 3, 12, 14), 1.5, 1.5)
        p.drawEllipse(QPointF(12.5, 10), 0.9, 0.9)
    elif name == "history":
        p.drawEllipse(QRectF(3, 3, 14, 14))
        p.drawLine(QPointF(10, 6), QPointF(10, 10))
        p.drawLine(QPointF(10, 10), QPointF(13, 12))
    p.end()
    return QIcon(pm)


APP_QSS = f"""
QMainWindow, QDialog {{
    background-color: {BG};
    color: {TEXT};
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}}
QFrame#sidebar {{
    background-color: {SIDEBAR};
    border: none;
    border-right: 1px solid {BORDER};
}}
QFrame#card {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 14px;
}}
QFrame#subcard {{
    background-color: {SURFACE_ALT};
    border: 1px solid {BORDER};
    border-radius: 10px;
}}
QLabel {{
    color: {TEXT};
    background: transparent;
}}
QLineEdit, QComboBox {{
    background-color: {SURFACE_ALT};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 8px 12px;
    font-size: 13px;
    min-height: 20px;
}}
QLineEdit:focus, QComboBox:focus {{
    border: 1px solid {ACCENT};
}}
QComboBox::drop-down {{
    border: none;
    width: 24px;
}}
QComboBox QAbstractItemView {{
    background-color: {SURFACE_ALT};
    color: {TEXT};
    selection-background-color: {ACCENT};
    border: 1px solid {BORDER};
}}
QPushButton {{
    background-color: {SURFACE_ALT};
    color: {TEXT};
    border-radius: 8px;
    padding: 9px 16px;
    font-weight: 600;
    font-size: 13px;
    border: none;
}}
QPushButton[kind="primary"] {{
    background-color: {ACCENT};
    color: #FFFFFF;
}}
QPushButton[kind="primary"]:hover {{
    background-color: #C70812;
}}
QPushButton[kind="secondary"] {{
    background-color: {SURFACE_ALT};
    color: {TEXT};
    border: 1px solid {BORDER};
}}
QPushButton[kind="secondary"]:hover {{
    background-color: #2E2E34;
}}
QPushButton[kind="danger"] {{
    background-color: {rgba(DANGER, 0.2)};
    color: {DANGER};
}}
QPushButton[kind="danger"]:hover {{
    background-color: {rgba(DANGER, 0.32)};
}}
QPushButton[kind="success"] {{
    background-color: {rgba(SUCCESS, 0.2)};
    color: {SUCCESS};
}}
QPushButton[kind="success"]:hover {{
    background-color: {rgba(SUCCESS, 0.32)};
}}
QPushButton[kind="info"] {{
    background-color: {rgba(INFO, 0.2)};
    color: {INFO};
}}
QPushButton[kind="info"]:hover {{
    background-color: {rgba(INFO, 0.32)};
}}
QPushButton[kind="warn"] {{
    background-color: {rgba(WARN, 0.2)};
    color: {WARN};
}}
QPushButton[kind="warn"]:hover {{
    background-color: {rgba(WARN, 0.32)};
}}
QMessageBox QPushButton {{
    min-width: 80px;
    border: 1px solid {BORDER};
}}
QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollBar:vertical {{
    background: {BG};
    width: 8px;
    border-radius: 4px;
}}
QScrollBar::handle:vertical {{
    background: {BORDER};
    border-radius: 4px;
    min-height: 24px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QToolTip {{
    background-color: {SURFACE_ALT};
    color: {TEXT};
    border: 1px solid {BORDER};
    padding: 4px 8px;
}}
QStatusBar {{
    background-color: {SIDEBAR};
    color: {TEXT};
    border-top: 1px solid {BORDER};
}}
"""


class ClickableFrame(QFrame):
    def __init__(self, on_click=None, parent=None):
        super().__init__(parent)
        self._on_click = on_click
        if on_click:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event):
        if self._on_click and event.button() == Qt.MouseButton.LeftButton:
            self._on_click()
        super().mousePressEvent(event)


def make_label(text, size=13, color=TEXT, weight=None, align=None, wrap=False):
    lbl = QLabel(str(text))
    font = QFont()
    font.setPointSize(size)
    if weight == "bold":
        font.setWeight(QFont.Weight.Bold)
    elif weight == "semibold":
        font.setWeight(QFont.Weight.DemiBold)
    elif weight == "medium":
        font.setWeight(QFont.Weight.Medium)
    lbl.setFont(font)
    lbl.setStyleSheet(f"color: {color}; background: transparent;")
    if align:
        lbl.setAlignment(align)
    if wrap:
        lbl.setWordWrap(True)
    return lbl


def make_card(object_name="card", padding_px=20):
    frame = QFrame()
    frame.setObjectName(object_name)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(padding_px, padding_px, padding_px, padding_px)
    layout.setSpacing(10)
    return frame, layout


def make_divider():
    line = QFrame()
    line.setFrameShape(QFrame.Shape.HLine)
    line.setFixedHeight(1)
    line.setStyleSheet(f"background-color: {BORDER}; border: none;")
    return line


def make_badge(text, color, width=None):
    lbl = make_label(text, 10, color, "semibold")
    lbl.setStyleSheet(
        f"color: {color}; background-color: {rgba(color, 0.16)}; "
        f"border-radius: 10px; padding: 3px 10px;"
    )
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    if width:
        lbl.setFixedWidth(width)
        lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    else:
        lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return lbl


def make_button(text, on_click, kind="primary", small=False):
    btn = QPushButton(text)
    btn.setProperty("kind", kind)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    if small:
        btn.setStyleSheet("padding: 6px 12px; font-size: 12px;")
    btn.clicked.connect(lambda _=False: on_click())
    return btn


def make_combo(options, value=None, on_change=None, min_width=None):
    cb = QComboBox()
    for key, text in options:
        cb.addItem(text, key)
    if value is not None:
        idx = cb.findData(value)
        if idx >= 0:
            cb.setCurrentIndex(idx)
    if min_width:
        cb.setMinimumWidth(min_width)
    if on_change:
        cb.currentIndexChanged.connect(lambda _idx: on_change())
    return cb


def make_input(placeholder="", value="", on_change=None, min_width=None):
    le = QLineEdit()
    le.setPlaceholderText(placeholder)
    if value:
        le.setText(str(value))
    if min_width:
        le.setMinimumWidth(min_width)
    if on_change:
        le.textChanged.connect(lambda _txt: on_change())
    return le


def labeled_widget(label_text, widget):
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    lay.addWidget(make_label(label_text, 11, MUTED, "medium"))
    lay.addWidget(widget)
    return box


def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().deleteLater()
        elif item.layout():
            clear_layout(item.layout())


def make_scroll_area(inner_widget):
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.viewport().setAutoFillBackground(False)
    inner_widget.setAutoFillBackground(False)
    scroll.setWidget(inner_widget)
    return scroll


def make_page_header(title, subtitle=None, actions=None):
    row = QHBoxLayout()
    left = QVBoxLayout()
    left.setSpacing(2)
    left.addWidget(make_label(title, 20, TEXT, "bold"))
    if subtitle:
        left.addWidget(make_label(subtitle, 11, MUTED))
    row.addLayout(left)
    row.addStretch()
    if actions:
        for btn in actions:
            row.addWidget(btn, 0, Qt.AlignmentFlag.AlignVCenter)
    return row


def make_stat_card(label, value, color):
    frame, lay = make_card(padding_px=18)
    inner = QHBoxLayout()
    inner.setSpacing(14)

    dot = QFrame()
    dot.setFixedSize(44, 44)
    dot.setStyleSheet(f"background-color: {rgba(color, 0.16)}; border-radius: 10px; border: 1px solid {rgba(color, 0.4)};")
    dot_lay = QVBoxLayout(dot)
    dot_lay.setContentsMargins(0, 0, 0, 0)
    dot_lay.addWidget(make_label("●", 16, color, "bold", Qt.AlignmentFlag.AlignCenter))

    txt = QVBoxLayout()
    txt.setSpacing(2)
    txt.addWidget(make_label(label, 11, MUTED))
    txt.addWidget(make_label(value, 18, TEXT, "bold"))

    inner.addWidget(dot, 0, Qt.AlignmentFlag.AlignVCenter)
    inner.addLayout(txt)
    inner.addStretch()
    lay.addLayout(inner)
    return frame


def make_empty_state(title, subtitle):
    frame, lay = make_card(padding_px=40)
    lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lay.addWidget(make_label(title, 15, TEXT, "semibold", Qt.AlignmentFlag.AlignCenter))
    lay.addWidget(make_label(subtitle, 11, MUTED, align=Qt.AlignmentFlag.AlignCenter))
    return frame


class ReceiptDialog(QDialog):
    def __init__(self, booking, notify_fn, parent=None):
        super().__init__(parent)
        self.booking = booking
        self.notify = notify_fn
        self.setWindowTitle("Guest Receipt")
        self.setMinimumWidth(460)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 22, 22, 22)
        root.setSpacing(10)

        root.addWidget(make_label(HOTEL_NAME.upper(), 16, ACCENT, "bold", Qt.AlignmentFlag.AlignCenter))
        root.addWidget(make_label("Official Receipt", 11, MUTED, align=Qt.AlignmentFlag.AlignCenter))
        root.addWidget(make_divider())

        scroll_content = QWidget()
        s_lay = QVBoxLayout(scroll_content)
        s_lay.setContentsMargins(0, 4, 4, 4)
        s_lay.setSpacing(7)
        for label, value in receipt_rows(booking):
            row = QHBoxLayout()
            row.addWidget(make_label(label, 11, MUTED))
            row.addStretch()
            row.addWidget(make_label(value, 11, TEXT, "medium"))
            s_lay.addLayout(row)
        s_lay.addStretch()

        scroll = make_scroll_area(scroll_content)
        scroll.setMaximumHeight(360)
        root.addWidget(scroll)

        root.addWidget(make_divider())
        tot_row = QHBoxLayout()
        tot_row.addWidget(make_label("TOTAL", 13, TEXT, "bold"))
        tot_row.addStretch()
        tot_row.addWidget(make_label(money(booking_total(booking)), 18, SUCCESS, "bold"))
        root.addLayout(tot_row)

        root.addWidget(make_label(f"Thank you for choosing {HOTEL_NAME}.", 10, MUTED, align=Qt.AlignmentFlag.AlignCenter))

        btns = QHBoxLayout()
        btns.addStretch()
        btns.addWidget(make_button("Save as File", self.save_file, "secondary", small=True))
        btns.addWidget(make_button("Close", self.accept, "primary", small=True))
        root.addLayout(btns)

    def save_file(self):
        try:
            RECEIPT_DIR.mkdir(exist_ok=True)
            path = RECEIPT_DIR / f"{receipt_number(self.booking)}.txt"
            path.write_text(receipt_text(self.booking), encoding="utf-8")
            self.notify(f"Receipt saved to {path}")
            QMessageBox.information(self, "Receipt Saved", f"Saved receipt to:\n{path}")
        except OSError as ex:
            logger.error("Could not save receipt: %s", ex)
            QMessageBox.critical(self, "Error", "Could not save the receipt file.")


class CheckoutDialog(QDialog):
    def __init__(self, booking, parent=None):
        super().__init__(parent)
        self.booking = booking
        self.setWindowTitle("Settle & Check Out")
        self.setMinimumWidth(460)
        self.setModal(True)

        overdue_mins, suggested_ot = compute_overtime(booking)
        ot_label = f"Overtime fee ({overdue_mins}m overdue)" if overdue_mins > OVERTIME_GRACE_MINUTES else "Overtime fee (PHP)"

        self.ot_input = make_input("0", f"{suggested_ot:g}", self.refresh)
        self.extra_input = make_input("0", f"{float(booking.get('extra_charges', 0)):g}", self.refresh)
        self.disc_input = make_input("0", f"{float(booking.get('discount', 0)):g}", self.refresh)
        self.pay_combo = make_combo([(m, m) for m in PAYMENT_METHODS], booking.get("payment_method", "Cash"))
        self.paid_input = make_input("0", "", self.refresh)

        self.total_lbl = make_label("", 16, SUCCESS, "bold")
        self.bal_lbl = make_label("", 11, WARN, "semibold")
        self.err_lbl = make_label("", 11, DANGER, wrap=True)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 22, 22, 22)
        root.setSpacing(12)

        root.addWidget(make_label(
            f"Guest: {booking['name']}  |  Room {booking['room_number']} ({booking['room_type']})",
            11, MUTED
        ))
        root.addWidget(make_label(f"Base room charge: {money(booking['price'])}", 12, TEXT, "medium"))

        r1 = QHBoxLayout()
        r1.setSpacing(12)
        r1.addWidget(labeled_widget(ot_label, self.ot_input))
        r1.addWidget(labeled_widget("Extra charges (PHP)", self.extra_input))
        root.addLayout(r1)

        r2 = QHBoxLayout()
        r2.setSpacing(12)
        r2.addWidget(labeled_widget("Discount (PHP)", self.disc_input))
        r2.addWidget(labeled_widget("Payment method", self.pay_combo))
        root.addLayout(r2)

        root.addWidget(labeled_widget("Total paid / deposit (PHP)", self.paid_input))
        root.addWidget(make_divider())

        tot_row = QHBoxLayout()
        tot_row.addWidget(make_label("FINAL TOTAL", 12, TEXT, "semibold"))
        tot_row.addStretch()
        tot_row.addWidget(self.total_lbl)
        root.addLayout(tot_row)

        root.addWidget(self.bal_lbl)
        root.addWidget(self.err_lbl)

        btns = QHBoxLayout()
        btns.addStretch()
        btns.addWidget(make_button("Cancel", self.reject, "secondary", small=True))
        btns.addWidget(make_button("Confirm Check Out", self.submit, "primary", small=True))
        root.addLayout(btns)

        self.refresh(init=True)

    def refresh(self, init=False):
        try:
            ot = parse_nonneg(self.ot_input.text(), "Overtime")
            ex = parse_nonneg(self.extra_input.text(), "Extra charges")
            dc = parse_nonneg(self.disc_input.text(), "Discount")
        except ValueError:
            return
        tot = calc_total(self.booking["price"], ex, ot, dc)
        if init:
            self.paid_input.blockSignals(True)
            self.paid_input.setText(f"{tot:g}")
            self.paid_input.blockSignals(False)
        try:
            paid = parse_nonneg(self.paid_input.text(), "Paid")
        except ValueError:
            paid = 0.0
        bal = max(0.0, tot - paid)
        self.total_lbl.setText(money(tot))
        self.bal_lbl.setText(f"Previous deposit: {money(self.booking.get('deposit', 0))}  |  Balance: {money(bal)}")

    def submit(self):
        self.err_lbl.setText("")
        try:
            ot = parse_nonneg(self.ot_input.text(), "Overtime fee")
            ex = parse_nonneg(self.extra_input.text(), "Extra charges")
            dc = parse_nonneg(self.disc_input.text(), "Discount")
            paid = parse_nonneg(self.paid_input.text(), "Paid amount")
            checkout_booking(
                self.booking["id"],
                ot,
                ex,
                dc,
                self.pay_combo.currentData(),
                paid,
            )
        except ValueError as ex_err:
            self.err_lbl.setText(str(ex_err))
            return
        except sqlite3.Error as ex_err:
            logger.error("Check-out failed: %s", ex_err)
            QMessageBox.critical(self, "Database Error", "Could not complete check-out.")
            return
        self.accept()


class ExtendDialog(QDialog):
    def __init__(self, booking, parent=None):
        super().__init__(parent)
        self.booking = booking
        self.setWindowTitle("Extend Stay")
        self.setMinimumWidth(420)
        self.setModal(True)

        self.hours_combo = make_combo(
            [(h, f"+{h} hours") for h in [1, 2, 3, 6, 10, 12, 24, 48, 72]],
            value=3,
            on_change=self.on_hours_changed,
        )
        self.fee_input = make_input("0", f"{extension_rate(booking['room_type'], 3):g}")
        self.new_co_lbl = make_label("", 11, INFO, "medium")
        self.err_lbl = make_label("", 11, DANGER, wrap=True)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 22, 22, 22)
        root.setSpacing(12)

        root.addWidget(make_label(
            f"{booking['name']}  -  Room {booking['room_number']} ({booking['room_type']})",
            11, MUTED
        ))

        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(labeled_widget("Extend by", self.hours_combo))
        row.addWidget(labeled_widget("Extension charge (PHP)", self.fee_input))
        root.addLayout(row)

        root.addWidget(self.new_co_lbl)
        root.addWidget(self.err_lbl)

        btns = QHBoxLayout()
        btns.addStretch()
        btns.addWidget(make_button("Cancel", self.reject, "secondary", small=True))
        btns.addWidget(make_button("Apply Extension", self.submit, "primary", small=True))
        root.addLayout(btns)

        self.update_preview()

    def on_hours_changed(self):
        hrs = int(self.hours_combo.currentData())
        self.fee_input.setText(f"{extension_rate(self.booking['room_type'], hrs):g}")
        self.update_preview()

    def update_preview(self):
        hrs = int(self.hours_combo.currentData())
        co = checkout_dt(self.booking)
        if co:
            self.new_co_lbl.setText(f"New check-out: {fmt_dt(co + datetime.timedelta(hours=hrs))}")

    def submit(self):
        self.err_lbl.setText("")
        try:
            hrs = int(self.hours_combo.currentData())
            fee = parse_nonneg(self.fee_input.text(), "Extension charge")
            extend_booking(self.booking["id"], hrs, fee)
        except ValueError as ex:
            self.err_lbl.setText(str(ex))
            return
        except sqlite3.Error as ex:
            logger.error("Extend failed: %s", ex)
            QMessageBox.critical(self, "Database Error", "Could not extend stay.")
            return
        self.accept()


class EditBookingDialog(QDialog):
    def __init__(self, booking, parent=None):
        super().__init__(parent)
        self.booking = booking
        self.setWindowTitle("Edit Booking / Transfer Room")
        self.setMinimumWidth(520)
        self.setModal(True)

        all_rooms = list_rooms()
        room_opts = []
        for r in all_rooms:
            if r["number"] == booking["room_number"] or booking["status"] == "Reserved" or r["status"] == "Available":
                room_opts.append((r["number"], f"Room {r['number']} - {r['type']} ({r['status']})"))

        self.name_input = make_input("Guest full name", booking["name"])
        self.phone_input = make_input("Phone number", booking["phone"])
        self.id_combo = make_combo([(i, i) for i in ID_TYPES], booking["id_type"])
        self.room_combo = make_combo(room_opts, booking["room_number"])
        self.pay_combo = make_combo([(m, m) for m in PAYMENT_METHODS], booking.get("payment_method", "Cash"))
        self.dep_input = make_input("0", f"{float(booking.get('deposit', 0)):g}")
        self.extra_input = make_input("0", f"{float(booking.get('extra_charges', 0)):g}")
        self.disc_input = make_input("0", f"{float(booking.get('discount', 0)):g}")
        self.notes_input = make_input("e.g. Extra towel, minibar", booking.get("extra_notes", ""))
        self.err_lbl = make_label("", 11, DANGER, wrap=True)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 22, 22, 22)
        root.setSpacing(12)

        r1 = QHBoxLayout()
        r1.setSpacing(12)
        r1.addWidget(labeled_widget("Guest name", self.name_input))
        r1.addWidget(labeled_widget("Phone number", self.phone_input))
        root.addLayout(r1)

        r2 = QHBoxLayout()
        r2.setSpacing(12)
        r2.addWidget(labeled_widget("ID type", self.id_combo))
        r2.addWidget(labeled_widget("Room (Transfer)", self.room_combo))
        root.addLayout(r2)

        r3 = QHBoxLayout()
        r3.setSpacing(12)
        r3.addWidget(labeled_widget("Payment method", self.pay_combo))
        r3.addWidget(labeled_widget("Deposit / Paid (PHP)", self.dep_input))
        root.addLayout(r3)

        r4 = QHBoxLayout()
        r4.setSpacing(12)
        r4.addWidget(labeled_widget("Extra charges (PHP)", self.extra_input))
        r4.addWidget(labeled_widget("Discount (PHP)", self.disc_input))
        root.addLayout(r4)

        root.addWidget(labeled_widget("Extra charge notes", self.notes_input))
        root.addWidget(self.err_lbl)

        btns = QHBoxLayout()
        btns.addStretch()
        btns.addWidget(make_button("Cancel", self.reject, "secondary", small=True))
        btns.addWidget(make_button("Save Changes", self.submit, "primary", small=True))
        root.addLayout(btns)

    def submit(self):
        self.err_lbl.setText("")
        guest = self.name_input.text().strip()
        if len(guest) < 2:
            self.err_lbl.setText("Enter guest's full name.")
            return
        digits = re.sub(r"[\s\-+()]", "", self.phone_input.text())
        if not digits.isdigit() or not 7 <= len(digits) <= 13:
            self.err_lbl.setText("Enter a valid phone number.")
            return
        try:
            dep = parse_nonneg(self.dep_input.text(), "Deposit")
            ex = parse_nonneg(self.extra_input.text(), "Extra charges")
            dc = parse_nonneg(self.disc_input.text(), "Discount")
            update_booking_details(
                self.booking["id"],
                guest,
                self.phone_input.text().strip(),
                self.id_combo.currentData(),
                self.room_combo.currentData(),
                self.pay_combo.currentData(),
                dep,
                dc,
                ex,
                self.notes_input.text().strip(),
            )
        except ValueError as vex:
            self.err_lbl.setText(str(vex))
            return
        except sqlite3.Error as ex:
            logger.error("Update failed: %s", ex)
            QMessageBox.critical(self, "Database Error", "Could not update booking.")
            return
        self.accept()


class CancelBookingDialog(QDialog):
    def __init__(self, booking, parent=None):
        super().__init__(parent)
        self.booking = booking
        self.setWindowTitle("Cancel / Void Booking")
        self.setMinimumWidth(420)
        self.setModal(True)

        self.reason_input = make_input("e.g. No-show, guest cancelled, wrong entry")

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 22, 22, 22)
        root.setSpacing(12)

        root.addWidget(make_label(
            f"Cancel {booking['name']}'s booking for Room {booking['room_number']}?\n"
            "This will not count toward revenue.",
            12, TEXT, wrap=True
        ))
        root.addWidget(labeled_widget("Reason (optional)", self.reason_input))

        btns = QHBoxLayout()
        btns.addStretch()
        btns.addWidget(make_button("Keep Booking", self.reject, "secondary", small=True))
        btns.addWidget(make_button("Confirm Cancel", self.submit, "danger", small=True))
        root.addLayout(btns)

    def submit(self):
        try:
            cancel_booking(self.booking["id"], self.reason_input.text())
        except ValueError as ex:
            QMessageBox.warning(self, "Cannot Cancel", str(ex))
            return
        except sqlite3.Error as ex:
            logger.error("Cancel failed: %s", ex)
            QMessageBox.critical(self, "Database Error", "Could not cancel booking.")
            return
        self.accept()


class HotelWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Infrequent's Hotel Management System")
        self.setWindowIcon(QApplication.windowIcon())
        self.setMinimumSize(1100, 700)

        screen = self.screen() or QApplication.primaryScreen()
        avail = screen.availableGeometry()
        self.resize(min(1360, avail.width() - 40), min(860, avail.height() - 40))
        self.move(avail.center() - self.rect().center())

        init_db()
        self.current_view = "dashboard"
        self.nav_buttons = {}

        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(250)
        sb_lay = QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(20, 22, 20, 20)
        sb_lay.setSpacing(16)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(12)
        logo = QLabel()
        logo.setFixedSize(42, 42)
        logo.setScaledContents(True)
        logo.setPixmap(QApplication.windowIcon().pixmap(QSize(84, 84)))
        brand_txt = QVBoxLayout()
        brand_txt.setSpacing(0)
        brand_txt.addWidget(make_label("INFREQUENT'S", 13, TEXT, "bold"))
        brand_txt.addWidget(make_label("Hotel Management", 10, MUTED))
        brand_row.addWidget(logo, 0, Qt.AlignmentFlag.AlignVCenter)
        brand_row.addLayout(brand_txt)
        brand_row.addStretch()
        sb_lay.addLayout(brand_row)

        self.nav_items = [
            ("dashboard", "Dashboard"),
            ("calendar", "Calendar"),
            ("checkin", "Check-In / Reserve"),
            ("reservations", "Reservations"),
            ("bookings", "Current Bookings"),
            ("rooms", "Rooms"),
            ("history", "History"),
        ]

        nav_box = QVBoxLayout()
        nav_box.setSpacing(4)
        for key, label in self.nav_items:
            btn = QPushButton("  " + label)
            btn.setIconSize(QSize(20, 20))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=key: self.set_view(k))
            self.nav_buttons[key] = btn
            nav_box.addWidget(btn)
        sb_lay.addLayout(nav_box)
        sb_lay.addStretch()
        sb_lay.addWidget(make_label(datetime.date.today().strftime("%A, %b %d, %Y"), 10, MUTED))

        self.content_host = QWidget()
        self.content_layout = QVBoxLayout(self.content_host)
        self.content_layout.setContentsMargins(28, 28, 28, 28)

        root.addWidget(sidebar)
        root.addWidget(self.content_host, stretch=1)

        self.set_view("dashboard")

        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self.auto_refresh)
        self.refresh_timer.start(60_000)

    def auto_refresh(self):
        if QApplication.activeModalWidget() is not None:
            return
        if self.current_view in ("dashboard", "rooms"):
            self.set_view(self.current_view)

    def notify(self, message):
        self.statusBar().showMessage(message, 5000)

    def update_nav_styles(self, active_key):
        for key, btn in self.nav_buttons.items():
            if key == active_key:
                btn.setIcon(nav_icon(key, ACCENT))
                btn.setStyleSheet(
                    f"text-align: left; padding: 11px 14px; border-radius: 10px; "
                    f"background-color: {rgba(ACCENT, 0.14)}; color: {TEXT}; font-weight: 600;"
                )
            else:
                btn.setIcon(nav_icon(key, MUTED))
                btn.setStyleSheet(
                    f"QPushButton {{ text-align: left; padding: 11px 14px; border-radius: 10px; "
                    f"background-color: transparent; color: {MUTED}; font-weight: 500; }}"
                    f"QPushButton:hover {{ background-color: {rgba('#FFFFFF', 0.05)}; color: {TEXT}; }}"
                )

    def set_view(self, key, **kwargs):
        self.current_view = key
        self.update_nav_styles(key)
        clear_layout(self.content_layout)
        try:
            if key == "dashboard":
                widget = self.build_dashboard()
            elif key == "calendar":
                widget = self.build_calendar()
            elif key == "checkin":
                widget = self.build_checkin(**kwargs)
            elif key == "reservations":
                widget = self.build_bookings(mode="reserved")
            elif key == "bookings":
                widget = self.build_bookings(mode="active")
            elif key == "rooms":
                widget = self.build_rooms()
            elif key == "history":
                widget = self.build_bookings(mode="history")
            else:
                widget = make_empty_state("Unknown View", "This page does not exist.")
        except Exception as ex:
            logger.exception("Failed to open view %s", key)
            widget = make_empty_state("Something went wrong", str(ex))
        self.content_layout.addWidget(widget)


    def show_receipt(self, booking):
        ReceiptDialog(booking, self.notify, self).exec()

    def handle_checkout(self, booking):
        dlg = CheckoutDialog(booking, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.set_view(self.current_view)
            updated = get_booking(booking["id"])
            if updated:
                self.show_receipt(updated)

    def handle_extend(self, booking):
        dlg = ExtendDialog(booking, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.notify("Stay extended.")
            self.set_view(self.current_view)

    def handle_edit(self, booking):
        dlg = EditBookingDialog(booking, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.notify("Booking updated.")
            self.set_view(self.current_view)

    def handle_cancel(self, booking):
        dlg = CancelBookingDialog(booking, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.notify("Booking cancelled and room freed.")
            self.set_view(self.current_view)

    def handle_checkin_reservation(self, booking):
        try:
            checkin_reservation(booking["id"])
        except ValueError as ex:
            QMessageBox.warning(self, "Cannot Check In", str(ex))
            return
        except sqlite3.Error as ex:
            logger.error("Reservation check-in failed: %s", ex)
            QMessageBox.critical(self, "Database Error", "Could not check in reservation.")
            return
        self.notify(f"{booking['name']} checked in to Room {booking['room_number']}.")
        self.set_view("bookings")


    def build_dashboard(self):
        stats = get_stats()
        today_str = datetime.date.today().strftime("%A, %B %d, %Y")

        container = QWidget()
        lay = QVBoxLayout(container)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(20)

        lay.addLayout(make_page_header("Dashboard", today_str))

        stat_row = QHBoxLayout()
        stat_row.setSpacing(14)
        stat_row.addWidget(make_stat_card("Available Rooms", str(stats["available"]), SUCCESS))
        stat_row.addWidget(make_stat_card("Occupied Rooms", str(stats["occupied"]), ACCENT))
        stat_row.addWidget(make_stat_card("Active / Reserved", f"{stats['active']} / {stats['reserved']}", INFO))
        stat_row.addWidget(make_stat_card("Booked Today", money(stats["revenue"]), WARN))
        lay.addLayout(stat_row)

        quick = QHBoxLayout()
        quick.setSpacing(10)
        quick.addWidget(make_button("New Check-In / Reserve", lambda: self.set_view("checkin"), "primary"))
        quick.addWidget(make_button("Occupancy Calendar", lambda: self.set_view("calendar"), "secondary"))
        quick.addWidget(make_button("Reservations", lambda: self.set_view("reservations"), "secondary"))
        quick.addWidget(make_button("Current Bookings", lambda: self.set_view("bookings"), "secondary"))
        quick.addWidget(make_button("Room Status", lambda: self.set_view("rooms"), "secondary"))
        quick.addStretch()
        lay.addLayout(quick)

        cols = QHBoxLayout()
        cols.setSpacing(16)

        att_card, att_lay = make_card()
        att_lay.addWidget(make_label("Upcoming check-outs", 13, TEXT, "semibold"))
        att_lay.addWidget(make_label("Active bookings ordered by scheduled check-out", 11, MUTED))

        active = list_bookings("Active")
        active.sort(key=lambda b: checkout_dt(b) or datetime.datetime.max)
        if not active:
            att_lay.addWidget(make_label("No active bookings right now.", 11, MUTED))
        else:
            for b in active[:6]:
                label, color = booking_state(b)
                row = QHBoxLayout()
                r_lbl = make_label(f"Room {b['room_number']}", 12, TEXT, "semibold")
                r_lbl.setFixedWidth(90)
                row.addWidget(r_lbl)
                row.addWidget(make_label(b["name"], 12, TEXT), stretch=1)
                t_lbl = make_label(time_left(b), 11, MUTED, align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                t_lbl.setMinimumWidth(110)
                row.addWidget(t_lbl)
                row.addWidget(make_badge(label, color, BADGE_WIDTH))
                att_lay.addLayout(row)
                att_lay.addWidget(make_divider())
        att_lay.addStretch()

        rate_card, rate_lay = make_card()
        rate_lay.addWidget(make_label("Rate card", 13, TEXT, "semibold"))
        rate_lay.addWidget(make_label("Prices in PHP  |  Overtime: PHP 100 / 170 / 270 per hr", 11, MUTED))

        grid = QGridLayout()
        grid.setSpacing(10)
        for c in range(len(DURATIONS) + 1):
            grid.setColumnStretch(c, 1)
        grid.addWidget(make_label("Type", 11, MUTED, "semibold"), 0, 0)
        for col_i, d in enumerate(DURATIONS, start=1):
            grid.addWidget(make_label(f"{d}h", 11, MUTED, "semibold"), 0, col_i)
        for row_i, rt in enumerate(ROOM_TYPES, start=1):
            grid.addWidget(make_label(rt, 12, TEXT, "semibold"), row_i, 0)
            for col_i, d in enumerate(DURATIONS, start=1):
                grid.addWidget(make_label(f"{PRICING_PHP[rt][d]:,}", 12, TEXT), row_i, col_i)
        rate_lay.addLayout(grid)
        rate_lay.addStretch()

        cols.addWidget(att_card, 3)
        cols.addWidget(rate_card, 2)
        lay.addLayout(cols)
        lay.addStretch()

        return make_scroll_area(container)

    def build_calendar(self):
        today = datetime.date.today()
        cal_state = {"year": today.year, "month": today.month, "selected": today}
        all_rooms = list_rooms()

        outer = QWidget()
        outer_lay = QVBoxLayout(outer)
        outer_lay.setContentsMargins(0, 0, 0, 0)
        outer_lay.setSpacing(16)

        outer_lay.addLayout(make_page_header(
            "Occupancy Calendar",
            "Click any date to inspect occupied rooms, check-out times, and upcoming reservations",
            [make_button("New Check-In / Reserve", lambda: self.set_view("checkin"), "primary")],
        ))

        split = QHBoxLayout()
        split.setSpacing(16)

        cal_card, cal_lay = make_card(padding_px=18)
        month_lbl = make_label("", 15, TEXT, "bold", Qt.AlignmentFlag.AlignCenter)
        month_lbl.setFixedWidth(170)
        room_filter = make_combo(
            [("ALL", "All Rooms")] + [(r["number"], f"Room {r['number']} ({r['type']})") for r in all_rooms],
            value="ALL",
            min_width=200,
        )

        nav_row = QHBoxLayout()
        nav_row.setSpacing(8)
        prev_btn = make_button("<", lambda: shift_month(-1), "secondary", small=True)
        next_btn = make_button(">", lambda: shift_month(1), "secondary", small=True)
        today_btn = make_button("Today", lambda: jump_today(), "secondary", small=True)
        nav_row.addWidget(prev_btn)
        nav_row.addWidget(month_lbl)
        nav_row.addWidget(next_btn)
        nav_row.addWidget(today_btn)
        nav_row.addStretch()
        nav_row.addWidget(room_filter)
        cal_lay.addLayout(nav_row)

        legend = QHBoxLayout()
        legend.setSpacing(8)
        legend.addWidget(make_badge("Active / Occupied", SUCCESS))
        legend.addWidget(make_badge("Ending Soon", WARN))
        legend.addWidget(make_badge("Overdue", DANGER))
        legend.addWidget(make_badge("Reserved", INFO))
        legend.addStretch()
        cal_lay.addLayout(legend)

        grid_host = QWidget()
        cal_grid = QGridLayout(grid_host)
        cal_grid.setContentsMargins(0, 0, 0, 0)
        cal_grid.setSpacing(6)
        for c in range(7):
            cal_grid.setColumnStretch(c, 1)
        cal_lay.addWidget(grid_host, stretch=1)

        day_card, day_lay = make_card(padding_px=18)
        day_header = make_label("", 14, TEXT, "semibold")
        day_sub = make_label("", 11, MUTED)
        day_lay.addWidget(day_header)
        day_lay.addWidget(day_sub)
        day_lay.addWidget(make_divider())

        day_list_host = QWidget()
        day_list_lay = QVBoxLayout(day_list_host)
        day_list_lay.setContentsMargins(0, 0, 6, 0)
        day_list_lay.setSpacing(10)
        day_lay.addWidget(make_scroll_area(day_list_host), stretch=1)

        def shift_month(delta):
            m = cal_state["month"] + delta
            y = cal_state["year"]
            if m < 1:
                m, y = 12, y - 1
            elif m > 12:
                m, y = 1, y + 1
            cal_state["year"], cal_state["month"] = y, m
            render_calendar()

        def jump_today():
            cal_state["year"], cal_state["month"], cal_state["selected"] = today.year, today.month, today
            render_calendar()

        def select_day(day):
            cal_state["selected"] = day
            if day.year != cal_state["year"] or day.month != cal_state["month"]:
                cal_state["year"], cal_state["month"] = day.year, day.month
            render_calendar()

        def render_day_panel():
            clear_layout(day_list_lay)
            sel = cal_state["selected"]
            rf = None if room_filter.currentData() == "ALL" else room_filter.currentData()
            day_bks = bookings_on_date(sel, rf)

            by_room = {}
            for b in day_bks:
                by_room.setdefault(b["room_number"], []).append(b)

            rooms_to_show = [r for r in all_rooms if not rf or r["number"] == rf]
            occ_count = sum(1 for b in day_bks if b["status"] == "Active")
            res_count = sum(1 for b in day_bks if b["status"] == "Reserved")
            free_count = sum(1 for r in rooms_to_show if r["number"] not in by_room)

            day_header.setText(sel.strftime("%A, %B %d, %Y"))
            day_sub.setText(f"{occ_count} active  |  {res_count} reserved  |  {free_count} available")

            for r in rooms_to_show:
                r_bookings = by_room.get(r["number"], [])
                if not r_bookings:
                    box, box_lay = make_card("subcard", padding_px=12)
                    row = QHBoxLayout()
                    info_col = QVBoxLayout()
                    info_col.setSpacing(2)
                    info_col.addWidget(make_label(f"Room {r['number']} ({r['type']})", 12, TEXT, "semibold"))
                    info_col.addWidget(make_label("Available all day", 10, MUTED))
                    row.addLayout(info_col, stretch=1)
                    row.addWidget(make_badge("Available", SUCCESS), 0, Qt.AlignmentFlag.AlignVCenter)
                    row.addWidget(make_button(
                        "Reserve",
                        lambda num=r["number"], d=sel: self.set_view(
                            "checkin", room=num, mode="Reserved", date=d.strftime("%Y-%m-%d")
                        ),
                        "secondary",
                        small=True,
                    ), 0, Qt.AlignmentFlag.AlignVCenter)
                    box_lay.addLayout(row)
                    day_list_lay.addWidget(box)
                else:
                    for b in r_bookings:
                        st_label, st_color = booking_state(b)
                        co = checkout_dt(b)
                        until_txt = f"Until {fmt_dt(co)}"
                        if st_label == "Overdue":
                            until_txt = f"Overdue (was until {fmt_dt(co)})"

                        box = QFrame()
                        box.setStyleSheet(
                            f"QFrame {{ background-color: {rgba(st_color, 0.09)}; "
                            f"border: 1px solid {rgba(st_color, 0.4)}; border-radius: 10px; }}"
                        )
                        b_lay = QVBoxLayout(box)
                        b_lay.setContentsMargins(12, 10, 12, 10)
                        b_lay.setSpacing(4)

                        top = QHBoxLayout()
                        top.addWidget(make_label(f"Room {r['number']} ({r['type']})", 12, TEXT, "semibold"))
                        top.addStretch()
                        top.addWidget(make_badge(st_label, st_color))
                        b_lay.addLayout(top)

                        b_lay.addWidget(make_label(f"Guest: {b['name']} ({b['phone']})", 11, TEXT, "medium"))
                        b_lay.addWidget(make_label(f"From {fmt_dt(parse_dt(b['checkin']))}", 10, MUTED))
                        b_lay.addWidget(make_label(until_txt, 11, st_color, "semibold"))

                        act_row = QHBoxLayout()
                        act_row.setSpacing(6)
                        act_row.addWidget(make_button("Receipt", lambda bk=b: self.show_receipt(bk), "secondary", small=True))
                        act_row.addWidget(make_button("Extend", lambda bk=b: self.handle_extend(bk), "secondary", small=True))
                        if b["status"] == "Reserved":
                            act_row.addWidget(make_button("Check In", lambda bk=b: self.handle_checkin_reservation(bk), "success", small=True))
                        else:
                            act_row.addWidget(make_button("Check Out", lambda bk=b: self.handle_checkout(bk), "danger", small=True))
                        act_row.addStretch()
                        b_lay.addLayout(act_row)
                        day_list_lay.addWidget(box)

            day_list_lay.addStretch()

        def render_calendar():
            clear_layout(cal_grid)
            y, m = cal_state["year"], cal_state["month"]
            month_lbl.setText(datetime.date(y, m, 1).strftime("%B %Y"))
            rf = None if room_filter.currentData() == "ALL" else room_filter.currentData()
            weeks = calendar.Calendar(firstweekday=6).monthdatescalendar(y, m)

            for col_i, name in enumerate(["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"]):
                cal_grid.addWidget(make_label(name, 10, MUTED, "semibold", Qt.AlignmentFlag.AlignCenter), 0, col_i)

            for r_i in range(1, 7):
                cal_grid.setRowStretch(r_i, 1 if r_i <= len(weeks) else 0)

            for row_i, week in enumerate(weeks, start=1):
                for col_i, day in enumerate(week):
                    in_month = day.month == m
                    is_selected = day == cal_state["selected"]
                    is_today = day == today
                    day_bks = bookings_on_date(day, rf)

                    cell = ClickableFrame(lambda d=day: select_day(d))
                    cell.setMinimumHeight(72)
                    bg = SURFACE_ALT if in_month else BG
                    b_color = ACCENT if is_selected else (BORDER if in_month else "#25252A")
                    b_width = 2 if is_selected else 1
                    cell.setStyleSheet(
                        f"ClickableFrame {{ background-color: {bg}; border: {b_width}px solid {b_color}; border-radius: 8px; }}"
                    )
                    c_lay = QVBoxLayout(cell)
                    c_lay.setContentsMargins(7, 6, 7, 6)
                    c_lay.setSpacing(3)

                    top = QHBoxLayout()
                    top.addWidget(make_label(
                        str(day.day),
                        11,
                        ACCENT if is_today else (TEXT if in_month else MUTED),
                        "bold" if (is_today or is_selected) else "medium",
                    ))
                    top.addStretch()
                    if is_today:
                        top.addWidget(make_badge("Today", ACCENT))
                    c_lay.addLayout(top)

                    for b in day_bks[:2]:
                        _, st_color = booking_state(b)
                        co = checkout_dt(b)
                        end_hint = co.strftime("%m/%d %I%p").lstrip("0") if co else ""
                        chip = make_label(f"{b['room_number']} -> {end_hint}", 9, st_color, "semibold")
                        chip.setStyleSheet(
                            f"color: {st_color}; background-color: {rgba(st_color, 0.16)}; "
                            f"border-radius: 4px; padding: 2px 5px;"
                        )
                        chip.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                        chip.setToolTip(f"Room {b['room_number']} - {b['name']} ({b['status']})")
                        c_lay.addWidget(chip)

                    if len(day_bks) > 2:
                        c_lay.addWidget(make_label(f"+{len(day_bks) - 2} more", 9, MUTED, "semibold"))

                    c_lay.addStretch()
                    cal_grid.addWidget(cell, row_i, col_i)

            render_day_panel()

        room_filter.currentIndexChanged.connect(lambda _idx: render_calendar())
        render_calendar()

        split.addWidget(cal_card, 3)
        split.addWidget(day_card, 2)
        outer_lay.addLayout(split, stretch=1)
        return outer

    def build_checkin(self, room=None, mode="Active", date=None):
        all_rooms = list_rooms()
        rooms_by_number = {r["number"]: r["type"] for r in all_rooms}
        room_status_by_number = {r["number"]: r["status"] for r in all_rooms}
        now = datetime.datetime.now()

        container = QWidget()
        outer_lay = QVBoxLayout(container)
        outer_lay.setContentsMargins(0, 0, 8, 0)
        outer_lay.setSpacing(20)
        outer_lay.addLayout(make_page_header(
            "Check-In & Reservations",
            "Check in a walk-in guest or reserve a room for later",
        ))

        split = QHBoxLayout()
        split.setSpacing(16)

        form_card, form_lay = make_card()
        sum_card, sum_lay = make_card()

        mode_combo = make_combo(
            [("Active", "Walk-In Check-In (Now)"), ("Reserved", "Reservation (Future)")],
            value=mode if mode in ("Active", "Reserved") else "Active",
        )
        name_input = make_input("e.g. Juan Dela Cruz")
        phone_input = make_input("e.g. 09123456789")
        id_combo = make_combo([(i, i) for i in ID_TYPES], ID_TYPES[0])
        room_combo = QComboBox()
        dur_combo = make_combo(
            [(d, f"{d} hours") for d in DURATIONS] + [("DAYS", "Multiple days (custom)")],
            DURATIONS[0],
        )
        days_input = make_input("e.g. 2", "2")
        days_box = labeled_widget("Number of days", days_input)
        days_box.setVisible(False)
        date_input = make_input("YYYY-MM-DD", date or now.strftime("%Y-%m-%d"))
        time_input = make_input("HH:MM (24h)", now.strftime("%H:%M"))
        pay_combo = make_combo([(m, m) for m in PAYMENT_METHODS], "Cash")
        dep_input = make_input("0", "0")
        extra_input = make_input("0", "0")
        disc_input = make_input("0", "0")
        notes_input = make_input("e.g. Extra guest, towel")
        err_lbl = make_label("", 11, DANGER, wrap=True)

        s_mode = make_label("-", 12, TEXT, "medium")
        s_room = make_label("-", 12, TEXT, "medium")
        s_type = make_label("-", 12, TEXT, "medium")
        s_dur = make_label("-", 12, TEXT, "medium")
        s_in = make_label("-", 12, TEXT, "medium")
        s_out = make_label("-", 12, TEXT, "medium")
        s_base = make_label("PHP 0.00", 12, TEXT, "medium")
        s_adj = make_label("PHP 0.00", 12, TEXT, "medium")
        s_total = make_label("PHP 0.00", 18, SUCCESS, "bold")
        s_bal = make_label("Paid: PHP 0.00  |  Balance: PHP 0.00", 11, WARN, "semibold")
        s_conflict = make_label("", 11, DANGER, "medium", wrap=True)

        def rebuild_rooms(preferred_room=None):
            selected_mode = mode_combo.currentData()
            prev = preferred_room or room_combo.currentData()
            room_combo.blockSignals(True)
            room_combo.clear()
            for r in all_rooms:
                if selected_mode == "Active" and r["status"] != "Available":
                    continue
                suffix = f" [{r['status']}]" if selected_mode == "Reserved" else ""
                room_combo.addItem(f"Room {r['number']} - {r['type']}{suffix}", r["number"])
            if prev:
                idx = room_combo.findData(prev)
                if idx >= 0:
                    room_combo.setCurrentIndex(idx)
            room_combo.blockSignals(False)

        def selected_hours():
            data = dur_combo.currentData()
            if data != "DAYS":
                return int(data)
            raw = days_input.text().strip()
            if not raw.isdigit() or not 1 <= int(raw) <= 365:
                return None
            return int(raw) * 24

        def refresh_summary():
            rnum = room_combo.currentData()
            rtype = rooms_by_number.get(rnum)
            dur = selected_hours()
            start = parse_dt(f"{date_input.text().strip()} {time_input.text().strip()}")

            s_mode.setText("Reservation" if mode_combo.currentData() == "Reserved" else "Walk-In Check-In")
            s_room.setText(f"Room {rnum}" if rnum else "Not selected")
            s_type.setText(rtype or "-")
            s_dur.setText(fmt_duration(dur) if dur else "Enter number of days")
            s_in.setText(fmt_dt(start) if start else "Invalid date or time")
            s_out.setText(fmt_dt(start + datetime.timedelta(hours=dur)) if start and dur else "-")

            base = (base_rate(rtype, dur) or 0) if rtype and dur else 0
            try:
                ex = parse_nonneg(extra_input.text(), "extra")
                dc = parse_nonneg(disc_input.text(), "discount")
                dp = parse_nonneg(dep_input.text(), "deposit")
            except ValueError:
                ex, dc, dp = 0.0, 0.0, 0.0

            tot = calc_total(base, ex, 0.0, dc)
            s_base.setText(money(base))
            s_adj.setText(f"+{money(ex)} / -{money(dc)}")
            s_total.setText(money(tot))
            s_bal.setText(f"Paid: {money(dp)}  |  Balance: {money(max(0.0, tot - dp))}")

            s_conflict.setText("")
            if rnum and start and dur:
                with db() as conn:
                    conflict = find_conflict(conn, rnum, start, dur)
                if conflict:
                    s_conflict.setText(
                        f"Conflict: {conflict['name']} ({conflict['status']}) "
                        f"until {fmt_dt(checkout_dt(conflict))}"
                    )

        def on_duration_change():
            days_box.setVisible(dur_combo.currentData() == "DAYS")
            refresh_summary()

        def on_mode_change():
            rebuild_rooms()
            refresh_summary()

        def submit():
            err_lbl.setText("")
            guest = name_input.text().strip()
            if len(guest) < 2:
                err_lbl.setText("Enter the guest's full name.")
                return
            digits = re.sub(r"[\s\-+()]", "", phone_input.text())
            if not digits.isdigit() or not 7 <= len(digits) <= 13:
                err_lbl.setText("Enter a valid phone number.")
                return
            rnum = room_combo.currentData()
            if not rnum:
                err_lbl.setText("Select a room.")
                return
            start = parse_dt(f"{date_input.text().strip()} {time_input.text().strip()}")
            if start is None:
                err_lbl.setText("Use YYYY-MM-DD for date and HH:MM for time.")
                return
            hours = selected_hours()
            if hours is None:
                err_lbl.setText("Enter the number of days (1 to 365).")
                return
            try:
                dep = parse_nonneg(dep_input.text(), "Deposit")
                dc = parse_nonneg(disc_input.text(), "Discount")
                ex = parse_nonneg(extra_input.text(), "Extra charges")
                booking_id = create_booking(
                    guest,
                    phone_input.text().strip(),
                    id_combo.currentData(),
                    rnum,
                    start.strftime(DT_FORMAT),
                    hours,
                    mode=mode_combo.currentData(),
                    payment_method=pay_combo.currentData(),
                    deposit=dep,
                    discount=dc,
                    extra_charges=ex,
                    extra_notes=notes_input.text().strip(),
                )
            except ValueError as ex_err:
                err_lbl.setText(str(ex_err))
                rebuild_rooms()
                refresh_summary()
                return
            except sqlite3.Error as ex_err:
                logger.error("Booking failed: %s", ex_err)
                QMessageBox.critical(self, "Database Error", "The booking was not saved.")
                return

            if mode_combo.currentData() == "Reserved":
                self.notify("Reservation saved.")
                self.set_view("reservations")
            else:
                self.notify("Check-in confirmed.")
                self.set_view("bookings")
            created = get_booking(booking_id)
            if created:
                self.show_receipt(created)

        init_room = room
        if mode_combo.currentData() == "Active" and room and room_status_by_number.get(room) != "Available":
            init_room = None
        rebuild_rooms(init_room)

        mode_combo.currentIndexChanged.connect(lambda _i: on_mode_change())
        room_combo.currentIndexChanged.connect(lambda _i: refresh_summary())
        dur_combo.currentIndexChanged.connect(lambda _i: on_duration_change())
        for fld in (date_input, time_input, days_input, dep_input, extra_input, disc_input):
            fld.textChanged.connect(lambda _t: refresh_summary())

        form_lay.addWidget(make_label("GUEST INFORMATION", 10, MUTED, "semibold"))
        r1 = QHBoxLayout()
        r1.setSpacing(12)
        r1.addWidget(labeled_widget("Guest full name", name_input))
        r1.addWidget(labeled_widget("Phone number", phone_input))
        form_lay.addLayout(r1)

        r2 = QHBoxLayout()
        r2.setSpacing(12)
        r2.addWidget(labeled_widget("ID type", id_combo))
        r2.addWidget(labeled_widget("Booking type", mode_combo))
        form_lay.addLayout(r2)

        form_lay.addWidget(make_label("ROOM & SCHEDULE", 10, MUTED, "semibold"))
        r3 = QHBoxLayout()
        r3.setSpacing(12)
        r3.addWidget(labeled_widget("Room", room_combo))
        r3.addWidget(labeled_widget("Duration", dur_combo))
        r3.addWidget(days_box)
        form_lay.addLayout(r3)

        r4 = QHBoxLayout()
        r4.setSpacing(12)
        r4.addWidget(labeled_widget("Check-in date", date_input))
        r4.addWidget(labeled_widget("Check-in time", time_input))
        form_lay.addLayout(r4)

        form_lay.addWidget(make_label("PAYMENT & ADJUSTMENTS", 10, MUTED, "semibold"))
        r5 = QHBoxLayout()
        r5.setSpacing(12)
        r5.addWidget(labeled_widget("Payment method", pay_combo))
        r5.addWidget(labeled_widget("Deposit / Paid now (PHP)", dep_input))
        form_lay.addLayout(r5)

        r6 = QHBoxLayout()
        r6.setSpacing(12)
        r6.addWidget(labeled_widget("Extra charges (PHP)", extra_input))
        r6.addWidget(labeled_widget("Discount (PHP)", disc_input))
        form_lay.addLayout(r6)

        form_lay.addWidget(labeled_widget("Extra charge notes", notes_input))
        form_lay.addWidget(err_lbl)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_row.addWidget(make_button("Cancel", lambda: self.set_view("dashboard"), "secondary"))
        btn_row.addWidget(make_button("Confirm Booking", submit, "primary"))
        form_lay.addLayout(btn_row)

        sum_lay.addWidget(make_label("Booking summary", 13, TEXT, "semibold"))
        sum_lay.addWidget(make_divider())
        for label, val_lbl in [
            ("Type", s_mode),
            ("Room", s_room),
            ("Category", s_type),
            ("Duration", s_dur),
            ("Check-in", s_in),
            ("Check-out", s_out),
            ("Room rate", s_base),
            ("Extra / Discount", s_adj),
        ]:
            row = QHBoxLayout()
            row.addWidget(make_label(label, 11, MUTED))
            row.addStretch()
            row.addWidget(val_lbl)
            sum_lay.addLayout(row)

        sum_lay.addWidget(make_divider())
        sum_lay.addWidget(make_label("Total", 11, MUTED))
        sum_lay.addWidget(s_total)
        sum_lay.addWidget(s_bal)
        sum_lay.addWidget(s_conflict)

        split.addWidget(form_card, 3, Qt.AlignmentFlag.AlignTop)
        split.addWidget(sum_card, 2, Qt.AlignmentFlag.AlignTop)
        outer_lay.addLayout(split)
        outer_lay.addStretch()

        refresh_summary()
        return make_scroll_area(container)

    def build_bookings(self, mode="active"):
        history = mode == "history"
        reserved = mode == "reserved"

        outer = QWidget()
        outer_lay = QVBoxLayout(outer)
        outer_lay.setContentsMargins(0, 0, 0, 0)
        outer_lay.setSpacing(16)

        if history:
            title, subtitle = "History", "Completed stays, cancelled bookings, and past receipts"
            actions = []
        elif reserved:
            title, subtitle = "Reservations", "Upcoming bookings waiting for guest arrival"
            actions = [make_button("New Reservation", lambda: self.set_view("checkin", mode="Reserved"), "primary")]
        else:
            title, subtitle = "Current Bookings", "Active guests, extensions, room transfers, and check-out"
            actions = [make_button("New Check-In", lambda: self.set_view("checkin", mode="Active"), "primary")]

        outer_lay.addLayout(make_page_header(title, subtitle, actions))

        search_input = make_input("Search by guest, phone, or room...", min_width=320)
        history_filter = make_combo(
            [("ALL", "Checked Out & Cancelled"), ("Checked Out", "Checked Out Only"), ("Cancelled", "Cancelled Only")],
            "ALL",
            min_width=220,
        )
        count_lbl = make_label("", 11, MUTED)

        bar = QHBoxLayout()
        bar.setSpacing(12)
        bar.addWidget(search_input)
        if history:
            bar.addWidget(history_filter)
        bar.addWidget(count_lbl)
        bar.addStretch()
        outer_lay.addLayout(bar)

        list_host = QWidget()
        list_lay = QVBoxLayout(list_host)
        list_lay.setContentsMargins(0, 0, 8, 0)
        list_lay.setSpacing(10)
        outer_lay.addWidget(make_scroll_area(list_host), stretch=1)

        def populate():
            clear_layout(list_lay)
            query = search_input.text()
            if history:
                fv = history_filter.currentData()
                st_arg = ["Checked Out", "Cancelled"] if fv == "ALL" else fv
            elif reserved:
                st_arg = "Reserved"
            else:
                st_arg = "Active"

            items = list_bookings(st_arg, query)
            if not items:
                if history:
                    list_lay.addWidget(make_empty_state("No history yet", "Completed or cancelled stays appear here."))
                elif reserved:
                    list_lay.addWidget(make_empty_state("No upcoming reservations", "Future reservations will appear here."))
                else:
                    list_lay.addWidget(make_empty_state("No current bookings", "All rooms are available for new guests."))
            else:
                for b in items:
                    label, color = booking_state(b)
                    co = checkout_dt(b)
                    tot = booking_total(b)
                    bal = booking_balance(b)

                    row_card, row_lay = make_card(padding_px=14)
                    row = QHBoxLayout()
                    row.setSpacing(12)

                    guest_col = QVBoxLayout()
                    guest_col.setSpacing(2)
                    guest_col.addWidget(make_label(b["name"], 13, TEXT, "semibold"))
                    guest_col.addWidget(make_label(b["phone"], 11, MUTED))
                    row.addLayout(guest_col, stretch=3)

                    for cap, val, st in [
                        ("Room", f"{b['room_number']} ({b['room_type']})", 2),
                        ("Check-in", fmt_dt(parse_dt(b["checkin"])), 3),
                        ("Check-out", fmt_dt(co), 3),
                        ("Duration", f"{fmt_duration(b['duration'], short=True)} | {b['status'] if history else time_left(b)}", 2),
                    ]:
                        col = QVBoxLayout()
                        col.setSpacing(2)
                        col.addWidget(make_label(cap, 10, MUTED))
                        col.addWidget(make_label(val, 11, TEXT, "medium"))
                        row.addLayout(col, stretch=st)

                    fin_col = QVBoxLayout()
                    fin_col.setSpacing(2)
                    fin_col.addWidget(make_label(money(tot), 12, SUCCESS, "semibold"))
                    sub_fin = (
                        f"Bal: {money(bal)} ({b.get('payment_method', 'Cash')})"
                        if not history
                        else b.get("payment_method", "Cash")
                    )
                    fin_col.addWidget(make_label(sub_fin, 10, MUTED))
                    row.addLayout(fin_col, stretch=2)

                    row.addWidget(make_badge(label, color, BADGE_WIDTH), 0, Qt.AlignmentFlag.AlignVCenter)

                    act = QHBoxLayout()
                    act.setSpacing(6)
                    if not history:
                        act.addWidget(make_button("Edit", lambda bk=b: self.handle_edit(bk), "info", small=True))
                        act.addWidget(make_button("Extend", lambda bk=b: self.handle_extend(bk), "warn", small=True))
                    act.addWidget(make_button("Receipt", lambda bk=b: self.show_receipt(bk), "secondary", small=True))
                    if not history:
                        act.addWidget(make_button("Cancel", lambda bk=b: self.handle_cancel(bk), "danger", small=True))
                        if reserved:
                            act.addWidget(make_button("Check In", lambda bk=b: self.handle_checkin_reservation(bk), "success", small=True))
                        else:
                            act.addWidget(make_button("Check Out", lambda bk=b: self.handle_checkout(bk), "primary", small=True))

                    row.addLayout(act)
                    row_lay.addLayout(row)
                    list_lay.addWidget(row_card)

            list_lay.addStretch()

            if history:
                paid_total = sum(booking_total(b) for b in items if b["status"] == "Checked Out")
                count_lbl.setText(f"{len(items)} records  |  {money(paid_total)} revenue")
            elif reserved:
                count_lbl.setText(f"{len(items)} reserved")
            else:
                count_lbl.setText(f"{len(items)} active")

        search_input.textChanged.connect(lambda _t: populate())
        history_filter.currentIndexChanged.connect(lambda _i: populate())
        populate()
        return outer

    def build_rooms(self):
        outer = QWidget()
        outer_lay = QVBoxLayout(outer)
        outer_lay.setContentsMargins(0, 0, 0, 0)
        outer_lay.setSpacing(16)
        outer_lay.addLayout(make_page_header("Rooms", "Live room status and quick actions"))

        type_combo = make_combo([("All", "All types")] + [(t, t) for t in ROOM_TYPES], "All", min_width=180)
        status_combo = make_combo(
            [("All", "All statuses"), ("Available", "Available"), ("Occupied", "Occupied")],
            "All",
            min_width=180,
        )
        summary_lbl = make_label("", 11, MUTED)

        bar = QHBoxLayout()
        bar.setSpacing(12)
        bar.addWidget(type_combo)
        bar.addWidget(status_combo)
        bar.addWidget(summary_lbl)
        bar.addStretch()
        outer_lay.addLayout(bar)

        grid_host = QWidget()
        grid_lay = QGridLayout(grid_host)
        grid_lay.setContentsMargins(0, 0, 8, 0)
        grid_lay.setSpacing(14)
        cols = 3
        for c in range(cols):
            grid_lay.setColumnStretch(c, 1)
        outer_lay.addWidget(make_scroll_area(grid_host), stretch=1)

        def populate():
            clear_layout(grid_lay)
            for r_i in range(20):
                grid_lay.setRowStretch(r_i, 0)
            rooms = list_rooms(
                type_combo.currentData() if type_combo.currentData() != "All" else None,
                status_combo.currentData() if status_combo.currentData() != "All" else None,
            )
            summary_lbl.setText(f"{len(rooms)} rooms shown")
            if not rooms:
                grid_lay.addWidget(make_empty_state("No rooms match", "Try a different filter."), 0, 0, 1, cols)
                return

            for idx, r in enumerate(rooms):
                is_free = r["status"] == "Available"
                color = SUCCESS if is_free else DANGER
                rate = PRICING_PHP[r["type"]][DURATIONS[0]]
                next_res = get_next_reservation_for_room(r["number"])

                tile, t_lay = make_card(padding_px=18)
                top = QHBoxLayout()
                top.addWidget(make_label(r["number"], 18, TEXT, "bold"))
                top.addStretch()
                top.addWidget(make_badge(r["status"], color), 0, Qt.AlignmentFlag.AlignVCenter)
                t_lay.addLayout(top)
                t_lay.addWidget(make_label(r["type"], 11, MUTED))

                if is_free:
                    t_lay.addWidget(make_label(f"From PHP {rate:,} / {DURATIONS[0]}h", 11, MUTED))
                    t_lay.addWidget(make_label(
                        f"Next res: {fmt_dt(parse_dt(next_res['checkin']))}" if next_res else "No upcoming reservation",
                        10, INFO if next_res else MUTED,
                    ))
                    btns = QHBoxLayout()
                    btns.setSpacing(8)
                    btns.addWidget(make_button(
                        "Check In",
                        lambda n=r["number"]: self.set_view("checkin", room=n, mode="Active"),
                        "primary",
                        small=True,
                    ))
                    btns.addWidget(make_button(
                        "Reserve",
                        lambda n=r["number"]: self.set_view("checkin", room=n, mode="Reserved"),
                        "secondary",
                        small=True,
                    ))
                    btns.addStretch()
                    t_lay.addLayout(btns)
                else:
                    booking = get_active_booking_for_room(r["number"])
                    if booking:
                        t_lay.addWidget(make_label(booking["name"], 12, TEXT, "medium"))
                        t_lay.addWidget(make_label(f"Until {fmt_dt(checkout_dt(booking))}", 10, MUTED))
                        btns = QHBoxLayout()
                        btns.setSpacing(8)
                        btns.addWidget(make_button(
                            "Check Out",
                            lambda bk=booking: self.handle_checkout(bk),
                            "danger",
                            small=True,
                        ))
                        btns.addWidget(make_button(
                            "Reserve",
                            lambda n=r["number"]: self.set_view("checkin", room=n, mode="Reserved"),
                            "secondary",
                            small=True,
                        ))
                        btns.addStretch()
                        t_lay.addLayout(btns)
                    else:
                        t_lay.addWidget(make_label("No active booking found", 11, MUTED))

                t_lay.addStretch()
                grid_lay.addWidget(tile, idx // cols, idx % cols)

            grid_lay.setRowStretch((len(rooms) - 1) // cols + 1, 1)

        type_combo.currentIndexChanged.connect(lambda _i: populate())
        status_combo.currentIndexChanged.connect(lambda _i: populate())
        populate()
        return outer


def main():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            pass

    app = QApplication(sys.argv)
    app.setApplicationName(HOTEL_NAME)
    app.setStyleSheet(APP_QSS)
    app.setWindowIcon(build_app_icon())

    window = HotelWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

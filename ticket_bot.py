# ticket_bot.py
# Prototype Telegram Ticketing Bot (1-file version)
# Windows + Python 3.14.x
# Library: pyTelegramBotAPI (telebot)

import os
import sqlite3
import secrets
from datetime import datetime
import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
from io import BytesIO
import qrcode
# =========================
# CONFIG (edit here)
# =========================
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip() or "6827678354:AAEU2DBhnPLVVw-JgYke8kKSd8aybfygmlc"
ADMIN_ID = 978098480 
DB_PATH = "tickets.db"


bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")

# user session state in memory:
# sessions[user_id] = {"mode": "...", "selected_event_id": int, "selected_ticket_type_id": int}
sessions = {}


# =========================
# DB helpers
# =========================
def db_connect():
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA foreign_keys = ON;")
    return con


def db_init():
    with db_connect() as con:
        con.execute("""
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """)
        con.execute("""
        CREATE TABLE IF NOT EXISTS ticket_types (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            price_kzt INTEGER NOT NULL,
            stock INTEGER NOT NULL,
            FOREIGN KEY(event_id) REFERENCES events(id) ON DELETE CASCADE
        );
        """)
        con.execute("""
        CREATE TABLE IF NOT EXISTS purchases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            event_id INTEGER NOT NULL,
            ticket_type_id INTEGER NOT NULL,
            qty INTEGER NOT NULL,
            total_kzt INTEGER NOT NULL,
            ticket_code TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL, -- 'valid' | 'used'
            created_at TEXT NOT NULL,
            FOREIGN KEY(event_id) REFERENCES events(id),
            FOREIGN KEY(ticket_type_id) REFERENCES ticket_types(id)
        );
        """)
        con.commit()


def db_seed_demo():
    with db_connect() as con:
        count = con.execute("SELECT COUNT(*) FROM events;").fetchone()[0]
        if count > 0:
            return
        now = datetime.utcnow().isoformat()
        con.execute("INSERT INTO events (title, created_at) VALUES (?, ?)", ("AKTAU FEST 2026", now))
        event_id = con.execute("SELECT id FROM events WHERE title = ?", ("AKTAU FEST 2026",)).fetchone()[0]
        con.execute("INSERT INTO ticket_types (event_id, name, price_kzt, stock) VALUES (?, ?, ?, ?)",
                    (event_id, "Standard", 3000, 50))
        con.execute("INSERT INTO ticket_types (event_id, name, price_kzt, stock) VALUES (?, ?, ?, ?)",
                    (event_id, "VIP", 10000, 10))
        con.commit()


def list_events():
    with db_connect() as con:
        rows = con.execute("SELECT id, title FROM events ORDER BY id DESC;").fetchall()
    return [{"id": r[0], "title": r[1]} for r in rows]


def list_ticket_types(event_id: int):
    with db_connect() as con:
        rows = con.execute("""
            SELECT id, name, price_kzt, stock
            FROM ticket_types
            WHERE event_id = ?
            ORDER BY id ASC;
        """, (event_id,)).fetchall()
    return [{"id": r[0], "name": r[1], "price_kzt": r[2], "stock": r[3]} for r in rows]


def get_ticket_type(ticket_type_id: int):
    with db_connect() as con:
        row = con.execute("""
            SELECT id, event_id, name, price_kzt, stock
            FROM ticket_types
            WHERE id = ?;
        """, (ticket_type_id,)).fetchone()
    if not row:
        return None
    return {"id": row[0], "event_id": row[1], "name": row[2], "price_kzt": row[3], "stock": row[4]}
def decrease_stock(ticket_type_id: int, qty: int) -> bool:
    with db_connect() as con:
        row = con.execute("SELECT stock FROM ticket_types WHERE id = ?;", (ticket_type_id,)).fetchone()
        if not row:
            return False
        stock = row[0]
        if stock < qty:
            return False
        con.execute("UPDATE ticket_types SET stock = stock - ? WHERE id = ?;", (qty, ticket_type_id))
        con.commit()
        return True


def create_purchase(user_id: int, event_id: int, ticket_type_id: int, qty: int, total_kzt: int, code: str):
    with db_connect() as con:
        now = datetime.utcnow().isoformat()
        con.execute("""
            INSERT INTO purchases (user_id, event_id, ticket_type_id, qty, total_kzt, ticket_code, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'valid', ?);
        """, (user_id, event_id, ticket_type_id, qty, total_kzt, code, now))
        con.commit()


def find_purchase_by_code(code: str):
    code = code.strip().upper()
    with db_connect() as con:
        row = con.execute("""
            SELECT p.ticket_code, p.status, p.qty, p.total_kzt, e.title, t.name
            FROM purchases p
            JOIN events e ON e.id = p.event_id
            JOIN ticket_types t ON t.id = p.ticket_type_id
            WHERE p.ticket_code = ?;
        """, (code,)).fetchone()
    if not row:
        return None
    return {
        "ticket_code": row[0],
        "status": row[1],
        "qty": row[2],
        "total_kzt": row[3],
        "event_title": row[4],
        "ticket_type": row[5],
    }


def mark_used(code: str) -> bool:
    code = code.strip().upper()
    with db_connect() as con:
        cur = con.execute("UPDATE purchases SET status='used' WHERE ticket_code=? AND status='valid';", (code,))
        con.commit()
        return cur.rowcount > 0


def admin_add_event(title: str) -> int:
    with db_connect() as con:
        now = datetime.utcnow().isoformat()
        con.execute("INSERT INTO events (title, created_at) VALUES (?, ?);", (title.strip(), now))
        con.commit()
        return con.execute("SELECT last_insert_rowid();").fetchone()[0]


def admin_add_ticket(event_id: int, name: str, price_kzt: int, stock: int) -> int:
    with db_connect() as con:
        con.execute("INSERT INTO ticket_types (event_id, name, price_kzt, stock) VALUES (?, ?, ?, ?);",
                    (event_id, name.strip(), price_kzt, stock))
        con.commit()
        return con.execute("SELECT last_insert_rowid();").fetchone()[0]


def admin_set_stock(ticket_type_id: int, stock: int) -> bool:
    with db_connect() as con:
        cur = con.execute("UPDATE ticket_types SET stock=? WHERE id=?;", (stock, ticket_type_id))
        con.commit()
        return cur.rowcount > 0


# =========================
# UI helpers
# =========================
def is_admin(user_id: int) -> bool:
    return ADMIN_ID != 0 and user_id == ADMIN_ID


def money(kzt: int) -> str:
    return f"{kzt:,}".replace(",", " ") + " ₸"


def gen_code(prefix: str = "AKT") -> str:
    token = "".join(secrets.choice("0123456789ABCDEF") for _ in range(8))
    return f"{prefix}-{token}"

def make_qr_png_bytes(data: str) -> BytesIO:
    """
    Возвращает PNG-картинку QR как BytesIO (можно отправлять прямо в Telegram).
    """
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=3,
    )
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")

    bio = BytesIO()
    img.save(bio, format="PNG")
    bio.seek(0)
    return bio



def main_menu_markup(user_id: int):
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("🎟 Купить билет", callback_data="buy"))
    kb.add(InlineKeyboardButton("✅ Проверить билет (по коду)", callback_data="verify"))
    if is_admin(user_id):
        kb.add(InlineKeyboardButton("🛠 Админ-панель", callback_data="admin"))
    return kb


# =========================
# Commands
# =========================
@bot.message_handler(commands=["start"])
def cmd_start(message):
    sessions.pop(message.from_user.id, None)
    bot.send_message(
        message.chat.id,
        "Привет! Я бот для продажи билетов на ивенты творческого сообщества 'Aktown'.\nВыбери действие:",
        reply_markup=main_menu_markup(message.from_user.id),
    )


@bot.message_handler(commands=["admin_add_event"])
def cmd_admin_add_event(message):
    if not is_admin(message.from_user.id):
        bot.reply_to(message, "Нет доступа.")
        return

    title = message.text.replace("/admin_add_event", "", 1).strip()
    if not title:
        bot.reply_to(message, "Используй: /admin_add_event НазваниеСобытия")
        return

    event_id = admin_add_event(title)
    bot.reply_to(message, f"✅ Добавлено событие: <b>{title}</b> (id={event_id})")


@bot.message_handler(commands=["admin_add_ticket"])
def cmd_admin_add_ticket(message):
    if not is_admin(message.from_user.id):
        bot.reply_to(message, "Нет доступа.")
        return
    parts = message.text.split()
    if len(parts) < 5:
        bot.reply_to(message, "Используй: /admin_add_ticket event_id name price_kzt stock\nПример: /admin_add_ticket 1 Standard 3000 50")
        return
    try:
        event_id = int(parts[1])
        name = parts[2]
        price_kzt = int(parts[3])
        stock = int(parts[4])
    except ValueError:
        bot.reply_to(message, "Ошибка формата. Проверь числа: event_id, price_kzt, stock")
        return
    ticket_id = admin_add_ticket(event_id, name, price_kzt, stock)
    bot.reply_to(message, f"✅ Добавлен тип билета (id={ticket_id})")


@bot.message_handler(commands=["admin_set_stock"])
def cmd_admin_set_stock(message):
    if not is_admin(message.from_user.id):
        bot.reply_to(message, "Нет доступа.")
        return
    parts = message.text.split()
    if len(parts) < 3:
        bot.reply_to(message, "Используй: /admin_set_stock ticket_type_id stock\nПример: /admin_set_stock 2 99")
        return
    try:
        ticket_type_id = int(parts[1])
        stock = int(parts[2])
    except ValueError:
        bot.reply_to(message, "Ошибка формата. ticket_type_id и stock должны быть числами.")
        return
    ok = admin_set_stock(ticket_type_id, stock)
    bot.reply_to(message, "✅ Готово" if ok else "❌ Не найден ticket_type_id")


# =========================
# Callback queries
# =========================
@bot.callback_query_handler(func=lambda call: True)
def on_callback(call):
    user_id = call.from_user.id

    if call.data == "home":
        sessions.pop(user_id, None)
        bot.edit_message_text("Главное меню:", call.message.chat.id, call.message.message_id,
                              reply_markup=main_menu_markup(user_id))
        return

    if call.data == "buy":
        events = list_events()
        if not events:
            bot.answer_callback_query(call.id)
            bot.edit_message_text("Событий пока нет.", call.message.chat.id, call.message.message_id)
            return

        kb = InlineKeyboardMarkup()
        for e in events:
            kb.add(InlineKeyboardButton(e["title"], callback_data=f"event:{e['id']}"))
        kb.add(InlineKeyboardButton("⬅️ Назад", callback_data="home"))

        bot.answer_callback_query(call.id)
        bot.edit_message_text("Выбери событие:", call.message.chat.id, call.message.message_id, reply_markup=kb)
        return

    if call.data.startswith("event:"):
        event_id = int(call.data.split(":")[1])
        sessions.setdefault(user_id, {})
        sessions[user_id]["selected_event_id"] = event_id

        tickets = list_ticket_types(event_id)
        kb = InlineKeyboardMarkup()
        for t in tickets:
            label = f"{t['name']} — {money(t['price_kzt'])} (ост: {t['stock']})"
            kb.add(InlineKeyboardButton(label, callback_data=f"ticket:{t['id']}"))
        kb.add(InlineKeyboardButton("⬅️ Назад", callback_data="buy"))

        bot.answer_callback_query(call.id)
        bot.edit_message_text("Выбери тип билета:", call.message.chat.id, call.message.message_id, reply_markup=kb)
        return

    if call.data.startswith("ticket:"):
        ticket_type_id = int(call.data.split(":")[1])
        t = get_ticket_type(ticket_type_id)
        if not t:
            bot.answer_callback_query(call.id)
            bot.edit_message_text("Не нашёл такой билет. Нажми /start", call.message.chat.id, call.message.message_id)
            return

        sessions.setdefault(user_id, {})
        sessions[user_id]["selected_ticket_type_id"] = ticket_type_id
        sessions[user_id]["selected_event_id"] = t["event_id"]
        kb = InlineKeyboardMarkup()
        kb.row(
            InlineKeyboardButton("1", callback_data="qty:1"),
            InlineKeyboardButton("2", callback_data="qty:2"),
            InlineKeyboardButton("3", callback_data="qty:3"),
        )
        kb.row(
            InlineKeyboardButton("4", callback_data="qty:4"),
            InlineKeyboardButton("5", callback_data="qty:5"),
        )
        kb.add(InlineKeyboardButton("⬅️ Назад", callback_data=f"event:{t['event_id']}"))

        bot.answer_callback_query(call.id)
        bot.edit_message_text(
            f"Сколько билетов <b>{t['name']}</b> хочешь купить?\n"
            f"Цена: {money(t['price_kzt'])}\n"
            f"Остаток: {t['stock']}",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=kb,
        )
        return

    if call.data.startswith("qty:"):
        qty = int(call.data.split(":")[1])
        s = sessions.get(user_id) or {}
        event_id = s.get("selected_event_id")
        ticket_type_id = s.get("selected_ticket_type_id")

        if not event_id or not ticket_type_id:
            bot.answer_callback_query(call.id)
            bot.edit_message_text("Сессия выбора сбилась. Нажми /start", call.message.chat.id, call.message.message_id)
            return

        t = get_ticket_type(ticket_type_id)
        if not t:
            bot.answer_callback_query(call.id)
            bot.edit_message_text("Билет не найден. Нажми /start", call.message.chat.id, call.message.message_id)
            return

        ok = decrease_stock(ticket_type_id, qty)
        if not ok:
            bot.answer_callback_query(call.id)
            bot.edit_message_text("❌ Не хватает билетов на складе. Выбери меньше.", call.message.chat.id, call.message.message_id)
            return

        total = t["price_kzt"] * qty
        code = gen_code("AKT")
        create_purchase(user_id=user_id, event_id=event_id, ticket_type_id=ticket_type_id, qty=qty, total_kzt=total, code=code)
        # --- QR CODE ---
        qr_payload = code  # можно оставить только код
        qr_img = make_qr_png_bytes(qr_payload)

        bot.send_photo(
            call.message.chat.id,
            photo=qr_img,
            caption=(
                "📲 <b>Твой QR-билет</b>\n"
                f"Код: <code>{code}</code>\n\n"
                "Сканируй QR, чтобы быстро получить код."
            ),
        )

        sessions.pop(user_id, None)
        bot.answer_callback_query(call.id)
        bot.edit_message_text(
            "✅ Покупка оформлена.\n\n"
            f"🎫 Билет: <b>{t['name']}</b>\n"
            f"🔢 Кол-во: <b>{qty}</b>\n"
            f"💰 Итого: <b>{money(total)}</b>\n"
            f"🧾 Код: <code>{code}</code>\n\n"
            "Сохрани код — по нему можно проверить билет.",
            call.message.chat.id,
            call.message.message_id
        )
        return

    if call.data == "verify":
        sessions.setdefault(user_id, {})
        sessions[user_id]["mode"] = "verify_wait_code"
        bot.answer_callback_query(call.id)
        bot.edit_message_text("Введи код билета (например <code>AKT-9F3C2A7B</code>):",
                              call.message.chat.id, call.message.message_id)
        return

    if call.data == "admin":
        bot.answer_callback_query(call.id)
        if not is_admin(user_id):
            bot.edit_message_text("Нет доступа.", call.message.chat.id, call.message.message_id)
            return

        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton("➕ Как добавить событие", callback_data="admin_help_event"))
        kb.add(InlineKeyboardButton("➕ Как добавить тип билета", callback_data="admin_help_ticket"))
        kb.add(InlineKeyboardButton("📦 Как изменить остаток", callback_data="admin_help_stock"))
        kb.add(InlineKeyboardButton("🧾 Отметить билет USED", callback_data="admin_use"))
        kb.add(InlineKeyboardButton("⬅️ Назад", callback_data="home"))
        bot.edit_message_text("Админ-панель:", call.message.chat.id, call.message.message_id, reply_markup=kb)
        return

    if call.data == "admin_help_event":
        bot.answer_callback_query(call.id)
        bot.edit_message_text("Команда:\n<code>/admin_add_event НазваниеСобытия</code>\n\nПример:\n<code>/admin_add_event AKTAU HACK DAY</code>",
                              call.message.chat.id, call.message.message_id)
        return

    if call.data == "admin_help_ticket":
        bot.answer_callback_query(call.id)
        bot.edit_message_text("Команда:\n<code>/admin_add_ticket event_id name price_kzt stock</code>\n\nПример:\n<code>/admin_add_ticket 1 Standard 3000 50</code>",
                              call.message.chat.id, call.message.message_id)
        return

    if call.data == "admin_help_stock":
        bot.answer_callback_query(call.id)
        bot.edit_message_text("Команда:\n<code>/admin_set_stock ticket_type_id stock</code>\n\nПример:\n<code>/admin_set_stock 2 99</code>",
                              call.message.chat.id, call.message.message_id)
        return

    if call.data == "admin_use":
        bot.answer_callback_query(call.id)
        if not is_admin(user_id):
            bot.edit_message_text("Нет доступа.", call.message.chat.id, call.message.message_id)
            return
        sessions.setdefault(user_id, {})
        sessions[user_id]["mode"] = "use_wait_code"
        bot.edit_message_text("Введи код билета, чтобы отметить USED:", call.message.chat.id, call.message.message_id)
        return

    # fallback
    bot.answer_callback_query(call.id)


# =========================
# Text handler (verify / mark used)
# =========================
@bot.message_handler(func=lambda m: True, content_types=["text"])
def on_text(message):
    user_id = message.from_user.id
    text = (message.text or "").strip().upper()

    s = sessions.get(user_id) or {}
    mode = s.get("mode")

    if mode == "verify_wait_code":
        sessions.pop(user_id, None)
        p = find_purchase_by_code(text)
        if not p:
            bot.reply_to(message, "❌ Такой код не найден.")
            return
        bot.reply_to(
            message,
            "🎟 Информация по билету:\n"
            f"Событие: <b>{p['event_title']}</b>\n"
            f"Тип: <b>{p['ticket_type']}</b>\n"
            f"Кол-во: <b>{p['qty']}</b>\n"
            f"Итого: <b>{money(p['total_kzt'])}</b>\n"
            f"Статус: <b>{p['status']}</b>\n"
        )
        return

    if mode == "use_wait_code":
        if not is_admin(user_id):
            sessions.pop(user_id, None)
            bot.reply_to(message, "Нет доступа.")
            return
        sessions.pop(user_id, None)
        ok = mark_used(text)
        bot.reply_to(message, "✅ Отмечено как USED." if ok else "❌ Не найдено или уже использовано.")
        return

    # default
    bot.reply_to(message, "Напиши /start")


# =========================
# Run
# =========================
if __name__ == "__main__":
    db_init()
    db_seed_demo()
    print("Bot is running... Press Ctrl+C to stop.")
    bot.infinity_polling(skip_pending=True)
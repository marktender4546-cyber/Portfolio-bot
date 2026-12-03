"""Portfolio & order Telegram bot.

Local mode: BOT_MODE=polling (default) -> python bot.py
Render mode: BOT_MODE=webhook -> FastAPI + Telegram webhook
"""
from __future__ import annotations

import os  # Required for Render/local environment variables.
import asyncio
import csv
import html
import io
import json
import logging
import re
import secrets
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from telegram import (
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputFile,
    KeyboardButton,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    Update,
)
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

# ---------------------------------------------------------------------------
# 1. SETTINGS — fill these values in .env (local) or Render Environment.
# ---------------------------------------------------------------------------
load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID_RAW = os.getenv("ADMIN_ID", "").strip()
ADMIN_ID = int(ADMIN_ID_RAW) if ADMIN_ID_RAW.isdigit() else 0
BOT_MODE = os.getenv("BOT_MODE", "polling").strip().lower()
PUBLIC_URL = (os.getenv("PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
WEBHOOK_SECRET_RAW = os.getenv("WEBHOOK_SECRET", "").strip()
# Telegram accepts only letters, digits, underscore and hyphen in webhook secrets.
WEBHOOK_SECRET = re.sub(r"[^A-Za-z0-9_-]", "", WEBHOOK_SECRET_RAW) or secrets.token_urlsafe(32)
try:
    PORT = int(os.getenv("PORT", "10000"))
except ValueError as exc:
    raise RuntimeError("PORT noto'g'ri: raqamli port qiymatini kiriting.") from exc
if not 1 <= PORT <= 65535:
    raise RuntimeError("PORT 1 dan 65535 gacha bo'lgan qiymat bo'lishi kerak.")
if BOT_MODE not in {"polling", "webhook"}:
    raise RuntimeError("BOT_MODE faqat 'polling' yoki 'webhook' bo'lishi mumkin.")
DB_PATH = os.getenv("DATABASE_PATH", "portfolio_bot.db").strip() or "portfolio_bot.db"

OWNER_NAME = os.getenv("OWNER_NAME", "Ismingiz Familiyangiz").strip()
OWNER_TITLE = os.getenv("OWNER_TITLE", "Dasturchi | Telegram bot va web-saytlar").strip()
OWNER_BIO = os.getenv(
    "OWNER_BIO",
    "Men biznes va shaxsiy brendlar uchun zamonaviy raqamli yechimlar yarataman.",
).strip()
OWNER_PHONE = os.getenv("OWNER_PHONE", "+998 XX XXX XX XX").strip()
OWNER_TELEGRAM = os.getenv("OWNER_TELEGRAM", "@username").strip()
OWNER_EMAIL = os.getenv("OWNER_EMAIL", "").strip()
PORTFOLIO_URL = os.getenv("PORTFOLIO_URL", "").strip()
PORTFOLIO_FILE_URL = os.getenv("PORTFOLIO_FILE_URL", "").strip()
CV_URL = os.getenv("CV_URL", "").strip()

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
)
logger = logging.getLogger("portfolio_bot")
logger.info("Bot kodi yuklandi: %s", Path(__file__).resolve())
logger.info("Ishlash rejimi: %s", BOT_MODE)

# Edit PROJECTS below, or set PROJECTS_JSON in the environment.
DEFAULT_PROJECTS: list[dict[str, str]] = [
    {
        "title": "Portfolio sayti",
        "category": "Web-sayt",
        "description": "Shaxsiy portfolio uchun moslashtiriladigan namuna loyiha.",
        "url": "",
    },
    {
        "title": "Telegram buyurtma boti",
        "category": "Telegram bot",
        "description": "Mijozlardan buyurtma va murojaatlarni qabul qilish namunasi.",
        "url": "",
    },
]

try:
    PROJECTS = json.loads(os.getenv("PROJECTS_JSON", "").strip() or "null") or DEFAULT_PROJECTS
    if not isinstance(PROJECTS, list):
        raise ValueError("PROJECTS_JSON qiymati JSON ro'yxat bo'lishi kerak")
except (json.JSONDecodeError, ValueError) as exc:
    logger.warning("PROJECTS_JSON noto'g'ri; standart loyihalar ishlatiladi: %s", exc)
    PROJECTS = DEFAULT_PROJECTS

SERVICES = [
    ("website", "🌐 Web-sayt yaratish", "Landing page, biznes sayti va portfolio"),
    ("telegram", "🤖 Telegram bot yaratish", "Buyurtma, katalog, ta'lim va avtomatlashtirish botlari"),
    ("design", "🎨 Dizayn va brending", "Logo, banner, poster va ijtimoiy tarmoq dizayni"),
    ("automation", "⚙️ Avtomatlashtirish", "Takroriy ishlarni avtomatlashtirish va integratsiyalar"),
    ("other", "💡 Boshqa xizmat", "Maxsus g'oya yoki individual loyiha"),
]
SERVICE_BY_ID = {item[0]: item[1] for item in SERVICES}
SERVICE_NAMES_RU = {
    "website": "🌐 Создание веб-сайтов",
    "telegram": "🤖 Разработка Telegram-ботов",
    "design": "🎨 Дизайн и брендинг",
    "automation": "⚙️ Автоматизация",
    "other": "💡 Другая услуга",
}
SERVICE_DESCRIPTIONS_RU = {
    "website": "Лендинги, сайты компаний и портфолио",
    "telegram": "Боты для заказов, каталогов и автоматизации",
    "design": "Логотипы, баннеры, постеры и дизайн соцсетей",
    "automation": "Автоматизация рутинных задач и интеграции",
    "other": "Идеи и индивидуальные проекты",
}

# ---------------------------------------------------------------------------
# 2. TEXTS — Uzbek and Russian interface.
# ---------------------------------------------------------------------------
TEXTS: dict[str, dict[str, str]] = {
    "uz": {
        "welcome": "Assalomu alaykum, {name}! 👋\n\nBu bot orqali portfolioimni ko'rishingiz, xizmatlarim bilan tanishishingiz va menga buyurtma yuborishingiz mumkin.",
        "menu": "Kerakli bo'limni tanlang:",
        "portfolio": "📁 <b>Portfolio</b>\n\n<b>{owner}</b>\n{title}\n\n{bio}",
        "services": "💼 <b>Xizmatlar</b>\n\n{items}\n\nBuyurtma berish uchun pastdagi tugmani bosing.",
        "contacts": "📞 <b>Kontaktlar</b>\n\n👤 {owner}\n📱 {phone}\n✈️ {telegram}\n{email}",
        "faq": "❓ <b>Ko'p so'raladigan savollar</b>\n\n<b>1. Buyurtma qanday beriladi?</b>\n«Buyurtma berish» tugmasini bosing va savollarga javob bering.\n\n<b>2. Narx qancha?</b>\nNarx vazifa, murakkablik va muddatga qarab kelishiladi.\n\n<b>3. Buyurtma holatini qanday bilaman?</b>\n«Buyurtmalarim» bo'limidan ko'rishingiz mumkin.\n\n<b>4. Siz bilan qanday bog'lanaman?</b>\n«Aloqa» bo'limidagi kontaktlardan foydalaning.",
        "choose_service": "Qaysi xizmat bo'yicha buyurtma bermoqchisiz?",
        "ask_name": "Ism-familiyangizni yozing:",
        "ask_phone": "Telefon raqamingizni yuboring yoki yozing:",
        "ask_brief": "Loyiha haqida batafsil yozing. Nima kerakligini va asosiy talablarni tushuntiring:",
        "ask_budget": "Taxminiy budjetingizni yozing (masalan: 500 000 so'm, kelishiladi):",
        "ask_deadline": "Qachon tayyor bo'lishi kerak? (masalan: 10 kun ichida, shoshilinch emas):",
        "ask_attachment": "Namuna, rasm yoki fayl yuborishingiz mumkin. Yubormasangiz «O'tkazib yuborish» tugmasini bosing.",
        "confirm": "🧾 <b>Buyurtmangizni tekshiring</b>\n\n<b>Xizmat:</b> {service}\n<b>Ism:</b> {name}\n<b>Telefon:</b> {phone}\n<b>Vazifa:</b> {brief}\n<b>Budjet:</b> {budget}\n<b>Muddat:</b> {deadline}\n<b>Ilova:</b> {attachment}\n\nMa'lumotlar to'g'ri bo'lsa, tasdiqlang.",
        "order_sent": "✅ Buyurtmangiz qabul qilindi!\nBuyurtma raqami: <b>#{order_id}</b>\nTez orada siz bilan bog'lanaman.",
        "order_cancelled": "Buyurtma bekor qilindi. Asosiy menyuga qaytishingiz mumkin.",
        "phone_button": "📱 Telefon raqamni yuborish",
        "skip": "O'tkazib yuborish",
        "cancel": "❌ Bekor qilish",
        "confirm_yes": "✅ Tasdiqlash",
        "myorders": "📦 <b>Buyurtmalaringiz</b>\n\n{items}",
        "no_orders": "Hozircha buyurtmalaringiz yo'q.",
        "review_prompt": "Xizmat yoki bot haqida fikr-mulohazangizni yozing:",
        "review_sent": "Rahmat! Fikringiz moderator tekshiruvidan so'ng e'lon qilinadi. ⭐",
        "no_reviews": "Hozircha e'lon qilingan fikrlar yo'q.",
        "language": "Tilni tanlang:",
        "language_saved": "Til saqlandi.",
        "unknown": "Tushunmadim. Menyudagi tugmalardan foydalaning yoki /start buyrug'ini yuboring.",
        "status_new": "Yangi",
        "status_accepted": "Qabul qilindi",
        "status_progress": "Jarayonda",
        "status_done": "Bajarildi",
        "status_cancelled": "Bekor qilindi",
        "order_status": "Buyurtma #{order_id} holati: <b>{status}</b>",
        "admin_denied": "Bu buyruq faqat admin uchun.",
    },
    "ru": {
        "welcome": "Здравствуйте, {name}! 👋\n\nВ этом боте вы можете посмотреть моё портфолио, ознакомиться с услугами и отправить заказ.",
        "menu": "Выберите нужный раздел:",
        "portfolio": "📁 <b>Портфолио</b>\n\n<b>{owner}</b>\n{title}\n\n{bio}",
        "services": "💼 <b>Услуги</b>\n\n{items}\n\nЧтобы оставить заказ, нажмите кнопку ниже.",
        "contacts": "📞 <b>Контакты</b>\n\n👤 {owner}\n📱 {phone}\n✈️ {telegram}\n{email}",
        "faq": "❓ <b>Частые вопросы</b>\n\n<b>1. Как оформить заказ?</b>\nНажмите «Оформить заказ» и ответьте на вопросы.\n\n<b>2. Сколько стоит работа?</b>\nЦена зависит от задачи, сложности и сроков.\n\n<b>3. Как узнать статус заказа?</b>\nОткройте раздел «Мои заказы».\n\n<b>4. Как связаться с вами?</b>\nИспользуйте контакты в разделе «Контакты».",
        "choose_service": "По какой услуге хотите оформить заказ?",
        "ask_name": "Напишите имя и фамилию:",
        "ask_phone": "Отправьте или напишите свой номер телефона:",
        "ask_brief": "Опишите проект и основные требования:",
        "ask_budget": "Укажите примерный бюджет (например: 500 000 сум, договорная цена):",
        "ask_deadline": "Когда нужно завершить работу? (например: в течение 10 дней):",
        "ask_attachment": "Можете отправить пример, изображение или файл. Если вложения нет, нажмите «Пропустить».",
        "confirm": "🧾 <b>Проверьте заказ</b>\n\n<b>Услуга:</b> {service}\n<b>Имя:</b> {name}\n<b>Телефон:</b> {phone}\n<b>Задача:</b> {brief}\n<b>Бюджет:</b> {budget}\n<b>Срок:</b> {deadline}\n<b>Вложение:</b> {attachment}\n\nЕсли всё верно, подтвердите.",
        "order_sent": "✅ Ваш заказ принят!\nНомер заказа: <b>#{order_id}</b>\nСкоро я свяжусь с вами.",
        "order_cancelled": "Заказ отменён. Вы можете вернуться в главное меню.",
        "phone_button": "📱 Отправить номер телефона",
        "skip": "Пропустить",
        "cancel": "❌ Отмена",
        "confirm_yes": "✅ Подтвердить",
        "myorders": "📦 <b>Ваши заказы</b>\n\n{items}",
        "no_orders": "У вас пока нет заказов.",
        "review_prompt": "Напишите ваш отзыв о работе или боте:",
        "review_sent": "Спасибо! Отзыв появится после проверки модератором. ⭐",
        "no_reviews": "Пока нет опубликованных отзывов.",
        "language": "Выберите язык:",
        "language_saved": "Язык сохранён.",
        "unknown": "Не понял. Используйте кнопки меню или отправьте /start.",
        "status_new": "Новый",
        "status_accepted": "Принят",
        "status_progress": "В работе",
        "status_done": "Выполнен",
        "status_cancelled": "Отменён",
        "order_status": "Статус заказа #{order_id}: <b>{status}</b>",
        "admin_denied": "Эта команда доступна только администратору.",
    },
}


def tr(lang: str, key: str, **kwargs: Any) -> str:
    lang = "ru" if lang == "ru" else "uz"
    value = TEXTS[lang].get(key, TEXTS["uz"].get(key, key))
    return value.format(**kwargs)


def safe(value: Any) -> str:
    return html.escape(str(value if value is not None else "—"), quote=True)


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------------------
# 3. SQLITE DATABASE
# ---------------------------------------------------------------------------
def db_connect() -> sqlite3.Connection:
    path = Path(DB_PATH)
    if str(path.parent) not in ("", "."):
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_db() -> None:
    with db_connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                language TEXT NOT NULL DEFAULT 'uz',
                created_at TEXT NOT NULL,
                last_seen TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT,
                customer_name TEXT NOT NULL,
                phone TEXT NOT NULL,
                service TEXT NOT NULL,
                brief TEXT NOT NULL,
                budget TEXT,
                deadline TEXT,
                attachment_type TEXT,
                attachment_file_id TEXT,
                status TEXT NOT NULL DEFAULT 'new',
                created_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(user_id)
            );
            CREATE TABLE IF NOT EXISTS reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                display_name TEXT NOT NULL,
                review_text TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(user_id)
            );
            CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id);
            CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);
            CREATE INDEX IF NOT EXISTS idx_reviews_status ON reviews(status);
            """
        )


def db_touch_user(user) -> str:
    with db_connect() as conn:
        row = conn.execute("SELECT language FROM users WHERE user_id=?", (user.id,)).fetchone()
        lang = row["language"] if row else "uz"
        conn.execute(
            """INSERT INTO users(user_id, username, first_name, language, created_at, last_seen)
               VALUES(?,?,?,?,?,?)
               ON CONFLICT(user_id) DO UPDATE SET username=excluded.username,
               first_name=excluded.first_name, last_seen=excluded.last_seen""",
            (user.id, user.username or "", user.first_name or "", lang, now_iso(), now_iso()),
        )
        return lang


def db_get_lang(user_id: int) -> str:
    with db_connect() as conn:
        row = conn.execute("SELECT language FROM users WHERE user_id=?", (user_id,)).fetchone()
        return row["language"] if row else "uz"


def db_set_lang(user_id: int, lang: str) -> None:
    with db_connect() as conn:
        conn.execute("UPDATE users SET language=?, last_seen=? WHERE user_id=?", (lang, now_iso(), user_id))


def db_create_order(user_id: int, username: str, draft: dict[str, Any]) -> int:
    with db_connect() as conn:
        cur = conn.execute(
            """INSERT INTO orders(user_id, username, customer_name, phone, service, brief,
               budget, deadline, attachment_type, attachment_file_id, status, created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                user_id,
                username,
                draft["name"],
                draft["phone"],
                draft["service"],
                draft["brief"],
                draft.get("budget", ""),
                draft.get("deadline", ""),
                draft.get("attachment_type", ""),
                draft.get("attachment_file_id", ""),
                "new",
                now_iso(),
            ),
        )
        return int(cur.lastrowid)


def db_get_order(order_id: int) -> sqlite3.Row | None:
    with db_connect() as conn:
        return conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()


def db_update_order_status(order_id: int, status: str) -> bool:
    with db_connect() as conn:
        cur = conn.execute("UPDATE orders SET status=? WHERE id=?", (status, order_id))
        return cur.rowcount > 0


def db_user_orders(user_id: int, limit: int = 8) -> list[sqlite3.Row]:
    with db_connect() as conn:
        return conn.execute(
            "SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT ?", (user_id, limit)
        ).fetchall()


def db_recent_orders(limit: int = 10) -> list[sqlite3.Row]:
    with db_connect() as conn:
        return conn.execute("SELECT * FROM orders ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


def db_order_stats() -> tuple[int, int, dict[str, int]]:
    with db_connect() as conn:
        users = conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
        total = conn.execute("SELECT COUNT(*) AS n FROM orders").fetchone()["n"]
        rows = conn.execute("SELECT status, COUNT(*) AS n FROM orders GROUP BY status").fetchall()
        return int(users), int(total), {r["status"]: int(r["n"]) for r in rows}


def db_all_orders() -> list[sqlite3.Row]:
    with db_connect() as conn:
        return conn.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()


def db_all_user_ids() -> list[int]:
    with db_connect() as conn:
        return [int(r["user_id"]) for r in conn.execute("SELECT user_id FROM users").fetchall()]


def db_create_review(user_id: int, name: str, review_text: str) -> int:
    with db_connect() as conn:
        cur = conn.execute(
            "INSERT INTO reviews(user_id, display_name, review_text, status, created_at) VALUES(?,?,?,?,?)",
            (user_id, name, review_text, "pending", now_iso()),
        )
        return int(cur.lastrowid)


def db_get_review(review_id: int) -> sqlite3.Row | None:
    with db_connect() as conn:
        return conn.execute("SELECT * FROM reviews WHERE id=?", (review_id,)).fetchone()


def db_set_review_status(review_id: int, status: str) -> None:
    with db_connect() as conn:
        conn.execute("UPDATE reviews SET status=? WHERE id=?", (status, review_id))


def db_approved_reviews(limit: int = 5) -> list[sqlite3.Row]:
    with db_connect() as conn:
        return conn.execute(
            "SELECT * FROM reviews WHERE status='approved' ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()


# ---------------------------------------------------------------------------
# 4. KEYBOARDS AND SMALL HELPERS
# ---------------------------------------------------------------------------
def main_menu(lang: str) -> InlineKeyboardMarkup:
    labels = (
        ["📁 Portfolio", "💼 Xizmatlar", "🛒 Buyurtma berish", "📦 Buyurtmalarim", "⭐ Fikrlar", "📞 Aloqa", "❓ FAQ", "🌐 Til"]
        if lang == "uz"
        else ["📁 Портфолио", "💼 Услуги", "🛒 Оформить заказ", "📦 Мои заказы", "⭐ Отзывы", "📞 Контакты", "❓ FAQ", "🌐 Язык"]
    )
    callbacks = ["menu:portfolio", "menu:services", "order:start", "menu:myorders", "menu:reviews", "menu:contacts", "menu:faq", "menu:language"]
    rows = [[InlineKeyboardButton(labels[i], callback_data=callbacks[i])] for i in range(len(labels))]
    return InlineKeyboardMarkup(rows)


def cancel_keyboard(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton(tr(lang, "cancel"), callback_data="order:cancel")]])


def service_keyboard(lang: str = "uz") -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(SERVICE_NAMES_RU[sid] if lang == "ru" else name, callback_data=f"order:service:{sid}")]
        for sid, name, _ in SERVICES
    ]
    rows.append([InlineKeyboardButton(tr(lang, "cancel"), callback_data="order:cancel")])
    return InlineKeyboardMarkup(rows)


def admin_order_keyboard(order_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("✅ Qabul qilish", callback_data=f"admin:status:{order_id}:accepted")],
            [InlineKeyboardButton("⏳ Jarayonda", callback_data=f"admin:status:{order_id}:progress")],
            [InlineKeyboardButton("🏁 Bajarildi", callback_data=f"admin:status:{order_id}:done")],
            [InlineKeyboardButton("❌ Bekor qilish", callback_data=f"admin:status:{order_id}:cancelled")],
        ]
    )


def status_label(status: str, lang: str = "uz") -> str:
    key = {
        "new": "status_new",
        "accepted": "status_accepted",
        "progress": "status_progress",
        "done": "status_done",
        "cancelled": "status_cancelled",
    }.get(status, "status_new")
    return tr(lang, key)


def is_admin(user_id: int | None) -> bool:
    return bool(ADMIN_ID and user_id == ADMIN_ID)


def admin_order_text(order: sqlite3.Row) -> str:
    username = f"@{safe(order['username'])}" if order["username"] else "—"
    attachment = "Bor" if order["attachment_file_id"] else "Yo'q"
    return (
        f"🆕 <b>Yangi buyurtma #{order['id']}</b>\n\n"
        f"👤 <b>Mijoz:</b> {safe(order['customer_name'])}\n"
        f"🆔 <b>Telegram:</b> {username} (<code>{order['user_id']}</code>)\n"
        f"📞 <b>Telefon:</b> {safe(order['phone'])}\n"
        f"💼 <b>Xizmat:</b> {safe(order['service'])}\n"
        f"📝 <b>Vazifa:</b> {safe(order['brief'])}\n"
        f"💰 <b>Budjet:</b> {safe(order['budget'])}\n"
        f"⏰ <b>Muddat:</b> {safe(order['deadline'])}\n"
        f"📎 <b>Ilova:</b> {attachment}\n"
        f"📌 <b>Holat:</b> {safe(status_label(order['status']))}\n"
        f"🗓 <b>Sana:</b> {safe(order['created_at'])}"
    )


async def send_admin_order(context: ContextTypes.DEFAULT_TYPE, order_id: int) -> None:
    if not ADMIN_ID:
        logger.error("ADMIN_ID sozlanmagan; buyurtma admin'ga yuborilmadi")
        return
    order = db_get_order(order_id)
    if not order:
        return
    await context.bot.send_message(
        chat_id=ADMIN_ID,
        text=admin_order_text(order),
        parse_mode=ParseMode.HTML,
        reply_markup=admin_order_keyboard(order_id),
    )
    file_id = order["attachment_file_id"]
    if file_id:
        caption = f"Buyurtma #{order_id} ilovasi"
        kind = order["attachment_type"]
        if kind == "photo":
            await context.bot.send_photo(chat_id=ADMIN_ID, photo=file_id, caption=caption)
        elif kind == "video":
            await context.bot.send_video(chat_id=ADMIN_ID, video=file_id, caption=caption)
        else:
            await context.bot.send_document(chat_id=ADMIN_ID, document=file_id, caption=caption)


# ---------------------------------------------------------------------------
# 5. USER COMMANDS AND MAIN MENU
# ---------------------------------------------------------------------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.effective_message:
        return
    lang = db_touch_user(user)
    await update.effective_message.reply_text(
        tr(lang, "welcome", name=safe(user.first_name or "")),
        parse_mode=ParseMode.HTML,
        reply_markup=main_menu(lang),
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    lang = db_touch_user(user) if user else "uz"
    text = (
        "Buyruqlar:\n/start — bosh menyu\n/myorders — buyurtmalarim\n/review — fikr qoldirish\n/help — yordam"
        if lang == "uz"
        else "Команды:\n/start — главное меню\n/myorders — мои заказы\n/review — оставить отзыв\n/help — помощь"
    )
    await update.effective_message.reply_text(text, reply_markup=main_menu(lang))


async def myorders_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user:
        return
    lang = db_touch_user(user)
    await show_user_orders(update.effective_message, context, user.id, lang)


async def menu_router(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not update.effective_user:
        return
    await query.answer()
    lang = db_touch_user(update.effective_user)
    action = (query.data or "").split(":", 1)[1]

    if action == "portfolio":
        text = tr(lang, "portfolio", owner=safe(OWNER_NAME), title=safe(OWNER_TITLE), bio=safe(OWNER_BIO))
        rows: list[list[InlineKeyboardButton]] = []
        if PORTFOLIO_URL.startswith(("https://", "http://")):
            rows.append([InlineKeyboardButton("🌐 To'liq portfolio" if lang == "uz" else "🌐 Полное портфолио", url=PORTFOLIO_URL)])
        if PORTFOLIO_FILE_URL.startswith(("https://", "http://")):
            rows.append([InlineKeyboardButton("📥 Portfolio PDF" if lang == "uz" else "📥 Портфолио PDF", url=PORTFOLIO_FILE_URL)])
        if CV_URL.startswith(("https://", "http://")):
            rows.append([InlineKeyboardButton("📄 CV / Resume" if lang == "uz" else "📄 Резюме", url=CV_URL)])
        project_lines = []
        for project in PROJECTS[:5]:
            if not isinstance(project, dict):
                continue
            title = safe(str(project.get("title", "Loyiha"))[:80])
            category = safe(str(project.get("category", "Loyiha"))[:60])
            description = safe(str(project.get("description", ""))[:250])
            link = str(project.get("url", "")).strip()
            line = f"<b>{title}</b> · {category}\n{description}"
            if link.startswith(("https://", "http://")):
                link_label = "Loyihani ko'rish" if lang == "uz" else "Открыть проект"
                line += f'\n<a href="{safe(link)}">{link_label}</a>' 
            project_lines.append(line)
        if project_lines:
            heading = "📌 <b>Loyihalarim</b>" if lang == "uz" else "📌 <b>Мои проекты</b>"
            text += "\n\n" + heading + "\n\n" + "\n\n".join(project_lines)
        rows.append([InlineKeyboardButton("🛒 Buyurtma berish" if lang == "uz" else "🛒 Оформить заказ", callback_data="order:start")])
        rows.append([InlineKeyboardButton("⬅️ Asosiy menyu" if lang == "uz" else "⬅️ Главное меню", callback_data="menu:home")])
        await query.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(rows), disable_web_page_preview=True)
        return

    if action == "services":
        items = "\n".join(
            f"• <b>{safe(SERVICE_NAMES_RU[sid] if lang == 'ru' else name)}</b> — "
            f"{safe(SERVICE_DESCRIPTIONS_RU[sid] if lang == 'ru' else desc)}"
            for sid, name, desc in SERVICES
        )
        kb = InlineKeyboardMarkup(
            [[InlineKeyboardButton("🛒 Buyurtma berish" if lang == "uz" else "🛒 Оформить заказ", callback_data="order:start")],
             [InlineKeyboardButton("⬅️ Asosiy menyu" if lang == "uz" else "⬅️ Главное меню", callback_data="menu:home")]]
        )
        await query.message.reply_text(tr(lang, "services", items=items), parse_mode=ParseMode.HTML, reply_markup=kb)
        return

    if action == "contacts":
        email_line = f"✉️ {safe(OWNER_EMAIL)}" if OWNER_EMAIL else ""
        await query.message.reply_text(
            tr(lang, "contacts", owner=safe(OWNER_NAME), phone=safe(OWNER_PHONE), telegram=safe(OWNER_TELEGRAM), email=email_line),
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🛒 Buyurtma berish" if lang == "uz" else "🛒 Оформить заказ", callback_data="order:start")]]),
        )
        return

    if action == "faq":
        await query.message.reply_text(tr(lang, "faq"), parse_mode=ParseMode.HTML)
        return

    if action == "myorders":
        await show_user_orders(query.message, context, update.effective_user.id, lang)
        return

    if action == "reviews":
        reviews = db_approved_reviews()
        if not reviews:
            text = tr(lang, "no_reviews")
        else:
            chunks = []
            for review in reviews:
                review_body = str(review["review_text"])[:350]
                if len(str(review["review_text"])) > 350:
                    review_body += "…"
                chunks.append(f"⭐ <b>{safe(review['display_name'])}</b>\n{safe(review_body)}")
            text = ("⭐ <b>Fikr-mulohazalar</b>\n\n" if lang == "uz" else "⭐ <b>Отзывы</b>\n\n") + "\n\n".join(chunks)
        await query.message.reply_text(
            text,
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✍️ Fikr qoldirish" if lang == "uz" else "✍️ Оставить отзыв", callback_data="menu:review")]]),
        )
        return

    if action == "language":
        await query.message.reply_text(
            tr(lang, "language"),
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("🇺🇿 O'zbekcha", callback_data="lang:uz"), InlineKeyboardButton("🇷🇺 Русский", callback_data="lang:ru")]]
            ),
        )
        return

    if action == "home":
        await query.message.reply_text(tr(lang, "menu"), reply_markup=main_menu(lang))
        return


async def language_router(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not update.effective_user:
        return
    lang = "ru" if query.data == "lang:ru" else "uz"
    db_touch_user(update.effective_user)
    db_set_lang(update.effective_user.id, lang)
    await query.answer(tr(lang, "language_saved"))
    await query.message.reply_text(tr(lang, "menu"), reply_markup=main_menu(lang))


async def show_user_orders(message, context: ContextTypes.DEFAULT_TYPE, user_id: int, lang: str) -> None:
    orders = db_user_orders(user_id)
    if not orders:
        await message.reply_text(tr(lang, "no_orders"))
        return
    lines = []
    buttons = []
    for order in orders:
        lines.append(
            f"<b>#{order['id']}</b> · {safe(order['service'])}\n"
            f"Holat: <b>{safe(status_label(order['status'], lang))}</b> · {safe(order['created_at'])}"
        )
        if order["status"] == "new":
            cancel_label = f"❌ #{order['id']} buyurtmani bekor qilish" if lang == "uz" else f"❌ Отменить заказ #{order['id']}"
            buttons.append([InlineKeyboardButton(cancel_label, callback_data=f"my:cancel:{order['id']}")])
    await message.reply_text(
        tr(lang, "myorders", items="\n\n".join(lines)),
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(buttons) if buttons else None,
    )


async def cancel_user_order(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not update.effective_user:
        return
    await query.answer()
    parts = (query.data or "").split(":")
    if len(parts) != 3 or not parts[2].isdigit():
        return
    order_id = int(parts[2])
    order = db_get_order(order_id)
    lang = db_get_lang(update.effective_user.id)
    if not order or int(order["user_id"]) != update.effective_user.id:
        await query.message.reply_text("Buyurtma topilmadi.")
        return
    if order["status"] != "new":
        await query.message.reply_text("Bu buyurtmani endi bekor qilib bo'lmaydi.")
        return
    db_update_order_status(order_id, "cancelled")
    await query.message.reply_text("Buyurtma bekor qilindi." if lang == "uz" else "Заказ отменён.")
    if ADMIN_ID:
        try:
            await context.bot.send_message(ADMIN_ID, f"Mijoz #{order_id} buyurtmasini bekor qildi.")
        except Exception:
            logger.exception("Admin'ga bekor qilish xabari yuborilmadi")


# ---------------------------------------------------------------------------
# 6. ORDER CONVERSATION
# ---------------------------------------------------------------------------
(ORDER_SERVICE, ORDER_NAME, ORDER_PHONE, ORDER_BRIEF, ORDER_BUDGET,
 ORDER_DEADLINE, ORDER_ATTACHMENT, ORDER_CONFIRM) = range(8)


async def order_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    if not query or not update.effective_user:
        return ConversationHandler.END
    await query.answer()
    lang = db_touch_user(update.effective_user)
    context.user_data["draft_order"] = {}
    await query.message.reply_text(tr(lang, "choose_service"), reply_markup=service_keyboard(lang))
    return ORDER_SERVICE


async def order_select_service(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    if not query or not update.effective_user:
        return ConversationHandler.END
    await query.answer()
    service_id = (query.data or "").split(":")[-1]
    if service_id not in SERVICE_BY_ID:
        return ORDER_SERVICE
    lang = db_get_lang(update.effective_user.id)
    context.user_data.setdefault("draft_order", {})["service"] = SERVICE_NAMES_RU[service_id] if lang == "ru" else SERVICE_BY_ID[service_id]
    await query.message.reply_text(tr(lang, "ask_name"), reply_markup=cancel_keyboard(lang))
    return ORDER_NAME


async def order_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user
    lang = db_get_lang(user.id)
    value = (update.effective_message.text or "").strip()
    if len(value) < 2 or len(value) > 100:
        await update.effective_message.reply_text("Ismni 2–100 belgi oralig'ida kiriting." if lang == "uz" else "Введите имя длиной от 2 до 100 символов.")
        return ORDER_NAME
    context.user_data["draft_order"]["name"] = value
    keyboard = ReplyKeyboardMarkup(
        [[KeyboardButton(tr(lang, "phone_button"), request_contact=True)], [KeyboardButton(tr(lang, "cancel"))]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await update.effective_message.reply_text(tr(lang, "ask_phone"), reply_markup=keyboard)
    return ORDER_PHONE


async def order_phone(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user
    lang = db_get_lang(user.id)
    phone = ""
    if update.effective_message.contact:
        contact = update.effective_message.contact
        if contact.user_id and contact.user_id != user.id:
            await update.effective_message.reply_text("Iltimos, o'zingizning raqamingizni yuboring." if lang == "uz" else "Пожалуйста, отправьте свой номер.")
            return ORDER_PHONE
        phone = contact.phone_number or ""
    else:
        phone = (update.effective_message.text or "").strip()
        if phone == tr(lang, "cancel"):
            context.user_data.pop("draft_order", None)
            await update.effective_message.reply_text(tr(lang, "order_cancelled"), reply_markup=main_menu(lang))
            return ConversationHandler.END
    digits = re.sub(r"\D", "", phone)
    if len(digits) < 7 or len(digits) > 15:
        await update.effective_message.reply_text("Telefon raqam noto'g'ri. Qayta yuboring." if lang == "uz" else "Неверный номер. Попробуйте ещё раз.")
        return ORDER_PHONE
    context.user_data["draft_order"]["phone"] = phone
    await update.effective_message.reply_text(tr(lang, "ask_brief"), reply_markup=ReplyKeyboardRemove())
    return ORDER_BRIEF


async def order_brief(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    lang = db_get_lang(update.effective_user.id)
    value = (update.effective_message.text or "").strip()
    if len(value) < 5 or len(value) > 3000:
        await update.effective_message.reply_text("Kamida 5 ta belgi va ko'pi bilan 3000 ta belgi yozing." if lang == "uz" else "Напишите от 5 до 3000 символов.")
        return ORDER_BRIEF
    context.user_data["draft_order"]["brief"] = value
    await update.effective_message.reply_text(tr(lang, "ask_budget"), reply_markup=cancel_keyboard(lang))
    return ORDER_BUDGET


async def order_budget(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    lang = db_get_lang(update.effective_user.id)
    value = (update.effective_message.text or "").strip()
    if len(value) > 150:
        await update.effective_message.reply_text("150 belgidan oshirmang." if lang == "uz" else "Не более 150 символов.")
        return ORDER_BUDGET
    context.user_data["draft_order"]["budget"] = value or "Kelishiladi"
    await update.effective_message.reply_text(tr(lang, "ask_deadline"), reply_markup=cancel_keyboard(lang))
    return ORDER_DEADLINE


async def order_deadline(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    lang = db_get_lang(update.effective_user.id)
    value = (update.effective_message.text or "").strip()
    if len(value) > 150:
        await update.effective_message.reply_text("150 belgidan oshirmang." if lang == "uz" else "Не более 150 символов.")
        return ORDER_DEADLINE
    context.user_data["draft_order"]["deadline"] = value or "Kelishiladi"
    await update.effective_message.reply_text(
        tr(lang, "ask_attachment"),
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(tr(lang, "skip"), callback_data="order:skip_attachment")], [InlineKeyboardButton(tr(lang, "cancel"), callback_data="order:cancel")]]),
    )
    return ORDER_ATTACHMENT


async def order_attachment(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    message = update.effective_message
    draft = context.user_data.setdefault("draft_order", {})
    if message.photo:
        draft["attachment_type"] = "photo"
        draft["attachment_file_id"] = message.photo[-1].file_id
    elif message.document:
        draft["attachment_type"] = "document"
        draft["attachment_file_id"] = message.document.file_id
    elif message.video:
        draft["attachment_type"] = "video"
        draft["attachment_file_id"] = message.video.file_id
    else:
        lang = db_get_lang(update.effective_user.id)
        await message.reply_text("Faqat rasm, video yoki hujjat yuboring yoki o'tkazib yuboring." if lang == "uz" else "Отправьте изображение, видео или документ либо пропустите шаг.")
        return ORDER_ATTACHMENT
    return await show_order_confirmation(update, context)


async def order_skip_attachment(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    if not query:
        return ConversationHandler.END
    await query.answer()
    return await show_order_confirmation(update, context)


async def show_order_confirmation(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user
    lang = db_get_lang(user.id)
    d = context.user_data.get("draft_order", {})
    attachment = ("Biriktirilgan" if lang == "uz" else "Прикреплено") if d.get("attachment_file_id") else ("Yo'q" if lang == "uz" else "Нет")
    text = tr(
        lang,
        "confirm",
        service=safe(d.get("service", "")),
        name=safe(d.get("name", "")),
        phone=safe(d.get("phone", "")),
        brief=safe(d.get("brief", "")),
        budget=safe(d.get("budget", "")),
        deadline=safe(d.get("deadline", "")),
        attachment=safe(attachment),
    )
    keyboard = InlineKeyboardMarkup(
        [[InlineKeyboardButton(tr(lang, "confirm_yes"), callback_data="order:confirm")],
         [InlineKeyboardButton(tr(lang, "cancel"), callback_data="order:cancel")]]
    )
    if update.callback_query:
        await update.callback_query.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
    else:
        await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
    return ORDER_CONFIRM


async def order_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    user = update.effective_user
    if not query or not user:
        return ConversationHandler.END
    await query.answer()
    draft = context.user_data.get("draft_order")
    if not draft or not all(draft.get(k) for k in ("name", "phone", "service", "brief")):
        await query.message.reply_text("Buyurtma ma'lumotlari topilmadi. /start orqali qayta urinib ko'ring.")
        return ConversationHandler.END
    order_id = db_create_order(user.id, user.username or "", draft)
    context.user_data.pop("draft_order", None)
    lang = db_get_lang(user.id)
    await query.message.reply_text(tr(lang, "order_sent", order_id=order_id), parse_mode=ParseMode.HTML, reply_markup=main_menu(lang))
    try:
        await send_admin_order(context, order_id)
    except Exception:
        logger.exception("Buyurtma admin'ga yuborilmadi: #%s", order_id)
        await query.message.reply_text("Buyurtma bazaga saqlandi, lekin admin xabari yuborilmadi. Admin bot sozlamalarini tekshirishi kerak.")
    return ConversationHandler.END


async def order_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    if query:
        await query.answer()
        user = update.effective_user
        lang = db_get_lang(user.id) if user else "uz"
        await query.message.reply_text(tr(lang, "order_cancelled"), reply_markup=main_menu(lang))
    else:
        lang = db_get_lang(update.effective_user.id)
        await update.effective_message.reply_text(tr(lang, "order_cancelled"), reply_markup=main_menu(lang))
    context.user_data.pop("draft_order", None)
    return ConversationHandler.END


# ---------------------------------------------------------------------------
# 7. REVIEWS — users submit, admin approves before publication.
# ---------------------------------------------------------------------------
REVIEW_TEXT = 20


async def review_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user
    if not user:
        return ConversationHandler.END
    lang = db_touch_user(user)
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.message.reply_text(tr(lang, "review_prompt"), reply_markup=cancel_keyboard(lang))
    else:
        await update.effective_message.reply_text(tr(lang, "review_prompt"), reply_markup=cancel_keyboard(lang))
    return REVIEW_TEXT


async def review_save(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user
    lang = db_get_lang(user.id)
    review_text = (update.effective_message.text or "").strip()
    if len(review_text) < 5 or len(review_text) > 1500:
        await update.effective_message.reply_text("Fikr 5–1500 belgi bo'lishi kerak." if lang == "uz" else "Отзыв должен содержать от 5 до 1500 символов.")
        return REVIEW_TEXT
    review_id = db_create_review(user.id, user.first_name or "Mijoz", review_text)
    await update.effective_message.reply_text(tr(lang, "review_sent"), reply_markup=main_menu(lang))
    if ADMIN_ID:
        keyboard = InlineKeyboardMarkup(
            [[InlineKeyboardButton("✅ E'lon qilish", callback_data=f"admin:review:{review_id}:approve"),
              InlineKeyboardButton("🗑 Rad etish", callback_data=f"admin:review:{review_id}:reject")]]
        )
        try:
            await context.bot.send_message(
                ADMIN_ID,
                f"⭐ <b>Yangi fikr #{review_id}</b>\nMuallif: {safe(user.first_name)} (<code>{user.id}</code>)\n\n{safe(review_text)}",
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
        except Exception:
            logger.exception("Admin'ga fikr yuborilmadi")
    return ConversationHandler.END


async def review_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    if query:
        await query.answer()
        lang = db_get_lang(update.effective_user.id)
        await query.message.reply_text(tr(lang, "order_cancelled"), reply_markup=main_menu(lang))
    return ConversationHandler.END


# ---------------------------------------------------------------------------
# 8. ADMIN PANEL, ORDER STATUS, EXPORT AND BROADCAST
# ---------------------------------------------------------------------------
async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not is_admin(user.id):
        await update.effective_message.reply_text("Bu bo'lim faqat admin uchun.")
        return
    keyboard = InlineKeyboardMarkup(
        [[InlineKeyboardButton("📥 Buyurtmalar", callback_data="admin:list")],
         [InlineKeyboardButton("📊 Statistika", callback_data="admin:stats")],
         [InlineKeyboardButton("📤 CSV eksport", callback_data="admin:export")]]
    )
    await update.effective_message.reply_text("🛠 <b>Admin panel</b>", parse_mode=ParseMode.HTML, reply_markup=keyboard)


async def orders_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        await update.effective_message.reply_text("Bu buyruq faqat admin uchun.")
        return
    await send_admin_order_list(update.effective_message)


async def send_admin_order_list(message) -> None:
    orders = db_recent_orders(10)
    if not orders:
        await message.reply_text("Hozircha buyurtmalar yo'q.")
        return
    keyboard = InlineKeyboardMarkup(
        [[InlineKeyboardButton(f"#{o['id']} · {o['customer_name'][:24]} · {status_label(o['status'])}", callback_data=f"admin:view:{o['id']}")] for o in orders]
    )
    await message.reply_text("📥 <b>Oxirgi buyurtmalar</b>", parse_mode=ParseMode.HTML, reply_markup=keyboard)


async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        await update.effective_message.reply_text("Bu buyruq faqat admin uchun.")
        return
    users, total, stats = db_order_stats()
    text = (
        f"📊 <b>Statistika</b>\n\n👥 Foydalanuvchilar: <b>{users}</b>\n"
        f"📦 Buyurtmalar: <b>{total}</b>\n"
        f"🆕 Yangi: {stats.get('new', 0)}\n✅ Qabul qilingan: {stats.get('accepted', 0)}\n"
        f"⏳ Jarayonda: {stats.get('progress', 0)}\n🏁 Bajarilgan: {stats.get('done', 0)}\n❌ Bekor qilingan: {stats.get('cancelled', 0)}"
    )
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML)


async def export_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        await update.effective_message.reply_text("Bu buyruq faqat admin uchun.")
        return
    rows = db_all_orders()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["id", "user_id", "username", "customer_name", "phone", "service", "brief", "budget", "deadline", "status", "created_at"])
    for row in rows:
        writer.writerow([row[k] for k in ("id", "user_id", "username", "customer_name", "phone", "service", "brief", "budget", "deadline", "status", "created_at")])
    payload = io.BytesIO(output.getvalue().encode("utf-8-sig"))
    payload.seek(0)
    await update.effective_message.reply_document(InputFile(payload, filename="buyurtmalar.csv"), caption=f"Jami buyurtmalar: {len(rows)}")


async def admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    user = update.effective_user
    if not query or not user:
        return
    if not is_admin(user.id):
        await query.answer("Admin uchun", show_alert=True)
        return
    await query.answer()
    parts = (query.data or "").split(":")
    if parts[1] == "list":
        await send_admin_order_list(query.message)
        return
    if parts[1] == "stats":
        users, total, stats = db_order_stats()
        await query.message.reply_text(
            f"📊 Foydalanuvchilar: {users}\nBuyurtmalar: {total}\nYangi: {stats.get('new', 0)}\nQabul: {stats.get('accepted', 0)}\nJarayonda: {stats.get('progress', 0)}\nBajarildi: {stats.get('done', 0)}\nBekor: {stats.get('cancelled', 0)}"
        )
        return
    if parts[1] == "export":
        await export_command(update, context)
        return
    if len(parts) == 3 and parts[1] == "view" and parts[2].isdigit():
        order = db_get_order(int(parts[2]))
        if not order:
            await query.message.reply_text("Buyurtma topilmadi.")
            return
        await query.message.reply_text(admin_order_text(order), parse_mode=ParseMode.HTML, reply_markup=admin_order_keyboard(int(order["id"])))
        return
    if len(parts) == 4 and parts[1] == "status" and parts[2].isdigit():
        order_id, status = int(parts[2]), parts[3]
        allowed = {"accepted", "progress", "done", "cancelled"}
        if status not in allowed:
            return
        order = db_get_order(order_id)
        if not order:
            await query.message.reply_text("Buyurtma topilmadi.")
            return
        if order["status"] == status:
            await query.message.reply_text("Holat o'zgarmagan.")
            return
        db_update_order_status(order_id, status)
        await query.message.reply_text(f"Buyurtma #{order_id}: {status_label(status)}")
        try:
            lang = db_get_lang(int(order["user_id"]))
            await context.bot.send_message(
                int(order["user_id"]),
                tr(lang, "order_status", order_id=order_id, status=safe(status_label(status, lang))),
                parse_mode=ParseMode.HTML,
            )
        except Exception:
            logger.exception("Mijozga buyurtma holati yuborilmadi: #%s", order_id)
        return
    if len(parts) == 4 and parts[1] == "review" and parts[2].isdigit():
        review_id, action = int(parts[2]), parts[3]
        review = db_get_review(review_id)
        if not review:
            await query.message.reply_text("Fikr topilmadi.")
            return
        if action == "approve":
            db_set_review_status(review_id, "approved")
            await query.message.reply_text(f"Fikr #{review_id} e'lon qilindi.")
            try:
                await context.bot.send_message(int(review["user_id"]), "Fikringiz e'lon qilindi. Rahmat! ⭐")
            except Exception:
                pass
        elif action == "reject":
            db_set_review_status(review_id, "rejected")
            await query.message.reply_text(f"Fikr #{review_id} rad etildi.")
        return


BROADCAST_TEXT, BROADCAST_CONFIRM = range(30, 32)


async def broadcast_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not is_admin(update.effective_user.id):
        await update.effective_message.reply_text("Bu buyruq faqat admin uchun.")
        return ConversationHandler.END
    await update.effective_message.reply_text("Barcha foydalanuvchilarga yuboriladigan xabar matnini yozing. Bekor qilish: /cancel")
    return BROADCAST_TEXT


async def broadcast_preview(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    message = (update.effective_message.text or "").strip()
    if not message or len(message) > 4000:
        await update.effective_message.reply_text("Xabar 1–4000 belgi bo'lishi kerak. Qayta kiriting.")
        return BROADCAST_TEXT
    context.user_data["broadcast_text"] = message
    count = len(db_all_user_ids())
    keyboard = InlineKeyboardMarkup(
        [[InlineKeyboardButton("✅ Yuborish", callback_data="broadcast:send"), InlineKeyboardButton("❌ Bekor qilish", callback_data="broadcast:cancel")]]
    )
    await update.effective_message.reply_text(
        f"<b>Ko'rib chiqing:</b>\n\n{safe(message)}\n\nTaxminiy qabul qiluvchilar: <b>{count}</b>",
        parse_mode=ParseMode.HTML,
        reply_markup=keyboard,
    )
    return BROADCAST_CONFIRM


async def broadcast_finish(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    if not query or not is_admin(update.effective_user.id):
        return ConversationHandler.END
    await query.answer()
    if query.data == "broadcast:cancel":
        context.user_data.pop("broadcast_text", None)
        await query.message.reply_text("Tarqatish bekor qilindi.")
        return ConversationHandler.END
    text = context.user_data.pop("broadcast_text", "")
    success = 0
    failed = 0
    for user_id in db_all_user_ids():
        try:
            await context.bot.send_message(user_id, text)
            success += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.04)
    await query.message.reply_text(f"Tarqatish yakunlandi. Yuborildi: {success}; xatolik: {failed}.")
    return ConversationHandler.END


async def cancel_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.pop("draft_order", None)
    context.user_data.pop("broadcast_text", None)
    user = update.effective_user
    lang = db_get_lang(user.id) if user else "uz"
    await update.effective_message.reply_text(tr(lang, "order_cancelled"), reply_markup=main_menu(lang))
    return ConversationHandler.END


# ---------------------------------------------------------------------------
# 9. APPLICATION SETUP
# ---------------------------------------------------------------------------
if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN topilmadi. .env fayliga BOT_TOKEN qiymatini kiriting.")
if not ADMIN_ID:
    raise RuntimeError("ADMIN_ID noto'g'ri yoki kiritilmagan. Adminning raqamli Telegram ID'sini kiriting.")

init_db()


async def post_init(app: Application) -> None:
    await app.bot.set_my_commands(
        [
            BotCommand("start", "Bosh menyu / Главное меню"),
            BotCommand("myorders", "Buyurtmalarim / Мои заказы"),
            BotCommand("review", "Fikr qoldirish / Оставить отзыв"),
            BotCommand("help", "Yordam / Помощь"),
        ]
    )


application = Application.builder().token(BOT_TOKEN).post_init(post_init).build()

order_conversation = ConversationHandler(
    entry_points=[CallbackQueryHandler(order_start, pattern=r"^order:start$")],
    states={
        ORDER_SERVICE: [CallbackQueryHandler(order_select_service, pattern=r"^order:service:")],
        ORDER_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, order_name)],
        ORDER_PHONE: [MessageHandler((filters.CONTACT | filters.TEXT) & ~filters.COMMAND, order_phone)],
        ORDER_BRIEF: [MessageHandler(filters.TEXT & ~filters.COMMAND, order_brief)],
        ORDER_BUDGET: [MessageHandler(filters.TEXT & ~filters.COMMAND, order_budget)],
        ORDER_DEADLINE: [MessageHandler(filters.TEXT & ~filters.COMMAND, order_deadline)],
        ORDER_ATTACHMENT: [
            CallbackQueryHandler(order_skip_attachment, pattern=r"^order:skip_attachment$"),
            MessageHandler(filters.PHOTO | filters.VIDEO | filters.Document.ALL, order_attachment),
        ],
        ORDER_CONFIRM: [CallbackQueryHandler(order_confirm, pattern=r"^order:confirm$")],
    },
    fallbacks=[CallbackQueryHandler(order_cancel, pattern=r"^order:cancel$"), CommandHandler("cancel", cancel_command)],
    allow_reentry=True,
    per_user=True,
    per_chat=True,
)

review_conversation = ConversationHandler(
    entry_points=[CommandHandler("review", review_start), CallbackQueryHandler(review_start, pattern=r"^menu:review$")],
    states={REVIEW_TEXT: [MessageHandler(filters.TEXT & ~filters.COMMAND, review_save)]},
    fallbacks=[CallbackQueryHandler(review_cancel, pattern=r"^order:cancel$"), CommandHandler("cancel", cancel_command)],
    allow_reentry=True,
    per_user=True,
    per_chat=True,
)

broadcast_conversation = ConversationHandler(
    entry_points=[CommandHandler("broadcast", broadcast_start)],
    states={
        BROADCAST_TEXT: [MessageHandler(filters.TEXT & ~filters.COMMAND, broadcast_preview)],
        BROADCAST_CONFIRM: [CallbackQueryHandler(broadcast_finish, pattern=r"^broadcast:(send|cancel)$")],
    },
    fallbacks=[CommandHandler("cancel", cancel_command)],
    allow_reentry=True,
    per_user=True,
    per_chat=True,
)

application.add_handler(order_conversation)
application.add_handler(review_conversation)
application.add_handler(broadcast_conversation)
application.add_handler(CommandHandler("start", start))
application.add_handler(CommandHandler("help", help_command))
application.add_handler(CommandHandler("myorders", myorders_command))
application.add_handler(CommandHandler("admin", admin_command))
application.add_handler(CommandHandler("orders", orders_command))
application.add_handler(CommandHandler("stats", stats_command))
application.add_handler(CommandHandler("export", export_command))
application.add_handler(CommandHandler("cancel", cancel_command))
application.add_handler(CallbackQueryHandler(menu_router, pattern=r"^menu:(portfolio|services|contacts|faq|myorders|reviews|language|home)$"))
application.add_handler(CallbackQueryHandler(language_router, pattern=r"^lang:(uz|ru)$"))
application.add_handler(CallbackQueryHandler(cancel_user_order, pattern=r"^my:cancel:\d+$"))
application.add_handler(CallbackQueryHandler(admin_callback, pattern=r"^admin:"))


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.error("Unhandled Telegram update error", exc_info=context.error)


application.add_error_handler(error_handler)


# ---------------------------------------------------------------------------
# 10. RENDER WEBHOOK SERVER
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(_: FastAPI):
    # Check the public URL before starting PTB so a bad Render configuration
    # cannot leave the Telegram application half-started.
    if not PUBLIC_URL:
        raise RuntimeError(
            "Webhook rejimi uchun Render'da RENDER_EXTERNAL_URL avtomatik bo'lishi "
            "kerak yoki PUBLIC_URL ni https://... ko'rinishida kiriting."
        )

    initialized = False
    started = False
    webhook_url = f"{PUBLIC_URL}/telegram"
    try:
        await application.initialize()
        initialized = True
        await post_init(application)
        await application.start()
        started = True
        await application.bot.set_webhook(
            url=webhook_url,
            secret_token=WEBHOOK_SECRET,
            allowed_updates=Update.ALL_TYPES,
            drop_pending_updates=False,
        )
        logger.info("Webhook muvaffaqiyatli ishga tushdi: %s", webhook_url)
        yield
    finally:
        if started:
            await application.stop()
        if initialized:
            await application.shutdown()


api = FastAPI(title="Portfolio Telegram Bot", lifespan=lifespan)


@api.get("/")
async def root() -> dict[str, str]:
    return {"status": "ok", "service": "portfolio-order-telegram-bot"}


@api.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "healthy"}


@api.post("/telegram")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> JSONResponse:
    if not x_telegram_bot_api_secret_token or not secrets.compare_digest(x_telegram_bot_api_secret_token, WEBHOOK_SECRET):
        raise HTTPException(status_code=403, detail="Invalid webhook secret")
    try:
        payload = await request.json()
        update = Update.de_json(payload, application.bot)
        await application.update_queue.put(update)
    except Exception as exc:
        logger.exception("Webhook update xatosi")
        raise HTTPException(status_code=500, detail="Update processing failed") from exc
    return JSONResponse({"ok": True})


def main() -> None:
    use_webhook = BOT_MODE == "webhook" or bool(os.getenv("RENDER_EXTERNAL_URL"))
    if use_webhook:
        logger.info("Render/webhook serveri ishga tushmoqda; PORT=%s", PORT)
        import uvicorn

        uvicorn.run(api, host="0.0.0.0", port=PORT, log_level="info")
    else:
        logger.info("Bot polling rejimida ishga tushmoqda")
        application.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=False)


if __name__ == "__main__":
    main()

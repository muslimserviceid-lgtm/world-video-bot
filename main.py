import os
import asyncio
import logging
import sqlite3
from contextlib import suppress

from aiohttp import web
from aiogram import Bot, Dispatcher, Router, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message, CallbackQuery,
    InlineKeyboardMarkup, InlineKeyboardButton
)

TOKEN = os.getenv("BOT_TOKEN")
if not TOKEN:
    raise RuntimeError("Environment variable BOT_TOKEN belum diatur.")

ADMIN_IDS = {
    int(x) for x in os.getenv("ADMIN_IDS", "").split(",")
    if x.strip().isdigit()
}

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)

bot = Bot(token=TOKEN)
dp = Dispatcher()
router = Router()
dp.include_router(router)

db = sqlite3.connect("worldbot.db")
db.execute("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    verified INTEGER DEFAULT 0
)
""")
db.execute("""
CREATE TABLE IF NOT EXISTS videos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT,
    country TEXT,
    category TEXT,
    file_id TEXT,
    approved INTEGER DEFAULT 0
)
""")
db.commit()


def main_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🔎 Cari", callback_data="search"),
            InlineKeyboardButton(text="🌍 Negara", callback_data="countries")
        ],
        [InlineKeyboardButton(text="📂 Kategori", callback_data="categories")],
        [InlineKeyboardButton(text="📤 Upload", callback_data="upload")]
    ])


def is_verified(user_id):
    result = db.execute(
        "SELECT verified FROM users WHERE user_id=?",
        (user_id,)
    ).fetchone()
    return bool(result and result[0])


def age_menu():
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="Saya berusia 18+",
            callback_data="age_yes"
        )
    ]])


@router.message(CommandStart())
async def start(message: Message):
    db.execute(
        "INSERT OR IGNORE INTO users(user_id) VALUES(?)",
        (message.from_user.id,)
    )
    db.commit()

    if not is_verified(message.from_user.id):
        await message.answer(
            "🔞 WORLD VIDEO BOT\n\n"
            "Khusus pengguna dewasa berusia 18 tahun "
            "atau lebih. Lanjutkan hanya jika memenuhi "
            "persyaratan usia dan hukum yang berlaku.",
            reply_markup=age_menu()
        )
        return

    await message.answer(
        "🌍 Selamat datang di WORLD VIDEO BOT!",
        reply_markup=main_menu()
    )


@router.callback_query(F.data == "age_yes")
async def age_verify(callback: CallbackQuery):
    db.execute(
        "INSERT OR IGNORE INTO users(user_id) VALUES(?)",
        (callback.from_user.id,)
    )
    db.execute(
        "UPDATE users SET verified=1 WHERE user_id=?",
        (callback.from_user.id,)
    )
    db.commit()

    await callback.message.edit_text(
        "Verifikasi pernyataan usia dicatat.",
        reply_markup=main_menu()
    )
    await callback.answer()


@router.callback_query(F.data == "search")
async def search(callback: CallbackQuery):
    if not is_verified(callback.from_user.id):
        await callback.answer("Verifikasi usia diperlukan.")
        return

    await callback.message.answer(
        "Ketik /search diikuti judul atau kata kunci."
    )
    await callback.answer()


@router.callback_query(F.data == "countries")
async def countries(callback: CallbackQuery):
    if not is_verified(callback.from_user.id):
        await callback.answer("Verifikasi usia diperlukan.")
        return

    rows = db.execute(
        "SELECT DISTINCT country FROM videos "
        "WHERE approved=1 AND country IS NOT NULL ORDER BY country"
    ).fetchall()

    text = "🌍 DAFTAR NEGARA\n\n"
    text += "\n".join("• " + row[0] for row in rows)
    await callback.message.answer(text if rows else "Belum ada katalog.")
    await callback.answer()


@router.callback_query(F.data == "categories")
async def categories(callback: CallbackQuery):
    if not is_verified(callback.from_user.id):
        await callback.answer("Verifikasi usia diperlukan.")
        return

    rows = db.execute(
        "SELECT DISTINCT category FROM videos "
        "WHERE approved=1 AND category IS NOT NULL ORDER BY category"
    ).fetchall()

    text = "📂 KATEGORI\n\n"
    text += "\n".join("• " + row[0] for row in rows)
    await callback.message.answer(text if rows else "Belum ada kategori.")
    await callback.answer()


@router.message(Command("search"))
async def command_search(message: Message):
    if not is_verified(message.from_user.id):
        return

    keyword = message.text.partition(" ")[2].strip()
    if not keyword:
        await message.answer("Contoh: /search judul")
        return

    rows = db.execute(
        """SELECT title, country, category
        FROM videos
        WHERE approved=1 AND
        (title LIKE ? OR country LIKE ? OR category LIKE ?)
        LIMIT 10""",
        (f"%{keyword}%", f"%{keyword}%", f"%{keyword}%")
    ).fetchall()

    if not rows:
        await message.answer("Katalog tidak ditemukan.")
        return

    for title, country, category in rows:
        await message.answer(
            f"🎬 {title}\n🌍 {country or '-'}\n📂 {category or '-'}"
        )


@router.message(Command("stats"))
async def stats(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        return

    users = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    videos = db.execute("SELECT COUNT(*) FROM videos").fetchone()[0]

    await message.answer(
        f"📊 STATISTIK\nPengguna: {users}\nKatalog: {videos}"
    )


@router.message()
async def fallback(message: Message):
    if not is_verified(message.from_user.id):
        return

    await message.answer(
        "Gunakan menu utama atau perintah /search kata kunci."
    )


async def health(request):
    return web.json_response({
        "status": "ok",
        "service": "world-video-bot"
    })


async def main():
    port = int(os.getenv("PORT", "10000"))

    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()

    logging.info("HTTP health server berjalan pada port %s", port)

    try:
        await bot.delete_webhook(drop_pending_updates=True)
        logging.info("WORLD VIDEO BOT aktif; memulai Telegram polling")
        await dp.start_polling(bot)
    finally:
        await runner.cleanup()
        with suppress(Exception):
            await bot.session.close()
        db.close()


if __name__ == "__main__":
    asyncio.run(main())

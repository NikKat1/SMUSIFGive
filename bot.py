import asyncio
import logging
import os
import random
import sqlite3
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from dotenv import load_dotenv

load_dotenv()

# ================= НАСТРОЙКИ =================
BOT_TOKEN = os.getenv("BOT_TOKEN", "9070500163:AAHCyMAc0h7msOc9cMeSHoas6TIPlYirIBc").strip()
ADMIN_IDS_RAW = os.getenv("ADMIN_IDS", "985545005, 6811659941").strip()
ADMIN_IDS = [int(x.strip()) for x in ADMIN_IDS_RAW.split(",") if x.strip().isdigit()]
DB_NAME = os.getenv("DB_NAME", "giveaway.db")
# =============================================

if not BOT_TOKEN:
    raise ValueError("Не задан BOT_TOKEN в переменных окружения (.env или настройки хостинга)!")

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()


# --- База данных ---
def init_db():
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS participants (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            full_name TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS banned (
            target TEXT PRIMARY KEY
        )
    """)
    cur.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES ('text', '🎉 <b>Розыгрыш!</b>\n\nНажми кнопку ниже, чтобы участвовать.')"
    )
    cur.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES ('winners_count', '1')"
    )
    cur.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES ('active', '1')"
    )
    conn.commit()
    conn.close()


def get_setting(key: str) -> str:
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()
    cur.execute("SELECT value FROM settings WHERE key = ?", (key,))
    row = cur.fetchone()
    conn.close()
    return row[0] if row else ""


def set_setting(key: str, value: str):
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()
    cur.execute("REPLACE INTO settings (key, value) VALUES (?, ?)", (key, str(value)))
    conn.commit()
    conn.close()


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


def format_user(user_id: int, username: str | None, full_name: str) -> str:
    if username:
        return f"@{username} (ID: <code>{user_id}</code>)"
    safe_name = (full_name or "Без имени").replace("<", "").replace(">", "")
    return f'<a href="tg://user?id={user_id}">{safe_name}</a> (ID: <code>{user_id}</code>)'


# --- Состояния (FSM) для админки ---
class AdminStates(StatesGroup):
    waiting_text = State()
    waiting_winners_count = State()
    waiting_ban = State()
    waiting_unban = State()
    waiting_broadcast = State()


# --- Клавиатуры ---
def user_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(text="🎉 Участвовать", callback_data="join_giveaway")
        ]]
    )


def admin_kb() -> InlineKeyboardMarkup:
    active = get_setting("active") == "1"
    status_text = "🟢 Приём заявок: ВКЛ" if active else "🔴 Приём заявок: ВЫКЛ"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=status_text, callback_data="adm_toggle")],
            [InlineKeyboardButton(text="🏆 Выбрать победителей", callback_data="adm_draw")],
            [
                InlineKeyboardButton(text="👥 Участники", callback_data="adm_list"),
                InlineKeyboardButton(text="🧹 Очистить базу", callback_data="adm_clear"),
            ],
            [
                InlineKeyboardButton(text="✏️ Текст поста", callback_data="adm_edit_text"),
                InlineKeyboardButton(text="🔢 Кол-во победителей", callback_data="adm_edit_count"),
            ],
            [
                InlineKeyboardButton(text="🚫 Бан", callback_data="adm_ban"),
                InlineKeyboardButton(text="✅ Разбан", callback_data="adm_unban"),
            ],
            [InlineKeyboardButton(text="📢 Рассылка всем", callback_data="adm_broadcast")],
        ]
    )


def admin_text() -> str:
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM participants")
    count = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM banned")
    banned_count = cur.fetchone()[0]
    conn.close()
    return (
        "⚙️ <b>Админ-панель</b>\n\n"
        f"Участников: <b>{count}</b>\n"
        f"В бане: <b>{banned_count}</b>\n"
        f"Победителей к выбору: <b>{get_setting('winners_count')}</b>"
    )


# --- Пользовательская часть ---
@dp.message(Command("start"))
async def cmd_start(message: Message):
    if get_setting("active") == "1":
        text = get_setting("text").replace("\\n", "\n")
        await message.answer(text, reply_markup=user_kb(), parse_mode="HTML")
    else:
        await message.answer("⏳ Сейчас активных розыгрышей нет. Загляни позже!")


@dp.callback_query(F.data == "join_giveaway")
async def join_giveaway(call: CallbackQuery):
    if get_setting("active") != "1":
        await call.answer("Розыгрыш уже закрыт!", show_alert=True)
        return

    uid = call.from_user.id
    uname = (call.from_user.username or "").lower()
    fname = call.from_user.full_name or ""

    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()

    cur.execute(
        "SELECT 1 FROM banned WHERE target = ? OR (target = ? AND ? != '')",
        (str(uid), uname, uname),
    )
    if cur.fetchone():
        conn.close()
        await call.answer("Ты не можешь участвовать в розыгрыше.", show_alert=True)
        return

    cur.execute("SELECT 1 FROM participants WHERE user_id = ?", (uid,))
    if cur.fetchone():
        cur.execute(
            "UPDATE participants SET username = ?, full_name = ? WHERE user_id = ?",
            (uname, fname, uid),
        )
        conn.commit()
        conn.close()
        await call.answer("Ты уже участвуешь в розыгрыше!", show_alert=True)
        return

    cur.execute(
        "INSERT INTO participants (user_id, username, full_name) VALUES (?, ?, ?)",
        (uid, uname, fname),
    )
    conn.commit()
    conn.close()

    label = f"@{uname}" if uname else f"ID {uid}"
    await call.answer(f"✅ Готово! Ты в списке участников ({label}).", show_alert=True)


# --- Админ-панель ---
@dp.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await state.clear()
    await message.answer(admin_text(), reply_markup=admin_kb(), parse_mode="HTML")


@dp.callback_query(F.data == "adm_toggle")
async def adm_toggle(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        return
    new_val = "0" if get_setting("active") == "1" else "1"
    set_setting("active", new_val)
    await call.message.edit_reply_markup(reply_markup=admin_kb())
    await call.answer("Статус обновлён")


@dp.callback_query(F.data == "adm_list")
async def adm_list(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        return
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()
    cur.execute("SELECT user_id, username, full_name FROM participants")
    rows = cur.fetchall()
    conn.close()

    if not rows:
        await call.answer("Список участников пуст.", show_alert=True)
        return

    lines = [
        f"{i+1}. {format_user(uid, uname, fname)}"
        for i, (uid, uname, fname) in enumerate(rows[:50])
    ]
    extra = f"\n\n...и ещё {len(rows) - 50}" if len(rows) > 50 else ""
    await call.message.answer(
        f"👥 <b>Участники ({len(rows)}):</b>\n\n" + "\n".join(lines) + extra,
        parse_mode="HTML",
    )
    await call.answer()


@dp.callback_query(F.data == "adm_draw")
async def adm_draw(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        return
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()
    cur.execute("""
        SELECT user_id, username, full_name FROM participants
        WHERE CAST(user_id AS TEXT) NOT IN (SELECT target FROM banned)
          AND (username = '' OR username NOT IN (SELECT target FROM banned))
    """)
    rows = cur.fetchall()
    conn.close()

    if not rows:
        await call.answer("Нет доступных участников для выбора!", show_alert=True)
        return

    count = min(int(get_setting("winners_count")), len(rows))
    winners = random.sample(rows, count)
    winners_text = "\n".join(
        f"{i+1}. {format_user(uid, uname, fname)}"
        for i, (uid, uname, fname) in enumerate(winners)
    )

    kb = InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(text="🔄 Перевыбрать (Реролл)", callback_data="adm_draw")
        ]]
    )
    await call.message.answer(
        f"🏆 <b>Победители ({count} из {len(rows)}):</b>\n\n{winners_text}",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await call.answer()


@dp.callback_query(F.data == "adm_clear")
async def adm_clear(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        return
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()
    cur.execute("DELETE FROM participants")
    conn.commit()
    conn.close()
    await call.answer("База участников очищена!", show_alert=True)
    await call.message.edit_text(admin_text(), reply_markup=admin_kb(), parse_mode="HTML")


@dp.callback_query(F.data == "adm_edit_text")
async def adm_edit_text(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await state.set_state(AdminStates.waiting_text)
    await call.message.answer("Отправь новый текст розыгрыша (поддерживается HTML):")
    await call.answer()


@dp.message(AdminStates.waiting_text)
async def save_text(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    set_setting("text", message.text or "")
    await state.clear()
    await message.answer(
        "✅ Текст обновлён!\n\n" + admin_text(),
        reply_markup=admin_kb(),
        parse_mode="HTML",
    )


@dp.callback_query(F.data == "adm_edit_count")
async def adm_edit_count(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await state.set_state(AdminStates.waiting_winners_count)
    await call.message.answer("Введи количество победителей (целое число от 1):")
    await call.answer()


@dp.message(AdminStates.waiting_winners_count)
async def save_count(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    if not message.text or not message.text.isdigit() or int(message.text) < 1:
        await message.answer("Нужно положительное число. Попробуй ещё раз:")
        return
    set_setting("winners_count", message.text)
    await state.clear()
    await message.answer(
        f"✅ Кол-во победителей: {message.text}\n\n" + admin_text(),
        reply_markup=admin_kb(),
        parse_mode="HTML",
    )


@dp.callback_query(F.data == "adm_ban")
async def adm_ban(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await state.set_state(AdminStates.waiting_ban)
    await call.message.answer("Отправь <code>ID</code> или <code>@username</code> для бана:", parse_mode="HTML")
    await call.answer()


@dp.message(AdminStates.waiting_ban)
async def save_ban(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    target = (message.text or "").strip().lstrip("@").lower()
    if not target:
        await message.answer("Пустое значение. Попробуй ещё раз:")
        return
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()
    cur.execute("INSERT OR IGNORE INTO banned (target) VALUES (?)", (target,))
    cur.execute(
        "DELETE FROM participants WHERE CAST(user_id AS TEXT) = ? OR username = ?",
        (target, target),
    )
    conn.commit()
    conn.close()
    await state.clear()
    await message.answer(
        f"🚫 <code>{target}</code> забанен и удалён из участников.\n\n" + admin_text(),
        reply_markup=admin_kb(),
        parse_mode="HTML",
    )


@dp.callback_query(F.data == "adm_unban")
async def adm_unban(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await state.set_state(AdminStates.waiting_unban)
    await call.message.answer("Отправь <code>ID</code> или <code>@username</code> для разбана:", parse_mode="HTML")
    await call.answer()


@dp.message(AdminStates.waiting_unban)
async def save_unban(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    target = (message.text or "").strip().lstrip("@").lower()
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()
    cur.execute("DELETE FROM banned WHERE target = ?", (target,))
    conn.commit()
    conn.close()
    await state.clear()
    await message.answer(
        f"✅ <code>{target}</code> удалён из бана.\n\n" + admin_text(),
        reply_markup=admin_kb(),
        parse_mode="HTML",
    )


@dp.callback_query(F.data == "adm_broadcast")
async def adm_broadcast(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await state.set_state(AdminStates.waiting_broadcast)
    await call.message.answer("Отправь текст рассылки для всех участников:")
    await call.answer()


@dp.message(AdminStates.waiting_broadcast)
async def do_broadcast(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await state.clear()
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()
    cur.execute("SELECT user_id FROM participants")
    users = [r[0] for r in cur.fetchall()]
    conn.close()

    sent = 0
    for uid in users:
        try:
            await bot.send_message(uid, message.text or "")
            sent += 1
            await asyncio.sleep(0.05)
        except Exception:
            pass
    await message.answer(
        f"📢 Рассылка завершена: доставлено {sent} из {len(users)}.\n\n" + admin_text(),
        reply_markup=admin_kb(),
        parse_mode="HTML",
    )


async def main():
    init_db()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

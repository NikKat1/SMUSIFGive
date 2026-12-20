import random
import time

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message,
                           WebAppInfo)

import config
import core
import db

router = Router()
PENDING = {}  # (uid, gid) -> (emoji, ts)
EMOJIS = ["🍀", "🎁", "⭐", "🔥", "🎲", "🌙"]


def B(t, d):
    return InlineKeyboardButton(text=t, callback_data=d)


async def user_kb(g, uid):
    rows = []
    if g["status"] == "active" and g["ends"] > time.time():
        joined = await db.fetchone(
            "SELECT 1 FROM participants WHERE giveaway_id=? AND user_id=?", (g["id"], uid)
        )
        if joined:
            rows.append([B("✅ Вы участвуете", "noop")])
        else:
            if config.BASE_URL:
                rows.append([InlineKeyboardButton(
                    text="🎁 Участвовать",
                    web_app=WebAppInfo(url=f"{config.BASE_URL}/?g={g['id']}"))])
            rows.append([B("🤖 Участвовать в боте", f"cap:{g['id']}")])
    rows.append([B("⬅️ К списку", "list")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def card(target: Message, gid, uid):
    g = await db.fetchone("SELECT * FROM giveaways WHERE id=?", (gid,))
    if not g:
        return await target.answer("Розыгрыш не найден.")
    kb = await user_kb(g, uid)
    text = core.post_text(g)
    if g["status"] != "active":
        text += "\n\n🏁 Розыгрыш завершён"
    if g["photo"]:
        await target.answer_photo(g["photo"], caption=text, reply_markup=kb)
    else:
        await target.answer(text, reply_markup=kb)


async def menu(target: Message, uid):
    rows = await db.fetchall(
        "SELECT id,title FROM giveaways WHERE status='active' AND ends>? ORDER BY ends", (int(time.time()),)
    )
    kb = [[B(f"🎁 {r['title'][:40]}", f"g:{r['id']}")] for r in rows]
    if await core.is_admin(uid):
        kb.append([B("⚙️ Админ-панель", "adm:home")])
    text = "👋 <b>SmusifGive</b> — честные розыгрыши.\nБез обязательных подписок."
    text += "\n\nАктивные розыгрыши:" if rows else "\n\nСейчас активных розыгрышей нет."
    await target.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))


@router.message(CommandStart())
async def start(m: Message, command: CommandObject):
    await db.upsert_tg_user(m.from_user)
    arg = command.args or ""
    if arg.startswith("g") and arg[1:].isdigit():
        return await card(m, int(arg[1:]), m.from_user.id)
    await menu(m, m.from_user.id)


@router.message(Command("my"))
async def my(m: Message):
    rows = await db.fetchall(
        "SELECT g.id,g.title,g.status FROM participants p JOIN giveaways g ON g.id=p.giveaway_id "
        "WHERE p.user_id=? ORDER BY g.id DESC LIMIT 20", (m.from_user.id,))
    if not rows:
        return await m.answer("Вы пока ни в чём не участвуете.")
    kb = [[B(f"{'🟢' if r['status'] == 'active' else '🏁'} {r['title'][:40]}", f"g:{r['id']}")] for r in rows]
    await m.answer("Ваши участия:", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))


@router.callback_query(F.data == "list")
async def to_list(c: CallbackQuery):
    await c.answer()
    await menu(c.message, c.from_user.id)


@router.callback_query(F.data.startswith("g:"))
async def open_g(c: CallbackQuery):
    await c.answer()
    await db.upsert_tg_user(c.from_user)
    await card(c.message, int(c.data[2:]), c.from_user.id)


@router.callback_query(F.data == "noop")
async def noop(c: CallbackQuery):
    await c.answer("Вы уже участвуете 🍀")


@router.callback_query(F.data.startswith("cap:"))
async def cap(c: CallbackQuery):
    gid = int(c.data[4:])
    target = random.choice(EMOJIS)
    opts = random.sample(EMOJIS, 4)
    if target not in opts:
        opts[0] = target
    random.shuffle(opts)
    PENDING[(c.from_user.id, gid)] = (target, time.time())
    kb = InlineKeyboardMarkup(inline_keyboard=[[B(e, f"ok:{gid}:{e}") for e in opts]])
    await c.answer()
    await c.message.answer(f"Проверка: нажмите {target}", reply_markup=kb)


@router.callback_query(F.data.startswith("ok:"))
async def cap_ok(c: CallbackQuery):
    _, gid, e = c.data.split(":", 2)
    gid = int(gid)
    p = PENDING.pop((c.from_user.id, gid), None)
    if not p or p[0] != e or time.time() - p[1] < 1:
        return await c.answer("Не прошло проверку, попробуйте снова", show_alert=True)
    await db.upsert_tg_user(c.from_user)
    st = await core.join(gid, c.from_user.id)
    msg = {"ok": "✅ Вы участвуете! Удачи 🍀", "already": "Вы уже участвуете 🍀",
           "ended": "Розыгрыш завершён", "banned": "Доступ ограничен",
           "notfound": "Розыгрыш не найден"}[st]
    await c.answer()
    await c.message.edit_text(msg)

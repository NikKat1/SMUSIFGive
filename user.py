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


async def user_kb(g, uid, auto=False):
    rows = []
    if g["status"] == "active" and g["ends"] > time.time():
        joined = await db.fetchone(
            "SELECT 1 FROM participants WHERE giveaway_id=? AND user_id=?", (g["id"], uid)
        )
        if joined:
            rows.append([B("✅ Вы участвуете", "noop")])
        elif not auto:
            if core.mode_of(g) == "app" and config.BASE_URL:
                rows.append([InlineKeyboardButton(
                    text="📱 Открыть мини-приложение",
                    web_app=WebAppInfo(url=f"{config.BASE_URL}/?g={g['id']}"))])
                rows.append([B("🤖 Участвовать в боте", f"cap:{g['id']}")])
            else:
                rows.append([B(core.btn_plain(g), f"cap:{g['id']}")])
    rows.append([B("⬅️ К списку", "list")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def card(target: Message, gid, uid, auto=False):
    g = await db.fetchone("SELECT * FROM giveaways WHERE id=?", (gid,))
    if not g:
        return await target.answer("Розыгрыш не найден.")
    kb = await user_kb(g, uid, auto)
    text = core.post_text(g)
    if g["status"] != "active":
        text += "\n\n🏁 Розыгрыш завершён"
    if g["photo"] and core.plain_len(text) <= core.CAPTION_MAX:
        await target.answer_photo(g["photo"], caption=text, reply_markup=kb)
    else:
        if g["photo"]:  # длинный текст не влезает в подпись к фото
            await target.answer_photo(g["photo"])
        await target.answer(text, reply_markup=kb)


async def menu(target: Message, uid):
    rows = await db.fetchall(
        "SELECT id,title FROM giveaways WHERE status='active' AND ends>? ORDER BY ends", (int(time.time()),)
    )
    kb = []
    if config.BASE_URL:
        kb.append([InlineKeyboardButton(text="📱 Все розыгрыши", web_app=WebAppInfo(url=config.BASE_URL))])
    kb += [[B(f"🎁 {r['title'][:40]}", f"g:{r['id']}")] for r in rows]
    text = "👋 <b>SmusifGive</b> — честные розыгрыши."
    text += "\n\nАктивные розыгрыши:" if rows else "\n\nСейчас активных розыгрышей нет."
    await target.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))


@router.message(CommandStart())
async def start(m: Message, command: CommandObject, bot: Bot):
    await db.upsert_tg_user(m.from_user)
    arg = command.args or ""
    if arg.startswith("g") and arg[1:].isdigit():
        gid = int(arg[1:])
        g = await db.fetchone("SELECT * FROM giveaways WHERE id=?", (gid,))
        if g and core.mode_of(g) == "bot" and g["status"] == "active" and g["ends"] > time.time():
            joined = await db.fetchone(
                "SELECT 1 FROM participants WHERE giveaway_id=? AND user_id=?", (gid, m.from_user.id))
            await card(m, gid, m.from_user.id, auto=True)
            if not joined:
                await begin(m, bot, m.from_user.id, gid)
            return
        return await card(m, gid, m.from_user.id)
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


def sub_kb(g):
    rows = []
    if g["req_link"]:
        rows.append([InlineKeyboardButton(text="📢 Подписаться", url=g["req_link"])])
    rows.append([B("✅ Проверить подписку", f"sub:{g['id']}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def begin(target: Message, bot: Bot, uid, gid):
    """Начало участия в боте: если нужна подписка — сначала проверяем её, потом капча."""
    g = await db.fetchone("SELECT * FROM giveaways WHERE id=?", (gid,))
    if not g:
        return await target.answer("Розыгрыш не найден.")
    if core.req_of(g):
        s = await core.check_sub(bot, g, uid)
        if s is None:
            return await target.answer("⚠️ Не удалось проверить подписку. Сообщите организатору.")
        if not s:
            return await target.answer(
                f"📢 Для участия подпишитесь на <b>{core.esc(g['req_title'] or 'канал')}</b>, "
                "затем нажмите «Проверить подписку».", reply_markup=sub_kb(g))
    await send_captcha(target, uid, gid)


async def send_captcha(target: Message, uid, gid):
    target_e = random.choice(EMOJIS)
    opts = random.sample(EMOJIS, 4)
    if target_e not in opts:
        opts[0] = target_e
    random.shuffle(opts)
    PENDING[(uid, gid)] = (target_e, time.time())
    kb = InlineKeyboardMarkup(inline_keyboard=[[B(e, f"ok:{gid}:{e}") for e in opts]])
    await target.answer(f"Проверка: нажмите {target_e}", reply_markup=kb)


@router.callback_query(F.data.startswith("cap:"))
async def cap(c: CallbackQuery, bot: Bot):
    await c.answer()
    await db.upsert_tg_user(c.from_user)
    return await begin(c.message, bot, c.from_user.id, int(c.data[4:]))


@router.callback_query(F.data.startswith("sub:"))
async def sub_check(c: CallbackQuery, bot: Bot):
    gid = int(c.data[4:])
    g = await db.fetchone("SELECT * FROM giveaways WHERE id=?", (gid,))
    if not g:
        return await c.answer("Розыгрыш не найден", show_alert=True)
    s = await core.check_sub(bot, g, c.from_user.id)
    if s is None:
        return await c.answer("Не удалось проверить подписку. Сообщите организатору.", show_alert=True)
    if not s:
        return await c.answer("Подписка не найдена. Подпишитесь и нажмите снова.", show_alert=True)
    await c.answer("Подписка подтверждена ✅")
    try:
        await c.message.delete()
    except Exception:
        pass
    await send_captcha(c.message, c.from_user.id, gid)


@router.callback_query(F.data.startswith("ok:"))
async def cap_ok(c: CallbackQuery, bot: Bot):
    _, gid, e = c.data.split(":", 2)
    gid = int(gid)
    p = PENDING.pop((c.from_user.id, gid), None)
    if not p or p[0] != e or time.time() - p[1] < 1:
        return await c.answer("Не прошло проверку, попробуйте снова", show_alert=True)
    await db.upsert_tg_user(c.from_user)
    st = await core.join(gid, c.from_user.id, bot)
    msg = {"ok": "✅ Вы участвуете! Удачи 🍀", "already": "Вы уже участвуете 🍀",
           "ended": "Розыгрыш завершён", "banned": "Доступ ограничен",
           "notfound": "Розыгрыш не найден",
           "notsub": "📢 Сначала подпишитесь на канал, затем нажмите «Проверить подписку».",
           "suberr": "⚠️ Не удалось проверить подписку. Сообщите организатору."}[st]
    await c.answer()
    if st == "notsub":
        g = await db.fetchone("SELECT * FROM giveaways WHERE id=?", (gid,))
        return await c.message.edit_text(msg, reply_markup=sub_kb(g))
    await c.message.edit_text(msg)

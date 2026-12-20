import html
import logging
import random
import time
from datetime import datetime, timedelta, timezone

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

import config
import db

MSK = timezone(timedelta(hours=3))
esc = html.escape
rnd = random.SystemRandom()


EMOJI = {
    "gift": ("5197562739203024650", "🎁"),
    "trophy": ("5224663433084967389", "🏆"),
    "users": ("5204419113325209623", "👥"),
    "clock": ("5197692060668306571", "⏰"),
    "party": ("5199721428420700120", "🎉"),
}


def em(name):
    """Премиум-эмодзи Telegram (для обычного аккаунта/бота без прав отобразится обычный эмодзи)."""
    i, fallback = EMOJI[name]
    return f'<tg-emoji emoji-id="{i}">{fallback}</tg-emoji>' if config.PREMIUM_EMOJI else fallback


def fmt(ts):
    return datetime.fromtimestamp(ts, MSK).strftime("%H:%M %d.%m.%Y")


def parse_dt(s):
    try:
        return int(datetime.strptime(s.strip(), "%H:%M %d.%m.%Y").replace(tzinfo=MSK).timestamp())
    except ValueError:
        return None


async def admin_ids():
    rows = await db.fetchall("SELECT id FROM admins")
    return {config.OWNER_ID, *[r["id"] for r in rows]}


async def is_admin(uid):
    return uid in (await admin_ids())


def mention(u):
    s = f'<a href="tg://user?id={u["id"]}">{esc(u["name"] or str(u["id"]))}</a>'
    if u["username"]:
        s += f' (@{esc(u["username"])})'
    return s


def post_text(g):
    parts = [f"{em('gift')} <b>{esc(g['title'])}</b>"]
    if g["description"]:
        parts.append(esc(g["description"]))
    parts.append(
        f"{em('trophy')} Приз: <b>{esc(g['prize'])}</b>\n"
        f"{em('users')} Победителей: {g['winners']}\n"
        f"{em('clock')} Итоги: {fmt(g['ends'])} МСК"
    )
    return "\n\n".join(parts)


def mode_of(g):
    return (g["mode"] or "app") if "mode" in g.keys() else "app"


def join_url(g):
    """Кнопка в посте: режим «мини-приложение» открывает Mini App, режим «бот» — чат с ботом."""
    gid = g["id"]
    if mode_of(g) == "app":
        if config.MINIAPP_SHORTNAME:  # Direct Link: t.me/<бот>/<имя>?startapp=g<ID>
            return f"https://t.me/{config.BOT_USERNAME}/{config.MINIAPP_SHORTNAME}?startapp=g{gid}"
        if config.MAIN_APP:  # Main App: t.me/<бот>?startapp=g<ID>
            return f"https://t.me/{config.BOT_USERNAME}?startapp=g{gid}"
    return f"https://t.me/{config.BOT_USERNAME}?start=g{gid}"


async def send_post(bot: Bot, g, chat):
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🎁 Участвовать", url=join_url(g))]]
    )
    text = post_text(g)
    if g["photo"]:
        msg = await bot.send_photo(chat, g["photo"], caption=text, reply_markup=kb)
    else:
        msg = await bot.send_message(chat, text, reply_markup=kb)
    await db.execute(
        "INSERT INTO posts VALUES(?,?,?)", (g["id"], str(msg.chat.id), msg.message_id)
    )
    return msg


async def refresh_posts(bot: Bot, g):
    """Обновляет кнопку «Участвовать» во всех опубликованных постах розыгрыша."""
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🎁 Участвовать", url=join_url(g))]])
    ok = 0
    for p in await db.fetchall("SELECT * FROM posts WHERE giveaway_id=?", (g["id"],)):
        try:
            await bot.edit_message_reply_markup(
                chat_id=p["chat_id"], message_id=p["message_id"], reply_markup=kb)
            ok += 1
        except Exception:
            pass  # «not modified» или нет доступа — не страшно
    return ok


async def winners_rows(gid):
    return await db.fetchall(
        "SELECT u.* FROM winners w JOIN users u ON u.id=w.user_id WHERE w.giveaway_id=?", (gid,)
    )


async def count(gid):
    r = await db.fetchone("SELECT COUNT(*) c FROM participants WHERE giveaway_id=?", (gid,))
    return r["c"]


async def join(gid, uid):
    g = await db.fetchone("SELECT * FROM giveaways WHERE id=?", (gid,))
    if not g:
        return "notfound"
    if g["status"] != "active" or g["ends"] <= time.time():
        return "ended"
    u = await db.fetchone("SELECT banned FROM users WHERE id=?", (uid,))
    if u and u["banned"]:
        return "banned"
    n, _ = await db.execute(
        "INSERT OR IGNORE INTO participants VALUES(?,?,?)", (gid, uid, int(time.time()))
    )
    return "ok" if n else "already"


async def finish(bot: Bot, gid, reroll=False):
    g = await db.fetchone("SELECT * FROM giveaways WHERE id=?", (gid,))
    if not g:
        return None
    await db.execute("DELETE FROM winners WHERE giveaway_id=?", (gid,))
    rows = await db.fetchall(
        "SELECT u.* FROM participants p JOIN users u ON u.id=p.user_id "
        "WHERE p.giveaway_id=? AND u.banned=0",
        (gid,),
    )
    picked = rnd.sample(list(rows), min(g["winners"], len(rows)))
    await db.execute("UPDATE giveaways SET status='finished' WHERE id=?", (gid,))
    for u in picked:
        await db.execute("INSERT INTO winners VALUES(?,?)", (gid, u["id"]))

    if picked:
        wl = "\n".join(f"{i}. {mention(u)}" for i, u in enumerate(picked, 1))
    else:
        wl = "Участников не было 😔"
    result = f"🏁 <b>Итоги «{esc(g['title'])}»</b>\n\n{em('trophy')} Победители:\n{wl}"

    for u in picked:
        try:
            await bot.send_message(
                u["id"],
                f"{em('party')} Вы победили в розыгрыше «{esc(g['title'])}»!\n"
                f"Приз: <b>{esc(g['prize'])}</b>\nОрганизатор свяжется с вами.",
            )
        except Exception:
            pass

    for p in await db.fetchall("SELECT * FROM posts WHERE giveaway_id=?", (gid,)):
        new = post_text(g) + "\n\n" + result
        try:
            try:
                await bot.edit_message_text(new, chat_id=p["chat_id"], message_id=p["message_id"])
            except Exception:
                await bot.edit_message_caption(
                    chat_id=p["chat_id"], message_id=p["message_id"], caption=new[:1024]
                )
        except Exception:
            logging.info("post edit failed")
        try:
            await bot.send_message(p["chat_id"], result, reply_to_message_id=p["message_id"])
        except Exception:
            pass

    n = await count(gid)
    admin_text = result + f"\n\n{em('users')} Всего участников: {n}"
    for aid in await admin_ids():
        if aid:
            try:
                await bot.send_message(aid, admin_text)
            except Exception:
                pass
    return admin_text


async def delete_giveaway(gid):
    for t in ("participants", "winners", "posts"):
        await db.execute(f"DELETE FROM {t} WHERE giveaway_id=?", (gid,))
    await db.execute("DELETE FROM giveaways WHERE id=?", (gid,))

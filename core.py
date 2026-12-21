import html
import logging
import random
import re
import time
from datetime import datetime, timedelta, timezone

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

import config
import db

MSK = timezone(timedelta(hours=3))
esc = html.escape
CAPTION_MAX = 1024   # лимит подписи к фото в Telegram
TEXT_MAX = 4096      # лимит обычного сообщения


def plain_len(s):
    """Длина текста так, как её считает Telegram (без HTML-тегов)."""
    return len(html.unescape(re.sub(r"<[^>]+>", "", s)))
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


def post_text(g, brief=False):
    parts = [f"{em('gift')} <b>{esc(g['title'])}</b>"]
    if g["description"] and not brief:
        parts.append(esc(g["description"]))
    parts.append(
        f"{em('trophy')} Приз: <b>{esc(g['prize'])}</b>\n"
        f"{em('users')} Победителей: {g['winners']}\n"
        f"{em('clock')} Итоги: {fmt(g['ends'])} МСК"
    )
    if req_of(g):
        t = esc(g["req_title"] or "канал")
        link = g["req_link"]
        who = f'<a href="{esc(link)}">{t}</a>' if link else f"<b>{t}</b>"
        parts.append(f"📢 Условие: подписка на {who}")
    return "\n\n".join(parts)


def req_of(g):
    """ID канала, на который нужно подписаться для участия (или None)."""
    return g["req_chat"] if "req_chat" in g.keys() and g["req_chat"] else None


async def check_sub(bot: Bot, g, uid):
    """True — подписан, False — не подписан, None — не удалось проверить (бот не админ и т.п.)."""
    chat = req_of(g)
    if not chat:
        return True
    try:
        chat_id = int(chat) if str(chat).lstrip("-").isdigit() else chat
        m = await bot.get_chat_member(chat_id, uid)
    except Exception:
        logging.exception("subscription check failed")
        return None
    if m.status in ("creator", "administrator", "member"):
        return True
    if m.status == "restricted":
        return bool(getattr(m, "is_member", False))
    return False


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


def btn_plain(g):
    """Текст кнопки без иконки (для обычных кнопок бота)."""
    text = g["btn_text"] or "Участвовать"
    fb = (g["btn_emoji_fb"] or "🎁") if g["btn_emoji"] else ("" if g["btn_text"] else "🎁")
    return f"{fb} {text}".strip()


def post_kb(g, icon=True):
    """Кнопка поста: свой текст и премиум-эмодзи сбоку (icon_custom_emoji_id)."""
    text = g["btn_text"] or "Участвовать"
    kw = {}
    if g["btn_emoji"] and icon:
        kw["icon_custom_emoji_id"] = g["btn_emoji"]
    else:
        text = btn_plain(g)
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=text, url=join_url(g), **kw)]])


async def _try_kb(g, fn):
    """Пробуем с премиум-иконкой; если Telegram её не принял — без иконки."""
    try:
        return await fn(post_kb(g, True))
    except TelegramBadRequest as e:
        if g["btn_emoji"] and any(w in str(e).upper() for w in ("BUTTON", "EMOJI", "ICON")):
            return await fn(post_kb(g, False))
        raise


async def send_card(bot: Bot, g, chat):
    text = post_text(g)
    if g["photo"]:
        if plain_len(text) <= CAPTION_MAX:
            return await _try_kb(g, lambda kb: bot.send_photo(chat, g["photo"], caption=text, reply_markup=kb))
        # длинный текст не влезает в подпись: картинка отдельно, текст с кнопкой — следом
        await bot.send_photo(chat, g["photo"])
    return await _try_kb(g, lambda kb: bot.send_message(chat, text, reply_markup=kb))


async def send_post(bot: Bot, g, chat):
    msg = await send_card(bot, g, chat)
    await db.execute(
        "INSERT INTO posts VALUES(?,?,?)", (g["id"], str(msg.chat.id), msg.message_id)
    )
    return msg


async def refresh_posts(bot: Bot, g):
    """Обновляет кнопку «Участвовать» во всех опубликованных постах розыгрыша."""
    ok = 0
    for p in await db.fetchall("SELECT * FROM posts WHERE giveaway_id=?", (g["id"],)):
        try:
            await _try_kb(g, lambda kb, p=p: bot.edit_message_reply_markup(
                chat_id=p["chat_id"], message_id=p["message_id"], reply_markup=kb))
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


async def join(gid, uid, bot: Bot):
    g = await db.fetchone("SELECT * FROM giveaways WHERE id=?", (gid,))
    if not g:
        return "notfound"
    if g["status"] != "active" or g["ends"] <= time.time():
        return "ended"
    u = await db.fetchone("SELECT banned FROM users WHERE id=?", (uid,))
    if u and u["banned"]:
        return "banned"
    if req_of(g):
        s = await check_sub(bot, g, uid)
        if s is None:
            return "suberr"
        if not s:
            return "notsub"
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
        full = post_text(g) + "\n\n" + result
        brief = post_text(g, brief=True) + "\n\n" + result  # без описания, если не влезает
        try:
            try:
                await bot.edit_message_text(full if plain_len(full) <= TEXT_MAX else brief,
                                            chat_id=p["chat_id"], message_id=p["message_id"])
            except Exception:
                cap = full if plain_len(full) <= CAPTION_MAX else brief
                if plain_len(cap) <= CAPTION_MAX:
                    await bot.edit_message_caption(
                        chat_id=p["chat_id"], message_id=p["message_id"], caption=cap)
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

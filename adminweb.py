"""API админ-панели мини-приложения. Все методы доступны только админам (проверка на сервере)."""
import asyncio
import base64
import csv
import io
import logging
import time
from datetime import datetime

from aiogram.types import BufferedInputFile
from aiohttp import web

import config
import core
import db
from core import MSK, esc, fmt

_tasks = set()  # чтобы фоновые рассылки не собирал сборщик мусора
MAX_IMAGE = 8 * 1024 * 1024


def J(d):
    return web.json_response(d)


def err(msg):
    return J({"error": msg})


async def _giveaway(gid):
    try:
        gid = int(gid)
    except (TypeError, ValueError):
        return None
    return await db.fetchone("SELECT * FROM giveaways WHERE id=?", (gid,))


async def _resolve_who(raw):
    t = str(raw or "").strip()
    if t.lstrip("-").isdigit():
        return int(t)
    t = t.lstrip("@")
    if not t:
        return None
    r = await db.fetchone("SELECT id FROM users WHERE lower(username)=?", (t.lower(),))
    return r["id"] if r else None


def _who(u):
    return {"id": u["id"], "name": u["name"] or "", "username": u["username"] or ""}


async def _card(g):
    gid = g["id"]
    winners = []
    if g["status"] != "active":
        winners = [{"place": u["place"], **_who(u)} for u in await core.winners_rows(gid)]
    posts = (await db.fetchone("SELECT COUNT(*) c FROM posts WHERE giveaway_id=?", (gid,)))["c"]
    return {
        "id": gid, "title": g["title"], "description": g["description"] or "", "prize": g["prize"],
        "winners": g["winners"], "ends": g["ends"], "ends_text": fmt(g["ends"]),
        "status": g["status"], "active": g["status"] == "active", "mode": core.mode_of(g),
        "participants": await core.count(gid), "posts": posts,
        "req": (g["req_title"] or "канал") if core.req_of(g) else None,
        "btn_text": g["btn_text"] or "", "btn_emoji": g["btn_emoji"] or "",
        "has_photo": bool(g["photo"]), "winners_list": winners,
    }


# ---------- статистика / список ----------
async def h_stats(request, data, user, bot):
    q = db.fetchone
    now = int(time.time())
    return J({
        "users": (await q("SELECT COUNT(*) c FROM users"))["c"],
        "new": (await q("SELECT COUNT(*) c FROM users WHERE created>?", (now - 86400,)))["c"],
        "banned": (await q("SELECT COUNT(*) c FROM users WHERE banned=1"))["c"],
        "active": (await q("SELECT COUNT(*) c FROM giveaways WHERE status='active'"))["c"],
        "finished": (await q("SELECT COUNT(*) c FROM giveaways WHERE status='finished'"))["c"],
        "parts": (await q("SELECT COUNT(*) c FROM participants"))["c"],
        "admins": len(await core.admin_ids() - {0}),
        "active_users": (await q("SELECT COUNT(*) c FROM users WHERE banned=0"))["c"],
    })


async def h_giveaways(request, data, user, bot):
    rows = await db.fetchall(
        "SELECT g.id,g.title,g.status,g.ends,(SELECT COUNT(*) FROM participants p WHERE p.giveaway_id=g.id) n "
        "FROM giveaways g ORDER BY g.id DESC LIMIT 50")
    return J({"items": [{"id": r["id"], "title": r["title"], "status": r["status"], "n": r["n"],
                         "ends_text": fmt(r["ends"])} for r in rows]})


async def h_giveaway(request, data, user, bot):
    g = await _giveaway(data.get("id"))
    return J(await _card(g)) if g else err("Розыгрыш не найден")


# ---------- создание ----------
async def h_channel(request, data, user, bot):
    try:
        _, title, _ = await core.resolve_channel(bot, core.norm_chat(data.get("channel")))
    except ValueError as e:
        return err(str(e))
    return J({"ok": True, "title": title})


async def h_photo(request, data, user, bot):
    try:
        raw = base64.b64decode(str(data.get("image") or "").split(",")[-1], validate=False)
    except Exception:
        return err("Не удалось прочитать картинку")
    if not raw or len(raw) > MAX_IMAGE:
        return err("Картинка пустая или слишком большая")
    try:
        msg = await bot.send_photo(user["id"], BufferedInputFile(raw, filename="photo.jpg"))
    except Exception as e:
        return err(f"Telegram не принял картинку: {e}")
    fid = msg.photo[-1].file_id
    try:
        await msg.delete()
    except Exception:
        pass
    return J({"file_id": fid})


def _parse_ends(s):
    for f in ("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%H:%M %d.%m.%Y"):
        try:
            return int(datetime.strptime(str(s).strip(), f).replace(tzinfo=MSK).timestamp())
        except ValueError:
            continue
    return None


async def h_create(request, data, user, bot):
    title = str(data.get("title") or "").strip()[:100]
    prize = str(data.get("prize") or "").strip()[:100]
    desc = str(data.get("desc") or "").strip()[:3000]
    if not title:
        return err("Введите название")
    if not prize:
        return err("Введите приз")
    try:
        winners = int(data.get("winners"))
    except (TypeError, ValueError):
        winners = 0
    if not 1 <= winners <= 50:
        return err("Победителей должно быть от 1 до 50")
    ends = _parse_ends(data.get("ends"))
    if not ends or ends <= time.time() + 30:
        return err("Укажите время итогов в будущем (МСК)")
    mode = "bot" if data.get("mode") == "bot" else "app"
    req = (None, None, None)
    channel = str(data.get("channel") or "").strip()
    if channel:
        try:
            req = await core.resolve_channel(bot, core.norm_chat(channel))
        except ValueError as e:
            return err(str(e))
    _, gid = await db.execute(
        "INSERT INTO giveaways(title,description,prize,winners,ends,photo,created,created_by,mode,"
        "req_chat,req_title,req_link) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (title, desc, prize, winners, ends, str(data.get("photo") or ""), int(time.time()),
         user["id"], mode, *req))
    return J({"id": gid})


# ---------- действия над розыгрышем ----------
async def h_act(request, data, user, bot):
    g = await _giveaway(data.get("id"))
    if not g:
        return err("Розыгрыш не найден")
    gid, act = g["id"], data.get("action")

    if act == "publish":
        chat = core.norm_chat(data.get("chat"))
        if not chat:
            return err("Укажите канал или чат")
        try:
            await core.send_post(bot, g, chat)
        except Exception as e:
            return err(f"Не удалось отправить: {e}")
        return J({"ok": True, "msg": "Опубликовано"})

    if act == "postme":
        try:
            await core.send_card(bot, g, user["id"])
        except Exception as e:
            return err(f"Не удалось отправить: {e}")
        return J({"ok": True, "msg": "Отправил в чат с ботом — перешлите в канал"})

    if act == "csv":
        rows = await db.fetchall(
            "SELECT u.id,u.username,u.name,p.joined FROM participants p JOIN users u ON u.id=p.user_id "
            "WHERE p.giveaway_id=? ORDER BY p.joined", (gid,))
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["id", "username", "name", "joined_msk"])
        for r in rows:
            w.writerow([r["id"], r["username"] or "", r["name"] or "", fmt(r["joined"])])
        try:
            await bot.send_document(user["id"], BufferedInputFile(buf.getvalue().encode("utf-8-sig"), f"giveaway_{gid}.csv"))
        except Exception as e:
            return err(f"Не удалось отправить файл: {e}")
        return J({"ok": True, "msg": "CSV отправлен в чат с ботом"})

    if act == "refresh":
        n = await core.refresh_posts(bot, g)
        return J({"ok": True, "msg": f"Обновлено постов: {n}"})

    if act == "btn":
        text = str(data.get("text") or "").strip()[:30] or None
        emo = str(data.get("emoji") or "").strip()
        if emo and not (emo.isdigit() and len(emo) >= 10):
            return err("ID премиум-эмодзи — это число из 10+ цифр (или оставьте пустым)")
        await db.execute("UPDATE giveaways SET btn_text=?, btn_emoji=?, btn_emoji_fb=? WHERE id=?",
                         (text, emo or None, "🎁" if emo else None, gid))
        n = await core.refresh_posts(bot, await _giveaway(gid))
        return J({"ok": True, "msg": f"Кнопка обновлена (постов: {n})"})

    if act == "finish":
        if g["status"] != "active":
            return err("Розыгрыш уже завершён")
        await core.finish(bot, gid)
        return J({"ok": True, "msg": "Розыгрыш завершён"})

    if act == "reroll":
        if g["status"] == "active":
            return err("Розыгрыш ещё идёт")
        await core.finish(bot, gid, reroll=True)
        return J({"ok": True, "msg": "Победители выбраны заново"})

    if act == "reroll1":
        try:
            place = int(data.get("place"))
        except (TypeError, ValueError):
            return err("Выберите место")
        r = await core.reroll_one(bot, gid, place)
        if r.get("error"):
            return err({"notfound": "Розыгрыш не найден", "notfinished": "Розыгрыш ещё не завершён",
                        "noplace": "Такого места нет",
                        "nocandidates": "Некого выбрать: нет других участников"}.get(r["error"], "Ошибка"))
        n = r["new"]
        return J({"ok": True, "msg": f"Место {place} переиграно: {n['name'] or n['id']}"})

    if act == "delete":
        await core.delete_giveaway(gid)
        return J({"ok": True, "msg": "Удалено"})

    return err("Неизвестное действие")


# ---------- админы ----------
async def h_admins(request, data, user, bot):
    op = data.get("op", "list")
    if op == "add":
        uid = await _resolve_who(data.get("who"))
        if not uid:
            return err("Не нашёл пользователя. Укажите числовой ID или @username (человек должен был запускать бота).")
        await db.execute("INSERT OR IGNORE INTO admins VALUES(?,?,?)", (uid, user["id"], int(time.time())))
        try:
            await bot.send_message(uid, "👮 Вас назначили админом SmusifGive. Откройте /admin")
        except Exception:
            pass
    elif op == "remove":
        try:
            uid = int(data.get("id"))
        except (TypeError, ValueError):
            uid = 0
        if uid and uid != config.OWNER_ID:
            await db.execute("DELETE FROM admins WHERE id=?", (uid,))
    rows = await db.fetchall("SELECT a.id,u.username,u.name FROM admins a LEFT JOIN users u ON u.id=a.id")
    return J({"owner": config.OWNER_ID, "items": [_who(r) for r in rows]})


# ---------- баны ----------
async def h_bans(request, data, user, bot):
    msg = ""
    if data.get("op") == "toggle":
        uid = await _resolve_who(data.get("who"))
        u = uid and await db.fetchone("SELECT * FROM users WHERE id=?", (uid,))
        if not u:
            return err("Пользователь не найден в базе")
        if await core.is_admin(uid):
            return err("Админа забанить нельзя")
        new = 0 if u["banned"] else 1
        await db.execute("UPDATE users SET banned=? WHERE id=?", (new, uid))
        msg = f"{'🚫 Забанен' if new else '✅ Разбанен'}: {u['name'] or uid}"
    rows = await db.fetchall("SELECT id,username,name FROM users WHERE banned=1 ORDER BY id LIMIT 100")
    return J({"items": [_who(r) for r in rows], "msg": msg})


# ---------- рассылка ----------
async def _broadcast(bot, admin_id, ids, text, photo):
    ok = bad = 0
    for uid in ids:
        try:
            if photo and text and len(text) <= 1024:
                await bot.send_photo(uid, photo, caption=esc(text))
            elif photo:
                await bot.send_photo(uid, photo)
                if text:
                    await bot.send_message(uid, esc(text))
            else:
                await bot.send_message(uid, esc(text))
            ok += 1
        except Exception:
            bad += 1
        await asyncio.sleep(0.05)
    try:
        await bot.send_message(admin_id, f"📣 Рассылка завершена: доставлено {ok}, не доставлено {bad}")
    except Exception:
        pass


async def h_broadcast(request, data, user, bot):
    text = str(data.get("text") or "").strip()[:4000]
    photo = str(data.get("photo") or "")
    if not text and not photo:
        return err("Введите текст или добавьте картинку")
    ids = [r["id"] for r in await db.fetchall("SELECT id FROM users WHERE banned=0")]
    t = asyncio.create_task(_broadcast(bot, user["id"], ids, text, photo))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return J({"ok": True, "count": len(ids)})


HANDLERS = {
    "stats": h_stats, "giveaways": h_giveaways, "giveaway": h_giveaway, "channel": h_channel,
    "photo": h_photo, "create": h_create, "act": h_act, "admins": h_admins, "bans": h_bans,
    "broadcast": h_broadcast,
}


def setup(app, auth):
    """Регистрирует /api/admin/*. auth — проверка подписи Telegram (из web.py)."""
    def make(path, fn):
        async def handler(request):
            data, user = await auth(request, 240)
            if not await core.is_admin(user["id"]):
                raise web.HTTPForbidden(text="not admin")
            try:
                return await fn(request, data, user, request.app["bot"])
            except web.HTTPException:
                raise
            except Exception:
                logging.exception("admin api %s", path)
                return err("Ошибка сервера")
        app.router.add_post("/api/admin/" + path, handler)

    for path, fn in HANDLERS.items():
        make(path, fn)

import base64  # noqa: F401
import hashlib
import logging
import hmac
import json
import os
import random
import time
from urllib.parse import parse_qsl

from aiohttp import web

import adminweb
import config
import core
import db

HERE = os.path.dirname(os.path.abspath(__file__))
SECRET = hashlib.sha256((config.BOT_TOKEN + ":captcha").encode()).digest()
HITS = {}


def verify_init(init_data):
    """Проверка подписи Telegram WebApp initData. Возвращает dict пользователя или None."""
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True))
        got = pairs.pop("hash")
        check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
        key = hmac.new(b"WebAppData", config.BOT_TOKEN.encode(), hashlib.sha256).digest()
        calc = hmac.new(key, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc, got):
            return None
        if time.time() - int(pairs.get("auth_date", 0)) > 86400:
            return None
        return json.loads(pairs["user"])
    except Exception:
        return None


def _sig(uid, ts, exp, ans):
    return hmac.new(SECRET, f"{uid}:{ts}:{exp}:{ans}".encode(), hashlib.sha256).hexdigest()


def make_captcha(uid):
    a, b = random.randint(2, 9), random.randint(2, 9)
    ts = int(time.time())
    exp = ts + 300
    return {"q": f"{a} + {b} = ?", "token": f"{ts}:{exp}.{_sig(uid, ts, exp, a + b)}"}


def check_captcha(uid, token, answer):
    try:
        head, sig = token.split(".")
        ts, exp = map(int, head.split(":"))
        now = time.time()
        if now > exp or now - ts < 1.5:
            return False
        return hmac.compare_digest(sig, _sig(uid, ts, exp, int(str(answer).strip())))
    except Exception:
        return False


def rate_ok(uid, limit=12):
    now = time.time()
    key = (uid, limit)  # у админ-панели (больший лимит) свой счётчик, обычные запросы не затрагиваются
    hits = [t for t in HITS.get(key, []) if now - t < 60]
    hits.append(now)
    HITS[key] = hits
    return len(hits) <= limit


async def _auth(request, limit=12):
    try:
        data = await request.json()
    except Exception:
        raise web.HTTPBadRequest()
    user = verify_init(data.get("initData", ""))
    if not user:
        raise web.HTTPUnauthorized(text="bad init data")
    if not rate_ok(user["id"], limit):
        raise web.HTTPTooManyRequests()
    await db.upsert_user(user["id"], user.get("username"), " ".join(
        x for x in (user.get("first_name"), user.get("last_name")) if x))
    return data, user


async def api_giveaway(request):
    data, user = await _auth(request)
    try:
        gid = int(data.get("id"))
    except Exception:
        return web.json_response({"error": "notfound"})
    g = await db.fetchone("SELECT * FROM giveaways WHERE id=?", (gid,))
    if not g:
        return web.json_response({"error": "notfound"})
    joined = await db.fetchone(
        "SELECT 1 FROM participants WHERE giveaway_id=? AND user_id=?", (gid, user["id"]))
    active = g["status"] == "active" and g["ends"] > time.time()
    req = None
    sub_ok = True
    if core.req_of(g):
        if active and not joined:
            sub_ok = await core.check_sub(request.app["bot"], g, user["id"])
        req = {"title": g["req_title"] or "канал", "link": g["req_link"] or "",
               "ok": sub_ok is True, "err": sub_ok is None}
    out = {
        "title": g["title"], "description": g["description"], "prize": g["prize"],
        "winners": g["winners"], "ends": g["ends"], "ends_text": core.fmt(g["ends"]),
        "active": active, "joined": bool(joined), "participants": await core.count(gid),
        "winners_list": [], "mode": core.mode_of(g), "bot": config.BOT_USERNAME,
        "has_photo": bool(g["photo"]), "btn_text": g["btn_text"] or "Участвовать",
        "btn_fb": (g["btn_emoji_fb"] or "🎁") if g["btn_emoji"] else ("" if g["btn_text"] else "🎁"),
        "captcha": make_captcha(user["id"]) if active and not joined and core.mode_of(g) == "app" and sub_ok is True else None,
        "req": req,
    }
    if g["status"] == "finished":
        out["winners_list"] = [
            ("@" + w["username"]) if w["username"] else (w["name"] or str(w["id"]))
            for w in await core.winners_rows(gid)]
    return web.json_response(out)


async def api_list(request):
    data, user = await _auth(request)
    now = int(time.time())
    rows = list(await db.fetchall(
        "SELECT * FROM giveaways WHERE status='active' AND ends>? ORDER BY ends", (now,)))
    # завершённые показываем только тем, кто в них участвовал
    rows += list(await db.fetchall(
        "SELECT g.* FROM giveaways g JOIN participants p ON p.giveaway_id=g.id AND p.user_id=? "
        "WHERE NOT (g.status='active' AND g.ends>?) ORDER BY g.id DESC LIMIT 10", (user["id"], now)))
    out = []
    for g in rows:
        joined = await db.fetchone(
            "SELECT 1 FROM participants WHERE giveaway_id=? AND user_id=?", (g["id"], user["id"]))
        out.append({
            "id": g["id"], "title": g["title"], "prize": g["prize"], "ends_text": core.fmt(g["ends"]),
            "active": g["status"] == "active" and g["ends"] > now, "joined": bool(joined),
            "participants": await core.count(g["id"]), "mode": core.mode_of(g),
            "has_photo": bool(g["photo"])})
    return web.json_response({"items": out, "is_admin": await core.is_admin(user["id"])})


async def api_join(request):
    data, user = await _auth(request)
    gid = int(data.get("id"))
    g0 = await db.fetchone("SELECT * FROM giveaways WHERE id=?", (gid,))
    if g0 and core.mode_of(g0) == "bot":
        return web.json_response({"status": "usebot"})
    if not check_captcha(user["id"], data.get("token", ""), data.get("answer", "")):
        return web.json_response({"status": "captcha"})
    st = await core.join(gid, user["id"], request.app["bot"])
    if st == "ok":
        try:
            g = await db.fetchone("SELECT title FROM giveaways WHERE id=?", (gid,))
            await request.app["bot"].send_message(
                user["id"], f"✅ Вы участвуете в розыгрыше «{core.esc(g['title'])}». Удачи 🍀")
        except Exception:
            pass
    return web.json_response({"status": st, "participants": await core.count(gid)})


async def photo(request):
    """Картинка розыгрыша берётся из Telegram по file_id и кэшируется на диске."""
    try:
        g = await db.fetchone("SELECT photo FROM giveaways WHERE id=?", (int(request.match_info["gid"]),))
    except ValueError:
        raise web.HTTPNotFound()
    if not g or not g["photo"]:
        raise web.HTTPNotFound()
    folder = os.path.join(config.DATA_DIR, "photos")
    path = os.path.join(folder, hashlib.sha1(g["photo"].encode()).hexdigest() + ".jpg")
    if not os.path.exists(path):
        try:
            os.makedirs(folder, exist_ok=True)
            f = await request.app["bot"].get_file(g["photo"])
            await request.app["bot"].download_file(f.file_path, destination=path)
        except Exception:
            logging.exception("photo download failed")
            raise web.HTTPNotFound()
    return web.FileResponse(path, headers={"Cache-Control": "public, max-age=86400"})


async def admin_js(request):
    return web.FileResponse(os.path.join(HERE, "webapp", "admin.js"), headers={"Cache-Control": "no-cache"})


async def index(request):
    return web.FileResponse(os.path.join(HERE, "webapp", "index.html"))


def create_app(bot):
    app = web.Application(client_max_size=12 * 1024 * 1024)  # картинки из админ-панели
    app["bot"] = bot
    app.router.add_get("/", index)
    app.router.add_get("/admin.js", admin_js)
    adminweb.setup(app, _auth)
    app.router.add_get("/health", lambda r: web.Response(text="ok"))
    app.router.add_post("/api/giveaway", api_giveaway)
    app.router.add_post("/api/join", api_join)
    app.router.add_post("/api/list", api_list)
    app.router.add_get("/photo/{gid}", photo)
    return app

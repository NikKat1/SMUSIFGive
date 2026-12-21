import os
import time

import aiosqlite

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, username TEXT, name TEXT,
  banned INTEGER DEFAULT 0, created INTEGER);
CREATE TABLE IF NOT EXISTS admins(
  id INTEGER PRIMARY KEY, added_by INTEGER, created INTEGER);
CREATE TABLE IF NOT EXISTS giveaways(
  id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, description TEXT, prize TEXT,
  winners INTEGER, ends INTEGER, photo TEXT, status TEXT DEFAULT 'active',
  created INTEGER, created_by INTEGER, mode TEXT DEFAULT 'app');
CREATE TABLE IF NOT EXISTS participants(
  giveaway_id INTEGER, user_id INTEGER, joined INTEGER,
  PRIMARY KEY(giveaway_id, user_id));
CREATE TABLE IF NOT EXISTS winners(giveaway_id INTEGER, user_id INTEGER);
CREATE TABLE IF NOT EXISTS rerolled(giveaway_id INTEGER, user_id INTEGER, PRIMARY KEY(giveaway_id, user_id));
CREATE TABLE IF NOT EXISTS posts(giveaway_id INTEGER, chat_id TEXT, message_id INTEGER);
"""

_db = None


async def init():
    global _db
    os.makedirs(config.DATA_DIR, exist_ok=True)
    _db = await aiosqlite.connect(os.path.join(config.DATA_DIR, "smusifgive.db"))
    _db.row_factory = aiosqlite.Row
    await _db.executescript(SCHEMA)
    async with _db.execute("PRAGMA table_info(giveaways)") as cur:
        cols = [r["name"] for r in await cur.fetchall()]
    for col, typ in (("mode", "TEXT DEFAULT 'app'"), ("btn_text", "TEXT"),
                     ("btn_emoji", "TEXT"), ("btn_emoji_fb", "TEXT"),
                     ("req_chat", "TEXT"), ("req_title", "TEXT"), ("req_link", "TEXT")):
        if col not in cols:
            await _db.execute(f"ALTER TABLE giveaways ADD COLUMN {col} {typ}")
    # номер места победителя (для переразыгрыша одного места)
    async with _db.execute("PRAGMA table_info(winners)") as cur:
        wcols = [r["name"] for r in await cur.fetchall()]
    if "place" not in wcols:
        await _db.execute("ALTER TABLE winners ADD COLUMN place INTEGER")
    async with _db.execute(
            "SELECT rowid AS r, giveaway_id AS g FROM winners WHERE place IS NULL ORDER BY giveaway_id, rowid") as cur:
        old = await cur.fetchall()
    cnt = {}
    for r in old:
        cnt[r["g"]] = cnt.get(r["g"], 0) + 1
        await _db.execute("UPDATE winners SET place=? WHERE rowid=?", (cnt[r["g"]], r["r"]))
    await _db.commit()


async def execute(q, a=()):
    async with _db.execute(q, a) as cur:
        await _db.commit()
        return cur.rowcount, cur.lastrowid


async def fetchone(q, a=()):
    async with _db.execute(q, a) as cur:
        return await cur.fetchone()


async def fetchall(q, a=()):
    async with _db.execute(q, a) as cur:
        return await cur.fetchall()


async def upsert_user(user_id, username, name):
    await execute(
        "INSERT INTO users(id,username,name,created) VALUES(?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET username=excluded.username, name=excluded.name",
        (user_id, username, name, int(time.time())),
    )


async def upsert_tg_user(u):
    await upsert_user(u.id, u.username, u.full_name)

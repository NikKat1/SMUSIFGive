import asyncio
import csv
import io
import time

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import BaseFilter, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (BufferedInputFile, CallbackQuery, InlineKeyboardButton,
                           InlineKeyboardMarkup, Message, WebAppInfo)

import config
import core
import db
from core import esc, fmt


class IsAdmin(BaseFilter):
    async def __call__(self, event):
        u = getattr(event, "from_user", None)
        return bool(u) and await core.is_admin(u.id)


router = Router()
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())


class New(StatesGroup):
    title = State(); desc = State(); prize = State(); winners = State(); ends = State(); photo = State()
    cond = State(); chan = State(); mode = State()


class Btn(StatesGroup):
    text = State(); emoji = State()


class Pub(StatesGroup):
    chat = State()


class AddAdm(StatesGroup):
    who = State()


class Bcast(StatesGroup):
    msg = State()


class Ban(StatesGroup):
    who = State()


def B(t, d):
    return InlineKeyboardButton(text=t, callback_data=d)


def kb(*rows):
    return InlineKeyboardMarkup(inline_keyboard=list(rows))


HOME = [B("⬅️ Меню", "adm:home")]
CANCEL = kb(HOME)


def home_kb(webapp=False):
    rows = [
        [B("📊 Статистика", "adm:stats"), B("🎁 Розыгрыши", "adm:list")],
        [B("➕ Создать", "adm:new"), B("👮 Админы", "adm:admins")],
        [B("📣 Рассылка", "adm:bc"), B("🚫 Баны", "adm:ban")],
    ]
    if webapp and config.BASE_URL:  # кнопка с web_app работает только в личке с ботом
        rows.append([InlineKeyboardButton(text="📱 Админ-панель (мини-апп)",
                                          web_app=WebAppInfo(url=f"{config.BASE_URL}/?admin=1"))])
    return kb(*rows)


async def show(c: CallbackQuery, text, markup=None):
    try:
        await c.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as e:
        if "not modified" not in str(e):
            await c.message.answer(text, reply_markup=markup)


async def resolve_user(m: Message):
    fo = getattr(m, "forward_origin", None)
    su = getattr(fo, "sender_user", None)
    if su:
        await db.upsert_tg_user(su)
        return su.id
    t = (m.text or "").strip()
    if t.lstrip("-").isdigit():
        return int(t)
    if t.startswith("@"):
        r = await db.fetchone("SELECT id FROM users WHERE lower(username)=?", (t[1:].lower(),))
        return r["id"] if r else None
    return None


# ---------- меню ----------
@router.message(Command("cancel"))
@router.message(Command("admin"))
async def admin_cmd(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("⚙️ <b>Админ-панель SmusifGive</b>", reply_markup=home_kb(m.chat.type == "private"))


@router.callback_query(F.data == "adm:home")
async def home(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await c.answer()
    await show(c, "⚙️ <b>Админ-панель SmusifGive</b>", home_kb(c.message.chat.type == "private"))


@router.callback_query(F.data == "adm:stats")
async def stats(c: CallbackQuery):
    q = lambda s, a=(): db.fetchone(s, a)
    users = (await q("SELECT COUNT(*) c FROM users"))["c"]
    new = (await q("SELECT COUNT(*) c FROM users WHERE created>?", (int(time.time()) - 86400,)))["c"]
    banned = (await q("SELECT COUNT(*) c FROM users WHERE banned=1"))["c"]
    act = (await q("SELECT COUNT(*) c FROM giveaways WHERE status='active'"))["c"]
    fin = (await q("SELECT COUNT(*) c FROM giveaways WHERE status='finished'"))["c"]
    parts = (await q("SELECT COUNT(*) c FROM participants"))["c"]
    adm = len(await core.admin_ids() - {0})
    await c.answer()
    await show(c, (
        "📊 <b>Статистика</b>\n\n"
        f"👤 Пользователей: <b>{users}</b> (+{new} за 24ч)\n"
        f"🚫 В бане: {banned}\n"
        f"🟢 Активных розыгрышей: {act}\n🏁 Завершённых: {fin}\n"
        f"🎟 Всего участий: {parts}\n👮 Админов: {adm}"), kb(HOME))


# ---------- розыгрыши ----------
async def g_card(gid):
    g = await db.fetchone("SELECT * FROM giveaways WHERE id=?", (gid,))
    if not g:
        return "Не найден", kb(HOME)
    n = await core.count(gid)
    active = g["status"] == "active"
    text = (f"{core.em('gift')} <b>#{gid} {esc(g['title'])}</b>\n"
            f"Статус: {'🟢 активен' if active else '🏁 завершён'}\n"
            f"Режим: {'📱 мини-приложение' if core.mode_of(g) == 'app' else '🤖 бот'}\n"
            f"Условие: {('📢 подписка на ' + esc(g['req_title'] or 'канал')) if core.req_of(g) else 'без условий'}\n"
            f"Приз: {esc(g['prize'])}\nПобедителей: {g['winners']}\n"
            f"Итоги: {fmt(g['ends'])} МСК\n{core.em('users')} Участников: <b>{n}</b>")
    if not active:
        w = await core.winners_rows(gid)
        text += f"\n\n{core.em('trophy')} Победители:\n" + (
            "\n".join(f"{i}. {core.mention(u)}" for i, u in enumerate(w, 1)) or "—")
    rows = [[B("📤 Опубликовать", f"adm:pub:{gid}"), B("📨 Пост мне", f"adm:post:{gid}")],
            [B("👥 Участники CSV", f"adm:csv:{gid}"), B("🔄 Обновить кнопки", f"adm:ref:{gid}")],
            [B("✏️ Текст и эмодзи кнопки", f"adm:btn:{gid}")]]
    rows.append([B("🎲 Завершить сейчас", f"adm:fin:{gid}")] if active else
                [B("🔁 Реролл всех", f"adm:rr:{gid}"), B("🎯 Переиграть место", f"adm:rp:{gid}")])
    rows.append([B("🗑 Удалить", f"adm:del:{gid}")])
    rows.append([B("⬅️ К списку", "adm:list")])
    return text, kb(*rows)


@router.callback_query(F.data == "adm:list")
async def glist(c: CallbackQuery):
    rows = await db.fetchall(
        "SELECT g.id,g.title,g.status,(SELECT COUNT(*) FROM participants p WHERE p.giveaway_id=g.id) n "
        "FROM giveaways g ORDER BY g.id DESC LIMIT 30")
    await c.answer()
    if not rows:
        return await show(c, "Розыгрышей пока нет.", kb([B("➕ Создать", "adm:new")], HOME))
    btn = [[B(f"{'🟢' if r['status'] == 'active' else '🏁'} #{r['id']} {r['title'][:26]} ({r['n']})",
              f"adm:g:{r['id']}")] for r in rows]
    await show(c, "🎁 <b>Розыгрыши</b>", kb(*btn, HOME))


@router.callback_query(F.data.startswith("adm:g:"))
async def gopen(c: CallbackQuery):
    await c.answer()
    t, k = await g_card(int(c.data.split(":")[2]))
    await show(c, t, k)


@router.callback_query(F.data.startswith("adm:post:"))
async def gpost(c: CallbackQuery, bot: Bot):
    g = await db.fetchone("SELECT * FROM giveaways WHERE id=?", (int(c.data.split(":")[2]),))
    await c.answer("Отправил ниже — перешлите в канал")
    await core.send_card(bot, g, c.from_user.id)


@router.callback_query(F.data.startswith("adm:ref:"))
async def gref(c: CallbackQuery, bot: Bot):
    g = await db.fetchone("SELECT * FROM giveaways WHERE id=?", (int(c.data.split(":")[2]),))
    n = await core.refresh_posts(bot, g)
    await c.answer(f"Обновлено постов: {n}", show_alert=True)


@router.callback_query(F.data.startswith("adm:csv:"))
async def gcsv(c: CallbackQuery, bot: Bot):
    gid = int(c.data.split(":")[2])
    rows = await db.fetchall(
        "SELECT u.id,u.username,u.name,p.joined FROM participants p JOIN users u ON u.id=p.user_id "
        "WHERE p.giveaway_id=? ORDER BY p.joined", (gid,))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "username", "name", "joined_msk"])
    for r in rows:
        w.writerow([r["id"], r["username"] or "", r["name"] or "", fmt(r["joined"])])
    await c.answer()
    await bot.send_document(c.from_user.id, BufferedInputFile(buf.getvalue().encode("utf-8-sig"), f"giveaway_{gid}.csv"))


@router.callback_query(F.data.regexp(r"^adm:(fin|rr|del):\d+$"))
async def confirm(c: CallbackQuery):
    _, act, gid = c.data.split(":")
    label = {"fin": "завершить и выбрать победителей", "rr": "выбрать победителей заново", "del": "удалить розыгрыш"}[act]
    await c.answer()
    await show(c, f"Точно {label}? (#{gid})", kb([B("✅ Да", f"adm:{act}ok:{gid}"), B("Нет", f"adm:g:{gid}")]))


@router.callback_query(F.data.regexp(r"^adm:(fin|rr)ok:\d+$"))
async def do_finish(c: CallbackQuery, bot: Bot):
    gid = int(c.data.split(":")[2])
    await c.answer("Готово")
    await core.finish(bot, gid, reroll=True)
    t, k = await g_card(gid)
    await show(c, t, k)


RR_ERR = {"notfound": "Розыгрыш не найден", "notfinished": "Розыгрыш ещё не завершён",
          "noplace": "Такого места нет", "nocandidates": "Некого выбрать: нет других участников"}


@router.callback_query(F.data.regexp(r"^adm:rp:\d+$"))
async def rp_list(c: CallbackQuery):
    gid = int(c.data.split(":")[2])
    w = await core.winners_rows(gid)
    if not w:
        return await c.answer("Победителей нет", show_alert=True)
    btn = [[B(f"{i}. {u['name'] or u['id']}"[:40], f"adm:rp:{gid}:{i}")] for i, u in enumerate(w, 1)]
    await c.answer()
    await show(c, "🎯 <b>Какое место переиграть?</b>\nОстальные победители останутся.",
               kb(*btn, [B("⬅️ Назад", f"adm:g:{gid}")]))


@router.callback_query(F.data.regexp(r"^adm:rp:\d+:\d+$"))
async def rp_confirm(c: CallbackQuery):
    _, _, gid, place = c.data.split(":")
    w = list(await core.winners_rows(int(gid)))
    u = next((x for x in w if x["place"] == int(place)), None)
    if not u:
        return await c.answer("Такого места нет", show_alert=True)
    await c.answer()
    await show(c, f"Переиграть место <b>{place}</b> ({core.mention(u)})?\nОстальные победители останутся, пост обновится.",
               kb([B("✅ Да", f"adm:rpok:{gid}:{place}"), B("Нет", f"adm:rp:{gid}")]))


@router.callback_query(F.data.regexp(r"^adm:rpok:\d+:\d+$"))
async def rp_do(c: CallbackQuery, bot: Bot):
    _, _, gid, place = c.data.split(":")
    r = await core.reroll_one(bot, int(gid), int(place))
    if r.get("error"):
        return await c.answer(RR_ERR.get(r["error"], "Ошибка"), show_alert=True)
    await c.answer("Готово")
    t, k = await g_card(int(gid))
    await show(c, f"🔁 Место {place} переиграно: {core.mention(r['new'])}\n\n" + t, k)


@router.callback_query(F.data.regexp(r"^adm:delok:\d+$"))
async def do_delete(c: CallbackQuery):
    await core.delete_giveaway(int(c.data.split(":")[2]))
    await c.answer("Удалено")
    await show(c, "🗑 Удалено.", kb([B("🎁 К списку", "adm:list")], HOME))


# ---------- создание ----------
@router.callback_query(F.data == "adm:new")
async def new(c: CallbackQuery, state: FSMContext):
    await state.set_state(New.title)
    await c.answer()
    await show(c, "➕ <b>Новый розыгрыш</b>\n\nВведите название (до 100 символов):", CANCEL)


@router.message(New.title, F.text)
async def n_title(m: Message, state: FSMContext):
    await state.update_data(title=m.text[:100])
    await state.set_state(New.desc)
    await m.answer("Описание (или «-» чтобы пропустить, до 3000 символов):", reply_markup=CANCEL)


@router.message(New.desc, F.text)
async def n_desc(m: Message, state: FSMContext):
    await state.update_data(desc="" if m.text.strip() == "-" else m.text[:3000])
    await state.set_state(New.prize)
    await m.answer("Что за приз? (до 100 символов):", reply_markup=CANCEL)


@router.message(New.prize, F.text)
async def n_prize(m: Message, state: FSMContext):
    await state.update_data(prize=m.text[:100])
    await state.set_state(New.winners)
    await m.answer("Сколько победителей? (1–50):", reply_markup=CANCEL)


@router.message(New.winners, F.text)
async def n_win(m: Message, state: FSMContext):
    if not m.text.strip().isdigit() or not 1 <= int(m.text) <= 50:
        return await m.answer("Введите число от 1 до 50.")
    await state.update_data(winners=int(m.text))
    await state.set_state(New.ends)
    await m.answer(f"Когда подвести итоги? Формат: <code>ЧЧ:ММ ДД.ММ.ГГГГ</code> (МСК)\n"
                   f"Сейчас: <code>{fmt(int(time.time()))}</code>", reply_markup=CANCEL)


@router.message(New.ends, F.text)
async def n_ends(m: Message, state: FSMContext):
    ts = core.parse_dt(m.text)
    if not ts or ts <= time.time() + 30:
        return await m.answer("Неверный формат или время в прошлом. Пример: <code>21:00 31.12.2026</code>")
    await state.update_data(ends=ts)
    await state.set_state(New.photo)
    await m.answer("Пришлите картинку для поста или «-» чтобы пропустить:", reply_markup=CANCEL)


@router.message(New.photo)
async def n_photo(m: Message, state: FSMContext):
    photo = ""
    if m.photo:
        photo = m.photo[-1].file_id
    elif (m.text or "").strip() != "-":
        return await m.answer("Пришлите фото или «-».")
    await state.update_data(photo=photo)
    await state.set_state(New.cond)
    await m.answer(
        "📋 <b>Условие участия</b>\n\n"
        "<b>Без условий</b> — участвовать может любой.\n"
        "<b>Подписка на канал</b> — участник должен быть подписан на выбранный канал. "
        "Подписка проверяется и в боте, и в мини-приложении.",
        reply_markup=kb([B("✅ Без условий", "adm:cond:none"), B("📢 Подписка на канал", "adm:cond:sub")], HOME))


MODE_TEXT = (
    "📍 <b>Где проводить розыгрыш?</b>\n\n"
    "<b>Мини-приложение</b> — по кнопке «Участвовать» открывается красивая страница с таймером. "
    "Есть и запасная кнопка участия в боте.\n\n"
    "<b>Бот</b> — по кнопке открывается чат с ботом, участие через проверку-эмодзи. "
    "Надёжнее для тех, у кого не грузится мини-приложение.\n\n"
    "Участники и итоги общие и синхронизируются в обоих режимах.")
MODE_KB = kb([B("📱 Мини-приложение", "adm:mode:app"), B("🤖 Бот", "adm:mode:bot")], HOME)


@router.callback_query(New.cond, F.data.startswith("adm:cond:"))
async def n_cond(c: CallbackQuery, state: FSMContext):
    await c.answer()
    if c.data.endswith(":sub"):
        await state.set_state(New.chan)
        return await show(c, "📢 Пришлите @username или ID канала, либо перешлите оттуда сообщение.\n"
                             "Бот должен быть админом этого канала — иначе подписку не проверить.", CANCEL)
    await state.update_data(req_chat=None, req_title=None, req_link=None)
    await state.set_state(New.mode)
    await show(c, MODE_TEXT, MODE_KB)


@router.message(New.chan)
async def n_chan(m: Message, state: FSMContext, bot: Bot):
    fo = getattr(m, "forward_origin", None)
    chat = getattr(getattr(fo, "chat", None), "id", None) or (m.text or "").strip()
    if not chat:
        return await m.answer("Не понял. Пришлите @username, ID канала или пересланное из него сообщение.")
    try:
        chat_id, title, link = await core.resolve_channel(bot, core.norm_chat(chat))
    except ValueError as e:
        return await m.answer("❌ " + esc(str(e)))
    await state.update_data(req_chat=chat_id, req_title=title, req_link=link)
    await state.set_state(New.mode)
    await m.answer(f"✅ Условие: подписка на <b>{esc(title)}</b>")
    await m.answer(MODE_TEXT, reply_markup=MODE_KB)


@router.callback_query(New.mode, F.data.startswith("adm:mode:"))
async def n_mode(c: CallbackQuery, state: FSMContext):
    d = await state.get_data()
    await state.clear()
    mode = c.data.split(":")[2]
    _, gid = await db.execute(
        "INSERT INTO giveaways(title,description,prize,winners,ends,photo,created,created_by,mode,"
        "req_chat,req_title,req_link) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (d["title"], d["desc"], d["prize"], d["winners"], d["ends"], d.get("photo", ""),
         int(time.time()), c.from_user.id, mode, d.get("req_chat"), d.get("req_title"), d.get("req_link")))
    await c.answer("Создано")
    t, k = await g_card(gid)
    await show(c, "✅ Создано!\n\n" + t, k)


# ---------- публикация ----------
@router.callback_query(F.data.regexp(r"^adm:pub:\d+$"))
async def pub(c: CallbackQuery, state: FSMContext):
    await state.set_state(Pub.chat)
    await state.update_data(gid=int(c.data.split(":")[2]))
    await c.answer()
    await show(c, "📤 Пришлите @username или ID канала/чата, либо перешлите оттуда сообщение.\n"
                  "Бот должен быть админом с правом публикации.", CANCEL)


@router.message(Pub.chat)
async def pub_chat(m: Message, state: FSMContext, bot: Bot):
    d = await state.get_data()
    fo = getattr(m, "forward_origin", None)
    chat = getattr(getattr(fo, "chat", None), "id", None) or (m.text or "").strip()
    if not chat:
        return await m.answer("Не понял. Пришлите @username, ID или пересланное сообщение.")
    if isinstance(chat, str) and chat.lstrip("-").isdigit():
        chat = int(chat)
    g = await db.fetchone("SELECT * FROM giveaways WHERE id=?", (d["gid"],))
    try:
        await core.send_post(bot, g, chat)
    except Exception as e:
        return await m.answer(f"❌ Не удалось отправить: {esc(str(e))}")
    await state.clear()
    t, k = await g_card(d["gid"])
    await m.answer("✅ Опубликовано!\n\n" + t, reply_markup=k)


# ---------- админы ----------
async def admins_view():
    rows = await db.fetchall("SELECT a.id,u.username,u.name FROM admins a LEFT JOIN users u ON u.id=a.id")
    lines = [f"👑 Владелец: <code>{config.OWNER_ID}</code>"]
    btn = []
    for r in rows:
        who = f"@{r['username']}" if r["username"] else (r["name"] or "—")
        lines.append(f"👮 {esc(who)} — <code>{r['id']}</code>")
        btn.append([B(f"✖ Убрать {who}"[:40], f"adm:rm:{r['id']}")])
    btn.append([B("➕ Добавить админа", "adm:addadm")])
    btn.append(HOME)
    return "👮 <b>Админы</b>\n\n" + "\n".join(lines), kb(*btn)


@router.callback_query(F.data == "adm:admins")
async def admins(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await c.answer()
    t, k = await admins_view()
    await show(c, t, k)


@router.callback_query(F.data == "adm:addadm")
async def addadm(c: CallbackQuery, state: FSMContext):
    await state.set_state(AddAdm.who)
    await c.answer()
    await show(c, "Пришлите ID, @username (если человек уже запускал бота) или перешлите его сообщение:", CANCEL)


@router.message(AddAdm.who)
async def addadm_who(m: Message, state: FSMContext, bot: Bot):
    uid = await resolve_user(m)
    if not uid:
        return await m.answer("Не нашёл пользователя. Пришлите числовой ID или перешлите его сообщение.")
    await db.execute("INSERT OR IGNORE INTO admins VALUES(?,?,?)", (uid, m.from_user.id, int(time.time())))
    await state.clear()
    try:
        await bot.send_message(uid, "👮 Вас назначили админом SmusifGive. Откройте /admin")
    except Exception:
        pass
    t, k = await admins_view()
    await m.answer("✅ Админ добавлен.\n\n" + t, reply_markup=k)


@router.callback_query(F.data.startswith("adm:rm:"))
async def rm_admin(c: CallbackQuery):
    uid = int(c.data.split(":")[2])
    if uid != config.OWNER_ID:
        await db.execute("DELETE FROM admins WHERE id=?", (uid,))
    await c.answer("Убран")
    t, k = await admins_view()
    await show(c, t, k)


# ---------- рассылка ----------
@router.callback_query(F.data == "adm:bc")
async def bc(c: CallbackQuery, state: FSMContext):
    await state.set_state(Bcast.msg)
    await c.answer()
    await show(c, "📣 Пришлите сообщение для рассылки (текст, фото, что угодно):", CANCEL)


@router.message(Bcast.msg)
async def bc_msg(m: Message, state: FSMContext):
    n = (await db.fetchone("SELECT COUNT(*) c FROM users WHERE banned=0"))["c"]
    await state.update_data(mid=m.message_id, cid=m.chat.id)
    await m.answer(f"Отправить это {n} пользователям?",
                   reply_markup=kb([B("✅ Отправить", "adm:bcgo"), B("Отмена", "adm:home")]))


@router.callback_query(F.data == "adm:bcgo")
async def bc_go(c: CallbackQuery, state: FSMContext, bot: Bot):
    d = await state.get_data()
    await state.clear()
    if not d:
        return await c.answer("Нет сообщения", show_alert=True)
    await c.answer("Отправляю…")
    await c.message.edit_text("⏳ Рассылка идёт…")
    ok = bad = 0
    for r in await db.fetchall("SELECT id FROM users WHERE banned=0"):
        try:
            await bot.copy_message(r["id"], d["cid"], d["mid"])
            ok += 1
        except Exception:
            bad += 1
        await asyncio.sleep(0.05)
    await c.message.edit_text(f"📣 Готово: доставлено {ok}, не доставлено {bad}", reply_markup=kb(HOME))


# ---------- баны ----------
@router.callback_query(F.data == "adm:ban")
async def ban(c: CallbackQuery, state: FSMContext):
    await state.set_state(Ban.who)
    n = (await db.fetchone("SELECT COUNT(*) c FROM users WHERE banned=1"))["c"]
    await c.answer()
    await show(c, f"🚫 В бане сейчас: {n}\n\nПришлите ID или @username — статус бана переключится:", CANCEL)


@router.message(Ban.who)
async def ban_who(m: Message, state: FSMContext):
    uid = await resolve_user(m)
    u = uid and await db.fetchone("SELECT * FROM users WHERE id=?", (uid,))
    if not u:
        return await m.answer("Пользователь не найден в базе.")
    if await core.is_admin(uid):
        return await m.answer("Админа забанить нельзя.")
    new = 0 if u["banned"] else 1
    await db.execute("UPDATE users SET banned=? WHERE id=?", (new, uid))
    await state.clear()
    await m.answer(f"{'🚫 Забанен' if new else '✅ Разбанен'}: {core.mention(u)}", reply_markup=kb(HOME))


# ---------- текст и премиум-эмодзи кнопки ----------
@router.callback_query(F.data.regexp(r"^adm:btn:\d+$"))
async def btn_start(c: CallbackQuery, state: FSMContext):
    await state.set_state(Btn.text)
    await state.update_data(gid=int(c.data.split(":")[2]))
    await c.answer()
    await show(c, "✏️ Пришлите текст кнопки (до 30 символов).\n«-» — вернуть «Участвовать».", CANCEL)


@router.message(Btn.text, F.text)
async def btn_text(m: Message, state: FSMContext):
    t = m.text.strip()
    await state.update_data(text=None if t == "-" else t[:30])
    await state.set_state(Btn.emoji)
    await m.answer("Теперь премиум-эмодзи сбоку от текста: пришлите сообщение с премиум-эмодзи "
                   "или его ID цифрами.\n«-» — без эмодзи.", reply_markup=CANCEL)


@router.message(Btn.emoji, F.text)
async def btn_emoji(m: Message, state: FSMContext, bot: Bot):
    t = m.text.strip()
    emo = fb = None
    for e in (m.entities or []):
        if e.type == "custom_emoji":
            emo, fb = e.custom_emoji_id, e.extract_from(m.text)
            break
    if not emo and t.isdigit() and len(t) >= 10:
        emo, fb = t, "🎁"
    if not emo and t != "-":
        return await m.answer("Не нашёл премиум-эмодзи. Пришлите его в сообщении, ID цифрами или «-».")
    d = await state.get_data()
    await state.clear()
    await db.execute("UPDATE giveaways SET btn_text=?, btn_emoji=?, btn_emoji_fb=? WHERE id=?",
                     (d.get("text"), emo, fb, d["gid"]))
    g = await db.fetchone("SELECT * FROM giveaways WHERE id=?", (d["gid"],))
    n = await core.refresh_posts(bot, g)
    text, kbd = await g_card(d["gid"])
    await m.answer(f"✅ Кнопка обновлена (постов: {n})\n\n" + text, reply_markup=kbd)

import asyncio
import logging
import time

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiohttp import web as aioweb

import admin
import config
import core
import db
import user
import web

logging.basicConfig(level=logging.INFO)
logging.getLogger('aiohttp.access').setLevel(logging.WARNING)


async def scheduler(bot):
    while True:
        try:
            rows = await db.fetchall(
                "SELECT id FROM giveaways WHERE status='active' AND ends<=?", (int(time.time()),))
            for r in rows:
                await core.finish(bot, r["id"])
        except Exception:
            logging.exception("scheduler error")
        await asyncio.sleep(20)


async def main():
    if not config.BOT_TOKEN or not config.OWNER_ID:
        raise SystemExit("Не заданы секретные переменные BOT_TOKEN и/или OWNER_ID (OWNER_ID — число)")
    await db.init()
    await db.upsert_user(config.OWNER_ID, None, "Owner")
    bot = Bot(config.BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    config.BOT_USERNAME = (await bot.get_me()).username

    runner = aioweb.AppRunner(web.create_app(bot))
    await runner.setup()
    await aioweb.TCPSite(runner, "0.0.0.0", config.PORT).start()
    logging.info("Web on :%s, bot @%s", config.PORT, config.BOT_USERNAME)

    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(admin.router)
    dp.include_router(user.router)
    for g in await db.fetchall("SELECT * FROM giveaways WHERE status='active'"):
        await core.refresh_posts(bot, g)  # подтянуть актуальные ссылки в старых постах
    asyncio.create_task(scheduler(bot))
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

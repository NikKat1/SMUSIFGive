import os


def _load_env(path=".env"):
    """Только для локальной разработки. На хостинге берутся секретные переменные."""
    if not os.path.exists(path):
        return
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()


def secret(name, *aliases):
    """Секрет берётся из переменной окружения (в Bothost пометьте её секретной),
    из <NAME>_FILE или из /run/secrets/<NAME>. В коде значений нет."""
    for n in (name, *aliases):
        v = os.getenv(n, "").strip()
        if v:
            return v
        path = os.getenv(n + "_FILE") or f"/run/secrets/{n}"
        if os.path.isfile(path):
            v = open(path, encoding="utf-8").read().strip()
            if v:
                return v
    return ""


BOT_TOKEN = secret("BOT_TOKEN", "TELEGRAM_BOT_TOKEN", "TOKEN")

_owner = secret("OWNER_ID", "ADMIN_ID").split(",")[0].strip()
OWNER_ID = int(_owner) if _owner.lstrip("-").isdigit() else 0

BASE_URL = (os.getenv("BASE_URL") or "https://smusifgive.bothost.tech").rstrip("/")
PORT = int(os.getenv("PORT", "3000") or 3000)
MINIAPP_SHORTNAME = os.getenv("MINIAPP_SHORTNAME", "").strip().strip("/")
# Включено ли Main App у бота в BotFather (ссылка t.me/<бот>?startapp=...)
MAIN_APP = os.getenv("MAIN_APP", "1").strip() not in ("0", "false", "no")
PREMIUM_EMOJI = os.getenv("PREMIUM_EMOJI", "1").strip() not in ("0", "false", "no")
DATA_DIR = os.getenv("DATA_DIR", "data")
BOT_USERNAME = ""  # заполняется при старте

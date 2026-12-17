import logging
import signal
from threading import Event
from time import time
from uuid import uuid4

import telebot
from pymongo.errors import PyMongoError
from telebot.apihelper import ApiException, ApiTelegramException

from config import USERNAME, Settings
from culture.daily import Culture
from culture.profile import sync_profile
from culture.transport import Telegram
from database import acquire, connect, prepare
from games.cultural_game.engine import Engine
from games.cultural_game.handlers import Handlers
from games.cultural_game.questions import seed
from health import serve
from scheduler import Dispatcher, Scheduler

log = logging.getLogger(__name__)


def poll(bot, db, cfg, stop):
    owner = uuid4().hex
    removed = False
    ready = False
    while not stop.is_set():
        scheduler = None
        workers = None
        try:
            if not ready:
                prepare(db)
            if not acquire(db, owner, time()):
                stop.wait(4)
                continue
            if not ready:
                if bot.get_me().username.lower() != USERNAME:
                    raise ValueError("BOT_TOKEN gözlənilən bota aid deyil.")
                seed(db)
                ready = True
                if not acquire(db, owner, time()):
                    continue
            if not removed:
                if not bot.remove_webhook():
                    raise RuntimeError("Webhook silinmədi")
                removed = True
            io = Telegram(bot, db)
            engine = Engine(db, io, cfg)
            culture = Culture(db, io, cfg)
            handler = Handlers(engine, culture)
            workers = Dispatcher()
            scheduler = Scheduler(engine, culture, workers, owner)
            scheduler.thread.start()
            engine.recover()
            try:
                sync_profile(bot, db)
            except (ApiException, OSError, ValueError, PyMongoError) as exc:
                log.warning("Profile synchronization %s", type(exc).__name__)
            offset = (db.bot_runtime.find_one({"_id": "offset"}) or {}).get("next")
            log.info("Polling ready")
            while not stop.is_set() and not scheduler.stop.is_set():
                try:
                    batch = bot.get_updates(
                        offset=offset,
                        limit=50,
                        timeout=20,
                        long_polling_timeout=8,
                        allowed_updates=["message", "callback_query"],
                    )
                except ApiTelegramException as e:
                    if e.error_code == 409:
                        log.error("Telegram 409: another poller or webhook is active")
                        stop.wait(30)
                    elif e.error_code == 429:
                        stop.wait(
                            e.result_json.get("parameters", {}).get("retry_after", 10)
                        )
                    elif e.error_code == 401:
                        raise ValueError("Bot açarı etibarsızdır.") from None
                    else:
                        stop.wait(4)
                    continue
                except (ApiException, OSError, ValueError) as exc:
                    log.warning("Polling %s", type(exc).__name__)
                    stop.wait(4)
                    continue
                if not batch or scheduler.stop.is_set():
                    continue
                futures = []
                for upd in batch:
                    m = upd.message or (
                        upd.callback_query and upd.callback_query.message
                    )
                    if m:
                        futures.append(workers.submit(m.chat.id, handler.handle, upd))
                outcomes = [f.result() for f in futures]
                if all(outcomes):
                    offset = batch[-1].update_id + 1
                    db.bot_runtime.update_one(
                        {"_id": "offset"}, {"$set": {"next": offset}}, upsert=True
                    )
                else:
                    stop.wait(3)
        except ValueError:
            raise
        except (ApiException, OSError, RuntimeError, PyMongoError) as e:
            log.error(
                "Initialization or database failure (%s). Retrying.", type(e).__name__
            )
            stop.wait(5)
        finally:
            if scheduler:
                scheduler.stop.set()
                scheduler.thread.join(timeout=12)
            if workers:
                workers.close()
            try:
                db.bot_runtime.delete_one({"_id": "poll", "owner": owner})
            except PyMongoError:
                pass


def main():
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    logging.getLogger("pymongo").setLevel(logging.CRITICAL)
    telebot.logger.disabled = True
    cfg = Settings.read()
    stop = Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    server = serve(cfg.port)
    db = connect(cfg)
    try:
        poll(
            telebot.TeleBot(cfg.token, parse_mode="HTML", threaded=False), db, cfg, stop
        )
    finally:
        db.client.close()
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - avoid exposing credentials in third-party tracebacks
        log.critical(
            "Başlanğıc xətası (%s). BOT_TOKEN, MONGO_URI və ayarları yoxlayın.",
            type(exc).__name__,
        )
        raise SystemExit(1) from None

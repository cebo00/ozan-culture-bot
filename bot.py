import logging
import signal
from threading import Event, Thread
from time import time
from uuid import uuid4

import telebot
from pymongo.errors import (
    ConfigurationError,
    InvalidName,
    OperationFailure,
    PyMongoError,
    ServerSelectionTimeoutError,
)
from telebot.apihelper import ApiException, ApiTelegramException

from config import USERNAME, Settings, StartupError
from culture.daily import Culture
from culture.film_posters import apply as apply_film_posters, warm_cache
from culture.profile import sync_profile
from culture.transport import Telegram
from culture.visual_media import VISUAL_CATEGORIES, ready as visual_ready
from database import acquire, connect, prepare
from games.cultural_game.engine import Engine
from games.cultural_game.handlers import Handlers
from games.cultural_game.questions import seed
from games.cultural_game.scoring import backfill_completed_wins
from health import record_aphorisms, record_app_channel, record_poll, record_posters, record_poster_cache, record_visuals, serve
from scheduler import Dispatcher, Scheduler

log = logging.getLogger(__name__)


def poll(bot, db, cfg, stop):
    owner = uuid4().hex
    removed = False
    ready = False
    while not stop.is_set():
        scheduler = None
        music_thread = None
        workers = None
        try:
            if not ready:
                try:
                    prepare(db)
                except OperationFailure as exc:
                    if exc.code in (13, 18, 8000):
                        raise StartupError(
                            "MongoDB girişi rədd etdi. MONGO_URI və MONGO_DB üçün readWrite icazəsini yoxlayın."
                        ) from None
                    raise
                except ServerSelectionTimeoutError:
                    log.error(
                        "MongoDB əlçatan deyil. Atlas Network Access və Render çıxış IP-lərini yoxlayın."
                    )
                    raise
            if not acquire(db, owner, time()):
                stop.wait(4)
                continue
            if not ready:
                try:
                    identity = bot.get_me()
                except ApiTelegramException as exc:
                    if exc.error_code in (401, 404):
                        raise StartupError(
                            "Telegram BOT_TOKEN açarını qəbul etmədi. @BotFather-dən yeni açar alın."
                        ) from None
                    raise
                if (identity.username or "").lower() != USERNAME:
                    raise StartupError(
                        f"BOT_TOKEN başqa bota aiddir. @{USERNAME} üçün açarı daxil edin."
                    )
                try:
                    seed(db)
                    record_visuals({category: sum(visual_ready(q) for q in db.cultural_questions.find(
                        {"category": category, "enabled": True}, {"category": 1, "media": 1}))
                        for category in VISUAL_CATEGORIES})
                    record_aphorisms(db.cultural_questions.count_documents({"category": "aphorisms", "enabled": True}))
                    backfill_completed_wins(db)
                    record_posters(apply_film_posters(db))
                except (ValueError, KeyError, TypeError):
                    raise StartupError(
                        "Məzmun xətası. python -m scripts.manage_content validate əmrini işlədin."
                    ) from None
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
            if getattr(identity, "id", None):
                music_thread = Thread(
                    target=handler.music.run,
                    args=(scheduler.stop, identity.id),
                    name="music",
                    daemon=True,
                )
                music_thread.start()
            try:
                sync_profile(bot, db, cfg.mini_app_url)
            except (ApiException, OSError, ValueError, PyMongoError) as exc:
                log.warning("Profile synchronization %s", type(exc).__name__)
            if not cfg.app_channel:
                record_app_channel("unconfigured")
            elif getattr(identity, "id", None):
                try:
                    member = bot.get_chat_member(cfg.app_channel, identity.id)
                    record_app_channel("ready" if member.status in ("creator", "administrator") else "admin_required")
                except (ApiException, OSError, ValueError):
                    record_app_channel("unavailable")
            offset = (db.bot_runtime.find_one({"_id": "offset"}) or {}).get("next")
            log.info("Polling ready")
            while not stop.is_set() and not scheduler.stop.is_set():
                try:
                    batch = bot.get_updates(
                        offset=offset,
                        limit=50,
                        timeout=20,
                        long_polling_timeout=8,
                        allowed_updates=["message", "callback_query", "channel_post"],
                    )
                    record_poll()
                except ApiTelegramException as e:
                    if e.error_code == 409:
                        log.error("Telegram 409: another poller or webhook is active")
                        stop.wait(30)
                    elif e.error_code == 429:
                        stop.wait(
                            e.result_json.get("parameters", {}).get("retry_after", 10)
                        )
                    elif e.error_code == 401:
                        raise StartupError(
                            "Telegram BOT_TOKEN açarını rədd etdi."
                        ) from None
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
                    m = (
                        upd.channel_post
                        or upd.message
                        or (upd.callback_query and upd.callback_query.message)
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
        except (ApiException, OSError, RuntimeError, PyMongoError) as e:
            log.error(
                "Initialization or database failure (%s). Retrying.", type(e).__name__
            )
            stop.wait(5)
        finally:
            if scheduler:
                scheduler.stop.set()
                scheduler.thread.join(timeout=12)
            if music_thread:
                handler.music.wake.set()
                music_thread.join(timeout=5)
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
    bot = telebot.TeleBot(cfg.token, parse_mode="HTML", threaded=False)
    server = serve(cfg.port)
    Thread(target=warm_cache, args=(stop, record_poster_cache), daemon=True, name="poster-cache").start()
    try:
        try:
            db = connect(cfg)
        except InvalidName:
            raise StartupError(
                "MONGO_DB üçün düzgün baza adı yazın. Məsələn, ozan_culture."
            ) from None
        except (ValueError, ConfigurationError):
            raise StartupError(
                "MONGO_URI oxunmadı. Atlas ünvanını, DNS və parolun URL kodlamasını yoxlayın."
            ) from None
        try:
            server.mini_app = (cfg.token, db)
            server.play_app = (bot, db, cfg.app_channel, cfg.app_channel_url)
            poll(bot, db, cfg, stop)
        finally:
            db.client.close()
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    try:
        main()
    except StartupError as exc:
        log.critical("Başlanğıc xətası. %s", exc)
        raise SystemExit(1) from None
    except Exception as exc:  # noqa: BLE001 - avoid exposing credentials in third-party tracebacks
        import traceback

        frame = traceback.extract_tb(exc.__traceback__)[-1]
        log.critical(
            "Başlanğıc xətası (%s), %s, sətir %s.",
            type(exc).__name__,
            frame.name,
            frame.lineno,
        )
        raise SystemExit(1) from None

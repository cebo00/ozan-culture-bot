import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parent
BRAND = "OzanCulture"
COMMUNITY = "Ozanlar Derneyi"
USERNAME = "ozanculture_bot"
DEFAULT_APP_CHANNEL = "@ozanlaraz"  # Confirmed public channel; may be overridden in Render.


class StartupError(ValueError):
    """Only use fixed messages and known setting names, never credential values."""


def env(key, default=""):
    value = os.getenv(key, default).strip()
    # Dashboard fields may contain a quoted value or a whole copied .env line.
    value = value.removeprefix(f"{key}=").strip()
    if len(value) >= 2 and value[0] in "'\"`" and value[-1] == value[0]:
        value = value[1:-1].strip()
    return value


def integer(key: str, default: int, minimum: int, maximum: int) -> int:
    try:
        result = int(env(key) or default)
    except ValueError:
        result = minimum - 1
    if not minimum <= result <= maximum:
        raise StartupError(f"{key} üçün {minimum}–{maximum} arası tam ədəd yazın.")
    return result


def mini_app_url():
    explicit = env("MINI_APP_URL")
    base = env("RENDER_EXTERNAL_URL")
    value = explicit or (base.rstrip("/") + "/app/" if base else "")
    if not value:
        return ""
    try:
        parts = urlsplit(value)
        valid = (parts.scheme == "https" and bool(parts.hostname)
                 and not parts.username and not parts.password
                 and not parts.query and not parts.fragment
                 and not any(c.isspace() for c in value))
    except ValueError:
        valid = False
    if not valid:
        if explicit:
            raise StartupError("MINI_APP_URL üçün HTTPS ünvanı daxil edin.")
        return ""
    return value


def app_channel_settings():
    channel = env("APP_CHANNEL", DEFAULT_APP_CHANNEL)
    link = env("APP_CHANNEL_URL")
    if not channel:
        return "", ""
    if re.fullmatch(r"@[A-Za-z0-9_]{4,32}", channel):
        link = link or "https://t.me/" + channel[1:]
    elif not re.fullmatch(r"-100[0-9]{5,16}", channel):
        raise StartupError("APP_CHANNEL üçün @istifadəçi_adı və ya -100 ilə başlayan kanal ID-si daxil edin.")
    if not re.fullmatch(r"https://t\.me/(?:[A-Za-z0-9_]{4,32}|\+[A-Za-z0-9_-]+|joinchat/[A-Za-z0-9_-]+)", link):
        raise StartupError("APP_CHANNEL_URL üçün etibarlı Telegram kanal keçidi daxil edin.")
    return channel, link


@dataclass(frozen=True)
class Settings:
    token: str = field(repr=False, default="")
    uri: str = field(repr=False, default="")
    database: str = "ozan_culture"
    zone: str = "Asia/Baku"
    port: int = 10000
    duration: int = 30
    hints: tuple[int, ...] = (10, 18, 25)
    threshold: int = 90
    mini_app_url: str = ""
    app_channel: str = ""
    app_channel_url: str = ""

    @classmethod
    def read(cls, *, bot=True):
        token = env("BOT_TOKEN") or env("TELEGRAM_BOT_TOKEN")
        uri = env("MONGO_URI") or env("MONGODB_URI")
        missing = []
        if bot and not token:
            missing.append("BOT_TOKEN")
        if not uri:
            missing.append("MONGO_URI")
        if missing:
            raise StartupError(
                "Render → Environment bölməsində çatışmır: " + ", ".join(missing)
            )
        if bot and not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
            raise StartupError(
                "BOT_TOKEN formatı yanlışdır. Yalnız BotFather açarını daxil edin."
            )
        if not uri.startswith(("mongodb://", "mongodb+srv://")) or any(
            c.isspace() for c in uri
        ):
            raise StartupError(
                "MONGO_URI formatı yanlışdır. mongodb+srv:// və ya mongodb:// ilə başlamalıdır. Boşluqları URL formatında kodlayın."
            )
        zone = env("TIMEZONE") or "Asia/Baku"
        try:
            ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError):
            raise StartupError("TIMEZONE yanlışdır. Asia/Baku istifadə edin.") from None
        duration = integer("ROUND_SECONDS", cls.duration, 10, 600)
        raw_hints = env("HINT_SECONDS", ",".join(map(str, cls.hints)))
        try:
            hints = (
                tuple(int(s.strip()) for s in raw_hints.split(",")) if raw_hints else ()
            )
        except ValueError:
            raise StartupError(
                "HINT_SECONDS vergüllə ayrılmış saniyələr olmalıdır."
            ) from None
        # Older Render services may still have the previous example values.
        if (duration in (cls.duration, 60) and hints == (20, 35, 50)) or (
            duration == 60 and "HINT_SECONDS" not in os.environ
        ):
            duration, hints = cls.duration, cls.hints
        if (
            len(hints) > 3
            or tuple(sorted(set(hints))) != hints
            or any(not 0 < s < duration for s in hints)
        ):
            raise StartupError(
                "HINT_SECONDS artan sıra ilə ən çox üç dəyər alır. Hər biri ROUND_SECONDS-dən kiçik olmalıdır."
            )
        app_channel, app_channel_url = app_channel_settings()
        return cls(
            token=token,
            uri=uri,
            database=env("MONGO_DB") or "ozan_culture",
            zone=zone,
            port=integer("PORT", 10000, 1, 65535),
            duration=duration,
            hints=hints,
            threshold=integer("FUZZY_THRESHOLD", 90, 80, 100),
            mini_app_url=mini_app_url(),
            app_channel=app_channel,
            app_channel_url=app_channel_url,
        )

import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
BRAND = "Ozanlar Derneyi"
USERNAME = "ozanculture_bot"


def env(key, default=""):
    return os.getenv(key, default).strip()


@dataclass(frozen=True)
class Settings:
    token: str = field(repr=False, default="")
    uri: str = field(repr=False, default="")
    database: str = "ozan_culture"
    zone: str = "Asia/Baku"
    port: int = 10000
    duration: int = 60
    hints: tuple[int, ...] = (20, 35, 50)
    threshold: int = 90

    @classmethod
    def read(cls, *, bot=True):
        cfg = cls(
            env("BOT_TOKEN"),
            env("MONGO_URI"),
            env("MONGO_DB", "ozan_culture"),
            env("TIMEZONE", "Asia/Baku"),
            int(env("PORT", "10000")),
            int(env("ROUND_SECONDS", "60")),
            tuple(
                int(s.strip())
                for s in env("HINT_SECONDS", "20,35,50").split(",")
                if s.strip()
            ),
            int(env("FUZZY_THRESHOLD", "90")),
        )
        if not cfg.uri or (bot and not cfg.token):
            raise ValueError("BOT_TOKEN / MONGO_URI ayarlarını yoxlayın.")
        ZoneInfo(cfg.zone)
        if not (
            0 < cfg.port < 65536
            and 80 <= cfg.threshold <= 100
            and 10 <= cfg.duration <= 600
            and len(cfg.hints) <= 3
            and tuple(sorted(set(cfg.hints))) == cfg.hints
            and all(0 < s < cfg.duration for s in cfg.hints)
        ):
            raise ValueError("Vaxt, port və uyğunluq ayarlarını yoxlayın.")
        return cfg

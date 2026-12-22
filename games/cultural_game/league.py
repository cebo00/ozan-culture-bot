"""Time-bounded Ozan Liqası over the existing award ledger."""

from datetime import datetime, timedelta
from html import escape
from zoneinfo import ZoneInfo

from .scoring import totals

BAKU = ZoneInfo("Asia/Baku")
PERIODS = {"week": "Həftəlik", "month": "Aylıq"}
MODES = {"easy": "Asan", "classic": "Klassik", "expert": "Ekspert"}


def window(period, now=None):
    local = datetime.now(BAKU) if now is None else datetime.fromtimestamp(now, BAKU)
    today = local.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "week":
        start = today - timedelta(days=today.weekday())
        end = start + timedelta(days=7)
    elif period == "month":
        start = today.replace(day=1)
        end = (start + timedelta(days=32)).replace(day=1)
    else:
        raise ValueError("Bilinməyən liqa dövrü.")
    return start, end


def standings(db, *, chat=None, period="week", mode="classic", now=None):
    if mode not in MODES:
        raise ValueError("Bilinməyən oyun rejimi.")
    start, end = window(period, now)
    filters = {"at": {"$gte": start.timestamp(), "$lt": end.timestamp()}}
    filters["mode"] = {"$in": ["classic", None]} if mode == "classic" else mode
    if chat is not None:
        filters["chat"] = chat
    return totals(db, **filters)


def board(db, *, chat=None, period="week", mode="classic", now=None):
    rows = standings(db, chat=chat, period=period, mode=mode, now=now)
    start, end = window(period, now)
    label = "Qrup" if chat is not None else "Ümumi"
    body = "\n".join(
        f"{idx}. {escape(row.get('name') or 'Oyunçu')} • {row['score']} xal"
        for idx, row in enumerate(rows, 1)
    ) or "Bu dövrdə hələ xal qazanan yoxdur."
    dates = f"{start:%d.%m}–{end - timedelta(days=1):%d.%m.%Y}"
    return f"🏆 <b>Ozan Liqası</b>\n{label} · {PERIODS[period]} · {MODES[mode]}\n{dates}\n\n{body}"


def from_command(db, args=(), *, chat=None, now=None):
    if not isinstance(args, (tuple, list)):
        args = args.split()
    args = [part.casefold() for part in args]
    if (
        len(args) > 3
        or (len(args) >= 1 and args[0] not in PERIODS)
        or (len(args) >= 2 and args[1] not in MODES)
        or (len(args) == 3 and args[2] != "global")
    ):
        return "İstifadə: /cultureleague [week|month] [easy|classic|expert] [global]"
    period = args[0] if args else "week"
    mode = args[1] if len(args) >= 2 else "classic"
    return board(
        db, chat=None if len(args) == 3 else chat, period=period, mode=mode, now=now
    )

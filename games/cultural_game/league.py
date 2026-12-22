"""Time-bounded Ozan Liqası over the existing award ledger."""

from datetime import datetime, timedelta
from html import escape
from zoneinfo import ZoneInfo

from .scoring import totals

BAKU = ZoneInfo("Asia/Baku")
PERIODS = {"week": "Həftəlik", "month": "Aylıq"}
LEGACY_MODES = ("easy", "classic", "expert")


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


def standings(db, *, chat=None, period="week", now=None):
    start, end = window(period, now)
    filters = {"at": {"$gte": start.timestamp(), "$lt": end.timestamp()}}
    if chat is not None:
        filters["chat"] = chat
    return totals(db, **filters)


def board(db, *, chat=None, period="week", now=None):
    rows = standings(db, chat=chat, period=period, now=now)
    start, end = window(period, now)
    label = "Qrup" if chat is not None else "Ümumi"
    body = "\n".join(
        f"{idx}. {escape(row.get('name') or 'Oyunçu')} • {row['score']} xal"
        for idx, row in enumerate(rows, 1)
    ) or "Bu dövrdə hələ xal qazanan yoxdur."
    dates = f"{start:%d.%m}–{end - timedelta(days=1):%d.%m.%Y}"
    return f"🏆 <b>Ozan Liqası</b>\n{label} · {PERIODS[period]}\n{dates}\n\n{body}"


def command_filters(args=(), *, group=False):
    if not isinstance(args, (tuple, list)):
        args = args.split()
    args = [part.casefold() for part in args]
    # Older command links still select the requested period and scope.
    if len(args) >= 2 and args[1] in LEGACY_MODES:
        del args[1]
    if len(args) > 2 or (args and args[0] not in PERIODS):
        return None
    if len(args) == 2 and args[1] != "global":
        return None
    return (args[0] if args else "week", "global" if not group or len(args) == 2 else "group")


def from_command(db, args=(), *, chat=None, now=None):
    filters = command_filters(args, group=chat is not None)
    if not filters:
        return "İstifadə: /cultureleague [week|month] [global]"
    period, scope = filters
    return board(db, chat=None if scope == "global" else chat, period=period, now=now)

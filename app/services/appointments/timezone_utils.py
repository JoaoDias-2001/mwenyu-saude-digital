from datetime import date, datetime, time, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core.config import settings
from app.core.security import ensure_utc

_WAT_FALLBACK = timezone(timedelta(hours=1), name="WAT")


def get_luanda_tz() -> tzinfo:
    """Devolve o fuso Africa/Luanda (com fallback fixo UTC+1/WAT no Windows sem tzdata)."""
    try:
        return ZoneInfo(settings.appointment_timezone)
    except ZoneInfoNotFoundError:
        return _WAT_FALLBACK


def to_luanda(dt: datetime) -> datetime:
    """Converte um datetime UTC (ou aware) para hora local Africa/Luanda."""
    return ensure_utc(dt).astimezone(get_luanda_tz())


def luanda_to_utc(dt: datetime) -> datetime:
    """Interpreta datetimes naive como Africa/Luanda e devolve sempre em UTC."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=get_luanda_tz())
    return dt.astimezone(timezone.utc)


def luanda_day_bounds_utc(target_date: date) -> tuple[datetime, datetime]:
    """Devolve o início e fim em UTC correspondentes a um dia civil em Africa/Luanda."""
    tz = get_luanda_tz()
    start_local = datetime.combine(target_date, time.min, tzinfo=tz)
    end_local = start_local + timedelta(days=1)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)


def format_luanda(dt: datetime) -> str:
    """Formata data/hora local para apresentação em PT-PT."""
    return to_luanda(dt).strftime("%d/%m/%Y %H:%M")
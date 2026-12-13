from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from app.config import config

LOCAL_TZ = timezone(timedelta(hours=config.tz_offset))


def escape(value: str | None) -> str:
    """Экранирование пользовательского текста для HTML parse_mode."""
    return html.escape(value or "", quote=False)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def fmt_dt(value: str | None) -> str:
    if not value:
        return "—"
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return value
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(LOCAL_TZ).strftime("%d.%m.%Y %H:%M")


def fmt_date(value: str | None) -> str:
    if not value:
        return "бессрочно"
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return value
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(LOCAL_TZ).strftime("%d.%m.%Y")


def fmt_money(kopecks: int | None) -> str:
    kopecks = int(kopecks or 0)
    sign = "-" if kopecks < 0 else ""
    rub, kop = divmod(abs(kopecks), 100)
    rub_text = f"{rub:,}".replace(",", " ")
    if kop:
        return f"{sign}{rub_text},{kop:02d} ₽"
    return f"{sign}{rub_text} ₽"


def parse_money(text: str) -> int | None:
    """Переводит строку ('1 490,50', '1490.5') в копейки."""
    cleaned = (
        (text or "")
        .strip()
        .lower()
        .replace("₽", "")
        .replace("руб", "")
        .replace("р.", "")
        .replace("р", "")
        .replace(" ", "")
        .replace(",", ".")
    )
    if not cleaned:
        return None
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None
    if value <= 0:
        return None
    kopecks = int((value * 100).to_integral_value(rounding=ROUND_HALF_UP))
    return kopecks if kopecks > 0 else None


def parse_expiry(text: str) -> str | None:
    """'31.12.2026' -> ISO-строка конца дня. 'нет'/'-' -> None. Ошибка -> ValueError."""
    raw = (text or "").strip()
    if raw.lower() in {"нет", "-", "no", "0", "бессрочно"}:
        return None
    for fmt in ("%d.%m.%Y", "%d.%m.%y", "%Y-%m-%d"):
        try:
            day = datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
        return datetime(day.year, day.month, day.day, 23, 59, 59, tzinfo=LOCAL_TZ).isoformat()
    raise ValueError("bad date")


def promo_expired(expires_at: str | None) -> bool:
    if not expires_at:
        return False
    try:
        dt = datetime.fromisoformat(expires_at)
    except ValueError:
        return False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt < datetime.now(timezone.utc)


def apply_discount(amount: int, percent: int) -> int:
    if percent <= 0:
        return int(amount)
    percent = min(int(percent), 100)
    discounted = int(Decimal(amount) * (100 - percent) / 100)
    return max(1, discounted)


def user_mention(user_id: int | None, name: str | None) -> str:
    display = escape(name or "Пользователь")
    if not user_id:
        return display
    return f'<a href="tg://user?id={user_id}">{display}</a>'


def truncate(text: str, limit: int = 500) -> str:
    text = text or ""
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def username_of(username: str | None) -> str:
    return f"@{username}" if username else "без username"

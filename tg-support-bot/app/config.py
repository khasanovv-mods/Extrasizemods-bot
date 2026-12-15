from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on", "y", "да"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip().replace("_", "").replace(" ", ""))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        val = float(raw.strip().replace(",", ".").replace(" ", ""))
        return val if val > 0 else default
    except ValueError:
        return default


def _parse_admin_ids(raw: str) -> frozenset[int]:
    result: set[int] = set()
    for chunk in raw.replace(";", ",").replace("\n", ",").replace(" ", ",").split(","):
        chunk = chunk.strip()
        if chunk.lstrip("-").isdigit():
            result.add(int(chunk))
    return frozenset(result)


def _parse_chat_id(raw: str) -> int | str | None:
    value = (raw or "").strip()
    if not value:
        return None
    if value.lstrip("-").isdigit():
        return int(value)
    return value


def _db_path() -> Path:
    raw = os.getenv("DB_PATH", "").strip()
    if not raw:
        return BASE_DIR / "data" / "bot.db"
    path = Path(raw)
    return path if path.is_absolute() else BASE_DIR / path


@dataclass(frozen=True)
class Config:
    bot_token: str = os.getenv("BOT_TOKEN", "").strip()
    admin_ids: frozenset[int] = field(
        default_factory=lambda: _parse_admin_ids(os.getenv("ADMIN_IDS", ""))
    )
    payment_mode: str = os.getenv("PAYMENT_MODE", "mock").strip().lower()
    yookassa_shop_id: str = os.getenv("YOOKASSA_SHOP_ID", "").strip()
    yookassa_secret_key: str = os.getenv("YOOKASSA_SECRET_KEY", "").strip()
    return_url: str = os.getenv("RETURN_URL", "https://t.me").strip()
    topup_max_kopecks: int = _env_int("TOPUP_MAX_RUB", 10000) * 100
    stars_rub_rate: float = _env_float("STARS_RUB_RATE", 2.0)
    gift_recipient: str = os.getenv("GIFT_RECIPIENT", "").strip()
    premium_emoji: bool = _env_bool("PREMIUM_EMOJI", True)
    tz_offset: int = _env_int("TZ_OFFSET", 3)
    reviews_channel: int | str | None = field(
        default_factory=lambda: _parse_chat_id(
            os.getenv("REVIEWS_CHANNEL", "@reviews_extrasize")
        )
    )
    reviews_channel_url: str = os.getenv(
        "REVIEWS_CHANNEL_URL", "https://t.me/reviews_extrasize"
    ).strip()
    private_channel_id: int | str | None = field(
        default_factory=lambda: _parse_chat_id(os.getenv("PRIVATE_CHANNEL_ID", ""))
    )
    required_channel: int | str | None = field(
        default_factory=lambda: _parse_chat_id(
            os.getenv("REQUIRED_CHANNEL", "@extrasizemods")
        )
    )
    required_channel_url: str = os.getenv(
        "REQUIRED_CHANNEL_URL", "https://t.me/extrasizemods"
    ).strip()
    db_path: Path = field(default_factory=_db_path)

    @property
    def live_payments(self) -> bool:
        return (
            self.payment_mode == "live"
            and bool(self.yookassa_shop_id)
            and bool(self.yookassa_secret_key)
        )

    def is_admin(self, user_id: int) -> bool:
        return user_id in self.admin_ids


config = Config()

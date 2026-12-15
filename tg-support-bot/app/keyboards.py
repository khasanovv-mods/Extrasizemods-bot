from __future__ import annotations

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from app.config import config
from app.emoji import EMOJI

BTN_QUESTION = "Задать вопрос"
BTN_CATALOG = "Каталог"
BTN_PROFILE = "Профиль"
BTN_PROMO = "Промокод"
BTN_ABOUT = "О сервисе"
BTN_REVIEWS = "Отзывы"
BTN_ADMIN = "Админ-панель"
BTN_ADMIN_PROMO = "Создать промокод"
BTN_CANCEL = "Отмена"

# Подписи из версий до Bot API 9.4 (с эмодзи в тексте) — чтобы кнопки,
# отправленные до обновления, продолжали работать.
BTN_QUESTION_OLD = "❓ Задать вопрос"
BTN_CATALOG_OLD = "🛒 Каталог"
BTN_PROFILE_OLD = "👤 Профиль"
BTN_PROMO_OLD = "🎁 Промокод"
BTN_ADMIN_OLD = "🛠 Админ-панель"
BTN_ADMIN_PROMO_OLD = "🎁 Создать промокод"
BTN_CANCEL_OLD = "✖️ Отмена"

STYLE_PRIMARY = "primary"
STYLE_SUCCESS = "success"
STYLE_DANGER = "danger"


def _icon(icon: str | None) -> str | None:
    if not config.premium_emoji or not icon:
        return None
    return EMOJI.get(icon, (None, ""))[1] or None


def ibtn(
    text: str,
    *,
    icon: str | None = None,
    style: str | None = None,
    **kwargs,
) -> InlineKeyboardButton:
    """Inline-кнопка с премиум-иконкой и цветом."""
    return InlineKeyboardButton(
        text=text,
        icon_custom_emoji_id=_icon(icon),
        style=style,
        **kwargs,
    )


def rbtn(
    text: str,
    *,
    icon: str | None = None,
    style: str | None = None,
    **kwargs,
) -> KeyboardButton:
    """Кнопка нижнего меню с премиум-иконкой и цветом."""
    return KeyboardButton(
        text=text,
        icon_custom_emoji_id=_icon(icon),
        style=style,
        **kwargs,
    )


def main_menu(is_admin: bool = False) -> ReplyKeyboardMarkup:
    rows = [
        [
            rbtn(BTN_QUESTION, icon="question", style=STYLE_PRIMARY),
            rbtn(BTN_CATALOG, icon="cart", style=STYLE_SUCCESS),
        ],
        [
            rbtn(BTN_PROFILE, icon="briefcase", style=STYLE_PRIMARY),
            rbtn(BTN_PROMO, icon="key", style=STYLE_PRIMARY),
        ],
        [
            rbtn(BTN_ABOUT, icon="idea", style=STYLE_PRIMARY),
            rbtn(BTN_REVIEWS, icon="star", style=STYLE_PRIMARY),
        ],
    ]
    if is_admin:
        rows.append(
            [
                rbtn(BTN_ADMIN, icon="brain", style=STYLE_PRIMARY),
                rbtn(BTN_ADMIN_PROMO, icon="key", style=STYLE_SUCCESS),
            ]
        )
    return ReplyKeyboardMarkup(
        keyboard=rows,
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Выберите действие…",
    )


def cancel_reply_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[rbtn(BTN_CANCEL, icon="forbidden", style=STYLE_DANGER)]],
        resize_keyboard=True,
        input_field_placeholder="Отправьте сообщение или отмените…",
    )


def inline(*rows: list[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=list(rows))


def admin_panel_kb() -> InlineKeyboardMarkup:
    return inline(
        [ibtn("Создать промокод", icon="key", style=STYLE_SUCCESS,
              callback_data="admin:promo_new")],
        [ibtn("Промокоды", icon="key", callback_data="admin:promos")],
        [ibtn("Товары", icon="cart", callback_data="admin:products")],
        [ibtn("Рассылка всем", icon="plane", style=STYLE_PRIMARY,
              callback_data="admin:broadcast")],
        [ibtn("Статистика", icon="laptop", style=STYLE_PRIMARY,
              callback_data="admin:stats")],
    )


def cancel_inline_kb() -> InlineKeyboardMarkup:
    return inline(
        [ibtn("Отмена", icon="forbidden", style=STYLE_DANGER, callback_data="cancel")]
    )


def review_stars_kb(payment_id: int) -> InlineKeyboardMarkup:
    return inline(
        [
            ibtn("⭐ 1", callback_data=f"rev_rate:{payment_id}:1"),
            ibtn("⭐⭐ 2", callback_data=f"rev_rate:{payment_id}:2"),
            ibtn("⭐⭐⭐ 3", callback_data=f"rev_rate:{payment_id}:3"),
        ],
        [
            ibtn("⭐⭐⭐⭐ 4", callback_data=f"rev_rate:{payment_id}:4"),
            ibtn("⭐⭐⭐⭐⭐ 5", style=STYLE_SUCCESS, callback_data=f"rev_rate:{payment_id}:5"),
        ],
        [ibtn("Отмена", icon="forbidden", style=STYLE_DANGER, callback_data="cancel")],
    )

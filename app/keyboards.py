from __future__ import annotations

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

BTN_QUESTION = "❓ Задать вопрос"
BTN_CATALOG = "🛒 Каталог"
BTN_PROFILE = "👤 Профиль"
BTN_PROMO = "🎁 Промокод"
BTN_ADMIN = "🛠 Админ-панель"
BTN_ADMIN_PROMO = "🎁 Создать промокод"
BTN_CANCEL = "✖️ Отмена"


def main_menu(is_admin: bool = False) -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text=BTN_QUESTION), KeyboardButton(text=BTN_CATALOG)],
        [KeyboardButton(text=BTN_PROFILE), KeyboardButton(text=BTN_PROMO)],
    ]
    if is_admin:
        rows.append([KeyboardButton(text=BTN_ADMIN), KeyboardButton(text=BTN_ADMIN_PROMO)])
    return ReplyKeyboardMarkup(
        keyboard=rows,
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Выберите действие…",
    )


def cancel_reply_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BTN_CANCEL)]],
        resize_keyboard=True,
        input_field_placeholder="Отправьте сообщение или отмените…",
    )


def inline(*rows: list[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=list(rows))


def admin_panel_kb() -> InlineKeyboardMarkup:
    return inline(
        [InlineKeyboardButton(text="🎁 Создать промокод", callback_data="admin:promo_new")],
        [InlineKeyboardButton(text="🔑 Промокоды", callback_data="admin:promos")],
        [InlineKeyboardButton(text="🛒 Товары", callback_data="admin:products")],
        [InlineKeyboardButton(text="📊 Статистика", callback_data="admin:stats")],
    )


def cancel_inline_kb() -> InlineKeyboardMarkup:
    return inline([InlineKeyboardButton(text="✖️ Отмена", callback_data="cancel")])

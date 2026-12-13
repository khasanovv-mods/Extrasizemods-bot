"""Безопасная отправка сообщений с автоматическим фолбэком на обычные эмодзи."""

from __future__ import annotations

import logging
import re

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError
from aiogram.types import (
    InlineKeyboardMarkup,
    Message,
    ReplyKeyboardMarkup,
)

from app.emoji import EMOJI

log = logging.getLogger(__name__)

_TG_EMOJI = re.compile(r"<tg-emoji[^>]*>(.*?)</tg-emoji>", flags=re.S)
_EMOJI_BY_ID = {custom_id: char for char, custom_id in EMOJI.values()}
_premium_supported = True


def strip_premium(text: str) -> str:
    return _TG_EMOJI.sub(r"\1", text or "")


def _plain_button(button):
    """Копия кнопки без премиум-иконки; юникод-эмодзи возвращается в текст."""
    char = _EMOJI_BY_ID.get(button.icon_custom_emoji_id or "")
    text = f"{char} {button.text}" if char else button.text
    return button.model_copy(update={"icon_custom_emoji_id": None, "text": text})


def strip_button_icons(markup):
    """Убирает премиум-иконки из клавиатуры (фолбэк для старых клиентов)."""
    if markup is None:
        return None
    if isinstance(markup, InlineKeyboardMarkup):
        rows = [[_plain_button(button) for button in row] for row in markup.inline_keyboard]
        return markup.model_copy(update={"inline_keyboard": rows})
    if isinstance(markup, ReplyKeyboardMarkup):
        rows = [[_plain_button(button) for button in row] for row in markup.keyboard]
        return markup.model_copy(update={"keyboard": rows})
    return markup


def _is_emoji_error(error: str) -> bool:
    return (
        "custom_emoji" in error
        or "icon_custom_emoji" in error
        or "entity_text_invalid" in error
        or "can't parse entities" in error
        or "unsupported" in error
        or ("emoji" in error and "invalid" in error)
    )


async def send(bot: Bot, chat_id: int | str, text: str, **kwargs) -> Message | None:
    """Отправляет сообщение. Возвращает Message или None (бот заблокирован и т.п.)."""
    global _premium_supported
    if not _premium_supported:
        text = strip_premium(text)
        if "reply_markup" in kwargs:
            kwargs["reply_markup"] = strip_button_icons(kwargs["reply_markup"])

    try:
        return await bot.send_message(chat_id, text, **kwargs)
    except TelegramForbiddenError:
        log.info("Пользователь %s заблокировал бота", chat_id)
        return None
    except TelegramBadRequest as exc:
        error = str(exc).lower()
        if _is_emoji_error(error):
            _premium_supported = False
            log.warning("Премиум-эмодзи не поддерживаются, переключаюсь на обычные: %s", exc)
            if "reply_markup" in kwargs:
                kwargs["reply_markup"] = strip_button_icons(kwargs["reply_markup"])
            try:
                return await bot.send_message(chat_id, strip_premium(text), **kwargs)
            except TelegramAPIError as exc2:
                log.warning("Не удалось отправить сообщение %s: %s", chat_id, exc2)
                return None
        log.warning("Не удалось отправить сообщение %s: %s", chat_id, exc)
        return None
    except TelegramAPIError as exc:
        log.warning("Не удалось отправить сообщение %s: %s", chat_id, exc)
        return None


async def edit(message: Message, text: str, **kwargs) -> bool:
    """Редактирует сообщение, откатываясь на обычные эмодзи при ошибке."""
    global _premium_supported
    if not _premium_supported:
        text = strip_premium(text)
        if "reply_markup" in kwargs:
            kwargs["reply_markup"] = strip_button_icons(kwargs["reply_markup"])

    for attempt in range(2):
        try:
            await message.edit_text(text, **kwargs)
            return True
        except TelegramBadRequest as exc:
            error = str(exc).lower()
            if "message is not modified" in error:
                return True
            if attempt == 0 and _is_emoji_error(error):
                _premium_supported = False
                text = strip_premium(text)
                if "reply_markup" in kwargs:
                    kwargs["reply_markup"] = strip_button_icons(kwargs["reply_markup"])
                continue
            log.warning("Не удалось изменить сообщение: %s", exc)
            return False
        except TelegramAPIError as exc:
            log.warning("Не удалось изменить сообщение: %s", exc)
            return False
    return False

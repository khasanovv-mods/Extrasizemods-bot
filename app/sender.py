"""Безопасная отправка сообщений с автоматическим фолбэком на обычные эмодзи."""

from __future__ import annotations

import logging
import re

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError
from aiogram.types import Message

log = logging.getLogger(__name__)

_TG_EMOJI = re.compile(r"<tg-emoji[^>]*>(.*?)</tg-emoji>", flags=re.S)
_premium_supported = True


def strip_premium(text: str) -> str:
    return _TG_EMOJI.sub(r"\1", text or "")


def _is_emoji_error(error: str) -> bool:
    return (
        "custom_emoji" in error
        or "entity_text_invalid" in error
        or "can't parse entities" in error
        or "unsupported" in error
        or ("emoji" in error and "invalid" in error)
    )


async def send(bot: Bot, chat_id: int, text: str, **kwargs) -> Message | None:
    """Отправляет сообщение. Возвращает Message или None (бот заблокирован и т.п.)."""
    global _premium_supported
    if not _premium_supported:
        text = strip_premium(text)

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
                continue
            log.warning("Не удалось изменить сообщение: %s", exc)
            return False
        except TelegramAPIError as exc:
            log.warning("Не удалось изменить сообщение: %s", exc)
            return False
    return False

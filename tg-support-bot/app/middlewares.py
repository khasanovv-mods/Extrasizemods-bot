"""Middleware обязательной подписки на Telegram-канал."""

from __future__ import annotations

import logging
import time
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, Message, TelegramObject

from app.config import config
from app.emoji import e
from app.keyboards import STYLE_PRIMARY, STYLE_SUCCESS, ibtn, inline
from app.sender import send

log = logging.getLogger(__name__)

_SUB_CACHE_TTL = 30.0  # кэшируем только подтверждённые подписки на 30 сек
_sub_cache: dict[int, float] = {}
_MEMBER_STATUSES = {"member", "administrator", "creator"}


async def is_subscribed(bot: Bot, user_id: int, *, use_cache: bool = True) -> bool:
    """Проверяет, подписан ли пользователь на обязательный канал."""
    channel = config.required_channel
    if not channel:
        return True
    if config.is_admin(user_id):
        return True

    now = time.monotonic()
    if use_cache:
        exp = _sub_cache.get(user_id)
        if exp and exp > now:
            return True

    try:
        member = await bot.get_chat_member(chat_id=channel, user_id=user_id)
    except TelegramAPIError as exc:
        log.warning(
            "Не удалось проверить подписку %s на канал %s: %s",
            user_id,
            channel,
            exc,
        )
        # Если бот ещё не добавлен администратором в канал, не блокируем всех пользователей.
        return True

    status = str(getattr(member, "status", "") or "").lower()
    ok = status in _MEMBER_STATUSES or (
        status == "restricted" and bool(getattr(member, "is_member", False))
    )
    if ok:
        _sub_cache[user_id] = now + _SUB_CACHE_TTL
    else:
        _sub_cache.pop(user_id, None)
    return ok


def subscribe_prompt() -> tuple[str, Any]:
    text = (
        f"{e('lock')} <b>Для использования бота подпишитесь на наш канал</b>\n\n"
        f"Подпишитесь на канал и нажмите «Проверить подписку» — после этого откроется доступ ко всем разделам бота."
    )
    rows = []
    if config.required_channel_url:
        rows.append(
            [
                ibtn(
                    "Подписаться на канал",
                    icon="plane",
                    style=STYLE_PRIMARY,
                    url=config.required_channel_url,
                )
            ]
        )
    rows.append(
        [
            ibtn(
                "Я подписался · Проверить",
                icon="check",
                style=STYLE_SUCCESS,
                callback_data="check_sub",
            )
        ]
    )
    return text, inline(*rows)


class SubscriptionGateMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if not config.required_channel:
            return await handler(event, data)

        bot: Bot | None = data.get("bot")
        if bot is None:
            return await handler(event, data)

        if isinstance(event, CallbackQuery):
            if event.data == "check_sub":
                return await handler(event, data)
            user = event.from_user
            if user and not await is_subscribed(bot, user.id):
                text, kb = subscribe_prompt()
                await event.answer("Сначала подпишитесь на канал.", show_alert=True)
                if event.message:
                    await send(bot, event.message.chat.id, text, reply_markup=kb)
                return None
            return await handler(event, data)

        if isinstance(event, Message):
            user = event.from_user
            if user and not await is_subscribed(bot, user.id):
                text, kb = subscribe_prompt()
                await send(bot, event.chat.id, text, reply_markup=kb)
                return None
            return await handler(event, data)

        return await handler(event, data)

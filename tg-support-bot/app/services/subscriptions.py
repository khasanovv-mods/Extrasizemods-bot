"""Автовыдача доступа в приватный канал PRIVATE BLOCK и контроль сроков подписки."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from app.config import config
from app.db import db
from app.emoji import e
from app.keyboards import STYLE_PRIMARY, ibtn, inline
from app.sender import send
from app.utils import now_iso

log = logging.getLogger(__name__)

EXPIRY_CHECK_INTERVAL = 30 * 60  # проверка истёкших подписок каждые 30 минут


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


class SubscriptionService:
    def __init__(self) -> None:
        self._bot: Bot | None = None
        self._task: asyncio.Task | None = None

    async def startup(self, bot: Bot) -> None:
        self._bot = bot
        self._task = asyncio.create_task(self._expiry_loop())

    async def shutdown(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    async def grant_private_access(
        self, bot: Bot, payment: dict, product: dict
    ) -> tuple[bool, str | None, str | None, str | None]:
        """Создаёт одноразовую ссылку-приглашение в приватный канал и сохраняет подписку.

        Возвращает (ok, invite_link, expires_at_iso, error_text).
        """
        channel_id = config.private_channel_id
        if channel_id is None:
            return False, None, None, "PRIVATE_CHANNEL_ID не задан в .env"

        user_id = int(payment["user_id"])
        sub_days = product.get("subscription_days")
        now = datetime.now(timezone.utc)

        # Если у пользователя уже есть активная подписка — продлеваем от её окончания.
        existing = await db.get_active_subscription(user_id)
        if sub_days is None:
            expires_at_iso: str | None = None
        else:
            base_dt = now
            if existing:
                if existing.get("expires_at") is None:
                    # Уже бессрочная подписка — оставляем бессрочной.
                    expires_at_iso = None
                    base_dt = None
                else:
                    existing_end = _parse_iso(existing.get("expires_at"))
                    if existing_end and existing_end > now:
                        base_dt = existing_end
            if base_dt is not None:
                expires_at_iso = (base_dt + timedelta(days=int(sub_days))).isoformat(
                    timespec="seconds"
                )

        # Если пользователь ранее был исключён по истечении подписки — снимаем бан перед входом.
        try:
            await bot.unban_chat_member(
                chat_id=channel_id, user_id=user_id, only_if_banned=True
            )
        except TelegramAPIError as exc:
            log.debug("unban_chat_member(%s, %s): %s", channel_id, user_id, exc)

        # Создаём персональную одноразовую ссылку (member_limit=1).
        try:
            link = await bot.create_chat_invite_link(
                chat_id=channel_id,
                member_limit=1,
                name=f"Order #{payment['id']} (uid {user_id})"[:32],
            )
        except TelegramAPIError as exc:
            log.exception(
                "Не удалось создать ссылку-приглашение в %s для заказа #%s: %s",
                channel_id,
                payment["id"],
                exc,
            )
            return False, None, None, str(exc)

        await db.create_subscription(
            user_id=user_id,
            payment_id=int(payment["id"]),
            product_id=product.get("id"),
            channel_id=str(channel_id),
            invite_link=link.invite_link,
            started_at=now.isoformat(timespec="seconds"),
            expires_at=expires_at_iso,
        )
        return True, link.invite_link, expires_at_iso, None

    async def _expiry_loop(self) -> None:
        while True:
            try:
                await self._process_expired()
            except asyncio.CancelledError:
                return
            except Exception as exc:
                log.exception("Ошибка проверки истёкших подписок: %s", exc)
            await asyncio.sleep(EXPIRY_CHECK_INTERVAL)

    async def _process_expired(self) -> None:
        if self._bot is None:
            return
        expired = await db.list_expired_subscriptions(now_iso())
        for sub in expired:
            user_id = int(sub["user_id"])
            raw_channel = sub["channel_id"]
            channel_id: int | str = (
                int(raw_channel) if raw_channel.lstrip("-").isdigit() else raw_channel
            )
            try:
                # Кик без перманентного бана: ban + immediate unban.
                await self._bot.ban_chat_member(chat_id=channel_id, user_id=user_id)
                await self._bot.unban_chat_member(
                    chat_id=channel_id, user_id=user_id, only_if_banned=True
                )
            except TelegramAPIError as exc:
                log.warning(
                    "Не удалось удалить пользователя %s из канала %s: %s",
                    user_id,
                    channel_id,
                    exc,
                )
            await db.mark_subscription_expired(int(sub["id"]))
            await send(
                self._bot,
                user_id,
                f"{e('clock')} <b>Срок вашей подписки PRIVATE BLOCK истёк.</b>\n\n"
                f"Вы можете продлить доступ в любой момент в каталоге бота.",
                reply_markup=inline(
                    [
                        ibtn(
                            "Продлить в каталоге",
                            icon="cart",
                            style=STYLE_PRIMARY,
                            callback_data="catalog",
                        )
                    ]
                ),
            )


subscriptions = SubscriptionService()

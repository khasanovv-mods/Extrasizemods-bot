from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BotCommand,
    BotCommandScopeChat,
    BotCommandScopeDefault,
    ErrorEvent,
)

from app.config import config
from app.db import db
from app.handlers import admin, catalog, common, reviews, user
from app.middlewares import SubscriptionGateMiddleware
from app.services.payments import payments
from app.services.subscriptions import subscriptions

log = logging.getLogger(__name__)


async def _set_commands(bot: Bot) -> None:
    user_commands = [
        BotCommand(command="start", description="Главное меню"),
        BotCommand(command="about", description="О сервисе и услугах"),
        BotCommand(command="help", description="Помощь"),
        BotCommand(command="cancel", description="Отменить действие"),
    ]
    await bot.set_my_commands(user_commands, scope=BotCommandScopeDefault())

    for admin_id in config.admin_ids:
        try:
            await bot.set_my_commands(
                user_commands + [BotCommand(command="admin", description="Админ-панель")],
                scope=BotCommandScopeChat(chat_id=admin_id),
            )
        except Exception as exc:  # админ мог ни разу не запускать бота
            log.warning("Не удалось задать команды для %s: %s", admin_id, exc)


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    )

    if not config.bot_token:
        raise SystemExit(
            "BOT_TOKEN не задан. Создайте .env по образцу .env.example и заполните токен."
        )
    if not config.admin_ids:
        log.warning(
            "ADMIN_IDS пуст: вопросы и оплаты не будут отправляться администраторам."
        )
    if config.payment_mode == "live" and not config.live_payments:
        log.warning(
            "PAYMENT_MODE=live, но ключи ЮKassa не заполнены — "
            "оплата будет работать в тестовом режиме."
        )

    await db.connect()

    bot = Bot(
        token=config.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dispatcher = Dispatcher(storage=MemoryStorage())

    sub_gate = SubscriptionGateMiddleware()
    dispatcher.message.outer_middleware(sub_gate)
    dispatcher.callback_query.outer_middleware(sub_gate)

    dispatcher.include_routers(
        common.router,
        admin.router,
        user.router,
        catalog.router,
        reviews.router,
        common.fallback_router,
    )

    @dispatcher.errors()
    async def on_error(event: ErrorEvent) -> bool:
        log.exception("Ошибка при обработке апдейта: %s", event.exception)
        return True

    await payments.startup(bot)
    await subscriptions.startup(bot)

    try:
        await _set_commands(bot)
        await bot.delete_webhook(drop_pending_updates=False)
        log.info(
            "Бот запущен. Оплата: %s. Админов: %s",
            "ЮKassa (live)" if config.live_payments else "тестовая (mock)",
            len(config.admin_ids),
        )
        await dispatcher.start_polling(
            bot, allowed_updates=dispatcher.resolve_used_update_types()
        )
    finally:
        await subscriptions.shutdown()
        await payments.shutdown()
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass

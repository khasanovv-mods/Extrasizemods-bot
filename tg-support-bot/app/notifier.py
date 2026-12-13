"""Уведомления администраторов и пользователей."""

from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import InlineKeyboardMarkup, User

from app.config import config
from app.db import db
from app.emoji import e
from app.keyboards import STYLE_PRIMARY, STYLE_SUCCESS, ibtn, inline
from app.sender import send
from app.services.subscriptions import subscriptions
from app.utils import (
    escape,
    fmt_date,
    fmt_dt,
    fmt_money,
    now_iso,
    truncate,
    user_mention,
    username_of,
)

log = logging.getLogger(__name__)


async def notify_admins(
    bot: Bot,
    text: str,
    keyboard: InlineKeyboardMarkup | None = None,
    exclude: set[int] | None = None,
) -> int:
    exclude = exclude or set()
    sent = 0
    for admin_id in config.admin_ids:
        if admin_id in exclude:
            continue
        message = await send(bot, admin_id, text, reply_markup=keyboard)
        if message:
            sent += 1
    return sent


async def new_question(bot: Bot, question_id: int, user: User, text: str) -> None:
    body = (
        f"{e('question')} <b>Новый вопрос #{question_id}</b>\n\n"
        f"{e('briefcase')} От: {user_mention(user.id, user.full_name)} "
        f"({username_of(user.username)})\n"
        f"{e('key')} ID: <code>{user.id}</code>\n"
        f"{e('clock')} {fmt_dt(now_iso())}\n\n"
        f"{e('write')} <b>Вопрос:</b>\n{escape(text)}"
    )
    keyboard = inline(
        [ibtn("Ответить", icon="write", style=STYLE_PRIMARY,
              callback_data=f"qa:{question_id}")],
        [ibtn("Открыть чат", icon="plane", url=f"tg://user?id={user.id}")],
    )
    await notify_admins(bot, body, keyboard)


async def question_answered(bot: Bot, question_id: int, admin: User, answer: str) -> None:
    admin_name = username_of(admin.username) if admin.username else escape(admin.full_name)
    body = (
        f"{e('check')} <b>Администратор {admin_name} ответил на вопрос #{question_id}</b>\n\n"
        f"{e('write')} Ответ:\n{escape(truncate(answer, 800))}"
    )
    await notify_admins(bot, body, exclude={admin.id})


async def user_answered_question(bot: Bot, user_id: int, question_id: int, admin: User, answer: str) -> bool:
    admin_name = username_of(admin.username) if admin.username else escape(admin.full_name)
    body = (
        f"{e('bell')} <b>Ответ на ваш вопрос #{question_id}</b>\n\n"
        f"{escape(answer)}\n\n"
        f"— администратор {admin_name}"
    )
    message = await send(bot, user_id, body)
    return message is not None


async def _send_custom_delivery(
    bot: Bot, user_id: int, product: dict
) -> tuple[bool, str | None]:
    """Отправляет покупателю заданный админом контент автовыдачи."""
    dtype = product.get("delivery_type")
    file_id = product.get("delivery_file_id")
    raw_text = (product.get("delivery_text") or "").strip()
    caption = escape(raw_text) if raw_text else None

    try:
        if dtype == "text":
            if not raw_text:
                return False, "Не задан текст для автовыдачи"
            msg = await send(bot, user_id, escape(raw_text))
            return (msg is not None), (None if msg is not None else "Пользователь заблокировал бота")
        if dtype == "document" and file_id:
            await bot.send_document(user_id, document=file_id, caption=caption)
            return True, None
        if dtype == "photo" and file_id:
            await bot.send_photo(user_id, photo=file_id, caption=caption)
            return True, None
        if dtype == "video" and file_id:
            await bot.send_video(user_id, video=file_id, caption=caption)
            return True, None
        if dtype == "audio" and file_id:
            await bot.send_audio(user_id, audio=file_id, caption=caption)
            return True, None
        if dtype == "voice" and file_id:
            await bot.send_voice(user_id, voice=file_id, caption=caption)
            return True, None
        if dtype == "animation" and file_id:
            await bot.send_animation(user_id, animation=file_id, caption=caption)
            return True, None
        return False, f"Неизвестный формат автовыдачи: {dtype}"
    except TelegramAPIError as exc:
        log.warning("Не удалось отправить автовыдачу пользователю %s: %s", user_id, exc)
        return False, str(exc)


async def product_paid(bot: Bot, payment: dict) -> None:
    user = await db.get_user(payment["user_id"])
    name = (user or {}).get("first_name") or "Пользователь"
    username = (user or {}).get("username")
    title = payment.get("order_title") or "Заказ"
    note = (payment.get("note") or "").strip()

    product = (
        await db.get_product(int(payment["product_id"]))
        if payment.get("product_id")
        else None
    )
    is_auto = bool(product and product.get("auto_delivery"))
    delivery_type = (product or {}).get("delivery_type")

    if is_auto and product and delivery_type in (None, "private_channel"):
        ok, invite_link, expires_at, err = await subscriptions.grant_private_access(
            bot, payment, product
        )
        if ok and invite_link:
            await db.mark_payment_completed(int(payment["id"]))
            period_line = (
                f"{e('clock')} Доступ активен до: <b>{fmt_date(expires_at)}</b>"
                if expires_at
                else f"{e('clock')} Срок доступа: <b>бессрочно</b>"
            )
            user_text = (
                f"{e('check')} <b>Оплата получена! Доступ выдан автоматически.</b>\n\n"
                f"{e('folder')} {escape(title)}\n"
                f"{e('coin')} Сумма: <b>{fmt_money(payment['amount'])}</b>\n"
                f"{period_line}\n\n"
                f"{e('lock')} Нажмите кнопку ниже, чтобы войти в приватный канал.\n"
                f"<i>Ссылка персональная и одноразовая (только для 1 входа).</i>"
            )
            user_kb = inline(
                [
                    ibtn(
                        "Войти в PRIVATE BLOCK",
                        icon="lock",
                        style=STYLE_SUCCESS,
                        url=invite_link,
                    )
                ],
                [
                    ibtn(
                        "Оставить отзыв",
                        icon="star",
                        style=STYLE_PRIMARY,
                        callback_data=f"rev_start:{payment['id']}",
                    )
                ],
            )
            await send(bot, payment["user_id"], user_text, reply_markup=user_kb)

            admin_text = (
                f"{e('boom')} <b>Новая оплата (автовыдача)!</b>\n\n"
                f"{e('briefcase')} Покупатель: {user_mention(payment['user_id'], name)} "
                f"({username_of(username)})\n"
                f"{e('key')} ID: <code>{payment['user_id']}</code>\n"
                f"{e('folder')} Товар: <b>{escape(title)}</b>\n"
                f"{e('coin')} Сумма: <b>{fmt_money(payment['amount'])}</b>\n"
                f"{e('clock')} {fmt_dt(payment.get('paid_at') or now_iso())}\n\n"
                f"{e('check')} Персональная ссылка в PRIVATE BLOCK отправлена покупателю."
            )
            admin_kb = inline(
                [
                    ibtn(
                        "Связаться с покупателем",
                        icon="phone",
                        style=STYLE_PRIMARY,
                        callback_data=f"admw:{payment['user_id']}",
                    )
                ],
                [ibtn("Открыть чат", icon="plane", url=f"tg://user?id={payment['user_id']}")],
            )
            await notify_admins(bot, admin_text, admin_kb)
            return

        # Автовыдача не удалась (например, не указан PRIVATE_CHANNEL_ID или нет прав админа).
        user_text = (
            f"{e('check')} <b>Оплата получена!</b>\n\n"
            f"{e('folder')} {escape(title)}\n"
            f"{e('coin')} Сумма: <b>{fmt_money(payment['amount'])}</b>\n\n"
            f"{e('sleep')} Администратор выдаст вам доступ в приватный канал в ближайшее время."
        )
        await send(bot, payment["user_id"], user_text)

        admin_text = (
            f"{e('exclaim')} <b>Новая оплата — автовыдача не сработала!</b>\n\n"
            f"{e('briefcase')} Покупатель: {user_mention(payment['user_id'], name)} "
            f"({username_of(username)})\n"
            f"{e('key')} ID: <code>{payment['user_id']}</code>\n"
            f"{e('folder')} Товар: <b>{escape(title)}</b>\n"
            f"{e('coin')} Сумма: <b>{fmt_money(payment['amount'])}</b>\n"
            f"{e('clock')} {fmt_dt(payment.get('paid_at') or now_iso())}\n\n"
            f"{e('forbidden')} Причина: <code>{escape(err or 'неизвестная ошибка')}</code>\n"
            f"Выдайте доступ вручную и нажмите «Заказ выполнен»."
        )
        admin_kb = inline(
            [
                ibtn(
                    "Заказ выполнен",
                    icon="check",
                    style=STYLE_SUCCESS,
                    callback_data=f"ord_done:{payment['id']}",
                )
            ],
            [
                ibtn(
                    "Связаться с покупателем",
                    icon="phone",
                    style=STYLE_PRIMARY,
                    callback_data=f"admw:{payment['user_id']}",
                )
            ],
            [ibtn("Открыть чат", icon="plane", url=f"tg://user?id={payment['user_id']}")],
        )
        await notify_admins(bot, admin_text, admin_kb)
        return

    if is_auto and product:
        ok, err = await _send_custom_delivery(bot, int(payment["user_id"]), product)
        if ok:
            await db.mark_payment_completed(int(payment["id"]))
            user_text = (
                f"{e('check')} <b>Оплата получена! Товар выдан автоматически.</b>\n\n"
                f"{e('folder')} {escape(title)}\n"
                f"{e('coin')} Сумма: <b>{fmt_money(payment['amount'])}</b>\n\n"
                f"{e('star')} Будем рады вашему отзыву — нажмите кнопку ниже."
            )
            user_kb = inline(
                [
                    ibtn(
                        "Оставить отзыв",
                        icon="star",
                        style=STYLE_PRIMARY,
                        callback_data=f"rev_start:{payment['id']}",
                    )
                ]
            )
            await send(bot, payment["user_id"], user_text, reply_markup=user_kb)

            admin_text = (
                f"{e('boom')} <b>Новая оплата (автовыдача)!</b>\n\n"
                f"{e('briefcase')} Покупатель: {user_mention(payment['user_id'], name)} "
                f"({username_of(username)})\n"
                f"{e('key')} ID: <code>{payment['user_id']}</code>\n"
                f"{e('folder')} Товар: <b>{escape(title)}</b>\n"
                f"{e('coin')} Сумма: <b>{fmt_money(payment['amount'])}</b>\n"
                f"{e('clock')} {fmt_dt(payment.get('paid_at') or now_iso())}\n\n"
                f"{e('check')} Контент товара отправлен покупателю автоматически."
            )
            admin_kb = inline(
                [
                    ibtn(
                        "Связаться с покупателем",
                        icon="phone",
                        style=STYLE_PRIMARY,
                        callback_data=f"admw:{payment['user_id']}",
                    )
                ],
                [ibtn("Открыть чат", icon="plane", url=f"tg://user?id={payment['user_id']}")],
            )
            await notify_admins(bot, admin_text, admin_kb)
            return

        user_text = (
            f"{e('check')} <b>Оплата получена!</b>\n\n"
            f"{e('folder')} {escape(title)}\n"
            f"{e('coin')} Сумма: <b>{fmt_money(payment['amount'])}</b>\n\n"
            f"{e('sleep')} Администратор выдаст вам товар в ближайшее время."
        )
        await send(bot, payment["user_id"], user_text)

        admin_text = (
            f"{e('exclaim')} <b>Новая оплата — автовыдача не сработала!</b>\n\n"
            f"{e('briefcase')} Покупатель: {user_mention(payment['user_id'], name)} "
            f"({username_of(username)})\n"
            f"{e('key')} ID: <code>{payment['user_id']}</code>\n"
            f"{e('folder')} Товар: <b>{escape(title)}</b>\n"
            f"{e('coin')} Сумма: <b>{fmt_money(payment['amount'])}</b>\n"
            f"{e('clock')} {fmt_dt(payment.get('paid_at') or now_iso())}\n\n"
            f"{e('forbidden')} Причина: <code>{escape(err or 'неизвестная ошибка')}</code>\n"
            f"Выдайте товар вручную и нажмите «Заказ выполнен»."
        )
        admin_kb = inline(
            [
                ibtn(
                    "Заказ выполнен",
                    icon="check",
                    style=STYLE_SUCCESS,
                    callback_data=f"ord_done:{payment['id']}",
                )
            ],
            [
                ibtn(
                    "Связаться с покупателем",
                    icon="phone",
                    style=STYLE_PRIMARY,
                    callback_data=f"admw:{payment['user_id']}",
                )
            ],
            [ibtn("Открыть чат", icon="plane", url=f"tg://user?id={payment['user_id']}")],
        )
        await notify_admins(bot, admin_text, admin_kb)
        return

    user_text = (
        f"{e('check')} <b>Оплата получена!</b>\n\n"
        f"{e('folder')} {escape(title)}\n"
        f"{e('coin')} Сумма: <b>{fmt_money(payment['amount'])}</b>"
    )
    if note:
        user_text += f"\n{e('write')} Пожелания переданы администрации."
    user_text += (
        f"\n\n{e('sleep')} Ожидайте сообщение от администрации — "
        f"мы свяжемся с вами в ближайшее время."
    )
    await send(bot, payment["user_id"], user_text)

    admin_text = (
        f"{e('boom')} <b>Новая оплата!</b>\n\n"
        f"{e('briefcase')} Покупатель: {user_mention(payment['user_id'], name)} "
        f"({username_of(username)})\n"
        f"{e('key')} ID: <code>{payment['user_id']}</code>\n"
        f"{e('folder')} Товар: <b>{escape(title)}</b>\n"
        f"{e('coin')} Сумма: <b>{fmt_money(payment['amount'])}</b>\n"
        f"{e('clock')} {fmt_dt(payment.get('paid_at') or now_iso())}"
    )
    if note:
        admin_text += (
            f"\n\n{e('write')} <b>Пожелания к заказу:</b>\n{escape(truncate(note, 1200))}"
        )
    keyboard = inline(
        [
            ibtn(
                "Заказ выполнен",
                icon="check",
                style=STYLE_SUCCESS,
                callback_data=f"ord_done:{payment['id']}",
            )
        ],
        [
            ibtn(
                "Связаться с покупателем",
                icon="phone",
                style=STYLE_PRIMARY,
                callback_data=f"admw:{payment['user_id']}",
            )
        ],
        [ibtn("Открыть чат", icon="plane", url=f"tg://user?id={payment['user_id']}")],
    )
    await notify_admins(bot, admin_text, keyboard)


async def order_completed(bot: Bot, payment: dict) -> bool:
    title = payment.get("order_title") or f"Заказ #{payment['id']}"
    text = (
        f"{e('fireworks')} <b>Ваш заказ #{payment['id']} выполнен!</b>\n\n"
        f"{e('folder')} Товар: <b>{escape(title)}</b>\n\n"
        f"{e('star')} Будем благодарны за ваш отзыв — нажмите кнопку ниже, "
        f"чтобы оценить заказ и написать пару слов."
    )
    keyboard = inline(
        [
            ibtn(
                "Оставить отзыв",
                icon="star",
                style=STYLE_SUCCESS,
                callback_data=f"rev_start:{payment['id']}",
            )
        ]
    )
    message = await send(bot, payment["user_id"], text, reply_markup=keyboard)
    return message is not None


async def publish_review(
    bot: Bot,
    *,
    user: User,
    product_title: str,
    rating: int,
    text: str,
) -> bool:
    channel = config.reviews_channel
    if not channel:
        return False

    stars = "⭐" * max(1, min(5, int(rating)))
    author = escape(user.full_name or "Покупатель")
    if user.username:
        author += f" (@{escape(user.username)})"

    body = (
        f"{e('star')} <b>Новый отзыв</b>\n\n"
        f"Оценка: {stars} (<b>{rating}/5</b>)\n"
        f"{e('folder')} Товар: <b>{escape(product_title)}</b>\n"
        f"{e('briefcase')} Покупатель: {author}\n"
        f"{e('clock')} {fmt_dt(now_iso())}\n\n"
        f"{e('write')} <b>Отзыв:</b>\n"
        f"<blockquote>{escape(text)}</blockquote>"
    )
    message = await send(bot, channel, body)
    return message is not None

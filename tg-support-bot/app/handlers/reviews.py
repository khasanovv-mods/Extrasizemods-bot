from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message

from app import notifier
from app.config import config
from app.db import db
from app.emoji import e
from app.keyboards import (
    BTN_REVIEWS,
    STYLE_PRIMARY,
    STYLE_SUCCESS,
    cancel_reply_kb,
    ibtn,
    inline,
    main_menu,
    review_stars_kb,
)
from app.sender import edit, send
from app.states import ReviewSG
from app.utils import escape, truncate

log = logging.getLogger(__name__)

router = Router(name="reviews")


@router.message(F.text == BTN_REVIEWS)
async def reviews_menu(message: Message, state: FSMContext) -> None:
    await state.clear()
    await db.upsert_user(
        message.from_user.id, message.from_user.username, message.from_user.first_name
    )
    pending = await db.list_user_reviewable_payments(message.from_user.id)

    lines = [
        f"{e('star')} <b>Отзывы клиентов</b>",
        "",
        "Все отзывы публикуются в нашем Telegram-канале.",
    ]
    rows: list[list[InlineKeyboardButton]] = []
    if config.reviews_channel_url:
        rows.append(
            [
                ibtn(
                    "Открыть канал с отзывами",
                    icon="plane",
                    style=STYLE_PRIMARY,
                    url=config.reviews_channel_url,
                )
            ]
        )

    if pending:
        lines.append("")
        lines.append(
            f"{e('write')} У вас есть выполненные заказы без отзыва — "
            f"выберите заказ ниже, чтобы оставить отзыв:"
        )
        for payment in pending:
            title = payment.get("order_title") or f"Заказ #{payment['id']}"
            rows.append(
                [
                    ibtn(
                        f"Оставить отзыв: {truncate(title, 28)}",
                        icon="star",
                        style=STYLE_SUCCESS,
                        callback_data=f"rev_start:{payment['id']}",
                    )
                ]
            )
    else:
        lines.append("")
        lines.append(
            "После успешного выполнения заказа здесь и в уведомлении "
            "появится кнопка, чтобы оставить отзыв."
        )

    await send(
        message.bot,
        message.chat.id,
        "\n".join(lines),
        reply_markup=inline(*rows) if rows else None,
    )


@router.callback_query(F.data.startswith("rev_start:"))
async def review_start(callback: CallbackQuery, state: FSMContext) -> None:
    try:
        payment_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer("Заказ не найден", show_alert=True)
        return

    payment = await db.get_payment(payment_id)
    if (
        not payment
        or payment["user_id"] != callback.from_user.id
        or payment["status"] != "succeeded"
        or not payment.get("completed_at")
    ):
        await callback.answer("Нельзя оставить отзыв по этому заказу.", show_alert=True)
        return

    if await db.get_review_by_payment(payment_id):
        await callback.answer("Вы уже оставили отзыв на этот заказ.", show_alert=True)
        return

    await state.clear()
    title = payment.get("order_title") or f"Заказ #{payment_id}"
    await send(
        callback.bot,
        callback.message.chat.id,
        f"{e('star')} <b>Отзыв о заказе #{payment_id}</b>\n\n"
        f"{e('folder')} Товар: <b>{escape(title)}</b>\n\n"
        f"Шаг 1/2. Выберите оценку от 1 до 5 звёзд:",
        reply_markup=review_stars_kb(payment_id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("rev_rate:"))
async def review_rate(callback: CallbackQuery, state: FSMContext) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 3:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return
    try:
        payment_id = int(parts[1])
        rating = int(parts[2])
    except ValueError:
        await callback.answer("Некорректная кнопка", show_alert=True)
        return

    if not 1 <= rating <= 5:
        await callback.answer("Выберите оценку от 1 до 5", show_alert=True)
        return

    payment = await db.get_payment(payment_id)
    if (
        not payment
        or payment["user_id"] != callback.from_user.id
        or payment["status"] != "succeeded"
        or not payment.get("completed_at")
    ):
        await callback.answer("Заказ недоступен для отзыва.", show_alert=True)
        return

    if await db.get_review_by_payment(payment_id):
        await callback.answer("Вы уже оставили отзыв на этот заказ.", show_alert=True)
        return

    await state.set_state(ReviewSG.text)
    await state.update_data(review_payment_id=payment_id, review_rating=rating)

    stars = "⭐" * rating
    title = payment.get("order_title") or f"Заказ #{payment_id}"
    await edit(
        callback.message,
        f"{e('star')} <b>Отзыв о заказе #{payment_id}</b>\n"
        f"{e('folder')} {escape(title)}\n"
        f"Оценка: {stars} ({rating}/5)",
        reply_markup=None,
    )
    await send(
        callback.bot,
        callback.message.chat.id,
        f"{e('write')} <b>Шаг 2/2. Напишите текст отзыва</b>\n\n"
        f"Поделитесь впечатлениями о заказе (от 5 до 1500 символов).\n"
        f"После отправки отзыв будет опубликован в канале отзывов.",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(ReviewSG.text, F.text)
async def review_text_received(message: Message, state: FSMContext) -> None:
    text = (message.text or "").strip()
    if len(text) < 5:
        await send(
            message.bot,
            message.chat.id,
            f"{e('exclaim')} Отзыв слишком короткий (минимум 5 символов). Напишите чуть подробнее.",
            reply_markup=cancel_reply_kb(),
        )
        return
    if len(text) > 1500:
        await send(
            message.bot,
            message.chat.id,
            f"{e('exclaim')} Отзыв слишком длинный (максимум 1500 символов). Сократите и отправьте снова.",
            reply_markup=cancel_reply_kb(),
        )
        return

    data = await state.get_data()
    payment_id = int(data.get("review_payment_id") or 0)
    rating = int(data.get("review_rating") or 5)
    await state.clear()

    payment = await db.get_payment(payment_id)
    if (
        not payment
        or payment["user_id"] != message.from_user.id
        or await db.get_review_by_payment(payment_id)
    ):
        await send(
            message.bot,
            message.chat.id,
            f"{e('forbidden')} Не удалось сохранить отзыв: заказ не найден или отзыв уже оставлен.",
            reply_markup=main_menu(config.is_admin(message.from_user.id)),
        )
        return

    product_title = payment.get("order_title") or f"Заказ #{payment_id}"
    await db.create_review(
        payment_id=payment_id,
        user_id=message.from_user.id,
        product_title=product_title,
        rating=rating,
        text=text,
    )

    published = await notifier.publish_review(
        message.bot,
        user=message.from_user,
        product_title=product_title,
        rating=rating,
        text=text,
    )

    kb = (
        inline(
            [
                ibtn(
                    "Перейти в канал отзывов",
                    icon="plane",
                    style=STYLE_PRIMARY,
                    url=config.reviews_channel_url,
                )
            ]
        )
        if config.reviews_channel_url
        else None
    )

    if published:
        confirm = (
            f"{e('fireworks')} <b>Спасибо за отзыв!</b>\n\n"
            f"Ваш отзыв опубликован в нашем канале отзывов."
        )
    else:
        confirm = (
            f"{e('check')} <b>Спасибо за отзыв!</b>\n\n"
            f"Ваш отзыв сохранён и передан администрации."
        )
        await notifier.notify_admins(
            message.bot,
            f"{e('exclaim')} Не удалось опубликовать отзыв в канал "
            f"(<code>{escape(str(config.reviews_channel))}</code>). "
            f"Проверьте, что бот добавлен администратором с правом публикации сообщений.\n\n"
            f"Товар: <b>{escape(product_title)}</b>\n"
            f"Оценка: {'⭐' * rating} ({rating}/5)\n"
            f"Текст: {escape(truncate(text, 800))}",
        )

    await send(
        message.bot,
        message.chat.id,
        confirm,
        reply_markup=main_menu(config.is_admin(message.from_user.id)),
    )
    if kb:
        await send(
            message.bot,
            message.chat.id,
            f"{e('star')} Посмотреть все отзывы можно в канале:",
            reply_markup=kb,
        )

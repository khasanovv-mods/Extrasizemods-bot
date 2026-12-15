from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    PreCheckoutQuery,
)

from app import notifier
from app.config import config
from app.db import db
from app.emoji import e
from app.keyboards import (
    BTN_CATALOG,
    BTN_CATALOG_OLD,
    STYLE_DANGER,
    STYLE_PRIMARY,
    STYLE_SUCCESS,
    cancel_reply_kb,
    ibtn,
    inline,
    main_menu,
)
from app.sender import edit, send
from app.services.payments import payments
from app.states import OrderNote
from app.utils import (
    apply_discount,
    escape,
    fmt_dt,
    fmt_money,
    now_iso,
    truncate,
    user_mention,
    username_of,
)

router = Router(name="catalog")

NOTE_PROMPT = (
    f"{e('write')} <b>Опишите вашу визуальную сборку (SA-MP / CRMP)</b>\n\n"
    f"Укажите подробное ТЗ: клиент (SA-MP или CRMP), стиль и тематику, "
    f"нужные элементы (скины, текстуры карты, транспорт, HUD/интерфейс, графика, звуки), "
    f"формат (полная или самофикс), требования к производительности ПК и примеры.\n\n"
    f"Чем подробнее опишете — тем точнее получится результат. "
    f"Пожелания уйдут администрации вместе с заказом.\n\n"
    f"Минимум 20 символов, максимум 1500."
)


async def _catalog_view() -> tuple[str, InlineKeyboardMarkup]:
    products = await db.list_active_products()
    if not products:
        return (
            f"{e('cart')} <b>Каталог</b>\n\n"
            f"Пока товаров нет. Загляните немного позже {e('clock')}",
            inline([ibtn("⬅️ В меню", callback_data="menu")]),
        )

    lines = [
        f"{e('cart')} <b>Каталог цифровых услуг и модов (SA-MP / CRMP)</b>",
        "",
        "Индивидуальный ретекстур, 3D-моделирование скинов и объектов маппинга, "
        "визуальные сборки и доступ в закрытый канал с готовыми авторскими модами.",
        "",
        "Выберите позицию, чтобы посмотреть состав услуги, формат выдачи и оплатить:",
        "",
    ]
    rows: list[list[InlineKeyboardButton]] = []
    for product in products:
        lines.append(
            f"{e('gem')} <b>{escape(product['title'])}</b> — {fmt_money(product['price'])}"
        )
        rows.append(
            [
                ibtn(
                    f"{product['title']} · {fmt_money(product['price'])}",
                    icon="gem",
                    callback_data=f"prod:{product['id']}",
                )
            ]
        )
    rows.append([ibtn("⬅️ В меню", callback_data="menu")])
    return "\n".join(lines), inline(*rows)


async def _checkout_view(
    user_id: int, product: dict, note: str | None
) -> tuple[str, InlineKeyboardMarkup]:
    user = await db.get_user(user_id) or await db.upsert_user(user_id, None, None)
    discount = int(user.get("discount_percent") or 0)
    amount = apply_discount(int(product["price"]), discount)
    stars = payments.rub_kopecks_to_stars(amount)

    lines = [
        f"{e('laptop')} <b>Оформление заказа</b>",
        "",
        f"{e('folder')} Товар: <b>{escape(product['title'])}</b>",
        f"{e('coin')} К оплате: <b>{fmt_money(amount)}</b> (или <b>{stars} ⭐</b>)",
    ]
    if discount:
        saved = int(product["price"]) - amount
        lines.append(f"{e('fire')} Скидка {discount}%: <b>−{fmt_money(saved)}</b>")
    lines.append(f"{e('gem')} Баланс: <b>{fmt_money(user.get('balance'))}</b>")

    if note:
        lines.extend(
            [
                "",
                f"{e('write')} <b>Ваши пожелания:</b>",
                f"<i>{escape(truncate(note, 900))}</i>",
            ]
        )

    rows = [
        [
            ibtn(
                f"Оплатить картой · {fmt_money(amount)}",
                icon="coin",
                style=STYLE_SUCCESS,
                callback_data=f"paycard:{product['id']}",
            )
        ],
        [
            ibtn(
                f"Telegram Stars · {stars} ⭐",
                icon="star",
                style=STYLE_PRIMARY,
                callback_data=f"paystars:{product['id']}",
            )
        ],
        [
            ibtn(
                "Оплатить подарком (коллекционным)",
                icon="balloon",
                style=STYLE_PRIMARY,
                callback_data=f"paygift:{product['id']}",
            )
        ],
    ]
    if int(user.get("balance") or 0) >= amount:
        rows.append(
            [
                ibtn(
                    "Оплатить с баланса",
                    icon="coin",
                    style=STYLE_SUCCESS,
                    callback_data=f"paybal:{product['id']}",
                )
            ]
        )
    if product["requires_note"]:
        rows.append(
            [
                ibtn(
                    "Изменить пожелания",
                    icon="write",
                    style=STYLE_PRIMARY,
                    callback_data=f"note_edit:{product['id']}",
                )
            ]
        )
    rows.append(
        [ibtn("⬅️ Назад", callback_data=f"prod:{product['id']}")]
    )
    return "\n".join(lines), inline(*rows)


async def _ask_note(
    bot, chat_id: int, product_id: int, state: FSMContext
) -> None:
    await state.set_state(OrderNote.waiting)
    await state.update_data(order_product_id=product_id, order_note=None)
    await send(bot, chat_id, NOTE_PROMPT, reply_markup=cancel_reply_kb())


async def _customer_note(state: FSMContext) -> str | None:
    data = await state.get_data()
    note = (data.get("order_note") or "").strip()
    return note or None


@router.message(F.text.in_({BTN_CATALOG, BTN_CATALOG_OLD}))
async def catalog_message(message: Message, state: FSMContext) -> None:
    await state.clear()
    await db.upsert_user(
        message.from_user.id, message.from_user.username, message.from_user.first_name
    )
    text, keyboard = await _catalog_view()
    await send(message.bot, message.chat.id, text, reply_markup=keyboard)


@router.callback_query(F.data.in_({"catalog", "menu"}))
async def catalog_callback(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    if callback.data == "menu":
        await edit(
            callback.message,
            f"{e('top')} Откройте меню ниже и выберите нужный раздел.",
            reply_markup=None,
        )
    else:
        text, keyboard = await _catalog_view()
        await edit(callback.message, text, reply_markup=keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("prod:"))
async def product_card(callback: CallbackQuery) -> None:
    try:
        product_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer("Товар не найден", show_alert=True)
        return

    product = await db.get_product(product_id)
    if not product or not product["is_active"]:
        await callback.answer("Товар недоступен", show_alert=True)
        return

    description = escape(product["description"]).strip() or "Без описания"
    text = (
        f"{e('gem')} <b>{escape(product['title'])}</b>\n\n"
        f"<blockquote>{description}</blockquote>\n\n"
        f"{e('coin')} Цена: <b>{fmt_money(product['price'])}</b>"
    )
    if product.get("auto_delivery"):
        if product.get("delivery_type") in (None, "private_channel"):
            text += (
                f"\n\n{e('zap')} <i>Автовыдача: персональная ссылка в приватный канал "
                f"придёт сразу после оплаты.</i>"
            )
        else:
            text += (
                f"\n\n{e('zap')} <i>Автовыдача: товар придёт автоматически сразу после оплаты.</i>"
            )
    if product["requires_note"]:
        text += (
            f"\n\n{e('write')} <i>Для этого товара нужно подробно описать "
            f"пожелания перед оплатой.</i>"
        )

    keyboard = inline(
        [ibtn("Купить", icon="cart", style=STYLE_SUCCESS,
              callback_data=f"buy:{product['id']}")],
        [ibtn("⬅️ В каталог", callback_data="catalog")],
    )
    await edit(callback.message, text, reply_markup=keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("buy:"))
async def checkout(callback: CallbackQuery, state: FSMContext) -> None:
    try:
        product_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer("Товар не найден", show_alert=True)
        return

    product = await db.get_product(product_id)
    user = await db.get_user(callback.from_user.id)
    if not product or not product["is_active"] or not user:
        await callback.answer("Товар недоступен", show_alert=True)
        return

    if product["requires_note"]:
        await _ask_note(
            callback.bot, callback.message.chat.id, product["id"], state
        )
        await callback.answer()
        return

    text, keyboard = await _checkout_view(callback.from_user.id, product, None)
    await edit(callback.message, text, reply_markup=keyboard)
    await callback.answer()


@router.message(OrderNote.waiting, F.text)
async def order_note_received(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    product = await db.get_product(int(data.get("order_product_id") or 0))
    if not product or not product["is_active"]:
        await state.clear()
        await send(
            message.bot,
            message.chat.id,
            f"{e('forbidden')} Товар больше недоступен. Выберите другой в каталоге.",
            reply_markup=main_menu(config.is_admin(message.from_user.id)),
        )
        return

    note = (message.text or "").strip()
    if len(note) < 20:
        await send(
            message.bot,
            message.chat.id,
            f"{e('exclaim')} Опишите подробнее — минимум 20 символов. "
            f"Чем больше деталей, тем лучше.",
            reply_markup=cancel_reply_kb(),
        )
        return
    if len(note) > 1500:
        await send(
            message.bot,
            message.chat.id,
            f"{e('exclaim')} Слишком длинное описание (максимум 1500 символов). "
            f"Сократите и отправьте снова.",
            reply_markup=cancel_reply_kb(),
        )
        return

    await state.update_data(order_note=note)
    await state.set_state(None)

    text, keyboard = await _checkout_view(message.from_user.id, product, note)
    await send(message.bot, message.chat.id, text, reply_markup=keyboard)


@router.callback_query(F.data.startswith("note_edit:"))
async def note_edit(callback: CallbackQuery, state: FSMContext) -> None:
    try:
        product_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer("Товар не найден", show_alert=True)
        return

    product = await db.get_product(product_id)
    if not product or not product["is_active"]:
        await callback.answer("Товар недоступен", show_alert=True)
        return

    await _ask_note(callback.bot, callback.message.chat.id, product["id"], state)
    await callback.answer()


@router.callback_query(F.data.startswith("paycard:"))
async def pay_by_card(callback: CallbackQuery, state: FSMContext) -> None:
    try:
        product_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer("Товар не найден", show_alert=True)
        return

    product = await db.get_product(product_id)
    user = await db.get_user(callback.from_user.id)
    if not product or not product["is_active"] or not user:
        await callback.answer("Товар недоступен", show_alert=True)
        return

    note = None
    if product["requires_note"]:
        note = await _customer_note(state)
        if not note:
            await callback.answer("Сначала опишите пожелания к сборке", show_alert=True)
            await _ask_note(
                callback.bot, callback.message.chat.id, product["id"], state
            )
            return

    await callback.answer("Создаю счёт…")
    await payments.create_product_payment(
        callback.bot, callback.message.chat.id, user, product, note=note
    )
    if note:
        await state.update_data(order_note=None)


@router.callback_query(F.data.startswith("paystars:"))
async def pay_by_stars(callback: CallbackQuery, state: FSMContext) -> None:
    try:
        product_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer("Товар не найден", show_alert=True)
        return

    product = await db.get_product(product_id)
    user = await db.get_user(callback.from_user.id)
    if not product or not product["is_active"] or not user:
        await callback.answer("Товар недоступен", show_alert=True)
        return

    note = None
    if product["requires_note"]:
        note = await _customer_note(state)
        if not note:
            await callback.answer("Сначала опишите пожелания к сборке", show_alert=True)
            await _ask_note(
                callback.bot, callback.message.chat.id, product["id"], state
            )
            return

    await callback.answer("Создаю счёт в Stars…")
    await payments.create_stars_payment(
        callback.bot, callback.message.chat.id, user, product, note=note
    )
    if note:
        await state.update_data(order_note=None)


@router.callback_query(F.data.startswith("paygift:"))
async def pay_by_gift(callback: CallbackQuery, state: FSMContext) -> None:
    try:
        product_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer("Товар не найден", show_alert=True)
        return

    product = await db.get_product(product_id)
    user = await db.get_user(callback.from_user.id)
    if not product or not product["is_active"] or not user:
        await callback.answer("Товар недоступен", show_alert=True)
        return

    note = None
    if product["requires_note"]:
        note = await _customer_note(state)
        if not note:
            await callback.answer("Сначала опишите пожелания к сборке", show_alert=True)
            await _ask_note(
                callback.bot, callback.message.chat.id, product["id"], state
            )
            return

    await callback.answer("Создаю заявку на оплату подарком…")
    await payments.create_gift_payment(
        callback.bot, callback.message.chat.id, user, product, note=note
    )
    if note:
        await state.update_data(order_note=None)


@router.callback_query(F.data.startswith("gift_sent:"))
async def gift_payment_sent(callback: CallbackQuery) -> None:
    try:
        payment_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer("Счёт не найден", show_alert=True)
        return

    payment = await db.get_payment(payment_id)
    if (
        not payment
        or payment["user_id"] != callback.from_user.id
        or payment["provider"] != "gift"
    ):
        await callback.answer("Счёт не найден", show_alert=True)
        return
    if payment["status"] != "pending":
        await callback.answer("Этот счёт уже обработан.", show_alert=True)
        return

    user = await db.get_user(payment["user_id"])
    name = (user or {}).get("first_name") or callback.from_user.full_name or "Покупатель"
    username = (user or {}).get("username") or callback.from_user.username
    title = payment.get("order_title") or f"Заказ #{payment_id}"
    stars = payments.rub_kopecks_to_stars(int(payment["amount"]))
    note = (payment.get("note") or "").strip()

    admin_text = (
        f"{e('balloon')} <b>Заявка на оплату коллекционным подарком #{payment_id}</b>\n\n"
        f"{e('briefcase')} Покупатель: {user_mention(payment['user_id'], name)} "
        f"({username_of(username)})\n"
        f"{e('key')} ID: <code>{payment['user_id']}</code>\n"
        f"{e('folder')} Товар: <b>{escape(title)}</b>\n"
        f"{e('coin')} Сумма: <b>{fmt_money(payment['amount'])}</b> (≈ <b>{stars} ⭐</b>)\n"
        f"{e('clock')} {fmt_dt(now_iso())}"
    )
    if note:
        admin_text += (
            f"\n\n{e('write')} <b>Пожелания к заказу:</b>\n{escape(truncate(note, 1000))}"
        )
    admin_text += (
        "\n\nПроверьте получение подарка и подтвердите или отклоните оплату:"
    )

    admin_kb = inline(
        [
            ibtn(
                "Подтвердить оплату подарком",
                icon="check",
                style=STYLE_SUCCESS,
                callback_data=f"gift_ok:{payment_id}",
            )
        ],
        [
            ibtn(
                "Отклонить",
                icon="forbidden",
                style=STYLE_DANGER,
                callback_data=f"gift_no:{payment_id}",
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
    await notifier.notify_admins(callback.bot, admin_text, admin_kb)

    await edit(
        callback.message,
        f"{e('clock')} <b>Заявка #{payment_id} отправлена администратору!</b>\n\n"
        f"{e('folder')} {escape(title)}\n"
        f"Как только подарок будет проверен, заказ подтвердится автоматически "
        f"(и сработает автовыдача, если она предусмотрена).",
        reply_markup=None,
    )
    await callback.answer("Заявка отправлена на проверку")


@router.pre_checkout_query()
async def stars_pre_checkout(query: PreCheckoutQuery) -> None:
    payload = query.invoice_payload or ""
    if not payload.startswith("pay:"):
        await query.answer(ok=False, error_message="Некорректный счёт.")
        return
    try:
        payment_id = int(payload.split(":", 1)[1])
    except ValueError:
        await query.answer(ok=False, error_message="Счёт не найден.")
        return

    payment = await db.get_payment(payment_id)
    if not payment or payment["status"] != "pending":
        await query.answer(ok=False, error_message="Счёт уже оплачен или отменён.")
        return
    await query.answer(ok=True)


@router.message(F.successful_payment)
async def stars_successful_payment(message: Message) -> None:
    sp = message.successful_payment
    if not sp:
        return
    payload = sp.invoice_payload or ""
    if not payload.startswith("pay:"):
        return
    try:
        payment_id = int(payload.split(":", 1)[1])
    except ValueError:
        return

    if sp.telegram_payment_charge_id:
        await db.set_payment_provider_id(payment_id, sp.telegram_payment_charge_id)
    await payments.confirm_payment(message.bot, payment_id)


@router.callback_query(F.data.startswith("paybal:"))
async def pay_by_balance(callback: CallbackQuery, state: FSMContext) -> None:
    try:
        product_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer("Товар не найден", show_alert=True)
        return

    product = await db.get_product(product_id)
    user = await db.get_user(callback.from_user.id)
    if not product or not product["is_active"] or not user:
        await callback.answer("Товар недоступен", show_alert=True)
        return

    note = None
    if product["requires_note"]:
        note = await _customer_note(state)
        if not note:
            await callback.answer("Сначала опишите пожелания к сборке", show_alert=True)
            await _ask_note(
                callback.bot, callback.message.chat.id, product["id"], state
            )
            return

    ok = await payments.pay_with_balance(
        callback.bot, callback.message.chat.id, user, product, note=note
    )
    if not ok:
        await callback.answer("Недостаточно средств на балансе", show_alert=True)
        return

    if note:
        await state.update_data(order_note=None)

    tail = (
        f"{e('zap')} Товар отправлен отдельным сообщением."
        if product.get("auto_delivery")
        else f"{e('sleep')} Ожидайте сообщение от администрации."
    )
    await edit(
        callback.message,
        f"{e('check')} <b>Оплачено с баланса!</b>\n\n"
        f"{e('folder')} {escape(product['title'])}\n\n"
        f"{tail}",
        reply_markup=None,
    )
    await callback.answer("Оплачено")


@router.callback_query(F.data.startswith("mockpay:"))
async def mock_pay(callback: CallbackQuery) -> None:
    try:
        payment_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer("Счёт не найден", show_alert=True)
        return

    payment = await db.get_payment(payment_id)
    if not payment or payment["user_id"] != callback.from_user.id:
        await callback.answer("Счёт не найден", show_alert=True)
        return
    if payment["provider"] != "mock":
        await callback.answer("Этот счёт нельзя оплатить тестовой кнопкой.", show_alert=True)
        return

    ok, payment = await payments.confirm_payment(callback.bot, payment_id)
    if not ok or not payment:
        await callback.answer("Счёт уже оплачен или отменён.", show_alert=True)
        return

    await edit(
        callback.message,
        f"{e('check')} <b>Счёт #{payment_id} оплачен</b>\n\n"
        f"{e('coin')} Сумма: <b>{fmt_money(payment['amount'])}</b>",
        reply_markup=None,
    )
    await callback.answer("Оплачено")


@router.callback_query(F.data.startswith("pcheck:"))
async def check_payment(callback: CallbackQuery) -> None:
    try:
        payment_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer("Счёт не найден", show_alert=True)
        return

    payment = await db.get_payment(payment_id)
    if not payment or (
        payment["user_id"] != callback.from_user.id
        and not config.is_admin(callback.from_user.id)
    ):
        await callback.answer("Счёт не найден", show_alert=True)
        return

    status, payment = await payments.verify_payment(callback.bot, payment_id)
    if status == "succeeded" and payment:
        await edit(
            callback.message,
            f"{e('check')} <b>Счёт #{payment_id} оплачен</b>\n\n"
            f"{e('coin')} Сумма: <b>{fmt_money(payment['amount'])}</b>",
            reply_markup=None,
        )
        await callback.answer("Оплата подтверждена")
    elif status == "canceled":
        await callback.answer("Платёж отменён", show_alert=True)
    else:
        await callback.answer(
            "Оплата пока не поступила. Если вы только что оплатили — подождите немного.",
            show_alert=True,
        )


@router.callback_query(F.data.startswith("pcancel:"))
async def cancel_payment(callback: CallbackQuery) -> None:
    try:
        payment_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer("Счёт не найден", show_alert=True)
        return

    payment = await db.get_payment(payment_id)
    if not payment or (
        payment["user_id"] != callback.from_user.id
        and not config.is_admin(callback.from_user.id)
    ):
        await callback.answer("Счёт не найден", show_alert=True)
        return

    ok, payment = await payments.cancel_payment(callback.bot, payment_id)
    if not ok:
        await callback.answer("Счёт уже оплачен или отменён.", show_alert=True)
        return

    cancel_text = (
        f"{e('forbidden')} <b>Счёт #{payment_id} отменён</b>\n\n"
        f"Вы можете вернуться в каталог и оформить заказ заново."
    )
    cancel_kb = inline(
        [
            ibtn("В каталог", icon="cart", style=STYLE_PRIMARY, callback_data="catalog"),
            ibtn("⬅️ В меню", callback_data="menu"),
        ]
    )
    if payment and payment.get("provider") == "stars":
        try:
            await callback.message.delete()
        except Exception:
            pass
        await send(callback.bot, callback.message.chat.id, cancel_text, reply_markup=cancel_kb)
    else:
        await edit(callback.message, cancel_text, reply_markup=cancel_kb)
    await callback.answer("Счёт отменён")

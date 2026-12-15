from __future__ import annotations

import asyncio
import logging
import re

from aiogram import F, Router
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    ReplyKeyboardMarkup,
)

from app import notifier
from app.config import config
from app.db import db
from app.emoji import e
from app.keyboards import (
    BTN_ADMIN,
    BTN_ADMIN_OLD,
    BTN_ADMIN_PROMO,
    BTN_ADMIN_PROMO_OLD,
    STYLE_DANGER,
    STYLE_PRIMARY,
    STYLE_SUCCESS,
    admin_panel_kb,
    cancel_reply_kb,
    ibtn,
    inline,
    main_menu,
)
from app.sender import edit, send
from app.services.payments import payments
from app.states import AdminReply, BroadcastSG, ProductCreate, PromoCreate
from app.utils import (
    escape,
    fmt_date,
    fmt_dt,
    fmt_money,
    parse_expiry,
    parse_money,
    promo_expired,
    truncate,
    username_of,
)

log = logging.getLogger(__name__)

router = Router(name="admin")

CODE_RE = re.compile(r"^[A-Z0-9_-]{3,32}$")
MAX_BALANCE_PROMO = 1_000_000 * 100  # 1 000 000 ₽ в копейках
MAX_PRICE = 1_000_000 * 100
MAX_ACTIVATIONS = 100_000

PROMO_START_TEXT = (
    f"{e('key')} <b>Создание промокода</b>\n\n"
    f"Шаг 1/5. Введите код промокода: латиница, цифры, «_» и «-», "
    f"от 3 до 32 символов.\n"
    f"Например: <code>WELCOME10</code>"
)


async def _guard(callback: CallbackQuery) -> bool:
    if config.is_admin(callback.from_user.id):
        return True
    await callback.answer("Недостаточно прав.", show_alert=True)
    return False


def _admin_menu() -> ReplyKeyboardMarkup:
    return main_menu(True)


# ── панель ─────────────────────────────────────────────────────


async def _panel_view() -> tuple[str, InlineKeyboardMarkup]:
    open_questions = await db.count_open_questions()
    products = await db.list_all_products()
    promos = await db.count_promos()
    text = (
        f"{e('brain')} <b>Админ-панель</b>\n\n"
        f"{e('question')} Открытых вопросов: <b>{open_questions}</b>\n"
        f"{e('cart')} Товаров в каталоге: <b>{len(products)}</b>\n"
        f"{e('key')} Промокодов: <b>{promos}</b>\n\n"
        f"Выберите действие:"
    )
    return text, admin_panel_kb()


@router.message(Command("admin"))
@router.message(F.text.in_({BTN_ADMIN, BTN_ADMIN_OLD}))
async def admin_panel(message: Message, state: FSMContext) -> None:
    if not config.is_admin(message.from_user.id):
        await send(message.bot, message.chat.id, f"{e('forbidden')} Недостаточно прав.")
        return
    await state.clear()
    text, keyboard = await _panel_view()
    await send(message.bot, message.chat.id, text, reply_markup=keyboard)


@router.callback_query(F.data == "admin:panel")
async def admin_panel_callback(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _guard(callback):
        return
    await state.clear()
    text, keyboard = await _panel_view()
    await edit(callback.message, text, reply_markup=keyboard)
    await callback.answer()


# ── статистика ─────────────────────────────────────────────────


@router.callback_query(F.data == "admin:stats")
async def admin_stats(callback: CallbackQuery) -> None:
    if not await _guard(callback):
        return
    users = await db.count_users()
    open_questions = await db.count_open_questions()
    paid_count = await db.count_paid_payments()
    paid_sum = await db.sum_paid()
    promos = await db.count_promos()
    reviews_count = await db.count_reviews()
    text = (
        f"{e('laptop')} <b>Статистика</b>\n\n"
        f"{e('briefcase')} Пользователей: <b>{users}</b>\n"
        f"{e('question')} Открытых вопросов: <b>{open_questions}</b>\n"
        f"{e('check')} Оплаченных заказов: <b>{paid_count}</b>\n"
        f"{e('coin')} Сумма оплат: <b>{fmt_money(paid_sum)}</b>\n"
        f"{e('star')} Отзывов: <b>{reviews_count}</b>\n"
        f"{e('key')} Промокодов создано: <b>{promos}</b>"
    )
    await edit(
        callback.message,
        text,
        reply_markup=inline(
            [ibtn("⬅️ Назад", callback_data="admin:panel")]
        ),
    )
    await callback.answer()


# ── товары ─────────────────────────────────────────────────────


DELIVERY_TYPE_LABELS = {
    "private_channel": "канал",
    "text": "текст/ссылка",
    "document": "файл",
    "photo": "фото",
    "video": "видео",
    "audio": "аудио",
    "voice": "голосовое",
    "animation": "GIF",
}


async def _products_view() -> tuple[str, InlineKeyboardMarkup]:
    products = await db.list_all_products()
    if not products:
        text = f"{e('cart')} <b>Товары</b>\n\nПока товаров нет."
        rows: list[list[InlineKeyboardButton]] = []
    else:
        lines = [f"{e('cart')} <b>Товары</b>", ""]
        rows = []
        for product in products:
            hidden = "" if product["is_active"] else " <i>(скрыт)</i>"
            note_mark = (
                f" · {e('write')} пожелания" if product.get("requires_note") else ""
            )
            if product.get("auto_delivery"):
                dtype_label = DELIVERY_TYPE_LABELS.get(
                    product.get("delivery_type") or "private_channel", "авто"
                )
                auto_mark = f" · {e('zap')} автовыдача ({dtype_label})"
            else:
                auto_mark = ""
            lines.append(
                f"{e('gem')} <b>{escape(product['title'])}</b> — "
                f"{fmt_money(product['price'])}{auto_mark}{note_mark}{hidden}"
            )
            if product["is_active"]:
                rows.append(
                    [
                        ibtn(
                            f"Удалить: {truncate(product['title'], 30)}",
                            icon="forbidden",
                            style=STYLE_DANGER,
                            callback_data=f"pdel:{product['id']}",
                        )
                    ]
                )
        text = "\n".join(lines)

    rows.append(
        [ibtn("Добавить товар", icon="sparkles", style=STYLE_SUCCESS, callback_data="pnew")]
    )
    rows.append([ibtn("⬅️ Назад", callback_data="admin:panel")])
    return text, inline(*rows)


@router.callback_query(F.data == "admin:products")
async def admin_products(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _guard(callback):
        return
    await state.clear()
    text, keyboard = await _products_view()
    await edit(callback.message, text, reply_markup=keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("pdel:"))
async def admin_product_delete(callback: CallbackQuery) -> None:
    if not await _guard(callback):
        return
    try:
        product_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer("Товар не найден", show_alert=True)
        return
    await db.deactivate_product(product_id)
    text, keyboard = await _products_view()
    await edit(callback.message, text, reply_markup=keyboard)
    await callback.answer("Товар скрыт из каталога")


@router.callback_query(F.data == "pnew")
async def admin_product_new(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _guard(callback):
        return
    await state.set_state(ProductCreate.title)
    await send(
        callback.bot,
        callback.message.chat.id,
        f"{e('cart')} <b>Новый товар</b>\n\n"
        f"Шаг 1/4. Введите название товара (до 64 символов).",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(ProductCreate.title, F.text)
async def product_title_step(message: Message, state: FSMContext) -> None:
    title = (message.text or "").strip()
    if not 2 <= len(title) <= 64:
        await send(
            message.bot,
            message.chat.id,
            f"{e('exclaim')} Название должно быть от 2 до 64 символов.",
            reply_markup=cancel_reply_kb(),
        )
        return
    await state.update_data(title=title)
    await state.set_state(ProductCreate.description)
    await send(
        message.bot,
        message.chat.id,
        f"{e('write')} Шаг 2/4. Отправьте описание товара (до 500 символов) "
        f"или «-», чтобы пропустить.",
        reply_markup=cancel_reply_kb(),
    )


@router.message(ProductCreate.description, F.text)
async def product_description_step(message: Message, state: FSMContext) -> None:
    description = (message.text or "").strip()
    if description == "-":
        description = ""
    if len(description) > 500:
        await send(
            message.bot,
            message.chat.id,
            f"{e('exclaim')} Описание слишком длинное (максимум 500 символов).",
            reply_markup=cancel_reply_kb(),
        )
        return
    await state.update_data(description=description)
    await state.set_state(ProductCreate.price)
    await send(
        message.bot,
        message.chat.id,
        f"{e('coin')} Шаг 3/4. Введите цену в рублях.\nНапример: <code>1490</code>",
        reply_markup=cancel_reply_kb(),
    )


@router.message(ProductCreate.price, F.text)
async def product_price_step(message: Message, state: FSMContext) -> None:
    price = parse_money(message.text or "")
    if not price or price > MAX_PRICE:
        await send(
            message.bot,
            message.chat.id,
            f"{e('forbidden')} Введите корректную цену от 1 до {fmt_money(MAX_PRICE)}.",
            reply_markup=cancel_reply_kb(),
        )
        return

    await state.update_data(price=price)
    await state.set_state(ProductCreate.auto_delivery)
    await send(
        message.bot,
        message.chat.id,
        f"{e('zap')} Шаг 4/4. Включить автовыдачу для этого товара?\n\n"
        f"Если включить — сразу после оплаты бот автоматически отправит покупателю "
        f"заданный вами файл, ссылку, фото, видео или текст.",
        reply_markup=inline(
            [
                ibtn(
                    "Да, включить автовыдачу",
                    icon="zap",
                    style=STYLE_SUCCESS,
                    callback_data="pauto:yes",
                )
            ],
            [
                ibtn(
                    "Нет, ручная выдача",
                    icon="briefcase",
                    style=STYLE_PRIMARY,
                    callback_data="pauto:no",
                )
            ],
        ),
    )


@router.callback_query(ProductCreate.auto_delivery, F.data.startswith("pauto:"))
async def product_auto_step(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _guard(callback):
        return
    choice = (callback.data or "").split(":", 1)[1]
    if choice == "no":
        data = await state.get_data()
        await state.clear()
        title = data.get("title", "Товар")
        price = int(data.get("price") or 0)
        await db.add_product(
            title=title,
            description=data.get("description", ""),
            price=price,
            auto_delivery=False,
        )
        await edit(callback.message, f"{e('check')} Выбрана ручная выдача.", reply_markup=None)
        await send(
            callback.bot,
            callback.message.chat.id,
            f"{e('check')} <b>Товар добавлен!</b>\n\n"
            f"{e('gem')} {escape(title)} — {fmt_money(price)}",
            reply_markup=_admin_menu(),
        )
        text, keyboard = await _products_view()
        await send(callback.bot, callback.message.chat.id, text, reply_markup=keyboard)
        await callback.answer("Товар добавлен")
        return

    if choice == "yes":
        await state.set_state(ProductCreate.delivery_content)
        await edit(callback.message, f"{e('zap')} Автовыдача включена.", reply_markup=None)
        await send(
            callback.bot,
            callback.message.chat.id,
            f"{e('folder')} <b>Отправьте контент для автовыдачи</b>\n\n"
            f"Пришлите одним сообщением то, что покупатель получит сразу после оплаты:\n"
            f"• текст или ссылку;\n"
            f"• файл / архив (документ);\n"
            f"• фото, видео, GIF или аудио (можно с подписью).",
            reply_markup=cancel_reply_kb(),
        )
        await callback.answer()
        return

    await callback.answer("Некорректный выбор", show_alert=True)


def _extract_delivery_content(message: Message) -> tuple[str | None, str | None, str | None]:
    """Извлекает (delivery_type, file_id, text_or_caption) из сообщения админа."""
    caption = (message.caption or "").strip() or None
    if message.document:
        return "document", message.document.file_id, caption
    if message.photo:
        return "photo", message.photo[-1].file_id, caption
    if message.video:
        return "video", message.video.file_id, caption
    if message.audio:
        return "audio", message.audio.file_id, caption
    if message.voice:
        return "voice", message.voice.file_id, caption
    if message.animation:
        return "animation", message.animation.file_id, caption
    if message.text and message.text.strip():
        return "text", None, message.text.strip()
    return None, None, None


@router.message(ProductCreate.delivery_content)
async def product_delivery_content_step(message: Message, state: FSMContext) -> None:
    if not config.is_admin(message.from_user.id):
        await state.clear()
        return

    delivery_type, file_id, delivery_text = _extract_delivery_content(message)
    if not delivery_type:
        await send(
            message.bot,
            message.chat.id,
            f"{e('exclaim')} Неподдерживаемый тип сообщения. "
            f"Отправьте текст, ссылку, файл, фото, видео, GIF или аудио.",
            reply_markup=cancel_reply_kb(),
        )
        return

    data = await state.get_data()
    await state.clear()
    title = data.get("title", "Товар")
    price = int(data.get("price") or 0)
    await db.add_product(
        title=title,
        description=data.get("description", ""),
        price=price,
        auto_delivery=True,
        delivery_type=delivery_type,
        delivery_file_id=file_id,
        delivery_text=delivery_text,
    )
    dtype_label = DELIVERY_TYPE_LABELS.get(delivery_type, delivery_type)
    await send(
        message.bot,
        message.chat.id,
        f"{e('check')} <b>Товар с автовыдачей добавлен!</b>\n\n"
        f"{e('gem')} {escape(title)} — {fmt_money(price)}\n"
        f"{e('zap')} Формат выдачи: <b>{dtype_label}</b>",
        reply_markup=_admin_menu(),
    )
    text, keyboard = await _products_view()
    await send(message.bot, message.chat.id, text, reply_markup=keyboard)


# ── промокоды: создание ────────────────────────────────────────


@router.callback_query(F.data == "admin:promo_new")
async def admin_promo_new(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _guard(callback):
        return
    await state.set_state(PromoCreate.code)
    await state.update_data(promo={})
    await send(
        callback.bot,
        callback.message.chat.id,
        PROMO_START_TEXT,
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(F.text.in_({BTN_ADMIN_PROMO, BTN_ADMIN_PROMO_OLD}))
async def admin_promo_new_message(message: Message, state: FSMContext) -> None:
    if not config.is_admin(message.from_user.id):
        await send(message.bot, message.chat.id, f"{e('forbidden')} Недостаточно прав.")
        return
    await state.set_state(PromoCreate.code)
    await state.update_data(promo={})
    await send(
        message.bot,
        message.chat.id,
        PROMO_START_TEXT,
        reply_markup=cancel_reply_kb(),
    )


@router.message(PromoCreate.code, F.text)
async def promo_code_step(message: Message, state: FSMContext) -> None:
    code = (message.text or "").strip().upper()
    if not CODE_RE.fullmatch(code):
        await send(
            message.bot,
            message.chat.id,
            f"{e('forbidden')} Некорректный код. Используйте латиницу, цифры, «_» и «-» "
            f"(3–32 символа).",
            reply_markup=cancel_reply_kb(),
        )
        return
    if await db.promo_by_code(code):
        await send(
            message.bot,
            message.chat.id,
            f"{e('exclaim')} Промокод <b>{escape(code)}</b> уже существует. "
            f"Придумайте другой код.",
            reply_markup=cancel_reply_kb(),
        )
        return

    await state.update_data(promo={"code": code})
    await state.set_state(PromoCreate.ptype)
    await send(
        message.bot,
        message.chat.id,
        f"{e('gem')} Шаг 2/5. Что даёт промокод?",
        reply_markup=inline(
            [ibtn("Пополнение баланса", icon="coin", style=STYLE_SUCCESS,
                  callback_data="ptype:balance")],
            [ibtn("Скидка на оплату", icon="fire", style=STYLE_PRIMARY,
                  callback_data="ptype:discount")],
        ),
    )


@router.callback_query(PromoCreate.ptype, F.data.startswith("ptype:"))
async def promo_type_step(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _guard(callback):
        return
    ptype = (callback.data or "").split(":", 1)[1]
    if ptype not in {"balance", "discount"}:
        await callback.answer("Неизвестный тип", show_alert=True)
        return

    data = await state.get_data()
    promo = data.get("promo", {})
    promo["type"] = ptype
    await state.update_data(promo=promo)
    await state.set_state(PromoCreate.value)

    if ptype == "balance":
        prompt = (
            f"{e('coin')} Шаг 3/5. Введите сумму пополнения баланса в рублях.\n"
            f"Например: <code>500</code>"
        )
    else:
        prompt = (
            f"{e('fire')} Шаг 3/5. Введите размер скидки в процентах (от 1 до 100).\n"
            f"Например: <code>15</code>"
        )
    await send(
        callback.bot,
        callback.message.chat.id,
        prompt,
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(PromoCreate.value, F.text)
async def promo_value_step(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    promo = data.get("promo", {})
    raw = (message.text or "").strip()

    if promo.get("type") == "balance":
        amount = parse_money(raw)
        if not amount or amount > MAX_BALANCE_PROMO:
            await send(
                message.bot,
                message.chat.id,
                f"{e('forbidden')} Введите сумму от 1 до {fmt_money(MAX_BALANCE_PROMO)}.",
                reply_markup=cancel_reply_kb(),
            )
            return
        promo["value"] = amount
    else:
        if not raw.isdigit() or not 1 <= int(raw) <= 100:
            await send(
                message.bot,
                message.chat.id,
                f"{e('forbidden')} Введите целое число от 1 до 100.",
                reply_markup=cancel_reply_kb(),
            )
            return
        promo["value"] = int(raw)

    await state.update_data(promo=promo)
    await state.set_state(PromoCreate.activations)
    await send(
        message.bot,
        message.chat.id,
        f"{e('refresh')} Шаг 4/5. Сколько активаций доступно?\n"
        f"Введите число (0 — без ограничений).",
        reply_markup=cancel_reply_kb(),
    )


@router.message(PromoCreate.activations, F.text)
async def promo_activations_step(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    if not raw.isdigit() or int(raw) > MAX_ACTIVATIONS:
        await send(
            message.bot,
            message.chat.id,
            f"{e('forbidden')} Введите число от 0 до {MAX_ACTIVATIONS} "
            f"(0 — без ограничений).",
            reply_markup=cancel_reply_kb(),
        )
        return

    data = await state.get_data()
    promo = data.get("promo", {})
    promo["max_activations"] = int(raw)
    await state.update_data(promo=promo)
    await state.set_state(PromoCreate.expires)
    await send(
        message.bot,
        message.chat.id,
        f"{e('clock')} Шаг 5/5. До какого числа действует промокод?\n\n"
        f"Введите дату в формате <code>ДД.ММ.ГГГГ</code> "
        f"или «нет» — без срока действия.",
        reply_markup=cancel_reply_kb(),
    )


@router.message(PromoCreate.expires, F.text)
async def promo_expires_step(message: Message, state: FSMContext) -> None:
    try:
        expires_at = parse_expiry(message.text or "")
    except ValueError:
        await send(
            message.bot,
            message.chat.id,
            f"{e('forbidden')} Неверная дата. Введите <code>ДД.ММ.ГГГГ</code> "
            f"или «нет».",
            reply_markup=cancel_reply_kb(),
        )
        return

    data = await state.get_data()
    promo = data.get("promo", {})
    await state.clear()

    try:
        await db.create_promo(
            code=promo["code"],
            ptype=promo["type"],
            value=int(promo["value"]),
            max_activations=int(promo["max_activations"]),
            expires_at=expires_at,
            created_by=message.from_user.id,
        )
    except Exception as exc:
        log.exception("Не удалось создать промокод: %s", exc)
        await send(
            message.bot,
            message.chat.id,
            f"{e('forbidden')} Не удалось создать промокод. Попробуйте ещё раз.",
            reply_markup=_admin_menu(),
        )
        return

    if promo["type"] == "balance":
        benefit = f"+{fmt_money(promo['value'])} на баланс"
    else:
        benefit = f"скидка {promo['value']}% на оплату"
    activations = (
        "без ограничений" if int(promo["max_activations"]) == 0 else str(promo["max_activations"])
    )

    text = (
        f"{e('fireworks')} <b>Промокод создан!</b>\n\n"
        f"{e('key')} Код: <code>{escape(promo['code'])}</code>\n"
        f"{e('gem')} Даёт: {benefit}\n"
        f"{e('refresh')} Активаций: <b>{activations}</b>\n"
        f"{e('clock')} Срок: <b>{fmt_date(expires_at)}</b>"
    )
    await send(
        message.bot,
        message.chat.id,
        text,
        reply_markup=inline(
            [ibtn("Создать ещё", icon="key", style=STYLE_SUCCESS,
                  callback_data="admin:promo_new")],
            [ibtn("⬅️ В админ-панель", callback_data="admin:panel")],
        ),
    )


# ── промокоды: список ──────────────────────────────────────────


@router.callback_query(F.data == "admin:promos")
async def admin_promos(callback: CallbackQuery) -> None:
    if not await _guard(callback):
        return

    promos = await db.list_promos(20)
    if not promos:
        text = f"{e('key')} <b>Промокоды</b>\n\nПромокодов пока нет."
    else:
        lines = [f"{e('key')} <b>Промокоды</b> (последние {len(promos)})", ""]
        for promo in promos:
            if promo["type"] == "balance":
                benefit = f"+{fmt_money(promo['value'])} на баланс"
            else:
                benefit = f"скидка {promo['value']}%"

            if not promo["is_active"]:
                status = f"{e('forbidden')} выключен"
            elif promo_expired(promo["expires_at"]):
                status = f"{e('forbidden')} истёк"
            elif promo["max_activations"] > 0 and promo["activations"] >= promo["max_activations"]:
                status = f"{e('forbidden')} исчерпан"
            else:
                status = f"{e('check')} активен"

            limit = (
                "∞" if promo["max_activations"] == 0 else str(promo["max_activations"])
            )
            lines.append(
                f"{e('gem')} <b>{escape(promo['code'])}</b> — {benefit}\n"
                f"    {status} · {promo['activations']}/{limit} · "
                f"{'до ' + fmt_date(promo['expires_at']) if promo['expires_at'] else 'бессрочно'}"
            )
        text = "\n\n".join(lines)

    await edit(
        callback.message,
        text,
        reply_markup=inline(
            [ibtn("⬅️ Назад", callback_data="admin:panel")]
        ),
    )
    await callback.answer()


# ── ответы на вопросы ──────────────────────────────────────────


@router.callback_query(F.data.startswith("qa:"))
async def answer_question_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _guard(callback):
        return
    try:
        question_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer("Вопрос не найден", show_alert=True)
        return

    question = await db.get_question(question_id)
    if not question:
        await callback.answer("Вопрос не найден", show_alert=True)
        return

    await state.set_state(AdminReply.question)
    await state.update_data(question_id=question_id)

    user = await db.get_user(question["user_id"])
    user_line = (
        f"{e('briefcase')} Пользователь: "
        f"{escape((user or {}).get('first_name') or 'Пользователь')} "
        f"({username_of((user or {}).get('username'))}, ID {question['user_id']})"
    )
    warning = (
        f"\n\n{e('exclaim')} <i>Вопрос уже отвечен, но вы можете отправить ещё один ответ.</i>"
        if question["status"] == "answered"
        else ""
    )
    await send(
        callback.bot,
        callback.message.chat.id,
        f"{e('write')} <b>Ответ на вопрос #{question_id}</b>\n\n"
        f"{user_line}\n"
        f"{e('clock')} {fmt_dt(question['created_at'])}\n\n"
        f"{e('question')} <b>Вопрос:</b>\n{escape(truncate(question['text'], 1000))}"
        f"{warning}\n\n"
        f"Отправьте ответ одним сообщением — он уйдёт пользователю.",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(AdminReply.question, F.text)
async def answer_question_send(message: Message, state: FSMContext) -> None:
    if not config.is_admin(message.from_user.id):
        await state.clear()
        return

    data = await state.get_data()
    question_id = data.get("question_id")
    question = await db.get_question(question_id) if question_id else None
    answer = (message.text or "").strip()

    if not question:
        await state.clear()
        await send(
            message.bot,
            message.chat.id,
            f"{e('forbidden')} Вопрос не найден.",
            reply_markup=_admin_menu(),
        )
        return
    if not answer:
        await send(
            message.bot,
            message.chat.id,
            f"{e('exclaim')} Ответ не может быть пустым.",
            reply_markup=cancel_reply_kb(),
        )
        return

    await state.clear()
    delivered = await notifier.user_answered_question(
        message.bot, question["user_id"], question_id, message.from_user, answer
    )

    if delivered:
        await db.mark_question_answered(question_id, message.from_user.id)
        await send(
            message.bot,
            message.chat.id,
            f"{e('check')} <b>Ответ отправлен пользователю.</b>",
            reply_markup=_admin_menu(),
        )
        await notifier.question_answered(
            message.bot, question_id, message.from_user, answer
        )
    else:
        await send(
            message.bot,
            message.chat.id,
            f"{e('forbidden')} Не удалось отправить ответ: пользователь заблокировал бота "
            f"или удалил чат.",
            reply_markup=_admin_menu(),
        )


@router.callback_query(F.data.startswith("admw:"))
async def write_to_user_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _guard(callback):
        return
    try:
        user_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer("Пользователь не найден", show_alert=True)
        return

    user = await db.get_user(user_id)
    if not user:
        await callback.answer("Пользователь не найден", show_alert=True)
        return

    await state.set_state(AdminReply.direct)
    await state.update_data(target_user_id=user_id)
    await send(
        callback.bot,
        callback.message.chat.id,
        f"{e('phone')} <b>Сообщение покупателю</b>\n\n"
        f"{e('briefcase')} {escape(user.get('first_name') or 'Пользователь')} "
        f"({username_of(user.get('username'))}, ID {user_id})\n\n"
        f"Отправьте сообщение одним текстом — оно уйдёт пользователю.",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(AdminReply.direct, F.text)
async def write_to_user_send(message: Message, state: FSMContext) -> None:
    if not config.is_admin(message.from_user.id):
        await state.clear()
        return

    data = await state.get_data()
    user_id = data.get("target_user_id")
    await state.clear()

    if not user_id:
        await send(
            message.bot,
            message.chat.id,
            f"{e('forbidden')} Пользователь не найден.",
            reply_markup=_admin_menu(),
        )
        return

    text = (message.text or "").strip()
    if not text:
        await send(
            message.bot,
            message.chat.id,
            f"{e('exclaim')} Сообщение не может быть пустым.",
            reply_markup=cancel_reply_kb(),
        )
        return

    admin_name = username_of(message.from_user.username)
    delivered = await send(
        message.bot,
        user_id,
        f"{e('bell')} <b>Сообщение от администрации</b>\n\n"
        f"{escape(text)}\n\n"
        f"— {admin_name if message.from_user.username else escape(message.from_user.full_name)}",
    )
    if delivered:
        await send(
            message.bot,
            message.chat.id,
            f"{e('check')} Сообщение отправлено пользователю.",
            reply_markup=_admin_menu(),
        )
    else:
        await send(
            message.bot,
            message.chat.id,
            f"{e('forbidden')} Не удалось отправить: пользователь заблокировал бота.",
            reply_markup=_admin_menu(),
        )


# ── завершение заказа ──────────────────────────────────────────


@router.callback_query(F.data.startswith("ord_done:"))
async def order_done(callback: CallbackQuery) -> None:
    if not await _guard(callback):
        return
    try:
        payment_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer("Заказ не найден", show_alert=True)
        return

    payment = await db.get_payment(payment_id)
    if not payment or payment["status"] != "succeeded":
        await callback.answer("Оплаченный заказ не найден.", show_alert=True)
        return

    marked = await db.mark_payment_completed(payment_id)
    if not marked:
        await callback.answer("Заказ уже отмечен как выполненный.", show_alert=True)
        return

    delivered = await notifier.order_completed(callback.bot, payment)
    admin_name = (
        username_of(callback.from_user.username)
        if callback.from_user.username
        else escape(callback.from_user.full_name)
    )

    if callback.message:
        current_html = callback.message.html_text or ""
        new_kb = inline(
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
        await edit(
            callback.message,
            f"{current_html}\n\n{e('check')} <b>Заказ выполнен</b> ({admin_name})",
            reply_markup=new_kb,
        )

    await notifier.notify_admins(
        callback.bot,
        f"{e('check')} Администратор {admin_name} отметил заказ "
        f"<b>#{payment_id}</b> ({escape(payment.get('order_title') or 'Заказ')}) выполненным.",
        exclude={callback.from_user.id},
    )

    if delivered:
        await callback.answer("Заказ выполнен! Покупателю отправлена кнопка отзыва.")
    else:
        await callback.answer(
            "Заказ отмечен выполненным, но пользователь заблокировал бота.",
            show_alert=True,
        )


# ── подтверждение оплаты коллекционным подарком ────────────────


@router.callback_query(F.data.startswith("gift_ok:"))
async def gift_approve(callback: CallbackQuery) -> None:
    if not await _guard(callback):
        return
    try:
        payment_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer("Счёт не найден", show_alert=True)
        return

    ok, payment = await payments.confirm_payment(callback.bot, payment_id)
    if not ok or not payment:
        await callback.answer("Счёт уже обработан или не найден.", show_alert=True)
        return

    admin_name = (
        username_of(callback.from_user.username)
        if callback.from_user.username
        else escape(callback.from_user.full_name)
    )
    if callback.message:
        current_html = callback.message.html_text or ""
        await edit(
            callback.message,
            f"{current_html}\n\n{e('check')} <b>Оплата подарком подтверждена</b> ({admin_name})",
            reply_markup=None,
        )
    await callback.answer("Оплата подарком подтверждена!")


@router.callback_query(F.data.startswith("gift_no:"))
async def gift_decline(callback: CallbackQuery) -> None:
    if not await _guard(callback):
        return
    try:
        payment_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer("Счёт не найден", show_alert=True)
        return

    ok, payment = await payments.cancel_payment(callback.bot, payment_id)
    if not ok or not payment:
        await callback.answer("Счёт уже обработан или не найден.", show_alert=True)
        return

    admin_name = (
        username_of(callback.from_user.username)
        if callback.from_user.username
        else escape(callback.from_user.full_name)
    )
    await send(
        callback.bot,
        payment["user_id"],
        f"{e('forbidden')} <b>Оплата подарком по счёту #{payment_id} отклонена.</b>\n\n"
        f"Если это ошибка — нажмите «Задать вопрос», чтобы связаться с администрацией.",
    )
    if callback.message:
        current_html = callback.message.html_text or ""
        await edit(
            callback.message,
            f"{current_html}\n\n{e('forbidden')} <b>Отклонено</b> ({admin_name})",
            reply_markup=None,
        )
    await callback.answer("Заявка отклонена")


# ── рассылка всем пользователям ────────────────────────────────


@router.callback_query(F.data == "admin:broadcast")
async def broadcast_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _guard(callback):
        return
    total = await db.count_users()
    await state.set_state(BroadcastSG.content)
    await send(
        callback.bot,
        callback.message.chat.id,
        f"{e('plane')} <b>Рассылка всем пользователям</b>\n\n"
        f"Получателей в базе: <b>{total}</b>\n\n"
        f"Отправьте сообщение, которое бот разошлёт всем от своего имени "
        f"(поддерживается текст с форматированием, фото, видео, файлы, GIF, аудио и т.д.).",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(BroadcastSG.content)
async def broadcast_content_received(message: Message, state: FSMContext) -> None:
    if not config.is_admin(message.from_user.id):
        await state.clear()
        return

    total = await db.count_users()
    await state.update_data(
        bcast_chat_id=message.chat.id,
        bcast_message_id=message.message_id,
    )
    await state.set_state(BroadcastSG.confirm)
    await send(
        message.bot,
        message.chat.id,
        f"{e('bell')} <b>Подтверждение рассылки</b>\n\n"
        f"Сообщение выше будет отправлено от имени бота всем пользователям (<b>{total}</b> чел.).\n"
        f"Запустить рассылку?",
        reply_markup=inline(
            [
                ibtn(
                    f"Отправить всем ({total})",
                    icon="plane",
                    style=STYLE_SUCCESS,
                    callback_data="bcast:send",
                )
            ],
            [
                ibtn(
                    "Отмена",
                    icon="forbidden",
                    style=STYLE_DANGER,
                    callback_data="cancel",
                )
            ],
        ),
    )


@router.callback_query(BroadcastSG.confirm, F.data == "bcast:send")
async def broadcast_confirm_send(callback: CallbackQuery, state: FSMContext) -> None:
    if not await _guard(callback):
        return

    data = await state.get_data()
    src_chat_id = data.get("bcast_chat_id")
    src_message_id = data.get("bcast_message_id")
    await state.clear()

    if not src_chat_id or not src_message_id:
        await callback.answer("Сообщение для рассылки не найдено.", show_alert=True)
        return

    user_ids = await db.list_all_user_ids()
    await edit(
        callback.message,
        f"{e('clock')} <b>Рассылка запущена…</b>\n"
        f"Всего получателей: <b>{len(user_ids)}</b>",
        reply_markup=None,
    )
    await callback.answer("Рассылка запущена")

    sent = 0
    blocked = 0
    failed = 0

    for uid in user_ids:
        try:
            await callback.bot.copy_message(
                chat_id=uid,
                from_chat_id=src_chat_id,
                message_id=src_message_id,
            )
            sent += 1
        except TelegramRetryAfter as exc:
            await asyncio.sleep(float(exc.retry_after) + 0.5)
            try:
                await callback.bot.copy_message(
                    chat_id=uid,
                    from_chat_id=src_chat_id,
                    message_id=src_message_id,
                )
                sent += 1
            except TelegramForbiddenError:
                blocked += 1
            except TelegramAPIError:
                failed += 1
        except TelegramForbiddenError:
            blocked += 1
        except TelegramAPIError as exc:
            log.warning("Рассылка пользователю %s не удалась: %s", uid, exc)
            failed += 1
        await asyncio.sleep(0.05)

    await send(
        callback.bot,
        callback.message.chat.id,
        f"{e('check')} <b>Рассылка завершена!</b>\n\n"
        f"{e('plane')} Доставлено: <b>{sent}</b>\n"
        f"{e('forbidden')} Заблокировали бота: <b>{blocked}</b>\n"
        f"{e('exclaim')} Ошибок: <b>{failed}</b>",
        reply_markup=_admin_menu(),
    )

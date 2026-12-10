from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from app import notifier
from app.config import config
from app.db import db
from app.emoji import e
from app.keyboards import (
    BTN_ABOUT,
    BTN_PROFILE,
    BTN_PROFILE_OLD,
    BTN_PROMO,
    BTN_PROMO_OLD,
    BTN_QUESTION,
    BTN_QUESTION_OLD,
    STYLE_PRIMARY,
    STYLE_SUCCESS,
    cancel_reply_kb,
    ibtn,
    inline,
    main_menu,
)
from app.sender import edit, send
from app.services.payments import payments
from app.states import PromoSG, QuestionSG, TopupSG
from app.utils import (
    escape,
    fmt_date,
    fmt_dt,
    fmt_money,
    parse_money,
    promo_expired,
    username_of,
)

log = logging.getLogger(__name__)

router = Router(name="user")


def _menu(user_id: int):
    return main_menu(config.is_admin(user_id))


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = await db.upsert_user(
        message.from_user.id, message.from_user.username, message.from_user.first_name
    )
    first_name = escape(user.get("first_name") or "друг")
    text = (
        f"{e('sparkles')} <b>Здравствуйте, {first_name}!</b>\n\n"
        f"Это бот студии цифрового дизайна, 3D-моделирования и ретекстурирования "
        f"для игровых проектов <b>SA-MP и CRMP</b> (GTA: San Andreas).\n\n"
        f"<b>Чем мы занимаемся:</b>\n"
        f"• ретекстур и доработка 3D-моделей персонажей (скинов) и аксессуаров;\n"
        f"• ретекстур и 3D-моделирование зданий, интерьеров и маппинга;\n"
        f"• индивидуальная сборка визуальных модификаций клиента;\n"
        f"• доступ в закрытый Telegram-канал <b>PRIVATE BLOCK</b> с базой готовых "
        f"авторских визуальных модов.\n\n"
        f"<b>Разделы бота:</b>\n"
        f"{e('cart')} <b>Каталог</b> — подробное описание всех услуг, состав и оплата\n"
        f"{e('idea')} <b>О сервисе</b> — суть деятельности, формат выдачи файлов и условия\n"
        f"{e('question')} <b>Задать вопрос</b> — связь с администратором в этом чате\n"
        f"{e('briefcase')} <b>Профиль</b> — баланс, заказы и скидки\n"
        f"{e('balloon')} <b>Промокод</b> — активация скидки или бонуса\n"
        f"{e('star')} <b>Отзывы</b> — отзывы клиентов и оценка заказов\n\n"
        f"Выберите действие в меню ниже {e('plane')}"
    )
    await send(
        message.bot, message.chat.id, text, reply_markup=_menu(message.from_user.id)
    )


@router.message(Command("about"))
@router.message(F.text == BTN_ABOUT)
async def cmd_about(message: Message, state: FSMContext) -> None:
    await state.clear()
    text = (
        f"{e('idea')} <b>О сервисе и условиях оказания услуг</b>\n\n"
        f"<b>Суть деятельности</b>\n"
        f"Мы выполняем индивидуальные заказы по 3D-моделированию, ретекстурированию "
        f"и визуальному оформлению для игровых клиентов <b>SA-MP / CRMP</b> "
        f"(GTA: San Andreas), а также предоставляем платный доступ к закрытому "
        f"Telegram-каналу с библиотекой готовых авторских визуальных модификаций.\n\n"
        f"<b>За какие товары и услуги принимается оплата:</b>\n"
        f"• <b>Private skins (100 ₽)</b> — ретекстур (.txd) и доработка 3D-модели (.dff) "
        f"персонажа по вашему запросу, добавление аксессуаров.\n"
        f"• <b>Private models (100 ₽)</b> — ретекстур и 3D-доработка зданий, "
        f"интерьеров и объектов маппинга (.txd, .dff, .col).\n"
        f"• <b>Private sborka (от 400 ₽)</b> — индивидуальная комплектация визуальной "
        f"сборки (текстуры, скины, транспорт, HUD, графика, звуки, устранение конфликтов).\n"
        f"• <b>PRIVATE BLOCK (149–999 ₽)</b> — подписка на закрытый Telegram-канал "
        f"с архивом готовых визуальных модов, скинов, моделей и сборок (на 1, 3, 6 мес. или навсегда).\n\n"
        f"<b>Характер материалов</b>\n"
        f"Все предоставляемые файлы носят исключительно визуальный (косметический) характер — "
        f"это 3D-модели, текстуры и графические элементы. Мы не продаём читы, вредоносное ПО "
        f"или инструменты для получения игрового преимущества.\n\n"
        f"<b>Порядок оплаты и получения</b>\n"
        f"Оплата проходит через защищённую страницу ЮKassa или с баланса бота. "
        f"Для подписки <b>PRIVATE BLOCK</b> действует автовыдача — сразу после оплаты бот "
        f"автоматически отправляет персональную одноразовую ссылку-приглашение в приватный канал. "
        f"По индивидуальным заказам администратор связывается с вами прямо в этом чате, "
        f"уточняет ТЗ и передаёт готовые цифровые файлы.\n\n"
        f"{e('phone')} По любым вопросам, срокам выполнения и возвратам — нажмите «Задать вопрос»."
    )
    await send(
        message.bot, message.chat.id, text, reply_markup=_menu(message.from_user.id)
    )


@router.message(Command("help"))
@router.message(F.text == "ℹ️ Помощь")
async def cmd_help(message: Message, state: FSMContext) -> None:
    await state.clear()
    text = (
        f"{e('idea')} <b>Как пользоваться ботом</b>\n\n"
        f"{e('cart')} В «Каталоге» указаны все услуги по 3D-моделированию, ретекстурированию "
        f"и визуальным модам для SA-MP / CRMP. Откройте нужную позицию, чтобы посмотреть "
        f"подробный состав, формат выдачи файлов и оплатить.\n\n"
        f"{e('idea')} В разделе «О сервисе» (/about) подробно описана суть деятельности, "
        f"перечень цифровых услуг и порядок их получения.\n\n"
        f"{e('question')} Нажмите «Задать вопрос» и отправьте вопрос одним сообщением — "
        f"администратор ответит вам прямо в этот чат.\n\n"
        f"{e('briefcase')} В «Профиле» видно баланс, скидку и промокоды. "
        f"Баланс используется для оплаты услуг из каталога (пополнение до "
        f"{fmt_money(config.topup_max_kopecks)}).\n\n"
        f"{e('balloon')} Промокод сначала добавляется в профиль, затем активируется "
        f"в разделе «Профиль» → «Мои промокоды».\n\n"
        f"{e('phone')} Если что-то пошло не так — задайте вопрос, мы поможем."
    )
    await send(
        message.bot, message.chat.id, text, reply_markup=_menu(message.from_user.id)
    )


# ── вопросы ────────────────────────────────────────────────────


@router.message(F.text.in_({BTN_QUESTION, BTN_QUESTION_OLD}))
async def ask_question(message: Message, state: FSMContext) -> None:
    await state.set_state(QuestionSG.waiting)
    await send(
        message.bot,
        message.chat.id,
        f"{e('write')} <b>Ваш вопрос</b>\n\n"
        f"Напишите вопрос одним сообщением — я передам его администрации, "
        f"и вам ответят прямо здесь.\n\n"
        f"Чтобы отменить, нажмите «Отмена».",
        reply_markup=cancel_reply_kb(),
    )


@router.message(QuestionSG.waiting, F.text)
async def question_received(message: Message, state: FSMContext) -> None:
    text = (message.text or "").strip()
    if len(text) < 3:
        await send(
            message.bot,
            message.chat.id,
            f"{e('exclaim')} Слишком короткое сообщение. Опишите вопрос подробнее.",
            reply_markup=cancel_reply_kb(),
        )
        return
    if len(text) > 3000:
        await send(
            message.bot,
            message.chat.id,
            f"{e('exclaim')} Сообщение слишком длинное (максимум 3000 символов). "
            f"Сократите его и отправьте снова.",
            reply_markup=cancel_reply_kb(),
        )
        return

    question_id = await db.create_question(message.from_user.id, text)
    await state.clear()

    await send(
        message.bot,
        message.chat.id,
        f"{e('check')} <b>Вопрос #{question_id} отправлен!</b>\n\n"
        f"{e('clock')} Администратор ответит вам в этом чате. "
        f"Обычно это занимает немного времени.\n\n"
        f"Пока можете посмотреть каталог или профиль.",
        reply_markup=_menu(message.from_user.id),
    )
    await notifier.new_question(message.bot, question_id, message.from_user, text)


# ── профиль ────────────────────────────────────────────────────


async def _profile_data(user_id: int) -> tuple[str, InlineKeyboardMarkup]:
    user = await db.get_user(user_id) or await db.upsert_user(user_id, None, None)
    paid_count = await db.count_user_paid(user_id)
    promos = await db.list_user_promos(user_id)
    saved = sum(
        1
        for promo in promos
        if promo["entry_status"] == "saved" and not promo_expired(promo["expires_at"])
    )
    discount = int(user.get("discount_percent") or 0)
    sub = await db.get_active_subscription(user_id)
    sub_line = ""
    if sub:
        exp = fmt_date(sub.get("expires_at"))
        sub_line = (
            f"\n{e('lock')} PRIVATE BLOCK: "
            f"<b>{'активна до ' + exp if sub.get('expires_at') else 'навсегда'}</b>"
        )

    text = (
        f"{e('briefcase')} <b>Ваш профиль</b>\n\n"
        f"{e('sparkles')} Имя: <b>{escape(user.get('first_name') or '—')}</b>\n"
        f"{e('key')} ID: <code>{user_id}</code>\n"
        f"{e('plane')} Username: {username_of(user.get('username'))}\n"
        f"{e('clock')} В боте с: {fmt_dt(user.get('created_at'))}\n\n"
        f"{e('coin')} Баланс: <b>{fmt_money(user.get('balance'))}</b>\n"
        f"{e('fire')} Скидка на следующую оплату: "
        f"<b>{f'{discount}%' if discount else 'нет'}</b>\n"
        f"{e('check')} Оплачено заказов: <b>{paid_count}</b>\n"
        f"{e('balloon')} Промокодов в профиле: <b>{len(promos)}</b> "
        f"(к активации: {saved})"
        f"{sub_line}"
    )
    keyboard = inline(
        [ibtn("Пополнить баланс", icon="coin", style=STYLE_SUCCESS, callback_data="topup")],
        [ibtn("Мои промокоды", icon="key", style=STYLE_PRIMARY, callback_data="my_promos")],
    )
    return text, keyboard


@router.message(F.text.in_({BTN_PROFILE, BTN_PROFILE_OLD}))
async def profile_message(message: Message, state: FSMContext) -> None:
    await state.clear()
    await db.upsert_user(
        message.from_user.id, message.from_user.username, message.from_user.first_name
    )
    text, keyboard = await _profile_data(message.from_user.id)
    await send(message.bot, message.chat.id, text, reply_markup=keyboard)


@router.callback_query(F.data == "profile")
async def profile_callback(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    text, keyboard = await _profile_data(callback.from_user.id)
    await edit(callback.message, text, reply_markup=keyboard)
    await callback.answer()


# ── пополнение баланса ─────────────────────────────────────────


@router.callback_query(F.data == "topup")
async def topup_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(TopupSG.amount)
    limit = fmt_money(config.topup_max_kopecks)
    await send(
        callback.bot,
        callback.message.chat.id,
        f"{e('coin')} <b>Пополнение баланса</b>\n\n"
        f"Средства баланса используются для оплаты цифровых услуг "
        f"(3D-моделирование, ретекстурирование, сборки и доступ в канал модов для SA-MP / CRMP).\n\n"
        f"Введите сумму в рублях — от 1 до {limit}.\n"
        f"Например: <code>500</code>",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(TopupSG.amount, F.text)
async def topup_amount(message: Message, state: FSMContext) -> None:
    amount = parse_money(message.text or "")
    if not amount or amount > config.topup_max_kopecks:
        await send(
            message.bot,
            message.chat.id,
            f"{e('forbidden')} Введите сумму от 1 до {fmt_money(config.topup_max_kopecks)}.",
            reply_markup=cancel_reply_kb(),
        )
        return

    await state.clear()
    user = await db.get_user(message.from_user.id) or await db.upsert_user(
        message.from_user.id, message.from_user.username, message.from_user.first_name
    )
    await payments.create_topup_payment(message.bot, message.chat.id, user, amount)
    await send(
        message.bot,
        message.chat.id,
        f"{e('top')} Выберите действие в меню {e('plane')}",
        reply_markup=_menu(message.from_user.id),
    )


# ── промокоды пользователя ─────────────────────────────────────


async def _promo_list_view(user_id: int) -> tuple[str, InlineKeyboardMarkup]:
    promos = await db.list_user_promos(user_id)
    if not promos:
        return (
            f"{e('balloon')} <b>Мои промокоды</b>\n\n"
            f"У вас пока нет промокодов.\n"
            f"Нажмите «Ввести промокод» и отправьте код, который вам дали.",
            inline(
                [ibtn("Ввести промокод", icon="key", style=STYLE_PRIMARY,
                      callback_data="promo_enter")],
                [ibtn("⬅️ В профиль", callback_data="profile")],
            ),
        )

    lines = [f"{e('balloon')} <b>Мои промокоды</b>", ""]
    rows: list[list[InlineKeyboardButton]] = []
    for promo in promos:
        if promo["type"] == "balance":
            benefit = f"+{fmt_money(promo['value'])} на баланс"
        else:
            benefit = f"скидка {promo['value']}% на следующую оплату"

        status = promo["entry_status"]
        if status == "activated":
            status_text = f"{e('check')} активирован"
        elif promo_expired(promo["expires_at"]):
            status_text = f"{e('forbidden')} срок истёк"
        elif not promo["is_active"]:
            status_text = f"{e('forbidden')} не действует"
        elif promo["max_activations"] > 0 and promo["activations"] >= promo["max_activations"]:
            status_text = f"{e('forbidden')} активации закончились"
        else:
            status_text = f"{e('clock')} ждёт активации"

        lines.append(
            f"{e('key')} <b>{escape(promo['code'])}</b> — {benefit}\n"
            f"    {status_text} · "
            f"{'до ' + fmt_date(promo['expires_at']) if promo['expires_at'] else 'бессрочно'}"
        )

        if status == "saved" and not promo_expired(promo["expires_at"]):
            rows.append(
                [
                    ibtn(
                        f"Активировать {promo['code']}",
                        icon="check",
                        style=STYLE_SUCCESS,
                        callback_data=f"pa:{promo['entry_id']}",
                    )
                ]
            )

    rows.append(
        [ibtn("Ввести промокод", icon="key", style=STYLE_PRIMARY,
              callback_data="promo_enter")]
    )
    rows.append([ibtn("⬅️ В профиль", callback_data="profile")])
    return "\n\n".join(lines), inline(*rows)


@router.callback_query(F.data == "my_promos")
async def my_promos(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    text, keyboard = await _promo_list_view(callback.from_user.id)
    await edit(callback.message, text, reply_markup=keyboard)
    await callback.answer()


@router.message(F.text.in_({BTN_PROMO, BTN_PROMO_OLD}))
async def promo_enter_message(message: Message, state: FSMContext) -> None:
    await state.set_state(PromoSG.waiting_code)
    await send(
        message.bot,
        message.chat.id,
        f"{e('balloon')} <b>Ввод промокода</b>\n\n"
        f"Отправьте промокод одним сообщением.\n"
        f"После этого он появится в «Профиль» → «Мои промокоды», "
        f"где его нужно будет активировать.",
        reply_markup=cancel_reply_kb(),
    )


@router.callback_query(F.data == "promo_enter")
async def promo_enter_callback(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(PromoSG.waiting_code)
    await send(
        callback.bot,
        callback.message.chat.id,
        f"{e('balloon')} Отправьте промокод одним сообщением.",
        reply_markup=cancel_reply_kb(),
    )
    await callback.answer()


@router.message(PromoSG.waiting_code, F.text)
async def promo_code_received(message: Message, state: FSMContext) -> None:
    code = (message.text or "").strip().upper()
    if not 2 <= len(code) <= 64:
        await send(
            message.bot,
            message.chat.id,
            f"{e('forbidden')} Такой код не похож на промокод. "
            f"Проверьте и отправьте ещё раз.",
            reply_markup=cancel_reply_kb(),
        )
        return

    promo = await db.promo_by_code(code)
    if not promo:
        await send(
            message.bot,
            message.chat.id,
            f"{e('search')} Промокод <b>{escape(code)}</b> не найден.\n"
            f"Проверьте написание и отправьте снова.",
            reply_markup=cancel_reply_kb(),
        )
        return
    if not promo["is_active"] or promo_expired(promo["expires_at"]):
        await state.clear()
        await send(
            message.bot,
            message.chat.id,
            f"{e('forbidden')} Этот промокод больше не действует.",
            reply_markup=_menu(message.from_user.id),
        )
        return
    if promo["max_activations"] > 0 and promo["activations"] >= promo["max_activations"]:
        await state.clear()
        await send(
            message.bot,
            message.chat.id,
            f"{e('forbidden')} У этого промокода закончились активации.",
            reply_markup=_menu(message.from_user.id),
        )
        return

    result = await db.add_user_promo(message.from_user.id, promo["id"])
    await state.clear()

    if result == "exists":
        await send(
            message.bot,
            message.chat.id,
            f"{e('idea')} Промокод <b>{escape(promo['code'])}</b> уже есть в вашем профиле.\n"
            f"Откройте «Профиль» → «Мои промокоды», чтобы активировать его.",
            reply_markup=_menu(message.from_user.id),
        )
        return

    await send(
        message.bot,
        message.chat.id,
        f"{e('check')} Промокод <b>{escape(promo['code'])}</b> добавлен в профиль!\n\n"
        f"{e('key')} Чтобы активировать его, откройте «Профиль» → «Мои промокоды» "
        f"и нажмите на кнопку с кодом.",
        reply_markup=_menu(message.from_user.id),
    )


@router.callback_query(F.data.startswith("pa:"))
async def promo_activate(callback: CallbackQuery, state: FSMContext) -> None:
    try:
        entry_id = int((callback.data or "").split(":", 1)[1])
    except (IndexError, ValueError):
        await callback.answer("Некорректная кнопка", show_alert=True)
        return

    result, promo = await db.activate_promo(entry_id, callback.from_user.id)
    errors = {
        "not_found": "Промокод не найден.",
        "already": "Этот промокод уже активирован.",
        "inactive": "Промокод больше не действует.",
        "expired": "Срок действия промокода истёк.",
        "limit": "У промокода закончились активации.",
    }
    if result != "ok" or promo is None:
        await callback.answer(errors.get(result, "Не удалось активировать промокод."), show_alert=True)
        return

    if promo["type"] == "balance":
        text = (
            f"{e('fireworks')} <b>Промокод активирован!</b>\n\n"
            f"{e('key')} Код: <b>{escape(promo['code'])}</b>\n"
            f"{e('coin')} На баланс зачислено: <b>{fmt_money(promo['value'])}</b>"
        )
    else:
        text = (
            f"{e('fireworks')} <b>Промокод активирован!</b>\n\n"
            f"{e('key')} Код: <b>{escape(promo['code'])}</b>\n"
            f"{e('fire')} Скидка <b>{promo['value']}%</b> на следующую оплату."
        )

    await send(callback.bot, callback.from_user.id, text)
    await callback.answer("Промокод активирован!")
    list_text, keyboard = await _promo_list_view(callback.from_user.id)
    await edit(callback.message, list_text, reply_markup=keyboard)

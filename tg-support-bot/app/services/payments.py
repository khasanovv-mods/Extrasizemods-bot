"""Платежи: тестовый режим (mock) и реальная ЮKassa (live)."""

from __future__ import annotations

import asyncio
import logging
import math
import uuid

import aiohttp
from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice

from app import notifier
from app.config import config
from app.db import db
from app.emoji import e
from app.keyboards import STYLE_DANGER, STYLE_PRIMARY, STYLE_SUCCESS, ibtn, inline
from app.sender import send
from app.utils import apply_discount, escape, fmt_dt, fmt_money, now_iso, truncate

log = logging.getLogger(__name__)

YOOKASSA_API = "https://api.yookassa.ru/v3"


class PaymentError(RuntimeError):
    pass


class PaymentService:
    def __init__(self) -> None:
        self._session: aiohttp.ClientSession | None = None
        self._bot: Bot | None = None
        self._tasks: set[asyncio.Task] = set()

    # ── жизненный цикл ─────────────────────────────────────────

    @property
    def bot(self) -> Bot:
        if self._bot is None:
            raise RuntimeError("PaymentService не получил Bot")
        return self._bot

    @property
    def live(self) -> bool:
        return config.live_payments

    @property
    def provider(self) -> str:
        return "yookassa" if self.live else "mock"

    async def startup(self, bot: Bot) -> None:
        self._bot = bot
        self._session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=30),
            headers={"User-Agent": "tg-support-bot/1.0"},
        )
        if self.live:
            for payment in await db.list_pending_payments():
                if payment["provider"] == "yookassa" and payment["provider_id"]:
                    self._spawn(self._poll(payment["id"]))

    async def shutdown(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        if self._session is not None:
            await self._session.close()
            self._session = None

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # ── создание платежей ──────────────────────────────────────

    async def create_product_payment(
        self,
        bot: Bot,
        chat_id: int,
        user: dict,
        product: dict,
        note: str | None = None,
    ) -> dict | None:
        discount = int(user.get("discount_percent") or 0)
        amount = apply_discount(int(product["price"]), discount)

        payment_id = await db.create_payment(
            user_id=user["id"],
            kind="product",
            product_id=product["id"],
            order_title=product["title"],
            amount=amount,
            discount_percent=discount,
            provider=self.provider,
            note=note,
        )
        if discount:
            await db.set_discount(user["id"], 0)

        return await self._start_payment(bot, chat_id, payment_id)

    def rub_kopecks_to_stars(self, amount_kopecks: int) -> int:
        """Переводит сумму в копейках в целое число Telegram Stars (минимум 1)."""
        rub = max(0.0, int(amount_kopecks) / 100.0)
        rate = config.stars_rub_rate if config.stars_rub_rate > 0 else 2.0
        return max(1, math.ceil(rub / rate))

    async def create_stars_payment(
        self,
        bot: Bot,
        chat_id: int,
        user: dict,
        product: dict,
        note: str | None = None,
    ) -> dict | None:
        discount = int(user.get("discount_percent") or 0)
        amount = apply_discount(int(product["price"]), discount)
        stars = self.rub_kopecks_to_stars(amount)

        payment_id = await db.create_payment(
            user_id=user["id"],
            kind="product",
            product_id=product["id"],
            order_title=product["title"],
            amount=amount,
            discount_percent=discount,
            provider="stars",
            note=note,
        )
        if discount:
            await db.set_discount(user["id"], 0)

        payment = await db.get_payment(payment_id)
        if not payment:
            return None

        title = (product["title"] or "Заказ").strip()[:32] or "Заказ"
        desc_parts = [f"Счёт #{payment_id} · {product['title']}"]
        if discount:
            desc_parts.append(f"Скидка {discount}%")
        description = " | ".join(desc_parts)[:255]

        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text=f"Оплатить ⭐ {stars}", pay=True)],
                [
                    InlineKeyboardButton(
                        text="Отменить",
                        callback_data=f"pcancel:{payment_id}",
                    )
                ],
            ]
        )

        try:
            await bot.send_invoice(
                chat_id=chat_id,
                title=title,
                description=description,
                payload=f"pay:{payment_id}",
                provider_token="",
                currency="XTR",
                prices=[LabeledPrice(label=title, amount=stars)],
                reply_markup=kb,
            )
        except TelegramAPIError as exc:
            log.exception("Stars: не удалось выставить счёт #%s: %s", payment_id, exc)
            await self._restore_discount(payment)
            await db.mark_payment_status(payment_id, "canceled")
            await send(
                bot,
                chat_id,
                f"{e('forbidden')} Не удалось создать счёт в Telegram Stars.\n"
                f"Попробуйте другой способ оплаты.",
            )
            return None
        return payment

    async def create_gift_payment(
        self,
        bot: Bot,
        chat_id: int,
        user: dict,
        product: dict,
        note: str | None = None,
    ) -> dict | None:
        discount = int(user.get("discount_percent") or 0)
        amount = apply_discount(int(product["price"]), discount)
        stars = self.rub_kopecks_to_stars(amount)

        payment_id = await db.create_payment(
            user_id=user["id"],
            kind="product",
            product_id=product["id"],
            order_title=product["title"],
            amount=amount,
            discount_percent=discount,
            provider="gift",
            note=note,
        )
        if discount:
            await db.set_discount(user["id"], 0)

        payment = await db.get_payment(payment_id)
        if not payment:
            return None

        recipient_line = (
            f"{e('plane')} Кому отправить подарок: <b>{escape(config.gift_recipient)}</b>\n"
            if config.gift_recipient
            else f"{e('plane')} Отправьте подарок администратору магазина.\n"
        )
        text = (
            f"{e('balloon')} <b>Оплата коллекционным подарком · Счёт #{payment_id}</b>\n\n"
            f"{e('folder')} Товар: <b>{escape(product['title'])}</b>\n"
            f"{e('coin')} Стоимость: <b>{fmt_money(amount)}</b> (≈ <b>{stars} ⭐</b>)\n\n"
            f"{recipient_line}"
            f"{e('idea')} В комментарии к подарку укажите <code>#{payment_id}</code> (если доступно).\n\n"
            f"После отправки коллекционного подарка нажмите кнопку ниже — "
            f"администратор проверит получение и подтвердит заказ."
        )
        kb = inline(
            [
                ibtn(
                    "Я отправил подарок",
                    icon="check",
                    style=STYLE_SUCCESS,
                    callback_data=f"gift_sent:{payment_id}",
                )
            ],
            [
                ibtn(
                    "Отменить",
                    icon="forbidden",
                    style=STYLE_DANGER,
                    callback_data=f"pcancel:{payment_id}",
                )
            ],
        )
        await send(bot, chat_id, text, reply_markup=kb)
        return payment

    async def create_topup_payment(
        self, bot: Bot, chat_id: int, user: dict, amount: int
    ) -> dict | None:
        payment_id = await db.create_payment(
            user_id=user["id"],
            kind="topup",
            order_title="Пополнение баланса (услуги 3D-моделирования и моды SA-MP/CRMP)",
            amount=amount,
            provider=self.provider,
        )
        return await self._start_payment(bot, chat_id, payment_id)

    async def _start_payment(
        self, bot: Bot, chat_id: int, payment_id: int
    ) -> dict | None:
        payment = await db.get_payment(payment_id)
        if not payment:
            return None

        if self.live:
            try:
                remote = await self._create_yookassa(payment)
            except Exception as exc:
                log.exception("ЮKassa: не удалось создать платёж #%s: %s", payment_id, exc)
                await self._restore_discount(payment)
                await db.mark_payment_status(payment_id, "canceled")
                await send(
                    bot,
                    chat_id,
                    f"{e('forbidden')} Не удалось создать счёт на оплату.\n"
                    f"Попробуйте ещё раз немного позже.",
                )
                return None

            await db.set_payment_provider_id(payment_id, remote["id"])
            payment = await db.get_payment(payment_id)
            keyboard = inline(
                [ibtn("Перейти к оплате", icon="coin", style=STYLE_SUCCESS,
                      url=remote["url"])],
                [
                    ibtn(
                        "Проверить оплату", icon="refresh", style=STYLE_PRIMARY,
                        callback_data=f"pcheck:{payment_id}",
                    )
                ],
                [
                    ibtn(
                        "Отменить", icon="forbidden", style=STYLE_DANGER,
                        callback_data=f"pcancel:{payment_id}",
                    )
                ],
            )
            text = (
                self._invoice_text(payment)
                + f"\n\n{e('lock')} Оплата проходит на защищённой странице ЮKassa."
            )
            self._spawn(self._poll(payment_id))
        else:
            keyboard = inline(
                [
                    ibtn(
                        "Оплатить (тест)", icon="check", style=STYLE_SUCCESS,
                        callback_data=f"mockpay:{payment_id}",
                    )
                ],
                [
                    ibtn(
                        "Отменить", icon="forbidden", style=STYLE_DANGER,
                        callback_data=f"pcancel:{payment_id}",
                    )
                ],
            )
            text = (
                self._invoice_text(payment)
                + f"\n\n{e('zap')} <b>Тестовый режим:</b> реальные деньги не списываются."
            )

        await send(bot, chat_id, text, reply_markup=keyboard)
        return payment

    async def pay_with_balance(
        self,
        bot: Bot,
        chat_id: int,
        user: dict,
        product: dict,
        note: str | None = None,
    ) -> bool:
        fresh = await db.get_user(user["id"]) or user
        discount = int(fresh.get("discount_percent") or 0)
        amount = apply_discount(int(product["price"]), discount)

        if not await db.spend_balance(fresh["id"], amount):
            return False

        payment_id = await db.create_payment(
            user_id=fresh["id"],
            kind="product",
            product_id=product["id"],
            order_title=product["title"],
            amount=amount,
            discount_percent=discount,
            provider="balance",
            status="succeeded",
            paid_at=now_iso(),
            note=note,
        )
        if discount:
            await db.set_discount(fresh["id"], 0)

        payment = await db.get_payment(payment_id)
        if payment:
            await notifier.product_paid(bot, payment)
        return True

    # ── подтверждение / отмена ─────────────────────────────────

    async def confirm_payment(
        self, bot: Bot, payment_id: int
    ) -> tuple[bool, dict | None]:
        payment = await db.get_payment(payment_id)
        if not payment or payment["status"] != "pending":
            return False, payment

        if not await db.mark_payment_status(payment_id, "succeeded"):
            return False, await db.get_payment(payment_id)

        payment = await db.get_payment(payment_id)
        if not payment:
            return False, None

        if payment["kind"] == "topup":
            await db.add_balance(payment["user_id"], payment["amount"])
            await self._notify_topup(bot, payment)
        else:
            await notifier.product_paid(bot, payment)
        return True, payment

    async def cancel_payment(
        self, bot: Bot, payment_id: int
    ) -> tuple[bool, dict | None]:
        payment = await db.get_payment(payment_id)
        if not payment or payment["status"] != "pending":
            return False, payment

        if payment["provider"] == "yookassa" and payment["provider_id"]:
            try:
                await self._cancel_yookassa(payment["provider_id"])
            except Exception as exc:
                log.warning("ЮKassa: не удалось отменить платёж #%s: %s", payment_id, exc)

        if not await db.mark_payment_status(payment_id, "canceled"):
            return False, await db.get_payment(payment_id)

        await self._restore_discount(payment)
        return True, await db.get_payment(payment_id)

    async def verify_payment(
        self, bot: Bot, payment_id: int
    ) -> tuple[str, dict | None]:
        payment = await db.get_payment(payment_id)
        if not payment:
            return "not_found", None
        if payment["status"] != "pending":
            return payment["status"], payment
        if payment["provider"] != "yookassa" or not payment["provider_id"]:
            return "pending", payment

        try:
            status = await self._fetch_yookassa(payment["provider_id"])
        except Exception as exc:
            log.warning("ЮKassa: проверка #%s не удалась: %s", payment_id, exc)
            return "pending", payment

        if status == "succeeded":
            ok, updated = await self.confirm_payment(bot, payment_id)
            return ("succeeded" if ok else "pending"), updated
        if status == "canceled":
            await self.cancel_payment(bot, payment_id)
            return "canceled", await db.get_payment(payment_id)
        return "pending", payment

    async def _restore_discount(self, payment: dict) -> None:
        if payment.get("discount_percent"):
            await db.restore_discount(
                payment["user_id"], int(payment["discount_percent"])
            )

    async def _notify_topup(self, bot: Bot, payment: dict) -> None:
        user = await db.get_user(payment["user_id"])
        balance = int((user or {}).get("balance") or 0)
        text = (
            f"{e('check')} <b>Баланс пополнен!</b>\n\n"
            f"{e('coin')} Зачислено: <b>{fmt_money(payment['amount'])}</b>\n"
            f"{e('gem')} Текущий баланс: <b>{fmt_money(balance)}</b>"
        )
        await send(bot, payment["user_id"], text)

    # ── фоновая проверка ───────────────────────────────────────

    async def _poll(self, payment_id: int) -> None:
        for _ in range(120):  # ~10 минут
            await asyncio.sleep(5)
            payment = await db.get_payment(payment_id)
            if not payment or payment["status"] != "pending":
                return
            if not payment["provider_id"]:
                return
            try:
                status = await self._fetch_yookassa(payment["provider_id"])
            except Exception as exc:
                log.warning("ЮKassa: опрос #%s: %s", payment_id, exc)
                continue
            if status == "succeeded":
                await self.confirm_payment(self.bot, payment_id)
                return
            if status == "canceled":
                await self.cancel_payment(self.bot, payment_id)
                return

    # ── ЮKassa API ─────────────────────────────────────────────

    def _auth(self) -> aiohttp.BasicAuth:
        return aiohttp.BasicAuth(
            config.yookassa_shop_id, config.yookassa_secret_key
        )

    async def _create_yookassa(self, payment: dict) -> dict:
        if self._session is None:
            raise PaymentError("HTTP-сессия не создана")
        title = payment.get("order_title") or "Оплата заказа"
        if payment.get("kind") == "product":
            description = f"Цифровая услуга SA-MP/CRMP: {title}"[:128]
        else:
            description = title[:128]
        payload = {
            "amount": {
                "value": f"{payment['amount'] / 100:.2f}",
                "currency": "RUB",
            },
            "capture": True,
            "confirmation": {
                "type": "redirect",
                "return_url": config.return_url,
            },
            "description": description,
            "metadata": {
                "payment_id": str(payment["id"]),
                "user_id": str(payment["user_id"]),
            },
        }
        headers = {"Idempotence-Key": str(uuid.uuid4())}
        async with self._session.post(
            f"{YOOKASSA_API}/payments",
            json=payload,
            headers=headers,
            auth=self._auth(),
        ) as response:
            data = await response.json(content_type=None)
            if response.status not in (200, 201):
                raise PaymentError(f"HTTP {response.status}: {data}")
            url = (data.get("confirmation") or {}).get("confirmation_url")
            if not url:
                raise PaymentError(f"Нет ссылки на оплату: {data}")
            return {"id": data["id"], "url": url}

    async def _fetch_yookassa(self, provider_id: str) -> str:
        if self._session is None:
            raise PaymentError("HTTP-сессия не создана")
        async with self._session.get(
            f"{YOOKASSA_API}/payments/{provider_id}", auth=self._auth()
        ) as response:
            data = await response.json(content_type=None)
            if response.status != 200:
                raise PaymentError(f"HTTP {response.status}: {data}")
            return str(data.get("status", "pending"))

    async def _cancel_yookassa(self, provider_id: str) -> None:
        if self._session is None:
            raise PaymentError("HTTP-сессия не создана")
        async with self._session.post(
            f"{YOOKASSA_API}/payments/{provider_id}/cancel",
            headers={"Idempotence-Key": str(uuid.uuid4())},
            auth=self._auth(),
        ) as response:
            if response.status not in (200, 204):
                data = await response.json(content_type=None)
                raise PaymentError(f"HTTP {response.status}: {data}")

    # ── тексты ─────────────────────────────────────────────────

    def _invoice_text(self, payment: dict) -> str:
        title = payment.get("order_title") or (
            "Пополнение баланса" if payment["kind"] == "topup" else "Заказ"
        )
        lines = [
            f"{e('laptop')} <b>Счёт #{payment['id']}</b>",
            "",
            f"{e('folder')} {escape(title)}",
            f"{e('coin')} К оплате: <b>{fmt_money(payment['amount'])}</b>",
        ]
        if payment.get("discount_percent"):
            lines.append(
                f"{e('fire')} Учтена скидка: <b>{payment['discount_percent']}%</b>"
            )
        note = (payment.get("note") or "").strip()
        if note:
            lines.append(
                f"\n{e('write')} <b>Пожелания к заказу:</b>\n"
                f"<i>{escape(truncate(note, 500))}</i>"
            )
        lines.append(f"{e('clock')} Создан: {fmt_dt(payment['created_at'])}")
        return "\n".join(lines)


payments = PaymentService()

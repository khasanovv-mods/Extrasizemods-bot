from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.config import config
from app.emoji import e
from app.keyboards import BTN_CANCEL, BTN_CANCEL_OLD, main_menu
from app.sender import edit, send

log = logging.getLogger(__name__)

router = Router(name="common")
fallback_router = Router(name="fallback")


@router.message(Command("cancel"))
@router.message(F.text.in_({BTN_CANCEL, BTN_CANCEL_OLD}))
async def cancel(message: Message, state: FSMContext) -> None:
    was_active = await state.get_state() is not None
    await state.clear()
    prefix = (
        f"{e('check')} Действие отменено."
        if was_active
        else f"{e('idea')} Сейчас нечего отменять."
    )
    await send(
        message.bot,
        message.chat.id,
        f"{prefix}\n\nВыберите действие в меню ниже {e('plane')}",
        reply_markup=main_menu(config.is_admin(message.from_user.id)),
    )


@router.callback_query(F.data == "cancel")
async def cancel_callback(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await edit(
        callback.message,
        f"{e('check')} Действие отменено.\n\nОткройте меню и выберите нужный пункт {e('plane')}",
        reply_markup=None,
    )
    await callback.answer()


@fallback_router.message()
async def fallback_message(message: Message, state: FSMContext) -> None:
    if await state.get_state() is not None:
        await send(
            message.bot,
            message.chat.id,
            f"{e('write')} Пожалуйста, отправьте текстовое сообщение "
            f"или нажмите «{BTN_CANCEL}».",
        )
        return
    await send(
        message.bot,
        message.chat.id,
        f"{e('search')} Не понял сообщение.\n\n"
        f"Воспользуйтесь меню ниже {e('plane')}",
        reply_markup=main_menu(config.is_admin(message.from_user.id)),
    )


@fallback_router.callback_query()
async def fallback_callback(callback: CallbackQuery) -> None:
    await callback.answer("Кнопка устарела. Откройте меню заново.", show_alert=True)

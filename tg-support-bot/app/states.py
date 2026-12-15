from aiogram.fsm.state import State, StatesGroup


class QuestionSG(StatesGroup):
    waiting = State()


class PromoSG(StatesGroup):
    waiting_code = State()


class TopupSG(StatesGroup):
    amount = State()


class OrderNote(StatesGroup):
    waiting = State()


class AdminReply(StatesGroup):
    question = State()
    direct = State()


class PromoCreate(StatesGroup):
    code = State()
    ptype = State()
    value = State()
    activations = State()
    expires = State()


class ProductCreate(StatesGroup):
    title = State()
    description = State()
    price = State()
    auto_delivery = State()
    delivery_content = State()


class ReviewSG(StatesGroup):
    text = State()


class BroadcastSG(StatesGroup):
    content = State()
    confirm = State()

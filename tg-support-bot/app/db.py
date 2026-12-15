from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any, Sequence

import aiosqlite

from app.config import config
from app.utils import now_iso

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    balance INTEGER NOT NULL DEFAULT 0,
    discount_percent INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    last_seen TEXT
);

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    price INTEGER NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    sort INTEGER NOT NULL DEFAULT 100,
    requires_note INTEGER NOT NULL DEFAULT 0,
    auto_delivery INTEGER NOT NULL DEFAULT 0,
    subscription_days INTEGER,
    delivery_type TEXT,
    delivery_file_id TEXT,
    delivery_text TEXT
);

CREATE TABLE IF NOT EXISTS questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL,
    answered_by INTEGER,
    answered_at TEXT
);

CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    product_id INTEGER,
    order_title TEXT,
    amount INTEGER NOT NULL,
    discount_percent INTEGER NOT NULL DEFAULT 0,
    provider TEXT NOT NULL,
    provider_id TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    paid_at TEXT,
    note TEXT,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS promo_codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    type TEXT NOT NULL,
    value INTEGER NOT NULL,
    max_activations INTEGER NOT NULL DEFAULT 1,
    activations INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT,
    created_by INTEGER,
    created_at TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS user_promos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    promo_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'saved',
    saved_at TEXT NOT NULL,
    activated_at TEXT,
    UNIQUE (user_id, promo_id)
);

CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    payment_id INTEGER NOT NULL UNIQUE,
    user_id INTEGER NOT NULL,
    product_title TEXT NOT NULL,
    rating INTEGER NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS subscriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    payment_id INTEGER NOT NULL,
    product_id INTEGER,
    channel_id TEXT NOT NULL,
    invite_link TEXT,
    started_at TEXT NOT NULL,
    expires_at TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE INDEX IF NOT EXISTS idx_payments_user ON payments(user_id);
CREATE INDEX IF NOT EXISTS idx_payments_status ON payments(status);
CREATE INDEX IF NOT EXISTS idx_questions_status ON questions(status);
CREATE INDEX IF NOT EXISTS idx_user_promos_user ON user_promos(user_id);
CREATE INDEX IF NOT EXISTS idx_reviews_user ON reviews(user_id);
CREATE INDEX IF NOT EXISTS idx_subscriptions_user ON subscriptions(user_id);
CREATE INDEX IF NOT EXISTS idx_subscriptions_status ON subscriptions(status);
"""

# Каталог. Цены указаны в копейках: 100 ₽ = 10 000.
CATALOG: list[tuple[str, str, int, int]] = [
    (
        "Private skins",
        "🎨 Индивидуальный ретекстур и доработка 3D-модели персонажа (скина) для SA-MP / CRMP\n\n"
        "Что входит в услугу:\n"
        "• замена и перерисовка текстур (.txd) под ваш стиль и пожелания;\n"
        "• доработка 3D-модели (.dff), добавление и подгонка аксессуаров;\n"
        "• проверка корректного отображения в игре.\n\n"
        "Формат выдачи: готовые цифровые файлы (.dff и .txd) отправляются вам в Telegram.\n"
        "Порядок работы: после оплаты администратор свяжется с вами в этом чате, "
        "примет исходный скин и ТЗ, выполнит заказ и передаст готовые файлы.",
        10000,
        10,
    ),
    (
        "Private models (интерьер | здание)",
        "🏛 Ретекстурирование и 3D-моделирование зданий, интерьеров и объектов маппинга для SA-MP / CRMP\n\n"
        "Что входит в услугу:\n"
        "• замена, перерисовка и стилизация текстур (.txd) игровых объектов;\n"
        "• правка и адаптация 3D-моделей (.dff) и коллизии (.col) при необходимости;\n"
        "• изменение внешнего вида зданий и интерьеров маппинга под ваш проект.\n\n"
        "Формат выдачи: архив с готовыми цифровыми файлами моделей и текстур отправляется в Telegram.\n"
        "Порядок работы: после оплаты администратор свяжется с вами в чате для уточнения ТЗ и получения исходников.",
        10000,
        20,
    ),
    (
        "Private sborka (собирается по вашим предпочтениям)",
        "🧩 Индивидуальная визуальная сборка модификаций клиента SA-MP / CRMP под ваш запрос\n\n"
        "Что входит в услугу:\n"
        "• подбор, ретекстур и интеграция визуальных модов (текстуры карты, скины, транспорт, HUD/интерфейс, графика, звуки);\n"
        "• полная сборка или формат «самофикс» с проверкой стабильности и устранением конфликтов;\n"
        "• адаптация под стиль вашего проекта и характеристики ПК.\n\n"
        "Перед оплатой вы указываете подробное ТЗ. Указана базовая стоимость — "
        "при нестандартном объёме работ детали согласуются с администратором.\n"
        "Формат выдачи: готовый архив со сборкой (или ссылка на скачивание) и инструкция передаются в Telegram.",
        40000,
        30,
    ),
    (
        "PRIVATE BLOCK — 1 месяц",
        "📦 Доступ на 1 месяц в закрытый Telegram-канал с готовыми визуальными модами для SA-MP / CRMP\n\n"
        "Что входит в подписку:\n"
        "• библиотека готовых ретекстуров и 3D-моделей скинов;\n"
        "• готовые модели зданий, интерьеров и текстур-паки для маппинга;\n"
        "• элементы интерфейса, графические дополнения и готовые визуальные сборки;\n"
        "• регулярное пополнение канала новыми авторскими работами.\n\n"
        "Все материалы носят исключительно визуальный характер (3D-модели и текстуры) и не являются читами.\n"
        "Формат выдачи: автовыдача — сразу после оплаты бот автоматически отправит персональную одноразовую ссылку-приглашение в закрытый канал.",
        14900,
        40,
    ),
    (
        "PRIVATE BLOCK — 3 месяца",
        "📦 Доступ на 3 месяца в закрытый Telegram-канал с готовыми визуальными модами для SA-MP / CRMP\n\n"
        "Что входит в подписку:\n"
        "• библиотека готовых ретекстуров и 3D-моделей скинов;\n"
        "• готовые модели зданий, интерьеров и текстур-паки для маппинга;\n"
        "• элементы интерфейса, графические дополнения и готовые визуальные сборки;\n"
        "• регулярное пополнение канала новыми авторскими работами.\n\n"
        "Все материалы носят исключительно визуальный характер (3D-модели и текстуры) и не являются читами.\n"
        "Формат выдачи: автовыдача — сразу после оплаты бот автоматически отправит персональную одноразовую ссылку-приглашение в закрытый канал.",
        28900,
        50,
    ),
    (
        "PRIVATE BLOCK — 6 месяцев",
        "📦 Доступ на 6 месяцев в закрытый Telegram-канал с готовыми визуальными модами для SA-MP / CRMP\n\n"
        "Что входит в подписку:\n"
        "• библиотека готовых ретекстуров и 3D-моделей скинов;\n"
        "• готовые модели зданий, интерьеров и текстур-паки для маппинга;\n"
        "• элементы интерфейса, графические дополнения и готовые визуальные сборки;\n"
        "• регулярное пополнение канала новыми авторскими работами.\n\n"
        "Все материалы носят исключительно визуальный характер (3D-модели и текстуры) и не являются читами.\n"
        "Формат выдачи: автовыдача — сразу после оплаты бот автоматически отправит персональную одноразовую ссылку-приглашение в закрытый канал.",
        49900,
        60,
    ),
    (
        "PRIVATE BLOCK — навсегда",
        "📦 Бессрочный доступ в закрытый Telegram-канал с готовыми визуальными модами для SA-MP / CRMP\n\n"
        "Что входит в подписку:\n"
        "• постоянный доступ ко всей библиотеке готовых ретекстуров и 3D-моделей скинов;\n"
        "• готовые модели зданий, интерьеров и текстур-паки для маппинга;\n"
        "• элементы интерфейса, графические дополнения и готовые визуальные сборки;\n"
        "• доступ ко всем будущим обновлениям и новым авторским работам без продлений.\n\n"
        "Все материалы носят исключительно визуальный характер (3D-модели и текстуры) и не являются читами.\n"
        "Формат выдачи: автовыдача — сразу после оплаты бот автоматически отправит персональную одноразовую ссылку-приглашение в закрытый канал.",
        99900,
        70,
    ),
]

# Старые демо-товары — удаляются один раз при обновлении каталога.
LEGACY_PRODUCT_TITLES = (
    "Консультация",
    "Оформление под ключ",
    "Продвижение на 7 дней",
)
CATALOG_VERSION = "6"


def needs_note(title: str) -> int:
    return 1 if "sborka" in (title or "").lower() else 0


def auto_delivery_info(title: str) -> tuple[int, int | None]:
    """Определяет (auto_delivery, subscription_days) по названию товара."""
    low = (title or "").lower()
    if "private block" not in low:
        return 0, None
    if "навсегда" in low:
        return 1, None
    if "6 мес" in low:
        return 1, 180
    if "3 мес" in low:
        return 1, 90
    if "1 мес" in low:
        return 1, 30
    return 1, None


class Database:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._conn: aiosqlite.Connection | None = None
        self._lock = asyncio.Lock()

    # ── инфраструктура ──────────────────────────────────────────

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("База данных не подключена")
        return self._conn

    async def connect(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self._path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL")
        await self._conn.executescript(SCHEMA)
        await self._conn.commit()
        await self._ensure_columns()
        await self._sync_catalog()
        log.info("База данных подключена: %s", self._path)

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    async def _add_column_if_missing(self, table: str, column: str, ddl: str) -> None:
        cur = await self.conn.execute(f"PRAGMA table_info({table})")
        rows = await cur.fetchall()
        await cur.close()
        if column not in {row["name"] for row in rows}:
            await self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
            await self.conn.commit()
            log.info("Добавлена колонка %s.%s", table, column)

    async def _ensure_columns(self) -> None:
        """Мягкие миграции для баз, созданных предыдущими версиями."""
        await self._add_column_if_missing(
            "products", "requires_note", "INTEGER NOT NULL DEFAULT 0"
        )
        await self._add_column_if_missing(
            "products", "auto_delivery", "INTEGER NOT NULL DEFAULT 0"
        )
        await self._add_column_if_missing(
            "products", "subscription_days", "INTEGER"
        )
        await self._add_column_if_missing("products", "delivery_type", "TEXT")
        await self._add_column_if_missing("products", "delivery_file_id", "TEXT")
        await self._add_column_if_missing("products", "delivery_text", "TEXT")
        await self._add_column_if_missing("payments", "note", "TEXT")
        await self._add_column_if_missing("payments", "completed_at", "TEXT")

    async def _sync_catalog(self) -> None:
        """Один раз обновляет каталог до актуального списка товаров."""
        row = await self._fetchone(
            "SELECT value FROM meta WHERE key = 'catalog_version'"
        )
        if row and row["value"] == CATALOG_VERSION:
            return

        async with self._lock:
            if LEGACY_PRODUCT_TITLES:
                placeholders = ",".join("?" for _ in LEGACY_PRODUCT_TITLES)
                await self.conn.execute(
                    f"DELETE FROM products WHERE title IN ({placeholders})",
                    LEGACY_PRODUCT_TITLES,
                )

            for title, description, price, sort in CATALOG:
                auto_del, sub_days = auto_delivery_info(title)
                delivery_type = "private_channel" if auto_del else None
                cur = await self.conn.execute(
                    "SELECT id FROM products WHERE title = ?", (title,)
                )
                existing = await cur.fetchone()
                await cur.close()
                if existing:
                    # Обновляем описание и флаги встроенных товаров при смене версии каталога.
                    await self.conn.execute(
                        "UPDATE products SET description = ?, requires_note = ?, "
                        "auto_delivery = ?, subscription_days = ?, delivery_type = ? WHERE id = ?",
                        (
                            description,
                            needs_note(title),
                            auto_del,
                            sub_days,
                            delivery_type,
                            existing["id"],
                        ),
                    )
                    continue
                await self.conn.execute(
                    """
                    INSERT INTO products(
                        title, description, price, sort, requires_note,
                        auto_delivery, subscription_days, delivery_type
                    )
                    VALUES(?,?,?,?,?,?,?,?)
                    """,
                    (
                        title,
                        description,
                        price,
                        sort,
                        needs_note(title),
                        auto_del,
                        sub_days,
                        delivery_type,
                    ),
                )

            await self.conn.execute(
                """
                INSERT INTO meta(key, value) VALUES('catalog_version', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (CATALOG_VERSION,),
            )
            await self.conn.commit()
        log.info("Каталог обновлён (версия %s)", CATALOG_VERSION)

    async def _fetchone(self, sql: str, params: Sequence[Any] = ()) -> dict | None:
        cur = await self.conn.execute(sql, params)
        row = await cur.fetchone()
        await cur.close()
        return dict(row) if row else None

    async def _fetchall(self, sql: str, params: Sequence[Any] = ()) -> list[dict]:
        cur = await self.conn.execute(sql, params)
        rows = await cur.fetchall()
        await cur.close()
        return [dict(row) for row in rows]

    async def _execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        async with self._lock:
            cur = await self.conn.execute(sql, params)
            await self.conn.commit()
            last_id = cur.lastrowid or 0
            await cur.close()
            return last_id

    # ── пользователи ────────────────────────────────────────────

    async def upsert_user(
        self, user_id: int, username: str | None, first_name: str | None
    ) -> dict:
        now = now_iso()
        async with self._lock:
            await self.conn.execute(
                """
                INSERT INTO users(id, username, first_name, created_at, last_seen)
                VALUES(?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET
                    username = excluded.username,
                    first_name = excluded.first_name,
                    last_seen = excluded.last_seen
                """,
                (user_id, username, first_name, now, now),
            )
            await self.conn.commit()
        user = await self.get_user(user_id)
        if user is None:
            raise RuntimeError(f"Не удалось создать пользователя {user_id}")
        return user

    async def get_user(self, user_id: int) -> dict | None:
        return await self._fetchone("SELECT * FROM users WHERE id = ?", (user_id,))

    async def count_users(self) -> int:
        row = await self._fetchone("SELECT COUNT(*) AS c FROM users")
        return int(row["c"]) if row else 0

    async def list_all_user_ids(self) -> list[int]:
        rows = await self._fetchall("SELECT id FROM users ORDER BY id")
        return [int(row["id"]) for row in rows]

    async def add_balance(self, user_id: int, amount: int) -> None:
        await self._execute(
            "UPDATE users SET balance = balance + ? WHERE id = ?", (amount, user_id)
        )

    async def spend_balance(self, user_id: int, amount: int) -> bool:
        async with self._lock:
            cur = await self.conn.execute(
                "UPDATE users SET balance = balance - ? WHERE id = ? AND balance >= ?",
                (amount, user_id, amount),
            )
            await self.conn.commit()
            ok = cur.rowcount > 0
            await cur.close()
            return ok

    async def set_discount(self, user_id: int, percent: int) -> None:
        await self._execute(
            "UPDATE users SET discount_percent = ? WHERE id = ?", (int(percent), user_id)
        )

    async def restore_discount(self, user_id: int, percent: int) -> None:
        await self._execute(
            "UPDATE users SET discount_percent = MAX(discount_percent, ?) WHERE id = ?",
            (int(percent), user_id),
        )

    # ── вопросы ─────────────────────────────────────────────────

    async def create_question(self, user_id: int, text: str) -> int:
        return await self._execute(
            "INSERT INTO questions(user_id, text, created_at) VALUES(?,?,?)",
            (user_id, text, now_iso()),
        )

    async def get_question(self, question_id: int) -> dict | None:
        return await self._fetchone("SELECT * FROM questions WHERE id = ?", (question_id,))

    async def mark_question_answered(self, question_id: int, admin_id: int) -> None:
        await self._execute(
            "UPDATE questions SET status = 'answered', answered_by = ?, answered_at = ? WHERE id = ?",
            (admin_id, now_iso(), question_id),
        )

    async def count_open_questions(self) -> int:
        row = await self._fetchone("SELECT COUNT(*) AS c FROM questions WHERE status = 'open'")
        return int(row["c"]) if row else 0

    # ── товары ──────────────────────────────────────────────────

    async def list_active_products(self) -> list[dict]:
        return await self._fetchall(
            "SELECT * FROM products WHERE is_active = 1 ORDER BY sort, id"
        )

    async def list_all_products(self) -> list[dict]:
        return await self._fetchall("SELECT * FROM products ORDER BY sort, id")

    async def get_product(self, product_id: int) -> dict | None:
        return await self._fetchone("SELECT * FROM products WHERE id = ?", (product_id,))

    async def add_product(
        self,
        title: str,
        description: str,
        price: int,
        *,
        auto_delivery: bool | None = None,
        delivery_type: str | None = None,
        delivery_file_id: str | None = None,
        delivery_text: str | None = None,
    ) -> int:
        if auto_delivery is None:
            auto_del, sub_days = auto_delivery_info(title)
            if auto_del and not delivery_type:
                delivery_type = "private_channel"
        else:
            auto_del = 1 if auto_delivery else 0
            sub_days = None
        return await self._execute(
            """
            INSERT INTO products(
                title, description, price, requires_note, auto_delivery,
                subscription_days, delivery_type, delivery_file_id, delivery_text
            )
            VALUES(?,?,?,?,?,?,?,?,?)
            """,
            (
                title,
                description,
                price,
                needs_note(title),
                auto_del,
                sub_days,
                delivery_type,
                delivery_file_id,
                delivery_text,
            ),
        )

    async def deactivate_product(self, product_id: int) -> None:
        await self._execute("UPDATE products SET is_active = 0 WHERE id = ?", (product_id,))

    # ── платежи ─────────────────────────────────────────────────

    async def create_payment(
        self,
        *,
        user_id: int,
        kind: str,
        amount: int,
        provider: str,
        product_id: int | None = None,
        order_title: str | None = None,
        discount_percent: int = 0,
        status: str = "pending",
        paid_at: str | None = None,
        note: str | None = None,
    ) -> int:
        return await self._execute(
            """
            INSERT INTO payments(
                user_id, kind, product_id, order_title, amount,
                discount_percent, provider, status, created_at, paid_at, note
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                user_id,
                kind,
                product_id,
                order_title,
                amount,
                discount_percent,
                provider,
                status,
                now_iso(),
                paid_at,
                note,
            ),
        )

    async def get_payment(self, payment_id: int) -> dict | None:
        return await self._fetchone("SELECT * FROM payments WHERE id = ?", (payment_id,))

    async def set_payment_provider_id(self, payment_id: int, provider_id: str) -> None:
        await self._execute(
            "UPDATE payments SET provider_id = ? WHERE id = ?", (provider_id, payment_id)
        )

    async def mark_payment_status(self, payment_id: int, status: str) -> bool:
        async with self._lock:
            if status == "succeeded":
                cur = await self.conn.execute(
                    "UPDATE payments SET status = ?, paid_at = ? WHERE id = ? AND status = 'pending'",
                    (status, now_iso(), payment_id),
                )
            else:
                cur = await self.conn.execute(
                    "UPDATE payments SET status = ? WHERE id = ? AND status = 'pending'",
                    (status, payment_id),
                )
            await self.conn.commit()
            ok = cur.rowcount > 0
            await cur.close()
            return ok

    async def list_pending_payments(self) -> list[dict]:
        return await self._fetchall("SELECT * FROM payments WHERE status = 'pending'")

    async def count_user_paid(self, user_id: int) -> int:
        row = await self._fetchone(
            "SELECT COUNT(*) AS c FROM payments WHERE user_id = ? AND status = 'succeeded'",
            (user_id,),
        )
        return int(row["c"]) if row else 0

    async def count_paid_payments(self) -> int:
        row = await self._fetchone(
            "SELECT COUNT(*) AS c FROM payments WHERE status = 'succeeded'"
        )
        return int(row["c"]) if row else 0

    async def sum_paid(self) -> int:
        row = await self._fetchone(
            "SELECT COALESCE(SUM(amount), 0) AS s FROM payments WHERE status = 'succeeded'"
        )
        return int(row["s"]) if row else 0

    async def mark_payment_completed(self, payment_id: int) -> bool:
        async with self._lock:
            cur = await self.conn.execute(
                "UPDATE payments SET completed_at = ? "
                "WHERE id = ? AND status = 'succeeded' AND completed_at IS NULL",
                (now_iso(), payment_id),
            )
            await self.conn.commit()
            ok = cur.rowcount > 0
            await cur.close()
            return ok

    async def list_user_reviewable_payments(self, user_id: int) -> list[dict]:
        return await self._fetchall(
            """
            SELECT p.*
            FROM payments p
            LEFT JOIN reviews r ON r.payment_id = p.id
            WHERE p.user_id = ?
              AND p.kind = 'product'
              AND p.status = 'succeeded'
              AND p.completed_at IS NOT NULL
              AND r.id IS NULL
            ORDER BY p.completed_at DESC
            LIMIT 10
            """,
            (user_id,),
        )

    # ── отзывы ──────────────────────────────────────────────────

    async def get_review_by_payment(self, payment_id: int) -> dict | None:
        return await self._fetchone(
            "SELECT * FROM reviews WHERE payment_id = ?", (payment_id,)
        )

    async def create_review(
        self,
        *,
        payment_id: int,
        user_id: int,
        product_title: str,
        rating: int,
        text: str,
    ) -> int:
        return await self._execute(
            """
            INSERT INTO reviews(payment_id, user_id, product_title, rating, text, created_at)
            VALUES(?,?,?,?,?,?)
            """,
            (payment_id, user_id, product_title, int(rating), text, now_iso()),
        )

    async def count_reviews(self) -> int:
        row = await self._fetchone("SELECT COUNT(*) AS c FROM reviews")
        return int(row["c"]) if row else 0

    # ── подписки (PRIVATE BLOCK) ────────────────────────────────

    async def get_active_subscription(self, user_id: int) -> dict | None:
        return await self._fetchone(
            """
            SELECT * FROM subscriptions
            WHERE user_id = ? AND status = 'active'
            ORDER BY id DESC LIMIT 1
            """,
            (user_id,),
        )

    async def create_subscription(
        self,
        *,
        user_id: int,
        payment_id: int,
        product_id: int | None,
        channel_id: str,
        invite_link: str | None,
        started_at: str,
        expires_at: str | None,
    ) -> int:
        async with self._lock:
            # Переводим предыдущие активные подписки пользователя в 'replaced', чтобы актуальна была одна запись.
            await self.conn.execute(
                "UPDATE subscriptions SET status = 'replaced' WHERE user_id = ? AND status = 'active'",
                (user_id,),
            )
            cur = await self.conn.execute(
                """
                INSERT INTO subscriptions(
                    user_id, payment_id, product_id, channel_id,
                    invite_link, started_at, expires_at, status, created_at
                ) VALUES(?,?,?,?,?,?,?,?,?)
                """,
                (
                    user_id,
                    payment_id,
                    product_id,
                    str(channel_id),
                    invite_link,
                    started_at,
                    expires_at,
                    "active",
                    now_iso(),
                ),
            )
            await self.conn.commit()
            last_id = cur.lastrowid or 0
            await cur.close()
            return last_id

    async def list_expired_subscriptions(self, current_iso: str) -> list[dict]:
        return await self._fetchall(
            """
            SELECT * FROM subscriptions
            WHERE status = 'active' AND expires_at IS NOT NULL AND expires_at <= ?
            """,
            (current_iso,),
        )

    async def mark_subscription_expired(self, sub_id: int) -> None:
        await self._execute(
            "UPDATE subscriptions SET status = 'expired' WHERE id = ?", (sub_id,)
        )

    # ── промокоды ───────────────────────────────────────────────

    async def create_promo(
        self,
        *,
        code: str,
        ptype: str,
        value: int,
        max_activations: int,
        expires_at: str | None,
        created_by: int | None,
    ) -> int:
        return await self._execute(
            """
            INSERT INTO promo_codes(code, type, value, max_activations, expires_at, created_by, created_at)
            VALUES(?,?,?,?,?,?,?)
            """,
            (code, ptype, value, max_activations, expires_at, created_by, now_iso()),
        )

    async def promo_by_code(self, code: str) -> dict | None:
        return await self._fetchone(
            "SELECT * FROM promo_codes WHERE code = ? COLLATE NOCASE", (code,)
        )

    async def get_promo(self, promo_id: int) -> dict | None:
        return await self._fetchone("SELECT * FROM promo_codes WHERE id = ?", (promo_id,))

    async def list_promos(self, limit: int = 20) -> list[dict]:
        return await self._fetchall(
            "SELECT * FROM promo_codes ORDER BY id DESC LIMIT ?", (limit,)
        )

    async def count_promos(self) -> int:
        row = await self._fetchone("SELECT COUNT(*) AS c FROM promo_codes")
        return int(row["c"]) if row else 0

    async def add_user_promo(self, user_id: int, promo_id: int) -> str:
        async with self._lock:
            cur = await self.conn.execute(
                "SELECT id FROM user_promos WHERE user_id = ? AND promo_id = ?",
                (user_id, promo_id),
            )
            exists = await cur.fetchone()
            await cur.close()
            if exists:
                return "exists"
            await self.conn.execute(
                "INSERT INTO user_promos(user_id, promo_id, saved_at) VALUES(?,?,?)",
                (user_id, promo_id, now_iso()),
            )
            await self.conn.commit()
            return "saved"

    async def list_user_promos(self, user_id: int) -> list[dict]:
        return await self._fetchall(
            """
            SELECT up.id AS entry_id, up.status AS entry_status, up.saved_at, up.activated_at,
                   p.id AS promo_id, p.code, p.type, p.value, p.max_activations,
                   p.activations, p.expires_at, p.is_active
            FROM user_promos up
            JOIN promo_codes p ON p.id = up.promo_id
            WHERE up.user_id = ?
            ORDER BY up.id DESC
            """,
            (user_id,),
        )

    async def activate_promo(
        self, entry_id: int, user_id: int
    ) -> tuple[str, dict | None]:
        """Возвращает (статус, промокод). Статусы: ok / not_found / already / inactive / expired / limit."""
        async with self._lock:
            cur = await self.conn.execute(
                """
                SELECT up.id AS entry_id, up.status AS entry_status,
                       p.id AS promo_id, p.code, p.type, p.value,
                       p.max_activations, p.activations, p.expires_at, p.is_active
                FROM user_promos up
                JOIN promo_codes p ON p.id = up.promo_id
                WHERE up.id = ? AND up.user_id = ?
                """,
                (entry_id, user_id),
            )
            row = await cur.fetchone()
            await cur.close()
            if not row:
                return "not_found", None

            promo = dict(row)
            if promo["entry_status"] != "saved":
                return "already", promo
            if not promo["is_active"]:
                return "inactive", promo
            if promo["expires_at"]:
                from app.utils import promo_expired

                if promo_expired(promo["expires_at"]):
                    return "expired", promo
            if promo["max_activations"] > 0 and promo["activations"] >= promo["max_activations"]:
                return "limit", promo

            if promo["type"] == "balance":
                await self.conn.execute(
                    "UPDATE users SET balance = balance + ? WHERE id = ?",
                    (promo["value"], user_id),
                )
            else:
                await self.conn.execute(
                    "UPDATE users SET discount_percent = MAX(discount_percent, ?) WHERE id = ?",
                    (promo["value"], user_id),
                )

            await self.conn.execute(
                "UPDATE promo_codes SET activations = activations + 1 WHERE id = ?",
                (promo["promo_id"],),
            )
            await self.conn.execute(
                "UPDATE user_promos SET status = 'activated', activated_at = ? WHERE id = ?",
                (now_iso(), entry_id),
            )
            await self.conn.commit()
            return "ok", promo


db = Database(config.db_path)

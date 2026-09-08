import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta

from .config import get_settings

BEIJING_TZ = timezone(timedelta(hours=8))


def beijing_today_str() -> str:
    return datetime.now(BEIJING_TZ).strftime("%Y-%m-%d")


def init_db():
    with get_conn() as conn:
        existing_cols = {
            row["name"] for row in conn.execute("PRAGMA table_info(daily_slot)").fetchall()
        }
        # This table only ever holds today's transient order-slot bookkeeping (Binance
        # itself is the source of truth for real positions/orders), so when the schema
        # changes -- e.g. adding "network" to the primary key for mainnet/testnet
        # support -- it's simplest and safest to just drop and recreate rather than
        # migrate rows in place.
        if existing_cols and "network" not in existing_cols:
            conn.execute("DROP TABLE daily_slot")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS daily_slot (
                trade_date TEXT NOT NULL,
                network TEXT NOT NULL,         -- mainnet or testnet
                symbol TEXT NOT NULL,
                side TEXT NOT NULL,
                status TEXT NOT NULL,          -- PENDING, FILLED, CLOSED, CANCELLED
                entry_order_id INTEGER,
                sl_order_id INTEGER,
                tp_order_id INTEGER,
                stop_loss_price REAL,
                take_profit_price REAL,
                quantity REAL,
                entry_price REAL,
                created_at TEXT,
                updated_at TEXT,
                PRIMARY KEY (trade_date, network)
            )
            """
        )
        conn.commit()


@contextmanager
def get_conn():
    settings = get_settings()
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def get_today_slot(network: str) -> sqlite3.Row | None:
    today = beijing_today_str()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM daily_slot WHERE trade_date = ? AND network = ?", (today, network)
        ).fetchone()
        return row


def create_slot(network: str, symbol: str, side: str, entry_order_id: int, stop_loss_price: float,
                 take_profit_price: float, quantity: float):
    today = beijing_today_str()
    now = datetime.now(BEIJING_TZ).isoformat()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO daily_slot
                (trade_date, network, symbol, side, status, entry_order_id, stop_loss_price,
                 take_profit_price, quantity, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'PENDING', ?, ?, ?, ?, ?, ?)
            ON CONFLICT(trade_date, network) DO UPDATE SET
                symbol=excluded.symbol, side=excluded.side, status='PENDING',
                entry_order_id=excluded.entry_order_id, sl_order_id=NULL, tp_order_id=NULL,
                stop_loss_price=excluded.stop_loss_price, take_profit_price=excluded.take_profit_price,
                quantity=excluded.quantity, entry_price=NULL, updated_at=excluded.updated_at
            """,
            (today, network, symbol, side, entry_order_id, stop_loss_price, take_profit_price,
             quantity, now, now),
        )
        conn.commit()


def update_slot(network: str, **fields):
    today = beijing_today_str()
    now = datetime.now(BEIJING_TZ).isoformat()
    fields["updated_at"] = now
    set_clause = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [today, network]
    with get_conn() as conn:
        conn.execute(
            f"UPDATE daily_slot SET {set_clause} WHERE trade_date = ? AND network = ?", values
        )
        conn.commit()


def clear_slot_for_retry(network: str):
    """Called after a pending entry order is cancelled: frees today's slot for re-placing."""
    today = beijing_today_str()
    with get_conn() as conn:
        conn.execute(
            "DELETE FROM daily_slot WHERE trade_date = ? AND network = ? AND status = 'PENDING'",
            (today, network),
        )
        conn.commit()

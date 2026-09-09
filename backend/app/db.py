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
        # changes -- e.g. adding "trade_count"/"close_reason" for the two-trades-a-day
        # rule -- it's simplest and safest to just drop and recreate rather than
        # migrate rows in place.
        if existing_cols and "trade_count" not in existing_cols:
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
                filled_at TEXT,
                -- How many positions have actually been opened (filled) today, 0-2.
                -- A trade that's placed but cancelled before filling never counts.
                trade_count INTEGER NOT NULL DEFAULT 0,
                -- Why the most recently *closed* trade ended: TAKE_PROFIT, STOP_LOSS,
                -- MANUAL, or UNKNOWN. TAKE_PROFIT ends the trading day immediately
                -- even with only 1 of 2 trades used; STOP_LOSS/MANUAL/UNKNOWN allow a
                -- second trade (still capped at trade_count 2 total).
                close_reason TEXT,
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
    """Called when placing a new entry order -- the first of the day, or a second
    one after the first closed via STOP_LOSS/MANUAL/UNKNOWN. trade_count and
    close_reason are deliberately left untouched on conflict: they track the day's
    history across attempts, not just the current one."""
    today = beijing_today_str()
    now = datetime.now(BEIJING_TZ).isoformat()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO daily_slot
                (trade_date, network, symbol, side, status, entry_order_id, stop_loss_price,
                 take_profit_price, quantity, trade_count, close_reason, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'PENDING', ?, ?, ?, ?, 0, NULL, ?, ?)
            ON CONFLICT(trade_date, network) DO UPDATE SET
                symbol=excluded.symbol, side=excluded.side, status='PENDING',
                entry_order_id=excluded.entry_order_id, sl_order_id=NULL, tp_order_id=NULL,
                stop_loss_price=excluded.stop_loss_price, take_profit_price=excluded.take_profit_price,
                quantity=excluded.quantity, entry_price=NULL, filled_at=NULL, close_reason=NULL,
                updated_at=excluded.updated_at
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


def abandon_pending(network: str):
    """Called when a PENDING entry order never fills (user cancelled it, or Binance
    itself rejected/expired it). If this was the day's first attempt (trade_count
    still 0), wipe the row entirely so the day looks blank again -- matches the old
    behavior. If a trade already completed earlier today (trade_count >= 1), keep
    that trade's count/close_reason intact and just clear the abandoned attempt's
    fields, so the two-trades-a-day gate still sees the day's real history."""
    today = beijing_today_str()
    now = datetime.now(BEIJING_TZ).isoformat()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT trade_count FROM daily_slot WHERE trade_date = ? AND network = ? AND status = 'PENDING'",
            (today, network),
        ).fetchone()
        if row is None:
            return
        if row["trade_count"] == 0:
            conn.execute(
                "DELETE FROM daily_slot WHERE trade_date = ? AND network = ? AND status = 'PENDING'",
                (today, network),
            )
        else:
            conn.execute(
                """
                UPDATE daily_slot SET
                    status = 'CLOSED', entry_order_id = NULL, sl_order_id = NULL, tp_order_id = NULL,
                    stop_loss_price = NULL, take_profit_price = NULL, quantity = NULL,
                    entry_price = NULL, filled_at = NULL, updated_at = ?
                WHERE trade_date = ? AND network = ? AND status = 'PENDING'
                """,
                (now, today, network),
            )
        conn.commit()

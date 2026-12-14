import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta

from .config import get_settings

BEIJING_TZ = timezone(timedelta(hours=8))


def beijing_today_str() -> str:
    return datetime.now(BEIJING_TZ).strftime("%Y-%m-%d")


def init_db():
    with get_conn() as conn:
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
                order_price REAL,   -- the LIMIT price requested, if any (null for MARKET)
                entry_price REAL,   -- the actual average fill price, once filled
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

        # This table holds today's live order-slot bookkeeping (entry/SL/TP order
        # ids for an order that may currently be open on the exchange), so schema
        # changes must be additive -- ALTER TABLE ADD COLUMN, never drop-and-recreate
        # -- or a deploy could wipe the record of a real pending order/position mid-day.
        existing_cols = {row["name"] for row in conn.execute("PRAGMA table_info(daily_slot)").fetchall()}
        migrations = {
            "order_price": "ALTER TABLE daily_slot ADD COLUMN order_price REAL",
            "filled_at": "ALTER TABLE daily_slot ADD COLUMN filled_at TEXT",
            "trade_count": "ALTER TABLE daily_slot ADD COLUMN trade_count INTEGER NOT NULL DEFAULT 0",
            "close_reason": "ALTER TABLE daily_slot ADD COLUMN close_reason TEXT",
        }
        for column, ddl in migrations.items():
            if column not in existing_cols:
                conn.execute(ddl)

        # A previous cross-day rollover implementation copied an overnight
        # position into the closing day, reusing the same Binance entry order ID.
        # An exchange order can only represent one entry, so retain its first
        # (placement-day) row and discard any later duplicate bookkeeping rows.
        conn.execute(
            """
            DELETE FROM daily_slot
            WHERE entry_order_id IS NOT NULL
              AND rowid NOT IN (
                  SELECT MIN(rowid)
                  FROM daily_slot
                  WHERE entry_order_id IS NOT NULL
                  GROUP BY network, entry_order_id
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


def get_slot_for_date(network: str, trade_date: str) -> sqlite3.Row | None:
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM daily_slot WHERE trade_date = ? AND network = ?",
            (trade_date, network),
        ).fetchone()


def get_latest_active_slot(network: str) -> sqlite3.Row | None:
    with get_conn() as conn:
        return conn.execute(
            """SELECT * FROM daily_slot
               WHERE network = ? AND status IN ('PENDING', 'FILLED')
               ORDER BY trade_date DESC LIMIT 1""",
            (network,),
        ).fetchone()


def get_latest_filled_slot_before_today(network: str) -> sqlite3.Row | None:
    today = beijing_today_str()
    with get_conn() as conn:
        return conn.execute(
            """SELECT * FROM daily_slot
               WHERE trade_date < ? AND network = ? AND status = 'FILLED'
               ORDER BY trade_date DESC LIMIT 1""",
            (today, network),
        ).fetchone()


def get_latest_slot_before_today(network: str) -> sqlite3.Row | None:
    today = beijing_today_str()
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM daily_slot WHERE trade_date < ? AND network = ? ORDER BY trade_date DESC LIMIT 1",
            (today, network),
        ).fetchone()


def close_slot_for_date(network: str, trade_date: str, close_reason: str):
    """Persist a close reason on the date the entry order was placed."""
    now = datetime.now(BEIJING_TZ).isoformat()
    with get_conn() as conn:
        conn.execute(
            "UPDATE daily_slot SET status = 'CLOSED', close_reason = ?, updated_at = ? "
            "WHERE trade_date = ? AND network = ? AND status = 'FILLED'",
            (close_reason, now, trade_date, network),
        )
        conn.commit()


def create_slot(network: str, symbol: str, side: str, entry_order_id: int, stop_loss_price: float,
                 take_profit_price: float, quantity: float, order_price: float | None = None):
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
                 take_profit_price, quantity, order_price, trade_count, close_reason, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'PENDING', ?, ?, ?, ?, ?, 0, NULL, ?, ?)
            ON CONFLICT(trade_date, network) DO UPDATE SET
                symbol=excluded.symbol, side=excluded.side, status='PENDING',
                entry_order_id=excluded.entry_order_id, sl_order_id=NULL, tp_order_id=NULL,
                stop_loss_price=excluded.stop_loss_price, take_profit_price=excluded.take_profit_price,
                quantity=excluded.quantity, order_price=excluded.order_price, entry_price=NULL,
                filled_at=NULL, close_reason=NULL, updated_at=excluded.updated_at
            """,
            (today, network, symbol, side, entry_order_id, stop_loss_price, take_profit_price,
             quantity, order_price, now, now),
        )
        conn.commit()


def upsert_slot_from_exchange(slot: dict) -> bool:
    """Materialize a slot reconstructed from Binance on another app instance.

    Keep the larger daily count if this SQLite file already has history for the
    same date. Never replace a different active entry on that date.
    """
    now = datetime.now(BEIJING_TZ).isoformat()
    fields = (
        "trade_date", "network", "symbol", "side", "status", "entry_order_id",
        "sl_order_id", "tp_order_id", "stop_loss_price", "take_profit_price",
        "quantity", "order_price", "entry_price", "filled_at", "trade_count",
        "close_reason", "created_at",
    )
    values = {key: slot.get(key) for key in fields}
    values["updated_at"] = now
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT entry_order_id, status, trade_count FROM daily_slot WHERE trade_date = ? AND network = ?",
            (values["trade_date"], values["network"]),
        ).fetchone()
        if (existing and existing["status"] in ("PENDING", "FILLED")
                and str(existing["entry_order_id"]) != str(values["entry_order_id"])):
            return False
        if existing:
            values["trade_count"] = max(values["trade_count"] or 0, existing["trade_count"] or 0)
        columns = ", ".join(fields + ("updated_at",))
        placeholders = ", ".join("?" for _ in fields + ("updated_at",))
        updates = ", ".join(
            f"{key} = excluded.{key}" for key in fields if key not in ("trade_date", "network", "trade_count", "created_at")
        )
        updates += ", trade_count = MAX(daily_slot.trade_count, excluded.trade_count)"
        updates += ", updated_at = excluded.updated_at"
        conn.execute(
            f"INSERT INTO daily_slot ({columns}) VALUES ({placeholders}) "
            f"ON CONFLICT(trade_date, network) DO UPDATE SET {updates}",
            [values[key] for key in fields + ("updated_at",)],
        )
        conn.commit()
    return True


def update_slot_for_date(network: str, trade_date: str, **fields):
    now = datetime.now(BEIJING_TZ).isoformat()
    fields["updated_at"] = now
    set_clause = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [trade_date, network]
    with get_conn() as conn:
        conn.execute(
            f"UPDATE daily_slot SET {set_clause} WHERE trade_date = ? AND network = ?", values
        )
        conn.commit()


def update_slot(network: str, **fields):
    update_slot_for_date(network, beijing_today_str(), **fields)


def abandon_pending_for_date(network: str, trade_date: str):
    """Called when a PENDING entry order never fills (user cancelled it, or Binance
    itself rejected/expired it). If this was the day's first attempt (trade_count
    still 0), wipe the row entirely so the day looks blank again -- matches the old
    behavior. If a trade already completed earlier today (trade_count >= 1), keep
    that trade's count/close_reason intact and just clear the abandoned attempt's
    fields, so the two-trades-a-day gate still sees the day's real history."""
    now = datetime.now(BEIJING_TZ).isoformat()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT trade_count FROM daily_slot WHERE trade_date = ? AND network = ? AND status = 'PENDING'",
            (trade_date, network),
        ).fetchone()
        if row is None:
            return
        if row["trade_count"] == 0:
            conn.execute(
                "DELETE FROM daily_slot WHERE trade_date = ? AND network = ? AND status = 'PENDING'",
                (trade_date, network),
            )
        else:
            conn.execute(
                """
                UPDATE daily_slot SET
                    status = 'CLOSED', entry_order_id = NULL, sl_order_id = NULL, tp_order_id = NULL,
                    stop_loss_price = NULL, take_profit_price = NULL, quantity = NULL, order_price = NULL,
                    entry_price = NULL, filled_at = NULL, updated_at = ?
                WHERE trade_date = ? AND network = ? AND status = 'PENDING'
                """,
                (now, trade_date, network),
            )
        conn.commit()


def abandon_pending(network: str):
    abandon_pending_for_date(network, beijing_today_str())

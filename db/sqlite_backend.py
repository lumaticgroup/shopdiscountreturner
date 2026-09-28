"""
SQLite backend. Public functions match the facade in db/__init__.py so a
swap to Turso (libsql) later is drop-in — only this file changes.
"""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

import config

SCHEMA_PATH = Path(__file__).parent / "schema.sql"


@contextmanager
def _conn():
    c = sqlite3.connect(config.DB_PATH, timeout=30.0)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    try:
        yield c
        c.commit()
    finally:
        c.close()


def _migrate_language_column() -> None:
    with _conn() as c:
        cols = [r["name"] for r in c.execute("PRAGMA table_info(user_prefs)").fetchall()]
        if cols and "language_pref" not in cols:
            c.execute("ALTER TABLE user_prefs ADD COLUMN language_pref TEXT NOT NULL DEFAULT 'fa'")


def _migrate_subscription_columns() -> None:
    with _conn() as c:
        cols = {r["name"] for r in c.execute("PRAGMA table_info(user_configs)").fetchall()}
        if not cols:
            return
        if "username" not in cols:
            c.execute("ALTER TABLE user_configs ADD COLUMN username TEXT")
        if "first_name" not in cols:
            c.execute("ALTER TABLE user_configs ADD COLUMN first_name TEXT")
        if "subscription_status" not in cols:
            c.execute("ALTER TABLE user_configs ADD COLUMN subscription_status TEXT NOT NULL DEFAULT 'none'")
        if "subscription_expires_at" not in cols:
            c.execute("ALTER TABLE user_configs ADD COLUMN subscription_expires_at TEXT")
        if "trial_used" not in cols:
            c.execute("ALTER TABLE user_configs ADD COLUMN trial_used INTEGER NOT NULL DEFAULT 0")
        if "currency_pref" not in cols:
            c.execute("ALTER TABLE user_configs ADD COLUMN currency_pref TEXT")
        if "payment_requested_at" not in cols:
            c.execute("ALTER TABLE user_configs ADD COLUMN payment_requested_at TEXT")
        c.execute("CREATE INDEX IF NOT EXISTS idx_user_configs_username ON user_configs(username)")


def _migrate_user_product_seen_table() -> None:
    with _conn() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS user_product_seen (
                chat_id INTEGER NOT NULL REFERENCES user_configs(chat_id) ON DELETE CASCADE,
                storefront TEXT NOT NULL,
                product_id TEXT NOT NULL,
                is_seen INTEGER NOT NULL DEFAULT 1,
                last_discount_pct INTEGER NOT NULL,
                seen_at TEXT NOT NULL,
                price REAL,
                message_id INTEGER,
                PRIMARY KEY (chat_id, storefront, product_id)
            )
        """)
        c.execute("CREATE INDEX IF NOT EXISTS idx_user_product_seen_lookup ON user_product_seen(chat_id, storefront, product_id)")
        try:
            c.execute("""
                INSERT OR IGNORE INTO user_product_seen (chat_id, storefront, product_id, is_seen, last_discount_pct, seen_at, price, message_id)
                SELECT chat_id, storefront, product_id, 1, discount_pct, posted_at, price, message_id
                FROM user_channel_posts
            """)
        except Exception:
            pass


def init_db() -> None:
    with _conn() as c:
        c.execute("PRAGMA journal_mode = WAL")
        c.executescript(SCHEMA_PATH.read_text())
    _migrate_legacy_storefronts()
    _migrate_language_column()
    _migrate_subscription_columns()
    _migrate_user_product_seen_table()
    sync_storefronts()



# Pre-multi-store storefront codes → namespaced codes. Old DBs carry the
# short codes in every storefront-keyed table; rewrite them once on startup.
_LEGACY_STOREFRONT_CODES = {"tr": "trendyol_tr", "gulf": "trendyol_uae"}

_STOREFRONT_COLUMNS = (
    ("categories", "storefront"),
    ("products", "storefront"),
    ("price_history", "storefront"),
    ("channel_posts", "storefront"),
    ("subscribers", "storefront_pref"),
    ("user_prefs", "storefront_pref"),
)


def _migrate_legacy_storefronts() -> None:
    """
    One-shot rewrite of legacy codes across all storefront-keyed tables.
    Runs on a dedicated FK-OFF connection because parent (`storefronts`) and
    child rows change in one pass. `UPDATE OR IGNORE` + delete-leftovers
    keeps it idempotent even if a row already exists under the new code.
    """
    c = sqlite3.connect(config.DB_PATH)
    try:
        present = {
            r[0] for r in c.execute("SELECT code FROM storefronts").fetchall()
        }
        if not (present & set(_LEGACY_STOREFRONT_CODES)):
            return
        for old, new in _LEGACY_STOREFRONT_CODES.items():
            for table, col in _STOREFRONT_COLUMNS:
                c.execute(
                    f"UPDATE OR IGNORE {table} SET {col} = ? WHERE {col} = ?",
                    (new, old),
                )
                c.execute(f"DELETE FROM {table} WHERE {col} = ?", (old,))
            c.execute("DELETE FROM storefronts WHERE code = ?", (old,))
        c.commit()
    finally:
        c.close()


def sync_storefronts() -> None:
    """
    Upsert one `storefronts` row per registry storefront so the FK target
    exists for every store's products/categories — static stores at
    init_db(), dynamic ones again after refresh_dynamic_stores().
    """
    from scraper.stores import all_storefronts  # local import: db loads first

    with _conn() as c:
        for sf in all_storefronts():
            c.execute(
                """INSERT INTO storefronts (code, base_url, currency, display_name)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(code) DO UPDATE SET
                       base_url = excluded.base_url,
                       currency = excluded.currency,
                       display_name = excluded.display_name""",
                (sf.code, getattr(sf, "base_url", ""), sf.currency, sf.display_name),
            )


# ---------- Categories ----------

def upsert_category(
    storefront: str,
    name: str,
    slug: str,
    breadcrumb: str,
    depth: int,
    parent_id: Optional[int],
) -> int:
    with _conn() as c:
        row = c.execute(
            "SELECT id FROM categories WHERE storefront = ? AND breadcrumb = ?",
            (storefront, breadcrumb),
        ).fetchone()
        if row:
            return row["id"]
        cur = c.execute(
            """INSERT INTO categories (storefront, parent_id, name, slug, breadcrumb, depth)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (storefront, parent_id, name, slug, breadcrumb, depth),
        )
        return cur.lastrowid


def list_top_categories(storefront: str) -> list[dict]:
    with _conn() as c:
        rows = c.execute(
            """SELECT c.id, c.name, c.breadcrumb,
                      (SELECT COUNT(*) FROM products p
                        WHERE p.category_id IN (
                            WITH RECURSIVE sub(id) AS (
                                SELECT c.id
                                UNION ALL
                                SELECT cc.id FROM categories cc JOIN sub ON cc.parent_id = sub.id
                            )
                            SELECT id FROM sub
                        ) AND p.discount_pct > 0) AS product_count
               FROM categories c
               WHERE c.storefront = ? AND c.depth = 0
               ORDER BY c.name""",
            (storefront,),
        ).fetchall()
        return [dict(r) for r in rows]


def list_child_categories(parent_id: int) -> list[dict]:
    with _conn() as c:
        rows = c.execute(
            "SELECT id, name, breadcrumb FROM categories WHERE parent_id = ? ORDER BY name",
            (parent_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_category(category_id: int) -> Optional[dict]:
    with _conn() as c:
        r = c.execute(
            "SELECT id, name, breadcrumb, parent_id, storefront FROM categories WHERE id = ?",
            (category_id,),
        ).fetchone()
        return dict(r) if r else None


# ---------- Products ----------

def upsert_products(products: list) -> None:
    """Upsert products; append to price_history only when price/discount changed."""
    if not products:
        return
    now = datetime.now(timezone.utc).isoformat()
    today = now[:10]
    with _conn() as c:
        for p in products:
            prev = c.execute(
                "SELECT price, discount_pct FROM products WHERE storefront = ? AND product_id = ?",
                (p.storefront, p.product_id),
            ).fetchone()
            c.execute(
                """INSERT INTO products
                       (product_id, storefront, name, brand, url, image_url,
                        price, original_price, discount_pct, currency,
                        category_id, is_outlet, first_seen, last_seen)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(storefront, product_id) DO UPDATE SET
                       name=excluded.name,
                       brand=excluded.brand,
                       url=excluded.url,
                       image_url=excluded.image_url,
                       price=excluded.price,
                       original_price=excluded.original_price,
                       discount_pct=excluded.discount_pct,
                       category_id=excluded.category_id,
                       is_outlet=excluded.is_outlet,
                       last_seen=excluded.last_seen""",
                (
                    p.product_id, p.storefront, p.name, p.brand, p.url, p.image_url,
                    p.price, p.original_price, p.discount_pct, p.currency,
                    p.category_id, 1 if p.is_outlet else 0, now, now,
                ),
            )
            changed = (
                prev is None
                or prev["price"] != p.price
                or prev["discount_pct"] != p.discount_pct
            )
            if changed:
                c.execute(
                    """INSERT OR IGNORE INTO price_history
                           (storefront, product_id, snapshot_date, price, discount_pct)
                       VALUES (?, ?, ?, ?, ?)""",
                    (p.storefront, p.product_id, today, p.price, p.discount_pct),
                )


def _rows_to_products(rows) -> list[dict]:
    return [dict(r) for r in rows]


def top_discounts(storefront: str, limit: int = 20, outlet_only: bool = False) -> list[dict]:
    q = """SELECT p.*, c.breadcrumb AS category_breadcrumb
             FROM products p
             LEFT JOIN categories c ON c.id = p.category_id
            WHERE p.storefront = ? AND p.discount_pct > 0"""
    params: list = [storefront]
    if outlet_only:
        q += " AND p.is_outlet = 1"
    q += " ORDER BY p.discount_pct DESC, p.last_seen DESC LIMIT ?"
    params.append(limit)
    with _conn() as c:
        return _rows_to_products(c.execute(q, params).fetchall())


def products_in_category(category_id: int, offset: int = 0, limit: int = 10) -> list[dict]:
    with _conn() as c:
        rows = c.execute(
            """WITH RECURSIVE sub(id) AS (
                    SELECT ?
                    UNION ALL
                    SELECT c.id FROM categories c JOIN sub ON c.parent_id = sub.id
               )
               SELECT p.*, cat.breadcrumb AS category_breadcrumb
                 FROM products p
                 LEFT JOIN categories cat ON cat.id = p.category_id
                WHERE p.category_id IN (SELECT id FROM sub) AND p.discount_pct > 0
                ORDER BY p.discount_pct DESC LIMIT ? OFFSET ?""",
            (category_id, limit, offset),
        ).fetchall()
        return _rows_to_products(rows)


def count_products_in_category(category_id: int) -> int:
    with _conn() as c:
        r = c.execute(
            """WITH RECURSIVE sub(id) AS (
                    SELECT ?
                    UNION ALL
                    SELECT c.id FROM categories c JOIN sub ON c.parent_id = sub.id
               )
               SELECT COUNT(*) AS n FROM products
                WHERE category_id IN (SELECT id FROM sub) AND discount_pct > 0""",
            (category_id,),
        ).fetchone()
        return r["n"]


def search_products(storefront: str, term: str, limit: int = 20) -> list[dict]:
    like = f"%{term.lower()}%"
    with _conn() as c:
        rows = c.execute(
            """SELECT p.*, c.breadcrumb AS category_breadcrumb
                 FROM products p
                 LEFT JOIN categories c ON c.id = p.category_id
                WHERE p.storefront = ? AND p.discount_pct > 0
                  AND (LOWER(p.name) LIKE ? OR LOWER(p.brand) LIKE ?)
                ORDER BY p.discount_pct DESC LIMIT ?""",
            (storefront, like, like, limit),
        ).fetchall()
        return _rows_to_products(rows)


# ---------- Subscribers / prefs ----------

def add_subscriber(chat_id: int) -> None:
    with _conn() as c:
        c.execute(
            "INSERT OR IGNORE INTO subscribers (chat_id, subscribed_at) VALUES (?, ?)",
            (chat_id, datetime.now(timezone.utc).isoformat()),
        )


def remove_subscriber(chat_id: int) -> None:
    with _conn() as c:
        c.execute("DELETE FROM subscribers WHERE chat_id = ?", (chat_id,))


def list_subscribers() -> list[dict]:
    with _conn() as c:
        rows = c.execute(
            """SELECT s.chat_id,
                      COALESCE(u.storefront_pref, s.storefront_pref, ?) AS storefront_pref
                 FROM subscribers s
                 LEFT JOIN user_prefs u ON u.chat_id = s.chat_id""",
            (config.DEFAULT_STOREFRONT,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_storefront_pref(chat_id: int) -> str:
    with _conn() as c:
        r = c.execute(
            "SELECT storefront_pref FROM user_prefs WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        return r["storefront_pref"] if r else config.DEFAULT_STOREFRONT


def set_storefront_pref(chat_id: int, storefront: str) -> None:
    with _conn() as c:
        c.execute(
            """INSERT INTO user_prefs (chat_id, storefront_pref) VALUES (?, ?)
               ON CONFLICT(chat_id) DO UPDATE SET storefront_pref = excluded.storefront_pref""",
            (chat_id, storefront),
        )


def get_language_pref(chat_id: int) -> Optional[str]:
    with _conn() as c:
        r = c.execute(
            "SELECT language_pref FROM user_prefs WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        return r["language_pref"] if r and r["language_pref"] else None


def set_language_pref(chat_id: int, lang: str) -> None:
    with _conn() as c:
        c.execute(
            """INSERT INTO user_prefs (chat_id, storefront_pref, language_pref)
               VALUES (?, ?, ?)
               ON CONFLICT(chat_id) DO UPDATE SET language_pref = excluded.language_pref""",
            (chat_id, config.DEFAULT_STOREFRONT, lang),
        )



# ---------- Channel firehose ----------

def list_channel_candidates(min_discount_pct: int) -> list[dict]:
    """
    Products qualifying for a channel post: discount ≥ threshold AND either
    never posted, or now at a strictly higher discount than last posted.
    """
    with _conn() as c:
        rows = c.execute(
            """SELECT p.storefront, p.product_id, p.name, p.brand, p.url,
                      p.image_url, p.price, p.original_price, p.discount_pct,
                      p.currency, p.is_outlet,
                      cat.breadcrumb AS category_breadcrumb
                 FROM products p
                 LEFT JOIN categories cat ON cat.id = p.category_id
                 LEFT JOIN channel_posts cp
                        ON cp.storefront = p.storefront
                       AND cp.product_id = p.product_id
                WHERE p.discount_pct >= ?
                  AND (cp.product_id IS NULL OR p.discount_pct > cp.discount_pct)
                ORDER BY p.discount_pct DESC""",
            (min_discount_pct,),
        ).fetchall()
        return [dict(r) for r in rows]


def record_channel_post(
    storefront: str,
    product_id: str,
    discount_pct: int,
    price: Optional[float],
    message_id: Optional[int],
) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with _conn() as c:
        c.execute(
            """INSERT INTO channel_posts
                   (storefront, product_id, posted_at, discount_pct, price, message_id)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(storefront, product_id) DO UPDATE SET
                   posted_at = excluded.posted_at,
                   discount_pct = excluded.discount_pct,
                   price = excluded.price,
                   message_id = excluded.message_id""",
            (storefront, product_id, now, discount_pct, price, message_id),
        )


# ---------- Scrape cursors (resume after rate-limit) ----------

def get_scrape_cursor(storefront: str) -> Optional[str]:
    with _conn() as c:
        r = c.execute(
            "SELECT next_breadcrumb FROM scrape_cursors WHERE storefront = ?",
            (storefront,),
        ).fetchone()
        return r["next_breadcrumb"] if r else None


def set_scrape_cursor(storefront: str, next_breadcrumb: Optional[str]) -> None:
    """Save the resume point; None clears it (full pass completed)."""
    with _conn() as c:
        if next_breadcrumb is None:
            c.execute(
                "DELETE FROM scrape_cursors WHERE storefront = ?", (storefront,)
            )
            return
        now = datetime.now(timezone.utc).isoformat()
        c.execute(
            """INSERT INTO scrape_cursors (storefront, next_breadcrumb, updated_at)
               VALUES (?, ?, ?)
               ON CONFLICT(storefront) DO UPDATE SET
                   next_breadcrumb = excluded.next_breadcrumb,
                   updated_at = excluded.updated_at""",
            (storefront, next_breadcrumb, now),
        )


# ---------- Settings (key/value) ----------


def get_setting(key: str, default: Optional[str] = None) -> Optional[str]:
    with _conn() as c:
        r = c.execute(
            "SELECT value FROM settings WHERE key = ?", (key,),
        ).fetchone()
        return r["value"] if r else default


def set_setting(key: str, value: str) -> None:
    with _conn() as c:
        c.execute(
            """INSERT INTO settings (key, value) VALUES (?, ?)
               ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
            (key, value),
        )


# ---------- Users / auth ----------

def create_user(email: str, password_hash: str, role: str = "customer") -> int:
    now = datetime.now(timezone.utc).isoformat()
    with _conn() as c:
        cur = c.execute(
            "INSERT INTO users (email, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
            (email.lower(), password_hash, role, now),
        )
        return cur.lastrowid


def get_user_by_email(email: str) -> Optional[dict]:
    with _conn() as c:
        r = c.execute(
            "SELECT id, email, password_hash, role, created_at FROM users WHERE email = ?",
            (email.lower(),),
        ).fetchone()
        return dict(r) if r else None


def get_user(user_id: int) -> Optional[dict]:
    with _conn() as c:
        r = c.execute(
            "SELECT id, email, role, created_at FROM users WHERE id = ?", (user_id,),
        ).fetchone()
        return dict(r) if r else None


def set_user_role(user_id: int, role: str) -> None:
    with _conn() as c:
        c.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))


def set_user_password(user_id: int, password_hash: str) -> None:
    with _conn() as c:
        c.execute("UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user_id))


def count_admins() -> int:
    with _conn() as c:
        r = c.execute("SELECT COUNT(*) AS n FROM users WHERE role = 'admin'").fetchone()
        return r["n"]


# ---------- Sessions ----------

def create_session(token_id: str, user_id: int, expires_at: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with _conn() as c:
        c.execute(
            """INSERT INTO sessions (token_id, user_id, created_at, expires_at, revoked)
               VALUES (?, ?, ?, ?, 0)""",
            (token_id, user_id, now, expires_at),
        )


def get_session(token_id: str) -> Optional[dict]:
    with _conn() as c:
        r = c.execute(
            "SELECT token_id, user_id, expires_at, revoked FROM sessions WHERE token_id = ?",
            (token_id,),
        ).fetchone()
        return dict(r) if r else None


def revoke_session(token_id: str) -> None:
    with _conn() as c:
        c.execute("UPDATE sessions SET revoked = 1 WHERE token_id = ?", (token_id,))


# ---------- Chat ↔ user link ----------

def link_chat_to_user(chat_id: int, user_id: int) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with _conn() as c:
        c.execute(
            """INSERT INTO chat_links (chat_id, user_id, linked_at) VALUES (?, ?, ?)
               ON CONFLICT(chat_id) DO UPDATE SET
                   user_id = excluded.user_id,
                   linked_at = excluded.linked_at""",
            (chat_id, user_id, now),
        )


def user_for_chat(chat_id: int) -> Optional[dict]:
    with _conn() as c:
        r = c.execute(
            """SELECT u.id, u.email, u.role
                 FROM chat_links cl
                 JOIN users u ON u.id = cl.user_id
                WHERE cl.chat_id = ?""",
            (chat_id,),
        ).fetchone()
        return dict(r) if r else None


def role_for_chat(chat_id: int) -> Optional[str]:
    user = user_for_chat(chat_id)
    return user["role"] if user else None


# ---------- Dynamic stores ----------

def list_dynamic_stores(enabled_only: bool = True) -> list[dict]:
    q = """SELECT code, display_name, flow_type, base_url, currency,
                  storefront_code, config_json, enabled, created_by, updated_at
             FROM dynamic_stores"""
    if enabled_only:
        q += " WHERE enabled = 1"
    q += " ORDER BY code"
    with _conn() as c:
        return [dict(r) for r in c.execute(q).fetchall()]


def get_dynamic_store(code: str) -> Optional[dict]:
    with _conn() as c:
        r = c.execute(
            """SELECT code, display_name, flow_type, base_url, currency,
                      storefront_code, config_json, enabled, created_by, updated_at
                 FROM dynamic_stores WHERE code = ?""",
            (code,),
        ).fetchone()
        return dict(r) if r else None


def upsert_dynamic_store(
    code: str,
    display_name: str,
    flow_type: str,
    base_url: str,
    currency: str,
    storefront_code: str,
    config_json: str,
    enabled: bool = True,
    created_by: Optional[int] = None,
) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with _conn() as c:
        c.execute(
            """INSERT INTO dynamic_stores
                   (code, display_name, flow_type, base_url, currency,
                    storefront_code, config_json, enabled, created_by, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(code) DO UPDATE SET
                   display_name = excluded.display_name,
                   flow_type = excluded.flow_type,
                   base_url = excluded.base_url,
                   currency = excluded.currency,
                   storefront_code = excluded.storefront_code,
                   config_json = excluded.config_json,
                   enabled = excluded.enabled,
                   updated_at = excluded.updated_at""",
            (code, display_name, flow_type, base_url, currency,
             storefront_code, config_json, 1 if enabled else 0, created_by, now),
        )


def delete_dynamic_store(code: str) -> None:
    with _conn() as c:
        c.execute("DELETE FROM dynamic_stores WHERE code = ?", (code,))


def set_dynamic_store_enabled(code: str, enabled: bool) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with _conn() as c:
        c.execute(
            "UPDATE dynamic_stores SET enabled = ?, updated_at = ? WHERE code = ?",
            (1 if enabled else 0, now, code),
        )


# ---------- Product batch fetch (send-to-channel) ----------

def get_products_by_ids(pairs: list[tuple[str, str]]) -> list[dict]:
    """
    Batch fetch (storefront, product_id) → product rows. Preserves the input
    order so the channel post ordering matches what the user just saw.
    """
    if not pairs:
        return []
    placeholders = ",".join(["(?, ?)"] * len(pairs))
    flat: list = []
    for sf, pid in pairs:
        flat.extend([sf, pid])
    with _conn() as c:
        rows = c.execute(
            f"""SELECT p.*, cat.breadcrumb AS category_breadcrumb
                  FROM products p
                  LEFT JOIN categories cat ON cat.id = p.category_id
                 WHERE (p.storefront, p.product_id) IN ({placeholders})""",
            flat,
        ).fetchall()
    by_key = {(r["storefront"], r["product_id"]): dict(r) for r in rows}
    return [by_key[k] for k in pairs if k in by_key]


# ---------- Diagnostics ----------

def counts_by_storefront() -> dict:
    with _conn() as c:
        rows = c.execute(
            """SELECT storefront,
                      COUNT(*) AS total,
                      SUM(CASE WHEN discount_pct > 0 THEN 1 ELSE 0 END) AS discounted,
                      SUM(CASE WHEN is_outlet = 1 THEN 1 ELSE 0 END) AS outlet
                 FROM products GROUP BY storefront"""
        ).fetchall()
        return {r["storefront"]: dict(r) for r in rows}


# ---------- Per-user channel configuration ----------

_ALLOWED_INTERVALS = (15, 30, 60, 120)
_ONBOARDING_STEPS = ("channel", "config", "done")


def _loads_json_list(raw) -> list:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return data if isinstance(data, list) else []


def _parse_str_list(raw) -> list[str]:
    out: list[str] = []
    seen = set()
    for item in _loads_json_list(raw):
        if not isinstance(item, str) or not item or item in seen:
            continue
        seen.add(item)
        out.append(item)
    return out


def _parse_id_list(raw) -> list[int]:
    out: list[int] = []
    seen = set()
    for item in _loads_json_list(raw):
        try:
            value = int(item)
        except (TypeError, ValueError):
            continue
        if value in seen:
            continue
        seen.add(value)
        out.append(value)
    return out


def _user_config_from_row(row) -> dict:
    d = dict(row)
    d["sites"] = _parse_str_list(d.get("sites_json"))
    d["categories"] = _parse_id_list(d.get("categories_json"))
    d["finalized"] = bool(d.get("finalized"))
    return d


def get_user_config(chat_id: int) -> Optional[dict]:
    with _conn() as c:
        row = c.execute(
            "SELECT * FROM user_configs WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        return _user_config_from_row(row) if row else None


def clean_username(username: Optional[str]) -> Optional[str]:
    if not username or not isinstance(username, str):
        return None
    cleaned = username.strip().lstrip("@").lower()
    return cleaned if cleaned else None


def ensure_user_account(
    chat_id: int,
    username: Optional[str] = None,
    first_name: Optional[str] = None,
) -> dict:
    """Upsert user_configs record and update username / first_name if provided."""
    now = datetime.now(timezone.utc).isoformat()
    u = clean_username(username)
    fn = first_name if (first_name and isinstance(first_name, str)) else None
    with _conn() as c:
        c.execute(
            """INSERT INTO user_configs (chat_id, username, first_name, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(chat_id) DO UPDATE SET
                   username = COALESCE(excluded.username, user_configs.username),
                   first_name = COALESCE(excluded.first_name, user_configs.first_name),
                   updated_at = excluded.updated_at""",
            (chat_id, u, fn, now, now),
        )
    cfg = get_user_config(chat_id)
    if cfg is None:
        raise RuntimeError(f"user config missing for chat_id={chat_id}")
    return cfg


def ensure_user_config(
    chat_id: int,
    username: Optional[str] = None,
    first_name: Optional[str] = None,
) -> dict:
    """Insert the channel-gate row if this chat has none yet."""
    return ensure_user_account(chat_id, username, first_name)


def get_user_subscription(chat_id: int) -> dict:
    cfg = get_user_config(chat_id)
    if not cfg:
        return {
            "status": "none",
            "is_active": False,
            "remaining_days": 0,
            "expires_at": None,
            "trial_used": False,
            "currency_pref": None,
            "username": None,
            "first_name": None,
        }

    status = cfg.get("subscription_status") or "none"
    expires_str = cfg.get("subscription_expires_at")
    now = datetime.now(timezone.utc)
    is_active = False
    remaining_days = 0

    if expires_str:
        try:
            expires_dt = datetime.fromisoformat(expires_str)
            if expires_dt.tzinfo is None:
                expires_dt = expires_dt.replace(tzinfo=timezone.utc)
            if expires_dt > now:
                is_active = True
                delta = expires_dt - now
                remaining_days = delta.days + (1 if delta.seconds > 0 else 0)
            else:
                if status in ("active", "trial"):
                    status = "expired"
        except Exception:
            pass

    return {
        "status": status,
        "is_active": is_active,
        "remaining_days": remaining_days,
        "expires_at": expires_str,
        "trial_used": bool(cfg.get("trial_used")),
        "currency_pref": cfg.get("currency_pref"),
        "username": cfg.get("username"),
        "first_name": cfg.get("first_name"),
    }


def is_subscription_active(chat_id: int) -> bool:
    return get_user_subscription(chat_id)["is_active"]


def grant_free_trial(
    chat_id: int,
    username: Optional[str] = None,
    days: int = 3,
    trial_days: Optional[int] = None,
) -> tuple[bool, str]:
    """
    Grants 3-day free trial if this user or username has never used trial before.
    Returns (True, "trial_granted") or (False, "trial_already_used").
    """
    if trial_days is not None:
        days = trial_days
    u = clean_username(username)
    now = datetime.now(timezone.utc)
    with _conn() as c:
        query = "SELECT chat_id, trial_used FROM user_configs WHERE chat_id = ?"
        params: list = [chat_id]
        if u:
            query += " OR (username = ? AND trial_used = 1)"
            params.append(u)
        rows = c.execute(query, params).fetchall()
        for r in rows:
            if r["trial_used"]:
                return False, "trial_already_used"

        expires_at = (now + timedelta(days=days)).isoformat()
        now_str = now.isoformat()
        c.execute(
            """UPDATE user_configs
                  SET trial_used = 1,
                      subscription_status = 'trial',
                      subscription_expires_at = ?,
                      username = COALESCE(?, username),
                      updated_at = ?
                WHERE chat_id = ?""",
            (expires_at, u, now_str, chat_id),
        )
    return True, "trial_granted"


def get_user_account(chat_id: int) -> Optional[dict]:
    return get_user_config(chat_id)


def request_subscription_payment(
    chat_id: int,
    currency: str,
    username: Optional[str] = None,
    first_name: Optional[str] = None,
) -> dict:
    curr = currency.upper().strip()
    if curr not in ("AED", "TOMAN"):
        raise ValueError(f"invalid currency: {currency}")
    now = datetime.now(timezone.utc).isoformat()
    u = clean_username(username)
    with _conn() as c:
        c.execute(
            """UPDATE user_configs
                  SET currency_pref = ?,
                      subscription_status = 'pending_approval',
                      payment_requested_at = ?,
                      username = COALESCE(?, username),
                      first_name = COALESCE(?, first_name),
                      updated_at = ?
                WHERE chat_id = ?""",
            (curr, now, u, first_name, now, chat_id),
        )
    return get_user_subscription(chat_id)


def grant_subscription_days(
    chat_id: int, days: int = 30, currency: Optional[str] = None
) -> dict:
    """
    Grants or extends subscription by `days`.
    If current subscription is active, adds to current expiration;
    otherwise starts from now.
    """
    cfg = get_user_config(chat_id)
    now = datetime.now(timezone.utc)
    base_dt = now

    if cfg and cfg.get("subscription_expires_at"):
        try:
            curr_exp = datetime.fromisoformat(cfg["subscription_expires_at"])
            if curr_exp.tzinfo is None:
                curr_exp = curr_exp.replace(tzinfo=timezone.utc)
            if curr_exp > now:
                base_dt = curr_exp
        except Exception:
            pass

    new_expires = (base_dt + timedelta(days=days)).isoformat()
    now_str = now.isoformat()
    with _conn() as c:
        if currency:
            c.execute(
                """UPDATE user_configs
                      SET subscription_status = 'active',
                          subscription_expires_at = ?,
                          currency_pref = ?,
                          updated_at = ?
                    WHERE chat_id = ?""",
                (new_expires, currency.upper(), now_str, chat_id),
            )
        else:
            c.execute(
                """UPDATE user_configs
                      SET subscription_status = 'active',
                          subscription_expires_at = ?,
                          updated_at = ?
                    WHERE chat_id = ?""",
                (new_expires, now_str, chat_id),
            )
    return get_user_subscription(chat_id)


def revoke_subscription(chat_id: int) -> dict:
    now_str = datetime.now(timezone.utc).isoformat()
    with _conn() as c:
        c.execute(
            """UPDATE user_configs
                  SET subscription_status = 'expired',
                      subscription_expires_at = ?,
                      updated_at = ?
                WHERE chat_id = ?""",
            (now_str, now_str, chat_id),
        )
    return get_user_subscription(chat_id)


def reset_user_trial(chat_id: int) -> dict:
    now_str = datetime.now(timezone.utc).isoformat()
    with _conn() as c:
        c.execute(
            """UPDATE user_configs
                  SET trial_used = 0,
                      subscription_status = 'none',
                      subscription_expires_at = NULL,
                      updated_at = ?
                WHERE chat_id = ?""",
            (now_str, chat_id),
        )
    return get_user_subscription(chat_id)


def list_all_users_for_admin() -> list[dict]:
    with _conn() as c:
        rows = c.execute(
            "SELECT * FROM user_configs ORDER BY created_at DESC"
        ).fetchall()
        results = []
        now = datetime.now(timezone.utc)
        for r in rows:
            d = _user_config_from_row(r)
            status = d.get("subscription_status") or "none"
            expires_str = d.get("subscription_expires_at")
            remaining_days = 0
            is_active = False
            if expires_str:
                try:
                    exp_dt = datetime.fromisoformat(expires_str)
                    if exp_dt.tzinfo is None:
                        exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                    if exp_dt > now:
                        is_active = True
                        delta = exp_dt - now
                        remaining_days = delta.days + (1 if delta.seconds > 0 else 0)
                    else:
                        if status in ("active", "trial"):
                            status = "expired"
                except Exception:
                    pass

            d["effective_status"] = status
            d["is_active"] = is_active
            d["remaining_days"] = remaining_days
            results.append(d)
        return results


def set_user_config_channel(
    chat_id: int, channel_id: str, channel_title: Optional[str]
) -> None:
    """Record a verified channel and open the config step."""
    now = datetime.now(timezone.utc).isoformat()
    with _conn() as c:
        c.execute(
            """UPDATE user_configs
                  SET channel_id = ?, channel_title = ?,
                      onboarding_step = 'config', updated_at = ?
                WHERE chat_id = ?""",
            (str(channel_id), channel_title, now, chat_id),
        )


def set_user_config_sites(chat_id: int, sites: list) -> None:
    now = datetime.now(timezone.utc).isoformat()
    clean = _parse_str_list(json.dumps(list(sites)))
    with _conn() as c:
        c.execute(
            """UPDATE user_configs
                  SET sites_json = ?, updated_at = ?
                WHERE chat_id = ?""",
            (json.dumps(clean), now, chat_id),
        )


def set_user_config_categories(chat_id: int, categories: list) -> None:
    now = datetime.now(timezone.utc).isoformat()
    clean = _parse_id_list(json.dumps(list(categories)))
    with _conn() as c:
        c.execute(
            """UPDATE user_configs
                  SET categories_json = ?, updated_at = ?
                WHERE chat_id = ?""",
            (json.dumps(clean), now, chat_id),
        )


def set_user_config_interval(chat_id: int, interval_minutes: int) -> None:
    interval_minutes = int(interval_minutes)
    if interval_minutes not in _ALLOWED_INTERVALS:
        raise ValueError(f"invalid interval: {interval_minutes}")
    now = datetime.now(timezone.utc).isoformat()
    with _conn() as c:
        c.execute(
            """UPDATE user_configs
                  SET interval_minutes = ?, updated_at = ?
                WHERE chat_id = ?""",
            (interval_minutes, now, chat_id),
        )


def set_user_config_finalized(chat_id: int, finalized: bool) -> None:
    """Finalized configs move to step 'done'; editing returns to 'config'."""
    now = datetime.now(timezone.utc).isoformat()
    step = "done" if finalized else "config"
    with _conn() as c:
        c.execute(
            """UPDATE user_configs
                  SET finalized = ?, onboarding_step = ?, updated_at = ?
                WHERE chat_id = ?""",
            (1 if finalized else 0, step, now, chat_id),
        )


def set_user_onboarding_step(chat_id: int, step: str) -> None:
    if step not in _ONBOARDING_STEPS:
        raise ValueError(f"invalid onboarding step: {step!r}")
    now = datetime.now(timezone.utc).isoformat()
    with _conn() as c:
        c.execute(
            """UPDATE user_configs
                  SET onboarding_step = ?, updated_at = ?
                WHERE chat_id = ?""",
            (step, now, chat_id),
        )


def set_user_last_delivered(chat_id: int, when_iso: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with _conn() as c:
        c.execute(
            """UPDATE user_configs
                  SET last_delivered_at = ?, updated_at = ?
                WHERE chat_id = ?""",
            (when_iso, now, chat_id),
        )


def list_finalized_configs() -> list[dict]:
    with _conn() as c:
        rows = c.execute(
            """SELECT * FROM user_configs
                WHERE finalized = 1
                  AND channel_id IS NOT NULL
                  AND channel_id != ''
                ORDER BY chat_id"""
        ).fetchall()
        return [_user_config_from_row(r) for r in rows]


def _expand_category_ids(category_ids: list) -> list[int]:
    """Selected category ids plus every descendant."""
    seeds: list[int] = []
    seen = set()
    for item in category_ids or []:
        try:
            value = int(item)
        except (TypeError, ValueError):
            continue
        if value in seen:
            continue
        seen.add(value)
        seeds.append(value)
    if not seeds:
        return []
    frontier = list(seeds)
    with _conn() as c:
        while frontier:
            ph = ",".join("?" * len(frontier))
            rows = c.execute(
                f"SELECT id FROM categories WHERE parent_id IN ({ph})",
                frontier,
            ).fetchall()
            frontier = [r["id"] for r in rows if r["id"] not in seen]
            seen.update(frontier)
    return list(seen)


def list_user_channel_candidates(
    chat_id: int,
    sites: list,
    category_ids: list,
    min_discount_pct: int,
    limit: Optional[int] = None,
) -> list[dict]:
    """
    Deals for one user's channel. Empty categories means every category of
    the chosen sites.
    A product is skipped if this user has already seen it, UNLESS the current
    discount_pct is strictly greater than the discount_pct when the user previously saw it.
    """
    clean_sites = [s for s in (sites or []) if isinstance(s, str) and s]
    if not clean_sites:
        return []

    expanded = _expand_category_ids(category_ids) if category_ids else []
    site_ph = ",".join("?" * len(clean_sites))
    cat_sql = ""
    params: list = [chat_id, chat_id]
    params.extend(clean_sites)
    if expanded:
        cat_sql = " AND p.category_id IN (" + ",".join("?" * len(expanded)) + ")"
        params.extend(expanded)
    params.append(min_discount_pct)

    limit_sql = f" LIMIT {int(limit)}" if (limit is not None and limit > 0) else ""

    sql = f"""SELECT p.storefront, p.product_id, p.name, p.brand, p.url,
                     p.image_url, p.price, p.original_price, p.discount_pct,
                     p.currency, p.is_outlet,
                     cat.breadcrumb AS category_breadcrumb
                FROM products p
                LEFT JOIN categories cat ON cat.id = p.category_id
                LEFT JOIN user_product_seen ups
                       ON ups.chat_id = ?
                      AND ups.storefront = p.storefront
                      AND ups.product_id = p.product_id
                LEFT JOIN user_channel_posts ucp
                       ON ucp.chat_id = ?
                      AND ucp.storefront = p.storefront
                      AND ucp.product_id = p.product_id
               WHERE p.storefront IN ({site_ph})
                 {cat_sql}
                 AND p.discount_pct >= ?
                 AND (
                     (ups.product_id IS NULL AND ucp.product_id IS NULL)
                     OR (p.discount_pct > COALESCE(ups.last_discount_pct, ucp.discount_pct))
                 )
               ORDER BY p.discount_pct DESC{limit_sql}"""
    with _conn() as c:
        rows = c.execute(sql, params).fetchall()
        return [dict(r) for r in rows]


def mark_product_seen(
    chat_id: int,
    storefront: str,
    product_id: str,
    discount_pct: int,
    price: Optional[float] = None,
    message_id: Optional[int] = None,
) -> None:
    """
    Record that product was posted/seen by chat_id at discount_pct.
    Idempotent upsert: updates last_discount_pct and seen_at.
    """
    now = datetime.now(timezone.utc).isoformat()
    with _conn() as c:
        c.execute(
            """INSERT INTO user_product_seen
                   (chat_id, storefront, product_id, is_seen,
                    last_discount_pct, seen_at, price, message_id)
               VALUES (?, ?, ?, 1, ?, ?, ?, ?)
               ON CONFLICT(chat_id, storefront, product_id) DO UPDATE SET
                   is_seen = 1,
                   last_discount_pct = excluded.last_discount_pct,
                   seen_at = excluded.seen_at,
                   price = excluded.price,
                   message_id = excluded.message_id""",
            (chat_id, storefront, product_id, discount_pct, now, price, message_id),
        )
        c.execute(
            """INSERT INTO user_channel_posts
                   (chat_id, storefront, product_id, posted_at,
                    discount_pct, price, message_id)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(chat_id, storefront, product_id) DO UPDATE SET
                   posted_at = excluded.posted_at,
                   discount_pct = excluded.discount_pct,
                   price = excluded.price,
                   message_id = excluded.message_id""",
            (chat_id, storefront, product_id, now, discount_pct, price, message_id),
        )


def is_product_seen(
    chat_id: int,
    storefront: str,
    product_id: str,
) -> tuple[bool, Optional[int]]:
    """
    Returns (is_seen, last_discount_pct) for a given product and user.
    """
    with _conn() as c:
        row = c.execute(
            """SELECT is_seen, last_discount_pct
                 FROM user_product_seen
                WHERE chat_id = ? AND storefront = ? AND product_id = ?""",
            (chat_id, storefront, product_id),
        ).fetchone()
        if row:
            return bool(row["is_seen"]), row["last_discount_pct"]
        row2 = c.execute(
            """SELECT discount_pct
                 FROM user_channel_posts
                WHERE chat_id = ? AND storefront = ? AND product_id = ?""",
            (chat_id, storefront, product_id),
        ).fetchone()
        if row2:
            return True, row2["discount_pct"]
        return False, None


def record_user_channel_post(
    chat_id: int,
    storefront: str,
    product_id: str,
    discount_pct: int,
    price: Optional[float] = None,
    message_id: Optional[int] = None,
) -> None:
    mark_product_seen(
        chat_id=chat_id,
        storefront=storefront,
        product_id=product_id,
        discount_pct=discount_pct,
        price=price,
        message_id=message_id,
    )

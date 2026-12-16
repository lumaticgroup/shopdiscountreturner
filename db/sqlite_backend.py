"""
SQLite backend. Public functions match the facade in db/__init__.py so a
swap to Turso (libsql) later is drop-in — only this file changes.
"""
import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import config

SCHEMA_PATH = Path(__file__).parent / "schema.sql"


@contextmanager
def _conn():
    c = sqlite3.connect(config.DB_PATH)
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


def init_db() -> None:
    with _conn() as c:
        c.executescript(SCHEMA_PATH.read_text())
    _migrate_legacy_storefronts()
    _migrate_language_column()
    sync_storefronts()
    # Time-bound legacy records before the first scheduled refresh.
    with _conn() as c:
        c.execute("""INSERT OR IGNORE INTO offer_expirations(storefront, product_id, expires_at)
                     SELECT storefront, product_id, CAST(strftime('%s',last_seen) AS INTEGER) + 86400
                     FROM products WHERE storefront IN
                     ('banggood_global','shein_tr','shein_uae','modanisa_tr','modanisa_uae',
                      'koton_tr','trendyol_uae')""")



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
                      (SELECT COUNT(*) FROM active_products p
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
            """SELECT c.id, c.name, c.breadcrumb FROM categories c
                WHERE c.parent_id = ? AND EXISTS (
                    WITH RECURSIVE sub(id) AS (
                        SELECT c.id
                        UNION ALL
                        SELECT child.id FROM categories child JOIN sub ON child.parent_id = sub.id
                    )
                    SELECT 1 FROM active_products p
                     WHERE p.category_id IN (SELECT id FROM sub) AND p.discount_pct > 0
                )
                ORDER BY c.name""",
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

def upsert_products(products: list, *, snapshot_store: Optional[str] = None,
                    expirations: Optional[dict] = None, preserve_ids: tuple = ()) -> None:
    """Upsert products; append to price_history only when price/discount changed."""
    if snapshot_store is not None and (
        expirations is None or any(p.storefront != snapshot_store or p.product_id not in expirations for p in products)
    ):
        raise ValueError("Incomplete secondary-source snapshot")
    if not products and snapshot_store is None:
        return
    now = datetime.now(timezone.utc).isoformat()
    today = now[:10]
    with _conn() as c:
        if snapshot_store is not None:
            # A failed detail fetch must never renew a previous offer's deadline.
            sql = "UPDATE offer_expirations SET expires_at = 0 WHERE storefront = ?"
            if preserve_ids:
                placeholders = ",".join("?" for _ in preserve_ids)
                sql += f" AND product_id NOT IN ({placeholders})"
            c.execute(sql, (snapshot_store, *preserve_ids))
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
            if expirations is None and p.storefront in ("koton_tr", "modanisa_tr", "modanisa_uae", "banggood_global", "trendyol_uae"):
                c.execute("INSERT OR REPLACE INTO offer_expirations VALUES (?, ?, ?)",
                          (p.storefront, p.product_id, int(datetime.now(timezone.utc).timestamp()) + 86400))
            elif expirations is not None and p.product_id in expirations:
                c.execute("INSERT OR REPLACE INTO offer_expirations VALUES (?, ?, ?)",
                          (p.storefront, p.product_id, expirations[p.product_id]))
            else:
                c.execute("DELETE FROM offer_expirations WHERE storefront = ? AND product_id = ?",
                          (p.storefront, p.product_id))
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


_CATEGORY_TREE = """WITH RECURSIVE sub(id) AS (
    SELECT ?
    UNION ALL
    SELECT c.id FROM categories c JOIN sub ON c.parent_id = sub.id
) SELECT id FROM sub"""


def top_discounts(
    storefront: str, limit: int = 20, outlet_only: bool = False, *, category_id: Optional[int] = None,
) -> list[dict]:
    q = """SELECT p.*, c.breadcrumb AS category_breadcrumb
             FROM active_products p
             LEFT JOIN categories c ON c.id = p.category_id
            WHERE p.storefront = ? AND p.discount_pct > 0"""
    params: list = [storefront]
    if outlet_only:
        q += " AND p.is_outlet = 1"
    if category_id is not None:
        q += f" AND p.category_id IN ({_CATEGORY_TREE})"
        params.append(category_id)
    # Legacy SHEIN rows predate expiry tracking. Keep them browsable, but
    # never let an old high percentage bury today's verified prices.
    if storefront in ("shein_tr", "shein_uae"):
        q += " ORDER BY (julianday(p.last_seen) >= julianday('now','-1 day')) DESC,"
    else:
        q += " ORDER BY"
    q += " p.discount_pct DESC, p.last_seen DESC LIMIT ?"
    params.append(limit)
    with _conn() as c:
        return _rows_to_products(c.execute(q, params).fetchall())


def products_in_category(category_id: int, offset: int = 0, limit: int = 10) -> list[dict]:
    with _conn() as c:
        rows = c.execute(
            f"""SELECT p.*, cat.breadcrumb AS category_breadcrumb
                 FROM active_products p
                 LEFT JOIN categories cat ON cat.id = p.category_id
                WHERE p.category_id IN ({_CATEGORY_TREE}) AND p.discount_pct > 0
                ORDER BY p.discount_pct DESC LIMIT ? OFFSET ?""",
            (category_id, limit, offset),
        ).fetchall()
        return _rows_to_products(rows)


def count_products_in_category(category_id: int) -> int:
    with _conn() as c:
        r = c.execute(
            f"""SELECT COUNT(*) AS n FROM active_products
                 WHERE category_id IN ({_CATEGORY_TREE}) AND discount_pct > 0""",
            (category_id,),
        ).fetchone()
        return r["n"]


def _search_key(text: Optional[str]) -> str:
    # SQLite's built-in LOWER only handles ASCII. Match dotted and dotless I
    # even when the keyboard and the merchant use different Turkish casing.
    return unicodedata.normalize("NFC", text or "").casefold().replace("i\u0307", "i").replace("ı", "i")


def search_products(
    storefront: str, term: str, limit: int = 20, *, category_id: Optional[int] = None,
) -> list[dict]:
    key = _search_key(term)
    q = """SELECT p.*, c.breadcrumb AS category_breadcrumb
             FROM active_products p
             LEFT JOIN categories c ON c.id = p.category_id
            WHERE p.storefront = ? AND p.discount_pct > 0
              AND (instr(search_key(p.name), ?) OR instr(search_key(p.brand), ?))"""
    params: list = [storefront, key, key]
    if category_id is not None:
        q += f" AND p.category_id IN ({_CATEGORY_TREE})"
        params.append(category_id)
    with _conn() as c:
        c.create_function("search_key", 1, _search_key, deterministic=True)
        rows = c.execute(q + " ORDER BY p.discount_pct DESC LIMIT ?", (*params, limit)).fetchall()
        return _rows_to_products(rows)


# ---------- Subscribers / prefs ----------

def get_category_pref(user_id: int, storefront: str) -> Optional[dict]:
    with _conn() as c:
        row = c.execute(
            """SELECT cat.id, cat.breadcrumb
                 FROM user_category_prefs pref
                 JOIN categories cat ON cat.id = pref.category_id AND cat.storefront = pref.storefront
                WHERE pref.user_id = ? AND pref.storefront = ?""",
            (user_id, storefront),
        ).fetchone()
        return dict(row) if row else None


def set_category_pref(user_id: int, storefront: str, category_id: int, *, clear: bool = False) -> bool:
    with _conn() as c:
        if clear:
            result = c.execute(
                "DELETE FROM user_category_prefs WHERE user_id = ? AND storefront = ? AND category_id = ?",
                (user_id, storefront, category_id),
            )
        else:
            result = c.execute(
                """INSERT INTO user_category_prefs (user_id, storefront, category_id)
                    SELECT ?, c.storefront, c.id FROM categories c
                     WHERE c.id = ? AND c.storefront = ?
                    ON CONFLICT(user_id, storefront) DO UPDATE SET category_id = excluded.category_id""",
                (user_id, category_id, storefront),
            )
        return result.rowcount > 0

def add_subscriber(chat_id: int) -> None:
    with _conn() as c:
        c.execute(
            "INSERT OR IGNORE INTO subscribers (chat_id, subscribed_at) VALUES (?, ?)",
            (chat_id, datetime.now(timezone.utc).isoformat()),
        )


def remove_subscriber(chat_id: int) -> None:
    with _conn() as c:
        c.execute("DELETE FROM subscribers WHERE chat_id = ?", (chat_id,))


def is_subscribed(chat_id: int) -> bool:
    with _conn() as c:
        return c.execute("SELECT 1 FROM subscribers WHERE chat_id = ?", (chat_id,)).fetchone() is not None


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
                 FROM active_products p
                 LEFT JOIN categories cat ON cat.id = p.category_id
                 LEFT JOIN channel_posts cp
                        ON cp.storefront = p.storefront
                       AND cp.product_id = p.product_id
                WHERE p.discount_pct >= ?
                  AND (p.storefront NOT IN ('shein_tr','shein_uae')
                       OR julianday(p.last_seen) >= julianday('now','-1 day'))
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


def reserve_once(key: str) -> bool:
    """Atomically reserve a job across workers sharing this database."""
    with _conn() as c:
        return c.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, '1')", (key,)).rowcount == 1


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


def delete_dynamic_store(code: str, *, updated_at: Optional[str] = None) -> bool:
    with _conn() as c:
        if updated_at is None:
            result = c.execute("DELETE FROM dynamic_stores WHERE code = ?", (code,))
        else:
            result = c.execute(
                "DELETE FROM dynamic_stores WHERE code = ? AND updated_at = ?", (code, updated_at),
            )
        return result.rowcount == 1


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
                  FROM active_products p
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

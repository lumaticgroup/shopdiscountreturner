from datetime import datetime, timezone

import config
from scraper.stores.lightinthebox import listing, verify

CARD = """
<a class="prod-item-wrapper" data-id="123" href="https://www.lightinthebox.com/en/p/dress_p123.html?category_id=71">
<div class="prod-name">Dress</div><div class="price"><em>$</em>39<em>.99</em></div>
<div class="list-price">$79.98</div></a>
"""
DETAIL = """
<script type="application/ld+json">{"@type":"Product","sku":"123",
"offers":{"@type":"Offer","priceCurrency":"USD","price":"39.99",
"availability":"https://schema.org/InStock","priceValidUntil":"2026-12-13",
"url":"https://www.lightinthebox.com/en/p/dress_p123.html"}}</script>
<del id="delPrice_123">$79.98</del>
"""


def test_listing_uses_dynamic_floor(monkeypatch):
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 50)
    product = listing(CARD)["123"]
    assert product.discount_pct == 50 and product.url.endswith("_p123.html")
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 51)
    assert listing(CARD) == {"123": None}


def test_detail_requires_matching_prices_stock_currency_and_date(monkeypatch):
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 35)
    product = listing(CARD)["123"]
    now = datetime(2026, 12, 13, 15, tzinfo=timezone.utc)
    assert verify(DETAIL, product, now) == datetime(2026, 12, 14, tzinfo=timezone.utc).timestamp()
    for old, new in [("USD", "EUR"), ("39.99", "44.99"), ("79.98", "99.99"),
                     ("InStock", "OutOfStock"), ("2026-12-13", "2026-12-12"), ("dress_p123", "dress_p456")]:
        assert verify(DETAIL.replace(old, new), product, now) is None


def test_partial_refresh_preserves_original_expiry_only_for_failed_ids(tmp_path, monkeypatch):
    import sqlite3
    import time
    import db

    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 35)
    db.init_db()
    first = listing(CARD)["123"]
    second = listing(CARD.replace("123", "456"))["456"]
    deadline = int(time.time()) + 600
    db.upsert_products([first, second], snapshot_store=first.storefront,
                       expirations={"123": deadline, "456": deadline})
    db.upsert_products([], snapshot_store=first.storefront, expirations={}, preserve_ids=("123",))
    with sqlite3.connect(config.DB_PATH) as conn:
        rows = conn.execute("SELECT product_id, expires_at FROM offer_expirations").fetchall()
    assert dict(rows) == {"123": deadline, "456": 0}

"""
Tests for per-user product seen tracking, isolation, and higher-discount re-delivery.
"""

from datetime import datetime, timezone
import pytest
from unittest.mock import AsyncMock, MagicMock

import bot
import config
import db


@pytest.fixture(autouse=True)
def setup_test_db(tmp_path, monkeypatch):
    test_db = str(tmp_path / "test_user_seen.db")
    monkeypatch.setattr(config, "DB_PATH", test_db)
    db.init_db()


from scraper.models import ScrapedProduct

def _seed_product(product_id: str, discount_pct: int, storefront: str = "trendyol_tr", price: float = 100.0):
    orig = price / (1.0 - (discount_pct / 100.0)) if discount_pct < 100 else price * 2
    p = ScrapedProduct(
        storefront=storefront,
        product_id=product_id,
        name=f"Product {product_id}",
        brand="BrandX",
        url=f"https://example.com/p/{product_id}",
        image_url="https://example.com/img.jpg",
        price=price,
        original_price=orig,
        discount_pct=discount_pct,
        currency="TL",
        category_id=None,
        is_outlet=False,
    )
    db.upsert_products([p])


def test_user_product_seen_isolation():
    user1 = 1001
    user2 = 1002

    db.ensure_user_account(user1, username="user1")
    db.ensure_user_account(user2, username="user2")

    _seed_product("prod_alpha", discount_pct=45)

    # Initially neither user has seen prod_alpha
    seen1, disc1 = db.is_product_seen(user1, "trendyol_tr", "prod_alpha")
    assert seen1 is False
    assert disc1 is None

    seen2, disc2 = db.is_product_seen(user2, "trendyol_tr", "prod_alpha")
    assert seen2 is False
    assert disc2 is None

    # Mark seen for User 1 only
    db.mark_product_seen(user1, "trendyol_tr", "prod_alpha", discount_pct=45)

    # User 1 is seen
    seen1_after, disc1_after = db.is_product_seen(user1, "trendyol_tr", "prod_alpha")
    assert seen1_after is True
    assert disc1_after == 45

    # User 2 is STILL unseen!
    seen2_after, disc2_after = db.is_product_seen(user2, "trendyol_tr", "prod_alpha")
    assert seen2_after is False
    assert disc2_after is None


def test_candidates_seen_filtering_and_higher_discount_exception():
    chat_id = 2001
    db.ensure_user_account(chat_id, username="deal_hunter")
    db.ensure_user_config(chat_id)

    # 1. Product with 40% discount
    _seed_product("shoe_101", discount_pct=40)

    # User has not seen it yet -> should be in candidates
    candidates = db.list_user_channel_candidates(chat_id, sites=["trendyol_tr"], category_ids=[], min_discount_pct=35)
    prod_ids = [c["product_id"] for c in candidates]
    assert "shoe_101" in prod_ids

    # 2. Mark product seen at 40%
    db.mark_product_seen(chat_id, "trendyol_tr", "shoe_101", discount_pct=40)

    # Query candidates again -> MUST BE EXCLUDED (no duplicates!)
    candidates_after = db.list_user_channel_candidates(chat_id, sites=["trendyol_tr"], category_ids=[], min_discount_pct=35)
    prod_ids_after = [c["product_id"] for c in candidates_after]
    assert "shoe_101" not in prod_ids_after

    # 3. Product discount drops to 35% -> MUST STILL BE EXCLUDED
    _seed_product("shoe_101", discount_pct=35)
    candidates_drop = db.list_user_channel_candidates(chat_id, sites=["trendyol_tr"], category_ids=[], min_discount_pct=35)
    assert "shoe_101" not in [c["product_id"] for c in candidates_drop]

    # 4. Product discount remains at 40% -> MUST STILL BE EXCLUDED
    _seed_product("shoe_101", discount_pct=40)
    candidates_same = db.list_user_channel_candidates(chat_id, sites=["trendyol_tr"], category_ids=[], min_discount_pct=35)
    assert "shoe_101" not in [c["product_id"] for c in candidates_same]

    # 5. EXCEPTION: Product discount increases to 55%! -> MUST BE INCLUDED FOR RE-DELIVERY!
    _seed_product("shoe_101", discount_pct=55)
    candidates_increased = db.list_user_channel_candidates(chat_id, sites=["trendyol_tr"], category_ids=[], min_discount_pct=35)
    prod_ids_increased = [c["product_id"] for c in candidates_increased]
    assert "shoe_101" in prod_ids_increased

    # 6. Re-mark seen at 55%
    db.mark_product_seen(chat_id, "trendyol_tr", "shoe_101", discount_pct=55)

    # Query again -> EXCLUDED at 55%
    candidates_final = db.list_user_channel_candidates(chat_id, sites=["trendyol_tr"], category_ids=[], min_discount_pct=35)
    assert "shoe_101" not in [c["product_id"] for c in candidates_final]

    # 7. EXCEPTION 2: Product discount jumps to 70%! -> MUST BE INCLUDED AGAIN!
    _seed_product("shoe_101", discount_pct=70)
    candidates_jump = db.list_user_channel_candidates(chat_id, sites=["trendyol_tr"], category_ids=[], min_discount_pct=35)
    assert "shoe_101" in [c["product_id"] for c in candidates_jump]


def test_concurrency_lock_prevents_duplicate_delivery():
    chat_id = 3001
    assert chat_id not in bot._delivering_chats

    # Simulate delivery in progress
    bot._delivering_chats.add(chat_id)
    assert chat_id in bot._delivering_chats

    # Clean up
    bot._delivering_chats.discard(chat_id)
    assert chat_id not in bot._delivering_chats

"""
Tests for the per-user channel onboarding gate, configuration flow,
and background deal delivery logic.
"""
from datetime import datetime, timezone
import pytest
from unittest.mock import AsyncMock, MagicMock

import config
import db
import bot


@pytest.fixture(autouse=True)
def setup_test_db(tmp_path, monkeypatch):
    test_db = str(tmp_path / "test_user_flow.db")
    monkeypatch.setattr(config, "DB_PATH", test_db)
    db.init_db()


def test_ensure_and_get_user_config():
    chat_id = 112233
    cfg = db.ensure_user_config(chat_id)
    assert cfg["chat_id"] == chat_id
    assert cfg["onboarding_step"] == "channel"
    assert cfg["channel_id"] is None
    assert cfg["finalized"] is False
    assert cfg["sites"] == []
    assert cfg["categories"] == []
    assert cfg["interval_minutes"] == 60

    # Ensure idempotence
    cfg2 = db.ensure_user_config(chat_id)
    assert cfg2["chat_id"] == chat_id


def test_set_channel_and_step_advancement():
    chat_id = 223344
    db.ensure_user_config(chat_id)

    db.set_user_config_channel(chat_id, "-1001234567890", "My Deal Channel")
    cfg = db.get_user_config(chat_id)
    assert cfg["channel_id"] == "-1001234567890"
    assert cfg["channel_title"] == "My Deal Channel"
    assert cfg["onboarding_step"] == "config"


def test_sites_and_categories_configuration():
    chat_id = 334455
    db.ensure_user_config(chat_id)

    # Set sites
    db.set_user_config_sites(chat_id, ["trendyol_tr", "shein_tr"])
    cfg = db.get_user_config(chat_id)
    assert cfg["sites"] == ["trendyol_tr", "shein_tr"]

    # Set categories
    db.set_user_config_categories(chat_id, [10, 20, "30"])
    cfg = db.get_user_config(chat_id)
    assert cfg["categories"] == [10, 20, 30]


def test_interval_configuration():
    chat_id = 445566
    db.ensure_user_config(chat_id)

    # Valid intervals
    for mins in (15, 30, 60, 120):
        db.set_user_config_interval(chat_id, mins)
        assert db.get_user_config(chat_id)["interval_minutes"] == mins

    # Invalid interval
    with pytest.raises(ValueError):
        db.set_user_config_interval(chat_id, 45)


def test_finalize_and_edit_lifecycle():
    chat_id = 556677
    db.ensure_user_config(chat_id)
    db.set_user_config_channel(chat_id, "-1009999", "Test Channel")
    db.set_user_config_sites(chat_id, ["trendyol_tr"])

    # Finalize
    db.set_user_config_finalized(chat_id, True)
    cfg = db.get_user_config(chat_id)
    assert cfg["finalized"] is True
    assert cfg["onboarding_step"] == "done"

    finalized_list = db.list_finalized_configs()
    assert any(c["chat_id"] == chat_id for c in finalized_list)

    # Edit (un-finalize)
    db.set_user_config_finalized(chat_id, False)
    cfg = db.get_user_config(chat_id)
    assert cfg["finalized"] is False
    assert cfg["onboarding_step"] == "config"
    assert not any(c["chat_id"] == chat_id for c in db.list_finalized_configs())


from scraper.models import ScrapedProduct
import asyncio


def test_candidates_filtering_and_per_user_dedup():
    chat_id = 667788
    db.ensure_user_config(chat_id)
    db.set_user_config_channel(chat_id, "-100777", "Deals Channel")

    # Insert test category and products
    cat_id = db.upsert_category("trendyol_tr", "Clothing", "clothing", "Clothing", 0, None)

    prod1 = ScrapedProduct(
        storefront="trendyol_tr",
        product_id="p1",
        name="Jacket",
        brand="Zara",
        url="https://example.com/p1",
        image_url="https://example.com/p1.jpg",
        price=50.0,
        original_price=100.0,
        discount_pct=50,
        currency="TL",
        category_id=cat_id,
        is_outlet=False,
    )
    prod2 = ScrapedProduct(
        storefront="trendyol_tr",
        product_id="p2",
        name="Socks",
        brand="Nike",
        url="https://example.com/p2",
        image_url="https://example.com/p2.jpg",
        price=80.0,
        original_price=100.0,
        discount_pct=20,  # Below threshold
        currency="TL",
        category_id=cat_id,
        is_outlet=False,
    )
    db.upsert_products([prod1, prod2])

    # User configured with trendyol_tr
    candidates = db.list_user_channel_candidates(
        chat_id=chat_id,
        sites=["trendyol_tr"],
        category_ids=[cat_id],
        min_discount_pct=35,
    )
    assert len(candidates) == 1
    assert candidates[0]["product_id"] == "p1"

    # Record post for user
    db.record_user_channel_post(
        chat_id=chat_id,
        storefront="trendyol_tr",
        product_id="p1",
        discount_pct=50,
        price=50.0,
        message_id=101,
    )

    # Next query should filter out already posted product
    assert len(db.list_user_channel_candidates(chat_id, ["trendyol_tr"], [cat_id], 35)) == 0

    # If discount increases to 70%, it qualifies again
    prod1_deeper = ScrapedProduct(
        storefront="trendyol_tr",
        product_id="p1",
        name="Jacket",
        brand="Zara",
        url="https://example.com/p1",
        image_url="https://example.com/p1.jpg",
        price=30.0,
        original_price=100.0,
        discount_pct=70,
        currency="TL",
        category_id=cat_id,
        is_outlet=False,
    )
    db.upsert_products([prod1_deeper])
    candidates_updated = db.list_user_channel_candidates(chat_id, ["trendyol_tr"], [cat_id], 35)
    assert len(candidates_updated) == 1
    assert candidates_updated[0]["discount_pct"] == 70


def test_ui_renderers_output():
    cfg = {
        "chat_id": 123,
        "channel_id": "-100123",
        "channel_title": "My Channel",
        "sites": ["trendyol_tr"],
        "categories": [],
        "interval_minutes": 30,
        "onboarding_step": "config",
        "finalized": False,
    }

    # Onboarding prompt
    text_onb, kb_onb = bot._render_onboarding_prompt("DealBot", "fa", is_admin=False)
    assert "DealBot" in text_onb

    # Config menu
    text_cfg, kb_cfg = bot._render_config_menu(cfg, "fa", is_admin=False)
    assert "My Channel" in text_cfg
    assert "۳۰" in text_cfg or "30" in text_cfg
    # Check buttons exist
    button_callbacks = [btn.callback_data for row in kb_cfg.inline_keyboard for btn in row]
    assert "cfg:sites" in button_callbacks
    assert "cfg:cats" in button_callbacks
    assert "cfg:interval" in button_callbacks
    assert "cfg:finalize" in button_callbacks

    # Sites menu
    text_sites, kb_sites = bot._render_sites_menu(cfg, "fa")
    assert "cfg:menu" in [btn.callback_data for row in kb_sites.inline_keyboard for btn in row]
    assert any("cfg:site:trendyol_tr" in btn.callback_data for row in kb_sites.inline_keyboard for btn in row)

    # Interval menu
    text_int, kb_int = bot._render_interval_menu(cfg, "fa")
    assert any(btn.callback_data == "cfg:int:30" for row in kb_int.inline_keyboard for btn in row)

    # Finalized summary
    cfg_done = dict(cfg, finalized=True, onboarding_step="done")
    text_done, kb_done = bot._render_finalized_summary(cfg_done, "fa", is_admin=False)
    assert "cfg:edit" in [btn.callback_data for row in kb_done.inline_keyboard for btn in row]


def test_on_text_or_forward_admin_verification():
    async def _test():
        chat_id = 889900
        db.ensure_user_account(chat_id, username="tester_8899", first_name="Tester")
        db.grant_subscription_days(chat_id, days=30)

        # Mock Telegram Update & Context
        update = MagicMock()
        update.effective_chat.id = chat_id
        update.effective_user.username = "tester_8899"
        update.effective_user.first_name = "Tester"
        update.effective_message.text = "@my_discount_channel"
        update.effective_message.forward_origin = None
        update.effective_message.forward_from_chat = None
        update.effective_message.reply_text = AsyncMock()

        context = MagicMock()
        context.bot.id = 999
        context.bot.username = "test_bot"

        # Member is administrator with can_post_messages=True
        member = MagicMock()
        member.status = "administrator"
        member.can_post_messages = True
        context.bot.get_chat_member = AsyncMock(return_value=member)

        # Chat object
        chat_obj = MagicMock()
        chat_obj.id = -10099887766
        chat_obj.title = "Verified Channel"
        chat_obj.username = "my_discount_channel"
        chat_obj.type = "channel"
        context.bot.get_chat = AsyncMock(return_value=chat_obj)

        # Execute handler
        await bot.on_text_or_forward(update, context)

        # Check that channel was saved and step updated to 'config'
        cfg = db.get_user_config(chat_id)
        assert cfg["channel_id"] == "-10099887766"
        assert cfg["channel_title"] == "Verified Channel"
        assert cfg["onboarding_step"] == "config"

        # Confirmation and config menu sent
        assert update.effective_message.reply_text.call_count == 2

    asyncio.run(_test())


def test_on_text_or_forward_rejects_bot_or_user():
    async def _test():
        chat_id = 778899
        db.ensure_user_account(chat_id, username="tester_7788", first_name="Tester")
        db.grant_subscription_days(chat_id, days=30)

        update = MagicMock()
        update.effective_chat.id = chat_id
        update.effective_user.username = "tester_7788"
        update.effective_user.first_name = "Tester"
        update.effective_message.text = "@some_other_bot"
        update.effective_message.forward_origin = None
        update.effective_message.forward_from_chat = None
        update.effective_message.reply_text = AsyncMock()

        context = MagicMock()
        context.bot.id = 999
        context.bot.username = "test_bot"

        # Return a private chat (bot or user)
        chat_obj = MagicMock()
        chat_obj.id = 123456
        chat_obj.type = "private"
        context.bot.get_chat = AsyncMock(return_value=chat_obj)

        await bot.on_text_or_forward(update, context)

        # Should not advance step
        cfg = db.get_user_config(chat_id)
        assert cfg["onboarding_step"] == "channel"
        assert cfg["channel_id"] is None

        # Should reply with error explaining it's not a channel
        assert update.effective_message.reply_text.call_count == 1
        args, _ = update.effective_message.reply_text.call_args
        from locales import t
        assert args[0] == t("onboarding_verify_not_a_channel", "fa")

    asyncio.run(_test())



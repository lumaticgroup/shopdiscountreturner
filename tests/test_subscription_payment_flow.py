"""
Automated unit tests for subscription, payment requests, free trial anti-abuse,
admin approval flow, deal delivery gating, and web admin API.
"""

from datetime import datetime, timezone
import pytest
from unittest.mock import AsyncMock, MagicMock
from fastapi.testclient import TestClient

import bot
import config
import db
from web_admin import app


@pytest.fixture(autouse=True)
def setup_test_db(tmp_path, monkeypatch):
    test_db = str(tmp_path / "test_subs.db")
    monkeypatch.setattr(config, "DB_PATH", test_db)
    monkeypatch.setattr(config, "ADMIN_PASSWORD", "secret123")
    monkeypatch.setattr(config, "ADMIN_CHAT_IDS", {9999})
    db.init_db()


def test_username_cleaning_and_account_upsert():
    chat_id = 1001
    acc = db.ensure_user_account(chat_id, username="@TestUser_99", first_name="Ali")
    assert acc["username"] == "testuser_99"
    assert acc["first_name"] == "Ali"
    assert acc["trial_used"] == 0
    assert acc["subscription_status"] == "none"

    # Idempotent update
    acc2 = db.ensure_user_account(chat_id, username="testuser_99", first_name="Ali Updated")
    assert acc2["first_name"] == "Ali Updated"
    assert acc2["username"] == "testuser_99"


def test_free_trial_grant_and_anti_abuse():
    chat_id1 = 2001
    username = "shopper_vip"
    db.ensure_user_account(chat_id1, username=username)

    # 1. First grant should succeed with 3 days
    ok, key = db.grant_free_trial(chat_id1, username=username, trial_days=3)
    assert ok is True
    assert key == "trial_granted"

    sub = db.get_user_subscription(chat_id1)
    assert sub["is_active"] is True
    assert sub["status"] == "trial"
    assert sub["trial_used"] == 1
    assert sub["remaining_days"] == 3

    # 2. Second grant on same user should fail
    ok2, key2 = db.grant_free_trial(chat_id1, username=username, trial_days=3)
    assert ok2 is False
    assert key2 == "trial_already_used"

    # 3. Abuse prevention: another chat_id claiming trial with the SAME username must fail
    chat_id2 = 2002
    db.ensure_user_account(chat_id2, username=username)
    ok3, key3 = db.grant_free_trial(chat_id2, username=username, trial_days=3)
    assert ok3 is False
    assert key3 == "trial_already_used"


def test_payment_request_flow():
    chat_id = 3001
    db.ensure_user_account(chat_id, username="buyer_one")

    # Request in AED
    sub_aed = db.request_subscription_payment(chat_id, currency="AED")
    assert sub_aed["status"] == "pending_approval"
    assert sub_aed["currency_pref"] == "AED"
    assert db.is_subscription_active(chat_id) is False

    # Request in Toman
    sub_toman = db.request_subscription_payment(chat_id, currency="TOMAN")
    assert sub_toman["status"] == "pending_approval"
    assert sub_toman["currency_pref"] == "TOMAN"
    assert db.is_subscription_active(chat_id) is False


def test_admin_grant_and_extension():
    chat_id = 4001
    db.ensure_user_account(chat_id, username="premium_user")

    # Grant 30 days
    sub = db.grant_subscription_days(chat_id, days=30)
    assert sub["is_active"] is True
    assert sub["status"] == "active"
    assert sub["remaining_days"] == 30

    # Grant additional 30 days (total 60)
    sub2 = db.grant_subscription_days(chat_id, days=30)
    assert sub2["is_active"] is True
    assert sub2["remaining_days"] in (59, 60)


def test_revocation_and_reset_trial():
    chat_id = 5001
    db.ensure_user_account(chat_id, username="cancel_user")
    db.grant_subscription_days(chat_id, days=15)
    assert db.is_subscription_active(chat_id) is True

    # Revoke
    rev = db.revoke_subscription(chat_id)
    assert rev["status"] == "expired"
    assert rev["is_active"] is False
    assert db.is_subscription_active(chat_id) is False

    # Reset trial
    db.grant_free_trial(chat_id, username="cancel_user")
    acc = db.get_user_account(chat_id)
    assert acc["trial_used"] == 1

    db.reset_user_trial(chat_id)
    acc2 = db.get_user_account(chat_id)
    assert acc2["trial_used"] == 0


def test_deal_delivery_gated_by_subscription(monkeypatch):
    import asyncio

    async def _run():
        active_chat = 7001
        expired_chat = 7002

        # Set up user 1 (active)
        db.ensure_user_account(active_chat, username="user_active")
        db.ensure_user_config(active_chat)
        db.set_user_config_channel(active_chat, "-1007001", "Active Channel")
        db.set_user_config_sites(active_chat, ["trendyol_tr"])
        db.set_user_config_finalized(active_chat, True)
        db.grant_subscription_days(active_chat, days=30)

        # Set up user 2 (expired)
        db.ensure_user_account(expired_chat, username="user_expired")
        db.ensure_user_config(expired_chat)
        db.set_user_config_channel(expired_chat, "-1007002", "Expired Channel")
        db.set_user_config_sites(expired_chat, ["trendyol_tr"])
        db.set_user_config_finalized(expired_chat, True)
        db.revoke_subscription(expired_chat)

        # Mock channel.post_user_channel_deals
        delivered_chats = []

        async def mock_post(bot, chat_id, channel_id, candidates, lang):
            delivered_chats.append(chat_id)
            return len(candidates)

        monkeypatch.setattr(bot.channel, "post_user_channel_deals", mock_post)
        monkeypatch.setattr(
            db,
            "list_user_channel_candidates",
            lambda chat_id, sites, category_ids, min_discount_pct, **kwargs: [{"id": 1, "title": "Discount Deal"}],
        )

        mock_context = MagicMock()
        mock_context.bot = AsyncMock()

        await bot.deliver_user_channels_job(mock_context)

        # Active user should have received deals; expired user should be skipped
        assert active_chat in delivered_chats
        assert expired_chat not in delivered_chats

    asyncio.run(_run())


def test_web_admin_api():
    client = TestClient(app)

    # 1. GET / returns HTML dashboard
    res = client.get("/")
    assert res.status_code == 200
    assert "Shop Discount Returner" in res.text

    # 2. Authentication check: without header should fail 401 when ADMIN_PASSWORD is set
    res_unauth = client.get("/api/users")
    assert res_unauth.status_code == 401

    # 3. GET /api/users with valid credentials
    headers = {"X-Admin-Password": "secret123"}
    db.ensure_user_account(8001, username="web_user_1", first_name="Reza")
    res_users = client.get("/api/users", headers=headers)
    assert res_users.status_code == 200
    data = res_users.json()
    assert "users" in data
    assert any(u["chat_id"] == 8001 for u in data["users"])

    # 4. POST /api/users/{chat_id}/grant
    res_grant = client.post(
        "/api/users/8001/grant",
        json={"days": 45},
        headers=headers,
    )
    assert res_grant.status_code == 200
    assert res_grant.json()["subscription"]["remaining_days"] in (44, 45)

    # 5. POST /api/users/{chat_id}/revoke
    res_revoke = client.post("/api/users/8001/revoke", headers=headers)
    assert res_revoke.status_code == 200
    assert res_revoke.json()["subscription"]["status"] == "expired"

    # 6. POST /api/users/{chat_id}/reset_trial
    res_reset = client.post("/api/users/8001/reset_trial", headers=headers)
    assert res_reset.status_code == 200
    assert res_reset.json()["subscription"]["trial_used"] == 0

"""Replay customer and admin actions through the registered Telegram handlers."""

import asyncio
import json
from urllib.parse import urlsplit
from unittest.mock import AsyncMock

import pytest
from telegram import Update
from telegram.request import BaseRequest

import bot
import channel
import config
import db
from scraper import stores
from scraper.models import ScrapedProduct


class TestBotAPI(BaseRequest):
    __test__ = False
    profile = {"id": 55, "is_bot": True, "first_name": "DiscountBot", "username": "discount_test_bot"}

    def __init__(self):
        self.calls = []
        self.messages = {}
        self.sequence = 300

    async def initialize(self):
        pass

    async def shutdown(self):
        pass

    async def do_request(self, url, method, request_data=None, **_):
        action = urlsplit(url).path.split("/")[-1]
        params = request_data.parameters if request_data else {}
        self.calls.append((action, params))
        if action == "getMe":
            result = self.profile
        elif action in ("sendMessage", "editMessageText"):
            if action == "sendMessage":
                self.sequence += 1
            message_id = params.get("message_id", self.sequence)
            result = {
                "message_id": message_id, "date": 1700000000, "from": self.profile,
                "chat": {"id": params["chat_id"], "type": "private"},
                "text": params["text"],
            }
            if params.get("reply_markup"):
                markup = params["reply_markup"]
                assert all(1 <= len(b["callback_data"].encode()) <= 64
                           for row in markup["inline_keyboard"] for b in row)
                result["reply_markup"] = markup
            self.messages[message_id] = result
        else:
            assert action in ("answerCallbackQuery", "deleteMessage"), action
            result = True
        return 200, json.dumps({"ok": True, "result": result}).encode()

    def last_message(self):
        for action, params in reversed(self.calls):
            if action in ("sendMessage", "editMessageText"):
                return self.messages[params.get("message_id", self.sequence)]
        raise AssertionError("The bot did not send a message")


class TestChat:
    __test__ = False

    def __init__(self, app, api):
        self.app, self.api = app, api
        self.seq = 1
        self.errors = []

        async def handler_error(update, context):
            self.errors.append(context.error)

        app.add_error_handler(handler_error)

    async def _update(self, **payload):
        self.seq += 1
        await self.app.process_update(
            Update.de_json({"update_id": self.seq, **payload}, self.app.bot),
        )
        assert self.errors == []

    async def message(self, text, chat_id=101):
        message = {
            "message_id": self.seq, "date": 1700000000, "text": text,
            "chat": {"id": chat_id, "type": "private"},
            "from": {"id": chat_id, "is_bot": False, "first_name": "Mahdi"},
        }
        if text.startswith("/"):
            message["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
        await self._update(message=message)

    async def tap(self, action, message=None, chat_id=101):
        message = message or self.api.last_message()
        await self._update(callback_query={
            "id": str(self.seq), "chat_instance": str(chat_id), "data": action,
            "from": {"id": chat_id, "is_bot": False, "first_name": "Mahdi"},
            "message": {**message, "chat": {"id": chat_id, "type": "private"}},
        })

    async def wait_for_text(self, expected):
        for _ in range(100):
            assert not self.errors
            if expected in self.api.last_message()["text"]:
                return self.api.last_message()
            await asyncio.sleep(0.001)
        raise AssertionError(f"Expected {expected!r}, got {self.api.last_message()['text']!r}")


def actions(message):
    return [b["callback_data"] for row in message.get("reply_markup", {}).get("inline_keyboard", []) for b in row]


@pytest.fixture
def prepare(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "bot.db"))
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "555:TEST_ONLY")
    monkeypatch.setattr(config, "TELEGRAM_CHANNEL_ID", "@test_only")
    monkeypatch.setattr(config, "ADMIN_CHAT_IDS", {101})
    monkeypatch.setattr(config, "DEFAULT_STOREFRONT", "trendyol_tr")
    monkeypatch.setattr(config, "PAGE_SIZE", 1)
    monkeypatch.setattr(bot, "_last_scrape_at", {})
    monkeypatch.setattr(bot, "_scrape_all_running", False)
    db.init_db()

    async def build_chat():
        monkeypatch.setattr(bot, "_scrape_lock", asyncio.Lock())
        monkeypatch.setattr(bot, "_channel_lock", asyncio.Lock())
        api = TestBotAPI()
        make_builder = bot.Application.builder
        monkeypatch.setattr(bot.Application, "builder", lambda: make_builder().request(api).get_updates_request(api))
        app = bot._build_application()
        return TestChat(app, api)

    yield build_chat
    # Remove test stores from the process registry before restoring the normal DB path.
    for store in db.list_dynamic_stores(enabled_only=False):
        db.delete_dynamic_store(store["code"])
    stores.refresh_dynamic_stores()


def seed_product(category_id, product_id):
    product = ScrapedProduct(
        product_id=product_id, storefront="trendyol_tr", name=f"Shoes ({product_id})",
        brand="Zara", url=f"https://example.com/{product_id}", price=55, original_price=100,
        discount_pct=45, currency="TRY", category_id=category_id, is_outlet=True,
    )
    db.upsert_products([product])


@pytest.mark.parametrize("language", ["en", "fa"])
def test_customer_chat_navigation_search_and_refresh(prepare, monkeypatch, language):
    cat_id = db.upsert_category("trendyol_tr", "Shoes", "shoes", "Shoes", 0, None)
    for product_id in ("one", "two"):
        seed_product(cat_id, product_id)
    scrape = AsyncMock(return_value={"products": 2})
    monkeypatch.setattr(bot, "scrape_storefront", scrape)

    async def scenario():
        chat = await prepare()
        async with chat.app:
            await chat.app.start()
            try:
                await chat.message("/start")
                assert actions(chat.api.last_message()) == ["lang:fa", "lang:en"]
                await chat.tap(f"lang:{language}")
                assert db.get_language_pref(101) == language
                assert {"menu:top", "menu:search", "menu:settings", "menu:outlet"} <= set(actions(chat.api.last_message()))

                await chat.tap("menu:search")
                assert "menu:home" in actions(chat.api.last_message())
                await chat.message("Zara")
                assert "https://example.com/two" in chat.api.last_message()["text"]
                assert "menu:search" in actions(chat.api.last_message())
                await chat.tap("menu:search")
                await chat.tap("menu:home")
                before = len(chat.api.calls)
                await chat.message("Zara")
                assert len(chat.api.calls) == before

                await chat.message("/search _")
                assert "https://example.com/" not in chat.api.last_message()["text"]
                assert {"menu:search", "menu:storefront", "menu:home"} <= set(actions(chat.api.last_message()))

                await chat.message("/outlet")
                assert "https://example.com/two" in chat.api.last_message()["text"]
                await chat.tap("menu:categories")
                await chat.tap(f"cat:{cat_id}:0")
                first_page = chat.api.last_message()
                assert f"cat:{cat_id}:1" in actions(first_page)
                await chat.tap(f"cat:{cat_id}:1")
                assert f"cat:{cat_id}:2" not in actions(chat.api.last_message())

                await chat.tap("menu:discounts", first_page)
                fresh = await chat.wait_for_text(bot._text("refresh_fresh", language, store_name=bot._storefront_display("trendyol_tr", language)))
                assert "https://example.com/one" in fresh["text"]
                await chat.tap("menu:discounts")
                await chat.wait_for_text("Saved deals" if language == "en" else "تخفیف‌های ذخیره‌شده برای")
                assert scrape.await_count == 1

                bot._last_scrape_at.clear()
                scrape.return_value = {"error": "edge_blocked"}
                await chat.tap("menu:discounts")
                failure = await chat.wait_for_text("Showing saved deals" if language == "en" else "تخفیف‌های ذخیره‌شده را می‌بینید")
                assert "https://example.com/one" in failure["text"]
                assert "trendyol_tr" not in bot._last_scrape_at

                await chat.tap("menu:storefront")
                await chat.tap("sf:amazon_ae")
                assert "menu:top" in actions(chat.api.last_message())
                await chat.tap("sf:amazon_de")
                assert "sf:amazon_ae" in actions(chat.api.last_message())
                await chat.tap(f"cat:{cat_id}:0", first_page)
                assert "https://example.com/" not in chat.api.last_message()["text"]

                await chat.tap("menu:home")
                await chat.tap("menu:settings")
                await chat.tap("menu:digest")
                await chat.tap("menu:digest-on")
                assert db.is_subscribed(101)
                assert "UTC" in chat.api.last_message()["text"]
                await chat.message("/unsubscribe")
                assert not db.is_subscribed(101)
            finally:
                await chat.app.stop()

    asyncio.run(scenario())


def test_admin_confirmation_validation_and_publish_mode(prepare, monkeypatch):
    saved = {
        "code": "demo", "display_name": "Demo Store", "flow_type": "api",
        "base_url": "https://example.com", "currency": "USD", "storefront_code": "demo_us",
        "config": {"list_url": "https://example.com/deals", "fields": {
            "product_id": "$.id", "name": "$.name", "url": "$.url",
        }},
    }
    publish = AsyncMock(return_value=0)
    monkeypatch.setattr(channel, "post_qualifying_deals", publish)
    monkeypatch.setattr(bot, "scrape_storefront", AsyncMock(return_value={"products": 0}))

    async def scenario():
        chat = await prepare()
        async with chat.app:
            await chat.app.start()
            try:
                db.set_language_pref(101, "en")
                await chat.message("/admin")
                admin = chat.api.last_message()
                await chat.tap("admin:add_guide")
                await chat.tap("admin:samples")
                assert "```json" in chat.api.last_message()["text"]
                await chat.message("/addstore {")
                assert "Invalid JSON" in chat.api.last_message()["text"]
                invalid = {**saved, "config": {**saved["config"], "response_items_path": "$["}}
                await chat.message("/addstore " + json.dumps(invalid))
                assert "Check the JSON paths" in chat.api.last_message()["text"]
                assert db.get_dynamic_store("demo") is None
                await chat.message("/addstore " + json.dumps(saved))
                assert db.get_dynamic_store("demo")

                await chat.tap("admin:del:demo")
                prompt = chat.api.last_message()
                confirm, cancel = actions(prompt)
                assert db.get_dynamic_store("demo")

                await chat.tap(confirm, prompt, chat_id=102)
                assert chat.api.calls[-1][0] == "answerCallbackQuery"
                assert chat.api.calls[-1][1]["show_alert"]
                assert db.get_dynamic_store("demo")
                await chat.tap(cancel, prompt)
                assert db.get_dynamic_store("demo")
                await chat.tap(confirm, prompt)
                assert db.get_dynamic_store("demo")

                await chat.message("/delstore demo")
                confirm, _ = actions(chat.api.last_message())
                db.set_dynamic_store_enabled("demo", False)
                await chat.tap(confirm)
                assert db.get_dynamic_store("demo")
                assert "store changed" in chat.api.last_message()["text"]

                await chat.message("/delstore demo")
                confirm, _ = actions(chat.api.last_message())
                await chat.tap(confirm)
                assert db.get_dynamic_store("demo") is None
                assert "deleted" in chat.api.last_message()["text"]

                await chat.tap("menu:publish", admin)
                assert "pub:now" in actions(chat.api.last_message())
                await chat.tap("pub:now")
                await chat.wait_for_text("No new deals")
                publish.assert_not_awaited()

                cat_id = db.upsert_category("trendyol_tr", "Shoes", "shoes", "Shoes", 0, None)
                seed_product(cat_id, "one")
                await chat.tap("pub:now")
                await chat.wait_for_text("Couldn’t post")
                publish.assert_awaited_once()
                publish.reset_mock()

                db.set_setting("publish_mode", "manual")
                await bot.daily_digest_job(type("Context", (), {"bot": chat.app.bot})())
                publish.assert_not_awaited()

                await chat.tap("admin:scrape_all", admin)
                await chat.wait_for_text("Succeeded:")
            finally:
                await chat.app.stop()

    asyncio.run(scenario())

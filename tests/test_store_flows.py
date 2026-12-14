"""Exercise shared bot flows for existing and newly registered storefronts.

SQLite is real and isolated; Telegram and retailer calls never leave the tests.
"""

import asyncio
import json
import sqlite3
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from telegram.error import BadRequest, Forbidden
from telegram.ext import CommandHandler

import bot
import channel
import config
import db
import env_stores
from formatters import escape_md_v2
from scraper.models import ScrapedProduct
from scraper import stores

STOREFRONT_CODES = tuple(stores.STOREFRONTS)


@pytest.fixture(autouse=True)
def isolated_runtime(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "discounts.db"))
    monkeypatch.setattr(config, "TELEGRAM_CHANNEL_ID", "@test_channel")
    monkeypatch.setattr(config, "CHANNEL_MIN_DISCOUNT_PCT", 35)
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 35)
    monkeypatch.setattr(config, "ADMIN_CHAT_IDS", set())
    monkeypatch.setattr(bot, "_last_scrape_at", {})
    monkeypatch.setattr(bot, "_source_locks", {})
    async def locks():
        return asyncio.Lock(), asyncio.Lock()

    scrape_lock, channel_lock = asyncio.run(locks())
    monkeypatch.setattr(bot, "_scrape_lock", scrape_lock)
    monkeypatch.setattr(bot, "_channel_lock", channel_lock)
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    db.init_db()


def seed_deal(code, *, image=False):
    sf = stores.STOREFRONTS[code]
    category_id = db.upsert_category(code, "Shoes", "shoes", "Shoes", 0, None)
    product = ScrapedProduct(
        product_id="shared-id", storefront=code, name=f"Shoes {code}",
        url=f"https://example.com/{code}/product", price=50, original_price=100,
        discount_pct=50, currency=sf.currency, category_id=category_id,
        image_url="https://example.com/product.jpg" if image else None,
    )
    db.upsert_products([product])
    return product


def test_categories_distinguish_blocked_sources_and_hide_empty_departments(monkeypatch):
    chat = 123
    db.set_language_pref(chat, "en")
    db.set_storefront_pref(chat, "trendyol_tr")
    error = bot.EdgeBlocked("HTTP 403")
    monkeypatch.setattr(bot, "scrape_storefront", AsyncMock(side_effect=error))
    assert not asyncio.run(bot._scrape_with_status("trendyol_tr"))
    text, markup, _ = bot._build_categories(chat)
    assert "limiting access" in text
    assert markup.inline_keyboard[0][0].callback_data == "menu:storefront"

    db.set_storefront_pref(chat, "amazon_sa")
    db.upsert_category("amazon_sa", "Empty", "empty", "Empty", 0, None)
    seed_deal("amazon_sa")
    _, markup, _ = bot._build_categories(chat)
    labels = [button.text for row in markup.inline_keyboard for button in row]
    assert "Shoes (1)" in labels and not any("Empty" in label for label in labels)


def telegram_client():
    message = SimpleNamespace(message_id=101, edit_text=AsyncMock())
    return SimpleNamespace(send_photo=AsyncMock(return_value=message),
                           send_message=AsyncMock(return_value=message))


@pytest.mark.parametrize("code", STOREFRONT_CODES)
@pytest.mark.parametrize("lang", ["fa", "en"])
def test_store_selection_updates_browsing_and_subscription(code, lang):
    chat_id = 123
    product = seed_deal(code)
    db.set_language_pref(chat_id, lang)
    db.add_subscriber(chat_id)
    query = SimpleNamespace(data="sf:" + code, message=SimpleNamespace(chat_id=chat_id),
                            answer=AsyncMock(), edit_message_text=AsyncMock())

    asyncio.run(bot.on_callback(SimpleNamespace(callback_query=query), SimpleNamespace()))

    assert db.get_storefront_pref(chat_id) == code
    assert db.list_subscribers()[0]["storefront_pref"] == code
    assert escape_md_v2(bot._storefront_display(code, lang)) in query.edit_message_text.call_args.args[0]
    text, _, _ = bot._build_top(chat_id)
    assert product.url in text and product.currency in text
    _, keyboard, _ = bot._build_categories(chat_id)
    assert keyboard.inline_keyboard[0][0].callback_data == f"cat:{product.category_id}:0"
    assert db.search_products(code, "Shoes")[0]["product_id"] == product.product_id

    query.data = f"cat:{product.category_id}:0"
    asyncio.run(bot.on_callback(SimpleNamespace(callback_query=query), SimpleNamespace()))
    markup = query.edit_message_text.call_args.kwargs["reply_markup"]
    assert any(button.callback_data == f"catpref:set:{product.category_id}"
               for row in markup.inline_keyboard for button in row)

    query.data = f"catpref:set:{product.category_id}"
    asyncio.run(bot.on_callback(SimpleNamespace(callback_query=query), SimpleNamespace()))
    assert db.get_category_pref(chat_id, code) == {"id": product.category_id, "breadcrumb": "Shoes"}
    markup = query.edit_message_text.call_args.kwargs["reply_markup"]
    assert any(button.callback_data == f"catpref:clear:{product.category_id}"
               for row in markup.inline_keyboard for button in row)


def test_category_preferences_persist_and_scope_user_results(monkeypatch):
    chat_id, user_id, other_user_id = -123, 123, 456
    store, other_store = "amazon_ae", "amazon_sa"
    shoes = seed_deal(store)
    other_shoes = seed_deal(other_store)
    sneakers_id = db.upsert_category(store, "Sneakers", "sneakers", "Shoes > Sneakers", 1, shoes.category_id)
    bags_id = db.upsert_category(store, "Bags", "bags", "Bags", 0, None)
    sneakers = replace(shoes, product_id="sneakers", name="Sale sneakers", category_id=sneakers_id,
                       is_outlet=True, url="https://example.com/sneakers")
    bags = replace(shoes, product_id="bags", name="Sale bags", category_id=bags_id,
                   is_outlet=True, url="https://example.com/bags")
    db.upsert_products([sneakers, bags])
    db.set_language_pref(chat_id, "en")
    db.set_storefront_pref(chat_id, store)
    db.set_language_pref(user_id, "en")
    db.set_storefront_pref(user_id, store)
    db.add_subscriber(user_id)
    query = SimpleNamespace(message=SimpleNamespace(chat_id=chat_id), answer=AsyncMock(),
                            edit_message_text=AsyncMock())
    update = SimpleNamespace(callback_query=query, effective_user=SimpleNamespace(id=user_id))

    def select(data):
        query.data = data
        asyncio.run(bot.on_callback(update, SimpleNamespace()))

    select(f"catpref:set:{other_shoes.category_id}")
    assert db.get_category_pref(user_id, store) is None
    select(f"catpref:set:{shoes.category_id}")
    assert db.set_category_pref(user_id, other_store, other_shoes.category_id)
    assert db.set_category_pref(other_user_id, store, bags_id)
    db.init_db()

    assert db.get_category_pref(user_id, store)["id"] == shoes.category_id
    assert db.get_category_pref(user_id, other_store)["id"] == other_shoes.category_id
    assert db.get_category_pref(other_user_id, store)["id"] == bags_id
    top, _, _ = bot._build_top(chat_id, user_id=user_id)
    outlet, _, _ = bot._build_top(chat_id, outlet_only=True, user_id=user_id)
    assert shoes.url in top and sneakers.url in top and bags.url not in top
    assert sneakers.url in outlet and bags.url not in outlet and shoes.url not in outlet

    message = SimpleNamespace(reply_text=AsyncMock())
    asyncio.run(bot._send_search_results(message, chat_id, "sale", user_id=user_id))
    search = message.reply_text.call_args.args[0]
    assert sneakers.url in search and bags.url not in search

    monkeypatch.setattr(bot, "_last_scrape_at", {store: bot.time.time()})
    asyncio.run(bot._execute_discounts(None, chat_id, query, user_id=user_id))
    refresh = query.edit_message_text.call_args.args[0]
    assert sneakers.url in refresh and bags.url not in refresh

    monkeypatch.setattr(bot, "_scrape_all", AsyncMock(return_value=([], [])))
    client = telegram_client()
    asyncio.run(bot.daily_digest_job(SimpleNamespace(bot=client)))
    digest = client.send_message.call_args.kwargs["text"]
    assert sneakers.url in digest and bags.url not in digest

    select(f"catpref:clear:{shoes.category_id}")
    assert db.get_category_pref(user_id, store) is None
    assert db.get_category_pref(user_id, other_store)["id"] == other_shoes.category_id
    assert db.get_category_pref(other_user_id, store)["id"] == bags_id
    top, _, _ = bot._build_top(chat_id, user_id=user_id)
    assert bags.url in top and sneakers.url in top


def test_channel_keeps_same_product_ids_separate_and_reposts_only_better_deals():
    products = [seed_deal(code) for code in STOREFRONT_CODES]
    client = telegram_client()

    assert asyncio.run(channel.post_qualifying_deals(client)) == len(products)
    assert client.send_message.await_count == len(products)
    assert asyncio.run(channel.post_qualifying_deals(client)) == 0

    product = next(p for p in products if p.storefront == "modanisa_uae")
    product.price, product.discount_pct = 35, 65
    db.upsert_products([product])
    assert asyncio.run(channel.post_qualifying_deals(client)) == 1
    assert product.url in client.send_message.call_args.kwargs["text"]
    assert not db.list_channel_candidates(35)


def test_channel_image_failure_falls_back_to_text_and_records_success():
    product = seed_deal("modanisa_uae", image=True)
    client = telegram_client()
    client.send_photo.side_effect = BadRequest("Wrong file identifier/HTTP URL specified")

    assert asyncio.run(channel.post_qualifying_deals(client)) == 1
    client.send_photo.assert_awaited_once()
    client.send_message.assert_awaited_once()
    assert product.url in client.send_message.call_args.kwargs["text"]
    assert not db.list_channel_candidates(35)


def test_failed_channel_posts_are_not_marked_as_delivered():
    seed_deal("levelshoes_uae", image=True)
    client = telegram_client()
    client.send_photo.side_effect = Forbidden("Bot is not a member of the channel")

    assert asyncio.run(channel.post_qualifying_deals(client)) == 0
    client.send_photo.assert_awaited_once()
    client.send_message.assert_not_awaited()
    assert len(db.list_channel_candidates(35)) == 1


@pytest.mark.parametrize("job_name", ["daily_digest_job", "auto_publish_job"])
def test_scheduled_jobs_include_all_stores_and_survive_one_store_failure(monkeypatch, job_name):
    async def scrape(code, **kwargs):
        if code == "levelshoes_uae":
            raise RuntimeError("Simulated retailer outage")
        return {"products": 0, "categories": 0, "dry_run": False}

    scrape_mock = AsyncMock(side_effect=scrape)
    publish_mock = AsyncMock(return_value=0)
    monkeypatch.setattr(bot, "scrape_storefront", scrape_mock)
    monkeypatch.setattr(channel, "post_qualifying_deals", publish_mock)
    db.set_setting("publish_mode", "auto")
    product = seed_deal("modanisa_uae")
    db.add_subscriber(123)
    db.set_storefront_pref(123, product.storefront)
    db.set_language_pref(123, "en")
    client = telegram_client()

    asyncio.run(getattr(bot, job_name)(SimpleNamespace(bot=client)))

    assert sorted(call.args[0] for call in scrape_mock.await_args_list) == sorted(STOREFRONT_CODES)
    publish_mock.assert_awaited_once_with(client)
    if job_name == "daily_digest_job":
        client.send_message.assert_awaited_once()
        assert product.url in client.send_message.call_args.kwargs["text"]
        assert client.send_message.call_args.kwargs["chat_id"] == 123


def test_manual_publish_mode_does_not_scrape_or_post(monkeypatch):
    scrape = AsyncMock()
    publish = AsyncMock()
    monkeypatch.setattr(bot, "scrape_storefront", scrape)
    monkeypatch.setattr(channel, "post_qualifying_deals", publish)
    db.set_setting("publish_mode", "manual")

    asyncio.run(bot.auto_publish_job(SimpleNamespace(bot=telegram_client())))

    scrape.assert_not_awaited()
    publish.assert_not_awaited()


def test_periodic_catalog_refresh_does_not_depend_on_channel(monkeypatch):
    scrape = AsyncMock(return_value=(len(STOREFRONT_CODES), []))
    publish = AsyncMock()
    monkeypatch.setattr(bot, "_scrape_all", scrape)
    monkeypatch.setattr(channel, "post_qualifying_deals", publish)
    db.set_setting("publish_mode", "manual")
    asyncio.run(bot.scheduled_catalog_job(SimpleNamespace(bot=telegram_client())))
    scrape.assert_awaited_once()
    publish.assert_not_awaited()


def test_startup_fetches_empty_storefronts_without_publishing(monkeypatch):
    populated = "amazon_ae"
    seed_deal(populated)
    monkeypatch.setattr(config, "MAX_PAGES_PER_CATEGORY", 5)
    scrape = AsyncMock(return_value={"products": 0})
    publish = AsyncMock()
    monkeypatch.setattr(bot, "scrape_storefront", scrape)
    monkeypatch.setattr(channel, "post_qualifying_deals", publish)
    db.set_setting("publish_mode", "auto")

    asyncio.run(bot.initial_catalog_refresh_job(SimpleNamespace(bot=telegram_client())))

    assert [call.args[0] for call in scrape.await_args_list] == [code for code in STOREFRONT_CODES if code != populated]
    assert all(call.kwargs["max_pages_per_category"] == 1 for call in scrape.await_args_list)
    publish.assert_not_awaited()


def test_startup_registers_commands_and_scheduled_jobs(monkeypatch):
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "123456:TEST_TOKEN_ONLY")

    async def check_application():
        app = bot._build_application()
        commands = {command for handler in app.handlers[0]
                    if isinstance(handler, CommandHandler) for command in handler.commands}
        assert {"start", "storefront", "categories", "discounts", "search",
                "subscribe", "publish", "admin", "admin_login"} <= commands
        assert {job.name for job in app.job_queue.jobs()} == {
            "initial_catalog_refresh", "daily_discount_digest", "auto_publish",
        }
        await app.shutdown()

    asyncio.run(check_application())


def test_dynamic_store_reload_preserves_new_static_stores():
    # Restore the dictionaries in-place so imports held by bot.py remain valid.
    original_stores = stores.STORES.copy()
    original_storefronts = stores.STOREFRONTS.copy()
    spec = {
        "code": "testshop", "display_name": "Test Shop", "flow_type": "api",
        "base_url": "https://example.com", "currency": "USD", "storefront_code": "testshop_us",
        "config": {"list_url": "https://example.com/products", "fields": {"product_id": "$.id"}},
    }
    parsed = env_stores.load_env_stores({"STORE_TESTSHOP": json.dumps(spec)})
    assert len(parsed) == 1
    try:
        db.upsert_dynamic_store(**parsed[0], enabled=True, created_by=None)
        assert stores.refresh_dynamic_stores() == 1
        assert set(STOREFRONT_CODES) <= set(stores.STOREFRONTS)
        assert stores.store_for_storefront("testshop_us").code == "testshop"
        for code in STOREFRONT_CODES:
            assert stores.STOREFRONTS[code] is original_storefronts[code]
        db.set_dynamic_store_enabled("testshop", False)
        assert stores.refresh_dynamic_stores() == 0
        assert set(stores.STOREFRONTS) == set(STOREFRONT_CODES)
    finally:
        stores.STORES.clear()
        stores.STORES.update(original_stores)
        stores.STOREFRONTS.clear()
        stores.STOREFRONTS.update(original_storefronts)


def test_database_reinitialization_preserves_existing_products_and_preferences():
    product = seed_deal("trendyol_tr")
    db.set_storefront_pref(123, "modanisa_uae")
    db.set_language_pref(123, "en")
    db.init_db()

    assert db.top_discounts("trendyol_tr")[0]["product_id"] == product.product_id
    assert db.get_storefront_pref(123) == "modanisa_uae"
    assert db.get_language_pref(123) == "en"
    with sqlite3.connect(config.DB_PATH) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        codes = {row[0] for row in connection.execute("SELECT code FROM storefronts")}
        assert codes == set(STOREFRONT_CODES)


def test_category_can_be_saved_before_the_first_qualifying_deal():
    code = "koton_tr"
    chat_id = 123
    category_id = db.upsert_category(code, "Kadın", "kadin", "Kadın", 0, None)
    db.set_storefront_pref(chat_id, code)
    _, keyboard, _ = bot._build_categories(chat_id)
    assert any(b.callback_data == f"cat:{category_id}:0"
               for row in keyboard.inline_keyboard for b in row)

    query = SimpleNamespace(data=f"cat:{category_id}:0",
                            message=SimpleNamespace(chat_id=chat_id),
                            answer=AsyncMock(), edit_message_text=AsyncMock())
    update = SimpleNamespace(callback_query=query)
    asyncio.run(bot.on_callback(update, SimpleNamespace()))
    keyboard = query.edit_message_text.call_args.kwargs["reply_markup"]
    assert any(b.callback_data == f"catpref:set:{category_id}"
               for row in keyboard.inline_keyboard for b in row)

    query.data = f"catpref:set:{category_id}"
    asyncio.run(bot.on_callback(update, SimpleNamespace()))
    db.init_db()
    assert db.get_category_pref(chat_id, code)["id"] == category_id
    assert db.get_category_pref(chat_id + 1, code) is None
    assert not db.set_category_pref(chat_id, "hepsiburada_tr", category_id)

    sf = stores.STOREFRONTS[code]
    product = ScrapedProduct(product_id="later-sale", storefront=code, name="Dress",
                             url="https://www.koton.com/dress/", price=50, original_price=100,
                             discount_pct=50, currency=sf.currency, category_id=category_id)
    db.upsert_products([product])
    assert product.url in bot._build_top(chat_id)[0]

    query.data = f"catpref:clear:{category_id}"
    asyncio.run(bot.on_callback(update, SimpleNamespace()))
    assert db.get_category_pref(chat_id, code) is None


def test_search_matches_turkish_names_brands_and_literal_characters():
    product = seed_deal("derimod_tr")
    product.name = "Kadın İÇ GİYİM %50_A!"
    product.brand = "ÖZEL"
    db.upsert_products([product])
    for term in ("Kadın İÇ", "kadın iç", "KADIN İÇ", "giyim", "özel", "%50_a!"):
        assert db.search_products("derimod_tr", term, category_id=product.category_id)
    for term in ("50%a", "50__a", "50_a!!"):
        assert not db.search_products("derimod_tr", term)
    assert not db.search_products("kiabi_uae", "özel")


def test_http_refresh_completes_while_browser_is_stalled(monkeypatch):
    codes = ["shein_tr", "shein_uae", "amazon_ae", "kiabi_uae"]
    monkeypatch.setattr(bot, "STOREFRONTS", {c: stores.STOREFRONTS[c] for c in codes})

    async def exercise():
        browser_started = asyncio.Event()
        release = asyncio.Event()
        http_finished = asyncio.Event()
        calls = []

        async def scrape(code, **kwargs):
            calls.append(code)
            if code == "shein_tr":
                browser_started.set()
                await release.wait()
                return {"error": "risk_challenge"}
            if code == "kiabi_uae":
                http_finished.set()
            return {"products": 0}

        monkeypatch.setattr(bot, "scrape_storefront", scrape)
        task = asyncio.create_task(bot._scrape_all())
        await asyncio.wait_for(browser_started.wait(), timeout=1)
        await asyncio.wait_for(http_finished.wait(), timeout=1)
        assert "shein_uae" not in calls
        release.set()
        assert await task == (3, ["shein_tr"])
        assert sorted(calls) == sorted(codes)

    asyncio.run(exercise())


def test_simultaneous_customers_share_one_refresh(monkeypatch):
    code = "kiabi_uae"
    for uid in (11, 12):
        db.set_storefront_pref(uid, code)
    db.set_setting("publish_mode", "manual")
    scrape = AsyncMock(return_value={"products": 0})
    monkeypatch.setattr(bot, "scrape_storefront", scrape)

    async def exercise():
        await asyncio.gather(*(bot._execute_discounts(telegram_client(), uid) for uid in (11, 12)))

    asyncio.run(exercise())
    scrape.assert_awaited_once()


def test_block_survives_restart_and_recovery_clears_notice(monkeypatch):
    code = "shein_tr"
    seed_deal(code)
    db.set_storefront_pref(123, code)
    db.set_language_pref(123, "en")
    scrape = AsyncMock(side_effect=[{"error": "edge_blocked"}, {"products": 0}])
    monkeypatch.setattr(bot, "scrape_storefront", scrape)
    assert not asyncio.run(bot._scrape_with_status(code))
    db.init_db()
    assert not asyncio.run(bot._scrape_with_status(code))
    assert scrape.await_count == 1
    text = bot._build_top(123)[0]
    assert "Showing saved deals" in text and "UTC" in text and "limiting access" in text
    until = bot._failure(code)["until"]
    monkeypatch.setattr(bot, "time", SimpleNamespace(time=lambda: 1 + until))
    assert asyncio.run(bot._scrape_with_status(code))
    assert not bot._failure(code)
    assert "Showing saved deals" not in bot._build_top(123)[0]


def test_timeout_releases_capacity_and_does_not_mark_fresh(monkeypatch):
    monkeypatch.setattr(config, "HTTP_REFRESH_TIMEOUT", 0.02)
    code = "watsons_uae"

    async def stalled(*args, **kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr(bot, "scrape_storefront", stalled)
    assert not asyncio.run(bot._refresh_one(code, 1))
    assert bot._failure(code)["reason"] == "timeout"
    assert not bot._cached(code)
    assert not bot._http_slots.locked()


def test_rate_limit_deadline_is_never_shortened(monkeypatch):
    import httpx
    code = "bodyshop_uae"
    request = httpx.Request("GET", "https://example.org/")
    response = httpx.Response(429, headers={"Retry-After": "7200"}, request=request)
    error = httpx.HTTPStatusError("busy", request=request, response=response)
    before = bot.time.time()
    monkeypatch.setattr(bot, "scrape_storefront", AsyncMock(side_effect=error))
    assert not asyncio.run(bot._scrape_with_status(code))
    assert bot._failure(code)["until"] >= before + 7200

"""Run with python -m scripts.check_storefronts CODE [CODE ...] using public listings."""

import asyncio
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock

import config


async def check(code, uid):
    import bot
    import db
    from scraper import get_storefront, scrape_storefront

    result = await scrape_storefront(code, max_pages_per_category=config.MAX_PAGES_PER_CATEGORY)
    rows = db.top_discounts(code, limit=10000)
    categories = db.list_top_categories(code)
    print(code, result, "active", len(rows), "categories", [(c["name"], c["product_count"]) for c in categories])
    assert result["items"] and categories
    assert len(rows) == result["products"]
    for row in rows:
        assert row["currency"] == get_storefront(code).currency and row["category_id"]
        assert 0 < row["price"] < row["original_price"]
        assert row["discount_pct"] >= config.MIN_DISCOUNT_PCT
        assert row["url"].startswith("https://")
    for lang in ("fa", "en"):
        db.set_language_pref(uid, lang)
        q = SimpleNamespace(message=SimpleNamespace(chat_id=uid), answer=AsyncMock(), edit_message_text=AsyncMock())
        update = SimpleNamespace(callback_query=q, effective_user=SimpleNamespace(id=uid))

        async def click(data):
            q.data = data
            await bot.on_callback(update, SimpleNamespace())

        await click("sf:" + code)
        assert db.get_storefront_pref(uid) == code
        children = [c for root in categories for c in db.list_child_categories(root["id"])]
        for category in categories + children:
            if rows and category.get("product_count") == 0:
                continue
            cid = category["id"]
            await click(f"cat:{cid}:0")
            markup = q.edit_message_text.call_args.kwargs["reply_markup"]
            assert any(b.callback_data == f"catpref:set:{cid}" for line in markup.inline_keyboard for b in line)
            await click(f"catpref:set:{cid}")
            assert db.get_category_pref(uid, code)["id"] == cid
            assert not db.get_category_pref(uid + 1, code)
            if rows:
                first = db.top_discounts(code, category_id=cid)[0]
                assert first["url"] in bot._build_top(uid, user_id=uid)[0]
                term = first["name"][:40]
                matches = db.search_products(code, term, category_id=cid)
                message = SimpleNamespace(reply_text=AsyncMock())
                await bot._send_search_results(message, uid, term, user_id=uid)
                assert matches[0]["url"] in message.reply_text.call_args.args[0]
            await click(f"catpref:clear:{cid}")
            assert not db.get_category_pref(uid, code)
    print(code, "OK" if rows else "NO QUALIFYING DEALS")


async def main(codes):
    import db

    db.init_db()
    print("Minimum discount", config.MIN_DISCOUNT_PCT)
    limit = asyncio.Semaphore(3)

    async def run(code, uid):
        async with limit:
            await check(code, uid)

    outcomes = await asyncio.gather(*(run(code, 1000 + i * 2) for i, code in enumerate(codes)),
                                    return_exceptions=True)
    for code, error in zip(codes, outcomes):
        if error:
            import traceback
            print(code, "FAILED")
            traceback.print_exception(error)
    return int(any(outcomes))


if __name__ == "__main__":
    if len(sys.argv) < 2 or not __debug__:
        sys.exit(__doc__)
    with TemporaryDirectory() as directory:
        config.DB_PATH = directory + "/check.db"
        sys.exit(asyncio.run(main(sys.argv[1:])))

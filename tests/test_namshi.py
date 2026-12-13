import asyncio
import json
from datetime import datetime, timedelta

import httpx
import pytest

import config
import db
from scraper.stores import namshi

ID = "88b44a9c-ba21-45c3-8aca-941e70a42c1c"
PATH = "/deal/" + ID
URL = "https://www.namshi.com/uae-en/buy-crossbody-camera-bag/V123ABC/p/"
CARD = f"""
<article class="v3Card"><span class="v3CardCategory">Namshi • Electronics</span>
<a class="v3CardTitle" href="{PATH}">Crossbody camera bag</a>
<span class="v3CardPrice">AED 211</span><span class="v3CardOrigPrice">AED 627</span>
<a class="cta" href="{URL}" data-deal-id="{ID}">Grab Deal</a></article>
"""


def detail(published, **changes):
    offer = dict(priceCurrency="AED", availability="https://schema.org/InStock",
                 url=URL, offerCount=1, lowPrice="211", highPrice="211")
    offer.update(changes)
    data = dict(name="Crossbody camera bag", offers=offer, url=namshi.SOURCE + PATH)
    data["@type"] = "Product"
    return (f'<script type="application/ld+json">{json.dumps(data)}</script>'
            '<span style="text-decoration:line-through">AED 627</span>'
            f'<p><span class="material-symbols-outlined">schedule</span>{published:%d %B %Y}</p>')


def test_market_threshold_and_unconditional_prices(monkeypatch):
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 66)
    items, categories, candidates = namshi._listing(CARD)
    assert items == 1 and categories == {"Bags & Accessories"}
    product, _ = candidates[PATH]
    assert product.product_id == "V123ABC" and product.discount_pct == 66
    for old, new in [("/uae-en/", "/saudi-en/"), ("www.namshi.com", "example.com"),
                     ("AED 211", "SAR 211"), ("Crossbody camera bag", "Use code SAVE")]:
        assert not namshi._listing(CARD.replace(old, new))[2]
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 67)
    assert namshi._listing(CARD) == (1, categories, {})


def test_detail_confirms_same_offer_and_publication_date(monkeypatch):
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 35)
    product, _ = namshi._listing(CARD)[2][PATH]
    now = datetime(2026, 12, 13, 12, tzinfo=namshi.UAE)
    expiry = datetime(2026, 12, 15, tzinfo=namshi.UAE)
    assert namshi._confirmed(detail(now), PATH, product, now) == int(expiry.timestamp())
    assert not namshi._confirmed(detail(now), PATH, product, expiry)
    assert not namshi._confirmed(detail(now + timedelta(days=1)), PATH, product, now)
    for change in [dict(url=URL+"x"), dict(priceCurrency="TRY"), dict(lowPrice="200"),
                   dict(availability="https://schema.org/OutOfStock")]:
        assert not namshi._confirmed(detail(now, **change), PATH, product, now)
    assert not namshi._confirmed(detail(now).replace("AED 627", "AED 999"), PATH, product, now)


def test_partial_refresh_keeps_previous_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 35)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "namshi.db"))
    db.init_db()
    real_client = httpx.AsyncClient
    status = 200

    def response(request):
        if str(request.url) == namshi.LISTING:
            return httpx.Response(200, text=CARD)
        assert str(request.url) == namshi.SOURCE + PATH
        return httpx.Response(status, text=detail(datetime.now(namshi.UAE)))

    monkeypatch.setattr(namshi.httpx, "AsyncClient", lambda **kw: real_client(
        transport=httpx.MockTransport(response), **kw))

    def refresh():
        return asyncio.run(namshi.store.scrape("namshi_uae", max_pages_per_category=1, concurrency=1))

    assert refresh()["products"] == 1
    status = 503
    with pytest.raises(httpx.HTTPStatusError):
        refresh()
    product, = db.top_discounts("namshi_uae")
    assert db.set_category_pref(1, "namshi_uae", product["category_id"])
    status = 410
    assert refresh()["products"] == 0
    assert not db.top_discounts("namshi_uae")
    assert db.get_category_pref(1, "namshi_uae")["id"] == product["category_id"]

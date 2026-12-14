import asyncio
import json
from dataclasses import asdict
from datetime import datetime
from unittest.mock import AsyncMock

import httpx
import pytest

import config
from formatters import format_channel_caption, format_product
from scraper.stores.lcwaikiki import combup, store
from scraper.stores._http.detail import DetailEnrichedHTTPStore

NOW = datetime(2026, 12, 15, 1, 0, tzinfo=combup.TR)
PRICES = """<span class="prices"><strong class="price">89,99 TL</strong>
<s class="old">206,99 TL</s><span class="promo">sepette</span></span>"""
LIST = """son güncelleme dün 22:38.
<a class="ind-deal-link" data-id="31" href="/indirim-gercek-mi/u/31">
<span class="ind-deal-store">LC Waikiki</span>
<span class="ind-deal-name">LCW Kids Tayt</span>""" + PRICES + '<span>%61 düşük</span></a>'
PATH = "/urun/31-lcw-kids-tayt"
URL = "https://www.lcw.com/tayt-pembe-o-5122080"
HISTORY = (f'<a href="{PATH}"></a><a href="{URL}"></a>'
           + PRICES.replace('class="prices"', 'class="ind-price prices"').replace('class="price"', 'class="ind-now-price"'))
OFFER = {"price": 89.99, "url": URL, "availability": "https://schema.org/InStock",
         "priceCurrency": "TRY", "seller": {"name": "LC Waikiki"}}


def product(**values):
    data = {"@type": "Product", "name": "LCW Kids Tayt", "category": "Tayt",
            "url": combup.BASE + PATH, "offers": {**OFFER, **values}}
    return (f'<script type="application/ld+json">{json.dumps(data)}</script>'
            f'<div class="info"><div class="price-row">{PRICES}</div><i class="stock ok"></i></div>')


def test_cart_conditions_and_freshness(monkeypatch):
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 35)
    cards, expiry = combup.listing(LIST, NOW)
    assert datetime.fromtimestamp(expiry, combup.TR) == NOW.replace(hour=10, minute=38)
    assert combup.history(HISTORY, "31", cards["31"]) == (PATH, URL)
    category, deal = combup.detail(product(), cards["31"], PATH, URL)
    assert category == "Tayt" and deal.discount_pct == 57
    assert "قیمت در سبد خرید" in format_product(asdict(deal), "fa")
    assert "Price in cart" in format_channel_caption(asdict(deal), "LC Waikiki", "en")
    assert not combup.history(HISTORY.replace("sepette", "coupon"), "31", cards["31"])
    assert not combup.history(HISTORY.replace("www.lcw.com", "example.org"), "31", cards["31"])
    assert not combup.history(HISTORY.replace("206,99", "216,99"), "31", cards["31"])
    with pytest.raises(ValueError):
        combup.listing(LIST, NOW.replace(hour=11))
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 58)
    assert not combup.listing(LIST, NOW)[0]["31"][1]


@pytest.mark.parametrize("changes", [
    {"priceCurrency": "EUR"}, {"price": 100}, {"availability": "https://schema.org/OutOfStock"},
    {"url": URL + "1"}, {"seller": {"name": "other"}},
])
def test_mismatched_detail_is_rejected(monkeypatch, changes):
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 35)
    card = combup.listing(LIST, NOW)[0]["31"]
    assert combup.detail(product(**changes), card, PATH, URL) is None


@pytest.mark.parametrize("status", [403, 429])
def test_fallback_only_for_access_denied(monkeypatch, status):
    request = httpx.Request("GET", "https://www.lcw.com/")
    error = httpx.HTTPStatusError("denied", request=request, response=httpx.Response(status))
    monkeypatch.setattr(DetailEnrichedHTTPStore, "scrape", AsyncMock(side_effect=error))
    fallback = AsyncMock(return_value={"source": "Combup"})
    monkeypatch.setattr(combup, "scrape", fallback)
    run = store.scrape("lcwaikiki_tr", max_pages_per_category=1, concurrency=1, dry_run=True)
    if status == 403:
        assert asyncio.run(run)["source"] == "Combup"
        fallback.assert_awaited_once_with(dry_run=True)
    else:
        with pytest.raises(httpx.HTTPStatusError):
            asyncio.run(run)
        fallback.assert_not_awaited()

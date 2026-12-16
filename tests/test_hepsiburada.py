import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

import config
import db
from scraper.stores._http import indirim
from scraper.stores.hepsiburada import store


def catalogue(now, **changes):
    row = dict(id="HBC123-Boyner", kaynak="HEPSIBURADA", magazaKodu="HEPSIBURADA",
               url="www.hepsiburada.com/makeup-pm-HBC123?magaza=Boyner", name="Makeup",
               categoryName="Makyaj", fiyatKaynagi="NORMAL", indirimDurumu="DEVAM",
               guncelFiyat=60, yeniFiyat=60, originalPrice=100, eskiFiyat=150,
               durumKontrolTarihi=now.isoformat())
    row.update(changes)
    data = {"path": "/editorun-secimleri/",
            "result": {"serverData": {"veri": {"guncelleme": now.isoformat(), "liste": [row]}}}}
    return '<script id="gatsby-script-loader">window.pageData=' + json.dumps(data) + ';</script>'


@pytest.mark.parametrize("changes", [
    {"url": "www.hepsiburada.com/makeup-pm-HBC123?magaza=Other"},
    {"id": "HBC456-Boyner"}, {"fiyatKaynagi": "TY_PLUS"}, {"indirimDurumu": "BILINMIYOR"},
    {"guncelFiyat": 75}, {"originalPrice": 80}, {"kaynak": "TRENDYOL"},
])
def test_secondary_offer_retains_matching_market_product_seller_and_regular_price(monkeypatch, changes):
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 35)
    now = datetime.now(timezone.utc)
    assert not indirim.parse_editor_offers(catalogue(now, **changes), now, market="hepsiburada_tr")
    offers = indirim.parse_editor_offers(catalogue(now), now, market="hepsiburada_tr")
    product, _, _ = offers["HBC123-Boyner"]
    assert (product.currency, product.storefront, product.original_price, product.discount_pct) == (
        "TRY", "hepsiburada_tr", 100, 40)
    assert not indirim.parse_editor_offers(catalogue(now), now)


def test_current_catalogue_without_qualifying_discount_remains_readable(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock
    from scraper.stores.lcwaikiki import combup
    monkeypatch.setattr(combup, "scrape", AsyncMock(return_value={"products": 0}))
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 35)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.sqlite3"))
    db.init_db()
    now = datetime.now(timezone.utc)
    body = catalogue(now, originalPrice=80)
    real_client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text=body))
    monkeypatch.setattr(indirim.httpx, "AsyncClient", lambda **kwargs: real_client(transport=transport, **kwargs))
    sf, = store.storefronts
    result = asyncio.run(store.scrape(sf.code, max_pages_per_category=1, concurrency=1))
    assert result["products"] == 0 and result["items"] == 1 and result["categories"] == 1
    assert db.list_top_categories(sf.code)[0]["name"] == "Makyaj"
    assert not db.top_discounts(sf.code)
    expired = catalogue(now, durumKontrolTarihi=(now - timedelta(days=2)).isoformat())
    assert not indirim.parse_editor_offers(expired, now, market=sf.code)


def test_incomplete_supplier_response_retries_once_without_erasing_offers(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock

    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 35)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.sqlite3"))
    db.init_db()
    sf, = store.storefronts
    now = datetime.now(timezone.utc)
    incomplete = ('<script id="gatsby-script-loader">window.pageData='
                  '{"path":"/editorun-secimleri/","result":{"serverData":{}}};</script>')
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(200, text=incomplete if len(calls) == 1 else catalogue(now))

    real_client = httpx.AsyncClient
    monkeypatch.setattr(indirim.httpx, "AsyncClient", lambda **kwargs:
                        real_client(transport=httpx.MockTransport(respond), **kwargs))
    pause = AsyncMock()
    monkeypatch.setattr(indirim.asyncio, "sleep", pause)
    result = asyncio.run(store.scrape(sf.code, max_pages_per_category=1, concurrency=1))
    assert len(calls) == 2 and result["products"] == 1
    pause.assert_awaited_once_with(2)

    monkeypatch.setattr(indirim.httpx, "AsyncClient", lambda **kwargs: real_client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, text=incomplete)), **kwargs))
    from scraper.stores.lcwaikiki import combup
    fallback = AsyncMock(side_effect=ValueError("secondary source unavailable"))
    monkeypatch.setattr(combup, "scrape", fallback)
    with pytest.raises(ValueError, match="secondary source unavailable"):
        asyncio.run(store.scrape(sf.code, max_pages_per_category=1, concurrency=1))
    assert len(db.top_discounts(sf.code)) == 1

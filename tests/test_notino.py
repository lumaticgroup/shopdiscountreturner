import asyncio
from dataclasses import asdict

import httpx
import pytest

import config
import db
from formatters import format_product, format_channel_caption
from scraper.stores import notino

ROW = dict(productId="16146496", brand="Lattafa", name="Maahir", size="100 ml",
           url="https://www.notino.it/lattafa/maahir-eau-de-parfum-unisex/",
           price=20.2, originalPrice=45.9, originalPriceType="Recommended",
           currency="EUR", inStock=True, priceIsFrom=False,
           categoryPath="profumi > Profumi unisex > Eaux de Parfum")


@pytest.mark.parametrize("changes", [
    {"priceIsFrom": True}, {"originalPrice": None}, {"currency": "USD"},
    {"inStock": False}, {"url": "https://www.notino.it.example.org/"},
    {"originalPriceType": None}, {"price": 46},
])
def test_exclude_invalid(changes):
    assert not notino.parse([{**ROW, **changes}])


def test_basis_threshold_and_dedup(monkeypatch):
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 56)
    items = notino.parse([ROW, ROW])
    assert len(items) == 1
    category, product = items["16146496"]
    assert category == "Profumi unisex" and product.discount_pct == 56
    assert "قیمت پیشنهادی" in format_product(asdict(product))
    other = notino.parse([{**ROW, "originalPriceType": "HistoricalMax"}])
    assert "Historical high" in format_channel_caption(asdict(other["16146496"][1]), "Notino", "en")
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 57)
    assert not notino.parse([ROW])


def test_budget_and_reuse(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    posts = []

    def handle(request):
        if request.method == "POST":
            assert request.url.params["maxTotalChargeUsd"] == "0.13"
            posts.append(request)
            return httpx.Response(201, json={"data": {"id": "abc"}})
        if "actor-runs" in request.url.path:
            return httpx.Response(200, json={"data": {"status": "SUCCEEDED", "defaultDatasetId": "xyz"}})
        return httpx.Response(200, json=[ROW])

    async def run():
        async with httpx.AsyncClient(base_url="https://api.apify.com/v2/", transport=httpx.MockTransport(handle)) as client:
            with pytest.raises(RuntimeError):
                await notino.fetch(client, "day", True)
            assert not posts
            assert await notino.fetch(client, "day", False) == [ROW]
            assert await notino.fetch(client, "day", False) == [ROW]
            assert len(posts) == 1
            assert db.reserve_once("notino:reserved:tomorrow")
            with pytest.raises(RuntimeError):
                await notino.fetch(client, "tomorrow", False)
            assert len(posts) == 1
    asyncio.run(run())

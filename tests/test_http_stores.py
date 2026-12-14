"""New store mappings and their DB/bot integration, without network access."""

import asyncio
import copy
import json
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from bs4 import BeautifulSoup

import config
import db
from formatters import format_channel_caption
from scraper.stores import STOREFRONTS, store_for_storefront
from scraper.stores import _http, levelshoes
from scraper.stores.levelshoes.api import parse_listing as parse_level
from scraper.stores.modanisa.api import parse_listing as parse_modanisa

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name):
    return (FIXTURES / name).read_text()


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "discounts.db"))
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 35)
    db.init_db()


def level_state():
    soup = BeautifulSoup(fixture("levelshoes_listing.html"), "lxml")
    return json.loads(soup.script.string)


def level_listing(state):
    root = state["props"]["pageProps"]["__APOLLO_STATE__"]["ROOT_QUERY"]
    return next(v for k, v in root.items() if k.startswith("_productList:"))


def level_html(state):
    return '<script id="__NEXT_DATA__">' + json.dumps(state) + '</script>'


def discounted_level_state():
    state = level_state()
    for item in level_listing(state)["products"]:
        item["rawSalePrice"] = item["rawOriginalPrice"] / 2
    return state


def test_modanisa_uae_uses_usd_and_visible_reduced_price():
    sf = STOREFRONTS["modanisa_uae"]
    page = parse_modanisa(fixture("modanisa_uae_listing.html"), sf, sf.base_url + sf.listings[0][1])
    assert len(page.products) == 3
    assert (page.products[0].price, page.products[0].original_price,
            page.products[0].discount_pct, page.products[0].currency) == (26.39, 43.99, 40, "USD")
    assert page.products[0].is_outlet
    assert page.next_url == "/en/flash-deals-12.list?page=2"


def test_modanisa_conditional_basket_coupon_is_not_a_product_discount():
    sf = STOREFRONTS["modanisa_tr"]
    page = parse_modanisa(fixture("modanisa_tr_listing.html"), sf, sf.base_url + sf.listings[0][1])
    assert len(page.raw_ids) == 1
    assert not page.products
    assert page.next_url == "/outlet-12.list?page=2"


def test_modanisa_turkish_decimal_and_secondary_price():
    soup = BeautifulSoup(fixture("modanisa_tr_listing.html"), "lxml")
    card = soup.select_one('[data-testid="listing-product"]')
    for node in card.select('[data-testid*="price"]'):
        node.decompose()
    card.append(BeautifulSoup('''<div data-testid="listing-product-primary-price"
        class="l-line-through">1.999,90 TL</div>
        <div data-testid="listing-product-secondary-price">999,95 TL</div>''', "html.parser"))
    sf = STOREFRONTS["modanisa_tr"]
    page = parse_modanisa(str(soup), sf, sf.base_url + "/outlet-12.list")
    assert (page.products[0].price, page.products[0].original_price,
            page.products[0].discount_pct, page.products[0].currency) == (999.95, 1999.9, 50, "TL")


@pytest.mark.parametrize("replacement", [
    ("shipmentCountryId = '22'", "shipmentCountryId = '1'"),
    ('data-product-display-currency="USD"', 'data-product-display-currency="EUR"'),
])
def test_modanisa_rejects_wrong_market(replacement):
    html = fixture("modanisa_uae_listing.html").replace(*replacement)
    with pytest.raises(ValueError):
        parse_modanisa(html, STOREFRONTS["modanisa_uae"], "https://www.modanisa.com/en/flash-deals-12.list")


def test_level_full_price_is_not_discounted_and_pagination_accumulates():
    sf = STOREFRONTS["levelshoes_uae"]
    page = parse_level(fixture("levelshoes_listing.html"), sf, sf.base_url + "/women/shoes?page=1")
    assert not page.products
    assert len(page.raw_ids) == 2
    assert page.next_url == sf.base_url + "/women/shoes?page=2"


def test_level_real_reduction_and_unavailable_products():
    state = level_state()
    items = level_listing(state)["products"]
    items[0]["rawSalePrice"] = 2025
    items[1]["rawSalePrice"] = 1975
    items[1]["isNonPurchasable"] = True
    sf = STOREFRONTS["levelshoes_uae"]
    page = parse_level(level_html(state), sf, sf.base_url + "/women/shoes")
    assert len(page.products) == 1
    p = page.products[0]
    assert (p.product_id, p.price, p.original_price, p.discount_pct) == ("855625", 2025, 4050, 50)
    items[0]["isInStock"] = False
    assert not parse_level(level_html(state), sf, sf.base_url + "/women/shoes").products


@pytest.mark.parametrize("country,currency", [("sa", "AED"), ("ae", "SAR")])
def test_level_rejects_wrong_market(country, currency):
    state = level_state()
    state["props"]["pageProps"]["countryCode"] = country
    level_listing(state)["currency"] = currency
    with pytest.raises(ValueError):
        parse_level(level_html(state), STOREFRONTS["levelshoes_uae"], "https://www.levelshoes.com/women/shoes")


@pytest.mark.parametrize("parser,code", [
    (parse_modanisa, "modanisa_uae"),
    (parse_level, "levelshoes_uae"),
])
def test_block_pages_are_not_silently_successful(parser, code):
    with pytest.raises(ValueError):
        parser("<html>Access denied</html>", STOREFRONTS[code], STOREFRONTS[code].base_url)


@pytest.mark.parametrize("price,original", [
    (None, 100), (0, 100), (-1, 100), (100, 100), (110, 100),
    ("bad", 100), (float("inf"), 100), (50, float("nan")), (True, 100),
])
def test_invalid_prices_never_become_deals(price, original):
    assert _http.discount_prices(price, original) is None


def mock_client(monkeypatch, handler):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)
    monkeypatch.setattr(_http.httpx, "AsyncClient", lambda **kwargs: client)
    delays = []

    async def no_delay(seconds):
        delays.append(seconds)

    monkeypatch.setattr(_http.asyncio, "sleep", no_delay)
    return delays


def one_listing(monkeypatch):
    sf = replace(STOREFRONTS["levelshoes_uae"], listings=(("Women Shoes", "/women/shoes"),))
    monkeypatch.setattr(levelshoes, "STOREFRONTS", {sf.code: sf})
    return levelshoes.LevelShoesStore()


def run_scrape(store, **kwargs):
    return asyncio.run(store.scrape(store.storefronts[0].code, max_pages_per_category=5,
                                    concurrency=1, **kwargs))


@pytest.mark.parametrize("dry_run", [False, True])
def test_pagination_continues_past_low_discounts_and_stops_duplicates(monkeypatch, dry_run):
    store = one_listing(monkeypatch)
    first = level_state()
    level_listing(first)["products"] = [level_listing(first)["products"][0]]
    second = copy.deepcopy(first)
    level_listing(second)["products"][0].update(id="new-product", rawSalePrice=2025)
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(200, text=level_html(first if len(calls) == 1 else second))

    mock_client(monkeypatch, handler)
    result = run_scrape(store, dry_run=dry_run)
    assert len(calls) == 3
    assert result == {"categories": 1, "products": 1, "items": 2, "dry_run": dry_run}
    rows = db.top_discounts("levelshoes_uae")
    assert len(rows) == (0 if dry_run else 1)
    assert len(db.list_top_categories("levelshoes_uae")) == (0 if dry_run else 1)
    if not dry_run:
        assert db.search_products("levelshoes_uae", "pumps")[0]["product_id"] == "new-product"
        assert db.products_in_category(rows[0]["category_id"])[0]["product_id"] == "new-product"
        assert db.list_channel_candidates(35)[0]["product_id"] == "new-product"
        assert "Level Shoes" in format_channel_caption(rows[0], "Level Shoes")
        db.record_channel_post("levelshoes_uae", "new-product", 50, rows[0]["price"], 1)
        assert not db.list_channel_candidates(35)


def test_modanisa_country_form_runs_before_listing(monkeypatch):
    calls = []

    def handler(request):
        calls.append((request.method, request.url.path, request.content))
        body = fixture("modanisa_uae_listing.html") if request.url.path.endswith(".list") else "OK"
        return httpx.Response(200, text=body)

    mock_client(monkeypatch, handler)
    store = store_for_storefront("modanisa_uae")
    result = asyncio.run(store.scrape("modanisa_uae", max_pages_per_category=1, concurrency=1))
    assert calls[:2] == [("GET", "/en/", b""),
                         ("POST", "/en/api/change_shipping_country.php", b"shipping_country=22")]
    assert result["products"] == 3
    assert {p["currency"] for p in db.top_discounts("modanisa_uae")} == {"USD"}


def test_overlapping_listing_keeps_specific_category(monkeypatch):
    sf = replace(STOREFRONTS["levelshoes_uae"], listings=(
        ("Women's Shoes", "/women/shoes"), ("Sale", "/sale"),
    ))
    monkeypatch.setattr(levelshoes, "STOREFRONTS", {sf.code: sf})
    data = discounted_level_state()
    mock_client(monkeypatch, lambda request: httpx.Response(200, text=level_html(data)))

    run_scrape(levelshoes.LevelShoesStore())

    assert {row["category_breadcrumb"] for row in db.top_discounts(sf.code)} == {"Women's Shoes"}
    assert {row["name"]: row["product_count"] for row in db.list_top_categories(sf.code)} == {
        "Sale": 0, "Women's Shoes": len(db.top_discounts(sf.code)),
    }


def test_shopify_assigns_official_product_type_below_existing_sale_category(monkeypatch):
    store = store_for_storefront("decathlon_uae")
    sf, = store.storefronts
    data = {"products": [{
        "id": 99, "title": "Running shoe", "handle": "running-shoe", "product_type": "Running Shoes",
        "variants": [{"id": 101, "available": True, "price": "35.00", "compare_at_price": "69.00"}],
    }]}

    def handler(request):
        body = json.dumps(data) if request.url.path.endswith(".json") else 'Shopify.currency = {"active":"AED"}'
        return httpx.Response(200, text=body)

    mock_client(monkeypatch, handler)
    root_id = db.upsert_category(sf.code, "Sale", "sale", "Sale", 0, None)
    run_scrape(store)

    child, = db.list_child_categories(root_id)
    assert child["breadcrumb"] == "Sale > Running Shoes"
    assert db.top_discounts(sf.code, category_id=root_id)[0]["category_id"] == child["id"]


def test_retry_honors_server_delay_and_has_a_limit(monkeypatch):
    store = one_listing(monkeypatch)
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(429, headers={"Retry-After": "7"})

    delays = mock_client(monkeypatch, handler)
    with pytest.raises(httpx.HTTPStatusError):
        run_scrape(store)
    assert len(calls) == 2
    assert delays == [7]
    assert not db.top_discounts("levelshoes_uae")


def test_long_retry_after_stops_run_without_early_retry(monkeypatch):
    store = one_listing(monkeypatch)
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(429, headers={"Retry-After": "120"})

    delays = mock_client(monkeypatch, handler)
    with pytest.raises(httpx.HTTPStatusError):
        run_scrape(store)
    assert len(calls) == 1
    assert delays == []


def test_temporary_failure_recovers_and_respects_page_cap(monkeypatch):
    store = one_listing(monkeypatch)
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(503, headers={"Retry-After": "3"})
        return httpx.Response(200, text=level_html(discounted_level_state()))

    delays = mock_client(monkeypatch, handler)
    result = asyncio.run(store.scrape("levelshoes_uae", max_pages_per_category=1, concurrency=1))
    assert result["products"] == 2
    assert len(calls) == 2
    assert delays == [3]


def test_pagination_never_follows_an_external_host(monkeypatch):
    store = one_listing(monkeypatch)
    original_parse = store.parse_page

    def external_next(html, sf, url):
        page = original_parse(html, sf, url)
        page.next_url = "https://example.com/unexpected"
        return page

    monkeypatch.setattr(store, "parse_page", external_next)
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, text=level_html(discounted_level_state()))

    mock_client(monkeypatch, handler)
    with pytest.raises(ValueError, match="changed host"):
        run_scrape(store)
    assert len(calls) == 1


def test_completed_page_survives_later_network_error(monkeypatch):
    store = one_listing(monkeypatch)
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) > 1:
            raise httpx.ReadTimeout("network interrupted", request=request)
        return httpx.Response(200, text=level_html(discounted_level_state()))

    mock_client(monkeypatch, handler)
    with pytest.raises(httpx.ReadTimeout):
        run_scrape(store)
    assert len(db.top_discounts("levelshoes_uae")) == 2


def test_store_picker_and_preferences_include_new_and_existing_stores():
    from bot import _build_storefront_picker

    expected = {"modanisa_tr", "modanisa_uae", "levelshoes_uae",
                "trendyol_tr", "trendyol_uae", "shein_tr", "shein_uae"}
    for lang in ("fa", "en"):
        _, keyboard, _ = _build_storefront_picker(lang)
        buttons = {b.callback_data for row in keyboard.inline_keyboard for b in row}
        assert {"sf:" + code for code in expected} <= buttons
    for code in expected:
        db.set_storefront_pref(123, code)
        assert db.get_storefront_pref(123) == code
        assert store_for_storefront(code).code == STOREFRONTS[code].store_code


@pytest.mark.parametrize("code", [
    "kiabi_uae", "derimod_tr", "suncoast_uae", "littlemajlis_uae", "adventurehq_uae",
    "reebok_uae", "watsons_uae", "beautytribe_uae", "bodyshop_uae", "coutureclub_us",
])
def test_snapshot_variants_require_their_own_stock_and_price(code, monkeypatch):
    sf = STOREFRONTS[code]
    store = store_for_storefront(code)
    payload = {"products": [{
        "id": 10, "title": "Shoe", "handle": "shoe", "product_type": "Shoes > Boots > Leather",
        "variants": [
            {"id": 11, "title": "S", "price": "1", "compare_at_price": "100", "available": False},
            {"id": 12, "title": "M", "price": "65", "compare_at_price": "100", "available": True},
            {"id": 13, "title": "L", "price": "30", "compare_at_price": None, "available": True},
        ],
    }]}
    url = sf.base_url + sf.listings[0][1]
    page = store.parse_page(json.dumps(payload), sf, url)
    product, = page.products
    assert product.product_id == "12" and product.url.endswith("?variant=12")
    assert product.currency == sf.currency and product.discount_pct == 35
    if code == "derimod_tr":
        assert page.category_names["12"] == "Shoes / Boots"
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 36)
    assert not store.parse_page(json.dumps(payload), sf, url).products


def test_azadea_size_and_price_belong_to_the_same_colour():
    sf = STOREFRONTS["azadea_uae"]
    store = store_for_storefront(sf.code)
    url = sf.base_url + sf.listings[0][1]
    card = """
    <div class="product" data-pid="A_1">
    <h2><a href="/en/buy-top/A_1.html">Top</a></h2>
    <div class="sizes-tile"><a href="/en/buy-top/A_1.html?dwvar_A__1_size=3">
    <span class="size-text">M</span></a></div>
    <div class="price-default"><span class="sales"><span class="value" content="65">65 AED</span></span>
    <del content="100">100 AED</del></div></div>"""
    page = store.parse_page(card, sf, url)
    assert page.products[0].url.endswith("_size=3") and page.products[0].discount_pct == 35
    assert "start=12" in store.parse_page(card * 12, sf, url).next_url
    for old, new in [("A_1.html?", "B.html?"), ("sizes-tile", "sizes-tile disabled"), ("100 AED", "100 SAR")]:
        assert not store.parse_page(card.replace(old, new), sf, url).products
    with pytest.raises(ValueError):
        store.parse_page("<html>Denied</html>", sf, url)


def test_snapshot_survives_failed_refresh_and_expires_ended_sale(monkeypatch):
    store = store_for_storefront("kiabi_uae")
    sf, = store.storefronts
    client = httpx.AsyncClient
    variant = {"id": 11, "price": "40", "compare_at_price": "100", "available": True}
    item = {"id": 10, "title": "Dress", "handle": "dress", "variants": [variant]}

    def refresh(fail=False, dry_run=False):
        def handler(request):
            if fail and "mens-sale" in request.url.path.split("/"):
                return httpx.Response(403)
            if request.url.path.endswith(".json"):
                return httpx.Response(200, json={"products": [item]})
            return httpx.Response(200, text='Shopify.currency = {"active":"AED"}')

        monkeypatch.setattr(httpx, "AsyncClient", client)
        mock_client(monkeypatch, handler)
        return run_scrape(store, dry_run=dry_run)

    assert refresh()["products"] == 1
    variant["available"] = False
    with pytest.raises(httpx.HTTPStatusError):
        refresh(fail=True)
    assert not refresh(dry_run=True)["products"]
    assert db.top_discounts(sf.code)[0]["product_id"] == "11"
    assert not refresh()["products"]
    assert not db.top_discounts(sf.code)
    assert db.list_top_categories(sf.code)


def test_incorrect_currency_in_second_collection_prevents_snapshot(monkeypatch):
    store = store_for_storefront("reebok_uae")
    sf, = store.storefronts

    def handler(request):
        assert not request.url.path.endswith(".json")
        currency = "USD" if request.url.path == "/collections/sale" else "AED"
        return httpx.Response(200, text='Shopify.currency = ' + json.dumps({"active": currency}))

    mock_client(monkeypatch, handler)
    with pytest.raises(ValueError, match="unexpected collection market"):
        run_scrape(store)
    assert not db.list_top_categories(sf.code)


@pytest.mark.parametrize("code", ["watsons_uae", "bodyshop_uae", "beautytribe_uae"])
def test_beauty_departments_use_one_feed_and_survive_low_discounts(monkeypatch, code):
    store = store_for_storefront(code)
    items = [
        {"id": i, "title": label or "Gift", "handle": f"item-{i}", "product_type": label,
         "variants": [{"id": i + 100, "price": price, "compare_at_price": "100", "available": True}]}
        for i, (label, price) in enumerate([("Hair Care", "50"), ("Body", "99"), ("", "85")], 1)
    ]
    requests = []

    def handler(request):
        requests.append(request.url)
        if request.url.path.endswith(".json"):
            return httpx.Response(200, json={"products": items})
        return httpx.Response(200, text='Shopify.currency = {"active":"AED"}')

    mock_client(monkeypatch, handler)
    result = run_scrape(store)
    assert result["categories"] == 3 and result["products"] == 1
    assert len(requests) == 2
    assert {c["name"]: c["product_count"] for c in db.list_top_categories(code)} == {
        "Hair Care": 1, "Body": 0, "Other": 0,
    }
    assert db.top_discounts(code)[0]["category_breadcrumb"] == "Hair Care"


@pytest.mark.parametrize("first, calls", [(502, 2), (504, 2), (403, 1), ("timeout", 2)])
def test_transient_listing_failures_have_one_retry(monkeypatch, first, calls):
    responses = []

    def handle(request):
        responses.append(request)
        if len(responses) == 1:
            if first == "timeout":
                raise httpx.ReadTimeout("slow", request=request)
            return httpx.Response(first)
        return httpx.Response(200)

    delays = mock_client(monkeypatch, handle)

    async def exercise():
        async with httpx.AsyncClient() as client:
            return await _http._get_listing(client, "https://example.org/")

    if first == 403:
        with pytest.raises(httpx.HTTPStatusError):
            asyncio.run(exercise())
    else:
        assert asyncio.run(exercise()).status_code == 200
    assert len(responses) == calls
    assert delays == ([2] if calls == 2 else [])

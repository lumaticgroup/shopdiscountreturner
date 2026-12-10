import config as settings
from scraper.stores._http.configured import CSSListingConfig, parse_css_listing
from scraper.stores.banggood.storefronts import STOREFRONTS as BANGGOOD_STOREFRONTS
from scraper.stores.ounass.storefronts import STOREFRONTS as OUNASS_STOREFRONTS


OUNASS_HTML = """
<ul class="PLPDesktop-grid">
  <li id="product_123" class="StyleColorListItem">
    <a href="/product-123.html">
      <img class="StyleColorListItem-thumbnail" src="//img.example/123.jpg">
      <span class="StyleColorListItem-designer">Example Brand</span>
      <span class="StyleColorListItem-name">Example Ounass Product</span>
      <span class="StyleColorListItem-price">1,200 AED</span>
      <span class="StyleColorListItem-slashedPrice">2,000 AED</span>
    </a>
  </li>
</ul>
"""

BANGGOOD_HTML = """
<div class="flash-main">
  <div class="list">
    <div class="item" data-spm-data="{&quot;pid&quot;:&quot;2053037&quot;}">
      <a class="img-wrap" href="/example-p-2053037.html">
        <img src="https://img.example/2053037.jpg">
      </a>
      <a class="info" href="/example-p-2053037.html">
        <div class="text">Example Banggood Product</div>
      </a>
      <div class="p-line">US$54.89</div>
      <div class="s-line"><div class="p">US$79.99</div></div>
    </div>
  </div>
</div>
"""


def test_configured_parser_handles_ounass_card_and_protocol_relative_image():
    config = CSSListingConfig(
        card_selector="ul.PLPDesktop-grid > li.StyleColorListItem",
        product_id_attr="id",
        name_selector=".StyleColorListItem-name",
        url_selector="a[href]",
        image_selector=".StyleColorListItem-thumbnail",
        price_selector=".StyleColorListItem-price",
        original_price_selector=".StyleColorListItem-slashedPrice",
        brand_selector=".StyleColorListItem-designer",
    )
    page = parse_css_listing(
        OUNASS_HTML, OUNASS_STOREFRONTS["ounass_uae"],
        "https://www.ounass.ae/curated-for-all/sale", config,
    )
    assert page.raw_ids == {"product_123"}
    assert page.products[0].image_url == "https://img.example/123.jpg"
    assert (page.products[0].price, page.products[0].original_price,
            page.products[0].discount_pct, page.products[0].currency) == (1200.0, 2000.0, 40, "AED")


def test_configured_parser_extracts_banggood_id_from_product_url(monkeypatch):
    monkeypatch.setattr(settings, "MIN_DISCOUNT_PCT", 30)
    config = CSSListingConfig(
        card_selector=".flash-main .list .item[data-spm-data]",
        product_id_pattern=r"-p-(\d+)\.html",
        name_selector=".info .text",
        url_selector=".info[href]",
        image_selector=".img-wrap img",
        price_selector=".p-line",
        original_price_selector=".s-line .p",
    )
    page = parse_css_listing(
        BANGGOOD_HTML, BANGGOOD_STOREFRONTS["banggood_global"],
        "https://www.banggood.com/Flashdeals.html", config,
    )
    product = page.products[0]
    assert product.product_id == "2053037"
    assert product.url == "https://www.banggood.com/example-p-2053037.html"
    assert product.discount_pct == 31


def test_configured_parser_rejects_missing_discount_price_pair():
    config = CSSListingConfig(
        card_selector=".card",
        product_id_attr="id",
        name_selector=".name",
        url_selector="a[href]",
        price_selector=".price",
        original_price_selector=".old",
    )
    html = '<div class="card" id="1"><a href="/p/1"><span class="name">Product</span><span class="price">$10</span></a></div>'
    page = parse_css_listing(html, BANGGOOD_STOREFRONTS["banggood_global"], "https://www.banggood.com", config)
    assert page.raw_ids == {"1"}
    assert page.products == []

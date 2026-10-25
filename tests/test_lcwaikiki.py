from scraper.stores._http.detail import ListingProductRef
from scraper.stores.lcwaikiki.api import parse_detail, parse_listing
from scraper.stores.lcwaikiki.storefronts import STOREFRONTS


LISTING_HTML = """
<div class="product-card">
  <a data-optionid="4609108" href="/example-card">
    <img class="product-image-swipable__image" src="//img.example/card.jpg">
    <div class="product-brand">LCW Modest</div>
    <div class="product-description">Example LCW Card</div>
  </a>
</div>
<a rel="next" href="/outlet/kadin-giyim-t-10?sayfa=2">Daha Fazla</a>
"""

DETAIL_HTML = """
<script>
  $.event.trigger({ type: "modelShowedOnModelPage",
    modelItemShowedOnModelPage: "{&quot;PRODUCTID&quot;:&quot;W5BE79Z8-LFC&quot;,&quot;PRODUCTNAME&quot;:&quot;Example LCW Card&quot;,&quot;PRODUCTBRANDNAME&quot;:&quot;LCW Modest&quot;,&quot;PRODUCTPRICE&quot;:&quot;399,99&quot;,&quot;PRODUCTOLDPRICE&quot;:&quot;799,99&quot;,&quot;PRODUCTDISCOUNT&quot;:&quot;50,00&quot;,&quot;CURRENCY&quot;:&quot;TL&quot;,&quot;PRODUCTSTOCK&quot;:&quot;1085&quot;}"
  });
</script>
"""


def test_lcw_listing_extracts_refs_and_pagination():
    page = parse_listing(LISTING_HTML, STOREFRONTS["lcwaikiki_tr"], "https://www.lcw.com/outlet/kadin-giyim-t-10")
    assert page.products[0].product_id == "4609108"
    assert page.products[0].url == "https://www.lcw.com/example-card"
    assert page.products[0].image_url == "https://img.example/card.jpg"
    assert page.next_url is not None
    assert page.next_url.endswith("sayfa=2")


def test_lcw_detail_extracts_real_original_and_current_prices():
    ref = ListingProductRef(
        product_id="4609108", name="Example LCW Card",
        url="https://www.lcw.com/example-card",
        image_url="https://img.example/card.jpg", brand="LCW Modest",
    )
    product = parse_detail(DETAIL_HTML, STOREFRONTS["lcwaikiki_tr"], ref)
    assert product is not None
    assert product.product_id == "W5BE79Z8-LFC"
    assert (product.price, product.original_price, product.discount_pct,
            product.currency) == (399.99, 799.99, 50, "TRY")


def test_lcw_detail_ignores_coupon_only_or_non_discount_pages():
    html = DETAIL_HTML.replace("399,99", "799,99")
    ref = ListingProductRef("4609108", "Example LCW Card", "https://www.lcw.com/example-card")
    assert parse_detail(html, STOREFRONTS["lcwaikiki_tr"], ref) is None

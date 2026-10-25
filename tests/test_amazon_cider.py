from scraper.stores.amazon.api import parse_listing as parse_amazon
from scraper.stores.amazon.storefronts import STOREFRONTS as AMAZON_STOREFRONTS
from scraper.stores.cider.api import parse_listing as parse_cider
from scraper.stores.cider.storefronts import STOREFRONTS as CIDER_STOREFRONTS


AMAZON_HTML = """
<div class="dcl-product-wrapper" data-csa-c-item-id="amzn1.asin.B012345678:deal">
  <a class="dcl-product-link" href="/thing/dp/B012345678">
    <img class="dcl-dynamic-image" src="https://img.example/a.jpg">
    <span class="dcl-product-label">Example Amazon Deal</span>
    <span class="dcl-product-price-new"><span class="a-offscreen">AED 50.00</span></span>
    <span class="dcl-product-price-old"><span class="a-offscreen">AED 100.00</span></span>
  </a>
</div>
"""

CIDER_HTML = """
<div class="product-item">
  <a class="cider-link" href="/goods/example-dress-123456789"></a>
  <div class="cider-image" data-img="//img.example/dress.jpg"></div>
  <span class="product-item-name">Example Cider Dress</span>
  <div class="product-item-main-price">$30.00</div>
  <div class="product-item-origin-price">$60.00</div>
</div>
"""


def test_amazon_parser_maps_real_discount_card():
    page = parse_amazon(AMAZON_HTML, AMAZON_STOREFRONTS["amazon_ae"], "https://www.amazon.ae/gp/goldbox")
    assert page.raw_ids == {"B012345678"}
    assert len(page.products) == 1
    product = page.products[0]
    assert (product.product_id, product.price, product.original_price,
            product.discount_pct, product.currency) == ("B012345678", 50.0, 100.0, 50, "AED")


def test_amazon_parser_maps_embedded_amazon_turkey_deal_widget():
    html = """
    <script>
      assets.mountWidget('slot-14', {
        "currencyIsoCode": "TRY",
        "productSearchResponse": {"products": [{
          "asin": "B0TR123456",
          "title": "Example Turkey Deal",
          "link": "/example/dp/B0TR123456",
          "image": {"hiRes": {"baseUrl": "https://img.example/tr.jpg"}},
          "price": {"priceToPay": {"price": "500"},
                    "basisPrice": {"price": "1000"}}
        }]}
      });
    </script>
    """
    storefront = AMAZON_STOREFRONTS["amazon_tr"]
    page = parse_amazon(html, storefront, "https://www.amazon.com.tr/gp/goldbox")
    assert page.raw_ids == {"B0TR123456"}
    product = page.products[0]
    assert product.url == "https://www.amazon.com.tr/example/dp/B0TR123456"
    assert (product.price, product.original_price, product.discount_pct,
            product.currency) == (500.0, 1000.0, 50, "TRY")


def test_cider_parser_maps_sale_card_and_protocol_relative_image():
    page = parse_cider(CIDER_HTML, CIDER_STOREFRONTS["cider_global"], "https://www.shopcider.com/collection/sale")
    assert page.raw_ids == {"123456789"}
    assert len(page.products) == 1
    product = page.products[0]
    assert product.url == "https://www.shopcider.com/goods/example-dress-123456789"
    assert product.image_url == "https://img.example/dress.jpg"
    assert product.discount_pct == 50


def test_block_pages_are_not_silently_successful_for_new_stores():
    for parser, storefront in (
        (parse_amazon, AMAZON_STOREFRONTS["amazon_ae"]),
        (parse_cider, CIDER_STOREFRONTS["cider_global"]),
    ):
        try:
            parser("<html>Access denied</html>", storefront, storefront.base_url)
        except ValueError:
            pass
        else:
            raise AssertionError("blocked HTML must not be treated as an empty successful scrape")

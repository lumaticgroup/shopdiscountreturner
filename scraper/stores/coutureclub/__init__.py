"""The Couture Club US in-stock variants with individual markdowns."""

from .._http import HTTPStorefront
from .._http.shopify import ShopifyCollectionStore


class TheCoutureClubStore(ShopifyCollectionStore):
    code = "coutureclub"
    display_name = "The Couture Club"
    preserve_variant_ids = True
    snapshot = True
    batch_size = 250
    country = "US"
    _storefronts = (HTTPStorefront(
        code="coutureclub_us", display_name="The Couture Club US", currency="USD",
        store_code=code, base_url="https://www.thecoutureclub.com",
        listings=(
            ("Women", "/collections/sale-womens-view-all/products.json?limit=250&country=US"),
            ("Men", "/collections/sale-mens-view-all/products.json?limit=250&country=US"),
            ("Kids", "/collections/kidswear-sale/products.json?limit=250&country=US"),
            ("Juniors", "/collections/juniors-sale/products.json?limit=250&country=US"),
        ),
    ),)


store = TheCoutureClubStore()

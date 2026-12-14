"""Kiabi UAE stocked sale variants."""

from .._http import HTTPStorefront
from .._http.shopify import ShopifyCollectionStore


class KiabiStore(ShopifyCollectionStore):
    code = "kiabi"
    display_name = "Kiabi"
    preserve_variant_ids = True
    snapshot = True
    _storefronts = (HTTPStorefront(
        code="kiabi_uae", display_name="Kiabi UAE", currency="AED",
        store_code=code, base_url="https://www.kiabi.ae",
        listings=(
            ("Women", "/collections/womens-sale/products.json?limit=50"),
            ("Men", "/collections/mens-sale/products.json?limit=50"),
            ("Girls", "/collections/girls-sale/products.json?limit=50"),
            ("Boys", "/collections/boys-sale/products.json?limit=50"),
            ("Baby", "/collections/baby-sale/products.json?limit=50"),
        ),
    ),)


store = KiabiStore()

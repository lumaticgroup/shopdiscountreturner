"""Kiabi UAE stocked sale variants."""

from .._http import HTTPStorefront
from .._http.shopify import ShopifyCollectionStore


class KiabiStore(ShopifyCollectionStore):
    code = "kiabi"
    display_name = "Kiabi"
    preserve_variant_ids = True
    snapshot = True
    batch_size = 250
    _storefronts = (HTTPStorefront(
        code="kiabi_uae", display_name="Kiabi UAE", currency="AED",
        store_code=code, base_url="https://www.kiabi.ae",
        listings=(
            ("Women", "/collections/womens-sale/products.json?limit=250"),
            ("Men", "/collections/mens-sale/products.json?limit=250"),
            ("Girls", "/collections/girls-sale/products.json?limit=250"),
            ("Boys", "/collections/boys-sale/products.json?limit=250"),
            ("Baby", "/collections/baby-sale/products.json?limit=250"),
        ),
    ),)


store = KiabiStore()

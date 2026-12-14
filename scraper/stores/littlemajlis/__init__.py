"""Little Majlis UAE stocked sale variants."""

from .._http import HTTPStorefront
from .._http.shopify import ShopifyCollectionStore


class LittleMajlisStore(ShopifyCollectionStore):
    code = "littlemajlis"
    display_name = "Little Majlis"
    preserve_variant_ids = True
    snapshot = True
    _storefronts = (HTTPStorefront(
        code="littlemajlis_uae", display_name="Little Majlis UAE", currency="AED",
        store_code=code, base_url="https://littlemajlis.com",
        listings=(
            ("Sale", "/collections/sale/products.json?limit=50"),
        ),
    ),)


store = LittleMajlisStore()

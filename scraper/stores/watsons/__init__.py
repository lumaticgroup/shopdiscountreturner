"""Watsons UAE in-stock variants with individual markdowns."""

from .._http import HTTPStorefront
from .._http.shopify import ShopifyCollectionStore


class WatsonsStore(ShopifyCollectionStore):
    code = "watsons"
    display_name = "Watsons"
    preserve_variant_ids = True
    snapshot = True
    product_departments = True
    _storefronts = (HTTPStorefront(
        code="watsons_uae", display_name="Watsons UAE", currency="AED",
        store_code=code, base_url="https://www.watsons.ae",
        listings=(
            ("Sale", "/collections/sale/products.json?limit=50"),
        ),
    ),)


store = WatsonsStore()

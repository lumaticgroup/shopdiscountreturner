"""Suncoast UAE stocked sale variants."""

from .._http import HTTPStorefront
from .._http.shopify import ShopifyCollectionStore


class SuncoastStore(ShopifyCollectionStore):
    code = "suncoast"
    display_name = "Suncoast"
    preserve_variant_ids = True
    snapshot = True
    _storefronts = (HTTPStorefront(
        code="suncoast_uae", display_name="Suncoast UAE", currency="AED",
        store_code=code, base_url="https://suncoast.ae",
        listings=(
            ("Sale", "/collections/sale/products.json?limit=50"),
        ),
    ),)


store = SuncoastStore()

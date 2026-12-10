"""Clearance.ae public clearance catalog."""

from .._http import HTTPStorefront
from .._http.shopify import ShopifyCollectionStore


class ClearanceStore(ShopifyCollectionStore):
    code = "clearance"
    display_name = "Clearance.ae"
    _storefronts = (HTTPStorefront(
        code="clearance_uae", display_name="Clearance.ae UAE", currency="AED", store_code=code,
        base_url="https://www.clearance.ae",
        listings=(("Clearance", "/collections/all-clearance-products/products.json?limit=50"),),
    ),)


store = ClearanceStore()

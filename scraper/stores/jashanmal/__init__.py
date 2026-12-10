"""Jashanmal UAE public outlet collection."""

from .._http import HTTPStorefront
from .._http.shopify import ShopifyCollectionStore


class JashanmalStore(ShopifyCollectionStore):
    code = "jashanmal"
    display_name = "Jashanmal"
    _storefronts = (HTTPStorefront(
        code="jashanmal_uae", display_name="Jashanmal UAE", currency="AED", store_code=code,
        base_url="https://www.jashanmal.com",
        listings=(("Outlet", "/collections/outlet-70-off/products.json?limit=50"),),
    ),)


store = JashanmalStore()

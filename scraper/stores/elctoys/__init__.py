"""Early Learning Centre UAE public toy offers."""

from .._http import HTTPStorefront
from .._http.shopify import ShopifyCollectionStore


class ELCToysStore(ShopifyCollectionStore):
    code = "elctoys"
    display_name = "ELC Toys"
    _storefronts = (HTTPStorefront(
        code="elctoys_uae", display_name="ELC Toys UAE", currency="AED", store_code=code,
        base_url="https://elctoys.com", listings=(("Offers", "/collections/offers/products.json?limit=50"),),
    ),)


store = ELCToysStore()

"""Decathlon UAE sale variants from its public Shopify collection."""

from .._http import HTTPStorefront
from .._http.shopify import ShopifyCollectionStore


class DecathlonStore(ShopifyCollectionStore):
    code = "decathlon"
    display_name = "Decathlon"
    preserve_variant_ids = True
    _storefronts = (HTTPStorefront(
        code="decathlon_uae", display_name="Decathlon UAE", currency="AED", store_code=code,
        base_url="https://decathlon.ae",
        listings=(("Sale", "/collections/with-sale-prices/products.json?limit=50"),),
    ),)


store = DecathlonStore()

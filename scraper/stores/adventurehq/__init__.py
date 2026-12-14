"""Adventure HQ UAE stocked sale variants."""

from .._http import HTTPStorefront
from .._http.shopify import ShopifyCollectionStore


class AdventureHQStore(ShopifyCollectionStore):
    code = "adventurehq"
    display_name = "Adventure HQ"
    preserve_variant_ids = True
    snapshot = True
    _storefronts = (HTTPStorefront(
        code="adventurehq_uae", display_name="Adventure HQ UAE", currency="AED",
        store_code=code, base_url="https://adventurehq.ae",
        listings=(
            ("Outdoor & Travel", "/collections/outdoor-travel-deals/products.json?limit=50"),
        ),
    ),)


store = AdventureHQStore()

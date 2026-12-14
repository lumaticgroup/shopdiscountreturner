"""Beauty Tribe UAE in-stock variants with individual markdowns."""

from .._http import HTTPStorefront
from .._http.shopify import ShopifyCollectionStore


class BeautyTribeStore(ShopifyCollectionStore):
    code = "beautytribe"
    display_name = "Beauty Tribe"
    preserve_variant_ids = True
    snapshot = True
    product_departments = True
    _storefronts = (HTTPStorefront(
        code="beautytribe_uae", display_name="Beauty Tribe UAE", currency="AED",
        store_code=code, base_url="https://beautytribe.com",
        listings=(
            ("Beauty", "/collections/best-beauty-buys/products.json?limit=50"),
        ),
    ),)


store = BeautyTribeStore()

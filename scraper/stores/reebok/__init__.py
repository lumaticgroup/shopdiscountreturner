"""Reebok UAE in-stock variants with individual markdowns."""

from .._http import HTTPStorefront
from .._http.shopify import ShopifyCollectionStore


class ReebokStore(ShopifyCollectionStore):
    code = "reebok"
    display_name = "Reebok"
    preserve_variant_ids = True
    snapshot = True
    batch_size = 250
    _storefronts = (HTTPStorefront(
        code="reebok_uae", display_name="Reebok UAE", currency="AED",
        store_code=code, base_url="https://www.reebok.ae",
        listings=(
            ("Footwear", "/collections/footwear-sale-upto-50-off/products.json?limit=250"),
            ("Sale", "/collections/sale/products.json?limit=250"),
        ),
    ),)


store = ReebokStore()

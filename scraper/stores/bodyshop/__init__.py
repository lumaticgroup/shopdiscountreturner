"""The Body Shop UAE in-stock variants with individual markdowns."""

from .._http import HTTPStorefront
from .._http.shopify import ShopifyCollectionStore


class TheBodyShopStore(ShopifyCollectionStore):
    code = "bodyshop"
    display_name = "The Body Shop"
    preserve_variant_ids = True
    snapshot = True
    batch_size = 250
    product_departments = True
    _storefronts = (HTTPStorefront(
        code="bodyshop_uae", display_name="The Body Shop UAE", currency="AED",
        store_code=code, base_url="https://thebodyshop.ae",
        listings=(
            ("Bath & Beauty", "/collections/all/products.json?limit=250"),
        ),
    ),)


store = TheBodyShopStore()

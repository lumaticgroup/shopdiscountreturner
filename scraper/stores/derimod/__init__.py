"""Derimod Turkey stocked sale variants."""

from .._http import HTTPStorefront
from .._http.shopify import ShopifyCollectionStore


class DerimodStore(ShopifyCollectionStore):
    code = "derimod"
    display_name = "Derimod"
    preserve_variant_ids = True
    snapshot = True
    batch_size = 250
    _storefronts = (HTTPStorefront(
        code="derimod_tr", display_name="Derimod Turkey", currency="TRY",
        store_code=code, base_url="https://derimod.com.tr",
        listings=(
            ("Shoes, Bags & Accessories", "/collections/ayakkabi-ve-canta-cuzdan-kemer/products.json?limit=250"),
            ("All", "/collections/all/products.json?limit=250"),
        ),
    ),)

    def parse_page(self, html, sf, url):
        page = super().parse_page(html, sf, url)
        # The vendor appends multiple material tags after the shoe or bag type.
        for pid, path in page.category_names.items():
            page.category_names[pid] = " / ".join(path.split(" > ")[:2])
        return page


store = DerimodStore()
